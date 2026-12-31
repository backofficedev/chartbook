"""The first hour with a folder of one's own: what a person who has never read the reference types, and what is said back."""

import json
import subprocess

import pytest
from click.testing import CliRunner

from chartbook import built, rowhash
from chartbook.cli import main
from chartbook.errors import OWN_FOLDER_URL
from chartbook.identity import clear_git_remote_cache
from tests.test_lock_by_kind import _git
from tests.test_run_builds_and_snapshot_is_typed import (  # noqa: F401 - fixtures among them
    DEMO,
    _committed,
    _folder,
    _run,
    _snapshot,
    _snapshots,
    _write,
    demo,
    store,
    work,
)


def _said(*arguments: str) -> list:
    result = CliRunner().invoke(main, list(arguments))
    assert result.exit_code == 1, result.output
    return result.output.splitlines()


class TestAReferenceWithNoKind:
    """`chartbook path demo:out`, as `data.load` and `get-docs` take it: the line to type is given whole, wherever the asset can be found."""

    @pytest.fixture
    def kept(self, demo, store):  # noqa: F811 - the fixtures
        assert _run().exit_code == 0
        _committed(demo)
        assert _run().exit_code == 0 and _snapshot().exit_code == 0
        return demo

    @pytest.mark.parametrize("name", ["demo:out", "acme/demo:out"])
    def test_in_the_projects_own_folder(self, kept, name):
        said = _said("path", name)
        assert said[-1] == "  chartbook path dataframe/out" and "Nothing here declares" not in " ".join(said)
        assert CliRunner().invoke(main, ["path", "dataframe/out"]).exit_code == 0

    def test_in_no_project(self, kept, work, monkeypatch):  # noqa: F811
        (work / "elsewhere").mkdir()
        monkeypatch.chdir(work / "elsewhere")
        assert _said("path", "demo:out")[-1] == "  chartbook path demo:dataframe/out"
        assert CliRunner().invoke(main, ["path", "demo:dataframe/out"]).exit_code == 0
        assert "Nothing here declares 'uot'" in " ".join(_said("path", "demo:uot"))

    def test_in_another_project(self, kept, work, monkeypatch):  # noqa: F811
        monkeypatch.chdir(_folder(work / "reader", {**DEMO, "project": {"id": "acme/reader"}}))
        assert _said("path", "acme/demo:out")[-1] == "  chartbook path acme/demo:dataframe/out"


def test_no_manifest_names_both_ways_to_begin(tmp_path, monkeypatch):
    """`chartbook init` makes a new folder from the template: alone, it was the wrong advice for a folder that has its scripts already."""
    monkeypatch.chdir(tmp_path)
    for command in ("run", "snapshot"):
        said = _said(command)
        assert f"  {OWN_FOLDER_URL}" in said and said[-1] == "  chartbook init"


def test_run_prints_a_small_manifest_that_works(tmp_path, monkeypatch):
    """It gave the address of a page alone. The lines are saved as they are printed, with a script's name and a file's in place of the two in capitals."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    said = _said("run")
    lines = said[said.index("  [scripts]"):said.index('  path = "YOUR_DATA.csv"') + 1]
    text = "\n".join(lines).replace("python YOUR_SCRIPT.py", "python make.py").replace("YOUR_DATA.csv", "out.csv") + "\n"
    (tmp_path / "chartbook.toml").write_text(text, encoding="utf-8", newline="\n")
    (tmp_path / "make.py").write_text("open('out.csv', 'w').write('a\\n1\\n')\n", encoding="utf-8", newline="\n")
    built = CliRunner().invoke(main, ["run"])
    assert built.exit_code == 0 and "Built " in built.output, built.output


def test_the_page_that_message_names_has_that_place():
    from pathlib import Path

    page = Path(__file__).parent.parent / "docs_src" / f"{OWN_FOLDER_URL.rsplit('/', 1)[1].split('.html')[0]}.md"
    assert f"({OWN_FOLDER_URL.split('#')[1]})=\n" in page.read_text(encoding="utf-8")


def test_a_new_manifest_is_listed_as_any_file_that_is_not_committed(work, store, monkeypatch):  # noqa: F811
    """It was told of a commit that `holds none of its code`, and of `git check-ignore`."""
    folder = work / "own"
    folder.mkdir()
    (folder / "clean.py").write_text("print(1)\n", encoding="utf-8", newline="\n")
    _committed(folder)
    _write(folder, DEMO)
    monkeypatch.chdir(folder)
    said = _snapshot().output.splitlines()
    assert said[:2] == ["Error: acme/demo has changes that are not committed:", "  ?? chartbook.toml"], said
    # With git told not to list new files, it is still no snapshot of a commit that has no chartbook.toml
    _git(folder, "config", "status.showUntrackedFiles", "no")
    result = _snapshot()
    assert result.exit_code == 1 and "chartbook.toml" in result.output and _snapshots(store) == []


def test_a_first_remote_is_said_by_the_snapshot_too(work, store, monkeypatch):  # noqa: F811
    """Build, push to GitHub, snapshot: the pipeline has another ID now, and only the next run said so."""
    folder = _committed(_folder(work / "walks", {**DEMO, "project": {"name": "Walks", "lock_outputs": False}}))
    monkeypatch.chdir(folder)
    assert _run().exit_code == 0 and _snapshot().exit_code == 0
    _git(folder, "remote", "add", "origin", "https://github.com/ann/walks.git")
    clear_git_remote_cache()
    said = " ".join(_said("snapshot"))
    assert "this pipeline was walks at its last build, and is ann/walks now" in said and 'write id = "walks" under [project]' in said, said
    assert said.endswith("chartbook snapshot --as-is") and "chartbook run" in said


def test_a_file_written_again_by_hand_is_not_said_to_differ(demo, store):  # noqa: F811
    """The note has a built file's size and time: the script run by hand leaves the same bytes at another time."""
    assert _run().exit_code == 0
    note = json.loads(built.note_path(demo).read_text(encoding="utf-8"))
    note["outputs"]["out.csv"]["time"] -= 60
    built.note_path(demo).write_text(json.dumps(note), encoding="utf-8")
    said = _snapshot().output
    assert "these are not as its build left them: out.csv." in said and "differ" not in said
    assert subprocess.run(["git", "status", "--short"], cwd=demo, capture_output=True, text=True, check=True).stdout == ""


def test_a_renamed_date_column_fails_the_check_after_the_lock_took_the_new_data(work, store, monkeypatch):  # noqa: F811
    """`run --check` failed on it, `lock outputs --update` took the frame for one with no dates, and the check then said OK."""
    table = {
        "project": {"id": "acme/days"}, "scripts": {"build": "echo done"},
        "dataframes": {"out": {"path": "./out.csv", "date_col": "date"}},
    }
    folder = _folder(work / "days", table)
    (folder / "README.md").write_text("# Days\n", encoding="utf-8", newline="\n")
    rows = ",v\n2024-01-01,1\n2024-01-02,2\n"
    (folder / "out.csv").write_text("date" + rows, encoding="utf-8", newline="\n")
    _committed(folder)
    monkeypatch.chdir(folder)
    assert _run().exit_code == 0
    (folder / "out.csv").write_text("day" + rows, encoding="utf-8", newline="\n")
    assert _run().exit_code == 0
    assert CliRunner().invoke(main, ["lock", "outputs", "--update"]).exit_code == 0
    _committed(folder)
    result = _run("--check")
    assert result.exit_code == 1 and "[dataframes.out] date_col: date_col is 'date', which the dataframe does not have" in result.output, result.output
    assert result.output.count("date_col is 'date'") == 1
    _write(folder, {**table, "dataframes": {"out": {"path": "./out.csv", "date_col": "day"}}})
    assert _run().exit_code == 0
    result = CliRunner().invoke(main, ["lock", "outputs", "--update"])
    assert result.exit_code == 0, result.output
    assert _run("--check").exit_code == 0


@pytest.mark.parametrize(
    "long, short",
    [
        ("One. " + "x" * 300 + '. Say `format = "csv", "jsonl", "parquet"`' + "y" * 200, "One. " + "x" * 300 + "."),
        ("z" * 500, "z" * 397 + "..."),
        ("Short, and whole", "Short, and whole"),
    ],
)
def test_what_a_reader_said_is_cut_at_the_end_of_a_sentence(long, short):
    """It was cut at 400 characters, in the middle of a line that looked like one to type."""
    assert rowhash._first_line(ValueError(long)) == short
