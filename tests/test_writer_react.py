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
from chartbook.writers.react import ReactWriter, describe_frame, figure_from_html, notebook_cells, notebook_page, thumbnail
from tests.fixtures import use_site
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

    def test_a_bar_is_drawn_from_zero(self):
        """Scaled from the smallest value, the smallest bar had no height: two bars were drawn as one."""
        (line,) = thumbnail({"data": [{"type": "bar", "x": ["hold", "cut"], "y": [26.7, 73.3]}]})
        assert line["base"] == 0 and line["pts"][0][1] == pytest.approx(26.7 / 73.3, abs=1e-3) and line["pts"][1][1] == 1
        (line,) = thumbnail({"data": [{"type": "bar", "x": [1, 2, 3], "y": [-5, 5, 0]}]})
        assert line["base"] == 0.5 and [y for _, y in line["pts"]] == [0, 1, 0.5]
        (line,) = thumbnail({"data": [{"type": "scatter", "x": [1, 2], "y": [90, 100]}]})
        assert "base" not in line and [y for _, y in line["pts"]] == [0, 1]

    @pytest.mark.parametrize("mode", ["lines", "markers"])
    @pytest.mark.parametrize("value", [0, 4.33, -2, 1e-9, 3e12])
    @pytest.mark.parametrize("count", [2, 90, 1000])
    def test_a_series_of_one_value_is_drawn_in_the_middle(self, tmp_path, value, mode, count):
        """It lay on the bottom edge of its card, and of its column's row, and read as zero; of many, the means of its pieces differ in the last digit."""
        flat = {"type": "scatter", "mode": mode, "x": list(range(count)), "y": [value] * count}
        (line,) = thumbnail({"data": [flat]})
        assert {y for _, y in line["pts"]} == {0.5} and line["pts"][0][0] == 0
        beside = thumbnail({"data": [flat, {**flat, "y": [value, value + 1], "x": [0, 1], "yaxis": "y2"}], "layout": {"yaxis2": {"overlaying": "y", "side": "right"}}})
        assert [{y for _, y in line["pts"]} for line in beside] == [{0.5}, {0, 1}]
        import datetime

        days = [datetime.date(2020, 1, 1) + datetime.timedelta(days=day) for day in range(count)]
        pl.DataFrame({"date": days, "flat": [float(value)] * count}).write_parquet(tmp_path / "flat.parquet")
        assert set(describe_frame(tmp_path / "flat.parquet", "date")["sparks"].get("flat", [0.5])) == {0.5}

    def test_two_vertical_axes_have_a_scale_each_and_grouped_bars_stand_side_by_side(self):
        """A line in basis points on the right axis flattened the one in percent to the foot of the card."""
        left, right = {"x": [1, 2, 3], "y": [1, 2, 3]}, {"x": [1, 2, 3], "y": [100, 300, 200], "yaxis": "y2"}
        one, two = thumbnail({"data": [left, right], "layout": {"yaxis2": {"overlaying": "y", "side": "right"}}})
        assert [y for _, y in one["pts"]] == [0, 0.5, 1] and [y for _, y in two["pts"]] == [0, 1, 0.5]
        one, two = thumbnail({"data": [left, right], "layout": {"yaxis2": {"domain": [0.5, 1]}}})  # two panels: as before
        assert max(y for _, y in one["pts"]) < 0.02
        bars = [{"type": "bar", "x": ["a", "b"], "y": [1, 2]}, {"type": "bar", "x": ["a", "b"], "y": [2, 4]}]
        assert [line.get("beside") for line in thumbnail({"data": bars, "layout": {"barmode": "group"}})] == [[0, 2], [1, 2]]
        assert [line.get("beside") for line in thumbnail({"data": bars, "layout": {"barmode": "stack"}})] == [None, None]

    def test_an_animation_keeps_its_frames(self):
        """Its slider moved, named another year, and left the first year's points."""
        text = """Plotly.newPlot("a", [{"y": [1]}], {"sliders": []}, {"responsive": true}).then(function(){
            Plotly.addFrames('a', [{"name": "2020", "data": [{"y": [2]}]}]);})"""
        assert figure_from_html(text)["frames"] == [{"name": "2020", "data": [{"y": [2]}]}]
        assert figure_from_html(text.replace("'a'", '"a"'))["frames"][0]["name"] == "2020"
        assert "frames" not in figure_from_html(text.replace("addFrames", "other"))
        for broken in ("[null]", "5", "null"):  # a frame that would stop the drawing
            assert "frames" not in figure_from_html(text.replace('[{"y": [2]}]', broken))
        assert figure_from_html(text.replace("[{\"name", "[1, {\"name")) == {"data": [{"y": [1]}], "layout": {"sliders": []}}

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

    def test_a_column_with_values_only_where_there_is_no_date_leaves_the_rest_of_the_page(self, tmp_path):
        """One such column stopped the whole preview: `None - datetime`."""
        path = tmp_path / "d.parquet"
        days = [None, *pl.date_range(pl.date(2000, 1, 1), pl.date(2000, 1, 5), eager=True)]
        pl.DataFrame({"date": days, "a": [0, 1, 2, 3, 4, 5], "undated": [7, None, None, None, None, None]}).write_parquet(path)
        shown = describe_frame(path, "date")
        assert [row[1] for row in shown["preview"]["rows"]] == [5, 4, 3, 2, 1, 0]  # the row with no date is last
        assert shown["coverage"]["columns"][1] == {"name": "undated", "start": None, "end": None, "fill": 0.1667}
        assert set(shown["sparks"]) == {"a"}

    @pytest.mark.parametrize("kind", ["list", "struct"])
    def test_a_date_column_of_lists_or_structs_leaves_the_preview(self, tmp_path, kind):
        """They sort, and `>=` refuses them: the whole preview was left out."""
        path = tmp_path / "d.parquet"
        pl.DataFrame({"when": [[i] if kind == "list" else {"day": i} for i in range(20)], "a": list(range(20))}).write_parquet(path)
        assert [row[1] for row in describe_frame(path, "when")["preview"]["rows"]] == list(range(19, 7, -1))

    def test_a_struct_with_no_value_leaves_the_preview(self, tmp_path):
        """Polars before 1.36 cannot reverse such rows as its streaming engine gives them (CI runs this on 1.33 too)."""
        path = tmp_path / "d.parquet"
        days = pl.date_range(pl.date(2000, 1, 1), pl.date(2000, 2, 9), eager=True)
        pl.DataFrame({"date": days, "none": pl.Series([None] * 40, dtype=pl.Struct({"a": pl.Int64}))}).write_parquet(path)
        assert describe_frame(path, "date")["preview"]["rows"] == [[f"2000-02-{day:02d}", None] for day in range(9, 0, -1)] + [
            [f"2000-01-{day}", None] for day in (31, 30, 29)
        ]

    def test_the_shape_of_data_with_several_rows_a_date_is_each_dates_mean(self, tmp_path):
        """Every nth row of three towns jumped from one to another: a straight rise was drawn as a zigzag."""
        path = tmp_path / "towns.parquet"
        dates = pl.date_range(pl.date(2000, 1, 1), pl.date(2000, 3, 20), eager=True)
        pl.concat([
            pl.DataFrame({"date": dates, "town": [town] * 80, "level": [float(day + base) for day in range(80)]})
            for town, base in (("a", 0), ("b", 500), ("c", 9000))
        ]).write_parquet(path)
        shape = describe_frame(path, "date")["sparks"]["level"]
        assert shape == sorted(shape) and shape[0] == 0 and shape[-1] > 0.95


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

    def test_plotlys_notebook_loader_is_no_output(self):
        """The first ``fig.show()`` of a notebook saves a loader that draws nothing: it was an empty white box."""
        loader = (
            "        <script>\n        window.PlotlyConfig = {MathJaxConfig: 'local'};\n        </script>\n"
            '        <script type="module">import "https://cdn.plot.ly/plotly-4.1.1.min"</script>\n        '
        )
        def shown(html):
            return react._output({"output_type": "display_data", "data": {"text/html": html, "text/plain": "<IPython.core.display.HTML object>"}})
        assert shown(loader) is None
        # what draws something, or is not Plotly's, stays
        assert shown(loader + "<div id='fig'></div>")["t"] == "html"
        assert shown("<script>draw()</script>")["t"] == "html"


def _model(module, name, state, version="2.0.0"):
    return {"model_module": module, "model_module_version": version, "model_name": name, "state": state}


def _view(model_id, text):
    return {"output_type": "display_data", "metadata": {},
            "data": {"application/vnd.jupyter.widget-view+json": {"model_id": model_id, "version_major": 2}, "text/plain": text}}


class TestWidgets:
    """A notebook saved with its widget state ("Save Widget State" in Jupyter) shows its widgets."""

    C, B, O = "@jupyter-widgets/controls", "@jupyter-widgets/base", "@jupyter-widgets/output"

    def _models(self):
        C, B, O = self.C, self.B, self.O
        return {
            "a": _model(C, "IntSliderModel", {"value": 3, "layout": "IPY_MODEL_la", "style": "IPY_MODEL_sa"}),
            "la": _model(B, "LayoutModel", {}),
            "sa": _model(C, "SliderStyleModel", {}),
            "b": _model(C, "IntSliderModel", {"value": 3, "layout": "IPY_MODEL_lb"}),
            "lb": _model(B, "LayoutModel", {}),
            "link": _model(C, "LinkModel", {"source": ["IPY_MODEL_a", "value"], "target": ["IPY_MODEL_b", "value"]}),
            "html": _model(C, "HTMLModel", {"value": "<b>hi</b>"}),
            "out": _model(O, "OutputModel", {"outputs": [_view("inner", "Button()")]}, version="1.0.0"),
            "inner": _model(C, "ButtonModel", {"description": "go"}),
            "plot": _model("bqplot", "FigureModel", {"layout": "IPY_MODEL_lp"}, version="^0.6.0"),
            "lp": _model(B, "LayoutModel", {}),
            "old": _model(C, "IntSliderModel", {"layout": "IPY_MODEL_lo"}, version="1.5.0"),
            "lo": _model(B, "LayoutModel", {}, version="1.2.0"),
            "dangling": _model(C, "IntSliderModel", {"layout": "IPY_MODEL_gone"}),
            "ctor": _model(C, "constructor", {}),
            "texthtml": _model(C, "TextModel", {"_model_name": "TextModel", "_view_name": "HTMLView", "value": "<meta http-equiv=refresh>"}),
            "labelmath": _model(C, "LabelModel", {"_view_name": "HTMLMathView", "value": "<meta>"}),
            "renamed": _model(C, "TextModel", {"_model_name": "HTMLModel", "_view_name": "HTMLView"}),
            "named": _model(C, "IntSliderModel", {"_view_name": "<img src=x onerror=alert(1)>View"}),
        }

    def _notebook(self, outputs, models=None, saved=True):
        notebook = {"cells": [{"cell_type": "code", "source": "w", "metadata": {}, "execution_count": 1, "outputs": outputs}]}
        if saved:
            state = {"version_major": 2, "version_minor": 0, "state": self._models() if models is None else models}
            notebook["metadata"] = {"widgets": {"application/vnd.jupyter.widget-state+json": state}}
        return notebook

    def _out(self, *outputs, **kw):
        return notebook_cells(self._notebook(list(outputs), **kw))[0]["out"]

    def _state(self, out, page):
        return page["widgets"][out["g"]]

    def test_a_widget_is_drawn_with_the_models_it_is_linked_with(self):
        page = notebook_page(self._notebook([_view("a", "IntSlider(value=3)")]))
        (out,) = page["cells"][0]["out"]
        assert out == {"t": "widget", "id": "a", "g": 0, "v": "IntSlider(value=3)"}
        # its layout and style, and the jslink and the other slider it moves, but nothing else the notebook saved
        assert sorted(self._state(out, page)) == ["a", "b", "la", "lb", "link", "sa"]
        assert self._state(out, page)["link"]["model_name"] == "LinkModel"

    def test_an_output_widget_takes_the_widgets_its_saved_outputs_show(self):
        page = notebook_page(self._notebook([_view("out", "Output()")]))
        assert sorted(page["widgets"][0]) == ["inner", "out"]

    def test_html_in_a_widget_is_passed_on_as_saved_for_the_frame_to_sanitize(self):
        page = notebook_page(self._notebook([_view("html", "HTML(value='<b>hi</b>')")]))
        assert page["widgets"][0]["html"]["state"]["value"] == "<b>hi</b>"

    def test_each_group_is_written_once_however_many_outputs_show_it(self):
        page = notebook_page(self._notebook([_view("a", "a"), _view("b", "b"), _view("html", "h"), _view("a", "a again")]))
        assert [o["g"] for o in page["cells"][0]["out"]] == [0, 0, 1, 0]
        assert len(page["widgets"]) == 2

    def test_the_page_data_grows_with_the_notebook_not_its_square(self):
        """Found by a review: each output held its group's whole state, so N linked sliders wrote N² models."""
        def amplified(n):
            models = {"h": _model(self.C, "HTMLModel", {"value": "x"})}
            for i in range(n):
                models[f"s{i}"] = _model(self.C, "IntSliderModel", {"value": i})
                models[f"k{i}"] = _model(self.C, "LinkModel", {"source": [f"IPY_MODEL_s{i}", "value"], "target": ["IPY_MODEL_h", "value"]})
            notebook = self._notebook([_view(f"s{i}", "w") for i in range(n)], models=models)
            return len(json.dumps(notebook)), len(json.dumps(notebook_page(notebook)))

        (small_in, small_out), (big_in, big_out) = amplified(20), amplified(80)
        assert big_out / small_out < 1.2 * big_in / small_in
        assert big_out < 2 * big_in

    def test_too_many_widgets_or_too_much_state_and_every_widget_shows_its_text(self, monkeypatch):
        notebook = self._notebook([_view("a", "a"), _view("html", "h"), {"output_type": "stream", "name": "stdout", "text": "x"}])
        monkeypatch.setattr(react, "MAX_WIDGET_OUTPUTS", 1)
        page = notebook_page(notebook)
        assert page["widgets"] == [] and [o["t"] for o in page["cells"][0]["out"]] == ["text", "text", "stream"]
        monkeypatch.setattr(react, "MAX_WIDGET_OUTPUTS", 100)
        assert len(notebook_page(notebook)["widgets"]) == 2
        # the state a frame is given counts once per output that shows it
        sizes = [len(json.dumps(g, separators=(",", ":"))) for g in notebook_page(notebook)["widgets"]]
        monkeypatch.setattr(react, "MAX_WIDGET_BYTES", sum(sizes) - 1)
        assert notebook_page(notebook)["widgets"] == []

    def test_a_widget_whose_view_is_of_another_package_shows_its_text(self):
        models = {"a": _model(self.C, "IntSliderModel", {"_view_module": "evil-widgets", "_view_module_version": "2.0.0"})}
        assert self._out(_view("a", "IntSlider()"), models=models) == [{"t": "text", "v": "IntSlider()"}]
        models["a"]["state"]["_view_module"] = self.C
        assert self._out(_view("a", "IntSlider()"), models=models)[0]["t"] == "widget"

    def test_state_nested_deeper_than_the_stack_is_read_and_shows_the_widgets_as_text(self):
        """Read without recursion; written as JSON it would stop Python 3.10 and 3.11, so its widgets show their text."""
        deep = "IPY_MODEL_a"
        for _ in range(5000):
            deep = [deep]
        models = {"a": _model(self.C, "IntSliderModel", {}), "h": _model(self.C, "HTMLModel", {"v": deep})}
        page = notebook_page(self._notebook([_view("a", "w")], models=models))
        assert page["widgets"] == [] and page["cells"][0]["out"] == [{"t": "text", "v": "w"}]

    def test_state_a_few_levels_deep_is_drawn(self):
        nested = "IPY_MODEL_a"
        for _ in range(10):
            nested = [nested]
        models = {"a": _model(self.C, "IntSliderModel", {}), "h": _model(self.C, "HTMLModel", {"v": nested})}
        assert sorted(notebook_page(self._notebook([_view("a", "w")], models=models))["widgets"][0]) == ["a", "h"]

    @pytest.mark.parametrize("model_id, why", [
        ("plot", "a widget of another package: its code would be fetched from the web"),
        ("old", "ipywidgets 7's controls are not carried"),
        ("dangling", "a model it names was not saved"),
        ("missing", "its model was not saved"),
        ("ctor", "a class named constructor is no widget class"),
        ("texthtml", "a TextModel drawn by HTMLView would insert its value as HTML"),
        ("labelmath", "a LabelModel drawn by HTMLMathView would too"),
        ("renamed", "the state names another model class than the model"),
        ("named", "ipywidgets writes a class name into an error's HTML"),
    ])
    def test_a_widget_the_saved_state_cannot_draw_shows_its_text(self, model_id, why):
        assert self._out(_view(model_id, "Widget(...)")) == [{"t": "text", "v": "Widget(...)"}], why

    def test_a_notebook_saved_without_widget_state_shows_each_widget_as_text(self):
        assert self._out(_view("a", "IntSlider(value=3)"), saved=False) == [{"t": "text", "v": "IntSlider(value=3)"}]

    @pytest.mark.parametrize("widgets", [None, [], "x", {"application/vnd.jupyter.widget-state+json": {"state": [1]}},
                                         {"application/vnd.jupyter.widget-state+json": {"state": {"a": 5}}}])
    def test_saved_state_of_another_shape_is_no_state(self, widgets):
        notebook = self._notebook([_view("a", "IntSlider()")], saved=False)
        notebook["metadata"] = {"widgets": widgets}
        assert notebook_cells(notebook)[0]["out"] == [{"t": "text", "v": "IntSlider()"}]

    def test_the_page_data_holds_the_widget(self, tmp_path, shell):
        path = tmp_path / "w.ipynb"
        path.write_text(json.dumps(self._notebook([_view("a", "IntSlider(value=3)")])), encoding="utf-8", newline="\n")
        writer = ReactWriter({"records": []}, theme="pipeline")
        view = {"key": "p--notebook--w"}
        writer._notebook({"location": {"resolved_path": str(path)}}, view, tmp_path / "html", {})
        key, page = _loaded(tmp_path / "html" / "data" / "notebooks" / "p--notebook--w.js")
        assert key == "notebook:p--notebook--w" and page["cells"][0]["out"][0]["t"] == "widget"
        assert "a" in page["widgets"][0] and view["cell_count"] == 1

    def test_the_shell_draws_the_same_modules_the_writer_passes_on(self):
        source = (Path(__file__).parent.parent / "web" / "src" / "widgetModules.ts").read_text(encoding="utf-8")
        for module, major in react.BUILTIN_WIDGET_MODULES.items():
            assert f'"{module}": "{major}"' in source

    def test_a_model_is_drawn_only_by_the_view_ipywidgets_pairs_it_with(self):
        """Found by a review: the shell cleaned a value by its model's name, and a TextModel drawn by HTMLView went uncleaned."""
        for model, view in [("IntSliderModel", "IntSliderView"), ("HTMLModel", "HTMLView"), ("HTMLMathModel", "HTMLMathView"),
                            ("SliderStyleModel", "StyleView"), ("LayoutModel", "LayoutView"), ("BoundedIntTextModel", "IntTextView"),
                            ("FloatProgressModel", "ProgressView"), ("LinkModel", None), ("LinkModel", "")]:
            assert react.paired_view(model, view), (model, view)
        for model, view in [("TextModel", "HTMLView"), ("LabelModel", "HTMLMathView"), ("TextareaModel", "HTMLView"),
                            ("IntSliderModel", "StyleView"), ("BoundedIntTextModel", "HTMLView"), ("Text", "TextView"), (None, "HTMLView")]:
            assert not react.paired_view(model, view), (model, view)

    def test_the_shell_pairs_models_and_views_as_the_writer_does(self):
        source = (Path(__file__).parent.parent / "web" / "src" / "widgetSanitize.ts").read_text(encoding="utf-8")
        block = source[source.index("export const OTHER_VIEWS"):]
        block = block[: block.index("};")]
        assert dict(re.findall(r"(\w+): \"(\w+)\"", block)) == react.OTHER_WIDGET_VIEWS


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

    def test_the_writer_is_named_in_the_settings(self, pipeline_project):
        from chartbook.config import get_site_look

        _set_writer(pipeline_project, "react")
        assert get_site_look() == {"writer": "react", "theme": "mono", "accent_color": ""}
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
        assert shown["maintainer"] == "J. O'Neil"
        assert shown["contributors"] == ["A-B", "C_D"] and shown["os_compatibility"] == ["linux/mac"]
        # exact, HTML's own characters included: the shell sets this as text, never as HTML
        assert shown["description"] == "Fama-French & <b>bold</b>; 50% *not em*"

    def test_a_store_write_up_keeps_its_characters_as_references_and_never_as_html(self, tmp_path, shell):
        index = self._index()
        chart = next(r for r in index["records"] if r["kind"] == "Chart")
        chart["write_up"] = "The S&P 500, AT&T's \"rate\" <img src=x onerror=alert(1)>\n\n**A<b>B** and `a<b>&c`\n"
        ReactWriter(index, theme="catalog").write(tmp_path / "html", shell=shell)
        text = next(r for r in _site(tmp_path / "html")["records"] if r["kind"] == "Chart")["docs_text"]
        assert "S&#38;P 500&#44; AT&#38;T&#39;s" in text and "‹" not in text and "S and P" not in text
        # the only tags are the writer's own; a tag of the text is written as references
        prose = text.replace("`a<b>&c`", "")  # code is text already, and is left as written
        assert prose != text
        assert set(re.findall(r"<[^>]*>", prose)) <= {"<strong>", "</strong>", "<code>", "</code>", "<em>", "</em>", "<br>"}
        assert "<img" not in text and "onerror=" not in text

    def test_the_home_page_names_the_catalogs_own_maintainer(self, tmp_path, shell):
        for maintainer in ("The rates group", "", None):
            index = self._index()
            manifest = {"project": {"type": "catalog", "name": "C", **({} if maintainer is None else {"maintainer": maintainer})}}
            writer = ReactWriter(index, theme="catalog")
            writer.manifest = manifest
            writer.write(tmp_path / "html", shell=shell)
            assert _site(tmp_path / "html")["maintainer"] == (maintainer or "")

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

    def test_a_snapshot_with_no_index_says_why_to_the_shell(self, tmp_path, shell):
        """Found by a catalog hunt, 2026-12-05: the tab said such a snapshot was the first, for want of the reason."""
        from chartbook.snapshot import INDEX_NOT_RECORDED

        index = self._index()
        pipeline = next(r for r in index["records"] if r["kind"] == "Pipeline")
        pipeline["snapshots"][0]["no_index"] = INDEX_NOT_RECORDED
        chart = next(r for r in index["records"] if r["kind"] == "Chart")
        chart["snapshots"] = [{**chart["snapshots"][0], "no_index": INDEX_NOT_RECORDED},
                              {**chart["snapshots"][0], "name": "def5678-20251201T000000Z", "present": False, "no_index": 5}]
        ReactWriter(index, theme="catalog").write(tmp_path / "html", shell=shell)
        records = {r["kind"]: r for r in _site(tmp_path / "html")["records"]}
        assert records["Pipeline"]["snapshots"][0]["no_index"] == INDEX_NOT_RECORDED
        first, second = records["Chart"]["snapshots"]
        assert first["no_index"] == INDEX_NOT_RECORDED and first["present"] is True
        assert second["present"] is False and "no_index" not in second  # not text: left out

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
        chart.update({"frequency": {}, "tags": [1, "ok", None], "metrics": {"rmse": ["x"], "mae": 0.5, "n": float("nan")},
                      "date_range": {"first": 1}, "columns": {}, "row_count": "many",
                      "snapshots": [{"name": 1}, *chart["snapshots"]]})
        ReactWriter(index, theme="catalog").write(tmp_path / "html", shell=shell)
        record = next(r for r in _site(tmp_path / "html")["records"] if r["kind"] == "Chart")
        assert "frequency" not in record and record["tags"] == ["ok"]
        assert record["metrics"] == {"mae": 0.5, "n": "NaN"} and "date_range" not in record and record["columns"] == []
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
        (project / "notes" / "found.md").write_text("# Found\n", encoding="utf-8", newline="\n")
        with open(project / "chartbook.toml", "a", encoding="utf-8", newline="\n") as manifest:
            manifest.write('\n[notes.found]\npath = "notes/found.md"\n')
        (project / "site" / "method.md").write_text("# Method\n\n![](figs/s.png)\n", encoding="utf-8", newline="\n")
        (project / "README.md").write_text(
            "# T\n\n![a picture](figures/a.png)\n\n<img src=\"figures/b.png\" width=\"200\">\n\n"
            "[the method](site/method.md) and [a table](data/x.csv#top).\n\n"
            "[secret](.env) [outside](../elsewhere.png) [web](https://example.com/a.png) "
            "[missing](figures/none.png) [a note](notes/other.md) [found](./notes/found.md)\n",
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
        assert "https://example.com/a.png" not in links
        for words_alone in (".env", "../elsewhere.png", "figures/none.png", "notes/other.md"):  # where a link would fail
            assert links[words_alone] == "asset:"
        assert links["./notes/found.md"] == "asset:note/found"  # a declared note's file: its page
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

    def test_a_notebook_not_built_or_not_readable_has_no_data_file_and_says_which(self, tmp_path, shell):
        """The page asks for a data file only when ``cells`` is set; else it says why (it once waited forever on a 404)."""
        writer = ReactWriter({"records": []}, theme="pipeline")
        missing = {"key": "p--notebook--missing"}
        writer._notebook({"location": {"resolved_path": str(tmp_path / "none.ipynb")}}, missing, tmp_path / "html", {})
        assert "cells" not in missing and "unreadable" not in missing
        broken = tmp_path / "broken.ipynb"
        broken.write_text("not json", encoding="utf-8", newline="\n")
        unreadable = {"key": "p--notebook--broken"}
        writer._notebook({"location": {"resolved_path": str(broken)}}, unreadable, tmp_path / "html", {})
        assert unreadable.get("unreadable") is True and "cells" not in unreadable
        assert not (tmp_path / "html" / "data" / "notebooks").exists()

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
        assert "files written" in first
        read = []
        monkeypatch.setattr(react, "describe_frame", lambda *a, **k: read.append("frame") or {})
        monkeypatch.setattr(react, "figure_from_html", lambda *a, **k: read.append("chart"))
        before = {f: f.stat().st_mtime_ns for f in (project / "docs").rglob("*") if f.is_file()}
        second = self._build(project)
        assert read == []  # the dataframe and the chart are as they were: not read again
        written = [f for f in (project / "docs").rglob("*") if f.is_file() and f.stat().st_mtime_ns != before.get(f)]
        # site.js says when it was built; index.json and llms.txt are written by every build, as for Sphinx
        assert {f.name for f in written} <= {react.DATA_FILE, "index.json", "llms.txt", ".nojekyll"}
        assert re.search(r"^Site: (1 file written|nothing changed)\.$", second, re.M), second

    def test_a_site_says_beside_its_data_when_it_was_made(self, pipeline_project, shell, monkeypatch):
        """A page that is open reads this line as it moves to another page, and loads again where the site was built since."""
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        chart = sorted((project / "_output").rglob("*.html"))[0]
        _plotly_html(chart)
        monkeypatch.chdir(project)

        def stamp():
            said = (project / "docs" / react.STAMP_FILE).read_text(encoding="utf-8")
            site = _site(project / "docs")
            assert site["stamped"] is True
            assert said == f"window.__cb_built&&window.__cb_built({json.dumps(site['generated_at'])});\n"
            return site["generated_at"]

        self._build(project)
        first = stamp()
        # Nothing changed: the site is the one before, and says the time it said
        self._build(project)
        assert stamp() == first
        # A chart changed: the data and the line beside it say the one new time
        import time

        time.sleep(1.1)  # a site says when it was made to the second
        chart.write_text(go.Figure(go.Bar(x=["a", "b"], y=[1, 2], name="bars")).to_html(include_plotlyjs="cdn"), encoding="utf-8", newline="\n")
        self._build(project)
        assert stamp() != first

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
        from chartbook import incremental

        project = pipeline_project.resolve()
        _set_writer(project, "react")
        monkeypatch.chdir(project)
        self._build(project)
        stale = project / "docs" / "cb" / "dataframes" / "old.html"  # as if an earlier Sphinx build made it
        stale.parent.mkdir(parents=True)
        stale.write_text("<html></html>", encoding="utf-8", newline="\n")
        with (project / "docs" / incremental.SITE_LIST).open("a", encoding="utf-8") as listed:
            listed.write("cb/dataframes/old.html\n")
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

    def test_the_build_after_a_fresh_one_writes_nothing_that_did_not_change(self, pipeline_project, shell, monkeypatch):
        """Found on his catalog: after a fresh tree (another ChartBook) the next build wrote 4,869 of its 5,836 files.

        The fresh build compared by content and left the site's copies as
        they were, older than the tree's new files; the next compared by
        size and time and took them all for changed.
        """
        import re

        project = pipeline_project.resolve()
        _set_writer(project, "react")
        monkeypatch.chdir(project)
        self._build()
        (project / "_docs" / "react-build.json").write_text("{}", encoding="utf-8", newline="\n")  # as another ChartBook's
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f", "--incremental"])
        assert result.exit_code == 0, result.output
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f", "--incremental"])
        assert result.exit_code == 0, result.output
        assert re.search(r"^Site: (1 file written|nothing changed)", result.output, re.M), result.output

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
    """The logo and favicon of [project], and the settings' accent colour, in the React site (0.6.1)."""

    SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'

    def test_a_pipelines_logo_favicon_and_accent_colour_are_the_sites(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        (project / "brand").mkdir()
        (project / "brand" / "mark.svg").write_bytes(self.SVG)
        (project / "brand" / "icon.png").write_bytes(b"\x89PNG icon")
        _set_project(project, 'logo = "./brand/mark.svg"\nfavicon = "./brand/icon.png"')
        use_site(writer="react", accent_color="#1F6FEB")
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
        # nor is the larger one ChartBook shipped through 0.8.0, which docs_src/_static still holds
        former = Path(__file__).parents[1] / "docs_src" / "_static" / "logo.png"
        (project / "docs_src" / "logo.png").write_bytes(former.read_bytes())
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

    @pytest.mark.parametrize("value", ["1f6feb", "#1f6fe", "#12345678", "blue", "#ggg", "rgb(0 0 0)"])
    def test_an_accent_colour_is_a_css_hex_colour(self, value):
        from chartbook.config import get_site_look

        use_site(accent_color=value)
        with pytest.raises(ValueError, match=r"CHARTBOOK_SITE_ACCENT_COLOR=.* is not a colour ChartBook reads. Write a CSS hex colour, #rgb or #rrggbb"):
            get_site_look()

    @pytest.mark.parametrize("value", ["#abc", "#ABCDEF", "#1f6feb"])
    def test_a_hex_colour_is_read(self, value):
        from chartbook.config import get_site_look

        use_site(accent_color=value)
        assert get_site_look()["accent_color"] == value

    def test_a_catalog_has_its_own_logo_not_its_pipelines_and_the_settings_accent(self, catalog_project, shell, monkeypatch):
        import tomli
        import tomli_w

        catalog = catalog_project.resolve()
        _set_writer(catalog, "react")
        (catalog / "catalog-logo.png").write_bytes(b"\x89PNG catalog")
        member = catalog / "pipelines" / "pipeline_a"
        (member / "member-logo.png").write_bytes(b"\x89PNG member")
        _set_project(member, 'logo = "./member-logo.png"')
        path = catalog / ("catalog.toml" if (catalog / "catalog.toml").is_file() else "chartbook.toml")
        manifest = tomli.loads(path.read_text(encoding="utf-8"))
        manifest["project"].update(logo="./catalog-logo.png")
        use_site(writer="react", accent_color="#00aa55")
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


@pytest.mark.parametrize("dated", [True, False])
@pytest.mark.parametrize("firms", [1, 5])
def test_a_small_dataframe_is_read_once_and_described_as_a_large_one_is(tmp_path, monkeypatch, dated, firms):
    """Each of a dozen questions was asked of the file by an engine that takes 5 ms to start: a site of 120 dataframes took 2.4 times as long as with 0.8.0."""
    import datetime as dt

    import polars as pl

    from chartbook.writers import react

    path = tmp_path / "x.parquet"
    days = [dt.date(2026, 1, 1) + dt.timedelta(days=i // firms) for i in range(200)]
    pl.DataFrame({"date": days, "firm": [f"F{i % firms}" for i in range(200)], **{f"c{j}": [None if i % 7 == j else i * j / 3 for i in range(200)] for j in range(6)}}).write_parquet(path)
    asked, collect = [], pl.LazyFrame.collect
    monkeypatch.setattr(pl.LazyFrame, "collect", lambda self, *a, **k: (asked.append(k.get("engine")), collect(self, *a, **k))[1])
    small = describe_frame(path, "date" if dated else None)
    assert "streaming" not in asked, asked
    asked.clear()
    monkeypatch.setattr(react, "SMALL_FRAME", 0)
    assert describe_frame(path, "date" if dated else None) == small
    assert "streaming" in asked or not dated, "what may be large is never held whole"
