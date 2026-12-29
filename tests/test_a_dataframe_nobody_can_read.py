"""A build that leaves a dataframe nobody can read has failed: ``chartbook run`` printed Built, exited 0, and advised to lock it.

The first run even locked it, by its bytes: ``Locked 1 output in chartbook.lock: prices (19 bytes)``.
"""

from __future__ import annotations

import json
import subprocess
import sys

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook.cli import main

BUILD = "import shutil, pathlib\npathlib.Path('NAME').parent.mkdir(exist_ok=True)\nshutil.copyfile('made', 'NAME')\n"


def _typed(*words):
    return CliRunner().invoke(main, list(words))


@pytest.fixture()
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    monkeypatch.setenv("CHARTBOOK_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    home = tmp_path.resolve() / "p"
    home.mkdir()
    monkeypatch.chdir(home)

    def declared(name):
        python = json.dumps(sys.executable)
        (home / "chartbook.toml").write_text(
            f"[project]\nid = \"acme/p\"\nname = \"P\"\n\n[scripts]\nbuild = '{python} build.py'\n\n[dataframes.prices]\npath = \"{name}\"\n", encoding="utf-8", newline="\n",
        )
        (home / "build.py").write_text(BUILD.replace("NAME", name), encoding="utf-8", newline="\n")
        (home / "README.md").write_text("# P\n", encoding="utf-8", newline="\n")
        (home / ".gitignore").write_text(f"/{name}\nmade\n", encoding="utf-8", newline="\n")
        for words in (["init", "--quiet"], ["add", "-A"], ["-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "--quiet", "-m", "P"]):
            subprocess.run(["git", *words], cwd=home, check=True, capture_output=True)
        return home

    return declared


def _written(home, name):
    """A good table, as this format has it."""
    frame, made = pl.DataFrame({"x": [1, 2, 3]}), home / "made"
    {".parquet": frame.write_parquet, ".csv": frame.write_csv, ".arrow": frame.write_ipc, ".ndjson": frame.write_ndjson}[name[name.rindex("."):]](made)
    return made


@pytest.mark.parametrize("locked", [False, True], ids=["first run", "locked before"])
@pytest.mark.parametrize(("name", "bad"), [
    ("prices.parquet", b"not a table"),
    ("prices.parquet", b""),
    ("prices.parquet", None),  # cut short
    ("prices.csv", b""),
    ("prices.csv", b"a;b\n1;2\n"),
    ("prices.csv", "caf\u00e9\nd\u00e9j\u00e0\n".encode("latin-1")),
    ("prices.arrow", b""),
    ("prices.ndjson", b"<html>503</html>\n"),
])
def test_the_build_has_failed(project, name, bad, locked):
    home = project(name)
    made = _written(home, name)
    if locked:
        assert _typed("run").exit_code == 0
    made.write_bytes(made.read_bytes()[:-6] if bad is None else bad)
    before = (home / "chartbook.lock").read_bytes() if locked else None

    result = _typed("run")
    assert result.exit_code == 1 and f"chartbook.toml: [dataframes.prices] path: {name}" in result.output, result.output
    assert "Built" not in result.output and "lock outputs" not in result.output and "Locked" not in result.output
    assert ((home / "chartbook.lock").read_bytes() if locked else None) == before
    if not locked:
        assert not (home / "chartbook.lock").exists()

    # The check says it in the same words, and no snapshot is made of it
    checked = _typed("run", "--check")
    assert checked.exit_code == 1 and f"[dataframes.prices] path: {name}" in checked.output, checked.output
    assert _typed("snapshot").exit_code == 1

    # Written whole, it is a build again
    _written(home, name)
    for words in (("run",), ("run", "--check", "--allow-untracked")):
        result = _typed(*words)
        assert result.exit_code == 0, result.output


@pytest.mark.parametrize("locked", [False, True], ids=["first run", "locked before"])
def test_rows_that_are_damaged_past_the_columns(project, locked):
    """The first rows say what the columns are, and a later one is no row of theirs."""
    home = project("prices.csv")
    if locked:
        (home / "made").write_text("a,b\n1,2\n", encoding="utf-8", newline="\n")
        assert _typed("run").exit_code == 0
    (home / "made").write_text("a,b\n" + "1,2\n" * 5000 + "1,2,3,4\n", encoding="utf-8", newline="\n")
    result = _typed("run")
    assert result.exit_code == 1 and "it left data that cannot be read:\n  prices: " in result.output, result.output
    assert "Built" not in result.output and "lock outputs" not in result.output
    assert (home / "chartbook.lock").exists() is locked
    assert "read_options = { skip_lines = 1 }" in result.output
    # The build has failed for the commands after it too
    for words in (["add", "-A"], ["-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "--quiet", "--allow-empty", "-m", "Locked"]):
        subprocess.run(["git", *words], cwd=home, check=True, capture_output=True)
    taken = _typed("snapshot")
    assert taken.exit_code == 1 and "its last build here failed" in taken.output, taken.output


def test_no_snapshot_is_made_of_damaged_rows_in_the_same_command(project):
    home = project("prices.csv")
    (home / "made").write_text("Rates, in percent\na,b\n1,2,3\n4,5,6\n", encoding="utf-8", newline="\n")
    result = _typed("run", "--snapshot")
    assert result.exit_code == 1 and "it left data that cannot be read:\n  prices: " in result.output, result.output
    assert not list((home.parent / "store").rglob("snapshot.json"))


def test_nothing_of_a_failed_build_is_locked(project):
    home = project("prices.csv")
    manifest = home / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + '\n[dataframes.good]\npath = "good.csv"\n', encoding="utf-8", newline="\n")
    (home / "good.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
    (home / "made").write_text("Rates, in percent\na,b\n1,2,3\n", encoding="utf-8", newline="\n")
    result = _typed("run")
    assert result.exit_code == 1 and "Locked" not in result.output, result.output
    assert not (home / "chartbook.lock").exists()


def test_a_folder_with_one_part_that_is_no_table(project):
    home = project("parts/a.parquet")
    manifest = home / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("parts/a.parquet", "parts"), encoding="utf-8", newline="\n")
    _written(home, "a.parquet")
    (home / "parts").mkdir()
    (home / "parts" / "b.parquet").write_bytes(b"not a table")
    result = _typed("run")
    assert result.exit_code == 1 and "[dataframes.prices] path: " in result.output, result.output


def test_a_file_of_another_program_is_no_damage(project):
    """ChartBook reads no workbook, and says so where one is read: the build that wrote it is no failure."""
    home = project("prices.xlsx")
    (home / "made").write_bytes(b"PK\x03\x04 a workbook")
    assert _typed("run").exit_code == 0


@pytest.mark.parametrize("name", ["map.geojson", "panel.sqlite", "panel.zip", "panel.dat"])
def test_nor_is_one_whose_ending_chartbook_does_not_know(project, name):
    """It was called a broken parquet file, for want of another word for it."""
    home = project(name)
    (home / "made").write_bytes(b"what another program writes")
    for words in (("run",), ("run", "--check", "--allow-untracked")):
        result = _typed(*words)
        assert result.exit_code == 0, result.output


def test_a_parquet_file_of_another_ending_is_read(project):
    home = project("prices.v2")
    made = _written(home, "prices.parquet")
    made.write_bytes(made.read_bytes()[:-6])
    result = _typed("run")
    assert result.exit_code == 1 and "[dataframes.prices] path: " in result.output, result.output


def test_what_lies_beside_the_parts_of_a_folder_is_no_part(project):
    """Spark leaves _SUCCESS and .crc files, and a person a README. ``data.load`` reads the parts alone."""
    home = project("parts/a.parquet")
    manifest = home / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("parts/a.parquet", "parts"), encoding="utf-8", newline="\n")
    _written(home, "a.parquet")
    (home / "parts").mkdir()
    pl.DataFrame({"x": [4]}).write_parquet(home / "parts" / "b.parquet")
    for name in ("_SUCCESS", ".a.parquet.crc", "README.md"):
        (home / "parts" / name).write_text("", encoding="utf-8")
    for words in (("run",), ("run", "--check", "--allow-untracked")):
        result = _typed(*words)
        assert result.exit_code == 0, result.output


def test_a_table_with_no_rows_is_a_table(project):
    home = project("prices.parquet")
    pl.DataFrame({"x": []}, schema={"x": pl.Int64}).write_parquet(home / "made")
    for words in (("run",), ("run", "--check", "--allow-untracked")):
        result = _typed(*words)
        assert result.exit_code == 0, result.output


def test_a_file_that_git_lfs_has_not_fetched_is_no_damaged_table(project):
    """It is said to be one that is not fetched, as before, and never that nobody can read it."""
    home = project("prices.parquet")
    (home / "prices.parquet").write_text(
        f"version https://git-lfs.github.com/spec/v1\noid sha256:{'a' * 64}\nsize 123456\n", encoding="utf-8", newline="\n",
    )
    result = _typed("run", "--check")
    assert "Git LFS" in result.output and "parquet: " not in result.output.lower() and "[dataframes.prices] path" not in result.output, result.output
