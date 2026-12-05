"""Found by a third pass over the React writer and its shell, each by trying it.

- An incremental build deleted the files the pipeline's front text (index_toc.md) links to: they were
  copied, and left out of what the build had made, so swept.
- A copied file whose name has ``#`` or ``?`` was linked as its name: the link ended its path there (a
  broken picture), and an incremental build swept the copy.
- Each dataframe's column notes were found by a scan of every Series of the site (the square of it).
"""

import os

import pytest
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.writers.react import ReactWriter
from tests.test_writer_mkdocs import _set_writer
from tests.test_writer_react import _set_project, _site, shell  # noqa: F401 - the fixture


def test_a_name_with_a_hash_or_a_question_mark_is_linked_percent_encoded(tmp_path):
    root = tmp_path / "p"
    (root / "f").mkdir(parents=True)
    (root / "f" / "fig#1.png").write_bytes(b"x")
    names = ["f/fig%231.png"]
    if os.name != "nt":  # Windows holds no file named a?b.png
        (root / "f" / "a?b.png").write_bytes(b"y")
        names.append("f/a%3Fb.png")
    writer = ReactWriter({"records": []}, theme="pipeline")
    writer.records = {"p": {"kind": "Pipeline", "id": "p", "location": {"kind": "path", "value": str(root)}}}
    html = tmp_path / "html"
    links = writer._linked_files(" ".join(f"![]({n})" for n in names), root, writer.records["p"], html)
    assert links["f/fig%231.png"] == "_files/p/f/fig%231.png"
    assert (html / "_files" / "p" / "f" / "fig#1.png").is_file()
    if os.name != "nt":
        assert links["f/a%3Fb.png"] == "_files/p/f/a%3Fb.png"
    # and what the build made is the file, by its name, a fragment left off
    made = ReactWriter._files_of([{"docs_links": {"x": "_files/p/f/fig%231.png#top"}}], html)
    assert made == {"_files/p/f/fig#1.png"}


def test_the_front_texts_files_are_what_the_build_made():
    made = ReactWriter._files_of([{"front_links": {"img/front.png": "_files/p/site/img/front.png"}}], None)
    assert made == {"_files/p/site/img/front.png"}


def test_an_incremental_build_keeps_the_picture_the_front_text_shows(pipeline_project, shell, monkeypatch):  # noqa: F811
    project = pipeline_project.resolve()
    _set_writer(project, "react")
    _set_project(project, 'site_dir = "./site/"')
    (project / "site" / "img").mkdir(parents=True)
    (project / "site" / "img" / "front.png").write_bytes(b"\x89PNG")
    (project / "site" / "index_toc.md").write_text("# Front\n\n![front](img/front.png)\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(project)
    for _ in range(2):
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f", "--incremental"])
        assert result.exit_code == 0, result.output
        pipeline = next(r for r in _site(project / "docs")["records"] if r["kind"] == "Pipeline")
        copy = pipeline["front_links"]["img/front.png"]
        assert (project / "docs" / copy).is_file(), copy


def test_a_dataframes_column_notes_are_its_own(tmp_path):
    writer = ReactWriter({"records": []}, theme="pipeline")
    writer.enable_data_download = False
    view = {}
    writer._dataframe({"id": "p/a"}, view, {"p/a": {"x": "The x."}, "p/b": {"y": "The y."}}, tmp_path)
    assert view["series_docs"] == {"x": "The x."}
    view = {}
    writer._dataframe({"id": "p/c"}, view, {"p/a": {"x": "The x."}}, tmp_path)
    assert "series_docs" not in view
