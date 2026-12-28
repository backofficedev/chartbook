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
import sys
from typing import NamedTuple
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from chartbook import jsonfile
from chartbook._launcher import TOOL_PACKAGE, has_tool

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


def _asked_for(environment: str = "") -> _Asked:
    """What an environment, this one by default, was asked to have."""
    folder = environment or sys.prefix
    try:
        if installer(environment) == "pipx":
            from packaging.requirements import Requirement

            with open(os.path.join(folder, "pipx_metadata.json"), encoding="utf-8") as file:
                kept = jsonfile.load(file)
            main = Requirement(kept["main_package"]["package_or_url"])
            injected = kept.get("injected_packages") or {}
            others = tuple(_as_typed(str(injected[name].get("package_or_url") or name)) for name in sorted(injected))
            return _Asked(main.name, frozenset(main.extras), str(main.specifier), others)
        from chartbook import tomlfile

        requirements = tomlfile.read(os.path.join(folder, "uv-receipt.toml"))["tool"]["requirements"]
        named = {one["name"]: one for one in requirements}
        name = next((name for name in (TOOL_PACKAGE, "chartbook") if name in named), "")
        main = named.get(name, {})
        # `chartbook` beside the tool is no other package: the tool brings it, at its own version
        others = tuple(_with(one) for one in requirements if one["name"] not in (TOOL_PACKAGE, "chartbook"))
        return _Asked(name, frozenset(main.get("extras", ())), main.get("specifier", ""), others)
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


def _as_typed(requirement: str) -> str:
    """A requirement as a shell takes it whole: double quotes do in every one."""
    return requirement if re.fullmatch(r"[\w./\\:-]+", requirement) else f'"{requirement}"'


def _requirement(name: str, extras=(), version: str = "") -> str:
    return _as_typed(f"{name}{'[' + ','.join(sorted(extras)) + ']' if extras else ''}{version}")


def install_line(extra: str = "", version: str = "", upgrade: bool = False, again: bool = False) -> str:
    """The command that puts ChartBook in this environment with an extra, or at a version, and keeps what else it was asked to have.

    :param extra: An extra to have: ``sphinx``.
    :param version: A specifier to meet: ``>=0.9``.
    :param upgrade: Whether a later one than is here is wanted.
    :param again: Whether what is here is to be put in anew, since something of it is missing.
    """
    name, by = package(extra), installer()
    if not by:
        pip, anew = ("uv pip", "--reinstall ") if _made_by_uv() else ("pip", "--force-reinstall ")
        return f"{pip} install {anew if again else '-U ' if upgrade else ''}{_requirement(name, {extra} - {''}, version)}"
    asked = _asked_for()
    if upgrade and not (extra or version or asked.version) and is_a_tool():
        return f"uv tool upgrade {name}" if by == "uv" else f"pipx upgrade {name}"
    return _tool_line(by, name, asked, extra, version, "--reinstall " if again else "--upgrade " if upgrade else "")


def _tool_line(by: str, name: str, asked: _Asked, extra: str = "", version: str = "", how: str = "") -> str:
    """The line that has uv or pipx install a tool, with all that it was asked to have."""
    wanted = _requirement(name, (asked.extras | {extra}) - {""}, version)
    if by == "pipx":
        return f"pipx install --force {wanted}"  # which is also how pipx changes the version, or the extras, of what it has
    return f"uv tool install {how}{''.join(f'{one} ' for one in asked.others)}{wanted}"


def _made_by_uv() -> bool:
    """Whether ``uv venv`` or ``uv sync`` made this environment, which then has no pip: the one a shell finds is another's."""
    try:
        with open(os.path.join(sys.prefix, "pyvenv.cfg"), encoding="utf-8", errors="replace") as file:
            return any(line.partition("=")[0].strip() == "uv" for line in file)
    except OSError:
        return False


def lines_to_mend(environment: str) -> list:
    """What puts the tool in *environment* in again, whole, with what it was asked to have; a line for each installer where none is known."""
    asked, by = _asked_for(environment), installer(environment)
    if not by:
        # An environment of the person's own, as conda's base, if it is not a tool's whose note is gone
        places = [os.path.join(environment, *place) for place in (("bin", "python"), ("Scripts", "python.exe"), ("python.exe",))]
        python = next((place for place in places if os.path.exists(place)), "python")
        return [
            f"uv tool install --reinstall {TOOL_PACKAGE}", f"pipx reinstall {TOOL_PACKAGE}",
            f"{_as_typed(python)} -m pip install --force-reinstall {TOOL_PACKAGE}",
        ]
    return [_tool_line(by, TOOL_PACKAGE, asked, version=asked.version if asked.package == TOOL_PACKAGE else "", how="--reinstall ")]


def install_said(extra: str = "", version: str = "", upgrade: bool = False) -> str:
    """:func:`install_line` in a sentence, with what a uv project types where this environment may be one's."""
    line = f"`{install_line(extra, version, upgrade)}`"
    if installer():
        return line
    if upgrade and not extra and not version:
        return f"{line}, or `uv sync --upgrade-package {package()}` in a uv project"
    return f"{line}, or `uv add {_requirement(package(extra), {extra} - {''}, version)}` in a uv project"


def add_said(*packages: str) -> str:
    """What adds other packages to this environment, a project's: with what made it, or in a uv project."""
    named = " ".join(packages)
    return f"`{'uv pip' if _made_by_uv() else 'pip'} install {named}`, or `uv add {named}` in a uv project"


def upgrade_said(name: str) -> str:
    """What brings a package that ChartBook uses up to date in this environment: the tool's, by what installed it, or a project's."""
    if installer() == "pipx":
        # Its `upgrade` brings the tool alone up to date, and leaves a package that the tool still admits as it is
        return f"`pipx reinstall {package()}`"
    if installer():
        return f"`{install_line(upgrade=True)}`"
    return f"`{'uv pip' if _made_by_uv() else 'pip'} install -U {name}`, or `uv sync --upgrade-package {name}` in a uv project"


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
