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


def add(folder, pipeline, target):
    from chartbook.resolve import _own_id
    from chartbook.identity import validate_pipeline_id
    validate_pipeline_id(pipeline)
    folder, target = Path(folder).resolve(), Path(target).resolve()
    actual = _own_id(target)
    if actual != pipeline:
        raise ValueError(f"{target} declares {actual!r}, not {pipeline!r}")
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
