"""Running a script in a pipeline.

A pipeline names its commands in ``[scripts]``. ``build`` is the one that
makes its assets current, and it is usually one word: ``doit``, ``make``,
``snakemake``. That tool decides what inside the pipeline is out of date::

    $ chartbook run
    ftsfr/rate_forecast: pinning what it depends on
    ftsfr/fed_yield_curve: 3 pinned
    Wrote chartbook.lock.
    ftsfr/rate_forecast: build

``chartbook run`` builds the pipeline it is run in. First it sees that
what the pipeline depends on can be read, and it does that without ever
touching another pipeline's working directory:

- **It never builds in a folder the pipeline depends on**, unless asked
  to with ``--upstream``. A ``path`` dependency is a directory somebody
  works in. They may be half-way through a change. This pipeline reads
  what is pinned, not what is there, so running that folder's build would
  disturb its owner and change nothing this pipeline reads. It is its
  owner's to build; ``--upstream`` builds and snapshots one with no
  snapshot to pin, for folders that are yours.
- **A git dependency is built once, in a clean copy.** Nobody works in
  ChartBook's own copy of a commit, so there is nothing to disturb. The
  build runs in a writable copy of the checkout
  (:meth:`chartbook.gitcache.GitCache.work_copy`), which is how data that a
  repository builds and does not commit comes to be there to pin. It is
  built once for a commit. ``force`` builds it again, which is how data
  that is pulled from outside is refreshed on purpose.
- **What has no pin yet is pinned**, just before the build, so the
  pipeline's code can read it. **A pin that exists is never moved.**
  ``chartbook lock inputs --update`` is the only thing that moves one.

In a catalog, the script is run in each of the catalog's pipelines, one
that another of them depends on first.

This is not a task runner. There is one string per script name, no
dependencies between scripts, no retries, no schedule and no history. See
"Running things" and "Not doing" in ``docs_src/design/asset-graph.md``, and
"The snapshot model" in ``docs_src/design/overview.md`` for why a pipeline
is never built from the outside in.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional, Union

from chartbook import _say, _surroundings, built, jsonfile, lock, looking
from chartbook import snapshot as snapshots
from chartbook.gitcache import (
    GitCache,
    GitError,
    default_git_cache,
    forget_built,
    is_built,
    local_url,
    mark_built,
)
from chartbook.identity import derive_pipeline_id, strip_url_credentials
from chartbook.manifest import (
    BUILD_SCRIPT,
    RequiresChartbookError,
    read_scripts,
    require_client,
    resolve_project_type,
    validate_dependencies,
)
from chartbook.resolve import BATCH_ENV_VAR, MANIFEST_NAME, UNDECLARED_ENV_VAR
from chartbook.store import ReadOnlyStoreError, Store, StoreError, StoreNotAvailableError, default_store
from chartbook.utils import and_also


#: Set for a script while ChartBook runs it: the pipeline's directory, and
#: the script's name. They are how a command that would run that same
#: script again can tell that it was called from inside it.
RUN_DIR_ENV_VAR = "CHARTBOOK_RUN_DIR"
RUN_SCRIPT_ENV_VAR = "CHARTBOOK_RUN_SCRIPT"

#: Every script ChartBook is running, outermost first, as a JSON list of
#: ``[directory, script]`` pairs, so that any character a directory can hold
#: survives. The two variables above are the innermost; this is the whole
#: chain, so that two pipelines whose scripts call each other are caught as
#: well as one that calls itself.
RUN_STACK_ENV_VAR = "CHARTBOOK_RUN_STACK"


def _stack() -> list[tuple[str, str]]:
    """The scripts this process is running inside, outermost first."""
    text = os.environ.get(RUN_STACK_ENV_VAR, "")
    entries: object = []
    if text:
        try:
            entries = jsonfile.loads(text)
        except ValueError:
            entries = []
    if not isinstance(entries, list):
        entries = []
    found = [
        (entry[0], entry[1])
        for entry in entries
        if isinstance(entry, list) and len(entry) == 2 and all(isinstance(e, str) for e in entry)
    ]
    # The innermost is kept separately too, in two plain variables, so a
    # stack that has been mangled still stops the simplest loop
    inside, name = os.environ.get(RUN_DIR_ENV_VAR), os.environ.get(RUN_SCRIPT_ENV_VAR)
    if inside and name and (inside, name) not in found:
        found.append((inside, name))
    return found


def running(directory: Union[str, Path], script: str) -> bool:
    """Whether this process is inside that script of that pipeline.

    A build script that calls ``chartbook run`` in
    its own pipeline would be run by the command it calls, without end; so
    would two pipelines whose build scripts each run the other's. Every
    script ChartBook is running is in :data:`RUN_STACK_ENV_VAR`, and a
    pipeline anywhere in it is one this process is already inside.
    """
    try:
        here = Path(directory).resolve()
    except OSError:
        return False
    for inside, name in _stack():
        if name != script:
            continue
        try:
            if Path(inside).resolve() == here:
                return True
        except OSError:
            continue
    return False


#: The file each build tool reads its tasks from, at a pipeline's top, by the word that runs the tool.
BUILD_TOOL_FILES = {
    "doit": ("dodo.py",),
    "make": ("GNUmakefile", "makefile", "Makefile"),
    "just": ("justfile", "Justfile", ".justfile"),
}

# `chartbook build`, or `python -m chartbook.cli build`
_CHARTBOOK_BUILD = re.compile(r"(?<![\w-])chartbook(?:\.cli)?\s+build(?![\w-])")


def _tool_files(directory: Path, command: Optional[str]) -> list[str]:
    """The task files of the build tools *command* runs, as named in *directory*; every tool's when *command* is None."""
    words = set(re.findall(r"[A-Za-z0-9_.-]+", command)) if command is not None else set(BUILD_TOOL_FILES)
    wanted = [name for tool, names in BUILD_TOOL_FILES.items() if tool in words for name in names]
    try:
        present = set(os.listdir(directory))  # the name as it is on disk, on a disk that ignores case too
    except OSError:
        return []
    return [name for name in wanted if name in present]


def _runs_build(value: str) -> bool:
    """Whether a command line runs `chartbook build` on this pipeline: not on another, by --project-dir."""
    return bool(_CHARTBOOK_BUILD.search(value)) and "--project-dir" not in value


def _in_python(text: str) -> Optional[tuple[int, str]]:
    """The first line of Python source whose code runs `chartbook build`: in a string, or as `"chartbook", "build"`.

    Read with Python's own tokenizer, so a comment is no code, and a
    triple-quoted string (a docstring, a block of text) is not taken for a
    command.
    """
    import io
    import tokenize

    strings: list[tuple[int, str]] = []  # the string tokens of the current run of `"a", "b", ...`
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return None
    def _flush() -> Optional[tuple[int, str]]:
        if len(strings) >= 2:
            for i in range(len(strings) - 1):
                if strings[i][1] == "chartbook" and strings[i + 1][1] == "build":
                    joined = " ".join(s for _, s in strings[i:])
                    if _runs_build(joined):
                        return strings[i][0], "chartbook build"
        return None

    for token in tokens:
        if token.type == tokenize.STRING:
            raw = token.string
            body = raw.lstrip("rRbBuUfF")
            if body.startswith(('"""', "'''")):
                hit = _flush()
                if hit is not None:
                    return hit
                strings = []
                continue
            value = body[1:-1] if len(body) >= 2 else body
            if _runs_build(value):
                return token.start[0], value
            strings.append((token.start[0], value))
        elif token.type == tokenize.OP and token.string == ",":
            continue
        elif token.type in (tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT):
            continue
        else:
            hit = _flush()
            if hit is not None:
                return hit
            strings = []
    return _flush()


def _in_recipes(text: str) -> Optional[tuple[int, str]]:
    """The first line of a Makefile or a justfile that runs `chartbook build`, a comment cut off first."""
    for number, line in enumerate(text.splitlines(), 1):
        code = re.split(r"(?:^|\s)#", line, maxsplit=1)[0]
        if _runs_build(code):
            return number, code.strip()
    return None


def build_tool_runs_chartbook_build(
    directory: Union[str, Path], command: Optional[str] = None
) -> Optional[tuple[str, int, str]]:
    """A line of a pipeline's build tool's own file that runs ``chartbook build``: the file, the line number, what it runs.

    Before 0.2.0, ``chartbook build`` rendered the site, and a ``dodo.py``
    task said ``chartbook build -f`` to do it. From 0.2 through 0.3 that
    command ran the build script first; 0.4 removes it. Such tasks must
    now use ``chartbook docs build -f``. Only
    the task file of the tool *command* runs is read: ``dodo.py`` for doit,
    a ``Makefile`` for make, a ``justfile`` for just (each, with *command*
    None). What is not run is not taken: a comment, a docstring, a
    ``chartbook build --project-dir`` of another pipeline.

    :param command: The pipeline's build command, as ``[scripts] build`` says it.
    :returns: The first such line, or None.
    """
    directory = Path(directory)
    for name in _tool_files(directory, command):
        try:
            text = (directory / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found = _in_python(text) if name.endswith(".py") else _in_recipes(text)
        if found is not None:
            return name, found[0], found[1]
    return None


def kept_missing(directory: Union[str, Path], store: Optional[Store] = None, nowhere: Optional[list] = None, in_part: Optional[dict] = None) -> list:
    """The assets a pipeline marks ``keep = true`` that are not on disk while a snapshot in the store holds them.

    Not on disk too is a folder, or a glob, where a ``chartbook restore``
    was cut short, or is running now (:func:`kept_cut_short`): some of its
    files may be there, and are not the asset. And one that has lost some
    of its files (:func:`chartbook.snapshot.files_gone`): a build that
    finds them missing makes those again, at their price.

    For each: its reference within the pipeline, its path as declared, and
    the newest snapshot of the pipeline holding its bytes, in the store and
    whole (:func:`chartbook.snapshot.newest_holder`). This is the one
    moment a build would make a costly asset again that could be put back
    instead (``docs_src/design/keep.md``): an asset no snapshot holds has
    to be made, and nothing is said of it. A pipeline that is not in git
    has no snapshots, and a shallow clone sees only the commits it has.

    :param nowhere: A list that the name of each one not on disk that no
        snapshot found here holds is added to.
    :param in_part: A table that each one which lost only some of its files
        is added to, by its name, with those files
        (:class:`chartbook.snapshot.Gone`).
    :raises ValueError: If the manifest cannot be read.
    :raises chartbook.snapshot.SnapshotError: If whether the store has one
        cannot be told, as a snapshot's record cannot be read; or if a
        snapshot holds it and its bytes are not in the store, or not whole.
    """
    from chartbook import hashing
    from chartbook.resolve import declared_files

    directory = Path(directory).resolve()
    raw = _read_manifest(directory)
    marked = snapshots.keeps_of(raw)
    if not marked:
        return []
    declared = {str(local): (path, absolute) for local, path, absolute in declared_files(directory)}
    missing = []
    partly: dict = {}  # a folder or a glob that is there and may have lost files: what was found, and what the last build's note tells
    left = None
    # A structured table is its data file, display file and preview: missing where any of them is, and stopped for
    # only where `chartbook restore` would put every missing one back (snapshots.restorable_table)
    parts_missing = {}
    for name in sorted(marked):
        table_entry = snapshots.structured_table_entry(raw, name)
        if table_entry is not None:
            gone = snapshots.missing_table_parts(directory, table_entry)
            if gone:
                parts_missing[name] = gone
                missing.append(name)
            continue
        if name not in declared:
            continue  # a table or a query: nothing on disk to miss
        found = hashing.find_files(declared[name][1])
        if found is None or not found.files or hashing.cut_short(declared[name][1]) is not None:
            missing.append(name)
        elif not found.single:
            # A folder or a glob that is there: whole where the last build here left it so, which costs no look at the store
            if left is None:
                left = built.left(directory) or {}
            gone = snapshots.files_gone(declared[name][1], found, left, directory=directory)
            if gone is None or gone.files:
                partly[name] = (found, gone)
                missing.append(name)
    if not missing:
        return []
    store = store if store is not None else default_store()
    pipeline = ""
    try:
        pipeline = snapshots.pipeline_in(directory)
        line, history = snapshots.line_and_history(directory, store, raw, missing)
    except snapshots.SnapshotError:
        # In no repository, or one with no commit yet: it has no snapshots. But a record that cannot be read may hold one
        unread = snapshots.unreadable_newer(store, pipeline) if pipeline else ""
        gone = [name for name in missing if name not in partly or partly[name][1] is not None]
        if unread and gone:
            raise _kept_and_not_to_be_had(gone[0], snapshots.CannotTell(unread), _not_on_disk(gone[0], declared, partly)) from None
        return []
    held = []
    try:
        locked = snapshots.locked_outputs(directory, raw)
    except (lock.LockError, OSError, ValueError):
        locked = {}  # said before the build, by what reads the lockfile next
    for name in missing:
        if name in parts_missing:
            holder, why = snapshots.restorable_table(
                directory, snapshots.structured_table_entry(raw, name), parts_missing[name], history, store, name, pipeline, line
            )
            # With its data on disk, only its picture is missing, which the build draws again from it: no snapshot may
            # have one of this data, and a stop for it would never end
            data_gone = any(which == "data" for which, _ in parts_missing[name])
            if holder is None and (isinstance(why, snapshots.CannotTell) or (data_gone and why != snapshots.NO_SNAPSHOT_HOLDS_IT)):
                raise _kept_and_not_to_be_had(name, why)
            if holder is not None:
                held.append((name, ", ".join(declared for _, declared in parts_missing[name]), holder))
            continue
        # The one `chartbook restore` would use, by the same rule. A version whose bytes are not in the store stops
        # the build too: they may be on their way, in a sync
        holder, why, _ = snapshots.version_to_restore(history, store, name, locked.get(name), pipeline=pipeline, line=line)
        if name in partly:
            found, gone = partly[name]
            if gone is None and holder is not None:
                # The last build's note does not say: fewer files than the version that would be put back, and those the same
                try:
                    held_there = snapshots.files_held(store, holder, name)
                except StoreError as error:  # the store went away since the version was found in it
                    raise snapshots.SnapshotError(
                        f"{name} is kept, and whether it has lost some of its files cannot be told: {str(error).rstrip('.')}"
                    ) from None
                gone = snapshots.files_gone(declared[name][1], found, None, held_there)
            if gone is None or not gone.files:
                del partly[name]  # nothing of it is known to be gone
                continue
            partly[name] = (found, gone)
        if holder is None and why != snapshots.NO_SNAPSHOT_HOLDS_IT:
            raise _kept_and_not_to_be_had(name, why, _not_on_disk(name, declared, partly))
        if holder is not None:
            held.append((name, declared[name][0], holder))
            if name in partly and in_part is not None:
                in_part[name] = partly[name][1]
    if nowhere is not None:
        nowhere += [name for name in missing if name not in {one for one, _, _ in held} and name not in partly]
    return held


def _not_on_disk(name: str, declared: dict, partly: dict) -> str:
    """ "is not on disk", or how many of its files are not, of an asset :func:`kept_missing` found."""
    gone = partly[name][1] if name in partly else None
    return "is not on disk" if gone is None else snapshots.gone_said(declared[name][0], gone)


def _of_a_shallow_clone(step: "Step", names: list, store: Optional[Store], remake: str) -> str:
    """What is said of kept outputs that are not on disk and that no snapshot found here holds, where the clone is shallow; empty where it is not.

    :raises RunError: If the store has a snapshot of this pipeline that
        holds one, at a commit the clone does not have.
    """
    if not names or not snapshots.is_shallow(step.directory):
        return ""
    fetch, there = snapshots.unshallow_command(step.directory), in_its_folder(step.directory)
    found = snapshots.beyond_the_clone(step.directory, store if store is not None else default_store(), names)
    if not found:
        are = "are" if len(names) > 1 else "is"
        return _say.then(
            f"{step.id}: {', '.join(names)} {are} kept, and not on disk. This clone is shallow, so a snapshot of an earlier commit is not found. To get the history:",
            fetch,
        )
    them = "them" if len(found) > 1 else "it"
    raise RunError("\n".join([
        *(
            f"{step.id}: {name} is kept, and is not on disk. The store has its version from {taken.commit[:7]}, made "
            f"{taken.made_at[:10]} {taken.made_at[11:16]} UTC, and this clone is shallow and does not have that commit."
            for name, taken in found
        ),
        _say.then(f"Nothing was built. To get the history, and put {them} back:", fetch, f"chartbook restore{there}"),
        _say.then(f"To make {them} again, which the build does:", remake),
    ]))


class KeptStop(snapshots.SnapshotError):
    """What stops a build where a kept asset is not on disk, and a snapshot has it that cannot be read now, or may have it.

    Attributes:
        ways: Lines a person may type about it, each with the words that
            say what it is for (:class:`chartbook.snapshot.CannotTell`).
        remake: The words before the line that builds all the same, where
            "which makes it again" would not be so.
    """

    def __init__(self, said: str, ways: Iterable = (), remake: str = "") -> None:
        super().__init__(said)
        self.ways, self.remake = tuple(ways), remake


def _kept_and_not_to_be_had(name: str, why: str, where: str = "is not on disk") -> KeptStop:
    """The stop for a kept asset that is not on disk, where a snapshot has it that cannot be read now, or may have it: what is so, then why, each a sentence."""
    waits = "" if isinstance(why, snapshots.CannotTell) else " If a sync is still bringing its files, wait for it to finish."
    reason = str(why).rstrip(".")
    if re.match(r"[a-z]+ ", reason):  # a word that begins the sentence, and no name, path or command
        reason = reason[0].upper() + reason[1:]
    return KeptStop(f"{name} is kept, and {where}. {reason}.{waits}", getattr(why, "ways", ()), getattr(why, "remake", ""))


def _stopped_for_kept(step_id: str, error: Exception, again: str) -> str:
    """What `chartbook run` says where :func:`kept_missing` stopped it: why, then each line to type alone on its line, the one that builds all the same last."""
    said = str(error)
    lines = [f"{step_id}: {said}" + ("" if said.endswith(".") or "\n" in said else ".")]
    ways = [*getattr(error, "ways", ()), (getattr(error, "remake", "") or "To build all the same, which makes it again:", again)]
    for number, (words, command) in enumerate(ways):
        lines.append(_say.then(("Nothing was built. " if number == 0 else "") + words, command))
    return "\n".join(lines)


def kept_cut_short(directory: Union[str, Path], declared: str) -> Optional[Path]:
    """Of an asset :func:`kept_missing` names, by its declared path: what a ``chartbook restore`` that was cut short, or is running now, has where its files go (:func:`chartbook.hashing.cut_short`); None where it is simply not there."""
    from chartbook import hashing

    return hashing.cut_short(Path(os.path.normpath(Path(directory).resolve() / declared)))


def in_its_folder(folder: Union[str, Path]) -> str:
    """`` --project-dir FOLDER`` for a pipeline that is not in the folder the command was typed in, to follow a command a message names; else empty.

    Quoted as this system's shell takes it, as the list of what is not in
    a store quotes a folder, so that the command can be pasted.
    """
    from chartbook.missing import _quoted

    try:
        if os.path.samefile(folder, Path.cwd()):  # however either is spelled
            return ""
    except OSError:
        pass
    return " --project-dir " + _quoted(folder)


def _as_an_argument(folder: Union[str, Path]) -> str:
    """:func:`in_its_folder` for `chartbook trust`, which takes the folder with no option before it."""
    return in_its_folder(folder).replace(" --project-dir", "", 1)


class RunError(Exception):
    """Raised when the pipelines to run cannot be put in an order, or found."""


class NoStoreToWriteError(RunError):
    """Raised before anything is built, where the run is to make a snapshot and no store takes it; its cause is what the store says (:class:`chartbook.store.ReadOnlyStoreError`)."""


class NoScriptError(RunError):
    """Raised when the pipelines to run have no script of the name."""


class NotTrustedError(RunError):
    """Raised when a pipeline to run is in a folder that is not trusted to run."""


@dataclass(frozen=True)
class Step:
    """One pipeline a script may be run in, in the order they come.

    Attributes:
        id: The pipeline's name: its own ID. For a ``git`` dependency that
            could not be fetched, or whose manifest sets no ``id``, the key
            it is declared under.
        directory: Where it is, and where its script runs. For a ``git``
            dependency, its working copy. None if it could not be fetched.
        source: How it comes to be in the order: ``"asked"`` (the pipeline
            ``run`` was given, or a member of the catalog it was given),
            ``"upstream"`` (with ``--upstream``, a ``path`` dependency on
            this machine with no snapshot to pin, built and snapshotted
            first) or ``"git"`` (a git dependency of one of those).
        scripts: Its named scripts.
        has_dependencies: Whether it declares any.
        missing: Why it cannot be run, if it cannot: it could not be fetched.
        built: For a ``git`` dependency, whether its build has already
            finished in this working copy.
        snapshot_first: With ``--upstream``, whether it is snapshotted once
            built, before what pins it: an upstream, and a catalog member
            another pipeline of the run pins by path that has no snapshot.
        asked_by: For a ``git`` dependency, the folder of the pipeline the
            run builds that depends on it, itself or through another git
            dependency: its ``.env`` has the keys for the build.
    """

    id: str
    directory: Optional[Path]
    source: str
    scripts: dict = field(default_factory=dict)
    has_dependencies: bool = False
    missing: str = ""
    built: bool = False
    snapshot_first: bool = False
    asked_by: Optional[Path] = None


@dataclass
class RunReport:
    """What a run did.

    Attributes:
        script: The script that was run.
        ran: The pipelines it was run in, in order.
        skipped: The pipelines it was not run in, each with why.
        failed: The pipeline in which it failed, if it did.
        exit_code: 0, or the exit code of what failed.
        script_failed: Whether it was the script itself that failed.
        not_as_it_says: What the check after the build found, each problem.
        reason: What went wrong, when it was not the script itself.
        snapshots: The snapshot made of each pipeline after its build, as
            :class:`chartbook.snapshot.SnapshotReport`.
        undeclared: Where a build failed: the pipelines its code read, from
            the pipeline's own folder, that its manifest does not declare,
            as the reads named them and in the order they were refused.
            ``chartbook run`` offers to declare the first.
        to_snapshot: The pipelines asked for that were built and not
            snapshotted, the run not having been asked to, and that declare
            something a snapshot holds. A run makes no snapshot unless it
            is told to (``docs_src/design/one-command.md``), and
            ``chartbook run`` ends by naming the command that makes one.
        not_noted: Of those, by ID, the ones of whose build no note could
            be kept because git does not trust the repository they are in,
            with what :func:`chartbook.snapshot.code_of` says of it: the
            command that makes git trust it; or because another run of it
            began while it ran, or the note could not be written. A
            snapshot of one would be refused, so ``chartbook run`` ends by
            saying this instead.
        linked: Of those, by ID, the ones whose build read a dependency
            by ``chartbook.links.toml``, or left a file that an earlier
            such build made, with why a snapshot of it is refused
            (:func:`chartbook.built.linked`). ``chartbook run`` ends by
            saying so, and what to do.
        older: By ID, the outputs of each that its build left as they were
            though data they are made from changed
            (:class:`chartbook.older.Older`). A snapshot is refused for
            them, and ``chartbook run`` says which and what to do.
        not_in_store: Where the pipeline asked for could not be pinned for
            want of pipelines to build: what it reads that is not in the
            store, each after everything it reads
            (:class:`chartbook.missing.Listing`). ``reason`` is
            :data:`NOT_IN_STORE` where that is all that stopped the run.
    """

    script: str
    ran: list[Step] = field(default_factory=list)
    skipped: list[tuple[Step, str]] = field(default_factory=list)
    snapshots: list = field(default_factory=list)
    to_snapshot: list[Step] = field(default_factory=list)
    not_noted: dict[str, str] = field(default_factory=dict)
    #: Of *to_snapshot*, by ID, those in no git repository
    not_in_git: list[str] = field(default_factory=list)
    #: Of *to_snapshot*, by ID, those whose build changed their source, of which a snapshot is taken after one more build
    build_again: list[str] = field(default_factory=list)
    #: Pipelines built whose outputs differ from chartbook.lock, of which a snapshot would be refused
    not_as_locked: list[str] = field(default_factory=list)
    #: Of those, the ones with a slip of ``date_col`` in the manifest: to lock the outputs again would lock the mistake
    misspelled: list[str] = field(default_factory=list)
    #: Of *to_snapshot*, by ID, the `keep = true` outputs that its build left in another version than this branch's
    #: (:func:`chartbook.snapshot.kept_otherwise`)
    kept_otherwise: dict = field(default_factory=dict)
    linked: dict = field(default_factory=dict)
    older: dict = field(default_factory=dict)
    undeclared: list[str] = field(default_factory=list)
    not_in_store: Optional[object] = None
    failed: Optional[Step] = None
    exit_code: int = 0
    script_failed: bool = False
    #: What the check after the build found, where that is what stopped the run (:class:`chartbook.check.Problem`)
    not_as_it_says: list = field(default_factory=list)
    reason: str = ""
    output_locks: list = field(default_factory=list)
    output_verify: list = field(default_factory=list)
    #: By ID, the manifest of each pipeline asked for as the check after its build loaded it: `chartbook run` asks it
    #: whether the pipeline records a review or has a policy, and reads no file again for that
    manifests: dict = field(default_factory=dict)
    #: How many pipelines it was to run in: with one, nothing was to come after it
    steps: int = 1


#: A run's ``reason`` where all that stopped it is in its ``not_in_store``: the list says the rest.
NOT_IN_STORE = "what it reads is not in your store"


@contextlib.contextmanager
def _no_links(frozen: bool):
    """Under ``--frozen``, read what is pinned and follow no link (:func:`chartbook.links.read`), here and in what is started here."""
    before = os.environ.get("CHARTBOOK_FROZEN")
    if frozen:
        os.environ["CHARTBOOK_FROZEN"] = "1"
    try:
        yield
    finally:
        if frozen:
            if before is None:
                os.environ.pop("CHARTBOOK_FROZEN", None)
            else:
                os.environ["CHARTBOOK_FROZEN"] = before


@contextlib.contextmanager
def _checks_warnings(said: list):
    """Record the warnings the post-build checks give, into *said*, for the run to say in its own words.

    Each of ChartBook's own ``UserWarning`` is recorded every time it is
    given, not once per line of code, and whatever filter would hide it:
    these are the run's lines. A filter that makes it an error
    (``PYTHONWARNINGS=error``) is never overridden, and still raises. Every
    other warning meets the filters as they are.
    """
    import warnings

    def an_error() -> bool:
        # The first filter that would take one of ChartBook's own UserWarnings, as Python reads them, says "error"
        for action, _, category, module, _ in warnings.filters:
            if issubclass(UserWarning, category) and (module is None or module.match("chartbook.check")):
                return action == "error"
        return warnings.defaultaction == "error"

    with warnings.catch_warnings(record=True) as recorded:
        if not an_error():
            warnings.filterwarnings("always", category=UserWarning, module=r"chartbook(\.|$)")
        try:
            yield
        finally:
            said.extend(recorded)


def _said_of_checks(recorded: list) -> list[str]:
    """Of the warnings :func:`_checks_warnings` recorded, ChartBook's own ``UserWarning`` messages, each once; every other is given again as it was."""
    import warnings

    import chartbook

    package = Path(chartbook.__file__).resolve().parent
    ours = []
    for one in recorded:
        try:
            from_here = Path(one.filename).resolve().is_relative_to(package)
        except (OSError, ValueError, TypeError):
            from_here = False
        if issubclass(one.category, UserWarning) and from_here:
            each = getattr(one.message, "each", None)  # one warning of many things (check.UnreadInputs)
            ours.append(str(one.message) if each is None else _say.AsOne(str(one.message), each))
        else:
            # A library's DeprecationWarning, ResourceWarning...: not the run's to say, and not swallowed
            warnings.warn_explicit(one.message, one.category, one.filename, one.lineno, source=one.source)
    return list(dict.fromkeys(ours))


def _no_store_to_write(store: Optional[Store], pipeline: str) -> Optional[ReadOnlyStoreError]:
    """Why a snapshot of a pipeline would be refused by a store that may only be read, asked before anything is built; None where it would not be.

    Asked of the catalog's stores as the snapshot asks it
    (``Stores.for_writing``), and only for this: a store that the catalog
    says may only be read is how the catalog is written, and an hour of
    building mends nothing. A store that is away may be back by the end
    of a build, and is the snapshot's to say then, as it was. A folder
    that the system does not let this user write to is asked of too, and
    nothing here tries a write.
    """
    try:
        stores = store if store is not None else default_store()
        for_writing = getattr(stores, "for_writing", None)
        if for_writing is None:
            return None
        for_writing(pipeline)
    except ReadOnlyStoreError as error:
        return error
    except Exception:  # noqa: BLE001 - whatever else is wrong with the stores is said where it was, by what meets it next
        return None
    return None


def _declares_what_a_snapshot_holds(directory: Path) -> bool:
    """Whether a pipeline declares anything a snapshot could hold: an asset with a path, or a dataframe in a source.

    One that does not yet is told nothing of snapshots at the end of a
    run: there is nothing of it for one to take.
    """
    from chartbook.manifest import section_that_is_no_table
    from chartbook.resolve import declared_files, declared_in_source

    try:
        raw = _read_manifest(directory)
        if section_that_is_no_table(raw, MANIFEST_NAME):
            return True  # it means to declare something: the snapshot says what is wrong with how
        return bool(declared_files(directory)) or bool(declared_in_source(directory)) or bool(raw.get("claims"))
    except (OSError, ValueError):
        return True  # a manifest that cannot be read is said by what reads it next


def what_a_build_writes(directory: Union[str, Path]) -> list[tuple[str, str, list]]:
    """What a pipeline's manifest declares with a path that a build is to write: each as ``chartbook path`` names it, its path as declared, and its files that are there.

    Read from the raw ``chartbook.toml``, as a snapshot reads it, and asked
    as a snapshot asks: an asset is there when its path holds a file, so a
    folder with nothing in it, or a pattern that matches nothing, is not.
    A dataframe, a chart, a notebook, a model, the scores a model declares
    (``metrics_path``), a files asset and the file of a DuckDB source are
    looked for. A dataframe that is a table or a query in a source has no
    file of its own (its source's file is what the build writes), and a
    note is prose kept in git, which no build writes: neither is.

    :raises OSError: If there is no ``chartbook.toml`` there to read.
    :raises ValueError: If it is not valid TOML.
    """
    from chartbook import hashing
    from chartbook.resolve import declared_files

    # Whole, so that a source's file is not looked for under the folder's own name a second time
    directory = Path(os.path.abspath(directory))
    written = []
    for local, declared, absolute in declared_files(directory):
        if local.kind == "note":
            continue
        found = hashing.find_files(absolute)
        written.append((str(local), declared, list(found.files) if found is not None else []))
    models = _read_manifest(directory).get("models") or {}
    for name in sorted(models) if isinstance(models, dict) else ():
        scores = models[name].get("metrics_path") if isinstance(models[name], dict) else None
        if isinstance(scores, str) and scores.strip():
            path = Path(os.path.normpath(directory / scores))
            written.append((f"model/{name}'s scores", scores, [path] if looking.is_file(path) else []))
    # Claim data_path and Table companion paths (data_path, preview_path) are written during a build:
    # classifying them here ensures built.py never triggers a false source-change refusal.
    try:
        raw_m = _read_manifest(directory)
    except (OSError, ValueError):
        raw_m = {}
    claims_map = raw_m.get("claims") or {}
    for name in sorted(claims_map) if isinstance(claims_map, dict) else ():
        centry = claims_map[name]
        if not isinstance(centry, dict):
            continue
        for field_key in ("data_path", "table_path"):
            declared_p = centry.get(field_key)
            if isinstance(declared_p, str) and declared_p.strip():
                path = Path(os.path.normpath(directory / declared_p))
                written.append((f"claim/{name}", declared_p, [path] if looking.is_file(path) else []))
    tables_map = raw_m.get("tables") or {}
    for name in sorted(tables_map) if isinstance(tables_map, dict) else ():
        tentry = tables_map[name]
        if not isinstance(tentry, dict):
            continue
        for field_key in ("data_path", "preview_path"):
            declared_p = tentry.get(field_key)
            if isinstance(declared_p, str) and declared_p.strip():
                path = Path(os.path.normpath(directory / declared_p))
                written.append((f"table/{name}", declared_p, [path] if looking.is_file(path) else []))
    charts_map = raw_m.get("charts") or {}
    for name in sorted(charts_map) if isinstance(charts_map, dict) else ():
        centry = charts_map[name]
        if not isinstance(centry, dict):
            continue
        declared_p = centry.get("preview_path")
        if isinstance(declared_p, str) and declared_p.strip():
            path = Path(os.path.normpath(directory / declared_p))
            written.append((f"chart/{name}", declared_p, [path] if looking.is_file(path) else []))
    # The file of a DuckDB source: what its tables and queries are read from, and what a snapshot writes them out of
    from chartbook.backends import MEMORY_URL, duckdb_path
    from chartbook.manifest import validate_sources

    declared_sources = _read_manifest(directory).get("sources")
    for name in sorted(declared_sources) if isinstance(declared_sources, dict) else ():
        try:
            # One at a time: a source that does not read (`chartbook run --check` says which, and why)
            # is passed over, and does not take the look at the others with it
            source = validate_sources({name: declared_sources[name]}, directory)[name]
            url = source.get("_resolved_url")
            if source.get("backend") != "duckdb" or not url or url == MEMORY_URL:
                continue
            path = Path(duckdb_path(url, directory))
        except (ValueError, KeyError, TypeError):
            continue
        try:
            shown = "./" + path.resolve().relative_to(directory.resolve()).as_posix()
        except ValueError:
            shown = str(path)
        written.append((f"source {name}", shown, [path] if looking.is_file(path) else []))
    return written


def unwritten(directory: Union[str, Path]) -> list[tuple[str, str]]:
    """What a pipeline's manifest declares with a path that a build is to write, and that is not there: each as ``chartbook path`` names it, with its path as declared.

    One that is there as a Git LFS pointer is not (:func:`lfs_pointers`).

    :raises OSError: If there is no ``chartbook.toml`` there to read.
    :raises ValueError: If it is not valid TOML.
    """
    from chartbook import hashing

    return [(shown, declared) for shown, declared, files in what_a_build_writes(directory) if not files or hashing.lfs_pointer(files) is not None]


def draw_text_charts(directory: Union[str, Path]) -> Optional[str]:
    """Draw the charts of a pipeline that are written as text (:mod:`chartbook.textcharts`); why one could not be drawn, or None.

    A manifest that cannot be read or does not load is no matter of a chart: None, and what reads it next says so.
    """
    from chartbook import textcharts
    from chartbook.manifest import load_manifest

    try:
        raw = _read_manifest(directory)
        if not textcharts.names_in(raw):
            return None
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # said by what reads it next
            manifest = load_manifest(directory)
    except (OSError, ValueError, KeyError):
        return None
    try:
        for one in textcharts.draw(directory, manifest=manifest):
            for said in one.to_know:
                warnings.warn(f"chart/{one.name}: {said}", stacklevel=2)
    except (ValueError, OSError, ModuleNotFoundError) as error:
        return str(error)
    return None


def _draw_what_it_can(directory: Path) -> None:
    """Draw the charts written as text of a git dependency with no ``build`` script, in ChartBook's own copy of it: each whose data are there.

    Its data may be what git does not hold, as licensed data are not. That
    is no failure of the run that depends on it, which may read no more than
    a claim of it: such a chart is "not built", as any other file that is not there.
    """
    from chartbook import textcharts
    from chartbook.manifest import load_manifest

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            if not textcharts.names_in(_read_manifest(directory)):
                return
            manifest = load_manifest(directory)
        except (OSError, ValueError, KeyError):
            return  # what reads it next says so
        missed = False
        for name in textcharts.names_in(manifest):
            try:
                textcharts.draw(directory, [name], manifest=manifest)
            except (ValueError, OSError, ModuleNotFoundError):
                missed = True
    if not missed:
        mark_built(directory)


def lfs_pointers(directory: Union[str, Path]) -> list[tuple[str, str]]:
    """Of what a build is to write, what is on disk as the pointer git leaves in place of a file kept in Git LFS and not fetched: no snapshot can be made of it. As :func:`unwritten` gives them."""
    from chartbook import hashing

    return [(shown, declared) for shown, declared, files in what_a_build_writes(directory) if hashing.lfs_pointer(files) is not None]


def _does_not_load(directory: Path) -> Optional[str]:
    """What is wrong with a pipeline's manifest that no build would put right; None where it loads.

    What the manifest warns of is said here, before its script runs: a
    ``chartbook`` in the script then does not say it again.

    With an included file that git ignores, the build may be what writes
    it, and what is wrong is said after it.
    """
    from chartbook.manifest import load_manifest, read_merged_manifest_with_files

    try:
        load_manifest(directory)
    except ValueError as error:
        try:
            included = read_merged_manifest_with_files(directory)[2]
        except (ValueError, OSError):
            included = []
        return None if any(snapshots.ignored_by_git(one) is True for one in included) else str(error)
    except Exception:  # noqa: BLE001 - said after the build, or by what reads it next
        return None
    return None


def _read_manifest(directory: Path) -> dict:
    """Read a pipeline's merged chartbook.toml (+ [project] includes); an error in it names the file.

    Several manifests are read in one run, so "invalid statement at line 3"
    has to say whose line 3.
    """
    from chartbook.manifest import read_merged_manifest

    try:
        merged, _ = read_merged_manifest(directory)
        return merged
    except (FileNotFoundError, RequiresChartbookError):
        raise
    except ValueError as error:
        manifest_path = str(directory / MANIFEST_NAME)
        if manifest_path in str(error):
            raise
        raise ValueError(f"{manifest_path}: {error}") from None


def _as_its_owner_reads_it(directory: Path) -> dict:
    """The manifest of a git dependency, read as the ChartBook of its day read it: what a later one refuses in it is its owner's to change, and no reason to leave its outputs unchecked."""
    from chartbook.config import reading_a_stored_version
    from chartbook.manifest import load_manifest

    with reading_a_stored_version(), warnings.catch_warnings():
        warnings.simplefilter("ignore")  # said of its build
        return load_manifest(directory)


def _former_id(directory: Path, pipeline: str) -> Optional[str]:
    """The ID a pipeline had at its last build in this folder, where it is another and no ``id`` in the manifest says which is meant.

    The lockfile's is asked only where neither has a scope, as after the
    folder was renamed: else it is that of whoever wrote it, before a
    remote was added or in the repository this one is a fork of.
    """
    try:
        project = _read_manifest(directory).get("project")
        locked = lock.read_lock(directory)
    except (OSError, ValueError, lock.LockError):
        return None
    if isinstance(project, dict) and project.get("id"):
        return None
    had = (built.read(directory) or {}).get("pipeline")
    if had is None and locked is not None and "/" not in f"{locked.root or ''}{pipeline}":
        had = locked.root
    return had if isinstance(had, str) and had and had != pipeline else None


def date_cols_missing(directory: Union[str, Path]) -> list[str]:
    """What a build left of each dataframe whose ``date_col`` names no column of it, said in a line each.

    The reference says the build warns of it; only a snapshot did, after
    the run, and a rows hash then took the frame for one with no dates.
    A frame that cannot be read, or is not there, is left to what reads it.
    """
    from chartbook import formats

    directory = Path(directory)
    try:
        dataframes = (_read_manifest(directory).get("dataframes") or {})
    except (OSError, ValueError):
        return []
    if not isinstance(dataframes, dict):
        return []  # a manifest that cannot be read so: said by run --check
    said = []
    for name, entry in dataframes.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("date_col"), str) or not entry.get("path"):
            continue
        date_col = entry["date_col"]
        try:
            columns = formats.scan(directory / entry["path"], entry.get("format"), entry.get("read_options")).collect_schema().names()
        except Exception:  # noqa: BLE001 - unbuilt or unreadable: said by whatever reads it
            continue
        if date_col in columns:
            continue
        alike = [column for column in columns if column.lower() == date_col.lower()]
        hint = f" It has {alike[0]!r}: the name is matched with its capitals." if alike else (
            f" Its columns are: {', '.join(columns[:12])}{', ...' if len(columns) > 12 else ''}."
        )
        said.append(
            f"[dataframes.{name}] date_col is {date_col!r}, which the dataframe does not have, so its rows are "
            f"compared as rows with no date.{hint}"
        )
    return said


def _lock_for(directory: Path, dependencies: dict) -> Optional[lock.Lock]:
    """A pipeline's lockfile as its pin will take it (:func:`chartbook.lock.read_for`); None where there is none, or it cannot be read."""
    try:
        return lock.read_for(directory, dependencies)
    except lock.LockError:
        return None


def _locked_commit(directory: Path, key: str, dependencies: dict) -> Optional[str]:
    """The commit a pipeline's lockfile pins one of its git dependencies at."""
    locked = _lock_for(directory, dependencies)
    for listed in locked.dependencies if locked is not None else []:
        if listed.get("id") == key:
            return listed.get("location", {}).get("commit")
    return None


def _working_copy(
    directory: Path, key: str, entry: dict, git_cache: GitCache, dependencies: dict
) -> tuple[Optional[Path], str]:
    """A git dependency's writable copy, at the commit it is pinned at.

    The commit is the lockfile's if it names one, since a pin does not
    move; otherwise it is what the ``rev`` means now. A pinned commit that
    no branch or tag leads to is fetched by its hash.

    :returns: The working copy, or None and why there is none.
    """
    url = local_url(entry["git"], directory)
    commit = _locked_commit(directory, key, dependencies)
    try:
        if commit is None:
            commit = git_cache.get(url, entry.get("rev")).commit
        elif git_cache.files(url, commit) is None:
            # The pin names a commit. Branches and tags may no longer lead to it.
            git_cache.fetch_commit(url, commit)
        return git_cache.work_copy(url, commit), ""
    except (GitError, ValueError, OSError) as error:
        return None, f"could not fetch {strip_url_credentials(entry['git'])}: {lock._said_of(strip_url_credentials(url), error)}"


def plan(
    project_dir: Union[str, Path] = ".",
    git_cache: Optional[GitCache] = None,
    git: bool = True,
    force: bool = False,
    store: Optional[Store] = None,
    upstream: bool = False,
) -> list[Step]:
    """Say which pipelines a run is about, in order.

    That is the pipeline in *project_dir*, or every pipeline of the catalog
    there, each after any other of them that it depends on. With *git*, it
    is also their ``git`` dependencies, each before what depends on it: a
    git dependency is fetched if it has to be and given a working copy,
    which is the only thing here that changes anything.

    A ``path`` dependency is not in the order. It is a folder somebody
    works in, and it is theirs to build. With *upstream*, one that has no
    snapshot a pin would take, and is not pinned yet, is: built and
    snapshotted before what depends on it (``"upstream"``), and so are its
    own, as far up as they go.

    A git dependency that is built already is in the order, marked as
    built, and what *it* depends on is left out: that was needed to build
    it, and it is built. With *force* it is gone into all the same.

    :param project_dir: A pipeline's directory, or a catalog's.
    :param git_cache: Where ``git`` dependencies are fetched to; this
        user's by default.
    :param git: Whether ``git`` dependencies are in the order.
    :param force: Whether to go into a git dependency that is built already.
    :param store: The store, which says which dependencies named by their
        ID have no snapshot and so are built from the default host; this
        user's by default.
    :param upstream: Whether a ``path`` dependency with no snapshot to pin
        is in the order, to be built and snapshotted first.
    :returns: The pipelines, each after what it depends on.
    :raises RunError: If *project_dir* holds no manifest, or two of a
        catalog's pipelines depend on each other.
    :raises ValueError: If a manifest cannot be read, or its
        ``[dependencies]`` or ``[scripts]`` is malformed.
    """
    start = Path(project_dir).resolve()
    try:
        raw = _read_manifest(start)
    except FileNotFoundError:
        from chartbook.errors import no_manifest_said

        raise RunError(no_manifest_said(start, starter=True)) from None
    if resolve_project_type(raw, source=str(start / MANIFEST_NAME)) == "catalog":
        raise RunError("A catalog lists stored snapshots. Run `chartbook run` in a pipeline, or orchestrate pipelines with doit.")
    roots = [start]
    asked = set(roots)

    order: list[Step] = []
    #: The run's own pipelines a pin of another of them needs snapshotted first (--upstream)
    snapshot_first: set[Path] = set()
    done: set[Path] = set()
    visiting: list[Path] = []
    caches = [git_cache]  # made only if some pipeline has a git dependency
    found_in_store: dict = {}  # read only if some pipeline names a dependency by its ID, keyed by directory
    host: list = [None]  # the default host, read likewise
    by_id: list = [None]

    def asked_by_id() -> dict:
        """The pipelines of this run, by their own ID."""
        if by_id[0] is None:
            by_id[0] = {}
            for there in asked:
                try:
                    raw = _read_manifest(there)
                except (OSError, ValueError):
                    continue
                by_id[0][derive_pipeline_id(raw.get("project") or {}, there)] = there
        return by_id[0]

    def visit(directory: Path, source: str, name: str, asked_by: Optional[Path] = None) -> None:
        directory = directory.resolve()
        if directory in done:
            return
        if directory in visiting:
            loop = [*visiting[visiting.index(directory) :], directory]
            raise RunError(
                "These pipelines depend on each other, so there is no order to "
                "run them in: " + " -> ".join(str(d) for d in loop)
            )
        manifest_path = directory / MANIFEST_NAME
        try:
            raw = _read_manifest(directory)
            is_pipeline = resolve_project_type(raw, str(manifest_path)) == "pipeline"
        except RequiresChartbookError as error:
            if source == "git":
                # Its path is ChartBook's own copy, which says nothing to the user
                raise RequiresChartbookError.of(f"the git dependency {name!r}", error.needs) from None
            raise
        except FileNotFoundError:
            done.add(directory)
            # A git dependency's folder is ChartBook's own copy, which says nothing to the user
            missing = lock.no_pipeline_at_its_top(directory) if source == "git" else f"no pipeline at {directory}"
            order.append(Step(name, None, source, missing=missing))
            return
        if not is_pipeline:
            done.add(directory)
            order.append(Step(name, None, source, missing=f"{directory} is a catalog"))
            return

        try:
            dependencies = validate_dependencies(raw.get("dependencies") or {}, directory)
            scripts = read_scripts(raw)
        except ValueError as error:
            raise ValueError(f"{manifest_path}: {error}") from None
        from chartbook import textcharts

        if BUILD_SCRIPT not in scripts and source != "git" and textcharts.names_in(raw):
            # (A git dependency's are drawn where they can be: :func:`_draw_what_it_can`.) Charts written as text, of data that another project builds: there is no script to run, and they are drawn
            scripts = {**scripts, BUILD_SCRIPT: ""}
        if git and any(entry.get("_store") for entry in dependencies.values()):
            # One named by its ID that pin will get from its repository on the
            # default host (lock.clone_instead, the one decision both make) is
            # built as a git one is. One that is a pipeline of this run is
            # built here, before it, and never cloned.
            if host[0] is None:
                from chartbook.config import get_default_host

                host[0] = get_default_host()

            def in_store() -> list:
                if directory not in found_in_store:
                    from chartbook.multi_store import with_dependencies

                    found_in_store[directory] = snapshots.readable_snapshots(with_dependencies(directory, store))[0]
                return found_in_store[directory]

            locked = _lock_for(directory, dependencies)
            listed = {entry.get("id"): entry for entry in (locked.dependencies if locked else [])}
            own = derive_pipeline_id(raw.get("project") if isinstance(raw.get("project"), dict) else {}, directory)
            from chartbook.multi_store import with_dependencies

            where_pins_are = with_dependencies(directory, store)

            def as_pin_will(key: str, entry: dict) -> dict:
                pinned = bool(locked) and lock.holds_a_pin(listed.get(key), locked.assets_of(key))
                if entry.get("_store") and entry.get("rev") and entry["_store"] not in asked_by_id():
                    # What `rev` means is asked of its repository, as pin asks it
                    if caches[0] is None:
                        caches[0] = default_git_cache()
                    kind, value = lock.choose_for_rev(
                        entry, own, listed.get(key), False, in_store, host[0], caches[0], directory, pinned=pinned, store=where_pins_are
                    )
                    return value if kind == "entry" else entry
                return lock.clone_instead(entry, own, listed.get(key), False, in_store, host[0], asked_by_id(), pinned=pinned, store=where_pins_are)

            dependencies = {key: as_pin_will(key, entry) for key, entry in dependencies.items()}

        built = source == "git" and is_built(directory)
        if not built or force:
            visiting.append(directory)
            for key in sorted(dependencies):
                entry = dependencies[key]
                if entry.get("mode") == "results":
                    # Claim-only dependencies read committed claims via git/store only:
                    # never clone a working copy, never build upstream, never prompt for trust.
                    continue
                if "git" in entry:
                    if not git or not force and not lock.needs_its_repository(key, entry, _lock_for(directory, dependencies)):
                        continue  # or it is pinned from a snapshot, and stays so: a build of it here would be read by nothing
                    if caches[0] is None:
                        caches[0] = default_git_cache()
                    copy, why = _working_copy(directory, key, entry, caches[0], dependencies)
                    if entry.get("_from_id"):
                        got_from = f"{strip_url_credentials(entry['git'])} ({entry.get('_from', '[resolve] default_host')})"
                        if copy is None:
                            why = f"it is got from its repository, {got_from}, and {why}"
                        else:
                            # Got from its repository by its ID: it must call itself that, or it is not built
                            named = lock._project_id_in(copy)
                            if named and named != entry["_from_id"]:
                                copy, why = None, f"its repository, {got_from}, names itself {named}, not {entry['_from_id']}"
                    if copy is None:
                        order.append(Step(key, None, "git", missing=why))
                    else:
                        visit(copy, "git", key, asked_by if source == "git" else directory)
                elif entry.get("_store"):
                    # Named by its ID alone: its snapshots are read from the
                    # store, and nothing of it is built here, unless it is a
                    # pipeline of this run, which is built before it
                    there = asked_by_id().get(entry["_store"])
                    if there is not None and there != directory:
                        visit(there, "asked", key)
                else:
                    # A folder somebody works in is not built from here. It
                    # is in the order only if it was asked for itself, as
                    # another pipeline of the same catalog.
                    there = Path(entry["_resolved_path"]).resolve()
                    # With --upstream, from what this run is about only (not a git
                    # dependency's own manifest): built and snapshotted first
                    wanted = (
                        upstream and source in ("asked", "upstream") and BUILD_SCRIPT in scripts
                        and _nothing_to_pin(directory, key, entry, there, store, dependencies)
                    )
                    if there in asked:
                        if wanted:
                            snapshot_first.add(there)
                        visit(there, "asked", key)
                    elif wanted:
                        visit(there, "upstream", key)
            visiting.pop()

        done.add(directory)
        project = raw.get("project") if isinstance(raw.get("project"), dict) else {}
        if source == "git" and not project.get("id"):
            # A working copy's directory is named after a commit, and has no
            # remote to take a scope from. The name it is declared under is
            # the one that means something.
            step_id = name
        else:
            step_id = derive_pipeline_id(project, directory)
        order.append(
            Step(
                id=step_id,
                directory=directory,
                source=source,
                scripts=scripts,
                # Or none now, where its lockfile still pins one: the pin lets those go, as it does where
                # another dependency is still declared, and a snapshot is not then refused for them
                has_dependencies=bool(dependencies) or _lockfile_pins_any(directory),
                built=built,
                asked_by=asked_by,
            )
        )

    for root in roots:
        visit(root, "asked", str(root))
    import dataclasses

    return [
        dataclasses.replace(
            step,
            snapshot_first=step.source == "upstream"
            or (step.directory is not None and step.directory in snapshot_first and BUILD_SCRIPT in step.scripts),
        )
        for step in order
    ]


def _lockfile_pins_any(directory: Path) -> bool:
    """Whether a pipeline's lockfile pins any dependency; False where it has none, or one that cannot be read."""
    path = Path(directory) / lock.LOCK_FILE
    if not path.is_file():
        return False
    try:
        return bool(lock.read_lock(path).dependencies)
    except Exception:  # noqa: BLE001 - a lockfile that cannot be read is said where it is read for the pins
        return False


def _cycle(step: Step, store: Optional[Store], git_cache: Optional[GitCache], lockfiles=None, shared=None, members=None):
    """The first cycle among the pipelines a step depends on, if there is one (:func:`chartbook.lineage.cycle`).

    :param lockfiles: Lockfiles as a pin would write them, by folder, read
        in place of the files there.
    :param shared: Shared between walks with nothing written in between,
        so that the store is read once.
    :param members: The run's own pipelines, their folders by ID.
    :raises RunError: If the step's folder no longer holds a pipeline.
    """
    from chartbook import lineage

    try:
        return lineage.cycle(
            step.directory, store, pipeline=step.id, git_cache=git_cache, lockfiles=lockfiles, shared=shared,
            members=members,
        )
    except snapshots.SnapshotError as error:  # the folder changed under the run
        raise RunError(f"{step.id}: {error}") from None


def _snapshot_first(loop, steps: list, script: str, store: Optional[Store]) -> str:
    """Under --snapshot, what to do when a pin the run would make is of a snapshot a pipeline of the run will replace.

    The walk before the run takes the snapshot the store has now: the run
    cannot know which one a pin will take once it has made more. If that
    one leads back and the pipeline has since dropped the dependency, its
    new snapshot first breaks the cycle. Said only where it would: the
    pipeline has no snapshot at its commit yet (one that has may be given
    back unchanged), and the pin takes its newest (not narrowed to a
    commit, a revision or a repository).
    """
    from chartbook import missing

    snapshotted = {
        step.id: step for step in steps
        if step.source in ("asked", "upstream") and step.directory is not None and script in step.scripts
    }
    for edge in [*loop.way_in, *loop.edges]:
        member = snapshotted.get(edge.dependency)
        declarer = snapshotted.get(edge.pipeline)
        if member is None or declarer is None or "it would now be pinned to its snapshot at" not in edge.where:
            continue
        try:
            entry = (_read_manifest(declarer.directory).get("dependencies") or {}).get(edge.key)
            code = snapshots.code_of(member.directory)
            there_already = snapshots.find(store if store is not None else default_store(), code.commit, code.subdirectory)
        except Exception:  # noqa: BLE001 - nothing to say then
            continue
        if not isinstance(entry, dict) or any(entry.get(narrowed) for narrowed in ("commit", "rev", "repository")):
            continue
        if there_already:
            continue
        return (
            f"\nThe pin of {member.id} is of the snapshot the store has of it now, which this run would replace "
            f"with --snapshot. If {member.id} no longer depends on what leads back here, make its new snapshot "
            f"first (`chartbook run --snapshot --project-dir {missing._quoted(member.directory)}`), and run this again."
        )
    return ""


def _cycle_said(loop) -> str:
    """What a run says of a cycle: who is in it, and each edge with where it was read."""
    from chartbook import lineage

    return f"{lineage.cycle_lead(loop)}, so there is no order to build in.\n{lineage.explain_cycle(loop)}"


@contextlib.contextmanager
def _alone_while_built(step: Step, echo: Callable[[str], None], snapshotted: bool):
    """A build that ends in a snapshot, one at a time for its folder, across processes: runs that build it take turns.

    An upstream of two runs, a catalog member, or the owner's own ``chartbook
    run --snapshot``. The lock is a file under the cache, as a pin's is,
    keyed by the folder; a run that has to wait for it says so. Not where
    this build is what runs the command (:func:`running`): the run refuses
    that, and a lock would wait for itself.
    """
    if not snapshotted or step.directory is None or running(step.directory, BUILD_SCRIPT):
        yield
        return
    key = Path(step.directory) / ".chartbook-snapshot-build"
    if lock.held_elsewhere(key):
        echo(f"{step.id}: another run is building it to make a snapshot; waiting for it")
    with lock._one_at_a_time(key):
        yield


def _nothing_to_pin(directory: Path, key: str, entry: dict, there: Path, store: Optional[Store], dependencies: dict) -> bool:
    """Whether a ``path`` dependency has no pin and no snapshot a pin would take: what ``--upstream`` builds and snapshots.

    A folder that holds no pipeline is not, and the pin says so. One that
    is not in git is, and is refused before anything runs, since it can
    have no snapshot.
    """
    if not (there / MANIFEST_NAME).is_file():
        return False
    try:
        if resolve_project_type(_read_manifest(there), str(there / MANIFEST_NAME)) != "pipeline":
            return False  # a catalog: the pin says so
    except (OSError, ValueError):
        return False  # a manifest that cannot be read: the pin says so
    locked = _lock_for(directory, dependencies)
    listed = next((e for e in (locked.dependencies if locked else []) if e.get("id") == key), None)
    if locked is not None and lock._has_a_pin(listed, locked.assets_of(key), entry):
        return False
    try:
        snapshots.code_of(there)
    except snapshots.SnapshotError:
        return True  # not in git: refused, saying so, before anything runs
    try:
        newest, _ = snapshots.newest_for(there, store if store is not None else default_store())
    except StoreNotAvailableError:
        raise
    except (snapshots.SnapshotError, StoreError, OSError, ValueError):
        return False  # a record that cannot be read now: the pin says so, and nothing is built for it
    return newest is None


def _require_trust_to_run(steps: list, script: str, here: Path) -> None:
    """Refuse unless every pipeline whose script would run is one the user trusts to run.

    A script is code, and a folder is trusted to run it only when the
    user has said so (``chartbook trust``; ``docs_src/design/trust.md``).
    That is the pipeline asked for, or each pipeline of the catalog asked
    for that has the script, and with ``--upstream`` each upstream folder
    it builds. A ``git`` dependency is built in ChartBook's own copy of
    its commit: naming it in ``[dependencies]`` is the trust for that, and
    it is not asked about here.

    :raises NotTrustedError: Naming each folder that is not trusted to run, with
        its ID and the command that trusts it.
    """
    from chartbook.config import trust_of

    refused = []
    for step in steps:
        if step.source not in ("asked", "upstream") or step.directory is None or not step.scripts.get(script, "").strip():
            continue
        level = trust_of(step.directory)
        if level != "run":
            refused.append((step, level))
    if not refused:
        return

    def standing(level: Optional[str]) -> str:
        return "trusted to render, not to run" if level == "render" else "not trusted"

    if len(refused) == 1 and refused[0][0].directory == here:
        step, level = refused[0]
        where = _as_an_argument(step.directory)
        raise NotTrustedError(_say.then(
            f"{step.id} is {standing(level)}, so its {script!r} script was not run.\nA script is code. If it is yours to run:",
            f"chartbook trust{where}",
        ))
    listed = "\n".join(f"  chartbook trust{where}" for where in (_as_an_argument(step.directory) for step, _ in refused))
    raise NotTrustedError(
        f"Nothing was run: {_say.count(len(refused), 'pipeline is', 'pipelines are')} not trusted to run ({', '.join(step.id for step, _ in refused)}).\n"
        f"A script is code. Of those that are yours to run:\n{listed}"
    )


def execute(
    script: str, directory: Path, name: Optional[str] = None, foreign: bool = False, undeclared: Optional[list] = None,
    asked_by: Optional[Path] = None,
) -> int:
    """Run one script in a directory, and return its exit code.

    The script is handed to a shell whole, so a value of several lines is
    one script: what one line sets up, the next can use. It stops at the
    first command that fails. Its output goes where this process's does.

    The shell is ``bash`` where there is one, because that is what an
    ``module load`` or a ``conda activate`` expects, and ``sh`` otherwise.
    On Windows it is ``cmd``: one line is run as it is, and several go in
    a batch file that stops at the first line that fails, with its exit
    code (:func:`_batch_script`).

    :param name: The script's name in ``[scripts]``. With it, the script
        is told which pipeline and which script it is (:func:`running`).
    :param foreign: Whether the directory is a git dependency's working
        copy, the cache's: then git in the script is not told of any other
        repository the environment names (a git hook's ``GIT_DIR``).
    :param undeclared: A list that each read the script was refused, of a
        pipeline its manifest does not declare, is added to: the pipeline
        asked for, the reference as written and the folder of the pipeline
        that asked (:func:`chartbook.resolve._note_an_undeclared_read`).
    :param asked_by: With *foreign*, the folder of the pipeline that depends
        on it, whose ``.env`` has the keys (:func:`chartbook.env.get`).
    :returns: The script's exit code. One that a signal stopped gives 128
        plus the signal's number, as a shell reports it.
    """
    # What has been said so far goes out before the script says anything,
    # or a log would have the two out of order
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (AttributeError, OSError, ValueError):
            pass
    environment = dict(os.environ)
    # A folder named relatively in the variables that say where ChartBook keeps things is the folder this
    # process reads, from where it was started: a script runs in the pipeline's folder, where the same words
    # would name another (a store under the pipeline, written to by every read in the build)
    from chartbook import config as _config

    for variable in (_config.STORE_ENV_VAR, _config.GIT_CACHE_ENV_VAR, _config.CACHE_ENV_VAR, _config.SYSTEM_SETTINGS_ENV_VAR):
        value = environment.get(variable, "").strip()
        if value and _config.store_kind(value) == "folder" and not value.lower().startswith("file:"):
            expanded = os.path.expanduser(value)
            if not os.path.isabs(expanded):
                environment[variable] = os.path.abspath(expanded)
    if foreign:
        # A git dependency's working copy, which is the cache's: git in its
        # build must find that copy, never the repository a git hook says
        from chartbook.gitcache import GIT_LOCATION_VARIABLES

        # BASE_DIR in it is the folder of the project that asked, where this build would keep its data
        environment = {k: v for k, v in environment.items() if k not in GIT_LOCATION_VARIABLES and k != "BASE_DIR"}
        # Nor the repository the git cache may be inside (a home kept in git):
        # the copy has no .git of its own, and git looks no further up
        environment["GIT_CEILING_DIRECTORIES"] = str(Path(directory).resolve().parent)
    environment = _keys_from(environment, directory, asked_by if foreign else None)
    # The project's Python before ChartBook's own, and which ChartBook this is, for a `chartbook` in the script
    environment = _surroundings.for_a_script(environment, directory)
    if name == BUILD_SCRIPT:
        # A build is a batch run: a read of another pipeline that nothing
        # would record is refused there, not warned about
        # (chartbook.resolve.batch). Another script, `lab` or `test`, is as
        # interactive as the shell it was run from.
        environment[BATCH_ENV_VAR] = "1"
        environment[_say.WARNED_ENV_VAR] = " ".join(sorted(_say.warned()))
    else:
        environment.pop(_say.WARNED_ENV_VAR, None)  # a person may type commands in a notebook that it opens
    if name is not None:
        where = str(Path(directory).resolve())
        environment[RUN_DIR_ENV_VAR] = where
        environment[RUN_SCRIPT_ENV_VAR] = name
        environment[RUN_STACK_ENV_VAR] = jsonfile.dumps([*_stack(), [where, name]])
    # A run that started this one, where this is a script a build runs (`build = "chartbook run analyze"`):
    # its file is left named for a script that is not asked about, and is told what this one's reads were
    outer = environment.get(UNDECLARED_ENV_VAR, "").strip()
    notes = None
    if undeclared is not None:
        try:
            # A file of its own for this script's refused reads, which the reads are told of by its name
            handle, notes = tempfile.mkstemp(prefix="chartbook-undeclared-", suffix=".jsonl")
            os.close(handle)
            environment[UNDECLARED_ENV_VAR] = notes
        except OSError:
            notes = None  # nowhere to note them: the build runs all the same, and nothing is offered
    try:
        code = _execute(script, directory, environment)
        if notes is not None:
            found = _undeclared_reads(notes)
            undeclared.extend(found)
            if outer and found:
                try:
                    descriptor = os.open(outer, os.O_WRONLY | os.O_APPEND)
                    try:
                        os.write(descriptor, "".join(jsonfile.dumps(note) + "\n" for note in found).encode("utf-8"))
                    finally:
                        os.close(descriptor)
                except OSError:
                    pass
    finally:
        if notes is not None:
            try:
                os.remove(notes)
            except OSError:
                pass
    return 128 - code if code < 0 else code


def _keys_from(environment: dict, directory: Path, asked_by: Optional[Path]) -> dict:
    """*environment* with the variable that names the project whose ``.env`` a git dependency's build may read (:data:`chartbook.config.ASKED_BY_ENV_VAR`), and in any other build without it.

    A build of a git dependency may itself be a ``chartbook run``: what that
    runs in the same copy is told the same, and a git dependency it builds is
    asked for by the same project, not by the copy. Naming a dependency in a
    pipeline that is trusted to run is the trust for its code
    (:func:`_require_trust_to_run`): none is named here for one that is not.
    """
    from chartbook.config import ASKED_BY_ENV_VAR, trust_of

    environment = dict(environment)
    told = environment.pop(ASKED_BY_ENV_VAR, "").strip()
    if not told and asked_by is None:
        return environment
    try:
        copy, project = (Path(one) for one in jsonfile.loads(told or "[]"))
    except (TypeError, ValueError):
        copy = project = None
    here = Path(directory).resolve()
    if copy is not None and (asked_by or here).resolve() == copy:
        asked_by = project
    if asked_by is not None and trust_of(asked_by) == "run":
        environment[ASKED_BY_ENV_VAR] = jsonfile.dumps([str(here), str(asked_by)])
    return environment


def _undeclared_reads(notes: str) -> list[dict]:
    """The reads a script was refused, as it noted them: each a pipeline, a reference and a folder; a line that is not one is passed over."""
    found = []
    try:
        # Whatever a build wrote there: bytes that are no text are no note, and never the failure of a build that went well
        with open(notes, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except (OSError, ValueError):
        return found
    for line in lines:
        try:
            note = jsonfile.loads(line)
        except ValueError:
            continue
        if isinstance(note, dict) and all(isinstance(note.get(key), str) and note[key] for key in ("pipeline", "reference", "from")):
            found.append(note)
    return found


def _execute(script: str, directory: Path, environment: dict) -> int:
    if os.name == "nt":
        named = directory
        try:
            directory = _as_cmd_takes_it(directory)
        except RunError as error:
            raise RunError(f"{error} The script was not run.") from None
        above = os.fspath(named).replace("/", "\\").rstrip("\\").rsplit("\\", 1)[0]
        if directory is not named and environment.get("GIT_CEILING_DIRECTORIES", "").replace("/", "\\").rstrip("\\") == above:
            # Git in the script stands on the letter: the folder it is to look no further up than, by that name
            # too. Only where that folder is this one's own, as it is set for a git dependency's copy: one the
            # person set for themselves is theirs, and is left as it is
            parent_dir = directory.rstrip("\\").rsplit("\\", 1)[0]
            if len(parent_dir) == 2 and parent_dir[1] == ":":
                parent_dir += "\\"
            environment = {
                **environment,
                "GIT_CEILING_DIRECTORIES": environment["GIT_CEILING_DIRECTORIES"] + os.pathsep + parent_dir,
            }
        if "\n" not in script.strip():
            return _to_its_end(script.strip(), shell=True, cwd=directory, env=environment)
        # cmd takes one line; several go in a file, which cmd reads in the
        # console's code page (the OEM one), with \r\n line endings
        handle, name = tempfile.mkstemp(suffix=".cmd", text=True)
        try:
            with os.fdopen(handle, "w", encoding=_batch_encoding(), newline="\r\n") as f:
                try:
                    f.write(_batch_script(script))
                except UnicodeEncodeError as error:
                    raise RunError(
                        f"{script.strip().splitlines()[0]!r}…: the script holds {error.object[error.start:error.end]!r}, "
                        f"which cmd cannot read in this console's code page. Put the lines with it in a script "
                        f"file of their own (a .py, say), and run that file from [scripts]."
                    ) from None
            return _to_its_end(["cmd", "/d", "/c", name], cwd=directory, env=environment)
        finally:
            os.unlink(name)
    bash = shutil.which("bash")
    # A pipe fails where any command in it does (`make | tee build.log`): its last one alone would hide a build that
    # failed, and the outputs of the build before it would be taken for this one's. An sh with no pipefail runs as before
    if bash:
        command = [bash, "-e", "-o", "pipefail", "-c", script]
    else:
        command = ["/bin/sh", "-e", "-c", "(set -o pipefail) 2>/dev/null && set -o pipefail; " + script]
    return _to_its_end(command, cwd=directory, env=environment)


#: How long a script that Ctrl-C was pressed in has, before the person is told that it is still being waited for
_SECONDS_TO_STOP = 1.0


def _to_its_end(command: Union[str, list], **how) -> int:
    """Start a script's shell and wait until it has ended; its exit code.

    Ctrl-C reaches the script too, which may have things to put away.
    ``subprocess.run`` gives it a quarter of a second, stops the shell
    alone, and comes back: the prompt was there again while the script's
    Python went on writing, beside whatever was run next. So it is waited
    for, and a second Ctrl-C stops it at once, with all that it started.

    :raises KeyboardInterrupt: Once a script that Ctrl-C was pressed in has ended.
    """
    with subprocess.Popen(command, **how) as script:
        try:
            return script.wait()
        except KeyboardInterrupt:
            try:
                try:
                    script.wait(_SECONDS_TO_STOP)
                except subprocess.TimeoutExpired:
                    print("Waiting for the script to stop. Ctrl-C again stops it now.", file=sys.stderr, flush=True)
                    script.wait()
            except KeyboardInterrupt:
                _stop_now(script)
            raise


def _stop_now(script: subprocess.Popen) -> None:
    """Stop a script's shell and every program started from it, which stopping the shell alone leaves running.

    Ctrl-C is not listened to meanwhile: a held key sends one every few
    milliseconds, and the next one ended this before anything was stopped.
    """
    try:
        listened = signal.signal(signal.SIGINT, signal.SIG_IGN)
    except ValueError:  # not the main thread, which no Ctrl-C reaches
        return _stop_all(script)
    try:
        _stop_all(script)
    finally:
        signal.signal(signal.SIGINT, signal.default_int_handler if listened is None else listened)


def _stop_all(script: subprocess.Popen) -> None:
    """Stop them, whoever listens to what."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(script.pid)], capture_output=True)
        script.kill()
        return
    try:
        listed = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    except OSError:
        listed = ""  # no ps, as in a small container: the shell alone
    started: dict = {}
    for line in listed.splitlines():
        pid, parent = (int(word) for word in line.split())
        started.setdefault(parent, []).append(pid)
    found = [script.pid]
    for pid in found:  # which grows as it is read: a child's own children too
        found += started.get(pid, [])  # noqa: B909 - it grows as it is read, and is meant to
    script.kill()  # first, so that it starts nothing more
    for pid in found[1:]:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass  # it has ended


def _as_cmd_takes_it(directory: Union[str, Path]) -> Union[str, Path]:
    """A folder as ``cmd.exe`` can stand in it: one that is a share (``\\\\server\\…``), by a drive letter the share is connected under.

    ``cmd.exe`` runs a script on Windows, and takes no share as its
    current folder. Started in one, it says "UNC paths are not
    supported", goes to ``C:\\Windows``, runs the script there, and ends
    with whatever the script ends with: a build that is one line of shell
    ran in the Windows folder, and the run said it had built. A folder on
    a drive letter that is a share is such a folder too, since a folder
    is followed to where it really is, and ``Z:\\work`` really is
    ``\\\\server\\home\\work``: a home folder on a network is met so, by
    someone who never typed a ``\\\\``.

    So the script is run from the letter, found among the drive letters
    that are connected to a share. Where the share has none, nothing is
    run, and the way on is said.

    :raises RunError: For a share that no drive letter is connected to.
        Its words end with the way on: whoever raises it on says what was
        not done.
    """
    text = os.fspath(directory)
    if text[:4] in ("\\\\?\\", "\\\\.\\") and text[4:8].upper() != "UNC\\":
        # The long spelling of a folder on a drive, which is that folder; and whatever else is spelled so
        # (a device, a volume) is no share, and is left as it was given
        return text[4:] if text[5:7] == ":\\" else directory
    if not text.replace("/", "\\").startswith("\\\\"):
        return directory  # as it was given: nothing of it is changed
    lettered = _by_its_drive_letter(text, _connected_drives())
    if lettered is None:
        from chartbook.missing import _quoted

        share = "\\".join(_share_parts(text)[:4])
        raise RunError(
            f"{text} is a network folder with no drive letter, and cmd.exe, which runs a script on Windows, takes "
            f"no such folder as its own: it would have run the script in C:\\Windows. Connect the share to a drive "
            f"letter (`net use Q: {_quoted(share, windows=True, backslashes=True)}`, with a letter that is free; in Git Bash, "
            f"with the share in single quotes), and run this again."
        )
    return lettered


def _share_parts(text: str) -> list[str]:
    """A share's path in parts, as ``\\\\server\\share\\folder`` has them: two empty ones, the server, the share, and the rest."""
    text = text.replace("/", "\\")
    if text.upper().startswith("\\\\?\\UNC\\"):
        text = "\\\\" + text[8:]  # the long spelling of the same share
    return text.rstrip("\\").split("\\")


def _by_its_drive_letter(text: str, connected: Iterable[tuple[str, str]]) -> Optional[str]:
    """A folder of a share by a drive letter connected to that share, or to a folder of it above this one; None where there is none.

    :param connected: Each letter with a share it is connected to, as
        Windows names it: ``[("Z:", "\\\\server\\home")]``. A letter
        may be there under more than one name of its share.
    """
    parts = _share_parts(text)
    found = None
    for letter, remote in connected:
        under = _share_parts(remote)
        if len(under) < 4:
            continue  # no share: a server alone, or nothing
        if len(under) > len(parts) or [part.lower() for part in parts[:len(under)]] != [part.lower() for part in under]:
            continue
        if found is None or len(under) > found[0]:  # the letter nearest the folder: the shortest path, and a share's own letter
            found = (len(under), "\\".join([letter.rstrip("\\"), *parts[len(under):]]))
    if found is None:
        return None
    return found[1] if "\\" in found[1] else found[1] + "\\"  # `Z:` alone is wherever one last stood on it


def _connected_drives() -> list[tuple[str, str]]:
    """The drive letters that are connected to a share, each with its share; none on another system.

    A letter is given under each name its share has here: the one Windows
    says it was connected as, and the one its own folder is followed to,
    which is how a pipeline's folder on it was named. They differ where a
    share is reached through a name that stands for several servers.
    """
    import string

    found: list[tuple[str, str]] = []
    try:
        import ctypes

        ask = ctypes.WinDLL("mpr").WNetGetConnectionW
    except (AttributeError, ImportError, OSError):
        return found
    for letter in string.ascii_uppercase:
        try:
            size = ctypes.c_ulong(1024)
            share = ctypes.create_unicode_buffer(size.value)
            if ask(f"{letter}:", share, ctypes.byref(size)) != 0 or not share.value:
                continue
            found.append((f"{letter}:", share.value))
            followed = os.path.realpath(f"{letter}:\\")
            if followed.startswith("\\\\") and followed.rstrip("\\").lower() != share.value.rstrip("\\").lower():
                found.append((f"{letter}:", followed))
        except (OSError, ValueError):
            continue
    return found


def _no_script_in_a_share_without_a_letter(steps: Iterable, script: str, windows: Optional[bool] = None) -> None:
    """Stop a run on Windows, before anything is built, where a pipeline that was asked for is in a share that no drive letter is connected to.

    Its script could not be run (:func:`_as_cmd_takes_it`), and that is
    known now: not after an hour of building what it depends on. Only of
    a pipeline that was asked for and has the script: what it depends on
    may not be built at all (an upstream that has its snapshot, a git
    dependency that is built), and is refused when its script is reached,
    if it is.
    """
    if not (os.name == "nt" if windows is None else windows):
        return
    for step in steps:
        if step.source != "asked" or step.directory is None or script not in step.scripts:
            continue
        try:
            _as_cmd_takes_it(step.directory)
        except RunError as error:
            raise RunError(f"{step.id}: " + and_also(error, "Nothing was built")) from None


def _batch_encoding() -> str:
    """The code page cmd reads a batch file in: the console's (chcp can change it), else the OEM one.

    Both are Windows' alone; elsewhere it is UTF-8.
    """
    import codecs

    try:
        import ctypes

        page = ctypes.windll.kernel32.GetConsoleOutputCP()  # 0 with no console
        if page:
            codecs.lookup(f"cp{page}")
            return f"cp{page}"
    except (AttributeError, ImportError, OSError, LookupError):
        pass
    try:
        codecs.lookup("oem")
    except LookupError:
        return "utf-8"
    return "oem"

#: Stops a batch file where the line before it failed, with that line's exit code.
_STOP_ON_FAILURE = "if %errorlevel% neq 0 exit /b %errorlevel%"


def _batch_script(script: str) -> str:
    """A script of several lines as a batch file that stops at the first line that fails.

    ``cmd`` runs a batch file to its end whatever each line returns, and the
    file's exit code is its last line's, where ``bash -e`` stops at the first
    failure. So each command line is followed by a line that exits with the
    last exit code when it is not zero. A blank line, a ``rem`` or ``::``
    comment, and a line continued with a ``^`` at its end get no such line,
    since they run nothing of their own. ``@echo off`` comes first, so the
    lines are not echoed as they run, as a shell does not echo them.

    A block in parentheses (``if ... (`` over several lines) is read by cmd
    as one command, with ``%errorlevel%`` expanded once, before the block
    runs; so a failure inside it is caught at the line after the block, not
    inside it.

    :param script: The script, as the manifest gives it.
    :returns: The text of the batch file.
    """
    lines = ["@echo off"]
    for line in script.splitlines():
        lines.append(line)
        stripped = line.strip()
        is_comment = stripped.startswith("::") or stripped.lower() == "rem" or stripped.lower().startswith("rem ")
        if not stripped or is_comment or stripped.endswith("^"):
            continue
        lines.append(_STOP_ON_FAILURE)
    return "\n".join(lines) + "\n"


@looking.fetches()
def run(
    project_dir: Union[str, Path] = ".",
    script: str = BUILD_SCRIPT,
    store: Optional[Store] = None,
    git_cache: Optional[GitCache] = None,
    echo: Callable[[str], None] = print,
    on_pin: Optional[Callable] = None,
    force: bool = False,
    snapshot: bool = False,
    frozen: bool = False,
    on_verify: Optional[Callable] = None,
    on_snapshot: Optional[Callable] = None,
    remake: bool = False,
    remake_command: str = "chartbook run --remake",
    upstream: bool = False,
    complete: bool = False,
    no_output_lock: bool = False,
) -> RunReport:
    """Run a script in a pipeline, or in every pipeline of a catalog.

    For ``build``, two things are done first. A ``git`` dependency that has
    not been built at its commit is built, in its working copy. And each
    pipeline's dependencies are pinned before its own script runs: what has
    no pin yet is pinned, and no pin is moved.

    Nothing is ever run in a ``path`` dependency's directory. Any other
    script is run only where it was asked for.

    The pipeline that was asked for must have the script. A pipeline of a
    catalog that has no script by that name is passed over.

    :param project_dir: A pipeline's directory, or a catalog's.
    :param script: The script to run; ``build`` by default.
    :param store: The store to pin into; this user's by default.
    :param git_cache: Where ``git`` dependencies are fetched to; this
        user's by default.
    :param echo: Called with each line that says what is being done.
    :param on_pin: Called with a pipeline's step and its
        :class:`chartbook.lock.PinReport` after its dependencies are pinned.
    :param force: Build a ``git`` dependency again even if it is built
        already. This is how data it pulls from outside is refreshed.
    :param snapshot: After a pipeline's ``build`` succeeds, make a snapshot
        of it (:mod:`chartbook.snapshot`): build, and declare the build
        ready, in one command. Everything in its folder must be committed
        before the build starts and still be when it ends. The snapshot
        records that the build ran in the same command. It refuses to
        build where that is not so, and fails if no snapshot can be made
        (``--snapshot``). Without it no snapshot is made of a pipeline
        asked for, which is what ``chartbook run`` does when it is told
        nothing: the report's ``to_snapshot`` then names what was built.
    :param on_snapshot: Called with a pipeline's step and its
        :class:`chartbook.snapshot.SnapshotReport` after its snapshot is made.
    :param frozen: Write nothing before the build but, where the store can
        be written, its note that this project uses these pins
        (:func:`chartbook.lock.note_this_machine`): no pin, no fetch, no
        lockfile, no object. Instead check that the lockfile is complete and
        every pin is in the store (:func:`chartbook.lock.verify`), and
        refuse to build if not. A ``git`` dependency is not built either;
        its pins have to be there. For CI, and for a store one may only read.
    :param on_verify: Called with a pipeline's step and its
        :class:`chartbook.lock.FrozenReport`, under *frozen*.
    :param remake: Run ``build`` even though an asset the manifest marks
        ``keep = true`` is not on disk while the store has a version of it.
        Without it, that stops the command before anything is built, since
        the build would make the costly asset again
        (:func:`kept_missing`, ``docs_src/design/keep.md``).
    :param remake_command: The command line that says *remake*, for the
        message: ``chartbook run --remake`` from ``chartbook run``.
    :param upstream: Before the pipelines asked for, build and snapshot each
        ``path`` dependency on this machine that has no snapshot to pin and
        is not pinned yet, its own first, so that it can be pinned
        (``--upstream``). Each must be trusted to run and have everything
        committed, as a snapshot needs, and its build must leave it so; the
        first that fails stops the run, before anything that depends on it.
    :param complete: With *snapshot*: keep the snapshot of a pipeline that
        was asked for complete in the store, whatever the store would
        choose (:func:`chartbook.snapshot.make`). A pipeline built first
        for *upstream* is kept as the store chooses.
    :returns: What was run, and what failed if anything did.
    :raises RunError: If the pipelines cannot be put in an order, the one
        asked for has no such script, a pipeline it builds depends, through
        what it depends on, on itself, or would once the run pinned what it
        depends on (found before anything is pinned or run), or a kept
        asset is missing while the store has it and *remake* is not set. A
        pin that would still lead into a cycle when its turn comes (a
        dependency changed by a build earlier in the run) is not written,
        and the report says so.
    """
    here = Path(project_dir).resolve()
    building = script == BUILD_SCRIPT
    snapshot = bool(snapshot)
    if snapshot and os.path.lexists(here / "chartbook.links.toml"):
        # Before anything is built: a build made with a link is not one to snapshot, with the file there or gone
        raise RunError(
            "Cannot snapshot while chartbook.links.toml exists. Delete it, run `chartbook lock inputs --update`, "
            "then `chartbook run --snapshot` again, which builds without the link and then snapshots. Nothing was built."
        )
    if frozen and snapshot:
        raise RunError(
            "--frozen pins nothing and writes no object, and --snapshot writes a snapshot. One or the other."
        )
    if frozen and not building:
        raise RunError(
            f"--frozen is about what `{BUILD_SCRIPT}` pins before it runs, and "
            f"`chartbook run {script}` pins nothing, so `--frozen` has nothing to check."
        )
    if snapshot and building and not _declares_what_a_snapshot_holds(here):
        # Before anything is built: the snapshot after the build could only refuse
        raise RunError(
            "This pipeline declares nothing with a path, so `--snapshot` has nothing to take a snapshot of. Declare what "
            "its build writes in chartbook.toml, or run without --snapshot. Nothing was built."
        )
    if upstream and frozen:
        raise RunError("--frozen writes nothing, and --upstream builds and snapshots upstream pipelines. One or the other.")
    if upstream and not building:
        raise RunError(
            f"--upstream builds what `{BUILD_SCRIPT}` pins, and `chartbook run {script}` pins nothing."
        )
    # Under --frozen a git dependency is neither fetched nor built: what is
    # pinned of it has to be in the store already, and verify() checks that.
    # A mode = "results" one is the exception: its claims and tables are its
    # committed files, read from git at the commit pinned where the store
    # lacks them (lock.fill_results_from_git). No pin moves
    steps = plan(here, git_cache, git=building and not frozen, force=force, store=store, upstream=upstream)
    upstreams = [step for step in steps if step.source == "upstream"]
    for step in upstreams:
        if script not in step.scripts:
            raise RunError(
                f"{step.id}, in {step.directory}, has no snapshot to pin and no `{BUILD_SCRIPT}` script, so "
                f"--upstream cannot build it. Its owner makes a snapshot with `chartbook snapshot` there. "
                f"Nothing was built."
            )
    commits_before: dict[Path, str] = {}
    # A pipeline that is asked for by name must have the script. A catalog
    # is asked for all of its pipelines, and those without it are passed over.
    for step in steps:
        if step.directory == here and script not in step.scripts:
            declared = ", ".join(sorted(step.scripts))
            raise NoScriptError(
                f"{step.id} has no script named {script!r}." + (f" It has: {declared}." if declared else "")
                + f'\nTo add it, in {MANIFEST_NAME}:\n  [scripts]\n  {script} = "python {script}.py"'
            )
    if not any(script in step.scripts for step in steps if step.source == "asked"):
        raise NoScriptError(f"No pipeline here has a script named {script!r}.")
    _require_trust_to_run(steps, script, here)
    _no_script_in_a_share_without_a_letter(steps, script)
    if snapshot and not building:
        raise RunError(
            f"A snapshot is of what `{BUILD_SCRIPT}` makes, so `chartbook run "
            f"{script} --snapshot` has nothing to take one of."
        )
    if snapshot or any(step.snapshot_first for step in steps):
        # Found out now, and not after an hour of building. The lockfile
        # does not count: the pin before the build is about to write it,
        # and the snapshot records what it says in `inputs`. An upstream is
        # always snapshotted: that is what a pin of it takes
        for step in steps:
            snapshotted = (snapshot and step.source == "asked") or step.snapshot_first
            if snapshotted and step.directory and script in step.scripts:
                if os.path.lexists(step.directory / "chartbook.links.toml"):
                    raise RunError(
                        f"{step.id}: Cannot snapshot while chartbook.links.toml exists. Delete it, run "
                        f"`chartbook lock inputs --update` there, then run this again, which builds it without the link "
                        f"and then snapshots. Nothing was built."
                    )
                try:
                    code = snapshots.require_committed(
                        step.directory, step.id, ignoring=(lock.LOCK_FILE,)
                    )
                    snapshots.check_within(step.directory, step.id)
                except snapshots.SnapshotError as error:
                    why = (
                        " With --upstream it is snapshotted after its build, since another pipeline of this run pins it by path."
                        if step.snapshot_first and step.source == "asked" and not snapshot else ""
                    )
                    raise RunError(and_also(error, f"{why} Nothing was built".strip())) from None
                # Two names of one kind that only the case of their letters tells apart are one file in a
                # snapshot, which is refused (snapshot.make): said now too
                from chartbook.manifest import names_only_case_tells_apart

                try:
                    alike = names_only_case_tells_apart(_read_manifest(step.directory), MANIFEST_NAME)
                except (OSError, ValueError):
                    alike = None  # a manifest that cannot be read is said by what reads it next
                if alike:
                    raise RunError(f"{step.id} cannot have a snapshot: {alike} Nothing was built.")
                # An ID no folder on Windows can be named after, which snapshot.make refuses: said before the build
                unportable = snapshots.unportable_id_said(step.directory, step.id)
                if unportable:
                    raise RunError(f"{step.id} cannot have a snapshot: {unportable} Nothing was built.")
                try:
                    # A store that takes no snapshot (laid out as ChartBook 0.5 laid one out, say) says so now too
                    snapshots.check_store_takes_one(step.id, store)
                except StoreNotAvailableError:
                    raise
                except (StoreError, snapshots.SnapshotError) as error:
                    raise RunError(and_also(error, "Nothing was built")) from None
                except OSError:
                    pass  # a store that cannot be reached is said where the snapshot is made, as before
                # And a store that may only be read would refuse it after the build: said now, with the way out
                only_read = _no_store_to_write(store, step.id)
                if only_read is not None:
                    why, _, way = str(only_read).partition("\n")
                    way = way.replace("\n  chartbook snapshot --store ", "\n  chartbook run\n  chartbook snapshot --store ")  # nothing is built yet
                    raise NoStoreToWriteError(f"{why} Nothing was built." + (f"\n{way}" if way else "")) from only_read
                commits_before[step.directory] = code.commit
    # Dependencies between pipelines form a directed acyclic graph. Each
    # pipeline the run builds is walked now, before anything is pinned,
    # written or run, with the pins the run would make worked out and not
    # written (lock.would_pin): a cycle a new pin would close is found here
    # too, and in a catalog no pipeline is built when one is in a cycle
    would_be: dict = {}
    # The pipelines of the run, by ID: one named by its ID is walked through its folder
    members = {
        step.id: step.directory for step in steps if step.source in ("asked", "upstream") and step.directory is not None
    }
    # The store's snapshots, read once for the walks below and the pins' own
    shared: dict = {}
    if building:
        # Every pipeline asked for (a catalog's members, with a build script
        # or not), and each git dependency the run builds
        walked = [
            step for step in steps
            if step.directory is not None and step.has_dependencies
            and not (step.source == "git" and (script not in step.scripts or (step.built and not force)))
        ]
        if not frozen:
            for step in walked:
                if script not in step.scripts:
                    continue  # it pins nothing in this run
                try:
                    after = lock.would_pin(step.directory, store, git_cache, built_here=set(members))
                except StoreNotAvailableError:
                    raise
                except (lock.LockError, StoreError, ValueError, OSError) as error:
                    # What its pin would say in its turn, said before anything is built
                    raise RunError(f"{step.id}: {error}\nNothing was pinned or built.") from None
                if after is not None:
                    would_be[step.directory] = after
        for step in walked:
            loop = _cycle(step, store, git_cache, would_be, shared, members)
            if loop is not None:
                raise RunError(
                    f"{step.id}: {_cycle_said(loop)}{_snapshot_first(loop, steps, script, store) if snapshot else ''}"
                    f"\nNothing was pinned or built."
                )
        # The pins' own walks below come after builds that may make snapshots
        shared["may_be_old"] = True

    if building:
        # Said now, and not after an hour of building
        for step in steps:
            wrong = _does_not_load(step.directory) if step.source == "asked" and step.directory is not None and script in step.scripts else None
            if step.source == "upstream" and step.directory is not None and script in step.scripts:
                # Of one on the way, a chart of a script that 0.9.3 reads as one to draw: its build would be said to have written nothing
                from chartbook import textcharts

                try:
                    said = textcharts.refused(_read_manifest(step.directory))
                except (OSError, ValueError):
                    said = None  # said after its build, as ever
                wrong = f"{step.directory / MANIFEST_NAME}: {said}" if said else None
            if wrong:
                raise RunError(f"{step.id}: {wrong}\nNothing was built.")

    if building and not remake:
        # A costly output that is not on disk while the store has a version
        # of it: found out now, before any pipeline's build remakes it
        said, own, upstream_folders = [], False, []
        for step in steps:
            if step.source not in ("asked", "upstream") or step.directory is None or script not in step.scripts:
                continue
            try:
                nowhere: list = []
                in_part: dict = {}
                kept = kept_missing(step.directory, store, nowhere, in_part=in_part)
                shallow = _of_a_shallow_clone(step, nowhere, store, (f"{remake_command} --upstream" if upstream else remake_command) + in_its_folder(here))
            except snapshots.SnapshotError as error:
                raise RunError(_stopped_for_kept(step.id, error, (f"{remake_command} --upstream" if upstream else remake_command) + in_its_folder(here))) from None
            if shallow:
                echo(shallow)
            for name, declared, taken in kept:
                left = kept_cut_short(step.directory, declared)
                where = (
                    snapshots.gone_said(declared, in_part[name]) if name in in_part else
                    f"is not on disk ({declared})" if left is None else
                    f"a `chartbook restore` of it was cut short, or is running now ({declared}: {left} is what it "
                    f"writes before it puts a file in place), so the files there may not be all of it"
                )
                other = snapshots.in_another_format(step.directory, name, taken)
                said.append(
                    f"{step.id}: {name} is kept, and {where}. The store has its version "
                    f"from {taken.commit[:7]}, made {taken.made_at[:10]} {taken.made_at[11:16]} UTC"
                    + (f", in another format than {MANIFEST_NAME} gives it now, so it is not put back." if other else ".")
                    + (f" {before}" if (before := snapshots.formerly_said(taken, name)) else "")
                )
                if other:
                    continue
                if step.source == "upstream":
                    if step.directory not in upstream_folders:
                        upstream_folders.append(step.directory)
                else:
                    own = True
        if said:
            from chartbook import missing

            them = "them" if len(said) > 1 else "it"
            # An upstream's own are put back from its own folder; and the pipeline asked for is named
            # by its folder where the run was typed somewhere else (--project-dir), so that each line
            # can be typed where the run was
            there = in_its_folder(here)
            restore = ([f"chartbook restore{there}"] if own else []) + [
                f"chartbook restore --project-dir {missing._quoted(folder)}" for folder in upstream_folders
            ]
            again = (f"{remake_command} --upstream" if upstream else remake_command) + there
            lines = [*said, "Nothing was built."]
            if restore:
                lines[-1] = _say.then(f"Nothing was built. To put {them} back:", *restore)
            raise RunError("\n".join([*lines, _say.then(f"To make {them} again, which the build does:", again)]))

    report = RunReport(script=script, steps=len(steps))
    if upstreams:
        # Said before anything runs: what --upstream builds, and snapshots, that is not this run's own
        echo("Upstream with no snapshot to pin, built and snapshotted first:")
        for step in upstreams:
            echo(f"  {step.id}    in {step.directory}")
    members_first = [step for step in steps if step.snapshot_first and step.source == "asked" and not snapshot]
    if members_first:
        echo("Pipelines of this run that another pins by path, snapshotted after their build:")
        for step in members_first:
            echo(f"  {step.id}    in {step.directory}")
    for step in steps:
        wrote_lockfile = False
        with _alone_while_built(step, echo, (snapshot and step.source == "asked") or step.snapshot_first):
            if step.directory is None:
                echo(f"{step.id}: not run. {step.missing}")
                report.skipped.append((step, step.missing))
                continue

            command = step.scripts.get(script)
            if command is None:
                why = f"it has no script named {script!r}"
                if step.source == "asked":
                    echo(f"{step.id}: not run. {why[0].upper()}{why[1:]}.")
                # A git dependency with no build script is the ordinary case of
                # a repository that commits its data. There is nothing to say.
                if building and step.source == "git" and (force or not step.built):
                    _draw_what_it_can(step.directory)
                report.skipped.append((step, why))
                continue

            if step.source == "upstream":
                # Another run may have made its snapshot while this one waited: then it is not built again
                try:
                    newest, _ = snapshots.newest_for(step.directory, store if store is not None else default_store())
                except StoreNotAvailableError:
                    raise
                except (snapshots.SnapshotError, StoreError, OSError, ValueError):
                    echo(f"{step.id}: its snapshots cannot be read now; not built")
                    report.skipped.append((step, "its snapshots cannot be read now"))
                    continue
                if newest is not None:
                    echo(f"{step.id}: has a snapshot now, from {newest.commit[:7]}; not built again")
                    report.skipped.append((step, "it has a snapshot now"))
                    continue
            if (snapshot and step.source == "asked") or step.snapshot_first:
                # Found committed before the run, and maybe waited for since: still as it was
                try:
                    now = snapshots.require_committed(step.directory, step.id, ignoring=(lock.LOCK_FILE,)).commit
                except snapshots.SnapshotError as error:
                    report.failed, report.exit_code = step, 1
                    report.reason = and_also(error, "It changed before its turn came, and was not built")
                    break
                if now != commits_before.get(step.directory, now):
                    report.failed, report.exit_code = step, 1
                    report.reason = (
                        f"its repository moved from {commits_before[step.directory][:7]} to {now[:7]} before its "
                        f"turn came, so it was not built: it was checked at {commits_before[step.directory][:7]}"
                    )
                    break

            if step.source == "git":
                if step.built and not force:
                    echo(f"{step.id}: built already, at {step.directory.name[:7]}")
                    report.skipped.append((step, "it is built already"))
                    continue
                # Until this build finishes, the copy is not a built one
                forget_built(step.directory)

            if running(step.directory, script):
                raise RunError(
                    f"`chartbook run {script}` was called from {step.id}'s own "
                    f"{script!r} script, which would then run itself without end. "
                    f"Take it out of the script."
                )

            former = _former_id(step.directory, step.id) if building and step.source == "asked" else None
            if former is not None:
                echo(f"Note: {built.id_changed_said(former, step.id)}")

            # Which of what it depends on its build reads by a link (chartbook.links.toml), asked once, as a
            # read asks it (chartbook.links.link_of). A line a read would be refused at, or a file that cannot
            # be read, is said here: the build's own read would stop at it half-way, with a traceback. A
            # frozen run reads no link
            linked: dict = {}
            if building and not frozen and step.source in ("asked", "upstream"):
                from chartbook import links

                try:
                    linked = links.followed(step.directory)
                except (ValueError, OSError) as error:
                    report.failed, report.exit_code = step, 1
                    report.reason = and_also(error, "It was not built")
                    break

            if building and frozen:
                # Nothing is written but the store's note that this machine
                # reads these pins, so that gc elsewhere keeps them. Either
                # every pin can be had, or nothing runs. Checked whether or not
                # the manifest has dependencies now: a lockfile may still list
                # one it dropped.
                # It builds, and needs its inputs: a mode = "results" pin from git the store lacks is read from
                # git at the commit pinned (lock.fill_results_from_git), the one check that fetches
                checked = lock.verify(step.directory, store, note=True, fetch=True)
                if on_verify is not None:
                    on_verify(step, checked)
                else:
                    # A display file the store cannot give stops nothing: only a read of that file needs it
                    for line in lock.displays_said(((one.asset, one.message) for one in checked.without_displays), step.id):
                        echo(line)
                if checked.stops:
                    report.failed, report.exit_code = step, 1
                    report.reason = (
                        "it cannot be built from its lockfile alone (--frozen)"
                    )
                    break
                if step.source != "git":
                    # Fail fast before slow pulls when outputs are unlocked, orphaned, or drifted under --frozen
                    try:
                        out_pre = lock.verify_outputs(step.directory)
                    except (lock.LockError, ValueError, OSError, RuntimeError) as error:
                        report.failed, report.exit_code = step, 1
                        report.reason = f"cannot verify output locks: {error}"
                        break
                    if out_pre.orphans or out_pre.unlocked or out_pre.date_col_drift:
                        parts = []
                        if out_pre.unlocked:
                            parts.append(f"{_say.count(len(out_pre.unlocked), 'output')} not locked: {', '.join(n for _, n in out_pre.unlocked)}")
                        if out_pre.orphans:
                            parts.append(f"{_say.count(len(out_pre.orphans), 'lock')} of what is no longer declared: {', '.join(n for _, n in out_pre.orphans)}")
                        if out_pre.date_col_drift:
                            parts.append(f"date_col drift: {', '.join(n for _, n, _, _ in out_pre.date_col_drift)}")
                        report.failed, report.exit_code = step, 1
                        # A run locks what is not locked yet. A lock that no output has now, or of another date_col, moves only
                        # when asked to, and that takes a build of the folder as it is, which a fresh clone has had none of
                        there = in_its_folder(step.directory)
                        remedies = [f"chartbook run{there}"] + (
                            [f"chartbook lock outputs --update{there}"] if out_pre.orphans or out_pre.date_col_drift else []
                        )
                        if out_pre.misspelled:
                            report.reason = "; ".join([*parts, lock.slips_said(out_pre)]) + "."
                            break
                        here_only = lock.kept_here_only(step.directory, "locks")
                        report.reason = (
                            f"{'; '.join(parts)}. --frozen locks nothing.\n"
                            + _say.then(f"To put it right ({here_only}):" if here_only else "To put it right, and then commit chartbook.lock:", *remedies)
                        )
                        break
            elif building and step.has_dependencies:
                # What its code reads from other pipelines has to be pinned
                # before it runs. Nothing that is pinned is moved. A pin that
                # would lead into a cycle is not written: walked with the
                # lockfiles of the pipelines still to come as they were worked
                # out above, since what was built since may have changed them
                def refuse_a_cycle(after, step=step):
                    loop = _cycle(step, store, git_cache, {**would_be, step.directory: after}, shared, members)
                    if loop is None:
                        return None
                    into = "lead into" if loop.way_in else "close"
                    return (
                        f"pinning what it depends on would {into} a cycle: {_cycle_said(loop)}\n"
                        f"Its lockfile was left as it was, and it was not built"
                    )

                def stop_the_run(found, linked=linked) -> list:
                    # What its build reads by a link (chartbook.links.toml) is read from a working folder, and
                    # not from the store: what could not be pinned of it stops nothing. Its build is then no
                    # snapshot's (chartbook.built), and a run that is to end with one was refused above
                    return [event for event in found.problems if event.dependency not in linked]

                pins = lock.pin(
                    step.directory, store, git_cache,
                    built_here=set(members),
                    before_writing=refuse_a_cycle,
                    stops_for=stop_the_run,
                )
                if pins.refused:
                    report.failed, report.exit_code = step, 1
                    report.reason = pins.refused
                    break
                would_be.pop(step.directory, None)  # written now, unless the run stops: its file is what holds
                wrote_lockfile = pins.written
                no_order = None
                pins.linked = linked
                problems = stop_the_run(pins)
                if problems and step.source == "asked":
                    # What it reads that is not in the store, and what each of those reads: the
                    # list, in the order to build it (docs_src/design/one-command.md)
                    from chartbook import missing

                    try:
                        pins.not_in_store = missing.after_pin(step.directory, pins, store, git_cache, echo)
                    except missing.NoOrder as error:
                        no_order = error
                    report.not_in_store = pins.not_in_store
                if on_pin is not None:
                    on_pin(step, pins)
                if no_order is not None:
                    report.failed, report.exit_code = step, 1
                    report.reason = f"{no_order}\nIt was not built"
                    break
                if problems:
                    report.failed, report.exit_code = step, 1
                    listed = pins.not_in_store.keys if pins.not_in_store is not None else set()
                    report.reason = (
                        NOT_IN_STORE if listed and all(event.dependency in listed for event in problems)
                        else "what it depends on could not be pinned"
                    )
                    break

            elif building and step.source != "git":
                # With nothing to pin, the lockfile is not read until its outputs are held against it: one that
                # cannot be read (a merge's marks in it) is said before the build, and not passed over after it
                try:
                    lock.read_lock(step.directory)
                except lock.LockError as error:
                    report.failed, report.exit_code = step, 1
                    report.reason = and_also(error, "It was not built")
                    break
                _, unnoted = lock.note_other_branches(step.directory, step.id, store)
                if unnoted:
                    echo(unnoted)

            if building and ((snapshot and step.source == "asked") or step.snapshot_first):
                # Its snapshot will carry its lineage: found out now, with what
                # was just pinned, and not after the build
                try:
                    gaps = snapshots.lineage_gaps(step.directory, store)
                except (lock.LockError, ValueError) as error:
                    gaps = [str(error)]
                if gaps:
                    report.failed, report.exit_code = step, 1
                    report.reason = (
                        "its pins do not account for every dependency, so it could not have a snapshot, "
                        f"and it was not built.\n{snapshots.gaps_said(gaps, step.directory)}"
                    )
                    break

            own, chosen = _surroundings.for_the_project(step.directory, os.environ)
            broken = _surroundings.without_python(step.directory) if chosen is None else None
            if command.strip():
                if broken is not None and _surroundings.needs_a_python(command):
                    report.failed, report.exit_code = step, 1
                    report.reason = (
                        f"the project's environment, {broken}, has no working Python: the one it was made from may have been removed. "
                        f"Make it again (`uv sync` in a uv project), or activate another environment. It was not run"
                    )
                    break
                if broken is not None and not _surroundings.makes_its_own(command):
                    echo(f"Note: the project's environment, {broken}, has no working Python. Nothing in the script seems to need it, so it is run without.")

            # What this build runs on, noted now that it has pinned and its script is about to start: a
            # snapshot is held against it (chartbook.built). Of a pipeline of one's own, which a snapshot is
            # made of; a git dependency's is the pin's
            noted = None
            if building and step.source in ("asked", "upstream"):
                try:
                    # The links a read of what it depends on follows, and no other line of the file: one
                    # for a pipeline it does not depend on is read by nothing (`chartbook link` wrote such
                    # lines before 0.6.0), and a build beside it read its pins
                    noted = built.began(
                        step.directory, built.pipeline_of(step.directory, step.id),
                        links=tuple(sorted(set(linked.values()))),
                    )
                except (OSError, ValueError):
                    noted = None  # a manifest that cannot be read is said by what reads it next

            above = None  # an environment of a folder that is not trusted, which the script does not get
            if command.strip():
                used = None if step.source == "git" else _surroundings.in_use(step.directory, os.environ)
                try:
                    # Which one a project's own environment has is the project's choice, and nothing is said of it but where
                    # it is not one that the project asks for: its code would stop at the first read, half-way
                    require_client(_read_manifest(step.directory), used, str(step.directory / MANIFEST_NAME), command)
                except RequiresChartbookError as error:
                    report.failed, report.exit_code = step, 1
                    report.reason = str(RequiresChartbookError.of(step.id, error.needs))
                    break
                if used is None and _surroundings.is_apart(step.directory) and _surroundings.needs_a_python(command):
                    above = _surroundings.passed_over(step.directory)
                if above is not None:
                    echo(
                        f"Note: the environment in {above} is not used, since that folder is not trusted to run. "
                        f"If you trust it, run `chartbook trust` there."
                    )
                unused = None
                if step.source != "git" and _surroundings.needs_a_python(command) and not (
                    _surroundings.makes_its_own(command) or _surroundings.names_its_python(command)
                ):
                    unused = _surroundings.left_unused(step.directory, os.environ)
                if unused is not None:
                    echo(
                        f"Note: python is {unused[1]} here, not that of this project's {unused[0].name}.\n"
                        f"      Activate the project's first, or install ChartBook with `uv tool install chartbook-cli`, which finds it."
                    )
                where = "" if step.directory == here else f"    in {step.directory}"
                if own is not None and chosen is None:
                    where += f"{',' if where else '   '} with the project's .venv"
                elif own is not None and not _surroundings.names_its_python(command):
                    echo(
                        f"Note: the script runs in the active environment, {chosen}, not in this project's {own.name}.\n"
                        f"      To use the project's, deactivate that one first."
                    )
                echo(f"{step.id}: {script}{where}")
            else:
                where = "" if step.directory == here else f"    in {step.directory}"
                echo(f"{step.id}: charts{where}")
            refused: list = []
            if building and step.source != "asked":
                _does_not_load(step.directory)  # for its warnings; what is wrong in it is said after its build
            try:
                with _no_links(frozen):
                    code = 0 if not command.strip() else execute(
                        command, step.directory, script, foreign=step.source == "git",
                        undeclared=refused if building and step.source == "asked" else None, asked_by=step.asked_by,
                    )
            except RunError:
                # Refused as its script was to be started (a share with no drive letter, a line cmd cannot
                # read): nothing was built, and the note is as it was
                if noted is not None:
                    built.never_started(noted)
                raise
            except KeyboardInterrupt:
                # Raised once the script has ended: what it made until then is this build's
                if noted is not None:
                    with contextlib.suppress(OSError, ValueError):
                        built.stopped(noted)
                raise
            if noted is not None:
                with contextlib.suppress(OSError, ValueError):
                    built.stopped(noted)
            # What its own code read and its manifest does not declare: only reads made from this
            # pipeline's folder, since another's manifest is not this run's to write. Said of a build
            # that fails, by its script or by what it did not write
            its_own = []
            for note in refused:
                try:
                    same = os.path.samefile(note["from"], step.directory)  # however either is spelled
                except OSError:
                    same = note["from"] == str(step.directory.resolve())
                if same and note["pipeline"] not in its_own:
                    its_own.append(note["pipeline"])
            if code != 0:
                report.failed, report.exit_code = step, code
                report.script_failed = True
                report.reason = f"its {script!r} script exited with {code}"
                make_one = (
                    "To make one: `uv sync` in a uv project, else "
                    + ("`python -m venv .venv`" if os.name == "nt" else "`python3 -m venv .venv`")
                    + ", and install what the project needs in it"
                )
                if code == 141 and os.name != "nt":
                    # 128 + SIGPIPE: under pipefail, a command a later one cut short (`| head`, `grep -q`)
                    report.reason += (
                        " (SIGPIPE: a command in a pipe was cut short by the one after it, as `| head` or "
                        "`grep -q` do; a script runs with `set -o pipefail`, so end that command with `|| true`, "
                        "or put `set +o pipefail` before it)"
                    )
                elif code not in (127, 9009) and _surroundings.needs_a_python(command) and (
                    own is not None or chosen is not None or _surroundings.is_apart(step.directory)
                ):
                    report.reason += _surroundings.no_client_said(step.directory, os.environ)
                    if report.reason.endswith(f"exited with {code}") and own is None and chosen is None and above is None and _surroundings.is_apart(step.directory):
                        report.reason += (
                            ". If it stopped at \"No module named\", it ran in this computer's own Python: the project has no .venv, "
                            f"and no environment is active. {make_one}"
                        )
                if code in (127, 9009) and own is None and chosen is None and _surroundings.is_apart(step.directory):
                    # As bash and as cmd say it. ChartBook's own Python is none of the project's
                    report.reason += (
                        ": a command in it was not found. A script runs in the project's .venv, or in an environment that you "
                        "activated for it, and here there is neither" + (
                            f" that is trusted: see the note on {above}" if above is not None else
                            f". {make_one}"
                        )
                    )
                report.undeclared = its_own
                break
            if building:
                # The charts written as text are drawn from what the build has just written. Under --frozen,
                # upstream reads in text charts (data and shade) must ignore chartbook.links.toml too.
                with _no_links(frozen):
                    undrawn = draw_text_charts(step.directory)
                if undrawn:
                    report.failed, report.exit_code = step, 1
                    report.undeclared = its_own
                    report.reason = undrawn
                    break
            if step.source == "git":
                mark_built(step.directory)
            report.ran.append(step)
            _step_manifest = None

            if building and step.source in ("asked", "upstream"):
                # What chartbook.toml declares, the build is to write: one it did not is a build
                # that went wrong, whatever its script exited with, and nothing of it is a version
                try:
                    forgotten = unwritten(step.directory)
                except (ValueError, OSError) as error:
                    # Nothing else in a plain run reads the manifest. A build that exits 0 and leaves
                    # it gone or unreadable used to be a run that exited 0, with a missing output unsaid.
                    if isinstance(error, FileNotFoundError):
                        why = f"its build left no {MANIFEST_NAME}, so what it was to write cannot be checked"
                    else:
                        why = (
                            f"its build left {MANIFEST_NAME} unreadable, so what it was to write cannot be "
                            f"checked ({str(error).rstrip('.')})"
                        )
                    report.failed, report.exit_code = step, 1
                    report.undeclared = its_own
                    report.reason = why
                    break
                if forgotten and (away := lfs_pointers(step.directory)) and len(away) == len(forgotten):
                    many = len(away) > 1
                    report.failed, report.exit_code = step, 1
                    report.undeclared = its_own
                    report.reason = (
                        (f"{len(away)} outputs are Git LFS pointers, and not the files themselves" if many else "1 output is a Git LFS pointer, and not the file itself")
                        + "\n" + "\n".join(f"  {name} ({path})" for name, path in away[:10])
                        + (f"\n  and {len(away) - 10} more" if len(away) > 10 else "") + "\n"
                        + _say.then(f"To fetch {'them' if many else 'it'}, and build again:", "git lfs pull", f"chartbook run{in_its_folder(step.directory)}")
                    )
                    break
                if forgotten:
                    things = "1 thing" if len(forgotten) == 1 else f"{len(forgotten)} things"
                    report.failed, report.exit_code = step, 1
                    report.undeclared = its_own  # a build that went on past a read it was refused, and wrote less
                    report.reason = (
                        f"its build did not write {things} {MANIFEST_NAME} declares\n"
                        + "\n".join(f"  {name} ({path})" for name, path in forgotten[:10])
                        + (f"\n  and {len(forgotten) - 10} more" if len(forgotten) > 10 else "")
                    )
                    break
                # Post-build semantic checks (series bounds & cb: cross-links; Slice 1)
                from chartbook import check as _check
                from chartbook.manifest import load_manifest as _load_manifest
                from chartbook.resolve import undeclared_said

                try:
                    _step_manifest = _load_manifest(step.directory)
                except Exception as error:  # noqa: BLE001 - never in silence
                    if step.source == "asked":
                        # The pipeline asked for fails, after its build: its checks vouch for nothing
                        report.failed, report.exit_code = step, 1
                        report.undeclared = its_own
                        report.reason = (
                            f"it was built, and its {MANIFEST_NAME} does not load, so its series bounds, cb: links and "
                            f"claims were not checked: {error} `chartbook run --check` says more"
                        )
                        break
                    # An upstream built on the way (an old commit, an unmigrated path): said, and the run goes on
                    _step_manifest = None
                    echo(
                        f"Warning: {step.id}: its series bounds, cb: links and claims were not checked, "
                        f"since {MANIFEST_NAME} does not load: {error}"
                    )
                try:
                    _said: list = []
                    try:
                        # Under --frozen they read the pins, as the build did
                        with _no_links(frozen), _checks_warnings(_said), undeclared_said(its_own):
                            if _step_manifest is not None:
                                _check.warn_of_picture_files(_step_manifest, step.directory)
                                _check.warn_of_chart_scripts(_step_manifest, step.directory)
                            _post_problems = [] if _step_manifest is None else _check.as_listed([
                                *_check.check_tables_are_read(_step_manifest, step.directory),
                                *_check.check_series_bounds(_step_manifest, step.directory),
                                *_check.check_crosslinks(_step_manifest, step.directory),
                                *_check.check_claims(_step_manifest, step.directory, allow_untracked=True, built=True),
                            ])
                    finally:
                        # Said whether or not a check raised after them
                        for _one in _said_of_checks(_said):
                            _told = f"Warning: {step.id}: {_one}"
                            echo(_say.AsOne(_told, [f"{step.id}: {text}" for text in _one.each]) if isinstance(_one, _say.AsOne) else _told)
                except Exception as error:  # noqa: BLE001 - said, never passed over: a check that could not run vouches for nothing
                    report.failed, report.exit_code = step, 1
                    report.undeclared = its_own
                    report.reason = f"post-build check could not run: {error}"
                    break
                if _post_problems:
                    report.failed, report.exit_code = step, 1
                    report.undeclared = its_own
                    report.not_as_it_says = list(_post_problems)
                    if noted is not None:
                        built.not_as_it_says(noted)
                    # One problem a line, each as `chartbook run --check` says it
                    shown = _say.advice_once(_say.ended(p.format(step.directory)) for p in _post_problems[:5])
                    report.reason = "post-build check failed:\n  " + "\n  ".join(shown)
                    if len(_post_problems) > 5:
                        # The rest are a command away, and the command is said: after a data refresh there are often more than five
                        report.reason += (
                            f"\n  and {len(_post_problems) - 5} more. To see them all:"
                            f"\n  chartbook run --check{in_its_folder(step.directory)}"
                        )
                    break
                if _step_manifest is not None and step.source == "asked":
                    report.manifests[step.id] = _step_manifest

            left = None
            not_kept = None
            older: list = []
            if noted is not None:
                # Built, and everything it declares is there: what it left, noted
                try:
                    left = built.finished(noted)
                except (OSError, ValueError):
                    left = None
                if left is None or not noted.kept:
                    not_kept = f"`chartbook snapshot` will refuse it: build again, or type `chartbook snapshot {built.AS_IS}`"

            if building and step.source == "asked" and not snapshot and not step.snapshot_first:
                # Built, and no snapshot asked for: none is made, and the run's last line names the
                # command that makes one. One that declares nothing a snapshot could hold is told nothing
                if _declares_what_a_snapshot_holds(step.directory):
                    report.to_snapshot.append(step)
                    if not_kept is not None:
                        # Another run of it began since, or the note could not be written: said below, as it
                        # happens (under --frozen too, and where a later step fails); the last lines then name
                        # no command, which was just said to refuse this build
                        report.not_noted[step.id] = ""
                    refusal = built.linked(left) if left is not None else None
                    if refusal is not None:
                        report.linked[step.id] = refusal
                    if noted is None:
                        # No note was begun: which files are source could not be asked. In no git repository
                        # there is no snapshot to hold against one, and nothing to say. In one git does not
                        # trust (on Windows, any on a network share) there is, once git is told to trust it:
                        # the run's last lines say so, in place of the command that makes a snapshot, which
                        # would be refused twice
                        try:
                            snapshots.code_of(step.directory)
                        except snapshots.RepositoryNotTrusted as error:
                            report.not_noted[step.id] = str(error)
                        except snapshots.NotInARepository:
                            report.not_in_git.append(step.id)
                        except snapshots.SnapshotError:
                            pass
            if not_kept is not None:
                echo(f"{step.id}: the note of this build could not be kept, so {not_kept}.")
            elif noted is not None and left is not None and step.source == "asked" and not snapshot:
                # A build that writes to its own source (a stamp file, a log git does not ignore): the snapshot after it
                # would find the source changed since the build began, whatever is committed, each time
                changed = built.changed_by_the_build(noted)
                resolved = [name for name in changed if name in built.ENVIRONMENT_LOCKS]
                if changed:
                    report.build_again.append(step.id)
                changed = [name for name in changed if name not in resolved]
                if resolved:
                    echo(
                        f"{step.id}: {' and '.join(resolved)} changed as it ran. Commit {'it' if len(resolved) == 1 else 'them'} and "
                        f"`chartbook run` once more before `chartbook snapshot`."
                    )
                if changed:
                    shown = ", ".join(changed[:5]) + (f" and {len(changed) - 5} more" if len(changed) > 5 else "")
                    echo(
                        f"{step.id}: its build changed source files: {shown}. `chartbook snapshot` takes no build "
                        f"whose source changed under it, so commit and build once more. If every build changes them, have it write "
                        f"them elsewhere, or take them out of git's view (`git rm --cached` one git tracks, then add "
                        f"them to .gitignore), or declare them in chartbook.toml if they are what it makes."
                    )

            # Post-build output locking and verification (build script only)
            if building and step.directory is not None:
                differs: set[str] = set()
                is_linked_build = bool(linked) or (left is not None and built.linked(left) is not None)
                # Another run of the folder began before this one ended: what is on disk may be half written by it
                replaced = noted is not None and noted.replaced
                skip_auto_lock = snapshot or frozen or no_output_lock or step.source == "git" or is_linked_build or replaced
                lock_command = f"chartbook lock outputs{in_its_folder(step.directory)}"
                newly_locked: set[tuple[str, str]] = set()
                unread: list[tuple[str, str]] = []
                if is_linked_build and not no_output_lock and not frozen and not snapshot and step.source != "git":
                    echo(f"{step.id}: its outputs are not locked, since its build read a dependency's working files.")
                elif replaced and not no_output_lock and not frozen and not snapshot and step.source != "git":
                    echo(f"{step.id}: its outputs were not locked, as another run of it began before this one ended. Once that has ended, `chartbook lock outputs` locks them.")
                if not skip_auto_lock:
                    try:
                        out_lock = lock.lock_outputs(step.directory, auto=True, raise_floor=False)
                        report.output_locks.append((step, out_lock))
                        if out_lock.written and step.source == "upstream":
                            wrote_lockfile = True
                        locked_events = [e for e in out_lock.events if e.status == "locked"]
                        for ev in out_lock.events:
                            if ev.status == "skipped_lfs":
                                echo(f"Warning: {step.id}: {ev.name}: {ev.detail}")
                        unread += [(ev.name, ev.detail) for ev in out_lock.events if ev.status == "skipped_unreadable"]
                        newly_locked = {(e.kind, e.name) for e in locked_events}
                        if locked_events:
                            for line in lock.locked_said(locked_events, lock.LOCK_FILE):
                                echo(line)
                            for tip in lock.tips_said(out_lock.tips):
                                echo(f"  {tip}")
                        if out_lock.floor is not None and not step.has_dependencies:  # else said as it pinned
                            echo(lock.floor_said(out_lock.floor, str(step.directory / MANIFEST_NAME), where=lock.where_to_pin(out_lock.floor)))
                    except (lock.LockError, ValueError, OSError, RuntimeError) as error:
                        echo(f"Warning: {step.id}: could not lock outputs: {error}")
                try:
                    out_ver = lock.verify_outputs(step.directory, manifest=_as_its_owner_reads_it(step.directory) if step.source == "git" else None)
                    report.output_verify.append((step, out_ver))
                    takes_one = ((snapshot and step.source == "asked") or step.snapshot_first) and noted is not None
                    of_unlocked = lock.rows_of_unlocked(step.directory, out_ver) if takes_one else []
                    if left is not None and not replaced and _step_manifest is not None:
                        # The rows of what was built are known now: which outputs were made with others
                        older = built.made_with(noted, left, _step_manifest, [*out_ver.checks, *of_unlocked])
                        if older:
                            report.older[step.id] = older
                    shown_checks = [
                        c for c in out_ver.checks
                        if (c.kind, c.name) not in newly_locked and c.status != "UNBUILT"
                    ]
                    unread += [(c.name, c.detail) for c in (*out_ver.checks, *of_unlocked) if c.unread]
                    if unread:
                        # Its columns can be read, and not its rows: as much no data as a file that is no table
                        report.failed, report.exit_code = step, 1
                        report.reason = "it left data that cannot be read:\n" + "\n".join(_say.first([f"  {name}: {why}" for name, why in unread]))
                        if any("found more fields" in why for _, why in unread):
                            report.reason += (
                                "\nA line has more cells than the first one. Where the file begins with a title or a note, its entry in "
                                "[dataframes] says how many lines to skip:\n  read_options = { skip_lines = 1 }"
                            )
                        if noted is not None:
                            built.left_no_data(noted)
                        break
                    req_unlocked = out_ver.unlocked if out_ver.require_outputs else []
                    beside = lock.outputs_said(out_ver, shown_checks, req_unlocked)
                    if beside:
                        echo(("" if out_ver.ok else "Warning: ") + "\n".join(beside))
                    differs = lock.differing(out_ver)
                    if not out_ver.ok:
                        if frozen and step.source != "git":
                            report.failed, report.exit_code = step, 1
                            report.reason = (
                                f"what it built is not what {lock.LOCK_FILE} has, and --frozen asks for the same"
                            )
                            break
                        if (snapshot or step.snapshot_first) and step.source != "git":
                            report.failed, report.exit_code = step, 1
                            here_only = lock.kept_here_only(step.directory, "locks")
                            report.reason = (
                                f"what it built is not what {lock.LOCK_FILE} has, so no snapshot was made."
                            )
                            report.reason += "" if out_ver.misspelled else (
                                f"\nIf the change is meant, lock it{'' if here_only else f', commit {lock.LOCK_FILE},'} and snapshot again"
                                f"{f' ({here_only})' if here_only else ''}:\n"
                                f"  {lock_command} --update"
                            )
                            break
                        report.not_as_locked.append(step.id)
                        if out_ver.misspelled:
                            report.misspelled.append(step.id)
                    elif (
                        out_ver.unlocked
                        and not newly_locked
                        and not is_linked_build
                        and not replaced
                        and step.source == "asked"
                        and not snapshot
                        and not frozen
                    ):
                        echo(f"{_say.count(len(out_ver.unlocked), 'output')} not locked in {lock.LOCK_FILE} yet. To lock what was built:\n  {lock_command}")
                except (lock.LockError, ValueError, OSError, RuntimeError) as error:
                    if (frozen or snapshot) and step.source != "git":
                        report.failed, report.exit_code = step, 1
                        report.reason = f"could not verify outputs against {lock.LOCK_FILE}: {error}"
                        break
                    echo(f"Warning: {step.id}: could not verify outputs: {error}")
                if step.source == "asked" and not snapshot:
                    try:
                        otherwise = snapshots.kept_otherwise(step.directory, store, differs)
                    except (snapshots.SnapshotError, lock.LockError, StoreError, OSError, ValueError):
                        otherwise = []  # in no repository, or a store that is away: what cannot be told is no fault of the build
                    if otherwise:
                        report.kept_otherwise[step.id] = otherwise

            if (snapshot and step.source == "asked") or step.snapshot_first:
                # A build that changes a committed file, or that commits, leaves
                # a folder the commit the build ran at does not describe, and
                # the label would not be true
                try:
                    changed = snapshots.uncommitted(step.directory, ignoring=(lock.LOCK_FILE,))
                    if changed:
                        echo(f"{step.id}: its build left files that are not committed:")
                        code = snapshots.code_of(step.directory)
                        for line in snapshots.from_the_folder(changed[:10], code):
                            echo(f"  {line}")
                        results = snapshots._results_the_build_wrote(step.directory, code, changed)
                        if results and len(results) == len(changed):
                            raise snapshots.SnapshotError(
                                f"the build rewrote {', '.join(results)}, so no snapshot was made. Review the "
                                f"diff (`git diff`) and commit, then snapshot"
                            )
                        resolved = [name for line in changed for name in built.ENVIRONMENT_LOCKS if re.split(r'[/ "]', line.rstrip('"'))[-1] == name]
                        if len(resolved) == len(changed):
                            raise snapshots.SnapshotError(
                                f"its build wrote {' and '.join(resolved)}, which belongs in git, so no snapshot was made. "
                                f"Commit it, then `chartbook run --snapshot` again"
                            )
                        rewritten = any(not line.startswith("??") for line in changed)
                        raise snapshots.SnapshotError(
                            "its build left changes that are not committed, so no snapshot was made. Have the build "
                            "leave them alone, or, where it writes them each time (a log, a cache), take them out of "
                            "git's view: "
                            + ("`git rm --cached` the tracked ones, and " if rewritten else "")
                            + "add them to .gitignore; then `chartbook run --snapshot` again"
                        )
                    now = snapshots.code_of(step.directory).commit
                    if now != commits_before.get(step.directory, now):
                        raise snapshots.SnapshotError(
                            f"its build moved the repository from "
                            f"{commits_before[step.directory][:7]} to {now[:7]}, so no "
                            f"snapshot was made: the label would not say which code ran"
                        )
                    if left is not None:
                        # Held against what this very build ran on and left, as a typed snapshot is
                        try:
                            built.held(step.directory, left)
                        except built.NotHeld as refusal:
                            if refusal.why in ("links", "linked"):
                                # Its build found files that a build which read a link had made, and did not
                                # make them again. What to do is said, since building again is not it
                                what, _ = built.linked_said(refusal)
                                raise snapshots.SnapshotError(
                                    f"{what}, so no snapshot was made. Delete them, and run this again: a build "
                                    f"that makes only what is out of date (doit, make) leaves what is there as it "
                                    f"is, and makes again what is not"
                                ) from None
                            if refusal.why == "older":
                                from chartbook import older as _older

                                first, *rest = _older.said(refusal.older)
                                raise snapshots.SnapshotError("\n".join([
                                    f"no snapshot was made: {first}", *rest,
                                    *_older.to_do(refusal.older, f" --snapshot{in_its_folder(step.directory)}"),
                                ])) from None
                            raise snapshots.SnapshotError(
                                "; ".join(line.rstrip(".") for line in built.said_why(refusal, step.id))
                                + ", so no snapshot was made"
                            ) from None
                    mixed = snapshots.refuse_another_branchs(step.directory, store, f"chartbook snapshot --as-is{in_its_folder(step.directory)}")
                    for one in mixed:
                        echo(f"Warning: {one.name} is kept, and what is on disk is {one.said}. {snapshots.ITS_OWN_SCORES}")
                    made = snapshots.make(
                        step.directory, store, built_by_run=True, ignoring=(lock.LOCK_FILE,), ask=False,
                        complete=complete and snapshot and step.source == "asked", own_scores=snapshots.own_scores_of(mixed),
                    )
                except snapshots.SnapshotError as error:
                    report.failed, report.exit_code = step, 1
                    report.reason = str(error).rstrip(".")
                    break
                report.snapshots.append(made)
                if on_snapshot is not None:
                    on_snapshot(step, made)
                if step.source == "upstream" and wrote_lockfile:
                    try:
                        unrecorded = bool(snapshots.uncommitted(step.directory, only=lock.LOCK_FILE))
                    except snapshots.SnapshotError:
                        unrecorded = False
                    if unrecorded:
                        echo(f"{step.id}: its {lock.LOCK_FILE} was written, and is not committed: commit it in {step.directory}.")
    return report
