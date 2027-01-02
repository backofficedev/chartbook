"""A chart written as a few lines of ``chartbook.toml``: read, drawn for the site and for a paper, and cited by its points."""

import json
import logging
import math
import random
import re
import shutil
import subprocess
import warnings
from datetime import date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import charts, crosslinks, formulas, hashing, reviews, textcharts
from chartbook.check import run_checks
from chartbook.cli import main
from chartbook.resolve import UnsupportedReferenceError
from chartbook.export_tex import export_tex
from chartbook.manifest import load_manifest
from chartbook.sourcing import sources_line

HEAD = """\
[project]
id = "acme/rates"
name = "Rates"
sources_last = "Authors' analysis"
tex_files = ["paper/main.tex"]

[dataframes.treasury_yields]
path = "./_data/yields.parquet"
date_col = "date"
sources = ["FRED"]
docs = "Yields."
series.dgs10 = { name = "10-year Treasury yield", unit = "pct" }
series.two = { column = "dgs2", name = "2-year Treasury yield", unit = "pct" }
"""
CHART = """
[charts.yields]
name = "Treasury yields & more"
caption = "Daily, 100% constant maturity."
docs = "Yields."
data = "dataframe/treasury_yields"
y = ["dgs10", "two"]
"""
DATES = [date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 31)]


def _project(folder: Path, chart: str = CHART, head: str = HEAD, **columns) -> Path:
    for sub in ("_data", "paper"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    (folder / "chartbook.toml").write_text(head + chart, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
    (folder / "paper" / "main.tex").write_text("Nothing cited.\n", encoding="utf-8", newline="\n")
    frame = {"date": DATES, "dgs10": [4.1, 4.12, 4.18], "dgs2": [3.5, None, 3.52], **columns}
    pl.DataFrame(frame, strict=False).write_parquet(folder / "_data" / "yields.parquet")
    return folder


def _draw(folder: Path) -> dict:
    """The chart's figure, drawn and read back from its page."""
    textcharts.draw(folder)
    return textcharts.figure_from_html((folder / "_output/charts/yields.html").read_text(encoding="utf-8"))


def _refused(folder: Path) -> str:
    with pytest.raises(ValueError) as error:
        textcharts.draw(folder)
    return str(error.value)


# --- what is written -------------------------------------------------------------------------


def test_it_is_a_chart_like_any_other_to_whatever_reads_the_manifest(tmp_path):
    entry = load_manifest(_project(tmp_path))["charts"]["yields"]
    assert entry["path"] == "./_output/charts/yields.html"
    assert entry["preview_path"] == "./_output/charts/yields.pdf"
    assert entry["depends_on"] == ["dataframe/treasury_yields"]


def test_what_depends_on_says_already_stays(tmp_path):
    chart = CHART + 'depends_on = ["claim/x", "dataframe/treasury_yields"]\n\n[claims.x]\nbody = "x"\n'
    assert load_manifest(_project(tmp_path, chart))["charts"]["yields"]["depends_on"] == ["claim/x", "dataframe/treasury_yields"]


@pytest.mark.parametrize(
    ("written", "said"),
    [
        ('data = "dataframe/treasury_yields"', "`y`, what to draw of it, is missing"),
        ('y = ["dgs10"]', "`data` of which dataframe is missing"),
        ('data = "treasury_yields"\ny = ["dgs10"]', 'Write data = "dataframe/treasury_yields"'),
        ('data = "claim/x"\ny = ["dgs10"]', "is not a dataframe"),
        ('data = "dataframe/treasury_yields"\ny = "dgs10"', 'Write y = ["dgs10"]'),
        ('data = "dataframe/treasury_yields"\ny = []', "`y` is empty"),
        ('data = "dataframe/treasury_yields"\ny = ["dgs10", "dgs10"]', "names 'dgs10' twice"),
        ('data = "dataframe/treasury_yields"\ny = ["a b"]', "cannot be part of an address"),
        ('data = "dataframe/treasury_yields"\ny = ["a", "b", "c", "d", "e", "f", "g", "h", "i"]', "at most 8"),
        ('data = "dataframe/treasury_yields"\ny.slope = "dgs10 ** 2"', "'dgs10 ** 2' is not read. A formula has series, numbers"),
        ('data = "dataframe/treasury_yields"\ny.slope = "log(dgs10)"', "'log(dgs10)' is not read"),
        ('data = "dataframe/treasury_yields"\ny.slope = "10-year yield"', 'If all of it is the name of one column, write y.slope = { column = "10-year yield" }'),
        ('data = "dataframe/treasury_yields"\ny.slope = "1 + 2"', "It names no series"),
        ('data = "dataframe/treasury_yields"\ny = "dgs10 - dgs2"', 'y.short_key = "dgs10 - dgs2" if it is a formula'),
        ('data = "dataframe/treasury_yields"\ny = ["dgs10 - dgs2"]', 'Give the line a short key: y.short_key = "dgs10 - dgs2"'),
        ('data = "dataframe/treasury_yields"\ny.slope = { formula = "dgs10 - dgs2", column = "dgs10" }', "a line is one of the two"),
        ('data = "dataframe/treasury_yields"\ny.dgs10 = { unit = "pct" }', "is said where the dataframe is declared: series.dgs10.unit"),
        ('data = "dataframe/treasury_yields"\ny2 = ["dgs10"]', "`y`, what to draw of it, is missing"),
        ('data = "dataframe/treasury_yields"\ny = ["dgs10"]\ny2 = []', "`y2` is empty: name at least one series to draw, or remove it"),
        ('data = "dataframe/treasury_yields"\ny = ["dgs10"]\ny2 = ["dgs10"]', "`y` and `y2` both have 'dgs10'"),
        ('data = "dataframe/treasury_yields"\ny = ["dgs10"]\ntype = "pie"', 'type = "pie" is not one that ChartBook draws. It is one of: line, bar'),
        ('data = "dataframe/treasury_yields"\ny = ["a", "b", "c", "d", "e"]\ny2 = ["f", "g", "h", "i"]', "The chart has 9 lines"),
        ('data = "dataframe/treasury_yields"\ny.dgs10 = { lable = "10" }', "has 'lable', which is not read"),
        ('data = "dataframe/treasury_yields"\ny = ["dgs10"]\npath = "./x.html"', "Remove `path`; or, if a script draws the chart"),
        ('data = ["dataframe/treasury_yields"]\ny = ["dgs10"]', "`data` is a list"),
        ('data = "dataframe/treasury_yields"\ny = ["dgs10"]\nkind = "bar"', "its `type`: write type = \"bar\""),
        ('data = "dataframe/treasury_yields"\ny = ["dgs10"]\nsources_line = " "', "`sources_line` is empty"),
        ('data = "dataframe/treasury_yields"\ny = ["dgs10"]\ncaption = 3', "`caption` is text"),
    ],
)
def test_what_is_written_wrong_is_refused_as_the_manifest_is_read(tmp_path, written, said):
    with pytest.raises(ValueError) as error:
        load_manifest(_project(tmp_path, f"\n[charts.yields]\nname = \"Y\"\n{written}\n"))
    assert said in str(error.value)
    assert "[charts.yields]" in str(error.value)


# --- what is drawn ---------------------------------------------------------------------------


def test_lines_take_their_names_and_unit_from_the_dataframe(tmp_path):
    figure = _draw(_project(tmp_path))
    assert [t["name"] for t in figure["data"]] == ["10-year Treasury yield", "2-year Treasury yield"]
    assert [t["meta"] for t in figure["data"]] == [{"series": "dgs10", "unit": "pct"}, {"series": "two", "unit": "pct"}]
    assert textcharts.unit_over(figure["layout"], "yaxis") == "Percent"


def test_a_label_takes_the_place_of_the_name(tmp_path):
    chart = CHART.replace('y = ["dgs10", "two"]', 'y.dgs10 = { label = "10-year" }\ny.short = { column = "dgs2" }')
    figure = _draw(_project(tmp_path, chart))
    assert [(t["name"], t["meta"]["series"]) for t in figure["data"]] == [("10-year", "dgs10"), ("2-year Treasury yield", "short")]


def test_a_gap_stays_a_gap(tmp_path):
    days = [date(2026, 1, day) for day in range(1, 20)]
    frame = {"date": days, "dgs10": [1.0] * 19, "dgs2": [None, 1.0, 2.0, *[None] * 11, 3.0, *[None] * 4]}
    _, line, dots = _draw(_project(tmp_path, **frame))["data"]
    assert (line["x"][0], line["y"]) == ("2026-01-02", [1.0, 2.0, None, 3.0])
    assert (dots["x"], dots["y"], dots["meta"]) == (["2026-01-15"], [3.0], {"dots_of": "two"})  # no line passes through it: a dot, or nobody sees it


def test_a_monthly_series_in_a_daily_frame_is_a_line_and_not_nothing(tmp_path):
    frame = {"date": [date(2026, 1, day) for day in range(1, 8)], "dgs10": [1.0] * 7, "dgs2": [1.0, None, None, 2.0, None, None, 3.0]}
    figure = _draw(_project(tmp_path, **frame))
    assert figure["data"][1]["y"] == [1.0, 2.0, 3.0]
    assert figure["data"][1]["x"] == ["2026-01-01", "2026-01-04", "2026-01-07"]


LONG_AGO = [datetime(2019, 12, 30, 23) + timedelta(hours=7 * at) for at in range(60)]


@pytest.mark.parametrize(
    "column",
    [
        pl.Series([f"{one.year}-{one.month}-{one.day}" for one in LONG_AGO[::4]]),
        pl.Series([f"{one.year}-{one.month}-{one.day}" for one in LONG_AGO[::4]], dtype=pl.Categorical),
        pl.Series([f"{one.year}-{one.month}-{one.day}" for one in LONG_AGO[::4]], dtype=pl.Enum([f"{one.year}-{one.month}-{one.day}" for one in LONG_AGO[::4]][::-1])),
        pl.Series([f"{one.date()} {one.hour}:30:00" for one in LONG_AGO]),
        pl.Series([one.isoformat() for one in LONG_AGO]),
        pl.Series([one.date() for one in LONG_AGO[::4]]),
        pl.Series(LONG_AGO),
        pl.Series(LONG_AGO).dt.replace_time_zone("UTC").dt.convert_time_zone("America/New_York"),
        pl.Series(range(-5, 15)),
        pl.Series([at / 10 for at in range(-5, 15)]),
        pl.Series([at / 10 for at in range(-5, 15)], dtype=pl.Float32),
    ],
    ids=["text", "categorical", "enum", "text of times", "ISO times", "dates", "datetimes", "New York", "whole numbers", "numbers", "32 bits"],
)
@pytest.mark.parametrize("kind", ["line", "bar"])
def test_whatever_type_its_places_have_a_line_goes_from_the_first_to_the_last(column, kind):
    """Text was sorted as text: of 2020-1-9 and 2020-1-10 the line ran back and forth, and the page ended at a day in the middle."""
    rows = pl.DataFrame({"at": column, "a": [float(one) for one in range(len(column))]}).sample(fraction=1, shuffle=True, seed=4)
    html, pdf = textcharts.paths_of("c")
    figure = textcharts.make_figure("c", {"name": "C", "data": "dataframe/d", "x": "at", "y": ["a"], "type": kind, "path": html, "preview_path": pdf}, rows, {})
    (trace,) = figure["data"]
    assert figure["layout"]["xaxis"]["type"] != "category" and len(set(trace["x"])) == len(column)
    assert trace["y"] == [float(one) for one in range(len(column))] and trace["x"] == sorted(trace["x"])


def test_rows_are_put_in_order_and_a_32_bit_number_has_no_noise(tmp_path):
    folder = _project(tmp_path)
    pl.DataFrame({"date": DATES[::-1], "dgs10": [4.18, 4.12, 4.1], "dgs2": [1, 2, 3]}, schema_overrides={"dgs10": pl.Float32}).write_parquet(folder / "_data/yields.parquet")
    figure = _draw(folder)
    assert figure["data"][0]["x"] == [str(one) for one in DATES]
    assert figure["data"][0]["y"] == [4.1, 4.12, 4.18]


@pytest.mark.parametrize(
    ("column", "first"),
    [
        ([datetime(2026, 1, 1), datetime(2026, 1, 2), datetime(2026, 1, 3)], "2026-01-01"),
        ([datetime(2026, 1, 1, 9, 30), datetime(2026, 1, 2), datetime(2026, 1, 3)], "2026-01-01T09:30:00"),
        (["2026-01-01", "2026-01-02", "2026-01-03"], "2026-01-01"),
        ([2019, 2020, 2021], 2019),
        ([0.25, 0.5, 1.0], 0.25),
    ],
)
def test_the_axis_is_dates_or_numbers(tmp_path, column, first):
    folder = _project(tmp_path, date=column)
    assert _draw(folder)["data"][0]["x"][0] == first
    assert charts.get(f"chart/yields#dgs10/{str(first).replace(':', '-')}", project_dir=folder).value == 4.1


@pytest.mark.parametrize(
    ("columns", "said"),
    [
        ({"date": [DATES[0], DATES[0], DATES[2]]}, "more than one row where date is 2026-12-28"),
        ({"date": ["a", "b", "c"]}, "'date' of dataframe/treasury_yields is text"),
        ({"dgs10": ["a", "b", "c"]}, "a line is drawn of numbers"),
        ({"dgs10": [1.0, float("inf"), 2.0]}, "is infinite where date is 2026-12-29"),
        ({"dgs10": [None, None, None]}, "a line is drawn of numbers"),
        ({"date": [1.0, float("nan"), 2.0]}, "'date' of dataframe/treasury_yields is not a number (NaN) in one of its rows"),
        ({"date": [1.0, float("inf"), 2.0]}, "'date' of dataframe/treasury_yields is infinite in one of its rows"),
    ],
)
def test_data_that_cannot_be_drawn_is_said_by_the_charts_name(tmp_path, columns, said):
    message = _refused(_project(tmp_path, **columns))
    assert message.startswith("chart/yields is not drawn: ")
    assert said in message


def test_a_column_that_is_not_there_is_named_with_the_one_meant(tmp_path):
    assert "has no column 'dgs01'. Did you mean 'dgs10'?" in _refused(_project(tmp_path, CHART.replace('"dgs10"', '"dgs01"')))


def test_lines_of_two_units_are_not_put_on_one_axis(tmp_path):
    head = HEAD.replace('name = "2-year Treasury yield", unit = "pct"', 'name = "2-year", unit = "bps"')
    assert "'dgs10' is in pct and 'two' in bps, and one axis has one unit. Draw one of them by the axis on the right, y2 = [\"two\"]" in _refused(_project(tmp_path, head=head))


def test_a_line_with_no_unit_is_not_drawn_on_the_axis_of_another(tmp_path):
    head = HEAD.replace('name = "2-year Treasury yield", unit = "pct"', 'name = "2-year"')
    assert 'If it is in pct too, say so where the dataframe is declared: add unit = "pct" to series.two' in _refused(_project(tmp_path, head=head))


def test_an_hour_that_comes_twice_is_to_be_written_in_utc(tmp_path):
    from datetime import timezone

    hours = pl.Series([datetime(2026, 11, 1, hour, 30, tzinfo=timezone.utc) for hour in (5, 6, 7)]).dt.convert_time_zone("America/New_York")
    assert "write the column in UTC" in _refused(_project(tmp_path, date=hours))


def test_a_name_that_begins_with_an_underscore_is_in_the_legend_of_the_pdf(tmp_path, monkeypatch):
    from matplotlib.figure import Figure

    named = []
    monkeypatch.setattr(Figure, "legend", lambda self, lines, names, **more: named.append((len(lines), names)))
    _draw(_project(tmp_path, CHART.replace('y = ["dgs10", "two"]', 'y.dgs10 = { label = "_ten" }\ny.two = { label = "2" }')))
    assert named == [(2, ["_ten", "2"])]


def test_data_not_built_yet_is_said_so(tmp_path):
    folder = _project(tmp_path)
    (folder / "_data/yields.parquet").unlink()
    assert "chart/yields is not drawn: " in _refused(folder)


def test_drawn_again_from_the_same_data_the_files_are_the_same_and_left_alone(tmp_path):
    folder = _project(tmp_path)
    (first,) = textcharts.draw(folder)
    assert [path.name for path in first.written] == ["yields.html", "yields.pdf"]
    kept = {path: path.read_bytes() for path in first.written}
    assert textcharts.draw(folder)[0].written == []
    for path in kept:
        path.unlink()
    textcharts.draw(folder)
    assert {path: path.read_bytes() for path in kept} == kept


def test_the_pdf_has_its_fonts_in_it_and_no_time(tmp_path):
    textcharts.draw(_project(tmp_path))
    pdf = (tmp_path / "_output/charts/yields.pdf").read_bytes()
    assert b"/FontFile2" in pdf and b"/Type3" not in pdf
    assert b"CreationDate" not in pdf


@pytest.mark.parametrize(
    ("unit", "words"),
    [("pct", "Percent"), ("bps", "Basis points"), ("USD:B", "Billions of USD"), ("USD", "USD"), ("pct/yr", "Percent per year"), ("index", "Index"), ("ratio", "Ratio"), ("ROE", "ROE"), (None, ""), ("count", "Number")],
)
def test_a_unit_is_written_in_words_on_the_axis(unit, words):
    assert textcharts.unit_words(unit) == words


# --- points ----------------------------------------------------------------------------------


def test_a_point_is_read_by_its_address(tmp_path):
    folder = _project(tmp_path)
    textcharts.draw(folder)
    point = charts.get("chart/yields#dgs10/2026-12-31", project_dir=folder)
    assert (point.value, point.unit) == (4.18, "pct")
    assert charts.get("chart/yields#dgs10/2026-12-31", as_unit="bps", project_dir=folder) == pytest.approx(418)
    assert list(charts.load("chart/yields", project_dir=folder)["two"].values) == ["2026-12-28", "2026-12-31"]


def test_a_number_has_the_address_that_a_browser_gives_it(tmp_path):
    folder = _project(tmp_path, date=[1.0, 1e-5, 0.1 + 0.2])
    textcharts.draw(folder)
    assert sorted(charts.load("chart/yields", project_dir=folder)["dgs10"].values) == ["0.00001", "0.3", "1"]
    assert charts.get("chart/yields#dgs10/1", project_dir=folder) == charts.get("chart/yields#dgs10/1.0", project_dir=folder)
    assert [textcharts.as_address(at) for at in (1e-7, 1.5e-7, 1e21, -0.0, 250.0, 2020)] == ["1e-7", "1.5e-7", "1e21", "0", "250", "2020"]


@pytest.mark.parametrize(
    ("part", "said"),
    [
        ("dgs10/2026-12-30", "no point at 2026-12-30. The nearest are 2026-12-29 and 2026-12-31."),
        ("two/2026-12-29", "The nearest are 2026-12-28 and 2026-12-31."),  # a gap has no value to cite
        ("dgs10/2027-01-05", "The nearest is 2026-12-31."),
        ("dgs1/2026-12-31", "has no line 'dgs1'. Did you mean 'dgs10'?"),
        ("dgs10", "a point also has its place along the axis, such as #dgs10/2026-12-31"),
        ("dgs10/2026-12-31/x", "more than a line and a place along the axis"),
    ],
)
def test_an_address_that_is_no_point_says_which_is(tmp_path, part, said):
    folder = _project(tmp_path)
    textcharts.draw(folder)
    with pytest.raises(KeyError) as error:
        charts.get(f"chart/yields#{part}", project_dir=folder)
    assert said in error.value.args[0]


def test_a_chart_not_drawn_yet_and_one_a_script_drew_say_so(tmp_path):
    folder = _project(tmp_path, CHART + '\n[charts.scripted]\nname = "S"\npath = "./s.html"\ndepends_on = []\ndocs = "S."\n')
    with pytest.raises(FileNotFoundError, match="is not drawn yet"):
        charts.get("chart/yields#dgs10/2026-12-31", project_dir=folder)
    (folder / "s.html").write_text("<script>Plotly.newPlot('a', [{\"x\": [1], \"y\": [2]}], {})</script>", encoding="utf-8")
    with pytest.raises(TypeError, match="drawn by a script"):
        charts.load("chart/scripted", project_dir=folder)


def test_a_point_is_not_a_path(tmp_path):
    from chartbook import assets

    with pytest.raises(UnsupportedReferenceError, match=r"chartbook\.charts\.get"):
        assets.path("chart/yields#dgs10/2026-12-31", project_dir=_project(tmp_path))


def test_a_figure_from_a_store_is_read_whatever_is_in_it():
    for layout in ({}, {"meta": 3}, {"meta": {"chartbook": "text"}}):
        for trace in ({}, {"meta": {"series": 3}}, {"meta": {"series": "a"}, "x": 3, "y": [1]}):
            assert textcharts.points({"data": [trace], "layout": layout}) == {}


# --- numbers in the text and in the paper are held to the chart -----------------------------


def _problems(folder: Path) -> list[str]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return [f"{one.field}: {one.message}" for one in run_checks(load_manifest(folder), folder, allow_untracked=True)]


def test_a_number_in_a_write_up_is_checked_against_the_point(tmp_path):
    right = CHART.replace('docs = "Yields."', 'docs = "It was [4.18%](cb:chart/yields#dgs10/2026-12-31)."')
    folder = _project(tmp_path, right)
    textcharts.draw(folder)
    assert _problems(folder) == []
    _project(tmp_path, right.replace("4.18", "4.28"))
    (said,) = _problems(folder)
    assert "the text says '4.28%', the data says '4.18%'" in said
    _project(tmp_path, right.replace("2026-12-31)", "2026-12-30)"))
    (said,) = _problems(folder)
    assert "no point at 2026-12-30" in said


def test_a_claim_cites_a_point_of_the_chart(tmp_path):
    claim = '\n[claims.high]\nbody = "Yields ended the year at [4.18%](cb:chart/yields#dgs10/2026-12-31)."\ndepends_on = ["chart/yields"]\n'
    folder = _project(tmp_path, CHART + claim)
    textcharts.draw(folder)
    assert _problems(folder) == []
    _project(tmp_path, CHART + claim, dgs10=[4.1, 4.12, 4.25])  # the data are revised, and the chart drawn again
    textcharts.draw(folder)
    (said,) = _problems(folder)
    assert "the data says '4.25%'" in said


def test_a_chart_drawn_of_other_data_fails_the_check_and_passes_no_old_number(tmp_path):
    chart = CHART.replace('docs = "Yields."', 'docs = "It was [4.18%](cb:chart/yields#dgs10/2026-12-31)."')
    folder = _project(tmp_path, chart)
    textcharts.draw(folder)
    _project(tmp_path, chart, dgs10=[4.1, 4.12, 4.55])  # revised, and nothing drawn since
    said = "\n".join(_problems(folder))
    assert "the text says '4.18%', the data says '4.55%'" in said
    assert "its data have changed since it was drawn.\nTo draw it again:\n  chartbook charts draw yields" in said
    (folder / "paper/main.tex").write_text("\\cbcheck{4.18}{chart/yields\\#dgs10/2026-12-31}", encoding="utf-8")
    checked = CliRunner().invoke(main, ["claims", "check-tex", "--project-dir", str(folder)])
    assert checked.exit_code == 1 and "4.55" in checked.output
    _project(tmp_path, chart, date=[DATES[0], DATES[0], DATES[2]])
    assert "it cannot be drawn: dataframe/treasury_yields has more than one row" in "\n".join(_problems(folder))


def test_a_chart_whose_entry_changed_fails_the_check_until_it_is_drawn(tmp_path):
    folder = _project(tmp_path)
    textcharts.draw(folder)
    _project(tmp_path, CHART.replace("Treasury yields & more", "Yields"))
    (said,) = _problems(folder)
    assert "what chartbook.toml says of it has changed since it was drawn" in said
    textcharts.draw(folder)
    assert _problems(folder) == []
    (folder / "_data/yields.parquet").rename(folder / "away.parquet")  # with no data here, nothing can be said of it
    assert textcharts.not_as_drawn(folder, load_manifest(folder)) == {}


def test_the_papers_citations_and_macros_are_checked(tmp_path):
    folder = _project(tmp_path)
    textcharts.draw(folder)
    paper = folder / "paper" / "main.tex"
    paper.write_text(
        "\\cbcheck{4.18}{chart/yields#dgs10/2026-12-31} \\cbval{chart/yields}{dgs10/2026-12-28}\n\\cbfigure{yields}\\cbnotes{yields}\n", encoding="utf-8"
    )
    assert _problems(folder) == []
    paper.write_text(
        "\\cbcheck{4.81}{chart/yields#dgs10/2026-12-31}\n\\cbval{chart/yields}{dgs10/2026-12-30}\n\\cbfigure{yeilds}\n\\cbnotes{yeilds}\n", encoding="utf-8"
    )
    said = "\n".join(_problems(folder))
    assert "the text says '4.81', the data says '4.18'" in said
    assert "has no value at 'dgs10/2026-12-30'" in said
    assert said.count("declares no chart named 'yeilds'; did you mean 'yields'?") == 2


# --- the line of sources ---------------------------------------------------------------------


def _line(folder: Path) -> str:
    return sources_line("chart", "yields", load_manifest(folder), folder)


def test_the_sources_are_sorted_once_each_with_the_projects_ending_last(tmp_path):
    head = HEAD.replace('sources = ["FRED"]', 'sources = ["FRED", "bloomberg", "He, Kelly, and Manela (2017)", "FRED"]')
    assert _line(_project(tmp_path, head=head)) == "Sources: bloomberg, FRED, He, Kelly, and Manela (2017), Authors' analysis"


def test_one_source_is_sources_too(tmp_path):
    assert _line(_project(tmp_path, head=HEAD.replace("sources_last = \"Authors' analysis\"\n", ""))) == "Sources: FRED"


def test_a_chart_may_write_the_whole_line(tmp_path):
    assert _line(_project(tmp_path, CHART + 'sources_line = "Source: Refinitiv Datastream"\n')) == "Source: Refinitiv Datastream"


def test_a_dataframe_with_no_source_is_followed_back_to_those_it_is_made_from(tmp_path):
    raw = '\n[dataframes.raw]\npath = "./_data/raw.parquet"\nsources = ["CRSP"]\ndocs = "Raw."\n'
    head = HEAD.replace('sources = ["FRED"]', 'depends_on = ["dataframe/raw"]')
    assert _line(_project(tmp_path, CHART + raw, head)) == "Sources: CRSP, Authors' analysis"


def test_the_sources_of_what_it_is_made_from_are_named_too(tmp_path):
    raw = '\n[dataframes.raw]\npath = "./_data/raw.parquet"\nsources = ["CRSP"]\ndocs = "Raw."\n'
    head = HEAD.replace('sources = ["FRED"]', 'sources = ["FRED"]\ndepends_on = ["dataframe/raw"]')
    assert _line(_project(tmp_path, CHART + raw, head)) == "Sources: CRSP, FRED, Authors' analysis"


def test_the_authors_own_data_have_the_ending_alone(tmp_path):
    assert _line(_project(tmp_path, head=HEAD.replace('["FRED"]', '["Authors\' analysis"]'))) == "Sources: Authors' analysis"


def test_a_chart_with_no_source_has_no_line_and_the_check_says_so(tmp_path):
    folder = _project(tmp_path, head=HEAD.replace('sources = ["FRED"]\n', ""))
    assert _line(folder) is None
    textcharts.draw(folder)
    with pytest.warns(UserWarning, match="nothing says where its data are from"):
        run_checks(load_manifest(folder), folder, allow_untracked=True)


# --- the default policy ----------------------------------------------------------------------


def test_a_chart_names_its_dataframes_unless_a_policy_says_otherwise(tmp_path):
    scripted = '\n[charts.scripted]\nname = "S"\npath = "./s.html"\ndocs = "S."\n'
    (tmp_path / "s.html").write_text("<p></p>", encoding="utf-8")
    folder = _project(tmp_path, scripted)
    (said,) = _problems(folder)
    assert said.startswith("depends_on: a chart names the dataframes it is drawn from")
    _project(tmp_path, scripted + "depends_on = []\n")  # drawn from no data, and says so
    assert _problems(folder) == []
    _project(tmp_path, scripted + "\n[policy.required]\ncharts = []\n")
    assert _problems(folder) == []


# --- the paper -------------------------------------------------------------------------------


def test_the_export_draws_the_charts_and_holds_only_the_points_cited(tmp_path):
    folder = _project(tmp_path)
    (folder / "paper/main.tex").write_text("\\cbval{chart/yields}{dgs10/2026-12-31}\\cbcheck{3.5}{chart/yields\\#two/2026-12-28}\n", encoding="utf-8")
    report = export_tex(folder, folder / "paper/values.tex")
    assert (report.values, report.exhibits, report.warnings) == (2, 1, [])
    assert (folder / "_output/charts/yields.pdf").is_file()
    text = (folder / "paper/values.tex").read_text(encoding="utf-8")
    assert "{dgs10/2026-12-31}\\endcsname{4.18}" in text
    assert "2026-12-29" not in text
    assert "\\caption{Treasury yields \\& more}\\label{fig:yields}" in text
    assert "\\includegraphics[width=\\linewidth]{../_output/charts/yields.pdf}\\else\\includegraphics[#1]{../_output/charts/yields.pdf}\\fi" in text
    assert "Note: Daily, 100\\% constant maturity.\\par Sources: FRED, Authors' analysis\\par" in text


def test_a_chart_whose_data_are_not_built_is_said_and_the_rest_exported(tmp_path):
    folder = _project(tmp_path)
    (folder / "_data/yields.parquet").unlink()
    report = export_tex(folder, folder / "paper/values.tex")
    assert any("chart/yields is not drawn" in one for one in report.warnings)
    assert report.exhibits == 0 and "includegraphics" not in _definitions(folder)


def _definitions(folder: Path) -> str:
    return (folder / "paper/values.tex").read_text(encoding="utf-8").split("\\newif")[0].partition("\\catcode64=11")[2]


def test_a_chart_that_cannot_be_drawn_any_more_is_left_out_of_the_paper(tmp_path):
    folder = _project(tmp_path)
    (folder / "paper/main.tex").write_text("\\cbval{chart/yields}{dgs10/2026-12-31}", encoding="utf-8")
    textcharts.draw(folder)
    _project(tmp_path, date=[DATES[0], DATES[0], DATES[2]])
    (folder / "paper/main.tex").write_text("\\cbval{chart/yields}{dgs10/2026-12-31}", encoding="utf-8")
    report = export_tex(folder, folder / "paper/values.tex")
    assert len(report.warnings) == 1 and "more than one row" in report.warnings[0]
    assert (report.values, report.exhibits) == (0, 0) and "4.18" not in _definitions(folder)


def test_a_drawn_chart_whose_data_are_not_here_is_taken_as_it_is(tmp_path):
    folder = _project(tmp_path)
    textcharts.draw(folder)
    (folder / "_data/yields.parquet").unlink()
    report = export_tex(folder, folder / "paper/values.tex")
    assert report.exhibits == 1 and "exported as it was drawn before" in report.warnings[0]


def test_a_note_that_changed_after_the_export_is_said(tmp_path):
    from chartbook import claims

    folder = _project(tmp_path)
    paper = folder / "paper/main.tex"
    paper.write_text("\\input{values}\\cbfigure{yields}\\cbnotes{yields}", encoding="utf-8")
    export_tex(folder, folder / "paper/values.tex")

    def old():
        stale = []
        assert claims.check_tex_macros([paper], folder, load_manifest(folder), stale=stale) == []
        return [one.written.split('{')[0] for one in stale]

    assert old() == []
    toml = folder / "chartbook.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('["FRED"]', '["Bloomberg"]'), encoding="utf-8", newline="\n")
    assert old() == ["\\cbfigure", "\\cbnotes"]


def test_the_text_of_a_caption_is_what_is_printed(tmp_path):
    from chartbook.export_tex import _latex_text

    assert _latex_text('P<0.05 | "q" ≥ β') == "P\\textless{}0.05 \\textbar{} ``q\'\' \\ensuremath{\\geq} \\ensuremath{\\beta}"


@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="needs pdflatex")
def test_a_paper_compiles_with_the_whole_figure(tmp_path):
    folder = _project(tmp_path)
    (folder / "paper/main.tex").write_text(
        "\\documentclass{article}\\usepackage{graphicx}\n\\input{values}\n\\begin{document}\n"
        "Figure~\\ref{fig:yields}: \\cbval{chart/yields}{dgs10/2026-12-31} and \\cbcheck{4.10}{chart/yields\\#dgs10/2026-12-28}.\n"
        "\\listoffigures\n\\cbfigure{yields}\n\\begin{figure}\\caption{Mine}\\cbchart[width=3in]{yields}\\cbnotes{yields}\\end{figure}\n\\end{document}\n",
        encoding="utf-8",
    )
    assert export_tex(folder, folder / "paper/values.tex").warnings == []
    for _ in range(2):  # the second time with the list of figures, whose captions were written to a file
        run = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"], cwd=folder / "paper", capture_output=True)
        assert run.returncode == 0, run.stdout.decode(errors="replace")[-2000:]
    log = (folder / "paper/main.log").read_text(encoding="utf-8", errors="replace")
    assert "undefined" not in log
    assert "yields.pdf" in log


# --- the commands ----------------------------------------------------------------------------


def test_a_run_draws_what_the_build_has_just_written(tmp_path, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    folder = _project(tmp_path / "p")
    shutil.move(folder / "_data/yields.parquet", tmp_path / "made.parquet")
    (folder / "make.py").write_text(
        f"import shutil; shutil.copy({str(tmp_path / 'made.parquet')!r}, '_data/yields.parquet')\n", encoding="utf-8", newline="\n"
    )
    toml = folder / "chartbook.toml"
    toml.write_text('[scripts]\nbuild = "python make.py"\n\n' + toml.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    done = CliRunner().invoke(main, ["run", "--project-dir", str(folder)])
    assert done.exit_code == 0, done.output
    assert charts.get("chart/yields#dgs10/2026-12-31", project_dir=folder).value == 4.18
    toml.write_text(toml.read_text(encoding="utf-8").replace('"two"]', '"three"]'), encoding="utf-8", newline="\n")
    done = CliRunner().invoke(main, ["run", "--project-dir", str(folder)])
    assert done.exit_code == 1
    assert "chart/yields is not drawn: dataframe/treasury_yields has no column 'three'" in " ".join(done.output.split())


@pytest.mark.parametrize("writer, theme", [("react", "mono"), ("sphinx", "classic")])
def test_a_site_built_inside_the_projects_own_build_has_its_charts(tmp_path, monkeypatch, writer, theme):
    """As the template's is: `chartbook run` draws only after the build, and the site is built in it."""
    _project(tmp_path)
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", writer)
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", theme)
    monkeypatch.chdir(tmp_path)
    done = CliRunner().invoke(main, ["docs", "build"])
    assert done.exit_code == 0, done.output
    assert (tmp_path / "_output/charts/yields.html").is_file() and (tmp_path / "_output/charts/yields.pdf").is_file()
    # And a chart drawn of older data is drawn of these before the site shows it
    _project(tmp_path, dgs10=[4.1, 4.12, 4.99])
    done = CliRunner().invoke(main, ["docs", "build"])
    assert done.exit_code == 0, done.output
    assert charts.get("chart/yields#dgs10/2026-12-31", project_dir=tmp_path).value == 4.99


def test_a_site_says_which_chart_cannot_be_drawn(tmp_path, monkeypatch):
    _project(tmp_path, chart=CHART.replace('"two"', '"dgs3"'))
    monkeypatch.chdir(tmp_path)
    done = CliRunner().invoke(main, ["docs", "build"])
    assert done.exit_code == 1 and "chart/yields is not drawn" in done.output and "dgs3" in done.output


def test_a_project_of_charts_alone_needs_no_build_script(tmp_path, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    folder = _project(tmp_path / "p")
    done = CliRunner().invoke(main, ["run", "--project-dir", str(folder)])
    assert done.exit_code == 0, done.output
    assert (folder / "_output/charts/yields.pdf").is_file()


# --- formulas, a second axis, and bars ---------------------------------------------------------


def _with(lines: str) -> str:
    return CHART.replace('y = ["dgs10", "two"]', lines)


def test_a_formula_is_computed_without_the_noise_of_the_arithmetic_and_cited_as_any_line(tmp_path):
    folder = _project(tmp_path, _with('y.slope = "dgs10 - two"').replace('docs = "Yields."', 'docs = "It was [0.66 pp](cb:chart/yields#slope/2026-12-31)."'))
    (line,) = _draw(folder)["data"]
    assert (line["x"], line["y"]) == (["2026-12-28", "2026-12-31"], [0.6, 0.66])  # none where one of the two has none
    assert (line["name"], line["meta"]) == ("slope", {"series": "slope", "unit": "pp"})
    assert _problems(folder) == []
    (folder / "chartbook.toml").write_text((folder / "chartbook.toml").read_text(encoding="utf-8").replace("0.66 pp", "0.67 pp"), encoding="utf-8", newline="\n")
    assert any("the text says '0.67 pp', the data says '0.66 pp'" in one for one in _problems(folder))


@pytest.mark.parametrize(
    ("formula", "numbers"),
    [("dgs10 - dgs2", 3.0), ("(dgs10 + dgs2) / 2", 2.5), ("-dgs2 + 2 * dgs10", 7.0), ("dgs10 / dgs2 / 2", 2.0), ("dgs10 - (dgs2 - 1)", 4.0), ("1e1 * dgs2", 10.0), ("+dgs2", 1.0)],
)
def test_a_formula_is_read_as_it_is_in_arithmetic(tmp_path, formula, numbers):
    bare = HEAD.replace(', unit = "pct"', "")
    figure = _draw(_project(tmp_path, _with(f'y.it = "{formula}"'), bare, dgs10=[4, 4, 4], dgs2=[1, 1, 1]))
    assert figure["data"][0]["y"] == [numbers] * 3


@pytest.mark.parametrize(
    ("formula", "of", "unit"),
    [
        ("a - b", "pct pct", "pp"), ("a + b", "pct pct", "pct"), ("a - b + b", "pct pct", "pct"), ("a - (b - b)", "pct pct", "pct"), ("a + b", "pct pp", "pct"),
        ("a + b", "pp pp", "pp"), ("-(a - b)", "pct pct", "pp"), ("a - 2", "pct pct", "pp"), ("a - b", "pct/yr pct/yr", "pp/yr"), ("a - b", "USD:B USD:B", "USD:B"),
        ("a * 100", "pct pct", "?"), ("a / b", "USD:B USD:B", "?"), ("100 * (a - b) + b", "pct pct", "?"), ("a * b", "- -", None), ("a - b", "pct -", "?"), ("2 * 3 * a", "- -", None),
    ],
)
def test_what_a_formula_is_in_follows_from_its_series_or_is_asked_for(formula, of, unit):
    stored = dict(zip("ab", (None if one == "-" else one for one in of.split())))
    assert formulas.unit_of(formulas.parse(formula), stored) == unit


@pytest.mark.parametrize(
    ("formula", "unit"),
    [
        ("100 - a", "pct"), ("100 - a - b", "pct"), ("1e2 - (a + b)", "pct"), ("a - b - 2", "pp"), ("a - b + 1", "pp"), ("a - 2", "pp"), ("a + 2", "pct"),
        ("-a", "pct"), ("-(a - b)", "pp"), ("b - a", "pp"), ("a - b - c", formulas.UNKNOWN), ("(a - b) - (b - c)", "pp"),
    ],
)
def test_a_number_in_a_formula_is_no_series_of_its_own(formula, unit):
    """100 less the unemployment rate is a share, and not points."""
    assert formulas.unit_of(formulas.parse(formula), dict.fromkeys("abc", "pct")) == unit


@pytest.mark.parametrize(
    ("line", "columns", "said"),
    [
        ('y.it = "dgs10 - #dgs2"', {}, "'#' is not read"),
        ('y.it = "dgs10 - class"', {"class": [1, 2, 3]}, 'series.s_class = { column = "class" }'),
        ('y.it = { formula = "dgs10 / dgs2", unit = "decimal" }', {"dgs10": [0, 1, 1], "dgs2": [0, 1, 1]}, "divides by zero where date is 2026-12-28"),
        ('y.it = "big - dgs2"', {"big": [2**60 + 1] * 3, "dgs2": [2**60] * 3}, "big has whole numbers above 2^53"),
    ],
)
def test_a_formula_that_would_be_read_otherwise_than_it_is_written_is_refused(tmp_path, line, columns, said):
    assert said in _refused(_project(tmp_path, _with(line), HEAD.replace(', unit = "pct"', ""), **columns))


def test_a_series_is_named_as_it_is_typed(tmp_path):
    """Python reads the micro sign as the Greek letter that looks like it."""
    assert _draw(_project(tmp_path, _with('y.it = "2 * \u00b5"'), **{"\u00b5": [1, 2, 3]}))["data"][0]["y"] == [2, 4, 6]


def test_two_units_are_not_added(tmp_path):
    with pytest.raises(formulas.FormulaError, match="subtracts numbers in two units, pct and bps"):
        formulas.unit_of(formulas.parse("a - b"), {"a": "pct", "b": "bps"})
    said = _refused(_project(tmp_path, _with('y.it = "dgs10 + two"'), HEAD.replace('yield", unit = "pct" }\nseries.two', 'yield", unit = "bps" }\nseries.two')))
    assert "chart/yields is not drawn: y.it" in said and "two units, bps and pct" in said


def test_a_unit_that_does_not_follow_is_asked_for_and_one_that_is_wrong_refused(tmp_path):
    said = _refused(_project(tmp_path, _with('y.it = "100 * (dgs10 - two)"')))
    assert 'Say it: y.it = { formula = "100 * (dgs10 - two)", unit = "bps" }' in said
    figure = _draw(_project(tmp_path, _with('y.it = { formula = "100 * (dgs10 - two)", unit = "bps", label = "Slope" }')))
    assert (figure["data"][0]["y"], figure["data"][0]["name"], textcharts.unit_over(figure["layout"], "yaxis")) == ([60, 66], "Slope", "Basis points")
    assert "is in pp, and the chart says bps" in _refused(_project(tmp_path, _with('y.it = { formula = "dgs10 - two", unit = "bps" }')))
    assert _draw(_project(tmp_path, _with('y.it = { formula = "dgs10 - two", unit = "pct" }')))["data"][0]["meta"]["unit"] == "pct"


def test_a_difference_stands_beside_the_rates_it_is_of(tmp_path):
    figure = _draw(_project(tmp_path, _with('y.slope = "dgs10 - two"\ny.dgs10 = {}')))
    assert [t["meta"]["unit"] for t in figure["data"]] == ["pp", "pct"]
    assert textcharts.unit_over(figure["layout"], "yaxis") == "Percent"


@pytest.mark.parametrize(
    ("formula", "a", "b", "why"),
    [
        ("a * b", 1e200, 1e200, "'it', a * b, of dataframe/d is too large to be a number where k is 2"), ("a / b", 1e200, 1e-200, "is too large to be a number where k is 2"), ("a / (b - 2) * 1e300", 1e200, 1.0, "is too large to be a number"),
        ("a / b", 1.0, 0.0, "divides by zero where k is 2"), ("a / b", 0.0, 0.0, "divides by zero"), ("1 / (a - b)", 3.0, 3.0, "divides by zero"), ("a * (1 / b)", 0.0, 0.0, "divides by zero"),
        ("a - b", math.inf, 1.0, "'a' of dataframe/d is infinite where k is 2"), ("a / b", math.inf, 2.0, "'a' of dataframe/d is infinite"), ("a / b", 1.0, -math.inf, "'b' of dataframe/d is infinite"),
    ],
)
def test_what_has_no_number_says_which_of_three_reasons_it_has(formula, a, b, why):
    """A product that is too large and an infinite column were both said to divide by zero, where nothing is divided."""
    html, pdf = textcharts.paths_of("c")
    entry = {"data": "dataframe/d", "x": "k", "y": {"it": {"formula": formula, "unit": "of my own"}}, "path": html, "preview_path": pdf}
    with pytest.raises(textcharts.TextChartError) as error:
        textcharts.make_figure("c", entry, pl.DataFrame({"k": [1, 2, 3], "a": [1.0, a, 1.0], "b": [5.0, b, 5.0]}), {})
    assert why in str(error.value) and "Leave that row empty in the script that writes the dataframe." in str(error.value)


def test_a_formula_that_cannot_be_drawn_says_why(tmp_path):
    assert "has no column 'dsg2'. Did you mean 'dgs2'?" in _refused(_project(tmp_path, _with('y.it = "dgs10 - dsg2"')))
    assert "'it', dgs10 / two, of dataframe/treasury_yields divides by zero where date is 2026-12-28" in _refused(_project(tmp_path, _with('y.it = { formula = "dgs10 / two", unit = "decimal" }'), dgs2=[0.0, 1.0, 1.0]))
    said = _refused(_project(tmp_path, _with('y.it = "dgs10 - two"'), dgs10=[1.0, None, 1.0], dgs2=[None, 1.0, None]))
    assert "No row has all of its series" in said
    said = _refused(_project(tmp_path, _with('y.it = "a-b"'), **{"a-b": [1, 2, 3]}))
    assert 'is read as a formula. Write y.it = { column = "a-b" }' in said


def test_a_second_axis_has_a_unit_of_its_own_and_its_lines_say_that_they_are_read_there(tmp_path):
    folder = _project(tmp_path, _with('y = ["dgs10"]\ny2.slope = { formula = "100 * (dgs10 - two)", unit = "bps", label = "Slope" }'))
    figure = _draw(folder)
    assert [(t["name"], t.get("yaxis")) for t in figure["data"]] == [("10-year Treasury yield", None), ("Slope (right axis)", "y2")]
    assert [textcharts.unit_over(figure["layout"], axis) for axis in ("yaxis", "yaxis2")] == ["Percent", "Basis points"]
    assert figure["layout"]["yaxis2"]["tickmode"] == "auto"  # round numbers, not those beside the left axis' ticks
    assert charts.get("chart/yields#slope/2026-12-31", project_dir=folder).value == 66
    both = _refused(_project(tmp_path, _with('y = ["dgs10"]\ny2.a = { formula = "100 * dgs10", unit = "bps" }\ny2.two = {}')))
    assert "one axis has one unit. Make two charts" in both


def test_moving_a_line_to_the_other_axis_makes_the_drawn_chart_out_of_date(tmp_path):
    folder = _project(tmp_path)
    _draw(folder)
    _project(tmp_path, _with('y = ["dgs10"]\ny2 = ["two"]'))
    assert any("has changed since it was drawn" in one for one in _problems(folder))


def test_bars_over_dates_with_a_line_by_the_axis_on_the_right(tmp_path):
    figure = _draw(_project(tmp_path, _with('type = "bar"\ny = ["two"]\ny2 = ["dgs10"]')))
    bars, line = figure["data"]
    assert (bars["type"], bars["x"], bars["y"]) == ("bar", ["2026-12-28", "2026-12-31"], [3.5, 3.52])  # no bar where there is no value
    assert (line["type"], line["yaxis"]) == ("scatter", "y2")
    assert figure["layout"]["hovermode"] == "closest"


HOLDERS = HEAD.replace('date_col = "date"\n', "")
OVER_NAMES = CHART.replace('y = ["dgs10", "two"]', 'x = "holder"\ntype = "bar"\ny = ["dgs10", "two"]')


@pytest.mark.parametrize("dtype", [pl.String, pl.Categorical])
def test_bars_over_names_stand_in_the_order_of_the_rows_and_are_cited_by_name(tmp_path, dtype):
    names = ["Non-bank dealers", "Banks", "Foreign & other"]
    folder = _project(tmp_path, OVER_NAMES, HOLDERS, holder=pl.Series(names, dtype=dtype))
    figure = _draw(folder)
    assert figure["layout"]["xaxis"]["categoryarray"] == names and figure["layout"]["xaxis"]["type"] == "category"
    assert charts.get("chart/yields#dgs10/Foreign-other", project_dir=folder).value == 4.18
    assert charts.get("chart/yields#dgs10/Non-bank-dealers", project_dir=folder).value == 4.1
    _project(tmp_path, OVER_NAMES.replace('docs = "Yields."', 'docs = "[4.12%](cb:chart/yields#dgs10/Banks)"'), HOLDERS, holder=names)
    assert _problems(folder) == []


def test_names_that_one_address_would_be_of_are_refused(tmp_path):
    said = _refused(_project(tmp_path, OVER_NAMES, HOLDERS, holder=["A & B", "A / B", "C"]))
    assert "'A & B' and 'A / B'" in said and "have one address (#dgs10/A-B)" in said
    assert "more than one row where holder is A" in _refused(_project(tmp_path, OVER_NAMES, HOLDERS, holder=["A", "C", "A"]))
    assert 'write type = "bar"' in _refused(_project(tmp_path, OVER_NAMES.replace('type = "bar"\n', ""), HOLDERS, holder=["A", "B", "C"]))
    assert "over which there is no line" in _refused(_project(tmp_path, OVER_NAMES.replace('["dgs10", "two"]', '["dgs10"]\ny2 = ["two"]'), HOLDERS, holder=["A", "B", "C"]))


def test_a_bar_over_a_name_with_no_letter_of_an_address_is_drawn_and_has_none(tmp_path):
    folder = _project(tmp_path, OVER_NAMES, HOLDERS, holder=["日本", "中国", "Other"])
    _draw(folder)
    with pytest.raises(KeyError, match="Other"):
        charts.get("chart/yields#dgs10", project_dir=folder)
    assert charts.get("chart/yields#dgs10/Other", project_dir=folder).value == 4.18


@pytest.mark.parametrize("chart", [_with('type = "bar"\ny = ["dgs10", "two"]'), _with('type = "bar"\ny = ["two"]\ny2 = ["dgs10"]'), _with('y = ["two"]\ny2.slope = "dgs10 - two"')])
def test_the_pdf_of_each_is_drawn_and_is_the_same_bytes_again(tmp_path, chart):
    folder = _project(tmp_path, chart, dgs2=[3.5, -1.0, 3.52])
    textcharts.draw(folder)
    pdf = folder / "_output/charts/yields.pdf"
    first = pdf.read_bytes()
    pdf.unlink()
    textcharts.draw(folder)
    assert first.startswith(b"%PDF") and pdf.read_bytes() == first


def test_a_formula_is_part_of_the_method_that_is_reviewed(tmp_path):
    def defined(chart: str) -> str:
        folder = _project(tmp_path, chart)
        return hashing.definition_hashes("chart", load_manifest(folder)["charts"]["yields"], folder)[0]

    made = [defined(_with(one)) for one in ('y.it = "dgs10 - two"', 'y.it = "two - dgs10"', 'y = ["dgs10"]\ny2 = ["two"]', 'type = "bar"\ny = ["dgs10", "two"]', 'y = ["dgs10", "two"]')]
    assert len(set(made)) == len(made)


def _typed(folder: Path, *words: str, code: int = 0) -> str:
    done = CliRunner().invoke(main, [*words, "--project-dir", str(folder)])
    assert done.exit_code == code, done.output
    return done.output


def _committed(folder: Path) -> None:
    subprocess.run(["git", "add", "-A"], cwd=folder, check=True)
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "-qm", "x"], cwd=folder, check=True)


def test_another_projects_chart_is_cited_drawn_from_and_followed_when_its_data_are_revised(tmp_path, monkeypatch):
    link = "cb:acme/rates:chart/yields"
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    rates, study = _project(tmp_path / "rates"), tmp_path / "study"
    (rates / ".gitignore").write_text("_data/\n_output/\n", encoding="utf-8", newline="\n")
    study.mkdir()
    for folder in (rates, study):
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    _committed(rates)
    _typed(rates, "run")
    _committed(rates)  # the lockfile the first run wrote
    _typed(rates, "snapshot")  # no build script: what a run drew is taken, and nothing of _output has to be committed
    manifest = f'''[project]
id = "acme/study"
tex_files = ["main.tex"]
[dependencies]
"acme/rates" = {{}}
[charts.again]
name = "Again"
data = "acme/rates:dataframe/treasury_yields"
y = ["dgs10"]
docs = "See [theirs]({link}), which ended at [4.18%]({link}#dgs10/2026-12-31), as [ours](cb:chart/again)."
'''
    (study / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
    (study / "README.md").write_text("# Study\n", encoding="utf-8", newline="\n")
    (study / ".gitignore").write_text("_output/\n", encoding="utf-8", newline="\n")
    (study / "main.tex").write_text("\\cbcheck{4.18}{chart/again\\#dgs10/2026-12-31}\n", encoding="utf-8", newline="\n")
    _committed(study)
    _typed(study, "run")
    assert _problems(study) == []
    assert sources_line("chart", "again", load_manifest(study), study) == "Sources: FRED"
    (study / "chartbook.toml").write_text(manifest.replace("chart/yields)", "chart/yeilds)"), encoding="utf-8", newline="\n")
    (said,) = _problems(study)
    assert "has no chart 'yeilds'" in said and "yields" in said
    (study / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")

    _project(rates, dgs10=[4.1, 4.12, 4.55])
    (rates / "README.md").write_text("# Rates, revised\n", encoding="utf-8", newline="\n")
    _committed(rates)
    _typed(rates, "run")
    _typed(rates, "lock", "outputs", "--update")  # the revision is meant
    _committed(rates)
    _typed(rates, "snapshot")
    assert _problems(study) == []  # the pin has not moved, and nothing has changed here
    _typed(study, "lock", "inputs", "--update")
    said = "\n".join(_problems(study))
    assert said.count("4.55") == 2 and "its data have changed since it was drawn" in said


@pytest.mark.parametrize(
    ("dates", "period"),
    [
        (["2024-01-31", "2024-02-29", "2024-03-31"], "M1"), (["2023-12-31", "2024-03-31", "2024-06-30"], "M3"), (["2022-12-31", "2023-12-31", "2024-12-31"], "M12"),
        (["2024-01-31", "2024-03-29", "2024-04-30"], "M1"), (["2024-01-05", "2024-01-12", "2024-01-19"], None), (["2014-12-31", "2019-12-31", "2024-12-31"], None),
    ],
)
def test_the_bar_of_a_month_stands_over_that_month(tmp_path, dates, period):
    """One dated the last day stood over the first of the next, and June was read as July."""
    figure = _draw(_project(tmp_path, CHART + 'type = "bar"\n', date=[date.fromisoformat(one) for one in dates]))
    assert {one.get("xperiod") for one in figure["data"]} == {period} and figure["data"][0]["x"] == dates  # a point is cited by its own date
    said = {"M1": "%b %Y", "M3": "Q%q %Y", "M12": "%Y"}  # under the pointer: "2017" was said of its third quarter
    assert figure["layout"]["xaxis"]["hoverformat"] == said.get(period, "%b %-d, %Y") and figure["data"][0]["hovertemplate"] == "%{x}: %{y}"
    assert textcharts.middle_of(date(2024, 6, 30), period).month == {"M1": 6, "M3": 5, "M12": 7, None: 6}[period]


STEPS = {"%b %Y": 1, "Q%q %Y": 3, "%Y": 12}


@pytest.mark.parametrize("said", STEPS)
def test_under_the_pointer_a_month_is_a_month_and_a_computed_number_has_few_digits(said):
    """"Jan 1, 2014: 1.485895664" was said of a month, of a quotient of two numbers with three digits."""
    dates = [date(2010 + at // 12, at % 12 + 1, 1) for at in range(0, 24 * STEPS[said], STEPS[said])]
    html, pdf = textcharts.paths_of("c")

    def figure(**more) -> dict:
        frame = pl.DataFrame({"date": dates, "a": [1.0 + at for at in range(24)], "b": [123_456.789] * 24, **more}, strict=False)
        entry = {"data": "dataframe/d", "y": {"a": "a", "it": {"formula": "a / 3", "unit": "x"}}, "y2": {"large": {"formula": "1000 * b", "unit": "y"}}, "path": html, "preview_path": pdf}
        return textcharts.make_figure("c", entry, frame, {"date_col": "date", "series": {"a": {"unit": "x"}}})

    drawn = figure()
    assert drawn["layout"]["xaxis"]["hoverformat"] == said
    assert [one.get("yhoverformat") for one in drawn["data"]] == [None, ",.5~r", ",.9~r"]
    # A day beside them, or two in one month, are days
    dates = [*dates[:-1], dates[-2].replace(day=20)]
    assert figure()["layout"]["xaxis"]["hoverformat"] == "%b %-d, %Y"


def test_the_names_under_the_bars_of_a_paper_are_those_of_their_periods():
    def under(period: str, dates: list) -> list:
        return textcharts._names_of_periods(dates, period, lambda one: one >= "2024-02")[1]

    assert under("M1", ["2024-01-31", "2024-02-29", "2024-03-31"]) == ["Feb 2024", "Mar 2024"]
    assert under("M3", ["2024-03-31", "2024-06-30"]) == ["2024 Q1", "2024 Q2"]
    assert under("M12", [f"{year}-12-31" for year in range(2000, 2061)]) == ["2025", "2030", "2035", "2040", "2045", "2050", "2055", "2060"]


def test_few_whole_numbers_along_the_axis_are_each_named(tmp_path):
    head = HEAD + 'series.year = { name = "Maturity", unit = "yr" }\n'
    layout = _draw(_project(tmp_path, _with('x = "year"\ntype = "bar"\ny = ["dgs10"]'), head, year=[2, 5, 10]))["layout"]
    assert layout["xaxis"]["ticktext"] == ["2", "5", "10"] and layout["xaxis"]["title"]["text"] == "Maturity (years)"


def test_a_bar_over_a_name_that_looks_like_a_date_is_over_a_name(tmp_path):
    chart = _with('x = "who"\ntype = "bar"\ny = ["dgs10"]')
    assert _draw(_project(tmp_path, chart, who=["2026-01-01", "Total", "Other"]))["layout"]["xaxis"]["type"] == "category"


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ('x_range = ["2024"]', "`x_range` is not read. A chart is drawn whole, and a claim or a note shows a part of it"),
        ('note = "Monthly."', "What stands under a chart is its `caption`"), ('color = "red"', "have one look"), ('y3 = ["two"]', "two vertical axes"),
        ('sources = ["FRED"]', "To write the whole line yourself, use `sources_line`"), ('ylabel = "Percent"', "An axis says the unit of its series"),
    ],
)
def test_a_key_that_would_do_nothing_is_refused(tmp_path, line, said):
    _project(tmp_path, CHART + line + "\n")
    with pytest.raises(ValueError) as error:
        load_manifest(tmp_path)
    assert said in str(error.value)


def test_a_line_written_two_ways_is_explained(tmp_path):
    _project(tmp_path, CHART + 'y.slope = "dgs10 - two"\n')
    with pytest.raises(ValueError, match="a second line cannot add to it"):
        load_manifest(tmp_path)


def test_a_chart_that_cannot_be_drawn_fails_the_check_before_it_is_ever_drawn(tmp_path):
    found = next(one for one in _problems(_project(tmp_path, CHART.replace('"two"]', '"twe"]'))) if "file not found" not in one)
    assert "it cannot be drawn: dataframe/treasury_yields has no column 'twe'. Did you mean 'two'?" in found and "charts draw" not in found


def test_a_number_linked_to_the_whole_chart_is_asked_for_its_point(tmp_path):
    folder = _project(tmp_path, CHART.replace('docs = "Yields."', 'docs = "It was [4.18%](cb:chart/yields), as [the chart](cb:chart/yields) has it."'))
    textcharts.draw(folder)
    (found,) = _problems(folder)
    assert "a number linked to a whole chart is checked against nothing: name its point, such as [4.18%](cb:chart/yields#dgs10/2026-12-31)" in found


def test_a_label_is_shown_where_the_line_is_alone(tmp_path):
    assert _draw(_project(tmp_path, _with('y.dgs10 = { label = "10-year" }')))["layout"]["showlegend"] is True
    assert _draw(_project(tmp_path, _with('y = ["dgs10"]')))["layout"]["showlegend"] is False  # the title says it


@pytest.mark.parametrize(
    ("cited", "said"),
    [("chart/yields", r"write the name alone: \cbfigure{yields}"), ("acme/other:chart/x", 'shown_by = ["acme/other:chart/x"], and write \\cbfigure{claim/NAME}')],
)
def test_a_paper_that_names_a_chart_by_its_address_is_told_how(tmp_path, cited, said):
    folder = _project(tmp_path)
    textcharts.draw(folder)
    (folder / "paper" / "main.tex").write_text(f"\\cbfigure{{{cited}}}\n", encoding="utf-8", newline="\n")
    (found,) = _problems(folder)
    assert said in found


def test_the_commands_draw_and_give_a_point(tmp_path):
    folder = _project(tmp_path)
    there = ["--project-dir", str(folder)]
    drawn = CliRunner().invoke(main, ["charts", "draw", "yields", *there])
    assert drawn.exit_code == 0 and drawn.output.startswith("Drew chart/yields: "), drawn.output
    assert CliRunner().invoke(main, ["charts", "draw", *there]).output.startswith("Unchanged: chart/yields: ")
    assert CliRunner().invoke(main, ["charts", "get", "chart/yields#dgs10/2026-12-31", *there]).output == "4.18\n"
    assert CliRunner().invoke(main, ["charts", "get", "chart/yields#dgs10/2026-12-31", "--as", "bps", *there]).output == "418.0\n"
    wrong = CliRunner().invoke(main, ["charts", "draw", "yeilds", *there])
    assert wrong.exit_code == 1 and "writes no chart 'yeilds'" in wrong.output


def _of_names(names: list[str]) -> dict:
    bars = {"type": "bar", "name": "a", "x": names, "y": [1.0] * len(names), "marker": {"color": "#123456"}}
    return {"data": [bars], "layout": {"title": {"text": "Holders"}, "xaxis": {"type": "category", "categoryarray": names}, "yaxis": textcharts.vertical([0, 1]), "bargap": 0.24, "bargroupgap": 0.06}}


@pytest.mark.parametrize("names", [
    ["Money market funds and other short-term investment vehicles", "Households", "Foreign official institutions, central banks"],
    [f"A country of a long name, number {i}" for i in range(12)], [f"Country number {i}" for i in range(30)], [f"Fund number {i}" for i in range(90)],
])
def test_no_name_under_the_bars_of_a_paper_is_written_over_another(monkeypatch, names):
    from matplotlib.figure import Figure

    kept = []
    monkeypatch.setattr(Figure, "savefig", lambda self, *a, _was=Figure.savefig, **k: (_was(self, *a, **k), kept.append(self))[0])
    textcharts.pdf_of(_of_names(names))
    (axes,) = kept[0].axes
    ticks = axes.get_xticklabels()
    apart = axes.transData.transform([(axes.get_xticks()[1], 0)])[0][0] - axes.transData.transform([(axes.get_xticks()[0], 0)])[0][0]
    turned = ticks[0].get_rotation()
    thick = ticks[0].get_fontsize() * kept[0].dpi / 72
    if turned:
        assert apart * math.sin(math.radians(turned)) >= thick * 0.95
    else:
        assert all(one.get_window_extent().width <= apart for one in ticks)
    assert max(len(one.get_text()) for one in ticks) <= 64


def test_letters_that_the_pdf_has_no_face_for_are_named_once():
    with pytest.warns(UserWarning) as told:
        textcharts.pdf_of(_of_names(["\u4e2d\u56fd", "\u4e2d"]))
    (one,) = told
    assert str(one.message).startswith("Holders: its PDF has an empty box for \u4e2d, \u56fd, which the PDF's fonts do not have. Its page shows them.")


def test_the_page_says_the_whole_day_and_the_whole_name_and_a_long_title_in_rows(tmp_path):
    layout = _draw(_project(tmp_path, CHART.replace('name = "', 'name = "' + "A title of many words " * 6)))["layout"]
    assert layout["hoverlabel"] == {"namelength": -1} and layout["xaxis"]["hoverformat"] == "%b %-d, %Y"
    assert layout["title"]["text"].count("<br>") >= 1 and layout["margin"]["t"] > 90 and layout["xaxis"]["automargin"] is True


def test_matplotlibs_own_words_are_not_in_a_build(monkeypatch):
    """Its first drawing on a computer said "Matplotlib is building the font cache" over the lines of the build."""
    told = []
    monkeypatch.setattr(textcharts, "_pdf_of", lambda figure: told.append(logging.getLogger("matplotlib.font_manager").isEnabledFor(logging.WARNING)) or b"")
    textcharts.pdf_of({})
    assert told == [False]


# --- its axes --------------------------------------------------------------------------------


def test_both_axes_have_their_numbers_at_the_same_lines_and_hold_all_their_values():
    rows = random.Random(3)
    for _ in range(400):
        sides = []
        for _ in range(rows.choice((1, 2))):
            at, wide = rows.uniform(-50, 50), 10 ** rows.uniform(-4, 6)
            sides.append(([at + wide * rows.random() for _ in range(rows.randint(1, 6))], rows.random() < 0.4))
        found = textcharts.even_axes(sides)
        steps = [textcharts.steps_of(ends) for ends in found]
        assert all(steps), (sides, found)
        assert len({count for count, _ in steps}) == 1 and steps[0][0] <= textcharts.MOST_STEPS
        for (values, bars), (low, high) in zip(sides, found):
            edge = 1e-6 * (high - low)
            assert low - edge <= min(values) and max(values) <= high + edge and (not bars or low <= 0 <= high), (sides, found)


@pytest.mark.parametrize("values, bars, ends", [
    ([0.1, 6.8], False, [0, 7]), ([-0.9, 3.2], False, [-1, 4]), ([5.6, 23.9], True, [0, 25]), ([-4, -1], True, [-4, 0]), ([5.25], False, [4.9, 5.6]), ([0], True, [0, 1]), ([], False, [0, 1]),
])
def test_an_axis_begins_and_ends_on_a_tick(values, bars, ends):
    (found,) = textcharts.even_axes([(values, bars)])
    assert textcharts.steps_of(found) and found == pytest.approx(ends)


def test_an_axis_past_zero_has_a_line_there_and_its_top_line_is_drawn():
    assert textcharts.vertical([-1, 4]) == {"range": [-1, 4], "nticks": 6, "zeroline": True}
    assert textcharts.vertical([0, 7]) == {"range": [0, 7], "nticks": 8, "zeroline": False}
    (top,) = textcharts.line_at_the_top([0, 7])
    assert (top["y0"], top["y1"], top["layer"]) == (7, 7, "below")
    assert textcharts.steps_of([0, 6.53]) is None and textcharts.line_at_the_top([0, 6.53])[0]["visible"] is False  # somebody's own limits


def test_the_steps_an_axis_has_to_spare_are_on_both_its_sides_and_never_past_zero():
    """Bars that hang from 0 had an empty band over it, and a line at 0 was low."""
    assert textcharts.even_axes([([-3, -1], True), ([0, 6], False)])[0][1] == 0
    for values in ([0.2, 1.9], [0, 0.9]):
        assert textcharts.even_axes([(values, False), ([0, 6.9], False)])[0][0] == 0
    low, high = textcharts.even_axes([([2.991, 3.008], False), ([0, 7], False)])[0]
    assert low <= 2.991 and high >= 3.008


@pytest.mark.parametrize("step, said", [(1e-7, 7), (0.0005, 4), (0.00002, 5), (0.01, 2), (0.5, 1), (1, 0), (200, 0)])
def test_every_number_of_an_axis_on_the_site_has_the_decimals_of_its_step(tmp_path, step, said):
    """The ticks of a tiny rate were all 0, and those of 0.0305 had three decimals or four."""
    stops = _draw(_project(tmp_path))["layout"]["yaxis"]["tickformatstops"]
    (found,) = [one["value"] for one in stops if (one["dtickrange"][0] or 0) <= step <= (one["dtickrange"][1] or math.inf)]
    assert found == f",.{said}f"


def test_a_legend_fills_its_rows_from_left_to_right():
    assert textcharts._in_rows(["1-year", "2-year", "5-year", "10-year", "30-year"], 8) == ([0, 1, 2, 3, 4], 5)
    order, columns = textcharts._in_rows([f"A name that is long, {i}" for i in range(5)], 8)
    assert columns == 3 and order == [0, 3, 1, 4, 2]
    assert textcharts._in_rows(["A name of a hundred letters " * 4] * 2, 8)[1] == 1


def test_bars_of_whole_years_say_the_year():
    quarters = [f"{year}-{month:02d}-01" for year in range(2010, 2026) for month in (1, 4, 7, 10)]
    _, names = textcharts._names_of_periods(quarters, "M3", lambda one: True)
    assert names and all(re.fullmatch(r"\d{4}", one) for one in names)


def test_a_review_of_how_a_chart_is_made_covers_what_it_draws_and_not_the_words_around_it():
    """Another line, axis, dataframe or title makes it another chart. A tag or the note under it does not."""
    chart = {"name": "Yields", "data": "dataframe/a", "depends_on": ["dataframe/a", "dataframe/b"], "x": "date", "y": {"dgs10": "10-year"}, "caption": "Monthly."}
    was = hashing.method_hash("chart", chart)
    for other in ({"data": "dataframe/b"}, {"y": {"dgs2": "2-year"}}, {"y": {"dgs10": "Ten years"}}, {"y2": {"gap": "Gap"}}, {"x": "month"}, {"type": "bar"}, {"sources_line": "Sources: FRED"}, {"name": "Curve"}):
        assert hashing.method_hash("chart", {**chart, **other}) != was, other
    for other in ({"caption": "Daily."}, {"tags": ["rates"]}, {"description": "Two yields."}):
        assert hashing.method_hash("chart", {**chart, **other}) == was, other


# --- what somebody new to it ran into, 2027-01-01 -----------------------------------------------


def test_an_address_with_a_space_in_it_is_a_problem_and_not_plain_text(tmp_path):
    """Markdown reads `[$9B](cb:chart/x#y/Mutual funds)` as text, so the check passed over a number that it seemed to hold."""
    chart = OVER_NAMES.replace('docs = "Yields."', 'docs = "Funds had [9%](cb:chart/yields#dgs10/Mutual funds)."')
    folder = _project(tmp_path, chart, HOLDERS, holder=["Mutual funds", "Banks", "Others"])
    textcharts.draw(folder)
    (said,) = _problems(folder)
    assert "has a space in it" in said and "cb:chart/yields#dgs10/Mutual-funds" in said
    (folder / "chartbook.toml").write_text((folder / "chartbook.toml").read_text(encoding="utf-8").replace("dgs10/Mutual funds", "dgs10/mutual-funds"), encoding="utf-8", newline="\n")
    (said,) = _problems(folder)
    assert "Did you mean 'Mutual-funds'?" in said and "Its points: Mutual-funds, Banks, Others." in said
    for plain in ("`[9%](cb:chart/yields#dgs10/Mutual funds)`", "[9%](https://example.org/a b)", '[9%](cb:chart/yields "The yields")'):
        assert not [one for one in crosslinks.extract_links(plain) if one.error], plain


def test_a_point_that_is_read_says_when_the_chart_is_older_than_its_data(tmp_path, monkeypatch):
    folder = _project(tmp_path)
    textcharts.draw(folder)
    monkeypatch.chdir(folder)
    asked = ["charts", "get", "chart/yields#dgs10/2026-12-31"]
    assert "Warning" not in CliRunner().invoke(main, asked).output
    _project(tmp_path, dgs10=[4.1, 4.12, 5.0])
    said = CliRunner().invoke(main, asked)
    assert said.exit_code == 0 and "its data have changed since it was drawn" in said.output and "chartbook charts draw yields" in said.output


def test_what_is_wrong_is_said_by_the_key_that_was_typed(tmp_path):
    assert "data names 'dataframe/yeilds'" in _refused(_project(tmp_path, CHART.replace("dataframe/treasury_yields", "dataframe/yeilds")))
    assert "`ys` is not read" in _refused(_project(tmp_path, CHART.replace("\ny = ", "\nys = ")))


# --- what the last review found, 2027-01-01 -----------------------------------------------------


def test_a_dependency_of_charts_alone_is_built_from_downstream(tmp_path, monkeypatch):
    """It "needs no `build` script", and only its own `chartbook run` knew that."""
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    rates, study = _project(tmp_path / "rates"), tmp_path / "study"
    (rates / ".gitignore").write_text("_output/\n", encoding="utf-8", newline="\n")
    study.mkdir()
    (study / "README.md").write_text("# Study\n", encoding="utf-8", newline="\n")
    (study / "chartbook.toml").write_text(
        f"[project]\nid = \"acme/study\"\n[dependencies]\n\"acme/rates\" = {{ path = '{rates.as_posix()}' }}\n[charts.again]\ndata = \"acme/rates:dataframe/treasury_yields\"\ny = [\"dgs10\"]\ndocs = \"Again.\"\n",
        encoding="utf-8", newline="\n",
    )
    for folder in (rates, study):
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        _committed(folder)
    _typed(study, "run", "--upstream")
    assert (rates / "_output/charts/yields.html").is_file() and (study / "_output/charts/again.html").is_file()


def test_a_caption_of_a_charts_own_script_stays_a_part_of_its_method():
    """It was a field of the author's own before 0.9.3, and the upgrade is not to end a review of it."""
    drawn = {"path": "curve.html", "depends_on": ["dataframe/a"], "caption": "Monthly."}
    assert hashing.method_hash("chart", drawn) != hashing.method_hash("chart", {**drawn, "caption": "Daily."})


def test_a_chart_of_a_script_with_a_field_that_is_now_read_says_which(tmp_path):
    for field in ('y = "yield"', 'data = "FRED H.15"'):
        said = _refused(_project(tmp_path, f'\n[charts.curve]\npath = "curve.html"\ndocs = "Curve."\n{field}\n'))
        assert "if a script draws the chart" in said and "give them other names" in said


def test_a_review_asks_for_a_chartbook_that_reads_the_charts(tmp_path):
    """Also where the only thing that an earlier one misreads is a claim's `shown_by`, in a file of its own."""
    folder = _project(tmp_path)
    assert reviews._reads_this(load_manifest(folder)).startswith("0.9.3")
    (folder / "chartbook.toml").write_text(HEAD, encoding="utf-8", newline="\n")
    assert reviews._reads_this(load_manifest(folder)) == "0.9.2"
    (folder / "chartbook.toml").write_text(HEAD.replace("[project]\n", '[project]\nincludes = ["./claims/*.toml"]\n', 1), encoding="utf-8", newline="\n")
    (folder / "claims").mkdir(exist_ok=True)
    (folder / "claims/up.toml").write_text('[claims.up]\ntitle = "Up"\nbody = "Yields rose."\nshown_by = ["chart/theirs"]\n', encoding="utf-8", newline="\n")
    assert load_manifest(folder)["claims"]["up"]["shown_by"]
    assert reviews._reads_this(load_manifest(folder)).startswith("0.9.3")


def _git_dependency(tmp_path: Path, ignored: str) -> Path:
    """A study that depends on a repository with a chart written as text, and no build script."""
    rates, study = _project(tmp_path / "rates"), tmp_path / "study"
    (rates / ".gitignore").write_text(ignored, encoding="utf-8", newline="\n")
    study.mkdir()
    (study / "README.md").write_text("# Study\n", encoding="utf-8", newline="\n")
    (study / "chartbook.toml").write_text(
        f"[project]\nid = \"acme/study\"\n[scripts]\nbuild = \"echo built\"\n[dependencies]\n\"acme/rates\" = {{ git = '{rates.as_uri()}' }}\n",
        encoding="utf-8", newline="\n",
    )
    for folder in (rates, study):
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        _committed(folder)
    return study


@pytest.mark.parametrize("ignored, drawn", [("_output/\n", True), ("_data/\n_output/\n", False)])
def test_a_git_dependencys_charts_are_drawn_where_its_data_are_and_else_stop_no_run(ignored, drawn, tmp_path, monkeypatch):
    """Data that git does not hold, as licensed data never is, stopped every run of a project downstream."""
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    study = _git_dependency(tmp_path, ignored)
    _typed(study, "run")
    records = json.loads((study / "chartbook.lock").read_text(encoding="utf-8"))["inputs"]["records"]
    (pinned,) = [one for one in records if one["id"] == "acme/rates:chart/yields"]
    assert bool(pinned.get("content_hash")) is drawn
    _typed(study, "run")


def test_the_list_of_what_to_build_first_draws_the_charts_of_a_dependency_of_charts_alone(tmp_path, monkeypatch):
    """It said `chartbook snapshot --as-is`, and that snapshot has no chart in it."""
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    study = _git_dependency(tmp_path, "_output/\n")
    toml = study / "chartbook.toml"
    toml.write_text(re.sub(r"git = '[^']*'", f"path = '{(tmp_path / 'rates').as_posix()}'", toml.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    said = _typed(study, "run", code=1)
    assert "chartbook run --snapshot" in said and "--as-is" not in said


@pytest.mark.parametrize("text", [
    "Write:\n\n    [9%](cb:claim/held#Mutual funds)\n", "Write \\[9%](cb:claim/held#Mutual funds) so.\n", "<pre>\n[9%](cb:claim/held#Mutual funds)\n</pre>\n",
])
def test_an_address_with_a_space_is_no_problem_where_markdown_reads_no_link(text):
    assert crosslinks.extract_links(text) == []
    assert [link.error is not None for link in crosslinks.extract_links("It is [9%](cb:claim/held#Mutual funds).\n")] == [True]


@pytest.mark.parametrize("address, suggested", [
    ("cb:claim/held#Mutual funds", "cb:claim/held#Mutual-funds"), ("cb:claim/held#Mutual funds?as=x", "cb:claim/held#Mutual-funds?as=x"),
    ("cb:chart/held ?x_range=1..2", None), ("cb:chart/held?caption=My words", None), ("cb:chart/held \u201ca title\u201d", None),
])
def test_an_address_is_suggested_only_for_a_space_in_a_name(address, suggested):
    (link,) = crosslinks.extract_links(f"See [it]({address}).\n")
    assert "has a space in it" in link.error
    assert link.error.endswith(suggested) if suggested else "An address has -" not in link.error


def test_a_field_named_shown_by_is_left_out_of_a_claims_method_alone():
    """Of a chart or a table it was the author's own before 0.9.3, as `caption` was."""
    for kind, entry in (("chart", {"path": "c.html"}), ("dataframe", {"path": "d.parquet"})):
        assert hashing.method_hash(kind, entry) != hashing.method_hash(kind, {**entry, "shown_by": "Ann"})
    claim = {"body": "Yields rose.", "depends_on": ["dataframe/a"]}
    assert hashing.method_hash("claim", claim) == hashing.method_hash("claim", {**claim, "shown_by": ["chart/yields"]})


LIMITS = ["start", "end", "since", "until", "from", "to", "begin", "range", "xlim", "ylim", "x_lim", "x-limits", "xmin", "xmax", "ymin", "ymax", "x_min", "yMax", "x_range", "xrange", "Y_Range"]


@pytest.mark.parametrize("key", LIMITS)
def test_a_field_that_reads_like_a_limit_is_not_ignored(tmp_path, key):
    """The chart was drawn whole, and `chartbook run --check` said that chartbook.toml is OK."""
    said = _refused(_project(tmp_path, CHART + f'{key} = "2020"\n'))
    assert f"`{key}` is not read. A chart is drawn whole, and a claim or a note shows a part of it: under the claim, `shown_by`" in said


@pytest.mark.parametrize(("key", "said"), [("legend", "has a legend by itself"), ("Legend", "has a legend by itself"), ("xlabel", "An axis says the unit"), ("LogY", 'write y_scale = "log"'), ("groupby", "reshape it with `pivot`")])
def test_a_field_is_known_however_it_is_typed(tmp_path, key, said):
    assert said in _refused(_project(tmp_path, CHART + f"{key} = true\n"))


def test_what_a_chart_does_read_is_never_refused():
    its = {"name", "description", "tags", "docs", "docs_path", "depends_on", "verified_by", "publish", "keep", "lock", "path", "preview_path", "code", "collection", "lead", "order", "aliases", "caption", "sources_line", "excel_path"}
    its |= {"source_note", "author", "status", "figure_number", "chapter", "reviewer", "frequency", "start_of_sample", "sample_size", "data_window", "source_text", "barrier"}  # the last of one's own
    assert [key for key in its | set(textcharts.SPEC_KEYS) if textcharts._why_not_read(key)] == []


@pytest.mark.parametrize("word", ["lag", "fill", "diff", "template", "grid", "transform", "color", "legend", "axis", "stacked", "rolling", "smooth", "opacity", "marker", "annotation", "theme", "limit", "facet", "bins", "scale"])
@pytest.mark.parametrize("beside", ["note", "id", "days", "rate", "checked", "source", "author", "notes", "date", "version", "reason", "comment", "url"])
def test_a_field_with_a_word_of_a_drawing_and_another_is_somebodys_own(word, beside):
    """`lag_days = 3` and `legend_note = "..."`, which a policy may ask for, stopped the whole manifest."""
    for key in (f"{word}_{beside}", f"{beside}_{word}", f"{word}{beside.capitalize()}"):
        assert textcharts._why_not_read(key) is None, key


@pytest.mark.parametrize("key", ["lag_days", "fill_rate", "diff_note", "template_id", "grid_id", "transform_note", "normalized", "color_checked", "legend_note", "tick_size"])
def test_a_field_of_ones_own_is_kept(tmp_path, key):
    folder = _project(tmp_path, CHART + f"{key} = 3\n")
    assert load_manifest(folder)["charts"]["yields"][key] == 3
    textcharts.draw(folder)


#: What somebody who knows Plotly, matplotlib, seaborn, Vega or ggplot would try
GUESSED = """
    stacked stack barmode bar_mode barstack stackgroup grouped_bars orientation horizontal mode mark marks encoding facet facet_col subplots secondary_y right left_axis
    x_axis y_axis yaxis yaxis2 y2_axis xaxis_title y_axis_title axis_title axes xticks yticks tick_format tickformat rangeslider rangemode
    annotations annotation text hline hlines vline vlines v_line shapes bands vrect axvspan
    limits limit domain zoom x_window xrange ylim
    chart_style color colour color_map colorway palette theme template style font font_size fontsize figsize size width height dpi aspect_ratio margin opacity alpha
    fill_color fill_between bar_width bar_gap legend_title legend_loc x_tick_format tick_angle tick_labels y_axis_range rolling_mean moving_average show_right_axis top_margin dashed_line lag_12 showLegend lineWidth
    line_style linestyle linewidth line_width line_dash dash markers marker marker_size show_markers grid show_grid background hover hovermode tooltip layout smooth interpolate
    rolling rolling_window lag lags shift diff pct_diff cumulative normalize rebase resample aggregate agg average transform
    title subtitle legend show_legend legend_position xlabel ylabel labels log logy log_scale scale kind hue group by filter where query sort order_by
    date_col series key_col key_cols columns table source format read_options body shown_by
""".split()


@pytest.mark.parametrize("key", GUESSED)
def test_a_guessed_field_of_a_drawing_is_never_ignored(tmp_path, key):
    """`stacked = true` was drawn side by side, and `chart_style` and `y_axis` did nothing; `run --check` said OK."""
    with pytest.raises(textcharts.TextChartError, match=f"`{key}` is not read. "):
        textcharts.read_spec("c", {"data": "dataframe/d", "y": ["a"], key: "x", **dict(zip(("path", "preview_path"), textcharts.paths_of("c")))})


def test_every_field_that_an_asset_may_have_is_read_of_a_chart_or_refused():
    """`date_col` on a chart did nothing. Those that describe it stand on its page."""
    from chartbook import manifest

    describe = {
        "name", "description", "tags", "docs", "docs_path", "depends_on", "verified_by", "publish", "keep", "lock", "lock_output", "path", "preview_path", "excel_path", "data_path", "providers", "provider_links", "provider_contact",
        "as_of", "bounds", "units", "start_date", "end_date", "frequency", "observation_period", "release_lag", "release_timing", "seasonal_adjustment", "mnemonic", "publications", "pull_method", "license", "license_expiration", "restrictions", "access_types",
        "contact_required", "pre_approved", "collection", "lead", "order", "aliases", "tier", "code", "caption", "sources_line", *textcharts.SPEC_KEYS,
    }
    elsewhere = {"dataframe", "derived_from", "metrics_path"}  # refused of any chart, and a model's
    assert [key for key in manifest._ASSET_KEYS if key not in describe | elsewhere and not textcharts._why_not_read(key)] == []
    assert [key for key in describe if textcharts._why_not_read(key)] == []
    assert textcharts._why_not_read("series", ["GDP"]) is None
    # A policy may ask for these of every chart, and `run --check` recommends them
    from chartbook import diagnostics

    assert [key for key in diagnostics.CHART_FIELDS if textcharts._why_not_read(key)] == []
