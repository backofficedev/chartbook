"""Tests for single-key long-to-wide ``pivot = { on = "...", values = "..." }``."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from chartbook import textcharts


def _mk(name: str, entry: dict, df, meta: dict) -> dict:
    raw = {"charts": {name: dict(entry)}}
    textcharts.expand(raw)
    return textcharts.make_figure(name, raw["charts"][name], df, meta)


class TestPivotBasicAndTypes:
    def test_single_key_string_pivot_with_formula_and_points(self):
        df = pl.DataFrame({
            "date": [date(2026, 1, 2), date(2026, 1, 2), date(2026, 1, 2), date(2026, 1, 3), date(2026, 1, 3), date(2026, 1, 3)],
            "country": ["Italy", "Spain", "France", "Italy", "Spain", "France"],
            "spread": [92.1, 48.7, 71.3, 93.0, 49.2, 71.8],
        })
        meta = {"date_col": "date", "series": {"spread": {"name": "5Y CDS", "unit": "bps"}}}
        fig = _mk(
            "cds",
            {
                "name": "Sovereign CDS",
                "data": "dataframe/cds",
                "pivot": {"on": "country", "values": "spread"},
                "y": ["Italy", "Spain"],
                "y2": {"gap": "Italy - Spain"},
            },
            df,
            meta,
        )
        assert [t["name"] for t in fig["data"]] == ["Italy", "Spain", "gap (right axis)"]
        pts = textcharts.points(fig)
        assert pts["Italy"].values["2026-01-02"] == 92.1
        assert pts["Italy"].unit == "bps"
        assert pts["gap"].values["2026-01-03"] == pytest.approx(43.8)
        assert textcharts.pdf_of(fig).startswith(b"%PDF")

    @pytest.mark.parametrize("dtype", [pl.Categorical, pl.Enum(["Italy", "Spain", "France"])])
    def test_categorical_and_enum_on_column(self, dtype):
        df = pl.DataFrame({
            "date": [date(2026, 1, 2), date(2026, 1, 2), date(2026, 1, 3), date(2026, 1, 3)],
            "country": pl.Series(["Italy", "Spain", "Italy", "Spain"], dtype=dtype),
            "spread": [92.1, 48.7, 93.0, 49.2],
        })
        fig = _mk("cds", {"data": "dataframe/cds", "pivot": {"on": "country", "values": "spread"}, "y": ["Italy"]}, df, {"date_col": "date"})
        assert fig["data"][0]["y"] == [92.1, 93.0]
        # Missing entity on Enum column gives clean error, not Enum cast failure
        with pytest.raises(textcharts.TextChartError, match="no row where country is 'Germany'"):
            _mk("cds", {"data": "dataframe/cds", "pivot": {"on": "country", "values": "spread"}, "y": ["Germany"]}, df, {"date_col": "date"})

    def test_integer_permno_on_column_strict_parsing_and_bounds(self):
        df = pl.DataFrame({
            "date": [date(2026, 1, 2), date(2026, 1, 2), date(2026, 1, 3), date(2026, 1, 3)],
            "permno": pl.Series([14593, 10107, 14593, 10107], dtype=pl.UInt32),
            "ret": [1.2, 0.8, -0.5, 1.1],
        })
        fig = _mk(
            "rets",
            {
                "data": "dataframe/crsp",
                "pivot": {"on": "permno", "values": "ret"},
                "y": {"aapl": {"column": "14593", "label": "Apple"}, "msft": {"column": "10107", "label": "Microsoft"}},
            },
            df,
            {"date_col": "date"},
        )
        pts = textcharts.points(fig)
        assert pts["aapl"].values["2026-01-02"] == 1.2
        assert pts["msft"].values["2026-01-03"] == 1.1
        # Reject leading zeros, plus sign, underscores, "-0", and negative values on UInt32
        for bad in ("014593", "+14593", "14_593", "-0", "abc"):
            with pytest.raises(textcharts.TextChartError, match="not a plain integer"):
                _mk("rets", {"data": "dataframe/crsp", "pivot": {"on": "permno", "values": "ret"}, "y": {"a": {"column": bad}}}, df, {"date_col": "date"})
        with pytest.raises(textcharts.TextChartError, match="outside the range"):
            _mk("rets", {"data": "dataframe/crsp", "pivot": {"on": "permno", "values": "ret"}, "y": {"a": {"column": "-1"}}}, df, {"date_col": "date"})

    @pytest.mark.parametrize("bad_col", [pl.Series([1.5, 2.5]), pl.Series([True, False]), pl.Series([date(2026, 1, 1), date(2026, 1, 2)])])
    def test_refuses_float_bool_temporal_on_column(self, bad_col):
        df = pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 1, 2)], "k": bad_col, "v": [1.0, 2.0]})
        with pytest.raises(textcharts.TextChartError, match="text, categorical or integer"):
            _mk("c", {"data": "dataframe/d", "pivot": {"on": "k", "values": "v"}, "y": ["1"]}, df, {"date_col": "date"})


class TestPivotEdgeCases:
    def test_entity_colliding_with_x_name_and_regex_columns(self):
        # Entity literally named "date" and columns with regex characters (^date$, ^k$, ^v$)
        df = pl.DataFrame({
            "^date$": [date(2026, 1, 2), date(2026, 1, 2), date(2026, 1, 3), date(2026, 1, 3)],
            "^k$": ["^date$", "^v$", "^date$", "^v$"],
            "^v$": [10.0, 20.0, 11.0, 21.0],
        })
        fig = _mk(
            "c",
            {
                "data": "dataframe/d",
                "x": "^date$",
                "pivot": {"on": "^k$", "values": "^v$"},
                "y": {"d": {"column": "^date$"}, "v": {"column": "^v$"}},
            },
            df,
            {"series": {"^v$": {"name": "SHOULD NOT LEAK"}}},
        )
        assert [t["name"] for t in fig["data"]] == ["^date$", "^v$"]
        assert fig["data"][0]["y"] == [10.0, 11.0]
        assert fig["data"][1]["y"] == [20.0, 21.0]

    def test_non_identifier_entity_names_and_mixed_units(self):
        df = pl.DataFrame({
            "date": [date(2026, 1, 1), date(2026, 1, 1), date(2026, 2, 1), date(2026, 2, 1)],
            "series_id": ["CPI (Index)", "FEDFUNDS", "CPI (Index)", "FEDFUNDS"],
            "value": [310.0, 5.25, 311.5, 5.25],
        })
        fig = _mk(
            "macro",
            {
                "data": "dataframe/fred_long",
                "pivot": {"on": "series_id", "values": "value"},
                "y": {"cpi": {"column": "CPI (Index)", "label": "CPI", "unit": "index"}},
                "y2": {"ffr": {"column": "FEDFUNDS", "label": "Fed Funds", "unit": "pct"}},
            },
            df,
            {"date_col": "date"},
        )
        pts = textcharts.points(fig)
        assert pts["cpi"].unit == "index" and pts["ffr"].unit == "pct"

        # Conflicting per-line unit when dataframe already declares values unit is refused
        with pytest.raises(textcharts.TextChartError, match="declared in pct"):
            _mk(
                "macro",
                {
                    "data": "dataframe/fred_long",
                    "pivot": {"on": "series_id", "values": "value"},
                    "y": {"cpi": {"column": "CPI (Index)", "unit": "USD:B"}},
                },
                df,
                {"date_col": "date", "series": {"value": {"unit": "pct"}}},
            )

    def test_duplicate_pair_refused_and_names_only_colliding_diff_columns(self):
        df = pl.DataFrame({
            "date": [date(2026, 1, 2), date(2026, 1, 2), date(2026, 1, 2)],
            "country": ["Italy", "Italy", "US"],
            "region": ["EU", "EU", "NA"],  # constant within Italy!
            "tenor": ["5Y", "10Y", "5Y"],  # differs within Italy!
            "spread": [92.1, 135.4, 30.0],
        })
        with pytest.raises(textcharts.TextChartError) as exc:
            _mk("cds", {"data": "dataframe/cds", "pivot": {"on": "country", "values": "spread"}, "y": ["Italy"]}, df, {"date_col": "date"})
        msg = str(exc.value)
        assert "tenor" in msg
        assert "region" not in msg  # only colliding Italy rows were checked!

    SPREADS = pl.DataFrame({
        "date": [date(2026, 1, 2)] * 3 + [date(2026, 1, 3)] * 3,
        "country": ["Italy", "United States", "Spain"] * 2,
        "spread": [92.0, 30.0, 48.0, 93.0, 31.0, 49.0],
    })

    def _gap(self, formula, lines, df=None):
        entry = {"data": "dataframe/cds", "pivot": {"on": "country", "values": "spread"}, "y": {**lines, "gap": formula}}
        return _mk("cds", entry, self.SPREADS if df is None else df, {"date_col": "date", "series": {"spread": {"unit": "bps"}}})

    def test_a_formula_names_an_entity_by_the_short_key_of_its_line(self):
        """A name with a space cannot be in a formula, and the docs give such an entity a short key, which the formula refused."""
        figure = self._gap("it - us", {"us": {"column": "United States"}, "it": "Italy"})
        assert [trace["y"] for trace in figure["data"]] == [[30.0, 31.0], [92.0, 93.0], [62.0, 62.0]]
        assert self._gap("Italy - us", {"us": {"column": "United States"}})["data"][1]["y"] == [62.0, 62.0]

    def test_a_name_that_is_a_key_and_an_entity_is_refused(self):
        """Either reading draws numbers, and one of them is wrong."""
        with pytest.raises(textcharts.TextChartError, match="'Spain' in a formula is two things: the line of 'Italy', and a country of dataframe/cds"):
            self._gap("Spain - us", {"Spain": {"column": "Italy"}, "us": {"column": "United States"}})
        # The key of a line that the table has no entity for does not stand in for another's
        with pytest.raises(textcharts.TextChartError, match="no row where country is 'b'"):
            self._gap("b - Italy", {"a": {"column": "b"}, "b": {"column": "Spain"}})

    def test_pivot_combined_with_log_and_shade_and_lazy_parquet(self, tmp_path):
        # Write 500 entities to parquet; chart asks for 2 — exercises lazy scan pushdown
        rows = [
            {"ds": date(2026, 1, d), "unique_id": f"BOND_{i}", "y": float(10 + i + d)}
            for i in range(500)
            for d in (1, 2, 3, 4)
        ]
        path = tmp_path / "bonds.parquet"
        pl.DataFrame(rows).write_parquet(path)
        lf = pl.scan_parquet(path)
        fig = _mk(
            "bonds",
            {
                "data": "dataframe/bonds",
                "x": "ds",
                "pivot": {"on": "unique_id", "values": "y"},
                "y": ["BOND_1", "BOND_499"],
                "y_scale": "log",
                "shade": [{"label": "Window", "x": ["2026-01-02", "2026-01-03"]}],
            },
            lf,
            {},
        )
        assert fig["layout"]["yaxis"]["type"] == "log"
        assert len(fig["data"]) == 2
        assert any(s.get("type") == "rect" for s in fig["layout"]["shapes"])
        assert textcharts.pdf_of(fig).startswith(b"%PDF")

    def test_pivot_validation_errors(self):
        # Empty long table gives clean error without trailing "It has ."
        empty_df = pl.DataFrame({"date": pl.Series([], dtype=pl.Date), "country": pl.Series([], dtype=pl.String), "spread": pl.Series([], dtype=pl.Float64)})
        with pytest.raises(textcharts.TextChartError) as exc:
            _mk("c", {"data": "dataframe/d", "pivot": {"on": "country", "values": "spread"}, "y": ["Italy"]}, empty_df, {"date_col": "date"})
        assert "It has ." not in str(exc.value)

        for bad, match in [
            ({"data": "dataframe/d", "y": ["a"], "pivot": {"columns": "c", "values": "v"}}, "Polars' key `on`"),
            ({"data": "dataframe/d", "y": ["a"], "pivot": {"on": "c", "values": "v", "index": "d"}}, "not `index`"),
            ({"data": "dataframe/d", "y": ["a"], "pick": {"a": {"c": "A"}}}, "pivot"),
        ]:
            raw = {"charts": {"c": dict(bad)}}
            textcharts.expand(raw)
            with pytest.raises(textcharts.TextChartError, match=match):
                textcharts.read_spec("c", raw["charts"]["c"])
