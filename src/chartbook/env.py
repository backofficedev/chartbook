"""Load project configurations from .env files or from the command line.

Provides easy access to paths and credentials used in the project.
Meant to be used as an imported module.

For information about the rationale behind decouple and this module,
see https://pypi.org/project/python-decouple/

Note that decouple mentions that it will help to ensure that
the project has "only one configuration module to rule all your instances."
This is achieved by putting all the configuration into the `.env` file.
You can have different sets of variables for difference instances,
such as `.env.development` or `.env.production`. You would only
need to copy over the settings from one into `.env` to switch
over to the other configuration, for example.


Example
-------
```python
import chartbook

# Get project root (cached)
BASE_DIR = chartbook.env.get_project_root()

# Compose paths
DATA_DIR = BASE_DIR / "_data"
prices = DATA_DIR / "raw" / "prices.parquet"

# Read from the project's .env, the environment or the command line
username = chartbook.env.get("WRDS_USERNAME")
api_key = chartbook.env.get("FRED_API_KEY")
```

You can also run scripts with command line overrides:

```bash
python myexample.py --DATA_DIR=/path/to/data
# Output: /path/to/data
```

or with environment variables:

```bash
export DATA_DIR=/path/to/other
python myexample.py
# Output: /path/to/other
```

"""

from __future__ import annotations

import contextlib
import os
import re
import sys
import urllib.parse
from pathlib import Path
from platform import system
from typing import TYPE_CHECKING, Mapping, NamedTuple, Sequence

from decouple import Config, RepositoryEmpty, RepositoryEnv, UndefinedValueError, strtobool, undefined

from chartbook import jsonfile
from chartbook.config import ASKED_BY_ENV_VAR
from chartbook.errors import EnvFileError, ProjectRootNotFoundError

if TYPE_CHECKING:
    from typing import Any

# Default markers to search for when finding project root
DEFAULT_MARKERS: tuple[str, ...] = (
    ".git",
    "pyproject.toml",
    ".env",
    ".env.example",
    "requirements.txt",
)

# Cache for project root lookups
_project_root_cache: dict[tuple[Path, tuple[str, ...]], Path] = {}


def get_project_root(
    start: str | Path | None = None,
    markers: Sequence[str] | None = None,
    max_levels: int = 10,
    use_cache: bool = True,
) -> Path:
    """Find the project root directory by searching for marker files.

    The function determines the project root directory based on the following
    order of precedence:

    1. Checks for the `BASE_DIR` environment variable. If set, its value is
       returned as the project root path.
    2. If `BASE_DIR` is not set, it searches upwards from the start directory
       (or current working directory) for marker files/directories.
    3. The first directory containing any marker is returned as the project root.

    :param start: Directory to start searching from. Defaults to Path.cwd().
    :type start: str or Path, optional
    :param markers: Marker files/directories to search for, in priority order.
        Defaults to: (".git", "pyproject.toml", ".env", ".env.example", "requirements.txt")
    :type markers: Sequence[str], optional
    :param max_levels: Maximum number of parent directories to search. Default 10.
    :type max_levels: int
    :param use_cache: Whether to cache the result. Default True. The cache key is based on
        the resolved start path and markers tuple.
    :type use_cache: bool
    :returns: Absolute path to the project root.
    :rtype: Path
    :raises ProjectRootNotFoundError: If no marker is found within max_levels.

    Examples
    --------

    ```python
    import chartbook
    BASE_DIR = chartbook.env.get_project_root()
    DATA_DIR = BASE_DIR / "_data"

    # Custom search from a specific directory
    root = chartbook.env.get_project_root(
        start="/some/nested/path",
        markers=["Cargo.toml", "pyproject.toml"],
        max_levels=5
    )
    ```
    """
    # 1. Check for BASE_DIR environment variable (highest priority)
    base_dir_env = os.environ.get("BASE_DIR")
    if base_dir_env:
        return Path(base_dir_env).resolve()

    # Resolve start directory
    if start is None:
        start_path = Path.cwd().resolve()
    else:
        start_path = Path(start).resolve()

    # Use default markers if not provided
    if markers is None:
        markers_tuple = DEFAULT_MARKERS
    else:
        markers_tuple = tuple(markers)

    # Check cache
    cache_key = (start_path, markers_tuple)
    if use_cache and cache_key in _project_root_cache:
        return _project_root_cache[cache_key]

    # 2. Search upwards for markers
    current_dir = start_path
    levels_searched = 0

    while levels_searched < max_levels:
        for marker in markers_tuple:
            marker_path = current_dir / marker
            if marker_path.exists():
                # Found a marker - cache and return
                result = current_dir.resolve()
                if use_cache:
                    _project_root_cache[cache_key] = result
                return result

        # Move to parent directory
        parent_dir = current_dir.parent

        # Check if we have reached the filesystem root
        if parent_dir == current_dir:
            break

        current_dir = parent_dir
        levels_searched += 1

    # No marker found - raise error
    raise ProjectRootNotFoundError(
        start_path=start_path,
        markers=markers_tuple,
        max_levels=max_levels,
    )


def clear_cache() -> None:
    """Clear the cached project root lookups.

    Call this function if you need to force a fresh lookup, for example
    after changing directories or modifying marker files.
    """
    _project_root_cache.clear()


def get_os_type() -> str:
    """Get the operating system type.

    :returns: "nix" for Unix-like systems (macOS, Linux), "windows" for Windows,
        or "unknown" for unrecognized systems.
    :rtype: str

    Examples
    --------

    ```python
    import chartbook
    os_type = chartbook.env.get_os_type()
    if os_type == "nix":
        cmd = "ls"
    else:
        cmd = "dir"
    ```
    """
    os_name = system()
    if os_name == "Windows":
        return "windows"
    elif os_name in ("Darwin", "Linux"):
        return "nix"
    else:
        return "unknown"


def _find_all_caps_cli_vars(argv: list[str] | None = None) -> dict[str, str]:
    """Find all command line arguments that are all caps.

    Find all command line arguments that are all caps and defined
    with a long option, for example, --DATA_DIR or --MANUAL_DATA_DIR.
    When that option is found, the value of the option is returned.

    :param argv: List of command line arguments. Defaults to sys.argv.
    :type argv: list[str], optional
    :returns: Dictionary mapping variable names to their values.
    :rtype: dict[str, str]

    For example, if the command line is:
    ```
    python script.py --DATA_DIR=/path/to/data --MANUAL_DATA_DIR=/path/to/manual_data
    ```
    Then the function will return:
    ```
    {'DATA_DIR': '/path/to/data', 'MANUAL_DATA_DIR': '/path/to/manual_data'}
    ```
    """
    if argv is None:
        argv = sys.argv
    result = {}
    i = 0
    while i < len(argv):
        arg = argv[i]
        # Handle --VAR=value format
        if arg.startswith("--") and "=" in arg and arg[2:].split("=")[0].isupper():
            var_name, value = arg[2:].split("=", 1)
            result[var_name] = value
        # Handle --VAR value format (where value is the next argument)
        elif arg.startswith("--") and arg[2:].isupper() and i + 1 < len(argv):
            var_name = arg[2:]
            value = argv[i + 1]
            # Only use this value if it doesn't look like another option
            if not value.startswith("--"):
                result[var_name] = value
                i += 1  # Skip the next argument since we used it as a value
        i += 1
    return result


class ValueNotFoundError(UndefinedValueError):
    """Raised where :func:`get` finds a name nowhere: it says which ``.env`` files were read, or where to make one.

    It is one of python-decouple's ``UndefinedValueError``, so code that
    catches that catches this.

    Attributes:
        name: The name asked for.
        files: The ``.env`` files that were read.
        folder: Where a ``.env`` would be read, if there is none.
        not_taken: The ``.env`` of the main checkout that has the name with a path there, which a worktree does not take.
        dependency: Whether it was asked for in the build of a git dependency: the files are then those of the project that depends on it.
    """

    def __init__(self, name: str, files: Sequence[Path], folder: Path, not_taken: Path | None = None, dependency: bool = False):
        self.name = name
        self.files = list(files)
        self.folder = folder
        self.not_taken = not_taken
        self.dependency = dependency
        mine = folder / ".env"
        if not_taken is not None and dependency:
            where = (
                f". {not_taken} has it, as a folder of that project, and the build of a dependency takes none: it would write there. "
                f"Set it in the environment, to one for this build:"
            )
        elif not_taken is not None:
            where = (
                f". {not_taken} has it, as a path in the main checkout, and a worktree takes none: what is built here would be written there. "
                f"Give this worktree its own in {mine}, with the line:"
            )
        elif not files and os.path.lexists(mine):
            where = f", and {mine} is no file that can be read. Make it one, with the line:"
        elif not files:
            where = f", and {'the project that depends on this one' if dependency else 'this project'} has no .env file. Make {mine}, with the line:"
        elif len(files) == 1:
            where = f", nor in {files[0]}. Add a line to that file:"
        else:
            where = ", nor in any of these files:\n" + "\n".join(f"  {one}" for one in files) + "\nAdd a line to one of them:"
        super().__init__(f"{name} not found. It is not in the environment{where}\n  {name}=...")


def _nearest(folders: Sequence[Path], *marks: str) -> Path | None:
    """The first of *folders* that has one of the files or folders *marks* in it."""
    return next((one for one in folders if any(os.path.exists(one / mark) for mark in marks)), None)


def _folders_of_the_project(folder: Path) -> tuple[list[Path], Path | None]:
    """The folders of the project *folder* is in, nearest first: it, and those above it up to the project's top. With them, the one to put a ``.env`` in; None where *folder* is in no project, and so alone.

    The top is the folder git keeps. Where git keeps none, it is what
    :func:`get_project_root` finds above the ``chartbook.toml``: several
    pipelines in a folder may share one ``.env``. A home folder is no
    project's top for a ``.git`` or ``.env`` of its own (dotfiles are kept
    so), but only where the ``chartbook.toml`` or ``pyproject.toml`` is in it.
    """
    above = [folder, *folder.parents]
    try:
        home = Path.home().resolve()
    except (OSError, RuntimeError):
        home = None
    if home in above and _nearest(above, "chartbook.toml", "pyproject.toml") != home:
        above = above[: above.index(home)] or [home]
    declared = _nearest(above, "chartbook.toml")
    top = _nearest(above, ".git")
    if top is None:
        try:
            top = get_project_root(declared.parent if declared is not None else folder, use_cache=False)
        except ProjectRootNotFoundError:
            top = None
        top = top if top in above else declared
        if top is None:
            return [folder], None
    folders = above[: above.index(top) + 1]
    return folders, declared if declared in folders else top


def _main_checkout(folder: Path) -> tuple[Path, Path] | None:
    """The top of the git worktree *folder* is in, and the main checkout of the same repository; None where it is in no worktree.

    A worktree's ``.git`` is a file that names a folder of the repository's.
    There, ``commondir`` says where the ``.git`` of the main checkout is, and
    ``gitdir`` names the worktree: another one, where the folders have moved
    since and this is of another repository, so nothing is read from there.
    """
    top = _nearest([folder, *folder.parents], ".git")
    if top is None or not os.path.isfile(top / ".git"):
        return None
    try:
        said = (top / ".git").read_text(encoding="utf-8").strip()
        if not said.startswith("gitdir:"):
            return None
        kept = top / said[len("gitdir:"):].strip()
        if not os.path.samefile(kept / (kept / "gitdir").read_text(encoding="utf-8").strip(), top / ".git"):
            return None
        common = (kept / (kept / "commondir").read_text(encoding="utf-8").strip()).resolve()
    except (OSError, ValueError, RuntimeError):
        return None  # a submodule, which has no `commondir`, or a worktree whose repository is gone
    return (top, common.parent) if common.name == ".git" else None


def _is_in(path: Path, folder: Path) -> bool:
    """Whether *path*, whether or not it is there yet, is *folder* or in it, by the folders themselves: a link, or a name in other capitals, is the same one."""
    for one in (path, *path.parents):
        with contextlib.suppress(OSError):
            if os.path.samefile(one, folder):
                return True
    return False


#: Where a path may begin in a value that is more than a path: file:///data/x, duckdb:////data/x.db, --out=/data/x, /a:/b
_A_PATH_BEGINS = re.compile(r"(?:(?<![^\s:=;,|\"'(\[{])(?:~|[\\/])|(?<![A-Za-z0-9])[A-Za-z]:[\\/])")


def _leads_to(value: str, theirs: Sequence[Path], mine: Path, bases: Sequence[Path]) -> bool:
    """Whether a value names a folder or file in one of *theirs* (the main checkout) that is not in *mine* (the worktree), which may be a folder in it. *bases*: what a relative path may be read from."""
    value = os.path.expandvars(value)
    paths = [value] if re.match(r"\.\.?(?:[\\/]|$)", value) or re.search(r"[\\/]\.\.(?:[\\/]|$)", value) else []
    for text in {value, urllib.parse.unquote(value)}:
        for begins in _A_PATH_BEGINS.finditer(text):
            rest = text[begins.start():]
            paths += [rest, re.split(r"[\s;,|\"')\]}]|(?<!^[A-Za-z]):", rest)[0]]
    for path in paths:
        with contextlib.suppress(OSError, ValueError, RuntimeError):  # no path after all
            for base in bases:
                resolved = (base / Path(path).expanduser()).resolve()
                if any(_is_in(resolved, one) for one in theirs) and not _is_in(resolved, mine):
                    return True
    return False


def _folder_of_the_script() -> Path | None:
    """The folder of the script Python was started with; None for a command that is installed (``doit``, ``chartbook``, ``python -m ...``) and for no file."""
    try:
        script = Path(sys.argv[0]).resolve() if sys.argv and sys.argv[0] else None
        if script is None or not script.is_file():
            return None
        commands = {(Path(one) / name).resolve() for one in (sys.prefix, sys.base_prefix) for name in ("bin", "Scripts")}
        python_s_own = Path(os.__file__).resolve().parent
    except (OSError, RuntimeError, ValueError):
        return None
    if script.parent in commands or not {"site-packages", "dist-packages"}.isdisjoint(script.parts):
        return None
    if any(one in (python_s_own, Path(__file__).resolve().parent) or os.path.exists(one / "pyvenv.cfg") for one in script.parents):
        return None
    return script.parent


class _Shared(NamedTuple):
    """What holds for a ``.env`` that is not the running code's own: no path of *theirs* is taken from it."""

    #: The folder that the code may write in: the worktree, or ChartBook's copy of a git dependency
    mine: Path
    theirs: tuple[Path, ...]
    #: The names that say where that project is, and keeps things
    names: tuple[str, ...] = ("BASE_DIR",)


def _with_the_main_checkout(folders: Sequence[Path]) -> tuple[list[Path], tuple[Path, Path] | None]:
    """*folders* of a project, and after them the same ones in the main checkout where they are in a git worktree; with the worktree's top and that checkout."""
    worktree = _main_checkout(folders[0]) if folders else None
    if worktree is None:
        return list(folders), None
    top, main = worktree
    same = [main / one.relative_to(top) for one in folders if one == top or top in one.parents]
    theirs = set(_folders_of_the_project(same[0])[0]) if same else set()
    return [*folders, *(one for one in same if one in theirs)], worktree


def _asked_by(here: Path, script: Path | None) -> tuple[Path, Path] | None:
    """In the build of a git dependency that ChartBook started: its copy, and the project that depends on it. None in any other, whatever the environment says."""
    try:
        copy, project = (Path(one).resolve() for one in jsonfile.loads(os.environ.get(ASKED_BY_ENV_VAR, "").strip() or "[]"))
    except (TypeError, ValueError, OSError, RuntimeError):
        return None
    return (copy, project) if any(one is not None and _is_in(one, copy) for one in (here, script)) else None


def _where_env_may_be() -> tuple[dict[Path, _Shared | None], Path, bool]:
    """The folders a ``.env`` is looked for in, in the order :func:`get` gives; the one to put it in where there is none; and whether this is the build of a git dependency.

    With each folder of a git worktree, and with the same one in the main
    checkout, goes what is not taken from a file of the latter.

    A folder above the project's top is another project's, or a home folder
    with keys of its own, and one above ChartBook's installation says nothing
    of the project that asks: a value found there would be used, and nothing
    would say so.
    """
    here = Path.cwd().resolve()
    script = _folder_of_the_script()
    asked_by = _asked_by(here, script)
    looked: dict[Path, _Shared | None] = {}
    if asked_by is not None:
        copy, project = asked_by
        folders, put_in = _folders_of_the_project(project)
        theirs, worktree = _with_the_main_checkout(folders)
        # Its folders are for its own data: a build of another project's that took its DATA_DIR would write there
        shared = _Shared(copy, (folders[-1], *(worktree or ())), ("BASE_DIR", "DATA_DIR", "MANUAL_DATA_DIR", "OUTPUT_DIR"))
        own = [one for start in (here, script) if start is not None for one in (start, *start.parents) if one == copy or copy in one.parents]
        return dict.fromkeys([*own, *theirs], shared), put_in or project, True
    said = os.environ.get("BASE_DIR")
    if said:
        put_in = Path(said).resolve()
        above = [here, *here.parents]
        projects = [above[: above.index(put_in) + 1]] if put_in in above else [[here], [put_in]]
    else:
        folders, put_in = _folders_of_the_project(here)
        projects = [folders]
        if script is not None:
            folders, the_script_s = _folders_of_the_project(script)
            projects.append(folders)
            put_in = the_script_s or put_in
    for project in projects:
        folders, worktree = _with_the_main_checkout(project)
        shared = _Shared(worktree[0], (worktree[1],)) if worktree is not None else None
        for one in folders:
            looked.setdefault(one, shared)
    return looked, put_in or here, False


class _EnvFiles(RepositoryEmpty):
    """The ``.env`` files there are in the folders *looked* in, the first of them first, as python-decouple asks for values."""

    def __init__(self, looked: Mapping[Path, _Shared | None], put_in: Path, dependency: bool = False):
        self.put_in = put_in
        self.dependency = dependency
        self.read: list[tuple[Path, dict[str, str] | Exception]] = []
        #: The names whose value would lead a worktree to the main checkout, or a dependency's build to the project, with the file that has each
        self.not_taken: dict[str, Path] = {}
        for folder, shared in looked.items():
            path = folder / ".env"
            if not os.path.isfile(path):
                continue
            try:
                # "utf-8-sig" reads past a byte-order mark at the file's start, which an editor on Windows may write
                values = RepositoryEnv(str(path), encoding="utf-8-sig").data
            except (UnicodeError, OSError) as error:
                # Read as this module is imported, which every command does: a file that is not UTF-8 text
                # (PowerShell 5.1's `>` writes UTF-16) stops nothing that asks it for nothing. It is said where
                # a value is first asked for
                self.read.append((path, error))
                continue
            if shared is not None and not _is_in(path.resolve(), shared.mine):  # a link in the worktree to the main one is that one
                here = Path.cwd().resolve()
                within = [one for one in here.parents if one == shared.mine or shared.mine in one.parents]
                bases = list(dict.fromkeys([*([] if dependency else [put_in]), here, *within, shared.mine]))
                for name in [name for name, value in values.items() if name in shared.names or _leads_to(value, shared.theirs, shared.mine, bases)]:
                    del values[name]
                    self.not_taken.setdefault(name, path)
            self.read.append((path, values))

    def _that_has(self, name: str) -> dict[str, str] | None:
        for path, values in self.read:
            if isinstance(values, Exception):
                raise EnvFileError(path, values)
            if name in values:
                return values
        return None

    def not_found(self, name: str) -> ValueNotFoundError:
        """What to raise for a name that is nowhere. In a dependency's build, no file of ChartBook's copy of it: the next commit has another."""
        files = [path for path, _ in self.read]
        if self.dependency:
            copy = _asked_by(Path.cwd().resolve(), _folder_of_the_script())
            files = [path for path in files if copy is None or copy[0] not in path.parents]
        return ValueNotFoundError(name, files, self.put_in, self.not_taken.get(name), self.dependency)

    def __contains__(self, name: str) -> bool:
        return self._that_has(name) is not None

    def __getitem__(self, name: str) -> str:
        values = self._that_has(name)
        if values is None:
            raise KeyError(name)
        return values[name]


def _load_config() -> Config:
    """The environment, and then the project's ``.env`` files.

    python-decouple's own ``config`` is not used: with no ``.env`` named to
    it, it looks in the folders above the file that asks, which is this
    one, and so in those above ChartBook's installation.

    :returns: A decouple Config object.
    :rtype: Config
    """
    return Config(repository=_EnvFiles(*_where_env_may_be()))


def _if_relative_make_abs(path: str | Path, base_dir: Path) -> Path:
    """If a relative path is given, make it absolute relative to base_dir.

    :param path: The path to potentially convert.
    :type path: str or Path
    :param base_dir: The base directory for relative paths.
    :type base_dir: Path
    :returns: The absolute path.
    :rtype: Path
    """
    path = Path(path)
    if path.is_absolute():
        return path.resolve()
    return (base_dir / path).resolve()


def _get_os() -> str:
    """Get the operating system type.

    :returns: "windows", "nix", or "unknown".
    :rtype: str
    """
    os_name = system()
    if os_name == "Windows":
        return "windows"
    elif os_name in ("Darwin", "Linux"):
        return "nix"
    else:
        return "unknown"


########################################################
## Define defaults (loaded at module import time)
########################################################
_cli_vars = _find_all_caps_cli_vars()
_decouple_config = _load_config()


def _build_defaults() -> dict[str, Any]:
    """Build the defaults dictionary.

    :returns: A dictionary of default configuration values.
    :rtype: dict[str, Any]
    """
    defaults: dict[str, Any] = {}

    # OS type
    if "OS_TYPE" in _cli_vars:
        defaults["OS_TYPE"] = _cli_vars["OS_TYPE"]
    else:
        defaults["OS_TYPE"] = _get_os()

    # Absolute path to root directory of the project
    if "BASE_DIR" in _cli_vars:
        defaults["BASE_DIR"] = Path(_cli_vars["BASE_DIR"]).resolve()
    else:
        try:
            defaults["BASE_DIR"] = get_project_root()
        except ProjectRootNotFoundError:
            defaults["BASE_DIR"] = Path.cwd().resolve()

    # User name
    if defaults["OS_TYPE"] == "windows":
        userprofile = os.environ.get("USERPROFILE", "")
        defaults["USER"] = Path(userprofile).name if userprofile else ""
    elif defaults["OS_TYPE"] == "nix":
        try:
            defaults["USER"] = _decouple_config("USER", default="")
        except EnvFileError:
            # Asked as the module is imported: the file is said when a value is asked of it by name
            defaults["USER"] = os.environ.get("USER", "")
    else:
        defaults["USER"] = ""

    # File paths
    base_dir = defaults["BASE_DIR"]
    defaults["DATA_DIR"] = _if_relative_make_abs(Path("_data"), base_dir)
    defaults["MANUAL_DATA_DIR"] = _if_relative_make_abs(Path("data_manual"), base_dir)
    defaults["OUTPUT_DIR"] = _if_relative_make_abs(Path("_output"), base_dir)

    return defaults


_defaults = _build_defaults()


def _cast_bool(value: Any) -> bool:
    """Cast the way python-decouple casts ``bool``.

    ``decouple.config`` is an ``AutoConfig``. That object has no
    ``_cast_boolean``; only a ``Config`` built from a ``.env`` file does.
    ``false``, ``no``, ``off``, and ``0`` are false. An empty string is false.
    """
    if isinstance(value, bool):
        return value
    text = str(value)
    if text == "":
        return False
    return bool(strtobool(text))


def get(
    var_name: str,
    default: Any = undefined,
    cast: Any = undefined,
    convert_dir_vars_to_abs_path: bool = True,
) -> Any:
    """Get a configuration variable from CLI args, environment, or defaults.

    The definition of variables follows an order of precedence:
    1. Command line arguments (e.g., --DATA_DIR=/path/to/data)
    2. Environment variables
    3. The project's ``.env`` files, in the order below
    4. Module defaults
    5. Provided default value
    6. Error if not found, which names the ``.env`` files read, or the one to make

    A ``.env`` is looked for in these folders, and the first that has the name gives it:

    1. The working directory, and those above it up to the project's top:
       the folder git keeps, or that of the ``chartbook.toml`` where git
       keeps none. Pipelines side by side in a folder without git may share
       the ``.env`` of that folder
    2. In a git worktree, the same folders in the repository's main checkout.
       From there no ``BASE_DIR`` is taken and no path in the main checkout,
       so that a build in the worktree writes in the worktree
    3. The same two for the project of the script that runs, where that is
       another: ``python ../rates/src/pull.py``

    In the build of a git dependency that ``chartbook run`` starts, it is
    the dependency's own ``.env``, and then those of the project that
    depends on it: its keys, and no folder of that project's.

    With ``BASE_DIR`` set, that folder is the project's top, and the third is
    not looked at. No ``.env`` is read above a project's top, above ChartBook's
    installation, or in the home folder, unless that is the project or the
    folder you are in.

    :param var_name: The name of the variable to retrieve.
    :type var_name: str
    :param default: Default value if the variable is not found anywhere.
    :type default: Any
    :param cast: A callable to cast/convert the value (e.g., int, bool).
    :type cast: Any
    :param convert_dir_vars_to_abs_path: If True and "DIR" is in var_name, convert relative paths to absolute.
    :type convert_dir_vars_to_abs_path: bool
    :returns: The configuration value.
    :rtype: Any
    :raises ValueNotFoundError: If it is found nowhere and there is no *default*.
    :raises EnvFileError: If a ``.env`` that would be read is not UTF-8 text.

    Examples
    --------

    ```python
    import chartbook
    username = chartbook.env.get("WRDS_USERNAME")
    port = chartbook.env.get("PORT", default=8080, cast=int)
    ```

    """
    base_dir = _defaults.get("BASE_DIR", Path.cwd())

    def _cast_value(raw_value):
        if cast is undefined:
            return raw_value
        if cast is bool:
            return _cast_bool(raw_value)
        return cast(raw_value)

    def _finalize(raw_value):
        if (
            "DIR" in var_name
            and convert_dir_vars_to_abs_path
            and cast in (undefined, Path, str)
            and isinstance(raw_value, (str, os.PathLike))
        ):
            raw_value = _if_relative_make_abs(Path(raw_value), base_dir)
        return _cast_value(raw_value)

    # 1. Command line arguments (highest priority)
    if var_name in _cli_vars and _cli_vars[var_name] is not None:
        return _finalize(_cli_vars[var_name])

    # 2. and 3. The environment, then the .env files, through decouple
    # Use decouple but with a sentinel default to detect if it was found
    env_sentinel = object()
    env_value = _decouple_config(var_name, default=env_sentinel)
    if env_value is not env_sentinel:
        # Found there
        return _finalize(env_value)

    # 4. Module defaults dictionary
    if var_name in _defaults:
        default_value = _defaults[var_name]
        # If default_value is directly usable (not a dict with metadata)
        return _cast_value(default_value)

    # 5. Use the default value provided by the caller. Error if not found
    if default is undefined:
        raise _decouple_config.repository.not_found(var_name)
    return _finalize(default)


# Backwards compatibility alias
config = get


def create_directories() -> None:
    """Create the default data and output directories if they don't exist."""
    get("DATA_DIR").mkdir(parents=True, exist_ok=True)
    get("OUTPUT_DIR").mkdir(parents=True, exist_ok=True)


if __name__ == "__main__":
    pass
