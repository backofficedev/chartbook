"""What a review keeps of what it was given for, and what has changed since, in words.

A review names a hash, and a hash that differs says only that something is
another. So ``chartbook review add`` writes beside it, where it is short,
what the reviewer had before them: the numbers of a claim or a table
(``reviewed_values``), the numbers a claim's text shows
(``reviewed_text``), the rows and last date of a dataframe
(``reviewed_data``), the definition of any asset (``reviewed_definition``), and
the title and description of a claim or a table (``reviewed_title``), which are
in no hash of it.
A model's scores are kept by :mod:`chartbook.reviews` (``scores``), which
also compares them for whether the review holds; nothing here decides that but
for the title (:func:`title_changed`) and the files that show a table (:func:`shown_since`).

:func:`what_changed` is the one place that says why a review is out of
date: ``chartbook audit``, ``chartbook review ls``, ``chartbook get-docs``
and every site print its words.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from typing import Any, Callable, Mapping, NamedTuple, Optional

from chartbook import jsonfile

#: The fields of a review that hold what it was given for, all of which ``chartbook review add`` writes itself
VALUES, TEXT, DATA, DEFINITION, TITLE = "reviewed_values", "reviewed_text", "reviewed_data", "reviewed_definition", "reviewed_title"
KEPT_KEYS = (VALUES, TEXT, DATA, DEFINITION, TITLE)

#: The most values a review lists, and the longest list of them; and how long a definition's text may be to be kept as it is
MOST, LONGEST = 50, 2000
#: How many changes a sentence names, before how many more there are
NAMED = 3
#: The longest run of words of a text that is said as it was and as it is
_FEW_WORDS = 12


class Change(NamedTuple):
    """Why a review is out of date: the sentence, and whether it names what was what (or only that something changed)."""

    why: str
    named: bool


# What a review keeps ------------------------------------------------------------------------------------------------


def values_of(record: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    """Each value of a claim's or a table's index record by its part (``ten_year``, ``ols/beta``, ``2026-10/rate``); None where it lists none, or not all."""
    from chartbook.writers import values as shown

    if not isinstance(record, Mapping):
        return None
    if isinstance(record.get("values"), Mapping):
        return dict(shown.leaves(dict(record["values"])))
    table = record.get("table")
    if not isinstance(table, Mapping) or not isinstance(table.get("rows"), list):
        return None
    rows, columns, keys = table["rows"], table.get("columns"), shown.key_columns(dict(table))
    count, wide = table.get("row_count"), table.get("column_count")
    if not keys or not isinstance(columns, list) or (isinstance(count, int) and count > len(rows)) or (isinstance(wide, int) and wide > len(columns)):
        return None  # the index has the first of them: of the others it cannot be said that they are as they were
    units = table["units"] if isinstance(table.get("units"), Mapping) else {}
    return {
        f"{shown.row_key(row, keys)}/{column}": {"value": row[column], "unit": units[column]} if units.get(column) else row[column]
        for row in rows if isinstance(row, dict) for column in columns if column not in keys and column in row
    }


def text_of(record: Optional[Mapping[str, Any]]) -> Optional[dict[str, str]]:
    """Each number that a claim's text shows, as it is typed there, by the link that says whose it is; None where the text shows none.

    A claim may cite a number of another claim beside its own
    (``It stands at [1.95%](cb:claim/curve#ten_year) today``). That one is
    in no value of the claim, and a review was given for it all the same.
    """
    from chartbook import crosslinks

    body = record.get("body") if isinstance(record, Mapping) and record.get("kind") == "Claim" else None
    if not isinstance(body, str):
        return None
    found: dict[str, str] = {}
    for link in crosslinks.extract_links(body, owner_claim="this"):
        if crosslinks.label_is_checked(link):
            times = sum(1 for one in found if one.partition(" ")[0] == link.raw_href)
            found[f"{link.raw_href} ({times + 1})" if times else link.raw_href] = crosslinks.text_of(link)
    return found or None


def data_of(record: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    """How many rows a dataframe's record has, and its last date; None where it says neither."""
    if not isinstance(record, Mapping) or record.get("kind") != "Dataframe":
        return None
    span = record.get("date_range")
    last = span.get("last") if isinstance(span, Mapping) else record.get("last")
    rows = record.get("row_count")
    found = {
        **({"rows": rows} if isinstance(rows, int) and not isinstance(rows, bool) else {}),
        **({"last": last} if isinstance(last, str) and last else {}),
    }
    return found or None


def title_of(record: Optional[Mapping[str, Any]]) -> Optional[dict[str, str]]:
    """The ``name`` and the ``description`` a page shows of a claim or a table; None of any other asset, and where the record does not say.

    They are in no hash of it, so a review keeps them beside the hashes. Any
    other asset has them in its definition. One with no ``name`` goes by its
    own. A lockfile's record of a claim has neither: it says nothing of them
    (:data:`UNKNOWN_TITLE`).
    """
    if not isinstance(record, Mapping) or record.get("kind") not in ("Claim", "Table"):
        return None
    if record.get(UNKNOWN_TITLE) or not any(key in record for key in ("name", "description", "body", "tier")):
        return None
    if isinstance(record.get(WHOLE_TITLE), Mapping):
        return dict(record[WHOLE_TITLE])
    ref = record.get("ref") if isinstance(record.get("ref"), Mapping) else {}
    own = ref.get("name") or str(record.get("id") or "").rpartition("/")[2]
    # On one line, as a page has them, and all of it: a long one by its hash
    shown = {"name": _whole_line(record.get("name") or own), "description": _whole_line(record.get("description"))}
    return {key: _hashed(said) if len(said) > LONGEST // 4 else said for key, said in shown.items() if said}


def _whole_line(value: Any) -> str:
    return _line(value, len(value) + 1) if isinstance(value, str) else ""


def shows_a_number(record: Mapping[str, Any]) -> bool:
    """Whether a page of *record* shows a number that a review of its definition is not of; False of a claim alone, one with no data whose text cites none.

    A number that is typed in the text with no link is a word of the
    definition. One that the text cites (``[4.26%](cb:claim/peak#ten_year)``)
    is not, nor is what an asset that it embeds shows. Where the record
    does not have the text, that there is none cannot be said.
    """
    from chartbook import crosslinks
    from chartbook.hubs import STORED_TEXT

    location = record.get("location") if isinstance(record.get("location"), Mapping) else {}
    if record.get("kind") != "Claim" or not isinstance(record.get("body"), str) or record.get("values") or record.get("table") or location.get("path"):
        return True
    if len(record["body"]) >= STORED_TEXT:
        return True  # a catalog cuts it there, and what it cites after that is not seen
    return text_of(record) is not None or bool(crosslinks.extract_embeds(record["body"]))


def title_changed(review: Mapping[str, Any], target: Mapping[str, Any]) -> Optional[Change]:
    """That the title or the description of a claim or a table is not the one *review* was given for; None where it is, or where either does not say."""
    then, now = review.get(TITLE), title_of(target)
    if not isinstance(then, Mapping) or now is None:
        return None
    called = {"name": "title", "description": "description"}
    others = [key for key in called if then.get(key) != now.get(key)]
    if not others:
        return None
    whole = f"its {' and its '.join(called[key] for key in others)} changed since"
    said = []
    for key in others:
        it = "it" if len(others) == 1 else f"the {called[key]}"
        was, is_now = then.get(key), now.get(key)
        if isinstance(is_now, str) and is_now.startswith("sha256:") and isinstance(was, str):
            said.append(f"{it} changed")
        else:
            said += _text_changed(it, was, is_now)
    return Change(whole + (f": {'; '.join(said)}" if said != ["it changed"] else ""), True)


def definition_kept(definition: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    """*definition*, as a review of one covers it, as its review lists it: a long text by its hash, and nothing where the rest is long too."""
    if not isinstance(definition, Mapping):
        return None
    kept = {str(k): _hashed(v) if isinstance(v, str) and len(v) > LONGEST // 2 else v for k, v in definition.items()}
    return kept if _fits(kept) else None


def to_keep(record: Mapping[str, Any], scope: str, definition: Optional[Mapping[str, Any]]) -> list[tuple[str, dict]]:
    """What a review of *record* writes of what it is given for, as ``(field, table)``; empty where there is nothing, or too much, to list."""
    title = title_of(record)
    if scope == "definition":
        found = [(DEFINITION, definition_kept(definition)), (TITLE, title)]
    else:
        values = values_of(record) if record.get("kind") in ("Claim", "Table") else None
        # The numbers of a claim or a table have their units with them; those of a dataframe have them in its definition
        units = definition_kept(definition) if record.get("kind") == "Dataframe" else None
        found = [
            (VALUES, values if values is not None and len(values) <= MOST and _fits(values) else None), (TEXT, text_of(record)), (DATA, data_of(record)),
            (DEFINITION, units), (TITLE, title),
        ]
    return [(key, jsonfile.in_words(kept)) for key, kept in found if kept and _fits(kept)]


def read(item: Mapping[str, Any]) -> dict[str, dict]:
    """What a review's entry or record keeps of what it was given for, by its field."""
    return {key: dict(item[key]) for key in KEPT_KEYS if isinstance(item.get(key), Mapping)}


def keeps_its_numbers(item: Mapping[str, Any]) -> bool:
    """Whether a review keeps what its numbers, its rows or its definition were, and not its title alone."""
    return any(key != TITLE for key in read(item))


def _fits(kept: Mapping[str, Any]) -> bool:
    try:
        return len(jsonfile.dumps(kept, ensure_ascii=False)) <= LONGEST and not _has_none(kept)
    except (TypeError, ValueError):
        return False


def _has_none(value: Any) -> bool:
    """Whether a null is in it anywhere, which no TOML file holds."""
    inside = value.values() if isinstance(value, Mapping) else value if isinstance(value, (list, tuple)) else ()
    return value is None or any(_has_none(item) for item in inside)


def _hashed(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


# Which definition a review is of --------------------------------------------------------------------------------------

#: Where the record of an asset has the other hash of its definition while an index is made and judged: as typed, its
#: checked numbers with it, or without them in a record made before 0.9.0. No index that is written has it
OTHER_HASH = "_other_spec_hash"
#: How 0.9.0 and 0.9.1 began to say, in the index of a snapshot too, that a review of a definition that had not changed is out of date
SAID_BY_0_9_0 = "it was recorded before ChartBook 0.9.0, which leaves the checked numbers out of a definition's hash"


def names_of_definition(record: Mapping[str, Any]) -> tuple[str, ...]:
    """The hashes by which a review may name the definition *record* has: its ``spec_hash``, and the other one where the record has it.

    Before 0.9.0 the ``spec_hash`` was of the definition as typed. A claim's
    or a table's pinned record has it as the hash of ``definition.json``.
    """
    files = record.get("files") if isinstance(record.get("files"), (list, tuple)) else ()  # a store's index may hold anything
    bundled = next((f.get("content_hash") for f in files if isinstance(f, Mapping) and f.get("path") == "definition.json"), None)
    found = (record.get("spec_hash") or record.get("definition_hash"), record.get(OTHER_HASH), bundled)
    return tuple(one for one in found if isinstance(one, str) and one)


def is_of_definition(named: Optional[str], record: Mapping[str, Any]) -> bool:
    """Whether a review that names *named* as the definition's hash is of the definition *record* has.

    The one rule, wherever a review is read. A review recorded since 0.9.0
    names the ``spec_hash``, and is of the definition's words; one from
    before names the hash of what its author saw, the words and the checked
    numbers, and is of those very ones.
    """
    return named in names_of_definition(record)


# The files that show a table --------------------------------------------------------------------------------------------

#: The field of a value review, and of a table's record in an index, that has the hash of the table's printed file, where its data is in another
PRINTED = "printed_hash"
#: The same of its preview, whatever the table is made of
PREVIEW = "preview_hash"
#: Each of them as a sentence names it, and what a pin and a snapshot call it (:data:`chartbook.store.COMPANIONS`)
SHOWN_BY = {PRINTED: ("printed table", "display"), PREVIEW: ("preview", "preview")}
#: In a record while an index is made and judged, as :data:`OTHER_HASH`: its files that show it (:class:`Shown`), as the version it is of has them
SHOWN = "_shown_files"
#: The same: its title and description, whole, where the record has them cut (:func:`title_of`)
WHOLE_TITLE = "_whole_title"
#: The same: what gives its definition, as a review of one covers it (:class:`Once`), to say what of it is another
DEFINITION_HERE = "_definition_here"
#: What only the making of an index knows, and none that is written has
WHILE_JUDGED = (OTHER_HASH, SHOWN, WHOLE_TITLE, DEFINITION_HERE)
#: In the record of a pinned asset, that the definition the pin has of it cannot be looked up here
UNKNOWN_DEFINITION = "_definition_unknown"
#: The same of the title of a pinned claim or table
UNKNOWN_TITLE = "_title_unknown"


class Once:
    """What *read* gives, read when it is first asked for and never again; a copy of a record that has one has the same."""

    def __init__(self, read: Callable[[], Any]) -> None:
        self._read: Optional[Callable[[], Any]] = read
        self._found: Any = None

    def __call__(self) -> Any:
        if self._read is not None:
            self._found, self._read = self._read(), None
        return self._found

    def __deepcopy__(self, memo: dict) -> "Once":
        return self


class Shown:
    """A file that shows a table: its path, and its hash as a review names it (:func:`chartbook.hashing.hash_as_printed`), found when it is asked for.

    :param path: As ``chartbook.toml`` declares it.
    :param text: That hash, where the record has it.
    :param of_bytes: The hash of its bytes as they are, as a pin or a snapshot
        names it. A review that names this one was given for this very file;
        one that names another may be of the same text with other line ends.
    :param of: Which version it is of, in words; ``""`` for a file of the project itself, which a build writes.
    :param read: Finds the hash where the record does not have it: with it, or
        None, whether that version was there to look in.
    """

    def __init__(self, path: str, text: Optional[str] = None, of_bytes: Optional[str] = None, of: str = "", read: Optional[Callable[["Shown"], tuple]] = None) -> None:
        self.path, self.of_bytes, self.of = path, of_bytes, of
        self._found = (text, True) if text else (None, False) if read is None else None
        self._read = read

    def __deepcopy__(self, memo: dict) -> "Shown":
        return self  # it says one thing for good, and what reads it may hold a store

    def _look(self) -> tuple:
        if self._found is None:
            assert self._read is not None
            self._found = self._read(self)
        return self._found

    @property
    def text(self) -> Optional[str]:
        """Its hash as a review names it; None where the file is not there to read."""
        return self._look()[0]

    @property
    def not_kept(self) -> bool:
        """Whether the version it is of was looked in, and has no copy of it: git ignores it, or it was not built."""
        return bool(self.of) and self._look() == (None, True) and not self.of_bytes


def shown_files(record: Mapping[str, Any]) -> dict[str, Shown]:
    """The files that show a table apart from its data, by the field of a review that names each; empty of any other asset.

    A page shows the printed file, or the preview in its place, and none of
    the hashes of a table with data is of them. Of a table that is only its
    printed file, that is its ``content_hash``.
    """
    if record.get("kind") != "Table":
        return {}
    if isinstance(record.get(SHOWN), Mapping):
        return dict(record[SHOWN])
    location = record["location"] if isinstance(record.get("location"), Mapping) else {}
    if location.get("kind") == "table_bundle":  # a pin's record, or a snapshot's
        printed, preview, data = location.get("display_path"), location.get("preview_path"), location.get("data_path")
    else:
        printed, preview, data = location.get("path"), record.get("preview_path"), record.get("data_path")
        if record.get("tier") != 3:
            printed, data = None, printed  # it is its data, or all there is
    paths = {PRINTED: printed, PREVIEW: preview if preview not in (printed, data) else None}
    found = {}
    for which, path in paths.items():
        if isinstance(path, str) and path.strip():
            part = record.get(SHOWN_BY[which][1])
            found[which] = Shown(
                path, record[which] if isinstance(record.get(which), str) else None,
                part["content_hash"] if isinstance(part, Mapping) and isinstance(part.get("content_hash"), str) else None,
            )
    return found


def shown_since(review: Mapping[str, Any], target: Mapping[str, Any], pinned: bool = False) -> tuple[str, Optional[str]]:
    """Whether *review*, of the numbers of a table, is of the files that show it as they are now: ``fresh``, ``stale``, ``unbuilt`` or ``before``, and why.

    ``before`` is of a review that names none of them, recorded before 0.9.2,
    which keeps them with it. Where a file is not there to compare with,
    nobody can say that it is the one reviewed, and the review waits
    (``unbuilt``).

    :param pinned: Whether the review is one's own of another project's
        table. Of a version with no copy of a file, it was given for what
        there is to see of it, the data.
    """
    whole = isinstance(review.get(TITLE), Mapping)  # which every review of a table has since 0.9.2
    changed: list[str] = []
    since: list[str] = []
    waits: list[tuple[str, Shown]] = []
    for which, file in shown_files(target).items():
        given, called = review.get(which), SHOWN_BY[which][0]
        if given:
            if given != file.of_bytes and given != file.text:
                changed.append(called) if file.text else waits.append((called, file))
        elif not whole:
            return "before", None
        elif pinned and file.text is None and not file.of_bytes:
            if not file.not_kept:
                waits.append((called, file))
        else:
            since.append("it is printed in a file of its own" if which == PRINTED else "it has a preview")
    if changed:
        return "stale", f"its {' and its '.join(changed)} changed since, and its data did not"
    if since:
        return "stale", f"{since[0]} since, which nobody reviewed"
    return ("unbuilt", cannot_be_checked(waits)) if waits else ("fresh", None)


#: How every sentence begins that says why a review is neither held nor out of date
CANNOT = "it cannot be checked"


def cannot_be_checked(waits: list[tuple[str, Shown]]) -> str:
    """Why a review waits for files that show its table: what is to be built, or which version has them not."""
    are = "is" if len(waits) == 1 else "are"
    of = waits[0][1].of
    if not of:
        return f"{CANNOT} until {' and '.join(_line(file.path, 200).removeprefix('./') for _, file in waits)} {are} built"
    names = " and its ".join(called for called, _ in waits)
    if all(file.not_kept for _, file in waits):
        return f"{CANNOT}: {of} has no copy of its {names}"
    return f"{CANNOT}: its {names} in {of} {are} not on this computer"


# What changed since -------------------------------------------------------------------------------------------------


def what_changed(review: Mapping[str, Any], target: Mapping[str, Any], definition: Optional[Mapping[str, Any]] = None) -> Change:
    """Why *review*, whose hash is not *target*'s, is out of date: what was what when it was given, where the review keeps that.

    :param review: A review's record, with the fields :func:`to_keep` wrote.
    :param target: The record of what it is of, as it is now.
    :param definition: The definition there is now, as a review of one covers
        it; None where who asks has only the record of the asset.
    """
    kept = read(review)
    if (review.get("scope") or "value") == "definition":
        said = _definition_changes(kept[DEFINITION], definition) if DEFINITION in kept and definition is not None else []
        return _sentence("its definition", said)
    seen = review.get("spec_hash") or review.get("definition_hash")
    redefined = bool(isinstance(seen, str) and seen and names_of_definition(target) and not is_of_definition(seen, target))
    same_files = target.get("content_hash") == review.get("target_hash")
    kind = target.get("kind")
    if kind in ("Claim", "Table"):
        now = values_of(target)
        if VALUES in kept and now is not None:
            said = _values_changed(kept[VALUES], now)
            shown_then, shown_now = kept.get(TEXT), text_of(target) or {}
            said += _text_changed_numbers(shown_then or {}, shown_now, own=not said)
            if said:
                return _sentence("its numbers and its definition" if redefined else "its numbers", said)
            if redefined:
                return Change("its definition changed since, and its numbers did not", True)
            if shown_now and shown_then is None:  # its text shows numbers, and nobody kept which it showed then
                return Change("its text or its files were written again since, and its values are the same", True)
            return Change("its files were written again since, and its numbers are the same", True)
        if same_files:
            return _sentence("its definition", [])
        return Change("its definition changed since, and its numbers may have", False) if redefined else _sentence("its numbers", [])
    if same_files:
        return _sentence("its definition", _definition_changes(kept[DEFINITION], definition) if DEFINITION in kept and definition is not None else [])
    if kind == "Dataframe":
        return _data_changed(kept.get(DATA), data_of(target))
    return _sentence("its file" if isinstance(kind, str) else "it", [])


def numbers_or_file(kind: Any) -> str:
    """What a review that is not of an asset's definition is of: the ``numbers`` of a claim, a table, a model or a dataframe, and the ``file`` of any other."""
    return "numbers" if str(kind).lower() in ("claim", "table", "model", "dataframe") else "file"


def _sentence(what: str, said: list[str]) -> Change:
    few = "; ".join(said[:NAMED]) + (f"; and {len(said) - NAMED:,} more" if len(said) > NAMED else "")
    return Change(f"{what} changed since" + (f": {few}" if few else ""), bool(few))


def _line(value: Any, longest: int = 60) -> str:
    from chartbook.identity import plain_line

    return plain_line(value, longest)


def changes(then: Mapping[str, Any], now: Mapping[str, Any], same: Callable[[Any, Any], bool], shown: Callable[[Any], str]) -> list[str]:
    """What differs between two tables of values, a few words for each: ``rmse was 0.214 and is 0.198``, ``n is gone``, ``auc is new (0.9)``."""

    def moved(name: str) -> str:
        was, now_is = shown(then[name]), shown(now[name])
        # Two long texts may differ past where they are cut, and "1" and 1 look alike
        return f"{_line(name)} was {was} and is {now_is}" if was != now_is else f"{_line(name)} is another"

    said = [moved(name) if name in now else f"{_line(name)} is gone" for name in then if name not in now or not same(then[name], now[name])]
    return said + [f"{_line(name)} is new ({shown(now[name])})" for name in now if name not in then]


def _values_changed(then: Mapping[str, Any], now: Mapping[str, Any]) -> list[str]:
    from chartbook.reviews import _score_said
    from chartbook.writers.values import short_text

    return changes(
        then, now, lambda a, b: _score_said(a) == _score_said(b),  # 0.3 and 0.30000000000000004 are one number, as of a model's scores
        lambda value: _line(short_text(jsonfile.in_words(value))),
    )


def _text_changed_numbers(then: Mapping[str, Any], now: Mapping[str, Any], own: bool) -> list[str]:
    """The numbers of a claim's text that are typed otherwise now: another claim's that it cites, and with *own* its own, written with another rounding."""
    said = []
    for link in (one for one in then if one in now and then[one] != now[one]):
        part, was, is_now = _line(link.partition(" ")[0].rpartition("#")[2]), _line(then[link]), _line(now[link])
        if not link.startswith("#"):
            said.append(f"the cited {part} was {was} and is {is_now}")
        elif own:
            said.append(f"{part} was written {was} and is written {is_now}")
    return list(dict.fromkeys(said))  # one cited twice is said once


def _data_changed(then: Optional[Mapping[str, Any]], now: Optional[Mapping[str, Any]]) -> Change:
    def held(data: Mapping[str, Any]) -> str:
        rows, last = data.get("rows"), data.get("last")
        counted = f"{rows:,} row{'' if rows == 1 else 's'}" if isinstance(rows, int) else "its rows"
        if not isinstance(last, str):
            return counted
        day = re.sub(r"[T ]00:00:00(\.0+)?$", "", last)
        return f"{counted} through {_line(day, 40)}"

    if not then or not now or then.keys() != now.keys():
        return _sentence("its data", [])
    if dict(then) == dict(now):
        return Change(f"its data changed since: it had {held(then)}, as it has now", True)
    return Change(f"its data changed since: it had {held(then)} and has {held(now)}", True)


#: What a field of a definition is called in a sentence, where its own name does not say it
_CALLED = {"body": "its text", "docs": "its write-up", "key_col": "its key", "key_cols": "its key"}


def _definition_changes(then: Mapping[str, Any], now: Mapping[str, Any]) -> list[str]:
    """What differs between two definitions, the words of a claim first.

    0.9.0 and 0.9.1 left a note's text out of what a review keeps, though the
    hash was of it. Of such a review the text is said to have changed only
    where nothing else did, which leaves nothing else that could have.
    """
    said: list[str] = []
    note = now.get("kind") == "note"
    not_kept = note and "docs" not in then and "docs" in now
    if not_kept:
        now = {name: value for name, value in now.items() if name != "docs"}
    for name in sorted({*then, *now}, key=lambda n: (n != "body", n != "depends_on", n != "units", n)):
        was, is_now = then.get(name), now.get(name)
        if was == is_now or jsonfile.in_words(was) == jsonfile.in_words(is_now):
            continue
        if name in ("body", "docs"):
            said += _text_changed("its text" if note else _CALLED[name], was, is_now)  # a note is its own write-up
        elif name == "depends_on":
            before, after = ([str(v) for v in value] if isinstance(value, (list, tuple)) else [] for value in (was, is_now))
            said += [f"it is made from {_line(ref, 80)} too" for ref in after if ref not in before]
            said += [f"it is no longer made from {_line(ref, 80)}" for ref in before if ref not in after]
        elif name in ("units", "bounds"):
            before, after = (value if isinstance(value, Mapping) else {} for value in (was, is_now))
            said += [f"the {name[:-1]} of {one}" for one in changes(before, after, lambda a, b: a == b, _shown)]
        elif name == "series":
            before, after = (value if isinstance(value, Mapping) else {} for value in (was, is_now))
            for column in sorted({*before, *after}):
                a, b = (side.get(column) if isinstance(side.get(column), Mapping) else {} for side in (before, after))
                said += [f"the {one} of column {_line(column)} {rest}" for one, rest in _fields_changed(a, b)]
        elif name == "verified_by":
            said.append("its tests changed")
        else:
            called = _CALLED.get(name, f"its {_line(name).replace('_', ' ')}")
            said.append(f"{called} {_was_and_is(was, is_now)}")
    return said or (["its text changed"] if not_kept else [])


def _fields_changed(then: Mapping[str, Any], now: Mapping[str, Any]) -> list[tuple[str, str]]:
    return [(_line(name), _was_and_is(then.get(name), now.get(name))) for name in sorted({*then, *now}) if then.get(name) != now.get(name)]


def _was_and_is(was: Any, is_now: Any) -> str:
    if was is None:
        return f"is new ({_shown(is_now)})"
    if is_now is None:
        return "is gone"
    a, b = _shown(was), _shown(is_now)
    return f"was {a} and is {b}" if a != b else "changed"


def _shown(value: Any) -> str:
    from chartbook.writers.values import cell_text

    return _line(", ".join(str(v) for v in value) if isinstance(value, (list, tuple)) else cell_text(value))


def _text_changed(called: str, was: Any, is_now: Any) -> list[str]:
    """How a text differs: the words that were there and are, where they are few and stand together; else that it changed."""
    if not isinstance(was, str) or not was.strip():
        return [f"{called} is new"]
    if not isinstance(is_now, str) or not is_now.strip():
        return [f"{called} is gone"]
    if re.fullmatch(r"sha256:[0-9a-f]{64}", was):
        return [f"{called} changed"] if was != _hashed(is_now) else []
    before, after = (_words(text) for text in (was, is_now))
    blocks = [op for op in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes() if op[0] != "equal"]
    if not blocks:
        return [f"{called} is laid out otherwise"]
    old, new = before[blocks[0][1]:blocks[-1][2]], after[blocks[0][3]:blocks[-1][4]]
    if len(old) > _FEW_WORDS or len(new) > _FEW_WORDS:
        return [f"{called} changed"]
    if not old:
        return [f"{called} says “{_line(' '.join(new), 120)}” too"]
    if not new:
        return [f"{called} no longer says “{_line(' '.join(old), 120)}”"]
    return [f"{called} said “{_line(' '.join(old), 120)}” and says “{_line(' '.join(new), 120)}”"]


def _words(text: str) -> list[str]:
    """A text's words, with each checked number (a link, whose own text a review of a definition leaves out) as the key it comes from."""
    return re.sub(r"\[\]\(([^)\s]+)\)", lambda m: f"[{m[1].rpartition('#')[2] or m[1]}]", text).split()
