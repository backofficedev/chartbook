"""Data-read bugs found by the fourth overnight pass (2026-12-05).

- A CSV file in Latin-1 loaded, and failed only when collected, naming no
  file; one in UTF-16 loaded as columns of garbage.
- ``quote_char`` equal to the separator read no rows in polars, and was
  refused by DuckDB.
- ``data.load`` and ``data.sql`` read other values of one file: a quoted
  null value, a time with an offset under a Datetime override, a JSON lines
  glob whose files give one field a number and a text.
- ``data.sql`` ran ``copy … to`` at once, inside the call, and of two
  statements returned the last alone.
- ``data.sql`` of an unbuilt file said DuckDB's "No files found", naming no
  dataframe; its refusal of a CSV glob said "the format its entry gives" of
  an entry with no format, and gave format advice for a schema mismatch.
- A path written with backslashes was said as "no file is there yet".
"""

import codecs
from pathlib import Path

import pytest

from chartbook import data
from chartbook.backends import BackendError
from chartbook.errors import UnreadableTableError


def _pipeline(tmp_path: Path, body: str, files: dict) -> Path:
    folder = tmp_path / "p"
    folder.mkdir(parents=True)
    (folder / "chartbook.toml").write_text('[project]\nid = "r"\nname = "R"\n\n' + body, encoding="utf-8")
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return folder


def _both(name: str, folder: Path):
    loaded = data.load(name, project_dir=folder).collect()
    queried = data.sql("select * from {%s}" % name, project_dir=folder).collect()
    return loaded, queried


@pytest.mark.parametrize(
    "content, said",
    [
        ("a,b\ncafé,1\n".encode("latin-1"), "other than UTF-8"),
        (codecs.BOM_UTF16_LE + "a,b\n1,2\n".encode("utf-16-le"), "UTF-16"),
        (codecs.BOM_UTF32_LE + "a,b\n1,2\n".encode("utf-32-le"), "UTF-32"),
    ],
)
def test_a_csv_that_is_not_utf8_is_refused_by_name(tmp_path, content, said):
    folder = _pipeline(tmp_path, '[dataframes.t]\nname = "t"\npath = "_data/t.csv"\n', {"_data/t.csv": content})
    with pytest.raises(UnreadableTableError, match=f"Dataframe 't': .*t.csv is written in .*{said}.*Save it again as UTF-8"):
        data.load("t", project_dir=folder)
    with pytest.raises(UnreadableTableError, match="Save it again as UTF-8"):
        data.load("t", project_dir=folder, format="pandas")


def test_utf8_cut_inside_a_character_at_the_sample_end_is_read(tmp_path):
    from chartbook import formats

    head = b"a\n" + b"x" * (formats._ENCODING_BYTES - 3) + "é\n".encode("utf-8")
    folder = _pipeline(tmp_path, '[dataframes.t]\nname = "t"\npath = "_data/t.csv"\n', {"_data/t.csv": head})
    assert data.load("t", project_dir=folder).collect().height == 1


def test_a_quote_that_is_the_separator_is_refused(tmp_path):
    body = '[dataframes.t]\nname = "t"\npath = "_data/t.csv"\nread_options = { quote_char = "," }\n'
    folder = _pipeline(tmp_path, body, {"_data/t.csv": 'a,b\n"1,5",2\n'})
    with pytest.raises(ValueError, match="quote_char is ',', the separator too"):
        data.load("t", project_dir=folder)
    # A TSV's separator is a tab, and a comma may quote there
    body = '[dataframes.t]\nname = "t"\npath = "_data/t.tsv"\nread_options = { quote_char = "," }\n'
    folder = _pipeline(tmp_path / "tsv", body, {"_data/t.tsv": "a\tb\n1\t2\n"})
    assert data.load("t", project_dir=folder).collect().height == 1


def test_a_quoted_null_value_is_null_in_sql_too(tmp_path):
    body = '[dataframes.t]\nname = "t"\npath = "_data/t.csv"\nread_options = { null_values = ["NA"] }\n'
    folder = _pipeline(tmp_path, body, {"_data/t.csv": 'a\n1\n"NA"\n'})
    loaded, queried = _both("t", folder)
    assert loaded.to_dict(as_series=False) == queried.to_dict(as_series=False) == {"a": [1, None]}


def test_a_datetime_override_reads_offsets_alike(tmp_path):
    body = '[dataframes.t]\nname = "t"\npath = "_data/t.csv"\nread_options = { schema_overrides = { t = "Datetime" } }\n'
    folder = _pipeline(tmp_path, body, {"_data/t.csv": "t\n2024-01-31T10:00:00Z\n2024-01-31T10:00:00+02:00\n"})
    loaded, queried = _both("t", folder)
    assert loaded.equals(queried)
    assert loaded["t"].dt.hour().to_list() == [10, 8]


def test_a_json_lines_glob_of_mixed_types_reads_alike(tmp_path):
    body = '[dataframes.j]\nname = "j"\npath = "_data/j/*.jsonl"\n'
    folder = _pipeline(tmp_path, body, {"_data/j/1.jsonl": '{"a":1}\n', "_data/j/2.jsonl": '{"a":"x"}\n'})
    loaded, queried = _both("j", folder)
    assert sorted(loaded["a"].to_list()) == sorted(queried["a"].to_list()) == ["1", "x"]


def test_data_sql_runs_one_query_that_reads(tmp_path):
    folder = _pipeline(tmp_path, '[dataframes.a]\nname = "a"\npath = "_data/a.csv"\n', {"_data/a.csv": "x\n1\n"})
    out = tmp_path / "out.csv"
    with pytest.raises(BackendError, match="COPY statement"):
        data.sql(f"copy (select * from {{a}}) to '{out.as_posix()}'", project_dir=folder)
    assert not out.exists()
    with pytest.raises(BackendError, match="2 statements"):
        data.sql("select * from {a}; select 42", project_dir=folder)
    assert data.sql("select * from {a};", project_dir=folder).collect()["x"].to_list() == [1]
    assert data.sql("with b as (select * from {a}) from b", project_dir=folder).collect().height == 1


def test_data_sql_names_an_unbuilt_dataframe(tmp_path):
    body = (
        '[dataframes.built]\nname = "b"\npath = "_data/a.csv"\n\n'
        '[dataframes.unbuilt]\nname = "u"\npath = "_data/b.parquet"\n'
    )
    folder = _pipeline(tmp_path, body, {"_data/a.csv": "x\n1\n"})
    with pytest.raises(FileNotFoundError, match="Dataframe 'unbuilt': .*no file is there yet"):
        data.sql("select * from {built} join {unbuilt} using (x)", project_dir=folder)


def test_a_csv_glob_of_other_columns_is_said_as_a_mismatch(tmp_path):
    body = '[dataframes.parts]\nname = "p"\npath = "_data/c/*.csv"\n'
    folder = _pipeline(tmp_path, body, {"_data/c/1.csv": "a,b\n1,2\n", "_data/c/2.csv": "a,c\n1,2\n"})
    for read in (lambda: data.load("parts", project_dir=folder), lambda: data.sql("select * from {parts}", project_dir=folder)):
        with pytest.raises(UnreadableTableError) as said:
            read()
        message = str(said.value)
        assert message.startswith("Dataframe 'parts':")
        assert "the format its ending, .csv, says" in message and "same columns" in message
        assert 'format = "parquet"' not in message


def test_a_backslash_path_is_said_as_such_by_a_read(tmp_path):
    body = "[dataframes.win]\nname = \"w\"\npath = '.\\_data\\a.csv'\n"
    folder = _pipeline(tmp_path, body, {"_data/a.csv": "a\n1\n"})
    with pytest.raises(ValueError, match="written with backslashes.*'./_data/a.csv'"):
        data.load("win", project_dir=folder)


def test_a_compressed_csv_of_any_name_is_not_taken_for_latin1(tmp_path):
    import gzip

    folder = _pipeline(tmp_path, '[dataframes.t]\nname = "t"\npath = "_data/t.csv"\n', {"_data/t.csv": gzip.compress(b"a,b\n1,2\n")})
    assert data.load("t", project_dir=folder).collect().height == 1


def test_a_title_skip_lines_passes_over_is_not_read_for_its_encoding(tmp_path):
    body = '[dataframes.t]\nname = "t"\npath = "_data/t.csv"\nread_options = { skip_lines = 1 }\n'
    folder = _pipeline(tmp_path, body, {"_data/t.csv": b"Source: Banque de France \xa9 donn\xe9es\na,b\n1,2\n"})
    loaded, queried = _both("t", folder)
    assert loaded.to_dict(as_series=False) == queried.to_dict(as_series=False) == {"a": [1], "b": [2]}


def test_explain_analyze_and_pivot(tmp_path):
    folder = _pipeline(tmp_path, '[dataframes.a]\nname = "a"\npath = "_data/a.csv"\n', {"_data/a.csv": "x,y\n1,2\n"})
    out = tmp_path / "out.csv"
    with pytest.raises(BackendError, match="EXPLAIN statement"):
        data.sql(f"explain analyze copy (select * from {{a}}) to '{out.as_posix()}'", project_dir=folder)
    assert not out.exists()
    # A PIVOT is one query that reads, on DuckDB 1.5 (two statements of DuckDB's own) and 2.0 (MULTI)
    assert data.sql("pivot {a} on x using sum(y)", project_dir=folder).collect().to_dict(as_series=False) == {"1": [2]}


def test_a_declared_pivot_query_still_loads(tmp_path):
    body = (
        '[sources.local]\nbackend = "duckdb"\nurl = "duckdb:///:memory:"\n\n'
        '[dataframes.q]\nname = "q"\nsource = "local"\nquery = "pivot (select 1 as d, 2 as y) on d using sum(y)"\n'
    )
    folder = _pipeline(tmp_path, body, {})
    assert data.load("q", project_dir=folder).collect().to_dict(as_series=False) == {"1": [2]}


@pytest.mark.parametrize(
    "query",
    [
        "copy (pivot {a} on x using sum(y)) to '<out>'",
        "explain analyze copy (pivot {a} on x using sum(y)) to '<out>'",
        "create table z as pivot {a} on x using sum(y)",
    ],
)
def test_a_write_around_a_pivot_is_refused(tmp_path, query):
    folder = _pipeline(tmp_path, '[dataframes.a]\nname = "a"\npath = "_data/a.csv"\n', {"_data/a.csv": "x,y\n1,2\n"})
    out = tmp_path / "out.csv"
    with pytest.raises(BackendError):
        data.sql(query.replace("<out>", out.as_posix()), project_dir=folder)
    assert not out.exists()
    assert data.sql("with b as (from {a}) pivot b on x using sum(y);", project_dir=folder).collect().height == 1


def test_a_long_skipped_title_and_a_broken_gzip(tmp_path):
    import gzip

    body = '[dataframes.t]\nname = "t"\npath = "_data/t.csv"\nread_options = { skip_lines = 1 }\n'
    title = b"\xe9" * 70000 + b"\n"
    folder = _pipeline(tmp_path, body, {"_data/t.csv": title + "a\né\n".encode("latin-1")})
    with pytest.raises(UnreadableTableError, match="Save it again as UTF-8"):
        data.load("t", project_dir=folder)
    broken = gzip.compress(b"a\n1\n" * 1000)
    broken = broken[:20] + b"\xff" * 30 + broken[50:]
    folder = _pipeline(tmp_path / "gz", '[dataframes.t]\nname = "t"\npath = "_data/t.csv"\n', {"_data/t.csv": broken})
    with pytest.raises(UnreadableTableError, match="Dataframe 't'"):
        data.load("t", project_dir=folder)
