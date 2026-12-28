"""What to type to install or upgrade ChartBook, in this environment, by whatever installed it here.

There are two packages, and three ways to have them: in a project's or
another environment (``pip``, ``uv add``), or as a tool of its own
(``uv tool``, ``pipx``). A line that names the wrong package or the wrong way
fails, or puts a second ChartBook beside the first. And ``uv tool install``
installs what it is asked for and nothing else: a line that names one extra
would take out the others. So a line is made from what the installer wrote
down of this environment.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from typing import NamedTuple
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from chartbook import jsonfile
from chartbook._launcher import TOOL_PACKAGE, _same_folder, has_tool, tool_places

_WINDOWS = sys.platform == "win32"

#: The extras that both packages have, or the tool alone: what a tool installed as `chartbook` may have had
_TOOL_EXTRAS = frozenset({"s3", "databricks", "sphinx", "mkdocs"})


def package(extra: str = "") -> str:
    """The package that put ChartBook in this environment, the tool's or the client's alone; for an extra only the client has, the client."""
    return TOOL_PACKAGE if has_tool() and extra != "sql" else "chartbook"


def installer(environment: str = "") -> str:
    """What made an environment for the ``chartbook`` command: ``uv``, ``pipx``, or nothing did.

    :param environment: Its folder; this one by default, which may also be ``uvx``'s.
    """
    from chartbook._surroundings import _made_for_the_command

    folder = environment or sys.prefix
    if os.path.isfile(os.path.join(folder, "pipx_metadata.json")):
        return "pipx"
    if os.path.isfile(os.path.join(folder, "uv-receipt.toml")):
        return "uv"
    return "uv" if not environment and _made_for_the_command() else ""


def is_a_tool() -> bool:
    """Whether uv or pipx keeps this environment as an installed tool, which ``uvx`` does not."""
    return any(os.path.isfile(os.path.join(sys.prefix, name)) for name in ("uv-receipt.toml", "pipx_metadata.json"))


class _Asked(NamedTuple):
    """What an installer was asked for, as it wrote it down."""

    package: str = ""  #: ``chartbook-cli``, or the ``chartbook`` of before 0.9; empty where it is not known
    extras: frozenset = frozenset()
    version: str = ""  #: The specifier, where one was named
    others: tuple = ()  #: The options that name the other packages: ``--with "pytest>=8"``; of pipx, what it injected, by name
    place: bool = False  #: Whether it came from a file, a folder or a repository that was named, which an upgrade looks in again


def _asked_for(environment: str = "") -> _Asked:
    """What an environment, this one by default, was asked to have."""
    folder = environment or sys.prefix
    try:
        if installer(environment) == "pipx":
            from packaging.requirements import InvalidRequirement, Requirement

            with open(os.path.join(folder, "pipx_metadata.json"), encoding="utf-8") as file:
                kept = jsonfile.load(file)
            try:
                main = Requirement(kept["main_package"]["package_or_url"])
            except InvalidRequirement:  # the path of a file, or an address
                return _Asked(place=True)
            injected = kept.get("injected_packages") or {}
            others = tuple(_as_typed(str(injected[name].get("package_or_url") or name)) for name in sorted(injected))
            return _Asked(main.name, frozenset(main.extras), str(main.specifier), others, bool(main.url))
        from chartbook import tomlfile

        requirements = tomlfile.read(os.path.join(folder, "uv-receipt.toml"))["tool"]["requirements"]
        named = {one["name"]: one for one in requirements}
        name = next((name for name in (TOOL_PACKAGE, "chartbook") if name in named), "")
        main = named.get(name, {})
        # `chartbook` beside the tool is no other package: the tool brings it, at its own version
        others = tuple(_with(one) for one in requirements if one["name"] not in (TOOL_PACKAGE, "chartbook"))
        return _Asked(name, frozenset(main.get("extras", ())), main.get("specifier", ""), others, bool(set(main) - {"name", "extras", "specifier", "marker"}))
    except Exception:  # noqa: BLE001 - uvx keeps no receipt, and a form not known here is no reason to say nothing
        return _Asked()


def _with(one: dict) -> str:
    """The option that asks ``uv tool install`` for one more package, from where uv's receipt says it came.

    Never its name alone where it came from anywhere but the package index:
    under that name the index may have nothing, or somebody else's package.
    """
    extras = f"[{','.join(one['extras'])}]" if one.get("extras") else ""
    name = one["name"] + extras
    if one.get("editable"):
        return f"--with-editable {_as_typed(one['editable'] + extras)}"
    place = one.get("path") or one.get("directory")
    if place:
        return f"--with {_as_typed(place + extras)}"
    within = f"#subdirectory={one['subdirectory']}" if one.get("subdirectory") else ""
    if one.get("git"):
        # As uv has it, https://host/it?subdirectory=a&rev=v1#<commit>; as it is typed, git+https://host/it@v1#subdirectory=a
        url = urlsplit(one["git"])
        asked = dict(parse_qsl(url.query))
        at = next((f"@{asked[key]}" for key in ("rev", "tag", "branch") if asked.get(key)), "")
        within = f"#subdirectory={asked['subdirectory']}" if asked.get("subdirectory") else within
        plain = urlunsplit((url.scheme, url.netloc, url.path, "", ""))
        return f"--with {_as_typed(f'{name} @ git+{plain}{at}{within}')}"
    if one.get("url"):
        return f"--with {_as_typed(f'{name} @ ' + one['url'] + within)}"
    if set(one) - {"name", "extras", "specifier", "marker"}:
        return f'--with "{name} @ (where you had it from)"'
    return f"--with {_as_typed(name + one.get('specifier', ''))}"


def _as_typed(requirement: str, windows: bool = _WINDOWS) -> str:
    """A requirement, or a path, as a shell takes it whole: double quotes do in every one.

    One with a backslash is always in them on Windows: Git Bash takes a bare
    one for an escape, and ``--project C:\\work\\one`` reached uv as
    ``C:workone``, which it passed over, to change the project it stood in.
    """
    if windows and "\\" in requirement:
        try:
            from chartbook.missing import _quoted
        except ImportError:  # a tool that has lost packages says how to put it in again
            return f'"{requirement}"'
        return _quoted(requirement, windows=True, batch=False)
    return requirement if re.fullmatch(r"[\w./\\:-]+", requirement) else f'"{requirement}"'


def _requirement(name: str, extras=(), version: str = "") -> str:
    return _as_typed(f"{name}{'[' + ','.join(sorted(extras)) + ']' if extras else ''}{version}")


def install_line(extra: str = "", version: str = "", upgrade: bool = False, again: bool = False, to: str = "") -> str:
    """The one command that puts ChartBook in this environment with an extra, or at a version, and keeps what else it was asked to have.

    It works as it is typed, where the person is: what installed this
    ChartBook can be seen, so nobody is asked to choose.

    :param extra: An extra to have: ``sphinx``.
    :param version: A specifier to meet: ``>=0.9``.
    :param upgrade: Whether a later one than is here is wanted.
    :param again: Whether what is here is to be put in anew, since something of it is missing.
    :param to: A later release that there is, for what cannot be upgraded without naming one.
    """
    name, by = package(extra), installer()
    if not by:
        return line_in(sys.prefix, name, {extra} - {""}, version, upgrade, again, to)
    asked = _asked_for()
    if upgrade and not extra and not asked.place and _only_a_floor(asked.version) and _only_a_floor(version) and is_a_tool():
        return f"uv tool upgrade {name}" if by == "uv" else f"pipx upgrade {name}"
    # An upgrade past a version, or a file, that was named when it was installed: that is not named again
    version = "" if upgrade and _only_a_floor(version) else version
    return _tool_line(by, name, asked, extra, version, "--reinstall " if again else "--upgrade " if upgrade else "")


def line_in(
    environment: str, name: str = "chartbook", extras=(), version: str = "", upgrade: bool = False, again: bool = False, to: str = ""
) -> str:
    """The command that puts a package of ChartBook's in an environment that is no tool's own: a project's, or conda's base.

    In a uv project it is ``uv add``, which writes it down for everybody who
    has the project, and moves one that is kept at a version too: so it
    names a version where a later one is wanted.
    """
    project = uv_project(environment)
    if not project:
        return _pip_line(environment, _requirement(name, extras, version), "--reinstall" if again else "-U" if upgrade else "")
    there, where = "" if _is_within(os.getcwd(), project) else f"--project {_as_typed(project)} ", ""
    if there and _WINDOWS:
        from chartbook.missing import NOT_TEXT

        if NOT_TEXT in there:
            # An earlier uv passes over a project that is not there, and changes the one it is typed in: no command is given
            there, where = "", f"in {project}, type: "
    if again:
        return f"{where}uv sync {there}--reinstall-package {name}"
    if upgrade and not version:
        from chartbook.__about__ import __version__

        version = f">={to}" if to else f">{__version__}"
    return f"{where}uv add {there}{_kept_in(project, name)}{_requirement(name, extras, version)}"


def uv_project(environment: str) -> str:
    """The folder of the uv project whose own environment this is: the one above its ``.venv``, with a ``uv.lock`` or a ``[tool.uv]``; else empty."""
    from chartbook import tomlfile

    folder = os.path.dirname(os.path.abspath(environment))
    if os.path.basename(os.path.abspath(environment)) != ".venv":
        return ""
    if os.path.isfile(os.path.join(folder, "uv.lock")):
        return folder
    try:
        said = tomlfile.read(os.path.join(folder, "pyproject.toml"))
        return folder if "project" in said and "uv" in said.get("tool", {}) else ""
    except (OSError, ValueError, TypeError):
        return ""


def _kept_in(project: str, name: str) -> str:
    """The option that has ``uv add`` change a package where the project lists it, and not list it a second time."""
    from packaging.requirements import Requirement

    from chartbook import tomlfile

    def lists(requirements) -> bool:
        return any(isinstance(one, str) and Requirement(one).name.lower().replace("_", "-") == name for one in requirements)

    try:
        said = tomlfile.read(os.path.join(project, "pyproject.toml"))
        if lists(said.get("project", {}).get("dependencies", ())):
            return ""
        for group, listed in said.get("dependency-groups", {}).items():
            if lists(listed):
                return "--dev " if group == "dev" else f"--group {group} "
        for extra, listed in said.get("project", {}).get("optional-dependencies", {}).items():
            if lists(listed):
                return f"--optional {extra} "
    except Exception:  # noqa: BLE001 - a file that uv will say more of
        pass
    return ""


def _pip_line(environment: str, wanted: str, how: str = "") -> str:
    """The command that has pip, or uv's, install something in an environment, whichever one a shell would take it for.

    ``pip`` alone only where the first one that the shell finds is that
    environment's: the tool may be in conda's base and a project's own
    environment active. What a build has on its ``PATH`` is not what the
    person's shell has, so there the environment is named too. On Windows
    that is by uv's own option where there is a uv, whoever made the
    environment: its shells take a quoted folder, and not all of them the
    path of a program (:func:`_started_by_path`).
    """
    how = f"{how} " if how else ""
    python = _python_in(environment)
    its_own = not python or _its_pip_is_first(environment)
    anyway = "--break-system-packages " if _is_the_systems(environment) else ""
    if _uv_is_here() and (_made_by_uv(environment) or _WINDOWS and not its_own):
        there = "" if _is_active(environment) else f"--python {_from_here(environment)} "
        if there and _WINDOWS:
            from chartbook.missing import NOT_TEXT

            if NOT_TEXT in there:
                return _while_active(environment, f"uv pip install {anyway}{how}{wanted}")
        return f"uv pip install {there}{anyway}{how}{wanted}"
    rest = f"install {anyway}{how.replace('--reinstall', '--force-reinstall')}{wanted}"
    return f"pip {rest}" if its_own else _started_by_path(python, environment, f"python -m pip {rest}")


def _started_by_path(program: str, environment: str, line: str, windows: bool = _WINDOWS) -> str:
    """A command that starts a program of an environment by its path, as it is typed from here.

    On Windows no quotes will do for a program: PowerShell takes a path in
    them for text, and Git Bash reads a bare backslash as an escape. Two
    backslashes are one to each of its shells, ``cmd.exe`` too. A path that
    has a space or a sign in it is no command in all three: what is said then
    is :func:`_while_active`.

    :param line: The command as it is typed where the environment is active, which begins with the program's name.
    """
    shown = _near(program)
    if not windows:
        return f"{_as_typed(shown, windows)}{line[len(line.split()[0]):]}"
    if re.fullmatch(r"(?!\\\\)[\w.\\:~-]+", shown):
        return shown.replace("\\", "\\\\") + line[len(line.split()[0]):]
    return _while_active(environment, line)


def _while_active(environment: str, line: str) -> str:
    """What is said for a command that no spelling makes right in each shell of Windows, in words that run nothing if they are pasted."""
    return f"with {_near(environment)} active, type: {line}"


def _is_the_systems(environment: str) -> bool:
    """Whether pip installs nothing in an environment unless it is told to (PEP 668), as in the Python of Debian or Homebrew.

    ChartBook is there because somebody told it to: a line that does not
    ends in an error, and an environment of its own would be a second one.
    """
    from glob import escape, glob

    marks = (os.path.join("lib", "python3*", "EXTERNALLY-MANAGED"), os.path.join("Lib", "EXTERNALLY-MANAGED"))
    if os.path.isfile(os.path.join(environment, "pyvenv.cfg")):
        return False
    if _same_folder(environment, sys.prefix):  # one folder may have two Pythons, as /usr has
        marks = (marks[0].replace("3*", f"{sys.version_info[0]}.{sys.version_info[1]}"), marks[1])
    return any(glob(os.path.join(escape(environment), mark)) for mark in marks)


def _python_in(environment: str) -> str:
    """The Python of an environment; empty where it has none."""
    if _same_folder(environment, sys.prefix):
        return sys.executable
    places = [os.path.join(environment, *place) for place in (("bin", "python"), ("Scripts", "python.exe"), ("python.exe",))]
    return next((place for place in places if os.path.exists(place)), "")


def _uv_is_here() -> bool:
    """Whether there is a uv to type: on the ``PATH``, or the one that started this (which sets ``UV``)."""
    return bool(shutil.which("uv") or os.environ.get("UV"))


def _is_not_the_shells() -> bool:
    """Whether the variables here are not those of the person's shell: ``chartbook run`` and ``uv run`` make an environment active for what they start."""
    return bool(os.environ.get("CHARTBOOK_RUN_DIR") or os.environ.get("UV_RUN_RECURSION_DEPTH"))


def _is_active(environment: str) -> bool:
    from chartbook._surroundings import _named

    active = _named(os.environ, "VIRTUAL_ENV")
    return bool(active) and not _is_not_the_shells() and _same_folder(active, environment)


def _its_pip_is_first(environment: str) -> bool:
    pip = shutil.which("pip")
    return pip is not None and not _is_not_the_shells() and _same_folder(os.path.dirname(os.path.dirname(os.path.abspath(pip))), environment)


def _is_within(folder: str, project: str) -> bool:
    folder, project = (os.path.normcase(os.path.realpath(one)) for one in (folder, project))
    return folder == project or folder.startswith(os.path.join(project, ""))


def _near(path: str) -> str:
    """A path from the folder the person is in, where it is within that; else in full."""
    path, here = os.path.abspath(path), os.getcwd()
    return os.path.relpath(path, here) if _is_within(os.path.dirname(path), here) else path


def _from_here(path: str) -> str:
    """:func:`_near`, as it is typed."""
    return _as_typed(_near(path))


def _only_a_floor(version: str) -> bool:
    """Whether a specifier asks for no more than a later release, which is what an upgrade gives."""
    return all(one.strip().startswith(">") for one in version.split(",")) if version else True


def _tool_line(by: str, name: str, asked: _Asked, extra: str = "", version: str = "", how: str = "") -> str:
    """The line that has uv or pipx install a tool, with all that it was asked to have."""
    wanted = _requirement(name, (asked.extras | {extra}) - {""}, version)
    if by == "pipx":
        return f"pipx install --force {wanted}"  # which is also how pipx changes the version, or the extras, of what it has
    return f"uv tool install {how}{''.join(f'{one} ' for one in asked.others)}{wanted}"


def _made_by_uv(environment: str = "") -> bool:
    """Whether ``uv venv`` or ``uv sync`` made an environment, which then has no pip: the one a shell finds is another's."""
    try:
        with open(os.path.join(environment or sys.prefix, "pyvenv.cfg"), encoding="utf-8", errors="replace") as file:
            return any(line.partition("=")[0].strip() == "uv" for line in file)
    except OSError:
        return False


def lines_to_mend(environment: str) -> list:
    """What puts the tool in *environment* in again, whole, with what it was asked to have; a line for each installer where none can be told."""
    asked, by = _asked_for(environment), installer(environment) or _installer_by_place(environment)
    if by:
        return [_tool_line(by, TOOL_PACKAGE, asked, version=asked.version if asked.package == TOOL_PACKAGE else "", how="--reinstall ")]
    if _python_in(environment):
        return [line_in(environment, TOOL_PACKAGE, again=True)]  # the person's own, as conda's base
    return [f"uv tool install --reinstall {TOOL_PACKAGE}", f"pipx reinstall {TOOL_PACKAGE}"]


def line_to_put_in_a_new_one(environment: str) -> str:
    """The command that puts the tool in an environment of the person's own once they have made that again; empty for one that an installer makes again itself."""
    return "" if installer(environment) or _installer_by_place(environment) or uv_project(environment) else line_in(environment, TOOL_PACKAGE)


def _installer_by_place(environment: str) -> str:
    """uv or pipx, for an environment with no receipt that is where one of them keeps the tool."""
    places = tool_places(os.environ, os.path.expanduser("~"))[:-1]  # the last is ChartBook's own folder
    found = next((place for place in places if _same_folder(place, environment)), "")
    return "" if not found else "pipx" if os.path.basename(os.path.dirname(found)) == "venvs" else "uv"


def install_said(extra: str = "", version: str = "", upgrade: bool = False) -> str:
    """:func:`install_line` in a sentence."""
    return f"`{install_line(extra, version, upgrade)}`"


def add_said(*packages: str) -> str:
    """What adds other packages to this environment, a project's, with what made it."""
    named = " ".join(packages)
    return f"`uv add {named}`" if uv_project(sys.prefix) else f"`{_pip_line(sys.prefix, named)}`"


def upgrade_said(name: str) -> str:
    """What brings a package that ChartBook uses up to date in this environment: the tool's, by what installed it, or a project's."""
    if installer() == "pipx":
        # Its `upgrade` brings the tool alone up to date, and leaves a package that the tool still admits as it is
        return f"`pipx reinstall {package()}`"
    if installer():
        return f"`{install_line(upgrade=True)}`"
    return f"`uv sync --upgrade-package {name}`" if uv_project(sys.prefix) else f"`{_pip_line(sys.prefix, name, '-U')}`"


def line_to_the_tool() -> str:
    """What installs the tool on a computer that has none: once for every project, by uv or by pipx, and else by pip in this environment, a client's."""
    if _uv_is_here():
        return f"uv tool install {TOOL_PACKAGE}"
    if shutil.which("pipx"):
        return f"pipx install {TOOL_PACKAGE}"
    return line_in(sys.prefix, TOOL_PACKAGE)


def lines_to_the_tool(environment: str = "") -> list:
    """For a client installed as a tool, which ``chartbook`` was until 0.9: what puts the tool in its place.

    The old one is taken out first. Both have a ``chartbook`` command: uv
    does not install a second, and one that is forced in goes when the
    first is taken out. A tool that has lost packages, and so looks like a
    client, is put in again.

    :param environment: The environment it was installed in; this one by default.
    """
    if not environment and is_a_broken_tool():
        return lines_to_mend(sys.prefix)
    by, asked = installer(environment), _asked_for(environment)
    asked = asked._replace(extras=asked.extras & _TOOL_EXTRAS)
    if by == "pipx":
        injected = [f"pipx inject {TOOL_PACKAGE} {' '.join(asked.others)}"] if asked.others else []
        return ["pipx uninstall chartbook", f"pipx install {_requirement(TOOL_PACKAGE, asked.extras)}", *injected]
    return ["uv tool uninstall chartbook", _tool_line(by, TOOL_PACKAGE, asked)]


def is_a_broken_tool() -> bool:
    """Whether this environment was installed as the tool, and has only the client left."""
    return is_a_tool() and not has_tool() and _asked_for().package == TOOL_PACKAGE
