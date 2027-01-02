"""What a page and a search know of a chart written as text: its lines, each with its column or formula, and its bands."""

import pytest

from chartbook import chartwords, textcharts
from chartbook.search import search_records

PATHS = {"path": "./_output/charts/c.html", "preview_path": "./_output/charts/c.pdf", "data": "dataframe/rates"}
ENTRIES = [
    {"y": ["dgs10", "dgs2"]},
    {"y": {"dgs10": {"label": "10-year"}, "two": {"column": "dgs2"}, "slope": "dgs10 - dgs2"}, "y2": {"policy": "effr"}},
    {"y": {"slope": {"formula": "100 * (dgs10 - dgs2)", "unit": "bps", "label": "Slope"}}, "y2": ["effr"]},
    {"y": {"us": {"column": "United States", "unit": "bps"}, "it": "Italy"}, "pivot": {"on": "country", "values": "spread"}, "y_scale": "log"},
]


@pytest.mark.parametrize("entry", ENTRIES, ids=range(len(ENTRIES)))
def test_the_lines_said_are_the_lines_drawn(entry):
    """In the order of the figure's traces, by which a page gives each its name."""
    drawn = textcharts.read_spec("c", {**PATHS, **entry}).lines
    said = chartwords.lines_of(entry)
    assert [(one["key"], one.get("formula"), one.get("column"), one.get("label"), one.get("unit")) for one in said] == [
        (one.key, one.formula, None if one.formula else one.column, one.label, one.unit) for one in drawn
    ]


def test_a_line_is_said_with_what_it_is_computed_from():
    said = [chartwords.lines_said(entry) for entry in ENTRIES]
    assert said == [
        "dgs10; dgs2",
        "10-year = dgs10; two = dgs2; slope = dgs10 - dgs2; policy = effr",
        "Slope = 100 * (dgs10 - dgs2), in bps; effr",
        "us = United States; it = Italy (spread, one series for each country)",
    ]


@pytest.mark.parametrize("odd", [{}, {"y": 3, "shade": "x", "pivot": []}, {"y": {"a": 5, "b": {"column": 7}}, "shade": [None, {"label": 3}]}, {"y": [None, 1, "a"], "y2": None, "caption": 4}])
def test_a_record_that_others_wrote_stops_no_page(odd):
    chartwords.shown_of(odd)
    chartwords.lines_said(odd)
    assert chartwords.words_of({**odd, "lines": odd.get("y"), "bands": odd.get("shade"), "traces": 5}) == []


def test_search_finds_a_chart_by_its_band_its_note_and_its_lines():
    record = {"kind": "Chart", "id": "p:chart/c", "pipeline": "p", "name": "Output", "caption": "Chained dollars.", **chartwords.shown_of({**ENTRIES[1], "shade": [{"label": "NBER recessions", "x": [["2020-02", "2020-04"]]}]})}
    for typed in ("recession", "chained", "10-year", "dgs2", "effr"):
        assert [one["id"] for one in search_records([record], query=typed)["items"]] == ["p:chart/c"], typed
