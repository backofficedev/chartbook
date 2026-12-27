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

import json
import os
import re
import sys

from chartbook._launcher import TOOL_PACKAGE, has_tool

#: The extras that both packages have, or the tool alone: what a tool installed as `chartbook` may have had
_TOOL_EXTRAS = frozenset({"s3", "databricks", "sphinx", "mkdocs"})


def package() -> str:
    """The package that put ChartBook in this environment: the tool's, or the client's alone."""
    return TOOL_PACKAGE if has_tool() else "chartbook"


def installer() -> str:
    """What made this environment for the ``chartbook`` command: ``uv``, ``pipx``, or nothing did."""
    from chartbook._surroundings import _made_for_the_command

    if os.path.isfile(os.path.join(sys.prefix, "pipx_metadata.json")):
        return "pipx"
    return "uv" if _made_for_the_command() else ""


def is_a_tool() -> bool:
    """Whether uv or pipx keeps this environment as an installed tool, which ``uvx`` does not."""
    return any(os.path.isfile(os.path.join(sys.prefix, name)) for name in ("uv-receipt.toml", "pipx_metadata.json"))


def _asked_for() -> tuple:
    """What this environment was asked to have: ChartBook's extras, the other packages (``--with``), and whether a version of ChartBook was named."""
    try:
        if installer() == "pipx":
            from packaging.requirements import Requirement

            with open(os.path.join(sys.prefix, "pipx_metadata.json"), encoding="utf-8") as file:
                main = Requirement(json.load(file)["main_package"]["package_or_url"])
            return set(main.extras), [], bool(main.specifier)
        import tomli

        with open(os.path.join(sys.prefix, "uv-receipt.toml"), "rb") as file:
            requirements = tomli.load(file)["tool"]["requirements"]
    except Exception:  # noqa: BLE001 - uvx keeps no receipt, and a form not known here is no reason to say nothing
        return set(), [], False
    extras, others, named = set(), [], False
    for one in requirements:
        if one.get("name") == TOOL_PACKAGE or (one.get("name") == "chartbook" and not has_tool()):
            extras, named = set(one.get("extras", ())), bool(one.get("specifier"))
        elif one.get("name") != "chartbook":  # which the tool brings, at its own version
            place = next((one[key] for key in ("path", "directory", "editable", "url") if one.get(key)), None)
            wanted = ",".join(one.get("extras", ()))
            others.append(place or f"{one.get('name')}{f'[{wanted}]' if wanted else ''}{one.get('specifier', '')}")
    return extras, others, named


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
    name, by = package(), installer()
    if not by:
        return f"pip install {'--force-reinstall ' if again else '-U ' if upgrade else ''}{_requirement(name, {extra} - {''}, version)}"
    extras, others, named = _asked_for()
    if upgrade and not (extra or version or named):
        return f"uv tool upgrade {name}" if by == "uv" else f"pipx upgrade {name}"
    wanted = _requirement(name, (extras | {extra}) - {""}, version)
    if by == "pipx":
        return f"pipx install --force {wanted}"  # which is also how pipx changes the version, or the extras, of what it has
    kept = "".join(f"--with {_as_typed(one)} " for one in others)
    return f"uv tool install {'--reinstall ' if again else '--upgrade ' if upgrade else ''}{kept}{wanted}"


def install_said(extra: str = "", version: str = "", upgrade: bool = False) -> str:
    """:func:`install_line` in a sentence, with what a uv project types where this environment may be one's."""
    line = f"`{install_line(extra, version, upgrade)}`"
    if installer():
        return line
    if upgrade and not extra and not version:
        return f"{line}, or `uv sync --upgrade-package {package()}` in a uv project"
    return f"{line}, or `uv add {_requirement(package(), {extra} - {''}, version)}` in a uv project"


def lines_to_the_tool() -> list:
    """For a client installed as a tool, which ``chartbook`` was until 0.9: what puts the tool in its place.

    The old one is taken out first. Both have a ``chartbook`` command: uv
    does not install a second, and one that is forced in goes when the
    first is taken out.
    """
    by = installer()
    extras, others, _ = _asked_for()
    wanted = _requirement(TOOL_PACKAGE, extras & _TOOL_EXTRAS)
    if by == "pipx":
        return ["pipx uninstall chartbook", f"pipx install {wanted}"]
    kept = "".join(f"--with {_as_typed(one)} " for one in others)
    return ["uv tool uninstall chartbook", f"uv tool install {kept}{wanted}"]
