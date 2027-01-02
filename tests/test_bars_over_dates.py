"""Where the bars of a chart stand over dates: each over its own month, quarter or year, whatever else the table has rows for."""

from datetime import date, timedelta

import polars as pl
import pytest

from chartbook import shown, textcharts


def _figure(frame: dict, y: object = ("a",), **entry) -> dict:
    html, pdf = textcharts.paths_of("c")
    said = {"name": "C", "data": "dataframe/d", "type": "bar", "y": list(y) if isinstance(y, tuple) else y, "path": html, "preview_path": pdf, **entry}
    return textcharts.make_figure("c", said, pl.DataFrame(frame, strict=False), {"date_col": "date"})


def _in_the_pdf(figure: dict, monkeypatch):
    """The left axes of the chart as matplotlib draws it, which are in the PDF."""
    from matplotlib.figure import Figure

    held = []
    monkeypatch.setattr(Figure, "savefig", lambda self, *_, **__: held.append(self))
    textcharts.pdf_of(figure)
    monkeypatch.undo()
    return held[0].axes


def _month(first: date, later: int) -> date:
    at = first.year * 12 + first.month - 1 + later
    return date(at // 12, at % 12 + 1, 1)


def _last_day(month: date) -> date:
    return _month(month, 1) - timedelta(days=1)


def _last_weekday(month: date) -> date:
    last = _last_day(month)
    return last - timedelta(days=max(0, last.weekday() - 4))


EVERY = {
    "day": (None, lambda first, at: first + timedelta(days=at)), "weekday": (None, lambda first, at: first + timedelta(days=at // 5 * 7 + at % 5)),
    "week": (None, lambda first, at: first + timedelta(weeks=at)), "two weeks": (None, lambda first, at: first + timedelta(weeks=2 * at)),
    "month": ("M1", _month), "end of a month": ("M1", lambda first, at: _last_day(_month(first, at))), "last weekday of a month": ("M1", lambda first, at: _last_weekday(_month(first, at))),
    "quarter": ("M3", lambda first, at: _month(first, 3 * at)), "end of a quarter": ("M3", lambda first, at: _last_day(_month(first, 3 * at))), "last weekday of a quarter": ("M3", lambda first, at: _last_weekday(_month(first, 3 * at))),
    "half a year": (None, lambda first, at: _month(first, 6 * at)),
    "year": ("M12", lambda first, at: _month(first, 12 * at)), "end of a year": ("M12", lambda first, at: _last_day(_month(first, 12 * at))),
}


@pytest.mark.parametrize("every", EVERY)
def test_a_bar_stands_over_a_period_as_long_as_its_data_has_and_never_over_a_longer_one(every):
    """2024-12-31 and 2025-01-31 were labelled 2024 and 2025, and two days around a new year were two years."""
    period, step = EVERY[every]
    for month in range(1, 13):
        for count in range(2, 15):
            days = [step(date(2023, month, 1), at) for at in range(count)]
            (bars,) = _figure({"date": days, "a": [1.0] * count})["data"]
            assert bars.get("xperiod") == period, days


@pytest.mark.parametrize(
    ("days", "period"),
    [(["2023-12-29", "2024-01-02"], None), (["2019-12-31", "2020-01-31", "2021-06-01"], "M1"), (["2024-09-30", "2024-10-31"], "M1"), (["2023-12-29", "2024-03-28"], "M3")],
)
def test_bars_with_holes_between_them_too(days, period):
    (bars,) = _figure({"date": [date.fromisoformat(one) for one in days], "a": [1.0] * len(days)})["data"]
    assert bars.get("xperiod") == period


SERIES = {
    "months": [_month(date(2020, 1, 1), at) for at in range(36)], "quarters": [_month(date(2018, 1, 1), 3 * at) for at in range(20)], "ends of quarters": [_last_day(_month(date(2018, 3, 1), 3 * at)) for at in range(20)],
    "years": [date(2000 + at, 1, 1) for at in range(20)], "weeks": [date(2024, 1, 5) + timedelta(weeks=at) for at in range(30)], "no step": [date(2024, 1, 1) + timedelta(days=at) for at in (0, 15, 40, 47)], "one day": [date(2024, 3, 4)],
}


@pytest.mark.parametrize("which", SERIES)
@pytest.mark.parametrize("beside", [{}, {"shade": [{"label": "S", "x": ["2000-01", ""]}]}], ids=["plain", "shaded"])
def test_the_rows_of_the_table_change_nothing_about_the_bars(which, beside):
    """Quarters in a table of days stood half a quarter early, with other labels and no space between them."""
    days = SERIES[which]
    held = {day: float(at + 1) for at, day in enumerate(days)}
    alone = _figure({"date": days, "a": list(held.values())}, **beside)
    for more in (31, 7, 1):
        rows = sorted({*days, *(days[0] + timedelta(days=at) for at in range(0, (days[-1] - days[0]).days + 40, more))})
        assert _figure({"date": rows, "a": [held.get(day) for day in rows]}, **beside) == alone


def _quarters_beside_days():
    quarters, days = SERIES["quarters"], [date(2018, 1, 1) + timedelta(days=at) for at in range(5 * 365 + 1)]
    return quarters, days, {"date": days, "a": [1.0 if day in quarters else None for day in days], "b": [float(at % 9) for at in range(len(days))], "c": [2.0 if day in quarters else None for day in days]}


def test_a_line_of_days_beside_the_bars_of_quarters_keeps_its_days(monkeypatch):
    """Each of its points would stand in the middle of its quarter: twenty upright strokes. One with a value a quarter goes from bar to bar."""
    quarters, days, frame = _quarters_beside_days()
    figure = _figure(frame, ("a",), y2=["b", "c"])
    bars, daily, quarterly = figure["data"]
    assert bars == _figure({"date": quarters, "a": [1.0] * 20})["data"][0]
    assert (bars["xperiod"], quarterly["xperiod"]) == ("M3", "M3") and "xperiod" not in daily and len(daily["x"]) == len(days)
    assert daily["xhoverformat"] == "%b %-d, %Y" and figure["layout"]["xaxis"]["hoverformat"] == "Q%q %Y"
    axes, right = _in_the_pdf(figure, monkeypatch)
    from matplotlib.dates import date2num

    for day, bar in zip(quarters, axes.patches):
        begins, ends = date2num(day), date2num(_month(day, 3))
        assert begins < bar.get_x() and bar.get_x() + bar.get_width() < ends and abs(bar.get_x() + bar.get_width() / 2 - (begins + ends) / 2) < 1
    lines = [one for one in right.get_lines() if len(one.get_xdata()) >= 20]
    assert list(lines[0].get_xdata()) == list(date2num(days))
    assert abs(lines[1].get_xdata()[0] - date2num(date(2018, 2, 15))) < 1


def test_the_limits_of_a_claim_are_read_by_the_days_of_the_line_and_the_quarters_of_the_bars():
    _, _, frame = _quarters_beside_days()
    frame["b"] = [float((day - date(2018, 1, 1)).days) for day in frame["date"]]
    ends = shown.ranges(_figure(frame, ("a",), y2=["b"]), {"x_range": "2019-01..2019-12"})
    assert ends["xaxis"][0][:10] <= "2019-01-01" and ends["xaxis"][1][:10] >= "2019-12-31"
    assert ends["yaxis2"][1] < 1000  # fitted to the days of that year, and not to those of all five


def test_two_series_of_bars_share_the_place_of_their_month():
    """One dated the first of the month, and one the last: both stand over it, side by side, and it has its name once."""
    firsts = [_month(date(2024, 1, 1), at) for at in range(6)]
    lasts = [_last_day(one) for one in firsts]
    days = sorted([*firsts, *lasts])
    figure = _figure({"date": days, "a": [1.0 if day in firsts else None for day in days], "b": [2.0 if day in lasts else None for day in days]}, ("a", "b"))
    assert [one["xperiod"] for one in figure["data"]] == ["M1", "M1"]
    at, _ = textcharts._names_of_periods([one.isoformat() for one in days], "M1", lambda one: True)
    assert len(at) == 6


@pytest.mark.parametrize(("which", "named"), [("months", "%b\n%Y"), ("quarters", "Q%q\n%Y"), ("years", "%Y")])
def test_the_axis_names_nothing_shorter_than_the_period_of_a_bar(which, named):
    """Two bars of months stood among Dec 8, Dec 15 and Dec 22, and two of years among Apr, Jul and Oct."""
    days = SERIES[which][:2]
    axis = _figure({"date": days, "a": [1.0, 2.0]})["layout"]["xaxis"]
    assert axis["ticklabelmode"] == "period" and axis["tickformatstops"][0] == {"dtickrange": [None, "M11"], "value": named}


def test_so_many_bars_that_they_touch_have_no_seams(monkeypatch):
    """Three hundred quarters had white stripes between some of them, on the page and in a PDF seen small."""
    from matplotlib.colors import to_hex

    figure = _figure({"date": [_month(date(1945, 1, 1), 3 * at) for at in range(316)], "a": [1.0] * 316})
    assert (figure["layout"]["bargap"], figure["layout"]["bargroupgap"]) == (0, 0)
    bar = _in_the_pdf(figure, monkeypatch)[0].patches[0]
    assert bar.get_linewidth() > 0 and to_hex(bar.get_edgecolor()) == to_hex(bar.get_facecolor())


@pytest.mark.parametrize("kind", ["line", "bar"])
def test_the_line_at_zero_of_a_pdf_is_behind_the_data(monkeypatch, kind):
    """It was drawn over them, as it is not on the page: a grey stroke through each line that crosses it."""
    figure = _figure({"date": SERIES["months"], "a": [float(at % 5 - 2) for at in range(36)]}, type=kind, shade=[{"y": [-1, 1]}])
    (axes,) = _in_the_pdf(figure, monkeypatch)
    lines = axes.get_lines()
    (zero,) = [one for one in lines if list(one.get_ydata()) == [0, 0]]
    data = [one.get_zorder() for one in (axes.containers[0].patches if kind == "bar" else [one for one in lines if one is not zero])]
    shaded = [one.get_zorder() for one in axes.patches if one.get_alpha()]
    assert shaded and max(shaded) < zero.get_zorder() < min(data)
