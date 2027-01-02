"""A diff of two indexes: what changed between two builds, for a reviewer.

``chartbook docs build`` writes ``index.json`` beside the site: every pipeline,
dataframe, chart, notebook, note and model, with a content hash for each.
Two of those files, from two builds, say what a change did without anyone
opening the site: which data moved, which assets were added or taken away,
which pins moved, which model got a new version or lost a label, which
model is now out of date. This is the first reader of the index
(``docs_src/design/index-schema.md``, "What this unblocks"): a build diff,
for reviewing what changed, including what automated tooling changed.

The two indexes are compared **as published**: local absolute paths are
left out of both, so a full index from a build directory and the published
one beside the site compare as equals, and ``generated_at`` is ignored.
Records are matched by kind and ID. The envelope is compared too: a
different ``root`` or ``schema`` is said first, since it means the two
may not be the same site, or not written the same way.

Two things the diff cannot tell apart from a change, and says so in the
docs: a chart file that a renderer writes differently each time (Plotly
embeds a fresh id unless given ``div_id``; ChartBook's own plotting helpers
give one; an executed notebook's HTML carries ids and times from its run),
and a model's ``versions``, ``trained_with``, ``trained_from`` and
``stale_inputs`` and a catalog's ``snapshots``, which are read from the
store of the machine that built the index.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Union

from chartbook import jsonfile
from chartbook._say import short
from chartbook.index import INDEX_FILE, published, published_view
from chartbook.reviewed import NOT_AS_STORED

#: Fields whose change means the asset's data moved; the glimpse, dates and preview a page shows count for a record with no content hash (:func:`_timeless`).
DATA_FIELDS = (
    "content_hash", "definition_hash", "size_bytes", "row_count", "columns", "files", "file_count", "extensions",
    "glimpse", "last_dates", "preview",
)

#: Kinds whose file is a rendering, which a renderer may write differently each time.
RENDERED_KINDS = ("Chart", "Notebook")

#: Kinds whose records carry their values (``values``, ``table``): a change is said value by value and cell by cell.
VALUED_KINDS = ("Claim", "Table")


def _words_changed(before, after) -> bool:
    """Whether a claim's body differs in more than its checked numbers, which are typed again when its values change."""
    from chartbook import crosslinks

    if not (isinstance(before, str) and isinstance(after, str)):
        return True
    return crosslinks.without_checked_text(before, owner_claim="claim") != crosslinks.without_checked_text(after, owner_claim="claim")

#: Fields that are worked out, not declared, with the words for a change in each.
COMPUTED_WORDS = {
    "docs": "write-up changed",
    "code_changed_at": "source changed",
    "code_hash": "code changed",
    "assets": "assets changed",
    "asset_names": "names of its assets changed",
    "pinned_inputs": "pins moved",
    "trained_with": "trained on other data",
    "trained_from": "trained from another snapshot",
    "inputs": "inputs changed",
    "drawn_from": "drawn from another dataframe",
    "drawn_words": "names or units of its lines changed",
    "location": "moved",
    "series": "series changed",
    "site_pages": "site pages changed",
}

#: Envelope fields a difference in which is said before anything else.
ENVELOPE_FIELDS = ("root", "schema")


def _items(value) -> list:
    """A field that is a list of records, as an index of this version writes it; anything else (another schema's, or a file edited by hand) as none."""
    return value if isinstance(value, list) else []


def _names(versions) -> list[str]:
    return [v["version"] for v in _items(versions) if isinstance(v, dict) and isinstance(v.get("version"), str)]


def _some(count: int, what: str, only_one: str) -> str:
    """A count as a reviewer says it: *only_one* of one ("new version"), else "2 new versions"."""
    return only_one if count == 1 else f"{count} {what}"


@dataclass
class Change:
    """One record that is in both indexes and differs.

    Attributes:
        kind: The record's kind, ``Dataframe``, ``Model``, ``Pipeline``...
        id: Its ID.
        fields: Each field that differs, with its value before and after.
        earlier_version: Of a model in two snapshots: whether its bytes are
            those of a version that was there before the first of the two.
    """

    kind: str
    id: str
    fields: dict = field(default_factory=dict)
    earlier_version: bool = False

    @property
    def words(self) -> list[str]:
        """What the change is, in a reviewer's words, in order of weight."""
        said = []
        if self.kind in VALUED_KINDS:
            noun = self.kind.lower()
            spec_changed = "spec_hash" in self.fields
            values_changed = any(name in self.fields for name in ("values", "table"))
            content_changed = any(name in self.fields for name in DATA_FIELDS)
            if spec_changed:
                said.append(f"{noun} definition changed")
            if self.kind == "Table" and content_changed and not values_changed and not spec_changed:
                said.append("rendered differently")  # a display-only table: its file is a rendering
            elif self.kind == "Claim" and content_changed and not values_changed and not spec_changed and "body" in self.fields:
                said.append("numbers in its text changed")  # one it cites from another claim, or its own typed with another rounding
            elif values_changed or (content_changed and not spec_changed):
                said.append(f"{noun} values changed")
            if "body" in self.fields and _words_changed(*self.fields["body"]):
                said.append("claim prose changed")
            if "provenance" in self.fields:
                said.append("provenance changed")
            if "verified_by" in self.fields:
                said.append("verifiers changed")
        elif any(name in self.fields for name in DATA_FIELDS):
            # A chart is a rendering of data, and a notebook's HTML a record
            # of a run; a renderer may write either differently each time
            # (an id, a time), and their data is their dataframes'
            if self.kind == "Model" and "versions" in self.fields and set(_names(self.fields["versions"][1])) - set(_names(self.fields["versions"][0])):
                pass  # a model's new bytes are its new version, which is said below
            elif self.earlier_version:
                said.append("an earlier version again")
            elif self.kind == "Note":
                said += [] if "docs" in self.fields else ["write-up changed"]  # a note is its text, which is said below
            else:
                said.append("rendered differently" if self.kind in RENDERED_KINDS else "files changed" if self.kind == "File" else "data changed")
        if "dependencies" in self.fields:
            before, after = self.fields["dependencies"]
            pins = lambda entries: {str(e.get("id")): e.get("pinned_hash") for e in _items(entries) if isinstance(e, dict)}
            said.append("pins moved" if pins(before) != pins(after) else "dependencies changed")
        if "versions" in self.fields:
            before, after = set(_names(self.fields["versions"][0])), set(_names(self.fields["versions"][1]))
            new, gone = len(after - before), len(before - after)
            if new:
                said.append(_some(new, "new versions", "new version"))
            if gone:
                said.append(_some(gone, "versions gone", "a version gone"))
            if not new and not gone:
                said.append("versions changed")
        if "snapshots" in self.fields:
            before, after = ({(str(s.get("commit")), str(s.get("made_at"))) for s in _items(v) if isinstance(s, dict)} for v in self.fields["snapshots"])
            if after - before:
                said.append(_some(len(after - before), "new snapshots", "new snapshot"))
            if before - after:
                said.append(_some(len(before - after), "snapshots gone", "a snapshot gone"))
            if before == after:
                said.append("versions' sites built differently")
        if "from_snapshot" in self.fields:
            said.append("laid out from another snapshot" if all(self.fields["from_snapshot"]) else "laid out from a snapshot, or no longer")
        if "aliases" in self.fields:
            said.append("labels moved")
        if "stale_inputs" in self.fields:
            _, after = self.fields["stale_inputs"]
            said.append("out of date" if after else "up to date again")
        if "metrics" in self.fields:
            said.append("scores changed")
        if "date_range" in self.fields:
            before, after = self.fields["date_range"]
            last_before, last_after = (
                range_.get("last") if isinstance(range_, dict) and isinstance(range_.get("last"), str) else None
                for range_ in (before, after)
            )
            if last_before and last_after and last_after > last_before:
                said.append("data reaches further")
            elif last_before and last_after and last_after < last_before:
                said.append("data reaches less far")
            else:
                said.append("date range moved")
        for name, words in COMPUTED_WORDS.items():
            if name in self.fields:
                said.append(words)
        if NOT_AS_STORED in self.fields:
            said.append("a typed number is not the stored one" if self.fields[NOT_AS_STORED][1] else "its typed numbers are the stored ones")
        handled = set(DATA_FIELDS) | set(COMPUTED_WORDS) | {
            NOT_AS_STORED,
            "dependencies", "versions", "snapshots", "from_snapshot", "aliases", "stale_inputs", "metrics", "date_range",
            "inputs_now",  # said by stale_inputs when it matters; the inputs' own records say the rest
            "spec_hash",   # derived from declared fields & docs; those fields explain what changed (Claim handles it explicitly)
        }
        if self.kind in VALUED_KINDS:
            handled |= {"values", "table", "body", "provenance", "verified_by", "links_out", "cited_by"}
        if self.kind == "Table":
            # How its data is kept, said by its definition's hash where it matters
            handled |= {"tier", "data_format", "key_cols", "data_path", "preview_path"}
            # What its .tex file draws: read from the file, never declared
            if "tex" in self.fields and not said:
                said.append("rendered differently")
            handled.add("tex")
        elif self.kind == "Review":
            if "current" in self.fields or "status" in self.fields:
                _, after_current = self.fields.get("current", (None, None))
                _, after_status = self.fields.get("status", (None, None))
                if after_status == "fresh" or after_current is True:
                    said.append("review is current")
                elif after_status == "unbuilt":
                    said.append("review target unbuilt")
                else:
                    said.append("review became historical")
                handled |= {"current", "status"}
        rest = sorted(name for name in self.fields if name not in handled)
        if rest:
            said.append("declared differently: " + ", ".join(rest))
        if not said and "spec_hash" in self.fields:
            said.append("specification changed")
        return said


@dataclass
class IndexDiff:
    """What changed between two indexes.

    Attributes:
        envelope: Envelope fields that differ (``root``, ``schema``), with
            their value before and after.
        added: Records in the second index and not the first.
        removed: Records in the first and not the second.
        changed: Records in both that differ, with the fields that do.
    """

    envelope: dict = field(default_factory=dict)
    added: list[dict] = field(default_factory=list)
    removed: list[dict] = field(default_factory=list)
    changed: list[Change] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.envelope or self.added or self.removed or self.changed)

    def to_dict(self) -> dict:
        """The diff as JSON: for a script, or a bot that comments on a pull request."""
        return {
            "envelope": {name: {"before": b, "after": a} for name, (b, a) in self.envelope.items()},
            "added": [{"kind": r["kind"], "id": r["id"]} for r in self.added],
            "removed": [{"kind": r["kind"], "id": r["id"]} for r in self.removed],
            "changed": [
                {
                    "kind": c.kind,
                    "id": c.id,
                    "words": c.words,
                    "fields": {name: {"before": b, "after": a} for name, (b, a) in c.fields.items()},
                }
                for c in self.changed
            ],
        }


def read_index(path: Union[str, Path]) -> dict:
    """Read an ``index.json``; a directory means the ``index.json`` in it.

    :raises ValueError: If the file is not an index: not JSON, no list of
        records, or a record without a kind and an ID.
    :raises OSError: If it cannot be read.
    """
    path = Path(path)
    if path.is_dir():
        path = path / INDEX_FILE
    with open(path, encoding="utf-8") as f:
        try:
            index = jsonfile.load(f)
        except ValueError as error:
            raise ValueError(f"{path} is not JSON: {error}") from None
    if not isinstance(index, dict) or not isinstance(index.get("records"), list):
        raise ValueError(f"{path} is not an index: it has no list of records.")
    for number, record in enumerate(index["records"]):
        if not isinstance(record, dict) or not isinstance(record.get("kind"), str) or not isinstance(record.get("id"), str):
            raise ValueError(
                f"{path} is not an index: record {number} has no kind and id."
            )
    return index


def _key(record: dict) -> tuple:
    return (record["kind"], record["id"])


def _of_two_snapshots(before: dict, after: dict) -> tuple[dict, dict, bool]:
    """A model's record in two snapshots, each with the versions there were once it was made; and whether the second went back to one of them.

    A snapshot's index is written before the snapshot is: its ``versions``
    are those of the snapshots before it, and the version it makes itself is
    first listed by the next one. Compared as they are written, a version was
    said to be new one snapshot late. What a snapshot's version is, its
    content hash says.
    """
    bytes_before, bytes_after = before.get("content_hash"), after.get("content_hash")
    if not (isinstance(bytes_before, str) and isinstance(bytes_after, str)):
        return before, after, False
    listed = [v for r in (after, before) for v in _items(r.get("versions")) if isinstance(v, dict) and isinstance(v.get("version"), str)]

    def name(content_hash: str) -> str:
        return next((v["version"] for v in listed if v.get("content_hash") == content_hash), content_hash.rpartition(":")[2][:12])

    known = _names(before.get("versions"))
    known += [name(bytes_before)] * (name(bytes_before) not in known)
    made = [name(bytes_after)] * (name(bytes_after) not in known)
    back = bytes_after != bytes_before and not made
    return (
        {**before, "versions": [{"version": v} for v in known]},
        {**after, "versions": [{"version": v} for v in [*known, *made]]},
        back,
    )


def _as_far_as_both_say(before: dict, after: dict) -> tuple[dict, dict]:
    """A model's record twice, with what it was trained on only where both say it, and none stale where one does not say.

    The build that makes a version has no snapshot of it to read yet, so its
    index does not say what the version was trained on, and the next one does,
    of the same bytes and the same data. Compared as they are, a snapshot
    that changed nothing read as "up to date again; trained on other data".
    """
    kept = ({**before, "stale_inputs": before.get("stale_inputs") or []}, {**after, "stale_inputs": after.get("stale_inputs") or []})
    for name in ("trained_with", "inputs_now"):
        if not (before.get(name) and after.get(name)):
            for record in kept:
                record.pop(name, None)
    return kept


def _with_what_its_text_shows(before: dict, after: dict) -> dict:
    """The earlier record of a claim, whose ``inputs`` have what its text shows and cites too, as 0.9.3 was the first to write them (:func:`chartbook.crosslinks.rests_on`)."""
    from chartbook import crosslinks

    was, now = _items(before.get("inputs")), _items(after.get("inputs"))
    body = before.get("body")
    new = [one for one in now if isinstance(one, str) and one not in was]
    if not new or not isinstance(body, str):
        return before
    owner, _, name = before["id"].rpartition(":")
    shown = {str(ref.in_pipeline(owner) if ref.is_local else ref) for ref in crosslinks.rests_on(body, name.rpartition("/")[2])}
    if not shown.issuperset(new) or [*was, *new] != now:
        return before
    pins = after.get("pinned_inputs") if isinstance(after.get("pinned_inputs"), dict) else {}
    pinned = {**{one: pins[one] for one in new if one in pins}, **(before.get("pinned_inputs") or {})}
    return {**before, "inputs": now, **({"pinned_inputs": pinned} if pinned else {})}


def diff(before: dict, after: dict, *, snapshots: bool = False) -> IndexDiff:
    """Compare two indexes, as published, record by record.

    :param before: The earlier index, as :func:`read_index` gives it.
    :param after: The later one.
    :param snapshots: Whether the two are those of a pipeline's snapshots,
        where a model's content hash says which version each is
        (:func:`_of_two_snapshots`); two builds are compared as they are.
    """
    result = IndexDiff()
    for name in ENVELOPE_FIELDS:
        if before.get(name) != after.get(name):
            result.envelope[name] = (before.get(name), after.get(name))
    # Read, not copied: an index is compared as published without a copy of it, and only what differs is copied
    first = {_key(r): _timeless(r) for r in _as_published(before).get("records", [])}
    second = {_key(r): _timeless(r) for r in _as_published(after).get("records", [])}
    for key in sorted(set(second) - set(first)):
        result.added.append(copy.deepcopy(second[key]))
    for key in sorted(set(first) - set(second)):
        result.removed.append(copy.deepcopy(first[key]))
    for key in sorted(set(first) & set(second)):
        a, b = first[key], second[key]
        back = False
        if key[0] == "Model":
            a, b = _as_far_as_both_say(a, b)
            if snapshots:
                a, b, back = _of_two_snapshots(a, b)
        if key[0] in VALUED_KINDS and isinstance(a.get("content_hash"), str) and a.get("content_hash") == b.get("content_hash"):
            # Its files are the same, and its definition as it is written is one of them: a spec_hash that differs
            # is worked out otherwise by the ChartBook that made the later one (0.9.0 leaves the checked numbers
            # out of it), and nothing of the claim or table changed
            a, b = {**a, "spec_hash": None}, {**b, "spec_hash": None}
        if key[0] == "Claim":
            a = _with_what_its_text_shows(a, b)
        if key[0] == "Pipeline":
            # Which file is another is the reviews' to say; each asset whose code it is says that its code changed
            a, b = ({name: value for name, value in one.items() if name != "code_files"} for one in (a, b))
        # Of the same fields as its spec_hash, which says that they changed; and two that follow from its reviews
        a, b = ({name: value for name, value in one.items() if name not in ("method_hash", "same_text", "review_rules_not_met")} for one in (a, b))
        if key[0] == "Review":
            # Why it is out of date is no news of its own: `status` says that it became so, and each ChartBook says why in its words
            a, b = ({name: value for name, value in one.items() if name not in ("why", "hashed_before")} for one in (a, b))
        if key[0] == "Model" and a.get("metrics") != b.get("metrics"):
            from chartbook.reviews import same_scores

            # Scores that differ in binary noise alone (0.3 and 0.30000000000000004) are the same scores, as a review reads them
            if same_scores(a.get("metrics"), b.get("metrics")):
                b = {**b, "metrics": a.get("metrics")}
        if a == b:
            continue
        fields = {
            name: copy.deepcopy((a.get(name), b.get(name)))
            for name in sorted(set(a) | set(b))
            if a.get(name) != b.get(name)
        }
        result.changed.append(Change(key[0], key[1], fields, back))
    return result


def _as_published(index: dict) -> dict:
    """An index as :func:`chartbook.index.published` gives it, sharing what it does not change where its shape allows."""
    try:
        return published_view(index)
    except Exception:  # noqa: BLE001 - an index of another shape: compared as published says it, error and all
        return published(index)


#: What a page shows of a file's data, worked out from its bytes: a file's content hash says whether they moved.
SHOWN_FIELDS = ("glimpse", "last_dates", "preview")


def _timeless(record: dict) -> dict:
    """A record without when its file was written: the diff reads what a file holds, not when.

    Nor, for a file, what its page shows of it (:data:`SHOWN_FIELDS`):
    its content hash says whether its bytes moved, and a snapshot made
    since 0.5 records a glimpse that one made before did not, of the same
    bytes, as a newer polars may print the same rows otherwise. A table in
    a source has no content hash, and keeps them.
    """
    location = record.get("location")
    if isinstance(location, dict) and "modified_at" in location:
        record = {**record, "location": {k: v for k, v in location.items() if k != "modified_at"}}
    if record.get("content_hash"):
        record = {k: v for k, v in record.items() if k not in SHOWN_FIELDS}
    return record


def _short(value) -> str:
    """A value for a line of text: a hash by its first letters, the dates of a table as ``… to …``, a number as is, a list whole."""
    if isinstance(value, str) and value.startswith("sha256:"):
        return short(value)
    if isinstance(value, dict) and value.keys() == {"first", "last"}:
        return f"{value['first']} to {value['last']}"
    if value is None:
        return "(none)"
    if isinstance(value, (int, float)):
        return str(value)
    return jsonfile.dumps(value, default=str, ensure_ascii=False)


def column_words(change) -> list[str]:
    """The columns a change adds and takes away, by name, as one line of a history says them."""
    if "columns" not in change.fields:
        return []
    before, after = (_column_names(v) for v in change.fields["columns"])
    new, gone = [c for c in after if c not in before], [c for c in before if c not in after]

    def named(columns, word):
        more = f" and {len(columns) - 5} more" if len(columns) > 5 else ""
        return [f"{word} {', '.join(columns[:5])}{more}"] if columns else []

    return named(new, "new columns" if len(new) > 1 else "new column") + named(gone, "columns gone:" if len(gone) > 1 else "column gone:")


def _column_names(columns) -> list[str]:
    return [c["name"] for c in _items(columns) if isinstance(c, dict) and isinstance(c.get("name"), str)]


def _fmt_claim_scalar(entry) -> str:
    """Compact human representation of a single claim value entry from ``index.json``."""
    if isinstance(entry, dict) and "value" in entry:
        unit = entry.get("unit")
        text = f"{entry['value']} {unit}" if unit else str(entry["value"])
        if entry.get("se") is not None:
            text += f" (se={entry['se']})"
        return text
    if isinstance(entry, dict) and "values" in entry:
        unit = entry.get("unit")
        vals = jsonfile.dumps(entry["values"], default=str, ensure_ascii=False)
        return f"{vals} {unit}" if unit else vals
    return _short(entry)


def _is_leaf(item: object) -> bool:
    """Whether an index ``values`` entry is one value or a vector, and not a group (the shared leaf predicate, spec §3.3)."""
    if not isinstance(item, dict):
        return True
    if "value" in item:
        return not isinstance(item["value"], (dict, list))
    if "values" in item:
        values = item["values"]
        return isinstance(values, list) or (isinstance(values, dict) and not any(isinstance(v, dict) for v in values.values()))
    return False


def _leaves(values: dict, prefix: str = "") -> dict:
    """An index ``values`` mapping with its groups walked: each value and vector by its path (``ols/beta``)."""
    found: dict = {}
    for key, item in values.items():
        path = f"{prefix}{key}"
        if _is_leaf(item):
            found[path] = item
        else:
            found.update(_leaves(item, f"{path}/"))
    return found


def _format_claim_deltas(change: Change) -> list[str]:
    """Format key-by-key numeric/vector and keyed-CSV cell deltas from ``index.json`` alone (zero data-store reads)."""
    lines: list[str] = []
    if "values" in change.fields:
        before_raw, after_raw = change.fields["values"]
        before = _leaves(before_raw) if isinstance(before_raw, dict) else {}
        after = _leaves(after_raw) if isinstance(after_raw, dict) else {}
        for key in sorted(set(before) | set(after)):
            if key not in before:
                lines.append(f"    value +{key}: {_fmt_claim_scalar(after[key])}")
            elif key not in after:
                lines.append(f"    value -{key}: {_fmt_claim_scalar(before[key])}")
            elif before[key] != after[key]:
                b_item, a_item = before[key], after[key]
                if (
                    isinstance(b_item, dict) and isinstance(a_item, dict)
                    and isinstance(b_item.get("values"), dict) and isinstance(a_item.get("values"), dict)
                ):
                    b_vec, a_vec = b_item["values"], a_item["values"]
                    unit_b, unit_a = b_item.get("unit"), a_item.get("unit")
                    if unit_b != unit_a:
                        lines.append(f"    value {key} unit: {unit_b or '(none)'} -> {unit_a or '(none)'}")
                    u_suffix = f" {unit_a}" if unit_a else ""
                    for vk in sorted(set(b_vec) | set(a_vec)):
                        if vk not in b_vec:
                            lines.append(f"    value +{key}/{vk}: {a_vec[vk]}{u_suffix}")
                        elif vk not in a_vec:
                            lines.append(f"    value -{key}/{vk}: {b_vec[vk]}{u_suffix}")
                        elif b_vec[vk] != a_vec[vk]:
                            lines.append(f"    value {key}/{vk}: {b_vec[vk]} -> {a_vec[vk]}{u_suffix}")
                else:
                    lines.append(f"    value {key}: {_fmt_claim_scalar(b_item)} -> {_fmt_claim_scalar(a_item)}")

    if "table" in change.fields:
        before_tbl, after_tbl = change.fields["table"]
        b_dict = before_tbl if isinstance(before_tbl, dict) else {}
        a_dict = after_tbl if isinstance(after_tbl, dict) else {}
        key_cols = a_dict.get("key_cols") or b_dict.get("key_cols")
        if not key_cols:
            key_col = a_dict.get("key_col") or b_dict.get("key_col")
            key_cols = [key_col] if isinstance(key_col, str) and key_col else []
        key_cols = [str(column) for column in key_cols if isinstance(column, str)] if isinstance(key_cols, list) else []
        b_rows_list = b_dict.get("rows") if isinstance(b_dict.get("rows"), list) else []
        a_rows_list = a_dict.get("rows") if isinstance(a_dict.get("rows"), list) else []
        a_units = a_dict.get("units") if isinstance(a_dict.get("units"), dict) else {}

        def keyed(rows: list) -> dict:
            # A row's key is its key columns' values joined by "/", as a reference names it (#S1/B1/alpha)
            return {
                "/".join(str(r[column]) for column in key_cols): r
                for r in rows if isinstance(r, dict) and all(column in r for column in key_cols)
            }

        if key_cols:
            b_rows, a_rows = keyed(b_rows_list), keyed(a_rows_list)
            for rkey in sorted(set(b_rows) | set(a_rows)):
                if rkey not in b_rows:
                    lines.append(f"    row +{rkey}")
                elif rkey not in a_rows:
                    lines.append(f"    row -{rkey}")
                else:
                    brow, arow = b_rows[rkey], a_rows[rkey]
                    for col in sorted((set(brow) | set(arow)) - set(key_cols)):
                        if brow.get(col) != arow.get(col):
                            u_suffix = f" {a_units[col]}" if a_units.get(col) else ""
                            lines.append(
                                f"    cell {rkey}/{col}: {_short(brow.get(col))} -> {_short(arow.get(col))}{u_suffix}"
                            )
    return lines


def format_diff(found: IndexDiff) -> str:
    """The diff as text, one line per record, with hashes and counts for data."""
    if found.empty:
        return "Nothing changed."
    lines = []
    for name, (before, after) in found.envelope.items():
        lines.append(f"The {name} differs: {_short(before)} -> {_short(after)}")
    if "schema" in found.envelope:
        lines.append("  The two were written in different layouts; the records may not compare like for like.")
    if found.added:
        lines.append(f"Added {len(found.added)}:")
        lines += [f"  {r['kind']} {r['id']}" for r in found.added]
    if found.removed:
        lines.append(f"Removed {len(found.removed)}:")
        lines += [f"  {r['kind']} {r['id']}" for r in found.removed]
    if found.changed:
        lines.append(f"Changed {len(found.changed)}:")
        for change in found.changed:
            lines.append(f"  {change.kind} {change.id}: {'; '.join(change.words)}")
            for name in ("spec_hash", "content_hash", "definition_hash", "row_count", "stale_inputs", "date_range"):
                if name in change.fields:
                    b, a = change.fields[name]
                    lines.append(f"    {name}: {_short(b)} -> {_short(a)}")
            if change.kind in VALUED_KINDS:
                lines.extend(_format_claim_deltas(change))
            if "columns" in change.fields:
                b, a = (_column_names(v) for v in change.fields["columns"])
                added, gone = [c for c in a if c not in b], [c for c in b if c not in a]
                if added:
                    lines.append(f"    columns added: {', '.join(added)}")
                if gone:
                    lines.append(f"    columns gone: {', '.join(gone)}")
                if not added and not gone:
                    lines.append("    columns: types changed")
            if "versions" in change.fields:
                b, a = (set(_names(v)) for v in change.fields["versions"])
                if a - b:
                    lines.append(f"    new: {', '.join(sorted(a - b))}")
                if b - a:
                    lines.append(f"    gone: {', '.join(sorted(b - a))}")
    return "\n".join(lines)
