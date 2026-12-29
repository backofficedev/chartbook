"""The ``chartbook`` command: which ChartBook on this computer runs it.

ChartBook is used in two places. A project's own environment may have only
what reads pinned data, claims and tables: the client. The rest, which
runs, locks, snapshots and builds sites, is the tool, and one install of it
serves every project. Both answer to ``chartbook``, so whichever a shell
finds first starts here, and this module answers one question: which tool
should run this?

1. This environment's own, where it has one (:func:`has_tool`): it has the
   extras and the version its project chose.
2. The one ``CHARTBOOK_TOOL`` names, by the path of its ``chartbook``
   command. A client that a ChartBook's build starts is brought back to the
   tool that runs the build this way.
3. One installed by uv, by pipx or by ChartBook, in the folders they use
   (:func:`tool_places`).
4. One in an environment whose commands are on ``PATH``, or in conda's base
   (:func:`tool_of_the_shell`): where the person installed it with ``pip``
   in the environment they work in. The first ``chartbook`` there is often
   this very client, so each is asked for the tool's package, by its files.
   None is started to look at it.
5. None: what to install is said.

A client hands every command over, and runs none of them in part, so that
the rule is one sentence.

**It never goes round in circles.** What is handed over to is told so
(:data:`HANDED_OVER_ENV_VAR`). A client that finds it was itself started as
the tool stops with a message, and so does one that has been handed over
:data:`MOST_STEPS` times, as a wrapper that leads back here would have it.

Only the standard library is imported here, and little of it, since this
runs at the start of every command.
"""

from __future__ import annotations

import io
import ntpath
import os
import posixpath
import re
import sys
from typing import Callable, Mapping, MutableMapping, Optional

#: The ``chartbook`` command of the tool to use: ``<environment>/bin/chartbook``,
#: or ``<environment>\\Scripts\\chartbook.exe`` on Windows.
TOOL_ENV_VAR = "CHARTBOOK_TOOL"

#: Set for the process a command is handed over to: how many times it has
#: been, and the command that was started as the tool. A tool takes it out of
#: the environment, so that no command it starts sees it; ChartBook 0.8, which
#: has no launcher, does not, and so a build of its own may still have it.
HANDED_OVER_ENV_VAR = "CHARTBOOK_HANDED_OVER"

#: How many times a command may be handed over: once is enough, unless a tool of ChartBook 0.8 runs builds within builds.
MOST_STEPS = 5

#: The package that installs the tool, and so the name uv and pipx give its environment.
TOOL_PACKAGE = "chartbook-cli"

#: What is said on a computer with no tool, before the line that installs it: to someone who has just upgraded a
#: `chartbook` of before 0.9, which had the command and everything else in it, and to someone who never had one
NO_TOOL = "The chartbook command is now a package of its own."


class NoToolError(Exception):
    """Raised when there is no tool on this computer."""


class NotTheToolError(Exception):
    """Raised when what was named or found as the tool is not there, is not one, or does not start."""


def has_tool() -> bool:
    """Whether this environment has the tool, and not the client alone: whether ``chartbook-cli`` is installed in it."""
    from importlib.util import find_spec

    return find_spec("chartbook_cli") is not None


# --- Where a tool may be -------------------------------------------------------


def _paths(platform: str):
    """How a platform writes its paths: said by name, so that Windows' places can be worked out, and tested, anywhere."""
    return ntpath if platform == "win32" else posixpath


def command_in(environment: str, platform: str = sys.platform) -> str:
    """The ``chartbook`` command of an environment."""
    if platform == "win32":
        return ntpath.join(environment, "Scripts", "chartbook.exe")
    return posixpath.join(environment, "bin", "chartbook")


def tool_places(environ: Mapping[str, str], home: str, platform: str = sys.platform, package: str = TOOL_PACKAGE) -> list[str]:
    """The environments a tool installed for every project may be in, in the order they are looked at.

    uv's folder of tools, then pipx's, then ChartBook's own. Where a
    variable moves one of them, only the folder it names is looked in, as
    uv and pipx do. Otherwise each default place either has had is: both
    go on using an older one where it is there.

    :param package: The tool's package, or ``chartbook``, which was the tool until 0.9.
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
        *(paths.join(folder, package) for folder in uv),
        *(paths.join(folder, "venvs", package) for folder in pipx),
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


def _python_of(command: str) -> Optional[str]:
    """The Python a command's first line names; None for one that names none, as a Windows .exe, or that cannot be read."""
    try:
        with open(command, "rb") as script:
            first, second = script.readline(4096), script.readline(4096)
    except OSError:
        return None
    named = first[2:].decode("utf-8", errors="replace").strip() if first.startswith(b"#!") else ""
    if named == "/bin/sh":
        # A path with a space in it, or a long one, cannot be in the first line: `'''exec' "/a path/python" "$0" "$@"`, and uv's '/a path/python'
        quoted = re.match(r"""'''exec' (?:"([^"]+)"|'([^']+)'|(\S+))""", second.decode("utf-8", errors="replace"))
        named = (quoted[1] or quoted[2] or quoted[3]) if quoted else ""
    return named if os.path.isabs(named) and os.path.basename(named).startswith("python") else None


def _its_python_is_gone(environment: str, platform: str = sys.platform) -> bool:
    """Whether a Windows environment has no Python to start its commands with: a virtual one, whose own Python was uninstalled."""
    if platform != "win32":
        return False  # a command's first line names it (_python_of)
    try:
        with open(os.path.join(environment, "pyvenv.cfg"), encoding="utf-8", errors="replace") as said:
            home = next((line.partition("=")[2].strip() for line in said if line.partition("=")[0].strip().lower() == "home"), "")
    except OSError:
        return False  # no virtual one
    if not home:
        return False
    try:
        # The folder may be left, with what pip put there. A Python is python.exe there, or python3.13t.exe, or pypy.exe
        return not any(re.fullmatch(r"(?:python|pypy)[\d.]*t?(?:_d)?\.exe", name, re.IGNORECASE) for name in os.listdir(home))
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False  # there, and not for everybody to look in, as a Python of the Microsoft Store is


def _has_the_tools_package(environment: str, python: Optional[str] = None) -> bool:
    """Whether ``chartbook-cli`` is installed in an environment, told by its files: nothing of it is run.

    :param python: The Python that the environment's command names. Two
        Pythons can share one folder, as ``/usr/local`` or Homebrew's, each
        with packages of its own: only this one's are looked at, where its
        name says its version.
    """
    from glob import escape, glob

    here = escape(environment)
    version = re.search(r"python(3\.[0-9]+)", os.path.basename(os.path.realpath(python))) if python else None
    of_it = f"python{version[1]}" if version else "python*"
    folders = (
        os.path.join(here, "lib", of_it, "site-packages"),
        os.path.join(here, "lib", of_it, "dist-packages"),  # Debian's own Python
        os.path.join(here, "lib", "python", "site-packages"),  # macOS, `pip install --user` with the Python of python.org or Apple
        os.path.join(here, "Lib", "site-packages"),  # Windows
        os.path.join(here, "site-packages"),  # Windows, `pip install --user`
    )
    # Not the package's folder, which an editable install does not have there
    return any(glob(os.path.join(folder, "chartbook_cli-*.dist-info")) for folder in folders)


def tool_of_the_shell(environ: Mapping[str, str], platform: str = sys.platform) -> Optional[str]:
    """The ``chartbook`` command of the first environment on ``PATH``, or else of conda's base, that has the tool; None where none has.

    ``pip install chartbook-cli`` in conda's base puts the tool there, and
    ``uv run`` in a project puts the project's client before it. An
    environment that conda activates takes base's commands off ``PATH``, so
    base is looked in by itself, where ``CONDA_EXE`` says it is.
    """
    paths = _paths(platform)
    name = "chartbook.exe" if platform == "win32" else "chartbook"
    # Only full paths: a folder named from where the person is could be a project's own
    folders = [folder for folder in environ.get("PATH", "").split(os.pathsep) if paths.isabs(folder)]
    commands = [paths.join(folder, name) for folder in folders]
    conda = environ.get("CONDA_EXE", "")
    if paths.isabs(conda):
        commands.append(command_in(paths.dirname(paths.dirname(conda)), platform))
    seen = set()
    for command in commands:
        if not os.path.isfile(command):
            continue
        environment = _environment_of(command)
        if environment in seen or _same_folder(environment, sys.prefix):
            continue
        seen.add(environment)
        python = _python_of(command)
        if python and not os.path.exists(python) or not os.access(command, os.X_OK) or _its_python_is_gone(environment, platform):
            continue  # it cannot be started: a later one may be whole
        if _has_the_tools_package(environment, python):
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

    :param environ: The environment variables. :data:`HANDED_OVER_ENV_VAR`
        is taken out of them where this environment has the tool.
    :raises NoToolError: If there is no tool on this computer.
    :raises NotTheToolError: If ``CHARTBOOK_TOOL`` names no tool, or this
        command was handed over to and has none.
    """
    if has_tool():
        environ.pop(HANDED_OVER_ENV_VAR, None)
        _check_the_two_are_one_version()
        return None
    steps, handed_over = _handed_over(environ)
    named = environ.get(TOOL_ENV_VAR, "").strip()
    if handed_over and _is_here(handed_over):
        raise NotTheToolError(_not_a_tool_said(handed_over, bool(named)))
    if steps >= MOST_STEPS:
        raise NotTheToolError(
            f"The ChartBook tool at {handed_over} leads back to this environment, {sys.prefix}, which has only the client.\n"
            f"Set {TOOL_ENV_VAR} to the chartbook command of the tool's environment."
        )
    if named:
        command = os.path.expanduser(named)
        if not os.path.isfile(command):
            raise NotTheToolError(
                f"{TOOL_ENV_VAR} names {named}, and there is no such file.\n"
                f"Set it to the chartbook command of the tool's environment, or unset it to have the tool looked for."
            )
        if _is_here(command):
            raise NotTheToolError(_not_a_tool_said(named, True))
        return command
    found = find_tool(environ, os.path.expanduser("~")) or tool_of_the_shell(environ)
    if found is None:
        raise NoToolError()
    return found


def _check_the_two_are_one_version() -> None:
    """Stop where the tool's package and ChartBook's code are of two versions.

    ``pip install -U chartbook`` beside chartbook-cli leaves them so, and
    a library the later one needs may be missing.

    :raises NotTheToolError: If they are.
    """
    import chartbook_cli

    from chartbook.__about__ import __version__

    if chartbook_cli.__version__ != __version__:
        from packaging.version import Version

        from chartbook._installs import install_line

        later = max(__version__, chartbook_cli.__version__, key=Version)
        raise NotTheToolError(
            f"chartbook is {__version__} here and {TOOL_PACKAGE} is {chartbook_cli.__version__}, and the two must be one version.\n"
            f"Upgrade: {install_line(version=f'>={later}', upgrade=True)}"
        )


def _handed_over(environ: Mapping[str, str]) -> tuple:
    """How many times this command has been handed over, and to which command the last time."""
    steps, _, command = environ.get(HANDED_OVER_ENV_VAR, "").partition(" ")
    return (int(steps), command) if steps.isdecimal() else (0, "")


def _told(command: str) -> dict:
    """The environment variables of a command that is started as the tool."""
    return {**os.environ, HANDED_OVER_ENV_VAR: f"{_handed_over(os.environ)[0] + 1} {command}"}


def _not_a_tool_said(command: str, named: bool) -> str:
    """What is said of a command that was to be the tool, and whose environment has only the client."""
    if named:
        return (
            f"{TOOL_ENV_VAR} names {command}, and its environment, {sys.prefix}, has no ChartBook tool, only the client.\n"
            f"Set it to the chartbook command of the tool's environment, or unset it to have the tool looked for."
        )
    return f"The ChartBook tool at {command} is not whole: packages it needs are missing from {sys.prefix}.\n{_mend_said(sys.prefix)}"


def _mend_said(environment: str) -> str:
    """How to install the tool in an environment again, with the extras and the other packages it was asked to have."""
    from chartbook._installs import lines_to_mend

    lines = lines_to_mend(environment)
    return f"Install it again{', by what installed it' if len(lines) > 1 else ''}:\n\n" + "\n\n".join(f"    {line}" for line in lines)


# --- Handing over --------------------------------------------------------------


def hand_over(command: str, arguments: list, platform: str = sys.platform) -> int:
    """Have a tool run the command, with these arguments, in this folder and with this terminal; its exit code.

    On Mac and Linux it takes the place of this process, and this does not
    return: signals, job control and the exit code are then its own. On
    Windows a process put in the place of another gives the prompt back at
    once, while it is still running, so it is started and waited for.

    :raises NotTheToolError: If it cannot be started.
    """
    environment = _told(command)
    if platform == "win32":
        _check_its_python(command)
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
            f"The ChartBook tool at {command} could not be started ({error.strerror or error}).\n{_mend_said(_environment_of(command))}"
        ) from None
    raise AssertionError("os.execve returned")  # pragma: no cover - it replaces the process or raises


def _check_its_python(command: str) -> None:
    """Stop where a tool's own Python was uninstalled: on Windows its command starts all the same, and says only "No Python at ...".

    :raises NotTheToolError: If it was.
    """
    environment = _environment_of(command)
    if _its_python_is_gone(environment, "win32"):
        from chartbook._installs import line_to_put_in_a_new_one

        line = line_to_put_in_a_new_one(environment)
        said = f"Make the environment again, with a Python that is there, and then install the tool in it:\n\n    {line}" if line else _mend_said(environment)
        raise NotTheToolError(f"The ChartBook tool at {command} cannot start: the Python it was installed with is gone.\n{said}")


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


def _an_older_tool(environ: Mapping[str, str], home: str, platform: str = sys.platform) -> str:
    """The environment of a ``chartbook`` of before 0.9 that uv or pipx installed as the tool; empty where there is none."""
    for environment in tool_places(environ, home, platform, "chartbook")[:-1]:  # the last is ChartBook's own folder
        if os.path.isfile(command_in(environment, platform)):
            return environment
    return ""


def _how_to_install() -> str:
    """What is said on a computer with no tool; where this very client was installed as one, or an older ChartBook was, how to put the tool in its place.

    Five short lines at most, and each command alone on its own: whoever
    reads it typed a command that worked yesterday.
    """
    from chartbook._installs import is_a_broken_tool, is_a_tool, line_to_the_tool, lines_to_the_tool

    if is_a_broken_tool():
        return f"Packages the tool needs are missing from {sys.prefix}.\n{_mend_said(sys.prefix)}\n"
    older = "" if is_a_tool() else _an_older_tool(os.environ, os.path.expanduser("~"))
    if older or is_a_tool():
        # The old one's command has the name of the new one, which uv then does not install, and pipx leaves in its place
        what, lines = "Put it in the place of the old one, once, for every project:", lines_to_the_tool(older)
    else:
        lines = [line_to_the_tool()]
        what = "Install it once, for every project:" if lines[0].startswith(("uv tool ", "pipx ")) else "Install it in this environment:"
    return f"{NO_TOOL}\n{what}\n\n" + "".join(f"    {line}\n" for line in lines)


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
    print(f"chartbook {__version__} (client, in this environment)", flush=True)
    if command is None:
        print(f"{TOOL_PACKAGE} (tool) is not on this computer", flush=True)
        _say(f"\n{_how_to_install()}")
        return 0
    from chartbook import _newer

    if sys.platform == "win32":
        _check_its_python(command)
    # The tool writes to this process, which is to read what it says of a later one to whoever is there
    a_person = {_newer.FOR_A_CLIENT_ENV_VAR: "1"} if _newer.at_a_terminal() else {}
    try:
        asked = subprocess.run(
            [command, "--version"], env={**_told(command), **a_person},
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except OSError as error:
        raise NotTheToolError(f"The ChartBook tool at {command} could not be started ({error.strerror or error}).") from None
    words = asked.stdout.split()
    if asked.returncode or not words:
        raise NotTheToolError(asked.stderr.strip() or f"The ChartBook tool at {command} does not say its version.")
    print(f"{TOOL_PACKAGE} {words[-1]} (tool, {_shown(_environment_of(command))})", flush=True)
    if a_person:
        _say(asked.stderr)
    return 0


def _say(text: str) -> None:
    """Write to standard error, which a command may be started without."""
    if sys.stderr is not None:
        sys.stderr.write(text)


def _stop(said: str, arguments: list) -> int:
    """Say why the command does not run, as a document too where ``--json`` was typed; the exit code."""
    _say(said)
    if "--json" in arguments:
        from chartbook import _answers

        _answers.refuse(said, arguments)
    return 1


def _leave_the_projects_path() -> None:
    """Take what ``PYTHONPATH`` names out of the tool's own search for modules. The scripts it runs still have the variable.

    It is set for a project: packages for its Python, which the tool's may
    not load, or its ``src``, where a ``click.py`` would be taken for
    click. Only in an environment made for the command is it nobody's here.
    """
    from chartbook._surroundings import _made_for_the_command

    named = os.environ.get("PYTHONPATH", "")
    if not named or not _made_for_the_command():
        return
    ours = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    theirs = {os.path.abspath(entry) for entry in named.split(os.pathsep)} - {ours}
    sys.path[:] = [entry for entry in sys.path if os.path.abspath(entry) not in theirs]


def _run_here() -> int:
    """Run the command in this process, and then say a later ChartBook, now and then (:mod:`chartbook._newer`).

    Not after one that failed: what it said last is what there is to do.
    """
    _leave_the_projects_path()
    from chartbook.cli import main as command

    try:
        # By its name, and not the file's: Windows may start it as chartbook.EXE
        return command(prog_name="chartbook")
    except SystemExit as ended:
        if not ended.code:
            from chartbook import _newer

            _newer.at_the_end(sys.argv[1:])
        raise


class _UntilItsReaderGoes(io.RawIOBase):
    """Standard output or standard error, where that is a pipe: once what reads it has stopped (``| head``), the rest goes nowhere.

    A command goes on to its end then, and has the exit code that it would
    have had. Any other error is raised as it was.
    """

    def __init__(self, file: io.FileIO) -> None:
        super().__init__()
        self._file, self.name, self.mode = file, file.name, file.mode

    def write(self, data) -> Optional[int]:
        try:
            return self._file.write(data)
        except OSError as error:
            if not _says_the_reader_is_gone(error, self.fileno()):
                raise
        nowhere = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(nowhere, self.fileno())  # for the programs that the command starts too
        finally:
            os.close(nowhere)
        return self._file.write(data)

    def fileno(self) -> int:
        return self._file.fileno()

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True


def _says_the_reader_is_gone(error: OSError, descriptor: int) -> bool:
    """Whether a write failed because nothing reads the pipe any more.

    Windows says ``EINVAL`` of it, as of much else: the pipe is asked again
    there by a call that says which.
    """
    import errno

    if isinstance(error, BrokenPipeError):
        return True
    if sys.platform != "win32" or error.errno != errno.EINVAL:
        return False
    import _winapi
    import msvcrt

    try:
        _winapi.WriteFile(msvcrt.get_osfhandle(descriptor), b"")
    except BrokenPipeError:
        return True
    except OSError:
        pass
    return False


def _outlive_the_reader() -> None:
    """Have this process go on once what reads its output has stopped: standard output and standard error, each by itself, and only one that is a pipe."""
    from stat import S_ISFIFO, S_ISSOCK

    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        try:
            raw = getattr(stream.buffer, "raw", stream.buffer)
            if type(raw) is not io.FileIO or type(stream) is not io.TextIOWrapper:
                continue
            kind = os.fstat(raw.fileno()).st_mode
            if not S_ISFIFO(kind) and not S_ISSOCK(kind):
                continue
            stream.flush()
        except (AttributeError, OSError, ValueError):
            continue  # none, or one that a test put there
        own = _UntilItsReaderGoes(raw)
        # Python's own has no buffer where it was started with `-u`
        put = io.TextIOWrapper(
            own if raw is stream.buffer else io.BufferedWriter(own),
            encoding=stream.encoding, errors=stream.errors, line_buffering=stream.line_buffering, write_through=stream.write_through,
        )
        put.mode = "w"
        setattr(sys, name, put)


def main() -> int:
    """What ``chartbook`` runs."""
    _outlive_the_reader()
    arguments = sys.argv[1:]
    asks_version = arguments == ["--version"]
    try:
        try:
            command = which_tool()
        except NoToolError:
            if asks_version:
                return _say_versions(None)
            if os.environ.get("_CHARTBOOK_COMPLETE"):
                return _run_here()  # a shell asks at each Tab, and shows what is said beside what is typed
            if arguments in ([], ["--help"]):
                # What there is to run can be read before there is a tool to run it
                try:
                    return _run_here()
                finally:
                    if sys.stdout is not None:
                        sys.stdout.flush()
                    _say(f"\n{_how_to_install()}")
            return _stop(_how_to_install(), arguments)
        if command is None:
            return _run_here()
        if asks_version and not has_tool():
            return _say_versions(command)
        return hand_over(command, arguments)
    except NotTheToolError as error:
        return _stop(f"{error}\n", arguments)


if __name__ == "__main__":
    sys.exit(main())
