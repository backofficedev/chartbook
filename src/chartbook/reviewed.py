"""What a review keeps of what it was given for, and what has changed since, in words.

A review names a hash, and a hash that differs says only that something is
another. So ``chartbook review add`` writes beside it, where it is short,
what the reviewer had before them: of a method the definition
(``reviewed_definition``) and the files of code it names
(``reviewed_code``), of a claim's text the text (``reviewed_body``)
and the numbers it shows (``reviewed_text``). A review from before 0.9.2 may have the numbers of a
claim or a table (``reviewed_values``), the rows and last date of a dataframe
(``reviewed_data``) or a model's scores (``scores``), which
:mod:`chartbook.reviews` compares. Nothing here decides whether one holds.

:func:`what_changed` is the one place that says why a review is out of
date: ``chartbook audit``, ``chartbook review ls``, ``chartbook get-docs``
and every site print its words.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from typing import Any, Callable, Mapping, NamedTuple, Optional, Sequence

from chartbook import jsonfile

#: The fields of a review that hold what it was given for, all of which ``chartbook review add`` writes itself
VALUES, TEXT, BODY, DATA, DEFINITION = "reviewed_values", "reviewed_text", "reviewed_body", "reviewed_data", "reviewed_definition"
#: And of the code that a method names (:mod:`chartbook.code`): its hash, each file with its own, and the commit that has them
CODE_HASH, CODE, COMMIT = "code_hash", "reviewed_code", "at_commit"
#: And how the files were named then, so that one that is named later is told from one that was added
CODE_NAMED = "code_named"
KEPT_KEYS = (VALUES, TEXT, BODY, DATA, DEFINITION, CODE_HASH, CODE, CODE_NAMED, COMMIT)
_TEXTS = (BODY, CODE_HASH, COMMIT)
#: On the record of a claim or a note: each number typed in its text that is not the stored one, as it is ``typed`` and as it is ``stored``, which is empty where there is no such value any more
NOT_AS_STORED = "not_as_stored"
#: On the record of a note or a file that is a text: each other hash of the same words that a review of it names, which a checkout gives where it ends the lines its own way
SAME_TEXT = "same_text"
#: The most files of code that a review lists
MOST_FILES = 50

#: The longest list of what it was given for that a review keeps; and twice how long a definition's text may be to be kept as it is
LONGEST = 2000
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


def not_as_stored_said(numbers: Any) -> str:
    """The numbers of :data:`NOT_AS_STORED` in words: ``it says “175,000” and the data says “142,000”``, or ``it says “175,000”, whose stored value is gone or cannot be read``."""
    pairs = [
        f"{'it says ' if not at else ''}“{one['typed']}”" + (f" {'and' if not at else 'where'} the data says “{one['stored']}”" if one["stored"] else ", whose stored value is gone or cannot be read")
        for at, one in enumerate(numbers[:NAMED])
    ]
    return "; ".join(pairs) + (f"; and {len(numbers) - NAMED} more" if len(numbers) > NAMED else "")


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


def definition_kept(definition: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    """*definition*, as a review of one covers it, as its review lists it: a long text by its hash, and nothing where the rest is long too."""
    if not isinstance(definition, Mapping):
        return None
    kept = {str(k): _whole_or_hashed(v) if isinstance(v, str) else v for k, v in definition.items()}
    return kept if _fits(kept) else None


def method_in(definition: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    """How an asset is made, of its *definition* (:func:`chartbook.hashing.method_in`); None of none."""
    from chartbook import hashing

    return None if definition is None else hashing.method_in(definition)


def to_keep(
    record: Mapping[str, Any], scope: str, definition: Optional[Mapping[str, Any]],
    code: Optional[Mapping[str, str]] = None, commit: Optional[str] = None, named: Sequence[str] = (),
) -> list[tuple[str, Any]]:
    """What a review of *record* writes of what it is given for, as ``(field, table)``; empty where there is nothing, or too much, to list.

    :param code: The files of code that the asset names, each with its hash, where who asks has them.
    :param commit: The commit that has those files as they are, or the file of a note.
    :param named: The files of code as the asset and its project name them.
    """
    if scope == "method":
        found: list[tuple[str, Any]] = [(DEFINITION, definition_kept(method_in(definition))), (CODE_HASH, record.get(CODE_HASH))]
        if code and len(code) <= MOST_FILES:
            return [(key, jsonfile.in_words(kept)) for key, kept in found if kept] + [(CODE, dict(code)), (CODE_NAMED, list(named))] + ([(COMMIT, commit)] if commit else [])
    else:
        body = record.get("body") if record.get("kind") == "Claim" else None
        found = [(BODY, _whole_or_hashed(body.strip()) if isinstance(body, str) else None), (TEXT, text_of(record)), (COMMIT, commit)]
    return [(key, jsonfile.in_words(kept)) for key, kept in found if kept and (isinstance(kept, str) or _fits(kept))]


def read(item: Mapping[str, Any]) -> dict[str, Any]:
    """What a review's entry or record keeps of what it was given for, by its field."""
    return {
        key: item[key] if key in _TEXTS else [str(one) for one in item[key]] if key == CODE_NAMED else dict(item[key])
        for key in KEPT_KEYS if isinstance(item.get(key), str if key in _TEXTS else list if key == CODE_NAMED else Mapping)
    }


def _fits(kept: Mapping[str, Any]) -> bool:
    try:
        return len(jsonfile.dumps(kept, ensure_ascii=False)) <= LONGEST and not _has_none(kept)
    except (TypeError, ValueError):
        return False


def _has_none(value: Any) -> bool:
    """Whether a null is in it anywhere, which no TOML file holds."""
    inside = value.values() if isinstance(value, Mapping) else value if isinstance(value, (list, tuple)) else ()
    return value is None or any(_has_none(item) for item in inside)


def _whole_or_hashed(text: str) -> str:
    return _hashed(text) if len(text) > LONGEST // 2 else text


def _hashed(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


# Which definition a review is of --------------------------------------------------------------------------------------

#: Where the record of an asset has the other hash of its definition while an index is made and judged: as typed, its
#: checked numbers with it, or without them in a record made before 0.9.0. No index that is written has it
OTHER_HASH = "_other_spec_hash"
#: How 0.9.0 and 0.9.1 began to say, in the index of a snapshot too, that a review of a definition that had not changed is out of date
SAID_BY_0_9_0 = "it was recorded before ChartBook 0.9.0, which leaves the checked numbers out of a definition's hash"


def names_of_definition(record: Mapping[str, Any]) -> tuple[str, ...]:
    """The hashes by which a review may name the definition *record* has: its ``spec_hash``, and the other ones where the record has them.

    Since 0.9.2 a review of a method names the ``method_hash``, of what
    :func:`chartbook.hashing.method_in` leaves of the definition.

    Before 0.9.0 the ``spec_hash`` was of the definition as typed. A claim's
    or a table's pinned record has it as the hash of ``definition.json``.
    """
    files = record.get("files") if isinstance(record.get("files"), (list, tuple)) else ()  # a store's index may hold anything
    bundled = next((f.get("content_hash") for f in files if isinstance(f, Mapping) and f.get("path") == "definition.json"), None)
    found = (record.get("spec_hash") or record.get("definition_hash"), record.get(OTHER_HASH), bundled, record.get("method_hash"))
    return tuple(one for one in found if isinstance(one, str) and one)


def is_of_method(named: Optional[str], record: Mapping[str, Any]) -> bool:
    """Whether a review of a method that names *named* is of how the asset of *record* is made now.

    A table whose record has a ``method_hash`` is made as that says, and not
    as its ``spec_hash`` does, which its ``sources`` are no part of
    (:func:`chartbook.hashing.beside_its_bundle`).
    """
    method = record.get("method_hash")
    return named == method if method and record.get("kind") == "Table" else is_of_definition(named, record)


def is_of_definition(named: Optional[str], record: Mapping[str, Any]) -> bool:
    """Whether a review that names *named* as the definition's hash is of the definition *record* has.

    The one rule, wherever a review is read. A review recorded since 0.9.0
    names the ``spec_hash``, and is of the definition's words; one from
    before names the hash of what its author saw, the words and the checked
    numbers, and is of those very ones.
    """
    return named in names_of_definition(record)


def is_of_content(named: Any, record: Mapping[str, Any]) -> bool:
    """Whether *named* is the hash of the files *record* has: of their bytes, or of the same text with its lines ended otherwise (:data:`SAME_TEXT`)."""
    same = record.get(SAME_TEXT)
    return isinstance(named, str) and bool(named) and (named == record.get("content_hash") or (isinstance(same, list) and named in same))


# What changed since -------------------------------------------------------------------------------------------------


def code_changes(review: Mapping[str, Any], target: Mapping[str, Any], code: Optional[Mapping[str, str]]) -> list[str]:
    """What became of the code that a review of a method covers, a few words for each file; empty where it is the code reviewed.

    :param code: The files of code that the asset names now, each with its hash; None where who asks has the hash of them all alone.
    """
    then, now = review.get(CODE_HASH), target.get(CODE_HASH)
    if then == now:
        return []
    if not then:
        return ["its code was named since, and was no part of this review"]
    if not now:
        return ["its code is not named in this version"]
    seen = review.get(CODE)
    if not isinstance(seen, Mapping) or code is None:
        return ["its code changed since"]
    from chartbook.code import matching

    said = [f"{_line(name, 200)} {'changed since' if name in code else 'is gone'}" for name in seen if seen[name] != code.get(name)]
    new = [name for name in code if name not in seen]
    as_named = set(matching(review[CODE_NAMED], new)) if isinstance(review.get(CODE_NAMED), list) else set(new)
    return said + [f"{_line(name, 200)} {'was added' if name in as_named else 'was named since'}" for name in new] or ["its code changed since"]


def what_changed(
    review: Mapping[str, Any], target: Mapping[str, Any], definition: Optional[Mapping[str, Any]] = None, code: Optional[Mapping[str, str]] = None,
) -> Change:
    """Why *review*, whose hash is not *target*'s, is out of date: what was what when it was given, where the review keeps that.

    :param review: A review's record, with the fields :func:`to_keep` wrote.
    :param target: The record of what it is of, as it is now.
    :param definition: The definition there is now, as a review of one covers
        it; None where who asks has only the record of the asset.
    :param code: As :func:`code_changes` takes it.
    """
    from chartbook import hashing

    kept = read(review)
    if review.get("scope") in ("method", "definition"):
        old = review.get("scope") == "definition"  # of a claim's sentence too, so its method may be as it was
        it, now_is = ("its definition", None if definition is None else hashing.of_its_bundle(definition)) if old else ("its method", method_in(definition))
        of_code = code_changes(review, target, code)
        if (is_of_definition if old else is_of_method)(review.get("target_hash"), target):
            return Change(_few(of_code), of_code != ["its code changed since"])
        said = _definition_changes(kept[DEFINITION], now_is) if DEFINITION in kept and now_is is not None else []
        return Change(_few([f"{_sentence(it, said).why}", *of_code]), bool(said)) if of_code else _sentence(it, said)
    if review.get("scope") == "text":
        return _text_is_another(kept, target)
    seen = review.get("spec_hash") or review.get("definition_hash")
    redefined = bool(isinstance(seen, str) and seen and names_of_definition(target) and not is_of_definition(seen, target))
    same_files = is_of_content(review.get("target_hash"), target)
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
        return _sentence("its definition", [])
    if kind == "Dataframe":
        return _data_changed(kept.get(DATA), data_of(target))
    return _sentence("its file" if isinstance(kind, str) else "it", [])


def _text_is_another(kept: Mapping[str, Any], target: Mapping[str, Any]) -> Change:
    """Why a review of what is written is out of date: the words and numbers it read, and those there are now, where they are few and stand together; else each number that is typed otherwise."""
    body = target.get("body")
    then, now = kept.get(TEXT) or {}, text_of(target) or {}
    if BODY in kept and isinstance(body, str) and then and then.keys() == now.keys() and _but_for_numbers(kept[BODY]) == _but_for_numbers(body):
        said = list(dict.fromkeys(f"it said “{_plain(then[link])}” and says “{_plain(now[link])}”" for link in then if then[link] != now[link]))
        if said:  # the numbers alone: each whole, as it was typed
            return Change(_few(said), True)
    if BODY in kept and isinstance(body, str):
        said = _text_changed("it", kept[BODY], body.strip(), _as_read)
        if said and ("“" in said[0] or _pictures(kept[BODY])[0] != _pictures(body)[0]):
            return Change(_few(said), True)
    return _sentence("its file" if target.get("kind") == "File" else "its text", _text_changed_numbers(kept.get(TEXT) or {}, text_of(target) or {}, own=True))


def _but_for_numbers(body: str) -> str:
    from chartbook import crosslinks

    return crosslinks.without_checked_text(body.strip(), owner_claim="this")


def _plain(typed: Any) -> str:
    """A typed number without the marks of its text: ``**4.26%**`` is 4.26%."""
    return _line(str(typed).strip("*_`~ "))


def _few(said: list[str]) -> str:
    return "; ".join(said[:NAMED]) + (f"; and {len(said) - NAMED:,} more" if len(said) > NAMED else "")


def _sentence(what: str, said: list[str]) -> Change:
    few = _few(said)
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
        elif name == "drawn_words":
            said += _words_drawn_changed(was, is_now)
        elif name in ("y", "y2") and "drawn_from" in {**then, **now}:
            said += _lines_changed(was, is_now)
        else:
            called = _CALLED.get(name, f"its {_line(name).replace('_', ' ')}")
            said.append(f"{called} {_was_and_is(was, is_now)}")
    return said or (["its text changed"] if not_kept else [])


def _lines_changed(was: Any, is_now: Any) -> list[str]:
    """What differs between two ``y`` or ``y2`` of a chart written as text, line by line."""

    def lines(value: Any) -> dict[str, dict]:
        listed = {str(one): {} for one in value} if isinstance(value, (list, tuple)) else value if isinstance(value, Mapping) else {}
        return {str(key): dict(one) if isinstance(one, Mapping) else {"column or formula": one} if one != {} else {} for key, one in listed.items()}

    before, after = lines(was), lines(is_now)
    said = [f"line {_line(key)} is gone" for key in before if key not in after] + [f"line {_line(key)} is new" for key in after if key not in before]
    for key in before:
        # (A label is a name that is drawn, which is said of those)
        said += [f"the {one} of line {_line(key)} {rest}" for one, rest in _fields_changed(before[key], after.get(key, before[key])) if one not in ("label", "unit")]
    return said or ([] if before != after else ["the order of its lines changed"])


def _words_drawn_changed(was: Any, is_now: Any) -> list[str]:
    """What differs between two sets of words that a chart written as text prints (:func:`chartbook.textcharts.drawn_words`)."""
    before, after = (value if isinstance(value, Mapping) else {} for value in (was, is_now))

    def of(value: Mapping[str, Any], key: str) -> Mapping[str, Any]:
        return value[key] if isinstance(value.get(key), Mapping) else {}

    said = [f"its title {_was_and_is(before.get('title'), after.get('title'))}"] if before.get("title") != after.get("title") else []
    said += [f"the {one} of its x {rest}" for one, rest in _fields_changed(of(before, "x"), of(after, "x"))]
    then, now = of(before, "lines"), of(after, "lines")
    return said + [f"the {one} of line {_line(key)} {rest}" for key in then if key in now for one, rest in _fields_changed(then[key], now[key])]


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


def _text_changed(called: str, was: Any, is_now: Any, in_words: Optional[Callable[[str], list[str]]] = None) -> list[str]:
    """How a text differs: the words that were there and are, where they are few and stand together; else that it changed.

    :param in_words: The words of a text: by default those that a review of a definition covers (:func:`_words`).
    """
    if not isinstance(was, str) or not was.strip():
        return [f"{called} is new"]
    if not isinstance(is_now, str) or not is_now.strip():
        return [f"{called} is gone"]
    if re.fullmatch(r"sha256:[0-9a-f]{64}", was):
        return [f"{called} changed"] if was != _hashed(is_now) else []
    (pictures, was), (pictures_now, is_now) = _pictures(was), _pictures(is_now)
    said = _pictures_changed(pictures, pictures_now)
    if said and was.split() == is_now.split():
        return said
    return said + _words_changed(called, was, is_now, in_words)


def _pictures(text: str) -> tuple[dict[str, dict[str, str]], str]:
    """The charts and tables that a text shows, each by its reference with its caption and its limits, and the text without them."""
    from chartbook.crosslinks import extract_embeds

    found: dict[str, dict[str, str]] = {}
    for one in reversed(extract_embeds(text)):
        if one.ref is not None and one.start >= 0:
            found.setdefault(one.ref_text, {"caption": one.caption.strip(), **one.query})
            text = f"{text[:one.start]}{text[one.end:]}"
    return dict(reversed(found.items())), text


def _pictures_changed(then: Mapping[str, Mapping[str, str]], now: Mapping[str, Mapping[str, str]]) -> list[str]:
    said = [f"it no longer shows {_line(one)}" for one in then if one not in now] + [f"it shows {_line(one)} too" for one in now if one not in then]
    for one in then:
        said += [f"the {key} of {_line(one)} {rest}" for key, rest in _fields_changed(then[one], now.get(one, then[one]))]
    return said


def _words_changed(called: str, was: str, is_now: str, in_words: Optional[Callable[[str], list[str]]]) -> list[str]:
    before, after = ((in_words or _words)(text) for text in (was, is_now))
    blocks = [op for op in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes() if op[0] != "equal"]
    if not blocks:
        led, leads = (re.findall(r"\]\(([^)\s]*)", text) for text in (was, is_now))
        return [f"{called} is laid out otherwise" if led == leads else f"{called} has a link that leads elsewhere"]
    old, new = before[blocks[0][1]:blocks[-1][2]], after[blocks[0][3]:blocks[-1][4]]
    if len(old) > _FEW_WORDS or len(new) > _FEW_WORDS:
        return [f"{called} changed"]
    for side in (old, new):  # a word is said without the comma after it, unless the comma is what changed
        if side and not (old and new and old[-1].rstrip(".,;:") == new[-1].rstrip(".,;:")):
            side[-1] = side[-1].rstrip(".,;:") or side[-1]
    if not old:
        return [f"{called} says “{_line(' '.join(new), 120)}” too"]
    if not new:
        return [f"{called} no longer says “{_line(' '.join(old), 120)}”"]
    return [f"{called} said “{_line(' '.join(old), 120)}” and says “{_line(' '.join(new), 120)}”"]


def _as_read(text: str) -> list[str]:
    """A text's words as a page shows them: of a link what it says, a number with its unit being one word, and no marks of bold or code."""
    text = re.sub(r"\[([^\]\n]*)\]\([^)\s]*\)", lambda m: m[1].replace(" ", "\0"), text)
    return [word.replace("\0", " ") for word in re.sub(r"\*\*|__|`|(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)", "", text).split()]


def _words(text: str) -> list[str]:
    """:func:`_as_read`, with each checked number (a link, whose own text a review of a definition leaves out) as the key it comes from."""
    return _as_read(with_keys(text))


def with_keys(text: str) -> str:
    """*text*, of a definition as a review covers it, with each number that it leaves out as the key it comes from: ``at [](cb:claim/level#rate)`` is ``at [rate]``."""
    return re.sub(r"\[\]\(([^)\s]+)\)", lambda m: f"[{m[1].rpartition('#')[2] or m[1]}]", text)
