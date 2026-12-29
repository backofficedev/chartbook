"""What a project that has only ChartBook's small packages and polars can read, and what it is told of the rest.

The seven public modules read a pin with no DuckDB, no pyarrow and no numpy.
What does need one of them stops, and names what to add. Above all, where the
store does not have the pinned file, a build of yours is never read in its
place unless it was shown to hold the same rows.
"""

import json
import re
import subprocess
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest
import tomli_w

from chartbook import claims, config, formats, lock, rowhash, snapshot, standins
from chartbook.store import FolderStore
from tests.fixtures import commit_pipeline
from tests.small_client import HEAVY, make_environment

ADD_SQL = 'Add it: `pip install "chartbook[sql]"`'

#: Each read by itself, so that one that stops does not stop the next: what it gave, or what it raised.
_READS = """\
import json, sys
from chartbook import assets, claims, data, env, files, models, tables
from chartbook import formats, rowhash, standins
import polars as pl

def rows(frame):
    frame = frame.collect() if isinstance(frame, pl.LazyFrame) else frame
    return frame.height

told = {}
for name, read in json.loads(sys.stdin.read()).items():
    try:
        told[name] = ["gave", eval(read)]
    except BaseException as error:
        told[name] = [type(error).__name__, str(error)]
brought = sorted(name for name in ("duckdb", "pyarrow", "numpy") if name in sys.modules)
print(json.dumps({"told": told, "brought": brought}, default=str))
"""


def _read(python: Path, folder: Path, reads: dict) -> dict:
    done = subprocess.run(
        [str(python), "-c", _READS], input=json.dumps(reads), cwd=folder,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert done.returncode == 0, done.stderr
    # A line to type names that very environment, whose pip is not the first on a test's PATH
    its_pip = re.compile(r'`(?:[^`]*?-m|uv) pip install (?:--python (?:\\".*?\\"|\S+) )?')
    found = json.loads(its_pip.sub("`pip install ", done.stdout.splitlines()[-1]))
    return {**found["told"], "brought": found["brought"], "stderr": done.stderr}


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    """The Python of a project with only the client's packages."""
    return make_environment(tmp_path_factory.mktemp("small") / "env")


@pytest.fixture(scope="module")
def with_pandas(tmp_path_factory):
    """The same, and pandas with its numpy."""
    return make_environment(tmp_path_factory.mktemp("pandas") / "env", [name for name in HEAVY if name not in ("pandas", "numpy")])


@pytest.fixture(scope="module")
def with_duckdb(tmp_path_factory):
    """The same as the first, and DuckDB alone, without the pyarrow its frames come through."""
    return make_environment(tmp_path_factory.mktemp("duckdb") / "env", [name for name in HEAVY if name != "duckdb"])


def _write_manifest(directory: Path, table: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")


def _yields(days: int, revised: bool = False) -> pl.DataFrame:
    when = [date(2025, 12, 1) + timedelta(days=i) for i in range(days)]
    frame = pl.DataFrame({"ds": when, "y": [4.0 + i * 0.01 for i in range(days)]})
    return frame.with_columns(pl.when(pl.col("ds") == date(2025, 12, 14)).then(9.0).otherwise(pl.col("y")).alias("y")) if revised else frame


FRAMES = {
    "treasury": {"path": "./_data/treasury.parquet", "date_col": "ds", "docs": "d"},
    "table_csv": {"path": "./_data/table.csv", "docs": "d"},
    "lines": {"path": "./_data/lines.jsonl", "docs": "d"},
    "arrow": {"path": "./_data/arrow.arrow", "docs": "d"},
    "keyed": {"path": "./_data/keyed", "docs": "d"},
}


@pytest.fixture
def rates(tmp_path):
    """An upstream with a table in each format, a claim, a table, a model and some files."""
    directory = tmp_path.resolve() / "rates"
    _write_manifest(
        directory,
        {
            "project": {"id": "acme/rates"},
            "dataframes": FRAMES,
            "claims": {"slope": {"data_path": "./claims/slope.toml", "text": "The slope.", "lock": True}},
            "models": {"ar1": {"path": "./_models/ar1.joblib"}},
            "files": {"raw": {"path": "./_data/raw/**/*", "docs": "d", "lock": True}},
        },
    )
    folder = directory / "_data"
    (folder / "raw").mkdir(parents=True)
    (folder / "raw" / "a.txt").write_text("a", encoding="utf-8", newline="\n")
    frame = _yields(40)
    frame.write_parquet(folder / "treasury.parquet")
    frame.write_csv(folder / "table.csv")
    frame.write_ndjson(folder / "lines.jsonl")
    frame.write_ipc(folder / "arrow.arrow")
    for key in (1, 2):
        (folder / "keyed" / f"k={key}").mkdir(parents=True)
        frame.write_parquet(folder / "keyed" / f"k={key}" / "part.parquet")
    (directory / "_models").mkdir()
    (directory / "_models" / "ar1.joblib").write_bytes(b"weights")
    claims.write("slope", {"now": 0.5}, project_dir=directory)
    commit_pipeline(directory)
    return directory


@pytest.fixture
def report(tmp_path, rates, monkeypatch):
    """A report that pins it, with a DuckDB source and a claim of its own, in its author's store."""
    import duckdb

    directory = tmp_path.resolve() / "report"
    _write_manifest(
        directory,
        {
            "project": {"id": "acme/report"},
            "dependencies": {"acme/rates": {"path": "../rates"}},
            "sources": {"local": {"backend": "duckdb", "url": "duckdb:///./local.duckdb"}},
            "dataframes": {"in_source": {"source": "local", "table": "t", "docs": "d"}},
            "claims": {"mine": {"data_path": "./claims/mine.toml", "text": "Mine."}},
        },
    )
    with duckdb.connect(str(directory / "local.duckdb")) as connection:
        connection.execute("create table t as select 1 as x")
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "author"))
    snapshot.make(rates, store=FolderStore(tmp_path / "author"))
    assert not lock.pin(directory, FolderStore(tmp_path / "author")).problems
    return directory


class TestThePinnedFile:

    def test_every_format_and_every_kind_is_read_without_them(self, report, small):
        told = _read(small, report, {
            **{name: f"rows(data.load('acme/rates:{name}'))" for name in FRAMES},
            "eager": "rows(data.load('acme/rates:treasury', format='polars_eager'))",
            "path": "str(data.path('acme/rates:treasury'))",
            "as_of": "data.as_of('acme/rates:treasury')",
            "files": "len(data.files('acme/rates:keyed'))",
            "ref": "data.ref('acme/rates:treasury')[:13]",
            "index": "rows(assets.index('acme/rates:file/raw'))",
            "claim": "claims.get('acme/rates:claim/slope#now').value",
            "write": "claims.write('mine', {'now': 0.25}).name",
            "read_back": "claims.get('mine#now').value",
            "hashes": "[claims.load('mine').spec_hash, claims.load('mine').content_hash[:7]]",
            "model": "models.path('acme/rates:ar1').read_bytes().decode()",
            "env": "env.get('NOT_SET_ANYWHERE', default='x')",
        })
        assert told["brought"] == []
        assert {name: told[name] for name in FRAMES} == {name: ["gave", 80 if name == "keyed" else 40] for name in FRAMES}
        assert told["eager"] == ["gave", 40]
        assert told["path"][0] == "gave" and Path(told["path"][1]).is_file()
        assert told["as_of"] == ["gave", "2026-01-09"]
        assert told["files"] == ["gave", 2] and told["ref"] == ["gave", "read_parquet("]
        assert told["index"] == ["gave", 1]
        assert told["claim"] == ["gave", 0.5] and told["write"] == ["gave", "mine.toml"] and told["read_back"] == ["gave", 0.25]
        # Of its own folder's claim: the hash of what was read, and not of what a review covers, which the tool works out
        assert told["hashes"] == ["gave", [None, "sha256:"]]
        assert told["model"] == ["gave", "weights"] and told["env"] == ["gave", "x"]

    def test_sql_names_the_extra(self, report, small):
        told = _read(small, report, {
            "sql": "data.sql('select * from {acme/rates:treasury}')",
            "in_source": "data.load('in_source')",
            "sql_in_source": "data.sql('select * from {in_source}')",
            "connect": "data.connect('local')",
        })
        assert told["sql"] == ["ModuleNotFoundError", f"data.sql() needs DuckDB, which this project doesn't have. {ADD_SQL}"]
        assert told["sql_in_source"] == told["sql"]
        assert told["in_source"] == told["connect"] == [
            "ModuleNotFoundError", f"The source 'local', a DuckDB one, needs DuckDB, which this project doesn't have. {ADD_SQL}"
        ]

    def test_duckdb_alone_opens_a_connection_and_makes_no_frame(self, report, with_duckdb):
        told = _read(with_duckdb, report, {
            "sql": "data.sql('select * from {acme/rates:treasury}')",
            "connect": "data.connect('local').sql('select x from t').fetchall()",
        })
        assert told["sql"] == ["ModuleNotFoundError", f"data.sql() needs pyarrow beside DuckDB, which this project doesn't have. {ADD_SQL}"]
        assert told["connect"] == ["gave", [[1]]]

    def test_an_earlier_polars_is_named_and_not_a_missing_argument(self, monkeypatch):
        """DuckDB's lazy frames ask polars for what 1.33 brought: an earlier one said `unexpected keyword argument 'is_pure'`."""
        monkeypatch.setattr(pl, "__version__", "1.20.0")
        with pytest.raises(ImportError) as raised:
            formats.need_duckdb("data.sql()")
        assert str(raised.value) == f"data.sql() needs polars 1.33 or later beside DuckDB, and this project has 1.20.0. {ADD_SQL}"
        formats.need_duckdb("data.connect()", frames=False)
        monkeypatch.setattr(pl, "__version__", "1.33.0")
        formats.need_duckdb("data.sql()")

    def test_pandas_names_the_pyarrow_it_needs(self, report, small, with_pandas):
        read = {"pandas": "data.load('acme/rates:treasury', format='pandas')"}
        kind, said = _read(small, report, read)["pandas"]
        assert kind == "ModuleNotFoundError" and "add pandas to your project's requirements" in said
        kind, said = _read(with_pandas, report, read)["pandas"]
        assert kind == "ModuleNotFoundError" and "needs pyarrow beside pandas" in said


@pytest.fixture
def student(tmp_path, monkeypatch):
    """Another machine: another store and another cache, with nothing of the author's in them."""
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "student"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "student-cache"))
    standins._compared.clear()
    return FolderStore(tmp_path / "student")


def _rebuild(rates: Path, store, frame: pl.DataFrame, **options) -> None:
    """The student builds the upstream at the same commit: these rows, in other bytes."""
    frame.write_parquet(rates / "_data" / "treasury.parquet", **options)
    snapshot.make(rates, store=store)


NOT_CHECKED = (
    "may hold the same rows, and is not read unchecked. Checking a table's rows needs numpy and pyarrow, "
    "which this project doesn't have. Add them: `pip install numpy pyarrow`"
)


class TestABuildOfYourOwnInItsPlace:
    """The store does not have the pinned file, and has a build of the reader's own at the same commit."""

    @pytest.mark.parametrize("revised", [False, True])
    def test_one_that_cannot_be_checked_is_never_read(self, report, rates, student, small, revised):
        """The same rows or not: no read gives it, in any form, nor anything else of the dependency."""
        _rebuild(rates, student, _yields(48, revised))
        told = _read(small, report, {
            "load": "rows(data.load('acme/rates:treasury'))",
            "eager": "rows(data.load('acme/rates:treasury', format='polars_eager'))",
            "path": "str(data.path('acme/rates:treasury'))",
            "files": "[str(f) for f in data.files('acme/rates:treasury')]",
            "ref": "data.ref('acme/rates:treasury')",
            "as_of": "data.as_of('acme/rates:treasury')",
            "assets": "str(assets.path('acme/rates:dataframe/treasury'))",
            "catalog": "str(data.get_data_path('acme/rates', 'treasury'))",
        })
        for name in ("load", "eager", "path", "files", "ref", "as_of", "assets", "catalog"):
            kind, said = told[name]
            assert kind == "ModuleNotFoundError", (name, kind, said)
            assert said.startswith("acme/rates:treasury: the store does not have the file chartbook.lock pins. Your own build of it, ")
            assert said.endswith(NOT_CHECKED), said
        assert "read from your own build" not in told["stderr"]
        # And nothing was remembered of it, by which a later read would take it for checked
        assert not list((Path(config.get_cache_path()) / "rows" / "met").rglob("*.json"))

    def test_the_two_records_are_enough_where_they_say_the_same(self, report, rates, student, small):
        """Each period hashed by whoever made the two snapshots, with the same hash: no row is read to compare them."""
        _rebuild(rates, student, _yields(40), compression="snappy")
        pinned = lock.read_lock(report).assets["acme/rates:treasury"]
        assert not student.has(pinned["content_hash"])
        told = _read(small, report, {"load": "rows(data.load('acme/rates:treasury'))"})
        assert told["load"] == ["gave", 40] and told["brought"] == []
        assert "read from your own build" in told["stderr"]

    def test_a_revised_period_that_both_records_name_still_stops(self, report, rates, student, small):
        _rebuild(rates, student, _yields(40, revised=True))
        kind, said = _read(small, report, {"load": "rows(data.load('acme/rates:treasury'))"})["load"]
        assert kind == "ModuleNotFoundError" and said.endswith(NOT_CHECKED)

    def test_a_later_one_that_cannot_be_checked_does_not_hide_an_earlier_one_that_is_the_same(self, report, rates, student, small):
        _rebuild(rates, student, _yields(40), compression="snappy")
        _rebuild(rates, student, _yields(48, revised=True))
        assert len(snapshot.readable_snapshots(student)[0]) == 2
        told = _read(small, report, {"load": "data.load('acme/rates:treasury').collect()['y'].max()"})
        assert told["load"] == ["gave", pytest.approx(4.39)]  # and not the revision's 9.0

    def test_one_the_tool_has_checked_is_read_by_what_it_remembered(self, report, rates, student, small):
        """The tool's check leaves what it found in this machine's cache, by the pin and the bytes it compared."""
        _rebuild(rates, student, _yields(48))
        assert lock.verify(report, student).problems == []
        told = _read(small, report, {
            "load": "rows(data.load('acme/rates:treasury'))",
            "ref": "data.ref('acme/rates:treasury')",
        })
        assert told["load"] == ["gave", 40] and told["brought"] == []  # the pinned rows, and not the newer ones
        assert told["ref"] == [
            "ModuleNotFoundError", f"SQL over a build of yours that stands in for a pin needs DuckDB, which this project doesn't have. {ADD_SQL}"
        ]


class TestARecordIsNeverWrittenForWantOfALibrary:

    def test_the_rows_hash_stops_and_does_not_call_the_table_unhashed(self, rates, small):
        """`not_hashed` in a record means the table's own fault, and is remembered for its bytes: a later
        check, with every library there, would take it from the cache."""
        table = f"rowhash.Table({str(rates / '_data' / 'treasury.parquet')!r})"
        told = _read(small, rates, {
            "fields": f"rowhash.fields_of({table}, 'ds', content_hash='sha256:' + 'a' * 64)",
            "hash": f"rowhash.hash_rows({table}, 'ds')",
            "compare": f"rowhash.hash_in({table}, 'ds', {{'2025-12-01/2025-12-31': 'sha256:x'}}, '2025-12-31')",
            "frame": "rowhash.hash_frame(pl.DataFrame({'x': [1]}))",
        })
        for name in ("fields", "hash", "compare", "frame"):
            assert told[name][0] == "ModuleNotFoundError", told[name]
            assert told[name][1].startswith("Checking a table's rows needs numpy and pyarrow"), told[name]
        assert not list((Path(config.get_cache_path()) / "rows").rglob("*.json"))
        assert "rows" in rowhash.fields_of(rowhash.Table(rates / "_data" / "treasury.parquet"), "ds", content_hash="sha256:" + "a" * 64)
