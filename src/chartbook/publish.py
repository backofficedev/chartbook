"""
Copy publishable files to a publish directory.
"""

import contextlib
import json
import re
import os
import shutil
import time
import warnings
from datetime import timezone
from pathlib import Path
from typing import Optional, Union

import tomli_w

from chartbook import jsonfile, looking
from chartbook.manifest import (
    PUBLISHED_CODE_TIME,
    find_latest_code_change,
    find_latest_source_modification,
    _working_pipeline_ids,
    get_pipeline_manifest,
    load_manifest,
)
from chartbook.utils import copy_according_to_plan, current_notebook


def convert_paths_to_strings(obj):
    """Recursively convert all pathlib.Path objects to strings in a nested data structure.

    :param obj: The object to process, which may contain nested dictionaries, lists, and Path objects.
    :type obj: any
    :returns: The processed object with all Path objects converted to strings.
    :rtype: any
    """
    if isinstance(obj, Path):
        return str(obj)
    elif isinstance(obj, dict):
        return {key: convert_paths_to_strings(value) for key, value in obj.items()}
    elif isinstance(obj, list):
        return [convert_paths_to_strings(item) for item in obj]
    elif isinstance(obj, tuple):
        return tuple(convert_paths_to_strings(item) for item in obj)
    else:
        return obj


INTERNAL_TOP_LEVEL_KEYS = ("base_dir", "pipeline_base_dir")

#: How the ``dodo.py`` that stands in for the project's own begins
STAND_IN_DODO = "## Contents censored."

#: The file a publish leaves in a folder it made, or emptied, to stage
#: into: the next publish empties the folder again
PUBLISH_MARK = ".chartbook-publish"
PUBLISH_MARK_TEXT = (
    "This folder was staged by `chartbook publish`. The next publish into it empties it first, "
    "so put nothing of your own here.\n"
)

#: What the staged charts that are drawn from another pipeline print of it, by chart: a staged folder has no
#: chartbook.lock to read it from, and a review of the chart is of those words too
PUBLISHED_WORDS = ".chartbook-words.json"


def words_staged(folder: Union[str, Path], chart: Optional[str]) -> Optional[dict]:
    """What a *chart* staged in *folder* prints of the pipeline it is drawn from (:func:`chartbook.textcharts.drawn_words`); None where no publish said it."""
    try:
        return jsonfile.loads((Path(folder) / PUBLISHED_WORDS).read_text(encoding="utf-8"))[chart]
    except (OSError, ValueError, LookupError, TypeError):
        return None


def _stage_the_words(of: dict, publish_dir: Path, base_dir: Path) -> None:
    """Write :data:`PUBLISHED_WORDS`, where the project, *of*, has a chart that prints words of another pipeline."""
    from chartbook import hashing, textcharts

    if not any(textcharts.is_text(entry, name) and ":" in str(entry.get("data")) for name, entry in (of.get("charts") or {}).items()):
        (Path(publish_dir) / PUBLISHED_WORDS).unlink(missing_ok=True)
        return
    manifest = {**load_manifest(base_dir=publish_dir), "base_dir": base_dir}
    words = {}
    for name, entry in (manifest.get("charts") or {}).items():
        if textcharts.is_text(entry, name) and ":" in str(entry.get("data")):
            with contextlib.suppress(OSError):  # not known here either: a check of the project says so
                words[name] = hashing.words_drawn(name, entry, manifest, base_dir)
    if words:
        (Path(publish_dir) / PUBLISHED_WORDS).write_text(jsonfile.dumps(words, indent=2) + "\n", encoding="utf-8", newline="\n")
    else:
        (Path(publish_dir) / PUBLISHED_WORDS).unlink(missing_ok=True)


def _staged_before(target: Path, in_project: bool) -> bool:
    """Whether a publish staged into *target*: it holds the publish's mark.

    Inside the project, a folder that holds the stand-in ``dodo.py`` of a
    publish that left no mark was staged too.
    """
    if (target / PUBLISH_MARK).is_file():
        return True
    if not in_project:
        return False
    try:
        with open(target / "dodo.py", encoding="utf-8", errors="replace") as f:
            return f.read(len(STAND_IN_DODO)) == STAND_IN_DODO
    except OSError:
        return False


def refuse_a_publish_dir_in_the_way(publish_dir: Path, base_dir: Path) -> bool:
    """Refuse to stage where staging would write over the project's own files, before anything is written.

    Staging writes a revised ``chartbook.toml``, and a ``dodo.py`` that
    stands in for the project's where it has one, besides the files it
    copies. So the folder
    it stages into is never the project's folder, nor one that holds it;
    and inside the project it is a folder that is not there yet, an empty
    one, or one an earlier publish staged into (it holds the publish's
    mark), as the default ``_output/to_be_published`` is.
    ``chartbook publish --publish-dir FOLDER`` stages into
    ``FOLDER/<pipeline id>``, so ``--publish-dir ..`` in a pipeline whose
    ID is its folder's name named the project itself.

    :returns: Whether an earlier publish staged into the folder, so this
        one empties it first.
    :raises ValueError: If *publish_dir* is such a folder.
    """
    from chartbook.identity import _same_folder

    target, project = Path(publish_dir).resolve(), Path(base_dir).resolve()
    option = "`chartbook publish --publish-dir FOLDER` stages into FOLDER/<pipeline id>"
    if _same_folder(target, project):
        raise ValueError(
            f"The publish directory, {target}, is the project's own folder: staging would write its stand-in dodo.py "
            f"and a revised chartbook.toml over the project's. Nothing was changed. {option}: name a folder that gives "
            f"another, or leave the option out to stage into _output/to_be_published."
        )
    if any(_same_folder(target, parent) for parent in project.parents):
        raise ValueError(
            f"The publish directory, {target}, holds the project's folder, {project}: staging would write a dodo.py, "
            f"a chartbook.toml and the project's files beside it. Nothing was changed. {option}: name a folder that "
            f"gives another, or leave the option out to stage into _output/to_be_published."
        )
    in_project = any(_same_folder(project, parent) for parent in target.parents)
    if not in_project and not target.is_dir():
        return False
    if target.exists() and not target.is_dir():
        raise ValueError(f"The publish directory, {target}, is a file of the project. Nothing was changed. {option}.")
    names = sorted(entry.name for entry in target.iterdir()) if target.is_dir() else []
    if not names:
        return False
    staged_before = _staged_before(target, in_project)
    if in_project and not staged_before:
        shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        raise ValueError(
            f"The publish directory, {target}, is a folder of the project that no publish staged into ({shown}): "
            f"staging would write over what it holds. Nothing was changed. {option}: name a folder that gives "
            f"another, or leave the option out to stage into _output/to_be_published."
        )
    return staged_before


def strip_internal_keys(obj, _top_level=True):
    """Recursively drop loader-derived keys (underscore-prefixed, machine paths).

    :param obj: The manifest structure to clean.
    :returns: A copy without internal keys, safe to serialize as a v2 manifest.
    """
    if isinstance(obj, dict):
        return {
            key: strip_internal_keys(value, _top_level=False)
            for key, value in obj.items()
            if not (isinstance(key, str) and key.startswith("_"))
            and not (_top_level and key in INTERNAL_TOP_LEVEL_KEYS)
        }
    elif isinstance(obj, list):
        return [strip_internal_keys(item, _top_level=False) for item in obj]
    return obj


def create_dodo_file_with_mod_date(date, dodo_path, publish_dir):
    """Create a Python file named 'dodo.py' with specified content and set its modification date.

    :param date: The desired modification date for the file.
    :type date: datetime.datetime
    :param dodo_path: The path of the original dodo file, relative to the project, to
        reference in the content: never a path of the publisher's disk.
    :type dodo_path: str
    :param publish_dir: The directory where the 'dodo.py' file will be created.
    :type publish_dir: str

    .. note::
       The function creates the specified directory if it does not exist. The content of the file will include a reference to the original file at `dodo_path`.

    Examples
    --------

    ```python
    mod_date = datetime.datetime(2023, 11, 20, 14, 0)  # Example date
    create_dodo_file_with_mod_date(mod_date, "dodo.py", "_output/to_be_published")
    ```
    """

    # Define the filename and content
    filename = "dodo.py"
    content = f"{STAND_IN_DODO} See original file here: {dodo_path}"

    # Create the publish directory if it doesn't exist
    Path(publish_dir).mkdir(parents=True, exist_ok=True)

    # Write the content to create the file
    file_path = Path(publish_dir) / filename
    with open(file_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)  # Write the specified content to the file

    # Convert the datetime object to a timestamp
    timestamp = time.mktime(date.timetuple())

    # Set the modification time of the file
    os.utime(file_path, (timestamp, timestamp))

    # print(f"File '{filename}' created in '{publish_dir}' with modification date set to {date}.")


def get_pipeline_publishing_plan(manifest, publish_dir):
    """Generate a publishing plan mapping source files to destination paths.

    :param manifest: The manifest dictionary containing pipeline configuration.
    :type manifest: dict
    :param publish_dir: The directory where files will be published.
    :type publish_dir: Path
    :returns: A dictionary mapping source paths to destination paths.
    :rtype: dict
    """
    pipeline_ids = _working_pipeline_ids(manifest)
    publishing_plan = {}
    entries_kept_back: dict[int, list] = {}

    def _add_file_to_plan(base_dir, file_path):
        if (file_path == "") or (file_path is None):
            return
        from chartbook import hashing

        # Lexically, not resolved: a link in the folder (`_data` on another disk,
        # `latest.parquet` to `v2/…`) is staged where the manifest says it is
        base_absolute = Path(os.path.abspath(base_dir))
        found = hashing.find_files(base_dir / file_path)
        if found is None:
            return
        kept_back = set() if found.single else _kept_back(base_dir, pipeline_manifest, found.root)
        for candidate in found.files:
            if kept_back and os.path.realpath(candidate) in kept_back:
                continue  # the folder or the glob is published, and this file of it has an entry that says it is not
            full_path = candidate.resolve()
            if not full_path.is_file():
                continue
            try:
                try:
                    rel = Path(os.path.abspath(candidate)).relative_to(base_absolute)
                except ValueError:
                    # Declared by a path that reaches the folder another way (/tmp for
                    # /private/tmp, c:\ for C:\): where it is in the folder, resolved
                    rel = full_path.relative_to(base_dir.resolve())
            except ValueError:
                def _clean_parts(parts):
                    return [
                        part for part in parts
                        if part not in ("", ".", "..", "/", "\\")
                        and not part.endswith((":", "/", "\\"))
                        and not hashing.is_pattern(part)
                    ]

                if found.single:
                    safe_parts = _clean_parts(Path(file_path).parts)
                    rel = Path("_external", *safe_parts) if safe_parts else Path("_external", full_path.name)
                else:
                    root_resolved = found.root.resolve()
                    try:
                        inner = full_path.relative_to(root_resolved)
                    except ValueError:
                        inner = Path(full_path.name)
                    root_parts = _clean_parts(found.root.parts)
                    rel = Path("_external", *root_parts, inner) if root_parts else Path("_external", inner)
                taken = {str(place).casefold() for source, place in publishing_plan.items() if source != Path(os.path.abspath(candidate))}
                if str(publish_dir / rel).casefold() in taken:
                    # `../data/a.csv` and `../../data/a.csv` are both data/a.csv without their dots: the second has a mark of its own folder
                    import hashlib

                    where = hashlib.sha256(str(Path(os.path.abspath(candidate)).parent).encode("utf-8", "surrogateescape")).hexdigest()[:8]
                    rel = rel.with_name(f"{rel.stem}-{where}{rel.suffix}")
            dest = publish_dir / rel
            if dest.resolve() != full_path:
                # By the path as declared: a link and its target, both declared, are both staged
                publishing_plan[Path(os.path.abspath(candidate))] = dest

    def _kept_back(base_dir, pipeline_manifest, within=None):
        """The files of the entries that say ``publish = false``, by where they really are.

        :param within: The folder of an entry that is published: a folder that is kept back further up says nothing of
            one inside it that is declared to be published. A file or a pattern that is kept back always counts.
        """
        from chartbook import hashing
        from chartbook.refs import KIND_TABLES

        if id(pipeline_manifest) not in entries_kept_back:  # found once: each folder that is published asks
            entries_kept_back[id(pipeline_manifest)] = [
                (os.path.realpath(found.root) if os.path.isdir(base_dir / declared) else None, {os.path.realpath(one) for one in found.files})
                for table in KIND_TABLES.values()
                for entry in (pipeline_manifest.get(table) or {}).values()
                if isinstance(entry, dict) and entry.get("publish") is False
                for key, declared in entry.items()
                if (key == "path" or key.endswith("_path")) and isinstance(declared, str) and declared
                and (found := hashing.find_files(base_dir / declared)) is not None
            ]
        inside = os.path.realpath(within) if within is not None else ""
        return {one for folder, files in entries_kept_back[id(pipeline_manifest)] if folder is None or not inside.startswith(os.path.join(folder, "")) for one in files}

    def _add_scripts_of(base_dir, html_path, pipeline_manifest):
        """The scripts, styles and pictures an ``.html`` exhibit loads from files in the project beside it.

        Staged without them, it was an empty box, or a report with no pictures.

        Not one that an entry with ``publish = false`` holds: a chart that loads its data from it does not publish it.
        """
        from chartbook import hashing
        from chartbook.sitefiles import files_beside, scripts_beside

        if not isinstance(html_path, str) or not html_path.lower().endswith((".html", ".htm")) or hashing.is_pattern(html_path):
            return
        page = base_dir / html_path
        # By where each is, once: a script is asked for by both
        beside = dict.fromkeys(map(Path, (*scripts_beside(page, base_dir)[0].values(), *files_beside(page, base_dir)[0])))
        kept_back = _kept_back(base_dir, pipeline_manifest) if beside else set()
        for file in beside:
            if hashing.escapes(file, base_dir) is not None:
                continue
            if os.path.realpath(file) not in kept_back:
                _add_file_to_plan(base_dir, os.path.relpath(file, base_dir))
                continue
            warnings.warn(
                f"{html_path} loads {Path(os.path.relpath(file, base_dir)).as_posix()}, which publish = false keeps back: what is "
                f"published may not show whole.",
                UserWarning, stacklevel=2,
            )

    for pipeline_id in pipeline_ids:
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        pipeline_base_dir = Path(pipeline_manifest["pipeline_base_dir"])

        # Add README, chartbook.toml, logo, favicon, and site_dir pages
        _add_file_to_plan(
            pipeline_base_dir, pipeline_manifest["project"]["readme"]
        )
        _add_file_to_plan(pipeline_base_dir, "chartbook.toml")
        for key in ("logo", "favicon"):
            _add_file_to_plan(pipeline_base_dir, pipeline_manifest["project"].get(key))
        site_dir = pipeline_manifest["project"].get("_resolved_site_dir")
        if site_dir and Path(site_dir).is_dir():
            _add_file_to_plan(pipeline_base_dir, str(Path(site_dir)))

        # Process dataframes (publish != false)
        for dataframe_id, dataframe_manifest in (pipeline_manifest.get("dataframes") or {}).items():
            if not isinstance(dataframe_manifest, dict) or dataframe_manifest.get("publish") is False:
                continue
            for key in ("path", "excel_path"):
                _add_file_to_plan(pipeline_base_dir, dataframe_manifest.get(key))
            if dataframe_manifest.get("_doc_mode") == "path":
                _add_file_to_plan(pipeline_base_dir, dataframe_manifest.get("docs_path"))
            for series in (dataframe_manifest.get("series") or {}).values():
                if isinstance(series, dict):
                    _add_file_to_plan(pipeline_base_dir, series.get("docs_path"))

        # Process charts (publish != false)
        for chart_id, chart_manifest in (pipeline_manifest.get("charts") or {}).items():
            if not isinstance(chart_manifest, dict) or chart_manifest.get("publish") is False:
                continue
            for key in ("path", "preview_path", "excel_path"):
                _add_file_to_plan(pipeline_base_dir, chart_manifest.get(key))
            for key in ("path", "preview_path"):
                _add_scripts_of(pipeline_base_dir, chart_manifest.get(key), pipeline_manifest)
            if chart_manifest.get("_doc_mode") == "path":
                _add_file_to_plan(pipeline_base_dir, chart_manifest.get("docs_path"))

        # Process tables (publish != false)
        for table_id, table_manifest in (pipeline_manifest.get("tables") or {}).items():
            if not isinstance(table_manifest, dict) or table_manifest.get("publish") is False:
                continue
            for key in ("path", "data_path", "preview_path"):
                _add_file_to_plan(pipeline_base_dir, table_manifest.get(key))
            for key in ("path", "preview_path"):
                _add_scripts_of(pipeline_base_dir, table_manifest.get(key), pipeline_manifest)
            if table_manifest.get("_doc_mode") == "path":
                _add_file_to_plan(pipeline_base_dir, table_manifest.get("docs_path"))

        # Process notebooks (publish != false)
        for notebook_id, notebook_manifest in (pipeline_manifest.get("notebooks") or {}).items():
            if not isinstance(notebook_manifest, dict) or notebook_manifest.get("publish") is False:
                continue
            _add_file_to_plan(pipeline_base_dir, notebook_manifest.get("path"))

        # Notes, models, files, and claims (publish != false)
        for note_manifest in (pipeline_manifest.get("notes") or {}).values():
            if isinstance(note_manifest, dict) and note_manifest.get("publish") is not False:
                _add_file_to_plan(pipeline_base_dir, note_manifest.get("path"))
        for section, keys in (
            ("models", ("path", "metrics_path", "docs_path")),
            ("files", ("path", "docs_path")),
            ("claims", ("body_path", "data_path", "table_path", "docs_path")),
        ):
            for entry in (pipeline_manifest.get(section) or {}).values():
                if not isinstance(entry, dict) or entry.get("publish") is False:
                    continue
                for key in keys:
                    _add_file_to_plan(pipeline_base_dir, entry.get(key))

    return publishing_plan


def copy_publishable_pipeline_files(manifest, base_dir, publish_dir, verbose=False):
    """Copy unaligned files to the publishing directory and Sphinx templates.

    :param manifest: Manifest for the files to be copied.
    :type manifest: dict
    :param base_dir: The base directory where source files are located.
    :type base_dir: Path
    :param publish_dir: The directory where files will be published.
    :type publish_dir: Path
    :param verbose: Whether to print messages about copied files. Default is False.
    :type verbose: bool
    """
    # Copy unaligned files to publishing directory
    pipeline_publishing_plan = get_pipeline_publishing_plan(
        manifest, publish_dir=publish_dir
    )
    copy_according_to_plan(pipeline_publishing_plan, mkdir=True, verbose=verbose)
    staged = len(pipeline_publishing_plan)

    # A dodo.py stands in for the project's own, where it has one, and names
    # it as the project does: whoever is given the folder has no use for the
    # path of the publisher's disk
    if (Path(base_dir) / "dodo.py").is_file():
        src_modification_date = find_latest_source_modification(base_dir=base_dir)
        create_dodo_file_with_mod_date(
            src_modification_date,
            dodo_path="dodo.py",
            publish_dir=publish_dir,
        )
        if verbose:
            print(f"Wrote {publish_dir}/dodo.py, which stands in for the project's own")
    return staged


def unbuilt_outputs(manifest) -> list:
    """The publishable outputs a pipeline declares by a path that names no file yet, as ``[section.name]``.

    Skips assets marked ``publish = false``.
    """
    from chartbook import hashing

    missing = []
    for pipeline_id in _working_pipeline_ids(manifest):
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        base_dir = Path(pipeline_manifest["pipeline_base_dir"])
        for table in ("dataframes", "charts", "tables", "models", "notebooks", "notes", "files", "claims"):
            for name, entry in (pipeline_manifest.get(table) or {}).items():
                if not isinstance(entry, dict) or entry.get("publish") is False:
                    continue
                # A table or query in a source has no path, and nothing to stage
                also = {"charts": ("preview_path",), "tables": ("preview_path", "data_path"), "models": ("metrics_path",), "claims": ("data_path", "body_path")}
                for key in ("path", *also.get(table, ())):
                    declared = entry.get(key)
                    if not isinstance(declared, str) or not declared:
                        continue
                    found = hashing.find_files(base_dir / declared)
                    if found is None or not found.files:
                        missing.append(f"[{table}.{name}]" + (f" ({key} = {declared!r})" if key in ("data_path", "body_path", "metrics_path") else ""))
                        break
    return missing


def _omitted_local_assets(manifest: dict) -> set[tuple[str, str]]:
    """Return ``{(kind, name)}`` for all assets marked ``publish = false`` in *manifest*."""
    from chartbook.refs import KIND_TABLES

    omitted: set[tuple[str, str]] = set()
    for kind, table in KIND_TABLES.items():
        for name, entry in (manifest.get(table) or {}).items():
            if isinstance(entry, dict) and entry.get("publish") is False:
                omitted.add((kind, name))
    return omitted


def _check_publish_crossrefs(
    manifest: dict,
    base_dir: Path,
    *,
    allow_unpublished_links: bool = False,
) -> None:
    """Refuse live embeds of ``publish = false`` assets (always) and ``cb:`` links to them unless allowed."""
    from chartbook import crosslinks
    from chartbook.check import shown_file

    omitted = _omitted_local_assets(manifest)
    if not omitted:
        return

    embed_errors: list[str] = []
    link_errors: list[str] = []
    own_id = (manifest.get("project") or {}).get("id")

    def _unpublished(ref) -> bool:
        # cb:claim/x and cb:<this pipeline's ID>:claim/x name the same asset
        return ref is not None and (ref.is_local or (own_id and ref.pipeline_id == own_id)) and (ref.kind, ref.name) in omitted

    def _scan(label: str, text: str, *, owner_claim: str | None = None) -> None:
        for emb in crosslinks.extract_embeds(text, require_kind=True):
            if _unpublished(emb.ref):
                embed_errors.append(
                    f"{label} (line {emb.line}): live-embeds unpublished asset '{emb.ref.kind}/{emb.ref.name}' (publish = false)"
                )
        if not allow_unpublished_links:
            for link in crosslinks.extract_links(text, owner_claim=owner_claim, require_kind=True):
                if _unpublished(link.ref):
                    link_errors.append(
                        f"{label} (line {link.line}): links to unpublished asset '{link.ref.kind}/{link.ref.name}' (publish = false)"
                    )

    for page in crosslinks.prose_of(manifest, base_dir):
        if page.publish:
            shown = shown_file(page.file, base_dir)
            if page.file.suffix.lower() == ".toml":
                shown = f"[{page.table}] {page.field}"
            elif page.field.startswith("cell["):
                shown = f"{shown} {page.field}"
            _scan(shown, page.text, owner_claim=page.owner_claim)

    if embed_errors:
        detail = "\n  - ".join(embed_errors)
        raise ValueError(
            "Cannot publish: publishable pages live-embed assets marked publish = false:\n"
            f"  - {detail}\n"
            "Set publish = true on the embedded asset, mark the embedding page publish = false, "
            "or replace the embed with a plain link."
        )
    if link_errors:
        detail = "\n  - ".join(link_errors)
        raise ValueError(
            "Cannot publish: publishable pages link to assets marked publish = false:\n"
            f"  - {detail}\n"
            "Pass --allow-unpublished-links to stage anyway (the staged files then give those links as their text alone), "
            "or update the links / publish flags."
        )


def links_not_staged(publish_dir: Path, base_dir: Path) -> list:
    """The project's files that a staged write-up links to and that are not staged, each as ``(write-up, link)``: dead links in the published site."""
    from chartbook.writers.react import as_the_page_reads, link_targets, relative_target

    publish_dir, base_dir = Path(publish_dir).resolve(), Path(base_dir).resolve()
    dead = []
    for page in sorted(publish_dir.rglob("*.md")):
        place = page.relative_to(publish_dir)
        if place.parts[0] in (".git", "docs") or not (base_dir / place).is_file():
            continue
        try:
            targets = link_targets(page.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        for target in targets:
            split = relative_target(as_the_page_reads(target))
            try:
                if split is None or (page.parent / split[0]).exists():
                    continue
                meant = (base_dir / place.parent / split[0]).resolve()
                if meant.is_file() and meant.is_relative_to(base_dir):
                    dead.append((place.as_posix(), target))
            except (OSError, ValueError, RuntimeError):
                continue
    return dead


def _stage_filtered_reviews(manifest: dict, base_dir: Path, publish_dir: Path) -> list:
    """Copy into *publish_dir* the review files, with the reviews its site can show.

    None where the site is to show none (:func:`chartbook.reviews.shown_on_sites`). A review of an
    asset that is not staged is left out. So is one of an asset whose entry is staged in part, without
    its ``verified_by`` tests, say, or an input that is not published: a review is bound to the whole
    entry, and would be called stale there, which it is not.

    :returns: The assets of that second kind that have a review, each as ``kind/name``.
    """
    from chartbook import hashing
    from chartbook import reviews as reviews_mod
    from chartbook import tomlfile
    from chartbook.refs import KIND_TABLES, parse_asset_ref

    review_files = reviews_mod.discover_review_files(manifest, base_dir) if reviews_mod.shown_on_sites(manifest) else []
    if not review_files:
        return []
    omitted = _omitted_local_assets(manifest)
    own_id = (manifest.get("project") or {}).get("id")
    # Its pins stay where they are: what a dependency declares is read from the project's own chartbook.lock, for both sides
    staged_manifest = {**load_manifest(base_dir=publish_dir), "base_dir": base_dir}

    def staged_in_part(kind: str, name: str) -> bool:
        table = KIND_TABLES.get(kind)
        there = (staged_manifest.get(table) or {}).get(name)
        here = (manifest.get(table) or {}).get(name)
        if not isinstance(there, dict) or not isinstance(here, dict):
            return False
        try:
            return hashing.hash_asset_spec(kind, here, base_dir, name=name, manifest=manifest) != hashing.hash_asset_spec(kind, there, publish_dir, name=name, manifest=staged_manifest)
        except (OSError, ValueError):
            return True

    base_resolved = base_dir.resolve()
    in_part: dict = {}
    for rf in review_files:
        try:
            rel = rf.resolve().relative_to(base_resolved)
            items = tomlfile.read(rf).get("review")
        except (OSError, ValueError):
            continue
        if not isinstance(items, list):
            continue
        kept_items = []
        for item in items:
            if not isinstance(item, dict):
                continue
            asset_str = item.get("asset")
            if isinstance(asset_str, str) and asset_str.strip():
                try:
                    parsed = parse_asset_ref(asset_str.strip(), require_kind=False)
                except ValueError:
                    parsed = None
                if parsed is not None and (parsed.is_local or (own_id and parsed.pipeline_id == own_id)):
                    asset = (parsed.kind, parsed.name)
                    if asset in omitted:
                        continue
                    if asset not in in_part:
                        in_part[asset] = staged_in_part(*asset)
                    if in_part[asset]:
                        continue
            kept_items.append(item)
        if not kept_items:
            continue
        dest = publish_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if len(kept_items) == len(items):
            shutil.copy2(rf, dest)
        else:
            dest.write_text(tomli_w.dumps({"review": kept_items}), encoding="utf-8", newline="\n")
    return sorted(f"{kind}/{name}" for (kind, name), partly in in_part.items() if partly)


def _name_only_staged_reviews(publish_dir: Path) -> None:
    """Take out of the staged ``[project] reviews`` each file or pattern that nothing staged answers to: it would name what was left out."""
    from chartbook import tomlfile

    path = Path(publish_dir) / "chartbook.toml"
    staged = tomlfile.read(path)
    named = (staged.get("project") or {}).get("reviews")
    if not named:
        return
    kept = [pattern for pattern in named if any(Path(publish_dir).glob(pattern.removeprefix("./")))]
    if kept != named:
        staged["project"]["reviews"] = kept
        path.write_text(tomli_w.dumps(staged), encoding="utf-8", newline="\n")


def _degrade_unpublished_links(text: str, omitted: set, *, owner_claim=None, own_id=None) -> str:
    """*text* with each ``cb:`` link to a ``publish = false`` asset set as its label alone, and their reference definitions taken out.

    What ``--allow-unpublished-links`` promises: the staged files name no
    asset that is not staged. An embed of one never gets here (refused).
    """
    from chartbook import crosslinks

    if not omitted or crosslinks.CB_SCHEME not in text:
        return text

    def unpublished(ref) -> bool:
        # cb:claim/x and cb:<this pipeline's ID>:claim/x name the same asset
        mine = ref is not None and (ref.is_local or (own_id is not None and ref.pipeline_id == own_id))
        return mine and (ref.kind, ref.name) in omitted

    # Inline and reference links first, while each reference's definition is there to be read
    # (an autolink is left to the last pass: as plain text it would be the asset's name)
    text = crosslinks.rewrite_sphinx_links(
        text,
        lambda link: (None, False) if link.style != "autolink" and unpublished(link.ref) else None,
        owner_claim=owner_claim,
        require_kind=True,
    )
    # A reference link's definition, `[s]: cb:claim/secret`, names the asset still: its line goes
    blanked = crosslinks.blank_non_prose(text)
    cuts = []
    for found in crosslinks._REF_DEF_RE.finditer(blanked):
        href = text[found.start("angle"):found.end("angle")] if found.group("angle") else text[found.start("bare"):found.end("bare")]
        link = crosslinks.link_from_href(href.strip(), owner_claim=owner_claim)
        if link is not None and unpublished(link.ref):
            end = text.find("\n", found.end())
            cuts.append((found.start(), len(text) if end == -1 else end + 1))
    for start, end in reversed(cuts):
        text = text[:start] + text[end:]
    # Last, an autolink standing alone, <cb:claim/secret>: it is its own label, so it would leave the name, and it
    # says less. One that is a link's destination, [x](<cb:...>), or a definition's, [s]: <cb:...>, is left as it is
    blanked = crosslinks.blank_non_prose(text)
    definitions = {found.start("angle") - 1 for found in crosslinks._REF_DEF_RE.finditer(blanked) if found.group("angle")}
    for found in reversed(list(re.finditer(r"<(cb:[^<>\s]+)>", blanked))):
        if found.start() in definitions or re.search(r"\]\([ \t]*$", blanked[:found.start()]):
            continue
        link = crosslinks.link_from_href(text[found.start(1):found.end(1)], owner_claim=owner_claim)
        if link is not None and unpublished(link.ref):
            text = text[:found.start()] + "an unpublished asset" + text[found.end():]
    return text


def _degrade_staged_links(manifest: dict, publish_dir: Path) -> None:
    """With ``--allow-unpublished-links``: the staged Markdown and notebooks link to no ``publish = false`` asset, by name or otherwise."""
    omitted = _omitted_local_assets(manifest)
    if not omitted:
        return
    own_id = (manifest.get("project") or {}).get("id")
    for staged in sorted(p for p in Path(publish_dir).rglob("*") if p.is_file()):
        suffix = staged.suffix.lower()
        try:
            if suffix in (".md", ".markdown"):
                text = staged.read_text(encoding="utf-8")
                after = _degrade_unpublished_links(text, omitted, own_id=own_id)
                if after != text:
                    staged.write_text(after, encoding="utf-8", newline="")
            elif suffix == ".ipynb":
                notebook = current_notebook(jsonfile.loads(staged.read_text(encoding="utf-8")))
                changed = False
                held = notebook.get("cells") if isinstance(notebook, dict) else None
                for cell in held if isinstance(held, list) else ():
                    if not isinstance(cell, dict) or cell.get("cell_type") != "markdown":
                        continue
                    source = cell.get("source")
                    text = "".join(source) if isinstance(source, list) else source if isinstance(source, str) else None
                    if text is None:
                        continue
                    after = _degrade_unpublished_links(text, omitted, own_id=own_id)
                    if after != text:
                        cell["source"] = after.splitlines(keepends=True) if isinstance(source, list) else after
                        changed = True
                if changed:
                    staged.write_text(json.dumps(notebook, indent=1, ensure_ascii=False, allow_nan=True) + "\n", encoding="utf-8", newline="\n")
        except (OSError, UnicodeDecodeError, ValueError):
            continue


def in_a_source(manifest: dict) -> list[str]:
    """The published dataframes that are a table or a query in a database: nothing of them is staged, the database least of all."""
    return sorted(
        name for name, entry in (manifest.get("dataframes") or {}).items()
        if isinstance(entry, dict) and entry.get("publish") is not False and entry.get("source") and not entry.get("path")
    )


def staged_asset_summary(manifest: dict) -> dict[str, list[str]]:
    """Return ``{section: [published_asset_names]}`` for all 8 asset kinds; not those :func:`in_a_source`."""
    from chartbook.refs import KIND_TABLES

    summary: dict[str, list[str]] = {}
    for section in KIND_TABLES.values():
        names = sorted(
            name
            for name, entry in (manifest.get(section) or {}).items()
            if isinstance(entry, dict) and entry.get("publish") is not False
        )
        if section == "dataframes":
            unstaged = set(in_a_source(manifest))
            names = [name for name in names if name not in unstaged]
        if names:
            summary[section] = names
    return summary


def revise_published_chartbook_toml(publish_dir: Path, base_dir: Path, *, degrade_links: bool = False):
    """Revise the chartbook.toml file in the publish directory.

    Drops ``publish = false`` assets across all 8 kinds, strips ``[project] includes``,
    ``verified_by`` (uncopied tests/proofs), omitted local ``depends_on`` edges, and
    loader-filled ``file://`` ``site_url`` values.
    """
    from chartbook import textcharts
    from chartbook.manifest import _read_manifest_file
    from chartbook.refs import KIND_TABLES, parse_asset_ref

    manifest = load_manifest(base_dir=base_dir)
    omitted = _omitted_local_assets(manifest)

    def _is_omitted_ref(text: object) -> bool:
        if not isinstance(text, str) or not text.strip():
            return False
        try:
            parsed = parse_asset_ref(text.strip(), require_kind=False)
        except ValueError:
            return False
        return parsed.is_local and (parsed.kind, parsed.name) in omitted

    for section in KIND_TABLES.values():
        entries = manifest.get(section)
        if not isinstance(entries, dict):
            continue
        revised: dict = {}
        for asset_id, entry in entries.items():
            if not isinstance(entry, dict) or entry.get("publish") is False:
                continue
            clean = dict(entry)
            clean.pop("verified_by", None)
            clean.pop("publish", None)
            if section == "charts" and textcharts.is_text(entry, asset_id):
                shade_refs = [one.get("data") for one in (clean.get("shade") if isinstance(clean.get("shade"), list) else ()) if isinstance(one, dict)]
                if omitted and any(_is_omitted_ref(ref) for ref in (clean.get("data"), *shade_refs)):
                    # Backing dataframe is unpublished: stage the already-rendered HTML/PDF as a static chart
                    for key in textcharts.SPEC_KEYS:
                        clean.pop(key, None)
                    clean.pop("_text_chart", None)
                else:
                    # Keep the canonical text-chart declaration on disk (no loader-filled path/preview_path)
                    html_p, pdf_p = textcharts.paths_of(asset_id)
                    if clean.get("path") == html_p:
                        clean.pop("path", None)
                    if clean.get("preview_path") == pdf_p:
                        clean.pop("preview_path", None)
            if degrade_links:
                # A text in the manifest names no asset that is not staged (--allow-unpublished-links)
                for field in ("description", "docs", "body"):
                    if isinstance(clean.get(field), str):
                        clean[field] = _degrade_unpublished_links(
                            clean[field], omitted, owner_claim=asset_id if section == "claims" and field != "description" else None,
                            own_id=(manifest.get("project") or {}).get("id"),
                        )
            deps = clean.get("depends_on")
            if isinstance(deps, list) and omitted:
                kept_deps = []
                for dep_text in deps:
                    if not isinstance(dep_text, str):
                        continue
                    try:
                        parsed = parse_asset_ref(dep_text.strip(), require_kind=False)
                    except ValueError:
                        kept_deps.append(dep_text)
                        continue
                    if parsed.is_local and (parsed.kind, parsed.name) in omitted:
                        continue
                    kept_deps.append(dep_text)
                if kept_deps:
                    clean["depends_on"] = kept_deps
                else:
                    clean.pop("depends_on", None)
            revised[asset_id] = clean
        manifest[section] = revised

    # A site address the manifest does not give is filled in by the loader with the site on this
    # machine's disk (file:///Users/...): no address of the pipeline's, and a path of the publisher's
    # home that the staged file would carry to whoever is given it. One the owner wrote is theirs,
    # a file address too (a site on a file server): only the loader's fill is taken out
    try:
        written = _read_manifest_file(base_dir).get("project")
    except (OSError, ValueError):
        written = None
    written = written.get("site_url") if isinstance(written, dict) else None
    project = manifest.get("project")
    if isinstance(project, dict):
        project.pop("includes", None)
        if not project.get("_reviews_declared"):
            project.pop("reviews", None)  # the loader's empty list, which written out would say that there are none
        project.pop("claims", None)
        if not (isinstance(written, str) and written.strip()):
            if str(project.get("site_url", "")).lower().startswith("file:"):
                project["site_url"] = ""

    # When the code changed is asked of the project's git, which the staged folder does not have: a site made from it
    # gave the day of publishing (chartbook.manifest.find_latest_code_change reads this)
    changed = find_latest_code_change(base_dir).astimezone(timezone.utc)
    manifest["source_last_modified_date"] = changed.strftime(PUBLISHED_CODE_TIME)

    # Strip loader-derived keys so the published file is a clean flattened manifest,
    # then convert Path objects to strings for TOML serialization
    manifest_for_toml = convert_paths_to_strings(strip_internal_keys(manifest))

    chartbook_toml_path = publish_dir / "chartbook.toml"
    with open(chartbook_toml_path, "wb") as f:
        tomli_w.dump(manifest_for_toml, f)


@looking.fetches()
def publish_pipeline(
    publish_dir: Path,
    base_dir: Path,
    verbose=False,
    *,
    allow_unpublished_links: bool = False,
    reviews_left_out: Optional[list] = None,
):
    """Publish a pipeline to a publish directory.

    :param publish_dir: The directory where the pipeline will be published.
    :type publish_dir: Path
    :param base_dir: The base directory where the pipeline source files are located.
    :type base_dir: Path
    :param verbose: Whether to print messages about the publishing process. Defaults to False.
    :type verbose: bool
    :param allow_unpublished_links: If True, permit ``cb:`` hyperlinks to ``publish = false``
        assets (live embeds of ``publish = false`` assets remain hard-blocked).
    :param reviews_left_out: If given, filled with the staged assets whose reviews are not staged,
        since what is staged of each is not the whole entry (:func:`_stage_filtered_reviews`).
    :returns: How many files were staged.
    """
    manifest = load_manifest(base_dir=base_dir)
    if manifest["project"]["type"] != "pipeline":
        raise ValueError("`chartbook publish` stages a pipeline, not a catalog.")
    missing = unbuilt_outputs(manifest)
    if missing:
        from chartbook.run import in_its_folder

        shown = ", ".join(missing[:6]) + (f" and {len(missing) - 6} more" if len(missing) > 6 else "")
        raise ValueError(
            f"Not all that chartbook.toml declares is built.\nThere is no file yet of {shown}. Build it first:\n  chartbook run{in_its_folder(base_dir)}"
        )
    _check_publish_crossrefs(manifest, Path(base_dir), allow_unpublished_links=allow_unpublished_links)
    staged_before = refuse_a_publish_dir_in_the_way(publish_dir, base_dir)
    publish_dir = Path(publish_dir)
    # A folder an earlier publish staged into is emptied, so nothing that is
    # no longer publishable is left in it. A folder no publish made is never
    # emptied, nor marked: outside the project, the files are staged beside
    # what it holds. The mark goes in before the files, so a publish cut
    # short is known by the next
    fresh = staged_before or not publish_dir.is_dir() or not any(publish_dir.iterdir())
    if staged_before:
        from chartbook.store import _remove_tree

        # Everything of the earlier publish goes; what a person keeps at its top to share it stays (.git, a
        # worktree's .git file, .gitignore, .gitattributes, CNAME), as a site's build keeps them
        kept = {".git", ".gitignore", ".gitattributes", "CNAME"}
        # The site's own, where the folder is built into docs/ to be hosted: every build leaves it, and so does this
        domain = publish_dir / "docs" / "CNAME"
        its_domain = domain.read_bytes() if domain.is_file() and not domain.is_symlink() else None
        for entry in list(publish_dir.iterdir()):
            if entry.name in kept:
                continue
            if entry.is_dir() and not entry.is_symlink():
                _remove_tree(entry)
            else:
                entry.unlink()
        if its_domain is not None:
            domain.parent.mkdir(parents=True, exist_ok=True)
            domain.write_bytes(its_domain)
    if fresh:
        publish_dir.mkdir(parents=True, exist_ok=True)
        (publish_dir / PUBLISH_MARK).write_text(PUBLISH_MARK_TEXT, encoding="utf-8", newline="\n")
    staged = copy_publishable_pipeline_files(manifest, base_dir, publish_dir, verbose=verbose)
    revise_published_chartbook_toml(publish_dir, base_dir=base_dir, degrade_links=allow_unpublished_links)
    if allow_unpublished_links:
        _degrade_staged_links(manifest, publish_dir)
    _stage_the_words(manifest, publish_dir, Path(base_dir))
    # Last: which reviews hold of what is staged is known once it is as it will be
    left_out = _stage_filtered_reviews(manifest, Path(base_dir), publish_dir)
    _name_only_staged_reviews(publish_dir)
    if reviews_left_out is not None:
        reviews_left_out += left_out
    return staged


if __name__ == "__main__":
    pass
