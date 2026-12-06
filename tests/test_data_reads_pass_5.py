"""Data-read bugs found by the fifth overnight pass (2026-12-05).

- ``data.sql``, and ``data.load`` of a DuckDB source, gave a time-zone column
  in the zone of the machine reading it: the same snapshot and query gave
  other hours, and other dates, elsewhere.
"""

import time
from datetime import datetime
from pathlib import Path

import polars as pl
import pytest

from chartbook import data

needs_tzset = pytest.mark.skipif(not hasattr(time, "tzset"), reason="the machine's zone is set by TZ only where time.tzset is")


@pytest.fixture
def in_tokyo(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _pipeline(tmp_path: Path, body: str) -> Path:
    folder = tmp_path / "p"
    (folder / "_data").mkdir(parents=True)
    (folder / "chartbook.toml").write_text('[project]\nid = "r"\nname = "R"\n\n' + body, encoding="utf-8")
    return folder


@needs_tzset
def test_sql_over_a_time_zone_column_is_the_same_on_every_machine(tmp_path, in_tokyo):
    folder = _pipeline(tmp_path, '[dataframes.ts]\npath = "./_data/ts.parquet"\n')
    stamps = pl.Series("t", [datetime(2020, 1, 1, 10), datetime(2020, 1, 1, 23)]).dt.replace_time_zone("America/New_York")
    pl.DataFrame([stamps]).write_parquet(folder / "_data" / "ts.parquet")
    got = data.sql("select cast(t as date) d, hour(t) h, t from {ts} order by t", project_dir=folder).collect()
    assert got["h"].to_list() == [15, 4]  # UTC's hours, not Tokyo's (0 and 13)
    assert [str(d) for d in got["d"].to_list()] == ["2020-01-01", "2020-01-02"]
    assert got["t"].dtype == pl.Datetime("us", "UTC")
    # The same instants as data.load reads
    loaded = data.load("ts", project_dir=folder).collect()["t"].dt.convert_time_zone("UTC")
    assert got["t"].to_list() == loaded.to_list()


@needs_tzset
def test_a_duckdb_sources_time_zone_column_reads_in_utc(tmp_path, in_tokyo):
    import duckdb

    folder = _pipeline(tmp_path, '[sources.local]\nbackend = "duckdb"\nurl = "duckdb:///_data/db.duckdb"\n\n[dataframes.ts]\nsource = "local"\ntable = "ts"\n')
    connection = duckdb.connect(str(folder / "_data" / "db.duckdb"))
    connection.sql("create table ts as select TIMESTAMPTZ '2020-01-01 23:30:00+00' t")
    connection.close()
    loaded = data.load("ts", project_dir=folder).collect()
    assert loaded["t"].dtype == pl.Datetime("us", "UTC")
    assert loaded["t"].dt.date().to_list()[0].isoformat() == "2020-01-01"


def test_a_file_the_user_has_open_read_only_is_still_read(tmp_path):
    """Review: the zone set in the connect config made DuckDB refuse a second connection to the file."""
    import duckdb

    folder = _pipeline(tmp_path, '[sources.local]\nbackend = "duckdb"\nurl = "duckdb:///_data/db.duckdb"\n\n[dataframes.ts]\nsource = "local"\ntable = "ts"\n')
    connection = duckdb.connect(str(folder / "_data" / "db.duckdb"))
    connection.sql("create table ts as select TIMESTAMPTZ '2020-01-01 23:30:00+00' t")
    connection.close()
    mine = duckdb.connect(str(folder / "_data" / "db.duckdb"), read_only=True)
    try:
        assert data.load("ts", project_dir=folder).collect()["t"].dtype == pl.Datetime("us", "UTC")
        theirs = data.connect("local", project_dir=folder)
        duckdb.connect(str(folder / "_data" / "db.duckdb"), read_only=True).close()  # and the user's next one
        theirs.close()
    finally:
        mine.close()
