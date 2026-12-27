"""A Plotly figure in a notebook's output is on the notebook's page.

Found 2026-11-29: a notebook run outside Jupyter with Plotly's default
renderer (``nbconvert --execute``, as a pipeline's ``doit`` runs it) saves a
figure as ``application/vnd.plotly.v1+json`` alone. myst-nb renders no such
output, and said so only as a warning in the build's log: the example
``yield_curve`` site's notebook 04 showed none of its three charts. The
build now gives such an output an HTML form (``sitefiles.draw_plotly_outputs``),
in the copy it renders.
"""

import json
from pathlib import Path

import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.sitefiles import PLOTLY_MIME, draw_plotly_outputs


def _figure(name="rates"):
    return {"data": [{"type": "scatter", "x": [1, 2, 3], "y": [4, 1, 2], "name": name}], "layout": {"title": {"text": "A figure"}}}


def _notebook(*outputs):
    return {
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": ["# A notebook\n"]},
            {"cell_type": "code", "execution_count": 1, "metadata": {}, "source": ["fig"], "outputs": list(outputs)},
        ],
        "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}},
        "nbformat": 4,
        "nbformat_minor": 5,
    }


def _plotly_output(figure=None):
    return {"output_type": "display_data", "metadata": {}, "data": {PLOTLY_MIME: figure or _figure()}}


class TestTheHtmlForm:
    def test_a_figure_saved_as_json_alone_is_given_html_that_draws_it(self):
        notebook = _notebook(_plotly_output())
        assert draw_plotly_outputs(notebook, "acme/rates:notebook/n") == 1
        html = notebook["cells"][1]["outputs"][0]["data"]["text/html"]
        assert "Plotly.newPlot(" in html and '"name": "rates"' in html
        assert "https://cdn.plot.ly/plotly-" in html  # the version plotly.py bundles, loaded once a page
        assert notebook["cells"][1]["outputs"][0]["data"][PLOTLY_MIME] == _figure()  # the JSON is kept

    def test_an_output_with_html_already_is_left_as_it_is(self):
        output = _plotly_output()
        output["data"]["text/html"] = "<div>the renderer's own</div>"
        notebook = _notebook(output)
        assert draw_plotly_outputs(notebook, "n") == 0
        assert notebook["cells"][1]["outputs"][0]["data"]["text/html"] == "<div>the renderer's own</div>"

    def test_a_second_pass_changes_nothing(self):
        notebook = _notebook(_plotly_output())
        draw_plotly_outputs(notebook, "n")
        assert draw_plotly_outputs(notebook, "n") == 0

    def test_no_text_in_a_figure_can_end_the_script(self):
        notebook = _notebook(_plotly_output(_figure(name="</script><script>alert(1)</script>")))
        draw_plotly_outputs(notebook, "n")
        html = notebook["cells"][1]["outputs"][0]["data"]["text/html"]
        assert html.count("</script>") == 1 and "\\u003c/script>" in html

    def test_each_figure_on_a_page_has_an_element_of_its_own(self):
        notebook = _notebook(_plotly_output(), _plotly_output())
        assert draw_plotly_outputs(notebook, "n") == 2
        ids = [o["data"]["text/html"].split('id="')[1].split('"')[0] for o in notebook["cells"][1]["outputs"]]
        assert len(set(ids)) == 2

    def test_the_figures_height_is_kept(self):
        figure = _figure()
        figure["layout"]["height"] = 720
        notebook = _notebook(_plotly_output(figure))
        draw_plotly_outputs(notebook, "n")
        assert "height:720px" in notebook["cells"][1]["outputs"][0]["data"]["text/html"]

    @pytest.mark.parametrize("figure", [[], "x", None, {"data": "no", "layout": []}])
    def test_an_output_that_is_not_a_figure_is_passed_over(self, figure):
        notebook = _notebook({"output_type": "display_data", "metadata": {}, "data": {PLOTLY_MIME: figure}})
        assert draw_plotly_outputs(notebook, "n") == 0  # and never raises


class TestWhatTheReviewFound:
    """Found by the review of the fix, 2026-11-29."""

    def _html(self, figure):
        notebook = _notebook(_plotly_output(figure))
        draw_plotly_outputs(notebook, "n")
        return notebook["cells"][1]["outputs"][0]["data"]["text/html"]

    def test_where_the_page_has_an_amd_loader_plotly_is_asked_of_it(self):
        """The Sphinx themes load require.js; plotly.js 2 (plotly.py 5) then defines a module and sets no window.Plotly."""
        html = self._html(_figure())
        assert "define.amd" in html and "require([" in html and "window.Plotly = window.Plotly || Plotly" in html

    def test_an_animation_keeps_its_frames(self):
        figure = _figure()
        figure["frames"] = [{"name": "2020", "data": [{"y": [1, 2, 3]}]}]
        assert 'Plotly.addFrames("chartbook-plotly-' in self._html(figure)
        assert "addFrames" not in self._html(_figure())

    @pytest.mark.parametrize("height", [float("nan"), float("inf"), 1e400, -5, True, "720"])
    def test_a_height_that_is_no_size_is_the_default(self, height):
        figure = _figure()
        figure["layout"]["height"] = height
        assert "height:450px" in self._html(figure)

    @pytest.mark.parametrize("notebook", [{"cells": 5}, {"cells": [{"outputs": 5}]}, {"cells": [{"outputs": [5, None]}]}, []])
    def test_a_notebook_not_as_written_is_passed_over(self, notebook):
        assert draw_plotly_outputs(notebook, "n") == 0

    def test_a_figures_own_config_is_kept(self):
        figure = _figure()
        figure["config"] = {"responsive": False, "displaylogo": False}
        assert '{"responsive": false, "showSendToCloud": false, "displaylogo": false}' in self._html(figure)

    def test_plotly_keeps_its_mathjax_to_itself(self):
        assert "MathJaxConfig: 'local'" in self._html(_figure())


def _with_notebook(project: Path, writer: str = "sphinx") -> Path:
    """The pipeline with a notebook whose only output is a Plotly figure as JSON, as `nbconvert --execute` saves it."""
    path = project / "_output" / "figures.ipynb"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_notebook(_plotly_output(_figure(name="ten-year yield")))), encoding="utf-8", newline="\n")
    manifest_path = project / "chartbook.toml"
    manifest = tomli.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.setdefault("notebooks", {})["figures"] = {"path": "./_output/figures.ipynb", "description": "Figures."}
    from tests.fixtures import use_site

    use_site(writer=writer)  # the user's setting, not the manifest's
    manifest_path.write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    return path


class TestTheSite:
    def test_the_sphinx_page_draws_the_figure(self, pipeline_project, monkeypatch):
        project = pipeline_project.resolve()
        source = _with_notebook(project)
        before = source.read_bytes()
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        (page,) = [p for p in (project / "docs" / "cb" / "notebooks").rglob("figures.html")]
        html = page.read_text(encoding="utf-8")
        assert "Plotly.newPlot(" in html and "ten-year yield" in html
        assert "<script>(function () {" in html  # the script itself, not its text shown on the page
        assert source.read_bytes() == before  # the pipeline's notebook is never changed

    def test_the_mkdocs_page_draws_the_figure(self, pipeline_project, monkeypatch):
        pytest.importorskip("mkdocs")
        pytest.importorskip("mkdocs_jupyter")
        project = pipeline_project.resolve()
        _with_notebook(project, writer="mkdocs")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        pages = [p for p in (project / "docs").rglob("figures*.html")]
        assert pages and any("Plotly.newPlot(" in p.read_text(encoding="utf-8") for p in pages)
