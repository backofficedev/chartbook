"""What stands round the drawing of a chart in its PDF, its legend, the units of its axes and the names under it, lies on nothing else, and none of it is cut off.

The same charts are measured on the pages in ``tests/test_a_charts_words_keep_apart_in_a_browser.py``.
"""

import re
from datetime import datetime, timedelta

import pytest

from chartbook import textcharts
from chartbook.manifest import load_manifest
from tests import charts_with_many_words
from tests.drawn_charts import in_a_pdf


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    folder = charts_with_many_words.project(tmp_path_factory.mktemp("words") / "words")
    manifest = load_manifest(folder)
    return lambda name: textcharts.figure_now(folder, name, manifest)


def _words(figure) -> dict:
    """Every text of a figure of matplotlib by what it is, with its box; and the box of its drawing."""
    axes, renderer = figure.axes, figure._get_renderer()
    legend = figure.legends[0] if figure.legends else None
    found = {"legend": legend.get_texts() if legend else [], "sign": legend.legend_handles if legend else []}
    for number, side in enumerate(axes):
        found[f"unit {number}"] = [one for one in (side.title, side._left_title, side._right_title) if one.get_text()]
        found[f"number {number}"] = [one for one in side.get_yticklabels() if one.get_text()]
    found["under"] = [one for one in [*axes[0].get_xticklabels(), axes[0].xaxis.label] if one.get_text()]
    return {what: [(one.get_text() if hasattr(one, "get_text") else "", one.get_window_extent(renderer)) for one in ones] for what, ones in found.items()} | {"drawing": [("", axes[0].get_window_extent(renderer))]}


def _wrong(figure) -> list[str]:
    boxes = [(what, text, box) for what, ones in _words(figure).items() for text, box in ones]
    page, wrong = figure.bbox, []
    for at, (what, text, box) in enumerate(boxes):
        if box.x0 < page.x0 - 1 or box.x1 > page.x1 + 1 or box.y0 < page.y0 - 1 or box.y1 > page.y1 + 1:
            wrong.append(f"{what} is cut off: {text}: {box}")
        for other, its, that in boxes[at + 1:]:
            aslant = what == other == "under"  # the boxes of names that stand aslant do, and their letters do not
            if not aslant and not (what.startswith("number") or other.startswith("number")) and min(box.x1, that.x1) - max(box.x0, that.x0) > 1 and min(box.y1, that.y1) - max(box.y0, that.y0) > 1:
                wrong.append(f"{what} over {other}: {text} | {its}")
    return wrong


@pytest.mark.parametrize("name", charts_with_many_words.charts())
def test_in_its_pdf(drawn, name):
    figure = drawn(name)
    held = in_a_pdf(figure)
    assert not _wrong(held)
    if figure["layout"]["showlegend"]:
        named = [re.sub(r"\s", "", one.get_text()) for one in held.legends[0].get_texts()]
        assert sorted(named) == sorted(re.sub(r"\s", "", one["name"]) for one in [*figure["data"], *figure["layout"]["shapes"]] if one.get("showlegend", "x" in one))
    drawing = held.axes[0].get_window_extent()
    assert drawing.height / held.dpi > 1.5


@pytest.mark.parametrize("count", [2, 7, 9, 14, 26, 30])
@pytest.mark.parametrize("long", [20, 55, 110])
def test_the_names_under_its_bars_are_whole(count, long):
    """One was cut after 35 letters, "Pension funds and retirement accoun…", and a paper has no pointer to rest on it."""
    import polars as pl

    names = [f"{at:02d} {'of pension funds and retirement accounts ' * 3}"[:long].strip() for at in range(count)]
    raw = {"charts": {"c": {"name": "C", "type": "bar", "data": "dataframe/d", "y": ["a"]}}}
    textcharts.expand(raw)
    figure = textcharts.make_figure("c", raw["charts"]["c"], pl.DataFrame({"who": names, "a": [float(at) for at in range(count)]}), {"date_col": "who"})
    held = in_a_pdf(figure)
    assert [" ".join(one.get_text().split()) for one in held.axes[0].get_xticklabels()] == names
    assert not [one for one in _wrong(held) if "cut off" in one]
    assert held.axes[0].get_window_extent().height / held.dpi > 1.3


@pytest.mark.parametrize("apart", [timedelta(minutes=5), timedelta(hours=1), timedelta(hours=9), timedelta(days=1), timedelta(days=9), timedelta(days=60), timedelta(days=500)])
def test_no_date_in_it_is_written_as_a_computer_writes_one(apart):
    """Under a day of trades stood 2026-Jan-05, where the page says Jan 5, 2026."""
    import polars as pl

    raw = {"charts": {"c": {"name": "C", "data": "dataframe/d", "y": ["a"]}}}
    textcharts.expand(raw)
    figure = textcharts.make_figure("c", raw["charts"]["c"], pl.DataFrame({"at": [datetime(2026, 1, 5, 9, 30) + at * apart for at in range(12)], "a": [float(at) for at in range(12)]}), {"date_col": "at"})
    axis = in_a_pdf(figure).axes[0].xaxis
    said = [*(one.get_text() for one in axis.get_ticklabels()), axis.get_offset_text().get_text()]
    assert all(re.fullmatch(r"|\d{4}|\d\d|\d\d:\d\d|[A-Z][a-z]{2}( [1-9]\d?)?|[A-Z][a-z]{2} ([1-9]\d?, )?\d{4}", one) for one in said), said
    assert any("2026" in one for one in said)
