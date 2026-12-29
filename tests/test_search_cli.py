"""Tests for chartbook.search and the `chartbook search` CLI command."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.search import normalize_kind, search_records
from tests.fixtures import answer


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
    payload = answer(res)
    assert payload["match_count"] == 1
    assert payload["results"][0]["id"] == "demo/pipe:dataframe/gdp"

    # Query + --tag + --sort name
    res2 = runner.invoke(main, ["search", "gdp", "--project-dir", str(proj), "--tag", "growth", "--sort", "name"])
    assert res2.exit_code == 0, res2.output
    assert "GDP Growth Chart" in res2.output

    # Several words need no quotes: they are one search, in any order
    quoted = runner.invoke(main, ["search", "growth gdp", "--project-dir", str(proj), "--json"])
    bare = runner.invoke(main, ["search", "growth", "gdp", "--project-dir", str(proj), "--json"])
    assert bare.exit_code == 0, bare.output
    assert answer(bare)["results"] == answer(quoted)["results"] and answer(bare)["results"][0]["id"] == "demo/pipe:chart/gdp_growth"
    assert answer(bare)["query"] == "growth gdp"

    # No match message
    res3 = runner.invoke(main, ["search", "nonexistent_xyz", "--project-dir", str(proj)])
    assert res3.exit_code == 0
    assert "Nothing matches 'nonexistent_xyz'." in res3.output

    # Subsequence does not false-match across pipeline prefix on short queries like "CPI"
    res4 = runner.invoke(main, ["search", "CPI", "--project-dir", str(proj), "--json"])
    assert res4.exit_code == 0, res4.output
    assert answer(res4)["match_count"] == 0


def test_a_column_is_found_after_a_name_and_before_a_write_up():
    records = [
        {"kind": "dataframe", "id": "a:dataframe/panel", "pipeline": "a", "name": "Panel", "columns": [{"name": "permno"}, {"name": "permno_old"}]},
        {"kind": "dataframe", "id": "a:dataframe/words", "pipeline": "a", "name": "Words", "docs_text": "One row per permno."},
        {"kind": "dataframe", "id": "a:dataframe/named", "pipeline": "a", "name": "Permno map"},
    ]
    found = search_records(records, query="PERMNO")["items"]
    assert [r["id"].rsplit("/", 1)[-1] for r in found] == ["named", "panel", "words"]
    assert found[1]["snippet"] == "column permno and 1 more"


def test_a_near_name_is_suggested_by_its_name_and_not_its_scope():
    from chartbook.identity import close_to

    ids = ["ftsfr/he_kelly_manela", "ftsfr/cip", "ftsfr/options", "acme/rates", "other/rates"]
    assert close_to(ids, "ftsfr/he_kely_manela") == "ftsfr/he_kelly_manela"
    assert close_to(ids, "FTSFR/he_kelly_manela") == "ftsfr/he_kelly_manela"
    assert close_to(ids, "he_kely_manela") == "ftsfr/he_kelly_manela"
    # One scope is most of a short ID, and says nothing of the name; and of two that are as near, neither is meant
    assert close_to(["my_long_organization/cip"], "my_long_organization/vix") is None
    assert close_to(ids, "ratse") is None and close_to(ids, "acme/ratse") == "acme/rates"
    assert close_to([], "x") is None


@pytest.mark.parametrize(
    ("ids", "typed"),
    [
        (["acme/pipe_2024"], "acme/pipe_2025"), (["acme/rates_v1"], "acme/rates_v2"), (["acme/panel10"], "acme/panel1"),
        (["acme/us_rates"], "acme/uk_rates"), (["acme/cds_returns"], "acme/cdx_returns"), (["acme/rates_i"], "acme/rates_ii"),
        # Other words: `add ftsfr/corp_bond_returns` was refused where the store had treas_bond_returns
        (["ftsfr/treas_bond_returns"], "ftsfr/corp_bond_returns"), (["acme/imports_us"], "acme/exports_us"), (["acme/men_wages"], "acme/women_wages"),
        (["acme/returns_daily"], "acme/returns_weekly"), (["acme/unhedged_returns"], "acme/hedged_returns"), (["acme/returns-equal"], "acme/returns-value"),
        # As near as one another, whichever comes first
        (["a/rates", "b/rates"], "c/rates"), (["acme/rate", "acme/rates_"], "acme/rates"), (["acme/pipelines", "acme/pipelined"], "acme/pipeline"),
    ],
)
def test_an_id_that_may_well_be_meant_as_written_has_no_suggestion(ids, typed):
    """Found by review: `add acme/pipe_2025` was refused, and the suggestion pinned another year's data."""
    from chartbook.identity import close_to

    assert close_to(ids, typed) is None and close_to(ids[::-1], typed) is None
    assert close_to([*ids, typed.upper()], typed) == typed.upper()  # its own capitals are another matter


def test_letters_changed_over_in_a_short_word_are_a_slip():
    from chartbook.identity import close_to

    assert close_to(["ftsfr/cip_spreads"], "ftsfr/cpi_spreads") == "ftsfr/cip_spreads"


@pytest.mark.parametrize("writer", ["react", "sphinx"])
def test_a_catalogs_search_finds_the_words_of_write_ups_and_columns(writer, tmp_path, monkeypatch):
    """The site found a dataset by its write-up, and the terminal, whose help said it searched as the site does, did not."""
    import subprocess

    from tests.test_writer_react import stand_in_shell

    stand_in_shell(tmp_path, monkeypatch)  # a checkout may not have the built one
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", writer)
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "")
    folder = tmp_path / "cip"
    (folder / "notes").mkdir(parents=True)
    (folder / "x.csv").write_text("day,spread_bp\n2024-01-01,3\n", encoding="utf-8", newline="\n")
    (folder / "notes" / "x.md").write_text("Deviations from covered interest parity.\n", encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# CIP\n", encoding="utf-8", newline="\n")
    (folder / "chartbook.toml").write_text(
        '[project]\nid = "acme/cip"\nname = "CIP"\nlock_outputs = false\n\n[dataframes.x]\nname = "Basis"\npath = "./x.csv"\ndocs_path = "./notes/x.md"\n',
        encoding="utf-8", newline="\n",
    )

    def run(*arguments):
        result = CliRunner().invoke(main, list(arguments))
        assert result.exit_code == 0, result.output
        return result.output

    def save():
        for words in (["init", "-q"], ["add", "."], ["-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "-qm", "x"]):
            subprocess.run(["git", *words], cwd=folder, check=True, capture_output=True)
        run("snapshot", "--project-dir", str(folder))

    save()
    found = "acme/cip:dataframe/x"
    assert found in run("search", "covered interest", "--project-dir", str(folder))
    asked = CliRunner().invoke(main, ["get-docs", "x"])
    assert asked.exit_code == 1 and f"    chartbook get-docs {found}\n" in asked.output, asked.output
    assert found in run("search", "covered interest")  # no site is built yet: from the snapshot
    assert "column spread_bp" in run("search", "spread_bp")
    run("catalog", "build")
    assert found in run("search", "covered interest") and "column spread_bp" in run("search", "spread_bp")
    if writer == "react":
        # A site.js that a build or a sync cut short is as good as none
        from chartbook import config

        (site,) = Path(config.get_global_config_dir()).rglob("docs/site.js")
        text = site.read_text(encoding="utf-8")
        for damaged in ("", text[: len(text) // 2]):
            site.write_text(damaged, encoding="utf-8", newline="\n")
            assert found in run("search", "covered interest")
        site.write_text(text, encoding="utf-8", newline="\n")
    # A site older than the newest snapshot: its words are the snapshot's, and no longer the site's
    (folder / "notes" / "x.md").write_text("The cross-currency basis.\n", encoding="utf-8", newline="\n")
    save()
    assert found in run("search", "cross-currency") and found not in run("search", "covered interest")


def test_where_a_snapshots_documents_are_is_asked_once_for_all_its_assets(tmp_path, monkeypatch):
    """Asked for each asset, `chartbook search` took 20 s on 1,000 of them, and `catalog build` three times as long as it does."""
    import subprocess

    from chartbook.store import FolderStore

    folder = tmp_path / "many"
    (folder / "notes").mkdir(parents=True)
    tables = ""
    for i in range(12):
        (folder / f"x{i}.csv").write_text(f"a\n{i}\n", encoding="utf-8", newline="\n")
        (folder / "notes" / f"x{i}.md").write_text(f"The words of table{i}.\n", encoding="utf-8", newline="\n")
        tables += f'[dataframes.x{i}]\nname = "X{i}"\npath = "./x{i}.csv"\ndocs_path = "./notes/x{i}.md"\n'
    (folder / "chartbook.toml").write_text(f'[project]\nid = "acme/many"\nlock_outputs = false\n{tables}', encoding="utf-8", newline="\n")
    for words in (["init", "-q"], ["add", "."], ["-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "-qm", "x"]):
        subprocess.run(["git", *words], cwd=folder, check=True, capture_output=True)
    assert CliRunner().invoke(main, ["snapshot", "--project-dir", str(folder)]).exit_code == 0
    asked, files = [], FolderStore.files
    monkeypatch.setattr(FolderStore, "files", lambda self, content_hash, *a, **kw: asked.append(content_hash) or files(self, content_hash, *a, **kw))
    result = CliRunner().invoke(main, ["search", "table7"])
    assert "acme/many:dataframe/x7" in result.output, result.output
    assert len(asked) == len(set(asked)) <= 3, asked
    asked.clear()
    assert CliRunner().invoke(main, ["catalog", "build"]).exit_code == 0
    most = max(asked.count(one) for one in asked)
    assert most <= 6, f"the build asked where one snapshot's files are {most} times, for 12 assets"


def _project(folder: Path, docs_path: str) -> Path:
    folder.mkdir()
    (folder / "x.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
    (folder / "chartbook.toml").write_text(
        f'[project]\nid = "acme/p"\n[dataframes.x]\nname = "X"\npath = "./x.csv"\ndocs_path = "{docs_path}"\n', encoding="utf-8", newline="\n"
    )
    return folder


def test_a_project_someone_else_made_is_searched_and_no_file_outside_it_is_read(tmp_path):
    """Found by review: its `docs_path` could name any file of yours, whose words `search` then printed."""
    (tmp_path / "secret.txt").write_text("hunter2\n", encoding="utf-8")
    for i, path in enumerate(("../secret.txt", (tmp_path / "secret.txt").as_posix())):
        said = CliRunner().invoke(main, ["search", "hunter2", "--project-dir", str(_project(tmp_path / f"p{i}", path))])
        assert said.exit_code == 0 and "acme/p" not in said.output, said.output
    inside = _project(tmp_path / "inside", "./x.md")
    (inside / "x.md").write_text("hunter2\n", encoding="utf-8")
    assert "acme/p:dataframe/x" in CliRunner().invoke(main, ["search", "hunter2", "--project-dir", str(inside)]).output


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="Windows has no such file")
def test_a_write_up_that_is_a_pipe_is_not_waited_for(tmp_path):
    folder = _project(tmp_path / "p", "./pipe")
    os.mkfifo(folder / "pipe")
    assert CliRunner().invoke(main, ["search", "hunter2", "--project-dir", str(folder)]).exit_code == 0


def test_the_words_shown_of_a_long_write_up_are_cleaned_around_the_match_alone():
    """Over all of it, a megabyte with a `<` never closed took 30 s, and as much of `[a ` minutes."""
    import time

    from chartbook.search import _query_of, _snippet

    def shown_of(text, typed):
        return _snippet({"docs_text": text}, _query_of(typed).whole)

    start = time.perf_counter()
    shown = shown_of("if a < b and " * 80_000 + "the needle [here](http://x)" + " [a" * 300_000, "needle")
    assert time.perf_counter() - start < 2
    assert shown.startswith("…") and "the needle here" in shown and shown.endswith("…")
    # One that is only in a link's address first is shown where it is in the text
    assert shown_of("See [this](http://needle.org). A needle.", "needle") == "See this. A needle."
    assert shown_of("R&amp;D costs", "r&d") == "R&D costs"


def test_a_snapshot_whose_write_ups_cannot_be_read_is_said(tmp_path):
    """Found by review: with one file of them not yet synced, none was searched, and nothing said so."""
    import subprocess

    folder = _project(tmp_path / "p", "./x.md")
    (folder / "x.md").write_text("covered interest\n", encoding="utf-8")
    (folder / "README.md").write_text("# P\n", encoding="utf-8")
    for words in (["init", "-q"], ["add", "."], ["-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "-qm", "x"]):
        subprocess.run(["git", *words], cwd=folder, check=True, capture_output=True)
    assert CliRunner().invoke(main, ["snapshot", "--project-dir", str(folder)]).exit_code == 0
    assert "acme/p:dataframe/x" in CliRunner().invoke(main, ["search", "covered interest"]).output
    kept = [path for path in Path(os.environ["CHARTBOOK_STORE"]).rglob("README.md") if path.is_file()]
    assert kept
    for path in kept:
        path.parent.chmod(0o755)
        path.chmod(0o644)
        path.unlink()
    said = CliRunner().invoke(main, ["search", "covered interest"])
    assert said.exit_code == 0 and "the write-ups of acme/p are not searched" in said.output, said.output


@pytest.mark.parametrize("text", ["window.CHARTBOOK = {};", "{" + '"a":[' * 5000, ""])
def test_a_damaged_site_beside_the_project_does_not_stop_a_search(tmp_path, text):
    folder = _project(tmp_path / "p", "./x.md")
    (folder / "docs").mkdir()
    (folder / "docs" / "index.json").write_text('{"records": []}', encoding="utf-8")
    (folder / "docs" / "site.js").write_text(text, encoding="utf-8")
    said = CliRunner().invoke(main, ["search", "X", "--project-dir", str(folder)])
    assert said.exit_code == 0 and "acme/p:dataframe/x" in said.output, said.output


# --- what a reader who typed the words of a number found, 2026-12-29 ---------------------------------


def test_a_claim_is_found_by_the_words_of_its_body_and_by_its_keys_close_to_a_name():
    """``10-year yield`` listed the claim that states it 24th, after every description that had the words, and ``ten-year yield`` found it nowhere."""
    from chartbook.search import RANKS, _fields_of, _query_of, _rank

    claim = {
        "kind": "claim", "id": "p:claim/curve_at_end", "name": "The yield curve at the end of the sample",
        "body": "The 10-year zero-coupon yield was above the 2-year.", "values": {"ten_year": {"value": 4.26, "unit": "pct"}, "two_year": 3.47},
    }
    described = {"kind": "chart", "id": "p:chart/slopes", "name": "A chart", "description": "The 10-year yield less the 2-year yield."}
    written = {"kind": "dataframe", "id": "p:dataframe/premium", "name": "A dataset", "docs_text": "The spread between the 10-year yield and shorter ones."}

    def rank(record, typed):
        return _rank(record, _query_of(typed), _fields_of(record, {}))

    assert rank(claim, "10-year zero-coupon yield") == RANKS["claim_says"] and rank(claim, "Ten_Year") == RANKS["claim_says"]
    for typed in ("10-year yield", "ten year", "ten-year", "ten-year yield", "two year curve"):
        assert rank(claim, typed) == RANKS["claim_words"], typed
    assert [r["id"] for r in search_records([written, described, claim], query="10-year yield")["items"]] == [claim["id"], described["id"], written["id"]]
    assert search_records([claim], query="ten-year")["items"][0]["snippet"] == "value ten_year"
    # Words that only a link's address says (the key it reads) show the sentence as its page does: the link's text, and no brackets
    cites = {
        "kind": "claim", "id": "p:claim/band", "name": "A band",
        "body": "From [4.37%](#ten_year) on [March 31, 2026](#as_of), the forecast ([61 bps](#slope) wide) puts the 10-year yield in a band.",
    }
    shown = search_records([cites], query="ten-year yield")["items"][0]["snippet"]
    assert shown == "From 4.37% on March 31, 2026, the forecast (61 bps wide) puts the 10-year yield in a band.", shown
    assert search_records([cites], query="slope band")["items"][0]["snippet"].startswith("From 4.37% on March 31, 2026, the forecast (61 bps wide)")
    # no word stands for a digit, and a word is not found inside another: "ten" is not in "often"
    assert rank({"kind": "claim", "name": "Rents", "body": "Rents often rise within a year."}, "ten year") == -1
    assert rank({"kind": "claim", "name": "Rents", "body": "The 10-year lease."}, "ten year") == -1
    assert rank({"kind": "dataframe", "name": "Rents", "values": {"ten_year": 1}}, "ten year") == -1  # the keys are a claim's
    # a claim's body is searched as its page shows it: a link's address is found as any text is
    citing = {"kind": "claim", "id": "p:claim/band", "name": "A band", "body": "From [4.26%](cb:acme/curve:claim/curve_at_end#ten_year) it widens."}
    assert rank(citing, "ten_year") == RANKS["text"]
    assert rank({"kind": "claim", "name": "A band", "body": "it widens " + "](" * 50_000}, "nothing") == -1


def test_each_word_has_to_start_a_word_and_a_common_word_is_not_asked_for():
    """For ``yield curve at the end`` the words shown were those around ``at`` in "maturities"."""
    text = "Maturities are calculated here. " * 30 + "The sample has an end, and a rate."
    record = {"kind": "note", "id": "p:note/n", "name": "Corporate bonds", "docs_text": text}
    (found,) = search_records([record], query="bonds at the end")["items"]
    assert "has an end" in found["snippet"] and found["snippet"].startswith("…")
    assert "has an end" in search_records([{**record, "name": "Bonds"}], query="at end sample")["items"][0]["snippet"]  # and not "Maturities", for its "at"
    assert search_records([{**record, "name": "Bonds"}], query="rate bonds")["items"]  # "rate" is a word of the text
    assert not search_records([{**record, "name": "Bonds", "docs_text": "Corporate maturities."}], query="rate bonds")["items"]  # and in "Corporate" it is none
    assert not search_records([record], query="bonds at the start")["items"]
    # what was typed whole is found wherever it is, as before, and shown where it starts a word before where it is inside one
    (whole,) = search_records([record], query="rate")["items"]
    assert "snippet" not in whole  # its name says it
    (inside,) = search_records([{**record, "name": "Bonds"}], query="ate")["items"]
    assert "calculated" in inside["snippet"]
    # an accent is not needed, as on the site
    assert [r["id"] for r in search_records([{"kind": "note", "id": "z", "name": "Zürich rents"}], query="zurich")["items"]] == ["z"]
    assert search_records([{"kind": "note", "id": "z", "name": "Rents", "docs_text": "Rents in Zürich, by year."}], query="zurich")["items"][0]["snippet"] == "Rents in Zürich, by year."


def test_a_projects_claim_is_found_by_the_keys_of_its_values(tmp_path):
    """The keys are in the manifest, or in the claim's file of values: a project that has no site yet is searched by them too."""
    folder = tmp_path / "curve"
    folder.mkdir()
    (folder / "end.toml").write_text('ten_year = {value = 4.2568, unit = "pct"}\ntwo_year = {value = 3.4717, unit = "pct"}\n', encoding="utf-8", newline="\n")
    (folder / "chartbook.toml").write_text(
        '[project]\nid = "acme/curve"\nname = "Curve"\n'
        '[claims.curve_at_end]\nname = "The curve at the end of the sample"\nbody = "The 10-year yield was above the 2-year."\ndata_path = "./end.toml"\n'
        '[claims.written_here]\nname = "A slope"\nbody = "It sloped up."\n[claims.written_here.data]\nslope_10y_2y = 0.79\n'
        '[claims.outside]\nname = "Not this one"\nbody = "Elsewhere."\ndata_path = "../secret.toml"\n',
        encoding="utf-8", newline="\n",
    )
    (tmp_path / "secret.toml").write_text("ten_year = 1\n", encoding="utf-8")

    def found(typed):
        said = CliRunner().invoke(main, ["search", typed, "--project-dir", str(folder), "--json"])
        assert said.exit_code == 0, said.output
        return {one["id"].rsplit("/", 1)[-1]: one["snippet"] for one in answer(said)["results"]}

    assert found("ten-year yield") == {"curve_at_end": "value ten_year"}
    assert found("ten year") == {"curve_at_end": "value ten_year"}  # and no file outside the project is read for its keys
    assert found("slope 10y") == {"written_here": "value slope_10y_2y"}
    assert list(found("10-year yield")) == ["curve_at_end"]


UNNAMED = """\
[project]
id = "acme/funding"
name = "Funding"
[scripts]
build = "echo built"
[files.repo]
path = "./repo.pdf"
[files.repo_spread]
name = "  "
path = "./repo_spread.pdf"
[files.other]
name = "Other series"
description = "Not the repo market"
path = "./other.pdf"
[claims.funding]
name = "Funding costs rose"
body = "The repo rate rose."
"""


def test_an_asset_with_no_name_is_found_by_its_key_as_its_name_as_on_the_site(tmp_path, monkeypatch):
    """A site shows an asset whose entry has no name by its key, and its search finds it by that name, first.

    ``chartbook search repo`` listed the files asset ``repo`` after a claim
    that mentions the repo rate and an asset whose description says "repo":
    with no name it was found by its ID alone, which ranks below both.
    """
    from tests.fixtures import use_site

    use_site(writer="react")
    folder = tmp_path / "funding"
    folder.mkdir()
    (folder / "chartbook.toml").write_text(UNNAMED, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# Funding\n", encoding="utf-8", newline="\n")
    for name in ("repo", "repo_spread", "other"):
        (folder / f"{name}.pdf").write_bytes(b"%PDF-1.4 " + name.encode())
    monkeypatch.chdir(folder)
    runner = CliRunner()
    built = runner.invoke(main, ["docs", "build", "-f", str(tmp_path / "site")])
    assert built.exit_code == 0, built.output
    said = (tmp_path / "site" / "site.js").read_text(encoding="utf-8")
    on_the_site = {record["id"]: record["name"] for record in json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))["records"]}
    assert on_the_site["acme/funding:file/repo"] == "repo" and on_the_site["acme/funding:file/repo_spread"] == "repo_spread"

    found = runner.invoke(main, ["search", "repo", "--project-dir", str(folder), "--json"])
    assert found.exit_code == 0, found.output
    # Names that begin with it, in the order of the alphabet; then the claim that says it; then the description
    assert [one["id"].rpartition(":")[2] for one in answer(found)["results"]] == ["file/repo", "file/repo_spread", "claim/funding", "file/other"]
    # What it prints of each is as it was: the entry gave no name
    assert not any((one["name"] or "").strip() for one in answer(found)["results"][:2])


def test_records_with_no_name_rank_by_the_last_part_of_their_id():
    records = [
        {"kind": "claim", "id": "a:claim/said", "pipeline": "a", "name": "Said", "body": "The repo rate rose."},
        {"kind": "dataframe", "id": "a:dataframe/repo", "pipeline": "a", "name": None},
        {"kind": "chart", "id": "a:chart/repo.daily", "pipeline": "a"},
        {"kind": "pipeline", "id": "b/repo", "description": "a pipeline is not named by its ID"},
    ]
    assert [one["id"] for one in search_records(records, query="repo")["items"]] == ["a:dataframe/repo", "a:chart/repo.daily", "a:claim/said", "b/repo"]


def test_a_dataset_is_found_by_its_id_with_its_kind_or_without(tmp_path):
    """A site's page writes ``data.load("demo/pipe:gdp")`` and ``chartbook search`` prints ``demo/pipe:dataframe/gdp``: either is the dataset's ID.

    ``chartbook search demo/pipe:gdp`` said that nothing matches.
    """
    proj = tmp_path / "demo_pipe"
    proj.mkdir()
    (proj / "chartbook.toml").write_text(
        '[project]\nid = "demo/pipe"\nname = "Demo"\n[dataframes.gdp]\nname = "Real GDP"\npath = "gdp.parquet"\n'
        '[charts.gdp]\nname = "A chart"\npath = "gdp.html"\n',
        encoding="utf-8", newline="\n",
    )
    for typed in ("demo/pipe:gdp", "demo/pipe:dataframe/gdp", "Demo/Pipe:GDP"):
        found = CliRunner().invoke(main, ["search", typed, "--project-dir", str(proj), "--json"])
        assert found.exit_code == 0, found.output
        assert [one["id"] for one in answer(found)["results"]] == ["demo/pipe:dataframe/gdp"], typed
    # Records as a site has them, the dataset's ID without its kind: found alike, and letters never across the pipeline's name
    as_a_site = [
        {"kind": "Dataframe", "id": "acme/funding:other", "pipeline": "acme/funding", "name": "Other series"},
        {"kind": "Chart", "id": "acme/funding:chart/other", "pipeline": "acme/funding", "name": "A chart"},
    ]
    assert [one["id"] for one in search_records(as_a_site, query="acme/funding:dataframe/other")["items"]] == ["acme/funding:other"]
    assert [one["id"] for one in search_records(as_a_site, query="acme/funding:other")["items"]] == ["acme/funding:other"]
    assert search_records(as_a_site, query="unit")["items"] == []
