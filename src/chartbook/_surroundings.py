"""Which environment ChartBook runs in, and which one a project's code runs in.

ChartBook may be installed in the project's own environment, or apart from
it: ``uv tool install``, ``pipx`` and ``uvx`` each give a command an
environment of its own. A project's code never runs in that one. It has
none of the project's packages, and may be of another Python.

So what ChartBook starts for a project is given two things
(:func:`for_a_script`): a ``PATH`` on which the project's Python comes
before the tool's, and :data:`TOOL_ENV_VAR`, by which a ``chartbook`` in the
script finds the ChartBook that started it. And where ChartBook itself starts
the project's Python, for a test that backs a claim, it asks
:func:`project_python` which that is.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path
from typing import Mapping, Optional, Union

# What every script goes through is written with os.path, not Path: a test that says it is on Windows, to see the
# command a script is run by, could make no Path here
_WINDOWS = sys.platform == "win32"

#: The ``chartbook`` command of the ChartBook that is running, set for each script it runs. A build that ends
#: with ``chartbook docs build`` then comes back to the ChartBook that started it.
TOOL_ENV_VAR = "CHARTBOOK_TOOL"

#: What an installer leaves at the top of an environment it made for one command
_RECEIPTS = ("uv-receipt.toml", "pipx_metadata.json")

#: Where uv keeps the environments of ``uvx``, inside its cache; there is no receipt in those
_UVX_FOLDER = re.compile(r"(archive|environments)-v\d+")


def _bin(prefix: Union[str, Path]) -> str:
    """The folder of an environment that holds its commands."""
    return os.path.join(prefix, "Scripts" if _WINDOWS else "bin")


def _same(one: Union[str, Path, None], other: Union[str, Path, None]) -> bool:
    """Whether two folders are one, however each is written. A folder nobody named is no folder."""
    if not one or not other:
        return False
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


def _active(environment: Mapping[str, str]) -> Optional[str]:
    """The environment the person has active, or None. Conda's base is active in every shell of many computers, and says nothing."""
    if environment.get("VIRTUAL_ENV", "").strip():
        return environment["VIRTUAL_ENV"].strip()
    if environment.get("CONDA_PREFIX", "").strip() and environment.get("CONDA_DEFAULT_ENV", "").strip() != "base":
        return environment["CONDA_PREFIX"].strip()
    return None


def _made_for_the_command() -> bool:
    """Whether an installer made this environment for the ``chartbook`` command alone: ``uv tool``, pipx or ``uvx``."""
    if any(os.path.isfile(os.path.join(sys.prefix, receipt)) for receipt in _RECEIPTS):
        return True
    return any(_UVX_FOLDER.fullmatch(part) for part in re.split(r"[\\/]", sys.prefix))


def is_apart(directory: Union[str, Path], environment: Optional[Mapping[str, str]] = None) -> bool:
    """Whether the ChartBook that is running is outside the environment of the project in *directory*.

    It is where an installer made its environment for the command alone, and
    where the project has a ``.venv``, or the person has an environment
    active, that is another one. Where nothing says so, the two are taken
    for one, as they are after ``pip install`` into the project.
    """
    environment = os.environ if environment is None else environment
    own = os.path.join(directory, ".venv")
    active = _active(environment)
    # sys.prefix, and never the interpreter's own path, which in a virtual environment is a link to the system's
    if _same(own, sys.prefix) or _same(active, sys.prefix):
        return False
    return _made_for_the_command() or os.path.isdir(own) or active is not None


def tool_command() -> Optional[str]:
    """The ``chartbook`` command of the environment that is running, or None where it has none (a source checkout run by module)."""
    command = os.path.join(_bin(sys.prefix), "chartbook.exe" if _WINDOWS else "chartbook")
    return command if os.path.isfile(command) else None


def for_a_script(environment: Mapping[str, str], directory: Union[str, Path]) -> dict:
    """The environment variables for a script of the project in *directory*, from those of this process.

    ``uvx`` puts its environment's commands first on ``PATH``, so a build
    of ``python src/build.py`` ran in ChartBook's Python. They go last here,
    and are not taken out: a project with no ChartBook of its own still
    finds ``chartbook`` there. Only the commands of an environment made for
    ``chartbook`` alone are moved: in any other, conda's base say, the Python
    beside ``chartbook`` may be the one the build means.
    """
    given = dict(environment)
    command = tool_command()
    if command is not None:
        given[TOOL_ENV_VAR] = command
    else:
        # One this process was given names another ChartBook than the one that is running
        given.pop(TOOL_ENV_VAR, None)
    if given.get("PATH") and _made_for_the_command() and is_apart(directory, given):
        ours = _bin(sys.prefix)
        entries = given["PATH"].split(os.pathsep)
        rest = [entry for entry in entries if not _same(entry, ours)]
        if len(rest) < len(entries):
            given["PATH"] = os.pathsep.join([*rest, ours])
    return given


def _python_in(prefix: Union[str, Path]) -> Optional[Path]:
    """The interpreter of an environment; on Windows conda keeps its own at the top."""
    names = ("Scripts/python.exe", "python.exe") if _WINDOWS else ("bin/python", "bin/python3")
    return next((Path(prefix) / name for name in names if (Path(prefix) / name).is_file()), None)


def _uv_lock_above(directory: Path) -> bool:
    """Whether uv has locked the project: its ``uv.lock`` is in the folder, or above it in the same repository (a uv workspace)."""
    for folder in (directory, *directory.parents):
        if (folder / "uv.lock").is_file():
            return True
        if (folder / ".git").exists():
            return False
    return False


def project_python(directory: Union[str, Path], environment: Optional[Mapping[str, str]] = None) -> list:
    """The words that start the Python of the project in *directory*, for ``-m`` or a script to follow.

    Where ChartBook is in the project's environment, it is the Python that is
    running. Else, in this order: uv's or pixi's, for a project one of them
    looks after; the project's ``.venv``; the environment the person has
    active; the first Python on ``PATH`` that is not ChartBook's own. With none
    of them it is the one that is running, which can at least say what it lacks.
    """
    environment = os.environ if environment is None else environment
    if not is_apart(directory, environment):
        return [sys.executable]
    here = Path(directory).resolve()
    path = for_a_script(environment, here).get("PATH", "")
    if _uv_lock_above(here) and shutil.which("uv", path=path):
        return [shutil.which("uv", path=path), "run", "--project", str(here), "python"]
    if (here / "pixi.toml").is_file() and shutil.which("pixi", path=path):
        return [shutil.which("pixi", path=path), "run", "--manifest-path", str(here / "pixi.toml"), "python"]
    for prefix in (here / ".venv", _active(environment)):
        found = _python_in(prefix) if prefix else None
        if found is not None:
            return [str(found)]
    ours = _bin(sys.prefix)
    # WindowsApps holds a "python" that only opens the Microsoft Store
    others = [entry for entry in path.split(os.pathsep) if entry and not _same(entry, ours) and "WindowsApps" not in entry]
    for name in ("python", "python3"):
        found = shutil.which(name, path=os.pathsep.join(others)) if others else None
        if found:
            return [found]
    return [sys.executable]
