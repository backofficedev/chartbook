"""The Sphinx site, second pass: found by a bug hunt, each reproduced on a built site first."""

import tomli
import tomli_w

from chartbook.errors import MissingFile, MissingSourceFilesError
from tests.test_writer_sphinx import _built, first_pipeline  # noqa: F401 - a fixture


def _edit(project, edit):
    path = project / "chartbook.toml"
    manifest = tomli.loads(path.read_text(encoding="utf-8"))
    edit(manifest)
    path.write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")


def test_a_pipe_or_line_break_in_a_chart_field_stays_in_its_cell(first_pipeline, monkeypatch):
    def edit(m):
        m["charts"]["rates_chart"].update(frequency="Daily | weekly", units="% | bp", observation_period="Month\nend")
        m["dataframes"]["rates"]["pull_method"] = "a | b"

    _edit(first_pipeline, edit)
    _built(first_pipeline, monkeypatch)
    chart = (first_pipeline / "docs" / "cb" / "charts" / "first_pipeline.rates_chart.html").read_text(encoding="utf-8")
    assert "Daily | weekly" in chart and "% | bp" in chart and "Month end" in chart
    frame = (first_pipeline / "docs" / "cb" / "dataframes" / "first_pipeline" / "rates.html").read_text(encoding="utf-8")
    assert "a | b" in frame


def test_a_chart_source_is_text_not_a_tag(first_pipeline, monkeypatch):
    _edit(first_pipeline, lambda m: m["dataframes"]["rates"].update(sources=["Src <A&B>"]))
    _built(first_pipeline, monkeypatch)
    chart = (first_pipeline / "docs" / "cb" / "charts" / "first_pipeline.rates_chart.html").read_text(encoding="utf-8")
    assert "Sources: Src &lt;A&amp;B&gt;" in chart


def test_no_web_page_link_to_the_builders_own_folder(first_pipeline, monkeypatch):
    _built(first_pipeline, monkeypatch)
    front = (first_pipeline / "docs" / "index.html").read_text(encoding="utf-8")
    assert "file://" not in front and "Pipeline Web Page" not in front


def test_a_write_up_in_the_site_folder_is_not_a_second_page(first_pipeline, monkeypatch):
    (first_pipeline / "docs_src").mkdir()
    (first_pipeline / "docs_src" / "rates.md").write_text("## Description\n\nThe rates.\n", encoding="utf-8", newline="\n")
    (first_pipeline / "docs_src" / "method.md").write_text("# Method\n\nHow.\n", encoding="utf-8", newline="\n")

    def edit(m):
        m["project"]["site_dir"] = "./docs_src/"
        m["dataframes"]["rates"].pop("docs", None)
        m["dataframes"]["rates"]["docs_path"] = "./docs_src/rates.md"

    _edit(first_pipeline, edit)
    _built(first_pipeline, monkeypatch)
    assert not (first_pipeline / "docs" / "rates.html").exists()
    assert (first_pipeline / "docs" / "method.html").exists()
    frame = (first_pipeline / "docs" / "cb" / "dataframes" / "first_pipeline" / "rates.html").read_text(encoding="utf-8")
    assert "The rates." in frame


def test_a_site_page_named_as_sphinx_own_is_refused_with_a_warning(tmp_path):
    import pytest

    from chartbook import sitefiles

    site = tmp_path / "site"
    site.mkdir()
    (site / "search.md").write_text("# Search\n\nSEARCHPAGE\n", encoding="utf-8", newline="\n")
    (site / "method.md").write_text("# Method\n", encoding="utf-8", newline="\n")
    index = {"records": [{"kind": "Pipeline", "id": "p", "site_dir": {"resolved_path": str(site)}, "location": {"kind": "folder", "value": str(tmp_path)}}]}
    with pytest.warns(UserWarning, match="Sphinx's own page"):
        sitefiles.copy_site_pages(index, tmp_path / "out")
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["method.md"]


def test_a_missing_file_says_where_chartbook_toml_names_it():
    error = MissingSourceFilesError(
        [
            MissingFile(file_path="/p/c1.md", file_type="chart_docs", item_id="c1", pipeline_id="acme/p"),
            MissingFile(file_path="/p/README.md", file_type="readme", item_id="./README.md", pipeline_id="acme/p"),
        ]
    )
    said = error.format_cli_message() if hasattr(error, "format_cli_message") else str(error)
    assert "charts.c1.docs_path" in said and "Chart write-up" in said
    assert "project.readme" in said
    assert "chart_docss" not in said and "readmes." not in said
