"""A review's ``reviewed_at`` is a day, or a day and a time: ``yesterday`` is refused where a review is written and where one is read.

``chartbook review add ... --set reviewed_at=yesterday`` was written, and
every command read it. It told nobody when the review was made, and which
of a person's reviews was the last was left to the order of the files.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, reviews
from chartbook.cli import main

SAID = 'reviewed_at = "yesterday" is no date. Write the day, 2026-12-01, or a time with its zone, 2026-12-01T10:00:00Z.'


@pytest.fixture
def paper(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    folder = tmp_path / "paper"
    folder.mkdir()
    (folder / "chartbook.toml").write_text(tomli_w.dumps({
        "project": {"id": "ann/rates", "name": "Rates", "description": "A small paper project."},
        "claims": {"slope": {"name": "Slope", "body": "A [79 bps](#slope) positive slope.", "data": {"slope": {"value": 79.0, "unit": "bps"}}}},
    }), encoding="utf-8", newline="\n")
    return folder


def _run(folder, *arguments):
    return CliRunner().invoke(main, [*arguments, "--project-dir", str(folder)], catch_exceptions=False)


def _add(folder, *more):
    return _run(folder, "review", "add", "claim/slope", "--scope", "text", "--set", "reviewer=bob", *more)


@pytest.mark.parametrize("date", [
    "2026-12-01", "2026-12-01T10:00:00Z", "2026-12-01T10:00", "2026-12-01 10:00:00+05:30", "2026-12-01T10:00:00.25-0600", " 2026-12-01 ",
    dt.date(2026, 12, 1), dt.datetime(2026, 12, 1, 10), dt.datetime(2026, 12, 1, 10, tzinfo=dt.timezone.utc), None,
])
def test_a_day_or_a_time_is_a_date(date):
    assert reviews.no_date_said(date) is None


@pytest.mark.parametrize("date", [
    "yesterday", "last Tuesday", "", "2026-13-01", "2026-02-30", "2026-12-01T25:00:00Z", "2026-12-01T10:00:00+99:00", "12/01/2026", "1 Dec 2026", "2026",
    2026, 20261201, 1.5, True, dt.time(10, 0), ["2026-12-01"], {"day": "2026-12-01"},
])
def test_what_is_no_date_is_said(date):
    assert "is no date. Write the day, 2026-12-01" in reviews.no_date_said(date)


def test_a_review_with_no_date_in_its_date_is_not_written(paper):
    for more in (["--verdict", "approved"], []):  # said before the verdict it lacks: the line to type has the date again
        said = _add(paper, *more, "--set", "reviewed_at=yesterday")
        assert said.exit_code == 1 and f"{SAID} Left out, it is the time now." in " ".join(said.output.split()) and "no verdict" not in said.output, said.output
    assert not (paper / "reviews").exists()
    answer = json.loads(_run(paper, "review", "add", "claim/slope", "--scope", "text", "--verdict", "approved", "--set", "reviewed_at=yesterday", "--json").stdout)
    assert not answer["ok"] and SAID in f"{answer['error']['message']} {answer['error']['hint']}"
    for given in (["--set", "reviewed_at=2026-12-01"], ["--set-toml", "reviewed_at=2026-12-02"], ["--set-toml", "reviewed_at=2026-12-03T10:00:00Z"]):
        assert _add(paper, "--verdict", "approved", *given).exit_code == 0
    assert [r["reviewed_at"] for r in reviews.tomlfile.read(paper / "reviews" / "slope.toml")["review"][:1]] == ["2026-12-01"]


def test_a_review_file_with_no_date_in_a_date_is_refused_by_every_reader(paper):
    assert _add(paper, "--verdict", "approved", "--set", "reviewed_at=2026-12-01").exit_code == 0
    file = paper / "reviews" / "slope.toml"
    file.write_text(file.read_text(encoding="utf-8").replace('"2026-12-01"', '"yesterday"'), encoding="utf-8", newline="\n")
    for command in (["audit"], ["review", "ls"], ["run", "--check"], ["review", "add", "claim/slope", "--scope", "text", "--verdict", "approved", "--set", "reviewer=cy"]):
        said = _run(paper, *command)
        words = " ".join(said.output.split()).replace("slope.toml: [reviews] ", "slope.toml: ")  # a check names the table of each problem
        assert said.exit_code == 1 and "slope.toml: review[0]" in words and SAID in words, (command, said.output)
    assert "No review of ann/rates is counted until it can be read" in _run(paper, "audit").output
    assert file.read_text(encoding="utf-8").count("[[review]]") == 1


def test_a_dependencys_own_review_is_read_whatever_its_date():
    """Who adopts it cannot mend it: it is read with a time that is not known, as one with none."""
    parsed = {"review": [{"asset": "claim/slope", "target_hash": "sha256:" + "a" * 64, "verdict": "approved", "reviewed_at": "yesterday"}]}
    (theirs,) = reviews._ReviewReader("ann/up", {}, None, adopted=True).entries(parsed, "a.toml", "a.toml", "./a.toml")
    assert theirs.fields["reviewed_at"] == "yesterday"
    with pytest.raises(ValueError, match="is no date"):
        reviews._ReviewReader("ann/up", {}, None).entries(parsed, "a.toml", "a.toml", "./a.toml")
