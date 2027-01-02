"""A time of day that a command prints says that it is in UTC where the column has a zone, and nothing where it has none.

Data that end at 15:55 in New York were locked as "through 2026-01-05T20:55:00". The record is in UTC, and the line did not say so.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

import polars as pl
import pytest
import tomli_w

from tests.test_a_teams_lockfile import _commit, _say_in, work  # noqa: F401 (work is a fixture)
from tests.test_lock_by_kind import _git

A_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?( UTC)?")


def _project(folder, manifest):
    folder.mkdir()
    _git(folder, "init", "-q", "-b", "main")
    (folder / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8")
    (folder / "README.md").write_text("# It\n", encoding="utf-8")
    (folder / ".gitignore").write_text("/_data/\n", encoding="utf-8")
    (folder / "_data").mkdir()


@pytest.mark.parametrize("zone", [None, "UTC", "America/New_York"])
def test_in_every_line_about_the_rows_of_a_table(work, monkeypatch, zone):  # noqa: F811
    data = {"ticks": {"path": "./_data/ticks.parquet", "date_col": "at", "docs": "Every five minutes."}}
    ticks, reader = work / "ticks", work / "reader"
    _project(ticks, {"project": {"id": "acme/ticks"}, "dataframes": data})
    _project(reader, {"project": {"id": "acme/reader"}, "dependencies": {"acme/ticks": {}}})

    def made(count, changed=0.0):
        at = pl.Series("at", [datetime(2026, 1, 5, 14, 30) + timedelta(minutes=5 * i) for i in range(count)], dtype=pl.Datetime("us"))
        if zone:
            at = at.dt.replace_time_zone("UTC").dt.convert_time_zone(zone)
        pl.DataFrame({"at": at, "price": [changed + i for i in range(count)]}).write_parquet(ticks / "_data/ticks.parquet")

    said = {}

    def say(what, folder, line, code=0):
        said[what] = " ".join(_say_in(folder, monkeypatch, line, code).split())

    made(78)
    say("locked", ticks, "lock outputs --as-is")
    _commit(ticks)
    say("first snapshot", ticks, "snapshot --as-is")
    say("pinned", reader, "lock inputs")
    made(90)
    say("more rows", ticks, "lock --check")
    say("more rows, by date", ticks, "lock --check --strict-dates", 1)
    say("taken", ticks, "lock outputs --update --as-is")
    _commit(ticks)
    say("second snapshot", ticks, "snapshot --as-is")
    say("moved", reader, "lock inputs --update")
    made(60, changed=1.0)
    say("other rows", ticks, "lock --check", 1)
    say("other rows taken", ticks, "lock outputs --update --as-is")
    _commit(ticks)
    say("third snapshot", ticks, "snapshot --as-is")
    say("moved to fewer", reader, "lock inputs --update")

    found = {what: [match for match in A_TIME.finditer(text) if f"between {match[0]}" not in text] for what, text in said.items()}
    for what in ("locked", "more rows", "more rows, by date", "taken", "second snapshot", "moved", "other rows", "moved to fewer"):
        assert found[what], (what, said[what])
    for what, times in found.items():
        assert all(bool(one[1]) is bool(zone) for one in times), (what, said[what])
    assert ("through 2026-01-05T20:55:00" + (" UTC" if zone else "")) in said["locked"]


def test_a_date_has_none():
    from chartbook.rowhash import stamp_said

    assert stamp_said("2026-01-05", pl.Datetime("us", "America/New_York")) == "2026-01-05" and stamp_said(None) == ""
