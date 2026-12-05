"""Found by the first overnight pass over the Sphinx writer (2026-12-05), each by trying it.

- A chart, notebook or note whose path names a folder passed `run --check`, and the build ended in ``Is a directory``.
- A notebook that is not notebook JSON (a jupytext ``.ipynb.py``, a JSON list) ended the build with an error that
  named no file, or a traceback from every command.
- ``site_dir = "."`` copied the build folder into itself until the path was too long.
- An incremental build kept the old copy of a picture a write-up or notebook shows, after the picture was made again.
- The report theme's abstract: a line of the description beginning with ``` closed its raw block, and the rest was
  read as MyST on the title page.
- ``[site] accent_color`` was said as in use by a Sphinx site, which used it nowhere.
"""

import json
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import tomlfile
from chartbook.build_docs import generate_docs
from chartbook.cli import main
from chartbook.incremental import pipeline_input_files
from chartbook.manifest import load_manifest


def _edit(project: Path, change) -> None:
    path = project / "chartbook.toml"
    table = tomlfile.read(path)
    change(table)
    path.write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")


def _build(project: Path, monkeypatch, *extra):
    monkeypatch.chdir(project)
    return CliRunner().invoke(main, ["docs", "build", "./docs", "-f", *extra])


def test_a_chart_whose_path_is_a_folder_is_refused_by_the_check_and_the_build(pipeline_project, monkeypatch):
    def change(table):
        key = next(iter(table["charts"]))
        table["charts"][key]["path"] = "_output/charts"
    (pipeline_project / "_output" / "charts").mkdir(parents=True, exist_ok=True)
    (pipeline_project / "_output" / "charts" / "a.html").write_text("<html></html>", encoding="utf-8")
    _edit(pipeline_project, change)
    monkeypatch.chdir(pipeline_project)
    checked = CliRunner().invoke(main, ["run", "--check"])
    assert checked.exit_code != 0 and "names a folder, and a chart is one HTML file" in checked.output, checked.output
    assert "Traceback" not in checked.output
    built = _build(pipeline_project, monkeypatch)
    assert built.exit_code != 0 and "names a folder" in built.output and "Is a directory" not in built.output


@pytest.mark.parametrize("text, said", [
    ("{not json", "not JSON"),
    ("# %% a jupytext script\nprint(1)\n", "not JSON"),
    ("[1, 2]", "with no list of cells"),
])
def test_a_notebook_that_is_no_notebook_is_named(pipeline_project, monkeypatch, text, said):
    (pipeline_project / "nbs").mkdir()
    (pipeline_project / "nbs" / "bad.ipynb").write_text(text, encoding="utf-8")
    _edit(pipeline_project, lambda t: t.update(notebooks={"x": {"path": "./nbs/bad.ipynb", "docs": "d"}}))
    load_manifest(pipeline_project)  # every command loads the manifest: it reads past a notebook it cannot title
    built = _build(pipeline_project, monkeypatch)
    assert built.exit_code != 0
    assert "nbs/bad.ipynb ([notebooks.x] of test_pipeline) is not a Jupyter notebook" in built.output, built.output
    assert said in built.output


def test_the_pipelines_own_folder_as_its_site_folder_is_refused_by_the_build(pipeline_project, monkeypatch):
    _edit(pipeline_project, lambda t: t["project"].update(site_dir="."))
    load_manifest(pipeline_project)  # found by the review: the React site reads only its pages, and every other command goes on
    built = _build(pipeline_project, monkeypatch)
    assert built.exit_code != 0 and "which holds the site's build folder" in built.output, built.output
    assert "too long" not in built.output


def test_the_report_charts_name_and_sources_stay_in_their_block(pipeline_project, monkeypatch):
    """Found by the review: the report theme's chart page writes the name and the sources into raw HTML too."""
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "report")
    injected = "Chart\n```\n\n# Injected from name\n"

    def change(table):
        table["charts"][next(iter(table["charts"]))]["name"] = injected
    _edit(pipeline_project, change)
    built = _build(pipeline_project, monkeypatch)
    assert built.exit_code == 0, built.output
    pages = [p.read_text(encoding="utf-8") for p in (pipeline_project / "docs" / "cb" / "charts").glob("*.html")]
    page = next(text for text in pages if "rp-figure-title" in text)
    assert "Injected from name" in page and "<h1>Injected" not in page and 'rubric' not in page


def test_the_pictures_a_file_shows_are_read_once_while_it_is_unchanged(pipeline_project, monkeypatch):
    """Found by the review: `docs build --watch` asks every second, and each ask read every notebook again."""
    from chartbook import incremental, sitefiles

    notebook = {"nbformat": 4, "nbformat_minor": 5, "metadata": {},
                "cells": [{"cell_type": "markdown", "id": "m", "metadata": {}, "source": "# N\n"}]}
    (pipeline_project / "_output").mkdir(exist_ok=True)
    (pipeline_project / "_output" / "nb.ipynb").write_text(json.dumps(notebook), encoding="utf-8")
    _edit(pipeline_project, lambda t: t.update(notebooks={"nb": {"path": "./_output/nb.ipynb", "docs": "d"}}))
    manifest = load_manifest(pipeline_project)
    pipeline = manifest["pipelines"][next(iter(manifest["pipelines"]))] if "pipelines" in manifest else manifest
    reads = []
    real = sitefiles.read_notebook
    monkeypatch.setattr(sitefiles, "read_notebook", lambda path: reads.append(path) or real(path))
    incremental._shown_cache.clear()
    pipeline_input_files(pipeline)
    pipeline_input_files(pipeline)
    assert len(reads) == 1


def test_a_picture_a_write_up_or_notebook_shows_is_an_input_of_the_pages(pipeline_project):
    (pipeline_project / "_output").mkdir(exist_ok=True)
    (pipeline_project / "_output" / "plot.png").write_bytes(b"\x89PNG one")
    (pipeline_project / "_output" / "nbplot.png").write_bytes(b"\x89PNG two")
    notebook = {"nbformat": 4, "nbformat_minor": 5, "metadata": {},
                "cells": [{"cell_type": "markdown", "id": "m", "metadata": {}, "source": "# N\n\n![](nbplot.png)\n"}]}
    (pipeline_project / "_output" / "nb.ipynb").write_text(json.dumps(notebook), encoding="utf-8")

    def change(table):
        key = next(iter(table["dataframes"]))
        table["dataframes"][key].pop("docs_path", None)
        table["dataframes"][key]["docs"] = "A table. ![](_output/plot.png)"
        table["notebooks"] = {"nb": {"path": "./_output/nb.ipynb", "docs": "d"}}
    _edit(pipeline_project, change)
    manifest = load_manifest(pipeline_project)
    pipeline = manifest["pipelines"][next(iter(manifest["pipelines"]))] if "pipelines" in manifest else manifest
    inputs = {Path(p).resolve() for p in pipeline_input_files(pipeline)}
    assert (pipeline_project / "_output" / "plot.png").resolve() in inputs
    assert (pipeline_project / "_output" / "nbplot.png").resolve() in inputs


def test_the_report_abstract_stays_in_its_block(pipeline_project, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "report")
    _edit(pipeline_project, lambda t: t["project"].update(
        description="First line.\n```\n\n# Injected heading\n\n```{note}\nInjected admonition\n```\n"))
    built = _build(pipeline_project, monkeypatch)
    assert built.exit_code == 0, built.output
    page = (pipeline_project / "docs" / "index.html").read_text(encoding="utf-8")
    assert "Injected admonition" in page and "admonition note" not in page and "<h1>Injected heading" not in page


def test_the_accent_colour_is_the_sphinx_sites(pipeline_project, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_SITE_ACCENT_COLOR", "#ff0000")
    built = _build(pipeline_project, monkeypatch)
    assert built.exit_code == 0, built.output
    css = pipeline_project / "docs" / "_static" / "chartbook-accent.css"
    assert css.is_file() and "--pst-color-primary: #ff0000" in css.read_text(encoding="utf-8")
    assert "chartbook-accent.css" in (pipeline_project / "docs" / "index.html").read_text(encoding="utf-8")
