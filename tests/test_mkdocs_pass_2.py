"""MkDocs writer bugs found by the second overnight pass (2026-12-05).

Brackets in a name broke its link on the front page; a description of
several lines broke the chart list; a ``#`` that ends a name was dropped
from its heading; ``search.md`` was dropped from a MkDocs site and still
linked; a setext heading was not a page's title; two notebooks with one
file name were one page; and the pipeline page always dropped the
README's first two lines.
"""

import re

import pytest
import tomli
import tomli_w

from chartbook import sitefiles
from chartbook.writers.mkdocs import MkDocsWriter, _first_heading, _link_text
from chartbook.writers.sphinx import _heading_text, _readme_body
from tests.test_writer_mkdocs import _built
from tests.test_writer_sphinx import first_pipeline  # noqa: F401 - a fixture


def test_link_text_escapes_brackets_and_backslashes():
    assert _link_text("Spread [beta") == r"Spread \[beta"
    assert _link_text("a\\b ]x[") == r"a\b \]x\["
    assert _link_text("plain") == "plain"
    assert _link_text("Reading `frame[cols]` [x]") == r"Reading `frame[cols]` \[x\]"
    assert _link_text(r"Using `C:\path`") == r"Using `C:\path`"
    assert _link_text(r"Price \* qty") == r"Price \* qty"
    assert _link_text("ends\\") == "ends\\\\"


def test_a_closing_hash_run_is_escaped_in_a_heading():
    assert _heading_text("Spread in C#") == r"Spread in C\#"
    assert _heading_text("F##") == r"F\#\#"
    assert _heading_text("C# rates") == "C# rates"
    assert _heading_text("a\\#") == "a\\\\\\#"


@pytest.mark.parametrize(
    "lines, body",
    [
        (["# First\n", "\n", "Text.\n"], "Text.\n"),
        (["IMPORTANT first line.\n", "Second line here.\n", "\n", "Third.\n"], "IMPORTANT first line.\nSecond line here.\n\nThird.\n"),
        (["Title\n", "=====\n", "\n", "Body\n"], "Body\n"),
        (["﻿# T\n", "Body\n"], "Body\n"),
        (["## Not the title\n", "\n", "x\n"], "## Not the title\n\nx\n"),
        ([], ""),
        (["<!-- badges -->\n", "# My Pipeline\n", "\n", "Body\n"], "Body\n"),
        (['<h1 align="center">T</h1>\n', "\n", "Body\n"], "Body\n"),
        (["---\n", "title: x\n", "---\n", "# T\n", "\n", "Body\n"], "Body\n"),
        (["---\n", "title: x\n", "---\n", "Just text.\n"], "Just text.\n"),
    ],
)
def test_the_readme_loses_only_its_title(lines, body):
    assert _readme_body(lines) == body


def test_a_setext_heading_is_a_page_title(tmp_path):
    page = tmp_path / "p.md"
    page.write_text("Setext Title\n============\n\nText.\n", encoding="utf-8")
    assert _first_heading(page) == "Setext Title"
    page.write_text("- item\n===\n", encoding="utf-8")
    assert _first_heading(page) is None
    for text in ("## Sub\n=====\n", "Line one\nLine two\n===\n\n# Real\n", "    code line\n===\n\n# Real\n"):
        page.write_text(text, encoding="utf-8")
        assert _first_heading(page) in (None, "Real"), text


def test_the_pipeline_site_shows_names_descriptions_and_readme_whole(first_pipeline, monkeypatch):  # noqa: F811
    manifest = tomli.loads((first_pipeline / "chartbook.toml").read_text(encoding="utf-8"))
    manifest["charts"]["rates_chart"]["name"] = "Spread [beta in C#"
    manifest["charts"]["rates_chart"]["description"] = "First line.\n\n# Big heading\n\n- item"
    manifest["dataframes"]["rates"]["name"] = "Rates F#"
    (first_pipeline / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    (first_pipeline / "README.md").write_text("IMPORTANT first line.\nSecond line here.\n\nThird.\n", encoding="utf-8", newline="\n")
    index = _built(first_pipeline, monkeypatch)
    writer = MkDocsWriter(index, theme="pipeline", docs_src_dir=first_pipeline / "no-overrides")
    pipeline = next(r for r in index["records"] if r["kind"] == "Pipeline")
    front = writer.page(pipeline)
    assert r"- [Spread \[beta in C#](cb/charts/" in front
    assert "IMPORTANT first line.\nSecond line here." in front
    charts = writer.own_page("cb/charts.md")
    assert "\n# Big heading" not in charts and "First line. # Big heading - item" in charts
    chart = next(r for r in index["records"] if r["kind"] == "Chart")
    assert re.search(r"^# Chart: Spread \[beta in C\\#$", writer.page(chart), re.M)
    frame = next(r for r in index["records"] if r["kind"] == "Dataframe")
    assert writer.page(frame).splitlines()[0].endswith(r"- Rates F\#")


def test_mkdocs_copies_a_site_page_named_as_a_sphinx_page(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "search.md").write_text("# Search tips\n", encoding="utf-8")
    index = {"records": [{"kind": "Pipeline", "id": "p", "site_dir": {"resolved_path": str(site)}}]}
    sitefiles.copy_site_pages(index, tmp_path / "mk", MkDocsWriter.RESERVED_PAGES)
    assert (tmp_path / "mk" / "search.md").is_file()
    with pytest.warns(UserWarning, match="Sphinx's own page"):
        sitefiles.copy_site_pages(index, tmp_path / "sx")
    assert not (tmp_path / "sx" / "search.md").exists()


def test_two_notebooks_with_one_file_name_are_refused(tmp_path):
    def notebook(name, path):
        return {
            "kind": "Notebook", "pipeline": "p", "ref": {"name": name},
            "location": {"kind": "file", "path": path, "resolved_path": str(tmp_path / path)},
        }

    index = {"records": [notebook("nb_a", "nb/a/analysis.ipynb"), notebook("nb_b", "nb/b/Analysis.ipynb")]}
    with pytest.raises(ValueError, match="'nb_a' and 'nb_b' of p have one file name"):
        sitefiles.copy_plan(index, tmp_path / "out")
    index["records"][1]["location"]["path"] = "nb/b/other.ipynb"
    sitefiles.copy_plan(index, tmp_path / "out")
