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
``table_path`` (a ``[tables.*]`` asset now); a ``publishable`` that is not
true or false. And one thing is asked: a notebook with neither ``publish``
nor ``publishable`` was left out of ``chartbook publish`` in 0.6 (and
shown on sites and catalogs), and 0.7.0 publishes it everywhere. Writing
waits until the person says which (``--private-notebooks`` writes
``publish = false``, ``--publish-notebooks`` ``publish = true``).
"""

from __future__ import annotations

import difflib
import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional, Union

import tomlkit
from tomlkit.container import OutOfOrderTableProxy
from tomlkit.items import AoT, Array, Comment, SingleKey, Table, Whitespace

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
    """What every refusal of an old key ends with: the command that shows the changes. That one names the one that makes them.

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
        return "To see the changes for the whole file: `chartbook upgrade`"
    shown = display_path(Path(folder), relative_to=Path.cwd())
    return f"To see the changes for the whole file: `chartbook upgrade --project-dir {_quoted(shown)}`"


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
    #: (file, notebook name) of each notebook with neither publish nor publishable, which 0.6 left out of
    #: `chartbook publish` and 0.7.0 publishes; none where requires_chartbook admits no 0.6 (written for 0.7.0)
    keyless: list = field(default_factory=list)
    #: The project's folder: nothing outside it is written
    folder: Optional[Path] = None
    #: Whether the root is a catalog in a chartbook.toml, which 0.7.0 reads only as catalog.toml (`chartbook catalog migrate`)
    old_catalog: bool = False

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
        doc = tomlfile.editable(tomlfile.read_text(path))
    except tomlfile.NotUtf8Error:
        raise
    except ValueError as error:  # said with the file
        raise ValueError(f"{path} is not valid TOML: {error}") from None
    return tomlfile.read_text(path), bom, doc


def _dumps(doc, before: str) -> str:
    text = tomlkit.dumps(doc)
    if "\r\n" in before:
        # A line tomlkit adds ends in "\n": in a file of CRLF lines, every line ends as the others do
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    return text


class NotWritten(ValueError):
    """Raised when ``chartbook upgrade --write`` writes nothing: a file it would change cannot be written."""


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.relative_to(folder)
    except ValueError:
        return False
    return True


def write(plan: Plan) -> list:
    """Write each file that changes, all or none.

    Every file is checked first: one outside the project's folder (a link
    to elsewhere) or one that cannot be written stops it before anything is
    written. Each is written to a file beside it and moved into place.

    :returns: the files written.
    :raises NotWritten: If a file cannot be written; then none is.
    """
    import shutil

    from chartbook.tomlfile import BOM

    folder = plan.folder.resolve() if plan.folder is not None else None
    refused = []
    for upgraded in plan.changed:
        path = upgraded.path
        if folder is not None and not _inside(path.resolve(), folder):
            refused.append(f"{shown(path)} is outside the project's folder ({path.resolve()}): change it there by hand")
        elif not os.access(path, os.W_OK):
            refused.append(f"{shown(path)} cannot be written (it is read-only)")
        elif not os.access(path.parent, os.W_OK | os.X_OK):
            refused.append(f"{shown(path)} cannot be written: its folder is read-only")
    if refused:
        raise NotWritten("Nothing was written. " + "; ".join(refused) + ".")
    staged: list = []  # (temporary file, file)
    try:
        for upgraded in plan.changed:
            handle, temporary = tempfile.mkstemp(prefix=f".{upgraded.path.name}.", suffix=".upgrade", dir=upgraded.path.parent)
            staged.append((Path(temporary), upgraded.path))
            with open(handle, "w", encoding="utf-8", newline="") as out:
                out.write((BOM if upgraded.bom else "") + upgraded.after)
            shutil.copymode(upgraded.path, temporary)
    except BaseException as error:  # Ctrl-C too: what is beside the files goes
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)
        if isinstance(error, OSError):
            raise NotWritten(f"Nothing was written: {error}") from None
        raise
    written = []
    for n, (temporary, path) in enumerate(staged):
        try:
            os.replace(temporary, path)
        except OSError as error:
            for left, _ in staged[n:]:
                left.unlink(missing_ok=True)
            done = ", ".join(shown(p) for p in written)
            raise NotWritten(
                f"{shown(path)} was not written: {error}." + (f" Already written: {done}." if done else " Nothing was written.")
            ) from None
        except BaseException:
            for left, _ in staged[n:]:
                left.unlink(missing_ok=True)
            raise
        written.append(path)
    return written


def shown(path: Path, cwd: Optional[Path] = None) -> str:
    """A file as the diff names it: from the current folder."""
    from chartbook.check import display_path

    here = cwd or Path.cwd()
    beneath = display_path(path, here)
    if not beneath.is_absolute():
        return str(beneath)
    try:
        return os.path.relpath(path, here)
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


def _parts(entry) -> list:
    """The tables an entry is written in: itself, or, written with dotted keys (``c.path = ...``), each line's own."""
    if isinstance(entry, OutOfOrderTableProxy):
        return list(entry._tables)
    return [entry]


def _holder(entry, key: str):
    """The table of *entry* whose line says *key*: the one to edit, so that the line stays where it is."""
    for part in _parts(entry):
        if key in part:
            return part
    return entry


def _has_comments(value) -> bool:
    return isinstance(value, Array) and any(isinstance(x, Comment) for x in value._iter_items())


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
    # A name and an id are never dropped without a word. v1 had no [pipeline] name: one that is there is the project's
    # name where v1 gave none, and is named where it gave another
    name = pipeline.get("name")
    if not _is_empty(name) and "name" not in project:
        project["name"] = name
    elif not _is_empty(name) and name != project["name"]:
        by_hand.append(f"[pipeline] name {name!r} was dropped for {project['name']!r}, now [project] name")
    if not _is_empty(pipeline.get("id")):
        by_hand.append(
            f"[pipeline] id {pipeline['id']!r} was dropped: a project's ID comes from its git remote and its folder's name "
            f"now, as `chartbook ls` shows it. To say it yourself, write id = \"scope/name\" under [project]"
        )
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
    if copyright_ and copyright_ != str(datetime.now().year):  # noqa: DTZ005 - the year it is here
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
        if not isinstance(entries, Mapping):
            continue
        for name in list(entries.keys()):
            if not isinstance(entries[name], Mapping):
                continue
            for key in list(entries[name].keys()):
                entry = new[section][name]  # anew each time: one written with dotted keys is a view of its lines
                if _is_empty(entry[key]):
                    del _holder(entry, key)[key]
                elif key in renames:
                    if renames[key] in entry:
                        del _holder(entry, key)[key]  # two v1 spellings of one key: the first is kept
                    else:
                        _replace_key(_holder(entry, key), key, renames[key])
    return new


def _head_with_project(table) -> None:
    """Give a ``[pipeline]`` table the heading ``[project]``, and each table inside it, ``[pipeline.x]``, that of ``[project.x]``: each is written from a heading of its own."""
    under = table.display_name or ""
    table.name = "project" if table.name == "pipeline" else table.name
    table.display_name = "project" + under[len("pipeline"):] if under.partition(".")[0] == "pipeline" else under or "project"
    for _, item in table.value.body:
        for one in item.body if isinstance(item, AoT) else [item]:
            if isinstance(one, Table):
                _head_with_project(one)


def _pipeline_as_project(doc):
    """A document whose ``[pipeline]`` is a ``[project]`` under a guessed name, with the table renamed where it is: every key and comment kept."""
    new = tomlkit.TOMLDocument(parsed=True)  # parsed: tomlkit adds no blank lines of its own
    for key, item in doc.body:
        if key is None:
            new.add(item)
        elif key.key == "pipeline":
            if isinstance(item, Table):
                _head_with_project(item)
            else:
                item.name = item.display_name = "project"
            new.append("project", item)
        else:
            new.append(key, item)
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


def _project_claims(project, by_hand: list) -> None:
    """``[project] claims`` (a list, or one file) as ``includes``, merged into one that is there."""
    raw = project["claims"]
    olds = [str(p) for p in raw] if isinstance(raw, list) else [str(raw)] if isinstance(raw, str) else None
    if olds is None:
        by_hand.append("[project] claims is not a list of files: move what it names into [project] includes")
        return
    if "includes" not in project:
        _replace_key(project, "claims", "includes", None if isinstance(raw, list) else olds)
        return
    have = project["includes"]
    if isinstance(have, Array):
        for p in olds:
            if p not in [str(h) for h in have]:
                have.append(p)
    elif isinstance(have, str):
        project["includes"] = [str(have)] + [p for p in olds if p != str(have)]
    else:
        by_hand.append("[project] includes is not a list of files: move what [project] claims names into it")
        return
    if _has_comments(raw):
        by_hand.append("[project] claims was merged into includes, and the comments in its list were not kept")
    del project["claims"]


def _lineage_to_070(entry, present: list, *, declared: dict, by_hand: list, where: str) -> None:
    """The old lineage keys of one entry as ``depends_on``, each reference with its kind, edited in place:
    a list keeps its comments, and one that is there keeps its own. *entry* gives the entry as it is now."""
    from chartbook.refs import legacy_ref_explicit

    def explicit(item, kind):
        if not isinstance(item, str) or not item.strip():
            return None
        text, why = legacy_ref_explicit(str(item), kind, declared)
        if why is not None:
            by_hand.append(f"{where}: depends_on has {text!r} with no kind ({why}): write its kind before it")
        return text

    olds = list(present)
    had = entry().get("depends_on")
    if "depends_on" in entry() and not isinstance(had, Array):
        # depends_on = "x", one reference: a list of it
        _holder(entry(), "depends_on")["depends_on"] = [str(had)] if isinstance(had, str) and had.strip() else []
    elif "depends_on" not in entry():
        first, kind = olds.pop(0)
        raw = entry()[first]
        if isinstance(raw, Array):
            # The list itself, so that its comments stay: each item with its kind, the empty and the repeated taken out
            seen: list = []
            n = 0
            while n < len(raw):
                text = explicit(_plain(raw[n]), kind)
                if text is None or text in seen:
                    del raw[n]
                    continue
                seen.append(text)
                if text != str(raw[n]):
                    raw[n] = text
                n += 1
            _replace_key(_holder(entry(), first), first, "depends_on")
        else:
            array = tomlkit.array()
            text = explicit(_plain(raw), kind)
            if text is not None:
                array.append(text)
            _replace_key(_holder(entry(), first), first, "depends_on", array)
    target = entry()["depends_on"]
    for old, kind in olds:
        raw = entry()[old]
        for item in [raw] if isinstance(raw, str) else list(raw) if isinstance(raw, list) else []:
            text = explicit(_plain(item), kind)
            if text is not None and text not in [str(r) for r in target]:
                target.append(text)
        if _has_comments(raw):
            by_hand.append(f"{where}: '{old}' was merged into depends_on, and the comments in its list were not kept")
        del _holder(entry(), old)[old]


def _old_keys(section: str) -> set:
    """The keys of an entry of *section* that :func:`_to_070` has something to do about."""
    keys = {old for old, _, only in LEGACY_LINEAGE if only in (None, section)} | {"publishable", "provenance_path"}
    if section in ("notes", "notebooks"):
        keys |= {"docs", "docs_path"}
    if section == "claims":
        keys |= {"values", "table_path", "key_col", "key_cols"}
    return keys


def _to_070(doc, *, declared: dict, root: bool, by_hand: list, keyless: list, path: Path) -> None:
    from chartbook.manifest import claim_table_key_said

    project = doc.get("project")
    if root and isinstance(project, Mapping) and "claims" in project:
        _project_claims(project, by_hand)

    deps = doc.get("dependencies")
    if root and isinstance(deps, Mapping):
        for dep in deps.values():
            if isinstance(dep, Mapping) and dep.get("mode") == "claims":
                _holder(dep, "mode")["mode"] = "results"

    for section in SECTIONS:
        entries = doc.get(section)
        if not isinstance(entries, Mapping):
            continue
        # In one order every time: a set's order is drawn anew by each process, and with it how many keys an entry is
        # asked for before one is found, which the test of how a command's cost grows counts
        old_keys = sorted(_old_keys(section))
        # Where a section's tables are not side by side in the file, tomlkit gathers them all again each time it is
        # asked for: so an entry with nothing old in it is told from this one gathering
        for key, said in list(entries.items()):
            if not isinstance(said, Mapping):
                continue
            if not any(old in said for old in old_keys):
                if section == "notebooks" and "publish" not in said:
                    keyless.append((path, str(key), _parts(said)[-1]))
                continue
            where = f"[{section}.{key}]"

            def entry():
                # One written with dotted keys is a view of its lines: anew after each edit
                return doc[section][key] if isinstance(said, OutOfOrderTableProxy) else said  # noqa: B023

            # 1. The old lineage keys -> depends_on, each reference with its kind
            present = [(old, kind) for old, kind, only in LEGACY_LINEAGE if old in entry() and only in (None, section)]
            if present:
                _lineage_to_070(entry, present, declared=declared, by_hand=by_hand, where=where)

            # 2. publishable -> publish; a notebook with neither was left out of `chartbook publish` in 0.6
            if section == "notebooks":
                if "publishable" in entry():
                    value = _plain(entry()["publishable"])
                    if "publish" in entry():
                        del _holder(entry(), "publishable")["publishable"]
                    elif value is True or value is False:
                        # publish = true, said: a later run tells it from a notebook with neither key
                        _replace_key(_holder(entry(), "publishable"), "publishable", "publish", value)
                    else:
                        by_hand.append(
                            f"{where}: publishable = {tomlkit.item(value).as_string()} is not true or false: "
                            f"write publish = true or publish = false in its place"
                        )
                elif "publish" not in entry():
                    keyless.append((path, str(key), _parts(entry())[-1]))
            elif "publishable" in entry():
                by_hand.append(
                    f"{where}: 'publishable' was never read on [{section}.*] before 0.7.0: remove it, "
                    f"or write publish = false to keep this {section[:-1]} out of what is published"
                )

            # 3. Keys that are gone: kept as a comment where they were
            if "provenance_path" in entry():
                _comment_out(_holder(entry(), "provenance_path"), "provenance_path", "provenance comes from depends_on and chartbook.lock")
            if section in ("notes", "notebooks"):
                for bad in ("docs", "docs_path"):
                    if bad in entry():
                        _comment_out(_holder(entry(), bad), bad, f"a {section[:-1]} is its own write-up; move this text into it")
                        by_hand.append(f"{where}: '{bad}' is left as a comment: move its text into the {section[:-1]}")

            # 4. A claim's values -> data; its CSV table is a person's to declare
            if section == "claims":
                if "values" in entry():
                    if "data" in entry():
                        by_hand.append(f"{where}: has both 'values' and 'data': keep one, as 'data'")
                    else:
                        _replace_key(_holder(entry(), "values"), "values", "data")
                for bad in ("table_path", "key_col", "key_cols"):
                    if bad in entry():
                        by_hand.append(f"{where}: {claim_table_key_said(bad, str(key))}")


# --- the whole of it ---


def manifest_of(project_dir: Union[str, Path]) -> Path:
    """The manifest a folder holds: ``catalog.toml``, else ``chartbook.toml``."""
    folder = Path(project_dir)
    for name in ("catalog.toml", "chartbook.toml"):
        if (folder / name).is_file():
            return folder / name
    from chartbook.errors import no_manifest_said

    raise FileNotFoundError(no_manifest_said(folder))


def plan(project_dir: Union[str, Path], notebooks: Optional[str] = None) -> Plan:
    """What ``chartbook upgrade`` would write in *project_dir*, written nowhere.

    :param notebooks: ``"private"`` to write publish = false on each
        notebook with neither publish nor publishable, ``"publish"`` to
        write publish = true on each, or None to list them
        (:attr:`Plan.keyless`).
    :raises FileNotFoundError: If the folder holds no manifest.
    :raises ValueError: If a file is not TOML, or ``[project] includes`` is not what 0.7.0 reads.
    """
    from chartbook.manifest import _expand_include_files, beside_a_project, detect_v1_format, project_called_pipeline
    from chartbook.refs import declared_kinds_of

    folder = Path(project_dir).resolve()
    root_path = manifest_of(project_dir).resolve()
    base = root_path.parent
    docs: list = []  # (Upgraded, document)

    def read(path: Path):
        text, bom, doc = _read(path)
        upgraded = Upgraded(path=path, before=text, after=text, bom=bom)
        both = beside_a_project(doc.unwrap())
        if both:
            raise ValueError(f"{path} {both}")
        if project_called_pipeline(doc.unwrap()):
            doc = _pipeline_as_project(doc)
        elif detect_v1_format(doc.unwrap()):
            doc = _v1_to_v2(doc, path.parent, upgraded.by_hand)
        docs.append((upgraded, doc))
        return doc

    root = read(root_path)
    project = root.get("project")
    patterns: list = []
    if isinstance(project, dict):
        for key in ("includes", "claims"):
            named = project.get(key)
            for p in [named] if isinstance(named, str) else named if isinstance(named, list) else []:
                if str(p) not in patterns:
                    patterns.append(str(p))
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

    result = Plan(files=[], folder=folder)
    keyless: list = []
    for n, (upgraded, doc) in enumerate(docs):
        _to_070(doc, declared=declared, root=n == 0, by_hand=upgraded.by_hand, keyless=keyless, path=upgraded.path)
        upgraded.after = _dumps(doc, upgraded.before)
        result.files.append(upgraded)
    project = root.get("project")
    result.old_catalog = root_path.name == "chartbook.toml" and (
        (isinstance(project, Mapping) and project.get("type") == "catalog") or "pipelines" in root
    )
    # A manifest whose requires_chartbook admits no 0.6 was written for 0.7.0: its notebooks are published as meant
    if not _now_published_as_meant(root):
        result.keyless = [(path, name) for path, name, _ in keyless]
        if notebooks in ("private", "publish") and keyless:
            # The choice, written on each: a later run has nothing to ask
            for _, _, entry in keyless:
                _append_kv(entry, "publish", notebooks == "publish")
            for upgraded, doc in docs:
                upgraded.after = _dumps(doc, upgraded.before)
    return result
