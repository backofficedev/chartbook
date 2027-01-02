"""The code that makes an asset, where its entry in ``chartbook.toml`` names it: which files, and their hash.

``code`` is optional, on any asset and in ``[project]``, whose files are
added to every asset's own. It is a file, a folder or a glob, or a list of
them. A review of the asset's method then holds while those files are as
they were when it was given, and says which one changed once one does.

A file is hashed as its text with ``\\n`` line endings and no byte-order
mark, so that a checkout on Windows is the same code; any other change of
it counts, a comment too: ChartBook does not read code, and whether a change
matters is the reviewer's to say.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Mapping, Optional, Union

from chartbook import hashing
from chartbook.refs import KIND_TABLES, parse_asset_ref

#: What an entry may name beside its data: files that a build writes, so none of them is code
_BUILT = ("path", "excel_path", "preview_path", "metrics_path", "data_path", "table_path")


#: The kinds that are reviewed as what is written, or as they stand: nothing makes them, so none names code
TEXTS = ("note", "file")


def _listed(value: Any) -> list[str]:
    return [value] if isinstance(value, str) else [one for one in value if isinstance(one, str)] if isinstance(value, (list, tuple)) else []


def named(manifest: Mapping[str, Any], entry: Mapping[str, Any]) -> list[str]:
    """What an asset's *entry* names as its code, with what ``[project] code`` names for all, as each is written."""
    project = manifest.get("project")
    return list(dict.fromkeys([*_listed(entry.get("code")), *_listed(project.get("code") if isinstance(project, Mapping) else None)]))


#: Folders that running the code, or a tool, writes: in no git repository nothing else says that they are no source
_WRITTEN = frozenset({
    "__pycache__", ".git", ".venv", "venv", ".tox", ".nox", "node_modules", ".ipynb_checkpoints", ".mypy_cache", ".pytest_cache", ".ruff_cache",
})
#: The project's own files, which a review of an asset writes to or is told of otherwise: no folder or glob means them
_OF_THE_PROJECT = ("chartbook.toml", "chartbook.lock")
#: What an editor leaves beside a file that is open or was saved, by its name: vim's .fit.py.swp, fit.py~, and Emacs's .#fit.py and #fit.py#
_OF_AN_EDITOR = re.compile(r"\..*\.sw[a-p]|.*~|\.#.*|#.*#", re.S)


def _is_code(name: str, plain: Iterable[str]) -> bool:
    """Whether a file that a folder or a glob matches may be code: no file of the project's own, and none that an editor or the system leaves, unless one of *plain*, the patterns as paths, names it outright."""
    left = _OF_AN_EDITOR.fullmatch(PurePosixPath(name).name) or hashing.is_ignored(name)
    return not (left or name in _OF_THE_PROJECT) or name in plain


def matching(patterns: Iterable[str], names: Iterable[str]) -> list[str]:
    """Those of *names*, paths with ``/``, that *patterns* name: the file itself, any under a folder, or those a glob matches."""
    from chartbook.lock import _posix_glob_match
    from chartbook.snapshot import safe_relative

    plain = [one for one in map(safe_relative, patterns) if one]
    return sorted({
        name for name in names
        if any(name == one or name.startswith(f"{one}/") or (any(ch in one for ch in "*?[") and _posix_glob_match(name, one)) for one in plain)
    })


def file_hash(data: bytes) -> str:
    """The hash of a file of code: of its text, whatever its line endings; of its bytes where it is no UTF-8 text."""
    try:
        data = hashing._normalize_text(data.decode("utf-8")).encode("utf-8")
    except UnicodeDecodeError:
        pass
    return hashing.format_hash(hashlib.sha256(data).hexdigest())


def hash_of(files: Mapping[str, str]) -> str:
    """One hash for the files of code of an asset, each with its own."""
    return hashing.format_hash(hashlib.sha256(json.dumps(dict(sorted(files.items())), ensure_ascii=False, allow_nan=True).encode("utf-8")).hexdigest())


#: A repository's address on GitHub, whose addresses for a file at a commit are known
_ON_GITHUB = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+", re.A | re.I)
_COMMIT = re.compile(r"[0-9a-f]{40}")


def shown(record: Mapping[str, Any], pipeline: Mapping[str, Any]) -> list[dict[str, str]]:
    """What the page of an asset says made it: each file, folder or glob that its ``code`` names, and [project]'s, with its address on GitHub where that is known.

    An address is at the commit of the snapshot that the page is of, for a
    page of today's files would show another file's text one day. It needs a
    repository on GitHub, and a file of that snapshot that the path names: a
    page of a project's folder, whose files nobody may have committed, and a
    path that the snapshot has no file of, have the text alone.

    :param record: The asset's record, as an index has it.
    :param pipeline: The record of its pipeline.
    :returns: For each, its ``path`` as written, and its ``href``.
    """
    from urllib.parse import quote

    from chartbook.identity import web_link
    from chartbook.snapshot import safe_relative

    said = record if "code" in record or not isinstance(record.get("stored"), Mapping) else record["stored"]
    patterns = [] if str(record.get("kind")).lower() in TEXTS else named({"project": pipeline}, said)
    stored = (pipeline.get("location") or {}).get("kind") == "store" and not record.get("shown_from")
    taken = next(iter(pipeline.get("snapshots") or []), None) if stored else pipeline.get("from_snapshot")
    taken = taken if isinstance(taken, Mapping) else {}
    repository = web_link(pipeline.get("repo_url")).rstrip("/").removesuffix(".git")
    files = pipeline.get("code_files") if isinstance(pipeline.get("code_files"), Mapping) else {}
    within = safe_relative(taken.get("subdirectory"))
    known = _ON_GITHUB.fullmatch(repository) and _COMMIT.fullmatch(str(taken.get("commit")))
    found = []
    for one in patterns:
        plain = safe_relative(one)
        if plain is None:
            continue  # refused in a manifest: of a record that says it anyway, nothing is shown
        entry = {"path": plain}
        if known and matching([plain], map(str, files)):
            parts = [] if plain in files else plain.split("/")
            folder = parts[:next((at for at, part in enumerate(parts) if any(ch in part for ch in "*?[")), len(parts))]
            address = "/".join([*([within] if within else []), *([plain] if plain in files else folder)])
            entry["href"] = f"{repository}/{'blob' if plain in files else 'tree'}/{taken['commit']}/{quote(address)}".rstrip("/")
        found.append(entry)
    return found


def entries_of(manifest: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """Each asset's entry that has code, its own or the project's, by its local name (``table/fit``)."""
    found = {}
    for kind, table in KIND_TABLES.items():
        section = manifest.get(table) if kind not in TEXTS else None
        for name, entry in section.items() if isinstance(section, Mapping) else ():
            if isinstance(entry, Mapping) and named(manifest, entry):
                found[f"{kind}/{name}"] = entry
    return found


def in_folder(manifest: Mapping[str, Any], directory: Union[str, Path]) -> dict[str, str]:
    """Every file of code that an asset of *manifest* names, by its path in the pipeline's folder, with its hash; empty where none names any."""
    directory = Path(directory)
    patterns = [one for entry in entries_of(manifest).values() for one in named(manifest, entry)]
    return {
        name: file_hash((directory / name).read_bytes())
        for name in matching(patterns, _sources(directory, patterns)) if (directory / name).is_file()
    } if patterns else {}


def _sources(directory: Path, patterns: Iterable[str]) -> list[str]:
    """The files of a pipeline's folder that may be code: its source files, and no link, which git keeps as a name alone."""
    return [name for name in _listed_sources(directory, patterns) if not _is_a_link(directory, name)]


def _is_a_link(directory: Path, name: str) -> bool:
    """Whether a file is a symlink, or in a folder of the project's that is one."""
    return any((directory / one).is_symlink() for one in (name, *map(str, PurePosixPath(name).parents)) if one != ".")


def _listed_sources(directory: Path, patterns: Iterable[str]) -> list[str]:
    from chartbook import built
    from chartbook.snapshot import safe_relative

    plain = [one for one in map(safe_relative, patterns) if one]
    found = built.source_files(directory)
    if found is None:  # in no git repository: what is there
        try:
            written = set(built.built_files(directory))
        except (OSError, ValueError):
            written = set()
        found = {}
        for one in plain:
            files = hashing.find_files(directory / one)
            found.update((file.relative_to(directory).as_posix(), file) for file in (files.files if files is not None else ()))
        found = {
            name: file for name, file in found.items()
            if name not in written and (name in plain or not (_WRITTEN.intersection(name.split("/")) or name.endswith((".pyc", ".pyo"))))
        }
    return [name for name in found if _is_code(name, plain)]


def in_tree(manifest: Mapping[str, Any], entries: Mapping[str, tuple], read: Callable[[list], Mapping[str, bytes]]) -> dict[str, str]:
    """:func:`in_folder`, of a commit in git: *entries* are its files, each with its mode, and *read* gives their bytes."""
    from chartbook.reviews import DEFAULT_REVIEWS_DIR

    from chartbook.snapshot import safe_relative

    patterns = [one for entry in entries_of(manifest).values() for one in named(manifest, entry)]
    if not patterns:
        return {}
    plain = [one for one in map(safe_relative, patterns) if one]
    project = manifest.get("project") if isinstance(manifest.get("project"), Mapping) else {}
    outputs = [
        entry[key] for kind, table in KIND_TABLES.items() if kind != "note" and isinstance(manifest.get(table), Mapping)
        for entry in manifest[table].values() if isinstance(entry, Mapping) for key in _BUILT if isinstance(entry.get(key), str)
    ]
    built = set(matching([*outputs, *(_listed(project.get("reviews")) or [f"{DEFAULT_REVIEWS_DIR}/*.toml"])], entries))
    names = [
        name for name in matching(patterns, entries)
        if name not in built and str(entries[name][0]).startswith("100") and _is_code(name, plain)
    ]
    return {name: file_hash(data) for name, data in read(names).items()} if names else {}


def of_each(manifest: Mapping[str, Any], files: Mapping[str, str]) -> dict[str, dict[str, str]]:
    """The files of code of each asset that names any, by its local name, of *files* that hold those of all."""
    return {local: {name: files[name] for name in matching(named(manifest, entry), files)} for local, entry in entries_of(manifest).items()}


def give_the_hashes(manifest: Mapping[str, Any], files: Mapping[str, str], records: Mapping[str, dict], directory: Optional[Union[str, Path]] = None) -> None:
    """Give each of *records*, by its asset's ID in the pipeline (``table/fit``, or ``jobs`` for a dataframe), what a review of its method is held to.

    :param files: The files of code that the assets name, each with its hash.
    :param directory: Where the pipeline is, to give the record of an asset
        that says nothing of its definition the hash of it too: a pin of a
        dataframe, a model or a chart has the hash of its data alone.
    """
    hashes = {str(parse_asset_ref(local)): hash_of(those) for local, those in of_each(manifest, files).items()}
    for local, record in records.items():
        if local in hashes:
            _before_its_content(record, "code_hash", hashes[local])
        if directory is None or record.get("spec_hash") or record.get("method_hash"):
            continue
        ref = parse_asset_ref(local)
        section = manifest.get(KIND_TABLES[ref.kind])
        entry = section.get(ref.name) if isinstance(section, Mapping) else None
        if isinstance(entry, Mapping) and ref.kind not in TEXTS:
            with contextlib.suppress(OSError, ValueError, TypeError):
                _before_its_content(record, "method_hash", hashing.method_hash(ref.kind, dict(entry), directory, name=ref.name, manifest=manifest))


def _before_its_content(record: dict, key: str, value: str) -> None:
    """Put how an asset is made in its record above what its data is: in a lockfile's diff, the lines of the data that moved stay the last, as they were."""
    fields = {name: one for name, one in record.items() if name != key}
    record.clear()
    for name, one in fields.items():
        if name == "content_hash":
            record[key] = value
        record[name] = one
    record.setdefault(key, value)


def refuse_what_is_no_path(manifest: Mapping[str, Any], directory: Union[str, Path], source: str) -> None:
    """Refuse a ``code`` that is no path, or list of paths, inside the pipeline's folder.

    :raises ValueError: Naming the first, and what to write.
    """
    from chartbook.snapshot import safe_relative

    project = manifest.get("project")
    where = {"project": project} if isinstance(project, Mapping) else {}
    for table in KIND_TABLES.values():
        section = manifest.get(table)
        where.update({f"{table}.{name}": entry for name, entry in section.items() if isinstance(entry, Mapping)} if isinstance(section, Mapping) else {})
    for table, entry in where.items():
        value = entry.get("code")
        if value is None or value == []:
            continue
        kind = next((one for one in TEXTS if table.startswith(f"{KIND_TABLES[one]}.")), None)
        if kind is not None:
            raise ValueError(
                f"{source}: [{table}] takes no code: a {kind} is reviewed as it stands, and nothing makes it. Name the code on what it shows, such as a table."
            )
        if not value or not isinstance(value, (str, list)) or len(_listed(value)) != (1 if isinstance(value, str) else len(value)):
            raise ValueError(f'{source}: [{table}] code is a file, a folder or a glob, or a list of them: code = ["src/fit.py", "src/pull_*.py"]. It is {value!r}.')
        for one in _listed(value):
            if safe_relative(one) == "chartbook.toml":
                raise ValueError(f"{source}: [{table}] code = \"{one}\" is no code: what chartbook.toml says of an asset is its method already. Leave it out.")
            if "\\" in one or safe_relative(one) is None:
                raise ValueError(f'{source}: [{table}] code = "{one}" is no path inside the project\'s folder. Write one relative to it: code = "src/fit.py".')


def naming_nothing(manifest: Mapping[str, Any], directory: Union[str, Path], local: Optional[str] = None) -> list[tuple[str, str]]:
    """Each ``code`` that names no source file, by the table it is in, with what to say of it.

    A file that is misspelled would give no protection, and nobody would know.

    :param local: For one asset alone (``table/fit``), with what ``[project]`` names for it.
    """
    from chartbook import built
    from chartbook.snapshot import safe_relative

    directory = Path(directory)
    project = manifest.get("project")
    asked = {"project": _listed(project.get("code"))} if isinstance(project, Mapping) else {}
    for one, entry in entries_of(manifest).items():
        kind, _, name = one.partition("/")
        if local is None or one == local:
            asked[f"{KIND_TABLES[kind]}.{name}"] = _listed(entry.get("code"))
    patterns = [one for named_there in asked.values() for one in named_there]
    if not patterns:
        return []
    every = _listed_sources(directory, patterns)
    links = [name for name in every if _is_a_link(directory, name)]
    sources = [name for name in every if name not in links]
    in_git = built.source_files(directory) is not None
    said = []
    for table, named_there in asked.items():
        for one in named_there:
            followed = {os.path.realpath(directory / name) for name in matching([one], sources)}
            away = [name for name in matching([one], links) if os.path.realpath(directory / name) not in followed]
            if away:
                said.append((table, f'"{one}" {"is" if away[0] == one else f"reaches {away[0]}, which is"} a link, and a change of what it leads to is not seen: name the file itself, inside the project.'))
                continue
            if followed:
                continue
            why = f'"{one}" names no file of this project' + (" that git knows" if in_git else "")
            there = hashing.find_files(directory / (safe_relative(one) or one))
            if there is not None and there.files:
                try:
                    written = matching([one], built.built_files(directory))
                except (OSError, ValueError):
                    written = []
                why = f'"{one}" is what the build writes: name the code that writes it' if written else f'"{one}" is there, and git ignores it: name a file that is committed'
            said.append((table, f"{why}."))
    return said


def committed_at(directory: Union[str, Path], files: Iterable[str]) -> Optional[str]:
    """The commit that has *files* as they are on disk; None where one of them is changed or new, or there is no commit."""
    from chartbook import snapshot

    names = list(files)
    try:
        changed = snapshot._git(Path(directory), "status", "--porcelain", "--untracked-files=all", "--", *(f":(literal){name}" for name in names)) if names else "none"
        return None if changed.strip() else snapshot.code_of(directory).commit
    except snapshot.SnapshotError:
        return None
