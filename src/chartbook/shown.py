"""What a page shows of an asset that no hash of the asset is of: the one list of it.

An asset has two hashes. Its ``spec_hash`` is of its definition, whose text
leaves out the numbers it cites; its ``content_hash`` is of its file, or of
its data and its definition as typed. A page shows more than either: a
table as it is printed, a preview, the number of another claim, a chart
drawn in the middle of a text, a picture. :func:`of_asset` names each of
those with a hash (a number as it is typed), an index has them as ``shown``,
and a review of an asset's numbers keeps them (``reviewed_shown``) and holds
only while each is the same (:func:`chartbook.reviewed.shown_since`).

=============================  ============================================
In ``shown``                   What it is
=============================  ============================================
``printed``                    The file that a table is printed from
``preview``                    The ``preview_path`` of a table or a chart
``cb:claim/peak#ten_year``     A number that its text cites, as typed (``#ten_year``: a claim's own)
``cb:table/fit``               A chart, a table or a claim that its text draws in place
``figures/fit.png``            A picture in its text
=============================  ============================================

What is left out, and why, is in ``docs_src/design/reviews-and-audit.md``.
The same function reads a project's folder, a commit and a snapshot: only
*read* differs.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
from typing import Any, Callable, Iterator, Mapping, NamedTuple, Optional

from chartbook import hashing, jsonfile

PRINTED, PREVIEW = "printed", "preview"
#: The one name of all that is shown, by one hash, where a review would have too many to list
ALL = "all"

#: Gives the bytes of a file by its path in the project; None where the version read has no such file.
#: What it raises says that nobody can tell from this computer
Read = Callable[[str], Optional[bytes]]


class Unsure(str):
    """What is known of a file that is not to be read here: the hash of its bytes, whose line ends may be another system's, or ``""``.

    A review that names the same hash is of the same file. That one names
    another says nothing.
    """


class Declared(NamedTuple):
    """An asset as a manifest declares it, with the manifest, whose other assets its text may draw."""

    kind: str
    name: str
    entry: Mapping[str, Any]
    manifest: Mapping[str, Any]


#: The fields of an entry that make up what is drawn of it in the text of another: its files, and what it says itself
_DRAWN = {
    "chart": (("path", "preview_path"), ()),
    "table": (("path", "data_path", "preview_path"), ("data", "units")),
    "claim": (("body_path", "data_path", "table_path"), ("body", "data", "values", "units")),
}


def of_asset(what: Declared, read: Read, pinned: Mapping[str, Mapping[str, Any]] = {}) -> dict[str, Optional[str]]:
    """What a page shows of an asset beside what its hashes are of, by the names in this module's table.

    None is a file that is not there: not built, or not kept by the version
    read. An :class:`Unsure` is one that may be there, and not here.

    :raises Exception: What *read* raises of a text: what it draws is not known then.
    :param pinned: The records of ``chartbook.lock``, by ID: another project's
        chart is drawn as its pin names it. One that the lockfile does not
        name is left out.
    """
    found: dict[str, Optional[str]] = {}
    hashes: dict[str, Optional[str]] = {}

    def file(path: str) -> Optional[str]:
        if path not in hashes:
            hashes[path] = _hash_of(path, read)
        return hashes[path]

    for name, path in files_of(what.kind, what.entry).items():
        found[name] = file(path)
    for text, folder, cites in _texts(what, read):
        if cites:
            _add_numbers(found, text, what.name if what.kind == "claim" else None)
        _add_drawn(found, text, what.manifest, file, pinned)
        for path in _pictures(text, folder):
            found[path] = file(path)
    return found


def files_of(kind: str, entry: Mapping[str, Any]) -> dict[str, str]:
    """The files, by their names in ``shown``, that show an asset beside its data: the printed file of a table, a preview."""
    if kind not in ("table", "chart"):
        return {}
    printed, preview = (entry[key] if isinstance(entry.get(key), str) and entry[key].strip() else None for key in ("path", "preview_path"))
    data = hashing.table_data_file(dict(entry)) if kind == "table" else None
    found = {}
    if kind == "table" and printed and printed != data:
        found[PRINTED] = printed
    if preview and preview not in (printed, data):
        found[PREVIEW] = preview
    return found


def is_a_number(name: str) -> bool:
    """Whether a name in ``shown`` is a number that a text cites."""
    return "#" in name and name.startswith(("#", "cb:"))


def well_formed(shown: Any) -> Optional[dict[str, Optional[str]]]:
    """``shown`` of an index, which anyone may have written; None where it is not there, or not of the shape ChartBook writes."""
    if not isinstance(shown, Mapping) or len(shown) > 10_000:
        return None
    ok = all(isinstance(name, str) and len(name) <= 4096 and (value is None or (isinstance(value, str) and len(value) <= 1000)) for name, value in shown.items())
    # Written as JSON, one that could not be read is the empty text that it was
    return {name: Unsure("") if value == "" else value for name, value in shown.items()} if ok else None


def folded(shown: Mapping[str, Optional[str]]) -> dict[str, str]:
    """*shown* as one hash, for a review that would have too many to list."""
    return {ALL: hashing.format_hash(hashlib.sha256(json.dumps({**shown}, sort_keys=True, ensure_ascii=False).encode("utf-8", "surrogatepass")).hexdigest())}


def _hash_of(path: str, read: Read) -> Optional[str]:
    try:
        data = read(posixpath.normpath(path.replace("\\", "/")))
    except Exception:  # noqa: BLE001 - a store or a repository that is away, or a file that cannot be read: nobody can say
        return Unsure("")
    return None if data is None else hashing.hash_as_printed(data)


def _text(path: Any, read: Read) -> str:
    """A text that a page draws; ``""`` where it is not there. What *read* raises goes on: with no text, what it draws is not known."""
    if not isinstance(path, str) or not path.strip():
        return ""
    data = read(posixpath.normpath(path.replace("\\", "/")))
    return "" if data is None else data.decode("utf-8", "replace")


def _texts(what: Declared, read: Read) -> Iterator[tuple[str, str, bool]]:
    """The texts of an asset that a page draws: each with the folder its pictures are named from, and whether no hash is of the numbers it cites."""
    entry = what.entry

    def folder(path: Any) -> str:
        return posixpath.dirname(posixpath.normpath(str(path).replace("\\", "/")))

    if what.kind == "claim":
        if isinstance(entry.get("body"), str):
            yield entry["body"], "", True
        elif entry.get("body_path"):
            yield _text(entry["body_path"], read), folder(entry["body_path"]), True
    if isinstance(entry.get("docs"), str) and entry["docs"]:
        yield entry["docs"], "", True
    elif isinstance(entry.get("docs_path"), str) and entry["docs_path"].strip():
        yield _text(entry["docs_path"], read), folder(entry["docs_path"]), True
    if what.kind in ("note", "notebook") and isinstance(entry.get("path"), str):
        text = _text(entry["path"], read)
        if what.kind == "notebook" or entry["path"].lower().endswith(".ipynb"):
            from chartbook.crosslinks import notebook_markdown

            text = "\n\n".join(cell for _, cell in notebook_markdown(text))
        yield text, folder(entry["path"]), False  # its file is this text, numbers and all


def _add_numbers(found: dict, text: str, claim: Optional[str]) -> None:
    from chartbook import crosslinks

    for link in crosslinks.extract_links(text, owner_claim=claim, require_kind=False):
        if crosslinks.label_is_checked(link):
            times = sum(1 for one in found if one.partition(" ")[0] == link.raw_href)
            found[f"{link.raw_href} ({times + 1})" if times else link.raw_href] = crosslinks.text_of(link)


def _add_drawn(found: dict, text: str, manifest: Mapping[str, Any], file: Callable[[str], Optional[str]], pinned: Mapping[str, Mapping[str, Any]]) -> None:
    from chartbook import crosslinks
    from chartbook.refs import KIND_TABLES

    own_id = (manifest.get("project") or {}).get("id")
    for embed in crosslinks.extract_embeds(text, require_kind=False):
        ref = embed.ref
        if embed.error or ref is None or ref.kind not in _DRAWN or not embed.is_block or embed.style != "inline":
            continue  # a link, wherever it is written
        if ref.is_local or ref.pipeline_id == own_id:
            entry = (manifest.get(KIND_TABLES[ref.kind]) or {}).get(ref.name)
            if isinstance(entry, Mapping):
                found[f"cb:{ref.kind}/{ref.name}"] = _drawn(ref.kind, entry, file)
            continue
        whole = f"{ref.pipeline_id}:{ref.kind}/{ref.name}"
        if (named := _as_pinned(pinned.get(whole))) is not None:
            found[f"cb:{whole}"] = named


def _drawn(kind: str, entry: Mapping[str, Any], file: Callable[[str], Optional[str]]) -> Optional[str]:
    """One hash of all that is drawn of an asset in the text of another; None or :class:`Unsure` where a file of it is."""
    files, said = _DRAWN[kind]
    parts: dict[str, Any] = {key: jsonfile.in_words(entry[key]) for key in said if entry.get(key) is not None}
    for key in files:
        if isinstance(entry.get(key), str) and entry[key].strip():
            parts[key] = file(entry[key])
            if parts[key] is None or isinstance(parts[key], Unsure):
                return None if parts[key] is None else Unsure("")
    return hashing.format_hash(hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8", "surrogatepass")).hexdigest())


def _as_pinned(record: Optional[Mapping[str, Any]]) -> Optional[str]:
    """One hash of what ``chartbook.lock`` names of another project's asset; None where it has none of it."""
    if not isinstance(record, Mapping) or not isinstance(record.get("content_hash"), str):
        return None
    named = [record["content_hash"], *(one for part in ("display", PREVIEW) if (one := pinned_bytes(record, part)))]
    return named[0] if len(named) == 1 else hashing.format_hash(hashlib.sha256("\n".join(named).encode("utf-8")).hexdigest())


def pinned_bytes(record: Mapping[str, Any], part: str) -> Optional[str]:
    """The hash that a pin gives of the bytes of a table's printed file (``display``) or its preview; None where it names none."""
    held = record.get(part)
    return held["content_hash"] if isinstance(held, Mapping) and isinstance(held.get("content_hash"), str) else None


def _pictures(text: str, folder: str) -> list[str]:
    """The pictures of the project that a text names, each by its path in the project; none on the web, nor outside the project."""
    from chartbook.sitefiles import PICTURES

    if not any(ending in text.lower() for ending in PICTURES):
        return []
    from chartbook.check import _is_a_picture
    from chartbook.writers.react import as_the_page_reads, link_spans, relative_target

    found = []
    for start, _, written in link_spans(text):
        if not _is_a_picture(text, start):
            continue  # a link to one, which the page does not show
        target = as_the_page_reads(written)
        top = target.startswith("/") and not target.startswith("//")
        split = relative_target(target[1:] if top else target)
        path = posixpath.normpath(posixpath.join("" if top else folder, split[0])) if split else ""
        if posixpath.splitext(path)[1].lower() in PICTURES and not path.startswith(("..", "/")):
            found.append(path)
    return found
