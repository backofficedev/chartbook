"""Versions of a catalog's pipelines: a snapshot in the store rendered as its own site.

A catalog reads stores, and shows each pipeline as its newest snapshot
records it: that is what the catalog's own pages are made from
(:mod:`chartbook.hubs`). It lists every snapshot of every pipeline, each a
version its owner declared ready, and renders a site of its own for the
ones a reader is led to (:func:`wanted`): each pipeline's newest, any that
a pipeline of the catalog pins or a model was trained from, and any that a
git tag names. ``chartbook catalog build --all-versions`` renders one for
every snapshot. A snapshot holds what its site needs
(:func:`chartbook.snapshot.materialize`), so each is laid out from the
store alone and built as the pipeline's own site, in a process of its own,
with the site tool its manifest names.

**Whose files these are.** A store may be one a team shares, and anyone who
can write it can put a snapshot in it. So a version's build runs as a build
of files that are not the user's own (:func:`chartbook.config.untrusted_source`):
templates in Jinja's sandbox and none from the project, only pages and
pictures from its site folder, no page taking in a file from outside the
site, never a notebook run, and a time limit. Every name in a record that
becomes a folder is checked first (:func:`version_name`, :func:`slug`).

A snapshot never changes, so its site is built once and kept on this
machine, under ``versions/<hash>/`` in the cache
(:func:`chartbook.config.get_cache_path`). The folder's name is a short hash
of the pipeline and the version, because on Windows a path of 260
characters or more is refused, and a site is deep enough already. Its
marker of done says ChartBook's version and a fingerprint of its code, so
that a change to ChartBook builds it again. A catalog build copies it into
the site at :func:`site_path`. One that cannot
be built gets a page that says why, so that a link to it never leads
nowhere. The versions are separate sites, so the catalog's search finds the
catalog's own pages only. Each page of a version's site, as it is copied
into a catalog's, is given a line at its top that leads back to the
catalog's page of the same thing (:func:`_lead_back`).
"""

from __future__ import annotations

import functools
import hashlib
import html
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Optional

from chartbook import jsonfile, looking

if TYPE_CHECKING:
    from chartbook.store import Store

#: The folder of a catalog's site that holds the versions' sites.
VERSIONS_DIR = "versions"
#: The file a kept site is finished with; its text is why it could not be built, or nothing.
_DONE = ".chartbook-version-site"
#: How long a version's build may take, in seconds, before it is stopped and said.
BUILD_TIMEOUT = 600
#: A staging folder older than this, in seconds, was left by a build that stopped; it is cleared.
_ABANDONED = 3600
#: The longest path in a version's site, past its folder: Sphinx's ``_static/mystnb.<sha256>.css``.
_LONGEST_IN_A_SITE = "site/_static/mystnb." + "0" * 64 + ".css"
_NAME = re.compile(r"^[0-9a-f]{7}-[0-9]{8}T[0-9]{6}(\.[0-9]{1,9})?Z\Z")
#: How long the name of a version's folder in the cache is: hex digits of a hash.
_KEPT_NAME_LENGTH = 12
_COMMIT = re.compile(r"^[0-9a-f]{40}\Z")
_MADE_AT = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,9})?Z\Z")


def version_name(commit: str, made_at: str) -> str:
    """The name of a version's folder: the commit's start and when the snapshot was made, to the second.

    ``4f2a91c-20261013T182205Z``. One commit may have several snapshots, a
    pull script having brought other data; the time tells them apart. To
    the second, as the store names a snapshot's folder: a snapshot takes
    longer than that to make.

    :raises ValueError: If the commit is not a full commit hash or the time
        is not one a snapshot writes: a record written to mislead, whose
        values would otherwise become folder names.
    """
    if not isinstance(commit, str) or not _COMMIT.match(commit):
        raise ValueError(f"{commit!r} is not a full commit hash")
    if not isinstance(made_at, str) or not _MADE_AT.match(made_at):
        raise ValueError(f"{made_at!r} is not a time as a snapshot writes one")
    name = f"{commit[:7]}-{made_at[:19].replace('-', '').replace(':', '')}Z"
    if not _NAME.match(name):
        raise ValueError(f"{name!r} is not a version's name")
    return name


def name_of(taken, siblings: Iterable = ()) -> str:
    """The name of a snapshot's version: its commit's start and when it was made, to the second.

    By the snapshot's own record, so a copy of it in another store, whose
    folder there may be named a second later, has the same name. Of two
    snapshots of one commit made in the same second, the later carries the
    fraction of its second too: ``4f2a91c-20261013T182205.918204Z``.

    :param siblings: The other snapshots the name must differ from: every
        snapshot the catalog reads, of any pipeline.
    :raises ValueError: As :func:`version_name`.
    """
    name = version_name(taken.commit, taken.made_at)
    if any(
        other.pipeline == taken.pipeline and other.commit[:7] == taken.commit[:7]
        and isinstance(other.made_at, str) and other.made_at[:19] == taken.made_at[:19]
        and _fraction(other.made_at) < _fraction(taken.made_at)
        for other in siblings
    ):
        name = f"{taken.commit[:7]}-{taken.made_at.replace('-', '').replace(':', '')}"
        if not _NAME.match(name):
            raise ValueError(f"{name!r} is not a version's name")
    return name


def _fraction(made_at: str) -> int:
    """The fraction of its second a snapshot was made at, in nanoseconds: ``…05Z`` is 0, ``…05.5Z`` 500000000."""
    digits = made_at[20:-1] if made_at[19:20] == "." else ""
    return int(digits.ljust(9, "0")) if digits.isdigit() else 0


def slug(pipeline_id: str) -> str:
    """A pipeline's ID as one folder name, as the writers write it.

    :raises ValueError: If a part of the ID is ``.`` or ``..``, or has a
        character a folder name should not, so that it would not name one
        folder of its own.
    """
    from chartbook.identity import validate_pipeline_id

    try:
        validate_pipeline_id(str(pipeline_id))
    except ValueError:
        raise ValueError(f"{pipeline_id!r} is not a pipeline ID, and names no folder") from None
    return "--".join(str(pipeline_id).split("/"))


def site_path(pipeline_id: str, name: str) -> str:
    """Where a version's site is in a catalog's site: ``versions/<pipeline>/<version>``."""
    if not _NAME.match(name):
        raise ValueError(f"{name!r} is not a version's name")
    return f"{VERSIONS_DIR}/{slug(pipeline_id)}/{name}"


@dataclass(frozen=True)
class Rendered:
    """A version's site on this machine.

    Attributes:
        folder: The site's folder, with an ``index.html``.
        built: True if it is the version's site; False if it is the page
            that says why the site could not be built.
        why: Why not, in one line; empty when built.
        now: True if this call built it; False if it was kept from before.
        said: What its build said of the snapshot's own manifest, a line
            each: what is built as it was before a manifest was refused
            for it (:data:`chartbook.manifest.OF_A_STORED_VERSION`).
            Only for a site built by this call.
    """

    folder: Path
    built: bool
    why: str = ""
    now: bool = False
    said: tuple = ()


@dataclass(frozen=True)
class Behind:
    """How far a catalog's site is behind its stores (:func:`behind`).

    Attributes:
        built: Whether the catalog has a site at all.
        missing: How many snapshots its stores have that the site does not show.
        gone: How many snapshots the site shows that the catalog no longer
            lists: cleared from its stores, or of a pipeline it has since
            been told not to show.
        unknown: Why it cannot be told whether a built site is behind,
            where it cannot: a store that is not there now, a record that
            cannot be read, an ID two repositories claim. ``missing`` and
            ``gone`` then say nothing, and it is not behind as far as
            anyone can ask: a build now could take pages out of the site
            for what is only away.
    """

    built: bool
    missing: int = 0
    gone: int = 0
    unknown: str = ""

    def __bool__(self) -> bool:
        return not self.built or (not self.unknown and bool(self.missing or self.gone))

    def said(self) -> str:
        """It in a sentence, for the person about to open the site; empty where the site shows what the stores have, or that cannot be told."""
        if not self.built:
            return "The catalog's site has not been built yet."
        if self.unknown:
            return ""

        def counted(count: int) -> str:
            return "1 snapshot" if count == 1 else f"{count} snapshots"

        if self.missing and self.gone:
            there = "is" if self.missing == 1 else "are"
            return (
                f"The catalog's site is behind your stores: {counted(self.missing)} {there} not in it yet, and "
                f"{self.gone} it shows {'is' if self.gone == 1 else 'are'} no longer in the catalog."
            )
        if self.missing:
            return f"The catalog's site is behind your stores: {counted(self.missing)} {'is' if self.missing == 1 else 'are'} not in it yet."
        if self.gone:
            return (
                f"The catalog's site is behind your stores: {counted(self.gone)} it shows "
                f"{'is' if self.gone == 1 else 'are'} no longer in the catalog."
            )
        return ""


def behind(catalog: Path) -> Behind:
    """How far the site of a catalog is behind its stores, worked out now.

    The snapshots the site was built from, which the ``index.json`` beside
    it lists, are compared with those in the catalog's stores, as its
    build would list them. Nothing is kept between a snapshot and this: a mark
    left by the command that makes one would miss a snapshot that arrived through a
    synced folder from another machine, and one that ``store gc`` cleared
    there.

    Where a snapshot the site shows is not in the stores now and that may
    be for a store that is away, a record that cannot be read, or an ID
    its build would refuse, it is not called gone: ``unknown`` says why,
    and nobody is asked to build a site that would then lose its pages.

    The site shows snapshots. Work that is not committed is on a
    pipeline's own site, and is not looked at here. A snapshot that was
    not all in the store when the site was built has a page that says so,
    and is not counted again: `chartbook catalog build` makes its pages
    once it has all arrived.

    :param catalog: The catalog's ``catalog.toml``.
    :raises ValueError: If the catalog cannot be read.
    :raises OSError: If the catalog or a store cannot be read.
    :raises chartbook.store.StoreError: If a store cannot be read.
    """

    from chartbook import index, snapshot, tomlfile
    from chartbook.hubs import said_which, selected_snapshots
    from chartbook.multi_store import Stores
    from chartbook.store import FolderStore

    catalog = Path(catalog)
    site = catalog.parent / "docs"
    built = (site / "index.html").is_file()
    raw = tomlfile.read(catalog)
    notes = raw.get("pipelines") if isinstance(raw.get("pipelines"), dict) else {}
    stores = Stores.configured(catalog)
    found, unreadable = snapshot.readable_snapshots(stores)
    # A store that is not there now: one that could not be reached, and a folder that is not on this
    # machine at this moment (a drive that is away), which reads as a store with nothing in it
    away = [
        entry for entry in stores.entries
        if not entry.reachable or (isinstance(entry.store, FolderStore) and not looking.is_dir(entry.store.root))
    ]
    refused = ""
    now = set()
    for pipeline in sorted({taken.pipeline for taken in found}):
        note = notes.get(pipeline) if isinstance(notes.get(pipeline), dict) else {}
        if note.get("disabled"):
            continue  # not shown, by the catalog's own word
        try:
            chosen = selected_snapshots(found, pipeline, **said_which(note), complete=not away and not unreadable)
        except ValueError as error:
            # Several repositories claim it: its build stops and says so, until the catalog is told which
            refused = refused or str(error).strip().splitlines()[0].rstrip(".")
            continue
        # Each has a commit and a time a page can be named by: a record that has not is not read at all
        now.update((pipeline, taken.commit, taken.made_at) for taken in chosen)
    shown = set()
    index_read = True
    if built:
        try:
            document = jsonfile.loads((site / index.INDEX_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            document = {}  # a site with no index beside it shows no snapshot that can be told
            index_read = False
        records = document.get("records") if isinstance(document, dict) else None
        for record in records if isinstance(records, list) else []:
            if not isinstance(record, dict) or record.get("kind") != "Pipeline" or not isinstance(record.get("id"), str):
                continue
            listed = record.get("snapshots")
            for entry in listed if isinstance(listed, list) else []:
                if isinstance(entry, dict) and isinstance(entry.get("commit"), str) and isinstance(entry.get("made_at"), str):
                    shown.add((record["id"], entry["commit"], entry["made_at"]))
    unknown = ""
    if built and refused:
        unknown = refused
    elif built and (shown - now or not index_read) and away:
        named = ", ".join(str(entry.store) for entry in away)
        unknown = f"the store at {named} cannot be reached" if len(away) == 1 else f"stores cannot be reached ({named})"
    elif built and (shown - now or not index_read) and unreadable:
        unknown = (
            "1 snapshot's record in the stores cannot be read now" if len(unreadable) == 1
            else f"{len(unreadable)} snapshots' records in the stores cannot be read now"
        )
    return Behind(built, len(now - shown), len(shown - now), unknown)


@functools.lru_cache(maxsize=None)
def fingerprint() -> str:
    """ChartBook's version and a fingerprint of its code: what a kept site was built with.

    From the names, sizes and times of the package's files, so a change to
    ChartBook (an upgrade, or an edit to an install from source) builds the
    versions again, and an unchanged one never does.
    """
    from chartbook import __about__

    package = Path(__file__).parent
    digest = hashlib.sha256()
    for file in sorted(package.rglob("*")):
        if file.is_file() and "__pycache__" not in file.parts and file.suffix != ".pyc":
            stat = file.stat()
            digest.update(f"{file.relative_to(package).as_posix()}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode())
    return f"{__about__.__version__}-{digest.hexdigest()[:12]}"


def _kept(taken) -> Path:
    """Where a version's site is kept on this machine: ``versions/<hash>`` in the cache, of the pipeline, commit and time made.

    :raises ValueError: As :func:`version_name`.
    """
    from chartbook.config import get_cache_path

    version_name(taken.commit, taken.made_at)  # a record written to mislead names no folder
    digest = hashlib.sha256(f"{slug(taken.pipeline)}/{taken.commit}/{taken.made_at}".encode()).hexdigest()
    return get_cache_path() / VERSIONS_DIR / digest[:_KEPT_NAME_LENGTH]


def _kept_by_04(taken) -> Path:
    """Where ChartBook 0.4 kept a version's site: ``versions/<pipeline>/<version, to the microsecond>``."""
    from chartbook.config import get_cache_path

    name = f"{taken.commit[:7]}-{taken.made_at.replace('-', '').replace(':', '')}"
    return get_cache_path() / VERSIONS_DIR / slug(taken.pipeline) / name


def _built_with(show_reviews: bool = True, chart_colors: Optional[str] = None) -> str:
    """What a kept site is built with: this ChartBook (:func:`fingerprint`) and the look the settings give.

    A change of either builds the versions again: a catalog's snapshot sites look as its own pages do.
    """
    from chartbook.config import get_site_look

    look, colors = get_site_look(), _colors_of(chart_colors)
    return f"{fingerprint()} {look['writer']}/{look['theme']}/{look['accent_color']}" + ("" if show_reviews else " no-reviews") + (f" charts={colors}" if colors else "")


def _colors_of(chart_colors: Optional[str]) -> str:
    """The colours of the charts of a catalog's snapshots: the catalog's, or where it was not said, those of the settings (:func:`chartbook.chartstyle.in_words`)."""
    from chartbook import chartstyle
    from chartbook.config import get_site_chart_style

    return chart_colors if chart_colors is not None else chartstyle.in_words(chartstyle.read_style(get_site_chart_style()))


def _why_done(kept: Path, show_reviews: bool = True, chart_colors: Optional[str] = None) -> str | None:
    """Why a kept site could not be built (empty if it was); None if it is not finished, or another ChartBook built it, or in another look."""
    try:
        built_with, _, why = (kept / _DONE).read_text(encoding="utf-8").partition("\n")
    except OSError:
        return None
    return why.strip() if built_with.strip() == _built_with(show_reviews, chart_colors) else None


def render(taken, store: Optional[Store] = None, timeout: float = BUILD_TIMEOUT, show_reviews: bool = True, chart_colors: Optional[str] = None) -> Rendered:
    """A snapshot's site: kept from an earlier build, or built now from the store alone.

    :param taken: A :class:`chartbook.snapshot.Snapshot`.
    :param show_reviews: Whether its pages show the reviews it holds: not where the pipeline says so
        now, whatever it said at the snapshot.
    :raises ValueError: If the snapshot's record names no folder of its own
        (:func:`version_name`, :func:`slug`).
    """
    from chartbook import snapshot as snapshots
    from chartbook.config import (
        PUBLISHED_ONLY_ENV_VAR,
        SITE_ENV_VARS,
        STORED_VERSION_ENV_VAR,
        UNTRUSTED_ENV_VAR,
        site_look_environment,
    )

    kept = _kept(taken)
    why = _why_done(kept, show_reviews, chart_colors)
    if why is not None:
        return Rendered(kept / "site", built=not why, why=why)

    kept.parent.mkdir(parents=True, exist_ok=True)
    _clear_abandoned(kept.parent)
    # Shorter than the kept folder's name: on Windows a path of 260 characters or more is refused, and
    # Sphinx's own files are 80 deep in a site (#136)
    staging = kept.parent / f".{uuid.uuid4().hex[:8]}"
    why = ""
    said: tuple = ()
    again = False  # a failure that a later build may not meet: not kept as done
    longest = kept.joinpath(*_LONGEST_IN_A_SITE.split("/"))
    from chartbook.store import default_store, too_long

    if too_long(longest) is not None:
        why = (
            f"its site's paths, under {kept.parent}, would be {len(str(longest))} characters long, and Windows refuses "
            f"260 or more where long paths are not turned on: turn them on (LongPathsEnabled), or set [cache] path "
            f"in ~/.chartbook/settings.toml to a shorter folder, such as C:\\cb"
        )
        shutil.rmtree(kept, ignore_errors=True)  # not finished, or another ChartBook's
        _placeholder(kept / "site", taken, why)  # with no mark of done: tried again once the paths fit
        return Rendered(kept / "site", built=False, why=why, now=True)
    try:
        with tempfile.TemporaryDirectory(prefix="chartbook-version-") as scratch:
            # Named as the pipeline is, for a manifest whose ID comes from its
            # folder; the version file says it all the same
            folder = Path(scratch) / slug(taken.pipeline).split("--")[-1]
            try:
                # Its documents, charts, notebooks and notes; the data is shown from the snapshot's index
                store = store if store is not None else default_store()
                with store.reading():  # it asks the store for each asset
                    laid = snapshots.materialize(taken, folder, store, data=False, published_only=True)
            except snapshots.StoreNotReadyError as error:
                # Not all in the store yet, a sync not finished perhaps: tried again next time
                why = f"it is not all in the store yet: {_one_line(error)}"
                again = True
            except Exception as error:  # noqa: BLE001 - a version that cannot be laid out is said, not fatal
                why = f"it could not be laid out from the store: {_one_line(error)}"
            else:
                from chartbook.build_docs import python_module as _python_module
                from chartbook.errors import WHY_ENV_VAR

                told = Path(scratch) / "why.txt"  # the build writes there why it stopped

                try:
                    result = subprocess.run(
                        [*_python_module("chartbook.cli"), "docs", "build", str(staging / "site"), "-f"],
                        cwd=laid.folder,
                        capture_output=True,
                        text=True,
                        timeout=timeout,
                        # The look is the builder's, as every site of the catalog's is: its settings, said to
                        # the build, whose own manifest's lines of a look (an old snapshot's) are passed over
                        env={
                            **_without_credentials(os.environ),
                            **site_look_environment(),
                            SITE_ENV_VARS["show_reviews"]: "true" if show_reviews else "false",
                            SITE_ENV_VARS["chart_style"]: _colors_of(chart_colors),
                            UNTRUSTED_ENV_VAR: "1",
                            STORED_VERSION_ENV_VAR: "1",
                            PUBLISHED_ONLY_ENV_VAR: "1",
                            WHY_ENV_VAR: str(told),
                        },
                        encoding="utf-8", errors="replace"
                    )
                except subprocess.TimeoutExpired:
                    why = f"its site took longer than {int(timeout)} seconds to build and was stopped"
                    again = True  # a machine that slept, or was busy
                else:
                    from chartbook.manifest import OF_A_STORED_VERSION

                    # What the build said of a manifest nobody can change now: once each, for the catalog's build to repeat
                    said = tuple(dict.fromkeys(
                        line[line.index(OF_A_STORED_VERSION):].strip()
                        for line in (result.stderr or "").splitlines() if OF_A_STORED_VERSION in line
                    ))
                    if result.returncode != 0 or not (staging / "site" / "index.html").is_file():
                        why = f"its site could not be built: {_why_the_build_stopped(told, result.stderr or result.stdout, laid.folder)}"
        if why:
            shutil.rmtree(staging / "site", ignore_errors=True)
            _placeholder(staging / "site", taken, why)
        if not again:
            (staging / _DONE).write_text(f"{_built_with(show_reviews, chart_colors)}\n{why}\n", encoding="utf-8", newline="\n")
        if kept.is_dir() and _why_done(kept, show_reviews, chart_colors) is None:
            # The placeholder of a build that is to be tried again, or what another ChartBook built: this replaces it
            shutil.rmtree(kept, ignore_errors=True)
        try:
            # A virus scanner reading the files just built may hold one for a moment, and Windows refuses the rename
            from chartbook.replacing import rename_when_let

            rename_when_let(staging, kept)
        except OSError as error:
            done = _why_done(kept, show_reviews, chart_colors)
            if done is None:
                # Not kept, by this build or another: said, and built again next time
                why = f"its site was built and could not be kept: {_one_line(error)}"
                _placeholder(kept / "site", taken, why)
                return Rendered(kept / "site", built=False, why=why, now=True)
            why = done  # another build kept it first; theirs is as good as this one
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _forget_04s(taken)
    return Rendered(kept / "site", built=not why, why=why, now=True, said=said if not why else ())


def forget(taken) -> bool:
    """Clear the sites kept on this machine of a snapshot that is gone; True if there were any.

    ``store gc`` calls this for each snapshot it removes, so the cache holds
    no site of a version no catalog will show again.
    """
    try:
        folder = _kept(taken)
    except ValueError:
        return False
    # A cache that cannot be read (a folder not open to this user) is only a copy of a site, not the store's
    # removal, which is done: gc said "Nothing was removed." of a snapshot it had moved. Each part on its own,
    # so an unreadable folder of 0.4's leaves this one's site to be cleared
    try:
        old = _forget_04s(taken)
    except OSError:
        old = False
    try:
        if not folder.is_dir():
            return old
    except OSError:
        return old
    shutil.rmtree(folder, ignore_errors=True)
    return True


def _forget_04s(taken) -> bool:
    """Clear the site ChartBook 0.4 kept of a version, where 0.4 kept it; True if there was one.

    A file a 0.4 process has open now stays (Windows refuses to remove an
    open file); the rest goes, and 0.4 builds it again if it needs it.
    """
    try:
        folder = _kept_by_04(taken)
    except ValueError:
        return False
    if not folder.is_dir():
        return False
    shutil.rmtree(folder, ignore_errors=True)
    try:
        folder.parent.rmdir()  # the pipeline's folder, if this was its last version
    except OSError:
        pass
    return True


def _clear_abandoned(folder: Path) -> None:
    """Clear staging folders a build left when it was stopped."""
    now = time.time()
    for entry in folder.iterdir():
        try:
            if entry.name.startswith(".") and entry.is_dir() and now - entry.stat().st_mtime > _ABANDONED:
                shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            pass


def _one_line(error: BaseException) -> str:
    said = str(error).strip()
    return said.splitlines()[0] if said else type(error).__name__


def _why_the_build_stopped(told: Path, output: str, folder: Path) -> str:
    """Why a version's build stopped, in one line.

    An error that names a file or a field of the manifest writes that line
    itself, to the file *told* (:data:`chartbook.errors.WHY_ENV_VAR`). Of any
    other, it is the first line of what was printed for a person: its last
    is a hint, which says nothing of what is wrong. A file is named as the
    snapshot's own: the folder it was laid out in for the build is a
    temporary one, gone by now.
    """
    try:
        said = told.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        said = ""
    if not said:
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        errors = [line[len("Error:"):].strip() for line in lines if line.startswith("Error:")]
        said = (errors or lines or [""])[-1].rstrip(".") or "the build failed"
    # Its own folder, wherever it was laid out, is "its": resolved or as given (macOS names /var two ways)
    for spelling in {str(folder), os.path.realpath(folder)}:
        said = said.replace(spelling + os.sep, "its ").replace(spelling, "its folder")
    return said


def _placeholder(folder: Path, taken, why: str) -> None:
    """The page a version that could not be built gets, so that a link to it says why."""
    folder.mkdir(parents=True, exist_ok=True)
    title = f"{taken.pipeline} at {taken.commit[:7]}"
    # Said once: the reason of a build that stopped begins with the words the page opens with
    why = why.removeprefix("its site could not be built: ")
    (folder / "index.html").write_text(
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title></head><body>"
        f"<h1>{html.escape(title)}</h1>"
        f"<p>The snapshot made {html.escape(taken.made_at[:16].replace('T', ' '))} UTC is in the store, "
        f"and its site could not be built: {html.escape(why)}.</p></body></html>\n",
        encoding="utf-8", newline="\n"
    )


def wanted(index: dict, all_versions: bool = False) -> set:
    """The snapshots a catalog renders a site of, each as ``(pipeline, commit, made_at)``.

    Each pipeline's newest, which its page and its assets' pages link;
    any that a pipeline of the catalog pins, by its record's
    ``dependencies``, or that a model of the catalog was trained from
    (``trained_from``), which the pages of what reads it link; and any that
    a git tag names, since a tag is how a person names a version to come
    back to. Every other snapshot is listed and has no site: most differ
    from the one before in nothing a page shows, and a site is twenty
    megabytes of pages nobody is led to.

    :param all_versions: Every snapshot the index lists, as
        ``chartbook catalog build --all-versions`` asks.
    """
    chosen: set = set()
    records = [record for record in index.get("records", []) if isinstance(record, dict)]
    for record in records:
        if record.get("kind") == "Pipeline":
            listed = [entry for entry in record.get("snapshots") or [] if isinstance(entry, dict)]
            for number, entry in enumerate(listed):
                if all_versions or number == 0 or entry.get("tags"):
                    chosen.add((record.get("id"), entry.get("commit"), entry.get("made_at")))
            for dependency in record.get("dependencies") or []:
                if isinstance(dependency, dict):
                    commit = (dependency.get("location") or {}).get("commit") if isinstance(dependency.get("location"), dict) else None
                    chosen.add((dependency.get("id"), commit, dependency.get("snapshot")))
        elif record.get("kind") == "Model" and isinstance(record.get("trained_from"), dict):
            for input_id, held in record["trained_from"].items():
                if isinstance(input_id, str) and isinstance(held, dict):
                    chosen.add((input_id.rpartition(":")[0], held.get("commit"), held.get("made_at")))
    return chosen


def built_by_react(folder: Path) -> bool:
    """Whether a version's site was laid out by the React writer: one ``index.html`` whose pages are routes in it."""
    from chartbook.writers.react import DATA_FILE

    return (Path(folder) / DATA_FILE).is_file()


def render_listed(index: dict, store=None, echo=print, into=(), progress=None, all_versions: bool = False, show_reviews: bool = True, chart_colors: Optional[str] = None) -> dict:
    """Build (or find kept) the site of every snapshot a catalog's index lists and :func:`wanted` chooses, and say on each entry whether it was built.

    An entry whose snapshot is not chosen is marked ``site: False``, stays
    listed, and is not built: the writers name it without a link.

    Called before the catalog's pages are written, so that a page links to
    a version's page only when its site was built, and otherwise to the
    page that says why (``rendered`` on each ``snapshots`` entry). A
    snapshot that has left the store since the index was made (a ``gc``
    elsewhere) is dropped from its record, so that nothing links to it. A
    version that could not be built is said in one line.

    *into* are the folders the catalog's site is laid out in. A version
    whose site would be too deep for Windows in one of them (with long
    paths off) is not linked as built: its page says why, and the catalog
    is built all the same.

    *progress*, if given, is told of each version as it is built: a
    version not built on this machine yet takes a Sphinx build, so the
    first catalog build after an upgrade builds every one.

    With *show_reviews* false no version shows its reviews; and none of a
    pipeline whose record says ``show_reviews: false`` does.

    :returns: Each version built or found, by ``(pipeline, commit,
        made_at)``: the snapshot and its :class:`Rendered`, for
        :func:`add_to_site` to copy.
    """
    from chartbook.sitefiles import refuse_pages_that_would_collide

    # Before any version is built: two pipelines sharing pages share a versions/ folder too. Charts are
    # checked where the Sphinx and MkDocs pages are written (write_site); the React site's never meet
    refuse_pages_that_would_collide(index, check_charts=False)
    from chartbook import snapshot as snapshots
    from chartbook.store import default_store

    store = store if store is not None else default_store()
    found, _ = snapshots.readable_snapshots(store)
    by_moment = {(t.pipeline, t.commit, t.made_at): t for t in found}
    chosen = wanted(index, all_versions)
    done: dict = {}
    without_reviews = {
        record.get("id") for record in index.get("records", [])
        if record.get("kind") == "Pipeline" and (not show_reviews or record.get("show_reviews") is False)
    }
    to_build: dict = {}  # each version to be built now, by its moment, numbered from 1
    if progress is not None:
        for record in index.get("records", []):
            if record.get("kind") != "Pipeline":
                continue
            for entry in record.get("snapshots") or []:
                moment = (record["id"], entry.get("commit"), entry.get("made_at"))
                try:
                    if moment in chosen and moment in by_moment and _why_done(_kept(by_moment[moment]), record["id"] not in without_reviews, chart_colors) is None:
                        to_build.setdefault(moment, len(to_build) + 1)
                except ValueError:
                    continue
        if to_build:
            from chartbook._say import count

            # `catalog open` has just counted every snapshot the site lacks, and most of them get no pages (wanted)
            older = any(
                (record["id"], entry.get("commit"), entry.get("made_at")) not in chosen
                for record in index.get("records", []) if record.get("kind") == "Pipeline" for entry in record.get("snapshots") or []
            )
            progress(f"Building the pages of {count(len(to_build), 'snapshot')}" + (". Older ones are only listed:" if older else ":"))
    for record in index.get("records", []):
        if record.get("kind") != "Pipeline" or not record.get("snapshots"):
            continue
        kept = []
        for entry in record["snapshots"]:
            moment = (record["id"], entry.get("commit"), entry.get("made_at"))
            taken = by_moment.get(moment)
            if taken is None:
                continue  # gone from the store: nothing will link to it
            if moment not in chosen:
                entry["site"] = False  # listed, with no site of its own
                entry.pop("rendered", None)
                kept.append(entry)
                continue
            entry.pop("site", None)
            if moment in to_build:
                progress(f"  {to_build[moment]}/{len(to_build)} {record['id']} at {taken.commit[:7]}")
            try:
                with store.reading():  # or the store's records are looked through again for every asset of the version
                    rendered = render(taken, store, show_reviews=record["id"] not in without_reviews, chart_colors=chart_colors)
            except ValueError:
                continue
            if rendered.built:
                name = name_of(taken, found) if not _NAME.match(str(entry.get("name"))) else entry["name"]
                targets = [Path(os.path.abspath(folder)) / site_path(record["id"], name) for folder in into]
                why = _too_deep(rendered, targets)
                if why:
                    stand_in = rendered.folder.parent / ".too-deep" / "site"
                    shutil.rmtree(stand_in, ignore_errors=True)
                    _placeholder(stand_in, taken, why)
                    rendered = Rendered(stand_in, built=False, why=why, now=True)
            entry["rendered"] = rendered.built
            if rendered.built and built_by_react(rendered.folder):
                entry["writer"] = "react"  # its pages are routes of one index.html, not files: the writers link them so
            else:
                entry.pop("writer", None)
            kept.append(entry)
            done[moment] = (taken, rendered)
            if not rendered.built and rendered.now:
                echo(f"warning: {record['id']} at {taken.commit[:7]}: {rendered.why}")
            for line in rendered.said:
                echo(f"warning: {record['id']} at {taken.commit[:7]}: {line}")
        if kept:
            record["snapshots"] = kept
        else:
            record.pop("snapshots", None)
    return done


def add_to_site(index: dict, html_dir: Path, store=None, echo=print, rendered_by_moment: dict | None = None, react: bool = False, show_reviews: bool = True, chart_colors: Optional[str] = None) -> list[Rendered]:
    """Put the site of every snapshot a catalog's index lists into its rendered site.

    Each is built once on this machine and kept (:func:`render`), and copied
    here to :func:`site_path` under *html_dir*. A version's folder that the
    index no longer lists, its snapshot removed by ``store gc``, is removed,
    so that an incremental build does not go on serving it. The store is
    read once; a record that cannot be read is left out, as the index left
    it out. A version that could not be built is said in one line.
    """
    from chartbook import snapshot as snapshots
    from chartbook.store import default_store

    store = store if store is not None else default_store()
    if rendered_by_moment is None:
        found, _ = snapshots.readable_snapshots(store)
        rendered_by_moment = {(t.pipeline, t.commit, t.made_at): (t, None) for t in found}
    by_moment = {moment: taken for moment, (taken, _) in rendered_by_moment.items()}
    wanted: dict[str, set[str]] = {}
    done = []
    # A version's pages are led back to the catalog's pages of the same assets where it has them (_lead_back):
    # what was copied before is kept only while the catalog has the same pages
    pages = sorted(page.relative_to(html_dir).as_posix() for page in (html_dir / "cb").rglob("*.html")) if (html_dir / "cb").is_dir() else []
    # A React catalog has none of those pages: its line leads to the pipeline's page, a route of the shell
    catalog_pages = hashlib.sha256("\n".join(["react" if react else "sphinx", *pages]).encode("utf-8")).hexdigest()
    for record in index.get("records", []):
        if record.get("kind") != "Pipeline" or not record.get("snapshots"):
            continue
        try:
            folder = slug(record["id"])
        except ValueError:
            continue
        for entry in record["snapshots"]:
            taken = by_moment.get((record["id"], entry.get("commit"), entry.get("made_at")))
            if taken is None or entry.get("site") is False:
                continue  # gone from the store, or listed with no site of its own: its folder, if one is here, is removed below
            # Where the index links it: named once, from every snapshot the store holds (name_of)
            name = entry.get("name")
            if not isinstance(name, str) or not _NAME.match(name):
                try:
                    name = name_of(taken, by_moment.values())
                except ValueError:
                    continue
            rendered = rendered_by_moment[(record["id"], entry.get("commit"), entry.get("made_at"))][1]
            # What render_listed built has been said there: only what is built here now is said here
            said = rendered is not None and rendered.folder.is_dir()
            if not said:
                rendered = render(taken, store, show_reviews=show_reviews and record.get("show_reviews") is not False, chart_colors=chart_colors)  # not built yet, or cleared since: build it now
            target = html_dir / site_path(record["id"], name)
            newest = entry is record["snapshots"][0]
            # A commit names the last snapshot made of it: an earlier one of the same commit cannot be asked for by it
            remade = any(e.get("commit") == taken.commit and e.get("made_at", "") > taken.made_at for e in record["snapshots"] if isinstance(e, dict))
            stamp = _copied_stamp(rendered, taken, newest, catalog_pages, remade=remade)
            if stamp is not None and _read_stamp(target) == stamp:
                # Copied by an earlier build of this tree, from the same site and led back the same way: kept
                wanted.setdefault(folder, set()).add(name)
                done.append(rendered)
                continue
            shutil.rmtree(target, ignore_errors=True)
            not_copied = _copy_site(rendered, target)
            if not not_copied and rendered.built:
                _lead_back(target, html_dir, record["id"], taken, newest=newest, react=react, remade=remade)
            if not not_copied and stamp is not None:
                _write_stamp(target, stamp)
            if not_copied:
                # One version's pages that cannot be laid out here do not stop the catalog: its page says why
                shutil.rmtree(target, ignore_errors=True)
                _placeholder(target, taken, not_copied)
                echo(f"warning: {record['id']} at {taken.commit[:7]}: {not_copied}")
            wanted.setdefault(folder, set()).add(name)
            if not rendered.built and rendered.now and not said:
                echo(f"warning: {record['id']} at {taken.commit[:7]}: {rendered.why}")
            done.append(rendered)
    _prune(html_dir / VERSIONS_DIR, wanted)
    return done


#: The file in a version's folder, in a catalog's site, that says what was copied there: a later build that
#: would copy the same leaves the folder as it is. Its first line names the form of the line pages are led back by
COPIED_STAMP = ".cb-copied"
_STAMP_FORM = "chartbook/version-copy/v1"


def _copied_stamp(rendered: Rendered, taken, newest: bool, catalog_pages: str, remade: bool = False) -> str | None:
    """What a version's folder in a catalog's site holds, said in one text: the site it was copied from, as built, and how it was led back.

    None when there is nothing built to name: such a folder is copied each time.
    """
    try:
        built = rendered.folder.stat().st_mtime_ns if rendered.folder.is_dir() else None
    except OSError:
        return None
    if built is None:
        return None
    # The kept site by a hash of where it is: the stamp is copied into the site, which names no path of this machine
    where = hashlib.sha256(str(rendered.folder).encode("utf-8")).hexdigest()[:16]
    return "\n".join((_STAMP_FORM, where, str(built), str(bool(rendered.built)),
                      taken.pipeline, taken.commit, taken.made_at, "newest" if newest else "earlier, and remade" if remade else "earlier", catalog_pages, ""))


def _read_stamp(target: Path) -> str | None:
    try:
        return (target / COPIED_STAMP).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _write_stamp(target: Path, stamp: str) -> None:
    try:
        (target / COPIED_STAMP).write_text(stamp, encoding="utf-8", newline="\n")
    except OSError:
        pass  # copied again next time


def _too_deep(rendered: Rendered, targets) -> str:
    """Why a version's site cannot be copied to one of *targets* on this machine, in one line, or nothing."""
    from chartbook.store import too_long

    # The deepest of its files as built (a page named for a pipeline and a dataframe may be deeper than Sphinx's own)
    deepest = max((file for file in rendered.folder.rglob("*") if file.is_file()), key=lambda f: len(str(f)), default=None)
    if deepest is None:
        return ""
    for target in targets:
        longest = target / deepest.relative_to(rendered.folder)
        if too_long(longest) is not None:
            return (
                f"its pages, under {target}, would be {len(str(longest))} characters long, and Windows refuses 260 or "
                f"more where long paths are not turned on: turn them on (LongPathsEnabled), or build the catalog in a "
                f"shorter folder"
            )
    return ""


def _copy_site(rendered: Rendered, target: Path) -> str:
    """Copy a version's site into the catalog's; why it could not be, in one line, or nothing."""
    why = _too_deep(rendered, [target])
    if why:
        return why
    try:
        shutil.copytree(rendered.folder, target)
    except (shutil.Error, OSError) as error:
        return f"its pages could not be copied into the catalog's site: {_one_line(error)}"
    return ""


#: What marks the line a version's page is given at its top, so that it is given once
_LED_BACK = "cb-version-of-a-catalog"


def _lead_back(site: Path, catalog_site: Path, pipeline_id: str, taken, newest: bool, react: bool = False, remade: bool = False) -> None:
    """Give every page of a version's site, as copied into a catalog's, a line at its top that leads back to the catalog.

    A version's site is the pipeline's own, with its own contents and
    search, and nothing in it says it is one of several versions inside a
    catalog. The line says which snapshot the page is of, and links the
    catalog's page of the same asset where the catalog has one (the pages
    are at the same paths in both), and the pipeline's page in the catalog
    otherwise. The site kept in the cache is left as built: where a
    version's site is, and what the catalog shows, are the catalog's to
    say. A page that cannot be read or written is left as it is.

    In a React catalog (*react*) the line leads to the pipeline's page,
    ``index.html#/p/<pipeline>``, and the shell makes it lead to the page of
    the asset that is open (``Shell.tsx``): its pages are routes, not files.
    An earlier snapshot's line stays in view there however far the page is
    scrolled: a link to one number (``?part=``) scrolls to it, and the number
    was then read as the newest. *remade* says that a later snapshot was made
    of the same commit: the page then does not say that the commit reads this one.
    """
    made = f"{taken.made_at[:10]} {taken.made_at[11:16]} UTC"
    what = "the newest snapshot" if newest else "an earlier snapshot"
    try:
        pipeline_page = f"cb/pipelines/{slug(pipeline_id)}.html"
    except ValueError:
        return
    for page in site.rglob("*.html"):
        relative = page.relative_to(site).as_posix()
        if relative.startswith(("_static/", "_downloads/", "_sources/", "_images/")):
            continue  # a chart's own file, set into a page: not a page
        try:
            text = page.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        # The page's own body: past its head, where a script may hold the same letters
        head = text.find("</head>")
        opened = re.compile(r"<body\b[^>]*>").search(text, head if head > 0 else 0)
        if opened is None or _LED_BACK in text:
            continue
        up = "../" * (relative.count("/") + 3)  # out of versions/<pipeline>/<version>/
        if react:
            same, where = f"index.html#/p/{slug(pipeline_id)}", "this pipeline in the catalog"
        else:
            same = relative if relative.startswith("cb/") and (catalog_site / relative).is_file() else pipeline_page
            if not (catalog_site / same).is_file():
                same = "index.html"
            where = "this page in the catalog" if same == relative else (
                "this pipeline in the catalog" if same == pipeline_page else "the catalog")
        # In a React site the sidebar is fixed at the left from the top, over the line, from the width the
        # shell shows it at (Tailwind's lg, 1024px): the line starts to its right there
        beside = (
            f"@media (min-width:1024px){{.{_LED_BACK}{{margin-left:260px{'' if newest else ';position:sticky;top:0;z-index:20'}}}}}" if react else ""
        )
        dark_css = (
            f":root[data-theme='dark'] .{_LED_BACK}{{background:#191918!important;color:#c3c2b7!important;border-color:#2b2a28!important}}"
            f":root[data-theme='dark'] .{_LED_BACK} a{{color:#86b6ef!important}}"
            f"@media (prefers-color-scheme:dark){{:root:not([data-theme='light']) .{_LED_BACK}{{background:#191918!important;color:#c3c2b7!important;border-color:#2b2a28!important}}"
            f":root:not([data-theme='light']) .{_LED_BACK} a{{color:#86b6ef!important}}}}"
            if react
            else ""
        )
        style_tag = f"<style>{beside}{dark_css}</style>" if (beside or dark_css) else ""
        catalog_home = (
            f' · <a href="{up}index.html" style="color:#1f4f8f;">All pipelines</a>'
            if react
            else ""
        )
        earlier = "" if newest else f' data-earlier="{html.escape(taken.commit[:7])}"' + (' data-remade=""' if remade else "")
        line = (
            f'{style_tag}<div class="{_LED_BACK}"{earlier} style="padding:.5rem 1rem;border-bottom:1px solid #e3e6eb;'
            f'background:#f4f6f8;color:#1a1d21;font:14px/1.4 system-ui,sans-serif;">'
            f"This is {what} of <code>{html.escape(pipeline_id)}</code>: commit <code>{html.escape(taken.commit[:7])}</code>, "
            f'made {html.escape(made)}. <a href="{up}{same}" data-back="" style="color:#1f4f8f;">Back to {where}</a>'
            f"{'' if newest else ', which shows its newest snapshot'}{catalog_home}.</div>"
        )
        try:
            written = page.stat()
            page.write_text(text[: opened.end()] + line + text[opened.end():], encoding="utf-8", newline="\n")
            # As old as the page it was copied from: a build that changes nothing then writes none of them
            # to the site again (the copy kept its time, and the output is compared by size and time)
            os.utime(page, ns=(written.st_atime_ns, written.st_mtime_ns))
        except OSError:
            continue


def _prune(root: Path, wanted: dict[str, set[str]]) -> None:
    """Remove the versions' folders the index no longer lists.

    Names are compared as a disk that ignores letter case compares them
    (macOS, Windows): there the versions of two pipelines whose IDs differ
    only in case are in one folder, under whichever name was made first,
    and what one of them wants was removed as not wanted by the other.
    """
    if not root.is_dir():
        return
    by_name: dict[str, set[str]] = {}
    for name, versions in wanted.items():
        by_name.setdefault(name.casefold(), set()).update(versions)
    for pipeline in root.iterdir():
        if not pipeline.is_dir():
            continue
        kept = by_name.get(pipeline.name.casefold())
        if kept is None:
            shutil.rmtree(pipeline, ignore_errors=True)
            continue
        for version in pipeline.iterdir():
            if version.name not in kept:
                shutil.rmtree(version, ignore_errors=True) if version.is_dir() else version.unlink()


def _without_credentials(environment) -> dict:
    """The environment of a build of files from a store, with no warehouse's credentials in it.

    Such a build reaches no engine (``refuse_in_an_untrusted_build``); this
    keeps the credentials out of its reach besides.
    """
    from chartbook.backends import SOURCE_ENV_PREFIX

    return {
        name: value
        for name, value in environment.items()
        if not name.startswith("DATABRICKS_") and not name.startswith(SOURCE_ENV_PREFIX)
    }
