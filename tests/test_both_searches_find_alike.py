"""``chartbook search`` and the site's search find the same things, in the same order.

``web/test/search_cases.json`` is one small index and what a search of it finds, read here and by
``web/test/search.test.ts``. Each search has the rule in its own language (``src/chartbook/search.py``,
``web/src/search.ts``): the file's two tables, the common words and the ranks, are what each one's own
has to be, and its cases are asked of both.
"""

import json
from pathlib import Path

import pytest

from chartbook.search import RANKS, STOP_WORDS, search_records

CASES = json.loads((Path(__file__).parents[1] / "web" / "test" / "search_cases.json").read_text(encoding="utf-8"))


def test_the_common_words_and_the_ranks_are_the_sites():
    assert list(STOP_WORDS) == CASES["stop_words"]
    assert RANKS == CASES["ranks"]
    assert len(CASES["cases"]) > 15


@pytest.mark.parametrize("case", CASES["cases"], ids=lambda case: case["typed"])
def test_a_search_finds_what_the_site_finds_in_its_order(case):
    found = search_records(CASES["records"], query=case["typed"])["items"]
    assert [one["id"] for one in found] == case["found"], case.get("why")
    lines = {one["id"]: one.get("snippet") for one in found}
    for asset, says in (case.get("says") or {}).items():
        ((what, words),) = says.items()
        assert lines[asset] == (words if what == "line" else f"{what} {words}"), asset
