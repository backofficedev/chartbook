"""`chartbook upgrade`: a manifest of an older ChartBook, rewritten in 0.7.0's grammar, comments and all.

One command takes any ``chartbook.toml`` (or ``catalog.toml``) to 0.7.0:

- Format v1 (``[config]`` / ``[site]`` / ``[pipeline]``) becomes format v2:
  ``[project]``, and the v1 names of the assets' keys renamed
  (``docs_src/design/toml-format-v2.md``, Migration).
- The keys 0.7.0 refuses become what it reads: ``dataframe``,
  ``trained_on``, ``inputs`` and ``derived_from`` become ``depends_on``
  with each reference's kind; a notebook's ``publishable`` becomes
  ``publish``; ``[project] claims`` becomes ``includes``; a claim's
  ``values`` becomes ``data``; ``mode = "claims"`` becomes ``"results"``.
  A notebook's or a note's ``docs`` and an asset's ``provenance_path`` are
  left as comments where they were.

The files ``[project] includes`` names are upgraded with it. The file is
edited with tomlkit, so its comments, the order of its keys and its line
endings stay as they were.

What no rule can decide is said, and left: a name ``derived_from`` gives
with no kind that the manifest declares as no kind or as two; a claim's
``table_path`` (a ``[tables.*]`` asset now). And one thing is asked: a
notebook with neither ``publish`` nor ``publishable`` was left out of
what 0.6 published, and 0.7.0 publishes it. Writing waits until the
person says which (``--private-notebooks`` or ``--publish-notebooks``).
"""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional, Union

import tomlkit
from tomlkit.items import AoT, Comment, InlineTable, SingleKey, Table, Whitespace

#: The old lineage keys: (key, the kind it named, the only table it was read in)
LEGACY_LINEAGE = (
    ("dataframe", "dataframe", "charts"),
    ("trained_on", "dataframe", "models"),
    ("inputs", "dataframe", "dataframes"),
    ("derived_from", None, None),
)

#: The sections that declare assets, in the order 0.7.0 reads them
SECTIONS = ("dataframes", "charts", "tables", "notebooks", "notes", "models", "files", "claims")


def upgrade_said(folder: Union[str, Path]) -> str:
    """The sentence every refusal of an old key ends with: the command that shows the changes, and the one that makes them.

    ``--project-dir`` is named only where the project is not the current
    folder, and then as the folder is from here where it is inside it.
    """
    from chartbook.check import display_path
    from chartbook.missing import _quoted

    try:
        here = Path(folder).resolve() == Path.cwd().resolve()
    except OSError:
        here = False
    if here:
        return "`chartbook upgrade` shows the changes for the whole file, and `chartbook upgrade --write` makes them."
    shown = display_path(Path(folder), relative_to=Path.cwd())
    return (
        f"`chartbook upgrade --project-dir {_quoted(shown)}` shows the changes for the whole file, and "
        f"`chartbook upgrade --write --project-dir {_quoted(shown)}` makes them."
    )


@dataclass
class Upgraded:
    """One file, as it is and as 0.7.0 reads it."""

    path: Path
    before: str
    after: str
    bom: bool = False
    #: What a person must still do in it, each in a line
    by_hand: list = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return self.before != self.after


@dataclass
class Plan:
    """What ``chartbook upgrade`` would write, file by file."""

    files: list
    #: (file, notebook name) of each notebook with neither publish nor publishable, which 0.6 kept private
    #: and 0.7.0 publishes; none where requires_chartbook admits no 0.6 (written for 0.7.0, where it is meant)
    keyless: list = field(default_factory=list)

    @property
    def changed(self) -> list:
        return [f for f in self.files if f.changed]

    @property
    def by_hand(self) -> list:
        return [(f.path, line) for f in self.files for line in f.by_hand]


# --- reading and writing, as the file was saved ---


def _read(path: Path):
    """A file's text (as its bytes are: a newline is not translated, so that one written back is what was
    there), whether it begins with a byte-order mark, and its tomlkit document."""
    from chartbook import tomlfile

    with open(path, "rb") as handle:
        bom = handle.read(3) == tomlfile.BOM.encode("utf-8")
    try:
        doc = tomlkit.parse(tomlfile.read_text(path))
    except tomlfile.NotUtf8Error:
        raise
    except Exception as error:  # noqa: BLE001 - tomlkit's own errors: said with the file
        raise ValueError(f"{path} is not valid TOML: {error}") from None
    return tomlfile.read_text(path), bom, doc


def _dumps(doc, before: str) -> str:
    text = tomlkit.dumps(doc)
    if "\r\n" in before:
        # A line tomlkit adds ends in "\n": in a file of CRLF lines, every line ends as the others do
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    return text


def write(plan: Plan) -> list:
    """Write each file that changes. :returns: the files written."""
    from chartbook.tomlfile import BOM

    written = []
    for upgraded in plan.changed:
        with open(upgraded.path, "w", encoding="utf-8", newline="") as handle:
            handle.write((BOM if upgraded.bom else "") + upgraded.after)
        written.append(upgraded.path)
    return written


def shown(path: Path, cwd: Optional[Path] = None) -> str:
    """A file as the diff names it: from the current folder."""
    try:
        return os.path.relpath(path, cwd or Path.cwd())
    except ValueError:  # another drive, on Windows
        return str(path)


def diff(plan: Plan, cwd: Optional[Path] = None) -> str:
    """The unified diff of every file that changes, named from the current folder."""
    out: list[str] = []
    for upgraded in plan.changed:
        name = shown(upgraded.path, cwd)
        out.extend(
            difflib.unified_diff(
                upgraded.before.replace("\r\n", "\n").splitlines(),
                upgraded.after.replace("\r\n", "\n").splitlines(),
                name, name, lineterm="",
            )
        )
    return "\n".join(out) + ("\n" if out else "")


# --- tomlkit, keeping each line where it was ---


def _plain(value):
    """A tomlkit value as Python's own."""
    return value.unwrap() if hasattr(value, "unwrap") else value


def _item(value):
    """A value as tomlkit writes it: text over several lines in triple quotes."""
    if isinstance(value, str) and "\n" in value:
        return tomlkit.string(value, multiline=True)
    return tomlkit.item(value)


def _replace_key(tbl, old: str, new: str, value=None) -> None:
    """Put *new* where *old* was: its line's place, spacing and comment kept; its value, or *value*."""
    if new in tbl:
        tbl[new] = _item(value) if value is not None else tbl[old]
        del tbl[old]
        return
    container = tbl.value
    for i, (key, item) in enumerate(container._body):
        if key is not None and key.key == old and not isinstance(container._map.get(key), tuple):
            break
    else:
        tbl[new] = _item(value) if value is not None else tbl[old]
        del tbl[old]
        return
    if value is not None:
        replaced = _item(value)
        replaced._trivia = item.trivia
        item = replaced
    was = getattr(key, "_original", None) or ""
    original = was.replace(old, new, 1) if old in was else new
    renamed = SingleKey(new, t=key.t, sep=key.sep, original=original)
    container._map.pop(key)
    container._body[i] = (renamed, item)
    container._map[renamed] = i
    # tomlkit keeps a dict of the values beside its lines, and a table one of its own: the key renamed there too, in its place
    for kept in {id(container): container, id(tbl): tbl}.values():
        if dict.__contains__(kept, old):
            pairs = list(dict.items(kept))
            dict.clear(kept)
            for k, v in pairs:
                dict.__setitem__(kept, new if k == old else k, item.value if k == old else v)
    if isinstance(item, Table):
        item.name = new
        item.display_name = None  # its header is written anew, with the new name


def _body_index(tbl, key: str) -> Optional[int]:
    for i, (k, _) in enumerate(tbl.value.body):
        if k is not None and k.key == key:
            return i
    return None


def _insert_comment(tbl, idx: int, text: str) -> None:
    container = tbl.value
    for k, v in list(container._map.items()):
        if isinstance(v, tuple):
            container._map[k] = tuple(x + 1 if x >= idx else x for x in v)
        elif v >= idx:
            container._map[k] = v + 1
    container._body.insert(idx, (None, tomlkit.comment(text)))


def _append_kv(tbl, key: str, value) -> None:
    """*key* = *value* after the table's last key line, before the comments and blank lines that head the next table."""
    if not isinstance(tbl, Table):
        tbl[key] = value
        return
    last = -1
    for i, (k, v) in enumerate(tbl.value.body):
        if k is not None and not isinstance(v, (Table, AoT, Comment, Whitespace)):
            last = i
    idx = last + 1
    if idx >= len(tbl.value.body):
        tbl[key] = value
    else:
        tbl.value._insert_at(idx, key, value)


def _comment_out(tbl, key: str, why: str) -> None:
    """The line, kept as a comment where it was (an inline table holds no comment: there it is only said)."""
    line = tomlkit.dumps({key: tbl[key]}).strip().replace("\n", " ")
    idx = _body_index(tbl, key) if isinstance(tbl, Table) else None
    del tbl[key]
    if idx is not None:
        _insert_comment(tbl, idx, f"[0.7.0] {line}  <- removed: {why}")


# --- format v1 to v2 (scripts/migrate_toml_v2.py was this, and dropped the comments) ---

V1_SECTIONS = ("config", "site", "pipeline")

CHART_RENAMES = {
    "chart_name": "name",
    "short_description_chart": "description",
    "dataframe_id": "dataframe",
    "topic_tags": "tags",
    "data_frequency": "frequency",
    "lag_in_data_release": "release_lag",
    "data_release_timing": "release_timing",
    "data_release_dates": "release_timing",
    "data_series": "series",
    "data_series_start_date": "start_date",
    "past_publications": "publications",
    "path_to_html_chart": "path",
    "path_to_excel_chart": "excel_path",
    "chart_docs_path": "docs_path",
    "chart_docs_str": "docs",
}
DATAFRAME_RENAMES = {
    "dataframe_name": "name",
    "short_description_df": "description",
    "topic_tags": "tags",
    "data_sources": "sources",
    "data_providers": "providers",
    "links_to_data_providers": "provider_links",
    "type_of_data_access": "access_types",
    "need_to_contact_provider": "contact_required",
    "data_on_pre_approved_list": "pre_approved",
    "data_license": "license",
    "license_expiration_date": "license_expiration",
    "provider_contact_info": "provider_contact",
    "restriction_on_use": "restrictions",
    "how_is_pulled": "pull_method",
    "path_to_parquet_data": "path",
    "path_to_excel_data": "excel_path",
    "dataframe_docs_path": "docs_path",
    "dataframe_docs_str": "docs",
}
NOTEBOOK_RENAMES = {
    "notebook_name": "name",
    "notebook_description": "description",
    "notebook_path": "path",
    "is_publishable": "publishable",
}
NOTE_RENAMES = {"path_to_markdown_file": "path"}
RENAMES = {"charts": CHART_RENAMES, "dataframes": DATAFRAME_RENAMES, "notebooks": NOTEBOOK_RENAMES, "notes": NOTE_RENAMES}

#: v1 [pipeline] keys that make [project] build, in this order
BUILD_SOURCE_FIELDS = ("software_modules_command", "build_commands")
#: v1 spellings of the OS-compatibility key, first found taken
OS_COMPAT_SOURCE_FIELDS = ("os_compatibility", "runs_on", "runs_on_grid_or_windows_or_other")


def _is_empty(value) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _parse_os_compatibility(value):
    """A v1 OS-compatibility value as a list: "Windows/Linux" split, free text with a parenthesis kept whole."""
    if isinstance(value, list):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    if "(" in value:
        return [value.strip()]
    parts = [p.strip() for p in value.split("/") if p.strip()]
    return parts or None


def _v1_project(v1: dict, project_type: str, by_hand: list) -> dict:
    """The v2 [project] of a v1 manifest's [config], [site] and [pipeline]."""
    site = v1.get("site", {}) if isinstance(v1.get("site"), dict) else {}
    pipeline = v1.get("pipeline", {}) if isinstance(v1.get("pipeline"), dict) else {}
    project: dict = {}

    def put(key, value):
        if not _is_empty(value):
            project[key] = value

    if project_type == "catalog":
        project["type"] = "catalog"
    title, pipeline_name = site.get("title", ""), pipeline.get("pipeline_name", "")
    if title and pipeline_name and title != pipeline_name:
        by_hand.append(f"[site] title {title!r} was dropped for [pipeline] pipeline_name {pipeline_name!r}, now [project] name")
    put("name", pipeline_name or title)
    put("description", pipeline.get("pipeline_description"))
    maintainer = pipeline.get("lead_pipeline_developer") or site.get("author")
    contributors = pipeline.get("contributors", [])
    if maintainer and contributors and maintainer == contributors[0]:
        maintainer = None  # the first contributor is the maintainer when none is said
    put("maintainer", maintainer)
    put("contributors", contributors)
    put("repo_url", pipeline.get("git_repo_URL"))
    put("site_url", v1.get("webpage_URL"))
    readme = pipeline.get("README_file_path", "")
    if readme and readme.lstrip("./") != "README.md":
        project["readme"] = readme
    copyright_ = site.get("copyright", "")
    if copyright_ and copyright_ != str(datetime.now().year):
        project["copyright"] = copyright_
    put("logo", site.get("logo_path"))
    put("favicon", site.get("favicon_path"))
    for key in OS_COMPAT_SOURCE_FIELDS:
        if key in pipeline:
            put("os_compatibility", _parse_os_compatibility(pipeline[key]))
            break
    build = "\n".join(
        pipeline[f].strip() for f in BUILD_SOURCE_FIELDS if isinstance(pipeline.get(f), str) and pipeline[f].strip()
    )
    if build:
        project["build"] = build + "\n" if "\n" in build else build
    site_dir = pipeline.get("site_dir", "")
    if site_dir and site_dir.strip("./") not in ("docs_src/site",):
        project["site_dir"] = site_dir
    if site.get("enable_data_download") is True:
        project["enable_data_download"] = True
    # v1's pipeline id is dropped: the ID is derived (scope from the git remote, name from the folder)
    return project


def _v1_pipelines(doc, base_dir: Path):
    """A v1 catalog's [pipelines.*], each under the ID of the folder it points at (its old key where there is none)."""
    from chartbook.identity import derive_pipeline_id

    out = tomlkit.table(is_super_table=True)
    for old_key, entry in (doc.get("pipelines") or {}).items():
        entry = entry.unwrap() if hasattr(entry, "unwrap") else dict(entry)
        path_value = entry.get("path_to_pipeline", entry.get("path"))
        new_entry = tomlkit.table()
        target = None
        if isinstance(path_value, dict):
            new_entry["path"] = {platform.lower(): p for platform, p in path_value.items()}
            unix = path_value.get("Unix") or path_value.get("unix")
            target = (base_dir / unix).resolve() if unix else None
        elif path_value is not None:
            new_entry["path"] = path_value
            target = (base_dir / path_value).resolve()
        if entry.get("disabled"):
            new_entry["disabled"] = True
        new_key = old_key
        if target is not None and target.is_dir():
            try:
                new_key = derive_pipeline_id({}, target)
            except ValueError:
                pass
        out[new_key] = new_entry
    return out


def _v1_to_v2(doc, base_dir: Path, by_hand: list):
    """A v1 document as v2: [project] in the place of [config], [site] and [pipeline], with their comments; the assets' keys renamed."""
    plain = doc.unwrap()
    config = plain.get("config") if isinstance(plain.get("config"), dict) else {}
    project_type = config.get("type", "pipeline")
    project = tomlkit.table()
    olds = [k for k in V1_SECTIONS if isinstance(doc.get(k), Table)]
    # Their comments: those that end the last of them head what follows it, and stay at the end
    heading, trailing = [], []
    for n, name in enumerate(olds):
        body = doc[name].value.body
        last_kv = max((i for i, (k, v) in enumerate(body) if k is not None), default=-1)
        for i, (k, v) in enumerate(body):
            if isinstance(v, Comment):
                (trailing if n == len(olds) - 1 and i > last_kv else heading).append(v)
    for c in heading:
        project.add(c)
    for key, value in _v1_project(plain, project_type, by_hand).items():
        project[key] = _item(value)
    project.add(tomlkit.nl())
    for c in trailing:
        project.add(c)

    new = tomlkit.TOMLDocument(parsed=True)  # parsed: tomlkit adds no blank lines of its own
    placed = False
    for key, item in doc.body:
        name = key.key if key is not None else None
        if name in V1_SECTIONS or name == "webpage_URL":
            if not placed and name in V1_SECTIONS:
                new.append("project", project)
                placed = True
            continue
        if name == "pipelines" and project_type == "catalog":
            new.append("pipelines", _v1_pipelines(doc, base_dir))
            continue
        if key is None:
            new.add(item)
        else:
            new.append(key, item)

    for name, item in doc.items():
        if isinstance(item, (Table, AoT)) and name not in (*V1_SECTIONS, *RENAMES, "pipelines"):
            by_hand.append(
                f"[{name}] is not a section of format v1: it is kept as it was, and its keys are to check "
                f"against what 0.7.0 reads"
            )
    for section, renames in RENAMES.items():
        entries = new.get(section)
        if not isinstance(entries, dict):
            continue
        for entry in entries.values():
            if not isinstance(entry, (Table, InlineTable)):
                continue
            for key in list(entry.keys()):
                if _is_empty(entry[key]):
                    del entry[key]
                elif key in renames:
                    if renames[key] in entry:
                        del entry[key]  # two v1 spellings of one key: the first is kept
                    else:
                        _replace_key(entry, key, renames[key])
    return new


# --- 0.6 to 0.7.0 ---


def _now_published_as_meant(doc) -> bool:
    """Whether the manifest says it was written for 0.7.0 or later (its requires_chartbook admits no 0.6): its notebooks are published as meant."""
    project = doc.get("project")
    spec = project.get("requires_chartbook") if isinstance(project, dict) else None
    if not isinstance(spec, str) or not spec.strip():
        return False
    try:
        from packaging.specifiers import SpecifierSet

        specifiers = SpecifierSet(str(spec))
    except Exception:  # noqa: BLE001 - one 0.7.0 refuses anyway
        return False
    return not any(specifiers.contains(v, prereleases=True) for v in ("0.6.0", "0.6.1", "0.6.99"))


def _to_070(doc, *, declared: dict, root: bool, by_hand: list, keyless: list, path: Path) -> None:
    from chartbook.manifest import claim_table_key_said
    from chartbook.refs import legacy_ref_explicit

    project = doc.get("project")
    if root and isinstance(project, dict) and "claims" in project:
        olds = list(project["claims"]) if isinstance(project["claims"], list) else []
        if "includes" in project:
            have = list(project["includes"])
            project["includes"] = have + [p for p in olds if p not in have]
            del project["claims"]
        else:
            _replace_key(project, "claims", "includes")

    deps = doc.get("dependencies")
    if root and isinstance(deps, dict):
        for dep in deps.values():
            if isinstance(dep, (dict, Table, InlineTable)) and dep.get("mode") == "claims":
                dep["mode"] = "results"

    for section in SECTIONS:
        entries = doc.get(section)
        if not isinstance(entries, dict):
            continue
        for key in list(entries.keys()):
            entry = entries[key]
            if not isinstance(entry, (Table, InlineTable)):
                continue
            where = f"[{section}.{key}]"

            # 1. The old lineage keys -> depends_on, each reference with its kind
            present = [(old, kind) for old, kind, only in LEGACY_LINEAGE if old in entry and only in (None, section)]
            if present:
                had = entry.get("depends_on")
                refs = [str(r) for r in had] if isinstance(had, list) else []
                for old, kind in present:
                    raw = entry[old]
                    items = [raw] if isinstance(raw, str) else list(raw) if isinstance(raw, list) else []
                    for item in items:
                        if not isinstance(item, str) or not item.strip():
                            continue
                        text, why = legacy_ref_explicit(str(item), kind, declared)
                        if why is not None:
                            by_hand.append(f"{where}: depends_on has {text!r} with no kind ({why}): write its kind before it")
                        if text not in refs:
                            refs.append(text)
                array = tomlkit.array()
                for ref in refs:
                    array.append(ref)
                first, *rest = [old for old, _ in present]
                if "depends_on" in entry:
                    entry["depends_on"] = array
                    del entry[first]
                else:
                    _replace_key(entry, first, "depends_on", array)
                for old in rest:
                    del entry[old]

            # 2. publishable -> publish; a notebook with neither was private in 0.6
            if section == "notebooks":
                if "publishable" in entry:
                    if _plain(entry["publishable"]) is False and "publish" not in entry:
                        _replace_key(entry, "publishable", "publish", False)
                    elif "publish" in entry:
                        del entry["publishable"]
                    else:
                        # publish = true, said: a later run tells it from a notebook 0.6 kept private
                        _replace_key(entry, "publishable", "publish", True)
                elif "publish" not in entry:
                    keyless.append((path, str(key), entry))
            elif "publishable" in entry:
                by_hand.append(
                    f"{where}: 'publishable' was never read on [{section}.*] before 0.7.0: remove it, "
                    f"or write publish = false to keep this {section[:-1]} out of what is published"
                )

            # 3. Keys that are gone: kept as a comment where they were
            if "provenance_path" in entry:
                _comment_out(entry, "provenance_path", "provenance comes from depends_on and chartbook.lock")
            if section in ("notes", "notebooks"):
                for bad in ("docs", "docs_path"):
                    if bad in entry:
                        _comment_out(entry, bad, f"a {section[:-1]} is its own write-up; move this text into it")
                        by_hand.append(f"{where}: '{bad}' is left as a comment: move its text into the {section[:-1]}")

            # 4. A claim's values -> data; its CSV table is a person's to declare
            if section == "claims":
                if "values" in entry:
                    if "data" in entry:
                        by_hand.append(f"{where}: has both 'values' and 'data': keep one, as 'data'")
                    else:
                        _replace_key(entry, "values", "data")
                for bad in ("table_path", "key_col", "key_cols"):
                    if bad in entry:
                        by_hand.append(f"{where}: {claim_table_key_said(bad, str(key))}")


# --- the whole of it ---


def manifest_of(project_dir: Union[str, Path]) -> Path:
    """The manifest a folder holds: ``catalog.toml``, else ``chartbook.toml``."""
    folder = Path(project_dir)
    for name in ("catalog.toml", "chartbook.toml"):
        if (folder / name).is_file():
            return folder / name
    raise FileNotFoundError(
        f"No chartbook.toml found in directory: {folder}. Run the command in the project's folder, or name it with --project-dir."
    )


def plan(project_dir: Union[str, Path], notebooks: Optional[str] = None) -> Plan:
    """What ``chartbook upgrade`` would write in *project_dir*, written nowhere.

    :param notebooks: ``"private"`` to write publish = false on each
        notebook with neither publish nor publishable (as 0.6 had it), in
        ``"publish"`` to leave them to be published, or None to list them
        (:attr:`Plan.keyless`).
    :raises FileNotFoundError: If the folder holds no manifest.
    :raises ValueError: If a file is not TOML, or ``[project] includes`` is not what 0.7.0 reads.
    """
    from chartbook.manifest import _expand_include_files, detect_v1_format
    from chartbook.refs import declared_kinds_of

    root_path = manifest_of(project_dir).resolve()
    base = root_path.parent
    docs: list = []  # (Upgraded, document)

    def read(path: Path):
        text, bom, doc = _read(path)
        upgraded = Upgraded(path=path, before=text, after=text, bom=bom)
        if detect_v1_format(doc.unwrap()):
            doc = _v1_to_v2(doc, path.parent, upgraded.by_hand)
        docs.append((upgraded, doc))
        return doc

    root = read(root_path)
    project = root.get("project")
    patterns: list = []
    if isinstance(project, dict):
        for key in ("includes", "claims"):
            if isinstance(project.get(key), list):
                patterns.extend(str(p) for p in project[key] if str(p) not in patterns)
    if patterns:
        included, _ = _expand_include_files(patterns, base, root_path, field="includes", source=str(root_path))
        for path in included:
            if path.suffix == ".toml" and path.resolve() != root_path:
                read(path.resolve())

    # The kinds of every name the pipeline declares, in all its files: a name written with no kind is looked up here
    declared: dict = {}
    for _, doc in docs:
        for name, kinds in declared_kinds_of(doc).items():
            declared.setdefault(name, []).extend(k for k in kinds if k not in declared.get(name, []))

    result = Plan(files=[])
    keyless: list = []
    for n, (upgraded, doc) in enumerate(docs):
        _to_070(doc, declared=declared, root=n == 0, by_hand=upgraded.by_hand, keyless=keyless, path=upgraded.path)
        upgraded.after = _dumps(doc, upgraded.before)
        result.files.append(upgraded)
    # A manifest whose requires_chartbook admits no 0.6 was written for 0.7.0: its notebooks are published as meant
    if not _now_published_as_meant(root):
        result.keyless = [(path, name) for path, name, _ in keyless]
        if notebooks == "private" and keyless:
            for _, _, entry in keyless:
                _append_kv(entry, "publish", False)
            for upgraded, doc in docs:
                upgraded.after = _dumps(doc, upgraded.before)
    return result
