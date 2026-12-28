"""Every way of reading a dataframe gives the same names, types and values, whatever is in it.

Thirty-five past bugs were one reader that differed from the rest: SQL took a partition's key for a number where
``data.load`` had text, a rows hash left the keys out, pandas lost a leading zero. Each was found by a person, and
each was then held by a test of that one reader and that one type. Here all of them read all of it: the types in
:data:`TYPES`, under the names in :data:`NAMES`, in each format, as a file, a folder, a glob and a folder of
``key=value`` folders, and tables put together from these by chance (with a fixed seed).

What was written is the measure, and not another reader. A reader that gives something else, and rightly, has a line
in :data:`RIGHTLY_OTHERWISE` with the reason, which must be needed: one that nothing needs any more fails too. A new
type of polars', format, ``read_option`` or ``format=`` of ``data.load`` fails until it is here, with a line of its own.
"""

from __future__ import annotations

import importlib.metadata
import math
import os
import random
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import polars as pl
import pytest
import tomli_w

from chartbook import config, data, formats, index, lock, resolve, rowhash, snapshot
from chartbook.backends import BackendError
from chartbook.create_data_glimpses import get_dataset_report
from chartbook.manifest import load_manifest
from chartbook.store import FolderStore
from chartbook.utils import get_dataframe_glimpse
from chartbook.writers.react import describe_frame
from tests.fixtures import commit_pipeline, kept_out_of_home


def _version(library: str) -> tuple:
    return tuple(int(part) for part in re.findall(r"\d+", importlib.metadata.version(library))[:2])


pytest.importorskip("duckdb", exc_type=ImportError)
if _version("polars") < (1, 33):
    pytest.skip("the tool, which has all these readers, takes polars 1.33 or later", allow_module_level=True)

DAY = datetime(2020, 1, 1, 1)
S = pl.Series


def _zoned(unit: str, zone: str) -> pl.Series:
    """A winter's time and a summer's, so a zone taken for an offset is found."""
    return S([DAY, None, datetime(2020, 7, 1)], dtype=pl.Datetime(unit)).dt.replace_time_zone(zone)


#: A column of each type that polars writes: three rows, one of them empty where that says something
TYPES = {
    "int8": S([1, None, -128], dtype=pl.Int8), "int16": S([1, None, -3], dtype=pl.Int16), "int32": S([1, None, 3], dtype=pl.Int32),
    "int64": S([2**53 + 1, 0, -(2**63)], dtype=pl.Int64), "int64_gap": S([2**53, None, 3], dtype=pl.Int64),
    "uint8": S([1, None, 255], dtype=pl.UInt8), "uint16": S([1, None, 3], dtype=pl.UInt16), "uint32": S([1, None, 3], dtype=pl.UInt32),
    "uint64": S([1, 0, 2**64 - 1], dtype=pl.UInt64), "int128": S([2**100, None, -1], dtype=pl.Int128),
    "float32": S([1.5, None, 0.1], dtype=pl.Float32), "float64": S([0.1, None, 1e300]), "not_finite": S([math.inf, math.nan, -math.inf]), "zeros": S([0.0, -0.0, None]),
    "boolean": S([True, None, False]), "text": S(["a", "", 'é \n"x", NA']), "text_like_nothing": S(["nan", None, "NULL"]), "code": S(["007", "010", None]),
    "binary": S([b"\x00\xff", None, b""]), "date": S([date(1, 1, 1), None, date(9999, 12, 31)]),
    "time_us": S([datetime(1677, 1, 1, 1), None, datetime(2262, 5, 1, 2, 3, 4, 5)], dtype=pl.Datetime("us")),
    "time_ms": S([DAY, None, datetime(2262, 5, 1, 2, 3, 4)], dtype=pl.Datetime("ms")),
    "time_ns": S([1_700_000_000_000_000_001, None, 1], dtype=pl.Int64).cast(pl.Datetime("ns")),
    "time_utc": _zoned("us", "UTC"), "time_new_york": _zoned("ns", "America/New_York"), "time_tokyo": _zoned("ms", "Asia/Tokyo"),
    "length_us": S([timedelta(days=400, microseconds=1), None, timedelta(seconds=-5)], dtype=pl.Duration("us")),
    "length_ms": S([timedelta(days=4), None, timedelta(seconds=-5)], dtype=pl.Duration("ms")), "length_ns": S([timedelta(days=4), None], dtype=pl.Duration("ns")).extend_constant(None, 1),
    "clock": S([time(1, 2, 3, 4), None, time(23, 59, 59, 999999)]),
    "decimal": S([Decimal("1.50"), None, Decimal("-99999999.99")], dtype=pl.Decimal(10, 2)),
    "decimal_long": S([Decimal("1234567890123456789012345678.0123456789"), None, Decimal(0)], dtype=pl.Decimal(38, 10)),
    "category": S(["b", None, "a"], dtype=pl.Categorical), "enum": S(["lo", None, "hi"], dtype=pl.Enum(["lo", "hi", "never"])),
    "list": S([[1, 2], None, []], dtype=pl.List(pl.Int64)), "struct": S([{"a": 1.5, "b": "x"}, {"a": None, "b": None}, {"a": 3.0, "b": "z"}]),
    "array": S([[1, 2], None, [3, 4]], dtype=pl.Array(pl.Int64, 2)), "list_of_structs": S([[{"a": 1}], None, []], dtype=pl.List(pl.Struct({"a": pl.Int64}))),
    "nothing": S([None, None, None], dtype=pl.Null), "empty_floats": S([None, None, None], dtype=pl.Float64), "empty_text": S([None, None, None], dtype=pl.String),
}

#: polars' types that are no column of a file, or are one only in a later polars: a type that is neither is a line in TYPES
NO_COLUMN = {"Object": "Python's objects, which no format holds", "Unknown": "a type not yet told", "Field": "a part of a Struct"}
LATER = {"UInt128", "Float16", "BaseExtension", "Extension", "Map"}

#: Names of columns that broke a reader, or would: signs of SQL's, of a pattern's, of a format string's and of Hive's
NAMES = [
    'a"b', "*", "^x$", "x", "a.b", "a b", " lead", "caf\u00e9", "cafe\u0301", "select", "$", "$1", "{y}", "it's", "a\nb", "日本", "#", "p,q",
    "__index_level_0__", "count", "a/b", "%s", "NULL", "x_min", "\\", "[0]", "filename", "file", "index", "columns", "^", "^(", "-- c", "k=1", "value", "c0",
]

WRITERS = {
    "parquet": ("parquet", lambda frame, path: frame.write_parquet(path)), "ipc": ("arrow", lambda frame, path: frame.write_ipc(path)),
    "csv": ("csv", lambda frame, path: frame.write_csv(path)), "jsonl": ("jsonl", lambda frame, path: frame.write_ndjson(path)),
}

#: The values of a partition's key, one folder each, and what they are read as
KEYS = {
    "year": (["2020", "2021"], [2020, 2021]), "code": (["007", "0x1"], None), "day": (["2020-01-01", "2020-02-01"], [date(2020, 1, 1), date(2020, 2, 1)]),
    "at": (["2020-01-01 10:00:00", "2021-01-01 00:00:00"], [datetime(2020, 1, 1, 10), datetime(2021, 1, 1)]), "clock": (["10:00:00", "11:00:00"], None),
    "truth": (["true", "false"], [True, False]), "word": (["t", "no"], None), "gap": (["__HIVE_DEFAULT_PARTITION__", "1"], [None, 1]),
    "spaced": (["a b", "c%20d"], ["a b", "c d"]), "apostrophe": (["it's", "x"], None), "real": (["1.5", "2"], [1.5, 2.0]), "sign": (["+1", "x"], None),
    "na": (["NA", "1"], None), "braces": (["{x}", "$1"], None), "pattern": (["[ab]", "x"], None), "accent": (["\u00e9", "e"], None), "equals": (["a=b", "c"], None),
    "huge": (["99999999999999999999", "1"], [99999999999999999999, 1]), "a b": (["1", "2"], [1, 2]), "SELECT": (["1", "2"], [1, 2]),
    # No folder on Windows has these in its name; a time is written there as Hive has it
    **({"at": (["2020-01-01 10%3A00%3A00", "2021-01-01 00%3A00%3A00"], [datetime(2020, 1, 1, 10), datetime(2021, 1, 1)]), "clock": (["10%3A00%3A00", "11%3A00%3A00"], ["10:00:00", "11:00:00"])}
       if os.name == "nt" else {"star": (["a*", "b"], None), "question": (["q?", "b\\c"], None)}),
}
#: Keys that each part holds as a column too, which ``partition_by`` writes: the column's type is the key's, whatever the folder's word would be read as alone
STORED = {
    "said": (["yes", "F", "TRUE", "0"], S([True, False, True, False])), "padded": (["007", "010"], S(["007", "010"])), "small": (["1", "2"], S([1, 2], dtype=pl.Int8)),
    "when": (["2020-01-01", "2020-02-01"], S([date(2020, 1, 1), date(2020, 2, 1)])), "level": (["lo", "hi"], S(["lo", "hi"], dtype=pl.Enum(["lo", "hi"]))),
    "whole": (["1", "2"], S([1.0, 2.0])),
}
#: Folders that polars takes for no key at all, so that no reader gives a column of them. Pandas, asked for a folder of the pipeline's own, reads it itself
NO_KEY = {"equals"}


# --- What may differ, and why ----------------------------------------------------


def _as(kind):
    return lambda column: column.cast(kind)


def _micro(column):
    return column.dt.convert_time_zone("UTC").cast(pl.Datetime("us", "UTC"))


def _found(unit: str, zone=None):
    """Text as the times in it."""
    return lambda column: S([None if v is None else datetime.fromisoformat(re.sub(r"(\.\d{6})\d*", r"\1", re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", v))) for v in column], dtype=pl.Datetime(unit, zone))


def _in_pandas(column):
    """What pandas makes of any column: a gap in whole numbers makes them numpy's floats, and NaN and an empty value are one."""
    if column.dtype.is_integer() and column.null_count():
        return column.cast(pl.Float64)
    return column.fill_nan(None) if column.dtype.is_float() else column


#: ``(reader, format, case)`` to what is given in place of the case's own column, and the reason. ``typed`` is a format
#: that holds the types, and ``text`` one that does not, where the case's own column is what polars makes of the text.
#: A case is a name in TYPES. What nothing needs any more fails too (:func:`_compare`).
RIGHTLY_OTHERWISE = {
    ("sql", "typed", "category"): (_as(pl.String), "DuckDB has no type of polars' for text kept once"),
    ("sql", "typed", "enum"): (_as(pl.String), "as a category"),
    ("sql", "parquet", "time_ms"): (_as(pl.Datetime("us")), "DuckDB reads a parquet file's milliseconds as microseconds: the same time"),
    ("sql", "parquet", "array"): (_as(pl.List(pl.Int64)), "a parquet file has no lists of a fixed length"),
    ("sql", "typed", "time_new_york"): (lambda column: column.dt.convert_time_zone("UTC"), "DuckDB's session is in UTC, on every machine: the same time"),
    ("sql", "typed", "time_tokyo"): (_micro, "as New York's, in microseconds"),
    ("sql", "parquet", "length_us"): (_as(pl.Int64), "a parquet file holds a length of time as a count, and only its Arrow schema, which DuckDB does not read, says of what"),
    ("sql", "parquet", "length_ms"): (_as(pl.Int64), "as length_us"),
    ("sql", "parquet", "length_ns"): (_as(pl.Int64), "as length_us"),
    ("sql", "ipc", "length_us"): (None, "polars takes no length of time from DuckDB"),
    ("sql", "ipc", "length_ms"): (None, "as length_us"),
    ("sql", "ipc", "length_ns"): (None, "as length_us"),
    ("sql", "parquet", "int128"): (lambda column: S([None if v is None else (v % 2**128).to_bytes(16, "little") for v in column], dtype=pl.Binary), "polars' own way to write one: sixteen bytes to any other reader"),
    ("sql", "ipc", "int128"): (None, "pyarrow has no such type"),
    ("sql", "text", "date"): (lambda column: column.str.to_date(), "DuckDB finds dates and times in text, and polars leaves it text"),
    ("sql", "csv", "time_us"): (_found("us"), "as date"), ("sql", "text", "time_ms"): (_found("us"), "as date"), ("sql", "csv", "time_ns"): (_found("us"), "as date"),
    ("sql", "text", "time_utc"): (_found("us", "UTC"), "as date"), ("sql", "text", "time_new_york"): (_found("us", "UTC"), "as date"), ("sql", "text", "time_tokyo"): (_found("us", "UTC"), "as date"),
    ("sql", "text", "clock"): (lambda column: column.str.slice(0, 15).str.to_time("%H:%M:%S%.f"), "as date"),
    ("sql", "csv", "code"): (lambda column: S(["007", "010", None]), "DuckDB keeps the zeros of a code as text: configuration.md says to give such a column its type"),
    ("sql", "text", "uint64"): (_as(pl.Decimal(38, 0)), "polars takes DuckDB's 128-bit numbers as decimals"),
    ("sql", "csv", "int128"): (_as(pl.Decimal(38, 0)), "as uint64"),
    ("sql", "jsonl", "int128"): (_as(pl.Float64), "a number past 64 bits in JSON is a float to DuckDB"),
    # pandas
    ("pandas", "text", "uint64"): (_as(pl.String), "as int128"), ("pandas", "text", "int128"): (_as(pl.String), "as below"),
    ("pandas", "typed", "int128"): (_as(pl.String), "pandas has no such number: its text keeps every digit"),
    ("pandas", "ipc", "date"): (_as(pl.Datetime("ms")), "polars hands a date over as a time; a parquet file pandas reads itself"),
    ("pandas", "typed", "enum"): (lambda column: column.cast(pl.String).cast(pl.Categorical), "pandas' categories, which polars takes back as its own"),
}

#: The oldest DuckDB, pyarrow and polars that ChartBook takes read some of it otherwise again
if _version("duckdb") < (2, 0):
    RIGHTLY_OTHERWISE.update({
        ("sql", "typed", "time_new_york"): (_micro, "DuckDB 1 hands a time with a zone over in microseconds"),
        ("sql", "typed", "nothing"): (_as(pl.Int32), "DuckDB 1's type for a column of nothing"),
        ("sql", "csv", "uint64"): (_as(pl.Float64), "DuckDB 1 finds no whole number past 64 bits in text"), ("sql", "csv", "int128"): (_as(pl.Float64), "as uint64"),
        **{("sql", "jsonl", case): (lambda column: _found("us", "UTC")(column).dt.replace_time_zone(None), "DuckDB 1 gives a time with a zone in JSON as UTC's, and names no zone") for case in ("time_utc", "time_new_york", "time_tokyo")},
    })


def _plain_kind(kind):
    """A type as it is compared: categories by that alone, whatever order or name polars gives them."""
    return pl.Categorical() if kind == pl.Categorical and not isinstance(kind, pl.Enum) else kind


def _named(column: str) -> pl.Expr:
    return pl.col("^" + re.escape(column) + "$") if column == "*" or column.startswith("^") else pl.col(column)


def _told(column: pl.Series) -> str:
    return f"{column.dtype} {column.to_list()}"[:160]


def _python_objects(kind) -> bool:
    """Whether pandas holds a column of this type as Python's objects, and so keeps its values and forgets its type."""
    return kind.is_nested() or kind.is_decimal() or kind in (pl.Null, pl.Binary, pl.Boolean, pl.Date, pl.Time, pl.String)


def _same(one: pl.Series, other: pl.Series, by_value: bool = False) -> bool:
    if by_value and _python_objects(other.dtype):
        return one.to_list() == other.to_list()
    if _plain_kind(one.dtype) != _plain_kind(other.dtype) or len(one) != len(other):
        return False
    if one.dtype.is_float():  # -0.0 is not 0.0: a reader that goes by way of text or of whole numbers loses it
        signs = [(None if v is None else math.copysign(1.0, v) if v == 0 else 0) for v in one], [(None if v is None else math.copysign(1.0, v) if v == 0 else 0) for v in other]
        if signs[0] != signs[1]:
            return False
    return one.alias("v").equals(other.alias("v"), null_equal=True)


def _compare(reader: str, name: str, fmt: str, expected: pl.DataFrame, cases: dict, read) -> list[str]:
    """What is wrong with a table as one reader gives it. *cases* is each column's name in TYPES, where it has one."""
    rights = {column: RIGHTLY_OTHERWISE.get((reader, fmt, case)) or RIGHTLY_OTHERWISE.get((reader, "typed" if fmt in ("parquet", "ipc") else "text", case)) for column, case in cases.items()}
    refused = [column for column, right in rights.items() if right and right[0] is None]
    said = f"{name}.{fmt} by {reader}"
    try:
        got = read()
    except BaseException as error:  # noqa: BLE001 - polars' panics are no Exception, and each is a reader that differs
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        return [] if refused else [f"{said}: {type(error).__name__}: {str(error)[:200]}"]
    if refused:
        return [f"{said}: is read now, so its line in RIGHTLY_OTHERWISE can go or say as what"]
    if got.columns != expected.columns:
        return [f"{said}: its columns are {got.columns}, and {expected.columns} were written"]
    wrong = []
    for column in expected.columns:
        written, right = expected[column], rights.get(column)
        wanted = right[0](written) if right else written
        wanted = _in_pandas(wanted) if reader == "pandas" and not right else wanted
        if (reader, fmt) == ("sql", "jsonl") and written.dtype == pl.Null and _version("duckdb") < (2, 0):
            wanted = written.cast(pl.String)  # DuckDB 1 has a type for a field that is always empty
        if not _same(got[column], wanted, reader == "pandas"):
            wrong.append(f"{said}: {column!r} is {_told(got[column])}, and {_told(wanted)} was written")
        elif right and cases[column] == name and _same(got[column], written):
            wrong.append(f"{said}: {column!r} is as it was written: its line in RIGHTLY_OTHERWISE can go")
    return wrong


# --- The tables ------------------------------------------------------------------


def _by_chance(count: int, kinds: list) -> dict:
    """Tables of a few of these types, under a few of the names, of a few rows and of none."""
    chance = random.Random(20261227)
    made = {}
    for number in range(count):
        rows, columns, cases = chance.choice([0, 1, 7, 40]), {}, {}
        for name in chance.sample(NAMES, chance.randint(1, 8)):
            kind = chance.choice(kinds)
            places = [chance.randrange(3) for _ in range(rows)]
            columns[name], cases[name] = TYPES[kind].gather(places) if rows else TYPES[kind].clear(), kind
        made[f"chance_{number}"] = (pl.DataFrame(columns), cases)
    return made


def _tables() -> dict:
    tables = {kind: (pl.DataFrame({"v": column}), {"v": kind}) for kind, column in TYPES.items()}
    tables["names"] = (pl.DataFrame({name: [number, -number] for number, name in enumerate(NAMES)}), {})
    tables["wide_names"] = (pl.DataFrame({name: TYPES["int128"] for name in ("^x$", "x", "*")}), dict.fromkeys(("^x$", "x", "*"), "int128"))
    tables["no_rows"] = (pl.DataFrame({"a": S([], dtype=pl.Int64), "b": S([], dtype=pl.String)}), {})
    return tables


TABLES = _tables()
#: What no reader of one kind takes at all is read alone, or it would hide the rest of its table
TYPED_BY_CHANCE = _by_chance(24, [kind for kind in TYPES if not any(right is None for (_, _, case), (right, _) in RIGHTLY_OTHERWISE.items() if case == kind)])
#: In text, a column that is all empty, or all of one kind of time, says no more what it is: the types that a value says
TEXT_BY_CHANCE = _by_chance(24, ["int8", "int64", "float64", "not_finite", "boolean", "text"])


@pytest.fixture(scope="module")
def work(tmp_path_factory):
    """One pipeline with every table in both of the formats that hold types, and another that pins it.

    Below a folder with the name of a key and of a reference, and pinned at its second version, so a folder's files are
    in the store in two places: the first part with the first version.
    """
    root = tmp_path_factory.mktemp("readers").resolve() / "year=1999" / "{int8_parquet}"
    ours, theirs = root / "ours", root / "theirs"
    (ours / "_data").mkdir(parents=True)
    entries, later = {}, []
    for fmt in ("parquet", "ipc"):
        ending, write = WRITERS[fmt]
        for name, (frame, _) in {**TABLES, **TYPED_BY_CHANCE}.items():
            write(frame, ours / "_data" / f"{name}.{ending}")
            entries[f"{name}_{fmt}"] = {"path": f"./_data/{name}.{ending}", "docs": "d"}
        for key, (values, held) in {**KEYS, **STORED}.items():
            stem = f"key_{key.replace(' ', '_')}"
            for number, value in enumerate(values):
                part = ours / "_data" / f"{stem}_{fmt}" / f"{key}={value}" / f"part.{ending}"
                rows = pl.DataFrame({"x": [number], **({key: held[number : number + 1]} if key in STORED else {})})
                if number:
                    later.append((write, rows, part))
                    continue
                part.parent.mkdir(parents=True)
                write(rows, part)
            entries[f"{stem}_folder_{fmt}"] = {"path": f"./_data/{stem}_{fmt}", "docs": "d", "format": fmt}
            entries[f"{stem}_glob_{fmt}"] = {"path": f"./_data/{stem}_{fmt}/**/*.{ending}", "docs": "d"}
    _manifest(ours, {"project": {"id": "acme/ours"}, "dataframes": entries})
    _manifest(theirs, {"project": {"id": "acme/theirs"}, "dependencies": {"acme/ours": {"path": "../ours"}}})
    commit_pipeline(ours)
    with kept_out_of_home(root / "home"), pytest.MonkeyPatch.context() as patch:
        patch.setenv(config.STORE_ENV_VAR, str(root / "store"))
        snapshot.make(ours, store=FolderStore(root / "store"))
        for write, rows, part in later:
            part.parent.mkdir(parents=True)
            write(rows, part)
        snapshot.make(ours, store=FolderStore(root / "store"))
        assert not lock.pin(theirs, FolderStore(root / "store")).problems
    return ours, theirs


def _manifest(folder: Path, table: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")


@pytest.fixture
def store(work, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work[0].parent / "store"))


def _of_pandas(frame) -> pl.DataFrame:
    assert list(frame.index) == list(range(len(frame))) and frame.index.name is None, f"the rows are named by {frame.index!r}"
    return pl.from_pandas(frame) if frame.shape[1] else pl.DataFrame()


def _in_duckdb(text: str) -> pl.DataFrame:
    from chartbook.backends import duckdb_connection

    return duckdb_connection(":memory:").sql(f"select * from {text}").pl()


#: Every way to read a dataframe by its reference: ``(ref, project_dir)`` to a polars frame. The name before a dash is the reader in RIGHTLY_OTHERWISE
READERS = {
    "polars": lambda ref, at: data.load(ref, project_dir=at).collect(),
    "polars_eager": lambda ref, at: data.load(ref, format="polars_eager", project_dir=at),
    "pandas": lambda ref, at: _of_pandas(data.load(ref, format="pandas", project_dir=at)),
    "sql": lambda ref, at: data.sql(f"select * from {{{ref}}}", project_dir=at).collect(),
}
#: What data.load(format=) takes that is another of its names
OTHER_NAMES = {"polars-lazyframe"}


def _by_path(name: str, fmt: str, ours: Path) -> pl.DataFrame:
    return {"parquet": pl.read_parquet, "ipc": pl.read_ipc}[fmt](data.path(name, project_dir=ours))


@pytest.mark.parametrize("fmt", ["parquet", "ipc"])
def test_every_reader_gives_what_was_written(work, store, fmt):
    ours, theirs = work
    wrong = []
    for name, (frame, cases) in {**TABLES, **TYPED_BY_CHANCE}.items():
        for reader, read in READERS.items():
            wrong += _compare(reader, name, fmt, frame, cases, lambda: read(f"{name}_{fmt}", ours))
            wrong += [f"(pinned) {line}" for line in _compare(reader, name, fmt, frame, cases, lambda: read(f"acme/ours:{name}_{fmt}", theirs))]
        wrong += _compare("path", name, fmt, frame, cases, lambda: _by_path(f"{name}_{fmt}", fmt, ours))
        if fmt == "parquet":  # the text that stands for a file in SQL of your own; an Arrow IPC file has none
            wrong += _compare("sql", name, fmt, frame, cases, lambda: _in_duckdb(data.ref(f"{name}_{fmt}", project_dir=ours)))
    assert not wrong, "\n".join(wrong)


@pytest.fixture
def ours(tmp_path):
    """A folder for one more pipeline, below one that looks like a key."""
    folder = tmp_path.resolve() / "above=1" / "ours"
    (folder / "_data").mkdir(parents=True)
    return folder


@pytest.mark.parametrize("fmt", ["csv", "jsonl"])
def test_every_reader_reads_text_alike(ours, fmt):
    """A CSV or JSON lines file has no types: polars, asked of the whole file, says what they are, and the values are what was written."""
    ending, write = WRITERS[fmt]
    entries, tables = {}, {}
    for name, (frame, cases) in {**TABLES, **TEXT_BY_CHANCE, **_text_only()}.items():
        if _version("polars") < (2, 0) and {"uint64", "int128"} & set(cases.values()):
            continue  # polars 1 finds no number past 64 bits in text, and writes none to JSON
        try:
            write(frame, ours / "_data" / f"{name}.{ending}")
        except BaseException:  # noqa: BLE001 - a type that polars writes to no such file, said by an error or by a panic
            assert set(cases.values()) & NOT_WRITTEN[fmt], f"{name}: polars does not write it to {fmt}: a line in NOT_WRITTEN"
            continue
        entries[name], tables[name] = {"path": f"./_data/{name}.{ending}", "docs": "d"}, (frame, cases)
    _manifest(ours, {"project": {"id": "acme/ours"}, "dataframes": entries})
    wrong = []
    for name, (frame, cases) in tables.items():
        path = ours / "_data" / f"{name}.{ending}"
        if not frame.height and fmt == "jsonl":
            continue  # a file of no bytes
        if fmt == "jsonl":  # polars gives many fields in an order of its own, another each time
            expected = pl.read_ndjson(path, infer_schema_length=None).select([_named(column) for column in frame.columns])
        else:
            expected = pl.read_csv(path, infer_schema_length=None)
        for column in frame.columns:
            if cases.get(column) in ("int64", "int64_gap", "uint64", "float64", "not_finite", "text", "text_like_nothing") and column in expected.columns:
                if not _same(expected[column].cast(frame.schema[column]), frame[column]) and frame.height and not (fmt == "jsonl" and cases[column] == "not_finite"):
                    wrong.append(f"{name}.{fmt}: {column!r} is {_told(expected[column])} in the file, and {_told(frame[column])} was written")
        for reader, read in READERS.items():
            wrong += _compare(reader, name, fmt, expected, cases, lambda: read(name, ours))
        wrong += _compare("sql", name, fmt, expected, cases, lambda: _in_duckdb(data.ref(name, project_dir=ours)))
    assert not wrong, "\n".join(wrong)


#: What polars writes to no file of that format
NOT_WRITTEN = {
    "csv": {"binary", "length_us", "length_ms", "length_ns", "list", "struct", "array", "list_of_structs"},
    "jsonl": {"binary"},
}


def _text_only() -> dict:
    """Shapes of a text file that no type says: a field few lines have, very many fields, whole numbers of both signs."""
    sparse = pl.DataFrame({f"c{number}": [1.5 if row == number else None for row in range(40)] for number in range(40)})
    return {
        "sparse": (sparse, {}), "wide": (pl.DataFrame({f"c{number}": [number, 1] for number in range(210)}), {}),
        "signs": (pl.DataFrame({"v": [1, -1, 2], "w": [0.5, math.inf, 1.0]}), {}),
    }


def test_every_reader_gives_a_partitions_key_alike(work, store):
    """The keys of a folder and of a glob, in both formats: what the folder's name says, whoever reads it, and from the store too."""
    ours, theirs = work
    wrong = []
    for key, (written, read_as) in {**KEYS, **STORED}.items():
        stem = f"key_{key.replace(' ', '_')}"
        wanted = {number: value for number, value in enumerate(read_as if read_as is not None else written)}
        for fmt in ("parquet", "ipc"):
            for shape in ("folder", "glob"):
                for at, ref in ((ours, f"{stem}_{shape}_{fmt}"), (theirs, f"acme/ours:{stem}_{shape}_{fmt}"))[: 1 if (fmt, shape) == ("ipc", "glob") else 2]:
                    kinds = {}
                    for reader, read in READERS.items():
                        said = f"{key}={written} in a {shape} of {fmt} by {reader}{' (pinned)' if at is theirs else ''}"
                        try:
                            frame = read(ref, at)
                        except BaseException as error:  # noqa: BLE001 - polars' panics are no Exception
                            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                                raise
                            wrong.append(f"{said}: {type(error).__name__}: {str(error)[:200]}")
                            continue
                        if key in NO_KEY:
                            if frame.columns != ["x"] and not (reader == "pandas" and shape == "folder" and at is ours):
                                wrong.append(f"{said}: is a key now, so it can leave NO_KEY")
                            continue
                        if frame.columns != ["x", key]:
                            wrong.append(f"{said}: its columns are {frame.columns}")
                            continue
                        kinds[reader] = frame.schema[key]
                        got = dict(zip(frame["x"].to_list(), frame[key].to_list()))
                        if key == "huge":  # past 64 bits: text or a decimal, by reader, with every digit
                            got = {number: int(value) for number, value in got.items()}
                        elif key in ("day", "when") and reader == "pandas":  # polars hands pandas a date as a time
                            got = {number: value.date() for number, value in got.items()}
                        if got != wanted or any(type(got[n]) is not type(wanted[n]) for n in got if reader != "pandas"):
                            wrong.append(f"{said}: {got}, and the folders are {wanted}")
                    if shape == "folder" and fmt == "parquet" and key not in NO_KEY:
                        kept = data.load(ref, format="pandas", project_dir=at)[key].dtype.name
                        if kept != "category":
                            wrong.append(f"{key} in a folder of {fmt}{' (pinned)' if at is theirs else ''}: {kept} in pandas, which has a folder's keys as categories")
                    if key == "level":  # DuckDB has no type of polars' for text kept once
                        kinds.pop("sql", None)
                    if key != "huge" and len({kind for reader, kind in kinds.items() if reader != "pandas"}) > 1:
                        wrong.append(f"{key} in a {shape} of {fmt}: {kinds}")
    assert not wrong, "\n".join(wrong)


#: One file for each of ``read_options``, that reads otherwise without it: its text, the options, and what it holds
OPTIONS = {
    ("csv", "separator"): ("a;b\n1;2\n", {"separator": ";"}, {"a": [1], "b": [2]}),
    ("csv", "has_header"): ("1,x\n2,y\n", {"has_header": False}, {"column_1": [1, 2], "column_2": ["x", "y"]}),
    ("csv", "quote_char"): ("a,b\n'x,y',1\n", {"quote_char": "'"}, {"a": ["x,y"], "b": [1]}),
    ("csv", "skip_lines"): ("made by hand\na,b\n1,2\n", {"skip_lines": 1}, {"a": [1], "b": [2]}),
    ("csv", "null_values"): ('a,b\nNA,1\n"NA",2\n3,"-"\n', {"null_values": ["NA", "-"]}, {"a": [None, None, 3], "b": [1, 2, None]}),
    ("csv", "decimal_comma"): ("a;b\n1,5;x\n-0,25;y\n", {"separator": ";", "decimal_comma": True}, {"a": [1.5, -0.25], "b": ["x", "y"]}),
    ("csv", "schema_overrides"): (
        "zip,^yes$,at\n00123, T ,2024-01-01T10:00:00+02:00\n00456,maybe,2024-01-02T00:00:00Z\n", {"schema_overrides": {"zip": "String", "^yes$": "Boolean", "at": "Datetime"}},
        {"zip": ["00123", "00456"], "^yes$": [True, None], "at": [datetime(2024, 1, 1, 8), datetime(2024, 1, 2)]},
    ),
    ("csv", "infer_schema_length"): ("a\n1\n2\n", {"infer_schema_length": 1}, {"a": [1, 2]}),
    ("jsonl", "schema_overrides"): (
        '{"zip": 123, "*": "7", "d": "2024-01-02"}\n{"zip": 45, "*": " 8 ", "d": null}\n', {"schema_overrides": {"zip": "String", "*": "Int32", "d": "Date"}},
        {"zip": ["123", "45"], "*": [7, 8], "d": [date(2024, 1, 2), None]},
    ),
    ("jsonl", "infer_schema_length"): ('{"a": 1}\n{"a": 2}\n', {"infer_schema_length": 1}, {"a": [1, 2]}),
}


def test_every_reader_takes_every_option(ours):
    assert set(OPTIONS) == {(fmt, option) for fmt, options in formats.READ_OPTIONS.items() for option in options}, "one file in OPTIONS for each read_option"
    entries = {}
    for (fmt, option), (text, options, _) in OPTIONS.items():
        (ours / "_data" / f"{option}.{fmt}").write_text(text, encoding="utf-8", newline="\n")
        entries[f"{option}_{fmt}"] = {"path": f"./_data/{option}.{fmt}", "docs": "d", "read_options": options}
    _manifest(ours, {"project": {"id": "acme/ours"}, "dataframes": entries})
    wrong = []
    for (fmt, option), (_, _, held) in OPTIONS.items():
        for reader, read in READERS.items():
            frame = read(f"{option}_{fmt}", ours)
            got = {column: [None if isinstance(v, float) and math.isnan(v) else v.date() if fmt == "jsonl" and isinstance(v, datetime) else v for v in frame[column].to_list()] for column in frame.columns}
            if got != held:
                wrong.append(f"{option} of {fmt} by {reader}: {got}, and the file holds {held}")
    assert not wrong, "\n".join(wrong)


# --- What is said of a table, and not read of it --------------------------------------


def test_a_page_shows_the_table_that_a_reader_gets(work):
    """The index's columns and rows, the glimpse, the report of the data dictionary, and the preview of a React page."""
    ours, _ = work
    records = {record["id"].split(":")[-1]: record for record in index.build_index(load_manifest(ours))["records"] if record["kind"] == "Dataframe"}
    wrong = []
    for name, (frame, _) in {**TABLES, **TYPED_BY_CHANCE}.items():
        for fmt in ("parquet", "ipc"):
            said, path = f"{name}.{fmt}", ours / "_data" / f"{name}.{WRITERS[fmt][0]}"
            columns = [{"name": column, "dtype": index.dtype_name(kind)} for column, kind in frame.schema.items()]
            record = records[f"{name}_{fmt}"]
            if [{key: one[key] for key in ("name", "dtype")} for one in record["columns"]] != columns or record["row_count"] != frame.height:
                wrong.append(f"{said}: the index has {record.get('row_count')} rows of {record.get('columns')}")
            report = get_dataset_report(path)
            if report.get("error") or [(one["name"], one["dtype"], one["n_null"]) for one in report["columns"]] != [(c, str(k), frame[c].null_count()) for c, k in frame.schema.items()]:
                wrong.append(f"{said}: the report has {report.get('error') or report['columns']}")
            glimpse = get_dataframe_glimpse(path)
            if glimpse.startswith("Error") or not re.search(rf"Rows: {frame.height}\b", glimpse):
                wrong.append(f"{said}: the glimpse is {glimpse[:200]!r}")
        for dated in [None, *(column for column, kind in frame.schema.items() if kind.is_temporal() or kind == pl.String)]:
            preview = describe_frame(ours / "_data" / f"{name}.parquet", dated)["preview"]
            shown = [one["name"] for one in preview["columns"]]
            if not set(shown) <= set(frame.columns) or not preview["truncated"] and set(shown) != set(frame.columns) or bool(preview["rows"]) != bool(frame.height):
                wrong.append(f"{name}: the preview, dated by {dated!r}, has {shown}, and {len(preview['rows'])} rows")
    assert not wrong, "\n".join(wrong)


def test_two_references_in_one_query_are_each_their_own(work, store):
    """The folder is named ``{int8_parquet}``, as a reference is: a path put in for one is not read for the other."""
    for at, prefix in zip(work, ("", "acme/ours:")):
        query = f"select a.v as a, b.v as b from {{{prefix}int16_parquet}} a cross join {{{prefix}int8_parquet}} b, {{{prefix}text_ipc}} c"
        got = data.sql(query, project_dir=at).collect()
        assert (got.height, set(got["a"]), set(got["b"])) == (27, {1, None, -3}, {1, None, -128})


def test_pandas_keeps_an_index_that_pandas_wrote(tmp_path, monkeypatch):
    """Of a file and of a folder of parts, of the project's own and of a pin: the index is no column, and every number is as written."""
    pandas = pytest.importorskip("pandas", exc_type=ImportError)
    ours, theirs = tmp_path.resolve() / "ours", tmp_path.resolve() / "theirs"
    (ours / "_data" / "parts").mkdir(parents=True)
    days = pandas.date_range("2024-01-01", periods=4, name="day")
    whole = pandas.DataFrame({"v": [2**53 + 1, 2, 3, 4], "name": ["a", None, "c", "d"]}, index=days)
    whole.to_parquet(ours / "_data" / "one.parquet")
    for number in range(2):
        whole.iloc[number * 2 : number * 2 + 2].to_parquet(ours / "_data" / "parts" / f"{number}.parquet")
    _manifest(ours, {"project": {"id": "acme/ours"}, "dataframes": {"one": {"path": "./_data/one.parquet", "docs": "d"}, "parts": {"path": "./_data/parts", "docs": "d"}}})
    _manifest(theirs, {"project": {"id": "acme/theirs"}, "dependencies": {"acme/ours": {"path": "../ours"}}})
    commit_pipeline(ours)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    snapshot.make(ours, store=FolderStore(tmp_path / "store"))
    assert not lock.pin(theirs, FolderStore(tmp_path / "store")).problems
    for name in ("one", "parts"):
        written = pandas.read_parquet(ours / "_data" / "one.parquet")
        pandas.testing.assert_frame_equal(data.load(name, format="pandas", project_dir=ours), written, check_freq=False)
        pandas.testing.assert_frame_equal(data.load(f"acme/ours:{name}", format="pandas", project_dir=theirs), written, check_freq=False)


def _hashed(read) -> str:
    try:
        return read()
    except rowhash.NotHashed as error:
        return f"none: {error}"


def test_a_rows_hash_is_of_the_rows_that_a_reader_gets(work):
    """The same for the file as for its rows in memory, in any order; another where one value is another; none where it says why."""
    ours, _ = work
    wrong, hashes = [], {}
    for name, (frame, _) in {**TABLES, **TYPED_BY_CHANCE}.items():
        table = rowhash.Table(ours / "_data" / f"{name}.parquet")
        of_file = _hashed(lambda: rowhash.hash_rows(table).rows["all"])
        of_rows = _hashed(lambda: rowhash.hash_frame(frame))
        if of_file.startswith("none") != of_rows.startswith("none") or not of_file.startswith("none") and of_file != of_rows:
            wrong.append(f"{name}: {of_file} of the file, {of_rows} of its rows")
        if of_rows.startswith("none"):
            if not any(kind.is_nested() or str(kind) == "Int128" for kind in frame.schema.values()):
                wrong.append(f"{name}: {of_rows}")
            continue
        if _hashed(lambda: rowhash.hash_frame(frame.reverse().select(pl.nth(range(frame.width)[::-1])))) != of_rows:
            wrong.append(f"{name}: its rows and columns in another order have another hash")
        if name in TYPES and frame.height:
            hashes.setdefault(of_rows, []).append(name)
            if _hashed(lambda: rowhash.hash_frame(frame[1:])) == of_rows:
                wrong.append(f"{name}: a row less has the same hash")
    # Of each kind in its one type, so these are one table of rows to a hash
    alike = {frozenset(("nothing", "empty_floats", "empty_text")), frozenset(("int32", "uint16", "uint32")), frozenset(("length_ms", "length_ns"))}
    for names in hashes.values():
        if len(names) > 1 and not any(set(names) <= one for one in alike):
            wrong.append(f"one hash for {names}")
    for key, (values, _) in {**KEYS, **STORED}.items():
        folder = ours / "_data" / f"key_{key.replace(' ', '_')}_parquet"
        without = rowhash.hash_frame(pl.DataFrame({"x": range(len(values))}))
        read = _hashed(lambda: rowhash.hash_frame(formats.scan(folder).collect()))
        for place in (folder, folder / "**" / "*.parquet"):
            whole = _hashed(lambda: rowhash.hash_rows(rowhash.Table(place)).rows["all"])
            if (whole == without) != (key in NO_KEY) or key != "huge" and whole != read:
                wrong.append(f"{place.relative_to(ours)}: {whole}, and {read} of what is read of it, {without} without the key")
    assert not wrong, "\n".join(wrong)


def test_a_build_that_stands_in_for_a_pin_gives_the_pinned_rows(work, monkeypatch, tmp_path):
    """Another machine, with no snapshot of the author's: its own build, in another order and with a row more, is read as the pin by every reader."""
    ours, theirs = tmp_path.resolve() / "up", tmp_path.resolve() / "down"
    tables = {}
    for number, name in enumerate(NAMES):
        kind = list(TYPES)[number % len(TYPES)]
        if TYPES[kind].dtype.is_nested() or kind.startswith("length") or kind == "int128" or name == "ds":
            kind = "text"
        tables[f"t{number}"] = (pl.DataFrame({"ds": [date(2024, 1, 1), date(2024, 1, 2), None], name: TYPES[kind]}), kind, name)
    (ours / "_data").mkdir(parents=True)
    _manifest(ours, {"project": {"id": "acme/up"}, "dataframes": {t: {"path": f"./_data/{t}.parquet", "docs": "d", "date_col": "ds"} for t in tables}})
    _manifest(theirs, {"project": {"id": "acme/down"}, "dependencies": {"acme/up": {"path": "../up"}}})
    for t, (frame, _, _) in tables.items():
        frame.write_parquet(ours / "_data" / f"{t}.parquet")
    commit_pipeline(ours)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "author"))
    snapshot.make(ours, store=FolderStore(tmp_path / "author"))
    assert not lock.pin(theirs, FolderStore(tmp_path / "author")).problems
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "reader"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "reader-cache"))
    resolve._said_stand_ins.clear()
    for t, (frame, _, _) in tables.items():
        later = frame.head(1).with_columns(ds=pl.lit(date(2024, 2, 1)))
        pl.concat([frame.reverse(), later]).write_parquet(ours / "_data" / f"{t}.parquet")
    snapshot.make(ours, store=FolderStore(tmp_path / "reader"))
    wrong = []
    for t, (frame, kind, name) in tables.items():
        assert resolve.resolve(f"acme/up:{t}", start_dirs=[theirs]).stands_in, t
        for reader, read in READERS.items():
            wrong += _compare(reader, f"stood in, {name!r}, {kind}", "parquet", frame.reverse(), {name: kind}, lambda: read(f"acme/up:{t}", theirs))
    assert not wrong, "\n".join(wrong)


# --- A table and a query in a database ----------------------------------------------

#: A value of each of DuckDB's types, in its SQL: what the index says of a column is what a reader gets
IN_DUCKDB = {
    "boolean": "true", "tinyint": "1::tinyint", "smallint": "1::smallint", "integer": "1", "bigint": "1::bigint", "hugeint": "170141183460469231731687303715884105727", "utinyint": "1::utinyint",
    "usmallint": "1::usmallint", "uinteger": "1::uinteger", "ubigint": "18446744073709551615::ubigint", "uhugeint": "1::uhugeint", "float": "1.5::float", "double": "1.5::double", "decimal": "1.50::decimal(10,2)",
    "varchar": "'it''s'", "blob": "'\\x00'::blob", "date": "date '2024-01-01'", "time": "time '10:00:00'", "timestamp": "timestamp '2024-01-01 10:00:00'", "timestamp_ms": "'2024-01-01 10:00:00'::timestamp_ms",
    "timestamp_ns": "'2024-01-01 10:00:00.000000001'::timestamp_ns", "timestamp_s": "'2024-01-01 10:00:00'::timestamp_s", "timestamptz": "timestamptz '2024-01-01 10:00:00+02'", "uuid": "'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'::uuid",
    "enum": "'lo'::enum('lo', 'hi')", "list": "[1, 2]", "struct": "{'a': 1}", "array": "[1, 2]::integer[2]", "bit": "'101'::bit", "map": "map {'a': 1}",
}
#: DuckDB's types that are not read alike, and why
NOT_FROM_DUCKDB = {
    "interval": "polars takes no length of time from DuckDB: said by name, below", "union": "pyarrow takes none", "null": "no table has a column of it",
    **dict.fromkeys(("bignum", "geometry", "time with time zone", "timestamptz_ns", "time_ns", "tuple", "type", "variant"), "rare, and not in every DuckDB that ChartBook takes"),
}


def test_a_table_and_a_query_in_a_database_are_read_alike(ours):
    """And snapshotted as they are read: a query that ends in ``;`` or in a comment could be loaded and not snapshotted."""
    import duckdb

    has = {name.lower() for (name,) in duckdb.sql("select distinct logical_type from duckdb_types()").fetchall()}
    assert not has - {"timestamp with time zone"} - set(IN_DUCKDB) - set(NOT_FROM_DUCKDB), "a value of it in IN_DUCKDB"
    names = {kind: NAMES[number % len(NAMES)] for number, kind in enumerate(IN_DUCKDB)}
    connection = duckdb.connect(str(ours / "_data" / "a.duckdb"))
    entries = {}
    for kind, value in IN_DUCKDB.items():
        column = '"' + names[kind].replace('"', '""') + '"'
        connection.execute(f"create table t_{kind} as select {value} as {column} union all select null")
        entries[f"t_{kind}"] = {"source": "local", "table": f"t_{kind}", "docs": "d"}
    for ending in ("", ";", " -- all of it", ";\n/* all */", "\n"):
        entries[f"q_{len(entries)}"] = {"source": "local", "query": f"select * from t_varchar{ending}", "docs": "d"}
    connection.execute("create table lengths as select interval 1 day as v")
    connection.close()
    _manifest(ours, {"project": {"id": "acme/ours"}, "sources": {"local": {"backend": "duckdb", "url": "duckdb:///./_data/a.duckdb"}}, "dataframes": entries})
    commit_pipeline(ours)
    records = {record["id"].split(":")[-1]: record for record in index.build_index(load_manifest(ours))["records"] if record["kind"] == "Dataframe"}
    taken = snapshot.make(ours, store=FolderStore(ours.parent / "store")).snapshot
    wrong = []
    for name in entries:
        loaded = data.load(name, project_dir=ours).collect()
        column = names[name[2:]] if name.startswith("t_") else names["varchar"]
        if loaded.columns != [column] or loaded.height != (2 if name.startswith("t_") else 2):
            wrong.append(f"{name}: {loaded.columns}, {loaded.height} rows")
        if [one["name"] for one in records[name]["columns"]] != loaded.columns or records[name]["row_count"] != loaded.height:
            wrong.append(f"{name}: the index has {records[name]['row_count']} rows of {records[name]['schema']}")
        queried = data.sql(f"select * from {{{name}}}", project_dir=ours).collect()
        if not _same(queried[column], loaded[column]):
            wrong.append(f"{name}: {_told(queried[column])} by sql, {_told(loaded[column])} by load")
    assert not wrong, "\n".join(wrong)
    assert taken is not None
    with pytest.raises(BackendError, match="'v': a length of time"):
        data.sql("select t.* from lengths t, {t_date}", project_dir=ours)


# --- Nothing is left out ------------------------------------------------------------


def test_every_type_format_and_reader_is_here():
    """What is added later is read by all of them too, or its line says why not."""
    known = {type(column.dtype).__name__ for column in TYPES.values()} | set(NO_COLUMN) | LATER
    kinds, left = set(), [pl.DataType]
    while left:
        kind = left.pop()
        below = [one for one in kind.__subclasses__() if one.__module__.startswith("polars")]
        left += below
        if not below:
            kinds.add(kind.__name__)
    assert not kinds - known, "a column of it in TYPES (tests/test_every_reader_agrees.py)"
    assert set(WRITERS) == set(formats.FORMATS)
    returned = set(re.findall(r"'([a-z_-]+)'", data._invalid_format("x").split("Must be")[1]))
    assert returned == {name for name in READERS if name != "sql"} | OTHER_NAMES
    unknown = {case for _, _, case in RIGHTLY_OTHERWISE} - set(TYPES)
    assert not unknown, unknown
    assert all(why for _, why in RIGHTLY_OTHERWISE.values())


@pytest.mark.parametrize("name, text, wanted", [
    ("capitals.csv", "A,a\n1.5,2.5\n3.5,4.5\n", [(1.5, 2.5), (3.5, 4.5)]),
    ("text_and_number.csv", "A,a\nx,2.5\ny,4.5\n", [("x", 2.5), ("y", 4.5)]),
    ("no_name.jsonl", '{"": 1, "b": 2}\n', None),  # of one column or two, by the DuckDB there is
])
def test_sql_reads_a_file_whose_columns_it_cannot_be_told_the_types_of(tmp_path, name, text, wanted):
    """Two names that differ in capitals alone, and a field with no name: each was an error once DuckDB was told the types."""
    (tmp_path / name).write_text(text, encoding="utf-8", newline="\n")
    _manifest(tmp_path, {"project": {"id": "acme/ours"}, "dataframes": {"t": {"path": f"./{name}", "docs": "d"}}})
    for read in (data.sql("select * from {t}", project_dir=tmp_path).collect(), _in_duckdb(data.ref("t", project_dir=tmp_path))):
        assert read.height == text.count("\n") - name.endswith(".csv")
        assert wanted is None or read.rows() == wanted


def test_a_reference_in_sql_is_given_of_a_file_that_polars_does_not_read(tmp_path):
    """A field that is a number in one line and a list in another is JSON to DuckDB, whose reader ``data.ref`` names."""
    (tmp_path / "t.jsonl").write_text('{"a": 1}\n{"a": [1]}\n', encoding="utf-8", newline="\n")
    _manifest(tmp_path, {"project": {"id": "acme/ours"}, "dataframes": {"t": {"path": "./t.jsonl", "docs": "d"}}})
    assert _in_duckdb(data.ref("t", project_dir=tmp_path)).rows() == [("1",), ("[1]",)]
