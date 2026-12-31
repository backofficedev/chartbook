"""User-friendly error handling for chartbook CLI.

This module provides structured error types and formatting utilities
that produce readable, actionable error messages for CLI users.
"""

import contextlib
import difflib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, NoReturn, Optional, Sequence

import click

from chartbook import _say
from chartbook.identity import close_to, in_another_case
from chartbook.refs import DEFAULT_KIND, KIND_TABLES


#: Names a file to write in one line why a build of a site stopped: the catalog's build of a version's site sets it, and reads it
WHY_ENV_VAR = "CHARTBOOK_BUILD_WHY"


def _tell_why(why: str) -> None:
    """Write why the build stopped where :data:`WHY_ENV_VAR` says to, for the program that started it: the message is for a person."""
    file = os.environ.get(WHY_ENV_VAR, "").strip()
    if file:
        with contextlib.suppress(OSError):
            Path(file).write_text(why, encoding="utf-8", newline="\n")


@dataclass
class ChartBookError:
    """Base error with user-friendly formatting.

    Attributes:
        message: The main error message to display.
        file_path: Path to the file where the error occurred.
        field_name: Name of the field that caused the error.
        invalid_value: The invalid value that was provided.
        hint: A helpful hint about how to fix the error.
    """

    message: str
    file_path: Optional[Path] = None
    field_name: Optional[str] = None
    invalid_value: Optional[str] = None
    hint: Optional[str] = None

    def format_message(self) -> str:
        """Format error for CLI display with colors and structure.

        :returns: A formatted string ready for CLI output.
        :rtype: str
        """
        lines = [click.style("Error: ", fg="red", bold=True) + self.message]

        if self.file_path:
            lines.append(f"  File: {click.style(str(self.file_path), fg='cyan')}")

        if self.field_name:
            lines.append(f"  Field: {click.style(self.field_name, fg='yellow')}")

        if self.invalid_value:
            lines.append(f"  Value: {click.style(self._value_shown(), fg='yellow')}")

        if self.hint:
            lines.append("")
            lines.append(click.style("Hint: ", fg="green") + self.hint)

        return "\n".join(lines)

    def exit_with_message(self) -> NoReturn:
        """Print formatted message to stderr and exit with code 1.

        :raises SystemExit: Always exits with code 1.
        """
        click.echo(self.format_message(), err=True)
        _tell_why(self.in_one_line())
        raise SystemExit(1)

    def in_one_line(self) -> str:
        """The message, with the field, its value and the file, and without the hint."""
        said = [f"field {self.field_name}"] if self.field_name else []
        if self.invalid_value:
            said.append(f"value {self._value_shown()}")
        if self.file_path:
            said.append(f"in {self.file_path}")
        return self.message.rstrip(".") + (": " + ", ".join(said) if said else "")

    def _value_shown(self) -> str:
        """The value it refuses, cut short where it is long."""
        return repr(self.invalid_value[:50] + "..." if len(self.invalid_value) > 50 else self.invalid_value)


class ValidationError(Exception):
    """Raised when a value fails security validation.

    This exception carries additional context that can be used to generate
    user-friendly error messages for the CLI.

    Attributes:
        field_name: Name of the field that failed validation.
        invalid_value: The value that failed validation.
        hint: A helpful hint about how to fix the error.
    """

    def __init__(
        self,
        message: str,
        field_name: Optional[str] = None,
        invalid_value: Optional[str] = None,
        hint: Optional[str] = None,
    ):
        """Initialize a ValidationError.

        :param message: The error message.
        :type message: str
        :param field_name: Name of the field that failed validation.
        :type field_name: str, optional
        :param invalid_value: The value that failed validation.
        :type invalid_value: str, optional
        :param hint: A helpful hint about how to fix the error.
        :type hint: str, optional
        """
        super().__init__(message)
        self.field_name = field_name
        self.invalid_value = invalid_value
        self.hint = hint

    def to_chartbook_error(self, file_path: Optional[Path] = None) -> ChartBookError:
        """Convert to ChartBookError for CLI display.

        :param file_path: Path to the file where the error occurred.
        :type file_path: Path, optional
        :returns: A ChartBookError instance ready for CLI display.
        :rtype: ChartBookError
        """
        return ChartBookError(
            message=str(self),
            file_path=file_path,
            field_name=self.field_name,
            invalid_value=self.invalid_value,
            hint=self.hint,
        )


class ProjectRootNotFoundError(Exception):
    """Raised when the project root directory cannot be found.

    This exception is raised by `get_project_root()` when no marker file
    (e.g., .git, pyproject.toml, .env) can be found within the search limit.

    Attributes:
        start_path: The directory from which the search started.
        markers: The marker files/directories that were searched for.
        max_levels: The maximum number of parent directories searched.
    """

    def __init__(
        self,
        start_path: Path,
        markers: tuple[str, ...],
        max_levels: int,
    ):
        self.start_path = start_path
        self.markers = markers
        self.max_levels = max_levels
        super().__init__(
            f"Could not find project root from {start_path}. "
            f"Searched {max_levels} levels for markers: {list(markers)}. "
            f"Set the BASE_DIR environment variable or ensure one of these markers exists."
        )


class EnvFileError(ValueError):
    """Raised when a value is asked of a ``.env`` file that could not be read.

    ``chartbook.env`` reads the project's ``.env`` when it is imported, and
    a file that is not UTF-8 text is no reason to stop a command that asks
    it for nothing. So the failure is kept, and said here, where a value
    is first asked for (``chartbook.env.get``).

    Attributes:
        path: The file.
        reason: What reading it raised.
    """

    def __init__(self, path, reason: BaseException):
        self.path = path
        self.reason = reason
        if isinstance(reason, UnicodeError):
            super().__init__(
                f"{path} is not UTF-8 text ({reason}), so no value is read from it. Save it as UTF-8: in "
                f"Windows PowerShell 5.1, `>` and `Out-File` write UTF-16, and `Set-Content -Encoding utf8` "
                f"or an editor's \"Save with Encoding\" writes UTF-8."
            )
        else:
            super().__init__(f"{path} cannot be read ({reason}), so no value is read from it.")


def _is_here(folder) -> bool:
    """Whether a folder is the one the person is in, which a message then calls ``this folder``."""
    try:
        return Path(folder).resolve() == Path.cwd().resolve()
    except (OSError, RuntimeError):
        return False


class ManifestNotFoundError(FileNotFoundError):
    """Raised when no chartbook.toml encloses the place a lookup started from.

    A bare asset name resolves against the manifest of the pipeline the
    caller is in, found by walking up the directory tree.

    Attributes:
        start_dirs: The directories the upward search started from.
    """

    def __init__(self, start_dirs: list[Path]):
        self.start_dirs = list(start_dirs)
        here = len(self.start_dirs) == 1 and _is_here(self.start_dirs[0])
        searched = "this folder" if here else " or ".join(str(d) for d in self.start_dirs)
        super().__init__(
            f"No chartbook.toml found in {searched}, or in a folder above it.\n"
            f"Go to your project's folder, or name it with project_dir (--project-dir).\n"
            f"From anywhere, name the pipeline too, as in 'rates:yields'."
        )


class ManifestNoFileError(FileNotFoundError):
    """Raised when a chartbook.toml is there and is no file to read: a folder, or a link that leads to no file.

    The folder is a pipeline's, with its manifest damaged. It is not taken
    for a folder outside any pipeline, where another pipeline's asset is
    read by its newest snapshot and not by this pipeline's pin.

    Attributes:
        path: The ``chartbook.toml`` that is no file.
    """

    def __init__(self, path: Path, what: str):
        self.path = Path(path)
        super().__init__(f"{path} is {what}, not a file.")


#: Endings that say a name is a file's: ``data.load("rates.csv")`` for the dataframe ``rates``.
_FILE_ENDINGS = frozenset({
    "csv", "tsv", "parquet", "feather", "arrow", "ipc", "jsonl", "json", "xlsx", "html", "png", "svg", "pdf", "tex", "ipynb", "md", "pkl", "joblib",
})


class AssetNotDeclaredError(LookupError):
    """Raised when a pipeline's chartbook.toml declares no such asset.

    The manifest is the single source of truth for where assets live, so a
    path is only handed out for a name it declares. The message says which
    table to add, or, if the name is declared as another kind of asset, how
    to refer to that.

    Attributes:
        name: The asset name that was asked for.
        kind: The kind of asset that was asked for.
        manifest_path: The chartbook.toml that was searched.
        declared: The asset names it does declare, by table.
        elsewhere: What the name may be of the pipelines this one reads, as
            references to type.
    """

    def __init__(
        self,
        name: str,
        manifest_path: Path,
        declared: dict[str, list[str]],
        kind: str = DEFAULT_KIND,
        example_path: Optional[str] = None,
        elsewhere: Sequence[str] = (),
    ):
        self.name = name
        self.kind = kind
        self.manifest_path = manifest_path
        self.declared = declared
        self.elsewhere = list(elsewhere)

        table = KIND_TABLES[kind]
        kind_of = {t: k for k, t in KIND_TABLES.items()}
        lines = [f"No {kind} named {name!r} is declared in {manifest_path}."]

        other_kinds = [
            kind_of[t] for t, names in declared.items() if t != table and name in names
        ]
        if other_kinds:
            other = other_kinds[0]
            lines.append(
                f"It is declared as a {other}: refer to it as {other + '/' + name!r} "
                f"(in Python, chartbook.assets.path({other + '/' + name!r}))."
            )
        else:
            stem, _, ending = name.rpartition(".")
            if self.elsewhere:
                listed = " or ".join(repr(ref) for ref in self.elsewhere[:3])
                lines.append(f"A pipeline this one reads has it: refer to it as {listed}.")
            names = declared.get(table, [])
            if stem and ending.lower() in _FILE_ENDINGS:
                lines.append(f"An asset goes by its name in {manifest_path.name}, not by its file's.")
                example_path = example_path and f"{example_path.rpartition('/')[0]}/{name}"
                name = stem
            close = difflib.get_close_matches(name, names, n=1)
            if close:
                lines.append(f"Did you mean {close[0]!r}?")
            if name not in names:
                lines.append("To declare it, add for example:")
                # A dot in a bare key would make a table inside a table
                key = name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else f'"{name}"'
                lines.append(f"  [{table}.{key}]")
                if table == "claims":  # a claim without its statement does not load
                    lines.append('  body = "..."')
                path_key = "data_path" if table == "claims" else "path"
                lines.append(f'  {path_key} = "{example_path or "..."}"')
                if table == "tables" and (example_path or "").endswith(".csv"):  # nor a CSV table without its key
                    lines.append('  key_col = "..."')

        listing = "; ".join(
            f"{t}: {_say.a_few(names, 10)}" for t, names in declared.items() if names
        )
        lines.append(f"Declared now: {listing}" if listing else "Nothing is declared yet.")
        super().__init__("\n".join(lines))


class DependencyNotDeclaredError(LookupError):
    """Raised when a reference names a pipeline that is not a declared dependency.

    A pipeline may read only from the pipelines its ``[dependencies]``
    declares, so that what it depends on can be read off its manifest
    without running anything. The message says what to add; and when the
    name is a declared or known pipeline's but for the case of its letters
    (``Acme/Rates`` for ``acme/rates``), it says so, since a scope derived
    from a remote is in lowercase and nothing is matched by guessing.

    Attributes:
        reference: The reference that was asked for, as text.
        pipeline: The pipeline it names.
        manifest_path: The chartbook.toml that does not declare it.
        declared: The dependencies it does declare.
        to_add: The command that declares it, where a snapshot of it or its folder is known here; else None.
    """

    to_add: Optional[str] = None

    def __init__(
        self,
        reference: str,
        pipeline: str,
        manifest_path: Path,
        declared: list[str],
        found_at: Optional[tuple[str, Optional[str]]] = None,
        known: Mapping[str, Optional[str]] = {},
    ):
        """
        :param found_at: Where the catalog says the pipeline is, as its key
            there and its folder relative to the manifest's, if it does.
        :param known: Pipeline IDs known here besides the declared keys,
            each with the key of the declared dependency it is the ID of
            (``rates = { id = "acme/rates" }``, a folder's own ID), or None
            for one the lockfile pins or the store has a snapshot of. Only
            to suggest from.
        """
        self.reference = reference
        self.pipeline = pipeline
        self.manifest_path = manifest_path
        self.declared = list(declared)

        known = dict(known)
        other = in_another_case([*self.declared, *known], pipeline)
        declared_as = other if other in self.declared else known.get(other) if other else None
        rest = reference[len(pipeline):] if reference.startswith(pipeline) else ""
        key = found_at[0] if found_at else other or pipeline
        lines = [
            f"{pipeline!r} is not declared in [dependencies] of {manifest_path}.",
        ]
        # A pipeline the catalog or the store has by this very name is meant: no other is suggested
        meant = found_at is not None or pipeline in known
        close = [other] if other else [] if meant else difflib.get_close_matches(pipeline, self.declared, n=1)
        if close:
            lines.append(f"Did you mean {close[0]!r}?")
        if other:
            lines.append("An ID is case-sensitive, and a scope derived from a remote is in lowercase.")
        if found_at:
            lines.append(f"Your catalog has it, as {key!r}.")
        if other and declared_as == other:
            lines.append(f"It is declared: read it as {other + rest!r}.")
        elif declared_as:
            lines.append(f"It is declared as {declared_as!r}: read it as {declared_as + rest!r} or {other + rest!r}.")
        else:
            # What the lockfile pins or the store has a snapshot of is known with no declared key
            in_the_store = any(declared_key is None and (name == key or name.rsplit("/", 1)[-1] == key) for name, declared_key in known.items())
            from chartbook.missing import _quoted
            from chartbook.run import in_its_folder

            add = f"chartbook add {_quoted(key)}{in_its_folder(Path(manifest_path).parent)}"
            if in_the_store or found_at:
                self.to_add = add
            if in_the_store or not close_to(self.declared, pipeline):  # a slip of a declared name is nothing to add
                lines += [
                    "To declare it, and pin its newest snapshot in your store:" if in_the_store
                    # Declared before there is one, it would stop every run at the pin
                    else "No snapshot of it was found in your stores. Once its owner has made one, to declare it and pin it:",
                    f"  {add}",
                ]
        if self.declared:
            lines.append(f"Declared now: {_say.a_few(self.declared, 10)}")
        super().__init__("\n".join(lines))


class AssetNotPinnedError(LookupError):
    """Raised when another pipeline's asset has no pinned copy to resolve to.

    A reference to another pipeline's asset resolves to the copy that
    ``chartbook.lock`` pins, in the store, and never to that pipeline's
    working directory. So there has to be a pin, and its bytes have to be
    in the store. The message says which is missing and what to run.

    An asset a lockfile does not hold (a chart, a notebook; a note or a
    file not marked ``lock = true``, of a dependency pinned from a
    snapshot) is read from the snapshot the lockfile's entry names, or
    from your own snapshot of that pipeline at that commit; and this is
    raised when neither has it.

    Attributes:
        asset: The asset's ID, as the lockfile would have it.
        reason: What is missing: ``"no_lockfile"``, ``"not_in_lockfile"``,
            ``"not_built"``, ``"not_in_store"`` (its bytes, or the display
            file of a table that the lockfile names), ``"not_synced"`` (the
            store has the object, and not all of its bytes yet),
            ``"no_snapshot"`` (nothing to pin from), ``"cycle"`` (the pin
            would close a cycle of dependencies, or lead into one, so it
            was not written), ``"working"`` (a batch
            run does not read a working folder), ``"in_source"`` (a table
            the pinned snapshot did not write out), ``"no_pipeline"`` (a
            batch run outside any pipeline, where nothing records a read), or
            ``"differs"`` (the store does not have the pinned bytes, and a
            build of yours of the pinned commit does not hold the same
            rows: :mod:`chartbook.standins`), or ``"results_only_no_display"``
            (a structured table pinned as its data alone, whose display file
            is not in the store: :func:`chartbook.tables.path`), or
            ``"not_fetched"`` (a check reads a ``mode = "results"`` pin from
            git at its commit, which git on this machine does not have, and
            a check fetches nothing).
    """

    def __init__(self, asset: str, reason: str, message: str):
        self.asset = asset
        self.reason = reason
        super().__init__(message)


class UnreadableTableError(ValueError):
    """Raised when a dataframe's file cannot be read as the format it is taken to be.

    The message names that format and what said it (the entry's ``format``,
    or the path's ending), and how to say another (:mod:`chartbook.formats`).
    The reader's own error is the cause.

    Attributes:
        path: The file, glob or folder.
        format: The format it was read as: ``"parquet"``, ``"csv"``,
            ``"jsonl"`` or ``"ipc"``.
    """

    def __init__(self, path, format: str, message: str):
        self.path = path
        self.format = format
        super().__init__(message)


def handle_validation_error(error: ValidationError, config_path: Path) -> NoReturn:
    """Handle validation error with user-friendly output.

    This function converts a ValidationError to a ChartBookError and
    displays it to the user before exiting.

    :param error: The validation error to handle.
    :type error: ValidationError
    :param config_path: Path to the configuration file that caused the error.
    :type config_path: Path
    """
    chartbook_error = error.to_chartbook_error(file_path=config_path)
    chartbook_error.exit_with_message()


@dataclass
class MissingFile:
    """Information about a missing source file.

    Attributes:
        file_path: The path to the missing file.
        file_type: The type of file (e.g., "notebook", "chart", "dataframe").
        item_id: The ID of the item in chartbook.toml that references this file.
        pipeline_id: The pipeline ID that contains this item.
    """

    file_path: Path
    file_type: str
    item_id: str
    pipeline_id: str


class MissingSourceFilesError(Exception):
    """Raised when source files referenced in chartbook.toml are not found.

    This exception carries a list of missing files that can be used to generate
    user-friendly error messages for the CLI.

    Attributes:
        missing_files: List of MissingFile objects describing each missing file.
        hint: The lines the CLI message ends with, saying what to do.
    """

    #: The hint when the caller gives none. It suits a catalog, where
    #: --no-strict builds the pipelines that are not named.
    DEFAULT_HINT = (
        "Put them there, or correct the paths in chartbook.toml.",
        "With --no-strict, the site has the other pipelines, and not these.",
    )

    def __init__(self, missing_files: list[MissingFile], hint: Optional[list[str]] = None):
        """Initialize a MissingSourceFilesError.

        :param missing_files: List of MissingFile objects.
        :type missing_files: list[MissingFile]
        :param hint: What to do about them, a line each; the default suits
            a catalog.
        :type hint: list[str] | None
        """
        self.missing_files = missing_files
        self.hint = list(hint) if hint else list(self.DEFAULT_HINT)
        super().__init__(self._format_message())

    def _format_message(self) -> str:
        """Format a simple message listing the count of missing files.

        :returns: A formatted string describing the error.
        :rtype: str
        """
        one = len(self.missing_files) == 1
        pipelines = self.get_pipelines_to_skip()
        whose = f"the chartbook.toml of {next(iter(pipelines))} names" if len(pipelines) == 1 else f"{len(pipelines)} pipelines name"
        return f"{_say.count(len(self.missing_files), 'file')} that {whose} {'is' if one else 'are'} not there"

    def format_cli_message(self) -> str:
        """What a person reads: how many are missing, each with where it is declared, the first ten of many, and what to do.

        :returns: The message, whose first sentence is its first line.
        :rtype: str
        """
        several = len(self.get_pipelines_to_skip()) > 1
        rows = [
            (*([mf.pipeline_id] if several else []), _where_declared(mf), _say.near(mf.file_path))
            for mf in self.missing_files
        ]
        return "\n".join([f"{self}.", *_say.first(_say.rows(rows)), *self.hint])

    def in_one_line(self) -> str:
        """The first file that is missing, and how many more."""
        others = len(self.missing_files) - 1
        return f"{self.missing_files[0].file_path} is not there" + (f" (and {others:,} more)" if others else "")

    def format_warnings(self) -> list[str]:
        """Format individual warning messages for each missing file.

        :returns: A list of warning message strings.
        :rtype: list[str]
        """
        warnings = []
        for mf in self.missing_files:
            warnings.append(
                f"Warning: Missing {mf.file_type} file: {mf.file_path} "
                f"(referenced by {mf.file_type}s.{mf.item_id} in pipeline {mf.pipeline_id})"
            )
        return warnings

    def get_pipelines_to_skip(self) -> set[str]:
        """Return the set of pipeline IDs that have missing files.

        :returns: Set of pipeline IDs with at least one missing file.
        :rtype: set[str]
        """
        return {mf.pipeline_id for mf in self.missing_files}

    def format_skip_warnings(self) -> list[str]:
        """Format per-pipeline skip warnings grouped by pipeline.

        :returns: A list of warning message strings, one header per pipeline
            followed by its missing files.
        :rtype: list[str]
        """
        from collections import defaultdict

        by_pipeline: dict[str, list[MissingFile]] = defaultdict(list)
        for mf in self.missing_files:
            by_pipeline[mf.pipeline_id].append(mf)

        warnings: list[str] = []
        for pipeline_id, files in by_pipeline.items():
            warnings.append(
                f"Warning: Skipping pipeline '{pipeline_id}' due to "
                f"{len(files)} missing file{'' if len(files) == 1 else 's'}:"
            )
            for mf in files:
                warnings.append(f"  - {mf.file_type}: {mf.file_path}")
        return warnings

    def exit_with_message(self) -> NoReturn:
        """Print formatted message to stderr and exit with code 1.

        :raises SystemExit: Always exits with code 1.
        """
        _say.error(self.format_cli_message())
        _tell_why(self.in_one_line())
        raise SystemExit(1)


class VersionNotFoundError(LookupError):
    """Raised when a reference names a version of an asset that cannot be found.

    A version is made by a snapshot (``chartbook snapshot``) and is
    named by the start of its content hash, ``model/x@7f3a9c2e41b0``, or by a
    label the manifest gives it, ``model/x@champion``.

    Attributes:
        asset: The asset's reference, without the revision.
        rev: The revision that was asked for.
        reason: What is wrong: ``"no_such_version"``, ``"ambiguous"`` or
            ``"not_in_store"``.
    """

    def __init__(self, asset: str, rev: str, reason: str, message: str):
        self.asset = asset
        self.rev = rev
        self.reason = reason
        super().__init__(message)


class NoSinglePathError(ValueError):
    """Raised when one path is asked for an asset of several files that is read from the store.

    Another pipeline's folder or glob of files is read from the store, where
    a snapshot's folder may keep only what changed and the rest sit in other
    snapshots' folders: there is no one folder to hand out. By declaration,
    such an asset has files, not a path, so that a call that works does not
    stop working when the upstream takes another snapshot. ``data.files()``
    and ``assets.files()`` list them; ``data.load()`` and ``data.sql()``
    read them where they are; ``assets.gathered()`` lays them out in a
    temporary folder for a loader that needs one.

    Attributes:
        ref: The reference, as it was asked for.
        kind: The kind of asset.
        count: How many files it is.
        places: How many folders the store keeps them in.
    """

    def __init__(self, ref: str, kind: str, count: int, places: int):
        self.ref = ref
        self.kind = kind
        self.count = count
        self.places = places
        what = "a dataset" if kind == "dataframe" else f"a {kind}"
        if places == 1:
            where = (
                "kept in one place in the store today; a folder or a glob read from the store has no one path, so "
                "that it reads the same when its files come to sit in several snapshots' folders"
            )
        else:
            where = f"kept in {places} places in the store, so there is no one folder"
        if kind == "dataframe":
            how = f"Read it with data.load({ref!r}), or hand data.files({ref!r}) to your own reader."
        else:
            how = (
                f"assets.files({ref!r}) lists them; `with assets.gathered({ref!r}) as folder:` lays them out "
                f"in a temporary folder for a loader that needs one."
            )
        super().__init__(f"{ref!r} is {what} of {count} file{'s' if count != 1 else ''}, {where}. {how}")


#: Where the Quickstart says how a folder that has scripts already gets its chartbook.toml
OWN_FOLDER_URL = "https://backofficedev.github.io/chartbook/getting-started.html#own-folder"


#: The shortest chartbook.toml that `chartbook run` builds, once its two names in capitals are a project's own
STARTER = """\
[scripts]
build = "python YOUR_SCRIPT.py"

[dataframes.my_data]
path = "YOUR_DATA.csv"
"""


def no_manifest_said(directory, starter: bool = False) -> str:
    """Why a folder a command was pointed at holds no pipeline, and where one is, as far as can be told.

    ``No chartbook.toml in …``, then: that no such folder is there; that the
    path given is the manifest itself, whose folder is meant; or the folder
    above it whose ``chartbook.toml`` it is inside of (a command typed in
    ``src/``).

    :param starter: Whether a small ``chartbook.toml`` to begin with is
        printed, where there is no project: for the command that builds one.
    """
    directory = Path(directory)
    said = f"No chartbook.toml in {'this folder' if _is_here(directory) else directory}."
    try:
        if directory.is_file():
            if directory.name in ("chartbook.toml", "catalog.toml"):
                return f"{said} That is the manifest itself: give its folder, {directory.parent}."
            return f"{said} That is a file: give the pipeline's folder."
        if not directory.exists():
            return f"{said} There is no such folder."
        for above in directory.resolve().parents:
            if (above / "chartbook.toml").is_file():
                return f"{said} It is inside the pipeline whose chartbook.toml is in {above}: run the command there."
        # A repository of several pipelines, typed in at its top: the folders right below it that hold one
        below = sorted(
            child.name for child in directory.iterdir()
            if not child.name.startswith(".") and (child / "chartbook.toml").is_file()
        )
        if below:
            shown = ", ".join(below[:10]) + (f", and {len(below) - 10} more" if len(below) > 10 else "")
            return f"{said} The folders in it that hold a pipeline: {shown}. Run the command in one of them."
    except OSError:
        pass
    if starter:
        shown = "".join(f"  {line}" if line.strip() else line for line in STARTER.splitlines(keepends=True))
        return (
            f"{said} Go to your project's folder, or name it with --project-dir.\n"
            f"To make this folder a project, save this in it as chartbook.toml, and change the names in capitals:\n\n{shown}\n"
            f"`build` is the command that makes everything, and `path` a file that it writes. More on it:\n  {OWN_FOLDER_URL}\n"
            "To begin a new project from the template: `chartbook init`"
        )
    return (
        f"{said} Go to your project's folder, or name it with --project-dir.\nTo begin with a folder that has your scripts "
        f"already, write a chartbook.toml in it:\n  {OWN_FOLDER_URL}\nTo begin a new project from the template: `chartbook init`"
    )




#: For each kind of missing file (``MissingFile.file_type``) of an asset, the manifest table and key that name it.
DECLARED_FILES = {
    "dataframe": ("dataframes", "path"),
    "dataframe_docs": ("dataframes", "docs_path"),
    "chart": ("charts", "path"),
    "chart_preview": ("charts", "preview_path"),
    "chart_docs": ("charts", "docs_path"),
    "table": ("tables", "path"),
    "table_data": ("tables", "data_path"),
    "table_preview": ("tables", "preview_path"),
    "table_docs": ("tables", "docs_path"),
    "notebook": ("notebooks", "path"),
    "note": ("notes", "path"),
    "model": ("models", "path"),
    "model_metrics": ("models", "metrics_path"),
    "model_docs": ("models", "docs_path"),
    "file": ("files", "path"),
    "file_docs": ("files", "docs_path"),
}


def _where_declared(mf) -> str:
    """Where chartbook.toml names a missing file: ``charts.c1.docs_path``, ``project.readme``."""
    if mf.file_type in ("readme", "logo", "favicon"):
        return f"project.{mf.file_type}"
    table, key = DECLARED_FILES[mf.file_type]
    item = mf.item_id if all(c.isalnum() or c in "_-" for c in str(mf.item_id)) else f'"{mf.item_id}"'
    return f"{table}.{item}.{key}"
