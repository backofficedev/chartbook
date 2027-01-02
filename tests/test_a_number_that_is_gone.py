"""A number that a text cites and whose stored value is gone: the last observation was dropped, a column was renamed, the chart cannot be drawn.

A review of such a text holds no more, as where the number changed, and each
place that says how reviews or numbers stand says so. A file or a chart that
is only not built on this computer is another thing: nothing is known then,
and the review stands.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import textcharts
from chartbook.cli import main
from tests.fixtures import use_site

MANIFEST = """\
[project]
id = "acme/jobs"
name = "Jobs"
tex_files = ["paper.tex"]

[dataframes.jobs]
name = "Jobs"
path = "./_data/jobs.parquet"
date_col = "date"
sources = ["BLS"]
docs = "Payrolls."
series.added = { name = "Added", unit = "pct" }

[charts.jobs]
name = "Jobs added"
docs = "By month."
data = "dataframe/jobs"
y = ["added"]

[tables.jobs]
name = "Jobs"
path = "./tables/jobs.csv"
key_cols = ["month"]
units = { added = "pct" }
depends_on = ["dataframe/jobs"]

[claims.base]
name = "May"
body = "It was strong."
data_path = "./claims/base.toml"
depends_on = ["dataframe/jobs"]

[claims.said]
name = "What is said"
body = "Employers added [CITED](LINK), a strong month."
depends_on = []

[notes.outlook]
name = "Outlook"
path = "./notes/outlook.md"
"""
POINT, CELL, VALUE = "cb:chart/jobs#added/2027-05-31", "cb:table/jobs#2027-05/added", "cb:claim/base#added"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _data(folder: Path, last, *, column: str = "added") -> None:
    """The months, wherever a build writes them; the last is left out where it is ``...``."""
    months = [("2027-04-30", 4.0), ("2027-05-31", last)][: 1 if last is ... else 2]
    frame = pl.DataFrame({"date": [one for one, _ in months], column: [one for _, one in months]}, schema={"date": pl.String, column: pl.Float64})
    (folder / "_data").mkdir(exist_ok=True)
    frame.with_columns(pl.col("date").str.to_date()).write_parquet(folder / "_data/jobs.parquet")
    nothing = last is None or last is ... or last != last
    _write(folder / "tables/jobs.csv", f"month,{column}\n" + "".join(f"{day[:7]},{'' if day > '2027-05' and nothing else one}\n" for day, one in months))
    _write(folder / "claims/base.toml", "other = 1\n" if nothing or column != "added" else f'added = {{ value = {last}, unit = "pct" }}\n')


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    _write(path, text.replace(old, new))


def _run(folder: Path, *typed: str, code: int = 0) -> str:
    ran = CliRunner().invoke(main, [*typed, "--project-dir", str(folder)])
    assert code is None or ran.exit_code == code, ran.output
    return ran.output


def _commit(folder: Path) -> None:
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "-qm", "x", "--allow-empty"]):
        subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)


def _project(folder: Path, link: str) -> Path:
    """Jobs, with a claim and a note that cite the number of May by *link*, both read and approved."""
    _write(folder / "chartbook.toml", MANIFEST.replace("CITED", "4.2%").replace("LINK", link))
    _write(folder / "README.md", "# Jobs\n")
    _write(folder / ".gitignore", "_data/\n_output/\n_docs/\n")
    _write(folder / "notes/outlook.md", f"# Outlook\n\nMay was strong: [4.2%]({link}).\n")
    _write(folder / "paper.tex", "\\cbcheck{4.2\\%%}{%s}\n" % link.removeprefix("cb:").replace("#", "\\#"))
    _data(folder, 4.2)
    textcharts.draw(folder)
    _commit(folder)
    for asset in ("claim/said", "note/outlook"):
        _run(folder, "review", "add", asset, "--scope", "text", "--verdict", "approved", "--set", "reviewer=ana-agent")
    _commit(folder)
    return folder


def _said_everywhere(folder: Path) -> dict[str, dict[str, bool]]:
    """Of the claim and the note, whether each place says that the review of the text holds; and whether a build and a snapshot warn of their numbers."""
    use_site(writer="react")
    listed = json.loads(CliRunner().invoke(main, ["review", "ls", "--json", "--project-dir", str(folder)]).stdout)["result"]["assets"]
    audited = _run(folder, "audit", "claim/said", code=None), _run(folder, "audit", "note/outlook", code=None)
    site = folder.parent / "site"
    built = _run(folder, "docs", "build", "-f", str(site), code=None)
    refused = "chart/jobs is not drawn: " in built  # no page is built with a chart that cannot be drawn of its data
    records = [] if refused else json.loads((site / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]
    _commit(folder)
    taken = _run(folder, "snapshot", "--as-is")
    checked = _run(folder, "run", "--check", "--allow-untracked", code=None)
    found = {}
    for asset, audit in zip(("claim/said", "note/outlook"), audited):
        badge = next((one for one in records if one["id"] == f"acme/jobs:{asset}"), {}).get("review", {}).get("words", "refused")
        found[asset] = {
            "review ls": next(one for one in listed if one["id"].endswith(asset))["text_review"] == "current",
            "audit": "the review of its text is out of date" not in audit and "text reviewed by" in audit,
            "the site": badge.startswith("Reviewed"),
            "review add": "whose stored value is gone" not in (said := _run(folder, "review", "add", asset, "--scope", "text", "--verdict", "approved", "--set", "reviewer=bo-agent", code=None))
            and "the data says" not in said,
        }
    found["warned"] = {
        "docs build": refused or bool(re.search(r"1 number cited in \S+ (is not the stored|has a stored value that is gone)|2 numbers cited in .* (are not the stored|have stored values that are gone)|[12] broken `cb:`", built)),
        "snapshot": "cited in" in taken,
        "run --check": bool(re.search(r"\d problems? in", checked)),
    }
    return found


def _agree(found: dict, holds: bool) -> None:
    assert found["claim/said"] == found["note/outlook"] == dict.fromkeys(found["claim/said"], holds), json.dumps(found, indent=1)


def _without_its_entry(table: str):
    def change(folder: Path) -> None:
        text = (folder / "chartbook.toml").read_text(encoding="utf-8")
        _write(folder / "chartbook.toml", re.sub(rf"\[{table}\]\n.*?\n\n", "", text, flags=re.S))
    return change


#: Each way that a stored value goes, or moves, and the links whose number it is
GOES = {
    "another number": (lambda folder: _data(folder, 3.9), (POINT, CELL, VALUE)),
    "empty": (lambda folder: _data(folder, None), (POINT, CELL, VALUE)),
    "not a number": (lambda folder: _data(folder, float("nan")), (POINT,)),
    "its row dropped": (lambda folder: _data(folder, ...), (POINT, CELL, VALUE)),
    "its column renamed": (lambda folder: _data(folder, 4.2, column="jobs_added"), (POINT, CELL, VALUE)),
    "a chart that is refused": (lambda folder: _replace(folder / "chartbook.toml", 'y = ["added"]', 'y.added = "added / nothing"'), (POINT,)),
    "a line taken out of the chart": (lambda folder: _replace(folder / "chartbook.toml", 'y = ["added"]', 'y.other = "added * 2"'), (POINT,)),
    "a file cut short": (lambda folder: _write(folder / "claims/base.toml", "added = {"), (VALUE,)),
    "the chart taken out": (_without_its_entry("charts.jobs"), (POINT,)),
    "the table taken out": (_without_its_entry("tables.jobs"), (CELL,)),
    "the claim taken out": (_without_its_entry("claims.base"), (VALUE,)),
}


@pytest.mark.parametrize("how, link", [(how, link) for how, (_, links) in GOES.items() for link in links])
def test_a_text_is_not_reviewed_while_the_value_of_a_number_it_cites_moved_or_is_gone(tmp_path, how, link):
    folder = _project(tmp_path / "jobs", link)
    GOES[how][0](folder)
    found = _said_everywhere(folder)
    _agree(found, holds=False)
    assert all(found["warned"].values()), json.dumps(found, indent=1)


#: Each way that the file of a value is not here, as in a fresh clone, which says nothing of the value
NOT_HERE = {
    "a chart not drawn": ("_output", POINT),
    "a chart and its data not built": ("_data _output", POINT),
    "a table not built": ("tables", CELL),
    "a claim not built": ("claims", VALUE),
}


@pytest.mark.parametrize("how", NOT_HERE)
def test_a_review_stands_where_the_value_is_only_not_built_here(tmp_path, how):
    import shutil

    folders, link = NOT_HERE[how]
    folder = _project(tmp_path / "jobs", link)
    for name in folders.split():
        shutil.rmtree(folder / name)
    listed = json.loads(CliRunner().invoke(main, ["review", "ls", "--json", "--project-dir", str(folder)]).stdout)["result"]["assets"]
    assert {one["id"]: one["text_review"] for one in listed if one["id"].endswith(("claim/said", "note/outlook"))} == {"acme/jobs:claim/said": "current", "acme/jobs:note/outlook": "current"}
    assert "stored value is gone" not in _run(folder, "review", "ls")


@pytest.mark.parametrize("link, files", [
    (POINT, ["_data/jobs.parquet"]), (POINT, ["_data/jobs.parquet", "_output/charts/jobs.html"]), (CELL, ["tables/jobs.csv"]), (VALUE, ["claims/base.toml"]),
], ids=["data of a chart", "a chart and its data", "a table", "a claim"])
def test_a_review_stands_where_the_file_is_a_git_lfs_pointer_that_is_not_fetched(tmp_path, link, files):
    folder = _project(tmp_path / "jobs", link)
    for name in files:
        _write(folder / name, "version https://git-lfs.github.com/spec/v1\noid sha256:" + "0" * 64 + "\nsize 12345\n")
    said = _run(folder, "review", "ls")
    assert "Nothing to review: 2 texts hold." in said, said


# --- a number of another project --------------------------------------------------------------

READER = """\
[project]
id = "acme/reader"
name = "Reader"

[claims.said]
name = "What is said"
body = "Employers added [4.2%](LINK), a strong month."
depends_on = []

[notes.outlook]
name = "Outlook"
path = "./notes/outlook.md"

[dependencies]
"acme/jobs" = {}
"""


@pytest.fixture(params=[POINT, CELL, VALUE], ids=["a point", "a cell", "a value"])
def reader(tmp_path, request) -> tuple[Path, Path]:
    """Jobs with a snapshot, and a project that pins it and cites it in a claim and a note, both approved."""
    link = request.param.replace("cb:", "cb:acme/jobs:")
    jobs, here = _project(tmp_path / "jobs", request.param), tmp_path / "reader"
    _run(jobs, "snapshot", "--as-is")
    _write(here / "chartbook.toml", READER.replace("LINK", link))
    _write(here / "README.md", "# Reader\n")
    _write(here / "notes/outlook.md", f"# Outlook\n\nMay was strong: [4.2%]({link}).\n")
    _run(here, "lock", "inputs")
    for asset in ("claim/said", "note/outlook"):
        _run(here, "review", "add", asset, "--scope", "text", "--verdict", "approved", "--set", "reviewer=ana-agent")
    return jobs, here


def _holds(folder: Path) -> set[str]:
    listed = json.loads(CliRunner().invoke(main, ["review", "ls", "--json", "--project-dir", str(folder)]).stdout)["result"]["assets"]
    return {one["text_review"] for one in listed if one["id"].endswith(("claim/said", "note/outlook"))}


def test_a_number_of_another_project_is_gone_once_the_pin_has_it_no_more(reader):
    jobs, here = reader
    assert _holds(here) == {"current"}
    _data(jobs, ...)
    textcharts.draw(jobs)
    _commit(jobs)
    _run(jobs, "snapshot", "--as-is")
    assert _holds(here) == {"current"}  # the pin is where it was
    _run(here, "lock", "inputs", "--update")
    assert _holds(here) == {"out of date"}


def test_a_number_of_a_project_that_is_no_dependency_any_more_is_gone_and_is_said_once(reader):
    _, here = reader
    _replace(here / "chartbook.toml", '[dependencies]\n"acme/jobs" = {}\n', "")
    assert _holds(here) == {"out of date"}
    said = _run(here, "run", "--check", code=1)
    assert said.count("is not declared in [dependencies]") == 2, said


def test_a_review_stands_where_the_store_here_has_not_what_is_pinned(reader, tmp_path, monkeypatch):
    _, here = reader
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "another store"))
    assert _holds(here) == {"current"}
