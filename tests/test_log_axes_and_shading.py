"""Tests for ``y_scale = "log"`` (strict positivity) and explicit interval ``shade = [...]``."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from chartbook import manifest as manifest_mod
from chartbook import shown, textcharts
from chartbook.writers import react


def _mk(name: str, entry: dict, df: pl.DataFrame, meta: dict, *, shade_frames: dict | None = None) -> dict:
    raw = {"charts": {name: dict(entry)}}
    textcharts.expand(raw)
    return textcharts.make_figure(name, raw["charts"][name], df, meta, shade_frames=shade_frames)


class TestLogScale:
    def test_log_axis_html_pdf_points_and_thumbnail(self):
        df = pl.DataFrame({
            "date": [date(2020, 1, 1), date(2021, 1, 1), date(2022, 1, 1), date(2023, 1, 1)],
            "gdp": [10.0, 25.0, 100.0, 400.0],
        })
        meta = {"date_col": "date", "series": {"gdp": {"name": "Real GDP", "unit": "USD:B"}}}
        fig = _mk("gdp", {"name": "Real GDP", "data": "dataframe/macro", "y": ["gdp"], "y_scale": "log"}, df, meta)
        assert fig["layout"]["yaxis"]["type"] == "log"
        assert fig["layout"]["yaxis"]["tickmode"] == "array"
        assert fig["layout"]["yaxis"]["range"] == pytest.approx([math.log10(10), math.log10(500)])
        assert fig["layout"]["shapes"][0]["name"] == "top"
        # Points stay in original linear data values
        pts = textcharts.points(fig)
        assert pts["gdp"].values["2022-01-01"] == 100.0
        assert pts["gdp"].unit == "USD:B"
        # Deterministic PDF renders cleanly
        pdf1 = textcharts.pdf_of(fig)
        pdf2 = textcharts.pdf_of(fig)
        assert pdf1.startswith(b"%PDF") and pdf1 == pdf2
        # React card thumbnail uses log10 scaling
        thumb = react.thumbnail(fig)
        assert thumb is not None and len(thumb) == 1
        ys = [pt[1] for pt in thumb[0]["pts"]]
        # log10(100) is ~0.625 of [log10(10), log10(400)], whereas linear 100 would be ~0.23
        assert ys[2] > 0.55

    @pytest.mark.parametrize("bad_val", [0.0, -5.0])
    def test_log_axis_strictly_refuses_non_positive_values(self, bad_val):
        df = pl.DataFrame({
            "date": [date(2020, 1, 1), date(2021, 1, 1), date(2022, 1, 1)],
            "val": [10.0, bad_val, 50.0],
        })
        with pytest.raises(textcharts.TextChartError, match="positive values alone"):
            _mk("c", {"data": "dataframe/d", "y": ["val"], "y_scale": "log"}, df, {"date_col": "date"})

    def test_log_axis_refused_with_bars_or_y2_or_invalid_value(self):
        for bad, match in [
            ({"data": "dataframe/d", "y": ["a"], "type": "bar", "y_scale": "log"}, "bar"),
            ({"data": "dataframe/d", "y": ["a"], "y2": ["b"], "y_scale": "log"}, "y2"),
            ({"data": "dataframe/d", "y": ["a"], "y_scale": "sqrt"}, "neither"),
        ]:
            raw = {"charts": {"c": dict(bad)}}
            textcharts.expand(raw)
            with pytest.raises(textcharts.TextChartError, match=match):
                textcharts.read_spec("c", raw["charts"]["c"])

    def test_log_axis_shown_by_limits_and_address(self):
        df = pl.DataFrame({
            "date": [date(2020, m, 1) for m in range(1, 13)],
            "val": [10.0, 15.0, 20.0, 30.0, 50.0, 80.0, 120.0, 180.0, 250.0, 300.0, 350.0, 400.0],
        })
        fig = _mk("c", {"data": "dataframe/d", "y": ["val"], "y_scale": "log"}, df, {"date_col": "date"})
        r = shown.ranges(fig, {"x_range": "2020-02..2020-08"})
        assert "yticks" in r and len(r["yticks"]) >= 3
        with pytest.raises(shown.ShownError, match="zero or below"):
            shown.ranges(fig, {"y_range": "0..200"})
        lim = shown.limited(fig, {"x_range": "2020-02..2020-08"})
        assert textcharts.pdf_of(lim).startswith(b"%PDF")
        addr = shown.in_address(r)
        assert "yaxis.tickvals" in addr
        assert "tickvals" in textcharts._AXES_ASKED


class TestIntervalShade:
    def test_bare_string_shade_refused_with_guidance(self):
        raw = {"charts": {"c": {"data": "dataframe/d", "y": ["a"], "shade": "usrec"}}}
        textcharts.expand(raw)
        with pytest.raises(textcharts.TextChartError, match="explicit intervals"):
            textcharts.read_spec("c", raw["charts"]["c"])

    def test_more_than_two_shade_entries_refused(self):
        raw = {"charts": {"c": {"data": "dataframe/d", "y": ["a"], "shade": [{"x": ["2020-01", "2020-02"]}, {"x": ["2020-03", "2020-04"]}, {"y": [1, 2]}]}}}
        textcharts.expand(raw)
        with pytest.raises(textcharts.TextChartError, match="at most 2"):
            textcharts.read_spec("c", raw["charts"]["c"])

    def test_inline_x_and_y_bands_on_dates_and_log(self):
        df = pl.DataFrame({
            "date": [date(2020, m, 1) for m in range(1, 13)],
            "val": [10.0, 12.0, 15.0, 20.0, 25.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0],
        })
        fig = _mk(
            "c",
            {
                "data": "dataframe/d",
                "y": ["val"],
                "y_scale": "log",
                "shade": [
                    {"label": "Recession", "x": [["2019-01", "2019-06"], ["2020-02", "2020-04"]]},
                    {"label": "Target band", "y": [20, 50]},
                ],
            },
            df,
            {"date_col": "date"},
        )
        shapes = fig["layout"]["shapes"]
        assert shapes[0]["name"] == "top" and shapes[0]["type"] == "line"
        rects = [s for s in shapes if s.get("type") == "rect" and s.get("visible") is not False]
        assert len(rects) == 2
        # 2019 band is outside [2020-01-01, 2020-12-01] and dropped; 2020 band keeps showlegend=True
        assert rects[0]["xref"] == "x" and rects[0]["x0"] == "2020-02-01" and rects[0]["x1"] == "2020-04-30"
        assert rects[0]["showlegend"] is True and rects[0]["meta"]["shade"] == 0
        # Horizontal y band has distinct warm color and showlegend=True
        assert rects[1]["yref"] == "y" and rects[1]["y0"] == 20 and rects[1]["y1"] == 50
        assert rects[1]["showlegend"] is True and rects[1]["meta"]["shade"] == 1
        assert rects[0]["fillcolor"] != rects[1]["fillcolor"]
        # Single-line chart with labeled shade shows legend
        assert fig["layout"]["showlegend"] is True
        assert textcharts.pdf_of(fig).startswith(b"%PDF")

    def test_inline_y_band_on_log_refuses_non_positive_and_works_on_category_bars(self):
        raw = {"charts": {"c": {"data": "dataframe/d", "y": ["a"], "y_scale": "log", "shade": [{"y": [0, 10]}]}}}
        textcharts.expand(raw)
        with pytest.raises(textcharts.TextChartError, match="zero or below"):
            textcharts.read_spec("c", raw["charts"]["c"])

        df = pl.DataFrame({"sector": ["Banks", "Funds", "Ins"], "v": [10.0, 25.0, 15.0]})
        # Vertical x band refused on categorical bar chart
        with pytest.raises(textcharts.TextChartError, match="names along its x-axis"):
            _mk("c", {"data": "dataframe/d", "x": "sector", "y": ["v"], "type": "bar", "shade": [{"x": [0, 1]}]}, df, {})
        # Horizontal y band works on categorical bar chart
        fig = _mk("c", {"data": "dataframe/d", "x": "sector", "y": ["v"], "type": "bar", "shade": [{"label": "Range", "y": [10, 20]}]}, df, {})
        rects = [s for s in fig["layout"]["shapes"] if s.get("type") == "rect"]
        assert len(rects) == 1 and rects[0]["y0"] == 10 and rects[0]["y1"] == 20
        assert textcharts.pdf_of(fig).startswith(b"%PDF")

    def test_open_ended_numeric_and_date_bands(self):
        df_num = pl.DataFrame({"epoch": [1, 2, 3, 4, 5], "loss": [1.0, 0.8, 0.6, 0.5, 0.4]})
        fig = _mk("c", {"data": "dataframe/d", "x": "epoch", "y": ["loss"], "shade": [{"label": "Fine-tune", "x": [3, ""]}]}, df_num, {})
        rects = [s for s in fig["layout"]["shapes"] if s.get("type") == "rect"]
        assert len(rects) == 1 and rects[0]["x0"] == 3 and rects[0]["x1"] == 5

        # Open-ended intervals whose finite bound lies outside or on the edge of the data are not seen (no error)
        fig_out_num = _mk("c", {"data": "dataframe/d", "x": "epoch", "y": ["loss"], "shade": [{"label": "Later", "x": [10, ""]}]}, df_num, {})
        assert [s for s in fig_out_num["layout"]["shapes"] if s.get("type") == "rect" and s.get("visible") is not False] == []
        assert fig_out_num["layout"]["showlegend"] is False

        df_dt = pl.DataFrame({"date": [date(2020, 1, 1), date(2020, 12, 1)], "v": [1.0, 2.0]})
        for span in (["2021-01", ""], ["", "2019-12"], ["2020-12-01", ""], ["", "2020-01-01"]):
            fig_out = _mk("c", {"data": "dataframe/d", "y": ["v"], "shade": [{"label": "Out", "x": span}]}, df_dt, {"date_col": "date"})
            assert [s for s in fig_out["layout"]["shapes"] if s.get("type") == "rect" and s.get("visible") is not False] == []
            assert fig_out["layout"]["showlegend"] is False

    def test_periodic_bar_chart_clipping_keeps_full_first_and_last_month(self):
        df = pl.DataFrame({
            "date": [date(2020, 1, 1), date(2020, 2, 1), date(2020, 3, 1), date(2020, 4, 1)],
            "v": [1.0, 2.0, 3.0, 4.0],
        })
        fig = _mk("c", {"data": "dataframe/d", "y": ["v"], "type": "bar", "shade": [{"label": "All", "x": ["2019-01-01", "2021-01-01"]}]}, df, {"date_col": "date"})
        rects = [s for s in fig["layout"]["shapes"] if s.get("type") == "rect"]
        # Clipped to [2020-01-01, 2020-05-01] (full Jan through end of Apr, not cut off at Apr 1!)
        assert rects[0]["x0"] == "2020-01-01" and rects[0]["x1"] == "2020-05-01"
        assert textcharts.pdf_of(fig).startswith(b"%PDF")

    def test_data_backed_interval_dataframe_ongoing_null_sources_and_errors(self, tmp_path: Path):
        data_dir = tmp_path / "_data"
        data_dir.mkdir()
        pl.DataFrame({
            "date": [date(2020, m, 1) for m in range(1, 13)],
            "unrate": [3.5, 3.5, 4.4, 14.7, 13.2, 11.0, 10.2, 8.4, 7.9, 6.9, 6.7, 6.7],
        }).write_parquet(data_dir / "macro.parquet")
        pl.DataFrame({
            "peak": [date(2007, 12, 1), date(2020, 2, 1), date(2020, 10, 1)],
            "trough": [date(2009, 6, 30), date(2020, 4, 30), None],  # ongoing!
        }).write_parquet(data_dir / "nber.parquet")
        (tmp_path / "chartbook.toml").write_text(
            """
[project]
id = "acme/macro"
name = "Macro"
sources_last = "Authors' analysis"

[dataframes.macro]
path = "./_data/macro.parquet"
date_col = "date"
sources = ["BLS"]
series.unrate = { name = "Unemployment", unit = "pct" }

[dataframes.nber]
path = "./_data/nber.parquet"
sources = ["NBER"]

[charts.u]
name = "Unemployment rate"
data = "dataframe/macro"
y = ["unrate"]
shade = [
  { label = "NBER recessions", data = "dataframe/nber", start = "peak", end = "trough" },
]
""".strip()
            + "\n",
            encoding="utf-8",
        )
        m = manifest_mod.load_manifest(tmp_path)
        assert "dataframe/nber" in m["charts"]["u"]["depends_on"]
        from chartbook.sourcing import sources_line

        assert "NBER" in (sources_line("chart", "u", m, tmp_path) or "")
        assert "BLS" in (sources_line("chart", "u", m, tmp_path) or "")

        drawn = textcharts.draw(tmp_path, manifest=m)
        assert len(drawn) == 1
        fig = textcharts.figure_from_html(drawn[0].html.read_text(encoding="utf-8"))
        assert fig is not None
        rects = [s for s in fig["layout"]["shapes"] if s.get("type") == "rect"]
        assert len(rects) == 2  # 2007-2009 dropped; 2020-02..04 and ongoing 2020-10..2020-12 kept
        assert rects[0]["x0"] == "2020-02-01" and rects[0]["x1"] == "2020-04-30" and rects[0]["showlegend"] is True
        assert rects[1]["x0"] == "2020-10-01" and rects[1]["x1"] == "2020-12-01" and rects[1]["showlegend"] is False

        # Editing only the label of a data-backed shade reports a config change, not a data change
        toml_path = tmp_path / "chartbook.toml"
        toml_path.write_text(toml_path.read_text(encoding="utf-8").replace("NBER recessions", "US recessions"), encoding="utf-8")
        m_label = manifest_mod.load_manifest(tmp_path)
        assert textcharts.not_as_drawn(tmp_path, m_label) == {"u": "what chartbook.toml says of it has changed since it was drawn."}
        textcharts.draw(tmp_path, manifest=m_label)

        # Updating the recession table triggers not_as_drawn with "its data have changed"
        pl.DataFrame({"peak": [date(2020, 2, 1)], "trough": [date(2020, 5, 31)]}).write_parquet(data_dir / "nber.parquet")
        stale = textcharts.not_as_drawn(tmp_path, m_label)
        assert stale == {"u": "its data have changed since it was drawn."}

        # Missing shade parquet names dataframe/nber (not dataframe/macro!)
        (data_dir / "nber.parquet").unlink()
        with pytest.raises(textcharts.DataNotThereError, match="dataframe/nber"):
            textcharts.draw(tmp_path, manifest=m)

    def test_data_backed_shade_errors_on_null_start_or_inverted_or_undeclared(self, tmp_path: Path):
        df = pl.DataFrame({"date": [date(2020, 1, 1), date(2020, 6, 1)], "v": [1.0, 2.0]})
        # Single ongoing recession where end column has dtype Null works cleanly
        ongoing_only = pl.DataFrame({"peak": [date(2020, 2, 1)], "trough": [None]})
        fig_on = _mk("c", {"data": "dataframe/d", "y": ["v"], "shade": [{"label": "Ongoing", "data": "dataframe/r", "start": "peak", "end": "trough"}]}, df, {"date_col": "date"}, shade_frames={"dataframe/r": (ongoing_only, {})})
        rects_on = [s for s in fig_on["layout"]["shapes"] if s.get("type") == "rect"]
        assert len(rects_on) == 1 and rects_on[0]["x0"] == "2020-02-01" and rects_on[0]["x1"] == "2020-06-01"
        bad_null = pl.DataFrame({"peak": [None], "trough": [date(2020, 3, 1)]})
        with pytest.raises(textcharts.TextChartError, match="null"):
            _mk("c", {"data": "dataframe/d", "y": ["v"], "shade": [{"data": "dataframe/r", "start": "peak", "end": "trough"}]}, df, {"date_col": "date"}, shade_frames={"dataframe/r": (bad_null, {})})
        bad_inv = pl.DataFrame({"peak": [date(2020, 5, 1)], "trough": [date(2020, 2, 1)]})
        with pytest.raises(textcharts.TextChartError, match="after end"):
            _mk("c", {"data": "dataframe/d", "y": ["v"], "shade": [{"data": "dataframe/r", "start": "peak", "end": "trough"}]}, df, {"date_col": "date"}, shade_frames={"dataframe/r": (bad_inv, {})})

        # Undeclared local shade dataframe is attributed to `shade` (not `depends_on`)
        (tmp_path / "_data").mkdir()
        df.write_parquet(tmp_path / "_data/d.parquet")
        (tmp_path / "chartbook.toml").write_text(
            """
[project]
id = "acme/p"
name = "P"

[dataframes.d]
path = "./_data/d.parquet"
date_col = "date"

[charts.c]
name = "C"
data = "dataframe/d"
y = ["v"]
shade = [{ data = "dataframe/missing_rec", start = "peak", end = "trough" }]
""".strip()
            + "\n",
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="shade names 'dataframe/missing_rec'"):
            manifest_mod.load_manifest(tmp_path)

    def test_date_shade_over_datetime_chart(self):
        df = pl.DataFrame({
            "ts": [datetime(2020, 2, 1, 9, 30), datetime(2020, 2, 2, 15, 0), datetime(2020, 2, 5, 16, 0)],
            "v": [1.0, 2.0, 3.0],
        })
        rec = pl.DataFrame({"s": [date(2020, 2, 2)], "e": [date(2020, 2, 3)]})
        fig = _mk("c", {"data": "dataframe/d", "y": ["v"], "shade": [{"label": "Event", "data": "dataframe/r", "start": "s", "end": "e"}]}, df, {"date_col": "ts"}, shade_frames={"dataframe/r": (rec, {})})
        rects = [s for s in fig["layout"]["shapes"] if s.get("type") == "rect"]
        assert len(rects) == 1 and rects[0]["x0"].startswith("2020-02-02T00:00:00") and rects[0]["x1"].startswith("2020-02-03T23:59:59")

    def test_shown_limited_clips_shades_and_suppresses_ghost_legend(self, tmp_path: Path):
        df = pl.DataFrame({
            "date": [date(2020, m, 1) for m in range(1, 13)],
            "v": [float(m) for m in range(1, 13)],
        })
        fig = _mk(
            "c",
            {
                "data": "dataframe/d",
                "y": ["v"],
                "shade": [{"label": "Recession", "x": ["2020-02", "2020-04"]}],
            },
            df,
            {"date_col": "date"},
        )
        assert fig["layout"]["showlegend"] is True
        # Zoom to second half of 2020 — recession is completely outside!
        lim = shown.limited(fig, {"x_range": "2020-07..2020-12"})
        rects = [s for s in lim["layout"]["shapes"] if s.get("type") == "rect"]
        assert rects == []
        assert lim["layout"]["showlegend"] is False
        assert textcharts.pdf_of(lim).startswith(b"%PDF")

        # Zoom overlapping the recession keeps it clipped and keeps legend
        lim2 = shown.limited(fig, {"x_range": "2020-03..2020-08"})
        rects2 = [s for s in lim2["layout"]["shapes"] if s.get("type") == "rect"]
        assert len(rects2) == 1 and rects2[0]["x0"] == "2020-03-01" and rects2[0]["x1"] == "2020-04-30"
        assert rects2[0]["showlegend"] is True and lim2["layout"]["showlegend"] is True

        # Sphinx iframe in_address() clips rects and hides ghost legends too, using keys accepted by _AXES_ASKED
        import json
        import re
        from urllib.parse import unquote

        from chartbook.sitefiles import plotly_html

        page = tmp_path / "yields.html"
        page.write_text(plotly_html(fig, "chartbook-c") + textcharts._AXES_ASKED.replace("ELEMENT", "chartbook-c"), encoding="utf-8")
        axes_out = shown.ranges(fig, {"x_range": "2020-07..2020-12"})
        asked_out = json.loads(unquote(shown.in_address(axes_out, page=page)).partition("=")[2])
        assert asked_out["showlegend"] is False
        assert any(k.endswith(".visible") and asked_out[k] is False for k in asked_out if k.startswith("shapes["))
        assert any(k.endswith(".showlegend") and asked_out[k] is False for k in asked_out if k.startswith("shapes["))
        allowlist = re.compile(r"^(xaxis|yaxis2?)\.(range|nticks|tickvals|zeroline)$|^shapes\[[0-9]+\]\.(x0|x1|y0|y1|visible|showlegend)$|^showlegend$|^margin\.t$")
        assert all(allowlist.fullmatch(k) for k in asked_out)
        assert asked_out["margin.t"] == fig["layout"]["margin"]["t"] - 30

        axes_in = shown.ranges(fig, {"x_range": "2020-03..2020-08"})
        asked_in = json.loads(unquote(shown.in_address(axes_in, figure=fig)).partition("=")[2])
        assert "showlegend" not in asked_in  # unchanged (still True)
        assert any(k.endswith(".x0") and asked_in[k] == "2020-03-01" for k in asked_in)
        assert all(allowlist.fullmatch(k) for k in asked_in)


def test_horizontal_shade_expands_to_raw_y_when_shown_by_widens_y_range():
    df = pl.DataFrame({"date": [date(2020, 1, 1), date(2020, 6, 1)], "y": [2.1, 2.8]})
    fig = _mk(
        "rate",
        {"data": "dataframe/rates", "y": ["y"], "shade": [{"label": "Target", "y": [1.5, 2.5]}]},
        df,
        {"date_col": "date"},
    )
    raw_rect = next(s for s in fig["layout"]["shapes"] if s.get("type") == "rect")
    assert raw_rect["meta"]["raw_y"] == [1.5, 2.5]
    # Widening y_range restores the full 1.5..2.5 band instead of stopping at the auto-range clip
    widened = shown.limited(fig, {"y_range": "0..4"})
    w_rect = next(s for s in widened["layout"]["shapes"] if s.get("type") == "rect")
    assert (w_rect["y0"], w_rect["y1"]) == (1.5, 2.5)


@pytest.mark.parametrize(
    ("band", "whole", "widened"),
    [
        (["2020-03", "2021-06"], [("2020-03-01", "2020-06-01")], ("2020-03-01", "2021-06-30")),
        (["2020-03", ""], [("2020-03-01", "2020-06-01")], ("2020-03-01", "2021-12-31")),
        (["", "2020-03"], [("2020-01-01", "2020-03-31")], ("2019-01-01", "2020-03-31")),
        (["2020-09", "2021-06"], [], ("2020-09-01", "2021-06-30")),
        (["2020-09", ""], [], ("2020-09-01", "2021-12-31")),
    ],
)
def test_a_vertical_band_goes_on_past_the_data_where_a_claim_does(band, whole, widened):
    """It stopped at the last point of the data, where a band of values did not; and one of a forecast, all of it later, was not there."""
    frame = pl.DataFrame({"date": [date(2020, 1, 1), date(2020, 6, 1)], "y": [2.0, 3.0]})
    figure = _mk("c", {"data": "dataframe/d", "y": ["y"], "shade": [{"label": "B", "x": band}]}, frame, {"date_col": "date"})

    def seen(of: dict) -> list:
        return [one for one in of["layout"]["shapes"] if one.get("type") == "rect" and one.get("visible") is not False]

    assert [(one["x0"], one["x1"]) for one in seen(figure)] == whole and figure["layout"]["showlegend"] is bool(whole)
    (rect,) = seen(shown.limited(figure, {"x_range": "2019-01..2021-12"}))
    assert (rect["x0"], rect["x1"], rect["showlegend"]) == (*widened, True)
    (rect,) = seen(shown.limited(figure, {"x_range": "2020-02..2021-12"}))
    assert (rect["x0"], rect["x1"]) == (max(widened[0], "2020-02-01"), widened[1])


def test_an_interval_dataframe_goes_on_past_the_data_where_a_claim_does():
    frame = pl.DataFrame({"date": [date(2020, 1, 1), date(2020, 6, 1)], "y": [2.0, 3.0]})
    frames = {"dataframe/nber": (pl.DataFrame({"s": [date(2020, 3, 1)], "e": [date(2020, 9, 1)]}), {})}
    html, pdf = textcharts.paths_of("c")
    entry = {"data": "dataframe/d", "y": ["y"], "shade": [{"label": "B", "data": "dataframe/nber", "start": "s", "end": "e"}], "path": html, "preview_path": pdf}
    figure = textcharts.make_figure("c", entry, frame, {"date_col": "date"}, shade_frames=frames)
    rect = next(one for one in shown.limited(figure, {"x_range": "2020-01..2021-12"})["layout"]["shapes"] if one.get("type") == "rect")
    assert (rect["x0"], rect["x1"]) == ("2020-03-01", "2020-09-01")


@pytest.mark.parametrize("kind", [pl.Date, pl.Datetime("ns"), pl.Datetime("us")])
def test_the_last_day_of_a_band_is_meant_whole_however_the_table_has_it(kind):
    """pandas has no days, and writes one as its midnight: of a chart with times, the last day was left out."""
    frame = pl.DataFrame({"at": [datetime(2020, 1, 1) + timedelta(hours=6 * at) for at in range(40)], "y": [1.0] * 40})
    frames = {"dataframe/w": (pl.DataFrame({"s": [date(2020, 1, 2), date(2020, 1, 5)], "e": [date(2020, 1, 3), None]}).with_columns(pl.all().cast(kind)), {})}
    html, pdf = textcharts.paths_of("c")
    entry = {"data": "dataframe/d", "y": ["y"], "shade": [{"data": "dataframe/w", "start": "s", "end": "e"}], "path": html, "preview_path": pdf}
    figure = textcharts.make_figure("c", entry, frame, {"date_col": "at"}, shade_frames=frames)
    first, last = (one for one in figure["layout"]["shapes"] if one.get("type") == "rect")
    assert (first["x0"], first["x1"]) == ("2020-01-02T00:00:00", "2020-01-03T23:59:59.999999")
    assert (last["x0"], last["x1"]) == ("2020-01-05T00:00:00", "2020-01-10T18:00:00")


@pytest.mark.parametrize(("x", "limits"), [([date(2020, 1, 1), date(2020, 6, 1)], ("2020-06-01..", "..2020-01-01", "2020-06..")), ([1, 2], ("2..", "..1"))])
def test_an_axis_without_width_is_refused(x, limits):
    """A claim that shows a chart since its last point had an axis from that day to that day."""
    figure = _mk("c", {"data": "dataframe/d", "x": "k", "y": ["y"]}, pl.DataFrame({"k": x, "y": [2.0, 3.0]}), {})
    for one in limits:
        with pytest.raises(shown.ShownError, match="leaves the axis no width.*Say both ends"):
            shown.ranges(figure, {"x_range": one})
    bars = _mk("c", {"data": "dataframe/d", "x": "k", "y": ["y"], "type": "bar"}, pl.DataFrame({"k": x, "y": [2.0, 3.0]}), {})
    start, stop = shown.ranges(bars, {"x_range": limits[0]})["xaxis"]
    assert start < stop  # a bar is as wide as itself


def test_react_thumbnail_handles_horizontal_script_bar_and_dual_axis_on_log_figure():
    from chartbook.writers import react as react_writer

    # Horizontal script bar chart with log yaxis must not crash thumbnail()
    hbar_fig = {
        "data": [{"type": "bar", "orientation": "h", "x": [10, 20], "y": ["Alpha", "Beta"]}],
        "layout": {"yaxis": {"type": "log"}},
    }
    thumb = react_writer.thumbnail(hbar_fig)
    assert thumb is None or isinstance(thumb, list)

    # Dual-axis script chart where y2 has <= 0 values on a log left axis must not crash thumbnail()
    dual_fig = {
        "data": [
            {"type": "scatter", "x": [1, 2, 3], "y": [10, 100, 1000]},
            {"type": "scatter", "yaxis": "y2", "x": [1, 2, 3], "y": [-5, 0, 5]},
        ],
        "layout": {"yaxis": {"type": "log", "range": [1, 3]}},
    }
    thumb2 = react_writer.thumbnail(dual_fig)
    assert isinstance(thumb2, list) and len(thumb2) >= 1


def test_expand_strips_shade_data_whitespace_and_vertical_log_empty_fallback():
    raw = {
        "charts": {
            "c": {
                "name": "C",
                "data": "  dataframe/rates  ",
                "y": ["v"],
                "shade": [{"label": "R", "data": "  dataframe/rec  ", "start": "s", "end": "e"}],
            }
        }
    }
    textcharts.expand(raw)
    assert raw["charts"]["c"]["depends_on"] == ["dataframe/rates", "dataframe/rec"]
    assert shown._vertical("y_range", "0.5..", [], bars=False, log=True) == [0.5, 1.0]


def test_horizontal_shade_completely_outside_auto_range_appears_on_shown_by_widening():
    import json
    from urllib.parse import unquote

    df = pl.DataFrame({"date": [date(2020, 1, 1), date(2020, 3, 1), date(2020, 6, 1)], "y": [3.2, 3.6, 4.1]})
    fig = _mk(
        "rate",
        {"data": "dataframe/rates", "y": ["y"], "shade": [{"label": "Target", "y": [1.5, 2.5]}]},
        df,
        {"date_col": "date"},
    )
    # Whole chart hides the off-range band and keeps showlegend False; PDF renders cleanly without it
    raw_rect = next(s for s in fig["layout"]["shapes"] if s.get("type") == "rect")
    assert raw_rect["visible"] is False and raw_rect["showlegend"] is False
    assert fig["layout"]["showlegend"] is False
    assert textcharts.pdf_of(fig).startswith(b"%PDF")

    # Widening y_range via shown_by unhides the band and enables its legend in limited(), PDF, and Sphinx in_address()
    widened = shown.limited(fig, {"y_range": "0..5"})
    w_rect = next(s for s in widened["layout"]["shapes"] if s.get("type") == "rect")
    assert w_rect["visible"] is True and w_rect["showlegend"] is True
    assert (w_rect["y0"], w_rect["y1"]) == (1.5, 2.5)
    assert widened["layout"]["showlegend"] is True
    assert textcharts.pdf_of(widened).startswith(b"%PDF")

    axes = shown.ranges(fig, {"y_range": "0..5"})
    asked = json.loads(unquote(shown.in_address(axes, figure=fig)).partition("=")[2])
    assert asked["showlegend"] is True
    assert asked["margin.t"] == fig["layout"]["margin"]["t"] + 30
    assert any(k.endswith(".visible") and asked[k] is True for k in asked if k.startswith("shapes["))
    assert any(k.endswith(".showlegend") and asked[k] is True for k in asked if k.startswith("shapes["))

    # Zooming ONLY x_range keeps the off-auto-range horizontal band hidden (never unhides it!)
    x_only = shown.limited(fig, {"x_range": "2020-02..2020-05"})
    assert [s for s in x_only["layout"]["shapes"] if s.get("type") == "rect"] == []
    assert x_only["layout"]["showlegend"] is False
    # Defensive: _clip_indexed_rects never unhides a visible=False rect when y_ends is None
    assert shown._clip_indexed_rects(fig["layout"]["shapes"], ["2020-02-01", "2020-05-01"], None, "date") == {}


def test_says_detects_edit_to_clipped_horizontal_shade_raw_y():
    df = pl.DataFrame({"date": [date(2020, 1, 1), date(2020, 3, 1), date(2020, 6, 1)], "y": [3.2, 3.6, 4.1]})
    fig_a = _mk("rate", {"data": "dataframe/rates", "y": ["y"], "shade": [{"label": "Band", "y": [1.0, 5.0]}]}, df, {"date_col": "date"})
    fig_b = _mk("rate", {"data": "dataframe/rates", "y": ["y"], "shade": [{"label": "Band", "y": [1.5, 4.8]}]}, df, {"date_col": "date"})
    # Even though both clip to the same whole-chart auto-range, _says() sees the raw_y change in slot 1 (config)
    assert textcharts._says(fig_a)[0] == textcharts._says(fig_b)[0]
    assert textcharts._says(fig_a)[1] != textcharts._says(fig_b)[1]


def test_whitespace_in_data_and_shade_data_reports_right_field_and_strips_drawn_from(tmp_path: Path):
    from chartbook import hashing

    (tmp_path / "chartbook.toml").write_text(
        """
[project]
id = "acme/ws"
name = "WS"

[dataframes.present]
path = "./_data/p.parquet"

[charts.bad_data]
name = "Bad"
data = "  dataframe/missing_df  "
y = ["v"]
""".strip()
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="data names 'dataframe/missing_df'"):
        manifest_mod.load_manifest(tmp_path)

    (tmp_path / "chartbook.toml").write_text(
        """
[project]
id = "acme/ws"
name = "WS"

[dataframes.present]
path = "./_data/p.parquet"

[charts.bad_shade]
name = "Bad"
data = "dataframe/present"
y = ["v"]
shade = [{ label = "S", data = "  dataframe/missing_s  ", start = "a", end = "b" }]
""".strip()
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="shade names 'dataframe/missing_s'"):
        manifest_mod.load_manifest(tmp_path)

    spec = hashing.asset_spec_dict("chart", {"name": "C", "data": "  dataframe/present  ", "y": ["v"]}, tmp_path, name="c")
    assert spec["drawn_from"] == "dataframe/present"


def test_chartstyle_styled_preserves_trace_legend_for_labeled_single_series_shaded_chart(tmp_path: Path):
    from chartbook import chartstyle

    (tmp_path / "_data").mkdir()
    pl.DataFrame({
        "date": [date(2020, 1, 1), date(2020, 3, 1), date(2024, 1, 1), date(2024, 12, 1)],
        "dgs10": [1.8, 0.9, 4.1, 4.5],
    }).write_parquet(tmp_path / "_data/y.parquet")
    (tmp_path / "chartbook.toml").write_text(
        """
[project]
id = "acme/labeled"
name = "Labeled"

[dataframes.y]
path = "./_data/y.parquet"
date_col = "date"
series.dgs10 = { name = "10Y", unit = "pct" }

[charts.rate]
name = "10-year yield"
data = "dataframe/y"
y.dgs10 = { label = "10-year Treasury" }
shade = [{ label = "Recession", x = ["2020-02", "2020-04"] }]
""".strip()
        + "\n",
        encoding="utf-8",
    )
    textcharts.draw(tmp_path)
    drawn_fig = textcharts.figure_from_html((tmp_path / "_output/charts/rate.html").read_text(encoding="utf-8"))
    assert drawn_fig is not None
    assert drawn_fig["layout"]["meta"]["trace_legend"] is True
    # Also verify styled() with custom style keeps trace_legend
    from dataclasses import replace

    custom = chartstyle.styled(drawn_fig, replace(chartstyle.DEFAULT, font="serif", font_size=11))
    assert custom["layout"]["meta"]["trace_legend"] is True
    assert custom["layout"]["meta"]["style"]["font"] == "serif"
    # Zooming to 2024 (outside the 2020 recession) drops Recession but keeps showlegend=True for the labeled line!
    lim = shown.limited(drawn_fig, {"x_range": "2024-01..2024-12"})
    assert [s for s in lim["layout"]["shapes"] if s.get("type") == "rect"] == []
    assert lim["layout"]["showlegend"] is True


def test_log_ticks_near_powers_of_ten_never_raise_value_error():
    # Values just below/above powers of ten (where log10 tolerance 1e-9 was wider than linear 1e-9)
    for lo, hi in ((0.999999998, 10.0), (99.9999998, 1000.0), (1.0, 100_000_000.2)):
        ticks = textcharts._log_ticks(lo, hi)
        assert ticks[0] <= lo * (1 + 1e-9)
        assert ticks[-1] >= hi * (1 - 1e-9)
        ends = textcharts.log_ends([lo, hi])
        assert ends[0] <= lo * (1 + 1e-9) and ends[1] >= hi * (1 - 1e-9)
    df = pl.DataFrame({"date": [date(2020, 1, 1), date(2021, 1, 1)], "v": [99.9999998, 1000.0]})
    fig = _mk("growth", {"data": "dataframe/d", "y": ["v"], "y_scale": "log"}, df, {"date_col": "date"})
    assert fig["layout"]["yaxis"]["type"] == "log"
    assert shown.ranges(fig, {"y_range": "99.9999998..1000"})["yaxis"] == [99.9999998, 1000.0]


def _hours(chart_zone: str | None, band: list[str], form: str):
    """The shaded hours of a chart over 1 January 2020, hour by hour, its band written in one of the three ways."""
    import tomli

    hours = pl.Series([datetime(2020, 1, 1, h) for h in range(24)]).dt.replace_time_zone(chart_zone)
    df, meta = pl.DataFrame({"at": hours, "v": [float(h) for h in range(24)]}), {"date_col": "at"}
    entry: dict = {"data": "dataframe/d", "y": ["v"]}
    frames = None
    if form == "toml":
        entry |= tomli.loads(f"shade = [{{ x = [{band[0]}, {band[1]}] }}]")
    elif form == "quoted":
        entry["shade"] = [{"x": band}]
    else:
        entry["shade"] = [{"data": "dataframe/s", "start": "a", "end": "b"}]
        ends = [datetime.fromisoformat(one) for one in band]
        columns = {"a": [band[0]], "b": [band[1]]} if form == "text column" else {
            # (in New York's own time: the same moments in another zone)
            key: pl.Series([one]).dt.convert_time_zone("America/New_York") if one.tzinfo else pl.Series([one]) for key, one in zip("ab", ends)
        }
        frames = {"dataframe/s": (pl.DataFrame(columns), {})}
    (rect,) = [one for one in _mk("c", entry, df, meta, shade_frames=frames)["layout"]["shapes"] if one["type"] == "rect"]
    return rect["x0"], rect["x1"]


@pytest.mark.parametrize("form", ["toml", "quoted", "column", "text column"])
class TestTheTimeOfABand:
    """09:00 in New York was shaded at 09:00 UTC, with no word, in two of the ways to write a band, and refused in the third."""

    def test_it_is_converted_where_both_name_a_zone(self, form):
        band = ["2020-01-01T09:00:00-05:00", "2020-01-01T10:00:00-05:00"]
        assert _hours("UTC", band, form) == ("2020-01-01T14:00:00", "2020-01-01T15:00:00")
        assert _hours("America/New_York", band, form) == ("2020-01-01T09:00:00", "2020-01-01T10:00:00")

    def test_it_is_refused_where_only_one_does_with_what_to_do(self, form):
        in_toml = form in ("toml", "quoted")
        with pytest.raises(textcharts.TextChartError, match="names a time zone, and 'at' of dataframe/d has none.*" + ("without a zone" if in_toml else "give both a time zone, or neither")):
            _hours(None, ["2020-01-01T09:00:00-05:00", "2020-01-01T10:00:00-05:00"], form)
        with pytest.raises(textcharts.TextChartError, match="names no time zone, and 'at' of dataframe/d is in UTC.*" + (r"such as '2020-01-01T09:00:00\+00:00'" if in_toml else "its time zone in the script")):
            _hours("UTC", ["2020-01-01T09:00:00", "2020-01-01T10:00:00"], form)

    def test_neither_names_one_and_it_stands_where_it_is_written(self, form):
        assert _hours(None, ["2020-01-01T09:00:00", "2020-01-01T10:00:00"], form) == ("2020-01-01T09:00:00", "2020-01-01T10:00:00")


def test_a_day_needs_no_time_zone():
    assert _hours("UTC", ["2020-01-01", "2020-01-01"], "quoted")[0] == "2020-01-01T00:00:00"
    frames = {"dataframe/s": (pl.DataFrame({"a": pl.Series([datetime(2020, 2, 1)]).dt.replace_time_zone("UTC"), "b": pl.Series([datetime(2020, 3, 1)]).dt.replace_time_zone("UTC")}), {})}
    days = pl.DataFrame({"date": [date(2020, month, 1) for month in range(1, 7)], "v": [1.0] * 6})
    fig = _mk("c", {"data": "dataframe/d", "y": ["v"], "shade": [{"data": "dataframe/s", "start": "a", "end": "b"}]}, days, {"date_col": "date"}, shade_frames=frames)
    (rect,) = [one for one in fig["layout"]["shapes"] if one["type"] == "rect"]
    assert (rect["x0"], rect["x1"]) == ("2020-02-01", "2020-03-01")


def test_every_log_axis_holds_its_values_with_a_few_ticks():
    for power in range(-6, 12):
        for first in (1, 1.7, 3.3, 9.9):
            for ratio in (1.0001, 1.03, 1.5, *(1.5 + 0.05 * at for at in range(60)), 30, 999, 1e5, 1e9):
                low, high = first * 10.0 ** power, first * 10.0 ** power * ratio
                ends = textcharts.log_ends([low, high])
                assert ends[0] <= low * (1 + 1e-6) and ends[1] >= high * (1 - 1e-6)
                ticks = textcharts.log_ticks(ends)
                assert 2 <= len(ticks) <= 9, (low, high)
                assert math.isclose(ticks[0], ends[0]) and math.isclose(ticks[-1], ends[1]), (low, high, ends, ticks)


def test_chosen_ends_of_a_log_axis_have_three_numbers_at_least():
    for ends in ([11, 49], [3, 300], [96, 104], [1.1, 1.9], [0.021, 0.049], [6, 9]):
        ticks = textcharts.log_ticks(ends)
        assert 3 <= len(ticks) <= 12 and ends[0] <= ticks[0] and ticks[-1] <= ends[1], (ends, ticks)
