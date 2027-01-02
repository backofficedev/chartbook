"""One chart of each kind that ``chartbook.toml`` can say, and what its page and its PDF each tell a reader.

``tests/test_a_pdf_draws_what_its_page_draws.py`` compares the two. What a claim's limits make of each chart is written to
``web/test/limits_cases.json``, by which the shell's own tests hold ``web/src/chartPoint.ts`` to the same axes and bands::

    uv run python -m tests.drawn_charts
"""

import json
import math
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

import pandas as pd
import polars as pl

from chartbook import shown, textcharts

CASES = Path(__file__).parents[1] / "web" / "test" / "limits_cases.json"

# --- The charts ------------------------------------------------------------------------------


def _every(rule: str, count: int, first: str = "2024-01-01") -> list[date]:
    return [one.date() for one in pd.date_range(first, periods=count, freq=rule)]


def _wave(count: int, low: float = 1, high: float = 5) -> list[float]:
    return [round(low + (high - low) * (1 + math.sin(at * 1.3)) / 2, 3) for at in range(count)]


MONTHS, DAYS = _every("MS", 14), _every("B", 12)
_HOLES = [None if at in (3, 5, 9) else one for at, one in enumerate(_wave(14))]  # a lone point between two gaps
_TIMES = [datetime(2024, 3, 4, 9, 30) + timedelta(hours=7 * at) for at in range(10)]
_NAMES = ["Banks", "Hedge funds", "A & B", "Zürich"]
_LONG = [(day, who, one) for who, low in (("Italy", 3), ("Spain", 1)) for day, one in zip(MONTHS, _wave(14, low, low + 2))]
_SPANS = pl.DataFrame({"begins": [date(2023, 5, 1), date(2024, 4, 1), date(2024, 11, 1)], "ends": [date(2024, 1, 31), date(2024, 6, 30), None]})
_IN_TEXT = pl.DataFrame({"begins": ["2024-02", "2024-08"], "ends": ["2024-04", None]})

#: Of each chart: its entry, its table, the limits that claims have; then the units of its series, and the tables of its bands
CHARTS: dict[str, tuple] = {
    "lines": (
        {"y": ["a", "b"], "shade": [{"label": "Before", "x": ["2023-06", "2024-03"]}, {"label": "Since", "x": [["2024-06", "2024-07"], ["2024-12", ""]]}]},
        {"x": MONTHS, "a": _HOLES, "b": _wave(14, 2, 3)},
        ["x=2024-02..2024-10", "x=2023-01..2026-12", "x=2024-04..2024-05", "x=2024-08..", "x=..2024-03&y=0..10", "y=2..3"],
    ),
    "one line with a band in its legend": (
        {"y": ["a"], "shade": [{"label": "Target", "y": [[2, 3], [9, 12]]}, {"label": "Slump", "x": ["2024-03-10", "2024-04-20"]}]},
        {"x": MONTHS, "a": _wave(14)},
        ["x=2024-06..2024-12", "x=2024-04..2024-12", "y=0..10", "y=3.5..5", "x=2024-06..2024-12&y=3.2..8", "x=2024-02..2024-03-31&y=2.5.."],
    ),
    "two axes": (
        {"y": ["a"], "y2": ["b"], "shade": [{"y": [-3, 2]}, {"label": "Target", "y": [4, 80]}]},
        {"x": DAYS, "a": _wave(12, -1, 4.4), "b": _wave(12, 180, 1040)},
        ["x=2024-01-05..2024-01-10", "y2=0..2000", "y=-4..90", "y=-0.5..3.7&y2=150..1100", "x=2024-01-08.."],
        {"a": "pct", "b": "index"},
    ),
    "bars of months": ({"type": "bar", "y": ["a"], "shade": [{"label": "S", "data": "dataframe/s", "start": "begins", "end": "ends"}]}, {"x": MONTHS, "a": _wave(14, -2, 4)}, ["x=2024-04..2024-08", "x=2024-10..", "y=-5..5"], {}, {"dataframe/s": _SPANS}),
    "bars of quarters, two a place": ({"type": "bar", "y": ["a", "b"], "shade": [{"x": ["", "2024-09"]}]}, {"x": _every("QE", 9), "a": _wave(9), "b": _wave(9, 2, 7)}, ["x=2024-07..2025-06", "y=0..20"]),
    "bars of years": ({"type": "bar", "y": ["a"], "shade": [{"label": "Since", "x": ["2018", ""]}]}, {"x": _every("YE", 7, "2014-01-01"), "a": _wave(7, -5, -1)}, ["x=2015..2018", "x=..2016"]),
    "bars of weeks": ({"type": "bar", "y": ["a"], "shade": [{"label": "All", "x": ["2020", "2030"]}]}, {"x": _every("W", 8), "a": _wave(8)}, ["x=2024-01-10..2024-02-05", "x=2023-12..2024-12"]),
    "bars of quarters beside a line of weeks": ({"type": "bar", "y": ["a"], "y2": ["b"], "shade": [{"x": ["2024-04", "2024-06"]}]}, {"x": _every("W", 30), "a": [one if at in (2, 15, 28) else None for at, one in enumerate(_wave(30))], "b": [None if at in (8, 10) else one for at, one in enumerate(_wave(30, 10, 90))]}, ["x=2024-04..2024-09"]),
    "bars over numbers": ({"type": "bar", "y": ["a"], "shade": [{"label": "S", "x": [[-4, 2.5], [6, 40]]}]}, {"x": [1, 2, 3, 5, 8], "a": [3.0, -1.0, 2.0, 4.5, 1.0]}, ["x=2..5", "x=0..50", "y=-2..8"]),
    "bars over names": ({"type": "bar", "y": ["a", "b"], "shade": [{"label": "Usual", "y": [2, 30]}]}, {"x": _NAMES, "a": [1.0, 4.0, 2.5, 3.0], "b": [2.0, None, 1.0, 5.0]}, ["y=0..50", "y=-1..1.9"]),
    "a log axis": (
        {"y": ["a"], "y_scale": "log", "shade": [{"label": "Usual", "y": [30, 4000]}, {"label": "S", "x": ["2024-05", "2024-06"]}]},
        {"x": MONTHS, "a": [round(1.7**at, 2) for at in range(14)]},
        ["x=2024-06..2024-12", "y=0.5..20", "y=3..50000", "x=2024-02..2024-05&y=1..7", "x=2024-10.."],
    ),
    "a line over numbers": ({"y": ["a"], "shade": [{"label": "S", "x": [[0.5, 1.25], [3.5, ""]]}]}, {"x": [0.1 * at for at in range(1, 40)], "a": _wave(39)}, ["x=1..3.75", "x=-1..9", "x=1.5..3&y=0..9"]),
    "a line over times": ({"y": ["a"], "shade": [{"label": "A day", "x": ["2024-03-05", "2024-03-05"]}, {"x": ["2024-03-06T10:00", "2024-03-06T20:15:30"]}]}, {"x": _TIMES, "a": _wave(10)}, ["x=2024-03-05..2024-03-06", "x=2024-03-05T12:00..2024-03-06T12:00:00"]),
    "a long table": (
        {"y": {"it": {"column": "Italy", "label": "Italy"}, "es": {"column": "Spain"}, "gap": "Italy - Spain"}, "pivot": {"on": "who", "values": "v"}, "shade": [{"label": "S", "data": "dataframe/s", "start": "begins", "end": "ends"}]},
        {"x": [one for one, _, _ in _LONG], "who": [one for _, one, _ in _LONG], "v": [one for _, _, one in _LONG]},
        ["x=2024-03..2024-10"],
        {"v": "pct"},
        {"dataframe/s": _IN_TEXT},
    ),
    "numbers of every size": ({"y": ["a"]}, {"x": [-2.5, -1e-7, 0.0, 0.00001, 0.1 + 0.2, 1e20, 1e21, 2.5e22], "a": _wave(8)}, []),
    "one point": ({"y": ["a"]}, {"x": [date(2024, 3, 4)], "a": [2.0]}, ["y=0..3"]),
}


def figure_of(name: str) -> dict:
    """The figure of one of `CHARTS`, as its page has it."""
    entry, table, _, units, bands = (*CHARTS[name], {}, {})[:5]
    raw = {"charts": {"c": {"name": "C", "data": "dataframe/d", **entry}}}
    textcharts.expand(raw)
    about = {"date_col": "x", "series": {column: {"unit": unit} for column, unit in units.items()}}
    return textcharts.make_figure("c", raw["charts"]["c"], pl.DataFrame(table), about, shade_frames={one: (frame, {}) for one, frame in bands.items()})


def limits_of(name: str) -> list[dict]:
    """The limits that claims have on it: ``x=2024..&y=0..1`` is an ``x_range`` and a ``y_range``."""
    return [{f"{key}_range": said for key, said in (one.split("=") for one in written.split("&"))} for written in CHARTS[name][2]]


# --- What a page and a PDF say ---------------------------------------------------------------


def in_a_pdf(figure: dict):
    """The chart as matplotlib has it when its PDF is written."""
    from matplotlib.figure import Figure

    held = []
    with mock.patch.object(Figure, "savefig", lambda self, *_, **__: held.append(self)):
        textcharts.pdf_of(figure)
    return held[0]


def _place(figure: dict, at: object, period: object = None) -> float:
    """Where a place along the axis is, in the numbers of matplotlib, and of a bar that stands over its period the middle of that."""
    axis = figure["layout"]["xaxis"]
    if axis["type"] == "category":
        return float(axis["categoryarray"].index(at))
    if axis["type"] == "linear":
        return float(at)
    moment = pd.Timestamp(at)
    if period:
        its = moment.to_period({"M1": "M", "M3": "Q", "M12": "Y"}[period])
        moment = its.start_time + ((its + 1).start_time - its.start_time) / 2
    return (moment - pd.Timestamp("1970-01-01")) / pd.Timedelta(days=1)


def page_says(figure: dict) -> dict:
    """What the page of a chart tells its reader, read out of its figure."""
    layout = figure["layout"]
    its = [one for one in figure["data"] if "dots_of" not in one["meta"]]
    sides = {"y": "yaxis", **({"y2": "yaxis2"} if "yaxis2" in layout else {})}
    spans = [one for one in layout["shapes"] if one["type"] == "rect" and one.get("visible") is not False]

    def points(kind: str, side: str, drawn: list) -> list:
        return [
            (one["line" if kind == "scatter" else "marker"]["color"], [_place(figure, at, one.get("xperiod")) for at in one["x"]], one["y"])
            for one in drawn if one["type"] == kind and one.get("yaxis", "y") == side
        ]

    dots = [{**one, "line": one["marker"], "xperiod": next(line.get("xperiod") for line in its if line["meta"]["series"] == one["meta"]["dots_of"])} for one in figure["data"] if one not in its]
    return {
        "lines": [points("scatter", side, [one for one in its if len(one["y"]) > 1]) for side in sides],
        "dots": [sorted(points("scatter", side, [*(one for one in its if len(one["y"]) == 1), *dots])) for side in sides],
        "bars": points("bar", "y", its),
        "scales": ["log" if layout[axis].get("type") == "log" else "linear" for axis in sides.values()],
        "ends": [textcharts.ends_of(layout[axis]) for axis in sides.values()],
        "ends along x": [_place(figure, one) for one in layout["xaxis"]["range"]] if "range" in layout["xaxis"] else None,
        "bands": [
            (one["fillcolor"], one["opacity"], "x", _place(figure, one["x0"]), _place(figure, one["x1"])) if one["xref"] == "x" else (one["fillcolor"], one["opacity"], "y", one["y0"], one["y1"]) for one in spans
        ],
        "legend": {one["name"]: one["line" if one["type"] == "scatter" else "marker"]["color"] for one in its} | {one["name"]: one["fillcolor"] for one in spans if one["showlegend"]} if layout["showlegend"] else {},
        "units": [next((one["text"] for one in layout["annotations"] if one["name"] == f"unit of {axis}"), "") for axis in sides.values()],
    }


def pdf_says(figure: dict) -> dict:
    """The same out of the PDF, and of itself: what is read there, and not what was asked of it."""
    from matplotlib.colors import to_hex

    drawn = in_a_pdf(figure)
    sides, (axes, *_) = drawn.axes, drawn.axes
    sets = [one.patches for one in axes.containers]
    bars = [one for its in sets for one in its]
    period = next((one.get("xperiod") for one in figure["data"] if one["type"] == "bar"), None)
    places = sorted({_place(figure, at, period) for one in figure["data"] if one["type"] == "bar" for at in one["x"]})

    def lines(side, dots: bool) -> list:
        found = [one for one in side.get_lines() if (one.get_marker() == "o") is dots and not (list(one.get_xdata()) == [0, 1] and list(one.get_ydata()) == [0, 0])]
        return [(to_hex(one.get_color()), [float(at) for at in one.get_xdata()], [None if math.isnan(at) else float(at) for at in one.get_ydata()]) for one in found]

    def band(one) -> tuple:
        across = one.get_transform().contains_branch(axes.get_xaxis_transform())  # its height is a part of the axis
        low, size = (one.get_x(), one.get_width()) if across else (one.get_y(), one.get_height())
        return to_hex(one.get_facecolor()), one.get_alpha(), "x" if across else "y", low, low + size

    legend = [] if not drawn.legends else list(zip(drawn.legends[0].get_texts(), drawn.legends[0].legend_handles))
    return {
        "lines": [lines(side, False) for side in sides],
        "dots": [sorted(lines(side, True)) for side in sides],
        "bars": [(to_hex(its[0].get_facecolor()), [min(places, key=lambda at, one=one: abs(at - one.get_x() - one.get_width() / 2)) for one in its], [one.get_y() + one.get_height() for one in its]) for its in sets],
        "scales": [one.get_yscale() for one in sides],
        "ends": [list(one.get_ylim()) for one in sides],
        "ends along x": list(axes.get_xlim()) if "range" in figure["layout"]["xaxis"] else None,
        "bands": [band(one) for one in axes.patches if one not in bars],
        "legend": {text.get_text(): to_hex(one.get_color() if hasattr(one, "get_color") else one.get_facecolor()) for text, one in legend},
        "units": [side.get_title(loc=loc) for side, loc in zip(sides, ("left", "right"))],
    }


def alike(one: object, other: object) -> bool:
    """Whether two readings are the same, but for the last digits of their numbers."""
    if isinstance(one, dict) and isinstance(other, dict):
        return one.keys() == other.keys() and all(alike(one[key], other[key]) for key in one)
    if isinstance(one, (list, tuple)) and isinstance(other, (list, tuple)):
        return len(one) == len(other) and all(map(alike, one, other))
    if isinstance(one, (int, float)) and isinstance(other, (int, float)) and bool not in (type(one), type(other)):
        return math.isclose(one, other, rel_tol=1e-9, abs_tol=1e-9)
    return one == other


def unlike(one: dict, other: dict) -> dict:
    """What two readings say differently, each with both."""
    return {key: (one[key], other[key]) for key in one if not alike(one[key], other[key])}


# --- The limits of a claim, for the shell's tests -----------------------------------------------

_AXES = ("xaxis", "yaxis", "yaxis2")
_OF_AN_AXIS = ("type", "range", "nticks", "tickvals", "zeroline")
_OF_A_SHAPE = ("name", "type", "xref", "yref", "x0", "x1", "y0", "y1", "visible", "showlegend", "legendgroup", "meta")


def _axis(layout: dict, axis: str) -> dict:
    return {key: layout[axis][key] for key in _OF_AN_AXIS if key in layout[axis]}


def _read(layout: dict) -> dict:
    """What the limits of a claim are put on: the axes of a layout, its bands, and whether there is a legend."""
    shapes = [{key: one[key] for key in _OF_A_SHAPE if key in one} for one in layout["shapes"]]
    return {**{axis: _axis(layout, axis) for axis in _AXES if axis in layout}, "shapes": shapes, "showlegend": layout["showlegend"], "meta": layout["meta"]}


def makes(layout: dict, axes: dict) -> dict:
    """What came of them: the axes that have other ends, the shapes that are seen, and the legend."""
    shapes = [[one["name"], *(one[key] for key in ("x0", "x1", "y0", "y1")), bool(one.get("showlegend"))] for one in layout["shapes"] if one.get("visible") is not False]
    return {**{axis: _axis(layout, axis) for axis in _AXES if axis in axes}, "shapes": shapes, "showlegend": layout["showlegend"]}


def cases() -> list[dict]:
    """Each of `CHARTS` with its limits: the axes that Python finds for them, and the layout that it makes of these."""
    found = []
    for name in CHARTS:
        figure = figure_of(name)
        points = [{key: one[key] for key in ("type", "x", "y", "meta", "yaxis") if key in one} for one in figure["data"]]
        limits = []
        for said in limits_of(name):
            axes = shown.ranges(figure, said)
            limits.append({"limits": said, "axes": axes, "makes": makes(shown.limited(figure, said)["layout"], axes)})
        its = {"addresses": {key: list(one.values) for key, one in textcharts.points(figure).items()}, "limits": limits}
        found.append({"chart": name, "figure": {"data": points, "layout": _read(figure["layout"])}, **its})
    return json.loads(json.dumps(found))


if __name__ == "__main__":
    said = json.dumps(cases(), ensure_ascii=False, separators=(",", ":"))
    # A line for each chart, and one for each of its limits, by which a diff says what changed
    CASES.write_text(re.sub(r'(\{"(?:chart|limits)":["{])', r"\n\1", said) + "\n", encoding="utf-8", newline="\n")
