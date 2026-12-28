"""Bugs a user test of the CLI on real pipelines found (2026-12-05).

- ``chartbook publish`` of a pipeline with nothing built staged a folder
  whose ``chartbook.toml`` named files it did not hold, said nothing, and
  ended 0.
- A ``date_col`` the data does not have passed ``chartbook run`` without a
  word, where the reference says the build warns.
- The warning of a linked dependency named a line of ChartBook's.
- Help showed reST's double backticks.
"""

import warnings
from pathlib import Path

import click
import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import publish
from chartbook import run as runner
from chartbook.cli import main


def _pipeline(folder: Path, built: bool, date_col: str = "date") -> Path:
    folder.mkdir(parents=True)
    (folder / "README.md").write_text("# P\n", encoding="utf-8")
    (folder / "chartbook.toml").write_text(
        '[project]\nid = "p"\nname = "P"\n\n'
        f'[dataframes.rates]\nname = "Rates"\npath = "_data/rates.parquet"\ndate_col = "{date_col}"\ndocs = "R"\n',
        encoding="utf-8",
    )
    if built:
        (folder / "_data").mkdir()
        pl.DataFrame({"DATE": ["2024-01-01"], "v": [1]}).write_parquet(folder / "_data" / "rates.parquet")
    return folder


def test_publish_refuses_a_pipeline_that_has_not_built_what_it_declares(tmp_path):
    folder = _pipeline(tmp_path / "p", built=False)
    with pytest.raises(ValueError, match=r"no file yet of \[dataframes.rates\]\. Build it first:\n  chartbook run"):
        publish.publish_pipeline(tmp_path / "out", folder)
    assert not (tmp_path / "out").exists()


def test_publish_says_what_it_staged(tmp_path):
    folder = _pipeline(tmp_path / "p", built=True)
    assert publish.publish_pipeline(tmp_path / "out", folder) == 3  # README, chartbook.toml, the frame


def test_a_date_col_the_data_lacks_is_said_after_a_build(tmp_path):
    folder = _pipeline(tmp_path / "p", built=True)
    (said,) = runner.date_cols_missing(folder)
    assert "date_col is 'date'" in said and "It has 'DATE'" in said
    folder = _pipeline(tmp_path / "q", built=True, date_col="DATE")
    assert runner.date_cols_missing(folder) == []
    assert runner.date_cols_missing(_pipeline(tmp_path / "r", built=False)) == []


def test_the_linked_warning_names_the_callers_line(tmp_path):
    from chartbook import links

    def deep():
        return links._outside_chartbook()

    # Called from here, outside ChartBook: the level of the frame that called it
    assert deep() == 1


def test_no_help_shows_restructured_text_markup():
    def walk(command, path):
        text = command.get_help(click.Context(command, info_name=" ".join(path)))
        assert "``" not in text, path
        if isinstance(command, click.Group):
            for name, sub in command.commands.items():
                if not sub.hidden:
                    walk(sub, [*path, name])

    walk(main, ["chartbook"])


def test_a_sibling_package_is_not_taken_for_chartbook(tmp_path):
    from chartbook import links

    helper = Path(links.__file__).resolve().parent.parent / "chartbook_tools" / "helper.py"
    code = compile("def call(f):\n    return f()\n", str(helper), "exec")
    namespace = {}
    exec(code, namespace)
    # The helper's own frame is outside ChartBook: the level is the helper's
    assert namespace["call"](links._outside_chartbook) == 1
