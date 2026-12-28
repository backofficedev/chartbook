"""Explicit, consumer-local working-copy overrides; never lockfile identity."""
from __future__ import annotations
import os
import warnings
from pathlib import Path
import tomli
import tomli_w

from chartbook import tomlfile

NAME = "chartbook.links.toml"
_warned = set()


class LinkedDependencyWarning(UserWarning):
    pass


def read(folder, *, active=True):
    from chartbook.config import in_ci

    if active and (in_ci() or os.environ.get("CHARTBOOK_FROZEN") == "1"):
        return {}
    folder = Path(folder).resolve()
    path = folder / NAME
    if not path.exists():
        return {}
    try:
        raw = tomlfile.read(path)
    except tomli.TOMLDecodeError as error:
        raise ValueError(f"{path}: {error}") from None
    from chartbook.identity import validate_pipeline_id
    result = {}
    for key, value in raw.items():
        validate_pipeline_id(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{path}: {key!r} must name a folder")
        result[key] = (folder / Path(value).expanduser()).resolve()
    return result


def link_of(folder, key, linked=None):
    """The link a read of one dependency follows: the ID it is written under and the folder it names; None where it follows none.

    The one rule, for a read (:func:`resolve`) and for what a run says and
    notes before its build (:func:`followed`), so that the two cannot
    differ. A link is found under the dependency's key in
    ``[dependencies]``, or under its own ID: its entry's ``id``, the one
    the folder of its ``path`` gives, the one the lockfile says it was
    pinned from. How a reference spells the pipeline (``up:out`` for
    ``acme/up``) changes nothing: a line under that spelling is another
    pipeline's.

    :param key: The dependency's key in ``[dependencies]``.
    :param linked: The links file as :func:`read` gives it, where it has
        been read already.
    :raises ValueError: Where the line it would follow is refused: its
        folder holds no pipeline, or one of another ID than the line is
        written under.
    """
    linked = read(folder) if linked is None else linked
    if not linked:
        return None
    actual = key
    target = linked.get(actual)
    if target is None:
        manifest = Path(folder) / "chartbook.toml"
        raw = tomlfile.read(manifest)
        deps = raw.get("dependencies")
        entry = deps.get(actual, {}) if isinstance(deps, dict) else {}
        if isinstance(entry, dict):
            if isinstance(entry.get("id"), str) and entry["id"]:
                actual = entry["id"]
            if isinstance(entry.get("path"), (str, dict)) and entry["path"]:
                from chartbook.manifest import resolve_platform_path
                from chartbook.resolve import _own_id
                try:
                    # A Path, including one that is only ".": never a str
                    rel_path = resolve_platform_path(entry["path"])
                    if rel_path:
                        actual = _own_id((Path(folder) / rel_path.expanduser()).resolve()) or actual
                except (ValueError, OSError, TypeError, AttributeError):
                    pass
            target = linked.get(actual)
        if target is None:
            try:
                from chartbook.lock import read_lock
                locked = read_lock(folder)
            except Exception:  # noqa: BLE001 - unreadable lockfile identifies no link
                locked = None
            for locked_entry in (locked.dependencies if locked else []):
                if isinstance(locked_entry, dict) and locked_entry.get("id") == key:
                    pinned_from = locked_entry.get("pinned_from")
                    if isinstance(pinned_from, str) and pinned_from:
                        actual = pinned_from
                        target = linked.get(actual)
                    break
    if target is None:
        return None
    from chartbook.resolve import _own_id
    own = _own_id(target)
    if own != actual:
        path = Path(folder).resolve() / NAME
        if own is None:
            raise ValueError(
                f"{NAME}: {actual} is linked to {target}, which holds no pipeline: there is no chartbook.toml there "
                f"that can be read. Put the folder back, or take that line out of {path}."
            )
        raise ValueError(
            f"{NAME}: {actual} is linked to {target}, and that folder's chartbook.toml gives the ID {own}, not "
            f"{actual}. A link is written under the ID its folder gives itself: correct the line in {path}, or "
            f"take it out."
        )
    return actual, target


def followed(folder, frozen=False):
    """The dependencies of a pipeline whose reads follow a link, by their keys in ``[dependencies]``: each with the ID its link is written under.

    Each as a read of it finds its link (:func:`link_of`). None under CI
    or for a frozen run, which read pins alone.

    :raises ValueError: Where the links file cannot be read, or a line a
        read of a dependency would follow is refused: a read then fails
        the same way, in the middle of a build.
    """
    if frozen:
        return {}
    linked = read(folder)
    if not linked:
        return {}
    deps = tomlfile.read(Path(folder) / "chartbook.toml").get("dependencies")
    found = {}
    for key in deps if isinstance(deps, dict) else {}:
        link = link_of(folder, key, linked)
        if link is not None:
            found[key] = link[0]
    return found


def add(folder, pipeline, target):
    """Write a link into a pipeline's ``chartbook.links.toml``: one of its dependencies, by its own ID, to that pipeline's working folder.

    :raises ValueError: If the folder holds no pipeline, or another than
        the one named; or the pipeline named is this one itself, or none
        it depends on, whose link no read would follow.
    """
    from chartbook.resolve import _dependency_ids, _own_id, _read_raw_manifest
    from chartbook.identity import validate_pipeline_id
    from chartbook.manifest import validate_dependencies
    validate_pipeline_id(pipeline)
    folder, target = Path(folder).resolve(), Path(target).resolve()
    if not (target / "chartbook.toml").is_file():
        raise ValueError(f"{target} holds no pipeline: there is no chartbook.toml in it. FOLDER is the working folder of {pipeline}.")
    actual = _own_id(target)
    if actual is None:
        raise ValueError(f"{target / 'chartbook.toml'} cannot be read, so which pipeline that folder holds is not known.")
    if actual != pipeline:
        raise ValueError(f"{target} declares {actual!r}, not {pipeline!r}")
    manifest = folder / "chartbook.toml"
    if not manifest.is_file():
        raise ValueError(
            f"{folder} holds no pipeline: there is no chartbook.toml in it. A link is written beside the manifest of "
            f"the pipeline that reads {pipeline}: run this in its folder, or name it with --project-dir."
        )
    if target == folder or _own_id(folder) == pipeline:
        raise ValueError(f"{pipeline} is this pipeline itself: it reads its own files as they are, and has no pin to link past.")
    try:
        dependencies = validate_dependencies(_read_raw_manifest(manifest).get("dependencies") or {}, folder)
    except ValueError as error:
        raise error if str(manifest) in str(error) else type(error)(f"{manifest}: {error}") from None
    known = _dependency_ids(folder, dependencies)
    # Where a dependency's own ID is not known here (a repository not pinned yet), it may be this one: not refused
    if pipeline not in dependencies and pipeline not in known.values() and all(known.get(key) for key in dependencies):
        raise ValueError(
            f"{pipeline} is not a pipeline this one depends on, and a link is read in place of a dependency's pin. "
            f"Declare it under [dependencies] in {manifest} first (`chartbook add {pipeline}`, or a line with its "
            f"path), then link it."
        )
    path = folder / NAME
    from chartbook.lock import _one_at_a_time, _write_in_its_place

    with _one_at_a_time(path):  # two at once would each keep only its own
        raw = tomlfile.read(path) if path.exists() else {}
        try:
            # With / on every system, which Windows reads as well: ../rates, not ..\rates in the TOML
            raw[pipeline] = Path(os.path.relpath(target, folder)).as_posix()
        except ValueError:  # on another drive (Windows), where no relative path reaches it
            raw[pipeline] = target.as_posix()
        if not path.exists():
            path.touch()
        _write_in_its_place(path, tomli_w.dumps(raw))
    return path


def resolve(asset, folder, key=None):
    """Where a reference to a dependency's asset is read from by its link: its working folder's file; None where the dependency follows no link.

    :param key: The dependency's key in ``[dependencies]``, where the
        reference spells it another way; the reference's own by default.
    :raises ValueError: As :func:`link_of`.
    """
    link = link_of(folder, asset.pipeline_id if key is None else key)
    if link is None:
        return None
    actual, target = link
    from chartbook.resolve import _resolve_local
    warned = (str(Path(folder).resolve()), actual)
    if warned not in _warned:
        warnings.warn(f"{actual} reads working files at {target}; its pin is not in use ({NAME}).", LinkedDependencyWarning, stacklevel=_outside_chartbook())
        _warned.add(warned)
    from chartbook.refs import AssetRef
    return _resolve_local(AssetRef(name=asset.name, kind=asset.kind, rev=asset.rev), target)


def provenance(folder):
    from chartbook.snapshot import code_of, uncommitted
    result = []
    for pipeline, target in read(folder).items():
        try:
            commit = code_of(target).commit
            dirty = bool(uncommitted(target))
        except Exception:  # noqa: BLE001 - both are shown as not known
            commit, dirty = None, None
        result.append({"pipeline": pipeline, "path": str(target), "commit": commit, "uncommitted": dirty})
    return result


def _outside_chartbook() -> int:
    """The stack level of the first caller outside ChartBook, for a warning that names the user's line.

    ``data.load`` and ``data.path`` reach a link through calls of their own, more or fewer by the
    reference, so a fixed level named a line of ChartBook's.
    """
    import sys

    package = str(Path(__file__).resolve().parent) + os.sep  # chartbook/, and not chartbook_tools/
    frame, level = sys._getframe(1), 1
    while frame is not None and str(Path(frame.f_code.co_filename).resolve()).startswith(package):
        frame, level = frame.f_back, level + 1
    return level
