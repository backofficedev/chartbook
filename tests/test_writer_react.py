"""The React writer: the same index, a prebuilt shell, and the data its pages read.

The shell itself (``web/``, built by npm into ``chartbook/web``) is not
needed here: every build below is given a stand-in shell of the files the
writer requires, since what this file holds the writer to is the data it
writes, read from the index and the files the index names. The real shell
is built and shipped by ``hatch_build.py`` (``tests/test_packaging.py``).
"""

import json
import re
import warnings
from pathlib import Path

import numpy as np
import plotly.graph_objects as go
import polars as pl
import pytest
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.writers import react, writer_class
from chartbook.writers.react import ReactWriter, describe_frame, figure_from_html, notebook_cells, thumbnail
from tests.test_writer_mkdocs import _set_writer


@pytest.fixture
def shell(tmp_path, monkeypatch):
    """A stand-in for the built shell, where the writer looks for it."""
    return stand_in_shell(tmp_path, monkeypatch)


def stand_in_shell(tmp_path, monkeypatch) -> Path:
    """Make the stand-in shell in *tmp_path* and point the writer at it."""
    folder = tmp_path / "_shell"
    for name in (*react.SHELL_FILES, "assets/app.js"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(f"/* {name} */\n", encoding="utf-8", newline="\n")
    monkeypatch.setattr(react, "shell_path", lambda: folder)
    return folder


def _site(folder: Path) -> dict:
    text = (folder / react.DATA_FILE).read_text(encoding="utf-8")
    assert text.startswith("window.__CHARTBOOK__=") and text.endswith(";\n")
    return json.loads(text[len("window.__CHARTBOOK__="):-2])


def _loaded(path: Path):
    """What a data file hands the shell: its key and its payload."""
    text = path.read_text(encoding="utf-8")
    assert text.startswith("window.__cb_load(") and text.endswith(");\n")
    key, _, payload = text[len("window.__cb_load("):-3].partition(",")
    return json.loads(key), json.loads(payload)


def _plotly_html(path: Path) -> None:
    """A chart as plotly.py writes one: NumPy arrays as typed arrays (``bdata``), dates as text."""
    figure = go.Figure(go.Scatter(x=np.arange(200, dtype="float64"), y=np.sin(np.arange(200) / 10.0), name="sine"))
    figure.add_trace(go.Scatter(x=["2024-01-01", "2024-06-01", "2025-01-01"], y=[1, 3, 2], name="dated"))
    path.write_text(figure.to_html(include_plotlyjs="cdn", full_html=True), encoding="utf-8", newline="\n")


class TestReadingFiles:
    def test_a_plotly_figure_is_read_from_its_html_with_typed_arrays_decoded(self, tmp_path):
        path = tmp_path / "c.html"
        _plotly_html(path)
        figure = figure_from_html(path.read_text(encoding="utf-8"))
        assert [t["name"] for t in figure["data"]] == ["sine", "dated"]
        assert isinstance(figure["layout"], dict)
        lines = thumbnail(figure)
        assert len(lines) == 2 and all(0 <= v <= 1 for line in lines for p in line["pts"] for v in p)
        assert len(lines[0]["pts"]) <= 90  # 200 points, as bucket means

    def test_html_that_is_not_a_plotly_figure_has_none(self):
        assert figure_from_html("<html><body><svg></svg></body></html>") is None
        assert figure_from_html("<script>Plotly.newPlot(</script>") is None

    def test_a_dataframe_is_previewed_newest_first_with_where_each_column_has_values(self, tmp_path):
        path = tmp_path / "d.parquet"
        dates = pl.date_range(pl.date(2000, 1, 1), pl.date(2000, 1, 30), eager=True)
        pl.DataFrame({"date": dates, "a": list(range(30)), "late": [None] * 15 + list(range(15))}).write_parquet(path)
        shown = describe_frame(path, "date")
        assert shown["preview"]["rows"][0][0].startswith("2000-01-30")  # newest first
        assert [c["dtype"] for c in shown["preview"]["columns"]] == ["date", "i64", "i64"]
        late = next(c for c in shown["coverage"]["columns"] if c["name"] == "late")
        assert late["start"] == pytest.approx(15 / 29, abs=1e-3) and late["end"] == 1 and late["fill"] == 0.5
        assert set(shown["sparks"]) == {"a", "late"}


class TestNotebooks:
    def _notebook(self):
        cell = lambda source, tags=(), outputs=(): {  # noqa: E731
            "cell_type": "code", "source": source, "metadata": {"tags": list(tags)}, "execution_count": 1, "outputs": list(outputs),
        }
        return {
            "cells": [
                {"cell_type": "markdown", "source": "# T\n\n![p](attachment:p.png)", "metadata": {}, "attachments": {"p.png": {"image/png": "AAAA"}}},
                cell("gone", ["remove-cell"]),
                cell("hidden source", ["remove-input"], [{"output_type": "stream", "name": "stdout", "text": "out"}]),
                cell("no output", ["remove-output"], [{"output_type": "stream", "name": "stdout", "text": "x"}]),
                cell("folded", ["hide-input"]),
                cell("outputs", outputs=[
                    {"output_type": "display_data", "data": {"application/vnd.plotly.v1+json": {"data": []}, "text/html": "<div/>"}},
                    {"output_type": "display_data", "data": {"text/html": "<script>x()</script>", "text/plain": "x"}},
                    {"output_type": "display_data", "data": {"image/svg+xml": "<svg/>", "text/plain": "svg"}},
                    {"output_type": "display_data", "data": {"text/latex": "$x^2$", "text/plain": "x^2"}},
                    {"output_type": "stream", "name": "stderr", "text": ["a ", "warning"]},
                    {"output_type": "error", "ename": "E", "evalue": "v", "traceback": ["\x1b[31mE\x1b[0m", "line"]},
                ]),
            ]
        }

    def test_the_tags_myst_nb_honours_are_applied_or_passed_on(self):
        cells = notebook_cells(self._notebook())
        assert [c["src"] for c in cells if c["t"] == "code"] == ["", "no output", "folded", "outputs"]  # remove-cell, remove-input
        assert cells[1]["out"][0]["v"] == "out" and cells[2]["out"] == []  # remove-output
        assert cells[3]["hide"] == ["hide-input"]

    def test_a_pasted_image_becomes_a_data_url(self):
        assert "](data:image/png;base64,AAAA)" in notebook_cells(self._notebook())[0]["src"]

    def test_each_output_is_shown_by_its_best_representation(self):
        out = notebook_cells(self._notebook())[-1]["out"]
        assert [o["t"] for o in out] == ["plotly", "html", "image", "latex", "stream", "error"]
        assert out[1]["script"] is True  # drawn in a sandboxed frame, never inserted
        assert out[2]["mime"] == "image/svg+xml" and out[2]["v"] == "PHN2Zy8+"
        assert out[4] == {"t": "stream", "name": "stderr", "v": "a warning"}
        assert out[5]["v"] == "\x1b[31mE\x1b[0m\nline"  # the colours are the page's to draw


class TestTheBuild:
    def test_a_pipeline_site_is_the_shell_and_its_data(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        charts = sorted((project / "_output").rglob("*.html"))
        _plotly_html(charts[0])
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        out = project / "docs"
        assert (out / "index.html").read_text(encoding="utf-8") == "/* index.html */\n"
        assert (out / "vendor" / "myst.js").is_file() and (out / "assets" / "app.js").is_file()
        site = _site(out)
        assert site["mode"] == "pipeline" and site["untrusted"] is False
        kinds = {r["kind"] for r in site["records"]}
        assert {"Pipeline", "Dataframe", "Chart"} <= kinds
        frame = next(r for r in site["records"] if r["kind"] == "Dataframe")
        assert frame["preview"]["rows"] and "resolved_path" not in frame["location"]
        drawn = [r for r in site["records"] if r["kind"] == "Chart" and r.get("figure")]
        assert len(drawn) == 1
        key, figure = _loaded(out / "data" / "charts" / f"{drawn[0]['key']}.js")
        assert key == f"chart:{drawn[0]['key']}" and figure["data"][0]["name"] == "sine"
        for chart in (r for r in site["records"] if r["kind"] == "Chart"):
            assert (out / chart["file"]).is_file()  # as made: shown in a frame when it is not a figure, and a download
        assistant = (out / "llms.txt").read_text(encoding="utf-8")
        assert f"(index.html#/p/{drawn[0]['key'].split('--chart--')[0]}/chart/" in assistant
        assert json.loads((out / "index.json").read_text(encoding="utf-8"))["records"]

    def test_the_build_says_what_to_do_when_the_shell_is_missing(self, pipeline_project, tmp_path, monkeypatch):
        monkeypatch.setattr(react, "shell_path", lambda: tmp_path / "nowhere")
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 1
        assert "npm run build" in result.output and "PyPI" in result.output

    def test_watch_rebuilds_with_the_react_shell(self, pipeline_project, shell, monkeypatch):
        """Once refused (the site was built whole); since 0.6.1 a React site is built incrementally, so it can be watched."""
        from chartbook import incremental

        project = pipeline_project.resolve()
        _set_writer(project, "react")
        monkeypatch.chdir(project)
        watched = []
        monkeypatch.setattr(incremental, "watch", lambda build, *a, **k: watched.append(build()))
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f", "--watch"])
        assert result.exit_code == 0, result.output
        assert watched == [None] and (project / "docs" / react.DATA_FILE).is_file()

    def test_a_catalog_of_pipelines_in_folders_is_built(self, catalog_project, shell, monkeypatch):
        catalog = catalog_project.resolve()
        _set_writer(catalog, "react")
        monkeypatch.chdir(catalog)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        site = _site(catalog / "docs")
        assert site["mode"] == "catalog" and site["catalog"]["name"]
        assert len([r for r in site["records"] if r["kind"] == "Pipeline"]) >= 2

    def test_the_writer_is_named_in_the_manifest(self, pipeline_project):
        from chartbook.manifest import load_manifest

        _set_writer(pipeline_project, "react")
        assert load_manifest(pipeline_project)["project"]["writer"] == "react"
        assert writer_class("react") is ReactWriter


class TestTheStore:
    """A catalog's records from the store: someone else's words, and a chart from its version's site."""

    def _index(self) -> dict:
        snapshot = {"name": "abc1234-20260101T000000Z", "commit": "abc1234" * 5, "made_at": "2026-01-01T00:00:00Z", "store": "s"}
        return {
            "schema": "chartbook/index/v1",
            "generated_at": "2026-01-02T00:00:00Z",
            "records": [
                {"kind": "Catalog", "id": "c", "name": "C", "pipelines": ["acme/p"], "location": {"kind": "path", "value": "/x"}},
                {"kind": "Pipeline", "id": "acme/p", "name": "P", "location": {"kind": "store"},
                 "repo_url": "javascript:alert(1)", "snapshots": [{**snapshot, "rendered": True}]},
                {"kind": "Chart", "id": "acme/p:chart/c", "pipeline": "acme/p", "name": "C", "location": {"kind": "store"}, "ref": {"name": "c", "kind": "chart"},
                 "snapshots": [{**snapshot, "present": True}], "stored": {"frequency": "Daily", "units": "%"},
                 "write_up": "Hi <script>alert(1)</script>\n\n```{include} /etc/passwd\n```\n"},
            ],
        }

    def test_a_chart_is_read_from_its_versions_site_and_its_words_are_inert(self, tmp_path, shell):
        from chartbook.versions import site_path

        html_dir = tmp_path / "html"
        chart = html_dir / site_path("acme/p", "abc1234-20260101T000000Z") / "_static" / "acme--p" / "c.html"
        chart.parent.mkdir(parents=True)
        _plotly_html(chart)
        ReactWriter(self._index(), theme="catalog").write(html_dir, shell=shell)
        site = _site(html_dir)
        record = next(r for r in site["records"] if r["kind"] == "Chart")
        assert record["figure"] is True and record["from_store"] is True
        assert record["frequency"] == "Daily" and record["units"] == "%"
        assert record["file"].startswith("versions/")
        assert "<script" not in record["docs_text"] and "{include}" not in record["docs_text"]
        pipeline = next(r for r in site["records"] if r["kind"] == "Pipeline")
        assert not pipeline.get("repo_url")  # only a plain web link is kept

    def test_a_store_pipelines_words_are_shown_as_written_not_as_character_references(self, tmp_path, shell):
        index = self._index()
        pipeline = next(r for r in index["records"] if r["kind"] == "Pipeline")
        pipeline.update({
            "name": "Case Study - FedWatch (2006), v3.0", "description": "Fama-French & <b>bold</b>; 50% *not em*",
            "maintainer": "J. O'Neil", "contributors": ["A-B", "C_D"], "os_compatibility": ["linux/mac"],
        })
        ReactWriter(index, theme="catalog").write(tmp_path / "html", shell=shell)
        shown = next(r for r in _site(tmp_path / "html")["records"] if r["kind"] == "Pipeline")
        assert shown["name"] == "Case Study - FedWatch (2006), v3.0"
        assert shown["maintainer"] == "J. O’Neil"  # HTML's own characters are look-alikes
        assert shown["contributors"] == ["A-B", "C_D"] and shown["os_compatibility"] == ["linux/mac"]
        assert shown["description"].startswith("Fama-French and ") and shown["description"].endswith("; 50% *not em*")
        assert "<b>" not in shown["description"]  # HTML's own characters stay look-alikes, as on a Sphinx page

    def test_a_snapshot_links_its_own_site_only_where_the_catalog_built_it(self, tmp_path, shell):
        from chartbook.versions import site_path

        html_dir = tmp_path / "html"
        index = self._index()
        pipeline = next(r for r in index["records"] if r["kind"] == "Pipeline")
        unbuilt = {**pipeline["snapshots"][0], "name": "def5678-20260102T000000Z", "commit": "def5678" * 5}
        pipeline["snapshots"] = [pipeline["snapshots"][0], unbuilt]
        built = html_dir / site_path("acme/p", "abc1234-20260101T000000Z") / "index.html"
        built.parent.mkdir(parents=True)
        built.write_text("<html></html>", encoding="utf-8", newline="\n")
        ReactWriter(index, theme="catalog").write(html_dir, shell=shell)
        shown = next(r for r in _site(html_dir)["records"] if r["kind"] == "Pipeline")
        hrefs = {s["name"]: s.get("href") for s in shown["snapshots"]}
        assert hrefs["abc1234-20260101T000000Z"] == site_path("acme/p", "abc1234-20260101T000000Z") + "/index.html"
        assert hrefs["def5678-20260102T000000Z"] is None  # not rendered: no site, no link

    def test_a_site_built_from_a_store_says_so_to_the_shell(self, tmp_path, shell, monkeypatch):
        from chartbook.config import UNTRUSTED_ENV_VAR

        monkeypatch.setenv(UNTRUSTED_ENV_VAR, "1")
        ReactWriter(self._index(), theme="catalog").write(tmp_path / "html", shell=shell)
        assert _site(tmp_path / "html")["untrusted"] is True


class TestWhatAReviewFound:
    """Found by the review of the writer before its first merge, 2026-11-29."""

    def test_a_chart_saved_with_plotly_inside_it_is_read(self, tmp_path):
        """`write_html` puts Plotly's own bundle in the file by default, and the bundle holds `Plotly.newPlot(` too."""
        figure = go.Figure(go.Scatter(x=[1, 2, 3], y=[3, 1, 2], name="inline"))
        drawn = figure.to_html(include_plotlyjs=False, full_html=False)
        # what a bundle holds (plotly.js's own source names the call), before the call that draws
        bundle = "<script>/* plotly.js */ function f(){return Plotly.newPlot(gd, data, layout)}</script>"
        assert [t["name"] for t in figure_from_html(bundle + drawn)["data"]] == ["inline"]
        assert figure_from_html(figure.to_html(include_plotlyjs=True, full_html=True))["data"][0]["name"] == "inline"

    @pytest.mark.parametrize("html", [
        'Plotly.newPlot("a", [1, 2], {})',  # traces that are not objects
        'Plotly.newPlot("a", ' + "[" * 100_000,  # deeper than the parser goes
        'Plotly.newPlot("a", {"data": []}, {})',
    ])
    def test_a_figure_no_one_can_draw_is_none(self, html):
        assert figure_from_html(html) is None

    def test_a_store_chart_that_cannot_be_drawn_does_not_stop_the_catalog(self, tmp_path, shell):
        from chartbook.versions import site_path

        index = TestTheStore()._index()
        html_dir = tmp_path / "html"
        chart = html_dir / site_path("acme/p", "abc1234-20260101T000000Z") / "_static" / "acme--p" / "c.html"
        chart.parent.mkdir(parents=True)
        bad = {"dtype": "f8", "bdata": "AAAA"}  # 3 bytes: no whole number
        chart.write_text(f'<script>Plotly.newPlot("x", [{{"type": "scatter", "y": {json.dumps(bad)}, "x": [1e999999]}}], {{}})</script>',
                         encoding="utf-8", newline="\n")
        ReactWriter(index, theme="catalog").write(html_dir, shell=shell)
        record = next(r for r in _site(html_dir)["records"] if r["kind"] == "Chart")
        assert record["figure"] is True and "thumb" not in record

    def test_a_store_record_of_the_wrong_types_is_shown_as_the_pages_read_it(self, tmp_path, shell):
        index = TestTheStore()._index()
        chart = index["records"][2]
        chart.update({"frequency": {}, "tags": [1, "ok", None], "metrics": {"rmse": "x", "mae": 0.5, "n": float("nan")},
                      "date_range": {"first": 1}, "columns": {}, "row_count": "many",
                      "snapshots": [{"name": 1}, *chart["snapshots"]]})
        ReactWriter(index, theme="catalog").write(tmp_path / "html", shell=shell)
        record = next(r for r in _site(tmp_path / "html")["records"] if r["kind"] == "Chart")
        assert "frequency" not in record and record["tags"] == ["ok"]
        assert record["metrics"] == {"mae": 0.5} and "date_range" not in record and record["columns"] == []
        assert "row_count" not in record and [s["name"] for s in record["snapshots"]] == ["abc1234-20260101T000000Z"]

    def test_ids_that_read_alike_have_files_of_their_own(self):
        writer = ReactWriter({"records": []}, theme="catalog")
        one = {"kind": "Chart", "id": "p:chart/q--chart--r", "pipeline": "p", "ref": {"name": "q--chart--r"}}
        two = {"kind": "Chart", "id": "p--chart--q:chart/r", "pipeline": "p--chart--q", "ref": {"name": "r"}}
        upper = {"kind": "Chart", "id": "p:chart/GDP", "pipeline": "p", "ref": {"name": "GDP"}}
        lower = {"kind": "Chart", "id": "p:chart/gdp", "pipeline": "p", "ref": {"name": "gdp"}}
        assert writer.key(one) != writer.key(two)
        assert writer.key(upper).lower() != writer.key(lower).lower()


def _set_project(project: Path, line: str) -> None:
    """Add a line under ``[project]`` in a pipeline's chartbook.toml."""
    path = project / "chartbook.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("[project]\n", f"[project]\n{line}\n", 1), encoding="utf-8", newline="\n")


def _build(project: Path, monkeypatch) -> dict:
    monkeypatch.chdir(project)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    return _site(project / "docs")


class TestWhatTheSphinxSitesHad:
    """The gaps the first React writer left (its design's "Not done yet"), closed for 0.6.1."""

    def test_the_links_a_write_up_names_are_found_as_written(self):
        text = (
            "![a](figures/a.png) [b](<my file.pdf>) [c](docs/c.md#part \"title\")\n"
            '<img src="figures/b.png" width="200"> <a href=\'x.csv\'>x</a>\n'
            "[ref]: refs/r.png\n"
            "```{figure} figures/f.png\n:width: 50%\n```\n"
            ":::{image} figures/i.png\n:::\n"
            "[web](https://example.com/w.png) [anchor](#method)\n"
        )
        assert react.link_targets(text) == [
            "my file.pdf", "figures/a.png", "docs/c.md#part", "https://example.com/w.png", "#method",
            "refs/r.png", "figures/b.png", "x.csv", "figures/f.png", "figures/i.png",
        ]

    @pytest.mark.parametrize("target, expected", [
        ("figures/a.png", ("figures/a.png", "")),
        ("docs/c.md#part", ("docs/c.md", "part")),
        ("my%20file.pdf?raw=1", ("my file.pdf", "")),
        ("../up.png", ("../up.png", "")),
        ("https://example.com/a.png", None),
        ("mailto:a@b.c", None),
        ("data:image/png;base64,AAAA", None),
        ("C:/Users/a.png", None),
        ("/etc/passwd", None),
        ("#method", None),
        ("?only=query", None),
    ])
    def test_only_a_path_relative_to_the_write_up_is_a_file_to_copy(self, target, expected):
        assert react.relative_target(target) == expected

    def test_a_write_ups_pictures_and_files_are_copied_and_its_site_pages_open_as_tabs(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        _set_project(project, 'site_dir = "./site/"')
        for name in ("figures/a.png", "figures/b.png", "data/x.csv", ".env", "docs_src/figs/c.png", "notes/other.md", "site/figs/s.png"):
            (project / name).parent.mkdir(parents=True, exist_ok=True)
            (project / name).write_bytes(b"\x89PNG" if name.endswith(".png") else b"a,b\n")
        (project.parent / "elsewhere.png").write_bytes(b"\x89PNG")
        (project / "site" / "method.md").write_text("# Method\n\n![](figs/s.png)\n", encoding="utf-8", newline="\n")
        (project / "README.md").write_text(
            "# T\n\n![a picture](figures/a.png)\n\n<img src=\"figures/b.png\" width=\"200\">\n\n"
            "[the method](site/method.md) and [a table](data/x.csv#top).\n\n"
            "[secret](.env) [outside](../elsewhere.png) [web](https://example.com/a.png) "
            "[missing](figures/none.png) [a note](notes/other.md)\n",
            encoding="utf-8", newline="\n",
        )
        write_up = project / "docs_src" / "dataframes" / "dataframe_0.md"
        write_up.write_text(write_up.read_text(encoding="utf-8") + "\n![](../figs/c.png)\n", encoding="utf-8", newline="\n")
        site = _build(project, monkeypatch)
        out = project / "docs"
        pipeline = next(r for r in site["records"] if r["kind"] == "Pipeline")
        links = pipeline["docs_links"]
        assert links["figures/a.png"] == "_files/test_pipeline/figures/a.png"
        assert links["figures/b.png"] == "_files/test_pipeline/figures/b.png"
        assert links["data/x.csv#top"] == "_files/test_pipeline/data/x.csv#top"
        assert (out / "_files" / "test_pipeline" / "figures" / "a.png").read_bytes() == b"\x89PNG"
        # never a hidden file, one outside the pipeline's folder, one not there, a web link, or a Markdown file no page shows
        for kept_as_written in (".env", "../elsewhere.png", "figures/none.png", "https://example.com/a.png", "notes/other.md"):
            assert kept_as_written not in links
        assert not (out / "_files" / "test_pipeline" / ".env").exists()
        assert links["site/method.md"] == "page:method.md"  # the pipeline's own site page: its tab
        assert pipeline["page_links"]["method.md"] == {"figs/s.png": "_files/test_pipeline/site/figs/s.png"}
        assert (out / "_files" / "test_pipeline" / "site" / "figs" / "s.png").is_file()
        frame = next(r for r in site["records"] if r["kind"] == "Dataframe")
        assert frame["docs_links"] == {"../figs/c.png": "_files/test_pipeline/docs_src/figs/c.png"}
        assert (out / "_files" / "test_pipeline" / "docs_src" / "figs" / "c.png").is_file()

    def test_a_dataframes_file_is_offered_only_when_the_pipeline_asks(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        frame = next(r for r in _build(project, monkeypatch)["records"] if r["kind"] == "Dataframe")
        assert "download" not in frame
        assert not list((project / "docs" / "_static").rglob("*.parquet"))

        _set_project(project, "enable_data_download = true")
        frame = next(r for r in _build(project, monkeypatch)["records"] if r["kind"] == "Dataframe")
        source = project / "_data" / "test_pipeline" / "dataframe_0.parquet"
        assert frame["download"] == {
            "href": "_static/test_pipeline/data/dataframe_0.parquet",
            "format": "Parquet",
            "size_bytes": source.stat().st_size,
        }
        assert (project / "docs" / frame["download"]["href"]).read_bytes() == source.read_bytes()

    def test_a_notebooks_markdown_is_searchable_without_its_pictures(self, tmp_path, shell):
        notebook = {
            "cells": [
                {"cell_type": "markdown", "source": "# Rates\n\nThe term premium ![](data:image/png;base64,AAAA)", "metadata": {}},
                {"cell_type": "code", "source": "secret_code = 1", "outputs": [], "metadata": {}, "execution_count": 1},
            ],
            "metadata": {}, "nbformat": 4, "nbformat_minor": 5,
        }
        path = tmp_path / "n.ipynb"
        path.write_text(json.dumps(notebook), encoding="utf-8", newline="\n")
        writer = ReactWriter({"records": []}, theme="pipeline")
        view = {"key": "p--notebook--n"}
        writer._notebook({"location": {"resolved_path": str(path)}}, view, tmp_path / "html", {})
        assert "term premium" in view["search_text"] and "AAAA" not in view["search_text"]
        assert "secret_code" not in view["search_text"]

    def test_a_catalog_lists_what_its_policy_requires_and_each_record_lacks(self, catalog_project, shell, monkeypatch):
        catalog = catalog_project.resolve()
        _set_writer(catalog, "react")
        site = _build(catalog, monkeypatch)
        diagnostics = site["diagnostics"]
        assert set(diagnostics["required"]) >= {"project", "dataframes", "charts"}
        keys = {r["key"] for r in site["records"]}
        pipelines = [row for row in diagnostics["rows"] if row["type"] == "pipeline"]
        assert len(pipelines) >= 2
        assert all(row["key"] in keys for row in diagnostics["rows"] if "key" in row)
        assert all(isinstance(row["missing"], list) for row in diagnostics["rows"])
        assert any(row["type"] == "dataframe" and row.get("key") for row in diagnostics["rows"])

    def test_a_pipeline_site_has_no_diagnostics(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        assert _build(project, monkeypatch)["diagnostics"] is None


class TestWhatTheReviewOfTheGapsFound:
    """Found by the review of the four React gaps (PR #252), 2026-12-01."""

    @pytest.mark.parametrize("target", [
        "%5C%5Cserver%5Cshare%5Cx.png", "%2F%2Fserver/share/x.png", "%2Fetc/passwd", "%43:/x.png", "x.png%3Astream",
        "\\\\server\\share\\x.png",
    ])
    def test_a_path_on_another_machine_is_never_a_file_to_copy_however_it_is_written(self, target):
        """On Windows, resolving `\\\\server\\share` opens a connection to that server, with the user's credentials."""
        assert react.relative_target(target) is None

    def test_a_link_in_a_comment_or_in_code_is_not_copied(self):
        text = (
            "<!-- ![draft](private/draft.pdf) -->\n"
            "```python\nopen('secret/a.png')  # ![x](secret/b.png)\n```\n"
            "Use `![y](secret/c.png)` to show one.\n"
            "```{figure} figures/f.png\n```\n"
            "![shown](figures/a.png)\n"
        )
        assert react.link_targets(text) == ["figures/a.png", "figures/f.png"]

    def test_a_link_is_keyed_as_the_page_reads_it_too(self, tmp_path):
        """The page's parser gives `a\\_b.png` as `a_b.png`, and `a&amp;b.png` in HTML as `a&b.png`."""
        root = tmp_path / "p"
        (root / "f").mkdir(parents=True)
        (root / "f" / "a_b.png").write_bytes(b"x")
        (root / "f" / "a&b.png").write_bytes(b"y")
        writer = ReactWriter({"records": []}, theme="pipeline")
        writer.records = {"p": {"kind": "Pipeline", "id": "p", "location": {"kind": "path", "value": str(root)}}}
        links = writer._linked_files('![](f/a\\_b.png) <img src="f/a&amp;b.png">', root, writer.records["p"], tmp_path / "html")
        assert links["f/a\\_b.png"] == links["f/a_b.png"] == "_files/p/f/a_b.png"
        assert links["f/a&amp;b.png"] == links["f/a&b.png"] == "_files/p/f/a&b.png"


class TestRebuildingOnlyWhatChanged:
    """An incremental React build (0.6.1): the tree is kept, and only what changed is read, written and copied."""

    def _build(self, project: Path, *extra) -> str:
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f", "--incremental", *extra])
        assert result.exit_code == 0, result.output
        return result.output

    def test_a_second_build_with_nothing_changed_writes_only_site_js(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        _plotly_html(sorted((project / "_output").rglob("*.html"))[0])
        monkeypatch.chdir(project)
        first = self._build(project)
        assert "file(s) written" in first
        read = []
        monkeypatch.setattr(react, "describe_frame", lambda *a, **k: read.append("frame") or {})
        monkeypatch.setattr(react, "figure_from_html", lambda *a, **k: read.append("chart"))
        before = {f: f.stat().st_mtime_ns for f in (project / "docs").rglob("*") if f.is_file()}
        second = self._build(project)
        assert read == []  # the dataframe and the chart are as they were: not read again
        written = [f for f in (project / "docs").rglob("*") if f.is_file() and f.stat().st_mtime_ns != before.get(f)]
        # site.js says when it was built; index.json and llms.txt are written by every build, as for Sphinx
        assert {f.name for f in written} <= {react.DATA_FILE, "index.json", "llms.txt", ".nojekyll"}
        assert re.search(r"Site: [01] file\(s\) written, 0 removed", second), second

    def test_a_changed_chart_is_read_again_and_a_removed_one_leaves_the_site(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        chart = sorted((project / "_output").rglob("*.html"))[0]
        _plotly_html(chart)
        monkeypatch.chdir(project)
        self._build(project)
        site = _site(project / "docs")
        drawn = next(r for r in site["records"] if r["kind"] == "Chart")
        data_file = project / "docs" / "data" / "charts" / f"{drawn['key']}.js"
        assert data_file.is_file()

        figure = go.Figure(go.Bar(x=["a", "b"], y=[1, 2], name="bars"))
        chart.write_text(figure.to_html(include_plotlyjs="cdn"), encoding="utf-8", newline="\n")
        self._build(project)
        assert _loaded(data_file)[1]["data"][0]["name"] == "bars"

        # the chart no longer makes a figure: its data file goes from the build and from the site
        chart.write_text("<html><body>no figure</body></html>", encoding="utf-8", newline="\n")
        self._build(project)
        assert not data_file.exists()
        assert not (project / "_docs" / "_build" / "html" / "data" / "charts" / f"{drawn['key']}.js").exists()

    def test_a_shell_of_another_release_empties_the_tree(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        monkeypatch.chdir(project)
        self._build(project)
        (shell / "assets" / "app.js").unlink()
        (shell / "assets" / "app-new.js").write_text("/* new */\n", encoding="utf-8", newline="\n")
        (shell / "index.html").write_text("/* index.html, new */\n", encoding="utf-8", newline="\n")
        self._build(project)
        assets = sorted(f.name for f in (project / "docs" / "assets").iterdir())
        assert assets == ["app-new.js"]  # the old release's scripts are gone from the site

    def test_a_site_left_by_sphinx_is_replaced_not_kept_beside(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        monkeypatch.chdir(project)
        self._build(project)
        stale = project / "docs" / "cb" / "dataframes" / "old.html"  # as if an earlier Sphinx build made it
        stale.parent.mkdir(parents=True)
        stale.write_text("<html></html>", encoding="utf-8", newline="\n")
        self._build(project)
        assert not stale.exists() and not stale.parent.exists()
        assert (project / "docs" / react.DATA_FILE).is_file()

    def test_a_whole_build_still_leaves_no_tree(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        assert not (project / "_docs" / "_build").exists()


class TestWhatTheReviewOfTheIncrementalBuildFound:
    """Found by the review of the incremental React build (PR #254), 2026-12-02."""

    def _build(self):
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f", "--incremental"])
        assert result.exit_code == 0, result.output

    def test_another_release_of_the_shell_reaches_the_site_though_its_files_are_older_and_the_same_size(
        self, pipeline_project, tmp_path, monkeypatch
    ):
        """index.html names its script by a hash of one length: another release's has the same size, and an older
        venv, a downgrade or a cache can give its files older times. The site was left loading a script it no longer had."""
        import os

        shell = stand_in_shell(tmp_path, monkeypatch)
        (shell / "index.html").write_text('<script src="./assets/app-AAAAAAAA.js"></script>\n', encoding="utf-8", newline="\n")
        (shell / "assets" / "app.js").rename(shell / "assets" / "app-AAAAAAAA.js")
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        monkeypatch.chdir(project)
        self._build()
        (shell / "index.html").write_text('<script src="./assets/app-BBBBBBBB.js"></script>\n', encoding="utf-8", newline="\n")
        (shell / "assets" / "app-AAAAAAAA.js").rename(shell / "assets" / "app-BBBBBBBB.js")
        old = 1_600_000_000 * 10**9
        for file in (f for f in shell.rglob("*") if f.is_file()):
            os.utime(file, ns=(old, old))
        self._build()
        assert "BBBBBBBB" in (project / "docs" / "index.html").read_text(encoding="utf-8")
        assert sorted(f.name for f in (project / "docs" / "assets").iterdir()) == ["app-BBBBBBBB.js"]

    def test_a_file_renamed_only_in_case_stays_in_the_site(self, pipeline_project, shell, monkeypatch):
        """On a disk that ignores case, the copy kept the old spelling and was then removed as a file gone."""
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        (project / "figs").mkdir()
        (project / "figs" / "a.png").write_bytes(b"\x89PNG")
        readme = project / "README.md"
        readme.write_text("# T\n\n![](figs/a.png)\n", encoding="utf-8", newline="\n")
        monkeypatch.chdir(project)
        self._build()
        (project / "figs" / "a.png").rename(project / "figs" / "tmp.png")
        (project / "figs" / "tmp.png").rename(project / "figs" / "A.png")
        readme.write_text("# T\n\n![](figs/A.png)\n", encoding="utf-8", newline="\n")
        self._build()
        link = next(r for r in _site(project / "docs")["records"] if r["kind"] == "Pipeline")["docs_links"]["figs/A.png"]
        assert (project / "docs" / link).is_file()
        assert "A.png" in [f.name for f in (project / "docs" / link).parent.iterdir()]  # as the page spells it
class TestThemingFromTheManifest:
    """The logo, favicon and accent colour of [project], in the React site (0.6.1)."""

    SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'

    def test_a_pipelines_logo_favicon_and_accent_colour_are_the_sites(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        (project / "brand").mkdir()
        (project / "brand" / "mark.svg").write_bytes(self.SVG)
        (project / "brand" / "icon.png").write_bytes(b"\x89PNG icon")
        _set_project(project, 'logo = "./brand/mark.svg"\nfavicon = "./brand/icon.png"\naccent_color = "#1F6FEB"')
        brand = _build(project, monkeypatch)["brand"]
        assert brand == {"logo": "_static/brand/logo.svg", "favicon": "_static/brand/favicon.png", "accent": "#1f6feb"}
        assert (project / "docs" / brand["logo"]).read_bytes() == self.SVG  # shown with <img>, where it runs no script
        assert (project / "docs" / brand["favicon"]).read_bytes() == b"\x89PNG icon"

    def test_a_site_with_no_theme_keeps_the_shells_own(self, pipeline_project, shell, monkeypatch):
        from chartbook.manifest import get_default_branding_path

        project = pipeline_project.resolve()
        _set_writer(project, "react")
        assert _build(project, monkeypatch)["brand"] is None
        # ChartBook's own logo, copied into the project, is no logo of the project's
        (project / "docs_src" / "logo.png").write_bytes(get_default_branding_path("logo.png").read_bytes())
        _set_project(project, 'logo = "./docs_src/logo.png"')
        assert _build(project, monkeypatch)["brand"] is None
        assert not (project / "docs" / "_static" / "brand").exists()

    def test_a_logo_that_is_not_a_picture_is_not_copied(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        _set_project(project, 'logo = "./README.md"')
        monkeypatch.chdir(project)
        with warnings.catch_warnings():
            warnings.simplefilter("always")  # the suite ignores warnings; the command says this one as a line
            result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        assert "Warning: [project] logo = './README.md' is not a picture" in result.output
        assert _site(project / "docs")["brand"] is None

    @pytest.mark.parametrize("value", ["1f6feb", "#1f6fe", "#12345678", "blue", "#ggg", " #abc", "rgb(0 0 0)"])
    def test_an_accent_colour_is_a_css_hex_colour(self, pipeline_project, value):
        from chartbook.manifest import load_manifest

        _set_project(pipeline_project, f"accent_color = {json.dumps(value)}")
        with pytest.raises(ValueError, match=r"\[project\] accent_color = .* Write a CSS hex colour, #rgb or #rrggbb"):
            load_manifest(pipeline_project)

    @pytest.mark.parametrize("value", ["#abc", "#ABCDEF", "#1f6feb"])
    def test_a_hex_colour_loads(self, pipeline_project, value):
        from chartbook.manifest import load_manifest

        _set_project(pipeline_project, f"accent_color = {json.dumps(value)}")
        assert load_manifest(pipeline_project)["project"]["accent_color"] == value

    def test_a_catalog_is_themed_by_its_own_manifest_not_its_pipelines(self, catalog_project, shell, monkeypatch):
        import tomli
        import tomli_w

        catalog = catalog_project.resolve()
        _set_writer(catalog, "react")
        (catalog / "catalog-logo.png").write_bytes(b"\x89PNG catalog")
        member = catalog / "pipelines" / "pipeline_a"
        (member / "member-logo.png").write_bytes(b"\x89PNG member")
        _set_project(member, 'logo = "./member-logo.png"\naccent_color = "#ff0000"')
        path = catalog / ("catalog.toml" if (catalog / "catalog.toml").is_file() else "chartbook.toml")
        manifest = tomli.loads(path.read_text(encoding="utf-8"))
        manifest["project"].update(logo="./catalog-logo.png", accent_color="#00aa55")
        path.write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        brand = _build(catalog, monkeypatch)["brand"]
        assert brand == {"logo": "_static/brand/logo.png", "accent": "#00aa55"}
        assert (catalog / "docs" / brand["logo"]).read_bytes() == b"\x89PNG catalog"

    def test_a_record_from_a_store_never_sets_the_theme(self, tmp_path, shell):
        index = {"records": [{
            "kind": "Pipeline", "id": "acme/p", "name": "P", "logo": "/etc/passwd", "favicon": "x.svg",
            "accent_color": "#ff0000", "location": {"kind": "store", "value": "x"},
        }]}
        ReactWriter(index, theme="catalog").write(tmp_path / "html", shell=shell)
        assert _site(tmp_path / "html")["brand"] is None

    def test_a_site_from_a_store_reads_no_logo_outside_its_folder_and_no_svg(self, tmp_path, shell, monkeypatch):
        from chartbook.config import UNTRUSTED_ENV_VAR

        monkeypatch.setenv(UNTRUSTED_ENV_VAR, "1")
        folder = tmp_path / "version"
        folder.mkdir()
        (tmp_path / "outside.png").write_bytes(b"\x89PNG outside")
        (folder / "icon.svg").write_bytes(self.SVG)
        (folder / "logo.png").write_bytes(b"\x89PNG inside")

        def brand(logo, favicon):
            writer = ReactWriter({"records": []}, theme="pipeline")
            writer.manifest = {"base_dir": folder, "project": {"logo": logo, "favicon": favicon}}
            writer.write(tmp_path / "html", shell=shell)
            return _site(tmp_path / "html")["brand"]

        assert brand("../outside.png", "icon.svg") is None
        assert brand("logo.png", "") == {"logo": "_static/brand/logo.png"}


    def test_the_logo_and_favicon_stay_in_an_incremental_site(self, pipeline_project, shell, monkeypatch):
        """The theming's files are the site's too: the sweep of what a build did not lay out leaves them."""
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        (project / "brand").mkdir()
        (project / "brand" / "mine.png").write_bytes(b"\x89PNG mine")
        _set_project(project, 'logo = "./brand/mine.png"')
        monkeypatch.chdir(project)
        for _ in range(2):
            result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f", "--incremental"])
            assert result.exit_code == 0, result.output
            logo = _site(project / "docs")["brand"]["logo"]
            assert (project / "docs" / logo).read_bytes() == b"\x89PNG mine"
