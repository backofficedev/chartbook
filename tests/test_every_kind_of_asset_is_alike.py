"""What ChartBook does for one kind of asset it does for every kind, in every place that holds one.

`code` on a dataframe did nothing, in three places at once: a dataframe's ID names no kind (``acme/p:jobs``, and ``acme/p:table/fit``
of a table), so that what was worked out for the table was looked up under another name. Nobody saw it, since the key was taken.

The kinds come from ``KIND_TABLES``, the keys from the manifest's own list, and the fields of a record from its schema, so that a new
kind, key or field is in these tests with nobody having to remember it.
"""

from __future__ import annotations

import collections
import copy
import datetime
import json
import re
import warnings
import sys
from pathlib import Path

import polars as pl
import pytest
import tomli_w

import chartbook
from chartbook import code, config, hashing, index, indexdiff, lock, manifest, snapshot, textcharts
from chartbook.manifest import load_manifest
from chartbook.refs import KIND_TABLES
from chartbook.store import default_store
from tests import sites

#: A value for a key that does not take ``"another"``, or a list of it
VALUES = {
    "code": "fit.py", "depends_on": ["dataframe/other"], "docs": "Another write-up.", "verified_by": [{"tool": "pytest", "target": "tests/test_it.py::test_it"}], "units": "pct",
    "license_expiration": "2030-01-01", "as_of": "2030-01-01", "start_date": "2030-01-01", "end_date": "2030-01-01",
    **dict.fromkeys(("publish", "lock_output"), False), **dict.fromkeys(("keep", "lock", "lead", "contact_required", "pre_approved"), True),
    "order": 3, "provider_links": ["https://example.org/another"], "unit": "pct",
}
#: These do not stand beside one that is there
IN_PLACE_OF = {"docs": "docs_path"}
#: The keys that one kind or two alone take, or that say where the data is: each of them has tests of its own
OF_A_KIND = {
    "path", "data", "data_path", "body", "body_path", "table", "table_path", "query", "source", "values", "series", "bounds", "key_col", "key_cols",
    "date_col", "trained_on", "derived_from", "dataframe", "aliases", "metrics_path", "format", "read_options", "collection", "order_by", "tier",
    "x", "y", "y2", "type", "caption", "sources_line", "shown_by",
}


@pytest.fixture(scope="module")
def every_kind(tmp_path_factory) -> tuple[Path, dict]:
    """A project with an asset of every kind, all named ``x``, and a dataframe beside them; and its manifest."""
    folder = tmp_path_factory.mktemp("kinds") / "texts"
    raw = sites.pipeline(folder, {"x": lambda field: f"its {field}"})
    (folder / "reviews" / "all.toml").unlink()
    raw["notes"] = {"x": raw["notes"]["x_n"]}
    raw["dataframes"]["other"] = {"path": "x.parquet"}
    sites.put(folder, "fit.py", "x = 1\n")
    sites.put(folder, "tests/test_it.py", "def test_it():\n    pass\n")
    sites.put(folder, "chartbook.toml", tomli_w.dumps(raw))
    sites.commit(folder)
    assert set(KIND_TABLES.values()) <= set(raw), "a kind of asset that `tests/sites.py` makes none of"
    return folder, raw


def _id(kind: str) -> str:
    return "acme/texts:x" if kind == "dataframe" else f"acme/texts:{kind}" if "/" in kind else f"acme/texts:{kind}/x"


def _records(folder: Path, raw: dict) -> dict:
    """Each kind's record in the index of the project with *raw* as its manifest."""
    sites.put(folder, "chartbook.toml", tomli_w.dumps(raw))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        found = {one["id"]: one for one in index.build_index(load_manifest(folder))["records"]}
    return {kind: found[_id(kind)] for kind in KIND_TABLES}


def _given(raw: dict, key: str, kinds) -> dict:
    """The manifest with another *key* in the entry of each of *kinds*."""
    raw = copy.deepcopy(raw)
    for kind in kinds:
        entry = raw[KIND_TABLES[kind]]["x"]
        entry.pop(IN_PLACE_OF.get(key), None)
        entry[key] = VALUES.get(key, ["another"] if isinstance(entry.get(key), list) else "another")
    return raw


def test_a_key_does_for_every_kind_what_it_does_for_the_others(every_kind):
    """A field that a key gives the records of three kinds or more, it gives the record of each kind that takes it."""
    folder, raw = every_kind
    was, wrong, refused = _records(folder, raw), [], []
    for key in manifest._ASSET_KEYS:
        if key in OF_A_KIND:
            continue
        gives = {}
        try:
            now = _records(folder, _given(raw, key, KIND_TABLES))
        except ValueError:  # one of them does not take it
            now = {}
            for kind in KIND_TABLES:
                try:
                    now[kind] = _records(folder, _given(raw, key, [kind]))[kind]
                except ValueError:
                    continue
        for kind, record in now.items():
            # A claim's and a table's definition is of other fields than the rest's: what of it a review covers has tests of its own
            gives[kind] = {name for name in {*record, *was[kind]} if record.get(name) != was[kind].get(name)} - {"spec_hash", "method_hash", "_other_spec_hash"}
        if len(now) < 3:
            refused.append(key)
        many = {name for name, number in collections.Counter(name for names in gives.values() for name in names).items() if number >= 3}
        wrong += [f"`{key}` on a {kind} gives its record no {', '.join(sorted(many - names))}, and it gives others that" for kind, names in gives.items() if many - names]
    sites.put(folder, "chartbook.toml", tomli_w.dumps(raw))
    assert not wrong, "\n".join(wrong)
    assert not refused, f"Give these a value that most kinds take, in VALUES, or say that they are of a kind, in OF_A_KIND: {refused}"


#: The sides of what a review of a method makes of a key, which is the same for every kind that takes it
SIDES = {"how it is made": hashing.METHOD_FIELDS, "only describes it": hashing.ONLY_DESCRIBES, "its data, its text, or where it is": hashing.NO_PART_OF_A_METHOD}


def test_every_key_is_of_the_method_or_is_not():
    """A tag on a chart ended the review of how the chart is made, and the same tag on a table did not."""
    on = {key: [side for side, keys in SIDES.items() if key in keys] for key in manifest._ASSET_KEYS}
    assert not {key: sides for key, sides in on.items() if len(sides) != 1}, "Put each on one side, in `chartbook.hashing`: does it say how the thing is made?"
    gone = set().union(*SIDES.values()) - set(on) - set(manifest.PROJECT_DEFAULTS) - {"title"}
    assert not gone, f"no kind of asset takes these now: {gone}"


def test_a_review_of_a_method_ends_where_how_it_is_made_changes_and_nowhere_else(every_kind):
    """For each kind, each key that it takes: another value ends the review of its method where the key says how it is made, and only there."""
    folder, raw = every_kind
    was, wrong, looked = _records(folder, raw), [], 0
    for key in manifest._ASSET_KEYS:
        if key in OF_A_KIND:
            continue
        for kind in KIND_TABLES:
            if kind in code.TEXTS:
                continue  # it is reviewed as it is written
            try:
                now = _records(folder, _given(raw, key, [kind]))[kind]
            except ValueError:
                continue
            looked += 1
            # The code that it names is beside it, with a hash of its own
            ended = any(now.get(field) != was[kind].get(field) for field in ("method_hash", "code_hash"))
            if ended != (key in hashing.METHOD_FIELDS):
                wrong.append(f"`{key}` on a {kind} {'ends' if ended else 'does not end'} the review of its method")
    sites.put(folder, "chartbook.toml", tomli_w.dumps(raw))
    assert looked > 100 and not wrong, "\n".join(wrong)


#: What a review, a pin and a page are held to, each with the fields that may have it
HELD_TO = {"its data": ("content_hash",), "how it is defined": ("spec_hash", "method_hash"), "how it is made": ("method_hash",), "its code": ("code_hash",)}
#: What a pin of a dependency that is read from a store or a folder leaves out: no number of theirs is read from here
NOT_PINNED = ("chart", "notebook", "note", "file")


#: A table with no data, which its owner locks: `mode = "results"` pins it as it pins claims and the tables that have data
DRAWN = "table/drawn"
#: A chart written as text, and a claim that shows it: each is read as if more stood in its entry than is typed (chartbook.textcharts, chartbook.shown)
WRITTEN, SHOWS = "chart/written", "claim/shows"


def test_every_place_that_holds_an_asset_says_the_same_of_it(every_kind, tmp_path, monkeypatch):
    """The project, its snapshot, a catalog, and ``chartbook.lock`` of a project that depends on it in each way there is."""
    folder, raw = every_kind
    texts = [kind for kind in KIND_TABLES if "code" in _refused_keys(folder, raw, kind)]
    raw = _given(raw, "code", [kind for kind in KIND_TABLES if kind not in texts])
    for name, text in {"fit.py": "1\n", "typed_on_windows.py": "1\r\n2\r\n", "__pycache__/fit.cpython-313.pyc": "x"}.items():  # and what is no code of it
        sites.put(folder, f"src/{name}", text.encode())
    if sys.platform != "win32":  # where a link takes a right that few accounts have
        (folder / "src" / "linked.py").symlink_to(folder / "src" / "fit.py")
    sites.put(folder, ".gitignore", "__pycache__/\n")
    for entry in (one["x"] for one in raw.values() if isinstance(one, dict) and "code" in one.get("x", {})):
        entry["code"] = ["src"]
    # What the loader fills in of an entry, and a pin reads as it is typed: a notebook's name, and a collection without its blanks. A series has no `column` already
    del raw["notebooks"]["x"]["name"]
    raw["notebooks"]["x"]["collection"] = " its own "
    for table in ("claims", "tables"):  # whose definition.json has no sources
        raw[table]["x"]["sources"] = ["FRED"]
    raw["tables"]["drawn"] = {"path": "drawn.html", "lock": True, "docs_path": "write_up.md", "code": ["src"]}
    sites.put(folder, "drawn.html", "<table></table>")
    pl.DataFrame({"date": [datetime.date(2026, 1, 1), datetime.date(2026, 2, 1)], "a": [1.0, 2.0]}).write_parquet(folder / "dated.parquet")
    raw["dataframes"]["dated"] = {"path": "dated.parquet", "date_col": "date"}
    raw["charts"]["written"] = {"name": "Written", "data": "dataframe/dated", "y": {"twice": "2 * a"}, "type": "bar", "code": ["src"]}
    raw["claims"]["shows"] = {"body": "It doubled.", "shown_by": [{"asset": WRITTEN, "x_range": ["2026-01"]}]}
    here = _records(folder, raw)
    textcharts.draw(folder)
    here = _records(folder, raw)
    for more in (DRAWN, WRITTEN, SHOWS):
        here[more] = next(one for one in index.build_index(load_manifest(folder))["records"] if one["id"] == _id(more))
    sites.commit(folder)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    sites.chartbook(folder, "snapshot --as-is", "react")
    (taken,) = snapshot.readable_snapshots(default_store())[0]
    sites.put(tmp_path, "catalog/catalog.toml", tomli_w.dumps({"project": {"name": "C"}, "stores": {"mine": str(tmp_path / "store")}}))
    places = {
        "the snapshot": {one["id"]: one for one in snapshot.stored_index(taken, default_store())[0]},
        "the catalog": {one["id"]: one for one in index.build_index(load_manifest(tmp_path / "catalog"))["records"]},
    }
    for way, declared in {"store": {}, "folder": {"path": folder.as_posix()}, "git": {"git": folder.as_uri()}, "its results alone": {"git": folder.as_uri(), "mode": "results"}}.items():
        reader = tmp_path / way.replace(" ", "_")
        sites.put(reader, "chartbook.toml", tomli_w.dumps({
            "project": {"id": f"acme/{reader.name}", "name": way}, "dependencies": {"acme/texts": declared},
            "claims": {"k": {"name": "K", "body": "Words.", "depends_on": [f"acme/texts:{DRAWN}", f"acme/texts:{SHOWS}", *([] if "results" in way else [f"acme/texts:{WRITTEN}"]), *(f"acme/texts:{kind}/x" for kind in KIND_TABLES if kind in ("claim", "table") or kind != "note" and "results" not in way)]}},
        }))
        sites.commit(reader)
        sites.chartbook(reader, "lock inputs", "react")
        places[f"chartbook.lock, of a dependency by {way}"] = lock.read_lock(reader).assets
    wrong = []
    for place, held in places.items():
        for kind, mine in here.items():
            if kind.partition("/")[0] in NOT_PINNED and _id(kind) not in held and place.endswith(("store", "folder")) or kind not in ("claim", "table", DRAWN, SHOWS) and "results" in place:
                continue
            for what, fields in HELD_TO.items():
                if what.startswith("how it is") and kind in (*texts, SHOWS) and "chartbook.lock" in place:
                    continue  # it is reviewed as it stands: its data is all of it
                ours, theirs = ({one.get(field) for field in fields} - {None} for one in (mine, held.get(_id(kind), {})))
                if ours & theirs or not ours and not theirs:
                    continue
                wrong.append(f"{place} says of a {kind}, of {what}: {sorted(theirs) or 'nothing'}, and the project says {sorted(ours) or 'nothing'}")
    assert not wrong, "\n".join(wrong)
    assert all(here[kind].get("code_hash") for kind in KIND_TABLES if kind not in texts), "a key that is taken has to do something"


def _refused_keys(folder: Path, raw: dict, kind: str) -> set:
    """Of the keys here, those that an asset of *kind* is refused with."""
    try:
        _records(folder, _given(raw, "code", [kind]))
    except ValueError:
        return {"code"}
    return set()


# --- What `chartbook index diff` calls each field -------------------------------------------------------

SCHEMAS = Path(chartbook.__file__).parent / "schemas" / "chartbook" / "v1"
#: What is no news of its own, each with why `index diff` says nothing of it
NO_NEWS = {
    **dict.fromkeys(("kind", "version", "id", "ref", "pipeline"), "says which record it is"),
    "location": "is where the file is, and another index has it elsewhere",
    **dict.fromkeys(("links_out", "cited_by"), "follows from the text, which is said to have changed"),
    "method_hash": "is of the fields of spec_hash, which says it", "same_text": "is the text as another checkout writes it", "code_files": "is said of each asset whose code changed",
    "review_rules_not_met": "follows from the reviews, and from a policy that is the reader's own", "inputs_now": "is said by stale_inputs", "why": "goes with status", "hashed_before": "says which ChartBook made the review",
    **dict.fromkeys(("tier", "data_format", "key_cols", "data_path", "preview_path"), "of a table, its definition's hash says it"),
}
#: Fields of a record that only ``chartbook.lock`` has, which `index diff` does not read
OF_THE_LOCK = ("rows", "not_hashed", "column_kinds")
#: What a person types in chartbook.toml, or in chartbook.links.toml: `declared differently: tags` is in their words
THEIR_WORDS = {*manifest._ASSET_KEYS, *manifest.PROJECT_DEFAULTS, "scripts", "dependencies", "links"}


def _of_a_schema(how: dict, number: int):
    """A value that fits what a schema says of a field; another for each *number*."""
    kinds = how.get("type") if isinstance(how.get("type"), list) else [how.get("type")]
    if "array" in kinds:
        return [{"name": f"n{number}", "id": f"n{number}"}] if (how.get("items") or {}).get("type") in ("object", None) else [f"n{number}"]
    return {"a": {"b": number}} if "object" in kinds else number if {"integer", "number"} & set(kinds) else number == 1 if "boolean" in kinds else f"n{number}"


def test_index_diff_says_every_field_in_a_persons_words():
    """`declared differently: not_as_stored`, of a name that the program has for a typed number that is not the stored one, and that nobody declared."""
    wrong, looked, shown = [], 0, set()
    for file in sorted(SCHEMAS.glob("*.json")):
        if file.stem in ("Review", "Series", "Catalog"):
            continue  # a review's fields do not change once it is given, and the others are said through their dataframe and pipelines
        for name, how in json.loads(file.read_text(encoding="utf-8"))["properties"].items():
            if name in NO_NEWS or name in OF_THE_LOCK:
                continue
            looked += 1
            before, after = ({"records": [{"kind": file.stem, "id": "a/b:x", name: _of_a_schema(how, number)}]} for number in (1, 2))
            said = "; ".join(word for change in indexdiff.diff(before, after).changed for word in change.words)
            names = {word.strip() for word in said.partition("declared differently:")[2].split(";")[0].split(",")} - {""}
            names |= set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", said))
            if not said:
                wrong.append(f"{file.stem}.{name}: nothing is said. Give it words, or put it in NO_NEWS with why")
            elif names - THEIR_WORDS:
                shown.add((file.stem, name))
    assert looked > 100
    wrong += [f"{kind}.{name} is shown by the program's name for it: give it words in `indexdiff.Change.words`" for kind, name in sorted(shown)]
    assert not wrong, "\n".join(wrong)
