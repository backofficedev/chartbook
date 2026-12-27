"""What is read back is what was written: a folder of parquet parts as pandas, and a table's gaps and codes."""

import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from chartbook import claims, formats

pd = pytest.importorskip("pandas")
pytest.importorskip("pyarrow")


def _location(folder: Path, files=None, listed=None):
    return SimpleNamespace(path=folder, files=files, listed=listed, format=None, read_options=None, inside=None)


def _parts(folder: Path) -> list:
    folder.mkdir(parents=True)
    for number, values in enumerate(([2**53 + 1, None], [3, 4])):
        frame = pd.DataFrame({
            "big": pd.array(values, dtype="Int64"),
            "grade": pd.Categorical(["lo", "hi"], categories=["lo", "hi"], ordered=True),
            "day": [datetime.date(2024, 1, 1), datetime.date(2024, 1, 2)],
        }, index=pd.Index([f"a{number}", f"b{number}"], name="firm"))
        frame.to_parquet(folder / f"part-{number}.parquet")
    return sorted(str(file) for file in folder.glob("*.parquet"))


def test_a_folder_of_parts_is_read_as_pandas_reads_it_wherever_it_is(tmp_path):
    """Found by a tester: read from a pin, or beside a README, whole numbers with a gap came back as floats, and the index as a column."""
    files = _parts(tmp_path / "x=1" / "parts")  # under a folder that looks like a key, and is none of theirs
    clean = pd.read_parquet(files, partitioning=None)
    assert int(clean["big"].iloc[0]) == 2**53 + 1 and clean.index.name == "firm"
    (tmp_path / "x=1" / "parts" / "README.txt").write_text("parts\n", encoding="utf-8")
    read = formats.to_pandas(_location(tmp_path / "x=1" / "parts"))
    pd.testing.assert_frame_equal(read, clean)
    assert int(read["big"].iloc[0]) == 2**53 + 1 and read["grade"].cat.ordered


@pytest.mark.parametrize("later", [
    {"a": [2], "b": [3]}, {"a": [2.5]}, {"a": ["2"]}, {"b": [2]},
])
def test_parts_that_differ_are_left_to_the_scan(tmp_path, later):
    """Pandas goes by the first file: another's extra column it drops, and its types it changes, without a word."""
    folder = tmp_path / "parts"
    folder.mkdir()
    for number, columns in enumerate(({"a": [1]}, later)):
        pd.DataFrame(columns).to_parquet(folder / f"{number}.parquet")
    files = sorted(str(file) for file in folder.glob("*.parquet"))
    assert formats._parts_as_pandas(files) is None
    (folder / "README.txt").write_text("parts\n", encoding="utf-8")  # so the folder is read as its parts
    with pytest.raises(Exception) as refused:
        formats.to_pandas(_location(folder))
    assert not isinstance(refused.value, (TypeError, AttributeError))


def test_a_file_whose_name_looks_like_a_pattern_is_read(tmp_path):
    path = tmp_path / "run [1].parquet"
    pd.DataFrame({"a": [1, 2]}).to_parquet(path)
    assert formats.to_pandas(_location(path))["a"].tolist() == [1, 2]


def _csv(frame, **units) -> str:
    return claims._dataframe_or_rows_to_csv(frame, "row", units_map=units or None, bounds_map=None, where="[tables.s]")


def test_a_gap_in_a_pandas_table_is_an_empty_cell():
    """It was the word `nan`, which made the column text, and could not be written at all under a unit."""
    frame = pd.DataFrame({"row": ["a", "b"], "coef": [1.5, 0.5], "se": [0.1, float("nan")], "label": ["x", None], "seen": [pd.Timestamp("2024-01-02"), pd.NaT]})
    lines = _csv(frame, se="pct").splitlines()
    assert lines[0] == "row,coef,se,label,seen" and lines[1].startswith("a,1.5,0.1,x,2024-01-02") and lines[2] == "b,0.5,,,"
    assert _csv(pd.DataFrame({"row": ["a"], 2024: [1.5]})) == "row,2024\na,1.5\n"  # a column that is a number keeps its values


def test_a_column_of_codes_with_a_leading_zero_stays_text():
    """The whole of it, or one column would hold both text and numbers. With a unit, or bounds, it is of numbers."""
    text = "row,fips,n,zero,rate,month\na,01001,12,0,0.5,01\nb,36061,3,1,,10\n"
    table = claims.parse_csv_payload(text, "row", units_map={}, bounds_map={"month": {"min": 1, "max": 12}}, where="t")
    assert table.rows_by_key["a"] == {"row": "a", "fips": "01001", "n": 12, "zero": 0, "rate": 0.5, "month": 1}
    assert table.rows_by_key["b"] == {"row": "b", "fips": "36061", "n": 3, "zero": 1, "rate": None, "month": 10}


def test_a_column_of_numbers_with_one_code_in_it_stays_of_numbers():
    """A long table of `item,value`: as text, a paper that cites its 0.42 no longer passed."""
    table = claims.parse_csv_payload("item,value\nzip,01001\nbeta,0.42\nneg,-3\n", "item", units_map={}, bounds_map={}, where="t")
    assert [row["value"] for row in table.rows_by_key.values()] == [1001, 0.42, -3]


def test_a_paper_may_cite_a_code_as_it_is_or_as_the_number_it_was():
    from chartbook.units import check_prose_match

    assert check_prose_match("01001", "01001").ok and check_prose_match("01001", "1001").ok and check_prose_match("36061", "36061").ok
    assert not check_prose_match("01001", "1002").ok and not check_prose_match("Texas", "12").ok


def test_a_missing_date_is_not_written_in_a_claim():
    with pytest.raises(ValueError, match="missing date"):
        claims._toml_scalar(pd.NaT)


def test_a_tables_file_of_another_build_is_said_once(tmp_path, capsys):
    from chartbook import resolve
    from chartbook.refs import parse_asset_ref

    taken = SimpleNamespace(commit="a" * 40, made_at="2026-12-27T05:00:00Z")
    for _ in range(2):
        resolve._say_another_drew_it(tmp_path, parse_asset_ref("acme/up:table/s"), "display", taken)
    said = capsys.readouterr().err
    assert said.count("its display file is from the build of aaaaaaa") == 1 and "not from the snapshot pinned" in said


