"""What a newcomer who works with uv ran into."""

from types import SimpleNamespace

import pytest

from chartbook import indexdiff
from chartbook.cli import _bare_name_in_stores, _unpinnable_bare_name


def _stored(ids=(), unreachable=()):
    return SimpleNamespace(ids=list(ids), unreachable=list(unreachable), where="/store")


def test_a_declared_dependency_is_not_called_unpinnable_while_a_store_is_away():
    declared = {"bike_share": {}}
    assert _unpinnable_bare_name(declared, "bike_share", _stored(unreachable=["class"])) is None
    assert "cannot be pinned" in _unpinnable_bare_name(declared, "bike_share", _stored())


def test_a_name_that_cannot_be_told_offers_no_id_that_may_not_exist():
    with pytest.raises(ValueError, match="once every store can be read") as refused:
        _bare_name_in_stores("bike_share", _stored(unreachable=["class"]), None)
    assert "`chartbook add SCOPE/" not in str(refused.value)


def _words(before, after):
    def record(columns):
        return {"kind": "Dataframe", "id": "p:d", "columns": [{"name": c, "type": "Int64"} for c in columns]}

    changed = indexdiff.diff({"records": [record(before)]}, {"records": [record(after)]}).changed
    return indexdiff.column_words(changed[0])


def test_a_history_names_the_columns_that_came_and_went():
    assert _words(["date", "trips"], ["date", "rides"]) == ["new column rides", "column gone: trips"]
    assert _words(["date"], ["date", *"abcdefg"]) == ["new columns a, b, c, d, e and 2 more"]
