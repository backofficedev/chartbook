"""
Copy publishable files to a publish directory.
"""

import os
import time
from pathlib import Path

import tomli_w

from chartbook.manifest import (
    find_latest_source_modification,
    _working_pipeline_ids,
    get_pipeline_manifest,
    load_manifest,
)
from chartbook.utils import copy_according_to_plan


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
        for candidate in found.files:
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
            dest = publish_dir / rel
            if dest.resolve() != full_path:
                # By the path as declared: a link and its target, both declared, are both staged
                publishing_plan[Path(os.path.abspath(candidate))] = dest

    for pipeline_id in pipeline_ids:
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        pipeline_base_dir = Path(pipeline_manifest["pipeline_base_dir"])

        # Add README and chartbook.toml files, and the site's logo and favicon
        _add_file_to_plan(
            pipeline_base_dir, pipeline_manifest["project"]["readme"]
        )
        _add_file_to_plan(pipeline_base_dir, "chartbook.toml")
        for key in ("logo", "favicon"):
            _add_file_to_plan(pipeline_base_dir, pipeline_manifest["project"].get(key))

        # Process dataframes
        for dataframe_id in pipeline_manifest["dataframes"]:
            dataframe_manifest = pipeline_manifest["dataframes"][dataframe_id]

            _add_file_to_plan(
                pipeline_base_dir, dataframe_manifest.get("path")
            )
            # Only copy doc file if using path mode (not inline string)
            if dataframe_manifest.get("_doc_mode") == "path":
                _add_file_to_plan(
                    pipeline_base_dir, dataframe_manifest.get("docs_path")
                )
            for series in (dataframe_manifest.get("series") or {}).values():
                if isinstance(series, dict):
                    _add_file_to_plan(pipeline_base_dir, series.get("docs_path"))

        # Process charts
        for chart_id in pipeline_manifest["charts"]:
            chart_manifest = pipeline_manifest["charts"][chart_id]

            _add_file_to_plan(pipeline_base_dir, chart_manifest.get("path"))
            # Only copy doc file if using path mode (not inline string)
            if chart_manifest.get("_doc_mode") == "path":
                _add_file_to_plan(
                    pipeline_base_dir, chart_manifest.get("docs_path")
                )

        # Process notebooks
        for notebook_id in pipeline_manifest["notebooks"]:
            notebook_manifest = pipeline_manifest["notebooks"][notebook_id]
            if notebook_manifest.get("publishable") is True:
                _add_file_to_plan(pipeline_base_dir, notebook_manifest["path"])

        # Notes, models and files assets, with their write-ups and a model's
        # scores: the staged chartbook.toml names them, so its check and its
        # docs build find each
        for note_manifest in (pipeline_manifest.get("notes") or {}).values():
            _add_file_to_plan(pipeline_base_dir, note_manifest.get("path"))
        for section, keys in (("models", ("path", "metrics_path", "docs_path")), ("files", ("path", "docs_path"))):
            for entry in (pipeline_manifest.get(section) or {}).values():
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
    """The dataframes and charts a pipeline declares by a path that names no file yet, as ``[dataframes.name]``.

    A publish of them staged a folder whose ``chartbook.toml`` names files
    it does not hold, and said nothing.
    """
    from chartbook import hashing

    missing = []
    for pipeline_id in _working_pipeline_ids(manifest):
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        base_dir = Path(pipeline_manifest["pipeline_base_dir"])
        for table in ("dataframes", "charts"):
            for name, entry in (pipeline_manifest.get(table) or {}).items():
                declared = entry.get("path")
                if not declared:
                    continue  # a table or query in a source: nothing to stage
                found = hashing.find_files(base_dir / declared)
                if found is None or not found.files:
                    missing.append(f"[{table}.{name}]")
    return missing


def revise_published_chartbook_toml(publish_dir: Path, base_dir: Path):
    """Revise the chartbook.toml file in the publish directory.

    Only keep notebooks with publishable == True, and no ``site_url``
    that the loader filled in with a file on this machine's disk.

    :param publish_dir: The directory where the revised chartbook.toml file will be saved.
    :type publish_dir: Path
    :param base_dir: The base directory where the original chartbook.toml file is located:
        the project's, never the working directory's.
    :type base_dir: Path
    """
    manifest = load_manifest(base_dir=base_dir)
    notebooks = manifest.get("notebooks", {})
    revised_notebooks = {
        notebook_id: notebook_manifest
        for notebook_id, notebook_manifest in notebooks.items()
        if notebook_manifest.get("publishable") is True
    }
    manifest["notebooks"] = revised_notebooks

    # A site address the manifest does not give is filled in by the loader with the site on this
    # machine's disk (file:///Users/...): no address of the pipeline's, and a path of the publisher's
    # home that the staged file would carry to whoever is given it. One the owner wrote is theirs,
    # a file address too (a site on a file server): only the loader's fill is taken out
    from chartbook.manifest import _read_manifest_file

    try:
        written = _read_manifest_file(base_dir).get("project")
    except (OSError, ValueError):
        written = None
    written = written.get("site_url") if isinstance(written, dict) else None
    project = manifest.get("project")
    if isinstance(project, dict) and not (isinstance(written, str) and written.strip()):
        if str(project.get("site_url", "")).lower().startswith("file:"):
            project["site_url"] = ""

    # Strip loader-derived keys so the published file is a clean v2 manifest,
    # then convert Path objects to strings for TOML serialization
    manifest_for_toml = convert_paths_to_strings(strip_internal_keys(manifest))

    chartbook_toml_path = publish_dir / "chartbook.toml"
    with open(chartbook_toml_path, "wb") as f:
        tomli_w.dump(manifest_for_toml, f)


def publish_pipeline(publish_dir: Path, base_dir: Path, verbose=False):
    """Publish a pipeline to a publish directory.

    :param publish_dir: The directory where the pipeline will be published.
    :type publish_dir: Path
    :param base_dir: The base directory where the pipeline source files are located.
    :type base_dir: Path
    :param verbose: Whether to print messages about the publishing process. Defaults to False.
    :type verbose: bool
    """
    manifest = load_manifest(base_dir=base_dir)
    if manifest["project"]["type"] != "pipeline":
        raise ValueError("`chartbook publish` stages a pipeline, not a catalog.")
    missing = unbuilt_outputs(manifest)
    if missing:
        shown = ", ".join(missing[:6]) + (f" and {len(missing) - 6} more" if len(missing) > 6 else "")
        raise ValueError(
            f"{base_dir} has not built what its chartbook.toml declares: {shown} names no file yet, so the "
            f"staged folder would name files it does not hold. Run `chartbook run` first, then publish."
        )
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
        for entry in list(publish_dir.iterdir()):
            if entry.name in kept:
                continue
            if entry.is_dir() and not entry.is_symlink():
                _remove_tree(entry)
            else:
                entry.unlink()
    if fresh:
        publish_dir.mkdir(parents=True, exist_ok=True)
        (publish_dir / PUBLISH_MARK).write_text(PUBLISH_MARK_TEXT, encoding="utf-8", newline="\n")
    staged = copy_publishable_pipeline_files(manifest, base_dir, publish_dir, verbose=verbose)
    revise_published_chartbook_toml(publish_dir, base_dir=base_dir)
    return staged


if __name__ == "__main__":
    pass
