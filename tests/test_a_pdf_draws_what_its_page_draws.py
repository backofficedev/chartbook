"""The PDF of a chart, which a paper prints, has the points, axes, bands and legend of its page.

Each kind of chart is drawn once more by matplotlib, from the figure that the page shows. So a reader of the paper is
told what the page tells only if every part of it is read out of both (``tests/drawn_charts.py``) and is the same.
"""

import pytest

from chartbook import shown
from tests import drawn_charts
from tests.drawn_charts import CHARTS


@pytest.mark.parametrize("name", CHARTS)
def test_a_pdf_says_what_the_page_does_whole_and_within_limits(name):
    figure = drawn_charts.figure_of(name)
    for limits in ({}, *drawn_charts.limits_of(name)):
        seen = shown.limited(figure, limits) if limits else figure
        assert drawn_charts.unlike(drawn_charts.page_says(seen), drawn_charts.pdf_says(seen)) == {}, limits


@pytest.mark.parametrize("name", CHARTS)
def test_the_axes_of_a_pdf_hold_what_is_drawn_and_are_not_moved_by_bands(name):
    figure = drawn_charts.figure_of(name)
    bare = {**figure, "layout": {**figure["layout"], "shapes": [one for one in figure["layout"]["shapes"] if one["type"] != "rect"]}}
    axes, alone = (drawn_charts.in_a_pdf(one).axes[0] for one in (figure, bare))
    assert (axes.get_xlim(), axes.get_ylim()) == (alone.get_xlim(), alone.get_ylim())
    low, high = axes.get_xlim()
    drawn = [float(at) for line in axes.get_lines() if line.get_transform() == axes.transData for at in line.get_xdata()]
    drawn += [at for bars in axes.containers for one in bars.patches for at in (one.get_x(), one.get_x() + one.get_width())]
    assert low <= min(drawn) and max(drawn) <= high
    if max(drawn) > min(drawn):
        assert high - low < 1.1 * (max(drawn) - min(drawn)), "and little besides"


@pytest.mark.parametrize("name", CHARTS)
def test_a_band_that_is_open_goes_to_the_edge_of_the_pdf(name):
    """It stopped a few points short of it, as a band that has ended does."""
    figure = drawn_charts.figure_of(name)
    for limits in ({}, *drawn_charts.limits_of(name)):
        seen = shown.limited(figure, limits) if limits else figure
        (axes, *_) = drawn_charts.in_a_pdf(seen).axes
        bands = [one for one in axes.patches if one not in [bar for its in axes.containers for bar in its.patches]]
        shapes = [one for one in seen["layout"]["shapes"] if one["type"] == "rect" and one.get("visible") is not False]
        assert len(bands) == len(shapes)
        for band, shape in zip(bands, shapes):
            begins, ends = shape["meta"].get("raw_x") or ("", "")
            assert begins is not None or band.get_x() <= axes.get_xlim()[0], limits
            assert ends is not None or band.get_x() + band.get_width() >= axes.get_xlim()[1], limits


@pytest.mark.parametrize("name", [name for name, (entry, *_) in CHARTS.items() if entry.get("type") == "bar"])
def test_the_bars_of_one_place_stand_side_by_side_in_their_order(name):
    (axes, *_) = drawn_charts.in_a_pdf(drawn_charts.figure_of(name)).axes
    bars = sorted((one.get_x(), one.get_x() + one.get_width(), number) for number, its in enumerate(axes.containers) for one in its.patches)
    assert all(one[1] <= other[0] + 1e-9 for one, other in zip(bars, bars[1:]))
    first = [its.patches[0].get_x() for its in axes.containers]
    assert first == sorted(first)


@pytest.mark.parametrize("name", CHARTS)
def test_each_number_beside_an_axis_of_a_pdf_stands_at_its_own_height(name):
    for limits in ({}, *drawn_charts.limits_of(name)):
        figure = drawn_charts.figure_of(name)
        for side in drawn_charts.in_a_pdf(shown.limited(figure, limits) if limits else figure).axes:
            low, high = side.get_ylim()
            ticks = [(at, float(said.get_text().replace("\N{MINUS SIGN}", "-").replace(",", ""))) for at, said in zip(side.get_yticks(), side.get_yticklabels())]
            assert len(ticks) >= 2 and all(abs(at - said) <= 1e-9 * (high - low) for at, said in ticks), (limits, ticks)


@pytest.mark.parametrize("name", [name for name in CHARTS if "bars of" in name and "weeks" not in name.partition(" beside")[0]])
def test_each_name_under_the_bars_of_a_pdf_is_that_of_their_month_quarter_or_year(name):
    from matplotlib.dates import num2date

    (axes, *_) = drawn_charts.in_a_pdf(drawn_charts.figure_of(name)).axes
    for at, said in zip(axes.get_xticks(), axes.get_xticklabels()):
        day = num2date(at)
        assert said.get_text() in {f"{day:%Y}", f"{day:%b %Y}", f"{day:%Y} Q{(day.month + 2) // 3}"}, day
