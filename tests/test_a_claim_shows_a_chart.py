"""A claim that shows a chart with limits of its own (`shown_by`): in its text, on its page, in a paper, and in its reviews."""

import json
import re
import subprocess
import warnings
from datetime import date
from pathlib import Path

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import hashing, shown, textcharts
from chartbook.check import run_checks
from chartbook.cli import main
from chartbook.export_tex import export_tex
from chartbook.manifest import load_manifest
from chartbook.sitefiles import plotly_html

PROJECT = """\
[project]
id = "acme/rates"
name = "Rates"
sources_last = "Authors' analysis"
tex_files = ["main.tex"]

[dataframes.rates]
path = "rates.parquet"
date_col = "date"
sources = ["FRED"]
docs = "Rates."
series.dgs10 = { name = "10-year", unit = "pct" }
series.dgs2 = { name = "2-year", unit = "pct" }

[charts.slope]
name = "The slope & the 10-year"
caption = "Monthly."
docs = "The slope."
data = "dataframe/rates"
y.slope = "dgs10 - dgs2"
y2 = ["dgs10"]

[charts.drawn]
name = "By a script"
path = "drawn.html"
docs = "Drawn."
depends_on = ["dataframe/rates"]

[claims.upward]
docs = "Seen on the chart."
body = "The curve has sloped upward since 2024."
"""
SHOWN = 'shown_by = [{ asset = "chart/slope", x_range = ["2024-01", "2024-12"] }]\n'
IN_THE_TEXT = "![](cb:chart/slope?x_range=2024-01..2024-12)"


def _project(folder: Path, claim: str = SHOWN, *, tex: str = "", project: str = PROJECT) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    months = [date(year, month, 1) for year in (2023, 2024, 2025) for month in range(1, 13)]
    pl.DataFrame({"date": months, "dgs10": [4.0 + i / 100 for i in range(36)], "dgs2": [5.0 - i / 10 for i in range(36)]}).write_parquet(folder / "rates.parquet")
    (folder / "chartbook.toml").write_text(project + claim, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
    (folder / "drawn.html").write_text("<p>drawn</p>", encoding="utf-8", newline="\n")
    (folder / "main.tex").write_text(tex + "\n", encoding="utf-8", newline="\n")
    textcharts.draw(folder)
    return folder


def _problems(folder: Path) -> list[str]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return [f"{one.field}: {one.message}" for one in run_checks(load_manifest(folder), folder, allow_untracked=True)]


def _hashes(folder: Path) -> dict:
    entry = load_manifest(folder)["claims"]["upward"]
    return hashing.claim_hashes(hashing.claim_definition_bytes(entry, folder), entry)


# --- what is written -------------------------------------------------------------------------


def test_the_chart_is_a_part_of_what_the_claim_says(tmp_path):
    folder = _project(tmp_path)
    entry = load_manifest(folder)["claims"]["upward"]
    assert entry["body"] == f"The curve has sloped upward since 2024.\n\n{IN_THE_TEXT}"
    assert _problems(folder) == []
    shown.expand({"claims": {"upward": entry}})  # read again, as out of a snapshot: once is enough
    assert entry["body"].count("![") == 1


def test_written_by_hand_it_is_the_same_claim(tmp_path):
    by_hand = _project(tmp_path / "a", "", project=PROJECT.replace('since 2024."', f'since 2024.\\n\\n{IN_THE_TEXT}"'))
    assert _hashes(by_hand) == _hashes(_project(tmp_path / "b"))


def test_new_limits_reopen_the_review_of_the_text_and_of_nothing_else(tmp_path):
    one, other = _hashes(_project(tmp_path / "a")), _hashes(_project(tmp_path / "b", SHOWN.replace("2024-12", "2025-06")))
    assert one["text_hash"] != other["text_hash"]
    assert one["method_hash"] == other["method_hash"]
    charts = {hashing.definition_hashes("chart", load_manifest(tmp_path / at)["charts"]["slope"], tmp_path / at)[0] for at in "ab"}
    assert len(charts) == 1


def test_another_name_of_the_chart_does_not_change_what_the_claim_says(tmp_path):
    assert _hashes(_project(tmp_path / "a")) == _hashes(_project(tmp_path / "b", project=PROJECT.replace("The slope & the 10-year", "Slope")))


@pytest.mark.parametrize(
    ("written", "text"),
    [
        ('["chart/slope"]', "![](cb:chart/slope)"),
        ('[{ asset = "chart/slope", caption = "Since [2024] & on" }]', r"![Since \[2024\] \& on](cb:chart/slope)"),
        ('[{ asset = "chart/slope", x_range = [2024-01-01] }]', "![](cb:chart/slope?x_range=2024-01-01..)"),
        ('[{ asset = "chart/slope", y_range = [-1, 1.5], y2_range = ["", 5] }]', "![](cb:chart/slope?y_range=-1..1.5&y2_range=..5)"),
        ('["chart/slope", "chart/drawn"]', "![](cb:chart/slope)\n\n![](cb:chart/drawn)"),
    ],
)
def test_what_may_be_written(tmp_path, written, text):
    folder = _project(tmp_path, f"shown_by = {written}\n")
    assert load_manifest(folder)["claims"]["upward"]["body"].partition("\n\n")[2] == text
    assert _problems(folder) == []


@pytest.mark.parametrize(
    ("written", "said"),
    [
        ('"chart/slope"', "`shown_by` is a list of charts"),
        ("[]", "`shown_by` is a list of charts"),
        ('[{ chart = "slope" }]', "names each chart by its `asset`"),
        ('["slope"]', "must include an explicit asset kind"),
        ('["dataframe/rates"]', "is neither a chart nor a table"),
        ('[{ asset = "chart/slope", xrange = ["2024"] }]', "'xrange', which is not read. It takes: asset, caption, x_range"),
        ('[{ asset = "chart/slope", x_range = "2024" }]', "`x_range` is where the axis begins and ends"),
        ('[{ asset = "chart/slope", y_range = [1, 2, 3] }]', "such as y_range = [-1, 1]."),
        ('[{ asset = "table/t", x_range = ["2024"] }]', "is a limit of a chart, and table/t is a table"),
    ],
)
def test_what_is_written_wrong_is_refused_as_the_manifest_is_read(tmp_path, written, said):
    (tmp_path / "chartbook.toml").write_text(PROJECT + f"shown_by = {written}\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError) as error:
        load_manifest(tmp_path)
    assert said in str(error.value) and "[claims.upward]" in str(error.value)


def test_a_text_in_a_file_has_the_picture_in_the_file(tmp_path):
    (tmp_path / "upward.md").write_text("It slopes.\n", encoding="utf-8", newline="\n")
    (tmp_path / "chartbook.toml").write_text(re.sub(r'\nbody = .*', '\nbody_path = "upward.md"', PROJECT) + SHOWN, encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match=re.escape(f"this text is in upward.md. Write the picture there, where it is to stand: {IN_THE_TEXT}")):
        load_manifest(tmp_path)


@pytest.mark.parametrize(
    ("limits", "said"),
    [
        ('x_range = ["2030"]', "the chart has no point in x_range=2030... Its points go from 2023-01-01 to 2025-12-01"),
        ('x_range = ["2025", "2024"]', "ends before it begins"),
        ('x_range = ["spring"]', "'spring' is no date. Write 2024, 2024-01 or 2024-01-31"),
        ('x_range = ["2024-13"]', "'2024-13' is no date"),
        ('y_range = ["low", 2]', "'low' is no number"),
        ('y_range = [2, 1]', "ends before it begins"),
    ],
)
def test_limits_that_do_not_fit_the_chart_fail_the_check(tmp_path, limits, said):
    folder = _project(tmp_path, f'shown_by = [{{ asset = "chart/slope", {limits} }}]\n')
    (found,) = _problems(folder)
    assert said in found and found.startswith("shown_by: chart/slope: ")


def test_a_limit_of_what_has_none_fails_the_check(tmp_path):
    (found,) = _problems(_project(tmp_path / "a", SHOWN.replace("chart/slope", "chart/drawn")))
    assert "a script drew this chart" in found
    (found,) = _problems(_project(tmp_path / "b", project=PROJECT.replace('y2 = ["dgs10"]\n', ""), claim='shown_by = [{ asset = "chart/slope", y2_range = [1, 2] }]\n'))
    assert "no axis on the right" in found
    (found,) = _problems(_project(tmp_path / "c", "", project=PROJECT.replace("since 2024.", "[since 2024](cb:chart/slope?x_range=2024..).")))
    assert "A link opens the whole chart: leave it out" in found
    (found,) = _problems(_project(tmp_path / "d", SHOWN.replace("chart/slope", "chart/slop")))
    assert "chart 'slop' is not declared" in found


def test_a_chart_pinned_for_its_results_alone_is_said_so(tmp_path):
    from unittest import mock

    from chartbook import check
    from chartbook.refs import parse_asset_ref

    (tmp_path / "chartbook.toml").write_text('[dependencies]\n"acme/rates" = { mode = "results" }\n', encoding="utf-8", newline="\n")
    with mock.patch.object(check, "_pinned_in_results_mode", return_value=True):
        said = check._gone_from_the_pin(tmp_path, "acme/rates", parse_asset_ref("acme/rates:chart/slope"), set())
    assert 'with mode = "results", for its claims and tables alone, and chart/slope is neither' in said


# --- what is drawn ---------------------------------------------------------------------------


def _figure(folder: Path) -> dict:
    return textcharts.figure_now(folder, "slope", load_manifest(folder))


def test_the_vertical_axes_fit_what_is_left_to_see(tmp_path):
    figure = _figure(_project(tmp_path))
    found = shown.ranges(figure, {"x_range": "2024..2024"})
    assert found["xaxis"] == ["2024-01-01T00:00:00", "2024-12-31T00:00:00"]
    seen = [y for x, y in zip(figure["data"][0]["x"], figure["data"][0]["y"]) if x.startswith("2024")]
    assert found["yaxis"][0] < min(seen) and max(seen) < found["yaxis"][1] < max(figure["data"][0]["y"])
    assert set(found) == {"xaxis", "yaxis", "yaxis2"}
    assert shown.ranges(figure, {"y_range": "-2..2"}) == {"yaxis": [-2.0, 2.0]}
    assert shown.ranges(figure, {"x_range": "..2023-06"})["xaxis"] == ["2023-01-01T00:00:00", "2023-06-30T00:00:00"]
    assert shown.limited(figure, {"x_range": "2024.."})["data"] == figure["data"]


def test_bars_are_whole_at_the_ends_and_stand_on_zero(tmp_path):
    figure = _figure(_project(tmp_path, project=PROJECT.replace('y.slope', 'type = "bar"\ny.slope').replace('"dgs10 - dgs2"', '"dgs10"').replace('y2 = ["dgs10"]\n', "")))
    found = shown.ranges(figure, {"x_range": "2024-02..2024-06"})
    # The whole of February's bar and of June's, and nothing of January's or July's
    assert "2024-01-31" < found["xaxis"][0] < "2024-02-03" and "2024-06-28" < found["xaxis"][1] < "2024-07-02"
    assert found["yaxis"][0] == 0


def _bars(x: list, y: list, *more) -> dict:
    return {"data": [{"type": "bar", "x": x, "y": y}, *more], "layout": {"meta": {"chartbook": "text"}, "xaxis": {"type": "date"}, "yaxis": {}}}


def test_no_bar_from_outside_the_limits_is_seen_and_none_is_cut_off():
    years = _bars(["2020-01-01", "2021-01-01", "2022-01-01", "2023-01-01"], [1, 2, 3, 500])
    found = shown.ranges(years, {"x_range": "2020..2022"})
    assert found["xaxis"][1] < "2022-08-01" and found["yaxis"] == [0, 3]
    ends = _bars(["2024-01-31", "2024-02-29", "2024-03-31", "2024-04-30"], [1, 99, 3, 4])
    found = shown.ranges(ends, {"x_range": "2024-03..2024-04"})
    assert found["xaxis"][0] > "2024-03-10" and found["yaxis"] == [0, 4]
    # Beside a line that goes on, a part of the next bar is seen, and so the axis is as high as it is
    line = {"type": "scatter", "x": ["2022-01-01", "2022-12-31"], "y": [1, 2], "yaxis": "y"}
    found = shown.ranges(_bars(["2021-01-01", "2022-01-01", "2023-01-01"], [1, 2, 500], line), {"x_range": "2022..2022"})
    assert found["xaxis"][1] == "2022-12-31T00:00:00" and found["yaxis"][1] >= 500


def test_the_last_day_is_meant_whole_where_points_have_times():
    hours = {"type": "scatter", "x": ["2024-12-30T12:00:00", "2024-12-31T06:00:00", "2024-12-31T18:00:00"], "y": [1, 2, 9]}
    figure = {"data": [hours], "layout": {"meta": {"chartbook": "text"}, "xaxis": {"type": "date"}, "yaxis": {}}}
    for said in ("2024-12-31..2024-12-31", "2024-12-30..2024-12", "2024..2024"):
        found = shown.ranges(figure, {"x_range": said})
        assert found["xaxis"][1].startswith("2024-12-31T23:59:59") and found["yaxis"][1] >= 9
    with pytest.raises(shown.ShownError, match="names a time zone"):
        shown.ranges(figure, {"x_range": "2024-12-30T00:00:00Z..2024-12-31T00:00:00Z"})


def test_a_vertical_axis_has_something_on_it_and_bars_their_foot():
    lines = {"data": [{"type": "scatter", "x": ["2024-01-01", "2024-02-01", "2025-01-01"], "y": [1, 3, 100]}], "layout": {"meta": {"chartbook": "text"}, "xaxis": {"type": "date"}, "yaxis": {}}}
    with pytest.raises(shown.ShownError, match=re.escape("no point in y_range=200..300. Those it shows go from 1 to 100")):
        shown.ranges(lines, {"y_range": "200..300"})
    with pytest.raises(shown.ShownError, match=re.escape("no point in y_range=..0.5")):
        shown.ranges(lines, {"y_range": "..0.5"})
    assert shown.ranges(lines, {"x_range": "2024..2024", "y_range": "0.."})["yaxis"] == [0, 3]  # what is seen, and not the 100
    with pytest.raises(shown.ShownError, match="leaves out 0, where a bar begins"):
        shown.ranges(_bars(["2024-01-01", "2024-02-01"], [4, 7]), {"y_range": "3.9..7"})


def test_numbers_along_the_axis_have_limits_and_names_have_none():
    layout = {"meta": {"chartbook": "text"}, "xaxis": {"type": "linear"}, "yaxis": {}}
    figure = {"data": [{"type": "scatter", "x": [1, 2, 3], "y": [5, None, 7]}], "layout": layout}
    assert shown.ranges(figure, {"x_range": "1..2"})["xaxis"] == [1.0, 2.0]
    with pytest.raises(shown.ShownError, match="no point in x_range=2..2.5"):
        shown.ranges(figure, {"x_range": "2..2.5"})
    with pytest.raises(shown.ShownError, match="stand over names"):
        shown.ranges({**figure, "layout": {**layout, "xaxis": {"type": "category"}}}, {"x_range": "1..2"})
    with pytest.raises(shown.ShownError, match="a script drew this chart"):
        shown.ranges({}, {"x_range": "1..2"})


def test_limits_in_words():
    assert shown.in_words({"x_range": "2024-01..2024-12"}) == "2024-01 to 2024-12"
    assert shown.in_words({"y2_range": "..5", "x_range": "2024..", "y_range": "-1..1"}) == "from 2024, vertical axis -1 to 1, right axis to 5"
    assert shown.in_words({"x_range": "1900..2000", "y_range": "5000..30000.5", "y2_range": "-1200..0.12345"}) == "1900 to 2000, vertical axis 5,000 to 30,000.5, right axis -1,200 to 0.12345"


@pytest.mark.parametrize("framework", ["react", "sphinx"])
def test_the_claims_page_shows_it_with_its_limits_and_the_charts_page_whole(tmp_path, framework):
    from tests import sites

    folder = _project(tmp_path / "rates")
    sites.commit(folder)
    sites.chartbook(folder, "docs build", framework)
    pages = {path: path.read_text(encoding="utf-8", errors="replace") for path in (folder / "docs").rglob("*") if path.suffix in (".html", ".js", ".json")}
    if framework == "react":
        site = next(text for path, text in pages.items() if path.name == "site.js")
        assert '"limits":"2024-01 to 2024-12"' in site.replace('": "', '":"') and "2024-12-31T00:00:00" in site
    else:
        page = next(text for path, text in pages.items() if "upward" in path.name and path.suffix == ".html")
        assert "slope.html#axes=%7B%22xaxis.range%22" in page and "(2024-01 to 2024-12)" in page and ">The slope &amp; the 10-year</a>" in page
        assert "<br>Sources: FRED, Authors&#x27; analysis</figcaption>" in page


def test_the_catalog_and_a_project_that_pins_it_show_the_limits_too(tmp_path, monkeypatch, shell_in_other_processes):
    """A catalog has the chart from a snapshot, and showed the whole of it without a word."""
    from click.testing import CliRunner

    from chartbook.cli import main
    from tests import sites

    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "react")
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "mono")

    def run(*typed: str) -> None:
        done = CliRunner().invoke(main, list(typed))
        assert done.exit_code == 0, done.output

    rates = _project(tmp_path / "rates")
    sites.commit(rates)
    run("snapshot", "--as-is", "--project-dir", str(rates))
    paper = tmp_path / "paper"
    (paper).mkdir()
    (paper / "README.md").write_text("# Paper\n", encoding="utf-8", newline="\n")
    (paper / "main.tex").write_text("\\cbfigure{claim/theirs}\n", encoding="utf-8", newline="\n")
    (paper / "chartbook.toml").write_text(
        '[project]\nid = "acme/paper"\nname = "Paper"\ntex_files = ["main.tex"]\n\n[dependencies]\n"acme/rates" = {}\n\n[claims.theirs]\ndocs = "Theirs."\nbody = "Their curve sloped up."\n'
        + SHOWN.replace("chart/slope", "acme/rates:chart/slope"), encoding="utf-8", newline="\n",
    )
    run("lock", "inputs", "--project-dir", str(paper))
    # In the paper of the other project, with the note that its owner wrote under it
    export_tex(paper, paper / "values.tex")
    line = next(one for one in (paper / "values.tex").read_text(encoding="utf-8").splitlines() if r"cb@figure@\detokenize{claim/theirs}" in one)
    assert "Note: Monthly." in line and "Sources: FRED" in line and r"\caption{The slope \& the 10-year}" in line
    # On its own site, which has no page of the other project: its figure, with the limits and the words beside it
    sites.chartbook(paper, "docs build", "react")
    site = (paper / "docs/site.js").read_text(encoding="utf-8")
    key = next((paper / "docs/data/charts").glob("of-acme--rates--chart--slope--*.js")).stem
    assert f'"chart":"{key}","name":"The slope & the 10-year","caption":"Monthly.","sources_line":"Sources: FRED' in site
    assert site.count("2024-12-31T00:00:00") == 1 and (paper / f"docs/data/charts/{key}.js").is_file()
    # And on a Sphinx site, which draws none of another project's: the link, with the limits that it asks for
    sites.chartbook(paper, f"docs build {tmp_path / 'sphinx'}", "sphinx")
    (page,) = [one for one in (tmp_path / "sphinx").rglob("theirs.html") if "claims" in one.parts]
    assert "(2024-01 to 2024-12)" in page.read_text(encoding="utf-8")
    sites.commit(paper)
    run("snapshot", "--as-is", "--project-dir", str(paper))
    (tmp_path / "catalog").mkdir()
    (tmp_path / "catalog/catalog.toml").write_text(f'[project]\nname = "C"\n\n[stores]\nmine = {str(tmp_path / "store")!r}\n', encoding="utf-8", newline="\n")
    monkeypatch.chdir(tmp_path / "catalog")
    run("docs", "build")
    site = next(path for path in (tmp_path / "catalog").rglob("site.js") if "versions" not in path.parts).read_text(encoding="utf-8").replace('": "', '":"')
    assert site.count('"limits":"2024-01 to 2024-12"') == 2 and site.count("2024-12-31T00:00:00") == 2
    # A newer snapshot of the chart's project: the claim that pins the older one still shows that one's chart
    pl.DataFrame({"date": [date(2024, month, 1) for month in range(1, 13)], "dgs10": [9.0] * 12, "dgs2": [1.0] * 12}).write_parquet(rates / "rates.parquet")
    textcharts.draw(rates)
    sites.commit(rates)
    run("snapshot", "--as-is", "--project-dir", str(rates))
    run("docs", "build")
    built = next(path for path in (tmp_path / "catalog").rglob("site.js") if "versions" not in path.parts)
    (older,) = (built.parent / "data/charts").glob("of-acme--rates--chart--slope-*--*.js")
    assert f'"chart":"{older.stem}"' in built.read_text(encoding="utf-8").replace('": "', '":"')
    assert "8.0" not in older.read_text(encoding="utf-8").split('"layout"')[0]


# --- in a paper ------------------------------------------------------------------------------


def test_a_paper_prints_the_chart_as_the_claim_shows_it(tmp_path):
    folder = _project(tmp_path, tex="\\cbfigure{claim/upward} and \\cbfigure{slope}")
    report = export_tex(folder, folder / "values.tex")
    assert report.warnings == [] or not any("claim/" in one for one in report.warnings)
    text = (folder / "values.tex").read_text(encoding="utf-8")
    line = next(one for one in text.splitlines() if r"cb@figure@\detokenize{claim/upward}" in one)
    assert r"\caption{The slope \& the 10-year}\label{fig:claim/upward}" in line
    assert "_output/charts/claims/upward/1.pdf" in line and "Note: Monthly." in line and "Sources: FRED, Authors" in line
    assert shown.DRAWN_OF.sub("", line).endswith("% chart/slope x_range=2024-01..2024-12") and shown.DRAWN_OF.search(line)
    limited, whole = folder / "_output/charts/claims/upward/1.pdf", folder / "_output/charts/slope.pdf"
    assert limited.read_bytes().startswith(b"%PDF") and limited.read_bytes() != whole.read_bytes()
    assert _problems(folder) == []


@pytest.mark.parametrize("macro", ["cbfigure", "cbchart"])
def test_other_limits_or_other_data_make_the_export_out_of_date(tmp_path, macro):
    """Only the export draws this picture: a run that drew the chart again left the claim's as it was, and the check said OK."""
    tex = f"\\input{{values}}\n\\{macro}{{claim/upward}}"
    folder = _project(tmp_path, tex=tex)
    export_tex(folder, folder / "values.tex")
    assert _problems(folder) == []
    _project(tmp_path, SHOWN.replace("2024-12", "2025-06"), tex=tex)
    (found,) = _problems(folder)
    assert "values.tex has the chart of claim/upward as it was before its data, its limits or its words changed" in found
    _project(tmp_path, tex=tex)
    assert _problems(folder) == []
    pl.read_parquet(folder / "rates.parquet").with_columns(pl.col("dgs10") + 1).write_parquet(folder / "rates.parquet")
    textcharts.draw(folder)
    (found,) = _problems(folder)
    assert "values.tex has the chart of claim/upward as it was" in found
    before = (folder / "_output/charts/claims/upward/1.pdf").read_bytes()
    export_tex(folder, folder / "values.tex")
    assert _problems(folder) == [] and (folder / "_output/charts/claims/upward/1.pdf").read_bytes() != before


def test_the_second_chart_of_a_claim_and_a_caption_of_its_own(tmp_path):
    both = 'shown_by = ["chart/slope", { asset = "chart/slope", caption = "Since [2024]", y_range = [0, 3] }]\n'
    folder = _project(tmp_path, both, tex="\\cbfigure{claim/upward/2}")
    export_tex(folder, folder / "values.tex")
    assert r"\caption{Since [2024]}\label{fig:claim/upward/2}" in (folder / "values.tex").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("claim", "cited", "said"),
    [
        (SHOWN, "claim/upwards", "declares no claim named 'upwards'"),
        ("", "claim/upward", "claim/upward shows no chart. Give it one, such as shown_by"),
        (SHOWN, "claim/upward/2", "claim/upward shows 1 chart, and claim/upward/2 is its number 2"),
        ('shown_by = ["chart/drawn"]\n', "claim/upward", r"a paper takes that from the chart: \cbfigure{drawn}"),
    ],
)
def test_what_a_paper_cannot_print_is_said_by_the_check_and_by_the_export(tmp_path, claim, cited, said):
    folder = _project(tmp_path, claim, tex=f"\\cbfigure{{{cited}}}")
    (found,) = _problems(folder)
    assert said in found
    assert any(one.startswith(f"{cited}: ") for one in export_tex(folder, folder / "values.tex").warnings)


def test_it_compiles(tmp_path):
    import shutil

    if not shutil.which("pdflatex"):
        pytest.skip("no LaTeX here")
    folder = _project(tmp_path, tex="\\documentclass{article}\\usepackage{graphicx}\\input{values}\\begin{document}\\cbfigure{claim/upward}Figure~\\ref{fig:claim/upward}.\\end{document}")
    export_tex(folder, folder / "values.tex")
    done = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"], cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert done.returncode == 0, done.stdout[-1500:]


def test_a_limit_at_the_largest_value_leaves_no_height_and_says_so():
    """The export said "math domain error" and left the figure out."""
    lines = {"data": [{"type": "scatter", "x": ["2024-01-01", "2024-02-01"], "y": [1, 4]}], "layout": {"meta": {"chartbook": "text"}, "xaxis": {"type": "date"}, "yaxis": {}}}
    with pytest.raises(shown.ShownError, match="leaves the axis no height: the values it shows go from 1 to 4. Say both ends."):
        shown.ranges(lines, {"y_range": "4.."})


def test_a_page_that_frames_a_chart_hands_it_the_ticks_and_lines_of_its_limits():
    from urllib.parse import unquote

    asked = json.loads(unquote(shown.in_address({"xaxis": ["2024-01-01", "2024-12-31"], "yaxis": [-4, 3], "yaxis2": [0, 7]})).partition("=")[2])
    assert asked == {
        "xaxis.range": ["2024-01-01", "2024-12-31"], "yaxis.range": [-4, 3], "yaxis.nticks": 8, "yaxis.zeroline": True, "shapes[0].y0": 3, "shapes[0].y1": 3, "shapes[0].visible": True,
        "yaxis2.range": [0, 7], "yaxis2.nticks": 8,
    }


def test_another_look_is_tried_on_the_picture_of_a_claim_too(tmp_path, monkeypatch):
    """`chartbook charts draw --style` left it in the old look, and a paper had two."""
    folder = _project(tmp_path, tex="\\cbfigure{claim/upward}")
    monkeypatch.chdir(folder)
    draw = ["charts", "draw"]
    assert "claim/upward" not in CliRunner().invoke(main, draw).output  # a paper has none of it yet
    export_tex(folder, folder / "values.tex")
    picture = folder / shown.DRAWN_IN / "upward/1.pdf"
    was = picture.read_bytes()
    assert "as claim/upward shows it" in CliRunner().invoke(main, [*draw, "--style", "bright"]).output and picture.read_bytes() != was
    CliRunner().invoke(main, draw)
    assert picture.read_bytes() == was


def test_a_chart_that_is_not_there_is_said_of_shown_by(tmp_path):
    folder = _project(tmp_path)
    (folder / "chartbook.toml").write_text((folder / "chartbook.toml").read_text(encoding="utf-8").replace('asset = "chart/slope"', 'asset = "chart/slpe"'), encoding="utf-8", newline="\n")
    assert any(one.startswith("shown_by: ") and "Did you mean 'slope'?" in one for one in _problems(folder))


@pytest.mark.parametrize("wrong", [
    {"data": [{"x": ["2024-01-01", "2024-02-01"], "y": ["a", "b"]}]}, {"data": [{"x": [None], "y": [1]}]}, {"data": []}, {"data": [3]},
    {"data": [{"x": ["2024-01-01"], "y": [1]}], "layout": {"meta": {"chartbook": "text"}, "xaxis": 3}},
])
def test_a_file_that_only_says_it_is_a_chart_of_ours_is_shown_whole(wrong, tmp_path):
    """Whoever writes to a store can put one there, and one stopped the build of the whole catalog."""
    figure = {"layout": {"meta": {"chartbook": "text"}, "xaxis": {"type": "date"}, "yaxis": {}}, **wrong}
    with pytest.raises(shown.ShownError):
        shown.ranges(figure, {"x_range": "2024-01..2024-12"})
    page = tmp_path / "c.html"
    page.write_text(plotly_html(figure, "c"), encoding="utf-8", newline="\n")
    assert shown.limits_of({"x_range": "2024-01..2024-12"}, page) is None


def test_the_line_of_sources_of_another_projects_chart_is_its_owners(monkeypatch, tmp_path):
    """Its `sources_line` may be what its licence asks for."""
    theirs = {"chart/licensed": {"id": "acme/rates:chart/licensed", "name": "Licensed", "sources_line": "Source: Refinitiv, used with permission"}}
    monkeypatch.setattr("chartbook.sourcing._stored_elsewhere", lambda *_: theirs)
    mine = {"project": {"sources_last": "Authors' analysis"}}
    assert shown.words_of("acme/rates:chart/licensed", mine, tmp_path) == ("Licensed", None, "Source: Refinitiv, used with permission")
