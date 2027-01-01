"""A chart written as text of a table with a row for each country or firm: ``pick`` names the rows of each line."""

from datetime import date, datetime
from pathlib import Path

import polars as pl
import pytest

from chartbook import charts, hashing, textcharts
from chartbook.manifest import load_manifest

HEAD = """\
[project]
id = "acme/cds"
name = "CDS"

[dataframes.cds]
path = "_data/cds.parquet"
date_col = "ds"
docs = "CDS."
series.y = { name = "CDS spread", unit = "bps" }

[charts.cds]
name = "CDS"
docs = "CDS."
data = "dataframe/cds"
"""
PICKS = """\
pick.italy = { unique_id = "ITALY 5Y" }
pick.spain = { unique_id = "SPAIN_5Y" }
value = "y"
"""
MONTHS = [date(2026, month, 1) for month in range(1, 5)]
ROWS = {
    "unique_id": ["ITALY 5Y"] * 4 + ["SPAIN_5Y"] * 3 + ["ITALY 10Y"] * 4,
    "ds": [*MONTHS, *MONTHS[1:], *MONTHS],
    "y": [100.0, 110.0, 121.0, 150.0, 50.0, 60.0, 80.0, 1.0, 2.0, 3.0, 4.0],
    "country": ["Italy"] * 4 + ["Spain"] * 3 + ["Italy"] * 4,
    "tenor": [5] * 7 + [10] * 4,
    "stress": [0, 0, 1, 1, 0, 1, 1, 0, 0, 1, 1],
}


def _project(folder: Path, chart: str, **columns) -> Path:
    (folder / "_data").mkdir(exist_ok=True)
    (folder / "chartbook.toml").write_text(HEAD + chart, encoding="utf-8", newline="\n")
    pl.DataFrame({**ROWS, **columns}, strict=False).write_parquet(folder / "_data/cds.parquet")
    return folder


def _draw(folder: Path) -> dict:
    textcharts.draw(folder)
    figure = textcharts.figure_from_html((folder / "_output/charts/cds.html").read_text(encoding="utf-8"))
    assert figure is not None
    return figure


def test_each_pick_is_a_series_to_draw_or_to_reckon_with(tmp_path):
    figure = _draw(_project(tmp_path, PICKS + 'y = ["italy", "spain"]\n'))
    assert [(one["name"], one["x"][0], one["y"]) for one in figure["data"]] == [
        ("ITALY 5Y", "2026-01-01", [100.0, 110.0, 121.0, 150.0]), ("SPAIN_5Y", "2026-02-01", [50.0, 60.0, 80.0]),
    ]
    assert textcharts.unit_over(figure["layout"], "yaxis") == "Basis points"
    spread = _draw(_project(tmp_path, PICKS + 'y.spread = "italy - spain"\n'))["data"]
    assert [(one["name"], one["y"]) for one in spread] == [("spread", [60.0, 61.0, 70.0])]
    assert charts.get("chart/cds#spread/2026-03-01", project_dir=tmp_path).value == 61.0


def test_a_lag_stays_within_its_own_rows(tmp_path):
    change = _draw(_project(tmp_path, PICKS + 'y.a = "italy.diff()"\ny.b = "spain.diff()"\n'))["data"]
    assert [one["y"] for one in change] == [[10.0, 11.0, 29.0], [10.0, 20.0]]


def test_two_columns_tell_the_rows_apart_and_a_number_is_one(tmp_path):
    chart = 'pick.italy = { country = "Italy", tenor = 10 }\nvalue = "y"\ny.italy = { label = "Italy, 10 years" }\n'
    (line,) = _draw(_project(tmp_path, chart))["data"]
    assert (line["name"], line["y"]) == ("Italy, 10 years", [1.0, 2.0, 3.0, 4.0])


def test_a_long_table_is_shaded_by_a_column_that_is_one_for_all(tmp_path):
    figure = _draw(_project(tmp_path, PICKS + 'y = ["italy"]\nshade = "stress"\n'))
    (band,) = [one for one in figure["layout"]["shapes"] if one["type"] == "rect"]
    assert (band["name"], band["x0"], band["x1"]) == ("stress", "2026-03-01", "2026-04-01")
    with pytest.raises(ValueError, match="1 in one row and 0 in another"):
        _draw(_project(tmp_path, PICKS + 'y = ["italy"]\nshade = "stress"\n', stress=[0, 1] + [0] * 9))


def test_bars_over_names_keep_the_order_of_the_rows(tmp_path):
    chart = 'type = "bar"\nx = "holder"\npick.now = { year = 2026 }\npick.then = { year = 2025 }\nvalue = "share"\ny = ["then", "now"]\n'
    folder = _project(tmp_path, chart)
    pl.DataFrame({"holder": ["Funds", "Banks", "Funds", "Banks"], "year": [2025, 2025, 2026, 2026], "share": [3, 1, 4, 2]}).write_parquet(folder / "_data/cds.parquet")
    assert [(one["x"], one["y"]) for one in _draw(folder)["data"]] == [(["Funds", "Banks"], [3, 1]), (["Funds", "Banks"], [4, 2])]


@pytest.mark.parametrize(("chart", "said"), [
    (PICKS.replace("SPAIN_5Y", "SPAIN 5Y") + 'y = ["spain"]\n', "no row where unique_id is \"SPAIN 5Y\". Did you mean 'SPAIN_5Y'?"),
    (PICKS.replace("unique_id", "uniqe_id") + 'y = ["spain"]\n', "no column 'uniqe_id'. Did you mean 'unique_id'?"),
    (PICKS + 'y = ["portugal"]\n', "'portugal' is none of the chart's picks"),
    (PICKS + 'y = ["y"]\n', "'y' is none of the chart's picks"),
    ('pick.italy = { country = "Italy" }\nvalue = "y"\ny = ["italy"]\n', "More columns tell its rows apart: name one of them too, of unique_id, tenor"),
    ('pick.a = { tenor = "5" }\nvalue = "y"\ny = ["a"]\n', "'tenor' of dataframe/cds is Int64, such as 5, and \"5\" is not."),
    ('pick.a = { country = "Spain" }\ny = ["a"]\n', "`value`, the column that their numbers are in, is missing"),
    ('value = "y"\ny = ["a"]\n', "there is no `pick`"),
    ('pick.a = "Spain"\nvalue = "y"\ny = ["a"]\n', "`pick` names the rows of each series by their columns"),
    ('pick.5y = { tenor = 5 }\nvalue = "y"\ny = ["5y"]\n', "begins with a letter"),
    ('pick.a = { tenor = [5, 10] }\nvalue = "y"\ny = ["a"]\n', "is one text, number or date"),
    ('lines = "unique_id"\ny = ["a"]\n', "`lines` is not read. Of a table with a row for each country or firm"),
    ('y = ["y"]\n', "pick the rows of each: pick.italy = "),
])
def test_what_is_written_wrong_is_said(tmp_path, chart, said):
    with pytest.raises(ValueError) as error:
        _draw(_project(tmp_path, chart))
    assert said in str(error.value)


def test_another_pick_makes_the_drawn_chart_out_of_date_and_its_method_another(tmp_path):
    folder = _project(tmp_path, PICKS + 'y = ["italy"]\n')
    _draw(folder)
    first = load_manifest(folder)
    _project(folder, PICKS.replace("ITALY 5Y", "ITALY 10Y") + 'y = ["italy"]\n')
    now = load_manifest(folder)
    assert "cds" not in textcharts.not_as_drawn(folder, first) and "cds" in textcharts.not_as_drawn(folder, now)
    specs = [hashing.method_in(dict(one["charts"]["cds"])) for one in (first, now)]
    assert specs[0]["pick"] != specs[1]["pick"]


def test_the_name_of_the_axis_and_dates_as_pandas_writes_them(tmp_path):
    folder = _project(tmp_path, 'x = "mat"\npick.now = { on = 2026-01-02 }\nvalue = "y"\ny = ["now"]\n')
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(text.replace("[charts.cds]", 'series.mat = { name = "Maturity", unit = "yr" }\n\n[charts.cds]', 1), encoding="utf-8", newline="\n")
    pl.DataFrame({"mat": [1, 2, 1, 2], "on": [datetime(2026, 1, 2)] * 2 + [datetime(2026, 1, 3)] * 2, "y": [3.0, 4.0, 5.0, 6.0]}).write_parquet(folder / "_data/cds.parquet")
    figure = _draw(folder)
    assert (figure["layout"]["xaxis"]["title"]["text"], figure["data"][0]["y"]) == ("Maturity (years)", [3.0, 4.0])


def test_a_pick_may_be_named_as_a_column_is_and_a_number_out_of_reach_is_in_no_row(tmp_path):
    figure = _draw(_project(tmp_path, 'pick.ds = { country = "Spain" }\nvalue = "y"\ny = ["ds"]\n'))
    assert figure["data"][0]["y"] == [50.0, 60.0, 80.0]
    with pytest.raises(ValueError, match="has no row where tenor is -5"):
        folder = _project(tmp_path, 'pick.a = { tenor = -5 }\nvalue = "y"\ny = ["a"]\n')
        pl.DataFrame(ROWS, schema_overrides={"tenor": pl.UInt8}).write_parquet(folder / "_data/cds.parquet")
        _draw(folder)


def test_picks_may_have_their_numbers_in_columns_of_their_own(tmp_path):
    """Ours beside a paper's: two columns of the same rows."""
    chart = 'pick.ours = { unique_id = "ITALY 5Y" }\npick.paper = { unique_id = "ITALY 5Y", value = "y_paper" }\nvalue = "y"\ny = ["ours"]\ny2.paper = { unit = "pct" }\n'
    figure = _draw(_project(tmp_path, chart, y_paper=[one + 1 for one in ROWS["y"]]))
    ours, paper = figure["data"]
    assert (ours["y"], paper["y"]) == ([100, 110, 121, 150], [101, 111, 122, 151])
    assert (ours["name"], paper["name"]) == ("ITALY 5Y, CDS spread", "ITALY 5Y, y_paper (right axis)")
    assert (ours["meta"]["unit"], paper["meta"]["unit"]) == ("bps", "pct")


def test_a_line_says_what_its_own_rows_are_in_and_a_formula_of_it_knows(tmp_path):
    """Rates and volumes in one column, of which each was drawn in percent."""
    chart = 'pick.rate = { unique_id = "ITALY 5Y" }\npick.volume = { unique_id = "ITALY 10Y" }\nvalue = "mixed"\n'
    mixed = {"mixed": ROWS["y"]}
    figure = _draw(_project(tmp_path, chart + 'y.rate = { unit = "bps" }\ny2.volume = { unit = "USD" }\n', **mixed))
    assert [one["meta"]["unit"] for one in figure["data"]] == ["bps", "USD"]
    with pytest.raises(textcharts.TextChartError, match="declared in bps. If its rows are in several units"):
        _draw(_project(tmp_path, chart.replace("mixed", "y") + 'y.volume = { unit = "USD" }\n'))
    figure = _draw(_project(tmp_path, chart + 'y.volume = { unit = "USD" }\ny2.growth = "volume.pct_change()"\n', **mixed))
    assert figure["data"][1]["meta"]["unit"] == "pct" and figure["data"][1]["y"][0] == 100


@pytest.mark.parametrize("chart, said", [
    ('pick.a = { value = "y" }\ny = ["a"]\n', "pick.a names a `value` and no rows"),
    ('pick.a = { unique_id = "ITALY 5Y", value = "yy" }\ny = ["a"]\n', "`value`: dataframe/cds has no column 'yy'"),
    ('pick.a = { unique_id = "ITALY 5Y" }\ny = ["a"]\n', "each pick has its own"),
    ('pick.a = { country = "XX" }\nvalue = "y"\ny = ["a"]\n', "It has Italy, Spain."),
    ('pick.a = { country = "Italy" }\nvalue = "y"\ny = ["a"]\n', "where ds is 2026-01-01, and"),
])
def test_what_is_wrong_with_a_pick_is_said_with_what_is_there(tmp_path, chart, said):
    with pytest.raises(ValueError) as error:
        _draw(_project(tmp_path, chart, ds=[datetime(one.year, one.month, one.day) for one in ROWS["ds"]], measured=[at / 7 for at in range(11)], __index_level_0__=list(range(11))))
    assert said in str(error.value) and "measured" not in str(error.value).partition("tell its rows apart")[2] and "__index" not in str(error.value).partition("tell its rows apart")[2]


def test_a_date_that_only_one_pick_has_is_kept(tmp_path):
    figure = _draw(_project(tmp_path, PICKS + 'y = ["spain", "italy"]\n'))  # Spain begins a month later
    assert [one["x"][0] for one in figure["data"]] == ["2026-02-01", "2026-01-01"]
