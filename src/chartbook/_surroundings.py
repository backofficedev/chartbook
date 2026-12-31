"""Which environment ChartBook runs in, and which one a project's code runs in.

ChartBook may be installed in the project's own environment, or apart from
it: ``uv tool install``, ``pipx`` and ``uvx`` each give a command an
environment of its own. A project's code never runs in that one. It has
none of the project's packages, and may be of another Python.

So a script that ChartBook starts for a project gets a ``PATH`` on which
the project's own ``.venv`` is first, unless the person has chosen another
environment (:func:`for_the_project`), and ChartBook's own Python last, and :data:`TOOL_ENV_VAR`, which
names the ChartBook that runs it (:func:`for_a_script`). And where ChartBook
itself starts a Python for the project, for a test that backs a claim, it asks
:func:`project_python` which.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Mapping, Optional, Union


# What every script goes through is written with os.path, not Path: a test that says it is on Windows, to see the
# command a script is run by, could make no Path here
_WINDOWS = sys.platform == "win32"

#: The ``chartbook`` command of the ChartBook that is running, set for each script it runs, so that a
#: ``chartbook`` in the script can be the same one
TOOL_ENV_VAR = "CHARTBOOK_TOOL"

#: What an installer leaves at the top of an environment it made for one command
_RECEIPTS = ("uv-receipt.toml", "pipx_metadata.json")

#: Where uv keeps the environments of ``uvx``, inside its cache; there is no receipt in those
_UVX_FOLDER = re.compile(r"(archive|environments)-v\d+")


def _bin(prefix: Union[str, Path]) -> str:
    """The folder of an environment that holds its commands."""
    return os.path.join(prefix, "Scripts" if _WINDOWS else "bin")


def _commands_of(prefix: Union[str, Path]) -> list:
    """The folders an environment has on ``PATH`` once it is active, its Python's first.

    On Windows conda keeps the Python at the environment's top, with none in
    ``Scripts``, and its libraries' programs and DLLs in folders of their own.
    """
    python = _python_in(prefix) if _WINDOWS else None
    if python is None or _same(python.parent, _bin(prefix)):
        return [_bin(prefix)]
    if not os.path.isdir(os.path.join(prefix, "conda-meta")):
        return [str(python.parent), _bin(prefix)]
    libraries = (("Library", "mingw-w64", "bin"), ("Library", "usr", "bin"), ("Library", "bin"))
    return [str(python.parent), *(os.path.join(prefix, *folder) for folder in libraries), _bin(prefix), os.path.join(prefix, "bin")]


def _same(one: Union[str, Path, None], other: Union[str, Path, None]) -> bool:
    """Whether two folders are one, however each is written. A folder nobody named is no folder."""
    if not one or not other:
        return False
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


def _active(environment: Mapping[str, str]) -> list:
    """The environments the person has active: one of each kind can be, as after ``conda activate`` over a venv."""
    return [named for named in (_named(environment, name) for name in ("VIRTUAL_ENV", "CONDA_PREFIX")) if named]


def _named(environment: Mapping[str, str], variable: str) -> str:
    """The folder a variable names; empty where it names none.

    On Windows Git Bash writes ``/c/work/venv`` for ``C:\\work\\venv``, and
    hands a program the second, but for a path with a ``'`` or a bracket in it
    (``/c/Users/O'Brien/venv``), which stays as it was.
    """
    folder = environment.get(variable, "").strip()
    return f"{folder[1].upper()}:{folder[2:] or '/'}" if _WINDOWS and re.match(r"/[A-Za-z](/|$)", folder) else folder


def _made_for_the_command() -> bool:
    """Whether an installer made this environment for the ``chartbook`` command alone: ``uv tool``, pipx or ``uvx``."""
    if any(os.path.isfile(os.path.join(sys.prefix, receipt)) for receipt in _RECEIPTS):
        return True
    return any(_UVX_FOLDER.fullmatch(part) for part in re.split(r"[\\/]", sys.prefix))


def is_apart(directory: Union[str, Path], environment: Optional[Mapping[str, str]] = None) -> bool:
    """Whether ChartBook was installed by itself, outside the environment of the project in *directory*.

    Only an environment an installer made for the command says so. In any
    other, the Python beside ``chartbook`` may be the project's, however the
    person got there: a shared environment such as conda's base, or one
    used by its full path. A ``.venv`` in the folder proves nothing: it may be
    one that nobody uses.
    """
    environment = os.environ if environment is None else environment
    # sys.prefix, and never the interpreter's own path, which in a virtual environment is a link to the system's
    if any(_same(one, sys.prefix) for one in (os.path.join(directory, ".venv"), *_active(environment))):
        return False
    return _made_for_the_command()


def tool_command() -> Optional[str]:
    """The ``chartbook`` command of the environment that is running, or None where it has none (a source checkout run by module)."""
    command = os.path.join(_bin(sys.prefix), "chartbook.exe" if _WINDOWS else "chartbook")
    return command if os.path.isfile(command) else None


def _is_another_projects(prefix: str, directory: Union[str, Path]) -> bool:
    """Whether an environment is kept in the folder of a project that is not the one in *directory*: its ``.venv``, active since work was last done there."""
    folder = os.path.dirname(os.path.abspath(prefix))
    if os.path.basename(os.path.abspath(prefix)) != ".venv" or _same(folder, directory):
        return False
    if Path(directory).resolve().is_relative_to(Path(folder).resolve()):
        # One of a folder above it, as a uv workspace has: activated, it is this project's too, unless it has its own
        return _python_in(Path(directory) / ".venv") is not None
    return any(os.path.isfile(os.path.join(folder, name)) for name in ("chartbook.toml", "pyproject.toml"))


def _first_on_path(environment: Mapping[str, str]) -> Optional[str]:
    """The active environment whose Python is the ``python`` a shell finds; None where that is some other one's.

    A variable alone does not say that an environment is used. A terminal
    opened inside another one keeps ``VIRTUAL_ENV``, and its startup file
    may put conda's base first on ``PATH`` again.
    """
    name = "python.exe" if _WINDOWS else "python"
    for entry in environment.get("PATH", "").split(os.pathsep):
        # WindowsApps holds a "python" that only opens the Microsoft Store
        if not entry or _same(entry, _bin(sys.prefix)) or "WindowsApps" in entry or not os.path.isfile(os.path.join(entry, name)):
            continue
        # On Windows conda keeps its Python at the environment's top
        return next((one for one in _active(environment) if _same(entry, _bin(one)) or (_WINDOWS and _same(entry, one))), None)
    return None


def without_python(directory: Union[str, Path]) -> Optional[Path]:
    """The project's ``.venv`` where it has no Python any more, as after the one it was made from was removed; else None."""
    if not is_apart(directory):
        return None
    places = _environments_of(Path(directory).resolve())
    if any(_python_in(one) for one in places):
        return None
    return next((one for one in places if one.name == ".venv" and (one / "pyvenv.cfg").is_file()), None)


#: Where a line starts Python, or a tool that is a Python package's, by its bare name or its path
_STARTS_PYTHON = re.compile(
    r"(?:^|[;&|({`])[ \t]*(?:(?:then|do|else|if|while|until|time|exec|env|call|nohup)[ \t]+|\w+=(?:x|[^\s`(]*)[ \t]+)*"
    r"(?:[^\s;&|()`]*[\\/])?(?:python[\d.]*|doit|pytest|jupyter|ipython|jupytext|papermill|snakemake|make)(?:\.exe)?(?=$|[\s;&|)`])",
    re.MULTILINE | re.IGNORECASE,
)
#: One that brings an environment of its own, and makes a broken one again
_BRINGS_ITS_OWN = re.compile(r"(?:^|[\s;&|({@])(?:uv|pixi|poetry|pdm|hatch|conda|mamba|micromamba|pipenv)[ \t]+(?:run|sync|install)\b")
#: Commands of a shell and of other languages, none of which starts Python
_NO_PYTHON = frozenset(
    "rscript r stata stata-mp stata-se statamp-64 julia matlab octave sas node npm npx latexmk pdflatex xelatex lualatex tectonic bibtex biber duckdb "
    "docker git curl wget cd echo printf set export true false test [ [[ : mkdir cp mv rm rmdir ls cat touch ln pwd sleep date grep sed awk sort head "
    "tail tee wc find chmod tar zip unzip gzip gunzip exit wait trap fi done esac } ) for copy move del md rd rem rsync cmp diff".split()
)


def needs_a_python(script: str) -> bool:
    """Whether a script may use the Python environment it is run in, so that a project's broken one matters.

    It does where it starts Python by its name. Else one with ``uv run`` in
    it does not. Any other is taken to, as ``bash build.sh`` and ``just``
    may, unless each of its commands is known to be of something else: a
    build in the wrong Python writes data that looks right, and one that is
    refused for no reason says how to make the environment again.
    """
    whole = re.sub(r"[\\^]\r?\n", " ", script)  # a command that goes on in the next line
    whole = re.sub(r"'[^'\n]*'", "x", whole)
    whole = re.sub(r"(?m)(?:^|(?<=\s))(?:#|::).*$", "", whole)
    # Text in double quotes is no command, unless one is in it, or it is the path of one
    whole = re.sub(r'"((?:\\.|[^"\\\n])*)"', lambda text: text[1] if "$(" in text[1] or "`" in text[1] else re.split(r"[\\/]", text[1])[-1].split(" ")[0] or "x", whole)
    if _STARTS_PYTHON.search(whole):
        return True
    if makes_its_own(whole):
        return False
    for command in re.split(r"&&|\|\||[;|&\n]|\$\(|`", re.sub(r"\d*[<>]+&?\s*[^\s;&|]*|&>\s*\S+", " ", whole)):
        words = command.replace("(", " ").replace("{", " ").split()
        while words and (words[0] in ("then", "do", "else", "if", "elif", "while", "until", "time", "!", "call", "env") or re.match(r"@?\w+=", words[0])):
            words = words[1:]
        name = re.split(r"[\\/]", words[0].lstrip("@"))[-1].rstrip(")").lower().removesuffix(".exe") if words else ""
        if name and name not in _NO_PYTHON:
            return True
    return False


def makes_its_own(script: str) -> bool:
    """Whether a script has ``uv run`` or the like in it, which puts a broken environment right."""
    return _BRINGS_ITS_OWN.search(script) is not None


#: What names an environment, or a Python by its path: `.venv/bin/python x.py`, `source .venv/bin/activate && doit`
_NAMES_ITS_PYTHON = re.compile(r"\.venv\b|\bactivate\b|[\\/]python[\d.]*(?:\.exe)?(?![\w.\\/-])", re.IGNORECASE)


def names_its_python(script: str) -> bool:
    """Whether a script says itself which environment it runs in, so that the first on ``PATH`` is not the one it uses."""
    return _NAMES_ITS_PYTHON.search(script) is not None


def in_use(directory: Union[str, Path], environment: Mapping[str, str]) -> Optional[Path]:
    """The environment a script of the project runs in, where it is the project's own or one that was chosen; else None."""
    own, chosen = for_the_project(directory, environment)
    if chosen or own or not is_apart(directory, environment):
        return chosen or own
    # Its own is active: there is nothing to choose, and it is the one in use
    first = _first_on_path(environment)
    mine = next((one for one in _environments_of(Path(directory).resolve()) if one.name == ".venv" and _python_in(one)), None)
    return mine if mine is not None and _same(first, mine) else None


def for_the_project(directory: Union[str, Path], environment: Mapping[str, str]) -> tuple:
    """The project's own ``.venv`` and, where the person has chosen another environment, that one.

    ChartBook installed by itself is typed in any shell, and the project's
    environment is often not active there: ``python`` was then not found, or
    was that of conda's base, or of the project worked on last, whose
    environment built this one without a word. So the project's scripts run
    in its own ``.venv``, as :func:`project_python` runs its tests. One that
    is active, whose Python ``python`` is, and that is neither conda's base
    nor another project's ``.venv`` was chosen, and stays.

    :returns: ``(the .venv, the one chosen in its place)``; None for the
        first where there is none, where it is in use already, or where
        ChartBook was not installed by itself; None for the second where
        none was chosen.
    """
    if not is_apart(directory, environment):
        return None, None
    own = next((one for one in _environments_of(Path(directory).resolve()) if one.name == ".venv" and _python_in(one)), None)
    first = _first_on_path(environment)
    if own is not None and _same(first, own):
        return None, None
    base = environment.get("CONDA_DEFAULT_ENV") == "base" and first == _named(environment, "CONDA_PREFIX")
    return own, None if first is None or base or _is_another_projects(first, directory) else first


def left_unused(directory: Union[str, Path], environment: Mapping[str, str]) -> Optional[tuple]:
    """The project's own ``.venv`` and the Python its scripts run with, where that is another's because ChartBook was not installed by itself.

    ``pip install chartbook-cli`` in conda's base: the Python beside
    ``chartbook`` may be the one the build means (:func:`is_apart`), so it
    is used, and nothing said that the project's packages were not.
    """
    folder = Path(directory).resolve()
    own = folder / ".venv"
    if is_apart(directory, environment) or _python_in(own) is None or _same(own, sys.prefix):
        return None
    python = shutil.which("python", path=environment.get("PATH"))
    # On Windows conda keeps its Python at the environment's top
    if python is None or any(_same(os.path.dirname(python), one) for one in (_bin(own), own)) or _is_laid_over(python, own):
        return None
    return own, Path(python)


def _is_laid_over(python: str, prefix: Path) -> bool:
    """Whether a Python is of an environment that has all the packages of *prefix* too: ``uv run --with`` makes one over the project's ``.venv``."""
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(python)), "pyvenv.cfg"), encoding="utf-8", errors="replace") as file:
            lines = [line.partition("=") for line in file]
    except OSError:
        return False
    return any(name.strip() == "extends-environment" and _same(value.strip(), prefix) for name, _, value in lines)


def for_a_script(environment: Mapping[str, str], directory: Union[str, Path]) -> dict:
    """The environment variables for a script of the project in *directory*, from those of this process.

    ``uvx`` puts its environment's commands first on ``PATH``, so a build
    of ``python src/build.py`` ran in ChartBook's Python. They go last here,
    and are not taken out: a project with no ChartBook of its own still
    finds ``chartbook`` there. Only the commands of an environment made for
    ``chartbook`` alone are moved: in any other, conda's base say, the Python
    beside ``chartbook`` may be the one the build means.

    The project's own ``.venv`` is made active, where it is to be
    (:func:`for_the_project`).
    """
    given = dict(environment)
    command = tool_command()
    if command is not None:
        given[TOOL_ENV_VAR] = command
    else:
        # One this process was given names another ChartBook than the one that is running
        given.pop(TOOL_ENV_VAR, None)
    if given.get("PATH") and is_apart(directory, given):
        ours = _bin(sys.prefix)
        entries = given["PATH"].split(os.pathsep)
        rest = [entry for entry in entries if not _same(entry, ours)]
        if len(rest) < len(entries):
            given["PATH"] = os.pathsep.join([*rest, ours])
    own, chosen = for_the_project(directory, given)
    if own is not None and chosen is None:
        # What its `activate` does
        given["PATH"] = os.pathsep.join([*_commands_of(own), *([given["PATH"]] if given.get("PATH") else [])])
        given["VIRTUAL_ENV"] = str(own)
        given.pop("PYTHONHOME", None)
    return given


def _python_in(prefix: Union[str, Path]) -> Optional[Path]:
    """The interpreter of an environment; on Windows conda keeps its own at the top."""
    names = ("Scripts/python.exe", "python.exe") if _WINDOWS else ("bin/python", "bin/python3")
    return next((Path(prefix) / name for name in names if (Path(prefix) / name).is_file()), None)


def _environments_of(directory: Path) -> list:
    """Where the project in *directory* may keep an environment: its own folder, then those above it, to the top of its repository.

    One above it (a uv workspace has a single ``.venv``, at its root) counts
    only where that folder is trusted to run: starting its Python runs what
    is there.
    """
    from chartbook import config

    found = []
    for folder in (directory, *directory.parents):
        if folder == directory or config.trust_of(folder) == "run":
            found += [folder / ".venv", folder / ".pixi" / "envs" / "default"]
        if (folder / ".git").exists():
            return found
    return found[:2]  # in no repository: nothing says how far up the project goes


def no_client_said(directory: Union[str, Path], environment: Mapping[str, str]) -> str:
    """Of a script that failed: that the environment it ran in lacks the ``chartbook`` package, where the project's code imports it; else empty.

    The command works, being installed by itself, and the script said
    only "No module named 'chartbook'".
    """
    folder = Path(directory)
    imports = re.compile(rb"^[ \t]*(?:from|import)[ \t]+chartbook\b", re.MULTILINE)
    try:
        code = [*folder.glob("*.py"), *(folder / "src").glob("**/*.py")][:500]
        if not any(imports.search(one.read_bytes()) for one in code):
            return ""
        python = shutil.which("python", path=for_a_script(environment, directory).get("PATH"))
        if python is None or _same(os.path.dirname(python), _bin(sys.prefix)):
            return ""
        asked = subprocess.run(
            [python, "-c", "import importlib.util as u; print(u.find_spec('chartbook') is None)"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, cwd=os.path.dirname(python),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if asked.stdout.strip() != "True":
        return ""
    return (
        f". If it stopped at \"No module named 'chartbook'\", that package is missing from the environment it ran in, {python}.\n"
        f"Install: {add_it(directory, python)}"
    )


def add_it(directory: Union[str, Path], python: Union[str, Path]) -> str:
    """The line that puts the ``chartbook`` package where a project's code runs: in its uv project, or in the environment of that Python."""
    from chartbook._installs import line_in, uv_project

    own, there = os.path.join(directory, ".venv"), os.path.dirname(python)
    if uv_project(own):
        return line_in(own)
    return line_in(os.path.dirname(there) if os.path.basename(there) in ("bin", "Scripts") else there)


def client_version(prefix: Union[str, Path], package: str = "chartbook") -> Optional[str]:
    """The version of the ``chartbook`` package in an environment, or of the tool's, told by its files; None where it has none, or two."""
    here, begins = Path(prefix), package.replace("-", "_") + "-"
    found = [*here.glob(f"lib/python*/site-packages/{begins}*.dist-info"), *here.glob(f"Lib/site-packages/{begins}*.dist-info")]
    return found[0].name[len(begins):-len(".dist-info")] if len(found) == 1 else None


def locked_clients(prefix: Union[str, Path]) -> list:
    """The versions of ``chartbook`` in the ``uv.lock`` beside an environment, which ``uv run`` puts there: one, but for a project that has forks; none where it says none."""
    from chartbook import tomlfile

    try:
        packages = tomlfile.read(os.path.join(os.path.dirname(os.path.abspath(prefix)), "uv.lock"))["package"]
        return [one["version"] for one in packages if one["name"] == "chartbook"]
    except (OSError, ValueError, TypeError, KeyError):
        return []


def passed_over(directory: Union[str, Path]) -> Optional[Path]:
    """The folder above *directory* whose environment would be the project's, were that folder trusted to run; None where there is none."""
    from chartbook import config

    directory = Path(directory).resolve()
    folders = [directory, *directory.parents]
    top = next((n for n, folder in enumerate(folders) if (folder / ".git").exists()), 0)
    for folder in folders[1:top + 1]:
        kept = (folder / ".venv", folder / ".pixi" / "envs" / "default")
        if any(_python_in(one) for one in kept) and config.trust_of(folder) != "run":
            return folder
    return None


def python_to_type() -> str:
    """The Python to name in a line for a person to type, for a module of Python's own library (``http.server``).

    ``python`` is not there on many Macs and Linux machines, or is Python 2,
    and on Windows it may be one that only opens the Microsoft Store. Where
    no name on the ``PATH`` is a Python 3, uv has one if it is there, and
    this ChartBook has its own.
    """
    from chartbook.missing import _quoted

    for name in ("python", "py") if _WINDOWS else ("python", "python3"):
        found = shutil.which(name)
        if found is None or _WINDOWS and "WindowsApps" in found:
            continue
        # A `python` that does not lead to a python3 may be any version, and then there is a python3 to name
        if _WINDOWS or name == "python3" or os.path.basename(os.path.realpath(found)).startswith("python3"):
            return name
    return "uv run --no-project python" if shutil.which("uv") else _quoted(sys.executable)


def project_python(directory: Union[str, Path], module: str, environment: Optional[Mapping[str, str]] = None) -> str:
    """The Python to run *module* in, for the project in *directory*.

    It is the one that is running, unless ChartBook was installed by itself
    (:func:`is_apart`): elsewhere, a test that passed in some other
    environment would say nothing of the one the builds use. Where it was, it
    is, in this order, that of the project's own environment (``.venv``, or
    pixi's), of the one the person has active, and, where there is neither,
    the one that is running if it has the module (``uv tool install chartbook
    --with pytest``), else the first on ``PATH``. Conda's base is active in
    every shell of many computers, which says nothing of this project: it
    comes after the one that is running.

    An interpreter, never ``uv run``: that would lock the project, install
    into it or fetch from the network, where all that was asked for is a
    test; and a test stopped for its time would go on, since what is stopped
    is uv.
    """
    environment = os.environ if environment is None else environment
    has_it = importlib.util.find_spec(module) is not None
    if not is_apart(directory, environment):
        return sys.executable
    active = _active(environment)
    if has_it and environment.get("CONDA_DEFAULT_ENV") == "base":
        active = [one for one in active if one != _named(environment, "CONDA_PREFIX")]
    for prefix in (*_environments_of(Path(directory).resolve()), *active):
        found = _python_in(prefix)
        if found is not None:
            return str(found)
    if has_it:
        return sys.executable
    ours = _bin(sys.prefix)
    # Made absolute, since the module is run from the project's folder. WindowsApps holds a "python" that only
    # opens the Microsoft Store
    others = [
        os.path.abspath(entry) for entry in environment.get("PATH", "").split(os.pathsep)
        if entry and not _same(entry, ours) and "WindowsApps" not in entry
    ]
    for name in ("python", "python3") if others else ():
        found = shutil.which(name, path=os.pathsep.join(others))
        if found:
            return found
    return sys.executable
