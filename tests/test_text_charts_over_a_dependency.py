"""Charts written as text, by where their data come from and what a review, a pin and a check say of them over time.

Each test here goes over a class: every way to name a dependency, every key that changes what a chart says, every input that
may be away.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import index, indexdiff, lock, sourcing, textcharts
from chartbook.cli import main
from chartbook.manifest import load_manifest

RATES = """\
[project]
id = "bank/macro"
name = "Macro"
includes = ["./more/*.toml"]

[dataframes.rates]
name = "Rates"
path = "./_data/rates.parquet"
date_col = "date"
sources = ["FRED", "ICE"]
docs = "Rates."
series.ten = { column = "DGS10", name = "10-year", unit = "pct" }
series.two = { column = "DGS2", name = "2-year", unit = "pct" }
series.jobs = { name = "Jobs", unit = "count:k" }

[charts.theirs]
name = "Yields"
data = "dataframe/rates"
y = ["ten", "two"]
"""
RECESSIONS = """\
[dataframes.recessions]
name = "Recessions"
path = "./_data/recessions.parquet"
sources = ["NBER"]
docs = "Recessions."
"""
#: A chart that takes all it can from its dataframes: an alias, names, units, the date_col, a shade table, sources
CHART = """
[charts.mine]
name = "Yields and jobs"
data = "{at}dataframe/rates"
y = ["ten", "two"]
y2 = ["jobs"]
shade = [{{ label = "Recession", data = "{at}dataframe/recessions", start = "peak", end = "trough" }}]
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _typed(folder: Path, *words: str, code: int = 0) -> str:
    done = CliRunner().invoke(main, [*words, "--project-dir", str(folder)])
    assert done.exit_code == code, done.output
    return done.output


def _commit(folder: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    subprocess.run(["git", "add", "-A"], cwd=folder, check=True)
    subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.org", "commit", "-qm", "x", "--allow-empty"], cwd=folder, check=True)


def _rates(folder: Path, toml: str = RATES, more: str = RECESSIONS) -> Path:
    _write(folder / "chartbook.toml", toml)
    _write(folder / "more/recessions.toml", more)
    _write(folder / "README.md", "# Macro\n")
    _write(folder / ".gitignore", "_output/\n")
    (folder / "_data").mkdir(exist_ok=True)
    days = [date(2020, month, 1) for month in range(1, 13)]
    pl.DataFrame({
        "date": days, "other_date": [one + timedelta(days=3) for one in days],
        "DGS10": [1.5 + n / 10 for n in range(12)], "DGS2": [1.0 + n / 7 for n in range(12)], "jobs": [100 + n for n in range(12)], "jobs_last_year": [90 + n for n in range(12)],
    }).write_parquet(folder / "_data/rates.parquet")
    pl.DataFrame({"peak": [date(2020, 2, 1)], "trough": [date(2020, 4, 1)], "later": [date(2020, 6, 1)]}).write_parquet(folder / "_data/recessions.parquet")
    return folder


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    return tmp_path


def _study(tmp_path: Path, how: str, chart: str = CHART) -> Path:
    """A project with the chart, over the data of `bank/macro` named in one of the ways there are; "own" has the data itself."""
    rates = tmp_path / "rates"
    if not rates.is_dir():
        _rates(rates)
        _commit(rates)
        _typed(rates, "run", "--snapshot")
    study = tmp_path / f"study_{how}"
    # A repository is read from git: no snapshot of it is here
    os.environ["CHARTBOOK_STORE"] = str(tmp_path / ("no_store" if how == "git" else "store"))  # (put back by `sandbox`)
    if how == "own":
        return _rates(study, RATES + chart.format(at=""))
    named = {
        "store": "{}", "path": f"{{ path = '{rates.as_posix()}' }}", "git": f"{{ git = '{rates.as_uri()}' }}", "results": f"{{ git = '{rates.as_uri()}', mode = \"results\" }}",
    }[how]
    _write(study / "chartbook.toml", f'[project]\nid = "bank/study"\n[dependencies]\n"bank/macro" = {named}\n' + chart.format(at="bank/macro:"))
    _write(study / "README.md", "# Study\n")
    _write(study / ".gitignore", "_output/\n")
    _commit(study)
    return study


def _drawn(study: Path) -> tuple:
    page = (study / textcharts.paths_of("mine")[0]).read_text(encoding="utf-8")
    return textcharts._says(textcharts.figure_from_html(page)), sourcing.sources_line("chart", "mine", load_manifest(study), study)


def test_a_chart_is_one_figure_by_every_way_to_name_the_project_its_data_are_in(sandbox):
    """Over a git dependency it lost the names, the units, the date_col and the sources, and drew two units on one axis."""
    own = _study(sandbox, "own")
    _typed(own, "run")
    figure, line = _drawn(own)
    assert line == "Sources: FRED, ICE, NBER" and "10-year" in str(figure)
    for how in ("path", "store", "git"):
        study = _study(sandbox, how)
        _typed(study, "run")
        assert _drawn(study) == (figure, line), how


def test_two_units_on_one_axis_are_refused_over_every_dependency(sandbox):
    both = CHART.replace('y = ["ten", "two"]\ny2 = ["jobs"]', 'y = ["ten", "jobs"]')
    for how in ("own", "path", "store", "git"):
        assert "one axis has one unit" in _typed(_study(sandbox, how, both), "run", code=1), how


def test_a_results_pin_has_no_dataframe_to_draw_and_says_so(sandbox):
    said = _typed(_study(sandbox, "results"), "run", code=1)
    assert "chart/mine is not drawn" in said and "pins only claims and tables" in said


def test_a_chart_that_cannot_be_drawn_is_never_said_to_be_put_right_by_drawing_it(sandbox, monkeypatch):
    """Under `mode = "results"` a point and the site ended in "`chartbook charts draw mine` draws it again", which said only why it cannot."""
    study, rates = _study(sandbox, "path", CHART + CLAIM), sandbox / "rates"
    _typed(study, "run")
    was = (study / "chartbook.toml").read_text(encoding="utf-8")
    page = study / textcharts.paths_of("mine")[0]
    _write(study / "chartbook.toml", was.replace("Yields and jobs", "Yields"))
    for words in (["charts", "get", "chart/mine#ten/2020-01-01"], ["run", "--check"]):
        assert "charts draw mine" in CliRunner().invoke(main, [*words, "--project-dir", str(study)]).output, words
    pinned = f"{{ path = '{rates.as_posix()}' }}"
    assert pinned in was
    _write(study / "chartbook.toml", was.replace(pinned, f"{{ git = '{rates.as_uri()}', mode = \"results\" }}"))
    _typed(study, "lock", "inputs", "--update")
    for words in (["charts", "get", "chart/mine#ten/2020-01-01"], ["run", "--check"], ["docs", "build"], ["charts", "draw"]):
        said = CliRunner().invoke(main, [*words, "--project-dir", str(study)]).output
        assert "pins only claims and tables" in said and "charts draw mine" not in said and "draws it again" not in said, words
    # And with its data out of reach, and no page of it
    _write(study / "chartbook.toml", was)
    _typed(study, "lock", "inputs", "--update")
    page.unlink()
    monkeypatch.setenv("CHARTBOOK_STORE", str(sandbox / "nothing"))
    shutil.move(rates, sandbox / "rates_away")
    said = _typed(study, "docs", "build", code=1)
    assert "chart/mine is not drawn: " in said and "charts draw" not in said


@pytest.mark.parametrize("key", ["data", "shade"])
def test_a_chart_that_no_one_can_draw_is_not_called_ok(sandbox, key):
    """With no page drawn it was passed over, as one is whose data are not on this computer: `run --check` said OK."""
    chart = CHART.format(at="bank/macro:")
    if key == "shade":
        chart = chart.replace('data = "bank/macro:dataframe/rates"', 'data = "dataframe/own"')
    rates = _rates(sandbox / "rates", RATES + '\n[claims.level]\nname = "Level"\nbody = "At [1.5](#rate)."\ndata.rate = 1.5\n')
    _commit(rates)
    study = _study(sandbox, "results", "")
    (study / "_data").mkdir()
    shutil.copy(rates / "_data/rates.parquet", study / "_data/own.parquet")
    own = '\n[dataframes.own]\npath = "./_data/own.parquet"\ndate_col = "date"\nseries.ten = { column = "DGS10", unit = "pct" }\nseries.two = { column = "DGS2", unit = "pct" }\nseries.jobs = { unit = "count:k" }\n'
    _write(study / "chartbook.toml", (study / "chartbook.toml").read_text(encoding="utf-8") + own + chart)
    _typed(study, "lock", "inputs")
    said = _typed(study, "run", "--check", code=1)
    assert "[charts.mine] it cannot be drawn" in said and "pins only claims and tables" in said and "OK (" not in said


def test_what_a_dependency_declares_is_never_taken_for_nothing(sandbox, monkeypatch):
    """A chart drawn without the names and the units of its series looks right, and is not."""
    study = _study(sandbox, "git")
    _typed(study, "run")

    def away(*_):
        raise sourcing.NotKnownError("its repository is not here.")

    monkeypatch.setattr(sourcing, "_stored_elsewhere", away)
    with pytest.raises(textcharts.DataNotThereError, match="its repository is not here"):
        textcharts.draw(study)


MIDDLE = """\
[project]
id = "bank/middle"
[scripts]
build = "echo built"
[dependencies]
"bank/macro" = {}
[dataframes.forecast]
path = "./_data/forecast.parquet"
date_col = "date"
depends_on = ["bank/macro:dataframe/rates"]
docs = "A forecast."
series.ahead = { name = "Ahead", unit = "pct" }
"""


@pytest.mark.parametrize("pinned", [True, False])
def test_the_sources_of_a_third_project_are_followed_where_it_is_pinned_here_too(sandbox, pinned):
    """Its line said "data of bank/macro" of a project that declares its sources, and the check blamed that project."""
    _study(sandbox, "path")  # which makes the first project's snapshot
    middle, last = sandbox / "middle", sandbox / "last"
    _write(middle / "chartbook.toml", MIDDLE)
    _write(middle / "README.md", "# Middle\n")
    _write(middle / ".gitignore", "_output/\n")
    (middle / "_data").mkdir()
    pl.DataFrame({"date": [date(2020, 1, 1)], "ahead": [1.0]}).write_parquet(middle / "_data/forecast.parquet")
    _commit(middle)
    _typed(middle, "run", "--snapshot")
    both = '"bank/macro" = {}\n' if pinned else ""
    _write(last / "chartbook.toml", f'[project]\nid = "bank/last"\n[dependencies]\n"bank/middle" = {{}}\n{both}[charts.mine]\ndata = "bank/middle:dataframe/forecast"\ny = ["ahead"]\n')
    _write(last / "README.md", "# Last\n")
    _commit(last)
    said = _typed(last, "run") + _typed(last, "run", "--check")
    assert _drawn(last)[1] == ("Sources: FRED, ICE" if pinned else "Sources: data of bank/macro")
    assert "does not say where its data are from" not in said
    # Whenever the line has a project in the place of its sources, the check says so, and what brings them
    told = re.search(r'the sources of bank/macro are not known here, so the chart\'s line of sources has .data of bank/macro.*Name bank/macro under \[dependencies\] as bank/middle does', _typed(last, "run", "--check"), re.S)
    assert (told is None) is pinned
    if told:
        text = (last / "chartbook.toml").read_text(encoding="utf-8")
        _write(last / "chartbook.toml", text.replace("[dependencies]\n", '[dependencies]\n"bank/macro" = {}\n'))
        _typed(last, "lock", "inputs")
        _typed(last, "run")
        assert _drawn(last)[1] == "Sources: FRED, ICE" and "data of" not in _typed(last, "run", "--check")


# --- what a review of the method covers -----------------------------------------------------------

#: Every key that changes what the chart prints or draws, as a change of the text of chartbook.toml
CHANGES = {
    "chart.name": ('name = "Yields and jobs"', 'name = "Bunds"'),
    "chart.y": ('y = ["ten", "two"]\ny2', 'y = ["two", "ten"]\ny2'),
    "chart.y.label": ('y = ["ten", "two"]\ny2', 'y.ten = { label = "Ten years" }\ny.two = {}\ny2'),
    "chart.y2": ('y2 = ["jobs"]\n', ""),
    "chart.type": ('y2 = ["jobs"]\n', 'y2 = ["jobs"]\ntype = "bar"\n'),
    "chart.y_scale": ('y2 = ["jobs"]\n', 'y_scale = "log"\n'),
    "chart.x": ('y2 = ["jobs"]\n', 'y2 = ["jobs"]\nx = "other_date"\n'),
    "chart.shade.label": ('label = "Recession"', 'label = "War"'),
    "chart.shade.end": ('end = "trough"', 'end = "later"'),
    "series.name": ('name = "10-year", ', 'name = "30-year", '),
    "series.name is gone": ('name = "10-year", ', ""),
    "series.unit": ('name = "Jobs", unit = "count:k"', 'name = "Jobs", unit = "index"'),
    "series.column": ('column = "DGS10"', 'column = "jobs_last_year"'),
    "date_col": ('date_col = "date"', 'date_col = "other_date"'),
}
#: Those that change a word that the chart prints, whose review is the chart's own
WORDS = ("chart.name", "chart.y.label", "chart.shade.label", "series.name", "series.name is gone", "series.unit")


def _methods(folder: Path) -> dict:
    return {record["id"]: record.get("method_hash") for record in index.build_index(load_manifest(folder))["records"] if record.get("kind") in ("Chart", "Dataframe")}


@pytest.mark.parametrize("change", CHANGES)
def test_whatever_changes_what_a_chart_says_ends_a_review_of_how_it_is_made(change, tmp_path):
    """Two names swapped in [dataframes] called the 2-year yield "10-year" on the site and in the paper, and every review held."""
    folder = _rates(tmp_path / "own", RATES + CHART.format(at=""))
    manifest = load_manifest(folder)
    was, says = _methods(folder), textcharts._says(textcharts._figure_now("mine", manifest, folder))
    was_written, is_now = CHANGES[change]
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    assert text.count(was_written) == 1
    _write(folder / "chartbook.toml", text.replace(was_written, is_now))
    assert textcharts._says(textcharts._figure_now("mine", load_manifest(folder), folder)) != says, "this key changes nothing that is said"
    ended = {one for one, method in _methods(folder).items() if method != was[one]}
    assert ended & {"bank/macro:chart/mine", "bank/macro:rates", "bank/macro:recessions"}, change
    if change in WORDS:
        assert "bank/macro:chart/mine" in ended, change


def test_another_name_of_a_column_ends_no_review_of_the_dataframe(tmp_path):
    """0.9.2 wrote such reviews, and the upgrade is to end none of them."""
    folder = _rates(tmp_path / "own")
    was = _methods(folder)
    _write(folder / "chartbook.toml", RATES.replace('name = "2-year"', 'name = "Two"'))
    now = _methods(folder)
    assert now["bank/macro:rates"] == was["bank/macro:rates"] and now["bank/macro:chart/theirs"] != was["bank/macro:chart/theirs"]


def test_another_name_upstream_ends_the_review_of_a_chart_over_it(sandbox):
    for how in ("store", "git"):
        study = _study(sandbox, how)
        _typed(study, "run")
        was = _methods(study)["bank/study:chart/mine"]
        rates = sandbox / "rates"
        text = (rates / "chartbook.toml").read_text(encoding="utf-8")
        _write(rates / "chartbook.toml", text.replace('name = "10-year', f'name = "10-year {how}'))
        _commit(rates)
        _typed(rates, "run", "--snapshot")
        assert was and _methods(study)["bank/study:chart/mine"] == was
        _typed(study, "lock", "inputs", "--update", "bank/macro")
        now = _methods(study)["bank/study:chart/mine"]
        assert now and now != was, how


def test_a_chart_has_one_method_hash_by_every_way_to_pin_it(sandbox):
    """A review that its owner gave is judged by the hash in the pin: another hash there, and it is out of date for no reason."""
    own = _methods(_study(sandbox, "store").parent / "rates")["bank/macro:chart/theirs"]
    for how in ("path", "store", "git"):
        study = _study(sandbox, how)
        _typed(study, "run")
        records = lock.read_lock(study).assets if how == "git" else {f"bank/macro:{name}": one for name, one in sourcing._stored_elsewhere("bank/macro", load_manifest(study), study).items()}
        assert records["bank/macro:chart/theirs"]["method_hash"] == own, how


POLICY = '[[policy.reviews]]\nkinds = ["chart"]\nscope = "method"\n'


def _reviewed(sandbox: Path, how: str) -> Path:
    """The study, with a policy that asks for a review of the chart's method, and that review."""
    rates = _rates(sandbox / "rates", RATES[:RATES.index("[charts.theirs]")])  # a pin from its repository has its charts, which the policy covers too
    _commit(rates)
    _typed(rates, "snapshot", "--as-is")
    study = _study(sandbox, how, CHART + POLICY)
    _typed(study, "run")
    _typed(study, "review", "add", "chart/mine", "--scope", "method", "--verdict", "approved", "--set", "reviewer=lee", "--set", "reviewer_type=ai")
    _commit(study)
    return study


def _reviews_of(folder: Path) -> list:
    return [(one["status"], one["current"]) for one in index.build_index(load_manifest(folder))["records"] if one.get("kind") == "Review"]


def _take_away(sandbox: Path, monkeypatch) -> None:
    """Another computer: nothing of the dependency is on it."""
    monkeypatch.setenv("CHARTBOOK_STORE", str(sandbox / "nothing"))
    monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(sandbox / "nothing_fetched"))
    if (sandbox / "rates").is_dir():
        shutil.move(sandbox / "rates", sandbox / "rates_away")
    sourcing._read.clear()


@pytest.mark.parametrize("how", ["path", "store", "git"])
def test_a_review_is_judged_by_the_same_hash_with_none_of_the_data_here(sandbox, monkeypatch, how):
    """On a computer with an empty store it was said that the chart needs a review, and the check failed."""
    monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(sandbox / "cache"))
    study = _reviewed(sandbox, how)
    here = _methods(study)["bank/study:chart/mine"]
    _take_away(sandbox, monkeypatch)
    assert here and _methods(study)["bank/study:chart/mine"] == here and _reviews_of(study) == [("fresh", True)]
    assert "1 method holds" in _typed(study, "review", "ls")
    if how != "path":  # (a folder that is gone is a problem of its own)
        assert "needs a" not in _typed(study, "run", "--check")
    audit = CliRunner().invoke(main, ["audit", "chart/mine", "--project-dir", str(study)]).output
    assert "method reviewed by lee" in audit and "needs a" not in audit
    # And one that is out of date is so here too
    text = (study / "chartbook.toml").read_text(encoding="utf-8")
    _write(study / "chartbook.toml", text.replace('y = ["ten", "two"]', 'y = ["ten"]'))
    assert _reviews_of(study) == [("stale", False)]
    assert "needs a method review" in CliRunner().invoke(main, ["run", "--check", "--project-dir", str(study)]).output


def _without_what_is_called(study: Path) -> str:
    """Its chartbook.lock as it is where a dataframe was pinned and the chart of it written later."""
    lockfile = json.loads((study / "chartbook.lock").read_text(encoding="utf-8"))
    said = [one.pop("called", None) for one in lockfile["inputs"]["records"]]
    assert any(said)
    _write(study / "chartbook.lock", json.dumps(lockfile, indent=2) + "\n")
    return json.dumps(next(filter(None, said)))


@pytest.mark.parametrize("how", ["store", "git"])
def test_a_review_that_cannot_be_judged_is_said_to_be_that(sandbox, monkeypatch, how):
    """It is not out of date, and nobody is asked to review the chart again; with the dependency here, the line that is said puts it right."""
    monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(sandbox / "cache"))
    study, home = _reviewed(sandbox, how), os.environ["CHARTBOOK_STORE"]
    was = _without_what_is_called(study)
    assert _reviews_of(study) == [("fresh", True)]  # read from the dependency, where it is here
    _take_away(sandbox, monkeypatch)
    assert _reviews_of(study) == [("unbuilt", False)]
    for words in (("run", "--check"), ("audit", "chart/mine"), ("review", "ls")):
        said = CliRunner().invoke(main, [*words, "--project-dir", str(study)])
        assert "cannot be checked until" in said.output and "needs a" not in said.output, words
        assert said.exit_code == 0 or words[0] == "audit", said.output  # an audit asks besides that the pins hold
        assert "chartbook lock inputs" in said.output or words[0] == "review"
    shutil.move(sandbox / "rates_away", sandbox / "rates")
    monkeypatch.setenv("CHARTBOOK_STORE", home)
    monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(sandbox / "cache"))
    _typed(study, "lock", "inputs")
    assert was in (json.dumps(one.get("called")) for one in json.loads((study / "chartbook.lock").read_text(encoding="utf-8"))["inputs"]["records"])
    assert "Wrote" not in _typed(study, "lock", "inputs")


def test_the_lockfile_says_what_is_called_only_of_what_a_chart_is_drawn_from(sandbox):
    """Nothing is added to the chartbook.lock of a project that has no such chart, and it is gone again with the chart."""
    study = _study(sandbox, "store")
    _typed(study, "lock", "inputs")

    def called() -> dict:
        return {one["ref"]["name"]: one["called"] for one in lock.read_lock(study).assets.values() if "called" in one}

    assert called() == {"rates": {"date_col": "date", "series": {"ten": {"column": "DGS10", "name": "10-year", "unit": "pct"}, "two": {"column": "DGS2", "name": "2-year", "unit": "pct"}, "jobs": {"name": "Jobs", "unit": "count:k"}}}}
    text = (study / "chartbook.toml").read_text(encoding="utf-8")
    _write(study / "chartbook.toml", text[:text.index("[charts.mine]")])
    _typed(study, "lock", "inputs")
    assert called() == {}


@pytest.mark.parametrize("how", ["own", "path", "store", "git"])
def test_a_review_of_a_chart_is_published_with_it_and_holds_there(sandbox, how):
    """The review of a chart over a dependency was left out, as one of a chart that is published in part."""
    if how == "own":
        study = _study(sandbox, how, CHART.replace('name = "Yields', 'publish = true\nname = "Yields') + POLICY)
        text = (study / "chartbook.toml").read_text(encoding="utf-8")
        _write(study / "chartbook.toml", text.replace('name = "Rates"', 'name = "Rates"\npublish = true').replace('[charts.theirs]', '[charts.theirs]\npublish = true'))
        _write(study / "more/recessions.toml", RECESSIONS + "publish = true\n")
    else:
        study = _study(sandbox, how, CHART.replace('name = "Yields', 'publish = true\nname = "Yields') + POLICY)
    _typed(study, "run")
    _typed(study, "review", "add", "chart/mine", "--scope", "method", "--verdict", "approved", "--set", "reviewer=lee", "--set", "reviewer_type=ai")
    said = _typed(study, "publish", "--publish-dir", str(sandbox / "site"))
    (staged,) = [one.parent for one in (sandbox / "site").rglob("chartbook.toml")]
    assert "left out" not in said.lower() and [one.name for one in (staged / "reviews").iterdir()] == ["mine.toml"]
    assert _reviews_of(staged) == [("fresh", True)]


def test_what_changed_in_a_chart_is_said_line_by_line():
    """A whole `y` was printed and cut in the middle."""
    from chartbook import reviewed

    was = {"drawn_from": "dataframe/a", "y": {"italy": {"column": "Italy"}, "ci": {"column": "Côte d'Ivoire"}}, "drawn_words": {"title": "CDS", "x": {}, "lines": {"italy": {"name": "Italy", "unit": "bps"}, "ci": {"name": "CI", "unit": "bps"}}}}
    now = {"drawn_from": "dataframe/a", "y": {"italy": {"column": "Spain"}, "ci": {"column": "Côte d'Ivoire"}}, "drawn_words": {"title": "CDS", "x": {}, "lines": {"italy": {"name": "Spain", "unit": "bps"}, "ci": {"name": "CI", "unit": "bps"}}}}
    assert sorted(reviewed._definition_changes(was, now)) == ["the column of line italy was Italy and is Spain", "the name of line italy was Italy and is Spain"]


# --- a project that 0.9.2 wrote ---------------------------------------------------------------------

#: Two charts of a script, with fields of the author's own that 0.9.3 reads as what to draw
OF_0_9_2 = """\
[project]
id = "bank/old"
name = "Old"

[scripts]
build = "echo built"

[dataframes.yields]
path = "./_data/yields.parquet"
date_col = "date"
docs = "Yields."
series.dgs10 = { name = "10-year", unit = "pct" }

[charts.b]
name = "B"
path = "./charts/b.html"
depends_on = ["dataframe/yields"]
data = "FRED"
docs = "chart b"

[charts.d]
name = "D"
path = "./charts/d.html"
depends_on = ["dataframe/yields"]
data = "dataframe/yields"
y = ["dgs10"]
caption = "Monthly."
docs = "chart d"
"""
#: The hash of each one's method, as `chartbook run` of the released 0.9.2 wrote it in the lockfile of a project that pins it from git
METHODS_OF_0_9_2 = {"bank/old:chart/b": "sha256:3e7d1a071d4298183b2d8fa425c74398a0ce0db107d5aa3b5d09a1187d107fc5", "bank/old:chart/d": "sha256:51246e67650eb114a625623b83cd5415fc1e6092018857fb4f4f563412729fcc", "bank/old:yields": "sha256:b3a1f99ad388a83f362116961fa1dead1921fb57b0228c54f5fc263418c5db2f"}


def _old(tmp_path: Path) -> Path:
    old = tmp_path / "old"
    _write(old / "chartbook.toml", OF_0_9_2)
    _write(old / "README.md", "# Old\n")
    for name in "bd":
        _write(old / f"charts/{name}.html", f"<html><body>{name}</body></html>")
    (old / "_data").mkdir()
    pl.DataFrame({"date": [date(2020, 1, 1)], "dgs10": [1.5]}).write_parquet(old / "_data/yields.parquet")
    _commit(old)
    return old


def test_a_git_pin_of_a_project_of_0_9_2_has_the_hashes_that_0_9_2_gave(sandbox):
    """Reviews of its charts that were adopted became "out of date: it changed since" by the upgrade alone."""
    old, study = _old(sandbox), sandbox / "study"
    _write(study / "chartbook.toml", f"[project]\nid = \"bank/study\"\n[scripts]\nbuild = \"echo built\"\n[dependencies]\n\"bank/old\" = {{ git = '{old.as_uri()}' }}\n")
    _write(study / "README.md", "# Study\n")
    _commit(study)
    said = _typed(study, "run")
    pinned = lock.read_lock(study).assets
    assert {one: pinned[one]["method_hash"] for one in METHODS_OF_0_9_2} == METHODS_OF_0_9_2
    assert "could not verify outputs" not in said


def test_a_project_of_0_9_2_on_the_way_is_refused_before_it_is_built_and_by_the_right_reason(sandbox):
    old, study = _old(sandbox), sandbox / "study"
    _write(study / "chartbook.toml", f"[project]\nid = \"bank/study\"\n[dependencies]\n\"bank/old\" = {{ path = '{old.as_posix()}' }}\n[charts.a]\ndata = \"bank/old:dataframe/yields\"\ny = [\"dgs10\"]\n")
    _write(study / "README.md", "# Study\n")
    _commit(study)
    said = _typed(study, "run", "--upstream", code=1)
    assert "[charts.b]" in said and "give them other names" in said and "Nothing was built." in said
    assert "did not write" not in said


# --- a check that cannot look ---------------------------------------------------------------------

CLAIM = '\n[claims.peak]\nname = "Peak"\nbody = "It was [1.5](cb:chart/mine#ten/2020-01-01)."\n'


@pytest.mark.parametrize("how, gone, said", [
    ("own", "_data/rates.parquet", "dataframe/rates"), ("own", "_data/recessions.parquet", "dataframe/recessions"),
    ("path", "store", "bank/macro"), ("store", "store", "bank/macro"), ("git", "git", "bank/macro"), ("store", "pin", "bank/macro"),
])
def test_a_chart_that_cannot_be_held_against_its_data_is_named_and_is_not_ok(sandbox, monkeypatch, how, gone, said):
    study = _study(sandbox, how, CHART + CLAIM)
    _typed(study, "run")
    assert ": OK (" in _typed(study, "run", "--check")
    if gone == "pin":
        (study / "chartbook.lock").unlink()
    elif gone in ("store", "git"):
        if how != "path":  # whose folder that is away is a problem of its own
            shutil.move(sandbox / "rates", sandbox / "rates_away")
        monkeypatch.setenv("CHARTBOOK_STORE" if gone == "store" else "CHARTBOOK_GIT_CACHE", str(sandbox / "nothing"))
    else:
        (study / gone).unlink()
    sourcing._read.clear()
    found = _typed(study, "run", "--check")
    assert "[charts.mine]: the drawn chart was not compared with its data: " in found and said in found
    assert ": OK (" not in found and "not all of it could be checked" in found
    audited = CliRunner().invoke(main, ["audit", "--project-dir", str(study)])
    assert audited.exit_code == 1 and "was not compared with its data" in audited.output
    assert "numbers match" not in audited.output


def test_a_link_into_a_snapshot_that_is_not_here_is_not_called_broken(sandbox, monkeypatch):
    study = _study(sandbox, "store", CHART + '\n[claims.seen]\nname = "Seen"\nbody = "See [theirs](cb:bank/macro:chart/theirs)."\n')
    _typed(study, "run")
    shutil.move(sandbox / "rates", sandbox / "rates_away")
    monkeypatch.setenv("CHARTBOOK_STORE", str(sandbox / "nothing"))
    sourcing._read.clear()
    found = _typed(study, "run", "--check")
    assert "has no chart" not in found and "was not checked: " in found and ": OK (" not in found
    audited = CliRunner().invoke(main, ["audit", "--project-dir", str(study)]).output
    assert "has no chart" not in audited


def test_a_project_of_charts_alone_is_told_of_no_build_script(sandbox, monkeypatch):
    study = _study(sandbox, "store")
    monkeypatch.delenv("CHARTBOOK_TRUST")
    before = _typed(study, "run", "--check")
    assert "To draw its charts:\n  chartbook run" in before
    _typed(study, "run")
    _commit(study)
    ran = _typed(study, "run", "--snapshot")
    assert "Drew the charts of bank/study." in ran
    for said in (before, ran, _typed(study, "run", "--check")):
        assert "build script" not in said and "Ran build" not in said and "[scripts]" not in said, said


SHOWN = '\n[claims.steep]\nname = "Steep"\nbody = "It rose!"\nshown_by = [{ asset = "chart/mine", x_range = ["2020-06", "2020-09"], caption = "Yields" }]\n'


@pytest.mark.parametrize("was, is_now, said", [
    (SHOWN[SHOWN.index("shown_by"):], "", "it no longer shows chart/mine"),
    ('"2020-06"', '"2020-07"', "the x_range of chart/mine was 2020-06..2020-09 and is 2020-07..2020-09"),
    (', x_range = ["2020-06", "2020-09"]', "", "the x_range of chart/mine is gone"),
    ('"Yields"', '"Jobs"', "the caption of chart/mine was Yields and is Jobs"),
    ('"chart/mine"', '"chart/theirs"', "it no longer shows chart/mine; it shows chart/theirs too"),
    ("It rose!", "It fell!", "it said “rose!” and says “fell!”"),
])
def test_what_changed_in_what_a_claim_shows_is_said_of_the_chart(sandbox, was, is_now, said):
    """A chart taken away was "it no longer says “!”", and another end of its axis "its text changed"."""
    folder = _rates(sandbox / "own", RATES + CHART.format(at="") + SHOWN)
    _commit(folder)
    _typed(folder, "run")
    _typed(folder, "review", "add", "claim/steep", "--scope", "text", "--verdict", "approved", "--set", "reviewer=sam", "--set", "reviewer_type=ai")
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    assert was in text.partition("[claims.steep]")[2]
    before, mark, after = text.partition("[claims.steep]")
    _write(folder / "chartbook.toml", before + mark + after.replace(was, is_now))
    found = " ".join(_typed(folder, "review", "ls").split())
    assert said in found, found


@pytest.mark.parametrize("change", CHANGES)
def test_an_edit_of_chartbook_toml_is_not_called_new_data(tmp_path, change):
    folder = _rates(tmp_path / "own", RATES + CHART.format(at=""))
    textcharts.draw(folder)
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    _write(folder / "chartbook.toml", text.replace(*CHANGES[change]))
    assert textcharts.not_as_drawn(folder, load_manifest(folder))["mine"] == "what chartbook.toml says of it has changed since it was drawn."


#: What another project may say otherwise of a dataframe that a chart is drawn from: the edit, and what an update says of it
WORDS = {
    "a name": ('name = "10-year"', 'name = "10y"', "the name of 'ten' was '10-year' and is '10y'"),
    "a name that is gone": ('name = "2-year", ', "", "the name of 'two' was '2-year' and is not given"),
    "a column": ('name = "Jobs", ', 'column = "jobs_last_year", name = "Jobs", ', "the column of 'jobs' was 'jobs' and is 'jobs_last_year'"),
    "a date_col": ('date_col = "date"', 'date_col = "other_date"', "its date_col was 'date' and is 'other_date'"),
    "a unit": ('unit = "count:k"', 'unit = "count:M"', "count:k and is count:M"),
}


@pytest.mark.parametrize("how", ["store", "git"])
@pytest.mark.parametrize("change", WORDS)
def test_words_of_another_project_are_said_to_be_its_own_and_an_update_names_them(sandbox, change, how):
    """A check blamed this project's chartbook.toml, and the update said "the 2 things you read are the same"."""
    study, rates = _study(sandbox, how), sandbox / "rates"
    _typed(study, "run")
    assert "are the same" not in _typed(study, "lock", "inputs", "--update", "bank/macro")
    was, is_now, said = WORDS[change]
    assert RATES.count(was) == 1
    _write(rates / "chartbook.toml", RATES.replace(was, is_now))
    _commit(rates)
    _typed(rates, "run", "--snapshot")
    updated = _typed(study, "lock", "inputs", "--update", "bank/macro")
    assert "you read are the same" not in updated and "rates: " in updated
    if change != "a unit":
        assert updated.count(said) == 1, updated
    else:
        assert updated.count("count:M") == 1, updated
    checked = _typed(study, "run", "--check", code=1)
    assert "[charts.mine] what bank/macro says of its data, such as the name or the unit of a series, has changed since it was drawn." in checked
    # An edit here is this project's own, whatever there is beside it
    _write(study / "chartbook.toml", (study / "chartbook.toml").read_text(encoding="utf-8").replace("Yields and jobs", "Yields"))
    assert "[charts.mine] what chartbook.toml says of it has changed" in _typed(study, "run", "--check", code=1)


@pytest.mark.parametrize("file", ["rates", "recessions"])
def test_new_data_are_called_that(tmp_path, file):
    folder = _rates(tmp_path / "own", RATES + CHART.format(at=""))
    textcharts.draw(folder)
    path = folder / f"_data/{file}.parquet"
    rows = pl.read_parquet(path)
    rows.with_columns(DGS10=pl.col("DGS10") + 1).write_parquet(path) if file == "rates" else rows.with_columns(trough=pl.col("later")).write_parquet(path)
    assert textcharts.not_as_drawn(folder, load_manifest(folder))["mine"] == "its data have changed since it was drawn."


# --- what is said, and where ----------------------------------------------------------------------


def _wrong(tmp_path: Path, chart: str) -> Path:
    folder = _rates(tmp_path / "own", RATES + chart)
    _commit(folder)
    return folder


@pytest.mark.parametrize("more", ["", "Nothing after it was run"])
@pytest.mark.parametrize("error, stop", [("it is no column. Did you mean 'rec'?", "?"), ("it is gone!", "!"), ("it is gone", "."), ("it is gone.", "."), ("two are gone\nand one is there", ".")])
def test_an_error_ends_in_one_stop(error, stop, more):
    """`chartbook run` said "Did you mean 'rec'?."."""
    from chartbook.utils import and_also

    assert and_also(error, more) == f"{error.rstrip('.!?')}{stop}" + (f" {more}." if more else "")


def test_several_charts_that_are_wrong_are_counted_first_in_json(sandbox):
    """The first was the message, and the others were in its hint."""
    folder = _wrong(sandbox, '[charts.one]\ndata = "dataframe/rates"\ny = ["nine"]\n[charts.two]\ndata = "dataframe/rates"\ny = ["eight"]\n')
    done = CliRunner().invoke(main, ["charts", "draw", "--project-dir", str(folder), "--json"])
    error = json.loads(done.stdout)["error"]
    assert done.exit_code == 1 and error["message"] == "2 charts are not drawn."
    assert "chart/one" in error["hint"] and "chart/two" in error["hint"]


@pytest.mark.parametrize("key", ["xlim", "ylim", "y2lim", "x_range", "y_range", "ymin", "ymax"])
def test_a_limit_on_the_chart_itself_is_refused_by_any_name(key):
    raw = {"charts": {"c": {"data": "dataframe/rates", "y": ["ten"], key: [0, 1]}}}
    textcharts.expand(raw)
    with pytest.raises(textcharts.TextChartError, match="`shown_by` with these limits"):
        textcharts.read_spec("c", raw["charts"]["c"])


def test_a_sentence_is_not_put_on_the_line_to_type(sandbox, monkeypatch):
    from chartbook import export_tex

    study = _study(sandbox, "store")
    _typed(study, "run")
    monkeypatch.setenv("CHARTBOOK_STORE", str(sandbox / "nothing"))
    sourcing._read.clear()
    warned: list = []
    export_tex._draw_its_charts(study, load_manifest(study), warned)
    lines = "\n".join(warned).splitlines()
    assert "The chart is exported as it was drawn before." in "\n".join(warned)
    assert not [one for one in lines if one.startswith("  ") and "The chart is exported" in one], lines


def test_a_glyph_that_is_lacking_is_told_by_the_title_as_it_is_read(tmp_path):
    folder = _rates(tmp_path / "own", RATES.replace('"10-year"', '"\U00013000"') + CHART.format(at="").replace('"Yields and jobs"', '"The yields of government bonds and the number of jobs in every month of the year"'))
    with pytest.warns(UserWarning, match="empty box") as told:
        textcharts.draw(folder)
    assert not [one for one in told if "<br>" in str(one.message)]


# --- get-docs, and what a claim comes from --------------------------------------------------------


@pytest.mark.parametrize("how", ["own", "store"])
def test_get_docs_of_a_chart_says_what_it_draws(sandbox, how):
    """It had the name, the ID and the snapshot alone, and it is what an agent asks first."""
    chart = CHART.replace('y = ["ten", "two"]', 'y.ten = {{}}\ny.slope = "ten - two"')
    if how == "own":
        study = _rates(sandbox / "own", RATES + chart.format(at=""))
        _commit(study)
    else:
        study = _study(sandbox, how, chart)
    _typed(study, "run")
    _commit(study)
    _typed(study, "run", "--snapshot")
    whole = "bank/macro" if how == "own" else "bank/study"
    done = CliRunner().invoke(main, ["get-docs", f"{whole}:chart/mine"])
    assert done.exit_code == 0, done.output
    for said in (
        "- Drawn from: bank/macro:rates\n", "- Shaded: Recession (", "- Sources: FRED, ICE, NBER\n", "## Lines\n",
        "| ten | 10-year | ten | pct | left |\n", "| slope | slope | ten - two | pp | left |\n", "| jobs | Jobs | jobs | count:k | right |\n",
    ):
        assert said in done.output, done.output
    answered = json.loads(CliRunner().invoke(main, ["get-docs", f"{whole}:chart/mine", "--json"]).stdout)
    assert answered["result"]["text"] == done.stdout


@pytest.mark.parametrize("claim", ["peak", "steep"])
def test_a_claim_comes_from_what_it_shows_and_what_it_cites(sandbox, claim):
    """In the form that the docs teach, with no `depends_on`, its page had no "Derived from" and the audit drew no tree."""
    folder = _rates(sandbox / "own", RATES + CHART.format(at="") + CLAIM + SHOWN)
    _commit(folder)
    _typed(folder, "run")
    (record,) = [one for one in index.build_index(load_manifest(folder))["records"] if one.get("id") == f"bank/macro:claim/{claim}"]
    assert record["inputs"] == ["bank/macro:chart/mine"]
    done = CliRunner().invoke(main, ["audit", f"claim/{claim}", "--project-dir", str(folder), "--json"])
    (audited,) = json.loads(done.stdout)["result"]["assets"]
    assert {"bank/macro:dataframe/rates", "bank/macro:dataframe/recessions", "bank/macro:chart/mine"} <= {one["id"] for one in audited["cone"]}, audited


def test_a_claim_of_another_project_comes_from_what_it_shows_there(sandbox):
    chart = '[charts.mine]\ndata = "bank/macro:dataframe/rates"\ny = ["ten"]\n[claims.ours]\nname = "Ours"\nbody = "Up, [1.5](cb:bank/macro:claim/level#rate)."\n'
    rates = _rates(sandbox / "rates", RATES + '\n[claims.level]\nname = "Level"\nbody = "At [1.5](#rate), from [1.5](cb:chart/theirs#ten/2020-01-01)."\ndata.rate = { value = 1.5, unit = "pct" }\n')
    _commit(rates)
    _typed(rates, "run", "--snapshot")
    for how in ("store", "git"):
        study = _study(sandbox, how, chart)
        _typed(study, "run")
        done = CliRunner().invoke(main, ["audit", "claim/ours", "--project-dir", str(study), "--json"])
        (audited,) = json.loads(done.stdout)["result"]["assets"]
        assert {"bank/macro:claim/level", "bank/macro:chart/theirs", "bank/macro:dataframe/rates"} <= {one["id"] for one in audited["cone"]}, (how, audited)


def test_two_claims_that_cite_each_other_end_the_walk(sandbox):
    folder = _rates(sandbox / "own", RATES + '[claims.a]\nname = "A"\nbody = "[1](#v) and [2](cb:claim/b#v)"\ndata.v = 1\n[claims.b]\nname = "B"\nbody = "[2](#v) and [1](cb:claim/a#v)"\ndata.v = 2\n')
    _commit(folder)
    _typed(folder, "run")
    for asked in (["audit"], ["audit", "claim/a"], ["docs", "build", "-f"]):
        _typed(folder, *asked)
    tree = _typed(folder, "audit", "claim/a")
    assert "not found" not in tree and "claim/a   above" in tree, "the claim that was asked for is not in its own tree"


def test_a_claim_is_not_said_to_have_changed_for_what_its_index_says_more(sandbox):
    """A snapshot of 0.9.2 holds of a claim's inputs its `depends_on` alone: the same claim, by this version, is unchanged."""
    folder = _rates(sandbox / "own", RATES + CHART.format(at="") + CLAIM + SHOWN)
    _commit(folder)
    _typed(folder, "run")
    now = index.build_index(load_manifest(folder))
    before = {**now, "records": [{k: v for k, v in one.items() if one.get("kind") != "Claim" or k not in ("inputs", "pinned_inputs")} for one in now["records"]]}
    assert indexdiff.diff(before, now).empty
    other = {**now, "records": [{**one, "inputs": ["bank/macro:dataframe/other"]} if one.get("kind") == "Claim" else one for one in now["records"]]}
    assert {one.kind for one in indexdiff.diff(before, other).changed} == {"Claim"}


def test_a_catalog_says_what_the_claims_of_an_older_snapshot_come_from(sandbox, monkeypatch):
    """The index that 0.9.2 wrote has the `depends_on` of a claim alone: `audit` added what its text cites, and the catalog's page had no "Derived from"."""
    from chartbook import hubs, snapshot
    from chartbook.multi_store import Stores

    folder = _rates(sandbox / "own", RATES + CHART.format(at="") + CLAIM + SHOWN)
    _commit(folder)
    _typed(folder, "run", "--snapshot")

    def derived() -> dict:
        records = [{"kind": "Pipeline", "id": "bank/macro", "ref": {"name": "bank/macro", "kind": "pipeline"}}]
        hubs.enrich(records, Stores.configured(sandbox / "catalog.toml"))
        return {one["id"]: one["inputs"] for one in records if one["kind"] == "Claim"}

    now, stored = derived(), snapshot.stored_index
    assert now == {"bank/macro:claim/peak": ["bank/macro:chart/mine"], "bank/macro:claim/steep": ["bank/macro:chart/mine"]}

    def as_0_9_2_wrote_it(*asked) -> tuple:
        records, why = stored(*asked)
        return [{key: value for key, value in one.items() if one.get("kind") != "Claim" or key not in ("inputs", "pinned_inputs")} for one in records], why

    monkeypatch.setattr(snapshot, "stored_index", as_0_9_2_wrote_it)
    assert derived() == now


def test_a_mode_that_is_gone_from_the_manifest_is_not_asked_to_be_removed(sandbox):
    """It is in the lockfile until the pin is made again, which is the one step that is left."""
    rates = _rates(sandbox / "rates", RATES + '\n[claims.level]\nname = "Level"\nbody = "At [1.5](#rate)."\ndata.rate = 1.5\n')
    _commit(rates)
    study = _study(sandbox, "results", '[claims.ours]\nname = "Ours"\nbody = "See [the rates](cb:bank/macro:dataframe/rates)."\n')
    _typed(study, "lock", "inputs")
    manifest = study / "chartbook.toml"
    was = manifest.read_text(encoding="utf-8") + CHART.format(at="bank/macro:")

    def told(*asked: str) -> str:
        said = _typed(study, *asked, code=1)
        assert "un `chartbook lock inputs --update bank/macro` to pin a full snapshot." in said, said
        return said

    for asked in (["charts", "draw"], ["run", "--check"]):
        _write(manifest, was)
        assert 'Remove mode = "results"' in told(*asked)
        _write(manifest, was.replace(', mode = "results"', ""))
        without = told(*asked)
        assert "Remove mode" not in without and "[dependencies] declares" not in without
        assert 'chartbook.lock still has the pin of \'bank/macro\' that was made with mode = "results"' in without


@pytest.mark.parametrize("entry", [
    'y = ["ten", "two"]', 'y.slope = "ten - two"', 'y.ten = { label = "Ten" }\ny2.wide = { formula = "100 * (ten - two)", unit = "bps" }', 'y = ["two"]\ny2.more = { column = "jobs", label = "Jobs" }',
    'pivot = { on = "which", values = "value" }\ny.a = { unit = "pct" }\ny.b = { unit = "pct" }\ny.less = "a - b"',
    'pivot = { on = "which", values = "value" }\ny.us = { column = "a", unit = "pct" }\ny.it = { column = "b", unit = "pct" }\ny.gap = "us - it"', 'pivot = { on = "which", values = "ten" }\ny = ["a", "b"]',
])
def test_what_a_review_covers_is_what_the_figure_prints(entry):
    """The words are worked out twice, with the data and without them: the two say one thing, or a review covers what nobody sees."""
    import tomli

    days = [date(2020, month, 1) for month in range(1, 7)]
    frame = pl.DataFrame({
        "date": [day for day in days for _ in "ab"], "which": ["a", "b"] * 6, **{key: [float(at) for at in range(12)] for key in ("ten", "two", "jobs", "value")},
    })
    frame = frame if "pivot" in entry else frame.unique("date", keep="first")
    dataframe = {"date_col": "date", "series": {"ten": {"name": "10-year", "unit": "pct"}, "two": {"unit": "pct"}, "jobs": {"unit": "count:k"}}}
    chart = {"data": "dataframe/rates", **dict(zip(("path", "preview_path"), textcharts.paths_of("mine"))), **tomli.loads(entry)}
    figure = textcharts.make_figure("mine", chart, frame, dataframe)
    drawn = {one["meta"]["series"]: (one["name"].removesuffix(textcharts.ON_THE_RIGHT), one["meta"].get("unit")) for one in figure["data"]}
    words = textcharts.drawn_words("mine", chart, dataframe)
    assert {key: (one["name"], one["unit"]) for key, one in words["lines"].items()} == drawn
