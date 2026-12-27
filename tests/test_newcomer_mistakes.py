"""Mistakes of a first day that ChartBook passed over, or said something else of."""

import os
import re
import subprocess
import sys
import threading
import warnings
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import _surroundings, formats, lock, run, snapshot
from chartbook import store as stores
from chartbook.cli import main
from chartbook.manifest import _warn_misspelled, load_manifest
from chartbook.store import FolderStore


def _said(manifest: dict) -> list:
    with warnings.catch_warnings(record=True) as said:
        warnings.simplefilter("always")
        _warn_misspelled(manifest, "chartbook.toml")
    return [re.search(r"Did you mean '(\w+)'", str(one.message))[1] for one in said]


@pytest.mark.parametrize("manifest, meant", [
    ({"projet": {}}, ["project"]),
    ({"script": {"build": "x"}}, ["scripts"]),
    ({"dataframe": {"big": {"path": "x"}}}, ["dataframes"]),
    ({"dataframes": {"big": {"pth": "x"}}}, ["path"]),
    ({"dataframes": {"big": {"path": "x", "date_colum": "i"}}}, ["date_col"]),
    ({"charts": {"a": {"path": "x", "last_cleared_by": "me", "color": "red"}}}, []),  # anyone may add a field
    ({"dataframes": {"path": {"path": "x"}}, "my_table": {"a": 1}}, []),
])
def test_a_name_nearly_right_is_said(manifest, meant):
    assert _said(manifest) == meant


def test_the_check_says_it(tmp_path):
    (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/x"\n\n[dataframe.big]\npath = "x.csv"\n', encoding="utf-8", newline="\n")
    with pytest.warns(UserWarning, match=r"\[dataframe\] is not read by ChartBook. Did you mean 'dataframes'"):
        load_manifest(tmp_path)


def test_a_file_named_where_the_text_goes_is_said(tmp_path):
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/x"\n\n[dataframes.big]\npath = "x.csv"\ndocs = "notes/big.md"\n\n'
        '[dataframes.small]\npath = "y.csv"\ndocs = "See notes.md"\n', encoding="utf-8", newline="\n",
    )
    with pytest.warns(UserWarning, match=r"\[dataframes.big\] is the text of a write-up.*Did you mean `docs_path`") as said:
        load_manifest(tmp_path)
    assert not any("dataframes.small" in str(one.message) for one in said)


def _repository(folder: Path) -> Path:
    folder.mkdir()
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/x"\n\n[dataframes.a]\npath = "a.csv"\n', encoding="utf-8", newline="\n")
    (folder / "a.csv").write_text("i,v\n1,2\n", encoding="utf-8", newline="\n")
    for words in (["init", "-q"], ["add", "."], ["-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"]):
        subprocess.run(["git", *words], cwd=folder, check=True)
    return folder


def test_a_store_that_was_not_there_is_said_to_be_new(tmp_path):
    folder = _repository(tmp_path / "x")
    where = tmp_path / "Sahred" / "store"
    assert snapshot.make(folder, FolderStore(where)).new_store == str(FolderStore(where))
    (folder / "a.csv").write_text("i,v\n1,3\n", encoding="utf-8", newline="\n")
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qam", "y"], cwd=folder, check=True)
    assert snapshot.make(folder, FolderStore(where)).new_store == ""


def test_a_csv_with_semicolons_says_what_to_write(tmp_path):
    (tmp_path / "a.csv").write_text("date;city;rate\n2020-01-01;Lyon;1,5\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match=r'a\.csv: its columns are separated by semicolons.*separator = ";"'):
        formats.scan(tmp_path / "a.csv").collect()
    given = formats.scan(tmp_path / "a.csv", read_options={"separator": ";", "decimal_comma": True}).collect()
    assert given.columns == ["date", "city", "rate"] and given["rate"][0] == 1.5


def test_a_full_disk_is_said_first(tmp_path, monkeypatch):
    def full(source, destination):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(stores.shutil, "copyfile", full)
    with pytest.raises(stores.StoreError, match="the disk that holds the store is full"):
        stores._link(str(tmp_path / "a"), str(tmp_path / "b"), ["copy"])


def test_a_script_that_lacks_the_package_is_told_how_to_add_it(tmp_path, monkeypatch):
    """The command works, being installed by itself: the project's own environment has to have the package too."""
    folder = tmp_path / "x"
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "build.py").write_text("from chartbook import data\n", encoding="utf-8", newline="\n")
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/x"\n\n[scripts]\nbuild = "python src/build.py"\n', encoding="utf-8", newline="\n")
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(folder / ".venv")], check=True)
    monkeypatch.setattr(_surroundings, "_made_for_the_command", lambda: True)
    for name in ("VIRTUAL_ENV", "CONDA_PREFIX", "PYTHONPATH"):
        monkeypatch.delenv(name, raising=False)
    report = run.run(folder, "build", echo=lambda line: None)
    assert report.exit_code != 0 and "has no `chartbook` package" in report.reason and "uv add chartbook" in report.reason
    (folder / "src" / "build.py").write_text("raise SystemExit(3)\n", encoding="utf-8", newline="\n")
    assert "package" not in run.run(folder, "build", echo=lambda line: None).reason


def test_a_second_build_of_a_site_waits_for_the_first(tmp_path, monkeypatch):
    (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/x"\n', encoding="utf-8", newline="\n")
    (tmp_path / "README.md").write_text("# X\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(tmp_path)
    held, go = threading.Event(), threading.Event()

    def first():
        with lock._one_at_a_time(tmp_path / "_docs"):
            held.set()
            go.wait(20)

    other = threading.Thread(target=first)
    other.start()
    held.wait(20)
    threading.Timer(1.0, go.set).start()
    done = CliRunner().invoke(main, ["docs", "build"])
    other.join()
    assert go.is_set() and done.exit_code == 0, done.output
    assert "Another build of this site is running" in done.output
    assert not lock.held_elsewhere(tmp_path / "_docs")
    assert os.path.isfile("docs/index.html")


def test_a_run_whose_output_is_not_as_locked_says_to_lock_it_before_a_snapshot(tmp_path, monkeypatch):
    folder = _repository(tmp_path / "x")
    monkeypatch.chdir(folder)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    (folder / "build.py").write_text("from pathlib import Path\nPath('a.csv').write_text(Path('in.txt').read_text())\n", encoding="utf-8", newline="\n")
    (folder / "in.txt").write_text("i,v\n1,2\n", encoding="utf-8", newline="\n")
    with (folder / "chartbook.toml").open("a", encoding="utf-8", newline="\n") as manifest:
        manifest.write(f"\n[scripts]\nbuild = '\"{Path(sys.executable).as_posix()}\" build.py'\n")
    first = CliRunner().invoke(main, ["run", "--no-gc-reminder"])
    assert first.exit_code == 0 and "chartbook lock outputs`, commit" not in first.output, first.output
    (folder / "in.txt").write_text("i,v\n1,3\n", encoding="utf-8", newline="\n")
    second = CliRunner().invoke(main, ["run", "--no-gc-reminder"])
    assert second.exit_code == 0, second.output
    assert "if the data was meant to change, `chartbook lock outputs`, commit, then `chartbook snapshot`." in second.output
