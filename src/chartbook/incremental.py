"""Incremental builds: regenerate and re-render only what changed.

A clean build writes every page into an empty directory and has Sphinx read
and render all of them. An incremental build keeps the Sphinx project (the
``_docs`` directory) from the previous build and saves work in two places:

1. **Pipelines whose inputs are unchanged are not regenerated.** Each
   pipeline gets a *fingerprint*: a hash over the modification time and size
   of everything its pages are made from — its ``chartbook.toml``, its
   ``src/`` and ``docs_src/`` trees, and every file its manifest declares.
   A pipeline whose fingerprint matches the last build is skipped, and the
   pages it produced then are left exactly as they are.
2. **Pages whose content is unchanged are not touched.** Whatever does get
   regenerated is written to a staging directory and synced into the build
   tree file by file, comparing content. Sphinx decides what to re-read by
   modification time, so a page that is rewritten identically would be
   re-read for nothing; a page that is left alone is not.

The fingerprint is modification-time based. That is the same notion of
"changed" the rest of ChartBook uses for now; the build record designed in
``docs_src/design/asset-graph.md`` replaces it with content hashes.

Nothing here schedules or runs a pipeline's own build. This only decides
which *documentation pages* need regenerating once asked to build them.
"""

from __future__ import annotations

import filecmp
import functools
import hashlib
import json
import os
import shutil
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from importlib import metadata

from chartbook import chartstyle, jsonfile
from chartbook.__about__ import __version__
from chartbook.config import site_look_of
from chartbook.manifest import _working_pipeline_ids, get_pipeline_manifest
from chartbook.replacing import replace_when_let
from chartbook.utils import glob_files, is_glob_pattern
from chartbook.writers import ASSISTANT_FILE

#: Records what the build tree was built from. Lives at its root.
STATE_FILE = ".chartbook-build-state.json"

#: Bumped when the state file or the layout of the build tree changes shape,
#: so trees written by an older ChartBook are rebuilt rather than trusted.
STATE_VERSION = 1

#: Sphinx's own output and cache, inside the build tree. Never synced over.
SPHINX_BUILD_DIR = "_build"

#: Keeps the kept build tree out of ``git status`` without the project
#: having to list it in its own ``.gitignore``.
GITIGNORE_FILE = ".gitignore"

#: The file a build leaves in each folder it fills and later replaces: the
#: site, the build directory and the copy of the theme. The next build knows
#: the folder as ChartBook's own by it.
OWN_FILE = ".chartbook-built"

_OWN_TEXT = (
    "ChartBook made this folder, and a later build replaces what is in it.\n"
    "A file of your own that is not on the list in .chartbook-files stays in a site; keep none in a build directory.\n"
)

#: The list of the files a build wrote in a site, beside its mark: the next build removes these, and no other.
SITE_LIST = ".chartbook-files"

# What an operating system leaves in any folder someone opens: no file of anyone's
_NOBODYS_FILES = frozenset({".DS_Store", "Thumbs.db", "desktop.ini"})

# Trees inside a pipeline whose every file can end up on a page
_SOURCE_TREES = ("src", "docs_src")

# The packages that turn the generated project into HTML. An upgrade to any
# of them can change every rendered page without any source changing.
_RENDERING_PACKAGES = (
    "sphinx",
    "myst-nb",
    "myst-parser",
    "ablog",
    "pydata-sphinx-theme",
    "sphinx-book-theme",
    "sphinx-design",
    "sphinx-copybutton",
)


def _rendering_versions() -> dict[str, Optional[str]]:
    """Installed versions of the packages that render the site."""
    versions = {}
    for package in _RENDERING_PACKAGES:
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    return versions


def _slug(pipeline_id: str) -> str:
    """Filesystem form of a pipeline ID, as the page generator writes it."""
    return str(pipeline_id).replace("/", "--")


def _stamp(path: Path) -> Optional[tuple[int, int]]:
    """A file's (mtime in ns, size), or None if it is not there."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def _walk_files(directory: Path) -> list[Path]:
    """Every file under a directory, sorted; empty if it does not exist."""
    if not directory.is_dir():
        return []
    return sorted(
        Path(root) / name for root, _, files in os.walk(directory) for name in files
    )


def _is_noise(name: str) -> bool:
    """True for files that change without anything a page shows changing.

    Editor swap and backup files, Finder metadata and bytecode caches would
    otherwise make a watched project look edited when it was only opened.
    """
    return name.startswith(".") or name.endswith("~") or name == "__pycache__"


def _walk_inputs(directory: Path) -> list[Path]:
    """The files under a directory that count as build inputs, sorted."""
    if not directory.is_dir():
        return []
    found = []
    for root, dirs, files in os.walk(directory):
        dirs[:] = [d for d in dirs if not _is_noise(d)]
        found.extend(Path(root) / name for name in files if not _is_noise(name))
    return sorted(found)


def pipeline_input_files(pipeline_manifest: dict) -> list[Path]:
    """List every file a pipeline's generated pages are made from.

    That is: its manifest and README, the trees its write-ups and templates
    come from, any template override in its root, and each file an entry in
    its manifest declares. A declared file that does not exist yet is
    listed all the same, so that its appearing counts as a change.

    :param pipeline_manifest: One pipeline's loaded manifest.
    :returns: Absolute paths, sorted and without duplicates.
    """
    base_dir = Path(pipeline_manifest["pipeline_base_dir"])
    readme = pipeline_manifest.get("project", {}).get("readme") or "README.md"
    files = {base_dir / "chartbook.toml", base_dir / readme}

    for tree in _SOURCE_TREES:
        files.update(_walk_inputs(base_dir / tree))
    site_dir = pipeline_manifest.get("project", {}).get("_resolved_site_dir")
    if site_dir:
        files.update(_walk_inputs(Path(site_dir)))
    # A Markdown file in the project root can override a page template
    files.update(p for p in base_dir.glob("*.md") if p.is_file())

    for section in ("dataframes", "charts", "tables", "notebooks", "notes", "models", "files", "claims"):
        for entry in (pipeline_manifest.get(section) or {}).values():
            for key in ("path", "docs_path", "excel_path", "metrics_path", "body_path", "data_path", "preview_path", "table_path"):
                declared = entry.get(key)
                if not isinstance(declared, str) or not declared.strip():
                    continue
                declared_path = base_dir / declared
                if is_glob_pattern(declared):
                    files.update(Path(match) for match in glob_files(base_dir, declared))
                elif declared_path.is_dir():
                    # A model or a files asset may be a directory: every file in it counts
                    files.update(_walk_files(declared_path))
                else:
                    files.add(declared_path)
            # A column's own write-up
            for column in _columns_of(entry):
                if isinstance(column.get("docs_path"), str) and column["docs_path"].strip() and not is_glob_pattern(column["docs_path"]):
                    files.add(base_dir / column["docs_path"])

    for extra_include_file in pipeline_manifest.get("_include_files") or ():
        files.add(Path(extra_include_file))
    # Re-expand [project] includes globs on disk so newly added .toml files trigger watch/incremental rebuilds
    for raw_pattern in (pipeline_manifest.get("project") or {}).get("includes") or ():
        if isinstance(raw_pattern, str) and raw_pattern.strip():
            if is_glob_pattern(raw_pattern):
                for match in glob_files(base_dir, raw_pattern):  # never round a loop of folder links
                    files.add(Path(match))
            else:
                files.add(base_dir / raw_pattern)

    try:
        from chartbook.reviews import discover_review_files

        for review_file in discover_review_files(pipeline_manifest, base_dir):
            files.add(Path(review_file))
    except ValueError:
        pass

    files.update(_pictures_shown(pipeline_manifest, base_dir))
    files.update(_scripts_loaded(pipeline_manifest, base_dir))

    from chartbook.backends import duckdb_path

    for source in (pipeline_manifest.get("sources") or {}).values():
        if not isinstance(source, dict) or source.get("backend") != "duckdb":
            continue
        url = source.get("_resolved_url") or source.get("url")
        if not isinstance(url, str) or not url.strip():
            continue
        try:
            resolved = duckdb_path(url, base_dir)
        except ValueError:
            continue
        if resolved != ":memory:":
            files.add(Path(resolved))
    return sorted(files)


def _columns_of(entry) -> list:
    """What an asset's entry says of each of its columns."""
    series = entry.get("series") if isinstance(entry, dict) else None
    return [column for column in series.values() if isinstance(column, dict)] if isinstance(series, dict) else []


def _pictures_shown(pipeline_manifest: dict, base_dir: Path) -> set:
    """The pictures the pipeline's README, write-ups, notes and notebooks show from its folder, which a site build copies.

    A picture is copied beside the page that shows it, not hashed as a declared file: an
    incremental build that left them out kept the old picture after the file was made again.
    """
    from chartbook.sitefiles import markdown_pictures

    found: set = set()

    def shown(texts, written_in: Path) -> None:
        try:
            found.update(base_dir / relative for relative in markdown_pictures(texts, written_in, base_dir).values())
        except (OSError, ValueError):
            pass

    found.update(_shown_by(base_dir / (pipeline_manifest.get("project", {}).get("readme") or "README.md"), base_dir, notebook=False))
    for section in ("dataframes", "charts", "tables", "notebooks", "notes", "models", "files", "claims"):
        for entry in (pipeline_manifest.get(section) or {}).values():
            if not isinstance(entry, dict):
                continue
            inline = entry.get("docs")
            if isinstance(inline, str) and inline.strip():
                shown([inline], base_dir / "chartbook.toml")
            if section == "claims" and isinstance(entry.get("body"), str) and entry["body"].strip():
                shown([entry["body"]], base_dir / "chartbook.toml")
            text_paths = [entry.get("docs_path")] + ([entry.get("path")] if section == "notes" else []) + ([entry.get("body_path")] if section == "claims" else [])
            for column in _columns_of(entry):
                text_paths.append(column.get("docs_path"))
                if isinstance(column.get("docs"), str) and column["docs"].strip():
                    shown([column["docs"]], base_dir / "chartbook.toml")
            for declared in text_paths:
                if isinstance(declared, str) and declared.strip() and not is_glob_pattern(declared):
                    found.update(_shown_by(base_dir / declared, base_dir, notebook=False))
            if section == "notebooks":
                declared = entry.get("path")
                if isinstance(declared, str) and declared.strip() and not is_glob_pattern(declared):
                    found.update(_shown_by(base_dir / declared, base_dir, notebook=True))
    return found


def _scripts_loaded(pipeline_manifest: dict, base_dir: Path) -> set:
    """The scripts, styles and pictures that the pipeline's HTML charts and tables load from files beside them, which a site build copies with them."""
    from chartbook.sitefiles import files_beside, scripts_beside

    found: set = set()
    for section in ("charts", "tables"):
        for entry in (pipeline_manifest.get(section) or {}).values():
            for key in ("path", "preview_path"):
                declared = entry.get(key) if isinstance(entry, dict) else None
                if isinstance(declared, str) and declared.lower().endswith((".html", ".htm")) and not is_glob_pattern(declared):
                    found.update(scripts_beside(base_dir / declared, base_dir)[0].values())
                    found.update(files_beside(base_dir / declared, base_dir)[0])
    return found


#: The pictures each write-up, note or notebook was read to show, by its path, with its size and time then:
#: `docs build --watch` asks every second, and a notebook of plots is many megabytes of JSON
_shown_cache: dict = {}


def _shown_by(path: Path, base_dir: Path, notebook: bool) -> set:
    """The pictures one file shows from *base_dir* (:func:`_pictures_shown`), read again only once it has changed."""
    from chartbook.sitefiles import markdown_pictures, notebook_pictures, read_notebook

    try:
        stat = path.stat()
    except OSError:
        return set()
    if not path.is_file():
        return set()
    key = (str(path), str(base_dir), notebook)
    stamp = (stat.st_size, stat.st_mtime_ns)
    kept = _shown_cache.get(key)
    if kept is not None and kept[0] == stamp:
        return kept[1]
    shown: set = set()
    try:
        if notebook:
            read = read_notebook(path)
            if read is not None:
                shown = {base_dir / relative for relative in notebook_pictures(read, path, base_dir).values()}
        else:
            text = path.read_text(encoding="utf-8")
            shown = {base_dir / relative for relative in markdown_pictures([text], path, base_dir).values()}
    except (OSError, UnicodeDecodeError, ValueError):
        shown = set()
    _shown_cache[key] = (stamp, shown)
    return shown


def pipeline_fingerprint(pipeline_id: str, pipeline_manifest: dict, salt: str = "") -> str:
    """Hash everything a pipeline's pages depend on.

    Two builds with the same fingerprint produce the same pages for this
    pipeline, so the second need not produce them at all.

    :param pipeline_id: The pipeline's ID in this build (a catalog's key).
    :param pipeline_manifest: Its loaded manifest.
    :param salt: What else the pages depend on that is not a file of this
        pipeline's: the digest of what its provenance panels say, which
        read other pipelines' records in the index.
    :returns: A hex digest.
    """
    base_dir = Path(pipeline_manifest["pipeline_base_dir"])
    digest = hashlib.sha256()
    digest.update(pipeline_id.encode())
    digest.update(f"\0salt\0{salt}".encode())
    for path in pipeline_input_files(pipeline_manifest):
        try:
            name = path.relative_to(base_dir).as_posix()
        except ValueError:  # a declared path outside the project
            name = path.as_posix()
        digest.update(f"\0{name}\0{_stamp(path)}".encode())
    return digest.hexdigest()


def global_fingerprint(manifest: dict, theme_dir: Path, options: dict) -> str:
    """Hash what every page depends on, whichever pipeline it belongs to.

    A change here — an upgrade to ChartBook, Sphinx or a theme, an edited
    theme template, a different build option — invalidates the whole build
    tree.

    :param manifest: The top-level loaded manifest.
    :param theme_dir: The packaged theme directory pages are rendered with.
    :param options: Build options that alter generated pages.
    :returns: A hex digest.
    """
    from chartbook.reviews import shown_on_sites

    digest = hashlib.sha256()
    digest.update(
        json.dumps(
            {
                "state_version": STATE_VERSION,
                "chartbook": __version__,
                "rendering": _rendering_versions(),
                "type": manifest["project"]["type"],
                # The look, from the settings: the writer, another theme's files laid over
                # the classic ones, the accent colour
                "look": site_look_of(manifest),
                "chart_colors": chartstyle.in_words(chartstyle.of_site(manifest)),
                "reviews": shown_on_sites(manifest),
                "enable_data_download": bool(
                    manifest["project"].get("enable_data_download", False)
                ),
                "options": options,
            },
            sort_keys=True,
            default=str,
            allow_nan=True,
        ).encode()
    )
    for path in _walk_inputs(Path(theme_dir)):
        name = path.relative_to(theme_dir).as_posix()
        digest.update(f"\0{name}\0{_stamp(path)}".encode())
    return digest.hexdigest()


def pipeline_owned_paths(pipeline_id: str, pipeline_manifest: dict) -> list[Path]:
    """Where in the build tree one pipeline's pages and copied files live.

    Paths are relative to the build tree's root. A directory stands for
    everything beneath it.

    :param pipeline_id: The pipeline's ID in this build.
    :param pipeline_manifest: Its loaded manifest.
    """
    slug = _slug(pipeline_id)
    owned = [
        Path("cb") / "dataframes" / slug,
        Path("cb") / "tables" / slug,
        Path("cb") / "models" / slug,
        Path("cb") / "files" / slug,
        Path("cb") / "claims" / slug,
        Path("cb") / "notes" / slug,
        Path("cb") / "notebooks" / slug,
        Path("cb") / "download_chart" / slug,
        Path("cb") / "download_dataframe" / slug,
        Path("_static") / slug,
        Path("cb") / "pipelines" / f"{slug}_README.md",
        # The pictures its charts' write-ups show (sitefiles.copy_write_up_pictures)
        Path("cb") / "charts" / "_files" / slug,
    ]
    owned += [
        Path("cb") / "charts" / f"{slug}.{chart_id}.md"
        for chart_id in pipeline_manifest.get("charts") or {}
    ]
    return owned


def _has_path(entry: object) -> bool:
    """Whether an entry declares a file a build copies beside its page."""
    return isinstance(entry, dict) and isinstance(entry.get("path"), str) and bool(entry["path"].strip())


def _pages_exist(build_dir: Path, pipeline_id: str, pipeline_manifest: dict) -> bool:
    """Check the pages a pipeline should already have are really there.

    The markdown pages, and the copies an incremental build does not write
    again for a pipeline it keeps: each chart's HTML, which the page embeds
    and links, and each notebook. A note is copied on every build, so a
    missing one comes back without regenerating the pipeline. An entry with
    no path has no such file. With nothing declared, there is nothing to be
    missing.
    """
    slug = _slug(pipeline_id)
    expected = [
        build_dir / "cb" / "dataframes" / slug / f"{dataframe_id}.md"
        for dataframe_id in pipeline_manifest.get("dataframes") or {}
    ]
    charts = pipeline_manifest.get("charts") or {}
    notebooks = pipeline_manifest.get("notebooks") or {}
    if not isinstance(charts, dict):
        charts = {}
    if not isinstance(notebooks, dict):
        notebooks = {}
    expected += [
        build_dir / "cb" / "charts" / f"{slug}.{chart_id}.md"
        for chart_id in charts
    ]
    from chartbook.config import untrusted_source
    from chartbook.sitefiles import TABLE_FILES

    untrusted = untrusted_source()
    for chart_id, entry in charts.items():
        if not _has_path(entry):
            continue
        ext = Path(entry["path"]).suffix.lower() or ".html"
        if ext not in TABLE_FILES:
            continue
        if untrusted and ext == ".svg":
            continue
        if ext not in ("", ".html", ".htm"):
            # Non-HTML charts have no write_not_built placeholder; only expect copies when built
            base_dir = Path(pipeline_manifest.get("pipeline_base_dir") or build_dir.parent)
            if not (base_dir / entry["path"]).is_file():
                # Check if _static copy exists only if built; skip expectation if unbuilt
                if not (build_dir / "_static" / slug / f"{chart_id}{ext}").is_file() and not (build_dir / "cb" / "download_chart" / slug / f"{chart_id}{ext}").is_file():
                    continue
        expected += [
            build_dir / "cb" / "download_chart" / slug / f"{chart_id}{ext}",
            build_dir / "_static" / slug / f"{chart_id}{ext}",
        ]
    for entry in notebooks.values():
        if not _has_path(entry):
            continue
        expected.append(build_dir / "cb" / "notebooks" / slug / Path(entry["path"]).name)
    expected += [
        build_dir / "cb" / "models" / slug / f"{model_id}.md"
        for model_id in pipeline_manifest.get("models") or {}
    ]
    expected += [
        build_dir / "cb" / "files" / slug / f"{files_id}.md"
        for files_id in pipeline_manifest.get("files") or {}
    ]
    return all(page.is_file() for page in expected)


@dataclass
class BuildPlan:
    """What one incremental build will regenerate and what it will reuse.

    Attributes:
        global_fingerprint: Fingerprint of what every page depends on.
        fingerprints: Fingerprint of each pipeline taking part in the build.
        regenerate: Pipelines whose pages will be generated this time.
        reuse: Pipelines whose pages from the last build are kept as they are.
        fresh: True when nothing from a previous build can be trusted and
            the build tree must start empty.
        reason: Why the build is fresh, for the summary line.
        rendered: True when the previous build's sources were rendered by
            Sphinx without error, so that an unchanged project needs no
            render at all.
        code_times: When each reused pipeline's code last changed, as the
            previous build recorded it. The build fills in the rest.
    """

    global_fingerprint: str
    fingerprints: dict[str, str]
    regenerate: list[str]
    reuse: list[str]
    fresh: bool
    reason: str = ""
    rendered: bool = False
    code_times: dict[str, str] = field(default_factory=dict)

    def preserved_paths(self, manifest: dict) -> list[Path]:
        """Build-tree paths that belong to reused pipelines."""
        preserved: list[Path] = []
        for pipeline_id in self.reuse:
            pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
            preserved += pipeline_owned_paths(pipeline_id, pipeline_manifest)
        return preserved


def read_state(build_dir: Path) -> Optional[dict]:
    """Load the build tree's state file; None if absent or unreadable."""
    try:
        with open(Path(build_dir) / STATE_FILE, encoding="utf-8") as f:
            state = jsonfile.load(f)
    except (OSError, ValueError):
        return None
    if (
        not isinstance(state, dict)
        or state.get("version") != STATE_VERSION
        or not isinstance(state.get("pipelines"), dict)
        or (state.get("code_times") is not None and not isinstance(state.get("code_times"), dict))
    ):
        return None
    return state


def write_state(build_dir: Path, plan: BuildPlan, rendered: bool = False) -> None:
    """Record what the build tree now reflects.

    :param rendered: Whether Sphinx has rendered the sources as they now
        stand. False until it has finished without error, so a failed or
        interrupted render is run again by the next build.
    """
    state = {
        "version": STATE_VERSION,
        "global": plan.global_fingerprint,
        "pipelines": plan.fingerprints,
        "code_times": plan.code_times,
        "rendered": rendered,
    }
    with open(Path(build_dir) / STATE_FILE, "w", encoding="utf-8", newline="\n") as f:
        jsonfile.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")


def plan_build(
    manifest: dict,
    build_dir: Path,
    theme_dir: Path,
    options: dict,
    skip_pipelines: Iterable[str] = (),
    salts: Optional[dict] = None,
) -> BuildPlan:
    """Decide which pipelines to regenerate and which to reuse.

    :param manifest: The top-level loaded manifest.
    :param build_dir: The kept build tree (``_docs``).
    :param theme_dir: The packaged theme directory for this project type.
    :param options: Build options that alter generated pages.
    :param skip_pipelines: Pipelines left out of the build altogether (their
        source files are missing); they are neither regenerated nor reused.
    :param salts: For each pipeline, what else its pages depend on; see
        :func:`pipeline_fingerprint`.
    """
    build_dir = Path(build_dir)
    skipped = set(skip_pipelines)
    pipeline_ids = [p for p in _working_pipeline_ids(manifest) if p not in skipped]
    fingerprints = {
        pipeline_id: pipeline_fingerprint(
            pipeline_id, get_pipeline_manifest(manifest, pipeline_id), (salts or {}).get(pipeline_id, "")
        )
        for pipeline_id in pipeline_ids
    }
    current_global = global_fingerprint(manifest, theme_dir, options)

    state = read_state(build_dir)
    if state is None:
        reason = "no previous incremental build"
    elif state.get("global") != current_global:
        reason = "ChartBook, Sphinx, the theme or the build options changed"
    else:
        reason = ""
    if reason:
        return BuildPlan(current_global, fingerprints, pipeline_ids, [], True, reason)

    previous = state.get("pipelines", {})
    regenerate, reuse = [], []
    for pipeline_id in pipeline_ids:
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        same_inputs = previous.get(pipeline_id) == fingerprints[pipeline_id]
        if same_inputs and _pages_exist(build_dir, pipeline_id, pipeline_manifest):
            reuse.append(pipeline_id)
        else:
            regenerate.append(pipeline_id)
    from datetime import datetime
    from chartbook.manifest import CODE_TIME_FORMAT

    recorded_times = state.get("code_times") or {}
    valid_times = {}
    for p in reuse:
        stamp = recorded_times.get(p)
        if not isinstance(stamp, str):
            continue
        try:
            datetime.strptime(stamp, CODE_TIME_FORMAT)
        except ValueError:
            continue
        valid_times[p] = stamp
    return BuildPlan(
        current_global,
        fingerprints,
        regenerate,
        reuse,
        fresh=False,
        rendered=bool(state.get("rendered")),
        code_times=valid_times,
    )


def mark_own(directory: Path) -> None:
    """Leave :data:`OWN_FILE` in a folder a build has made or filled, so that the next build knows it."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / OWN_FILE
    if not marker.is_file():
        marker.write_text(_OWN_TEXT, encoding="utf-8", newline="\n")


#: At the top of a site's folder, what is a person's own and stays there
#: through every build: git's own files (``.git`` is a folder, or the file
#: of a worktree of the branch a site is published from, checked out at
#: ``docs/``), the placeholder that keeps an empty folder in git, and the
#: address GitHub Pages serves the site at. None of them is a reason to
#: refuse the folder, and no build removes one.
KEPT_IN_A_SITE = (".git", ".gitkeep", ".gitignore", ".gitattributes", "CNAME")

# Nor is the empty .nojekyll a build puts in every site a reason: alone, it is nobody's file
_NO_REASON_IN_A_SITE = KEPT_IN_A_SITE + (".nojekyll",)

#: In a build directory or the theme's copy, the placeholder that keeps an
#: empty folder in git: no reason to refuse it, and kept when it is emptied.
KEPT_IN_A_TREE = (".gitkeep",)


def held(directory: Path, kept: Iterable[str] = ()) -> list[str]:
    """The names of what a folder holds, in order; nothing for a folder that is not there, or holds only what a system leaves.

    :param kept: Names at its top that are no part of the question (:data:`KEPT_IN_A_SITE`).
    """
    directory = Path(directory)
    if not directory.is_dir():
        return []
    return sorted(entry.name for entry in directory.iterdir() if entry.name not in _NOBODYS_FILES and entry.name not in kept)


def _spelled(relative) -> str:
    """A path in a site as its list has it: with ``/``, and each accent in one form, since a disk may give back another."""
    return unicodedata.normalize("NFC", Path(relative).as_posix())


def _project_names(project_dir: Path, beside: str = "") -> list:
    """What a site's list calls the project it is of: its ``id``, given or from its git remote, and its title; none that it does not have.

    One of them is enough to know it by: a fork has another ID and the
    same title, and a title may change. The name of its folder is another
    in each clone, and is not among them.

    :param beside: What a list calls its project. Where that has an ID and
        this project gives one itself, the two say it, and the title is
        left out: projects made from one template may share it.
    """
    from chartbook import tomlfile
    from chartbook.identity import derive_pipeline_id

    for file in ("chartbook.toml", "catalog.toml"):
        try:
            project = tomlfile.read(Path(project_dir) / file).get("project")
        except (OSError, ValueError):
            continue
        project = project if isinstance(project, dict) else {}
        names = [project.get("id"), None if project.get("id") and "/" in beside.split(" | ")[0] else project.get("name")]
        try:
            derived = derive_pipeline_id({**project, "id": ""}, project_dir)
            names.append(derived if "/" in derived else "")
        except (ValueError, TypeError, AttributeError):
            pass
        return list(dict.fromkeys(" ".join(name.split()).replace(" | ", " ") for name in names if isinstance(name, str) and name.strip()))
    return []


def read_site_list(site: Path) -> Optional[tuple]:
    """The project a site is of, and the files a build wrote in it; None where no build left a list (before 0.9.0)."""
    try:
        lines = (Path(site) / SITE_LIST).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return None
    if len(lines) < 2 or not lines[1].startswith("project: "):
        return None
    return lines[1].removeprefix("project: "), {line for line in lines[2:] if line}


def write_site_list(site: Path, project_dir: Path, files: Iterable) -> None:
    """Leave :data:`SITE_LIST` in a site: the *files* a build writes there, by their paths in it."""
    names = {_spelled(file) for file in files} | {".nojekyll", OWN_FILE, "index.json", ASSISTANT_FILE}
    # A name with a line break in it would be two: it is left out, and so never removed
    text = "\n".join([
        "The files ChartBook wrote here. The next build replaces these, and leaves any other.",
        f"project: {' | '.join(_project_names(project_dir))}",
        *sorted(name for name in names if len(name.splitlines()) == 1),
    ])
    Path(site).mkdir(parents=True, exist_ok=True)
    file = Path(site) / SITE_LIST
    try:
        if file.read_text(encoding="utf-8") == text + "\n":
            return  # as it is: a build that changes no page touches no file
    except (OSError, ValueError):
        pass
    # Whole or not at all: a page that a list cut short does not name would be taken for a person's
    partial = Path(site) / f"{SITE_LIST}.new"
    partial.write_text(text + "\n", encoding="utf-8", newline="\n")
    replace_when_let(partial, file)


#: The folders in a site that a build makes for itself: a file there with the name of one of its own is an earlier build's
_FOLDERS_OF_A_BUILD = frozenset({"cb", "_sources", "_static", "_images", "_downloads", "_sphinx_design_static", "assets", "vendor", "versions", "search"})
_NAMES_OF_A_BUILD = frozenset({".buildinfo", "objects.inv", "sitemap.xml.gz"})
_SAID_IN_A_BUILDS = (b"chartbook-freshness.js", b"__CHARTBOOK__", b"Search.setIndex(")


def is_an_earlier_builds(site: Path, file: Path) -> bool:
    """Whether a file that a site's list does not name is by its look a build's all the same.

    ``git checkout`` takes the list back and leaves the new pages, and a
    merge may take one side's list.
    """
    if file.parts[0] in ("cb", "_sources", "versions") or file.parts[:2] in (("data", "charts"), ("data", "notebooks")) or file.name in _NAMES_OF_A_BUILD:
        return True
    try:
        with open(Path(site) / file, "rb") as f:
            start = f.read(1 << 18)
    except OSError:
        return False
    return any(words in start for words in _SAID_IN_A_BUILDS)


def set_aside(site: Path, written: Iterable) -> list:
    """Rename a person's files that stand where a build is to write, to ``NAME.yours``; the pairs of paths, before and after.

    One whose name a page has, or another case of it where the disk has one
    file for both; and a file or a link where a folder is to be, or the
    reverse. In the folders that a build makes for itself, and where it
    looks like a page of a build, a file of the same name is one that an
    earlier build left, and is written over.
    """
    site = Path(site)
    pages, folders = {}, {}
    for file in map(Path, written):
        pages[_spelled(file).casefold()] = file
        for folder in file.parents:
            folders[_spelled(folder).casefold()] = folder

    def stands(theirs: Path, ours: Optional[Path]) -> bool:
        if ours is None:
            return False
        try:
            return _spelled(theirs) == _spelled(ours) or os.path.samefile(site / theirs, site / ours)
        except OSError:
            return False  # a disk that tells one case from the other

    moved = []
    for file in files_of_a_person(site):
        for path in (*reversed(file.parents[:-1]), file):
            name = _spelled(path).casefold()
            if path != file:
                in_the_way = stands(path, pages.get(name))  # a folder where a page is to be
            elif stands(path, folders.get(name)):
                in_the_way = True
            else:
                in_the_way = stands(path, pages.get(name)) and file.parts[0] not in _FOLDERS_OF_A_BUILD and not is_an_earlier_builds(site, file)
            if not in_the_way:
                continue
            if not os.path.lexists(site / path):
                break  # it went with the folder it is in
            number = ""
            while os.path.lexists(site / path.with_name(f"{path.name}.yours{number}")):
                number = (number or 1) + 1
            aside = path.with_name(f"{path.name}.yours{number}")
            os.rename(site / path, site / aside)
            moved.append((path, aside))
            break
    return moved


def files_of_a_person(site: Path) -> list:
    """The files in a site that no build wrote, by their paths in it: none where no list says which are a build's.

    What is under :data:`KEPT_IN_A_SITE` is not among them: every build leaves it.
    """
    listed = read_site_list(site)
    if listed is None:
        return []
    kept = frozenset(KEPT_IN_A_SITE)
    theirs = []
    # A link to a folder is one of theirs too, and nothing is written through it
    links = [Path(root) / name for root, names, _ in os.walk(site) for name in names if os.path.islink(os.path.join(root, name))]
    for file in sorted([*_walk_files(Path(site)), *links]):
        relative = file.relative_to(site)
        if relative.name in _NOBODYS_FILES or relative.name in (SITE_LIST, f"{SITE_LIST}.new") or _is_under(relative, kept):
            continue
        if _spelled(relative) not in listed[1]:
            theirs.append(relative)
    return theirs


def why_ask_before_replacing(site: Path, project_dir: Path) -> str:
    """Why a person is asked before a build replaces a site: it is another project's, or what in it is theirs is not known. Empty when it is this project's own."""
    if not held(site, _NO_REASON_IN_A_SITE):
        return ""
    listed = read_site_list(site)
    if listed is None:
        return (
            f"{site} holds a site that an earlier version of ChartBook built, or a build that was stopped. "
            f"A build replaces everything in it but .git and CNAME, with any file you put there yourself."
        )
    if listed[0] and not set(listed[0].split(" | ")) & set(_project_names(project_dir, listed[0])):
        whose = listed[0].split(" | ")[0]
        return f"{site} holds the site of another project, {whose}, or of this one under an earlier name. A build replaces it with this one's."
    return ""


def remove_listed(site: Path, spare: Iterable) -> None:
    """Remove what earlier builds wrote in a site that has a list, and the folders that leaves empty; *spare* and what every build keeps stay."""
    site = Path(site)
    stay = frozenset(KEPT_IN_A_SITE) | {OWN_FILE, SITE_LIST} | {Path(path).as_posix() for path in spare}
    for file in _walk_files(site):
        if not _is_under(file.relative_to(site), stay):
            file.unlink()
    for root, _, _ in os.walk(site, topdown=False):
        folder = Path(root)
        if folder != site and not _is_under(folder.relative_to(site), stay) and not any(folder.iterdir()):
            folder.rmdir()


def remove_own(directory: Path, keep: Iterable[str] = (), ignore_errors: bool = True) -> None:
    """Remove a folder a build made or filled: its :data:`OWN_FILE` last, so that a removal stopped part-way leaves a folder the next build still knows.

    ``shutil.rmtree`` removes a folder's entries in the order the disk
    lists them, and the mark is one of the first: Ctrl-C during the
    cleanup at the end of a build left a folder half-emptied with no mark,
    which every later build refused.

    :param keep: Names at its top that stay (:data:`KEPT_IN_A_SITE`,
        :data:`KEPT_IN_A_TREE`); the folder then stays too, holding them.
    :param ignore_errors: Pass over what cannot be removed; otherwise raise.
    """
    directory = Path(directory)
    if not directory.is_dir():
        return
    keep = set(keep)
    stays = False
    try:
        mark_own(directory)  # a folder of an earlier version has none: stopped part-way, this one is still known
    except OSError:
        pass
    try:
        entries = list(os.scandir(directory))
    except OSError:
        if ignore_errors:
            return
        raise
    for entry in entries:
        if entry.name == OWN_FILE:
            continue
        if entry.name in keep:
            stays = True
            continue
        try:
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path, ignore_errors=ignore_errors)
            else:
                os.unlink(entry.path)
        except OSError:
            if not ignore_errors:
                raise
    try:
        (directory / OWN_FILE).unlink(missing_ok=True)
        if not stays and not directory.is_symlink():
            directory.rmdir()
    except OSError:
        if not ignore_errors:
            raise


# --- which folders are ChartBook's own ----------------------------------------
#
# A build replaces the site in its output directory and empties its build
# directory and the folder it copies the theme into. Two rules, in this order:
#
# 1. No folder that a released ChartBook wrote is refused, of any version
#    since 0.0.1, whether its build finished or was stopped: a refusal there
#    stops every project that upgrades.
# 2. No folder of a person's own is taken for ChartBook's on evidence that a
#    person's own Sphinx or MkDocs project also gives. ``conf.py``,
#    ``index.md``, ``mkdocs.yml``, ``_templates/`` or ``_static/`` by their
#    names prove nothing: a hand-written documentation folder has them all.
#
# So each row of the tables below asks for something only a build writes.

#: The pages ChartBook writes under ``cb/``, in a site and in the tree it is built from (0.0.12 and later)
_OUR_PAGES = ("charts", "tables", "dataframes", "pipelines", "notebooks", "models", "files", "download_chart", "download_dataframe", "diagnostics")
#: The page templates every version's theme has had in its ``_templates/``, since 0.0.1
_OUR_TEMPLATES = ("chart_entry_top.md", "chart_entry_bottom.md", "dataframe_manifest.md", "pipeline_manifest.md", "dataframe_entry_top.md")
#: The scripts the themes have had in their ``_static/``
_OUR_SCRIPTS = ("chartbook-freshness.js", "chartbook-custom.js")
#: What only Sphinx writes at the top of the HTML it builds
_ONLY_SPHINX_WRITES = (".buildinfo", ".doctrees", "_sources", "_sphinx_design_static", "genindex.html", "searchindex.js", "objects.inv", "py-modindex.html")
#: Every name a build of some version writes at the top of a site, besides a pipeline's own pages
_AT_THE_TOP_OF_A_SITE = _ONLY_SPHINX_WRITES + (
    "index.html", "search.html", "_static", "_images", "_downloads", "cb", "index.json", ASSISTANT_FILE, "versions",
    # 0.0.1 to 0.0.11, before the pages moved under cb/; and a catalog's of then
    "charts", "charts.html", "dataframes", "dataframes.html", "notebooks", "pipelines.html", "diagnostics.html", "contributing.html",
    # MkDocs
    "404.html", "sitemap.xml", "sitemap.xml.gz", "search", "assets",
    # The React shell (chartbook.writers.react): its data, when it was made, its scripts loaded on demand
    "site.js", "stamp.js", "data", "vendor",
)
#: The names at the top of a build directory or of the theme's copy that a stopped build may have left
_AT_THE_TOP_OF_A_TREE = (
    "_build", "_static", "_templates", "assets", "pages", "cb", "conf.py", "conf.py.j2", "index.md", "charts.md", "mkdocs.yml",
    "index.json", "charts", "dataframes", "notebooks",
)


def _is_our_index(file: Path) -> bool:
    """Whether a file reads as an index a ChartBook build wrote, by its first few thousand characters."""
    try:
        with open(file, encoding="utf-8", errors="replace") as f:
            return '"chartbook/index/' in f.read(4096)
    except OSError:
        return False


def _our_pages_in(cb: Path) -> bool:
    """Whether a ``cb`` folder holds one of the pages or folders ChartBook writes there: a person's own folder of that name does not."""
    return cb.is_dir() and any((cb / (name + suffix)).exists() for name in _OUR_PAGES for suffix in ("", ".md", ".html"))


def _our_files_in(folder: Path, names: tuple) -> bool:
    return any((folder / name).is_file() for name in names)


def _holds_no_file(folder: Path) -> bool:
    """Whether a folder holds folders and no file, to the bottom: nothing in it is anyone's."""
    for _, _, files in os.walk(folder):
        if any(name not in _NOBODYS_FILES for name in files):
            return False
    return True


@functools.lru_cache(maxsize=None)
def _theme_files(sub: str) -> frozenset:
    """The names of the files the packaged themes have in their ``_static`` or ``_templates``, with the logo and favicon a build copies in."""
    package = Path(__file__).parent
    names = {"logo.png", "favicon.ico"}
    for theme in ("docs_src_pipeline", "docs_src_catalog", "docs_src_mkdocs/pipeline", "docs_src_mkdocs/catalog"):
        folder = package / theme / sub
        if folder.is_dir():
            names |= {entry.name for entry in folder.iterdir() if entry.is_file()}
    return frozenset(names)


def _left_of_a_tree(folder: Path) -> bool:
    """Whether a folder holds only what a build's working folder is left with when its build, or its removal, is stopped.

    No file at its top (``conf.py``, ``index.md`` and a page are a
    person's as well as a build's), and each folder at its top is
    ``_build`` (the site tool's own output and cache, generated whoever
    ran it), or a ``_static``, ``assets`` or ``_templates`` whose files are
    the packaged theme's by their names, or a folder that holds no file at
    all (MkDocs's ``pages/`` before a page is written).
    """
    try:
        entries = [entry for entry in os.scandir(folder) if entry.name not in _NOBODYS_FILES and entry.name not in KEPT_IN_A_TREE]
    except OSError:
        return False
    for entry in entries:
        if not entry.is_dir(follow_symlinks=False):
            return False
        if entry.name == "_build":
            continue
        if entry.name in ("_static", "assets", "_templates"):
            theirs = _theme_files("_templates" if entry.name == "_templates" else "_static")
            try:
                inside = [e for e in os.scandir(entry.path) if e.is_file(follow_symlinks=False) and e.name not in _NOBODYS_FILES]
            except OSError:
                return False
            if all(e.name in theirs for e in inside):
                continue
            return False
        if not _holds_no_file(Path(entry.path)):
            return False
    return True


def _of_chartbook(folder: Path) -> bool:
    """Whether a site holds what only ChartBook puts in one, beside what Sphinx or MkDocs write in every site.

    ``cb/`` (0.0.12 and later), the ``charts.html``, ``charts/`` and
    ``dataframes/`` of 0.0.11 and earlier, and ``llms.txt``. Sphinx's
    ``.buildinfo`` and MkDocs's ``sitemap.xml.gz`` alone are in a person's
    own site as well (``sphinx-build -b html handbook docs`` for GitHub
    Pages), which is no build's of ChartBook's to replace.
    """
    return any((folder / name).exists() for name in ("cb", "charts.html", "charts", "dataframes", "llms.txt"))


def _left_of_a_site(folder: Path) -> bool:
    """Whether a folder holds only what a Sphinx site is left with when its copy, or its removal, is stopped.

    Every name at its top is one a build writes there, and one of them is
    Sphinx's alone: ``index.html`` with ``_static/`` is a hand-written
    site as well.
    """
    names = held(folder, _NO_REASON_IN_A_SITE)
    return bool(names) and all(name in _AT_THE_TOP_OF_A_SITE for name in names) and any(name in _ONLY_SPHINX_WRITES for name in names)


#: How a folder is known as ChartBook's own, by what kind it is: each row is
#: evidence that only a build leaves, and says which versions or which
#: state of a build it is for. One row is enough. A test holds each to a
#: listing of a real folder (``tests/test_pre_release_0_6_0_audit_21.py``).
EVIDENCE: dict = {
    "site": (
        ("0.6.0 and later, finished or stopped: the file a build leaves before it fills the folder",
         lambda folder: (folder / OWN_FILE).is_file()),
        ("0.2 to 0.6.0, either site tool, finished: the index.json a build writes beside the site",
         lambda folder: _is_our_index(folder / "index.json")),
        ("every version's Sphinx site since 0.0.1 (cb/ came after 0.0.11), finished, or stopped once its top was "
         "copied: .buildinfo, which Sphinx writes in every HTML build and no hand-written folder has",
         lambda folder: (folder / ".buildinfo").is_file() and _of_chartbook(folder)),
        ("a MkDocs site stopped before its index.json was written: what MkDocs alone writes",
         lambda folder: ((folder / "sitemap.xml.gz").is_file() or (folder / "search" / "search_index.json").is_file()) and _of_chartbook(folder)),
        ("0.0.12 and later, a copy or a removal stopped part-way: cb/ holding the pages ChartBook writes there",
         lambda folder: _our_pages_in(folder / "cb")),
        ("any version, a copy or a removal of a Sphinx site stopped part-way: nothing at its top but what a build "
         "writes there, some of it Sphinx's alone, and some ChartBook's",
         lambda folder: _left_of_a_site(folder) and _of_chartbook(folder)),
        ("a build stopped as it began: folders and no file",
         _holds_no_file),
    ),
    "build": (
        ("0.6.0 and later, finished or stopped: the file a build leaves before it fills the folder",
         lambda folder: (folder / OWN_FILE).is_file()),
        ("0.2 and later, an incremental build's tree: its record of what it was built from",
         lambda folder: (folder / STATE_FILE).is_file()),
        ("0.2 and later, either site tool: the hash cache and the full index a build keeps in its tree",
         lambda folder: (folder / ".chartbook-hash-cache.json").is_file() or _is_our_index(folder / "index.json")),
        ("any version, a Sphinx tree kept or stopped: _templates/ holding the theme's page templates",
         lambda folder: _our_files_in(folder / "_templates", _OUR_TEMPLATES)),
        ("any version, stopped before conf.py was rendered: the theme's own conf.py.j2 or scripts",
         lambda folder: (folder / "conf.py.j2").is_file() or _our_files_in(folder / "_static", _OUR_SCRIPTS)),
        ("0.0.12 and later, a tree stopped or half removed: cb/ holding the pages ChartBook writes there",
         lambda folder: _our_pages_in(folder / "cb")),
        ("a MkDocs tree stopped before mkdocs.yml was written: pages/ holding ChartBook's pages or the theme's scripts",
         lambda folder: _our_pages_in(folder / "pages" / "cb") or _our_files_in(folder / "pages" / "_static", _OUR_SCRIPTS)),
        ("any version, a build or the cleanup after it stopped part-way: only the site tool's output and the theme's files",
         _left_of_a_tree),
    ),
    "theme": (
        ("0.6.0 and later, finished or stopped: the file a build leaves before it fills the folder",
         lambda folder: (folder / OWN_FILE).is_file()),
        ("every version's Sphinx theme since 0.0.1: conf.py.j2, the template a build renders conf.py from",
         lambda folder: (folder / "conf.py.j2").is_file()),
        ("every version's theme, either site tool: _templates/ holding the theme's page templates",
         lambda folder: _our_files_in(folder / "_templates", _OUR_TEMPLATES)),
        ("a copy or a removal stopped part-way: _static/ holding the theme's scripts",
         lambda folder: _our_files_in(folder / "_static", _OUR_SCRIPTS)),
        ("a copy or a removal stopped part-way: only folders of the theme's own files",
         _left_of_a_tree),
    ),
}


def known_as(kind: str, directory: Path) -> str:
    """Which row of :data:`EVIDENCE` says a folder is ChartBook's own, in that row's words; empty when none does."""
    directory = Path(directory)
    for said, test in EVIDENCE[kind]:
        try:
            if test(directory):
                return said
        except OSError:
            continue
    return ""


def looks_like_build_tree(directory: Path) -> bool:
    """Tell whether a directory was written by a ChartBook build, of any version, finished or stopped (:data:`EVIDENCE`)."""
    return bool(known_as("build", directory))


def looks_like_site(directory: Path) -> bool:
    """Tell whether a directory is a site a ChartBook build wrote, of any version, finished or stopped (:data:`EVIDENCE`)."""
    return bool(known_as("site", directory))


def looks_like_theme_copy(directory: Path) -> bool:
    """Tell whether a directory is the copy of the theme a ChartBook build works from (:data:`EVIDENCE`)."""
    return bool(known_as("theme", directory))


#: Each folder a build is given: what one that holds someone else's files is
#: not, what a build does with it, the names at its top a build may have
#: left, and those that are a person's and are kept.
_FOLDERS = {
    "site": ("a ChartBook site", "replaces the site in its output directory", _AT_THE_TOP_OF_A_SITE, _NO_REASON_IN_A_SITE),
    "build": ("a ChartBook build directory", "empties its build directory", _AT_THE_TOP_OF_A_TREE, KEPT_IN_A_TREE),
    "theme": ("the copy of the theme a ChartBook build works from", "empties that folder", _AT_THE_TOP_OF_A_TREE, KEPT_IN_A_TREE),
}

#: What to do about it, for `chartbook docs build`, which takes each folder as an option
DOCS_BUILD_ADVICE = {
    "site": "build the site in another folder: `chartbook docs build SOME_OTHER_FOLDER`",
    "build": "name another folder with --docs-build-dir",
    "theme": "name another folder with --temp-docs-src-dir",
}


def _refuse_folders_inside_the_site(site: Optional[Path], others, advice: dict) -> None:
    """Refuse a build or theme folder that is the site's folder, holds it, or is in it.

    A build empties those folders and replaces the site: one that is the
    other, or holds it, took what a person keeps in a site (``.git``,
    ``CNAME``) with it, and one inside the site came out in it.
    """
    if site is None:
        return
    plain_site = Path(os.path.realpath(site))
    for kind, folder in others:
        if folder is None:
            continue
        plain = Path(os.path.realpath(folder))
        if plain == plain_site or plain.is_relative_to(plain_site) or plain_site.is_relative_to(plain):
            how = "is" if plain == plain_site else ("is inside" if plain.is_relative_to(plain_site) else "holds")
            raise ValueError(
                f"The {kind} folder {folder} {how} the site's folder {site}: a build empties the one and replaces "
                f"the other, and would remove what is kept in the site (.git, CNAME). Nothing was changed. "
                f"Give it a folder of its own, beside the site, or {advice[kind]}."
            )


def refuse_files_not_chartbooks(site: Path, build: Path, theme: Path, advice: Optional[dict] = None) -> None:
    """Refuse a build whose folders hold files that no ChartBook build wrote, before anything is written or removed.

    A build replaces the site in its output directory and empties its
    build directory and the folder it copies the theme into. A folder that
    is not there, or holds nothing, is the build's to make; so is a site's
    folder that holds only what a person keeps at its top
    (:data:`KEPT_IN_A_SITE`), which every build leaves there. One that
    holds anything else must be known as ChartBook's own by a row of
    :data:`EVIDENCE`: otherwise the files in it are someone's, a
    hand-written ``docs/`` beside a catalog's ``catalog.toml`` for one,
    and a build would remove them.

    :param advice: What to do other than move the files, by ``"site"``,
        ``"build"`` and ``"theme"``; :data:`DOCS_BUILD_ADVICE` by default.
    :raises ValueError: If one of them holds someone else's files, naming
        the folder, some of what it holds, and what to do.
    """
    advice = DOCS_BUILD_ADVICE if advice is None else advice
    _refuse_folders_inside_the_site(site, (("build", build), ("theme", theme)), advice)
    for kind, folder in (("site", site), ("build", build), ("theme", theme)):
        if folder is None:
            continue
        folder = Path(folder)
        is_not, what_happens, a_build_writes, kept = _FOLDERS[kind]
        if folder.exists() and not folder.is_dir():
            raise ValueError(
                f"{folder} is a file, and a build {what_happens}. Nothing was changed. "
                f"Move it elsewhere, or {advice[kind]}."
            )
        names = held(folder, kept)
        if not names or known_as(kind, folder):
            continue
        shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        # Not one of the shapes a build is known to leave, and yet all of it is named as a build names things
        leftover = (
            " If a build that was stopped left this folder, and nothing in it is yours, delete what is in it and build "
            "again (keep .git and CNAME, if they are there)."
            if all(name in a_build_writes for name in names) else ""
        )
        raise ValueError(
            f"{folder} holds files that ChartBook did not write ({shown}). It is not {is_not}, and a build "
            f"{what_happens}. Nothing was changed. Move them elsewhere, or {advice[kind]}.{leftover}"
        )


def check_build_tree(build_dir: Path) -> None:
    """Refuse a build directory that holds something that is not a build tree.

    Called first, before anything is read or hashed, so that the error
    comes before the work.

    :raises ValueError: If *build_dir* holds unrelated files.
    """
    build_dir = Path(build_dir)
    if build_dir.exists() and any(build_dir.iterdir()) and not looks_like_build_tree(build_dir):
        raise ValueError(
            f"{build_dir} exists and is not a ChartBook build directory, "
            f"so an incremental build will not write into it. Move what it holds elsewhere, "
            f"or give the build an empty or new directory to build in."
        )


def prepare_build_tree(build_dir: Path, fresh: bool) -> None:
    """Make the build tree ready to be synced into.

    A fresh build empties it. A directory holding something that is not a
    ChartBook build tree is never emptied; that is an error instead.

    :raises ValueError: If *build_dir* holds unrelated files.
    """
    build_dir = Path(build_dir)
    check_build_tree(build_dir)
    if build_dir.exists() and any(build_dir.iterdir()):
        if fresh:
            # Marked first, for a tree of an earlier version that has no mark, and the mark removed last:
            # stopped part-way, what is left is still known
            mark_own(build_dir)
            remove_own(build_dir, keep=KEPT_IN_A_TREE, ignore_errors=False)
    build_dir.mkdir(parents=True, exist_ok=True)
    mark_own(build_dir)
    gitignore = build_dir / GITIGNORE_FILE
    if not gitignore.is_file():
        gitignore.write_text("*\n", encoding="utf-8", newline="\n")


#: Suffixes of the files Sphinx turns into pages.
PAGE_SUFFIXES = (".md", ".ipynb", ".rst")


@dataclass
class SyncResult:
    """What a sync changed in the destination tree.

    Attributes:
        written: Files copied across, new or changed. Relative paths.
        added: The subset of *written* that did not exist before.
        deleted: Files removed because the source no longer has them.
        unchanged: How many files were identical and left alone.
    """

    written: list[Path] = field(default_factory=list)
    added: list[Path] = field(default_factory=list)
    deleted: list[Path] = field(default_factory=list)
    unchanged: int = 0

    @property
    def pages_added_or_removed(self) -> bool:
        """True if the set of pages changed, not just what some of them say.

        Sphinx re-renders a page only when its own source changes, so a page
        that appears or disappears leaves every other page's navigation
        stale, and Sphinx never deletes the HTML of a page that is gone.
        """
        return bool(self.deleted) or any(
            path.suffix in PAGE_SUFFIXES for path in self.added
        )


def _is_under(path: Path, ancestors: frozenset[str]) -> bool:
    """True if a relative path equals, or lies beneath, any of *ancestors*.

    :param ancestors: Relative paths in POSIX form.
    """
    parts = path.parts
    return any("/".join(parts[:n]) in ancestors for n in range(1, len(parts) + 1))


def sync_tree(
    source: Path,
    destination: Path,
    preserve: Iterable[Path] = (),
    same: Optional[Callable[[Path, Path], bool]] = None,
    keep_time: bool = False,
) -> SyncResult:
    """Make *destination* mirror *source*, touching only what differs.

    A file identical to its counterpart is left alone, modification time
    included. A file in *destination* with no counterpart is deleted unless
    it is preserved.

    :param source: The tree to mirror.
    :param destination: The tree to update in place.
    :param preserve: Paths relative to *destination* to leave alone even
        though *source* lacks them. A directory covers everything under it.
    :param same: Decides whether two existing files are identical. Defaults
        to a byte-for-byte comparison.
    :param keep_time: Whether a copy is given its source's time, which
        :func:`same_as_copied` reads.
    """
    source, destination = Path(source), Path(destination)
    preserve = frozenset(Path(p).as_posix() for p in preserve)
    if same is None:
        same = lambda a, b: filecmp.cmp(a, b, shallow=False)  # noqa: E731
    result = SyncResult()

    wanted = set()
    names: dict = {}  # each destination folder's names as the disk spells them

    def spelled_otherwise(file: Path) -> bool:
        """Whether *file* is there under another spelling: on a disk that ignores case, a.png when A.png is asked for."""
        if file.parent not in names:
            names[file.parent] = set(os.listdir(file.parent))
        return file.name not in names[file.parent]

    for src_file in _walk_files(source):
        relative = src_file.relative_to(source)
        wanted.add(relative)
        dst_file = destination / relative
        existed = dst_file.is_file()
        if existed and spelled_otherwise(dst_file):
            # Copied over, it would keep the old spelling, and be removed below as a file the source does not have
            dst_file.unlink()
            names.pop(dst_file.parent, None)
            existed = False
        if existed and same(src_file, dst_file):
            result.unchanged += 1
            continue
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src_file, dst_file)
        if keep_time:
            give_time_of(src_file, dst_file)
        result.written.append(relative)
        if not existed:
            result.added.append(relative)

    for dst_file in _walk_files(destination):
        relative = dst_file.relative_to(destination)
        if relative in wanted or _is_under(relative, preserve):
            continue
        dst_file.unlink()
        result.deleted.append(relative)

    # Directories emptied by the deletions above
    for root, dirs, files in os.walk(destination, topdown=False):
        root_path = Path(root)
        if root_path == destination or _is_under(
            root_path.relative_to(destination), preserve
        ):
            continue
        if not any(root_path.iterdir()):
            root_path.rmdir()
    return result


def give_time_of(source_file: Path, destination_file: Path) -> None:
    """Give a copy its source's time of change, by which :func:`same_as_copied` knows it; a disk that refuses costs a reading later."""
    try:
        os.utime(destination_file, ns=(time.time_ns(), source_file.stat().st_mtime_ns))
    except OSError:
        pass


def same_bytes(source_file: Path, destination_file: Path) -> bool:
    """Whether a copy holds its source's bytes; one that does is given its time, so the next build need not read it."""
    if not filecmp.cmp(source_file, destination_file, shallow=False):
        return False
    give_time_of(source_file, destination_file)
    return True


def same_as_copied(source_file: Path, destination_file: Path) -> bool:
    """Sameness test for rendered output: the size and time the copy was given, else its bytes.

    Used to copy built HTML to the output directory without reading every
    file. Sphinx rewrites a page only when it re-renders it, so an untouched
    page and its copy (``sync_tree(keep_time=True)``) have one time. A copy
    changed since, by ``git checkout`` of an older site, say, has another,
    and is read: newer is not the same.
    """
    src, dst = source_file.stat(), destination_file.stat()
    if src.st_size != dst.st_size:
        return False
    return src.st_mtime_ns == dst.st_mtime_ns or same_bytes(source_file, destination_file)


def snapshot_inputs(manifest: dict, project_dir: Path) -> dict[str, Optional[tuple]]:
    """Stat everything a build of this project reads.

    Two snapshots differing means a rebuild might produce something
    different. Used by watch mode to notice edits; which pipelines actually
    need regenerating is still decided by :func:`plan_build`.

    :param manifest: The top-level loaded manifest.
    :param project_dir: The directory holding its ``chartbook.toml``.
    :returns: Mapping of path to (mtime in ns, size), or None if missing.
    """
    project_dir = Path(project_dir)
    files = {project_dir / ("catalog.toml" if (project_dir / "catalog.toml").is_file() else "chartbook.toml")}
    stores = manifest.get("stores")
    if stores is not None:
        files.update(stores.all_snapshot_files())
    # The look is the settings' ([site]): a change to either file is a change of every page
    from chartbook.config import get_global_settings_path, get_system_settings_path

    files.update((get_global_settings_path(), get_system_settings_path()))
    for key in ("logo", "favicon"):
        declared = manifest.get("project", {}).get(key)
        if declared:
            files.add(project_dir / declared)
    for pipeline_id in _working_pipeline_ids(manifest):
        files.update(pipeline_input_files(get_pipeline_manifest(manifest, pipeline_id)))
    return {str(path): _stamp(path) for path in sorted(files)}


def describe_changes(before: dict, after: dict, limit: int = 3) -> str:
    """Name the files that differ between two snapshots, briefly."""
    changed = sorted(
        path
        for path in set(before) | set(after)
        if before.get(path) != after.get(path)
    )
    names = [Path(path).name for path in changed[:limit]]
    more = len(changed) - len(names)
    return ", ".join(names) + (f" and {more} more" if more > 0 else "")


def watch(
    build: Callable[[], None],
    snapshot: Callable[[], dict],
    interval: float = 1.0,
    echo: Callable[[str], None] = print,
    sleep: Optional[Callable[[float], None]] = None,
    max_polls: Optional[int] = None,
) -> int:
    """Build, then rebuild whenever the project's inputs change.

    A thin polling loop: no file-system notification service, no server, no
    process other than this one. It ends on Ctrl-C.

    A failed build is reported and the loop carries on, since the commonest
    cause is a file caught half-saved.

    :param build: Runs one build. May raise, or exit, on failure.
    :param snapshot: Returns the current state of the inputs (see
        :func:`snapshot_inputs`). May raise while a manifest is mid-edit;
        the problem is reported once and the loop waits for it to clear.
    :param interval: Seconds between checks.
    :param echo: Receives progress lines.
    :param sleep: Waits between checks. Defaults to ``time.sleep``.
    :param max_polls: Stop after this many checks. None means until Ctrl-C.
    :returns: The number of builds run, including the first.
    """

    def run_build() -> None:
        started = time.monotonic()
        try:
            build()
        except KeyboardInterrupt:
            raise
        except SystemExit:
            # The build already printed why it stopped
            echo("Build failed. Still watching.")
        except Exception as error:  # noqa: BLE001 - said, and watched on
            echo(f"Build failed: {error}. Still watching.")
        else:
            echo(f"Built in {time.monotonic() - started:.1f}s.")

    unreadable = {"error": None}

    def take_snapshot(previous: dict) -> dict:
        try:
            current = snapshot()
        except Exception as error:  # noqa: BLE001 - said once, below
            # Usually a manifest caught mid-edit. Say so once, since nothing
            # can be rebuilt until it loads, and look again at the next poll.
            if str(error) != unreadable["error"]:
                unreadable["error"] = str(error)
                echo(f"Cannot read the project: {error}. Waiting for it to be fixed.")
            return previous
        unreadable["error"] = None
        return current

    if sleep is None:
        sleep = time.sleep

    builds = 1
    # Before the first build too: an edit saved while it runs is picked up at the next poll
    seen = take_snapshot({})
    run_build()
    echo(f"Watching for changes every {interval:g}s. Press Ctrl-C to stop.")
    polls = 0
    try:
        while max_polls is None or polls < max_polls:
            sleep(interval)
            polls += 1
            current = take_snapshot(seen)
            if current == seen:
                continue
            echo(f"Changed: {describe_changes(seen, current)}. Rebuilding...")
            # Recorded before building, so an edit made while the build
            # runs still differs at the next poll and is picked up then
            seen = current
            run_build()
            builds += 1
    except KeyboardInterrupt:
        echo("Stopped watching.")
    return builds
