"""A project whose charts have one to eight lines, short names and long ones, two bands, two axes and a title of two rows: all that stands round a drawing and has to keep apart.

``tests/test_a_charts_words_keep_apart_in_a_browser.py`` measures them on each site, ``tests/test_a_charts_words_keep_apart.py`` in the PDF.
"""

import json
from datetime import date
from pathlib import Path

LONG = "Nominal rate on Treasury securities at constant maturity, quoted on an investment basis, not seasonally adjusted, average of business days, number {}"
TITLE = "What the Treasury paid to borrow for two to thirty years, and what banks paid each other overnight, since the year 2019"
BANDS = [{"label": "Recession dated by the Business Cycle Dating Committee of the NBER", "x": ["2020-02", "2020-04"]}, {"label": "Target range", "y": [2, 3]}]
COLUMNS = "abcdefgh"


def charts() -> dict[str, dict]:
    """The entry of each chart."""
    found: dict[str, dict] = {}
    for count in (1, 2, 4, 8):
        found[f"short{count}"] = {"name": "Yields", "data": "dataframe/short", "y": list(COLUMNS[:count])}
        found[f"long{count}"] = {"name": "Yields by maturity", "data": "dataframe/long", "y": list(COLUMNS[:count])}
    found |= {
        "a_long_title": {"name": TITLE, "data": "dataframe/short", "y": ["a"]},
        "one_word": {"name": "Yield" * 20, "data": "dataframe/short", "y": {"a": {"label": "Maturity" * 20}, "b": {"label": "b"}}},
        "a_formula": {"name": "The slope of the curve", "data": "dataframe/short", "y": {"slope": {"formula": "a - b", "label": "10-year less 2-year, in percentage points"}}, "y2": ["other"], "shade": BANDS},
        "everything": {"name": TITLE, "data": "dataframe/long", "y": list(COLUMNS[:7]), "y2": ["other"], "shade": BANDS},
        "two_units": {"name": "Two units", "data": "dataframe/short", "y": ["share"], "y2": ["other"]},
        "a_log_axis": {"name": "On a log axis", "data": "dataframe/short", "y": ["a", "b", "c"], "y_scale": "log", "shade": BANDS},
        "bars": {"name": "Holders of Treasury securities", "data": "dataframe/holders", "type": "bar", "y": ["now", "then"]},
        "bars_and_a_line": {"name": "Bars and a line", "data": "dataframe/short", "type": "bar", "y": ["a", "b"], "y2": ["other"]},
        "over_numbers": {"name": "The curve", "data": "dataframe/curve", "y": ["now", "then", "before"]},
    }
    return found


def _toml(value: object) -> str:
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{key} = {_toml(one)}" for key, one in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(map(_toml, value)) + "]"
    return json.dumps(value, ensure_ascii=False)


def project(folder: Path) -> Path:
    import polars as pl

    (folder / "_data").mkdir(parents=True)
    months = pl.date_range(date(2019, 1, 1), date(2022, 12, 1), "1mo", eager=True)
    lines = {key: [1 + at + (row % 12) / 10 for row in range(len(months))] for at, key in enumerate(COLUMNS)}
    rates = pl.DataFrame({"date": months, **lines, "share": [0.01 * (1 + row % 5) for row in range(len(months))], "other": [100.0 + row for row in range(len(months))]})
    for name in ("short", "long"):
        rates.write_parquet(folder / f"_data/{name}.parquet")
    pl.DataFrame({
        "who": ["Foreign and international investors", "Mutual funds", "Pension funds and retirement accounts of private employers and the states", "Banks"], "now": [7.5e12, 2.1e12, 1.2e12, 1.7e12], "then": [6.5e12, 1.1e12, 1.1e12, 0.7e12],
    }).write_parquet(folder / "_data/holders.parquet")
    pl.DataFrame({"years": [0.25, 1.0, 2.0, 5.0, 10.0, 30.0], "now": [4.1, 4, 3.9, 4, 4.2, 4.5], "then": [5.1, 5, 4.9, 4, 4.2, 4.5], "before": [1.1, 1, 1.9, 2, 2.2, 2.5]}).write_parquet(folder / "_data/curve.parquet")
    said = ['[project]\nid = "acme/words"\nname = "Words"\n']
    for name in ("short", "long"):
        said += [f'[dataframes.{name}]\npath = "./_data/{name}.parquet"\ndate_col = "date"']
        said += [f'series.{key} = {{ name = {_toml(LONG.format(at + 1) if name == "long" else f"{at + 1}-year")}, unit = "pct" }}' for at, key in enumerate(COLUMNS)]
        said += ['series.share = { name = "Share of all", unit = "decimal/qtr" }', 'series.other = { name = "What is read on the right", unit = "index of all that is traded (the year 2015 = 100)" }\n']
    said += ['[dataframes.holders]\npath = "./_data/holders.parquet"\ndate_col = "who"\nseries.now = { name = "In 2026", unit = "USD" }\nseries.then = { name = "In 2016", unit = "USD" }\n']
    said += ['[dataframes.curve]\npath = "./_data/curve.parquet"\ndate_col = "years"\nseries.years = { name = "Maturity of the security when it was first sold", unit = "yr" }']
    said += [f'series.{key} = {{ name = "{name}", unit = "pct" }}' for key, name in (("now", "December 31, 2026"), ("then", "June 30, 2025"), ("before", "December 31, 2019"))]
    for name, entry in charts().items():
        said += [f"\n[charts.{name}]", *(f"{key} = {_toml(one)}" for key, one in entry.items())]
    (folder / "chartbook.toml").write_text("\n".join(said) + "\n", encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# Words\n", encoding="utf-8", newline="\n")
    (folder / ".gitignore").write_text("docs/\n_docs*/\n_output/\n", encoding="utf-8", newline="\n")
    return folder
