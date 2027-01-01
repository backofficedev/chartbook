"""The axis of a chart written as text that goes by powers, and what is shaded behind its lines."""

import math
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from chartbook import shown, textcharts
from chartbook.writers.react import thumbnail

HEAD = """\
[project]
id = "acme/macro"
name = "Macro"

[dataframes.macro]
path = "_data/macro.parquet"
date_col = "date"
docs = "Macro."
series.gdp = { name = "GDP", unit = "USD:B" }
series.usrec = { name = "Recession" }

[charts.gdp]
name = "GDP"
docs = "GDP."
data = "dataframe/macro"
"""
MONTHS = [date(2020, month, 1) for month in range(1, 7)]


def _figure(folder: Path, chart: str, **columns) -> dict:
    (folder / "_data").mkdir(exist_ok=True)
    (folder / "chartbook.toml").write_text(HEAD + chart, encoding="utf-8", newline="\n")
    frame = {"date": MONTHS, "gdp": [1.0, 3.0, 9.0, 40.0, 150.0, 800.0], "usrec": [0, 0, 1, 1, 0, 0], **columns}
    pl.DataFrame(frame, strict=False).write_parquet(folder / "_data/macro.parquet")
    textcharts.draw(folder)
    assert (folder / "_output/charts/gdp.pdf").read_bytes().startswith(b"%PDF")
    figure = textcharts.figure_from_html((folder / "_output/charts/gdp.html").read_text(encoding="utf-8"))
    assert figure is not None
    return figure


def _bands(figure: dict) -> list:
    return [(one["x0"], one["x1"]) for one in figure["layout"]["shapes"] if one["type"] == "rect"]


LOG = 'y = ["gdp"]\ny_scale = "log"\n'
SHADED = 'y = ["gdp"]\nshade = "usrec"\n'


def test_a_log_axis_begins_and_ends_on_its_ticks(tmp_path):
    axis = _figure(tmp_path, LOG)["layout"]["yaxis"]
    assert axis["type"] == "log" and axis["range"] == [0, 3]
    assert axis["tickvals"] == [1, 10, 100, 1000]
    assert textcharts.ends_of(axis) == [1, 1000]


@pytest.mark.parametrize(("low", "high", "ticks"), [
    (82.0, 103.0, [80, 85, 90, 95, 100, 105]),  # an index: even steps, and not 50 to 200
    (3.0, 70.0, [2, 5, 10, 20, 50, 100]),
    (0.004, 0.09, [0.002, 0.005, 0.01, 0.02, 0.05, 0.1]),
    (1.0, 9e9, [10.0 ** power for power in range(0, 11, 2)]),
    (100.0, 100.0, None),
])
def test_the_ticks_of_a_log_axis(low, high, ticks):
    begins, ends = textcharts.log_ends([low, high])
    found = textcharts.log_ticks([begins, ends])
    assert ticks is None or found == ticks
    assert 0 < begins <= low <= high <= ends and begins < ends and 2 <= len(found) <= 9


def test_every_log_axis_holds_its_values_with_a_few_ticks():
    for power in range(-6, 12):
        for first in (1, 1.7, 3.3, 9.9):
            for ratio in (1.0001, 1.03, 1.5, *(1.5 + 0.05 * at for at in range(60)), 30, 999, 1e5, 1e9):
                low, high = first * 10.0 ** power, first * 10.0 ** power * ratio
                ends = textcharts.log_ends([low, high])
                assert ends[0] <= low * (1 + 1e-6) and ends[1] >= high * (1 - 1e-6)
                ticks = textcharts.log_ticks(ends)
                assert 2 <= len(ticks) <= 9, (low, high)
                assert math.isclose(ticks[0], ends[0]) and math.isclose(ticks[-1], ends[1]), (low, high, ends, ticks)


def test_zero_has_no_place_on_a_log_axis_and_a_warning_says_so(tmp_path):
    with pytest.warns(UserWarning, match="chart/gdp: 'gdp' has no place on a log axis where it is zero or below: 2 gaps in the line"):
        figure = _figure(tmp_path, LOG, gdp=[1.0, 0.0, -3.0, 4.0, 5.0, 6.0])
    assert figure["data"][0]["y"] == [1.0, None, 4.0, 5.0, 6.0]
    with pytest.warns(UserWarning), pytest.raises(ValueError, match="A log axis has no place for a value that is zero or below"):
        _figure(tmp_path, LOG, gdp=[0.0] * 6)


@pytest.mark.parametrize(("chart", "said"), [
    ('y = ["gdp"]\ny_scale = "ln"\n', '`y_scale` is "log", or "linear"'),
    (LOG + 'type = "bar"\n', "a bar stands on 0, which a log axis never reaches"),
    (LOG + 'y2 = ["usrec"]\n', "A chart with a log axis has no `y2`"),
    ('y = ["gdp"]\nlog = true\n', 'write y_scale = "log"'),
    ('y = ["gdp"]\nlog_y = true\n', 'write y_scale = "log"'),
    ('y = ["gdp"]\nstart = "2020-03"\n', "`start` is not read. A chart is drawn whole"),
    ('y = ["gdp.log()"]\n', 'y.short_key = "gdp.log()"'),
    ('y = ["gdp"]\nshade = true\n', "`shade` is the name of one column"),
    ('y = ["gdp"]\nrecessions = true\n', 'shade = "usrec"'),
    ('y = ["gdp"]\nshade = "usrce"\n', "Did you mean 'usrec'?"),
    ('y = ["gdp"]\nshade = "gdp"\n', "'gdp' of dataframe/macro is 3.0 in one row"),
])
def test_what_is_written_wrong_is_said(tmp_path, chart, said):
    with pytest.raises(ValueError) as error:
        _figure(tmp_path, chart)
    assert said in str(error.value)


def test_a_claim_shows_a_part_of_a_log_axis(tmp_path):
    figure = _figure(tmp_path, LOG + 'shade = "usrec"\n')
    part = shown.limited(figure, {"x_range": "2020-03..2020-05"})["layout"]
    assert textcharts.ends_of(part["yaxis"]) == [5, 200] and part["yaxis"]["tickvals"] == [5, 10, 20, 50, 100, 200]
    assert (part["shapes"][0]["y0"], part["shapes"][0]["visible"], len(part["shapes"])) == (200, True, 2)
    chosen = shown.limited(figure, {"y_range": "3..300"})["layout"]
    assert chosen["yaxis"]["tickvals"] == [5, 10, 20, 50, 100, 200] and chosen["shapes"][0]["visible"] is False
    assert shown.ranges(figure, {"y_range": "3..300"}) == {"yaxis": [3, 300], "yticks": [5, 10, 20, 50, 100, 200]}
    with pytest.raises(shown.ShownError, match="which a log axis never reaches"):
        shown.limited(figure, {"y_range": "0..300"})
    # What the page in a frame is told, in Plotly's own terms
    asked = shown.in_address(shown.ranges(figure, {"y_range": "1..100"}))
    assert "yaxis.tickvals" in asked and "yticks" not in asked and textcharts.pdf_of(shown.limited(figure, {"y_range": "3..300"}))


def test_months_are_shaded_whole_and_named_once(tmp_path):
    figure = _figure(tmp_path, SHADED, usrec=[1, 0, 1, 1, 0, 1])
    # From the first day to the last, and not past the ends of the line
    assert _bands(figure) == [("2020-01-01", "2020-02-01"), ("2020-03-01", "2020-05-01")]
    assert [one["showlegend"] for one in figure["layout"]["shapes"][1:]] == [True, False]
    assert figure["layout"]["shapes"][1]["name"] == "Recession" and figure["layout"]["showlegend"] is True


def test_a_month_dated_at_its_end_is_shaded_from_its_beginning(tmp_path):
    ends = [date(2020, month, day) for month, day in ((1, 31), (2, 29), (3, 31), (4, 30), (5, 31), (6, 30))]
    assert _bands(_figure(tmp_path, SHADED, date=ends)) == [("2020-03-01", "2020-05-01")]


def test_days_bars_truths_and_plain_years_are_shaded(tmp_path):
    days = [date(2020, 1, day) for day in (1, 2, 3, 6, 7, 8)]
    assert _bands(_figure(tmp_path, SHADED, date=days, usrec=[False, False, True, True, False, None])) == [("2020-01-03", "2020-01-07")]
    assert _bands(_figure(tmp_path, SHADED + 'type = "bar"\n', usrec=[0, 0, 0, 0, 0, 1])) == [("2020-06-01", "2020-07-01")]
    assert _bands(_figure(tmp_path, SHADED, date=[2001, 2002, 2003, 2004, 2005, 2006])) == [(2003, 2005)]


def test_nothing_shaded_leaves_no_entry_in_the_legend(tmp_path):
    figure = _figure(tmp_path, SHADED, usrec=[0] * 6)
    assert _bands(figure) == [] and figure["layout"]["showlegend"] is False


def test_another_shading_or_scale_makes_the_drawn_chart_out_of_date(tmp_path):
    from chartbook.manifest import load_manifest

    _figure(tmp_path, SHADED)
    assert textcharts.not_as_drawn(tmp_path, load_manifest(tmp_path)) == {}
    for chart in (LOG, LOG + 'shade = "usrec"\n', 'y = ["gdp"]\n'):
        (tmp_path / "chartbook.toml").write_text(HEAD + chart, encoding="utf-8", newline="\n")
        assert "gdp" in textcharts.not_as_drawn(tmp_path, load_manifest(tmp_path)), chart


def test_bars_made_monthly_of_days_stand_over_their_months(tmp_path):
    days = pl.date_range(date(2020, 1, 1), date(2020, 4, 30), eager=True).to_list()
    chart = 'type = "bar"\ny.month = "gdp.monthly(\'mean\')"\n'
    bars = _figure(tmp_path, chart, date=days, gdp=[float(day.month) for day in days], usrec=[0] * len(days))["data"][0]
    assert (bars["xperiod"], bars["y"]) == ("M1", [1.0, 2.0, 3.0, 4.0])


def test_the_same_places_for_plotly_and_for_the_pdf():
    assert math.isclose(textcharts.ends_of({"type": "log", "range": [math.log10(3), math.log10(300)]})[0], 3)


def test_the_small_picture_of_a_log_axis_is_one_too(tmp_path):
    (line,) = thumbnail(_figure(tmp_path, LOG, gdp=[1.0, 10.0, 100.0, 1000.0, 1e4, 1e5])) or []
    assert [round(y, 2) for _, y in line["pts"]] == [0, 0.2, 0.4, 0.6, 0.8, 1]


def test_under_the_pointer_a_month_is_a_month_and_a_computed_number_has_few_decimals(tmp_path):
    figure = _figure(tmp_path, 'y.a = { formula = "gdp / 3", unit = "ratio" }\n')
    assert (figure["layout"]["xaxis"]["hoverformat"], figure["data"][0]["yhoverformat"]) == ("%b %Y", ",.2~f")
    plain = _figure(tmp_path, 'y = ["gdp"]\n', date=[date(2020, 1, day) for day in range(1, 7)])
    assert plain["layout"]["xaxis"]["hoverformat"] == "%b %-d, %Y" and "yhoverformat" not in plain["data"][0]


def test_a_monthly_average_stands_where_the_monthly_column_beside_it_does(tmp_path):
    days = pl.date_range(date(2020, 1, 1), date(2020, 4, 30), eager=True).to_list()
    columns = {"date": days, "gdp": [float(day.month) for day in days], "usrec": [float(day.month) if day.day == 1 else None for day in days]}
    alone, beside = (_figure(tmp_path, chart, **columns)["data"][0]["x"] for chart in ('y.a = "gdp.monthly(\'mean\')"\n', 'y.a = "gdp.monthly(\'mean\')"\ny2 = ["usrec"]\n'))
    assert alone == ["2020-01-31", "2020-02-29", "2020-03-31", "2020-04-30"]
    assert beside == ["2020-01-01", "2020-02-01", "2020-03-01", "2020-04-01"]
    # A month that the other has no value in stands among the rest all the same
    columns["usrec"] = [None if day.month == 2 else one for day, one in zip(days, columns["usrec"])]
    figure = _figure(tmp_path, 'y.a = "gdp.monthly(\'mean\')"\ny2 = ["usrec"]\n', **columns)
    assert figure["data"][0]["x"] == beside


def test_a_quarter_made_of_months_dated_on_the_first_begins_on_its_first_day(tmp_path):
    chart = 'y.a = "gdp.quarterly(\'mean\')"\n'
    assert _figure(tmp_path, chart)["data"][0]["x"] == ["2020-01-01", "2020-04-01"]
    ends = [date(2020, month, day) for month, day in ((1, 31), (2, 29), (3, 31), (4, 30), (5, 31), (6, 30))]
    assert _figure(tmp_path, chart, date=ends)["data"][0]["x"] == ["2020-03-31", "2020-06-30"]


def test_one_chart_that_cannot_be_drawn_does_not_stop_the_others(tmp_path):
    with pytest.raises(ValueError) as error:
        _figure(tmp_path, SHADED + "".join(f'\n[charts.{name}]\ndata = "dataframe/macro"\ny = ["{name}"]\n' for name in ("aaa", "zzz")))
    assert "chart/aaa" in str(error.value) and "chart/zzz" in str(error.value)
    assert (tmp_path / "_output/charts/gdp.pdf").is_file()


def test_chosen_ends_of_a_log_axis_have_three_numbers_at_least():
    for ends in ([11, 49], [3, 300], [96, 104], [1.1, 1.9], [0.021, 0.049], [6, 9]):
        ticks = textcharts.log_ticks(ends)
        assert 3 <= len(ticks) <= 12 and ends[0] <= ticks[0] and ticks[-1] <= ends[1], (ends, ticks)


def test_bars_over_years_and_days_are_shaded_whole(tmp_path):
    bars = SHADED + 'type = "bar"\n'
    assert _bands(_figure(tmp_path, bars, date=[2001, 2002, 2003, 2004, 2005, 2006])) == [(2002.5, 2004.5)]
    days = [date(2020, 1, day) for day in (1, 2, 3, 6, 7, 8)]
    assert _bands(_figure(tmp_path, bars, date=days)) == [("2020-01-02T12:00:00", "2020-01-06T12:00:00")]


def test_a_growth_may_have_a_unit_of_its_own(tmp_path):
    figure = _figure(tmp_path, 'y.a = { formula = "(1 + gdp).cum_prod()", unit = "USD" }\n', gdp=[0.01] * 6)
    assert textcharts.unit_over(figure["layout"], "yaxis") == "USD"


def test_a_series_that_was_monthly_before_it_was_daily_is_one_line(tmp_path):
    """Currency in circulation until 1999 was a band of dots."""
    monthly = [date(1997 + at // 12, at % 12 + 1, 1) for at in range(36)]
    missing = monthly.pop(20)
    daily = [date(2000, 1, 1) + timedelta(days=at) for at in range(200)]
    days = [*monthly, *daily]
    lines = _figure(tmp_path, 'y = ["gdp"]\n', date=days, gdp=[100.0 + at for at in range(len(days))], usrec=[0] * len(days))["data"]
    assert lines[0]["mode"] == "lines" and lines[0]["y"].count(None) == 1  # where the month is missing
    at = lines[0]["y"].index(None)
    assert lines[0]["x"][at - 1] < missing.isoformat() < lines[0]["x"][at + 1]


def test_a_fraction_has_a_word_on_its_axis():
    assert textcharts.unit_words("decimal") == "Fraction (0.01 = 1 percent)"


def test_a_column_to_shade_by_has_nothing_but_0_and_1(tmp_path):
    with pytest.raises(textcharts.TextChartError, match="2 in one row"):
        _figure(tmp_path, SHADED, usrec=[0, 1, 2, 0, 0, 0])


def test_a_daily_line_is_broken_by_eleven_days_without_a_value_and_not_by_ten(tmp_path):
    for without, gaps in ((10, 0), (11, 1)):
        days = [date(2026, 1, 1) + timedelta(days=at) for at in range(40) if not 9 <= at < 9 + without]
        line, = _figure(tmp_path, 'y = ["gdp"]\n', date=days, gdp=[1.0 + at for at in range(len(days))], usrec=[0] * len(days))["data"]
        assert line["y"].count(None) == gaps


def test_an_endless_number_within_a_formula_is_said_with_its_date(tmp_path):
    with pytest.raises(textcharts.TextChartError, match="divides by zero where date is"):
        _figure(tmp_path, 'y.a = { formula = "(gdp / usrec).rolling_min(2)", unit = "ratio" }\n', date=[date(2020, 1, day) for day in range(1, 7)])
    assert textcharts.unit_words("ratio") == "Ratio"


def test_holes_of_daily_data_that_are_as_long_as_each_other_are_holes(tmp_path):
    """One value every 18 days in an outage is no series of some other frequency."""
    first = [date(2024, 1, 1) + timedelta(days=at) for at in range(60)]
    sparse = [first[-1] + timedelta(days=18 * at) for at in range(1, 9)]
    days = [*first, *sparse, *(sparse[-1] + timedelta(days=at) for at in range(1, 60))]
    line, = _figure(tmp_path, 'y = ["gdp"]\n', date=days, gdp=[1.0 + at for at in range(len(days))], usrec=[0] * len(days))["data"]
    assert line["y"].count(None) == 8
