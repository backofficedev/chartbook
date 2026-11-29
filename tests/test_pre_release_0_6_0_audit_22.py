"""Regression tests for the nineteenth pre-release 0.6.0 audit: what a rows hash takes, and what a manifest may name."""

from __future__ import annotations

import datetime as dt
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
