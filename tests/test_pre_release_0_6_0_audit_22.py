"""Regression tests for the nineteenth pre-release 0.6.0 audit: what a rows hash takes, and what a manifest may name."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, formats, rowhash, standins
from chartbook.cli import main
from chartbook.rowhash import Table
from tests.fixtures import commit_pipeline


def _written(folder: Path, frames: list, under: str = "f{}.parquet") -> Path:
    """A folder of parquet files, one for each frame, in order; *under* names each by its place."""
    for place, frame in enumerate(frames):
        file = folder / under.format(place)
        file.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(frame, pa.Table):
            pq.write_table(frame, file)
        else:
            frame.write_parquet(file)
    return folder


def _reader(path) -> pl.DataFrame:
    """The whole table as ChartBook's reader gives it; what it raises where it refuses the table."""
    return formats.scan(str(path)).collect()


#: Folders the reader refuses: a later file is not read beside the first.
REFUSED = {
    "a column the first file has not": [pl.DataFrame({"x": [1, 2]}), pl.DataFrame({"x": [3, 4], "y": ["a", "b"]})],
    "a column the first file has, missing": [pl.DataFrame({"x": [1, 2], "y": ["a", "b"]}), pl.DataFrame({"x": [3, 4]})],
    "whole numbers of two widths": [
        pl.DataFrame({"x": pl.Series([1], dtype=pl.Int32)}), pl.DataFrame({"x": pl.Series([3], dtype=pl.Int64)}),
    ],
    "times in two units": [
        pl.DataFrame({"t": pl.Series([dt.datetime(2020, 1, 1)], dtype=pl.Datetime("ms"))}),
        pl.DataFrame({"t": pl.Series([dt.datetime(2021, 1, 1)], dtype=pl.Datetime("ns"))}),
    ],
    "text and a category": [pl.DataFrame({"s": ["a"]}), pa.table({"s": pa.array(["c"]).dictionary_encode()})],
    "a first file with no rows and other types": [
        pl.DataFrame({"x": pl.Series([], dtype=pl.String)}), pl.DataFrame({"x": [1]}),
    ],
}

#: Folders the reader reads, though their files' footers do not say the same.
READ = {
    "columns in another order": [pl.DataFrame({"x": [1], "y": [2]}), pl.DataFrame({"y": [3], "x": [4]})],
    "a column with no value and no type": [pl.DataFrame({"x": [1, 2]}), pa.table({"x": pa.nulls(2)})],
    "text held two ways": [
        pa.table({"s": pa.array(["a"], pa.string())}), pa.table({"s": pa.array(["c"], pa.large_string())}),
    ],
    "a later file with no rows and other columns": [
        pl.DataFrame({"x": [1]}), pl.DataFrame({"x": pl.Series([], dtype=pl.String), "y": pl.Series([], dtype=pl.Int64)}),
        pl.DataFrame({"x": [2]}),
    ],
    "categories of two dictionaries": [
        pa.table({"s": pa.array(["c", "d"]).dictionary_encode()}), pa.table({"s": pa.array(["z", "c"]).dictionary_encode()}),
    ],
}


class TestARowsHashTakesWhatTheReaderTakes:
    """A table the reader refuses has no rows hash; one it reads is hashed as it reads it.

    Found by the nineteenth audit: the hash took a table's columns from
    its first file, read each other file by itself, and passed over what
    a file had beside them. A table kept as a file a day, whose files had
    one more column from some day on, was refused by ``data.load``, had a
    rows hash all the same, and a revision of that column was said to be
    ``the same rows, in other bytes``.
    """

    @pytest.mark.parametrize("what", sorted(REFUSED))
    @pytest.mark.parametrize("under", ["f{}.parquet", "k={}/part.parquet"])
    def test_a_folder_the_reader_refuses_has_no_rows_hash(self, tmp_path, what, under):
        folder = _written(tmp_path / "t", REFUSED[what], under)
        with pytest.raises(pl.exceptions.PolarsError):
            _reader(folder)
        with pytest.raises(rowhash.NotHashed, match="its files are not read as one table") as refused:
            rowhash.hash_rows(Table(str(folder)))
        assert not isinstance(refused.value, rowhash.NotRead)  # so that a record says why, and a snapshot says it
        # Each file by its path in the table: a folder's files may all have one name
        first, later = (under.format(0), under.format(1))
        assert f"its first file, {first}," in str(refused.value) and f"refuses {later} beside it" in str(refused.value)
        # And no option of polars' that ChartBook's reader cannot be given
        assert "hint" not in str(refused.value) and "missing_columns" not in str(refused.value)
        said = rowhash.fields_of(Table(str(folder)))
        assert set(said) == {"not_hashed"} and "\n" not in said["not_hashed"] and str(tmp_path) not in said["not_hashed"]

    @pytest.mark.parametrize("what", sorted(READ))
    @pytest.mark.parametrize("under", ["f{}.parquet", "k={}/part.parquet"])
    def test_a_folder_the_reader_reads_is_hashed_as_it_reads_it(self, tmp_path, what, under):
        folder = _written(tmp_path / "t", READ[what], under)
        whole = _reader(folder)
        record = rowhash.hash_rows(Table(str(folder)))
        assert record.rows == {rowhash.ALL: rowhash.hash_frame(whole)} and record.row_count == whole.height

    def test_two_tables_that_differ_in_that_column_no_longer_have_one_hash(self, tmp_path):
        """What was wrong: the three hashed the same, and only the third is a table the reader reads."""
        one = _written(tmp_path / "one", [pl.DataFrame({"x": [1, 2]}), pl.DataFrame({"x": [3, 4], "y": ["A", "B"]})])
        two = _written(tmp_path / "two", [pl.DataFrame({"x": [1, 2]}), pl.DataFrame({"x": [3, 4], "y": ["C", "D"]})])
        none = _written(tmp_path / "none", [pl.DataFrame({"x": [1, 2]}), pl.DataFrame({"x": [3, 4]})])
        assert "not_hashed" in rowhash.fields_of(Table(str(one))) and "not_hashed" in rowhash.fields_of(Table(str(two)))
        assert rowhash.fields_of(Table(str(none)))["row_count"] == 4

    def test_a_glob_is_held_as_a_folder_is(self, tmp_path):
        folder = _written(tmp_path / "t", REFUSED["a column the first file has not"])
        with pytest.raises(rowhash.NotHashed, match="refuses f1.parquet beside it"):
            rowhash.hash_rows(Table(str(folder / "*.parquet")))
        folder = _written(tmp_path / "u", READ["a column with no value and no type"])
        whole = formats.scan(str(folder / "*.parquet")).collect()
        assert rowhash.hash_rows(Table(str(folder / "*.parquet"))).rows == {rowhash.ALL: rowhash.hash_frame(whole)}

    @pytest.mark.parametrize("first_has_it", [False, True])
    def test_a_keys_own_column_in_some_files_only_is_read_and_hashed(self, tmp_path, first_has_it):
        """As in polars' own Hive read, a key's own column may be in some files only: the table is read, and hashed as read."""
        frames = [pl.DataFrame({"i": [1]}), pl.DataFrame({"i": [2], "k": [6]})]
        if first_has_it:
            frames = [pl.DataFrame({"i": [1], "k": [5]}), pl.DataFrame({"i": [2]})]
        folder = tmp_path / "x"
        for key, frame in enumerate(frames, start=1):
            _written(folder / f"k={key}", [frame], "f.parquet")
        whole = _reader(folder)
        assert sorted(whole.get_column("k").to_list()) == [1, 2]
        assert rowhash.hash_rows(Table(str(folder))).rows == {rowhash.ALL: rowhash.hash_frame(whole)}

    @pytest.mark.parametrize("beside", [True, False])
    def test_a_column_a_later_file_lacks_is_hashed_where_the_reader_fills_it_and_only_there(self, tmp_path, beside):
        """Under a key above the folder, the reader fills a column a later file lacks with nulls where it puts the
        keys on by each row's file (a folder that holds something else beside its tables, a ``_SUCCESS`` say), and
        refuses the file where polars is handed the folder whole. Which, the table as a whole says, and two files of
        it do not: the hash goes by what the reader does with the table."""
        folder = tmp_path / "env=prod" / "z"
        _written(folder / "k=1", [pl.DataFrame({"i": [1], "z": ["only here"]})], "f.parquet")
        _written(folder / "k=2", [pl.DataFrame({"i": [2]})], "f.parquet")
        if beside:
            (folder / "_SUCCESS").write_bytes(b"")
            whole = _reader(folder)
            assert sorted(whole.select("i", "z", "k").rows()) == [(1, "only here", 1), (2, None, 2)]
            assert rowhash.hash_rows(Table(str(folder))).rows == {rowhash.ALL: rowhash.hash_frame(whole)}
        else:
            with pytest.raises(pl.exceptions.PolarsError, match="z"):
                _reader(folder)
            with pytest.raises(rowhash.NotHashed, match=r"refuses k=2/f.parquet beside it \(did not find column z\)"):
                rowhash.hash_rows(Table(str(folder)))

    def test_a_dated_table_is_refused_whichever_period_the_file_is_in(self, tmp_path):
        days = [
            pl.DataFrame({"date": [dt.date(2026, 11, day)] * 2, "ticker": ["A", "B"], "price": [10.0 + day, 20.0 + day]})
            for day in (1, 2, 3)
        ]
        folder = _written(tmp_path / "prices", [*days[:2], days[2].with_columns(adjusted=pl.Series([1.5, 2.5]))])
        said = rowhash.fields_of(Table(str(folder)), "date")
        assert said["date_col"] == "date" and "f2.parquet" in said["not_hashed"] and "rows" not in said

    def test_a_record_of_rows_is_not_met_by_a_table_the_reader_refuses(self, tmp_path):
        """``hash_in`` holds a table against a pin's rows: a table that cannot be read is not compared, and so meets none."""
        good = _written(tmp_path / "good", [pl.DataFrame({"x": [1, 2]}), pl.DataFrame({"x": [3, 4]})])
        record = rowhash.hash_rows(Table(str(good)))
        assert rowhash.hash_in(Table(str(good)), None, record.rows, record.as_of).same
        drifted = _written(tmp_path / "drifted", REFUSED["a column the first file has not"])
        with pytest.raises(rowhash.NotHashed, match="its files are not read as one table"):
            rowhash.hash_in(Table(str(drifted)), None, record.rows, record.as_of)

    def test_the_reader_is_asked_once_for_each_set_of_columns_and_never_of_a_table_whose_files_agree(self, tmp_path, monkeypatch):
        asked = []
        scan = formats.scan

        def counted(path, *arguments, **options):
            if options.get("files"):
                asked.append(tuple(Path(file).name for file in options["files"]))
            return scan(path, *arguments, **options)

        monkeypatch.setattr(formats, "scan", counted)
        alike = _written(tmp_path / "alike", [pl.DataFrame({"x": [place]}) for place in range(6)])
        rowhash.hash_rows(Table(str(alike)))
        assert asked == []
        typed, untyped = pl.DataFrame({"x": [1, 2]}), pa.table({"x": pa.nulls(2)})
        mixed = _written(tmp_path / "mixed", [typed, untyped, typed, untyped, untyped])
        rowhash.hash_rows(Table(str(mixed)))
        assert asked == [("f0.parquet", "f1.parquet")]

    def test_a_table_of_one_file_is_not_asked_about(self, tmp_path, monkeypatch):
        file = tmp_path / "t.parquet"
        pl.DataFrame({"x": [1]}).write_parquet(file)
        monkeypatch.setattr(Table, "_beside", lambda self, root, first, file: pytest.fail("one file has one set of columns") if root else None)
        assert rowhash.hash_rows(Table(str(file))).row_count == 1


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def store(work, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "cache"))
    standins._compared.clear()
    return work / "store"


def _pipeline(directory: Path, table: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")
    return directory


def _snapshot(directory: Path):
    commit_pipeline(directory)
    return CliRunner().invoke(main, ["snapshot", "--as-is", "--no-gc-reminder", "--project-dir", str(directory)])


class TestASnapshotSaysATableIsNotReadAsOne:
    """``chartbook snapshot`` of a table kept as a file a day, whose files have one more column from some day on."""

    def _day(self, directory: Path, day: int, adjusted=None) -> None:
        frame = pl.DataFrame({"date": [dt.date(2026, 11, day)] * 2, "ticker": ["A", "B"], "price": [10.0 + day, 20.0 + day]})
        if adjusted is not None:
            frame = frame.with_columns(adjusted=pl.Series(adjusted))
        file = directory / "_data" / "prices" / f"2026-11-{day:02d}.parquet"
        file.parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(file)

    def test_it_is_said_and_no_line_calls_other_rows_the_same(self, work, store):
        directory = _pipeline(work / "prices", {
            "project": {"id": "acme/prices"},
            "dataframes": {"prices": {"path": "./_data/prices", "date_col": "date", "docs": "d"}},
        })
        self._day(directory, 1)
        self._day(directory, 2)
        first = _snapshot(directory)
        assert first.exit_code == 0 and "rows not hashed" not in first.output, first.output

        self._day(directory, 3, adjusted=[1.5, 2.5])
        (directory / "chartbook.toml").write_text((directory / "chartbook.toml").read_text(encoding="utf-8") + "\n# a day more\n", encoding="utf-8", newline="\n")
        second = _snapshot(directory)
        assert second.exit_code == 0, second.output
        said = " ".join(second.output.split())
        assert (
            "rows not hashed: acme/prices:prices (its files are not read as one table: the table's columns are those of "
            "its first file, 2026-11-01.parquet, and the reader refuses 2026-11-03.parquet beside it (extra column in "
            "file outside of expected schema: adjusted). data.load refuses the table too. With the same columns, of the "
            "same types, in every file, its rows can be hashed). A pin of it is met by the same file, and by no rebuild."
        ) in said
        assert "earlier rows unchanged" not in said and "the same rows" not in said

        # Only the values of that column are revised: said to be the same rows before, and now not said of at all
        self._day(directory, 3, adjusted=[-999.0, 12345.0])
        (directory / "chartbook.toml").write_text((directory / "chartbook.toml").read_text(encoding="utf-8") + "# and a revision\n", encoding="utf-8", newline="\n")
        third = _snapshot(directory)
        assert third.exit_code == 0, third.output
        assert "rows not hashed: acme/prices:prices" in third.output and "the same rows" not in third.output


class TestOneRowIsARow:
    """Found by the nineteenth audit: ``its rows changed (1 rows before, 1 now)``, of a table of one row with no ``date_col``; and ``and of 1 more periods``."""

    def _record(self, frame: pl.DataFrame, content_hash: str, date_col=None) -> dict:
        import tempfile

        with tempfile.TemporaryDirectory() as scratch:
            frame.write_parquet(Path(scratch) / "t.parquet")
            return {"content_hash": content_hash, **rowhash.hash_rows(Table(str(Path(scratch) / "t.parquet")), date_col).fields()}

    @pytest.mark.parametrize("before, now, said", [
        (1, 1, "its rows changed (1 row before, 1 now); it has no date column to tell new rows by"),
        (1, 3, "its rows changed (1 row before, 3 now); it has no date column to tell new rows by"),
        (2, 1, "its rows changed (2 rows before, 1 now); it has no date column to tell new rows by"),
        (1_000, 1_001, "its rows changed (1,000 rows before, 1,001 now); it has no date column to tell new rows by"),
    ])
    def test_a_table_with_no_date_column(self, before, now, said):
        was = self._record(pl.DataFrame({"x": list(range(before))}), "sha256:" + "a" * 64)
        is_now = self._record(pl.DataFrame({"x": list(range(100, 100 + now))}), "sha256:" + "b" * 64)
        assert standins.since(was, is_now, None, None, read=False) == said

    def test_one_more_period_is_a_period(self):
        periods = [f"{year}-01-01/{year}-12-31" for year in range(2020, 2025)]
        record = {"date_col": "d", "as_of": "2024-12-31"}
        four = rowhash.Compared(periods[:4], 0, 0, 10)
        assert standins.said(four, record) == "the rows of 2020-01-01 to 2020-12-31, 2021-01-01 to 2021-12-31 and 2022-01-01 to 2022-12-31, and of 1 more period differ"
        five = rowhash.Compared(periods, 0, 0, 10)
        assert standins.said(five, record).endswith(", and of 2 more periods differ")


def _keyed(folder: Path, values: list, ending: str = "parquet", own=None) -> Path:
    """A folder with a part under ``k=<value>/`` for each value, of one row ``i``; *own* gives each part a column ``k`` of its own."""
    for place, value in enumerate(values):
        frame = pl.DataFrame({"i": [place]} if own is None else {"i": [place], "k": [own[place]]})
        file = folder / f"k={value}" / f"part.{ending}"
        file.parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(file) if ending == "parquet" else frame.write_ipc(file)
    return folder


@pytest.mark.skipif(os.name == "nt", reason="Windows has no name with a : in it")
class TestAKeyOfTimesOfDayIsTextUnderEveryPolars:
    """Found by running the suite against polars 2.2: a Hive key of times of day (``k=10:00:00/``) read as text
    under polars up to 2.1, which failed on it, and as a time under 2.2, which reads it. The rows hash of such a
    table then differed between two machines by their polars, and a pin's rows made on one were met by no build on
    the other. It is text under every polars, in every read: ``data.load``, ``data.sql``, the pandas form, and the
    rows hash."""

    #: The rows of ``i`` 0 and 1 beside ``k`` the text ``10:00:00`` and ``11:00:00``: one hash, on every machine.
    ROWS = "sha256:00a3693b6ad0db6014336c5a06cb79d96d59cdb5e1b493a2ef073c27594aa99a"

    @pytest.mark.parametrize("above", ["", "env=prod/"])
    @pytest.mark.parametrize("beside", [False, True])
    def test_its_rows_have_one_hash_whatever_polars_reads_them(self, tmp_path, above, beside):
        folder = _keyed(tmp_path / f"{above}x", ["10:00:00", "11:00:00"])
        if beside:
            (folder / "_SUCCESS").write_bytes(b"")
        for path in (folder, folder / "**" / "*.parquet"):
            whole = formats.scan(str(path)).collect().sort("i")
            assert whole.schema["k"] == pl.String and whole["k"].to_list() == ["10:00:00", "11:00:00"]
            assert rowhash.hash_frame(whole) == self.ROWS
            assert rowhash.hash_rows(Table(str(path))).rows == {rowhash.ALL: self.ROWS}

    def test_what_polars_reads_of_such_a_key_is_not_asked(self, tmp_path, monkeypatch):
        """Whatever the polars at hand makes of ``k=10:00:00``, here a time, as polars 2.2 does: the key is text, as written."""
        scan = pl.scan_parquet

        def as_polars_2_2(source, *arguments, **options):
            frame = scan(source, *arguments, **options)
            if options.get("hive_partitioning") and Path(str(source)) == tmp_path / "keys":
                found = scan(source, *arguments, **{**options, "hive_partitioning": False}).collect()
                return found.with_columns(k=pl.Series([dt.time(10), dt.time(11, 30)][: found.height], dtype=pl.Time)).lazy()
            return frame

        monkeypatch.setattr(pl, "scan_parquet", as_polars_2_2)
        kind, values = formats._key_values("k", ["10%3A00", "11%3A30"], tmp_path / "keys")
        assert kind == pl.String and values == {"10%3A00": "10:00", "11%3A30": "11:30"}

    def test_polars_own_read_of_a_folder_is_not_taken_where_it_gives_a_key_as_a_time(self, tmp_path):
        folder = _keyed(tmp_path / "x", ["10:00", "11:30"])
        files = [str(file) for file in sorted(folder.rglob("*.parquet"))]
        assert formats._a_key_is_a_time({"i": pl.Int64, "k": pl.Time}, files, folder)
        assert not formats._a_key_is_a_time({"i": pl.Int64, "k": pl.String}, files, folder)
        # A file's own column of times, in a folder whose key is another: polars' own read stands
        assert not formats._a_key_is_a_time({"i": pl.Int64, "t": pl.Time, "k": pl.String}, files, folder)
        # And where no column is a time, the folder's files are not listed to find its keys
        assert not formats._a_key_is_a_time({"i": pl.Int64, "k": pl.Date}, lambda: pytest.fail("not asked"), folder)

    @pytest.mark.parametrize("values, expected", [
        (["10:00:00", "11:00:00"], ["10:00:00", "11:00:00"]),
        (["10:00", "11:30"], ["10:00", "11:30"]),
        (["10%3A00", "11%3A30"], ["10:00", "11:30"]),
        (["10:00:00.123", "11:00:00.5"], ["10:00:00.123", "11:00:00.5"]),
        (["1:2:3", "4:5:6"], ["1:2:3", "4:5:6"]),
    ])
    def test_every_read_gives_it_as_written(self, tmp_path, monkeypatch, values, expected):
        import os

        from chartbook import data

        if os.name == "nt" and any(":" in value for value in values):
            pytest.skip("no folder on Windows has a colon in its name")
        monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
        directory = _pipeline(tmp_path / "rates", {
            "project": {"id": "acme/rates"},
            "dataframes": {
                "x": {"path": "./_data/x", "docs": "d"}, "g": {"path": "./_data/x/**/*.parquet", "docs": "d"},
                "ipc": {"path": "./_data/ipc", "format": "ipc", "docs": "d"},
            },
        })
        _keyed(directory / "_data" / "x", values)
        _keyed(directory / "_data" / "ipc", values, "arrow")
        for name in ("x", "g", "ipc"):
            loaded = data.load(name, project_dir=directory).collect().sort("i")
            queried = data.sql(f"select * from {{{name}}} order by i", project_dir=directory).collect()
            pandas = data.load(name, format="pandas", project_dir=directory).sort_values("i")
            assert loaded.schema["k"] == pl.String and loaded["k"].to_list() == expected, name
            assert queried.schema["k"] == pl.String and queried["k"].to_list() == expected, name
            assert [str(value) for value in pandas["k"]] == expected, name

    def test_a_key_that_is_a_files_own_column_of_times_keeps_the_columns_type(self, tmp_path):
        """As any key that is a file's column too: the key's value, in the column's own type, under every polars."""
        folder = _keyed(tmp_path / "x", ["10:00:00", "11:00:00"], own=[dt.time(9), dt.time(9)])
        whole = _reader(folder).sort("i")
        assert whole.schema["k"] == pl.Time and whole["k"].to_list() == [dt.time(10), dt.time(11)]
        assert rowhash.hash_rows(Table(str(folder))).rows == {rowhash.ALL: rowhash.hash_frame(whole)}

    def test_a_files_own_column_of_times_is_left_to_polars_own_read(self, tmp_path):
        for day in (1, 2):
            _written(tmp_path / "x" / f"d=2020-01-0{day}", [pl.DataFrame({"i": [day], "t": [dt.time(8 + day)]})], "part.parquet")
        whole = _reader(tmp_path / "x").sort("i")
        assert whole.schema["t"] == pl.Time and whole.schema["d"] == pl.Date
        assert rowhash.hash_rows(Table(str(tmp_path / "x"))).rows == {rowhash.ALL: rowhash.hash_frame(whole)}


ONE_NAME = (
    "{source}: [{table}.{first}] and [{table}.{second}] are two {kind}s whose names differ only in the case of their "
    "letters. A {kind}'s name is the name of a file in a snapshot and of a page in a site, and macOS and Windows tell "
    "no letter case apart: there the two are one name. Rename one of them."
)


class TestTwoNamesThatOnlyLetterCaseTellsApart:
    """Found by two reviewers of the nineteenth audit: ``[dataframes.Rates]`` beside ``[dataframes.rates]`` are one
    file in a snapshot and one page in a site on a disk that tells no letter case apart. ``chartbook snapshot`` of
    two such tables in a DuckDB file failed with the store's own words (``…tables/rates.parquet is in the store
    already, with other bytes than …tmp/….part``), and the site wrote both to one page. The pair is refused where
    the manifest is checked, and by the snapshot, on every system."""

    @pytest.mark.parametrize("table, kind, entry", [
        ("dataframes", "dataframe", {"path": "./_data/{}.parquet", "docs": "d"}),
        ("charts", "chart", {"path": "./_output/{}.html", "docs": "d"}),
        ("notebooks", "notebook", {"path": "./src/{}.ipynb"}),
        ("notes", "note", {"path": "./docs_src/{}.md"}),
        ("models", "model", {"path": "./_models/{}.pkl", "docs": "d"}),
        ("files", "files asset", {"path": "./_data/{}.zip", "docs": "d"}),
    ])
    def test_the_manifest_is_refused_naming_both_and_the_kind(self, tmp_path, table, kind, entry):
        from chartbook.manifest import load_manifest, names_only_case_tells_apart

        raw = {"project": {"id": "acme/rates"}, table: {
            name: {key: value.format(place) for key, value in entry.items()} for place, name in enumerate(["Rates", "other", "rates"])
        }}
        directory = _pipeline(tmp_path / "rates", raw)
        said = ONE_NAME.format(source=directory / "chartbook.toml", table=table, kind=kind, first="Rates", second="rates")
        assert names_only_case_tells_apart(raw, str(directory / "chartbook.toml")) == said
        with pytest.raises(ValueError) as refused:
            load_manifest(directory)
        assert str(refused.value) == said

    def test_names_of_two_kinds_and_names_that_differ_otherwise_are_no_such_pair(self, tmp_path):
        from chartbook.manifest import load_manifest, names_only_case_tells_apart

        raw = {
            "project": {"id": "acme/rates"},
            "dataframes": {"rates": {"path": "./_data/a.parquet", "docs": "d"}, "rates_2": {"path": "./_data/b.parquet", "docs": "d"}},
            "charts": {"Rates": {"path": "./_output/a.html", "depends_on": ["dataframe/rates"], "docs": "d"}},
            "notes": {"RATES": {"path": "./docs_src/a.md"}},
        }
        assert names_only_case_tells_apart(raw, "chartbook.toml") is None
        assert set(load_manifest(_pipeline(tmp_path / "rates", raw))["dataframes"]) == {"rates", "rates_2"}
        # A section that is no table of tables is said by what says that, and is not walked here
        assert names_only_case_tells_apart({"dataframes": [{"x": 1}], "charts": "x"}, "chartbook.toml") is None

    def test_run_check_and_a_docs_build_say_it(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CHARTBOOK_TRUST", "all")
        directory = _pipeline(tmp_path / "rates", {
            "project": {"id": "acme/rates"},
            "dataframes": {"GDP": {"path": "./_data/a.parquet", "docs": "d"}, "gdp": {"path": "./_data/b.parquet", "docs": "d"}},
        })
        said = ONE_NAME.format(source=directory / "chartbook.toml", table="dataframes", kind="dataframe", first="GDP", second="gdp")
        for command in (["run", "--check"], ["docs", "build", "-f"]):
            result = CliRunner().invoke(main, [*command, "--project-dir", str(directory)])
            assert result.exit_code != 0 and said in " ".join(result.output.split()), (command, result.output)
        assert not (directory / "docs").exists() and not (directory / "_docs").exists()

    def _two_tables(self, directory: Path, first: str = "Rates", second: str = "rates", scripts=None) -> Path:
        import duckdb

        _pipeline(directory, {
            "project": {"id": "acme/prod"},
            **({"scripts": scripts} if scripts else {}),
            "sources": {"local": {"backend": "duckdb", "url": "duckdb:///./_data/local.duckdb"}},
            "dataframes": {
                first: {"source": "local", "table": "t_one", "docs": "One."},
                second: {"source": "local", "table": "t_two", "docs": "Two."},
            },
        })
        (directory / "_data").mkdir()
        connection = duckdb.connect(str(directory / "_data" / "local.duckdb"))
        connection.sql("create table t_one as select 1 as id, 'one' as which")
        connection.sql("create table t_two as select 2 as id, 'two' as which")
        connection.close()
        return directory

    def test_a_snapshot_refuses_the_pair_in_its_own_words_and_puts_nothing_in_the_store(self, work, store):
        directory = self._two_tables(work / "prod")
        result = _snapshot(directory)
        said = " ".join(result.output.split())
        assert result.exit_code == 1, result.output
        assert (
            "Error: acme/prod cannot have a snapshot: "
            + ONE_NAME.format(source="chartbook.toml", table="dataframes", kind="dataframe", first="Rates", second="rates")
            + " Then commit, and make the snapshot again."
        ) in said
        assert "is in the store already" not in said and ".part" not in said
        assert not [file for file in store.rglob("*") if file.is_file() and file.suffix in (".parquet", ".part")]

    def test_two_paths_that_only_letter_case_tells_apart_are_both_named_where_the_disk_takes_them_for_one(self, work, store):
        """They are two files on Linux, so no manifest is refused for them: the store's disk says whether they can be."""
        directory = _pipeline(work / "prod", {
            "project": {"id": "acme/prod"},
            "dataframes": {"one": {"path": "./_data/F/a.parquet", "docs": "d"}, "two": {"path": "./_data/f/A.parquet", "docs": "d"}},
        })
        for number, name in enumerate(("F/a.parquet", "f/A.parquet")):
            (directory / "_data" / name).parent.mkdir(parents=True, exist_ok=True)
            pl.DataFrame({"id": [number]}).write_parquet(directory / "_data" / name)
        result = _snapshot(directory)
        if len(list((directory / "_data").rglob("*.parquet"))) == 2:  # a disk that tells them apart
            assert result.exit_code == 0, result.output
            return
        assert result.exit_code == 1 and "_data/F/a.parquet and _data/f/A.parquet" in " ".join(result.output.split()), result.output
        assert ".part" not in result.output

    def test_two_tables_whose_names_differ_otherwise_are_two_files(self, work, store):
        directory = self._two_tables(work / "prod", "rates", "rates_2")
        result = _snapshot(directory)
        assert result.exit_code == 0, result.output
        assert sorted(file.name for file in store.rglob("*.parquet")) == ["rates.parquet", "rates_2.parquet"]

    def test_a_run_that_is_to_end_with_a_snapshot_says_it_before_it_builds(self, work, store, monkeypatch):
        monkeypatch.setenv("CHARTBOOK_TRUST", "all")
        directory = self._two_tables(work / "prod", scripts={"build": "python -c \"open('built.txt', 'w').close()\""})
        commit_pipeline(directory)
        result = CliRunner().invoke(main, ["run", "--snapshot", "--project-dir", str(directory)])
        said = " ".join(result.output.split())
        assert result.exit_code != 0, result.output
        assert "acme/prod cannot have a snapshot: chartbook.toml: [dataframes.Rates] and [dataframes.rates] are two dataframes" in said
        assert said.endswith("Rename one of them. Nothing was built.") and not (directory / "built.txt").exists()


class TestTwoFootersThatPolarsTellsApart:
    """Found by a review of the fix above: the reader was not asked about a file whose Arrow columns, as pyarrow
    gives them, were the first file's, and polars types two such files apart in two cases. The categories of a
    polars ``Enum`` are in its field's metadata, and a file with other categories is refused; ``date64`` is read
    back by pyarrow as the ``date32`` parquet holds, and by polars as a time in milliseconds. Each had a rows hash
    though the reader refuses the table. Two footers are alike only where polars has nothing to tell them apart by."""

    def _enums(self, later: list) -> list:
        return [
            pl.DataFrame({"s": pl.Series(["a", "b"], dtype=pl.Enum(["a", "b"]))}),
            pl.DataFrame({"s": pl.Series(["a", later[-1]], dtype=pl.Enum(later))}),
        ]

    def _dates(self, kinds: list) -> list:
        return [pa.table({"t": pa.array([dt.date(2020 + place, 1, 1)], kind)}) for place, kind in enumerate(kinds)]

    @pytest.mark.parametrize("under", ["f{}.parquet", "k={}/part.parquet"])
    def test_an_enum_with_other_categories_in_a_later_file(self, tmp_path, under):
        folder = _written(tmp_path / "t", self._enums(["a", "b", "c"]), under)
        with pytest.raises(pl.exceptions.PolarsError, match="Enum"):
            _reader(folder)
        for path in (folder, folder / "**" / "*.parquet"):
            with pytest.raises(rowhash.NotHashed, match=rf"refuses {under.format(1)} beside it \(data type mismatch for column s"):
                rowhash.hash_rows(Table(str(path)))

    @pytest.mark.parametrize("kinds", [[pa.date32(), pa.date64()], [pa.date64(), pa.date32()]])
    def test_a_date_of_days_beside_one_of_milliseconds(self, tmp_path, kinds):
        folder = _written(tmp_path / "t", self._dates(kinds))
        with pytest.raises(pl.exceptions.PolarsError, match="data type mismatch for column t"):
            _reader(folder)
        for date_col in (None, "t"):
            said = rowhash.fields_of(Table(str(folder)), date_col)
            assert "rows" not in said and "refuses f1.parquet beside it (data type mismatch for column t" in said["not_hashed"]

    def test_files_that_say_the_same_of_such_columns_are_read_and_not_asked_about(self, tmp_path, monkeypatch):
        asked = []
        scan = formats.scan

        def counted(path, *arguments, **options):
            if options.get("files"):
                asked.append(tuple(Path(file).name for file in options["files"]))
            return scan(path, *arguments, **options)

        monkeypatch.setattr(formats, "scan", counted)
        for name, frames in (
            ("enums", self._enums(["a", "b"])),
            ("days", self._dates([pa.date32(), pa.date32()])),
            ("milliseconds", self._dates([pa.date64(), pa.date64()])),
        ):
            folder = _written(tmp_path / name, frames)
            whole = _reader(folder)
            assert rowhash.hash_rows(Table(str(folder))).rows == {rowhash.ALL: rowhash.hash_frame(whole)}, name
        assert asked == []

    def test_what_pandas_notes_of_each_files_own_index_is_no_column(self, tmp_path, monkeypatch):
        """pandas writes each file's index into the schema's own metadata, its length too, so the Arrow schema a
        footer keeps differs from file to file in a table pandas wrote a part at a time. That is said of no column:
        such files are alike, and the reader is asked about none of them, however many there are."""
        import pandas as pd

        for place, rows in enumerate((3, 5, 4, 7)):
            file = tmp_path / "t" / f"f{place}.parquet"
            file.parent.mkdir(parents=True, exist_ok=True)
            pd.DataFrame({"x": list(range(rows)), "s": ["a"] * rows}).to_parquet(file)
        footers = [pq.read_metadata(file) for file in sorted((tmp_path / "t").iterdir())]
        assert len({footer.metadata[b"ARROW:schema"] for footer in footers}) > 1  # the footers do differ
        assert all(rowhash._columns_alike(rowhash._Columns(footers[0]), rowhash._Columns(footer)) for footer in footers)
        asked = []
        scan = formats.scan

        def counted(path, *arguments, **options):
            asked.extend([options["files"]] if options.get("files") else [])
            return scan(path, *arguments, **options)

        monkeypatch.setattr(formats, "scan", counted)
        assert rowhash.hash_rows(Table(str(tmp_path / "t"))).row_count == 19 and asked == []

    def test_two_footers_are_alike_only_where_nothing_a_column_is_typed_by_differs(self, tmp_path):
        def footer(table: pa.Table, name: str):
            pq.write_table(table, tmp_path / name)
            return rowhash._Columns(pq.read_metadata(tmp_path / name))

        plain = pa.table({"x": pa.array([1], pa.int64())})
        one = footer(plain, "one.parquet")
        assert rowhash._columns_alike(one, footer(plain, "same.parquet"))
        # What is said of the schema as a whole is no column's
        assert rowhash._columns_alike(one, footer(plain.replace_schema_metadata({"written_by": "somebody"}), "noted.parquet"))
        # What is said of a field is: polars reads an Enum's categories there
        marked = pa.table({"x": pa.array([1], pa.int64())}).cast(pa.schema([pa.field("x", pa.int64(), metadata={"a": "b"})]))
        assert not rowhash._columns_alike(one, footer(marked, "marked.parquet"))
        # Another type, another name, another order, a column more
        assert not rowhash._columns_alike(one, footer(pa.table({"x": pa.array([1], pa.int32())}), "narrow.parquet"))
        assert not rowhash._columns_alike(one, footer(pa.table({"y": pa.array([1], pa.int64())}), "named.parquet"))
        two = footer(pa.table({"x": [1], "y": [2]}), "two.parquet")
        assert not rowhash._columns_alike(two, footer(pa.table({"y": [2], "x": [1]}), "turned.parquet")) and not rowhash._columns_alike(one, two)
        # A footer with no Arrow schema kept beside one that has it: not said to be alike, and the reader is asked
        pq.write_table(plain, tmp_path / "bare.parquet", store_schema=False)
        bare = rowhash._Columns(pq.read_metadata(tmp_path / "bare.parquet"))
        assert bare.kept is None and not rowhash._columns_alike(one, bare) and rowhash._columns_alike(bare, bare)
        assert rowhash.hash_rows(Table(str(_written(tmp_path / "mixed", [plain, plain])))).row_count == 2
