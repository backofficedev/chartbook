"""Explicit, consumer-local working-copy overrides; never lockfile identity."""
from __future__ import annotations
import os
import warnings
from pathlib import Path
import tomli
import tomli_w

NAME = "chartbook.links.toml"
_warned = set()


class LinkedDependencyWarning(UserWarning):
    pass


def read(folder, *, active=True):
    if active and (os.environ.get("CI", "").lower() not in ("", "0", "false") or os.environ.get("CHARTBOOK_FROZEN") == "1"):
        return {}
    folder = Path(folder).resolve()
    path = folder / NAME
    if not path.exists():
        return {}
    try:
        raw = tomli.loads(path.read_text(encoding="utf-8"))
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


def in_use(folder, frozen=False):
    """The dependencies a build in a folder reads from working folders in place of their pins, by their IDs.

    None under CI or for a frozen run, which read pins alone, and none
    where the file cannot be read: a read of another pipeline then fails,
    so no build read through it.
    """
    if frozen:
        return []
    try:
        return sorted(read(folder))
    except (ValueError, OSError):
        return []


def followed(folder, frozen=False):
    """The dependencies of a pipeline whose reads follow a link, by their keys in ``[dependencies]``: each with the ID its link is written under.

    As :func:`resolve` finds a link: under the key itself, or under the
    dependency's own ID (its entry's ``id``, the one its folder gives, the
    one it was pinned from). None under CI or for a frozen run, and none
    where the links file or the manifest cannot be read: a read of another
    pipeline then fails, and says so.
    """
    if frozen:
        return {}
    try:
        linked = read(folder)
        if not linked:
            return {}
        from chartbook.manifest import validate_dependencies
        from chartbook.resolve import _dependency_ids, _read_raw_manifest

        folder = Path(folder).resolve()
        dependencies = validate_dependencies(_read_raw_manifest(folder / "chartbook.toml").get("dependencies") or {}, folder)
        known = _dependency_ids(folder, dependencies)
    except (ValueError, OSError):
        return {}
    found = {}
    for key in dependencies:
        under = key if key in linked else known.get(key)
        if under in linked:
            found[key] = under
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
    dependencies = validate_dependencies(_read_raw_manifest(manifest).get("dependencies") or {}, folder)
    known = _dependency_ids(folder, dependencies)
    # Where a dependency's own ID is not known here (a repository not pinned yet), it may be this one: not refused
    if pipeline not in dependencies and pipeline not in known.values() and all(known.get(key) for key in dependencies):
        raise ValueError(
            f"{pipeline} is not a pipeline this one depends on, and a link is read in place of a dependency's pin. "
            f"Declare it under [dependencies] in {manifest} first (`chartbook add {pipeline}`, or a line with its "
            f"path), then link it."
        )
    path = folder / NAME
    raw = tomli.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    try:
        # With / on every system, which Windows reads as well: ../rates, not ..\rates in the TOML
        raw[pipeline] = Path(os.path.relpath(target, folder)).as_posix()
    except ValueError:  # on another drive (Windows), where no relative path reaches it
        raw[pipeline] = target.as_posix()
    path.write_text(tomli_w.dumps(raw), encoding="utf-8", newline="\n")
    return path


def resolve(asset, folder):
    links = read(folder)
    if not links:
        return None
    actual = asset.pipeline_id
    target = links.get(actual)
    if target is None:
        manifest = Path(folder) / "chartbook.toml"
        raw = tomli.loads(manifest.read_text(encoding="utf-8"))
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
            target = links.get(actual)
        if target is None:
            try:
                from chartbook.lock import read_lock
                locked = read_lock(folder)
            except Exception:  # noqa: BLE001 - unreadable lockfile identifies no link
                locked = None
            for locked_entry in (locked.dependencies if locked else []):
                if isinstance(locked_entry, dict) and locked_entry.get("id") == asset.pipeline_id:
                    pinned_from = locked_entry.get("pinned_from")
                    if isinstance(pinned_from, str) and pinned_from:
                        actual = pinned_from
                        target = links.get(actual)
                    break
    if target is None:
        return None
    from chartbook.resolve import _own_id, _resolve_local
    if _own_id(target) != actual:
        raise ValueError(f"{NAME}: {target} no longer declares {actual!r}")
    key = (str(Path(folder).resolve()), actual)
    if key not in _warned:
        warnings.warn(f"{actual} reads working files at {target}; its pin is not in use ({NAME}).", LinkedDependencyWarning, stacklevel=3)
        _warned.add(key)
    from chartbook.refs import AssetRef
    return _resolve_local(AssetRef(name=asset.name, kind=asset.kind, rev=asset.rev), target)


def provenance(folder):
    from chartbook.snapshot import code_of, uncommitted
    result = []
    for pipeline, target in read(folder).items():
        try:
            commit = code_of(target).commit
            dirty = bool(uncommitted(target))
        except Exception:
            commit, dirty = None, None
        result.append({"pipeline": pipeline, "path": str(target), "commit": commit, "uncommitted": dirty})
    return result
