"""``chartbook lock inputs --update`` says that a column of another pipeline is in another unit than it was.

A provider went from percent to basis points and the numbers of a paper
were a hundred times off; the update said that earlier rows changed. Where
only the label moved, from ``pct`` to ``decimal``, the file was the same
one, and it said ``already pinned``.
"""

from __future__ import annotations

import json
import subprocess

import pytest
from click.testing import CliRunner

from chartbook.cli import main

UPSTREAM = """\
[project]
id = "bob/credit"
name = "Credit"

[dataframes.spreads]
name = "Spreads"
path = "./_data/spreads.parquet"
date_col = "date"
[dataframes.spreads.series.hy]
name = "High yield"
unit = "UNIT"
[dataframes.spreads.series.ig]
name = "Investment grade"
unit = "pct"
"""

READER = """\
[project]
id = "acme/p"
name = "P"

[dependencies]
"bob/credit" = { path = "../credit" }
"""


def git(folder, *command):
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *command], cwd=folder, check=True, capture_output=True)


def answer(monkeypatch, folder, *command):
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, list(command))
    assert result.exit_code == 0, result.output
    return result


@pytest.fixture
def projects(tmp_path, monkeypatch):
    pl = pytest.importorskip("polars")
    from datetime import date

    credit, reader = tmp_path / "credit", tmp_path / "p"

    def vintage(unit, scale):
        (credit / "chartbook.toml").write_text(UPSTREAM.replace("UNIT", unit), encoding="utf-8")
        (credit / "_data").mkdir(exist_ok=True)
        pl.DataFrame({"date": [date(2026, 1, 31), date(2026, 2, 28)], "hy": [3.1 * scale, 3.4 * scale], "ig": [0.9, 0.8]}).write_parquet(credit / "_data" / "spreads.parquet")
        git(credit, "add", "-A")
        git(credit, "commit", "-qm", f"{unit} {scale}", "--allow-empty")
        answer(monkeypatch, credit, "snapshot", "--as-is")

    credit.mkdir()
    reader.mkdir()
    (credit / ".gitignore").write_text("_data/\n", encoding="utf-8")
    git(credit, "init", "-q")
    (reader / "chartbook.toml").write_text(READER, encoding="utf-8")
    vintage("pct", 1)
    answer(monkeypatch, reader, "lock", "inputs")
    return vintage, reader


def test_a_column_that_went_from_percent_to_basis_points_is_said(projects, monkeypatch):
    vintage, reader = projects
    vintage("bps", 100)
    said = answer(monkeypatch, reader, "lock", "inputs", "--update").output
    assert "the unit of 'hy' was pct and is bps" in said and "earlier rows changed" in said, said
    assert "'ig'" not in said, said


def test_the_same_numbers_under_another_unit_are_said_though_the_file_is_the_same(projects, monkeypatch):
    vintage, reader = projects
    vintage("decimal", 1)
    said = answer(monkeypatch, reader, "lock", "inputs", "--update").output
    assert "already pinned" in said and "spreads: the unit of 'hy' was pct and is decimal" in said, said


def test_the_json_answer_has_it_too(projects, monkeypatch):
    vintage, reader = projects
    vintage("bps", 100)
    found = json.loads(answer(monkeypatch, reader, "lock", "inputs", "--update", "--json").stdout)["result"]
    [event] = [one for one in found["events"] if one["id"] == "bob/credit:dataframe/spreads"]
    assert event["what_changed"][0] == "the unit of 'hy' was pct and is bps", event
    assert event["what_changed"][1].startswith("earlier rows changed"), event


def test_nothing_is_said_of_units_that_stay(projects, monkeypatch):
    vintage, reader = projects
    vintage("pct", 2)
    assert "unit" not in answer(monkeypatch, reader, "lock", "inputs", "--update").output
