"""What a team of several projects, one store and one repository is told, each of it once said wrong or not at all."""

import json
import shlex
from pathlib import Path

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import lock, snapshot
from chartbook.cli import main
from tests.test_a_teams_lockfile import _commit, _reader, _say_in, _typed, _upstream, work  # noqa: F401 - the fixture
from tests.test_lock_by_kind import _git


def _json(folder: Path, monkeypatch, line: str) -> dict:
    monkeypatch.chdir(folder)
    return json.loads(CliRunner().invoke(main, [*shlex.split(line), "--json"]).stdout)


class TestOnePipelineReadAtTwoVersions:
    """`chartbook lineage --check` showed both commits, each in its branch of the tree, and ended "No gaps"."""

    @staticmethod
    def _built_on(work: Path, name: str, of: str, value: int) -> Path:  # noqa: F811
        folder = work / name
        if not folder.exists():
            folder.mkdir()
            _git(folder, "init", "-q", "-b", "main")
            (folder / "chartbook.toml").write_text(tomli_w.dumps({
                "project": {"id": f"acme/{name}", "lock_outputs": False}, "dependencies": {f"acme/{of}": {}},
                "dataframes": {"d": {"path": "./_o/d.parquet", "docs": "D"}},
            }), encoding="utf-8")
            (folder / "README.md").write_text("# S\n", encoding="utf-8")
            (folder / ".gitignore").write_text("/_o/\n", encoding="utf-8")
            (folder / "_o").mkdir()
        lock.update(folder)
        pl.DataFrame({"a": [value]}).write_parquet(folder / "_o" / "d.parquet")
        _commit(folder)
        snapshot.make(folder)
        return folder

    def test_is_said_with_what_brings_them_together(self, work, monkeypatch):  # noqa: F811
        old = _upstream(work, "rates", 1)
        spreads = self._built_on(work, "spreads", "rates", 10)
        folder = _reader(work, ("rates", "spreads"))
        assert "is read at" not in _say_in(folder, monkeypatch, "lineage --check")
        assert _json(folder, monkeypatch, "lineage")["result"]["versions_apart"] == []

        new = _upstream(work, "rates", 2)
        _say_in(folder, monkeypatch, "lock inputs --update acme/rates")
        said = _say_in(folder, monkeypatch, "lineage --check")
        assert f"acme/rates is read at 2 versions: {old[:7]} by acme/spreads, and {new[:7]} by this pipeline." in said, said
        assert "No gaps" in said, "it can be meant, and is no failure"
        assert f"acme/spreads first needs a new snapshot, built on {new[:7]} or later." in " ".join(said.split())
        found = _json(folder, monkeypatch, "lineage --check")
        [apart] = found["result"]["versions_apart"]
        assert found["ok"] and apart["pipeline"] == "acme/rates" and apart["hint"].splitlines()[-1] == _typed(said)[-1]
        assert [(one["reader"], one["commit"]) for one in apart["read_by"]] == [("acme/spreads", old), ("acme/r", new)]

        self._built_on(work, "spreads", "rates", 11)
        assert spreads.is_dir()
        _say_in(folder, monkeypatch, _typed(said)[-1].removeprefix("chartbook "))
        assert "is read at" not in _say_in(folder, monkeypatch, "lineage --check")

    def test_where_this_pipeline_is_the_one_behind_one_line_is_enough(self, work, monkeypatch):  # noqa: F811
        _upstream(work, "rates", 1)
        folder = _reader(work, ("rates",))
        new = _upstream(work, "rates", 2)
        self._built_on(work, "spreads", "rates", 10)
        manifest = folder / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8") + '\n[dependencies."acme/spreads"]\n', encoding="utf-8")
        _say_in(folder, monkeypatch, "lock inputs")
        said = _say_in(folder, monkeypatch, "lineage")
        assert f"and {new[:7]} by acme/spreads" in said and "To read the later one here too:" in said
        assert _typed(said) == ["chartbook lock inputs --update acme/rates"]
        _say_in(folder, monkeypatch, _typed(said)[0].removeprefix("chartbook "))
        assert "is read at" not in _say_in(folder, monkeypatch, "lineage")

    def test_two_commits_with_the_same_data_are_not_mentioned(self, work, monkeypatch):  # noqa: F811
        _upstream(work, "rates", 1)
        self._built_on(work, "spreads", "rates", 10)
        folder = _reader(work, ("rates", "spreads"))
        (work / "rates" / "README.md").write_text("# Another word\n", encoding="utf-8")
        _commit(work / "rates")
        snapshot.make(work / "rates")
        _say_in(folder, monkeypatch, "lock inputs --update acme/rates")
        assert "is read at" not in _say_in(folder, monkeypatch, "lineage")
