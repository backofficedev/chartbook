"""What a run built, kept so that a snapshot can be held against it.

``docs_src/design/one-command.md``, "A snapshot is of what a run built".
``chartbook run`` builds, and ``chartbook snapshot`` is typed afterwards,
once the work is committed. A snapshot is labelled with the commit and
holds the files on disk, and nothing tied the two: build, fix the code,
commit, snapshot, and the old files are labelled with the fix.

So a build that succeeds leaves a note, and a snapshot is held against it.
The note has two halves, which stop two different slips:

- *What the build ran on:* a plain hash of each source file of the
  pipeline's folder, and of ``chartbook.lock``, as they were when the run
  had pinned and its script was about to start.
- *What the build left:* the size and the time of last change of every
  file the manifest declares as built, when the build had ended and each
  was found.

It also says which dependencies the build read from working folders, by
``chartbook.links.toml`` (:mod:`chartbook.links`), in place of their pins.
Such a build is no snapshot's, with the file there or gone: its lockfile
names pins it did not read, and that file is one git is told to ignore,
so it is no source file here.

And which built files such a build made (``linked_outputs``), which the
notes after it carry until a build makes each of them again. A build tool
that makes only what is out of date (doit, make) finds nothing to do once
the links file is deleted, and its run would otherwise leave a clean note
over the linked build's files. A file is taken to be made again only where
that can be told (:func:`_made_again`); where it cannot, it stays marked,
and the refusal says to delete it and build again.

**Where it is kept.** With ChartBook's own things, under the cache
(``~/.chartbook/cache/built/``, moved by ``CHARTBOOK_CACHE``): one small
file for each pipeline folder, named from the folder's path. Not in the
project, and not in ``.git``: the note holds plain hashes and no git ids,
nothing has to be ignored by any version control system, and git is asked
one thing here, which files of a folder are its source
(:func:`source_files`).

**Its two states.** When a build's script is started the note before it
is replaced by one that says a build began; when the build has ended well
that one is replaced by the finished note, if it is still this run's. So
a build that fails, is stopped, or is overtaken by another leaves "a build
began", and a snapshot says so.

**What each output was made with** is a part of its own, ``made_with``: which
outputs a build left as they were though data under them changed
(:mod:`chartbook.older`). It too goes from note to note.

Nothing here makes a snapshot, and nothing here reads a store.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Optional, Union

from chartbook import jsonfile

SCHEMA = "chartbook/built/v1"

#: The folder of the notes, in the cache.
FOLDER = "built"

#: The flag that takes the files as they are, as a message names it.
AS_IS = "--as-is"

#: How many files a refusal names before it says how many more there are.
MOST_NAMED = 10


class NotHeld(Exception):
    """A pipeline's files cannot be held against a build: why, and what differs.

    Attributes:
        why: ``none`` (no run built it here), ``another`` (the note is of
            another pipeline or another machine), ``began`` (the last
            build did not end well, or is running), ``checked`` (its
            script ended well, and the check after it found something
            wrong), ``differ`` (the files
            are not the build's), ``not_committed`` (it has no ``build``
            script, and declares files that are not committed),
            ``unreadable`` (what the manifest says of its scripts cannot
            be read, so whether anything builds it cannot be told),
            ``links`` (the build read a dependency's working folder in
            place of its pin, by ``chartbook.links.toml``), ``linked`` (a
            build before it did, and built files it made have not been
            made again since), ``older`` (an output is older than its data:
            :mod:`chartbook.older`).
        source: The source files that differ from what it was built
            from, each as it is said (``load.py``, ``notes.md (new)``).
        outputs: The built files that differ from what the build left;
            for ``links`` and ``linked``, the built files that a build
            which read a link made, and none since has made again.
        detail: For ``began`` and ``checked``, when the build began; for ``another``,
            whose note it is; for ``unreadable``, what is wrong; for
            ``links`` and ``linked``, the dependencies that were linked.
        former: For ``another``, the ID this pipeline had at its last build
            here, where nothing but its git remote or its folder's name
            gave it a new one (:func:`chartbook.run._former_id`).
        older: For ``older``, each such output (:class:`chartbook.older.Older`).
    """

    def __init__(self, why: str, source: tuple = (), outputs: tuple = (), detail: str = "", former: str = "", older: tuple = ()):
        super().__init__(why)
        self.why = why
        self.source = tuple(source)
        self.outputs = tuple(outputs)
        self.detail = detail
        self.former = former
        self.older = tuple(older)


@dataclass
class Building:
    """A build that has begun: what it runs on, and the note that says it began.

    Attributes:
        directory: The pipeline's folder.
        pipeline: Its ID.
        token: What makes the note this run's.
        began_at: When its script was started, in UTC.
        hashed_at: The same moment in whole seconds since the epoch: a
            source file changed in that second or later is hashed again
            when a snapshot is made, whatever its size and time say.
        source: Each source file as it is now, by its path in the folder:
            its hash, size and time of last change.
        kept: Whether the note could be written. A cache that cannot be
            written keeps none, and the build runs all the same.
        replaced: Whether another run of the folder began before this one
            ended, and the note is that run's.
        before: The note that was there before this build began, to put
            back where its script is never started.
        links: The dependencies it reads from working folders in place
            of their pins, by their IDs (``chartbook.links.toml``).
        inherited: The built files that a build before this one made
            while it read a link, and none since has made again, each
            with those links' IDs (:func:`_linked_before`).
        outputs_before: What the finished note before this build says of
            each built file, to tell whether this build makes it again.
        at_start: Each built file that was there when the build began, as
            :func:`_identity` tells it, where a link is or was read: one
            that is the same afterwards was not written by this build.
        absent: Of *inherited*, those not on disk when a build that reads
            no link began (:func:`stopped`).
        pins: What each pin of ``chartbook.lock`` held when the build
            began (:func:`_pins_of`), for :func:`older_than_the_pins`.
        pins_here: What the pins were when ChartBook last wrote them in
            this folder, as one hash (:func:`pins_written`).
        made: What the note before it says of what each output was made
            with (:mod:`chartbook.older`).
        since: What became of the files the build before it left
            (:class:`chartbook.older.Since`).
        written: What :func:`chartbook.run.what_a_build_writes` gave as it ended.
    """

    directory: Path
    pipeline: str
    token: str
    began_at: str
    hashed_at: int
    source: dict = field(default_factory=dict)
    kept: bool = True
    replaced: bool = False
    before: Optional[dict] = None
    links: tuple = ()
    inherited: dict = field(default_factory=dict)
    outputs_before: dict = field(default_factory=dict)
    at_start: dict = field(default_factory=dict)
    absent: tuple = ()
    pins: dict = field(default_factory=dict)
    pins_here: str = ""
    made: dict = field(default_factory=dict)
    since: Any = None
    written: list = field(default_factory=list)


def folder() -> Path:
    """Where the notes are kept."""
    from chartbook.config import get_cache_path

    return Path(get_cache_path()) / FOLDER


def note_path(directory: Union[str, Path]) -> Path:
    """The note of a pipeline's folder: named from the folder's path, as it is followed to."""
    whole = os.path.realpath(os.fspath(directory))
    return folder() / (hashlib.sha256(whole.encode("utf-8", "surrogateescape")).hexdigest()[:32] + ".json")


def pipeline_of(directory: Union[str, Path], otherwise: str = "") -> str:
    """The ID of the pipeline in a folder, as a snapshot of it would name it: what a note is of, asked the same way by the run that writes it and the snapshot that reads it."""
    from chartbook import snapshot

    try:
        return snapshot.pipeline_in(directory)
    except (snapshot.SnapshotError, OSError, ValueError):
        return otherwise


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _machine() -> str:
    from chartbook.config import get_machine_id

    try:
        return get_machine_id()
    except (OSError, RuntimeError, KeyError):
        return ""


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _within(directory: Path, path: Path) -> str:
    """A file by its path in the pipeline's folder, with ``/``; one outside it by its path from there."""
    try:
        return os.path.relpath(path, directory).replace(os.sep, "/")
    except ValueError:
        return os.fspath(path).replace(os.sep, "/")


def built_files(directory: Union[str, Path]) -> dict:
    """Every file a pipeline's build is to write and has written, by its path in the folder.

    The files of what the manifest declares as built
    (:func:`chartbook.run.what_a_build_writes`): a dataframe, a chart, a
    notebook, a model and its scores, a files asset, the file of a DuckDB
    source. Not a note, which is prose that no build writes.

    :raises OSError: If there is no ``chartbook.toml`` there to read.
    :raises ValueError: If it is not valid TOML.
    """
    from chartbook.run import what_a_build_writes

    directory = Path(os.path.abspath(directory))
    return _by_path(directory, what_a_build_writes(directory))


def _by_path(directory: Path, written: Iterable[tuple]) -> dict:
    return {_within(directory, Path(file)): Path(file) for _, _, files in written for file in files}


def _listed_by_git(directory: Path, *how: str) -> Optional[list]:
    from chartbook import hashing, snapshot

    try:
        listed = snapshot._git(directory, "ls-files", "-z", *how, "--", ".")
    except snapshot.SnapshotError:
        return None
    # What `chartbook restore` is still writing, or left when it was killed, is no file of the pipeline's
    return [name for name in listed.split("\0") if name and not hashing.under_arriving(name)]


def _same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _lock_inputs_digest(path: Path, companions: bool = True, lists: bool = False) -> Optional[str]:
    """Canonical SHA-256 of ``chartbook.lock``'s ``inputs`` section only; None when ``inputs`` is empty.

    With *companions* off, as if its records named no display file or
    preview: what a lockfile of ChartBook 0.8.0 or earlier gives. With
    *lists*, as if each folder's files were listed, as one of those lists
    them: the store's snapshot has the list.

    Omitting ``chartbook.lock`` when ``inputs`` is empty prevents standalone
    first ``chartbook run`` (creating ``outputs``) or ``lock outputs --clear``
    (removing ``chartbook.lock``) from breaking ``built.py`` / ``snapshot``.
    """
    from chartbook import tomlfile
    from chartbook.store import without_companions

    try:
        raw = tomlfile.text_of(path.read_bytes(), path)
        doc = jsonfile.loads(raw)
    except Exception:  # noqa: BLE001 - corrupt/unparseable lockfile still invalidates build note
        try:
            return _hash(path)
        except OSError:
            return None
    if not isinstance(doc, dict):
        return _hash(path)
    if doc.get("schema") == "chartbook/lock/v4":
        if "inputs" not in doc:
            return None
        inputs = doc["inputs"]
        if not isinstance(inputs, dict):
            return _hash(path)
        deps = inputs.get("dependencies")
        recs = inputs.get("records")
        if not isinstance(deps, list) or not isinstance(recs, list):
            return _hash(path)
        if not deps and not recs:
            return None
        if not companions:
            recs = [without_companions(record) if isinstance(record, dict) else record for record in recs]
        if lists:
            from chartbook.lock import as_0_8_0_listed_it
            from chartbook.multi_store import with_dependencies

            store = with_dependencies(path.parent)
            entries = {entry.get("id"): entry for entry in deps if isinstance(entry, dict)}
            with store.reading():
                recs = [as_0_8_0_listed_it(store, record, entries.get(record.get("pipeline"))) if isinstance(record, dict) else record for record in recs]
        canonical = json.dumps(
            {"dependencies": deps, "records": recs},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    # Legacy v1/v2/v3 flat records format: normalize to the same canonical shape as v4
    records = doc.get("records")
    if not isinstance(records, list):
        return _hash(path)
    deps: list = []
    recs: list = []
    for r in records:
        if isinstance(r, dict) and r.get("kind") == "Pipeline":
            for dep in r.get("dependencies") or []:
                if isinstance(dep, dict) and dep.get("mode") == "claims":
                    deps.append({**dep, "mode": "results"})
                else:
                    deps.append(dep)
        else:
            recs.append(r)
    if not deps and not recs:
        return None
    canonical = json.dumps(
        {"dependencies": deps, "records": recs},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _pins_of(directory: Path, locked: Any = None) -> dict:
    """What each pin of a folder's ``chartbook.lock`` holds, by the asset's ID: a hash that differs where a build would read other values.

    Of a dataframe that is its rows, where they are hashed, and of a claim
    or a table its data: a file written again with the same rows, or a
    sentence worded otherwise, gives a build nothing new.

    :param locked: The lockfile, where it has been read already.
    """
    from chartbook import lock

    if locked is None:
        try:
            locked = lock.read_lock(directory)
        except (lock.LockError, OSError, ValueError):
            return {}
    held = {}
    for name, record in locked.assets.items() if locked is not None else ():
        data = next((
            one.get("content_hash") for one in record.get("files") or ()
            if isinstance(one, dict) and record.get("kind") in ("Claim", "Table") and str(one.get("path")).startswith("data.")
        ), None)
        rows = record.get("rows")
        if isinstance(rows, dict) and rows:
            data = "rows:" + hashlib.sha256(json.dumps(rows, sort_keys=True, allow_nan=True).encode("utf-8")).hexdigest()
        if data or record.get("content_hash"):
            held[name] = data or record["content_hash"]
    return held


def pins_written(directory: Union[str, Path], locked: Any) -> None:
    """Note that ChartBook wrote the pins of a folder, where the note of its last build has outputs to hold against them.

    Pins that came with a commit somebody else made came with what they
    built from them; those that ``chartbook lock inputs --update`` moved
    here did not (:mod:`chartbook.older`).
    """
    from chartbook import older

    directory = Path(os.path.abspath(directory))
    try:
        path = note_path(directory)
    except ValueError:
        return  # a `[cache]` setting that names no folder: the pins are written, and there is no place for a note
    note = _read(path)
    if note is None or not note.get("made_with"):
        return
    pins = older.pins_digest(_pins_of(directory, locked))
    if note.get("pins_here") != pins:
        with contextlib.suppress(OSError):
            _write(path, {**note, "pins_here": pins}, only=True)


def older_than_the_pins(directory: Union[str, Path], files: Iterable[Union[str, Path]], locked: Any = None) -> set:
    """The pins that hold other values now than when the build began that left *files*, by the IDs of their assets; none where that is not so, or cannot be told.

    ``chartbook lock inputs --update`` moves the pins, and the numbers
    written from the ones before stay on disk until the next build: they
    match what the text says, and are not the numbers of what is pinned.

    :param files: The data files of the project's claims and tables. Where one
        is not as the last build here left it, another build wrote it, a
        colleague's whose commit was pulled say, and nothing is known of
        what that one read.
    :param locked: The lockfile, where it has been read already.
    """
    directory = Path(os.path.abspath(directory))
    note = read(directory)
    if note is None or note.get("state") != "built" or note.get("links") or not isinstance(note.get("pins"), dict):
        return set()
    now = _pins_of(directory, locked)
    moved = {name for name, was in note["pins"].items() if name in now and now[name] != was}
    left = note.get("outputs") if isinstance(note.get("outputs"), dict) else {}
    # Which computer this is, the system may have to be asked: only where there is something to say
    if moved and note.get("machine") == _machine() and all(_is_as_left(Path(file), left.get(_within(directory, Path(file)))) for file in files):
        return moved
    return set()


def source_files(directory: Union[str, Path], built: Optional[dict] = None) -> Optional[dict]:
    """The source files of a pipeline's folder that are on disk, by their paths in it; None where that cannot be asked.

    The one thing git is asked here: a source file is one git tracks, or
    would add (new, and not ignored). What the manifest declares as built
    is not one, whether or not git tracks it. ``chartbook.lock`` is one
    wherever it is there, also in a project that keeps it out of git: it
    says what the build read.

    :param built: The built files (:func:`built_files`), where they are
        at hand.
    """
    from chartbook.lock import LOCK_FILE

    directory = Path(os.path.abspath(directory))
    listed = _listed_by_git(directory, "--cached", "--others", "--exclude-standard")
    if listed is None:
        return None
    if built is None:
        try:
            built = built_files(directory)
        except (OSError, ValueError):
            built = {}
    built_by_case = {k.casefold(): v for k, v in built.items()}
    reviews = _review_files(directory)
    of_a_site = _written_in_sites(directory, listed)
    found = {}
    for name in dict.fromkeys([*listed, LOCK_FILE]):
        path = directory / name
        if name in of_a_site:
            continue  # of a site that ChartBook built, committed to be hosted: each build of it writes it again
        if name in reviews:
            continue  # a review is read by no build: recording one never asks for the build again
        if name == LOCK_FILE:
            if not path.is_file() or _lock_inputs_digest(path) is None:
                continue  # omit lockfile from build note when inputs is absent/empty
            found[name] = path
            continue
        if (
            name in built
            or (name.casefold() in built_by_case and _same_file(path, built_by_case[name.casefold()]))
            or not (path.is_file() or _is_submodule(path))
        ):
            continue  # built, or not there: a file that was removed and not committed, a folder of another repository
        found[name] = path
    return found


def _written_in_sites(directory: Path, listed) -> set:
    """The files that builds of a site wrote in the folders under a pipeline's, by their paths in it.

    Only what a site's own list names (:func:`chartbook.incremental.read_site_list`):
    a person's data in ``docs/`` beside the site is source as any other, and
    so is all of a site with no list, which an earlier version built, and of
    another project's site, which a build may read. The list is looked for on
    disk: git may ignore it where it tracks the site.
    """
    from chartbook.incremental import SITE_LIST, _spelled, read_site_list

    listed = list(listed)
    folders = {parent.as_posix() for one in listed for parent in PurePosixPath(one).parents} - {"."}
    written = set()
    for site in folders:
        whose, its = read_site_list(directory / site) or ("", ())
        if its and _is_this_projects(directory, whose):
            written.update(
                one for one in listed
                if one.startswith(f"{site}/") and (
                    one == f"{site}/{SITE_LIST}" or _spelled(one[len(site) + 1:]) in its
                    # An earlier version's script, by the hash in its name: gone with the build that made the list
                    or (_A_SITES_SCRIPT.fullmatch(one[len(site) + 1:]) and not (directory / one).exists())
                )
            )
    return written


#: The script and styles of a React site, whose names change with the version that built it
_A_SITES_SCRIPT = re.compile(r"assets/index-[\w-]+\.(js|css)")


def _is_this_projects(directory: Path, whose: str) -> bool:
    """Whether a site's list names this project, strictly: two that share a title are two.

    Stricter than what a build of a site asks before it replaces one
    (:func:`chartbook.incremental.why_ask_before_replacing`): taken wrongly
    for this project's, a site that a build read could change unseen. A
    project with an ID, given or from its git remote, is known by it, and
    one with none by the whole of what its lists say.
    """
    from chartbook import tomlfile
    from chartbook.identity import derive_pipeline_id
    from chartbook.incremental import _project_names

    theirs = [name for name in whose.split(" | ") if name]
    try:
        project = tomlfile.read(directory / "chartbook.toml").get("project")
        project = project if isinstance(project, dict) else {}
        given = project.get("id")
        own = given if isinstance(given, str) and given.strip() else derive_pipeline_id(project, directory)
    except (OSError, ValueError, TypeError, AttributeError):
        return False
    if own is given or "/" in own:
        return " ".join(own.split()) in theirs
    return theirs == _project_names(directory)


def _review_files(directory: Path) -> set:
    """The review files of a pipeline, by their paths in its folder; none where its manifest cannot be read.

    Never the manifest or a lockfile, whatever ``[project] reviews`` matches.
    """
    from chartbook import tomlfile
    from chartbook.lock import LOCK_FILE
    from chartbook.reviews import discover_review_files

    try:
        raw = tomlfile.read(directory / "chartbook.toml")
        files = discover_review_files(raw, directory)
    except Exception:  # noqa: BLE001 - a manifest that cannot be read is said by what reads it
        return set()
    names = set()
    for file in files:
        try:
            name = Path(file).resolve().relative_to(directory.resolve()).as_posix()
        except ValueError:
            continue
        if name.endswith(".toml") and name not in ("chartbook.toml", "pyproject.toml", LOCK_FILE):
            names.add(name)
    return names


def _is_submodule(path: Path) -> bool:
    """Whether a path git lists is a submodule's folder: a source of the build, which its commit stands for."""
    return path.is_dir() and (path / ".git").exists()


def _submodule_commit(path: Path) -> str:
    """The commit a submodule's folder has checked out. :raises OSError: Where git cannot say."""
    import subprocess

    from chartbook.identity import _git_environment

    try:
        # Not the caller's GIT_DIR, which a git hook exports: the commit would be the outer repository's
        done = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True, encoding="utf-8", check=False, env=_git_environment(),
        )
    except FileNotFoundError as error:
        raise OSError(str(error)) from None
    if done.returncode != 0 or not done.stdout.strip():
        raise OSError(f"git cannot say which commit {path} has checked out")
    return done.stdout.strip()


def _tracked(directory: Path) -> set:
    return set(_listed_by_git(directory, "--cached") or ())


def _is_another(path: Path, before: dict, since: Optional[int], is_root_lock: bool) -> bool:
    """Whether a source file is not what a note has of it.

    A lockfile whose pins are the same and now name their display files,
    which one of ChartBook 0.8.0 or earlier did not, is the one the build
    read: nothing it read has changed. So is one that has a folder's hash
    and no longer the list of its files. The note has the earlier lockfile's
    digest alone, so the one that is here is put in the earlier form and
    must give that very digest.
    """
    if _as_it_is(path, before, since, is_root_lock=is_root_lock)["hash"] == before.get("hash"):
        return False
    if not is_root_lock or not before.get("hash"):
        return True
    if _lock_inputs_digest(path, companions=False) == before["hash"]:
        return False
    from chartbook.store import StoreError

    try:
        return _lock_inputs_digest(path, companions=False, lists=True) != before["hash"]
    except (OSError, ValueError, StoreError):
        return True  # no store to ask for the lists, or it is away


def _as_it_is(
    path: Path,
    before: Optional[dict] = None,
    since: Optional[int] = None,
    *,
    is_root_lock: bool = False,
) -> dict:
    """A source file's hash, size and time of last change; its hash taken from *before* where neither size nor time has changed since.

    Git's own rule for its index, with git's own exception: a file whose
    time of last change is not earlier than the moment it was hashed
    (*since*, in whole seconds) is hashed again, since a change made in
    that second keeps its time, and may keep its size.
    """
    if _is_submodule(path):
        # A submodule is the commit it has checked out; what it has not committed, `chartbook snapshot` refuses as uncommitted
        return {"hash": f"commit:{_submodule_commit(path)}", "size": 0, "time": 0}
    stat = path.stat()
    if is_root_lock:
        digest = _lock_inputs_digest(path) or ""
        return {
            "hash": digest, "size": stat.st_size, "time": stat.st_mtime_ns,
            "ctime": stat.st_ctime_ns, "inode": stat.st_ino,
        }
    # Its inode and its time of last change of status too, as git's index has them: a copy that keeps
    # the time of last change and the size (cp -p, rsync -a, unzip, a sync) writes a new status time
    # On Windows st_ctime is the time the file was made, and a rewrite in place keeps it and its file ID: nothing there
    # tells such an edit from no change, so each source file is hashed again there
    same = (
        os.name != "nt" and before is not None and before.get("size") == stat.st_size and before.get("time") == stat.st_mtime_ns
        and before.get("ctime") == stat.st_ctime_ns and before.get("inode") == stat.st_ino
        and isinstance(before.get("hash"), str)
        and since is not None and stat.st_mtime_ns // 1_000_000_000 < since
    )
    return {
        "hash": before["hash"] if same else _hash(path), "size": stat.st_size, "time": stat.st_mtime_ns,
        "ctime": stat.st_ctime_ns, "inode": stat.st_ino,
    }


def _read(path: Path) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as file:
            note = jsonfile.load(file)
    except (OSError, ValueError):
        return None
    if not isinstance(note, dict) or note.get("schema") != SCHEMA:
        return None
    # One that does not say whose it is, or in which state, is no note: a file somebody cut short
    said = all(isinstance(note.get(key), str) and note[key] for key in ("state", "token", "folder", "pipeline"))
    return note if said and isinstance(note.get("machine"), str) else None


def _write(path: Path, note: dict, only: bool = False) -> None:
    """Write a note.

    :param only: Whether to leave the other notes alone, where this one was written a moment ago.
    """
    from chartbook.replacing import replace_when_let

    path.parent.mkdir(parents=True, exist_ok=True)
    beside = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(beside, "w", encoding="utf-8", newline="\n") as file:
            jsonfile.dump(note, file, indent=1, sort_keys=True)
        replace_when_let(beside, path)
    finally:
        try:
            os.unlink(beside)
        except OSError:
            pass
    if not only:
        _forget_what_is_gone(path, note.get("folder"))


def _forget_what_is_gone(but: Path, folder: Optional[str]) -> None:
    """Remove the notes that have no use any more: of a folder of this machine's that is gone, and of this very folder under another name.

    A folder is gone where the folder it was in is there and it is not:
    one on a drive that is unplugged, or a share that is not connected, is
    only away, and its note is kept. A note another machine left is that
    machine's to forget (one home may serve several). And where one folder
    was built under two spellings (``demo`` and ``DEMO``, on a disk that
    takes either), the note of the other spelling is an older build of
    this folder, which a snapshot must not be held against.
    """
    try:
        others = [entry for entry in os.scandir(but.parent) if entry.name.endswith(".json") and entry.name != but.name]
    except OSError:
        return
    machine = _machine()
    for entry in others:
        note = _read(Path(entry.path))
        if note is None:
            continue
        try:
            same = folder is not None and os.path.samefile(note["folder"], folder)
        except OSError:
            same = False
        gone = (
            note["machine"] == machine and not os.path.lexists(note["folder"])
            and os.path.isdir(os.path.dirname(note["folder"]) or os.sep)
        )
        if same or gone:
            try:
                os.unlink(entry.path)
            except OSError:
                pass


def _in_the_notes_place(path: Path) -> str:
    """What is where a folder's note belongs and is no note, for the refusal that finds none; empty where nothing is there.

    A note that is cut short, or a folder in its place, reads as no note,
    and so does a folder that was never built: the snapshot that is refused
    for it says which, with the file.
    """
    try:
        if not jsonfile.is_file(path):
            return ""
    except jsonfile.NoFileError as error:
        return f"the note that a run leaves, {path}, {error.said}"
    return f"the note that a run leaves, {path}, cannot be read as one, and the next run writes it anew"


def read(directory: Union[str, Path]) -> Optional[dict]:
    """The note of a pipeline's folder, or None: under the folder's own name, or of the same folder reached by another."""
    note = _read(note_path(directory))
    if note is not None:
        return note
    try:
        others = [entry.path for entry in os.scandir(folder()) if entry.name.endswith(".json")]
    except OSError:
        return None
    for other in others:
        note = _read(Path(other))
        try:
            if note is not None and isinstance(note.get("folder"), str) and os.path.samefile(note["folder"], directory):
                return note
        except OSError:
            continue
    return None


def left(directory: Union[str, Path]) -> Optional[dict]:
    """What the last build of a pipeline's folder left, where it ended well on this machine: each built file by its path in the folder, with its size and its time of last change; None where no note says.

    For telling a costly output that lost some of its files since
    (:func:`chartbook.snapshot.files_gone`). A build that did not end, or
    another machine's, says nothing of what is there now.
    """
    note = read(directory)
    if note is None or note.get("state") != "built" or note.get("machine") != _machine():
        return None
    outputs = note.get("outputs")
    return {name: said for name, said in outputs.items() if isinstance(said, dict)} if isinstance(outputs, dict) else None


def to_be_written(path: Union[str, Path]) -> bool:
    """Whether a command that would leave the file at *path* as it is, because it holds the same bytes, is to write it all the same.

    In a build of the pipeline that holds it (ChartBook is running a
    script, or the pipeline's note says a build began): a build that wrote
    nothing new would leave a linked build's mark on that file
    (:func:`finished`). And where the last build left it older than its data
    (:mod:`chartbook.older`): that it was made again, and came out the same,
    is what is to be known.
    """
    from chartbook.run import RUN_DIR_ENV_VAR

    if os.environ.get(RUN_DIR_ENV_VAR):
        return True
    try:
        here = Path(path).resolve().parent
    except OSError:
        return False
    for directory in (here, *here.parents):
        if (directory / "chartbook.toml").is_file():
            note = read(directory)
            if not isinstance(note, dict):
                return False
            if note.get("state") == "building":
                return True
            from chartbook import older

            return any(os.path.normpath(directory / one.path) == os.path.join(here, os.path.basename(path)) for one in older.found(directory, note))
    return False


def _linked_before(directory: Path, earlier: dict) -> dict:
    """The built files that a build before this one made while it read a link, and none since has made again, each with those links' IDs.

    As the note before says them. And where that note is of a build that
    began with links and did not end, every built file that is there: it
    may have written any of them before it stopped.
    """
    found: dict = {}
    marked = earlier.get("linked_outputs")
    made = earlier.get("made") if isinstance(earlier.get("made"), dict) else {}
    for name, ids in (marked.items() if isinstance(marked, dict) else ()):
        with contextlib.suppress(OSError):
            if name in made and made[name] == _identity(directory / name):
                continue  # it was deleted, and the build after that, which read no link, made it before it failed
        if isinstance(ids, list) and ids:
            found[str(name)] = sorted({str(one) for one in ids})
    ids = earlier.get("links")
    if earlier.get("state") != "built" and isinstance(ids, list) and ids:
        try:
            there = built_files(directory)
        except (OSError, ValueError):
            there = {}
        at_start = earlier.get("at_start") if isinstance(earlier.get("at_start"), dict) else {}
        back = earlier.get("put_back") if isinstance(earlier.get("put_back"), dict) else {}
        for name, path in there.items():
            with contextlib.suppress(OSError):
                now = _identity(path)
                if back.get(name) == now or (TELLS_A_REWRITE and at_start.get(name) == now):
                    continue  # as `chartbook restore` put it back since; or as it was when that build began
            found[name] = sorted({*found.get(name, []), *(str(one) for one in ids)})
    return found


def before_a_restore(directory: Union[str, Path]) -> Optional[set]:
    """The built files a folder has, where a linked build's mark may be on any that is put back; None where there is no such mark to take off."""
    note = read(directory)
    if not isinstance(note, dict) or not (note.get("links") or note.get("linked_outputs")):
        return None
    try:
        return set(built_files(Path(directory)))
    except (OSError, ValueError):
        return None


def after_a_restore(directory: Union[str, Path], had: Optional[set], placed: Iterable[str]) -> None:
    """Take a linked build's mark off each file that ``chartbook restore`` put back: it is a snapshot's, whatever a build left at its path before.

    And forget what the note says of the data and the outputs put back:
    what a chart was made with is not known of another version of it
    (:func:`chartbook.older.without`).

    :param had: What :func:`before_a_restore` gave.
    :param placed: The declared paths of what was put back, a file's, a
        folder's or a glob's: a build that runs meanwhile writes others.
    """
    from fnmatch import fnmatch

    paths = [os.path.normpath(path).replace(os.sep, "/") for path in placed]
    note = read(directory) if paths else None
    if not isinstance(note, dict):
        return
    from chartbook import older

    made = older.without(note.get("made_with"), paths)
    if made != note.get("made_with"):
        note["made_with"] = made
        with contextlib.suppress(OSError):
            _write(note_path(directory), note, only=True)
    if had is None:
        return
    put = {}
    try:
        for name, path in built_files(Path(directory)).items():
            if name not in had and any(name == one or name.startswith(one + "/") or fnmatch(name, one) for one in paths):
                put[name] = _identity(path)
    except (OSError, ValueError):
        return
    if not put:
        return
    marked = note.get("linked_outputs")
    if isinstance(marked, dict):
        note["linked_outputs"] = {name: ids for name, ids in marked.items() if name not in put}
    if note.get("state") != "built":
        note["put_back"] = {**(note.get("put_back") if isinstance(note.get("put_back"), dict) else {}), **put}
    with contextlib.suppress(OSError):
        _write(note_path(directory), note)


#: Whether a file's times and ID tell that it was written again, whatever time it was given: not on Windows, where st_ctime
#: is when it was made, and a rewrite in place that keeps its time leaves nothing changed
TELLS_A_REWRITE = os.name != "nt"


def _identity(path: Path) -> dict:
    """What tells a file from the same path written again: its size, its times and its inode, as git's index has them. A copy that keeps the time of last change (``cp -p``) writes a new status time."""
    stat = path.stat()
    return {"size": stat.st_size, "time": stat.st_mtime_ns, "ctime": stat.st_ctime_ns, "inode": stat.st_ino}


def _made_again(path: Path, stat: os.stat_result, before: Optional[dict], began: int) -> Optional[bool]:
    """Whether a build made a built file again: False where it is surely as the note before has it, True where it surely is not, None where neither can be told.

    As the note before has it: the same size and time of last change, and
    a time earlier than the second this build began in, since a file
    written in that second or later may keep its time and its size (git's
    exception for its index, as :func:`_as_it_is` has it). A file git
    tracks, written again between the two builds by a stash or a checkout,
    is told by its bytes. With no word of it in the note before (a build
    that did not end), one changed since this build began was made by it.

    Where it cannot be told, a file that a linked build may have made is
    taken for its, and one it made is not taken for made again: both lean
    towards refusing a snapshot, which a second build puts right.

    A file that changed before this build began was not made by it,
    whatever made it (the build tool run by hand while a link was still in
    place, a ``touch``): it was made again only where its time is of this
    build. A disk that keeps times by the whole second or two (FAT, exFAT,
    told by a time with no fraction of a second) may give a file written
    just after the start a time just before it, so there the time may be
    up to :data:`COARSEST_TIMES` before the start. Deleting what the linked
    build made and building again always makes it again.
    """
    time = int(stat.st_mtime)
    coarse = stat.st_mtime_ns % 1_000_000_000 == 0
    made_now = time >= began - (COARSEST_TIMES if coarse else 0)
    if not isinstance(before, dict):
        return True if made_now else None
    if before.get("size") == stat.st_size and before.get("time") == time:
        return False if time < began else None
    if isinstance(before.get("hash"), str) and before.get("size") == stat.st_size and time < began:
        try:
            if _hash(path) == before["hash"]:
                return False
        except OSError:
            pass
    return True if made_now else None


#: How many seconds a disk's times of last change may lag a write: two, as FAT and exFAT keep them (:func:`_made_again`).
COARSEST_TIMES = 2


def began(directory: Union[str, Path], pipeline: str, links: tuple = ()) -> Optional[Building]:
    """Note that a pipeline's build begins: hash what it runs on, and replace the note before it with one that says so.

    Called when the run has pinned and the script is about to start, so
    that a run that stops before its script leaves the note as it was.

    :param links: The dependencies the build reads from working folders in
        place of their pins, by the IDs their links are written under
        (:func:`chartbook.links.followed`). They are
        noted, and no snapshot is made of what such a build left.
    :returns: The build, to hand to :func:`finished`; None where the
        folder's source cannot be asked (it is in no git repository, so it
        can have no snapshot either).
    """
    directory = Path(os.path.abspath(directory))
    earlier = read(directory) or {}
    same_machine = earlier.get("machine") == _machine()
    was = earlier.get("source") if same_machine and isinstance(earlier.get("source"), dict) else {}
    hashed_before = earlier.get("hashed_at") if same_machine and isinstance(earlier.get("hashed_at"), int) else None
    moment = _now()
    source = source_files(directory)
    if source is None:
        return None
    building = Building(
        directory, pipeline, uuid.uuid4().hex, moment.strftime("%Y-%m-%dT%H:%M:%SZ"), int(moment.timestamp()),
        before=earlier or None, links=tuple(sorted(links)),
        inherited=_linked_before(directory, earlier),
        outputs_before=earlier["outputs"] if earlier.get("state") == "built" and isinstance(earlier.get("outputs"), dict) else {},
    )
    if building.links or building.inherited:
        with contextlib.suppress(OSError, ValueError):
            for name, path in built_files(directory).items():
                with contextlib.suppress(OSError):
                    building.at_start[name] = _identity(path)
    building.pins = _pins_of(directory)
    if same_machine:
        from chartbook import older

        building.pins_here = str(earlier.get("pins_here") or "")
        if isinstance(earlier.get("made_with"), dict):
            building.made = earlier["made_with"]
            building.since = older.since(directory, building.made)
    from chartbook.lock import LOCK_FILE

    for name, path in sorted(source.items()):
        try:
            building.source[name] = _as_it_is(
                path,
                was.get(name) if isinstance(was.get(name), dict) else None,
                hashed_before,
                is_root_lock=(name == LOCK_FILE),
            )
        except OSError:
            continue  # gone since it was listed: not what the build runs on
    if building.inherited and not building.links:
        building.absent = tuple(sorted(name for name in building.inherited if not os.path.lexists(directory / name)))
    try:
        _write(note_path(directory), _note(building, "building", **({"at_start": building.at_start} if building.links else {})))
    except OSError:
        building.kept = False
    return building


def stopped(building: Building) -> None:
    """Note, when a build's script has ended and before anything else is asked of it, which files that a linked build had made, and that were deleted, it made anew.

    As they are now: one written later by hand, while a link was in place
    again, is not this build's. A build that is killed notes nothing, and
    each stays marked.
    """
    made = {}
    for name in building.absent:
        with contextlib.suppress(OSError):
            made[name] = _identity(building.directory / name)
    if not made or not building.kept:
        return
    path = note_path(building.directory)
    on_disk = _read(path) or {}
    if on_disk.get("state") == "building" and on_disk.get("token") == building.token:
        with contextlib.suppress(OSError):
            _write(path, _note(building, "building", made=made))


def never_started(building: Building) -> None:
    """Put the note back as it was before a build that began and whose script was never started: a run that is refused as it starts its script has built nothing.

    Only where the note is still this run's "a build began".
    """
    if not building.kept:
        return
    path = note_path(building.directory)
    on_disk = _read(path) or {}
    if on_disk.get("state") != "building" or on_disk.get("token") != building.token:
        return
    try:
        if building.before is not None:
            _write(path, building.before)
        else:
            os.unlink(path)
    except OSError:
        pass


def not_as_it_says(building: Building) -> None:
    """Note of a build whose script ended well that the check after it found something wrong, a number typed in a text say: no snapshot is made of it, and it did not fail."""
    if not building.kept:
        return
    path = note_path(building.directory)
    on_disk = _read(path) or {}
    if on_disk.get("state") == "building" and on_disk.get("token") == building.token:
        with contextlib.suppress(OSError):
            _write(path, {**on_disk, "check_failed": True})


def left_no_data(building: Building) -> None:
    """Note of a build that was noted as finished that it did not end well after all: the look at its rows found data that cannot be read.

    ``chartbook run`` failed, and ``chartbook snapshot`` took what it left.
    """
    if not building.kept:
        return
    path = note_path(building.directory)
    on_disk = _read(path) or {}
    if on_disk.get("state") == "built" and on_disk.get("token") == building.token:
        with contextlib.suppress(OSError):
            _write(path, _note(building, "building"), only=True)


def _note(building: Building, state: str, linked_outputs: Optional[dict] = None, **more) -> dict:
    """A note of a build. One that began carries what the note before it said a linked build made, so that a build which does not end loses none of it."""
    marked = building.inherited if linked_outputs is None else linked_outputs
    return {
        "schema": SCHEMA, "state": state, "token": building.token, "folder": str(building.directory),
        "pipeline": building.pipeline, "machine": _machine(), "began_at": building.began_at,
        "hashed_at": building.hashed_at, "source": building.source, "pins": building.pins,
        **({"pins_here": building.pins_here} if building.pins_here else {}), **({"made_with": building.made} if building.made else {}),
        **({"links": list(building.links)} if building.links else {}),
        **({"linked_outputs": marked} if marked else {}), **more,
    }


#: The lockfiles that `uv run` and `pixi run` write where there is none, before they run what they were asked to
ENVIRONMENT_LOCKS = ("uv.lock", "pixi.lock")


def _take_the_environments_lock(building: Building) -> None:
    """Count a ``uv.lock`` or ``pixi.lock`` that the build's own command made as what the build ran on.

    A build of ``uv run doit`` in a new project writes ``uv.lock`` first and
    runs in the environment it names. It is source, to be committed, and
    the snapshot after that is of this build: not one to build again for.
    One that was there and changed as the build ran is a change like any.
    """
    if all(name in building.source for name in ENVIRONMENT_LOCKS):
        return
    source = source_files(building.directory) or {}
    for name in ENVIRONMENT_LOCKS:
        if name in source and name not in building.source:
            with contextlib.suppress(OSError):
                building.source[name] = _as_it_is(source[name])


def finished(building: Building) -> dict:
    """Note what a build left, now that it has ended and every declared file was found; the finished note.

    Written only where the note on disk is still this run's "a build
    began": one that another run has replaced since is that run's.

    :returns: The finished note, kept or not: a run that is to make a
        snapshot itself holds it against this one.
    """
    directory = building.directory
    tracked = _tracked(directory)
    tracked_by_case = {t.casefold(): directory / t for t in tracked}
    outputs = {}
    marked: dict = {}
    from chartbook.run import what_a_build_writes

    building.written = what_a_build_writes(directory)
    for name, path in sorted(_by_path(directory, building.written).items()):
        try:
            stat = path.stat()
            outputs[name] = {"size": stat.st_size, "time": int(stat.st_mtime)}
            again = _made_again(path, stat, building.outputs_before.get(name), building.hashed_at)
            if TELLS_A_REWRITE and (building.links or building.inherited):
                if building.at_start.get(name) == _identity(path):
                    again = False  # not written since this build began, though that was in the second it was written in
                elif again is False:
                    again = None  # written since, or not there then, and given the time it had (cp -p)
            if name in building.absent:
                again = True  # deleted before this build, which made it, whatever time it gave it (shutil.copy2)
            if building.links and again is not False:
                marked[name] = list(building.links)  # made by this build, which read a link; or it may have been
            elif name in building.inherited and again is not True:
                marked[name] = building.inherited[name]  # a linked build's still: this one did not make it again
            if name in tracked or (name.casefold() in tracked_by_case and _same_file(path, tracked_by_case[name.casefold()])):
                # Git writes such a file again, with the same bytes, at a stash, a rebase, a checkout of
                # another branch and back: a time that differs is settled by its hash
                outputs[name]["hash"] = _hash(path)
        except OSError:
            continue
    _take_the_environments_lock(building)
    note = _note(building, "built", linked_outputs=marked, built_at=_now().strftime("%Y-%m-%dT%H:%M:%SZ"), outputs=outputs, rewrote=changed_by_the_build(building))
    if building.kept:
        path = note_path(directory)
        on_disk = _read(path) or {}
        if on_disk.get("state") == "building" and on_disk.get("token") == building.token:
            try:
                _write(path, note)
            except OSError:
                building.kept = False
        else:
            building.kept = False
            building.replaced = on_disk.get("token") not in (None, building.token)
    return note


def made_with(building: Building, note: dict, manifest: Any, checks: Iterable[Any]) -> list:
    """Add to a finished note what each output was made with, once the rows of what was built are known; the outputs that are older than their data.

    :param note: What :func:`finished` gave; it is changed.
    :param checks: What the look at ``chartbook.lock`` found of each output.
    """
    from chartbook import older

    made = older.noted(building, note, manifest, building.written, checks)
    if made == (note.get("made_with") or {}):
        return older.found(building.directory, note)
    note.pop("made_with", None)
    if made:
        note["made_with"] = made
    if building.kept:
        path = note_path(building.directory)
        on_disk = _read(path) or {}
        if on_disk.get("state") == "built" and on_disk.get("token") == building.token:
            with contextlib.suppress(OSError):
                _write(path, note, only=True)
    return older.found(building.directory, note)


def _but_unread(files: dict) -> dict:
    """*files* without those that no build reads, and that a person adds after one because ChartBook says to.

    A snapshot refused for a line that ``.gitignore`` lacks asks for that line, and ``chartbook install
    agents`` and ``install claude-skill --project`` write what coding agents read.
    """
    return {
        name: said for name, said in files.items()
        if name.rpartition("/")[2] not in (".gitignore", "AGENTS.md") and ".claude" not in name.split("/")[:-1]
    }


def changed_by_the_build(building: Building) -> list:
    """The source files a build changed, added or removed as it ran, by their paths in the folder: the snapshot after it would find each one differs."""
    from chartbook.lock import LOCK_FILE

    try:
        source = source_files(building.directory)
    except (OSError, ValueError):
        return []
    if source is None:
        return []
    source, was = _but_unread(source), _but_unread(building.source)
    changed = []
    for name in sorted(source):
        before = was.get(name)
        if not isinstance(before, dict):
            changed.append(f"{name} (new)")
            continue
        try:
            if _is_another(source[name], before, building.hashed_at, is_root_lock=(name == LOCK_FILE)):
                changed.append(name)
        except OSError:
            changed.append(f"{name} (gone)")

    changed += [
        f"{name} (gone)" for name in sorted(was)
        if name not in source and (name == LOCK_FILE or not (building.directory / name).exists())
    ]
    return changed


def _names_of(said: object) -> list:
    """The names a note lists; none where it has no such list."""
    return [name for name in said if isinstance(name, str)] if isinstance(said, list) else []


def _is_nobodys(name: str) -> bool:
    """Whether a file is the computer's or an environment's, which no build reads as its source."""
    parts = name.split("/")
    return ".venv" in parts or "__pycache__" in parts or parts[-1] == ".DS_Store"


def _is_as_left(path: Path, before: object) -> bool:
    """Whether a built file is still the one a build left, by what its note says of it.

    A file git tracks has its hash in the note. That hash is what says it
    is the build's: a checkout writes it again at another time with the
    same bytes, and a rewrite in the same second keeps the time and may
    keep the size. One git does not track has its size and its time, and
    no more.
    """
    if not isinstance(before, dict):
        return False
    try:
        stat = path.stat()
        if isinstance(before.get("hash"), str):
            return before.get("size") == stat.st_size and _hash(path) == before["hash"]
        return before.get("size") == stat.st_size and before.get("time") == int(stat.st_mtime)
    except OSError:
        return False


def _differences(directory: Path, note: dict) -> tuple[list, list]:
    """What differs from a finished note: the source files, and the built files, each as it is said."""
    from chartbook.lock import LOCK_FILE

    built = built_files(directory)
    source = source_files(directory, built)
    if source is None:
        raise NotHeld("unreadable", detail="git could not list the folder's source files")
    was = note.get("source") if isinstance(note.get("source"), dict) else {}
    source, was = _but_unread(source), _but_unread(was)
    since = note.get("hashed_at") if isinstance(note.get("hashed_at"), int) else None
    of_source = []
    for name in sorted(source):
        before = was.get(name)
        if not isinstance(before, dict):
            of_source.append(f"{name} (new)")
            continue
        try:
            if _is_another(source[name], before, since, is_root_lock=(name == LOCK_FILE)):
                of_source.append(name)
        except OSError:
            of_source.append(f"{name} (gone)")

    # What the build itself wrote (a log) is not as it was when the build began, and is no longer held to that
    rewrote = {name.removesuffix(" (new)") for name in _names_of(note.get("rewrote"))}
    # And a site that had no list when the build began, and has one now, is no longer source
    of_a_site = _written_in_sites(directory, was)
    rewrote |= of_a_site
    for name in sorted(was):
        # Only what is gone from disk (or chartbook.lock whose inputs are now empty)
        if name not in source and name not in of_a_site and (name == LOCK_FILE or not ((directory / name).is_file() or _is_submodule(directory / name))):
            of_source.append(f"{name} (gone)")
        elif name not in source and isinstance(was[name], dict) and name not in rewrote and not _is_nobodys(name) and (directory / name).is_file():
            # Ignored by git since the build, which may have read it: it is to be as the build found it
            try:
                if _is_another(directory / name, was[name], since, is_root_lock=False):
                    of_source.append(name)
            except OSError:
                of_source.append(f"{name} (gone)")
    left = note.get("outputs") if isinstance(note.get("outputs"), dict) else {}
    of_outputs = []
    for name in sorted(built):
        before = left.get(name)
        if not isinstance(before, dict):
            of_outputs.append(f"{name} (new)")
            continue
        if not _is_as_left(built[name], before):
            of_outputs.append(name)
    of_outputs += [f"{name} (gone)" for name in sorted(left) if name not in built]
    return of_source, of_outputs


def held(directory: Union[str, Path], note: dict) -> None:
    """Hold a pipeline's folder against a finished note, as a run does with the one it has just written.

    :raises NotHeld: Where the build read a dependency's working folder in
        place of its pin, or left a file that an earlier such build made;
        or the source or the built files differ from it; or an output is
        older than its data.
    """
    refusal = linked(note)
    if refusal is not None:
        # Whether chartbook.links.toml is still there or not: what the build left is not what its pins give
        raise refusal
    of_source, of_outputs = _differences(Path(os.path.abspath(directory)), note)
    if of_source or of_outputs:
        raise NotHeld("differ", of_source, of_outputs)
    from chartbook import older

    left = older.found(directory, note)
    if left:
        raise NotHeld("older", older=tuple(left))


def linked(note: dict) -> Optional[NotHeld]:
    """Why what a finished note's build left is no snapshot's for a link: the build read one, or left built files that an earlier build which read one had made; None otherwise."""
    marked = note.get("linked_outputs")
    marked = {str(name): ids for name, ids in marked.items() if isinstance(ids, list) and ids} if isinstance(marked, dict) else {}
    ids = note.get("links")
    if isinstance(ids, list) and ids:
        return NotHeld("links", outputs=sorted(marked), detail=", ".join(str(one) for one in ids))
    if marked:
        return NotHeld("linked", outputs=sorted(marked), detail=", ".join(sorted({str(one) for ids in marked.values() for one in ids})))
    return None


def check(directory: Union[str, Path], pipeline: str) -> bool:
    """Hold a pipeline's folder against what a run built, before a snapshot of it is made.

    :param pipeline: The pipeline's ID, as its manifest gives it.
    :returns: True where it is what the last build here ran on and left,
        so that its snapshot may say ChartBook ran the build. False for a
        pipeline with no ``build`` script, which is not asked: it commits
        what it declares, and its commit is the whole of it. One whose charts
        are written as text is asked: a run draws them.
    :raises NotHeld: Otherwise, with why.
    :raises OSError: If there is no ``chartbook.toml`` there to read.
    :raises ValueError: If it is not valid TOML.
    """
    from chartbook.manifest import BUILD_SCRIPT, read_scripts
    from chartbook.run import _read_manifest

    directory = Path(os.path.abspath(directory))
    try:
        declared = _read_manifest(directory)
        scripts = read_scripts(declared)
    except ValueError as error:
        # Whether anything builds it cannot be told: not a reason to take its files unasked
        raise NotHeld("unreadable", detail=(str(error).strip().splitlines() or [""])[0].rstrip(".")) from None
    from chartbook.textcharts import names_in

    if BUILD_SCRIPT not in scripts and not names_in(declared):
        tracked = _tracked(directory)
        tracked_by_case = {t.casefold(): directory / t for t in tracked}
        # A file outside the pipeline's folder is not asked of here: the snapshot says of it what is to be said
        loose = sorted(
            name for name, path in built_files(directory).items()
            if name not in tracked
            and not (name.casefold() in tracked_by_case and _same_file(path, tracked_by_case[name.casefold()]))
            and not name.startswith("../")
            and not os.path.isabs(name)
        )
        if loose:
            raise NotHeld("not_committed", outputs=loose)
        return False
    note = read(directory)
    if note is None:
        raise NotHeld("none", detail=_in_the_notes_place(note_path(directory)))
    if note.get("pipeline") != pipeline:
        from chartbook.run import _former_id

        raise NotHeld("another", detail=f"of {note.get('pipeline')}", former=_former_id(directory, pipeline) or "")
    if note.get("machine") != _machine():
        raise NotHeld("another", detail="left by another machine")
    if note.get("state") != "built":
        raise _did_not_end(note)
    held(directory, note)
    return True


def would_hold(directory: Union[str, Path], pipeline: str) -> bool:
    """Whether a snapshot of a pipeline's folder would be made without ``--as-is``: for a list that is to say what to type."""
    try:
        check(directory, pipeline)
    except (NotHeld, OSError, ValueError):
        return False
    return True


def _did_not_end(note: dict) -> NotHeld:
    """Why a build that is not noted as finished is no build to go by: it did not end well, or the check after it found something wrong."""
    return NotHeld("checked" if note.get("check_failed") else "began", detail=str(note.get("began_at") or ""))


def did_not_end(directory: Union[str, Path]) -> str:
    """That the last build here failed or was stopped, in a sentence, for a command that judges the files it left; empty where its script ended well, or none is known of."""
    note = read(Path(os.path.abspath(directory)))
    return not_to_be_shown_as_built(directory) if note is not None and note.get("state") != "built" and not note.get("check_failed") else ""


def not_to_be_shown_as_built(directory: Union[str, Path]) -> str:
    """What ``chartbook snapshot`` would say of the last build here, in a sentence, for a command that shows what it left: where it did not end well, or left an output older than its data. Or that the pins moved after it, as ``chartbook audit`` says. Empty otherwise.

    Nothing is said in a build, whose last step the command may be, nor of
    source or files that changed since, as they do while a page is
    written; nor where there is no note of a build to go by.
    """
    from chartbook import older
    from chartbook.run import RUN_DIR_ENV_VAR

    directory = Path(os.path.abspath(directory))
    note = read(directory)
    if os.environ.get(RUN_DIR_ENV_VAR) or note is None:
        return ""
    if note.get("state") == "built":
        left = older.found(directory, note)
        if not left:
            return _made_before_the_pins(directory, note)
        refusal = NotHeld("older", older=tuple(left))
    else:
        refusal = _did_not_end(note)
    if note.get("machine") != _machine():  # asked last: it starts a program, and most often there is nothing to say
        return ""
    return said_why(refusal, pipeline_of(directory, str(note.get("pipeline") or "")))[0]


def _made_before_the_pins(directory: Path, note: dict) -> str:
    """That the numbers the last build here left are of the data before the pins moved (:func:`chartbook.audit.made_before_the_pins`), in a sentence; empty where they are not."""
    was = note.get("pins")
    if not isinstance(was, dict) or not was or not any(name in was and was[name] != now for name, now in _pins_of(directory).items()):
        return ""  # nothing moved, which is nearly always so: no manifest is read for it
    from chartbook import audit
    from chartbook.manifest import load_manifest

    try:
        older = audit.made_before_the_pins(load_manifest(directory), directory)
    except (OSError, ValueError):
        return ""
    return f"{pipeline_of(directory, str(note.get('pipeline') or ''))}: {audit.made_before_said(older)}" if older else ""


def note_manifest_written(directory: Union[str, Path], before_text: str) -> None:
    """Keep a finished build note valid when ChartBook itself rewrites ``requires_chartbook`` in ``chartbook.toml``."""
    from chartbook.resolve import MANIFEST_NAME

    directory = Path(os.path.abspath(directory))
    path = note_path(directory)
    note = _read(path)
    if note is None:
        try:
            others = [entry.path for entry in os.scandir(folder()) if entry.name.endswith(".json")]
        except OSError:
            return
        for other in others:
            candidate = Path(other)
            found = _read(candidate)
            try:
                if found is not None and isinstance(found.get("folder"), str) and os.path.samefile(found["folder"], directory):
                    path = candidate
                    note = found
                    break
            except OSError:
                continue
    if note is None or note.get("state") != "built" or note.get("machine") != _machine():
        return
    source = note.get("source")
    if not isinstance(source, dict) or not isinstance(source.get(MANIFEST_NAME), dict):
        return
    before_hash = hashlib.sha256(before_text.encode("utf-8")).hexdigest()
    if source[MANIFEST_NAME].get("hash") != before_hash:
        return
    try:
        manifest_path = directory / MANIFEST_NAME
        stat = manifest_path.stat()
        source[MANIFEST_NAME] = {"hash": _hash(manifest_path), "size": stat.st_size, "time": stat.st_mtime_ns}
        _write(path, note)
    except OSError:
        pass


def _named(files: tuple) -> str:
    shown = ", ".join(files[:MOST_NAMED])
    return shown + (f", and {len(files) - MOST_NAMED} more" if len(files) > MOST_NAMED else "")


def id_changed_said(former: str, pipeline: str) -> str:
    """Of a pipeline whose git remote or folder gave it another ID since its last build: which, why, and how to keep the one it had.

    For the run that builds it under the new one, and for a snapshot typed before that run.
    """
    return (
        f"this pipeline was {former} at its last build, and is {pipeline} now, which is another one to a store and a "
        f"catalog. Its ID comes from git's `origin` address, or the folder's name. To keep the one it had, unless this is a "
        f"new project that began as a copy of {former}, write id = \"{former}\" under [project] in chartbook.toml."
    )


def _when(text: str) -> str:
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return text


def linked_said(refusal: NotHeld, here: str = "") -> tuple[str, str]:
    """Of a build that is no snapshot's for a link (:func:`linked`): what is wrong, with no full stop, and what to do, up to the snapshot.

    For the refusal of a snapshot (:func:`said`) and for the last lines of
    the run that left such a build. No ``--as-is`` is offered: the files
    would be labelled with pins the build did not read.

    The way to have a file made again is to delete it: ``chartbook run``
    has no option that makes a pipeline's own build start over, and a
    build tool that makes only what is out of date (doit, make) makes
    again what is not there.
    """
    by = f"by chartbook.links.toml ({refusal.detail})" if refusal.detail else "by chartbook.links.toml"
    again = f"build again: `chartbook run{here}`"
    if refusal.why == "links":
        first = (
            f" Where the build makes only what is out of date (doit, make), first delete what this build made, "
            f"which such a build would leave as it is: {_named(refusal.outputs)}."
            if refusal.outputs else ""
        )
        return (
            f"read working files in place of pins, {by}, so what it left is not what chartbook.lock says it read",
            f"Delete chartbook.links.toml if it is still there, run `chartbook lock inputs --update{here}`, and {again}.{first}",
        )
    return (
        f"these were made by a build that read working files in place of pins, {by}, and no build since has made "
        f"them again: {_named(refusal.outputs)}",
        f"Delete them, and {again}. A build that makes only what is out of date (doit, make) leaves what is there "
        f"as it is, and makes again what is not.",
    )


def said(refusal: NotHeld, pipeline: str, here: str = "", with_options: str = "") -> list[str]:
    """A refusal as a command prints it: what is wrong, and what to do.

    ``--as-is`` is offered with what must be true for it: the files were
    built from this commit another way, where no note here says how they
    were, or what changed in the source does not bear on them. It is not
    offered where a built file differs from what the build left, or the
    build did not end: it could label them with a commit that did not make
    them, so the one thing to do is to build again.

    :param here: `` --project-dir FOLDER`` for a pipeline that is not in
        the folder the command was typed in, quoted for the shell; else
        empty.
    :param with_options: The other options that were typed, to be typed
        again with ``--as-is`` (`` --store mine``).
    """
    why = said_why(refusal, pipeline, here)
    run, as_is = f"chartbook run{here}", f"chartbook snapshot {AS_IS}{with_options}{here}"
    by_hand = ["If you built its files from this commit another way:", f"  {as_is}"]
    if refusal.why == "unreadable":
        return [*why, "Put that right, then:", f"  {run}", *by_hand]
    if refusal.why == "not_committed":
        return [*why, "Commit them. Or, to take what is on disk as it is:", f"  {as_is}"]
    if refusal.why == "none" and not refusal.detail:
        # A build before the folder was in git leaves no note (began): that it was not built at all would be untrue
        why = [why[0].removesuffix(".") + " since it was put in git."]
    if refusal.why in ("none", "another"):
        return [*why, "To build it, which takes a moment where nothing is left to do:", f"  {run}", *by_hand]
    if refusal.why in ("links", "linked"):
        return [*why, f"{linked_said(refusal, here)[1]} Then snapshot."]
    if refusal.why == "began":
        return [*why, "To build again:", f"  {run}"]
    if refusal.why == "checked":
        return [*why, "To see what is wrong:", f"  {run} --check", "Once that is right:", f"  {run}"]
    if refusal.why == "older":
        from chartbook import older

        return [*why, *older.to_do(refusal.older, here), "To take what is on disk as it is:", f"  {as_is}"]
    no_matter = [] if refusal.outputs else ["If that change does not bear on what was built (a README, say):", f"  {as_is}"]
    return [*why, "To build again what your build finds out of date:", f"  {run}", *no_matter]


def said_why(refusal: NotHeld, pipeline: str, here: str = "") -> list[str]:
    """What is wrong, of :func:`said`: a sentence, or two where both the source and what was built differ."""
    if refusal.why == "unreadable":
        return [f"{pipeline}: whether a run built its files cannot be told: {refusal.detail}."]
    if refusal.why == "not_committed":
        return [f"{pipeline} has no `build` script, and declares files that are not committed: {_named(refusal.outputs)}."]
    if refusal.why == "none":
        if refusal.detail:
            return [f"{pipeline}: whether `chartbook run` built it here cannot be told: {refusal.detail}."]
        return [f"{pipeline} has not been built by `chartbook run` here."]
    if refusal.why == "another" and refusal.former:
        return [id_changed_said(refusal.former, pipeline)]
    if refusal.why == "another":
        return [f"{pipeline} has not been built by `chartbook run` here: the note of a build of this folder is {refusal.detail}."]
    if refusal.why in ("links", "linked"):
        return [f"{pipeline}: {'its last build here ' if refusal.why == 'links' else ''}{linked_said(refusal, here)[0]}."]
    began_at = f" (it began {_when(refusal.detail)})" if refusal.detail else ""
    if refusal.why == "checked":
        return [f"{pipeline}: its last build here ended, and the check after it found something wrong{began_at}."]
    if refusal.why == "began":
        return [f"{pipeline}: its last build here failed, was stopped, or is still running{began_at}."]
    if refusal.why == "older":
        from chartbook import older

        first, *rest = older.said(refusal.older)
        return [f"{pipeline}: {first}", *rest]
    lines = []
    if refusal.source:
        lines.append(f"{pipeline}: these differ from what it was built from: {_named(refusal.source)}.")
    if refusal.outputs:
        lines.append(f"{'And' if lines else pipeline + ':'} these are not as its build left them: {_named(refusal.outputs)}.")
    return lines


def let_through(refusal: NotHeld, pipeline: str) -> list[str]:
    """What a snapshot made with ``--as-is`` records of what it was let past: the words of the refusal, without the pipeline's ID before them.

    A catalog shows them to whoever reads it, so what is a path of this
    computer (where its notes are) or the parser's own words is left out,
    and a command in them is no command to type there: it has no backticks.
    """
    if refusal.why == "unreadable":
        return ["whether a run built its files could not be told."]
    if refusal.why == "none":
        refusal = NotHeld("none")
    elif refusal.former:
        refusal = NotHeld("another", detail=f"of {refusal.former}")  # which it was, and not how to keep that ID
    return [line.removeprefix(f"{pipeline}: ").replace("`", "") for line in said_why(refusal, pipeline)]
