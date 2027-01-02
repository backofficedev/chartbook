"""Load and process ``chartbook.toml`` manifests (format v2).

A v2 manifest has a single ``[project]`` metadata table plus the entity
sections ``[charts]``, ``[dataframes]``, ``[notebooks]``, ``[notes]`` and
``[models]``, a ``[dependencies]`` table naming the pipelines it reads from
and a ``[scripts]`` table of named commands (pipelines), or a ``[pipelines]``
registry and optional ``[policy]`` (catalogs). Every ``[project]`` field is
optional; defaults are filled at load time. See
``docs_src/design/toml-format-v2.md`` for the full specification.

v1 manifests (the old ``[config]``/``[site]``/``[pipeline]`` layout) are not
supported; loading one raises an error pointing at the migration script.
"""

import copy
import difflib
import fnmatch
import itertools
import importlib.resources
import os
import posixpath
import re
import subprocess
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any, Iterable, Iterator, Mapping, Optional, Union

import tomli

from chartbook import jsonfile, tomlfile
from chartbook.identity import (
    ID_COMPONENT_PATTERN,
    RESERVED_ON_WINDOWS,
    UnsupportedRevisionError,
    derive_pipeline_id,
    folder_name,
    get_git_remote_url,
    git_environment_for,
    remote_to_web_url,
    split_rev,
    validate_pipeline_id,
)
from chartbook.refs import KIND_TABLES, KINDS, PATH_EXAMPLES
from chartbook.utils import is_glob_pattern, name_of_page

BASE_DIR = Path(".").resolve()
OUTPUT_DIR = Path("./_output")
PIPELINE_THEME = "pipeline"
PUBLISH_DIR = Path("./_output/to_be_published")
DOCS_BUILD_DIR = BASE_DIR / Path("_docs")
DOCS_SRC_DIR = BASE_DIR / Path("_docs_src")

#: Default location for custom site pages, used when the directory exists
#: and ``project.site_dir`` is not set explicitly.
DEFAULT_SITE_DIR = "./docs_src/site/"

#: All recognized ``[project]`` keys with their defaults. Empty-string and
#: empty-list defaults are placeholders resolved at load time (see
#: ``_resolve_project``).
PROJECT_DEFAULTS = {
    "type": "pipeline",
    "id": "",
    "name": "",
    "description": "",
    "maintainer": "",
    "contributors": [],
    "repo_url": "",
    "site_url": "",
    "readme": "./README.md",
    "copyright": "",
    "logo": "",
    "favicon": "",
    "os_compatibility": [],
    "build": "",
    "site_dir": "",
    # Where data.scratch() puts throwaway files: _data/_scratch by default
    "scratch": "",
    "enable_data_download": False,
    # Whether sites show the reviews recorded of this pipeline's assets (a catalog's: of every pipeline in it)
    "show_reviews": True,
    # Lock this pipeline's own file-backed dataframes in chartbook.lock outputs by default
    "lock_outputs": True,
    # What the line of sources under each chart ends with: "Authors' analysis"
    "sources_last": "",
    # The colours and letters of the charts that ChartBook draws (chartbook.chartstyle): a name, a .toml file or a table
    "chart_style": "",
    # Which ChartBook the project needs, as a requirement: ">=0.2.0"
    "requires_chartbook": "",
    # Optional relative paths or globs of extra manifest TOML files (any of the 8 asset kinds)
    "includes": [],
    # Optional relative paths or globs of [[review]] TOML files (default: ./reviews/*.toml)
    "reviews": [],
    # The code that every asset is made with, added to the `code` of each: a file, a folder or a glob, or a list
    "code": [],
    # Optional root .tex files (or globs) scanned for \cbcheck{val}{ref}
    "tex_files": [],
}

#: What a project's manifest no longer says: how its site looks is a setting of the user or the
#: organization, ``[site]`` in the settings (:func:`chartbook.config.get_site_look`), the same for
#: every project they build.
SITE_KEYS = ("writer", "theme", "accent_color")

#: Entity sections that mark a manifest as pipeline-shaped.
ENTITY_SECTIONS = tuple(KIND_TABLES.values())

#: v1 sections whose presence identifies an unmigrated manifest.
V1_MARKER_SECTIONS = ("config", "site", "pipeline")

_V1_HINT = (
    "This chartbook.toml uses the old v1 format ([config]/[site]/[pipeline] "
    "sections), which is no longer supported."
)


#: The keys of v1's ``[pipeline]`` that ``[project]`` never had: one of them says that a ``[pipeline]`` is v1's own
_V1_PIPELINE_KEYS = (
    "pipeline_name", "pipeline_description", "lead_pipeline_developer", "git_repo_URL", "README_file_path",
    "software_modules_command", "build_commands", "runs_on", "runs_on_grid_or_windows_or_other",
)

_PROJECT_CALLED_PIPELINE = "The table that holds a project's id and name is called [project], and this file calls it [pipeline]."


class V1FormatError(ValueError):
    """Raised when a v1-format chartbook.toml is loaded.

    :param raw: The file as it was parsed: one whose ``[pipeline]`` is a
        ``[project]`` under a guessed name (:func:`project_called_pipeline`)
        is told that, and not that it is of an old format.
    """

    def __init__(self, source: Union[str, Path], project_dir: Optional[Union[str, Path]] = None, raw: Optional[dict] = None):
        from chartbook.upgrade import upgrade_said

        both = beside_a_project(raw) if raw is not None else ""
        if both:
            super().__init__(f"{source} {both}")  # nothing an upgrade can choose between
            return
        hint = _PROJECT_CALLED_PIPELINE if raw is not None and project_called_pipeline(raw) else _V1_HINT
        super().__init__(f"{source}: {hint} {upgrade_said(project_dir or Path(source).parent)}")


def beside_a_project(raw_manifest: dict) -> str:
    """What to say of a manifest with a ``[project]`` and a table that ``[project]`` took the place of (``[pipeline]``, v1's ``[config]`` and ``[site]``); empty where it has not both."""
    if "project" not in raw_manifest:
        return ""
    olds = [f"[{name}]" for name in ("pipeline", "config", "site") if detect_v1_format({name: raw_manifest[name]} if name in raw_manifest else {})]
    if not olds:
        return ""
    return (
        f"has a [project] table and {' and '.join(olds)} too. [project] is the one that is read: move into it what "
        f"{olds[0] if len(olds) == 1 else 'the others'} {'says' if len(olds) == 1 else 'say'}, and delete {'it' if len(olds) == 1 else 'them'} there."
    )


def project_called_pipeline(raw_manifest: dict) -> bool:
    """Whether the one thing of v1 in a manifest is a ``[pipeline]`` with none of v1's own keys: a ``[project]`` under a guessed name.

    A newcomer who writes ``[pipeline]`` with an ``id`` and a ``name`` has
    written no v1 manifest. ``chartbook upgrade`` renames the table and
    keeps every key (:func:`chartbook.upgrade.plan`).
    """
    from chartbook.upgrade import RENAMES  # the keys of v1's assets: one of them says that the file is v1's

    pipeline = raw_manifest.get("pipeline")
    entries = ((section, raw_manifest.get(section)) for section in RENAMES)
    if any(
        key in RENAMES[section]
        for section, table in entries if isinstance(table, dict)
        for entry in table.values() if isinstance(entry, dict)
        for key in entry
    ):
        return False
    return (
        isinstance(pipeline, dict)
        and not any(key in raw_manifest for key in ("config", "project", "webpage_URL"))
        and not ("site" in raw_manifest and not _is_look_table(raw_manifest["site"]))
        and not any(key in pipeline for key in _V1_PIPELINE_KEYS)
    )


def detect_v1_format(raw_manifest: dict) -> bool:
    """Return True if a raw manifest dict uses the old v1 layout.

    :param raw_manifest: The dict parsed from chartbook.toml.
    :rtype: bool
    """
    return any(
        section in raw_manifest and not (section == "site" and _is_look_table(raw_manifest["site"]))
        for section in V1_MARKER_SECTIONS
    )


def _is_look_table(table) -> bool:
    """Whether a manifest's ``[site]`` holds only the keys of a look: the settings' ``[site]``, put in the wrong file.

    v1's ``[site]`` held a title, an author and pictures; one with nothing but ``writer``, ``theme``
    or ``accent_color`` is the lines a build said to put in the settings, put here instead, and is
    told so when a build asks (:func:`_site_keys_said`), not taken for v1.
    """
    return isinstance(table, dict) and bool(table) and set(table) <= {*SITE_KEYS, "show_reviews"}


class RequiresChartbookError(ValueError):
    """A manifest's ``requires_chartbook`` that the ChartBook running does not meet.

    What is wrong in one sentence, and then what to type, on a line of its
    own: the last two lines of a traceback too.
    """

    @classmethod
    def of(cls, whose: str, needs: str) -> "RequiresChartbookError":
        """One that says whose manifest it is: ``this project``, ``the git dependency 'rates'``."""
        return cls(f"{whose} needs {needs}")

    @property
    def needs(self) -> str:
        """What it needs, and what to type, to be said of it by another name (:meth:`of`)."""
        return str(self).rpartition(" needs ")[2]


def require_chartbook(raw_manifest: dict, source: str = "chartbook.toml") -> None:
    """Stop when the ChartBook running is not one the project asks for in ``[project] requires_chartbook``.

    The value is a version specifier, as a pip requirement has it after
    the package's name (``">=0.2.0"``, ``">=0.3,<0.5"``), compared with this
    package's version. Every command that acts on a manifest reads the
    project's type first (:func:`resolve_project_type` calls this first), so
    an older ChartBook stops here, with the command that installs one that
    meets it, before something newer in the manifest confuses it. A
    ChartBook from before 0.2.0 does not know the key, and warns that it is
    unknown; the check holds from 0.2.0 on.

    :raises RequiresChartbookError: If this ChartBook does not meet it.
    :raises ValueError: If the value is not a specifier.
    """
    project = raw_manifest.get("project")
    value = project.get("requires_chartbook", "") if isinstance(project, dict) else ""
    if value == "":
        return
    from packaging.specifiers import SpecifierSet
    from packaging.version import Version

    from chartbook.__about__ import __version__

    where = f"{source}: [project]"
    if not isinstance(value, str):
        raise ValueError(
            f"{where}: requires_chartbook = {value!r} is {_toml_word(value)}, and requires_chartbook is a "
            f'version specifier, as a string. Write requires_chartbook = ">={__version__}".'
        )
    shown = value if len(value) <= 80 else value[:77] + "..."
    try:
        wanted = SpecifierSet(value)
        # Asked now: a number too long to read is found when it is compared
        met = wanted.contains(Version(__version__), prereleases=True) if len(wanted) > 0 else None
    except Exception:  # noqa: BLE001 - packaging's InvalidSpecifier, or a number too long to read
        met = None
    if met is None:
        bare = value.strip()
        hint = None
        if bare.lower().startswith("chartbook"):
            bare = bare[len("chartbook"):].strip()  # the whole pip requirement, name and all
            try:
                if len(SpecifierSet(bare)) > 0:
                    hint = f'Write requires_chartbook = "{bare}": the specifier alone, without the package\'s name.'
            except Exception:  # noqa: BLE001 - no specifier either: the next hint
                pass
        if hint is None:
            try:
                version = str(Version(bare))
                hint = f'Write requires_chartbook = ">={version}" for {version} or later.'
            except Exception:  # noqa: BLE001 - no version: what to write instead
                hint = f'Write requires_chartbook = ">={__version__}", or take the key out.'
        what = "names no version" if value.strip() in ("", ",") else "is not a version specifier"
        raise ValueError(f"{where}: requires_chartbook = {shown!r} {what}. {hint}") from None
    if not met:
        how = _an_earlier_one(value, source) if _is_before_the_tool(value) or _is_for_the_project_alone(value, source) else _another_one(value)
        raise RequiresChartbookError.of(_whose(source), f"{_in_words(value)}, and this is {__version__}.\n{how}")


def require_client(raw_manifest: dict, environment: Optional[Union[str, Path]], source: str = "chartbook.toml", script: str = "") -> None:
    """Stop where the environment that a project's code runs in has a ``chartbook`` that is not one the project asks for.

    :param environment: Its folder; None where nothing is known of it.
    :param script: What is to run in it. One of ``uv run`` first brings the
        environment to what ``uv.lock`` has, which after a ``git pull`` is a
        later one than is there yet.
    :raises RequiresChartbookError: If that is so. One that has none says so when the code imports it.
    """
    from chartbook._installs import line_in
    from chartbook._surroundings import client_version, locked_clients, makes_its_own

    project = raw_manifest.get("project")
    value = project.get("requires_chartbook", "") if isinstance(project, dict) else ""
    there = client_version(environment) if environment is not None and value else None
    if there is None or _admits(value, there):
        return
    to_be = locked_clients(environment) if makes_its_own(script) else ()
    if to_be and all(_admits(value, one) for one in to_be):
        return
    raise RequiresChartbookError.of(
        _whose(source), f"{_in_words(value)}, and its own environment has {there}.\nUpgrade: {line_in(str(environment), version=value, upgrade=True)}"
    )


def _whose(source: str) -> str:
    """Whose manifest a file is, as a person names it: ``this project`` for the one they are in."""
    path = Path(source)
    if source == "chartbook.toml":
        return "this project"
    if not path.is_file():
        return f"{source}: this project"
    kind, folder = "catalog" if path.name == "catalog.toml" else "project", path.resolve().parent
    return f"this {kind}" if Path.cwd().resolve().is_relative_to(folder) else f"the {kind} in {folder}"


def _in_words(value: str) -> str:
    """A specifier in words, where it is one that a person would say: ``ChartBook 0.10 or later``."""
    one = re.fullmatch(r"\s*(>=|<|==)\s*([0-9][^\s,*]*?)(\.\*)?\s*(?:,\s*<\s*([0-9][^\s,*]*)\s*)?", value)
    if one is None or one[4] and one[1] != ">=":
        return f"ChartBook {' '.join(value.split())}"
    if one[1] == "<":
        return f"a ChartBook from before {one[2]}"
    return f"ChartBook {one[2]}{' or later' if one[1] == '>=' else ''}{f', and before {one[4]}' if one[4] else ''}"


def _is_before_the_tool(value: str) -> bool:
    """Whether a specifier admits only a ChartBook of before 0.9, when it was one package with everything in it, the command too."""
    from packaging.specifiers import SpecifierSet

    wanted = SpecifierSet(value)
    later = ("0.9.0", "0.9.99999", "0.10.0", "1.0.0", "99.0.0")
    return any(wanted.contains(v) for v in _versions_before("0.9.0")) and not any(wanted.contains(v) for v in later)


def _asks_for_a_later_one(value: str) -> bool:
    """Whether a specifier names a version later than this one, which an upgrade is then the way to."""
    from packaging.specifiers import SpecifierSet
    from packaging.version import InvalidVersion, Version

    from chartbook.__about__ import __version__

    def is_later(one) -> bool:
        try:
            return Version(one.version.removesuffix(".*")) > Version(__version__)
        except InvalidVersion:
            return False

    return any(one.operator in (">=", ">", "==", "~=") and is_later(one) for one in SpecifierSet(value))


def _is_for_the_project_alone(value: str, source: str) -> bool:
    """Whether a specifier admits only earlier ones than this, and this is the tool of every project: one put in its place is too old for the next."""
    from chartbook._installs import _same_folder, has_tool, is_a_tool

    if _asks_for_a_later_one(value) or _admits(value, "99.0.0") or not has_tool():
        return False
    own = _folder_of(source) / ".venv"
    return is_a_tool() or own.is_dir() and not _same_folder(str(own), sys.prefix)


def _folder_of(source: str) -> Path:
    path = Path(source)
    return path.resolve().parent if path.is_file() else Path.cwd()


def _another_one(value: str) -> str:
    """The line that puts a ChartBook a specifier admits in the place of this one."""
    from chartbook._installs import install_line

    if _asks_for_a_later_one(value):
        return f"Upgrade: {install_line(version=value, upgrade=True)}"
    return f"Install: {install_line(version=value)}"


def _an_earlier_one(value: str, source: str) -> str:
    """How a project that is kept at an earlier ChartBook is worked in, beside a later tool.

    That one goes in the project's own environment, and never in the
    tool's place, where every other project would get it; and its own
    command is the one to type. From 0.9 on, that command is of the
    tool's package, and with the client alone it would start the later one.
    """
    from chartbook._installs import _started_by_path, has_tool, line_in, uv_project
    from chartbook._launcher import TOOL_PACKAGE, command_in
    from chartbook._surroundings import client_version

    package = "chartbook" if _is_before_the_tool(value) else TOOL_PACKAGE
    environment = str(_folder_of(source) / ".venv") if has_tool() else sys.prefix
    command = command_in(environment)
    its_own = "uv run chartbook" if uv_project(environment) else _started_by_path(command, environment, "chartbook")
    # A path that no shell of Windows starts is given in words: "with my work\\.venv active, type: chartbook"
    in_words = its_own.startswith("with ")
    there = client_version(environment, package)
    if there is not None and Path(command).is_file() and _admits(value, there):
        return f"Its own environment has {there}. {f'W{its_own[1:]}' if in_words else f'In place of chartbook, type: {its_own}'}"
    if uv_project(environment) or Path(environment).is_dir():
        return f"Install: {line_in(environment, package, version=value)}\nThen, {its_own if in_words else f'in place of chartbook, type: {its_own}'}"
    return f'Activate the environment of that project, and install one there.\nInstall: pip install "{package}{value}"'


def _admits(value: str, version: str) -> bool:
    from packaging.specifiers import SpecifierSet

    return SpecifierSet(value).contains(version, prereleases=True)


def later_form_said(what: str, found, reads: str) -> str:
    """What is said of a file in a later form than this ChartBook reads: that a later one wrote it, and how to get one.

    ``chartbook/lock/v4`` beside the ``chartbook/lock/v3`` this one reads
    is a later one's file. Anything else (another kind of file, an earlier
    form no longer read, no form at all) gets no advice: empty.

    :param what: The file, as the message is to begin.
    """
    from chartbook.__about__ import __version__

    is_form = re.compile(r"(chartbook/[a-z_]+/v)([0-9]{1,9})")
    theirs = is_form.fullmatch(found) if isinstance(found, str) else None
    ours = is_form.fullmatch(reads)
    if not theirs or not ours or theirs.group(1) != ours.group(1) or int(theirs.group(2)) <= int(ours.group(2)):
        return ""
    from chartbook._installs import install_line

    return f"{what} was written by a later ChartBook than this one ({__version__}).\nUpgrade: {install_line(upgrade=True)}"


def _versions_before(since: str) -> list:
    """Versions to ask a specifier of, to learn whether it admits one below *since*: in each release line before it, the first and one past any last.

    For ``0.6.0``: ``0.0.0`` and ``0.0.99999``, ``0.1.0`` and ``0.1.99999``,
    and so on through ``0.5.99999``. A specifier that shuts out a whole
    line by a wildcard (``!=0.5.*``) is then still asked of the lines
    before it. Lines are counted up to 99 a place, far past any ChartBook
    has had.
    """
    from packaging.version import Version

    major, minor, patch = (list(Version(since).release) + [0, 0, 0])[:3]
    lines = [(m, n) for m in range(min(major, 99) + 1) for n in range(100 if m < major else min(minor, 100))]
    probes = [Version(f"{m}.{n}.{p}") for m, n in lines for p in (0, 99999)]
    probes += [Version(f"{major}.{minor}.{p}") for p in sorted({0, patch - 1} & set(range(patch)))]
    return probes


def admits_before(value: str, since: str) -> bool:
    """Whether a ``requires_chartbook`` admits a release of ChartBook earlier than *since*.

    Asked of the versions that tell: each one the specifier names, the
    first and a last of every release line before *since*
    (:func:`_versions_before`), and any other final release on those lines
    (:func:`_final_release_before`). So ``">=0.5.0"``, ``">0.5.1"``, ``"<1"``,
    ``"!=0.5.3"``, ``"!=0.5.*"`` and ``">0.5.0,!=0.5.99999"`` admit one before
    ``0.6.0``, and ``">=0.6.0"``, ``">=0.6,<1"`` and ``"==0.6.*"`` do not. A
    release candidate of *since* itself is not counted as before it, however
    the specifier names it (``">=0.6.0rc1"``, as ``"==0.6.*"``).

    :raises Exception: packaging's, where the value is not a specifier.
    """
    from packaging.specifiers import SpecifierSet
    from packaging.version import InvalidVersion, Version

    wanted, floor = SpecifierSet(value), Version(since)
    probes = _versions_before(since)
    for clause in wanted:
        try:
            probes.append(Version(clause.version.removesuffix(".*")))
        except InvalidVersion:
            continue  # an arbitrary one (===): it names no version to ask of
    if any(Version(probe.base_version) < floor and wanted.contains(probe, prereleases=True) for probe in probes):
        return True
    # The ends of a line can both be shut out while a release between them is let in:
    # ``>0.5.0,!=0.5.99999`` admits 0.5.1, and neither end is a version the probes ask
    return _final_release_before(wanted, floor)


def _final_release_before(wanted, floor) -> bool:
    """Whether *wanted* contains a final release earlier than *floor*.

    The probes in :func:`_versions_before` are the ends of each release line.
    A specifier can shut both ends out and still admit a release between them
    (``>0.5.0,!=0.5.99999`` admits ``0.5.1``). On each line the clauses that
    are not ``!=`` leave one stretch of patch numbers, and each ``!=`` cuts a
    stretch out of it. A patch left in the stretch is such a release.

    :param wanted: A :class:`packaging.specifiers.SpecifierSet`.
    :param floor: A :class:`packaging.version.Version`.
    """
    from packaging.specifiers import InvalidSpecifier, SpecifierSet

    if floor.epoch or floor.is_prerelease or floor.is_postrelease or floor.is_devrelease:
        return False  # the probes cover an unusual floor; this pass is final releases before a final one
    major, minor, patch = (list(floor.release) + [0, 0, 0])[:3]
    allowing = [(clause, SpecifierSet(str(clause))) for clause in wanted if clause.operator != "!="]
    excluding = []
    for clause in wanted:
        if clause.operator != "!=":
            continue
        try:
            excluding.append((clause, SpecifierSet("==" + clause.version)))
        except InvalidSpecifier:  # a != this packaging will not read as ==: the probes asked it
            continue
    lines = [(m, n, 99999) for m in range(min(major, 99) + 1) for n in range(100 if m < major else min(minor, 100))]
    if patch:
        lines.append((major, minor, patch - 1))
    return any(_line_has_a_release(allowing, excluding, m, n, last) for m, n, last in lines)


def _line_has_a_release(allowing, excluding, major: int, minor: int, last: int) -> bool:
    """Whether some final ``major.minor.patch`` with patch from 0 to *last* satisfies the clauses."""
    intervals = [(0, last)]
    for clause, spec in allowing:
        span = _patch_span(clause, spec, major, minor, last)
        if span is None:
            return False
        intervals = _overlap(intervals, span)
        if not intervals:
            return False
    for clause, spec in excluding:
        span = _patch_span(clause, spec, major, minor, last)
        if span is not None:
            intervals = _cut(intervals, span)
            if not intervals:
                return False
    return True


def _patch_span(clause, spec, major: int, minor: int, last: int):
    """The inclusive patch numbers on release line ``major.minor`` that one clause admits, or None if none.

    One clause admits a single stretch of final releases on a line. *spec* is that clause as ``==`` when the
    clause itself is ``!=``, so the stretch is what the exclusion removes.
    """
    def admits(number: int) -> bool:
        return spec.contains(f"{major}.{minor}.{number}", prereleases=False)

    if admits(0):
        return (0, last) if admits(last) else (0, _last_admitted(admits, 0, last))
    if admits(last):
        return (_first_admitted(admits, 0, last), last)
    named = _named_patch(clause, major, minor)
    if named is None or not 0 <= named <= last or not admits(named):
        return None
    return (_first_admitted(admits, 0, named), _last_admitted(admits, named, last))


def _named_patch(clause, major: int, minor: int):
    """The final patch a clause names on release line ``major.minor``, or None when it names none there."""
    from packaging.version import InvalidVersion, Version

    text = clause.version[:-2] if clause.version.endswith(".*") else clause.version
    try:
        version = Version(text)
    except InvalidVersion:
        return None
    if version.epoch or version.is_prerelease or version.is_postrelease or version.is_devrelease or version.local:
        return None
    if len(version.release) > 3:
        return None
    release = list(version.release) + [0, 0]
    if (release[0], release[1]) != (major, minor):
        return None
    return release[2]


def _last_admitted(admits, start: int, end: int) -> int:
    """The greatest patch from *start* to *end* that *admits*, and *start* does."""
    found = start
    low, high = start + 1, end
    while low <= high:
        mid = (low + high) // 2
        if admits(mid):
            found = mid
            low = mid + 1
        else:
            high = mid - 1
    return found


def _first_admitted(admits, start: int, end: int) -> int:
    """The least patch from *start* to *end* that *admits*, and *end* does."""
    found = end
    low, high = start, end - 1
    while low <= high:
        mid = (low + high) // 2
        if admits(mid):
            found = mid
            high = mid - 1
        else:
            low = mid + 1
    return found


def _overlap(intervals, span):
    """The stretches in *intervals* that also lie in *span*, each inclusive."""
    start, end = span
    kept = []
    for low, high in intervals:
        low, high = max(low, start), min(high, end)
        if low <= high:
            kept.append((low, high))
    return kept


def _cut(intervals, span):
    """*intervals* with *span* taken out of each stretch. Both ends of a stretch are inclusive."""
    start, end = span
    kept = []
    for low, high in intervals:
        if high < start or low > end:
            kept.append((low, high))
            continue
        if low < start:
            kept.append((low, start - 1))
        if high > end:
            kept.append((end + 1, high))
    return kept


def raised_to(value: str, since: str) -> str:
    """A ``requires_chartbook`` with *since* as the earliest ChartBook it admits, and the rest of what it says kept.

    ``">=0.5.0"`` gives ``">=0.6.0"``, and ``">=0.5,<0.7"`` gives
    ``">=0.6.0,<0.7"``: a lower bound under *since* goes, since the new one
    says more, and every other clause stays as it was written.
    """
    from packaging.specifiers import InvalidSpecifier, Specifier
    from packaging.version import InvalidVersion, Version

    floor, kept = Version(since), []
    for written in value.split(","):
        written = written.strip()
        if not written:
            continue
        try:
            clause = Specifier(written)
            if clause.operator in (">=", ">") and Version(clause.version) < floor:
                continue
        except (InvalidSpecifier, InvalidVersion):
            pass
        kept.append(written)
    return ",".join([f">={since}", *kept])


def with_requires_chartbook(text: str, value: str) -> Optional[str]:
    """A manifest's text with ``[project] requires_chartbook`` set to *value*, all else as it was; None where no line can be rewritten, or added, to give that.

    Edited as text, as :func:`with_dependency` edits it, so comments,
    order, spacing, quotes and line endings stay. Only a line that holds the key
    and a string, the whole of it on that line, is rewritten, and the edit
    is kept only if the result parses to the manifest as it was with that
    one value changed: a line that looks like the key inside a string, or
    under another table, is never written into. Where there is no such
    line, one is added at the end of ``[project]``, written as the line
    above it is, under the same rule.

    :param text: The ``chartbook.toml`` as it is.
    :param value: The specifier to write.
    """
    try:
        raw = tomlfile.loads(text)
    except tomli.TOMLDecodeError:
        return None
    project = raw.get("project", {})
    if not isinstance(project, dict) or not isinstance(project.get("requires_chartbook", ""), str):
        return None
    wanted = {**raw, "project": {**project, "requires_chartbook": value}}

    def gives_it(candidate: str) -> bool:
        try:
            got = tomlfile.loads(candidate)
        except tomli.TOMLDecodeError:
            return False
        # As text, so that nan, which equals nothing, compares; keys in any order
        return jsonfile.dumps(got, sort_keys=True, default=str) == jsonfile.dumps(wanted, sort_keys=True, default=str)

    is_the_line = (
        r"""(?m)^([ \t]*(?:project[ \t]*\.[ \t]*)?requires_chartbook[ \t]*=[ \t]*)"""
        r"""(?:"[^"\\\r\n]*"|'[^'\r\n]*')"""
    )
    for line in re.finditer(is_the_line, text):
        # In the quotes it had, where they can hold it: a specifier has no quote of either kind
        literal = text[line.end(1)] == "'" and "'" not in value
        candidate = text[:line.end(1)] + (f"'{value}'" if literal else jsonfile.dumps(value)) + text[line.end():]
        if gives_it(candidate):
            return candidate
    return None if "requires_chartbook" in project else next(filter(gives_it, _with_a_line_more(text, value)), None)


def _with_a_line_more(text: str, value: str) -> Iterator[str]:
    """*text* with a line for ``requires_chartbook`` under ``[project]``, each place it may go: below the last line there first. In the middle of a value it is no TOML, or says another thing."""
    lines = text.splitlines(keepends=True)
    ending = "\r\n" if "\r\n" in text else "\n"
    written = jsonfile.dumps(value)
    for header in [at for at, line in enumerate(lines) if re.match(r"[ \t]*\[[ \t]*project[ \t]*\]", line)]:
        end = next((at for at in range(header + 1, len(lines)) if re.match(r"[ \t]*\[", lines[at])), len(lines))
        for at in range(end - 1, header - 1, -1):
            if at > header and (not lines[at].strip() or lines[at].lstrip().startswith("#")):
                continue
            # The nearest line with a key: a value may end some lines below its own
            above = next(filter(None, (re.match(r"([ \t]*)([\w-]+)([ \t]*)=([ \t]*)", line) for line in lines[at:header:-1])), None)
            indent, key, before, after = above.groups() if above else ("", "", " ", " ")
            # In a column with the others, where they have one
            before = " " * max(len(key) + len(before) - len("requires_chartbook"), 1) if before else ""
            last = lines[at] if lines[at].endswith(("\n", "\r")) else lines[at] + ending
            yield "".join([*lines[:at], last, f"{indent}requires_chartbook{before}={after}{written}{ending}", *lines[at + 1:]])
    for at, line in enumerate(lines):
        if re.match(r"[ \t]*project[ \t]*\.", line):  # written `project.name = …`, with no [project]
            yield "".join([*lines[:at], f"project.requires_chartbook = {written}{ending}", *lines[at:]])
    yield f"[project]{ending}requires_chartbook = {written}{ending}{ending}{text}"


def resolve_project_type(raw_manifest: dict, source: str = "chartbook.toml") -> str:
    """Resolve a manifest's project type, inferring from structure when unset.

    Inference: a ``[pipelines]`` registry table means catalog; anything else
    means pipeline. Contradictions between an explicit ``type`` and the file
    structure are hard errors, as is a file that is both catalog- and
    pipeline-shaped with no explicit type.

    :param raw_manifest: The dict parsed from chartbook.toml.
    :param source: Label used in error messages.
    :returns: ``"pipeline"`` or ``"catalog"``.
    :raises ValueError: On an invalid ``type`` value, a contradiction, or
        an ambiguous file; or a ``requires_chartbook`` this ChartBook does
        not meet, which is asked first (:func:`require_chartbook`).
    """
    project = raw_manifest.get("project", {})
    if not isinstance(project, dict):
        raise ValueError(f"{source}: [project] must be a table, not {type(project).__name__}.")
    require_chartbook(raw_manifest, source)
    explicit = project.get("type")
    has_registry = "pipelines" in raw_manifest or "stores" in raw_manifest
    entity_sections = [
        s for s in ENTITY_SECTIONS if raw_manifest.get(s)
    ]

    if explicit is not None and explicit not in ("pipeline", "catalog"):
        raise ValueError(
            f"{source}: invalid project.type {explicit!r}. "
            f"Must be 'pipeline' or 'catalog' (or omitted to infer)."
        )

    if explicit == "pipeline" and has_registry:
        raise ValueError(
            f"{source}: project.type is 'pipeline' but a [pipelines] registry "
            f"table is present. A pipeline cannot contain a catalog registry; "
            f"remove [pipelines]: a catalog's notes live in catalog.toml, not in a pipeline's chartbook.toml."
        )

    if explicit == "catalog" and entity_sections:
        raise ValueError(
            f"{source}: project.type is 'catalog' but pipeline sections are "
            f"present ({', '.join('[' + s + ']' for s in entity_sections)}). "
            f"A catalog cannot define its own charts or dataframes; move them "
            f"to a pipeline or set type = 'pipeline'."
        )

    if explicit is not None:
        return explicit

    if has_registry and entity_sections:
        raise ValueError(
            f"{source}: ambiguous project type — the file has both a "
            f"[pipelines] registry and pipeline sections "
            f"({', '.join('[' + s + ']' for s in entity_sections)}). "
            f"Set project.type explicitly."
        )

    return "catalog" if has_registry else "pipeline"


def _read_manifest_file(base_dir: Path) -> dict:
    """Read and parse a chartbook.toml, rejecting v1 files.

    :param base_dir: Directory containing chartbook.toml.
    :returns: The raw parsed dict.
    :raises FileNotFoundError: If no chartbook.toml exists.
    :raises ValueError: If the file is not valid TOML; the message names
        the file, since a catalog reads several in one go.
    :raises V1FormatError: If the file uses the v1 layout.
    """
    catalog_path = Path(base_dir) / "catalog.toml"
    chartbook_toml_path = catalog_path if catalog_path.is_file() else Path(base_dir) / "chartbook.toml"
    if not chartbook_toml_path.is_file():
        from chartbook.errors import no_manifest_said

        raise FileNotFoundError(no_manifest_said(base_dir))
    raw_manifest = _parse_toml_file(chartbook_toml_path)
    if detect_v1_format(raw_manifest):
        raise V1FormatError(chartbook_toml_path, raw=raw_manifest)
    if chartbook_toml_path.name == "catalog.toml":
        project = raw_manifest.get("project", {})
        if not isinstance(project, dict):
            raise ValueError(f"{chartbook_toml_path}: [project] must be a table")
        if project.get("type") not in (None, "catalog"):
            raise ValueError(f"{chartbook_toml_path} is a catalog file; pipeline manifests are chartbook.toml")
        raw_manifest.setdefault("project", {})["type"] = "catalog"
    elif resolve_project_type(raw_manifest, source=str(chartbook_toml_path)) == "catalog":
        raise ValueError(f"{chartbook_toml_path} is an old catalog. Run `chartbook catalog migrate`.")
    return raw_manifest


def _parse_toml_file(path: Path) -> dict:
    """What a TOML file holds; a syntax error is a ValueError that names the file."""
    try:
        # A byte-order mark at its start is read past, and a file that is not UTF-8 says so, by name
        parsed = tomlfile.read(path)
    except tomli.TOMLDecodeError as error:
        raise ValueError(f"{path} is not valid TOML: {error}.") from None
    return with_normal_paths(parsed)


def with_normal_paths(raw_manifest: dict) -> dict:
    """A manifest as it was parsed, with each path that climbs and stays inside the project as the file it names: ``paper/../a/x.pdf`` is ``a/x.pdf``.

    Done as a manifest is read, from a folder, a commit or a snapshot, so that every command has the one form: a run and
    a snapshot took such a path, and the site of that snapshot, which reads no path with a ``..``, could not be built. One that leaves the folder is left
    as it is written, and refused where a path outside is; so is one written with backslashes, and a glob with a
    pattern before its ``..``, which no text alone says the meaning of.

    And a chart written as text (:mod:`chartbook.textcharts`) as the chart it is: with the files it is drawn in, and its dataframe in ``depends_on``; and the charts
    that a claim's ``shown_by`` names as pictures at the end of its text (:mod:`chartbook.shown`).
    """
    from chartbook import shown, textcharts

    textcharts.expand(raw_manifest)
    shown.expand(raw_manifest)
    for _, holder, key, value, rest in _paths_named_in(raw_manifest):
        if not isinstance(value, str) or ".." not in value.split("/") or "\\" in value or posixpath.isabs(value) or PureWindowsPath(value).drive:
            continue
        parts = value.split("/")
        climbs = max(n for n, part in enumerate(parts) if part == "..")
        normal = posixpath.normpath(value)
        if normal == ".." or normal.startswith("../") or is_glob_pattern("/".join(parts[:climbs])):
            continue
        holder[key] = normal + rest
    return raw_manifest


#: The word TOML has for what a value is, by its Python type.
_TOML_WORDS = (
    (bool, "a boolean"),
    (str, "a string"),
    (int, "an integer"),
    (float, "a float"),
    (list, "an array"),
    (dict, "a table"),
)


def _toml_word(value) -> str:
    """What a parsed value is, in TOML's words: ``5`` is an integer, ``[5]`` an array, ``{}`` a table."""
    for kind, word in _TOML_WORDS:
        if isinstance(value, kind):
            return word
    return "a date" if hasattr(value, "year") else type(value).__name__


def _require_a_style(value, where: str) -> None:
    """Refuse a ``chart_style`` that is none, a ``.toml`` file apart, which is read as a chart is drawn (:mod:`chartbook.chartstyle`).

    :raises ValueError: Naming the key, and what is wrong.
    """
    from chartbook import chartstyle

    if isinstance(value, str) and value.strip().lower().endswith(".toml"):
        return
    try:
        chartstyle.read_style(value)
    except chartstyle.ChartStyleError as error:
        raise ValueError(f"{where} chart_style: {error}") from None


def _require_string(value, where: str, key: str, example: str) -> None:
    """Refuse a field that is not a string, saying what it is and what to write.

    :param where: The table, for the message: ``chartbook.toml: [dataframes.x]``.
    :param example: What a right value looks like, e.g. ``./docs_src/x.md``.
    :raises ValueError: If *value* is not a string.
    """
    if not isinstance(value, str):
        # A number or a date where the field is one (copyright = 2025) is
        # shown back in quotes, "2025": that is what was meant. Anything else
        # gets the example; "5" is no path
        number_like = isinstance(value, (int, float)) and not isinstance(value, bool) or hasattr(value, "year")
        shown = jsonfile.dumps(str(value)) if number_like and re.fullmatch(r"[\d.-]+", example) else jsonfile.dumps(example)
        raise ValueError(
            f"{where + ': ' if where else ''}{key} = {value!r} is {_toml_word(value)}, and {key} is a string. "
            f"Write {key} = {shown}."
        )


def _require_list_of_strings(value, where: str, key: str, example: str) -> None:
    """Refuse a field that is not a list of strings, saying what it is and what to write.

    A bare string is refused too, not read as a list of one: a list field
    is written in brackets, and a string in a field that is iterated would
    otherwise become its letters.

    :param where: The table, for the message: ``chartbook.toml: [dataframes.x]``.
    :param example: A right value, e.g. ``["Rates", "Treasury"]``.
    :raises ValueError: If *value* is not a list, or an item is not a string.
    """
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return
    if isinstance(value, str):
        what, shown = "a string", f"[{jsonfile.dumps(value)}]"  # the string given, as a list of one
    elif isinstance(value, list):
        what, shown = "an array with an item that is not a string", example
    else:
        what, shown = _toml_word(value), example
    raise ValueError(
        f"{where + ': ' if where else ''}{key} = {value!r} is {what}, and {key} is a list of strings. "
        f"Write {key} = {shown}."
    )


def validate_manifest_file(path: Path = BASE_DIR) -> bool:
    """Validate that a directory holds a loadable v2 chartbook.toml.

    :param path: The directory to check.
    :returns: True if validation succeeds.
    :raises ValueError: If the file is missing, unparseable, v1-format, or
        has an unresolvable project type.
    """
    path = Path(path)
    manifest_name = "catalog.toml" if (path / "catalog.toml").is_file() else "chartbook.toml"
    try:
        raw_manifest = _read_manifest_file(path)
        resolve_project_type(raw_manifest, source=str(path / manifest_name))
    except (V1FormatError, ValueError, FileNotFoundError):
        raise
    except Exception as e:
        raise ValueError(f"Error loading {manifest_name}: {e}") from e
    return True


def resolve_platform_path(path_input: Union[str, dict]) -> Path:
    """Resolve a path that is either a string or a platform table.

    :param path_input: Either a path string, or a dict with ``unix`` and/or
        ``windows`` keys for platform-specific paths.
    :returns: The path for the current platform.
    :raises ValueError: If using a dict input and no path is defined for the
        current platform.

    **Examples**::

        resolve_platform_path('/path/to/dir')
        # Returns: PosixPath('/path/to/dir')

        resolve_platform_path({'unix': '/home/data', 'windows': 'C:/data'})
        # Returns: PosixPath('/home/data') on Unix/macOS, WindowsPath('C:/data') on Windows
    """
    from chartbook.path_validation import (
        _print_diagnostic,
        check_toml_path,
        detect_shell_environment,
    )

    if isinstance(path_input, str):
        result_path = Path(path_input)
        # Warn about potential shell/platform path mismatches
        env = detect_shell_environment()
        diags = check_toml_path(path_input, env, "path", "chartbook.toml")
        for d in diags:
            _print_diagnostic(d)
        return result_path

    import platform

    is_windows = platform.system().lower() == "windows"
    platform_key = "windows" if is_windows else "unix"
    if platform_key in path_input:
        return Path(path_input[platform_key])

    raise ValueError(
        f"No path defined for the current platform ({platform.system()}). "
        f"Available keys: {list(path_input.keys())}; expected 'unix' and/or 'windows'."
    )


def catalog_entry_dir(base_dir: Union[str, Path], path: Path, where: str = "") -> Path:
    """The folder a catalog's entry names, by its path relative to the catalog's folder.

    The path is joined to the catalog's folder with every link in that
    folder's own path followed, as the ``catalog add`` of before 0.6 worked it out.
    One written from the folder as it is named instead (by hand, or by an
    older ``catalog add``, with a home folder reached through a link), or
    read where ``..`` is taken before a link is followed (``realpath`` on
    Windows, through a junction), is joined as written when the first way
    finds no chartbook.toml and this one does. That works only where the
    catalog is reached as it was named when the path was written, so it is
    said, with the path to write instead.

    :param base_dir: The catalog's folder, as it was named: the commands
        that read a catalog keep the links in the path they were given.
    :param path: The entry's path, for this platform (:func:`resolve_platform_path`).
    :param where: The entry, to say it when its path is read the second
        way (``chartbook.toml: [pipelines."acme/rates"]``); nothing is
        said without it.
    :returns: The folder, resolved.
    """
    found = (Path(base_dir).resolve() / path).resolve()
    if not (found / "chartbook.toml").is_file():
        as_written = Path(os.path.normpath(Path(base_dir) / path))
        if (as_written / "chartbook.toml").is_file():
            if where:
                instead = Path(os.path.relpath(as_written.resolve(), Path(base_dir).resolve())).as_posix()
                warnings.warn(
                    f"{where} path: {Path(path).as_posix()} names the pipeline only from {base_dir}, the "
                    f"catalog's folder as it is named here, through a link; from the folder itself, "
                    f"{Path(base_dir).resolve()}, it names none. Write path = \"{instead}\" so that it is "
                    f"read the same way however the catalog is reached.",
                    UserWarning,
                    stacklevel=2,
                )
            return as_written.resolve()
    return found


def validate_os_compatibility(value, where: str = "[project]") -> list:
    """Validate that ``[project] os_compatibility`` is a list of strings.

    A bare string is refused, not read as a list of one: a page joins the
    list, and would otherwise show the string's letters.

    :param value: The os_compatibility value to validate.
    :param where: The table, for the message.
    :returns: The validated list (unchanged).
    :raises ValueError: If the value is not a list of strings.
    """
    _require_list_of_strings(value, where, "os_compatibility", '["Linux", "macOS", "Windows"]')
    return value


def tags_as_written(tags: list, where: str = "") -> list:
    """The tags of an entry, each as it is written: ``GDP`` and ``Gdp`` are two tags.

    :param where: The table the tags are in, for the message when they are
        not a list.
    :raises ValueError: If *tags* is not a list of strings: a bare string
        is not read as one tag, since its letters would become the tags.
    """
    _require_list_of_strings(tags, where, "tags", '["Rates", "Treasury"]')
    return list(tags)


def validate_doc_fields(
    manifest: dict,
    object_type: str,
    object_id: str,
) -> tuple[Optional[str], Optional[str]]:
    """Validate optional mutually exclusive ``docs_path`` / ``docs`` fields.

    Both fields are optional on ``dataframe``, ``model``, ``file``, ``chart``,
    ``table``, and ``claim`` (policy ``[policy.required]`` may still require
    ``docs``). Declaring both is an error.

    :param manifest: The manifest dictionary for the asset.
    :param object_type: The asset kind for error messages.
    :param object_id: The asset key for error messages.
    :returns: ``("path", docs_path)``, ``("str", docs)``, or ``(None, None)``.
    :raises ValueError: If both fields are provided.
    """
    has_path = manifest.get("docs_path")
    has_str = manifest.get("docs")

    if has_path and has_str:
        raise ValueError(
            f"{object_type} '{object_id}' has both docs_path and docs. "
            f"Only one is allowed."
        )
    if has_path:
        return ("path", manifest["docs_path"])
    if has_str:
        return ("str", manifest["docs"])
    return (None, None)


def validate_series(dataframe_manifest: dict, dataframe_id: str) -> dict:
    """Validate a dataframe's ``[dataframes.<id>.series.<key>]`` tables.

    A series is one column of a dataframe, given an address
    (``dataframe#key``) so that a name, units, a frequency and a write-up can
    be attached to it. Declaring one is how a column is documented, not how
    it comes to exist: every column is in the index whether or not it has a
    table here. See "Addressing a series inside a dataframe" in
    ``docs_src/design/asset-graph.md``.

    Each table's ``column`` is filled in with its key when it is not given.

    :param dataframe_manifest: The dataframe's manifest entry.
    :param dataframe_id: Its key, for error messages.
    :returns: The series tables by key; empty if the dataframe declares none.
    :raises ValueError: If the tables are malformed, a key is not a legal
        name, or two series claim one column.
    """
    series = dataframe_manifest.get("series")
    if series is None:
        return {}
    where = f"[dataframes.{dataframe_id}.series]"
    if not isinstance(series, dict):
        raise ValueError(
            f"{where} must be a table of tables, one per series, e.g. "
            f"[dataframes.{dataframe_id}.series.dgs10]."
        )
    claimed: dict[str, str] = {}
    for key, entry in series.items():
        if not isinstance(entry, dict):
            raise ValueError(
                f"{where}: {key!r} must be a table, e.g. "
                f"[dataframes.{dataframe_id}.series.{key}] with a 'name'."
            )
        if not ID_COMPONENT_PATTERN.match(key):
            raise ValueError(
                f"{where}: {key!r} is not a legal series key. A key becomes "
                f"part of an address ('{dataframe_id}#<key>'), so it must match "
                f"[A-Za-z0-9._-]+. Name the column itself with "
                f"column = {key!r}."
            )
        column = entry.setdefault("column", key)
        if not isinstance(column, str) or not column:
            raise ValueError(f"{where}: {key!r} has a 'column' that is not a name.")
        if column in claimed:
            raise ValueError(
                f"{where}: {claimed[column]!r} and {key!r} both name the column "
                f"{column!r}. A column is one series."
            )
        claimed[column] = key
        if entry.get("docs") and entry.get("docs_path"):
            raise ValueError(
                f"{where}: {key!r} has both docs_path and docs. Only one is allowed."
            )
        if "docs_path" in entry and not isinstance(entry["docs_path"], str):
            raise ValueError(
                f"{where}: {key!r} has a 'docs_path' that is not a string."
            )
        # Gradual dimensional units & bounds (Slice 1, docs_src/design/units-and-types.md)
        has_unit = "unit" in entry
        has_units = "units" in entry
        if has_unit and has_units:
            raise ValueError(
                f"{where}: {key!r} declares both 'unit' and 'units'. Use 'unit' (singular)."
            )
        unit_raw = entry.get("unit") if has_unit else entry.get("units")
        parsed_unit = None
        if unit_raw is not None:
            from chartbook.units import UnitError, parse_unit

            if not isinstance(unit_raw, str):
                field_name = "unit" if has_unit else "units"
                raise ValueError(f"{where}: {key!r} has a '{field_name}' that is not a string.")
            try:
                parsed_unit = parse_unit(unit_raw)
            except UnitError as err:
                raise ValueError(f"{where}: {key!r}: {err}") from err
        if "bounds" in entry or "range" in entry:
            from chartbook.units import UnitError, validate_bounds_spec

            try:
                validate_bounds_spec(
                    parsed_unit,
                    bounds=entry.get("bounds"),
                    range_spec=entry.get("range"),
                    where=f"[dataframes.{dataframe_id}.series.{key}]",
                )
            except UnitError as err:
                raise ValueError(str(err)) from err
    return series


#: The script that makes a pipeline's assets current. It is the one name in
#: ``[scripts]`` that ChartBook gives a meaning to: what ``chartbook run``
#: runs by default, and what it runs once in a git dependency's clean copy.
BUILD_SCRIPT = "build"


def read_scripts(raw_manifest: dict) -> dict:
    """Read a pipeline's named scripts: ``[scripts]``, and ``[project] build``.

    A script is one string, run by a shell in the pipeline's directory::

        [scripts]
        build = "doit"
        test = "pytest"
        fetch = '''
        module load python/3.12
        python src/pull_wrds.py
        '''

    A value of several lines is one script, so what one line sets up the
    next can use. ``[project] build`` is the same thing as
    ``[scripts] build`` and is still read; a manifest gives it in one place.

    Scripts are not tasks. There is no order among them and none depends
    on another. See "Running things" in ``docs_src/design/asset-graph.md``.

    :param raw_manifest: The dict parsed from chartbook.toml.
    :returns: The scripts by name. ``build`` is in it if either table gives
        one.
    :raises ValueError: If the table is malformed, a name could not be
        typed on a command line, a script is empty, or ``build`` is given
        twice and differently.
    """
    scripts = raw_manifest.get("scripts")
    if scripts is None:
        scripts = {}
    if not isinstance(scripts, dict):
        raise ValueError(
            '[scripts] must be a table of named commands, e.g. build = "doit".'
        )
    found = {}
    for name, script in scripts.items():
        if not ID_COMPONENT_PATTERN.match(name):
            raise ValueError(
                f"[scripts]: {name!r} is not a name a script can have. It is "
                f"typed after `chartbook run`, so it must match [A-Za-z0-9._-]+."
            )
        if not isinstance(script, str) or not script.strip():
            raise ValueError(
                f"[scripts]: {name!r} must be a command, as a string, e.g. "
                f'{name} = "doit".'
            )
        found[name] = script

    project = raw_manifest.get("project")
    old_place = project.get(BUILD_SCRIPT) if isinstance(project, dict) else None
    if isinstance(old_place, str) and old_place.strip():
        if BUILD_SCRIPT in found and found[BUILD_SCRIPT].strip() != old_place.strip():
            raise ValueError(
                "The build script is given twice, and differently: in [project] "
                "build and in [scripts] build. Keep the one in [scripts]."
            )
        found.setdefault(BUILD_SCRIPT, old_place)
    return found


#: The keys a source in ``[sources]`` may have.
SOURCE_KEYS = ("backend", "url")

#: What says where a dataframe's content is. Exactly one of them.
DATAFRAME_LOCATION_KEYS = ("path", "table", "query")


def validate_sources(raw_sources, base_dir: Path) -> dict:
    """Validate a pipeline's ``[sources]``: the engines its dataframes may live in.

    A source is a named, configured instance of a backend::

        [sources.local]
        backend = "duckdb"
        url = "duckdb:///./_data/local.duckdb"

    See ``docs_src/design/data-access.md``. Each source gains
    ``_resolved_url``: for a DuckDB file, the URL the machine opens it
    with, from :func:`chartbook.backends.source_url`, with a relative file
    made absolute; for another engine, the manifest's public URL, from
    which its backend finds the machine's URL and credentials when it
    connects, so that no credential is carried around.

    :raises ValueError: If the table is malformed, a name is not a legal
        name, a backend is not built, a url carries credentials, or a url
        does not match its backend.
    """
    from chartbook.backends import (
        MEMORY_URL,
        BackendError,
        check_backend,
        check_url,
        duckdb_path,
        scheme_of,
        source_env_var,
        source_url,
    )

    if raw_sources is None:
        return {}
    if not isinstance(raw_sources, dict):
        raise ValueError("[sources] must be a table of tables, one per source, e.g. [sources.local].")
    sources = {}
    for name, entry in raw_sources.items():
        where = f"[sources.{name}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{where} must be a table with 'backend' and 'url'.")
        if not ID_COMPONENT_PATTERN.match(name):
            raise ValueError(
                f"{where}: {name!r} is not a legal source name; it must match [A-Za-z0-9._-]+."
            )
        unknown = sorted(set(entry) - set(SOURCE_KEYS))
        if unknown:
            raise ValueError(
                f"{where} has {', '.join(map(repr, unknown))}. A source has only "
                f"{' and '.join(SOURCE_KEYS)}; credentials go in the environment or "
                f"~/.chartbook/sources.toml."
            )
        for key in SOURCE_KEYS:
            if not isinstance(entry.get(key), str) or not entry[key].strip():
                raise ValueError(f"{where} needs {key!r}, a string.")
        check_backend(entry["backend"], where)
        check_url(entry["url"], entry["backend"], where)
        try:
            machine_url = source_url(name, entry["url"])
        except BackendError as error:
            raise ValueError(f"{where}: {error}") from None
        if scheme_of(machine_url) != entry["backend"]:
            raise ValueError(
                f"{where}: the machine's url for this source, from {source_env_var(name)} "
                f"or ~/.chartbook/sources.toml, begins with "
                f"{scheme_of(machine_url) or 'no scheme'}:// and the backend is "
                f"{entry['backend']}. The manifest names the engine; the machine says "
                f"where it is, not which it is."
            )
        resolved = dict(entry)
        if entry["backend"] == "duckdb":
            try:
                path = duckdb_path(machine_url, base_dir)
            except ValueError as error:
                raise ValueError(f"{where}: {error}") from None
            resolved["_resolved_url"] = MEMORY_URL if path == ":memory:" else "duckdb:///" + path
        else:
            resolved["_resolved_url"] = entry["url"]
        sources[name] = resolved
    return sources


def validate_dataframe_location(entry: dict, dataframe_id: str, sources: dict) -> str:
    """Say where one dataframe's content is: a file, a table or a query.

    Exactly one of ``path``, ``table`` and ``query``. The last two need a
    ``source`` that ``[sources]`` declares; ``path`` takes none.

    :returns: ``"file"``, ``"table"`` or ``"query"``.
    :raises ValueError: If the entry says two things, or none, or names a
        source that is not declared.
    """
    where = f"[dataframes.{dataframe_id}]"
    given = [key for key in DATAFRAME_LOCATION_KEYS if key in entry]
    if len(given) > 1:
        raise ValueError(
            f"{where} has {' and '.join(given)}. A dataframe is in one place: "
            f"a file (path), a table (source and table) or a query (source and query)."
        )
    if "path" in given:
        if "source" in entry:
            raise ValueError(
                f"{where} has both path and source. A file needs no source; a table "
                f"or a query in a source has no path."
            )
        return "file"
    if not given:
        if "source" in entry:
            raise ValueError(
                f"{where} has a source and neither table nor query. Say which it is: "
                f'table = "name", or query = "select ...".'
            )
        return "file"  # a dataframe without a path: declared, and documented only
    kind = given[0]
    value = entry[kind]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: {kind!r} must be a string, and not empty.")
    source = entry.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ValueError(
            f"{where} has {kind!r} and no source. Say which source holds it: "
            f'source = "local", with [sources.local] declared.'
        )
    if source not in sources:
        declared = ", ".join(sorted(sources)) or "(none)"
        raise ValueError(
            f"{where}: source {source!r} is not declared. Its sources are: "
            f"{declared}. Add [sources.{source}] with a backend and a url."
        )
    return kind


#: The keys an entry of ``[dependencies]`` may have.
DEPENDENCY_KEYS = ("path", "git", "rev", "id", "commit", "repository", "first_commit", "store", "mode")

#: Supported values for ``[dependencies.<key>] mode``.
DEPENDENCY_MODES = ("results",)

#: A commit in full, as a snapshot records its repository's first commit
_FULL_COMMIT = re.compile(r"[0-9a-f]{40}")

_DEPENDENCY_EXAMPLE = (
    '"ftsfr/fed_yield_curve" = {} (its snapshots in the store, by its ID), '
    '{ path = "../fed_yield_curve" } or '
    '{ git = "https://example.org/ftsfr/fed_yield_curve", rev = "a1b2c3d" }'
)

#: What a dependency named by its ID alone may narrow its snapshots to: the
#: start of a commit, as git shows it
_COMMIT_START = re.compile(r"[0-9a-f]{7,40}")


def validate_dependencies(dependencies, base_dir: Union[str, Path]) -> dict:
    """Validate a pipeline's ``[dependencies]`` table.

    A dependency is another pipeline that this one reads from. The key is
    the name this pipeline knows it by, which is a pipeline ID; the value
    says where to get it::

        [dependencies]
        "ftsfr/rates" = {}
        yields = { id = "ftsfr/yield_curve", commit = "3f2a9c1" }
        "ftsfr/fed_yield_curve" = { path = "../fed_yield_curve" }
        "ftsfr/crsp_compustat" = { git = "https://example.org/ftsfr/crsp_compustat", rev = "a1b2c3d" }

    An entry with neither ``path`` nor ``git`` names the pipeline by its ID
    alone (the key, or ``id``), and is pinned from its snapshots in the
    store, with no folder of it and no clone: the newest, or the newest at
    the commit ``commit`` starts; ``repository`` keeps to the snapshots made
    in that repository, when more than one claims the ID, and
    ``first_commit`` does the same for a repository with no remote, which
    only its first commit tells from another. Such an entry gains
    ``_store``, the pipeline's ID, and ``_repository``.

    Identity and location are kept apart on purpose. Code, lineage and the
    index say ``ftsfr/fed_yield_curve``; only this table says where that
    is, so moving a repository changes one line. See "Identity and
    location" in ``docs_src/design/asset-graph.md``.

    Only the table's shape is checked. Whether a ``path`` holds a pipeline
    is ``chartbook run --check``'s business: a manifest has to load on a machine
    where a dependency is not there yet.

    Each ``path`` entry gains ``_resolved_path``, the directory made
    absolute.

    :param dependencies: The raw ``[dependencies]`` table.
    :param base_dir: The pipeline's root directory, which a ``path`` is
        relative to.
    :returns: The entries by key.
    :raises UnsupportedRevisionError: If a key carries ``@rev``.
    :raises UnsupportedRegistryError: If a key carries a registry prefix.
    :raises ValueError: If the table or an entry is malformed.
    """
    if not isinstance(dependencies, dict):
        raise ValueError(
            f"[dependencies] must be a table with one entry per pipeline, "
            f"e.g. {_DEPENDENCY_EXAMPLE}."
        )
    validated = {}
    for key, entry in dependencies.items():
        where = f"[dependencies]: {key!r}"
        unpinned, rev = split_rev(key)
        if rev is not None:
            raise UnsupportedRevisionError(
                f"{where} pins a revision with '@rev'. In a key that is "
                f"reserved syntax and not yet supported; use {unpinned!r} as "
                f'the key. A git dependency\'s revision is its rev = "{rev}".'
            )
        try:
            validate_pipeline_id(key)
        except ValueError as error:
            # Keeps "reserved, not yet supported" distinct from "invalid"
            raise type(error)(f"{where}: {error}") from None

        if not isinstance(entry, dict):
            raise ValueError(
                f"{where} must be a table that says where the pipeline is, "
                f"e.g. {_DEPENDENCY_EXAMPLE}."
            )
        if "store" in entry:
            import re
            from chartbook.config import store_kind
            url = entry["store"]
            if not isinstance(url, str) or not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", url) or store_kind(url) == "folder":
                raise ValueError(f"{where}: store must be a portable store URL, never a folder")
        unknown = sorted(set(entry) - set(DEPENDENCY_KEYS))
        if unknown:
            if all(isinstance(entry[name], dict) for name in unknown):
                # ftsfr.rates = {...} is TOML for a table inside a table
                hint = (
                    f" A key with a '/' or a '.' in it must be quoted, e.g. "
                    f'"{key}/{unknown[0]}" = {{ path = "..." }}.'
                )
            else:
                close = difflib.get_close_matches(unknown[0], DEPENDENCY_KEYS, n=1)
                hint = f" Did you mean {close[0]!r}?" if close else ""
            raise ValueError(
                f"{where} has an unknown key {unknown[0]!r}. An entry may "
                f"have: {', '.join(DEPENDENCY_KEYS)}.{hint}"
            )
        for name in DEPENDENCY_KEYS:
            value = entry.get(name)
            if name in entry and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{where}: '{name}' must be a non-empty string.")
        if entry.get("mode") == "claims":
            from chartbook.upgrade import upgrade_said

            raise ValueError(
                f'{where}: mode = "claims" was renamed to mode = "results" in ChartBook 0.7.0: it pins claims and '
                f'structured tables. Write mode = "results". {upgrade_said(base_dir)}'
            )
        if "mode" in entry and entry["mode"] not in DEPENDENCY_MODES:
            allowed = ", ".join(repr(m) for m in DEPENDENCY_MODES)
            raise ValueError(
                f"{where}: unknown mode {entry['mode']!r}. Supported dependency modes: {allowed} "
                f'(or omit mode for a full dependency).'
            )

        if "path" in entry and "git" in entry:
            raise ValueError(
                f"{where} has both 'path' and 'git'. A dependency comes from "
                f"one place: a directory, or a git repository."
            )
        if "git" in entry:
            from chartbook.gitcache import check_git_url, check_rev

            try:
                check_git_url(entry["git"])
                check_rev(entry.get("rev"))
            except ValueError as error:
                raise ValueError(f"{where}: {error}") from None
        by_id = "path" not in entry and "git" not in entry
        if not by_id:
            for name in ("id", "commit", "repository", "first_commit"):
                if name in entry:
                    raise ValueError(
                        f"{where} has '{name}' beside a '{'path' if 'path' in entry else 'git'}'. "
                        f"'{name}' belongs to a dependency named by its ID alone and pinned from "
                        f"the store; a path or git dependency is the pipeline its folder or "
                        f"repository holds."
                    )
        if by_id and "rev" in entry:
            # A branch or tag of its repository: pin asks the repository what it
            # means, and takes the newest snapshot at or before that commit
            from chartbook.gitcache import check_rev

            try:
                check_rev(entry["rev"])
            except ValueError as error:
                raise ValueError(f"{where}: {error}") from None
            if "commit" in entry:
                raise ValueError(
                    f"{where} has both 'rev' and 'commit'. A commit is one place in its "
                    f"history and a rev names one: give one of them."
                )
        if by_id:
            try:
                validate_pipeline_id(entry.get("id", key))
            except ValueError as error:
                raise ValueError(f"{where}: its id {entry.get('id')!r}: {error}") from None
            if "commit" in entry and not _COMMIT_START.fullmatch(entry["commit"]):
                raise ValueError(
                    f"{where}: commit {entry['commit']!r} is not the start of a commit: "
                    f"7 to 40 of 0-9 and a-f, as `git log` shows it."
                )
            if "repository" in entry:
                from chartbook.identity import remote_to_web_url, web_link

                if not web_link(remote_to_web_url(entry["repository"])):
                    raise ValueError(
                        f"{where}: repository {entry['repository']!r} is not a repository's address: "
                        f"its web address or its git remote, e.g. https://github.com/acme/rates. "
                        f"A repository with no remote is named by its first commit: first_commit = "
                        f'"<the commit, in full>".'
                    )
            if "first_commit" in entry:
                if not _FULL_COMMIT.fullmatch(entry["first_commit"]):
                    raise ValueError(
                        f"{where}: first_commit {entry['first_commit']!r} is not a commit in full, 40 of 0-9 and "
                        f"a-f: the first commit of the pipeline's repository, as `git rev-list --max-parents=0 "
                        f"HEAD` prints it in its folder."
                    )
                if "repository" in entry:
                    raise ValueError(
                        f"{where} has both 'repository' and 'first_commit'. Either says which repository the ID "
                        f"means: give one of them (first_commit is for a repository with no remote)."
                    )
        if "path" in entry and "rev" in entry:
            raise ValueError(
                f"{where} has a 'rev' beside a 'path'. A revision belongs to "
                f"a git dependency; a path dependency is whatever is in that "
                f"directory."
            )

        entry = dict(entry)
        if "path" in entry:
            if (
                isinstance(entry["path"], str) and "\\" in entry["path"]
                # An absolute Windows path (C:\\..., \\\\server\\...) names a folder of one machine whatever its slashes
                and not PureWindowsPath(entry["path"]).is_absolute()
                and _a_working_folder(base_dir)
            ):
                raise ValueError(_backslash_said(Path(base_dir) / "chartbook.toml", f"{where} path", entry["path"]))
            from chartbook.config import stored_version_build

            there = Path(base_dir) / entry["path"]
            # A version from a store may name any folder, or another machine's: its name is made absolute, and no disk is asked
            entry["_resolved_path"] = Path(os.path.abspath(there)) if stored_version_build() else there.resolve()
        if by_id:
            entry["_store"] = entry.get("id", key)
            if "repository" in entry:
                from chartbook.identity import remote_to_web_url, web_link

                entry["_repository"] = web_link(remote_to_web_url(entry["repository"]))
        validated[key] = entry
    _refuse_one_pipeline_twice(validated)
    return validated


def _refuse_one_pipeline_twice(validated: dict) -> None:
    """Refuse two keys of ``[dependencies]`` that name one pipeline: by its ID (in either letter case), or a path to its folder and its ID.

    Each would be pinned on its own and drift apart, and a read by the
    pipeline's ID would take one of them without a word. The folder of a
    dependency is not looked in for a version from a store, whose manifest
    may name any.

    :raises ValueError: Naming both keys, and which line to delete.
    """
    from chartbook.config import stored_version_build
    from chartbook.identity import derive_pipeline_id

    named: dict = {}
    for key, entry in validated.items():
        pipeline_id = entry.get("_store")
        if pipeline_id is None and entry.get("_resolved_path") is not None and not stored_version_build():
            folder = entry["_resolved_path"]
            try:
                pipeline_id = derive_pipeline_id(tomlfile.read(folder / "chartbook.toml").get("project") or {}, folder)
            except Exception:  # noqa: BLE001 - a folder that is not there yet, or cannot be read, is the pin's to say
                pipeline_id = None
        if not pipeline_id:
            continue
        other = named.setdefault(pipeline_id.casefold(), key)
        if other != key:
            raise ValueError(
                f"[dependencies] names {pipeline_id} twice, as {other!r} and as {key!r}. Each would be pinned on its "
                f"own, and the two pins drift apart: keep one of them, and delete the other's line."
            )


def dependency_line(key: str, entry: dict) -> str:
    """One ``[dependencies]`` entry as a line of TOML: ``"acme/rates" = { commit = "3f2a9c1" }``."""
    inner = ", ".join(f"{name} = {jsonfile.dumps(value)}" for name, value in entry.items())
    return f"{jsonfile.dumps(key)} = {{ {inner} }}" if inner else f"{jsonfile.dumps(key)} = {{}}"


def with_dependency(text: str, key: str, entry: dict, there: str = "") -> str:
    """A manifest's text with one dependency added to ``[dependencies]``, all else as it was.

    The file is edited as text, not written again from what it parses to,
    so its comments, order, spacing and line endings stay. The line goes
    just under the ``[dependencies]`` header; with no such table, one is
    added at the end. Each place is tried, and an edit is kept only if the
    result parses to the manifest as it was with that one entry added, so a
    line that looks like the header inside a string is never written into.

    :param text: The ``chartbook.toml`` as it is.
    :param key: The dependency's key.
    :param entry: Its table, of strings: ``{}``, ``{"id": ...}``,
        ``{"commit": ...}``.
    :param there: What a command named here says the pipeline's folder with (:func:`chartbook.run.in_its_folder`).
    :raises ValueError: If the key is in it already, or no edit gives the
        manifest with the entry added (the message has the line to add).
    """
    raw = tomlfile.loads(text)
    dependencies = raw.get("dependencies")
    if isinstance(dependencies, dict) and key in dependencies:
        if "commit" in entry and isinstance(dependencies[key], dict) and "path" not in dependencies[key]:
            line = dependency_line(key, {**dependencies[key], "commit": entry["commit"]})
            raise ValueError(
                f"[dependencies] has {key!r} already. To pin it at {entry['commit']}, write its line in chartbook.toml so:\n  {line}\n"
                f"Then:\n  chartbook lock inputs --update {key}{there}"
            )
        raise ValueError(f"[dependencies] has {key!r} already. `chartbook lock inputs{there}` pins what chartbook.lock does not have of it.")
    line = dependency_line(key, entry)
    newline = "\r\n" if "\r\n" in text else "\n"
    wanted = {**raw, "dependencies": {**(dependencies if isinstance(dependencies, dict) else {}), key: dict(entry)}}

    def gives_it(candidate: str) -> bool:
        try:
            got = tomlfile.loads(candidate)
        except tomli.TOMLDecodeError:
            return False
        # As text, so that nan, which equals nothing, compares; keys in any order
        return jsonfile.dumps(got, sort_keys=True, default=str) == jsonfile.dumps(wanted, sort_keys=True, default=str)

    for header in re.finditer(r"(?m)^[ \t]*\[[ \t]*dependencies[ \t]*\][ \t]*(#[^\r\n]*)?\r?$", text):
        end = header.end()
        if text[end - 1:end] == "\r":
            end -= 1
        candidate = text[:end] + newline + line + text[end:]
        if gives_it(candidate):
            return candidate
    joined = text if not text or text.endswith(("\n", "\r")) else text + newline
    candidate = joined + (newline if joined else "") + "[dependencies]" + newline + line + newline
    if gives_it(candidate):
        return candidate
    raise ValueError(
        f"[dependencies] in this chartbook.toml is written in a form a line cannot be added to "
        f"(inline, quoted, or as dotted keys). Add the entry there yourself: {line}"
    )


#: What a label may point at: the start of a model's content hash, at least
#: the twelve digits a version is shown with, with or without the algorithm
#: in front. A label is in a committed file and is read for years, so it is
#: not allowed to be shorter than the name it was copied from.
VERSION_PATTERN = re.compile(r"^(sha256:)?[0-9a-f]{12,64}\Z")

#: A label that could be taken for the start of a hash: four or more hex
#: digits and nothing else, which is what a typed version may be.
_LOOKS_LIKE_A_VERSION = re.compile(r"^[0-9a-f]{4,64}\Z")


def validate_aliases(aliases, where: str) -> dict:
    """Validate a model's labels: ``[models.x.aliases]``.

    A label is a name that points at a version of the model, and promoting
    a model is changing one line::

        [models.rate_forecaster.aliases]
        champion = "7f3a9c2e41b0"
        challenger = "b2c91d0a77f3"

    A version is named by the start of its content hash, which is the same
    on every machine and every branch. Whether the version a label points
    at is on this machine is for ``chartbook run --check`` to say.

    :param aliases: The table as parsed.
    :param where: The model's table, for messages: ``[models.x]``.
    :returns: The labels and what they point at.
    :raises ValueError: If it is not a table, a label is not a name or
        looks like a version, or a value is not a version.
    """
    if not isinstance(aliases, dict):
        raise ValueError(
            f"{where}: 'aliases' must be a table of labels, e.g. "
            f'[{where.strip("[]")}.aliases] with champion = "7f3a9c2e41b0".'
        )
    for label, version in aliases.items():
        if not ID_COMPONENT_PATTERN.match(label):
            raise ValueError(
                f"{where}: {label!r} is not a legal label. A label is written "
                f"after '@' in a reference, so it must match [A-Za-z0-9._-]+."
            )
        if _LOOKS_LIKE_A_VERSION.match(label):
            raise ValueError(
                f"{where}: the label {label!r} looks like a version. A label is "
                f"a name, such as champion, so that the two cannot be confused."
            )
        if not isinstance(version, str) or not VERSION_PATTERN.match(version):
            raise ValueError(
                f"{where}: the label {label!r} must point at a version: the "
                f"start of the model's content hash, at least 12 digits of it, "
                f'e.g. {label} = "7f3a9c2e41b0". `chartbook snapshot` prints a new '
                f"version's name."
            )
    return dict(aliases)


def validate_models(manifest: dict, base_dir: Path, source_map: Optional[dict] = None) -> dict:
    """Validate a pipeline's ``[models.<id>]`` tables.

    A model is a file, or a directory of files, that the pipeline produces:
    ``path`` says where. ``depends_on`` lists its upstream inputs (validated
    uniformly across all 8 asset kinds by :func:`validate_depends_on`);
    ``metrics_path`` names a JSON file of scores; and ``docs_path`` or ``docs``
    is its optional write-up.

    Each entry gains ``_resolved_path``.

    :param manifest: The pipeline's manifest.
    :param base_dir: The pipeline's root directory.
    :param source_map: Optional mapping of ``(section, key) -> Path``.
    :returns: The model tables by key; empty if the pipeline declares none.
    :raises ValueError: If a table is malformed or a key is not a legal name.
    """
    models = manifest.get("models")
    if models is None:
        return {}
    if not isinstance(models, dict):
        raise ValueError(
            "[models] must be a table of tables, one per model, e.g. "
            "[models.rate_forecaster]."
        )
    source_map = source_map or {}
    default_source = Path(base_dir) / "chartbook.toml"
    for model_id, entry in models.items():
        source = source_map.get(("models", model_id), default_source)
        where = f"{source}: [models.{model_id}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{where} must be a table with at least a 'path'.")
        if not ID_COMPONENT_PATTERN.match(model_id):
            raise ValueError(
                f"{where}: {model_id!r} is not a legal model key. A key becomes "
                f"part of an address ('model/<key>'), so it must match "
                f"[A-Za-z0-9._-]+."
            )
        declared_path = entry.get("path")
        if not isinstance(declared_path, str) or not declared_path.strip():
            raise ValueError(
                f"{where} has no 'path'. Say where the model file, or the "
                f'directory of its files, is: path = "./_models/{model_id}.joblib".'
            )
        entry["_resolved_path"] = Path(base_dir) / declared_path

        for key in ("metrics_path", "docs_path"):
            value = entry.get(key)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{where}: '{key}' must be a path.")
        if entry.get("docs") and entry.get("docs_path"):
            raise ValueError(
                f"{where} has both docs_path and docs. Only one is allowed."
            )
        if "tags" in entry:
            entry["tags"] = tags_as_written(entry["tags"], where=where)
        if "aliases" in entry:
            entry["aliases"] = validate_aliases(entry["aliases"], where)
    return models


def validate_files(manifest: dict, base_dir: Path) -> dict:
    """Validate a pipeline's ``[files.<id>]`` tables.

    A files asset is a file, a folder or a glob of files that the pipeline
    keeps whatever is inside: ``path`` says where. The rest is what a
    dataframe has to say about where it came from and who may use it
    (``description``, ``docs_path`` or ``docs``, ``sources``,
    ``providers``, ``license``, ``restrictions``, ``tags``, ``keep``), and
    fields of the pipeline's own. See :mod:`chartbook.files`.

    Each entry gains ``_resolved_path``, the path joined to the pipeline's
    folder, and ``_is_glob``.

    A file declared twice, once with ``publish = false``, is not published
    (:func:`keep_back_what_is_declared_twice`).

    :param manifest: The pipeline's manifest, with its fields checked
        (:func:`_check_entity_fields`).
    :param base_dir: The pipeline's root directory.
    :returns: The files tables by key; empty if the pipeline declares none.
    :raises ValueError: If an entry has no ``path``, or has both ``docs``
        and ``docs_path``.
    """
    entries = manifest.get("files")
    if entries is None:
        return {}
    for key, entry in entries.items():
        where = f"{Path(base_dir) / 'chartbook.toml'}: [files.{key}]"
        declared_path = entry.get("path")
        if not isinstance(declared_path, str) or not declared_path.strip():
            raise ValueError(
                f"{where} has no 'path'. Say where its files are: a file, a folder, or a glob, "
                f'such as path = "./_data/{key}/*.jsonl.gz".'
            )
        if entry.get("docs") and entry.get("docs_path"):
            raise ValueError(f"{where} has both docs_path and docs. Only one is allowed.")
        entry["_resolved_path"] = Path(os.path.normpath(Path(base_dir) / declared_path))
        entry["_is_glob"] = is_glob_pattern(declared_path)
        if "tags" in entry:
            entry["tags"] = tags_as_written(entry["tags"])
    keep_back_what_is_declared_twice(entries)
    return entries


def keep_back_what_is_declared_twice(entries: dict) -> None:
    """Of ``[files]`` entries with one ``path``, one with ``publish = false`` speaks for them all: each other is given it, and ``_kept_back_by``, its name.

    Its owner said that the file is not to be published, and by the other
    entry it was. ``chartbook run --check`` says so.
    """
    by_path: dict[str, list] = {}
    for name, entry in entries.items():
        if isinstance(entry, dict) and isinstance(entry.get("path"), str):
            by_path.setdefault(posixpath.normpath(entry["path"]), []).append((name, entry))
    for same in by_path.values():
        kept_back = [name for name, entry in same if entry.get("publish") is False]
        for _, entry in same if kept_back else ():
            if entry.get("publish") is not False:
                entry.update(publish=False, _kept_back_by=kept_back[0])


def _site_keys_said(raw_manifest: dict, base_dir: Path) -> Optional[str]:
    """What a build of this manifest says, and stops at, of ``[project] writer``, ``theme`` or ``accent_color``.

    The look is set once, in the settings: a project that chose its own would make one person's
    projects, or an organization's, look different from one another. Kept with the manifest as
    ``_site_keys_said``, and said by :func:`chartbook.config.site_look_of`, which every build asks
    first: a build stops, and a read of data, which looks at no site, does not. The message gives
    the lines for the settings file. A version built from the store is history, which no one can
    edit: there the lines are passed over, and the look is the builder's.
    """
    project_raw = raw_manifest.get("project") or {}
    found = [key for key in SITE_KEYS if key in project_raw]
    site_raw = raw_manifest.get("site")
    in_site = [key for key in (*SITE_KEYS, "show_reviews") if key in site_raw] if _is_look_table(site_raw) else []
    if not found and not in_site:
        return None
    from chartbook.config import get_global_settings_path, stored_version_build

    if stored_version_build():
        return None
    base_path = Path(base_dir)
    source = base_path / ("catalog.toml" if (base_path / "catalog.toml").is_file() else "chartbook.toml")
    said = []
    if found:
        one = len(found) == 1
        said.append(
            f"[project] {', '.join(found)} {'is' if one else 'are'} no longer set in a project; remove "
            f"{'the line' if one else 'the lines'} from [project]"
        )
    if in_site:
        # [site] itself, as the settings have it, put in a project's file
        said.append("[site] belongs in the settings, not in a project; remove the table from this file")
        if "show_reviews" in in_site:
            said.append("For this project alone, write show_reviews under [project]")
    # Each key once, [project]'s first, as the settings would have it
    lines = {key: project_raw[key] for key in found}
    clash = [key for key in in_site if key in lines and site_raw[key] != lines[key]]
    lines.update({key: site_raw[key] for key in in_site if key not in lines})
    if clash:
        said.append(
            f"The two disagree about {', '.join(clash)}: the lines below take [project]'s; choose the one you mean"
        )
    from chartbook.config import _site_value_fault

    def _line(key, value):
        if key == "show_reviews":
            fault = "" if isinstance(value, bool) else "must be true or false."
        else:
            fault = _site_value_fault(key, value.strip()) if isinstance(value, str) else "must be a string."
        return f"    {key} = {_toml_text(value)}" + (f"  # {fault.rstrip('.')}: change it" if fault else "")

    text = "\n".join(_line(key, value) for key, value in lines.items())
    return (
        f"{source}: {'. '.join(said)}. How a site looks is the same for every project you build: set it once "
        f"in {get_global_settings_path()} (or the organization's settings file):\n\n    [site]\n{text}\n"
    )


def _toml_text(value) -> str:
    """A value as TOML writes it, for a line to copy into a settings file."""
    import tomli_w

    return tomli_w.dumps({"v": value}).split("=", 1)[1].strip()


def _warn_unknown_project_keys(project_raw: dict, source: str) -> None:
    """Warn about unrecognized keys in the [project] table.

    This is what prevents silent field-name drift (the v1 ``runs_on``
    problem) from recurring.
    """
    for key in project_raw:
        if key not in PROJECT_DEFAULTS and key not in SITE_KEYS:  # those stop a build, or are passed over (_site_keys_said)
            suggestion = difflib.get_close_matches(key, PROJECT_DEFAULTS.keys(), n=1)
            hint = f" Did you mean {suggestion[0]!r}?" if suggestion else ""
            if key in ("publish", "publishable"):
                # An asset's key, never the project's: the README and the site's pages are always published
                hint = " publish = false is set on an asset ([notes.<name>], [charts.<name>], ...), not on [project]."
            elif key in _TOP_TABLES:  # as pyproject.toml has its dependencies
                hint = f" It is a table of its own: write [{key}] on a line by itself, and its entries under that."
            warnings.warn(
                f"{source}: unknown key {key!r} in [project] is ignored.{hint}",
                UserWarning,
                stacklevel=2,
            )


#: The tables a ``chartbook.toml`` or ``catalog.toml`` may have at its top
_TOP_TABLES = (
    "project", "dataframes", "charts", "tables", "claims", "notebooks", "notes", "models", "files", "sources", "dependencies",
    "scripts", "policy", "stores", "pipelines", "catalog", "auditors", "resolve", "site", "reviews",
)

#: The fields ChartBook reads of an asset, of any kind. An asset may have others too, which its page shows
_ASSET_KEYS = (
    "name", "description", "tags", "docs", "docs_path", "depends_on", "verified_by", "publish", "keep", "lock", "lock_output",
    "path", "preview_path", "excel_path", "data_path", "data", "body", "body_path", "metrics_path", "table_path", "table", "query",
    "source", "sources", "providers", "provider_links", "provider_contact", "format", "read_options", "date_col", "as_of", "series",
    "dataframe", "key_col", "key_cols", "units", "bounds", "frequency", "observation_period", "release_lag", "release_timing",
    "seasonal_adjustment", "mnemonic", "publications", "pull_method", "license", "license_expiration", "restrictions",
    "access_types", "contact_required", "pre_approved", "collection", "lead", "order", "aliases", "trained_on", "derived_from",
    "start_date", "end_date", "order_by", "tier", "values", "unit", "code", "x", "y", "y2", "y_scale", "shade", "pivot", "type", "caption", "sources_line", "shown_by",
)


#: Words of someone's own that are near a name ChartBook reads
_WORDS_OF_THEIR_OWN = frozenset({
    "stories", "story", "leads", "leader", "loader", "loaders", "titles", "publisher", "publishers", "reviewer", "reviewers", "valued",
    "seasonally_adjusted", "licensed", "provided", "named", "ordered", "formatted",
})


def _nearly(word: str, known: Iterable[str], beside: Iterable[str]) -> Optional[str]:
    """The name that *word* seems to be a slip of; None for a name of someone's own, or where the right one is there too."""
    if word in known:
        return None
    close = difflib.get_close_matches(word.lower(), known, n=1, cutoff=0.8)
    if not close or close[0] in beside or word.lower() in _WORDS_OF_THEIR_OWN:
        return None
    # Of names of several words, the words that differ are compared: `series_id` and `long_description` are
    # names of someone's own that hold a known one, and `csv_path` is not `docs_path`; `date_column` is `date_col`
    theirs, ours = (["_".join(part for part in a.split("_") if part not in b.split("_"))] for a, b in ((word.lower(), close[0]), (close[0], word.lower())))
    if "_" in word or "_" in close[0]:
        mine, other = theirs[0], ours[0]
        if not mine or not other:
            return None
        if not (mine.startswith(other) or other.startswith(mine) or difflib.SequenceMatcher(None, mine, other).ratio() >= 0.72):
            return None
    return close[0]


def misspelled(entry: Mapping, field: str) -> Optional[str]:
    """The key of an asset's *entry* that :func:`_warn_misspelled` takes for a slip of *field*: ``datecol`` for ``date_col``; None where there is none."""
    return next((key for key in entry if _nearly(key, _ASSET_KEYS, entry) == field), None)


def _warn_misspelled(raw_manifest: dict, source: str) -> None:
    """Warn about a table, or a field of an asset, whose name is one letter or so from one that ChartBook reads.

    ``[dataframe.x]`` declared nothing and ``pth = ...`` gave no file, and
    ``chartbook run --check`` said OK. Only what is nearly a known name is
    said: an asset's own fields are anyone's to add.
    """
    def said(where: str, word: str, meant: str) -> None:
        warnings.warn(f"{source}: {where} is not read by ChartBook. Did you mean {meant!r}?", UserWarning, stacklevel=4)

    for table, entries in raw_manifest.items():
        meant = _nearly(table, _TOP_TABLES, ()) if isinstance(entries, (dict, list)) else None
        if meant:
            said(f"[{table}]", table, meant)
        if table not in dict(_ENTITY_KINDS) or not isinstance(entries, dict):
            continue
        for name, entry in entries.items():
            text = entry.get("docs") if isinstance(entry, dict) else None
            if isinstance(text, str) and re.fullmatch(r"[^\s]+\.(?:md|ipynb|rst|txt)", text.strip()) and "docs_path" not in entry:
                warnings.warn(
                    f"{source}: `docs` in [{table}.{name}] is the text of a write-up, and holds the name of a file, {text.strip()!r}. "
                    f"Did you mean `docs_path`?", UserWarning, stacklevel=3,
                )
            for key in entry if isinstance(entry, dict) else ():
                meant = _nearly(key, _ASSET_KEYS, entry)
                if meant:
                    said(f"{key!r} in [{table}.{name}]", key, meant)


def _resolve_project(raw_manifest: dict, base_dir: Path, project_type: str) -> dict:
    """Build the resolved [project] dict with all defaults filled.

    :param raw_manifest: The raw parsed manifest.
    :param base_dir: The project's root directory.
    :param project_type: The resolved project type.
    :returns: A dict with every PROJECT_DEFAULTS key present and resolved.
    """
    base_path = Path(base_dir)
    manifest_name = "catalog.toml" if (base_path / "catalog.toml").is_file() else "chartbook.toml"
    source = str(base_path / manifest_name)
    project_raw = raw_manifest.get("project", {})
    _warn_unknown_project_keys(project_raw, source)
    _warn_misspelled(raw_manifest, source)

    # Each field as its default's type: a path or a name is a string, a
    # list of people is a list. What is not is refused here, by name, and
    # not where a page would read it
    for key, default in PROJECT_DEFAULTS.items():
        if key == "chart_style":
            _require_a_style(project_raw.get(key), f"{source}: [project]")
            continue
        if key not in project_raw or key in ("type", "code"):  # checked by resolve_project_type, and with the assets' own code
            continue
        value = project_raw[key]
        if isinstance(default, bool):
            if not isinstance(value, bool):
                raise ValueError(
                    f"{source}: [project]: {key} = {value!r} is {_toml_word(value)}, and {key} is "
                    f"true or false. Write {key} = {'false' if str(value).strip().lower() in ('false', 'no', 'off', '0', '') else 'true'}."
                )
        elif isinstance(default, list):
            _require_list_of_strings(value, f"{source}: [project]", key, _PROJECT_EXAMPLES[key])
        elif isinstance(default, str):
            _require_string(value, f"{source}: [project]", key, _PROJECT_EXAMPLES.get(key, "..."))

    project = dict(PROJECT_DEFAULTS)
    project.update({k: v for k, v in project_raw.items() if k in PROJECT_DEFAULTS})
    project["_reviews_declared"] = "reviews" in project_raw
    project["type"] = project_type
    if project["scratch"]:
        from chartbook.snapshot import safe_relative

        if not safe_relative(project["scratch"]):
            raise ValueError(
                f"{source}: [project] scratch = {project['scratch']!r} is not a plain path inside the pipeline. "
                f'Write one relative to the pipeline\'s folder, e.g. scratch = "./_data/_scratch".'
            )
    if not project["name"]:
        project["name"] = folder_name(Path(base_dir).resolve())
    if not project["copyright"]:
        project["copyright"] = str(datetime.now().year)  # noqa: DTZ005 - the year it is here
    if not project["maintainer"] and project["contributors"]:
        project["maintainer"] = project["contributors"][0]

    project["id"] = derive_pipeline_id(project_raw, base_dir)

    if not project["repo_url"]:
        # The repository's own remote, as a web address with any credentials
        # removed. Looked up once per directory, and already needed above.
        from chartbook.identity import read_version_file
        project["repo_url"] = remote_to_web_url(read_version_file(base_dir).get("repository") or get_git_remote_url(base_dir))

    from chartbook.config import untrusted_source

    if not project["site_url"] and not untrusted_source():
        # Not for a version built from the store: its folder is a temporary one, which its pages would link
        webpage_path = Path(os.path.abspath(Path(base_dir) / "docs" / "index.html"))
        # file:///C:/x on Windows, where file://C:/x would name a host "C:"; a space is %20
        project["site_url"] = webpage_path.as_uri()

    return project


#: What a right value of each ``[project]`` field looks like, for a message
#: that refuses a wrong one.
_PROJECT_EXAMPLES = {
    "id": "acme/rates",
    "name": "Treasury Rates",
    "description": "Daily Treasury yields",
    "maintainer": "Alice Smith",
    "contributors": '["Alice Smith", "Bob Jones"]',
    "repo_url": "https://github.com/acme/rates",
    "site_url": "https://acme.github.io/rates",
    "readme": "./README.md",
    "copyright": "2026",
    "logo": "./docs_src/logo.png",
    "favicon": "./docs_src/favicon.ico",
    "scratch": "./_data/_scratch",
    "os_compatibility": '["Linux", "macOS", "Windows"]',
    "build": "doit",
    "requires_chartbook": ">=0.5.0",
    "site_dir": "./docs_src/site/",
    "includes": '["./claims/*.toml", "./tables/*.toml"]',
    "reviews": '["./reviews/*.toml"]',
    "tex_files": '["./report.tex"]',
}


def _resolve_site_dir(project: dict, base_dir: Path) -> None:
    """Resolve the custom site pages directory into ``project["_resolved_site_dir"]``.

    An explicit ``site_dir`` must exist; the default (``docs_src/site/``) is
    used only when present on disk.
    """
    site_dir_raw = project.get("site_dir", "")
    if site_dir_raw:
        site_dir_path = Path(base_dir) / site_dir_raw
        if not site_dir_path.is_dir():
            raise ValueError(
                f"site_dir '{site_dir_raw}' does not exist at {site_dir_path}"
            )
    else:
        site_dir_path = Path(base_dir) / DEFAULT_SITE_DIR
        if not site_dir_path.is_dir():
            project["_resolved_site_dir"] = None
            return

    if (site_dir_path / "cb").exists():
        raise ValueError(
            "site_dir contains a 'cb/' subdirectory which conflicts with "
            "the reserved chartbook namespace. Please rename or remove it."
        )
    project["_resolved_site_dir"] = str(site_dir_path.resolve())


#: The ``[project]`` keys that name a file or a folder of the pipeline.
_PROJECT_PATH_KEYS = ("readme", "site_dir", "logo", "favicon")


def _refuse_paths_outside(raw_manifest: dict, base_dir: Path) -> None:
    """In a build of files from a store, refuse a manifest that names anything outside its folder.

    A version laid out from a store has a manifest anyone who can write the
    store may have written; a build reads, hashes, copies and shows what it
    names. So every path it names, in ``[project]`` and in every asset
    table (``path`` and every ``*_path``), must be a plain path inside the
    folder (:func:`chartbook.snapshot.safe_relative`) and reach no file
    outside it through a link.

    :raises ValueError: Naming the first that is not.
    """
    from chartbook.hashing import escapes
    from chartbook.snapshot import safe_relative

    catalog = (base_dir / "catalog.toml").is_file()
    source = base_dir / ("catalog.toml" if catalog else "chartbook.toml")
    what = "catalog" if catalog else "pipeline"
    named = _named_paths(raw_manifest)
    project = raw_manifest.get("project")
    if not isinstance(project, dict) or not (isinstance(project.get("readme"), str) and project["readme"].strip()):
        named.append(("[project] readme", "./README.md"))
    if not isinstance(project, dict) or not (isinstance(project.get("site_dir"), str) and project["site_dir"].strip()):
        named.append(("[project] site_dir", "./docs_src/site"))
    for where, value in named:
        if not isinstance(value, str) or not value.strip():
            continue
        if safe_relative(value) is None or escapes(base_dir / value, base_dir) is not None:
            raise ValueError(
                f"{source}: {where} = {value!r} is not a plain path inside the {what}'s folder, "
                f"and a build of files that are not your own (from a store, or a folder you have not "
                f"trusted) reads nothing outside the folder. `chartbook trust` in a folder trusts the "
                f"{what} there."
            )


def _a_working_folder(base_dir) -> bool:
    """Whether a pipeline's folder is one being worked in: not a version laid out from a store, nor files not one's own.

    The rules a pipeline is held to anew (paths in forward slashes, an ID
    every system can name folders after) are for such a folder: a snapshot
    made before them is read and built as it is.
    """
    from chartbook.config import untrusted_source
    from chartbook.identity import read_version_file

    return not untrusted_source() and not read_version_file(base_dir)


def _refuse_an_unportable_id(raw_manifest: dict, pipeline_id: str, base_dir: Path) -> None:
    """Refuse an ID Windows cannot name folders after, saying where it came from and what to write instead."""
    from chartbook.identity import portable_pipeline_id

    try:
        portable_pipeline_id(pipeline_id)
    except ValueError as error:
        project = raw_manifest.get("project")
        declared = isinstance(project, dict) and project.get("id")
        source = base_dir / "chartbook.toml"
        if declared:
            raise ValueError(f"{source}: {error} Declare another in [project] id.") from None
        raise ValueError(
            f"{source}: {error} The ID comes from the folder's name or its git remote, as none is declared: "
            f"declare one in [project] id (`id = \"...\"`)."
        ) from None


def _backslash_said(source, where: str, value: str) -> str:
    """The refusal of a path written with backslashes: the one way it reads the same on every machine."""
    return (
        f"{source}: {where} = {value!r} is written with backslashes, which only Windows reads as folders: "
        f"on macOS and Linux it names one file with backslashes in its name, so the pipeline would build "
        f"on one machine and not another. Write it with forward slashes, {value.replace(chr(92), '/')!r}, "
        f"which every system reads."
    )


def _refuse_backslashes(raw_manifest: dict, base_dir: Path) -> None:
    """Refuse a path in ``[project]`` or an asset table written with ``\\``, on every system alike."""
    source = Path(base_dir) / "chartbook.toml"
    for where, value in _named_paths(raw_manifest):
        if isinstance(value, str) and "\\" in value:
            raise ValueError(_backslash_said(source, where, value))


#: The longest name of one file or folder most file systems take, in bytes of UTF-8
LONGEST_NAME = 255


def _refuse_long_names(raw_manifest: dict, base_dir: Path) -> None:
    """Refuse a path in ``[project]`` or an asset table with a part longer than a file system takes.

    Such a name is not a file anywhere: looking for it raises "File name
    too long" (an OSError) where a plain "not found" was meant.
    """
    source = Path(base_dir) / "chartbook.toml"
    for where, value in _named_paths(raw_manifest):
        if not isinstance(value, str):
            continue
        for part in value.replace("\\", "/").split("/"):
            if len(part.encode("utf-8", errors="surrogatepass")) > LONGEST_NAME:
                raise ValueError(
                    f"{source}: {where} names a file or folder {part[:24]!r}... of {len(part)} characters; a name "
                    f"is at most {LONGEST_NAME} (bytes of UTF-8) on most systems, so it names no file. Shorten it."
                )


def _named_paths(raw_manifest: dict) -> list:
    """Each path a pipeline's manifest names, in ``[project]`` and every asset table, with where it is."""
    return [(where, value) for where, _, _, value, _ in _paths_named_in(raw_manifest)]


def _paths_named_in(raw_manifest: dict) -> list:
    """Each path a pipeline's manifest names: where it is, the table or list that holds it, its key there, the path, and what follows it."""
    from chartbook.resolve import ASSET_TABLES

    named: list[tuple[str, Any, Any, object, str]] = []
    project = raw_manifest.get("project")
    if isinstance(project, dict):
        for key in _PROJECT_PATH_KEYS:
            if key in project:
                named.append((f"[project] {key}", project, key, project[key], ""))
        for list_key in ("includes", "claims", "reviews", "tex_files"):
            patterns = project.get(list_key)
            if isinstance(patterns, list):
                for idx, pat in enumerate(patterns):
                    named.append((f"[project] {list_key}[{idx}]", patterns, idx, pat, ""))
    for table in ASSET_TABLES:
        entries = raw_manifest.get(table)
        if not isinstance(entries, dict):
            continue
        for name, entry in entries.items():
            if not isinstance(entry, dict):
                continue
            for key, value in entry.items():
                if key == "path" or key.endswith("_path"):
                    named.append((f"[{table}.{name}] {key}", entry, key, value, ""))
            series = entry.get("series")
            if isinstance(series, dict):
                for s_name, s_entry in series.items():
                    if isinstance(s_entry, dict):
                        for s_key, s_value in s_entry.items():
                            if s_key == "path" or s_key.endswith("_path"):
                                named.append((f"[{table}.{name}.series.{s_name}] {s_key}", s_entry, s_key, s_value, ""))
            verifiers = entry.get("verified_by")
            if isinstance(verifiers, list):
                for v_idx, vspec in enumerate(verifiers):
                    if not isinstance(vspec, dict):
                        continue
                    vfile = vspec.get("file")
                    if isinstance(vfile, str) and vfile.strip():
                        named.append((f"[{table}.{name}] verified_by[{v_idx}].file", vspec, "file", vfile, ""))
                    if vspec.get("tool") == "pytest" and isinstance(vspec.get("target"), str):
                        target_file, colons, test = vspec["target"].partition("::")
                        if target_file.strip():
                            named.append((f"[{table}.{name}] verified_by[{v_idx}].target", vspec, "target", target_file.strip(), colons + test))
    return named


def _refuse_scratch_in_an_asset(manifest: dict, base_dir: Path, scratch: Optional[str] = None) -> None:
    """Refuse a scratch folder that shares files with a declared dataset, files asset or model.

    Inside an asset, or where a glob's folders reach (``./_data/**/*.parquet``
    reaches ``_data/_scratch``), its throwaway files would join the asset:
    hashed with it and copied to the store with every snapshot. Holding an
    asset, it would be deleted with the scratch folder, which is
    throwaway too.

    :param scratch: The folder ``data.scratch()`` is about to use, the
        default included; else the one ``[project] scratch`` declares, and
        nothing is checked when it declares none (a pipeline that never
        calls ``data.scratch()`` loads as it did).
    :raises ValueError: Naming the asset.
    """
    from chartbook.snapshot import safe_relative

    project = manifest.get("project") if isinstance(manifest.get("project"), dict) else {}
    declared = project.get("scratch")
    used = scratch if scratch is not None else declared
    plain = safe_relative(used) if isinstance(used, str) and used else None
    if not plain:
        return
    folder = plain.lower().split("/")  # a disk that tells no letter case apart, as most do
    said = (
        f"[project] scratch = {declared!r}" if isinstance(declared, str) and declared
        else f"data.scratch()'s folder, {plain} by default,"
    )
    for table in ("dataframes", "files", "models"):
        entries = manifest.get(table)
        for name, entry in (entries.items() if isinstance(entries, dict) else ()):
            path = entry.get("path") if isinstance(entry, dict) else None
            asset = safe_relative(path) if isinstance(path, str) and path else None
            if not asset:
                continue
            parts = asset.lower().split("/")
            glob = is_glob_pattern(path)
            if glob:
                # The folders before the first wildcard hold every match
                fixed = list(itertools.takewhile(lambda part: not is_glob_pattern(part), parts[:-1]))
            else:
                fixed = parts
            folders = parts if parts[-1] == "**" else parts[:-1]  # `./_data/**` is every file below `_data`
            if _reaches(folders, folder) if glob else folder[: len(fixed)] == fixed:
                where = f"where [{table}.{name}] path = {path!r} reaches" if glob else (
                    f"inside [{table}.{name}] path = {path!r}"
                )
                raise ValueError(
                    f"{base_dir / 'chartbook.toml'}: {said} is {where}, so its throwaway files would be part of "
                    f"{name} and go to the store with it. Name a folder outside every asset in [project], "
                    f'e.g. scratch = "./_scratch".'
                )
            if fixed[: len(folder)] == folder:
                raise ValueError(
                    f"{base_dir / 'chartbook.toml'}: {said} holds [{table}.{name}] path = {path!r}, and the "
                    f"scratch folder is throwaway: deleting it would delete {name}. Name a folder that holds "
                    f'no asset in [project], e.g. scratch = "./_scratch".'
                )


def _reaches(folders: list, scratch: list) -> bool:
    """Whether a glob's folder parts match the scratch folder or a folder inside it, ``**`` any number of them."""
    if not scratch:
        return True  # the parts left can match folders inside it
    if not folders:
        return False  # the glob's files are in a folder above it
    if folders[0] == "**":
        return _reaches(folders[1:], scratch) or _reaches(folders, scratch[1:])
    return fnmatch.fnmatchcase(scratch[0], folders[0]) and _reaches(folders[1:], scratch[1:])


#: Each entity table and what one of its entries is.
_ENTITY_KINDS = (
    ("dataframes", "dataframe"),
    ("charts", "chart"),
    ("tables", "table"),
    ("notebooks", "notebook"),
    ("notes", "note"),
    ("models", "model"),
    ("files", "files asset"),
    ("claims", "claim"),
)

#: The fields of an entity table's entry that are lists of strings.
_ENTITY_LIST_KEYS = {
    "dataframes": ("tags", "sources", "providers", "provider_links", "depends_on"),
    "charts": ("tags", "depends_on"),
    "tables": ("tags", "depends_on"),
    "notebooks": ("tags", "depends_on"),
    "notes": ("tags", "depends_on"),
    "models": ("tags", "depends_on"),
    "files": ("tags", "sources", "providers", "provider_links", "depends_on"),
    "claims": ("tags", "depends_on"),
}

#: A right value of each list field, for the message that refuses a wrong one.
_LIST_EXAMPLES = {
    "tags": '["Rates", "Treasury"]',
    "sources": '["FRED", "CRSP"]',
    "providers": '["Federal Reserve Board"]',
    "provider_links": '["https://fred.stlouisfed.org"]',
    "depends_on": '["dataframe/treasury_rates", "chart/yield_curve"]',
}

#: Where the ``*_path`` fields other than ``path`` (:data:`chartbook.refs.PATH_EXAMPLES`) usually point.
_OTHER_PATH_EXAMPLES = {
    "excel_path": "./_output/{key}.xlsx",
    "metrics_path": "./_output/{key}_metrics.json",
    "body_path": "./claims/{key}.md",
    "data_path": "./claims/data/{key}.toml",
    "preview_path": "./_output/{key}_preview.png",
}


def section_that_is_no_table(manifest: dict, source: str) -> Optional[str]:
    """What is wrong with the first entity table of a manifest that is not a table of tables, in a sentence; None if each is one.

    ``[[dataframes]]`` and ``dataframes = "x"`` parse, and declare
    nothing: what walks the tables (a snapshot, a run that looks for what
    was built) asks this first, and says it, where a docs build is told by
    :func:`_check_entity_fields`.
    """
    for table, kind in _ENTITY_KINDS:
        entries = manifest.get(table)
        if entries is not None and not isinstance(entries, dict):
            return (
                f"{source}: [{table}] must be a table of tables, one per {kind}, e.g. [{table}.<name>] "
                f"with a path = \"...\" under it; it is {_toml_word(entries)}."
            )
    return None


def names_only_case_tells_apart(manifest: dict, source: str) -> Optional[str]:
    """What is wrong with the first two names of one kind that differ only in the case of their letters, in a sentence; None if no two do.

    ``[dataframes.Rates]`` beside ``[dataframes.rates]`` are two tables
    of TOML, and one name wherever a name is a file's: a snapshot keeps a
    table written out of a DuckDB file as ``<name>.parquet``, a site gives
    each asset a page of its name, and a disk of macOS or of Windows tells
    no letter case apart, so the second is written over the first, or
    refused by the store as other bytes at a path it has. It is refused
    on every system, since what is made on a disk that tells them apart is
    read on one that does not. Two names of different kinds
    (``[dataframes.rates]`` and ``[charts.rates]``) are apart by their
    kind, and are no such pair.

    Asked beside :func:`section_that_is_no_table`, by what loads a
    manifest (:func:`_load_pipeline_manifest`) and by what walks its
    tables as they are written (a snapshot).
    """
    for table, kind in _ENTITY_KINDS:
        entries = manifest.get(table)
        if not isinstance(entries, dict):
            continue
        seen: dict = {}
        for key in entries:
            folded = str(key).casefold()
            if folded in seen:
                return (
                    f"{source}: [{table}.{seen[folded]}] and [{table}.{key}] are two {kind}s whose names differ "
                    f"only in the case of their letters. A {kind}'s name is the name of a file in a snapshot and of "
                    f"a page in a site, and macOS and Windows tell no letter case apart: there the two are one "
                    f"name. Rename one of them."
                )
            seen[folded] = key
    return None


def name_windows_cannot_hold(manifest: dict, source: str) -> Optional[str]:
    """What is wrong with the first asset name no file or folder on Windows can have, in a sentence; None if all can.

    A name is a folder's and a file's in the store and a page's in a site:
    Windows keeps ``con``, ``prn``, ``aux``, ``nul``, ``com0``-``com9`` and
    ``lpt0``-``lpt9`` for devices, with any ending (``aux.csv``, ``con.x``),
    and drops a dot or a space a name ends with (``t.`` is ``t``). Refused on
    every system, since a snapshot made on one is read on another.
    """
    for table, kind in _ENTITY_KINDS:
        entries = manifest.get(table)
        if not isinstance(entries, dict):
            continue
        for key in entries:
            name = str(key)
            stem = name.split(".", 1)[0].casefold()
            if stem in RESERVED_ON_WINDOWS:
                return (
                    f"{source}: [{table}.{name}]: {name!r} is a name Windows keeps for a device ({stem.upper()}), "
                    f"with any ending, so no file or folder there can have it, and a {kind}'s name is the name of "
                    f"its folder in the store and of its page in a site. Rename it (for example {name + '_' if '.' not in name else stem + '_' + name.split('.', 1)[1]!r})."
                )
            if name.endswith((".", " ")):
                return (
                    f"{source}: [{table}.{name}]: {name!r} ends with a {'dot' if name.endswith('.') else 'space'}, "
                    f"which Windows drops from a file's or a folder's name, so it would be another name there. "
                    f"Rename it (for example {name.rstrip('. ')!r})."
                )
    return None


#: The most bytes a file's name may have on every system, less the longest ending a site gives a page (`.doctree`)
_PAGE_NAME_LIMIT = 255 - len(".doctree")


def chart_page_too_long(manifest: dict, source: str) -> Optional[str]:
    """What is wrong with the first chart whose page's name would be too long for a file, in a sentence; None if none's is.

    A chart's page is named ``<pipeline ID, '/' as '--'>.<key>`` (one name, not a
    folder and a name), and a file's name is at most 255 bytes everywhere: a long
    ID and a long key that each fit stopped a catalog's whole build there.
    """
    pipeline_id = (manifest.get("project") or {}).get("id")
    charts = manifest.get("charts")
    if not isinstance(pipeline_id, str) or not isinstance(charts, dict):
        return None
    for key in charts:
        page = f"{pipeline_id.replace('/', '--')}.{key}"
        if len(page.encode("utf-8")) > _PAGE_NAME_LIMIT:
            return (
                f"{source}: [charts.{key}]: its page in a site is named {page[:40]}…, "
                f"{len(page.encode('utf-8'))} bytes of the pipeline's ID and the chart's key, and a file's name "
                f"is at most 255 bytes, {_PAGE_NAME_LIMIT} before the ending a site adds. Give the chart a shorter key, or the pipeline a shorter ID."
            )
    return None


#: How a build begins what it says of a version laid out from a snapshot in a store, where the
#: manifest that snapshot holds has what a manifest is now refused for: such a version is built
#: as it was before, and a catalog's build repeats the line (:func:`chartbook.versions.render`).
OF_A_STORED_VERSION = "In this version, as its snapshot holds it"

#: What a laid-out version's manifest is called in what is said of it: its folder is a temporary one
MANIFEST_OF_A_VERSION = "its chartbook.toml"


def _as_a_stored_version_has_it(manifest: dict, base_dir: Path) -> bool:
    """For a version laid out from a snapshot in a store: build what a manifest is now refused for as it was built before, and say so.

    The refusals of a note named as one of the site's own pages, and of
    two names that differ only in letter case, are for a manifest a
    person is working on, who can rename one. A snapshot in a store was
    made before, and nobody can change it: refused, its version lost its
    site in every catalog. So such a note is left out of the site, as it
    always was (its page was written over), and such a pair of names is
    built as it was; each is said in one line, as a warning.

    :returns: Whether the folder is a laid-out version, whose manifest is
        then not refused for either.
    """
    from chartbook.identity import read_version_file
    from chartbook.writers import note_names_taken

    if not read_version_file(base_dir):
        return False
    notes = manifest.get("notes")
    if isinstance(notes, dict):
        taken = [key for key in notes if str(key).casefold() in note_names_taken()]
        for key in taken:
            warnings.warn(
                f"{OF_A_STORED_VERSION}: the note [notes.{key}] is left out of the site. Its page would be "
                f"cb/{str(key).casefold()}.md, which the site writes itself.",
                stacklevel=2,
            )
        if taken:
            manifest["notes"] = {key: entry for key, entry in notes.items() if key not in taken}
    alike = names_only_case_tells_apart(manifest, MANIFEST_OF_A_VERSION)
    if alike:
        warnings.warn(
            f"{OF_A_STORED_VERSION}: {alike.removeprefix(MANIFEST_OF_A_VERSION + ': ').removesuffix(' Rename one of them.')} "
            f"On such a disk one of the two has the other's page.",
            stacklevel=2,
        )
    return True


def _check_entity_fields(manifest: dict, source: str) -> None:
    """Refuse an entity table's field that is not of its type, before anything reads it.

    Each ``[charts.<id>]``, ``[dataframes.<id>]``, ``[notebooks.<id>]``,
    ``[notes.<id>]`` and ``[models.<id>]`` is a table. In it ``path``,
    every ``*_path`` and ``docs`` are strings, and ``tags`` (for a
    dataframe, ``sources``, ``providers`` and ``provider_links`` too) is a
    list of strings: a bare string is refused, not read as a list of one,
    since what reads the list would otherwise read the string's letters.
    ``keep`` is ``true`` or left out (``docs_src/design/keep.md``), and so
    is ``lock`` (``docs_src/design/pins-and-rebuilds.md``). A
    note has a ``path``, which is where its page comes from. A model's
    paths are :func:`validate_models`'s to check.

    :param manifest: The manifest, with its entity tables as parsed.
    :param source: The file, for the message.
    :raises ValueError: Naming the file, the table and the key, and
        saying what to write.
    """
    for table, kind in _ENTITY_KINDS:
        entries = manifest.get(table)
        if entries is None:
            continue
        if not isinstance(entries, dict):
            raise ValueError(section_that_is_no_table({table: entries}, source))
        for key, entry in entries.items():
            where = f"{source}: [{table}.{key}]"
            if not isinstance(entry, dict):
                raise ValueError(
                    f"{where} must be a table of the {kind}'s fields, e.g. [{table}.{key}] with a "
                    f"path = \"...\" under it; it is {_toml_word(entry)}."
                )
            if table != "models":
                for field, value in entry.items():
                    if field == "path":
                        _require_string(value, where, field, PATH_EXAMPLES[table].format(name=key))
                    elif field == "docs_path":
                        _require_string(value, where, field, f"./docs_src/{table}/{key}.md")
                    elif field.endswith("_path"):
                        _require_string(value, where, field, _OTHER_PATH_EXAMPLES.get(field, "./_output/{key}").format(key=key))
            if "docs" in entry:
                _require_string(entry["docs"], where, "docs", "The write-up, as Markdown.")
            if "publish" in entry and not isinstance(entry["publish"], bool):
                raise ValueError(
                    f"{where}: publish = {entry['publish']!r} is {_toml_word(entry['publish'])}, and publish is "
                    f"true or false. Write publish = false to exclude this {kind} from `chartbook publish` and "
                    f"shared catalogs, or omit it (default is true)."
                )
            if "keep" in entry and entry["keep"] is not True:
                # Every version of the asset is kept in the store, or the key
                # is left out: `false` says nothing `keep` can say
                raise ValueError(
                    f"{where}: keep = {entry['keep']!r} is {_toml_word(entry['keep'])}, and keep is true, or "
                    f"left out. Write keep = true to keep every version of the {kind} in the store, "
                    f"or take the key out."
                )
            if "lock" in entry and entry["lock"] is not True:
                # A dataframe, model, claim, or structured table is in a lockfile whatever this says,
                # and any other asset only when it says so: `false` says nothing
                advice = (
                    f"A {kind} is pinned by a pipeline that depends on this one whatever lock says: take the key out."
                    if table in ("dataframes", "models", "claims") else
                    f"Write lock = true to have a pipeline that depends on this one pin the {kind} in its "
                    f"chartbook.lock, or take the key out."
                )
                raise ValueError(
                    f"{where}: lock = {entry['lock']!r} is {_toml_word(entry['lock'])}, and lock is true, or "
                    f"left out. {advice}"
                )
            if "lock_output" in entry:
                if table in ("claims", "tables"):
                    raise ValueError(
                        f"{where}: lock_output is not used on {table}; they are already git-tracked plain text."
                    )
                lo = entry["lock_output"]
                if table == "dataframes":
                    if not (isinstance(lo, bool) or lo == "bytes"):
                        raise ValueError(
                            f"{where}: lock_output = {lo!r} is invalid; write true, false, or \"bytes\"."
                        )
                elif not isinstance(lo, bool):
                    raise ValueError(
                        f"{where}: lock_output = {lo!r} is {_toml_word(lo)}; write true or false."
                    )
            for field in _ENTITY_LIST_KEYS[table]:
                if field in entry:
                    _require_list_of_strings(entry[field], where, field, _LIST_EXAMPLES[field])
            if table == "notes" and not (isinstance(entry.get("path"), str) and entry["path"].strip()):
                raise ValueError(
                    f"{where} has no 'path'. Say where the note's markdown file is: "
                    f'path = "./docs_src/{key}.md".'
                )
            if table == "notes":
                from chartbook.writers import note_names_taken

                # In any letter case: on a disk that ignores case, cb/Charts.md is cb/charts.md
                if str(key).casefold() in note_names_taken():
                    raise ValueError(
                        f"{where}: a note's page in the site is cb/<its name>.md, and cb/{str(key).casefold()}.md is a "
                        f"page the site writes itself, so the note would be left out of the site. Give the note "
                        f"another name, such as [notes.about_{str(key).casefold()}]. The names taken are: "
                        f"{', '.join(note_names_taken())}."
                    )
            if table in ("notes", "notebooks"):
                if "collection" in entry:
                    if not isinstance(entry["collection"], str) or not entry["collection"].strip():
                        raise ValueError(f"{where}: 'collection' must be a non-empty string.")
                    entry["collection"] = entry["collection"].strip()
                if "lead" in entry and not isinstance(entry["lead"], bool):
                    raise ValueError(f"{where}: 'lead' must be a boolean (true or false).")
                if "order" in entry:
                    import math

                    if isinstance(entry["order"], bool) or not isinstance(entry["order"], (int, float)) or not math.isfinite(entry["order"]):
                        raise ValueError(f"{where}: 'order' must be a finite number.")


def claim_table_key_said(bad: str, key: str) -> str:
    """What to do by hand with a claim's ``table_path``, ``key_col`` or ``key_cols``: ``chartbook upgrade`` says it too."""
    return (
        f"'{bad}' is no longer supported on [claims.*] in ChartBook 0.7.0. "
        f"Declare keyed CSV tables as first-class [tables.{key}] assets instead, and write "
        f"the claim body's [x](#<row>/<column>) links as [x](cb:table/{key}#<row>/<column>)."
    )


def _translate_or_reject_legacy_keys(
    manifest: dict,
    base_dir: Path,
    source_map: Mapping[tuple[str, str], Path],
    *,
    stored_version: bool,
) -> None:
    """Translate historical pre-0.7.0 manifest keys on ``stored_version`` snapshots, or refuse them on working folders."""
    from chartbook.refs import declared_kinds_of, legacy_ref_explicit, parse_asset_ref

    default_source = Path(base_dir) / "chartbook.toml"
    # Every old key in a working folder, said in one run, not one a run
    errors: list[str] = []
    # A name written with no kind (derived_from) is of the kind this manifest declares it as, never a dataframe for saying nothing
    declared = declared_kinds_of(manifest)

    def _to_explicit_refs(raw_val, *, default_kind: Optional[str], unknown: Optional[list] = None) -> list[str]:
        items = [raw_val] if isinstance(raw_val, str) else (list(raw_val) if isinstance(raw_val, list) else [])
        out: list[str] = []
        for item in items:
            if not isinstance(item, str) or not item.strip():
                continue
            text, why = legacy_ref_explicit(item, default_kind, declared)
            if why is not None and stored_version:
                # A snapshot is read as it was written: as 0.6 read a name with no kind
                try:
                    text = parse_asset_ref(item.strip(), kind=default_kind, require_kind=False).explicit_str()
                except ValueError:
                    pass
            elif why is not None and unknown is not None:
                unknown.append(f"write the kind before {text!r} ({why})")
            out.append(text)
        return out

    def _merge_deps(entry: dict, added: list[str]) -> None:
        if not added:
            return
        existing = entry.get("depends_on")
        base_list = list(existing) if isinstance(existing, list) else []
        for ref_text in added:
            if ref_text not in base_list:
                base_list.append(ref_text)
        entry["depends_on"] = base_list

    for table, kind in _ENTITY_KINDS:
        entries = manifest.get(table)
        if not isinstance(entries, dict):
            continue
        for key, entry in entries.items():
            if not isinstance(entry, dict):
                continue
            src = source_map.get((table, key), default_source)
            where = f"{src}: [{table}.{key}]"

            # 1. Legacy lineage keys -> unified depends_on. On a working folder each is said, with the
            # whole line to write: the entry's depends_on with the old key's references, kind and all
            legacy = [
                (old_key, default_kind)
                for old_key, default_kind, in_table in (
                    ("dataframe", "dataframe", "charts"),
                    ("trained_on", "dataframe", "models"),
                    ("inputs", "dataframe", "dataframes"),
                    ("derived_from", None, None),
                )
                if old_key in entry and (in_table is None or table == in_table)
            ]
            if legacy and stored_version:
                for old_key, default_kind in legacy:
                    _merge_deps(entry, _to_explicit_refs(entry.pop(old_key), default_kind=default_kind))
            elif legacy:
                written = {"depends_on": list(entry["depends_on"]) if isinstance(entry.get("depends_on"), list) else []}
                unknown: list[str] = []
                for old_key, default_kind in legacy:
                    _merge_deps(written, _to_explicit_refs(entry[old_key], default_kind=default_kind, unknown=unknown))
                olds = " and ".join(f"'{old_key}'" for old_key, _ in legacy)
                line = "depends_on = [" + ", ".join(_toml_text(ref) for ref in written["depends_on"]) + "]"
                errors.append(
                    f"{where}: {olds} {'was' if len(legacy) == 1 else 'were'} replaced by 'depends_on' in ChartBook 0.7.0. "
                    f"In place of {'it' if len(legacy) == 1 else 'them'}, write: {line}"
                    + (f", and {'; '.join(unknown)}." if unknown else "")
                )

            # 2. Legacy publishable -> universal publish (preserve historical 0.6.0 notebook visibility!)
            if "publishable" in entry:
                if stored_version:
                    entry.pop("publishable", None)
                else:
                    errors.append(
                        f"{where}: legacy key 'publishable' was replaced by universal 'publish' in ChartBook 0.7.0 "
                        f"(default is publish = true on all asset kinds). Write publish = true or publish = false instead."
                    )

            # 3. Removed provenance_path
            if "provenance_path" in entry:
                if stored_version:
                    entry.pop("provenance_path", None)
                else:
                    errors.append(
                        f"{where}: 'provenance_path' was removed in ChartBook 0.7.0; provenance is derived "
                        f"automatically from depends_on, [dependencies], and chartbook.lock."
                    )

            # 4. Legacy claim keys (table_path, key_col, key_cols, values)
            if table == "claims":
                for bad in ("table_path", "key_col", "key_cols"):
                    if bad in entry:
                        if not stored_version:
                            errors.append(f"{where}: {claim_table_key_said(bad, key)}")
                if "values" in entry:
                    if stored_version:
                        raw_vals = entry.pop("values")
                        if "data" not in entry:
                            entry["data"] = raw_vals
                    else:
                        errors.append(
                            f"{where}: legacy inline key 'values' on [claims.*] was renamed to 'data' in ChartBook 0.7.0. "
                            f"Write [claims.{key}.data] (or data_path = \"...\") instead."
                        )

            # 5. Forbidden docs / docs_path on notes and notebooks
            if table in ("notes", "notebooks") and ("docs" in entry or "docs_path" in entry):
                if stored_version:
                    entry.pop("docs", None)
                    entry.pop("docs_path", None)
                else:
                    bad = "docs" if "docs" in entry else "docs_path"
                    errors.append(
                        f"{where}: '{bad}' is not allowed on [{table}.*] (a {kind} is its own write-up)."
                    )
    if errors:
        from chartbook.upgrade import upgrade_said

        said = errors[0] if len(errors) == 1 else f"{len(errors)} keys from before ChartBook 0.7.0:\n  " + "\n  ".join(errors)
        raise ValueError(f"{said}\n{upgrade_said(base_dir)}")


def _load_pipeline_manifest(raw_manifest):
    """Process a raw pipeline manifest into the internal manifest shape.

    :param raw_manifest: The raw manifest dictionary loaded from chartbook.toml
        (with ``base_dir`` already attached).
    :returns: The processed manifest dictionary with resolved metadata.
    :rtype: dict
    """
    base_dir = Path(raw_manifest["base_dir"])
    from chartbook.config import untrusted_source
    from chartbook.identity import read_version_file

    if "auditors" in raw_manifest:
        raise ValueError(
            f"{base_dir / 'chartbook.toml'}: [auditors] cannot be declared in chartbook.toml. "
            f"Configure [auditors] in your machine settings.toml or pass --auditor on the CLI."
        )

    # Detect stored_version BEFORE calling read_merged_manifest() so pre-0.7.0
    # historical snapshots translate legacy keys cleanly instead of failing.
    stored_version = bool(read_version_file(base_dir))

    working = _a_working_folder(base_dir)
    _refuse_long_names(raw_manifest, base_dir)
    if working:
        _refuse_backslashes(raw_manifest, base_dir)
    if untrusted_source():
        _refuse_paths_outside(raw_manifest, base_dir)

    # Merge multi-file [project] includes through the single pure merged reader
    merged, source_map, include_files, empty_includes = read_merged_manifest_with_files(
        base_dir, stored_version=stored_version, raw_root=raw_manifest
    )
    manifest = merged
    manifest["base_dir"] = raw_manifest["base_dir"]
    manifest["_source_map"] = source_map
    manifest["_include_files"] = include_files
    manifest["_empty_include_patterns"] = empty_includes

    _refuse_long_names(manifest, base_dir)
    if working:
        _refuse_backslashes(manifest, base_dir)
    if untrusted_source():
        _refuse_paths_outside(manifest, base_dir)

    # Translate legacy pre-0.7.0 keys on stored_version snapshots, or hard-error on working folders
    _translate_or_reject_legacy_keys(manifest, base_dir, source_map, stored_version=stored_version)

    # On stored_version, drop legacy project.claims before _resolve_project warns on unknown keys
    project_for_resolve = manifest
    if stored_version and isinstance(manifest.get("project"), dict) and "claims" in manifest["project"]:
        proj_copy = dict(manifest["project"])
        proj_copy.pop("claims", None)
        project_for_resolve = {**manifest, "project": proj_copy}

    manifest["project"] = _resolve_project(project_for_resolve, base_dir, "pipeline")
    if working:
        _refuse_an_unportable_id(raw_manifest, manifest["project"]["id"], base_dir)
    manifest["_site_keys_said"] = _site_keys_said(raw_manifest, base_dir)
    manifest["_policy_declared"] = "policy" in raw_manifest  # where there is none, the default one is in its place below
    _resolve_site_dir(manifest["project"], base_dir)
    if "policy" in raw_manifest:
        # A pipeline's own policy: what it holds itself to when it is
        # checked or built alone. Inside a catalog, the catalog's applies.
        manifest["policy"] = _resolve_policy(
            raw_manifest, str(base_dir / "chartbook.toml")
        )

    if not stored_version:
        from chartbook.code import refuse_what_is_no_path

        refuse_what_is_no_path(manifest, base_dir, str(base_dir / "chartbook.toml"))

    # Ensure optional sections have defaults
    manifest.setdefault("charts", {})
    manifest.setdefault("dataframes", {})
    manifest.setdefault("tables", {})
    manifest.setdefault("notebooks", {})
    manifest.setdefault("models", {})
    manifest.setdefault("claims", {})

    # A version laid out from a snapshot in a store is built as it was: no new refusal of a name stops it
    if stored_version:
        _as_a_stored_version_has_it(manifest, base_dir)

    # Every field as its type, before anything below reads one
    _check_entity_fields(manifest, str(base_dir / "chartbook.toml"))
    _refuse_scratch_in_an_asset(manifest, base_dir)

    # A key becomes part of an address, so the index can name the asset.
    # Models are checked in validate_models; the other kinds here, so that
    # the manifest and the index describe the same set of assets
    for table, kind in (
        ("dataframes", "dataframe"), ("charts", "chart"), ("tables", "table"),
        ("notebooks", "notebook"), ("notes", "note"), ("files", "files asset"), ("claims", "claim"),
    ):
        for key in manifest.get(table) or {}:
            if not ID_COMPONENT_PATTERN.match(str(key)):
                src = source_map.get((table, key), base_dir / "chartbook.toml")
                raise ValueError(
                    f"{src}: [{table}.{key}]: {key!r} is not a legal "
                    f"{kind} key. A key becomes part of an address, so it must match [A-Za-z0-9._-]+."
                )
    # And two keys of one kind are two names on every disk: not `Rates` beside `rates`
    alike = names_only_case_tells_apart(manifest, str(base_dir / "chartbook.toml"))
    if alike and not stored_version:
        raise ValueError(alike)
    # And a name every disk can hold: not `aux`, `con.x`, or `t.`
    unheld = name_windows_cannot_hold(manifest, str(base_dir / "chartbook.toml"))
    if unheld and not stored_version:
        raise ValueError(unheld)
    too_long = chart_page_too_long(manifest, str(base_dir / "chartbook.toml"))
    if too_long and not stored_version:
        raise ValueError(too_long)
    while too_long:
        # A snapshot nobody can change: the chart is left out of its version's site, said, not the site lost
        key = too_long.split("[charts.", 1)[1].split("]", 1)[0]
        warnings.warn(f"{OF_A_STORED_VERSION}: the chart [charts.{key}] is left out of the site. {too_long.split(': ', 2)[-1]}", stacklevel=2)
        manifest["charts"] = {k: v for k, v in manifest["charts"].items() if k != key}
        too_long = chart_page_too_long(manifest, MANIFEST_OF_A_VERSION)

    # Infer notebook name from the notebook's H1 heading when not explicitly set
    for notebook_id in manifest.get("notebooks", {}):
        nb_manifest = manifest["notebooks"][notebook_id]
        if "name" not in nb_manifest:
            nb_rel = nb_manifest.get("path", "")
            nb_path = base_dir / nb_rel if isinstance(nb_rel, str) and nb_rel else None
            if nb_path is not None and nb_path.is_file():
                title = name_of_page(nb_path, base_dir)
                if title:
                    nb_manifest["name"] = title
        if "tags" in nb_manifest:
            nb_manifest["tags"] = tags_as_written(nb_manifest["tags"])

    source_last_modified_date = find_latest_source_modification(base_dir)
    manifest["source_last_modified_date"] = source_last_modified_date.strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    manifest["pipeline_base_dir"] = base_dir.resolve().as_posix()

    # Process notes if they exist (both .md notes and .ipynb notebooks)
    if "notes" in manifest:
        for note_id in manifest["notes"]:
            note_manifest = manifest["notes"][note_id]
            resolved = Path(base_dir) / note_manifest["path"]
            note_manifest["_resolved_path"] = resolved
            if "name" not in note_manifest and resolved.is_file():
                # As a notebook's: the page calls itself so, and a list has no other word for it than its key
                title = name_of_page(resolved, base_dir)
                if title:
                    note_manifest["name"] = title
                    if resolved.suffix.lower() != ".ipynb":
                        note_manifest["_name_is_its_heading"] = True  # which is in its text, that a review is of
            if "tags" in note_manifest:
                note_manifest["tags"] = tags_as_written(note_manifest["tags"])

    try:
        manifest["sources"] = validate_sources(raw_manifest.get("sources"), base_dir)
    except ValueError as error:
        raise ValueError(f"{base_dir / 'chartbook.toml'}: {error}") from None
    if not manifest["sources"] and "sources" not in raw_manifest:
        del manifest["sources"]

    # Process dataframes
    from chartbook import formats

    for dataframe_id in manifest.get("dataframes", {}):
        dataframe_manifest = manifest["dataframes"][dataframe_id]
        src = source_map.get(("dataframes", dataframe_id), base_dir / "chartbook.toml")
        try:
            dataframe_manifest["_location_kind"] = validate_dataframe_location(
                dataframe_manifest, dataframe_id, manifest.get("sources") or {}
            )
            # The file's format and the reader's options, as they will be read
            formats.check_entry(dataframe_manifest, f"[dataframes.{dataframe_id}]")
        except ValueError as error:
            raise ValueError(f"{src}: {error}") from None
        if dataframe_manifest["_location_kind"] != "file":
            # The source it lives in, for the index and the page
            dataframe_manifest["_source"] = manifest["sources"][dataframe_manifest["source"]]
        raw_parquet_path = dataframe_manifest.get("path", "")
        dataframe_manifest["_is_glob"] = is_glob_pattern(raw_parquet_path)
        # Normalized, as the index and the resolver write it: a declared
        # `../shared/x.parquet` is shown as the folder it names
        dataframe_manifest["_resolved_path"] = (
            Path(os.path.normpath(base_dir / raw_parquet_path)) if raw_parquet_path else None
        )
        if "tags" in dataframe_manifest:
            dataframe_manifest["tags"] = tags_as_written(dataframe_manifest["tags"])
        date_col = dataframe_manifest.get("date_col")
        if date_col is not None and not isinstance(date_col, str):
            raise ValueError(f"{src}: [dataframes.{dataframe_id}] date_col must be the name of one column, e.g. date_col = \"date\".")
        try:
            doc_mode, doc_value = validate_doc_fields(dataframe_manifest, "dataframe", dataframe_id)
        except ValueError as error:
            raise ValueError(f"{src}: [dataframes.{dataframe_id}]: {error}") from None
        if doc_mode is not None:
            dataframe_manifest["_doc_mode"] = doc_mode
            dataframe_manifest["_doc_value"] = doc_value
        try:
            validate_series(dataframe_manifest, dataframe_id)
        except ValueError as error:
            raise ValueError(f"{src}: {error}") from None

    # Process charts (depends_on is optional and validated uniformly below)
    from chartbook import textcharts

    for chart_id in manifest.get("charts", {}):
        chart_manifest = manifest["charts"][chart_id]
        src = source_map.get(("charts", chart_id), base_dir / "chartbook.toml")
        try:
            if textcharts.is_text(chart_manifest, chart_id):
                textcharts.read_spec(chart_id, chart_manifest)
            for key in ("caption", "sources_line"):
                textcharts.check_text(key, chart_manifest.get(key))
        except textcharts.TextChartError as error:
            raise ValueError(f"{src}: [charts.{chart_id}]: {error}") from None
        if "tags" in chart_manifest:
            chart_manifest["tags"] = tags_as_written(chart_manifest["tags"])
        if "preview_path" in chart_manifest and chart_manifest["preview_path"] is not None:
            if not isinstance(chart_manifest["preview_path"], str) or not chart_manifest["preview_path"].strip():
                raise ValueError(f"{src}: [charts.{chart_id}]: 'preview_path' must be a non-empty relative path.")
            chart_manifest["_resolved_preview_path"] = Path(os.path.normpath(base_dir / chart_manifest["preview_path"]))
        try:
            doc_mode, doc_value = validate_doc_fields(chart_manifest, "chart", chart_id)
        except ValueError as error:
            raise ValueError(f"{src}: [charts.{chart_id}]: {error}") from None
        if doc_mode is not None:
            chart_manifest["_doc_mode"] = doc_mode
            chart_manifest["_doc_value"] = doc_value

    try:
        scripts = read_scripts(raw_manifest)
    except ValueError as error:
        raise ValueError(f"{base_dir / 'chartbook.toml'}: {error}") from None
    if scripts or "scripts" in raw_manifest:
        manifest["scripts"] = scripts
    if BUILD_SCRIPT in scripts:
        # One build script, wherever it was written: pages and the policy
        # read it from the project table
        manifest["project"]["build"] = scripts[BUILD_SCRIPT]

    # Before depends_on validation, which may reference dependencies
    if "dependencies" in manifest:
        try:
            manifest["dependencies"] = validate_dependencies(
                manifest["dependencies"], base_dir
            )
        except ValueError as error:
            source = base_dir / "chartbook.toml"
            raise type(error)(f"{source}: {error}") from None

    validate_models(manifest, base_dir, source_map=source_map)
    validate_files(manifest, base_dir)
    validate_tables(manifest, base_dir, source_map=source_map)
    validate_claims(manifest, base_dir, source_map=source_map, stored_version=stored_version)
    validate_depends_on(manifest, base_dir, source_map=source_map, stored_version=stored_version)
    validate_verified_by_all(manifest, base_dir, source_map=source_map)

    return manifest


def expand_project_globs(
    patterns: list,
    base_dir: Union[str, Path],
    *,
    field: str = "includes",
    source: str = "chartbook.toml",
) -> list[Path]:
    """Expand a ``[project]`` list of relative file paths or globs safely in deterministic order.

    Enforces ``safe_relative``, rejects backslashes, and refuses any matched
    file or symlink escaping *base_dir*.
    """
    from chartbook.hashing import escapes
    from chartbook.snapshot import safe_relative

    base = Path(base_dir).resolve()
    if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
        raise ValueError(f"{source}: [project] {field} must be a list of relative paths or globs.")

    matched: list[Path] = []
    seen: set[Path] = set()
    for idx, pat in enumerate(patterns):
        where = f"[project] {field}[{idx}]"
        if not pat.strip():
            raise ValueError(f"{source}: {where} cannot be empty.")
        if "\\" in pat:
            raise ValueError(_backslash_said(source, where, pat))
        if safe_relative(pat) is None:
            raise ValueError(
                f"{source}: {where} = {pat!r} is not a plain relative path inside the pipeline folder."
            )
        if is_glob_pattern(pat):
            from chartbook.utils import glob_files

            # Not glob.glob: it walks into a folder that is a link, round a loop of them without end
            candidates = sorted((Path(m) for m in glob_files(base, pat)), key=lambda p: p.as_posix())
        else:
            cand = base / pat
            if not cand.is_file():
                raise ValueError(f"{source}: {where} = {pat!r} does not exist.")
            candidates = [cand]
        for cand in candidates:
            if escapes(cand, base) is not None:
                raise ValueError(
                    f"{source}: {where} matched {cand}, which escapes the pipeline directory {base}."
                )
            resolved = cand.resolve()
            if resolved not in seen:
                seen.add(resolved)
                matched.append(resolved)
    return sorted(matched, key=lambda p: p.relative_to(base).as_posix())


#: Cache for :func:`read_merged_manifest_with_files`. Always re-expands include globs on disk
#: before reusing a cached entry so ``chartbook docs build --watch`` sees newly created ``.toml`` files.
_merged_manifest_cache: dict[tuple[Path, bool, bool], tuple] = {}


def _file_stamp(path: Path) -> tuple[str, int, int]:
    st = path.stat()
    return (str(path), st.st_mtime_ns, st.st_size)


def _expand_include_files(
    patterns: list,
    base: Path,
    root_toml: Path,
    *,
    field: str = "includes",
    source: str,
) -> tuple[list[Path], list[str]]:
    """Expand ``[project] includes`` patterns, excluding ``chartbook.toml`` from glob self-inclusion."""
    from chartbook.hashing import escapes
    from chartbook.snapshot import safe_relative

    if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
        raise ValueError(f"{source}: [project] {field} must be a list of relative paths or globs.")

    root_resolved = root_toml.resolve()
    matched: list[Path] = []
    seen: set[Path] = set()
    empty_patterns: list[str] = []

    for idx, pat in enumerate(patterns):
        where = f"[project] {field}[{idx}]"
        if not pat.strip():
            raise ValueError(f"{source}: {where} cannot be empty.")
        if "\\" in pat:
            raise ValueError(_backslash_said(source, where, pat))
        if safe_relative(pat) is None:
            raise ValueError(
                f"{source}: {where} = {pat!r} is not a plain relative path inside the pipeline folder."
            )
        if is_glob_pattern(pat):
            from chartbook.utils import glob_files

            # Not glob.glob: it walks into a folder that is a link, round a loop of them without end
            candidates = [Path(m) for m in glob_files(base, pat) if Path(m).resolve() != root_resolved]
            if not candidates:
                empty_patterns.append(pat)
        else:
            cand = base / pat
            if cand.exists() and cand.resolve() == root_resolved:
                raise ValueError(
                    f"{source}: {where} = {pat!r} cannot include chartbook.toml itself."
                )
            if not cand.is_file():
                raise ValueError(f"{source}: {where} = {pat!r} does not exist.")
            candidates = [cand]
        for cand in candidates:
            if escapes(cand, base) is not None:
                raise ValueError(
                    f"{source}: {where} matched {cand}, which escapes the pipeline directory {base}."
                )
            resolved = cand.resolve()
            if resolved == root_resolved:
                continue
            if resolved not in seen:
                seen.add(resolved)
                matched.append(resolved)

    matched.sort(key=lambda p: p.relative_to(base).as_posix())
    return matched, empty_patterns


def read_merged_manifest_with_files(
    base_dir: Union[str, Path],
    *,
    stored_version: Optional[bool] = None,
    raw_root: Optional[dict] = None,
) -> tuple[dict, dict[tuple[str, str], Path], list[Path], list[str]]:
    """Read ``chartbook.toml`` and merge all ``[project] includes`` into one pure TOML dict.

    Returns ``(merged_pure_dict, source_map, included_files, empty_include_patterns)``:
    - ``merged_pure_dict`` contains ONLY pure TOML values (never ``_source_file``), so
      ``tomli_w.dumps()`` and ``spec_hash`` stay completely clean.
    - ``source_map`` maps ``(section_table, asset_name) -> Path`` of the declaring file.
    - ``included_files`` lists all matched included ``.toml`` files in deterministic order.
    - ``empty_include_patterns`` lists glob patterns in ``includes`` that matched zero files.

    Always re-expands ``[project] includes`` globs on disk before hitting the cache so
    ``chartbook docs build --watch`` sees newly created ``.toml`` files immediately.
    """
    from chartbook.config import stored_version_build
    from chartbook.identity import read_version_file

    base = Path(base_dir).resolve()
    if stored_version is None:
        stored_version = bool(read_version_file(base))
    reading_stored = stored_version_build()
    catalog_toml = base / "catalog.toml"
    if catalog_toml.is_file() and raw_root is None:
        return copy.deepcopy(_read_manifest_file(base)), {}, [], []

    root_toml = base / "chartbook.toml"
    if raw_root is None and not root_toml.is_file():
        from chartbook.errors import no_manifest_said

        raise FileNotFoundError(no_manifest_said(base_dir))

    # Fast cache check when reading from disk (not when caller passes an in-memory raw_root override)
    root_stamp: Optional[tuple[int, int]] = None
    if raw_root is None and root_toml.is_file():
        st = root_toml.stat()
        root_stamp = (st.st_mtime_ns, st.st_size)
        cache_key = (root_toml, stored_version, reading_stored)
        cached = _merged_manifest_cache.get(cache_key)
        if cached is not None:
            c_root_stamp, c_patterns, c_extra_stamps, c_empty, c_review_stamps, c_merged, c_smap, c_files = cached
            if c_root_stamp == root_stamp:
                if not c_patterns:
                    return copy.deepcopy(c_merged), dict(c_smap), list(c_files), list(c_empty)
                try:
                    now_files, now_empty = _expand_include_files(
                        c_patterns, base, root_toml, source=str(root_toml)
                    )
                    now_stamps = tuple(_file_stamp(p) for p in now_files)
                    from chartbook.reviews import discover_review_files

                    now_reviews = discover_review_files(c_merged, base, source=str(root_toml))
                    now_review_stamps = tuple(_file_stamp(p) for p in now_reviews)
                    if (
                        now_stamps == c_extra_stamps
                        and now_empty == c_empty
                        and now_review_stamps == c_review_stamps
                    ):
                        return copy.deepcopy(c_merged), dict(c_smap), list(c_files), list(c_empty)
                except (OSError, ValueError):
                    pass

    raw = raw_root if raw_root is not None else _read_manifest_file(base)
    project = raw.get("project") if isinstance(raw.get("project"), dict) else {}

    # Reject legacy [project] claims on working manifests; translate on stored_version
    patterns: list = []
    if "claims" in project:
        if not stored_version:
            from chartbook.upgrade import upgrade_said

            raise ValueError(
                f"{root_toml}: [project] claims is [project] includes since ChartBook 0.7.0. {upgrade_said(base)}"
            )
        legacy_claims = project.get("claims")
        if isinstance(legacy_claims, list):
            patterns.extend(legacy_claims)
    if "includes" in project and project["includes"] is not None:
        inc_val = project["includes"]
        if not isinstance(inc_val, list):
            raise ValueError(f"{root_toml}: [project] includes must be a list of relative paths or globs.")
        patterns.extend(inc_val)

    # Build pure merged dict (strip loader-only keys like base_dir if caller passed raw_manifest)
    merged: dict = {
        k: copy.deepcopy(v)
        for k, v in raw.items()
        if k not in ("base_dir", "pipeline_base_dir") and not (isinstance(k, str) and k.startswith("_"))
    }
    source_map: dict[tuple[str, str], Path] = {}
    origin_label: dict[tuple[str, str], str] = {}
    seen_folded: dict[tuple[str, str], tuple[str, str]] = {}

    for section in ENTITY_SECTIONS:
        entries = merged.get(section)
        if isinstance(entries, dict):
            for name in entries:
                source_map[(section, name)] = root_toml
                origin_label[(section, name)] = "chartbook.toml"
                seen_folded.setdefault((section, str(name).casefold()), (name, "chartbook.toml"))

    matched_files: list[Path] = []
    empty_patterns: list[str] = []
    review_files: list[Path] = []

    if patterns:
        matched_files, empty_patterns = _expand_include_files(
            patterns, base, root_toml, field="includes", source=str(root_toml)
        )
        # Refuse overlap with review files ([project] reviews or default reviews/*.toml)
        try:
            from chartbook.reviews import discover_review_files

            review_files = discover_review_files(raw, base, source=str(root_toml))
        except ValueError:
            review_files = []
        review_set = {p.resolve() for p in review_files}
        for inc_file in matched_files:
            if inc_file.resolve() in review_set:
                raise ValueError(
                    f"{inc_file}: included manifest file overlaps with review files ([project] reviews or "
                    f"default reviews/*.toml). Keep [[review]] files out of [project] includes."
                )

        allowed_sections = frozenset(ENTITY_SECTIONS)
        for inc_file in matched_files:
            rel_name = inc_file.relative_to(base).as_posix()
            parsed = _parse_toml_file(inc_file)
            if detect_v1_format(parsed):
                raise V1FormatError(inc_file, base)
            bad_sections = sorted(k for k in parsed if k not in allowed_sections)
            if bad_sections:
                if "project" in bad_sections:
                    inc_proj = parsed.get("project")
                    if isinstance(inc_proj, dict) and "includes" in inc_proj:
                        raise ValueError(
                            f"{inc_file}: recursive [project] includes is not allowed in included manifest files."
                        )
                    raise ValueError(
                        f"{inc_file}: included manifest files may only declare asset sections "
                        f"({', '.join(ENTITY_SECTIONS)}); [project] belongs in chartbook.toml."
                    )
                if "review" in bad_sections:
                    raise ValueError(
                        f"{inc_file}: contains [[review]] entries, which belong in review files "
                        f"(reviews/*.toml or [project] reviews), not [project] includes."
                    )
                # Most often a data file the glob caught: a table's .toml, a claim's data_path
                pattern_said = ", ".join(repr(p) for p in patterns if isinstance(p, str))
                raise ValueError(
                    f"{inc_file}: this looks like a data file (a table's or a claim's values), not a manifest: "
                    f"its top-level {'key is' if len(bad_sections) == 1 else 'keys are'} {', '.join(bad_sections)}, "
                    f"and an included file declares asset tables only ({', '.join(ENTITY_SECTIONS)}). "
                    f"Narrow [project] includes ({pattern_said}) so it matches manifest files alone, "
                    f'e.g. includes = ["./manifests/*.toml"], with data files kept elsewhere.'
                )

            for section, entries in parsed.items():
                if entries is None:
                    continue
                if not isinstance(entries, dict):
                    raise ValueError(section_that_is_no_table({section: entries}, str(inc_file)))
                if section in merged and not isinstance(merged[section], dict):
                    raise ValueError(section_that_is_no_table({section: merged[section]}, str(root_toml)))
                target_table = merged.setdefault(section, {})
                for name, entry in entries.items():
                    if (section, name) in origin_label:
                        raise ValueError(
                            f"{inc_file}: duplicate [{section}.{name}] "
                            f"(already declared in {origin_label[(section, name)]})."
                        )
                    folded_key = (section, str(name).casefold())
                    if folded_key in seen_folded:
                        prev_name, prev_origin = seen_folded[folded_key]
                        raise ValueError(
                            f"{inc_file}: [{section}.{name}] collides in letter case with "
                            f"[{section}.{prev_name}] (declared in {prev_origin}). Rename one of them."
                        )
                    target_table[name] = copy.deepcopy(entry)
                    source_map[(section, name)] = inc_file
                    origin_label[(section, name)] = rel_name
                    seen_folded[folded_key] = (name, rel_name)

    if root_stamp is not None:
        extra_stamps = tuple(_file_stamp(p) for p in matched_files)
        review_stamps = tuple(_file_stamp(p) for p in review_files)
        _merged_manifest_cache[(root_toml, stored_version, reading_stored)] = (
            root_stamp,
            list(patterns),
            extra_stamps,
            list(empty_patterns),
            review_stamps,
            copy.deepcopy(merged),
            dict(source_map),
            list(matched_files),
        )

    return merged, source_map, matched_files, empty_patterns


def read_merged_manifest(base_dir: Union[str, Path]) -> tuple[dict, dict[tuple[str, str], Path]]:
    """Single pure merged manifest reader for ``chartbook.toml`` + ``[project] includes``.

    Returns ``(merged_pure_toml_dict, source_map)`` without mutating ``_source_file``
    into asset dicts, so ``tomli_w.dumps()`` and ``spec_hash`` stay clean.
    """
    merged, source_map, _, _ = read_merged_manifest_with_files(base_dir)
    return merged, source_map


#: Recommended upper size for inline [claims.x.data] / [tables.x.data] before emitting a gentle non-blocking tip.
_INLINE_VALUES_TIP_KEYS = 15
_INLINE_VALUES_TIP_LINES = 40

#: Supported structured data file extensions for Tier 2/3 tables.
TABLE_DATA_EXTENSIONS = frozenset({".csv", ".toml"})

#: Supported display exhibit extensions for Tier 1/3 tables.
TABLE_DISPLAY_EXTENSIONS = frozenset({".tex", ".html", ".htm", ".md", ".png", ".svg", ".pdf"})


def _validate_units_and_bounds_maps(
    entry: dict,
    *,
    where: str,
    allow_maps: bool,
    context_hint: str,
) -> None:
    """Validate optional per-column ``units`` and ``bounds`` maps on CSV tables."""
    from chartbook import units as units_mod

    parsed_col_units: dict[str, units_mod.UnitSpec] = {}
    if "units" in entry and entry["units"] is not None:
        if not allow_maps:
            raise ValueError(f"{where}: top-level 'units' map is only valid on CSV tables. {context_hint}")
        if not isinstance(entry["units"], dict):
            raise ValueError(f"{where}: 'units' must be a table mapping column names to unit strings.")
        for col, ustr in entry["units"].items():
            if not isinstance(ustr, str):
                raise ValueError(f"{where}: units.{col} must be a unit string, got {type(ustr).__name__}.")
            try:
                parsed_col_units[col] = units_mod.parse_unit(ustr)
            except units_mod.UnitError as err:
                raise ValueError(f"{where}: units.{col}: {err}") from err

    if "bounds" in entry and entry["bounds"] is not None:
        if not allow_maps:
            raise ValueError(f"{where}: top-level 'bounds' map is only valid on CSV tables. {context_hint}")
        if not isinstance(entry["bounds"], dict):
            raise ValueError(f"{where}: 'bounds' must be a table mapping column names to bounds.")
        for col, bspec in entry["bounds"].items():
            b_str = bspec if isinstance(bspec, str) else None
            r_dict = bspec if isinstance(bspec, dict) else None
            if b_str is None and r_dict is None:
                raise ValueError(
                    f"{where}: bounds.{col} must be a bound name string or range table {{ min = ..., max = ... }}."
                )
            try:
                units_mod.validate_bounds_spec(
                    parsed_col_units.get(col),
                    bounds=b_str,
                    range_spec=r_dict,
                    where=f"{where}.bounds.{col}",
                )
            except units_mod.UnitError as err:
                raise ValueError(str(err)) from err


def validate_tables(
    manifest: dict,
    base_dir: Path,
    source_map: Optional[Mapping[tuple[str, str], Path]] = None,
) -> dict:
    """Validate a pipeline's ``[tables.<id>]`` entries across Tiers 1, 2, and 3."""
    from chartbook import claims as claims_mod

    tables_map = manifest.get("tables")
    if not tables_map:
        return {}
    base = Path(base_dir)
    default_source = base / "chartbook.toml"
    source_map = source_map or {}

    for table_id, entry in tables_map.items():
        source = source_map.get(("tables", table_id), default_source)
        where = f"{source}: [tables.{table_id}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{where} must be a table with at least a 'path'.")
        if not ID_COMPONENT_PATTERN.match(table_id):
            raise ValueError(
                f"{where}: {table_id!r} is not a legal table key. A key becomes part of an address "
                f"('table/<key>'), so it must match [A-Za-z0-9._-]+."
            )

        declared_path = entry.get("path")
        if not isinstance(declared_path, str) or not declared_path.strip():
            raise ValueError(
                f"{where} has no 'path'. Say where the table file is, e.g. "
                f'path = "./_output/{table_id}.tex" or path = "./tables/{table_id}.csv".'
            )
        entry["_resolved_path"] = Path(os.path.normpath(base / declared_path))

        # Optional docs vs docs_path
        try:
            doc_mode, doc_value = validate_doc_fields(entry, "table", table_id)
        except ValueError as err:
            raise ValueError(f"{where}: {err}") from None
        if doc_mode is not None:
            entry["_doc_mode"] = doc_mode
            entry["_doc_value"] = doc_value

        if entry.get("preview_path"):
            if not isinstance(entry["preview_path"], str) or not entry["preview_path"].strip():
                raise ValueError(f"{where}: 'preview_path' must be a non-empty relative path.")
            entry["_resolved_preview_path"] = Path(os.path.normpath(base / entry["preview_path"]))

        has_data = "data" in entry and entry["data"] is not None
        has_data_path = "data_path" in entry and entry["data_path"] is not None
        if has_data and has_data_path:
            raise ValueError(f"{where} declares both 'data' and 'data_path'. Only one is allowed.")

        path_ext = Path(declared_path).suffix.lower()
        is_csv_data = False

        if path_ext in TABLE_DATA_EXTENSIONS:
            # Tier 2: Data-First Table
            if has_data or has_data_path:
                raise ValueError(
                    f"{where}: path {declared_path!r} is already a structured data file ({path_ext}); "
                    f"do not also declare 'data' or 'data_path'."
                )
            entry["_tier"] = 2
            entry["_data_format"] = "csv" if path_ext == ".csv" else "toml"
            is_csv_data = path_ext == ".csv"
        else:
            if path_ext not in TABLE_DISPLAY_EXTENSIONS:
                allowed = ", ".join(sorted(TABLE_DISPLAY_EXTENSIONS | TABLE_DATA_EXTENSIONS))
                raise ValueError(
                    f"{where}: unsupported table file extension {path_ext or '(none)'!r} for path {declared_path!r}. "
                    f"Supported extensions: {allowed}."
                )
            if has_data_path:
                dp = entry["data_path"]
                if not isinstance(dp, str) or not dp.strip():
                    raise ValueError(f"{where}: 'data_path' must be a non-empty relative path.")
                dp_ext = Path(dp).suffix.lower()
                if dp_ext not in TABLE_DATA_EXTENSIONS:
                    raise ValueError(
                        f"{where}: 'data_path' ({dp!r}) must be a .toml or .csv file."
                    )
                entry["_tier"] = 3
                entry["_data_format"] = "csv" if dp_ext == ".csv" else "toml"
                entry["_resolved_data_path"] = Path(os.path.normpath(base / dp))
                is_csv_data = dp_ext == ".csv"
            elif has_data:
                raw_data = entry["data"]
                if not isinstance(raw_data, dict):
                    raise ValueError(f"{where}: 'data' must be a table of key = value entries.")
                claims_mod.parse_toml_payload(raw_data, where=f"{where}.data")
                entry["_tier"] = 3
                entry["_data_format"] = "inline"
            else:
                entry["_tier"] = 1
                entry["_data_format"] = "display"

        # key_col / key_cols validation (CSV tables only)
        has_key_col = "key_col" in entry and entry["key_col"] is not None
        has_key_cols = "key_cols" in entry and entry["key_cols"] is not None
        if is_csv_data:
            if has_key_col and has_key_cols:
                raise ValueError(
                    f"{where} declares both 'key_col' and 'key_cols'. Use one of them."
                )
            if not has_key_col and not has_key_cols:
                raise ValueError(
                    f"{where}: CSV tables require 'key_col' (e.g. key_col = \"portfolio\") "
                    f'or \'key_cols\' (e.g. key_cols = ["panel", "model"]).'
                )
            if has_key_col:
                kc = entry["key_col"]
                if not isinstance(kc, str) or not kc.strip():
                    raise ValueError(f"{where}: 'key_col' must be a non-empty column name string.")
                if not ID_COMPONENT_PATTERN.match(kc):
                    raise ValueError(f"{where}: key_col {kc!r} must match [A-Za-z0-9._-]+.")
                entry["_key_cols"] = [kc]
            else:
                kcs = entry["key_cols"]
                if not isinstance(kcs, list) or not kcs or not all(isinstance(c, str) and c.strip() for c in kcs):
                    raise ValueError(f"{where}: 'key_cols' must be a non-empty list of column name strings.")
                if len(set(kcs)) != len(kcs):
                    raise ValueError(f"{where}: 'key_cols' contains duplicate column names: {kcs!r}.")
                for kc in kcs:
                    if not ID_COMPONENT_PATTERN.match(kc):
                        raise ValueError(f"{where}: key_cols entry {kc!r} must match [A-Za-z0-9._-]+.")
                entry["_key_cols"] = list(kcs)
        else:
            if has_key_col or has_key_cols:
                bad = "key_col" if has_key_col else "key_cols"
                raise ValueError(f"{where}: '{bad}' is only valid on CSV tables, not {entry['_data_format']} tables.")

        _validate_units_and_bounds_maps(
            entry,
            where=where,
            allow_maps=is_csv_data,
            context_hint="For TOML tables, co-locate unit/bounds/range inside each value: { value = ..., unit = ... }.",
        )

        if "tags" in entry:
            entry["tags"] = tags_as_written(entry["tags"], where=where)

    return tables_map


def validate_claims(
    manifest: dict,
    base_dir: Path,
    source_map: Optional[Mapping[tuple[str, str], Path]] = None,
    *,
    stored_version: bool = False,
) -> dict:
    """Validate a pipeline's ``[claims.<id>]`` tables (inline and from ``[project] includes``).

    Enforces:
    - Required ``body`` or ``body_path`` (mutually exclusive)
    - At most one of ``data_path`` or inline ``data`` (mutually exclusive)
    - Inline ``data`` parsed & validated (with gentle non-blocking tip when long)
    """
    from chartbook import claims as claims_mod
    from chartbook import shown

    claims_table = manifest.get("claims")
    if not claims_table:
        return {}
    base = Path(base_dir)
    default_source = base / "chartbook.toml"
    source_map = source_map or {}

    for claim_id, entry in claims_table.items():
        source = source_map.get(("claims", claim_id), default_source)
        where = f"{source}: [claims.{claim_id}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{where} must be a table with at least a 'body' or 'body_path'.")
        if not ID_COMPONENT_PATTERN.match(claim_id):
            raise ValueError(
                f"{where}: {claim_id!r} is not a legal claim key. A key becomes part of an address "
                f"('claim/<key>'), so it must match [A-Za-z0-9._-]+."
            )

        # Body: required, body vs body_path mutually exclusive
        has_body = "body" in entry and entry["body"] is not None
        has_body_path = "body_path" in entry and entry["body_path"] is not None
        if has_body and has_body_path:
            raise ValueError(f"{where} has both 'body' and 'body_path'. Only one is allowed.")
        if not has_body and not has_body_path:
            raise ValueError(
                f'{where} must declare either body = "..." or body_path = "./claims/{claim_id}.md".'
            )
        if has_body:
            _require_string(entry["body"], where, "body", "The 10-year yield peaked at [4.98%](#peak_yield).")
            if not entry["body"].strip():
                raise ValueError(f"{where}: 'body' cannot be empty.")
        else:
            _require_string(entry["body_path"], where, "body_path", f"./claims/{claim_id}.md")
            if not entry["body_path"].strip():
                raise ValueError(f"{where}: 'body_path' cannot be empty.")
            entry["_resolved_body_path"] = Path(os.path.normpath(base / entry["body_path"]))

        try:
            shown.check_entry(entry)
        except shown.ShownError as error:
            raise ValueError(f"{where}: {error}") from None

        # Optional docs vs docs_path
        if entry.get("docs") and entry.get("docs_path"):
            raise ValueError(f"{where} has both 'docs' and 'docs_path'. Only one is allowed.")

        # Payload format: at most one of data_path or inline data (stored_version may carry legacy table_path)
        payload_keys = [
            k for k in ("data_path", "data", *(("table_path",) if stored_version else ()))
            if k in entry and entry[k] is not None
        ]
        if len(payload_keys) > 1:
            raise ValueError(
                f"{where} declares {' and '.join(payload_keys)}. "
                f"A claim may have at most one of 'data_path' or inline 'data'."
            )

        if "data_path" in payload_keys:
            if not isinstance(entry["data_path"], str) or not entry["data_path"].strip():
                raise ValueError(f"{where}: 'data_path' must be a non-empty relative path.")
            entry["_resolved_data_path"] = Path(os.path.normpath(base / entry["data_path"]))
        elif "data" in payload_keys:
            raw_vals = entry["data"]
            if not isinstance(raw_vals, dict):
                raise ValueError(f"{where}: 'data' must be a table of key = value entries.")
            parsed_vals = claims_mod.parse_toml_payload(raw_vals, where=f"{where}.data")
            n_keys = len(parsed_vals)
            est_lines = len(claims_mod.serialize_toml_payload(parsed_vals).splitlines())
            if n_keys > _INLINE_VALUES_TIP_KEYS or est_lines > _INLINE_VALUES_TIP_LINES:
                warnings.warn(
                    f"{where}: inline [claims.{claim_id}.data] has {n_keys} keys (~{est_lines} lines). "
                    f"Tip: consider moving it to a separate data_path = \"./claims/data/{claim_id}.toml\" file "
                    f"to keep your manifest concise.",
                    UserWarning,
                    stacklevel=2,
                )

        if not stored_version:
            _validate_units_and_bounds_maps(
                entry,
                where=where,
                allow_maps=False,
                context_hint="For TOML claims, co-locate unit/bounds/range inside each value: { value = ..., unit = ... }. "
                "For CSV tables with column units/bounds, use [tables.*].",
            )

        if "tags" in entry:
            entry["tags"] = tags_as_written(entry["tags"], where=where)

    return claims_table


def _check_depends_on_cycles(
    manifest: dict,
    default_source: str,
    source_map: Optional[Mapping[tuple[str, str], Path]] = None,
) -> None:
    """Enforce that local ``depends_on`` edges across all 8 asset kinds form a strict DAG."""

    graph: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for kind in KINDS:
        table = KIND_TABLES[kind]
        for name, entry in (manifest.get(table) or {}).items():
            if not isinstance(entry, dict):
                continue
            deps = [
                (ref.kind, ref.name)
                for ref in (entry.get("_depends_on") or [])
                if ref.is_local
            ]
            graph[(kind, name)] = deps

    state: dict[tuple[str, str], int] = {}  # 0=unvisited, 1=visiting, 2=done
    path: list[tuple[str, str]] = []

    def dfs(node: tuple[str, str]) -> None:
        state[node] = 1
        path.append(node)
        for nxt in graph.get(node, ()):
            if nxt not in graph:
                continue
            st = state.get(nxt, 0)
            if st == 1:
                idx = path.index(nxt)
                cycle = " -> ".join(f"{k}/{n}" for k, n in [*path[idx:], nxt])
                src = (source_map or {}).get((KIND_TABLES[node[0]], node[1]), default_source)
                raise ValueError(
                    f"{src}: circular depends_on: {cycle}. "
                    f"Asset dependency lineage must be acyclic (a DAG)."
                )
            if st == 0:
                dfs(nxt)
        path.pop()
        state[node] = 2

    for node in sorted(graph):
        if state.get(node, 0) == 0:
            dfs(node)


def validate_depends_on(
    manifest: dict,
    base_dir: Path,
    source_map: Optional[Mapping[tuple[str, str], Path]] = None,
    *,
    stored_version: bool = False,
) -> None:
    """Validate ``depends_on = [...]`` uniformly across all 8 asset kinds and enforce an 8-kind DAG."""
    from chartbook.resolve import PipelineNotFoundError, locate_pipeline, parse_declared_ref

    base = Path(base_dir)
    default_source = base / "chartbook.toml"
    source_map = source_map or {}
    dependencies = manifest.get("dependencies") or {}

    declared_local: dict[str, set[str]] = {
        kind: set((manifest.get(tbl) or {}).keys())
        for kind, tbl in KIND_TABLES.items()
    }

    for kind in KINDS:
        table = KIND_TABLES[kind]
        entries = manifest.get(table) or {}
        if not isinstance(entries, dict):
            continue
        for asset_name, entry in entries.items():
            if not isinstance(entry, dict):
                continue
            source = source_map.get((table, asset_name), default_source)
            where = f"{source}: [{table}.{asset_name}]"
            depends_on = entry.get("depends_on", [])
            if not isinstance(depends_on, list) or not all(isinstance(item, str) for item in depends_on):
                raise ValueError(
                    f"{where}: 'depends_on' must be a list of explicit asset references, e.g. "
                    f'depends_on = ["dataframe/treasury_rates"].'
                )
            refs = []
            for text in depends_on:
                try:
                    reference = parse_declared_ref(text, require_kind=not stored_version)
                except ValueError as err:
                    raise type(err)(f"{where}: depends_on: {err}") from None
                if reference.is_local:
                    if reference.kind == kind and reference.name == asset_name:
                        raise ValueError(
                            f"{where}: depends_on cannot reference itself ('{kind}/{asset_name}')."
                        )
                    if reference.name not in declared_local.get(reference.kind, set()):
                        if stored_version:
                            continue  # e.g. a chart omitted by too_long in a historical snapshot
                        declared = ", ".join(sorted(declared_local.get(reference.kind, set()))) or "(none)"
                        shade_datas = [one.get("data").strip() for one in (entry.get("shade") if isinstance(entry.get("shade"), list) else ()) if isinstance(one, Mapping) and isinstance(one.get("data"), str)]
                        data_ref = entry.get("data").strip() if isinstance(entry.get("data"), str) else None
                        named_by = "data" if kind == "chart" and data_ref == text else "shade" if kind == "chart" and text in shade_datas else "depends_on"  # which textcharts.expand puts in it
                        raise ValueError(
                            f"{where}: {named_by} names {text!r}, which is not declared in "
                            f"[{KIND_TABLES[reference.kind]}] (declared: {declared})."
                        )
                else:
                    try:
                        locate_pipeline(reference.pipeline_id, dependencies=dependencies)
                    except PipelineNotFoundError:
                        if stored_version:
                            continue
                        from chartbook.missing import _quoted
                        from chartbook.run import in_its_folder

                        raise ValueError(
                            f"{where}: depends_on names {text!r}, but pipeline {reference.pipeline_id!r} "
                            f"is not declared in [dependencies]. To declare it, and pin its newest snapshot:\n"
                            f"  chartbook add {_quoted(reference.pipeline_id)}{in_its_folder(Path(default_source).parent)}"
                        ) from None
                    except KeyError as err:
                        raise ValueError(f"{where}: depends_on: {err.args[0]}") from None
                refs.append(reference)
            entry["_depends_on"] = refs

    if not stored_version:
        _check_depends_on_cycles(manifest, str(default_source), source_map=source_map)


def validate_verified_by_all(
    manifest: dict,
    base_dir: Path,
    source_map: Optional[Mapping[tuple[str, str], Path]] = None,
) -> None:
    """Validate optional ``verified_by`` tables uniformly across all 8 asset kinds."""

    base = Path(base_dir)
    default_source = base / "chartbook.toml"
    source_map = source_map or {}
    lean_theorem_re = re.compile(r"^[A-Za-z_][A-Za-z0-9_'.]*\Z")

    for table in KIND_TABLES.values():
        entries = manifest.get(table) or {}
        if not isinstance(entries, dict):
            continue
        for asset_name, entry in entries.items():
            if not isinstance(entry, dict) or "verified_by" not in entry or entry["verified_by"] is None:
                continue
            source = source_map.get((table, asset_name), default_source)
            where = f"{source}: [{table}.{asset_name}]"
            vlist = entry["verified_by"]
            if not isinstance(vlist, list):
                raise ValueError(f"{where}: 'verified_by' must be a list of verifier tables.")
            for v_idx, item in enumerate(vlist):
                v_where = f"{where}: verified_by[{v_idx}]"
                if not isinstance(item, dict):
                    raise ValueError(f"{v_where} must be a table.")
                tool = item.get("tool")
                if not isinstance(tool, str) or not tool.strip():
                    raise ValueError(f"{v_where} must have a non-empty 'tool' string.")
                tool_name = tool.strip()
                if "timeout" in item and item["timeout"] is not None:
                    tval = item["timeout"]
                    if isinstance(tval, bool) or not isinstance(tval, (int, float)) or tval <= 0:
                        raise ValueError(f"{v_where}: 'timeout' must be a positive number of seconds.")
                if "note" in item and item["note"] is not None and not isinstance(item["note"], str):
                    raise ValueError(f"{v_where}: 'note' must be a string.")
                if tool_name == "pytest":
                    target = item.get("target")
                    if not isinstance(target, str) or not target.strip():
                        raise ValueError(f"{v_where}: pytest verifier requires a non-empty 'target' nodeid.")
                    target_file = target.split("::", 1)[0].strip()
                    if "\\" in target_file:
                        raise ValueError(_backslash_said(source, f"{v_where}.target", target_file))
                elif tool_name == "lean":
                    lfile = item.get("file")
                    lthm = item.get("theorem")
                    if not isinstance(lfile, str) or not lfile.strip():
                        raise ValueError(f"{v_where}: lean verifier requires a non-empty 'file' path.")
                    if "\\" in lfile:
                        raise ValueError(_backslash_said(source, f"{v_where}.file", lfile))
                    if not isinstance(lthm, str) or not lean_theorem_re.match(lthm.strip()):
                        raise ValueError(
                            f"{v_where}: lean verifier requires a valid 'theorem' identifier "
                            f"(matching [A-Za-z_][A-Za-z0-9_'.]*), got {lthm!r}."
                        )
                elif tool_name == "command":
                    run_cmd = item.get("run")
                    if not isinstance(run_cmd, str) or not run_cmd.strip():
                        raise ValueError(f"{v_where}: command verifier requires a non-empty 'run' command string.")
                else:
                    close = difflib.get_close_matches(tool_name, ["pytest", "lean", "command"], n=1)
                    raise ValueError(
                        f"{v_where}: unknown verifier tool {tool_name!r}; a verifier's tool is "
                        "'pytest', 'lean' or 'command'"
                        + (f" (did you mean {close[0]!r}?)" if close else "")
                        + "."
                    )


#: The tables and lists of ``[policy]``, and what one ``[[policy.reviews]]`` rule may say
POLICY_KEYS = ("required", "recommended", "reviews", "units", "dependencies", "locks")
POLICY_REVIEW_KEYS = ("kinds", "scope", "min_count", "match", "label")


def _rules_read(rule: dict, where: str, raw_manifest: dict, source: str) -> list[tuple[str, list[str]]]:
    """What a ``[[policy.reviews]]`` rule asks for: ``method`` or ``text``, with the kinds of asset it asks it of.

    One that says it in a word from before 0.9.2, or with none, is read for
    each of its kinds, so it may be two; a warning gives the lines to write.
    Such a rule is never refused: one in a catalog would stop every project
    of everyone who uses it. A review from before that no longer says what
    the rule asks does not meet it, and the audit says so.

    :raises ValueError: The word is none, or is a new one that an asset of the rule's kinds does not take: no review could ever meet it.
    """
    from chartbook.config import stored_version_build
    from chartbook.reviews import REVIEW_SCOPES, WORDS, scopes_of

    said, kinds = rule.get("scope"), rule["kinds"]
    told = not stored_version_build()  # its owner is told; who builds a site of the snapshot can change nothing
    if told and said is not None and said not in REVIEW_SCOPES:
        raise ValueError(f"{where}: 'scope' must be 'method' or 'text', got {said!r}.")
    if said in WORDS:
        others = [kind for kind in kinds if said not in scopes_of(kind)] if told else []
        if others:
            more = "" if len(others) == len(kinds) else ", in a rule of its own"
            takes = scopes_of(others[0])[0]
            raise ValueError(f'{where}: a {others[0]} takes a {takes} review: write `scope = "{takes}"`{more}.')
        return [(said, list(kinds))]
    # `value`, as no word, was of a claim's sentence and of a file as it is, and of the numbers of any other, which its method
    # makes; `definition` of how an asset is made, and nothing makes a note or a file
    of_texts = ("note", "file") if said == "definition" else ("claim", "note", "file")
    read: dict[str, list[str]] = {}
    for kind in kinds:
        read.setdefault("text" if kind in of_texts else "method", []).append(kind)
    if told:
        written = f'`scope = "{said}"`' if said else "a rule with no `scope`"
        if len(read) == 1:
            as_what, them = f'`scope = "{next(iter(read))}"`', "that"
        else:
            each = (f'`kinds = {jsonfile.dumps(those)}` with `scope = "{word}"`' for word, those in read.items())
            as_what, them = "two rules, " + " and ".join(each), "them"
        same = f"{where}: {written} is read as {as_what}. Write {them}"
        said_so = UserWarning(f"{same}{_once_all_have_it(raw_manifest, source)}")
        setattr(said_so, "same", same)  # a review that is recorded writes `requires_chartbook`, and is no reason to say it again
        warnings.warn(said_so, stacklevel=3)
    return list(read.items())


def _once_all_have_it(raw_manifest: dict, source: str) -> str:
    """When a policy's old word may be changed for the new one, which a ChartBook from before 0.9.2 refuses; a full stop alone where the project asks for a later one already."""
    from chartbook.reviews import SINCE, _reads_this

    project = raw_manifest.get("project") if isinstance(raw_manifest.get("project"), dict) else {}
    if Path(source).name != "chartbook.toml" or project.get("type") == "catalog" or "pipelines" in raw_manifest or "stores" in raw_manifest:
        return f" once everyone who uses it has ChartBook {SINCE}: an earlier one refuses the new word."
    needs = project.get("requires_chartbook")
    if isinstance(needs, str) and needs.strip() and not admits_before(needs, _reads_this()):
        return "."
    return f', and `requires_chartbook = ">={_reads_this()}"` under [project]: an earlier ChartBook refuses the new word.'


def _resolve_policy(raw_manifest: dict, source: str) -> dict:
    """Resolve a [policy] section, filling defaults.

    What a policy writes is all it asks: ``[policy.required]`` lists fail
    ``chartbook run --check``, ``[policy.recommended]`` lists are warned
    about, and a kind it leaves out of ``recommended`` keeps ChartBook's
    recommended fields. Nothing else is required but what
    :data:`chartbook.diagnostics.DEFAULT_REQUIRED_FIELDS` has for a kind the
    policy's ``required`` leaves out: that a chart names its dataframes.

    :param raw_manifest: The raw parsed manifest.
    :param source: Label used in error messages.
    :returns: Dict with per-kind ``required`` and ``recommended`` field lists,
        ``dependencies``, and ``reviews`` and ``units`` where written.
    """
    from chartbook.diagnostics import DEFAULT_RECOMMENDED_FIELDS, DEFAULT_REQUIRED_FIELDS

    policy_raw = raw_manifest.get("policy", {})
    if not isinstance(policy_raw, dict):
        raise ValueError(
            f"{source}: [policy] must be a table, with `[policy.required]` and "
            f"`[policy.recommended]` under it; it is {policy_raw!r}."
        )
    unknown = sorted(set(policy_raw) - {"mode", *POLICY_KEYS})
    if unknown:
        raise ValueError(
            f"{source}: [policy] has unknown {'key' if len(unknown) == 1 else 'keys'} {', '.join(unknown)}. "
            f"Allowed: required, recommended, reviews, units, dependencies, locks."
        )
    if "mode" in policy_raw:
        warnings.warn(
            f"{source}: [policy] mode is no longer read, and can be removed. What [policy.required] lists "
            f"fails `chartbook run --check`; what [policy.recommended] lists is warned about.",
            UserWarning,
            stacklevel=3,
        )

    def field_lists(name: str) -> dict:
        written = policy_raw.get(name, {})
        if not isinstance(written, dict):
            raise ValueError(
                f"{source}: policy.{name} must be a table, `[policy.{name}]`, of "
                f"field lists by kind; it is {written!r}."
            )
        for key, fields in written.items():
            if key not in DEFAULT_RECOMMENDED_FIELDS:
                raise ValueError(
                    f"{source}: unknown policy.{name} key {key!r}. "
                    f"Allowed keys: {sorted(DEFAULT_RECOMMENDED_FIELDS)}."
                )
            # A list of field names, and nothing else: a string would be read
            # as its letters, a table as its keys
            _require_list_of_strings(fields, f"{source}: [policy.{name}]", key, '["name", "description"]')
        return written

    required_raw = field_lists("required")
    recommended_raw = field_lists("recommended")
    required = {kind: list(required_raw.get(kind, DEFAULT_REQUIRED_FIELDS.get(kind, []))) for kind in DEFAULT_RECOMMENDED_FIELDS}
    recommended = {
        kind: [f for f in recommended_raw.get(kind, defaults) if f not in required[kind]]
        for kind, defaults in DEFAULT_RECOMMENDED_FIELDS.items()
    }

    dependencies_raw = policy_raw.get("dependencies", {})
    if not isinstance(dependencies_raw, dict):
        raise ValueError(f"{source}: [policy.dependencies] must be a table, e.g. reviews = \"adopt\".")
    unknown_d = sorted(set(dependencies_raw) - {"reviews"})
    if unknown_d:
        raise ValueError(f"{source}: [policy.dependencies] has unknown {'key' if len(unknown_d) == 1 else 'keys'} {', '.join(unknown_d)}. Allowed: reviews.")
    dep_reviews = dependencies_raw.get("reviews", "own")
    if dep_reviews not in ("own", "adopt"):
        raise ValueError(
            f"{source}: [policy.dependencies] reviews is {dep_reviews!r}: write \"own\" (only reviews in this "
            f"repository count for a dependency's assets) or \"adopt\" (the reviews the dependency commits count too)."
        )
    resolved: dict = {"required": required, "recommended": recommended, "dependencies": {"reviews": dep_reviews}}

    if "reviews" in policy_raw:
        from chartbook.refs import KINDS

        reviews_raw = policy_raw["reviews"]
        if not isinstance(reviews_raw, list):
            raise ValueError(
                f"{source}: policy.reviews must be a list of review rule tables ([[policy.reviews]])."
            )
        rules: list[dict] = []
        allowed_rule_keys = frozenset(POLICY_REVIEW_KEYS)
        for r_idx, rule in enumerate(reviews_raw):
            r_where = f"{source}: policy.reviews[{r_idx}]"
            if not isinstance(rule, dict):
                raise ValueError(f"{r_where} must be a table.")
            unknown_keys = sorted(set(rule) - allowed_rule_keys)
            if unknown_keys:
                raise ValueError(
                    f"{r_where}: unknown {'key' if len(unknown_keys) == 1 else 'keys'} {', '.join(unknown_keys)}. "
                    f"Allowed: {', '.join(sorted(allowed_rule_keys))}."
                )
            kinds = rule.get("kinds")
            if not isinstance(kinds, list) or not kinds or not all(isinstance(k, str) for k in kinds):
                raise ValueError(
                    f"{r_where}: 'kinds' must be a non-empty list of asset kinds, e.g. [\"claim\"]."
                )
            bad_kinds = [k for k in kinds if k not in KINDS]
            if bad_kinds:
                raise ValueError(
                    f"{r_where}: unknown asset {'kind' if len(bad_kinds) == 1 else 'kinds'} {bad_kinds}. Allowed: {sorted(KINDS)}."
                )
            read = _rules_read(rule, r_where, raw_manifest, str(source))
            min_count = rule.get("min_count", 1)
            if isinstance(min_count, bool) or not isinstance(min_count, int) or min_count < 1:
                raise ValueError(f"{r_where}: 'min_count' must be an integer >= 1, got {min_count!r}.")
            match = rule.get("match", {})
            if not isinstance(match, dict):
                raise ValueError(f"{r_where}: 'match' must be a table of field constraints.")
            from chartbook.reviews import normalize_review_value

            normalized_rule: dict = {
                "min_count": min_count,
                # As a review's own fields are held: a TOML date as ISO text, a datetime in UTC with `Z`
                "match": {str(k): normalize_review_value(v, where=f"{r_where}.match.{k}") for k, v in match.items()},
            }
            if "label" in rule:
                if not isinstance(rule["label"], str) or not rule["label"].strip():
                    raise ValueError(f"{r_where}: 'label' must be a non-empty string.")
                normalized_rule["label"] = rule["label"].strip()
            for scope, of_kinds in read:
                # By its place in the file, where a rule before it is read as two
                named = {} if "label" in normalized_rule or len(rules) == r_idx else {"label": f"policy.reviews[{r_idx}] ({scope})"}
                rules.append({"kinds": of_kinds, "scope": scope, **normalized_rule, **named})
        resolved["reviews"] = rules

    if "units" in policy_raw:
        units_raw = policy_raw["units"]
        if not isinstance(units_raw, dict):
            raise ValueError(f"{source}: [policy.units] must be a table.")
        unknown_u = sorted(set(units_raw) - {"require_units"})
        if unknown_u:
            raise ValueError(
                f"{source}: [policy.units] has unknown {'key' if len(unknown_u) == 1 else 'keys'} {', '.join(unknown_u)}. Allowed: require_units."
            )
        req_u = units_raw.get("require_units", False)
        if not isinstance(req_u, bool):
            if not (
                isinstance(req_u, list)
                and all(isinstance(x, str) and x in ("claims", "tables", "series") for x in req_u)
            ):
                raise ValueError(
                    f"{source}: [policy.units] require_units must be true/false or a list of ['claims', 'tables', 'series']."
                )
        resolved["units"] = {"require_units": req_u}

    if "locks" in policy_raw:
        locks_raw = policy_raw["locks"]
        if not isinstance(locks_raw, dict):
            raise ValueError(f"{source}: [policy.locks] must be a table.")
        unknown_l = sorted(set(locks_raw) - {"require_outputs"})
        if unknown_l:
            raise ValueError(
                f"{source}: [policy.locks] has unknown {'key' if len(unknown_l) == 1 else 'keys'} {', '.join(unknown_l)}. Allowed: require_outputs."
            )
        req_o = locks_raw.get("require_outputs", False)
        if not isinstance(req_o, bool):
            raise ValueError(
                f"{source}: [policy.locks] require_outputs = {req_o!r} must be true or false."
            )
        resolved["locks"] = {"require_outputs": req_o}

    return resolved


def effective_lock_output(
    project: dict,
    table: str,
    entry: dict,
    *,
    require_outputs: bool = False,
    auto: bool = False,
) -> Union[bool, str]:
    """Whether and how an asset entry is locked in ``chartbook.lock`` ``outputs``.

    Returns ``True``, ``False``, or ``"bytes"`` (for dataframes pinned byte-for-byte).
    Claims, structured tables, and DuckDB ``table``/``query`` dataframes without ``path``
    return ``False``. Per-asset ``lock_output = false`` always exempts even when
    ``[policy.locks] require_outputs = true``.

    When *auto* is True (auto-locking in ``chartbook run`` and requiredness checks),
    ``[project] lock_outputs = false`` exempts dataframes unless ``require_outputs = true``.
    When *auto* is False (explicit ``chartbook lock outputs`` and orphan checks),
    dataframes remain eligible so explicit locking works and locked entries are never
    falsely flagged as orphans.

    A chart, model or other file is locked only where its entry says ``lock_output = true``:
    ``lock = true`` is about what another pipeline pins, and many such files (a Plotly chart,
    an executed notebook) have other bytes at every build.
    """
    if table in ("claims", "tables"):
        return False
    if table == "dataframes" and (entry.get("table") or entry.get("query")) and not entry.get("path"):
        return False
    if "lock_output" in entry:
        return entry["lock_output"]
    if table == "dataframes":
        if auto:
            return True if (project.get("lock_outputs", True) or require_outputs) else False
        return True
    return False


#: What ``[pipelines."ID"]`` of a ``catalog.toml`` may say
CATALOG_NOTE_KEYS = ("disabled", "repository", "first_commit")

#: Keys inside [pipelines] that configure the registry itself rather than
#: naming a pipeline entry. A pipeline cannot use these as a bare ID.
RESERVED_PIPELINES_KEYS = ("members", "exclude", "disabled")


def _require_string_list(value, key: str, source: str) -> list:
    """Validate that a reserved [pipelines] key holds an array of strings."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(
            f"{source}: pipelines.{key} must be an array of strings, "
            f"e.g. {key} = [\"../my_repos/*\"]. Got: {value!r}"
        )
    return value


def _expand_exclude_patterns(patterns: list, base_dir: Path) -> set:
    """Resolve pipelines.exclude patterns to a set of absolute paths."""
    import glob as glob_module

    excluded = set()
    for pattern in patterns:
        expanded = str(Path(base_dir) / pattern)
        matches = glob_module.glob(os.path.join(glob_module.escape(str(base_dir)), pattern))  # the folder's own [ ] are no pattern
        if matches:
            excluded.update(Path(m).resolve() for m in matches)
        else:
            # A non-matching exclude is harmless; keep the literal path so
            # excluding a not-yet-created directory still works.
            excluded.add(Path(expanded).resolve())
    return excluded


def _discover_member_pipelines(
    members: list,
    exclude: list,
    explicit_entries: dict,
    base_dir: Path,
    source: str,
) -> dict:
    """Expand pipelines.members path patterns into pipeline entries.

    Each discovered directory must hold a v2 pipeline chartbook.toml; its
    catalog key is the derived scoped ID. Glob patterns silently skip
    directories that are not chartbook pipelines (and any catalogs they
    match); a non-glob member path must point at a valid pipeline.

    :returns: Mapping of derived pipeline ID -> entry dict, with a
        ``_member_source`` describing where each came from (for errors).
    Two members that are checkouts of one repository at the same place in
    it (a worktree, a second clone) are one pipeline: the main worktree's
    is listed, else the one found first, and a warning names the other.
    One that is a checkout of an explicit entry's repository is left to
    the entry, with a warning.

    :raises ValueError: With fix-it suggestions, on broken explicit paths,
        v1-format members, or two members deriving the same ID that are
        not one pipeline.
    """
    import glob as glob_module

    from chartbook.identity import checkout_of, derive_pipeline_id, same_pipeline_checked_out

    excluded_paths = _expand_exclude_patterns(exclude, base_dir)
    catalog_dir = Path(base_dir).resolve()

    # Map resolved path -> explicit entry key, so explicit entries override
    # the member that discovered the same directory
    explicit_paths = {}
    for key, entry in explicit_entries.items():
        entry_path = entry.get("path")
        if isinstance(entry_path, str):
            explicit_paths[catalog_entry_dir(base_dir, Path(entry_path))] = key

    discovered = {}
    member_dirs = {}  # the folder of each discovered pipeline, by its ID
    seen_dirs = set()
    for pattern in members:
        is_glob = is_glob_pattern(pattern)
        expanded = str(Path(base_dir) / pattern)
        matches = sorted(glob_module.glob(os.path.join(glob_module.escape(str(base_dir)), pattern)))  # the folder's own [ ] are no pattern
        match_dirs = [Path(m).resolve() for m in matches if Path(m).is_dir()]

        if not match_dirs:
            if is_glob:
                warnings.warn(
                    f"{source}: pipelines.members pattern {pattern!r} matched "
                    f"no directories (searched {expanded}).",
                    UserWarning,
                    stacklevel=2,
                )
                continue
            raise ValueError(
                f"{source}: pipelines.members entry {pattern!r} does not exist "
                f"(resolved to {expanded}).\n"
                f"To fix, do one of:\n"
                f"  - check the path is spelled correctly relative to {catalog_dir}\n"
                f"  - remove {pattern!r} from pipelines.members"
            )

        for member_dir in match_dirs:
            if member_dir in seen_dirs or member_dir in excluded_paths:
                continue
            if member_dir == catalog_dir or member_dir in explicit_paths:
                continue
            seen_dirs.add(member_dir)

            member_toml = member_dir / "chartbook.toml"
            if not member_toml.is_file():
                if is_glob:
                    continue  # not a chartbook project; globs just pass it by
                raise ValueError(
                    f"{source}: pipelines.members entry {pattern!r} has no "
                    f"chartbook.toml (looked in {member_dir}).\n"
                    f"To fix, do one of:\n"
                    f"  - create a chartbook.toml there (an empty file is a valid pipeline)\n"
                    f"  - remove {pattern!r} from pipelines.members"
                )

            try:
                member_raw = _parse_toml_file(member_toml)
            except ValueError as error:
                raise ValueError(f"{source}: catalog member {error}") from None

            if detect_v1_format(member_raw):
                from chartbook.upgrade import upgrade_said

                raise ValueError(
                    f"{source}: catalog member {member_dir} uses the old v1 "
                    f"chartbook.toml format.\n"
                    f"To fix, do one of:\n"
                    f"  - upgrade it: `{upgrade_said(member_dir).split('`')[1]}`\n"
                    f"  - exclude it from this catalog: add "
                    f"\"{pattern if not is_glob else member_dir}\" to pipelines.exclude"
                )

            try:
                member_type = resolve_project_type(member_raw, source=str(member_toml))
            except RequiresChartbookError as error:
                from chartbook.hubs import to_leave_out

                member = derive_pipeline_id(
                    member_raw.get("project") if isinstance(member_raw.get("project"), dict) else {}, member_dir
                )
                leaves_out = to_leave_out(member, base_dir / "catalog.toml")
                raise RequiresChartbookError.of(
                    f"{member}, a member of this catalog,", f"{error.needs}\nTo leave it out until then: {leaves_out}"
                ) from None
            if member_type != "pipeline":
                if is_glob:
                    continue  # catalogs matched by a glob are just skipped
                raise ValueError(
                    f"{source}: pipelines.members entry {pattern!r} points at "
                    f"{member_dir}, which is a catalog, not a pipeline.\n"
                    f"To fix: remove it from pipelines.members (catalogs cannot "
                    f"nest inside catalogs)."
                )

            member_id = derive_pipeline_id(member_raw.get("project", {}), member_dir)
            member_source = f"members pattern {pattern!r}"

            if member_id in discovered:
                other = discovered[member_id]
                # Two checkouts of one repository (a worktree, a second
                # clone) are one pipeline, and the catalog shows it once:
                # from the main worktree, else the one found first
                theirs, mine = checkout_of(member_dirs[member_id]), checkout_of(member_dir)
                if same_pipeline_checked_out(theirs, mine):
                    shown, passed = member_dirs[member_id], member_dir
                    if mine.main and not theirs.main:
                        shown, passed = passed, shown
                    warnings.warn(
                        f"{source}: catalog members {shown} and {passed} are checkouts of one "
                        f"repository, so one pipeline, {member_id!r}: the catalog shows {shown}, and "
                        f"not {passed}. To show {passed} instead, exclude {shown}:  [pipelines] "
                        f"exclude = [\"{shown}\"]; to show both, give one its own [project] id.",
                        UserWarning,
                        stacklevel=2,
                    )
                    if shown != member_dir:
                        continue
                else:
                    raise ValueError(
                        f"{source}: two catalog members resolve to the same pipeline "
                        f"ID {member_id!r}:\n"
                        f"  - {other['path']} (from {other['_member_source']})\n"
                        f"  - {member_dir} (from {member_source})\n"
                        f"To fix, do one of:\n"
                        f"  - give one repo a distinct explicit ID in its own "
                        f"chartbook.toml:  [project] id = \"myscope/{member_id.rsplit('/', 1)[-1]}\"\n"
                        f"  - exclude one path in this catalog:  [pipelines] "
                        f"exclude = [\"{member_dir}\"]"
                    )
            # An entry with no path names a pipeline shown from the store: the
            # folder found here is that pipeline, and fills the entry in
            if member_id in explicit_entries and explicit_entries[member_id].get("path") is not None:
                try:
                    named = catalog_entry_dir(base_dir, resolve_platform_path(explicit_entries[member_id]["path"]))
                except (ValueError, TypeError):
                    named = None
                if named is not None and same_pipeline_checked_out(checkout_of(named), checkout_of(member_dir)):
                    # Another checkout of the explicit entry's repository: the entry wins
                    warnings.warn(
                        f"{source}: catalog member {member_dir} (from {member_source}) is another "
                        f"checkout of the repository of [pipelines.\"{member_id}\"], at {named}, so the "
                        f"same pipeline: the catalog shows the entry's. To show both, give one its own "
                        f"[project] id.",
                        UserWarning,
                        stacklevel=2,
                    )
                    continue
                raise ValueError(
                    f"{source}: catalog member {member_dir} (from {member_source}) "
                    f"derives the ID {member_id!r}, which is already declared as an "
                    f"explicit [pipelines] entry pointing elsewhere.\n"
                    f"To fix, do one of:\n"
                    f"  - point the explicit entry at this directory (then the "
                    f"explicit entry wins)\n"
                    f"  - exclude this path:  [pipelines] exclude = [\"{member_dir}\"]\n"
                    f"  - give the repo a distinct ID in its own chartbook.toml"
                )

            try:
                rel_path = Path(os.path.relpath(member_dir, catalog_dir)).as_posix()
            except ValueError:
                rel_path = Path(member_dir).as_posix()
            discovered[member_id] = {"path": rel_path, "_member_source": member_source}
            member_dirs[member_id] = member_dir

    return discovered


def _apply_disabled_list(entries: dict, disabled_ids: list, source: str) -> None:
    """Remove entries named in pipelines.disabled, warning on unknown IDs."""
    for disabled_id in disabled_ids:
        if disabled_id in entries:
            del entries[disabled_id]
        else:
            suggestion = difflib.get_close_matches(disabled_id, entries.keys(), n=1)
            hint = f" Did you mean {suggestion[0]!r}?" if suggestion else ""
            warnings.warn(
                f"{source}: pipelines.disabled entry {disabled_id!r} does not "
                f"match any pipeline in this catalog.{hint}",
                UserWarning,
                stacklevel=2,
            )


#: What a [pipelines] entry may say: where the pipeline's folder is, and
#: whether the catalog leaves it out. With no path, the catalog shows the
#: pipeline from its snapshots in the store.
PIPELINES_ENTRY_KEYS = ("path", "disabled")


def _check_pipelines_entry(pipeline_id: str, entry: object, source: str) -> dict:
    """A [pipelines] entry as a table of the keys it may have, or an error naming what is wrong.

    A key it may not have is an error, not ignored: an entry with no
    ``path`` means a pipeline shown from the store, so ``pth = "../rates"``
    would otherwise quietly become one.
    """
    if not isinstance(entry, dict):
        raise ValueError(
            f"{source}: [pipelines] \"{pipeline_id}\" is {entry!r}. An entry is the "
            f"path to the pipeline's folder, a table such as {{ path = \"../rates\" }}, "
            f"or {{}} for a pipeline the catalog shows from the store."
        )
    unknown = sorted(set(entry) - set(PIPELINES_ENTRY_KEYS))
    if unknown:
        hints = [difflib.get_close_matches(key, PIPELINES_ENTRY_KEYS, n=1) for key in unknown]
        hint = "".join(f" Did you mean {match[0]!r} for {key!r}?" for key, match in zip(unknown, hints) if match)
        raise ValueError(
            f"{source}: [pipelines] \"{pipeline_id}\" has {', '.join(repr(k) for k in unknown)}, "
            f"which an entry does not take; it takes {' and '.join(repr(k) for k in PIPELINES_ENTRY_KEYS)}.{hint}"
        )
    if "path" in entry and not isinstance(entry["path"], (str, dict)):
        raise ValueError(
            f"{source}: [pipelines] \"{pipeline_id}\" path is {entry['path']!r}; it must be a string, "
            f"or a table of a unix and a windows path."
        )
    if "disabled" in entry and not isinstance(entry["disabled"], bool):
        raise ValueError(
            f"{source}: [pipelines] \"{pipeline_id}\" disabled is {entry['disabled']!r}; it must be true or false."
        )
    return dict(entry)


def _catalog_entries(raw_manifest: dict, base_dir, source: str) -> dict:
    """A catalog's ``[pipelines]`` entries, explicit and discovered, with the disabled ones dropped.

    Each is a table with a ``path`` (None for a pipeline the catalog shows
    from the store), by pipeline ID. No member's manifest is loaded here:
    a discovered member's is parsed for its ID, and that is all.

    :raises ValueError: On a malformed entry or reserved key, or a member
        that cannot be found, with what to do.
    """
    pipelines_raw = raw_manifest.get("pipelines") or {}
    members = pipelines_raw.get("members")
    exclude = pipelines_raw.get("exclude", [])
    disabled_ids = pipelines_raw.get("disabled", [])
    if members is not None:
        members = _require_string_list(members, "members", source)
    exclude = _require_string_list(exclude, "exclude", source)
    disabled_ids = _require_string_list(disabled_ids, "disabled", source)

    # Explicit entries; a plain string value is shorthand for {path = ...}
    entries = {}
    for pipeline_id, entry in pipelines_raw.items():
        if pipeline_id in RESERVED_PIPELINES_KEYS:
            continue
        try:
            validate_pipeline_id(pipeline_id)
        except ValueError as error:
            # Keeps "reserved, not yet supported" distinct from "invalid"
            raise type(error)(f"{source}: [pipelines] {pipeline_id!r}: {error}") from None
        if isinstance(entry, str):
            entry = {"path": entry}
        entries[pipeline_id] = _check_pipelines_entry(pipeline_id, entry, source)

    # Auto-discovered members join the explicit entries, and fill in one
    # that names a pipeline with no folder (keeping whether it is disabled)
    if members is not None:
        found = _discover_member_pipelines(members, exclude, entries, base_dir, source)
        for member_id, member_entry in found.items():
            entries[member_id] = {**entries.get(member_id, {}), **member_entry}

    # Drop disabled pipelines: per-entry flags first, then the ID list
    for pipeline_id in [k for k, v in entries.items() if v.get("disabled", False)]:
        del entries[pipeline_id]
    _apply_disabled_list(entries, disabled_ids, source)
    return entries


def catalog_member_dirs(base_dir) -> dict:
    """The folder of each pipeline of a catalog that is on this machine, by its ID, from the catalog's manifest alone.

    What a build of the catalog would read from this machine, before it
    reads any of it: no member's manifest is loaded, and nothing of a
    member runs. A pipeline the catalog shows from the store (an entry
    with no ``path``) has no folder here and is not listed. An explicit
    entry's folder is listed as the entry names it, whether or not a
    chartbook.toml is there yet: the caller says what to do about one
    that is not.

    :param base_dir: The catalog's folder.
    :raises FileNotFoundError: If there is no chartbook.toml there.
    :raises ValueError: If the manifest is not a catalog's, or cannot be read.
    """
    base_dir = Path(base_dir)
    raw_manifest = _read_manifest_file(base_dir)
    is_store_catalog = (base_dir / "catalog.toml").is_file()
    source = str(base_dir / ("catalog.toml" if is_store_catalog else "chartbook.toml"))
    if resolve_project_type(raw_manifest, source=source) != "catalog":
        raise ValueError(f"{source} is a pipeline's manifest, not a catalog's: it has no [pipelines].")
    if is_store_catalog:
        return {}
    found = {}
    for pipeline_id, entry in _catalog_entries(raw_manifest, base_dir, source).items():
        if entry.get("path") is None:
            continue
        found[pipeline_id] = catalog_entry_dir(
            base_dir, resolve_platform_path(entry["path"]), where=f"{source}: [pipelines.\"{pipeline_id}\"]"
        )
    return found


def _load_catalog_manifest(raw_manifest):
    """Process a raw catalog manifest, loading each registered pipeline.

    The [pipelines] table holds explicit entries (keyed by pipeline ID, with
    a plain string as shorthand for {path = ...}) plus the reserved keys
    ``members`` (path patterns to auto-discover), ``exclude`` (paths to skip
    during discovery), and ``disabled`` (pipeline IDs to drop).

    :param raw_manifest: The raw manifest dictionary loaded from chartbook.toml
        (with ``base_dir`` already attached).
    :returns: The processed catalog manifest dictionary.
    :rtype: dict
    """
    manifest = raw_manifest.copy()
    base_dir = manifest["base_dir"]
    source = str(Path(base_dir) / "catalog.toml")

    if "auditors" in raw_manifest:
        raise ValueError(
            f"{source}: [auditors] cannot be declared in a catalog manifest. "
            f"Configure [auditors] in your machine settings.toml or pass --auditor on the CLI."
        )

    from chartbook.config import untrusted_source

    if untrusted_source():
        _refuse_paths_outside(raw_manifest, Path(base_dir))

    manifest["project"] = _resolve_project(raw_manifest, base_dir, "catalog")
    manifest["_site_keys_said"] = _site_keys_said(raw_manifest, base_dir)
    manifest["project"]["_resolved_site_dir"] = None
    manifest["policy"] = _resolve_policy(raw_manifest, source)
    if "dependencies" in raw_manifest:
        raise ValueError(
            f"{source}: a catalog has no [dependencies]. It reads from no "
            f"pipeline; it lists them, in [pipelines]. A pipeline declares "
            f"what it depends on in its own chartbook.toml."
        )
    if "scripts" in raw_manifest:
        raise ValueError(
            f"{source}: a catalog has no [scripts]. `chartbook run` in a "
            f"catalog has no working scripts. Run it in a pipeline."
        )
    if "sources" in raw_manifest:
        raise ValueError(
            f"{source}: a catalog has no [sources]. A pipeline declares the "
            f"sources its own dataframes live in."
        )
    if isinstance(raw_manifest.get("project"), dict) and raw_manifest["project"].get("includes"):
        raise ValueError(
            f"{source}: a catalog does not support [project] includes; includes belong in pipeline chartbook.toml files."
        )

    from chartbook.multi_store import Stores
    from chartbook.snapshot import readable_snapshots
    notes = raw_manifest.get("pipelines", {})
    if not isinstance(notes, dict):
        raise ValueError(f"{source}: [pipelines] must be a table of optional notes")
    for key, note in notes.items():
        try:
            validate_pipeline_id(key)
        except ValueError as error:
            raise type(error)(f"{source}: [pipelines] {key!r}: {error}") from None
        if not isinstance(note, dict) or set(note) - set(CATALOG_NOTE_KEYS):
            if (Path(base_dir) / "catalog.toml").is_file():
                # Already a catalog.toml: `chartbook catalog migrate` would refuse it, so the entry itself is said
                if not isinstance(note, dict):
                    raise ValueError(
                        f'{source}: [pipelines] "{key}" must be a table, [pipelines."{key}"], which takes only '
                        f"disabled, repository and first_commit."
                    )
                unknown = ", ".join(sorted(set(note) - set(CATALOG_NOTE_KEYS)))
                said = (
                    f'{source}: [pipelines."{key}"] takes only disabled, repository and first_commit, not {unknown}.'
                )
                if "path" in note:
                    said += (
                        " A catalog shows the pipelines its stores hold, not folders: `chartbook snapshot` in the "
                        "pipeline's folder puts it in the store."
                    )
                raise ValueError(said)
            raise ValueError(
                f"[pipelines.{key}] accepts only disabled, repository and first_commit; run `chartbook catalog migrate`."
            )
        if "repository" in note:
            from chartbook.identity import web_link, remote_to_web_url
            if not isinstance(note["repository"], str) or not web_link(remote_to_web_url(note["repository"])):
                raise ValueError(
                    f"[pipelines.{key}] repository must be a repository URL. A repository with no remote is "
                    f'named by its first commit: first_commit = "<the commit, in full>", as `git rev-list '
                    f"--max-parents=0 HEAD` prints it in the pipeline's folder."
                )
        if "first_commit" in note:
            if not isinstance(note["first_commit"], str) or not _FULL_COMMIT.fullmatch(note["first_commit"]):
                raise ValueError(
                    f"[pipelines.{key}] first_commit must be a commit in full, 40 of 0-9 and a-f: the first commit "
                    f"of the pipeline's repository, as `git rev-list --max-parents=0 HEAD` prints it in its folder."
                )
            if "repository" in note:
                raise ValueError(
                    f"[pipelines.{key}] has both repository and first_commit. Either says which repository the ID "
                    f"means: give one of them (first_commit is for a repository with no remote)."
                )
        if "disabled" in note and not isinstance(note["disabled"], bool):
            raise ValueError(f"[pipelines.{key}] disabled must be a boolean")
    stores = Stores.configured(Path(base_dir) / "catalog.toml")
    found, unreadable = readable_snapshots(stores)
    entries = {t.pipeline: {} for t in found if not notes.get(t.pipeline, {}).get("disabled", False)}
    manifest["stores"] = stores
    manifest["pipeline_notes"] = notes
    manifest["pipelines"] = {}
    manifest["store_pipelines"] = sorted(entries)
    manifest["_snapshots"] = (found, unreadable)
    manifest["_snapshots_for"] = stores
    return manifest


def load_manifest(base_dir=BASE_DIR, raw_manifest: Optional[dict] = None):
    """Load and process a chartbook.toml manifest (pipeline or catalog).

    For catalogs, each registered pipeline's manifest is loaded recursively.
    Pipeline manifests get resolved ``[project]`` metadata, linked-chart
    mappings, and resolved artifact paths.

    :param base_dir: The directory where the chartbook.toml file is located.
    :type base_dir: Union[str, Path]
    :param raw_manifest: The file as :func:`_read_manifest_file` has just read it, for a caller that looked at it
        first; it is changed. Read here where none is given.
    :returns: The processed manifest dictionary.
    :rtype: dict
    """
    base_dir = Path(base_dir)
    manifest_name = "catalog.toml" if (base_dir / "catalog.toml").is_file() else "chartbook.toml"
    if raw_manifest is None:
        raw_manifest = _read_manifest_file(base_dir)
    project_type = resolve_project_type(
        raw_manifest, source=str(base_dir / manifest_name)
    )
    raw_manifest["base_dir"] = base_dir

    if project_type == "pipeline":
        from chartbook.refs import declared_in

        with declared_in(base_dir):  # a reference with no kind is said with the kind it is declared as
            manifest = _load_pipeline_manifest(raw_manifest)
    else:
        manifest = _load_catalog_manifest(raw_manifest)

    return manifest


def find_latest_source_modification(
    base_dir: Union[str, Path],
) -> datetime:
    """Find the most recent modification datetime across pipeline source files.

    A file under ``src`` or ``docs_src`` that cannot be stat'd is skipped:
    a dangling symlink, or a file this user cannot read. The manifest
    itself is not skipped.

    :param base_dir: The base directory of the pipeline.
    :type base_dir: Union[str, Path]
    :returns: The most recent modification datetime.
    :rtype: datetime
    """
    base_dir = Path(base_dir)

    def get_latest_mod_time(directory: Path) -> datetime:
        latest_time = datetime.min
        if not directory.exists():
            return latest_time
        for root, _, files in os.walk(directory):
            for file in files:
                file_path = Path(root) / file
                try:
                    mod_time = get_file_modified_datetime(file_path)
                except OSError:
                    continue  # a dangling symlink, or a file this user cannot stat
                if mod_time > latest_time:
                    latest_time = mod_time
        return latest_time

    # Get the most recent modification time in src directory
    src_latest = get_latest_mod_time(base_dir / "src")

    pipeline_time = get_file_modified_datetime(base_dir / "chartbook.toml")
    docs_time = get_latest_mod_time(base_dir / "docs_src")

    latest = max(src_latest, pipeline_time, docs_time)
    return latest


#: The parts of a pipeline that count as its source.
SOURCE_PATHS = ("src", "docs_src", "chartbook.toml")

CODE_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
#: The same in UTC, as `chartbook publish` writes it in the chartbook.toml it stages. No other file has it in this form
PUBLISHED_CODE_TIME = "%Y-%m-%d %H:%M:%S UTC"


def _git(base_dir: Path, *args: str) -> Union[str, None]:
    """Run a read-only git command in a directory; None if it fails.

    It takes no lock it does not need (``git status`` would otherwise
    refresh the index), so that looking never gets in the way of whoever
    is working in the repository.
    """
    try:
        result = subprocess.run(
            ["git", "-C", str(base_dir), *args],
            capture_output=True,
            text=True,
            timeout=15,
            env=git_environment_for(base_dir), encoding="utf-8", errors="replace"
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def _published_code_time(base_dir: Path) -> Union[datetime, None]:
    """When the code of a staged pipeline changed, as `chartbook publish` found it in the project's git; None for any other folder."""
    try:
        written = _read_manifest_file(base_dir).get("source_last_modified_date")
        moment = datetime.strptime(written, PUBLISHED_CODE_TIME).replace(tzinfo=timezone.utc) if isinstance(written, str) else None
        return datetime.fromtimestamp(moment.timestamp()) if moment else None  # noqa: DTZ006 - this machine's time, which is made UTC where it is shown
    except (OSError, ValueError, OverflowError):
        return None


def find_latest_code_change(base_dir: Union[str, Path]) -> datetime:
    """Find when a pipeline's source last changed, asking git where it can.

    File modification times say when a file last landed on *this disk*. A
    fresh clone stamps every file with the moment of the checkout, so on a
    build server they report code that is a year old as changed just now.

    When the pipeline's source is committed and unmodified, the answer is
    the time of the last commit that touched it. With uncommitted changes,
    or outside a git repository, it is the newest modification time, as
    :func:`find_latest_source_modification` gives.

    :param base_dir: The base directory of the pipeline.
    :type base_dir: Union[str, Path]
    :returns: The time of the last change, in local time.
    :rtype: datetime
    """
    base_dir = Path(base_dir)
    # A version laid out from the store says when its code changed; it has no git of its own
    from chartbook.identity import read_version_file

    version = read_version_file(base_dir)
    if version:
        recorded = version.get("code_changed_at")
        if isinstance(recorded, str):
            try:
                moment = datetime.strptime(recorded, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                return datetime.fromtimestamp(moment.timestamp())  # noqa: DTZ006 - this machine's time, which is made UTC where it is shown
            except (ValueError, OverflowError, OSError):
                pass
        # A laid-out version has no git of its own: its files' times, not git's
        return find_latest_source_modification(base_dir)
    published = _published_code_time(base_dir)
    if published is not None:
        return published
    uncommitted = _git(base_dir, "status", "--porcelain", "--", *SOURCE_PATHS)
    if uncommitted is not None and not uncommitted.strip():
        committed = _git(base_dir, "log", "-1", "--format=%ct", "--", *SOURCE_PATHS)
        if committed and committed.strip().isdigit():
            return datetime.fromtimestamp(int(committed.strip()))  # noqa: DTZ006 - this machine's time, which is made UTC where it is shown
    return find_latest_source_modification(base_dir)


def apply_code_change_times(manifest: dict, known: Union[dict, None] = None) -> dict:
    """Replace each pipeline's modification-time stamp with its code-change time.

    Loading a manifest records ``source_last_modified_date`` from file
    modification times, which is cheap and is all most callers need.
    Building pages calls this first, so that what a page shows comes from
    :func:`find_latest_code_change`.

    :param manifest: A loaded manifest, pipeline or catalog. Updated in place.
    :param known: Times already worked out, by pipeline ID, to use as they
        are. An incremental build passes the ones it recorded for pipelines
        it is not regenerating, which spares git a call for each.
    :returns: The time now set for every pipeline, by pipeline ID.
    """
    known = known or {}
    times = {}
    for pipeline_id in _working_pipeline_ids(manifest):
        if manifest["project"]["type"] == "catalog":
            pipeline_manifest = manifest["pipelines"][pipeline_id]
        else:
            pipeline_manifest = manifest
        stamp = known.get(pipeline_id)
        if stamp is None:
            changed = find_latest_code_change(pipeline_manifest["pipeline_base_dir"])
            stamp = changed.strftime(CODE_TIME_FORMAT)
        else:
            changed = datetime.strptime(stamp, CODE_TIME_FORMAT)
        pipeline_manifest["source_last_modified_date"] = stamp
        # The instant, for the index: a naive time is this machine's local time
        pipeline_manifest["_code_changed_at"] = changed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        times[pipeline_id] = stamp
    return times


def get_file_modified_datetime(file_path: Union[Path, str]) -> datetime:
    """Returns the datetime that a file was last modified.

    :param file_path: A pathlib.Path object or a string representing the file path.
    :type file_path: Union[Path, str]
    :returns: A datetime object representing the last modification time.
    :rtype: datetime
    """
    file_path = Path(file_path)
    mtime = os.path.getmtime(file_path)
    return datetime.fromtimestamp(mtime)  # noqa: DTZ006 - this machine's time, which is made UTC where it is shown


def get_default_branding_path(filename: str) -> Path:
    """Get the path to a default logo or favicon shipped with the package.

    These live in ``chartbook/branding/``. (They are not *assets* in
    ChartBook's sense of the word, which is what :mod:`chartbook.assets` is
    about: things a pipeline declares.)

    :param filename: The name of the file, e.g. ``"logo.png"``.
    :type filename: str
    :returns: The path to the file.
    :rtype: Path
    """
    package_path = importlib.resources.files("chartbook")
    try:
        with importlib.resources.as_file(
            package_path / "branding" / filename
        ) as branding_path:
            return Path(str(branding_path))
    except (TypeError, FileNotFoundError):
        # Fallback for development mode
        return Path(str(package_path)).parent / "branding" / filename


def get_pipeline_ids(manifest):
    """Every pipeline shown by a manifest, including a catalog's stored pipelines."""
    if manifest["project"]["type"] == "catalog":
        return sorted(set(manifest.get("pipelines", {})) | set(manifest.get("store_pipelines", [])))
    return [manifest["project"]["id"]]


def _working_pipeline_ids(manifest):
    """Get a list of pipeline IDs from the manifest.

    :param manifest: The manifest dictionary.
    :type manifest: dict
    :returns: A list of pipeline IDs.
    :rtype: list
    """
    if manifest["project"]["type"] == "catalog":
        pipelines = list(manifest["pipelines"].keys())
    else:
        pipelines = [manifest["project"]["id"]]
    return pipelines


def get_pipeline_dirs(manifest: dict) -> dict:
    """Get the directory of every pipeline in the manifest, by pipeline ID.

    These are the pipelines of one build, and where each is: what
    :func:`chartbook.resolve.locate_pipeline` takes as its catalog.

    :param manifest: The manifest dictionary, pipeline or catalog.
    :type manifest: dict
    :returns: Each pipeline's ID and its root directory.
    :rtype: dict[str, Path]
    """
    return {
        pipeline_id: Path(
            get_pipeline_manifest(manifest, pipeline_id)["pipeline_base_dir"]
        )
        for pipeline_id in _working_pipeline_ids(manifest)
    }


def get_logo_path(config: dict, project_dir: Path) -> Path:
    """Get logo path from config or return default.

    :param config: The configuration dictionary.
    :type config: dict
    :param project_dir: The project directory path.
    :type project_dir: Path
    :returns: The path to the logo file.
    :rtype: Path
    """
    if config.get("project", {}).get("logo", ""):
        return project_dir / config["project"]["logo"]
    return get_default_branding_path("logo.png")


def get_favicon_path(config: dict, project_dir: Path) -> Path:
    """Get favicon path from config or return default.

    :param config: The configuration dictionary.
    :type config: dict
    :param project_dir: The project directory path.
    :type project_dir: Path
    :returns: The path to the favicon file.
    :rtype: Path
    """
    if config.get("project", {}).get("favicon", ""):
        return project_dir / config["project"]["favicon"]
    return get_default_branding_path("favicon.ico")


def get_pipeline_manifest(manifest: dict, pipeline_id: str) -> dict:
    """Get the manifest for a specific pipeline.

    :param manifest: The full manifest dictionary.
    :type manifest: dict
    :param pipeline_id: The ID of the pipeline to retrieve.
    :type pipeline_id: str
    :returns: The manifest dictionary for the specified pipeline.
    :rtype: dict
    """
    if manifest["project"]["type"] == "catalog":
        pipeline_manifest = manifest["pipelines"][pipeline_id]
    else:
        pipeline_manifest = manifest.copy()
    return pipeline_manifest


if __name__ == "__main__":
    pass
