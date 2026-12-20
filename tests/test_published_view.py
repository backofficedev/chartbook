"""`index.published_view`, which a comparison of indexes reads, says what `index.published` says, without copying the index."""

from __future__ import annotations

import copy
import json
import random

import pytest

from chartbook import index as ix


def _old_published(index):
    """What published gave before the view: a whole copy, then each part taken away (or the error it raised)."""
    try:
        return ix._published_by_copy(copy.deepcopy(index))
    except Exception as error:  # noqa: BLE001 - the error is part of the answer
        return type(error)


def _new_published(index):
    """What a comparison reads: the view, or the copy where the view leaves the index to it."""
    try:
        return copy.deepcopy(ix.published_view(index))
    except Exception:  # noqa: BLE001
        pass
    try:
        return ix.published(index)
    except Exception as error:  # noqa: BLE001
        return type(error)


_KINDS = ["Pipeline", "Catalog", "Dataframe", "Chart", None]
_KEYS = ["stored", "write_up", "_notebook_text", "site_url", "location", "stores", "links", "dependencies",
         "site_dir", "kind", "id", "unpublished_ids", "records", "url", "path", "value", "resolved_path"]


def _value(rng: random.Random, depth: int):
    pick = rng.random()
    if depth > 3 or pick < 0.25:
        return rng.choice(["file:///x", "/abs/path", "s3://b/p", "", "path", "store", 3, None, True])
    if pick < 0.45:
        return [_value(rng, depth + 1) for _ in range(rng.randint(0, 3))]
    record = {}
    for _ in range(rng.randint(0, 5)):
        key = rng.choice(_KEYS)
        if key == "kind":
            record[key] = rng.choice(_KINDS + ["path"])
        else:
            record[key] = _value(rng, depth + 1)
    if rng.random() < 0.5:
        record["location"] = {"kind": rng.choice(["path", "store", "url"]), "value": "/v", "resolved_path": "/r"}
    return record


def _record(rng: random.Random) -> dict:
    record = _value(rng, 2)
    record = record if isinstance(record, dict) else {}
    record["kind"] = rng.choice(_KINDS)
    if rng.random() < 0.4:
        record["dependencies"] = [rng.choice([{"location": {"kind": "path", "value": "/d"}}, {"location": "x"}, {}, "bad"])
                                  for _ in range(rng.randint(0, 2))]
    if rng.random() < 0.4:
        record["links"] = [rng.choice([{"path": "/p", "to": "y"}, {"to": "y"}, "bad"]) for _ in range(rng.randint(0, 2))]
    return record


def _an_index(rng: random.Random):
    if rng.random() < 0.05:
        return _value(rng, 0)
    index = {"records": [_value(rng, 1) if rng.random() < 0.1 else _record(rng) for _ in range(rng.randint(0, 5))]}
    if rng.random() < 0.5:
        index["stores"] = [{"url": rng.choice(["/a/store", "s3://bucket", "file:///x"]), "name": "n"}
                           for _ in range(rng.randint(0, 2))]
    if rng.random() < 0.2:
        index["stores"] = _value(rng, 2)
    if rng.random() < 0.3:
        index["unpublished_ids"] = ["x"]
    return index


@pytest.mark.parametrize("seed", range(20))
def test_the_view_says_what_the_copy_said(seed):
    rng = random.Random(seed)
    for _ in range(500):
        index = _an_index(rng)
        before = json.dumps(index, sort_keys=True, default=str)
        assert _new_published(index) == _old_published(index), index
        assert json.dumps(index, sort_keys=True, default=str) == before, "the index was changed"


def test_a_plain_index_is_not_copied_by_the_view():
    shared = {"name": "a"}
    index = {"records": [{"kind": "Dataframe", "id": "x", "columns": shared, "location": {"kind": "store"}}]}
    view = ix.published_view(index)
    assert view["records"][0]["columns"] is shared
    assert view == ix.published(index)
