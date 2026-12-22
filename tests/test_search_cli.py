"""Tests for chartbook.search and the `chartbook search` CLI command."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from chartbook.cli import main
from chartbook.search import normalize_kind, search_records


def test_normalize_kind_aliases():
    assert normalize_kind("data") == "dataframe"
    assert normalize_kind("Dataframes") == "dataframe"
    assert normalize_kind("charts") == "chart"
    assert normalize_kind("claims") == "claim"
    assert normalize_kind("Notes") == "note"


def test_search_records_ranking_fuzzy_and_filters():
    records = [
        {"kind": "catalog", "id": "cat:root", "name": "Catalog"},
        {"kind": "pipeline", "id": "org/real_economy", "name": "Real Economy", "description": "GDP and CPI", "tags": ["macro"]},
        {"kind": "chart", "id": "org/real_economy:chart/cpi", "pipeline": "org/real_economy", "name": "Headline CPI Trend", "description": "Monthly inflation", "tags": ["macro", "inflation"]},
        {"kind": "claim", "id": "org/edgar:claim/capex", "pipeline": "org/edgar", "name": "Hyperscaler CapEx Surge", "description": "AI spending", "docs_text": "SEC 10-K filings confirm strong capital expenditure.", "tags": ["tech"]},
        {"kind": "dataframe", "id": "org/edgar:dataframe/edgar_10k", "pipeline": "org/edgar", "name": "SEC EDGAR 10-K", "description": "Annual filings"},
    ]

    # Exact prefix / substring outranks full-text match
    exact = search_records(records, query="capex")
    assert [r["id"] for r in exact["items"]] == ["org/edgar:claim/capex"]

    # Full-text match produces snippet
    ft = search_records(records, query="expenditure")
    assert len(ft["items"]) == 1
    assert "expenditure" in ft["items"][0]["snippet"].lower()

    # Multi-word query across name + tags
    multi = search_records(records, query="cpi inflation")
    assert [r["id"] for r in multi["items"]] == ["org/real_economy:chart/cpi"]

    # Fuzzy subsequence query
    fuzzy = search_records(records, query="hcs")
    assert any(r["id"] == "org/edgar:claim/capex" for r in fuzzy["items"])

    # Type alias + short pipeline name + tag + facet counts
    filtered = search_records(records, kinds=["charts", "claims"], pipelines=["real_economy"], tags=["macro"])
    assert [r["id"] for r in filtered["items"]] == ["org/real_economy:chart/cpi"]
    assert filtered["by_type"] == {"chart": 1, "pipeline": 1}
    assert filtered["by_pipeline"] == {"org/real_economy": 1}

    # Data alias
    data_only = search_records(records, kinds=["data"])
    assert [r["id"] for r in data_only["items"]] == ["org/edgar:dataframe/edgar_10k"]


def test_cli_search_project_dir_and_json(tmp_path: Path):
    proj = tmp_path / "demo_pipe"
    proj.mkdir()
    (proj / "chartbook.toml").write_text(
        """
[project]
type = "pipeline"
id = "demo/pipe"
name = "Demo Pipeline"
version = "0.1.0"
description = "Demo"

[dataframes.gdp]
name = "Real GDP"
description = "Quarterly real GDP series"
path_to_parquet_data = "gdp.parquet"
tags = ["macro"]

[charts.gdp_growth]
name = "GDP Growth Chart"
description = "Annualized GDP growth"
dataframe_id = "gdp"
path_to_html_chart = "gdp.html"
tags = ["macro", "growth"]

[claims.gdp_trend]
name = "Real GDP remains near trend"
body = "Real GDP remains near its 10-year trend."
description = "2.4% annualized"
tags = ["macro"]
""".strip(),
        encoding="utf-8",
    )

    runner = CliRunner()

    # Filter by --type data --json
    res = runner.invoke(main, ["search", "--project-dir", str(proj), "--type", "data", "--json"])
    assert res.exit_code == 0, res.output
    payload = json.loads(res.output)
    assert payload["total"] == 1
    assert payload["results"][0]["id"] == "demo/pipe:dataframe/gdp"

    # Query + --tag + --sort name
    res2 = runner.invoke(main, ["search", "gdp", "--project-dir", str(proj), "--tag", "growth", "--sort", "name"])
    assert res2.exit_code == 0, res2.output
    assert "GDP Growth Chart" in res2.output

    # No match message
    res3 = runner.invoke(main, ["search", "nonexistent_xyz", "--project-dir", str(proj)])
    assert res3.exit_code == 0
    assert "No matching assets found." in res3.output

    # Subsequence does not false-match across pipeline prefix on short queries like "CPI"
    res4 = runner.invoke(main, ["search", "CPI", "--project-dir", str(proj), "--json"])
    assert res4.exit_code == 0, res4.output
    assert json.loads(res4.output)["total"] == 0
