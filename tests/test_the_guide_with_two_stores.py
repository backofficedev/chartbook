"""The lines of the guide on catalogs are typed where it has brought its reader: to one project that is in two stores."""

import re
import shlex
from pathlib import Path

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import snapshot
from chartbook.cli import main
from chartbook.store import FolderStore
from tests.test_a_teams_lockfile import _commit
from tests.test_lock_by_kind import _git
from tests.test_several_stores import configure

GUIDE = Path(__file__).parents[1] / "docs_src/guide/catalogs-and-data.md"
LINES = [line.removeprefix("$ ") for line in re.findall(r"^(?:\$ )?chartbook store (?:export|move|forget|verify).*$", GUIDE.read_text(encoding="utf-8"), re.M)]


@pytest.mark.parametrize("line", LINES or ["the guide has none"])
def test_each_line_about_a_store_does_what_it_says(tmp_path, monkeypatch, line):
    """`chartbook store export ana/oil_prices --latest` stopped: the project "has snapshots in stores default, lab"."""
    root = tmp_path.resolve()
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    folder = root / "oil-prices"
    (folder / "_data").mkdir(parents=True)
    _git(folder, "init", "-q", "-b", "main")
    (folder / "chartbook.toml").write_text(tomli_w.dumps({"project": {"id": "ana/oil_prices"}, "dataframes": {"oil": {"path": "./_data/oil.parquet", "docs": "Oil"}}}), encoding="utf-8")
    (folder / "README.md").write_text("# Oil\n", encoding="utf-8")
    (folder / ".gitignore").write_text("/_data/\n", encoding="utf-8")
    pl.DataFrame({"a": [1]}).write_parquet(folder / "_data/oil.parquet")
    _commit(folder)
    configure(root, monkeypatch, {name: {"url": str(root / name)} for name in ("default", "lab")})
    for name in ("default", "lab"):
        snapshot.make(folder, store=FolderStore(root / name))
    monkeypatch.chdir(folder)
    done = CliRunner().invoke(main, shlex.split(line.replace("~", str(root / "home"))[len("chartbook "):]), input="y\n")
    assert done.exit_code == 0, done.output
