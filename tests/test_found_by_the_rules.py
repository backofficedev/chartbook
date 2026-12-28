"""The bugs that ``test_source_rules.py`` and ``test_every_command_behaves.py`` found the day they were written, each by itself."""

from __future__ import annotations

import json
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path

import polars as pl
import pytest

from chartbook import built, tables
from chartbook.check import check_series_bounds
from chartbook.create_data_glimpses import _same_but_for_time
from chartbook.manifest import load_manifest
from chartbook.utils import most_recent_valid_datapoints
from chartbook.writers.react import describe_frame

ODD = ["^a$", "*"]


@pytest.mark.parametrize("name", ODD)
def test_a_bound_is_checked_against_the_column_of_that_very_name(tmp_path, name):
    pl.DataFrame({"a": [1.0, 2.0], name: [1.0, 99.0]}).write_parquet(tmp_path / "x.parquet")
    (tmp_path / "README.md").write_text("# P\n", encoding="utf-8")
    (tmp_path / "chartbook.toml").write_text(
        f'[project]\nid = "acme/p"\nname = "P"\nreadme = "README.md"\n[dataframes.x]\nname = "X"\npath = "x.parquet"\ndocs = "x"\n'
        f'[dataframes.x.series.odd]\ncolumn = "{name}"\nrange = {{ min = 0, max = 10 }}\n',
        encoding="utf-8",
    )
    said = "\n".join(str(problem) for problem in check_series_bounds(load_manifest(tmp_path), tmp_path))
    assert "99" in said, said


@pytest.mark.parametrize("name", ODD)
def test_a_page_shows_a_column_of_that_very_name(tmp_path, name):
    pl.DataFrame({"day": [date(2026, 1, n) for n in range(1, 7)], "a": [1.0] * 6, name: [float(n) for n in range(6)]}).write_parquet(tmp_path / "x.parquet")
    shown = describe_frame(tmp_path / "x.parquet", "day")
    assert [column["name"] for column in shown["preview"]["columns"]] == ["day", "a", name]
    assert shown["preview"]["rows"][0][1:] == [1.0, 5.0]
    assert [column["name"] for column in shown["coverage"]["columns"]] == ["a", name]


def test_the_dates_of_a_file_are_found_where_the_date_column_has_such_a_name(tmp_path):
    pl.DataFrame({"^day$": ["2026-01-01", "2026-01-02"], "a": [1.0, 2.0]}).write_parquet(tmp_path / "x.parquet")
    assert [day[:10] for day in most_recent_valid_datapoints(str(tmp_path / "x.parquet"), "^day$")] == ["2026-01-02"] * 2
    assert describe_frame(tmp_path / "x.parquet", "^day$")["preview"]["rows"][0] == ["2026-01-02", 2.0]


def test_a_submodules_commit_is_its_own_in_a_git_hook(tmp_path, monkeypatch):
    def git(folder, *args):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=folder, capture_output=True, text=True, check=True
        ).stdout.strip()

    commits = {}
    for name in ("outer", "inner"):
        folder = tmp_path / name
        folder.mkdir()
        git(folder, "init", "-q")
        git(folder, "commit", "-q", "--allow-empty", "-m", name)
        commits[name] = git(folder, "rev-parse", "HEAD")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "outer" / ".git"))
    assert built._submodule_commit(tmp_path / "inner") == commits["inner"] != commits["outer"]


def test_a_tables_data_that_is_not_toml_is_named(tmp_path):
    (tmp_path / "fit.toml").write_text("beta = = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"fit\.toml is not valid TOML: .*line 1"):
        tables.read_data_file(tmp_path / "fit.toml")


def test_a_report_with_only_another_time_is_the_same(tmp_path: Path):
    report = tmp_path / "data_glimpses.md"
    assert not _same_but_for_time(report, "x")
    report.write_text("# Data\nGenerated: 2026-01-01 00:00:00 UTC\nrows: 1\n", encoding="utf-8", newline="\n")
    assert _same_but_for_time(report, "# Data\nGenerated: 2026-02-02 00:00:00 UTC\nrows: 1\n")
    assert not _same_but_for_time(report, "# Data\nGenerated: 2026-02-02 00:00:00 UTC\nrows: 2\n")


def test_a_page_shows_a_date_column_of_such_a_name_in_its_own_order(tmp_path):
    days = [date(2026, 1, n) for n in (3, 1, 2)]
    pl.DataFrame({"^a$": days, "a": [1.0, 3.0, 2.0]}).write_parquet(tmp_path / "x.parquet")
    shown = describe_frame(tmp_path / "x.parquet", "^a$")
    assert shown["preview"]["rows"] == [["2026-01-03", 1.0], ["2026-01-02", 2.0], ["2026-01-01", 3.0]]


def test_a_link_beside_a_wrong_dependency_names_the_manifest(tmp_path):
    from chartbook.links import add

    for name, more in (("up", ""), ("study", '[dependencies]\n"acme/up" = 4\n')):
        (tmp_path / name).mkdir()
        (tmp_path / name / "chartbook.toml").write_text(f'[project]\nid = "acme/{name}"\nname = "N"\n{more}', encoding="utf-8")
    with pytest.raises(ValueError) as said:
        add(tmp_path / "study", "acme/up", tmp_path / "up")
    assert str(said.value).count(str(tmp_path / "study" / "chartbook.toml")) == 1


def test_a_note_that_says_what_it_said_is_not_written_again(tmp_path):
    """Each run writes the note of its project, and a synced folder sends a file that is written to everyone."""
    from dataclasses import replace

    from chartbook.store import FolderStore, Root

    store = FolderStore(tmp_path / "store")
    root = Root(hashes=(), person="a@example.invalid", project="acme/study", last_used="2026-01-02", snapshots=(), note="ab" * 16 + ".json")
    store.put_root(root)
    note = store.roots_path() / root.note
    before = note.stat()
    store.put_root(root)
    assert (note.stat().st_mtime_ns, note.stat().st_ino) == (before.st_mtime_ns, before.st_ino)
    store.put_root(replace(root, last_used="2026-01-03"))
    assert "2026-01-03" in note.read_text(encoding="utf-8")


def test_trust_recorded_twice_is_put_right():
    """Two entries of one folder: the later grant replaces both, and is not taken for the first."""
    from chartbook import config, tomlfile

    folder = Path.cwd()
    entry = f'[[pipeline]]\npath = {str(folder)!r}\nlevel = "{{}}"\nsince = "2026-01-01T00:00:00Z"\n'
    path = config.get_trust_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(entry.format("run") + entry.format("render"), encoding="utf-8")
    config.record_trust(folder, "run")
    assert [one["level"] for one in tomlfile.read(path)["pipeline"]] == ["run"]


def test_a_site_built_again_says_when_it_was_made_unless_something_changed(tmp_path, monkeypatch):
    """A picture that changed with the site's words the same left the old time on the page."""
    from chartbook.build_docs import generate_docs
    from tests.test_writer_react import stand_in_shell

    stand_in_shell(tmp_path, monkeypatch)
    project, site = tmp_path / "p", tmp_path / "p" / "docs"
    project.mkdir()
    picture = project / "plot.png"
    picture.write_bytes(b"\x89PNG one")
    (project / "README.md").write_text("# P\n\n![a plot](plot.png)\n", encoding="utf-8")
    (project / "chartbook.toml").write_text('[project]\nid = "acme/p"\nname = "P"\nreadme = "README.md"\n', encoding="utf-8")

    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "react")
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "mono")
    monkeypatch.chdir(project)

    def built_at(day):
        class Then(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 1, day, tzinfo=timezone.utc)

        monkeypatch.setattr("chartbook.index.datetime", Then)
        generate_docs(output_dir=site, project_dir=project, _docs_dir=project / "_docs", should_remove_existing=True)
        said = (site / "site.js").read_text(encoding="utf-8")
        return json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))["generated_at"]

    assert built_at(1) == built_at(2) == "2026-01-01T00:00:00Z"
    picture.write_bytes(b"\x89PNG two")
    assert built_at(3) == built_at(4) == built_at(5) == "2026-01-03T00:00:00Z"  # and not moved by each build since


def _record(store: str, pipeline: str, day: int) -> Path:
    return Path(store) / pipeline / f"2026010{day}T120000Z_{'a' * 12}" / "_chartbook" / "snapshot.json"


def test_only_the_newest_record_that_cannot_be_read_is_told_of_whichever_store_has_a_newer():
    from types import SimpleNamespace

    from chartbook.snapshot import newest_unreadable

    found = [SimpleNamespace(path=_record("b", "acme+rates", 2))]
    old, new, other = _record("a", "acme+rates", 1), _record("a", "acme+rates", 3), _record("a", "acme+fx", 1)
    assert [path for path, _ in newest_unreadable(found, [(old, "x"), (new, "x"), (other, "x")])] == [new, other]


def test_a_pipeline_that_is_not_found_is_told_of_no_other_owners_record():
    from chartbook.resolve import locate_in_catalog

    catalog = {"stores": [], "store_pipelines": [], "_snapshots": ((), ((_record("a", "acme+rates", 1), "it is damaged"),))}
    for asked, told in (("other/rates", False), ("acme/rates", True), ("rates", True)):
        with pytest.raises(KeyError) as said:
            locate_in_catalog(catalog, asked)
        assert ("it is damaged" in str(said.value)) == told, asked
