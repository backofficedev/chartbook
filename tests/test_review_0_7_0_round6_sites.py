"""Review round 6 of 0.7.0: the built sites (Sphinx and React) show tables and claims as they are.

D1 grouped values flattened by "/"; D2 Tables and Claims in the Sphinx
navigation; D3 a .md table's cb: links and math; D4 only drawable embeds count
toward the cap of fifty; D5 a value's row has its part as id, and a link to a
value has a title; D6 a keyed table's page names its key columns, draws its
rows once, and its embed heads a column with its unit; D7 a review of another
hash is "stale"; D8 \\textbf and \\textit in a .tex table are <strong> and <em>.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from chartbook import crosslinks, index, texir
from chartbook.manifest import load_manifest
from chartbook.writers.react import ReactWriter
from chartbook.writers.sphinx import SphinxWriter
from chartbook.writers.values import fmt_num, leaves, part_title, value_row

from tests.test_live_embeds import _paper, _with_dependency


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _add(folder: Path, toml: str) -> None:
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    _write(folder / "chartbook.toml", raw + "\n" + toml)


def _site(tmp_path: Path) -> tuple[Path, dict]:
    """The paper pipeline with a grouped claim, a table keyed by two columns, a .md table and a grouped table."""
    folder = _paper(tmp_path)
    _write(folder / "claims" / "grouped.toml", '[ols]\nbeta = { value = 0.4213, unit = "decimal", se = 0.08 }\nr2 = 0.31\n')
    _write(folder / "tables" / "t_csv.csv", "sample,horizon,mean,n\nfull,1,1.25,100\nfull,2,1.50,90\nsub,1,0.80,40\n")
    _write(
        folder / "_output" / "t_md.md",
        "| Name | Value |\n|---|---|\n| alpha | $\\alpha = 1$ |\n| link | [ref](cb:chart/yields) |\n"
        "| cell | [1.25](cb:table/t_csv#full/1/mean) |\n| gone | [none](cb:chart/nothing) |\n"
        "| bad | $\\href{https://x}{y}$ |\n| raw | <script>alert('mdxss')</script> |\n",
    )
    _add(
        folder,
        '[claims.grouped]\nbody = "Grouped beta [0.42](#ols/beta), r2 [0.31](#ols/r2)."\ndata_path = "./claims/grouped.toml"\n\n'
        '[tables.t_csv]\npath = "./tables/t_csv.csv"\nkey_cols = ["sample", "horizon"]\nunits = { mean = "pct", n = "count" }\n\n'
        '[tables.t_md]\npath = "./_output/t_md.md"\n',
    )
    built = index.build_index(load_manifest(folder))
    return folder, built


# ---- D1 grouped values -----------------------------------------------------------


def test_values_are_flattened_by_slash_as_the_react_shell_does():
    values = {"ols": {"beta": {"value": 0.4213, "se": 0.08, "p_value": 0.001, "n": 1200}, "r2": 0.31}, "v": {"values": [1, 2], "unit": "bp"}}
    assert [p for p, _ in leaves(values)] == ["ols/beta", "ols/r2", "v"]
    row = value_row("ols/beta", values["ols"]["beta"])
    assert row == {"part": "ols/beta", "value": "0.4213", "unit": "", "details": ["SE 0.08", "p = 0.001", "n = 1,200"]}
    assert value_row("v", values["v"])["value"] == "[1, 2]" and value_row("v", values["v"])["unit"] == "bp"
    assert fmt_num(0.00001234) == "0.00001234" and fmt_num(2.0) == "2"


def test_a_sphinx_claim_page_lists_a_grouped_value_row_by_row(tmp_path):
    _, built = _site(tmp_path)
    page = SphinxWriter(built, theme="pipeline").claim_page("acme/paper:claim/grouped")
    assert "{'beta'" not in page and "{&#x27;beta" not in page
    assert '<tr id="ols/beta"><td><code>#ols/beta</code></td><td>0.4213</td><td>decimal</td><td>SE 0.08</td></tr>' in page
    assert '<tr id="ols/r2"><td><code>#ols/r2</code></td><td>0.31</td>' in page


def test_a_sphinx_table_page_lists_a_grouped_value_row_by_row(tmp_path):
    folder = _paper(tmp_path)
    page = SphinxWriter(index.build_index(load_manifest(folder)), theme="pipeline").table_page("acme/paper:table/t2")
    assert "{'beta'" not in page
    assert '<tr id="ols/beta"><td><code>#ols/beta</code></td><td>0.42</td><td></td><td>SE 0.08 · p = 0.001</td></tr>' in page


# ---- D2 navigation ---------------------------------------------------------------


def test_the_sphinx_front_page_lists_tables_and_claims(tmp_path):
    _, built = _site(tmp_path)
    page = SphinxWriter(built, theme="pipeline").pipeline_page("acme/paper")
    tables = re.search(r":caption: Pipeline Tables[^\n]*\n(.*?)```", page, re.S)
    claims = re.search(r":caption: Pipeline Claims[^\n]*\n(.*?)```", page, re.S)
    assert tables and "cb/tables/acme--paper/t_csv.md" in tables.group(1) and "cb/tables/acme--paper/t2.md" in tables.group(1)
    assert claims and "cb/claims/acme--paper/grouped.md" in claims.group(1) and "cb/claims/acme--paper/fit.md" in claims.group(1)


def test_a_pipeline_with_no_table_or_claim_has_no_empty_toctree(tmp_path):
    from tests.test_texir import _pipeline

    folder = _pipeline(tmp_path / "paper")
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    _write(folder / "chartbook.toml", raw.split("[claims.fit]")[0])
    page = SphinxWriter(index.build_index(load_manifest(folder)), theme="pipeline").pipeline_page("acme/paper")
    assert "Pipeline Tables" not in page and "Pipeline Claims" not in page


# ---- D3 a .md table's links and math ---------------------------------------------


def test_a_sphinx_md_table_resolves_its_cb_links_and_draws_its_math_safely(tmp_path):
    _, built = _site(tmp_path)
    writer = SphinxWriter(built, theme="pipeline")
    out = writer.rewrite_cb("![T](cb:table/t_md)\n", "index.md", "acme/paper")
    assert "cb:" not in out.replace('href="cb/tables', "")  # no cb: href is left
    assert '<a href="cb/charts/acme--paper.yields.html">ref</a>' in out
    assert '<a href="cb/tables/acme--paper/t_csv.html#full/1/mean" title="full/1/mean = 1.25 pct' in out
    assert "<td>none</td>" in out  # a name this site has not: its words
    assert '<span class="math notranslate nohighlight">\\(\\alpha = 1\\)</span>' in out
    # math with a command a renderer would follow is its text, never given to MathJax
    assert "\\href" in out and 'nohighlight">\\(\\href' not in out
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert 'class="mathjax_ignore tex2jax_ignore"' in out  # nothing else in the table is read by MathJax


def test_the_react_site_gives_a_md_table_its_cb_links(tmp_path):
    _, built = _site(tmp_path)
    writer = ReactWriter(built, theme="pipeline")
    record = {r["id"]: r for r in built["records"]}["acme/paper:table/t_md"]
    view: dict = {}
    writer._table(record, view, tmp_path / "html")
    links = view["md_cb_links"]
    assert links["cb:chart/yields"]["to"] == "/p/$pipe/chart/$name"
    cell = links["cb:table/t_csv#full/1/mean"]
    assert cell["search"] == {"part": "full/1/mean"} and "1.25 pct" in cell["tooltip"]
    assert "cb:chart/nothing" not in links


def test_math_html_keeps_the_texir_rule():
    assert texir.math_html("x^2") == '<span class="math notranslate nohighlight">\\(x^2\\)</span>'
    assert texir.math_html("\\def\\x{1}") == "$\\def\\x{1}$"
    assert texir.math_html("a<b") == '<span class="math notranslate nohighlight">\\(a&lt;b\\)</span>'


# ---- D4 the cap counts drawable embeds alone ---------------------------------------


def test_two_dependency_embeds_and_fifty_local_draw_fifty_in_sphinx(tmp_path):
    folder = _with_dependency(tmp_path)
    writer = SphinxWriter(index.build_index(load_manifest(folder)), theme="pipeline")
    text = "\n\n".join(["![d](cb:acme/up:table/upt)"] * 2 + ["![Y](cb:chart/yields)"] * 50) + "\n"
    started = time.monotonic()
    out = writer.rewrite_cb(text, "index.md", "acme/paper")
    assert time.monotonic() - started < 8
    assert out.count("<iframe") == 50
    assert out.count("pinned dependency acme/up") == 2


def test_a_note_or_an_unknown_name_uses_none_of_the_cap_in_sphinx(tmp_path):
    folder = _paper(tmp_path)
    writer = SphinxWriter(index.build_index(load_manifest(folder)), theme="pipeline")
    text = "\n\n".join(["![x](cb:chart/missing)"] * 3 + ["![Y](cb:chart/yields)"] * 50) + "\n"
    assert writer.rewrite_cb(text, "index.md", "acme/paper").count("<iframe") == 50


def test_rewrite_embeds_counts_only_what_is_drawable():
    text = "\n\n".join(["![n](cb:note/n)"] * 5 + ["![c](cb:chart/a)"] * 50)
    seen: list = []
    crosslinks.rewrite_embeds(text, lambda e, b: seen.append(b) or "x", drawable=lambda e: e.ref_text != "note/n")
    assert seen[:5] == [False] * 5 and seen.count(True) == crosslinks.MAX_EMBEDS_PER_PAGE


# ---- D5 value rows have ids, value links have titles --------------------------------


def test_a_value_link_lands_on_its_row_and_shows_the_value(tmp_path):
    _, built = _site(tmp_path)
    writer = SphinxWriter(built, theme="pipeline")
    claim = writer.claim_page("acme/paper:claim/grouped")
    link = re.search(r'<a href="grouped\.html#ols/beta"( title="[^"]*")?>0\.42</a>', claim)
    assert link and link.group(1) and "0.4213 decimal" in link.group(1) and "SE 0.08" in link.group(1)
    assert 'id="ols/beta"' in claim  # where the link lands
    page = writer.rewrite_cb("[1.25](cb:table/t_csv#full/1/mean) and [it](cb:table/t2#ols/beta)\n", "index.md", "acme/paper")
    assert 'href="cb/tables/acme--paper/t_csv.html#full/1/mean" title="full/1/mean = 1.25 pct' in page
    assert 'href="cb/tables/acme--paper/t2.html#ols/beta" title="ols/beta = 0.42 · SE 0.08 · p = 0.001' in page
    table = writer.table_page("acme/paper:table/t_csv")
    assert '<tr id="full/1">' in table and '<tr id="sub/1">' in table


def test_a_part_with_odd_characters_is_escaped_in_its_id_and_encoded_in_the_href():
    title = part_title({"values": {"a b": {"<x>": 1}}}, "a b/<x>")
    assert title == "a b/<x> = 1"
    from chartbook.writers.sphinx import _FRAGMENT_SAFE
    from urllib.parse import quote

    assert quote("a b/<x>", safe=_FRAGMENT_SAFE) == "a%20b/%3Cx%3E"


def test_the_react_site_titles_a_link_to_a_table_cell_and_a_grouped_claim_part(tmp_path):
    _, built = _site(tmp_path)
    writer = ReactWriter(built, theme="pipeline")
    cell = writer._resolve_cb_route(crosslinks.link_from_href("cb:table/t_csv#full/2/mean"), "acme/paper")
    assert cell["tooltip"].startswith("full/2/mean = 1.5 pct")
    part = writer._resolve_cb_route(crosslinks.link_from_href("cb:claim/grouped#ols/beta"), "acme/paper")
    assert part["tooltip"].startswith("ols/beta = 0.4213 decimal · SE 0.08")


# ---- D6 a keyed table's page -------------------------------------------------------


def test_a_keyed_table_page_names_its_key_columns_and_draws_its_rows_once(tmp_path):
    _, built = _site(tmp_path)
    writer = SphinxWriter(built, theme="pipeline")
    page = writer.table_page("acme/paper:table/t_csv")
    assert "## Table (keyed by `sample`, `horizon`)" in page and "key_col =" not in page
    assert page.count("<th>mean (pct)</th>") == 1  # one table, not the embed's and the page's
    assert "cb-embed-rows" not in page
    embed = writer.rewrite_cb("![T](cb:table/t_csv)\n", "index.md", "acme/paper")
    assert "<th>mean (pct)</th>" in embed and "<th>n (count)</th>" in embed and "<th>sample</th>" in embed


# ---- D7 review words ---------------------------------------------------------------


def test_a_review_of_another_hash_is_stale_and_one_of_no_asset_unmatched(tmp_path):
    _, built = _site(tmp_path)
    writer = SphinxWriter(built, theme="pipeline")
    claim_id = "acme/paper:claim/grouped"
    for status in ("stale", "unmatched", "fresh"):
        writer.records[f"acme/paper:review/{status}"] = {
            "kind": "Review", "id": f"acme/paper:review/{status}", "asset": claim_id, "status": status,
            "current": status == "fresh", "target_hash": "sha256:abcdef", "fields": {"reviewer": status},
        }
    section = writer.reviews_section(writer.records[claim_id])
    assert "historical" not in section
    for word in ("stale", "unmatched", "current"):
        assert word in section


# ---- D8 bold and italic in a .tex table --------------------------------------------


def test_bold_and_italic_are_kept_as_safe_runs():
    ir = texir.parse(
        rb"\begin{tabular}{lc}" b"\n"
        rb"\textbf{Bold} \& <b>tag</b> & \textit{it} \\" b"\n"
        rb"\emph{e}$^{**}$ & \textbf{$x$ y} \\" b"\n"
        rb"\end{tabular}"
    )
    assert texir.well_formed(ir)
    first, second = ir["rows"]
    assert first["cells"][0]["runs"] == [{"t": "b", "v": "Bold"}, {"t": "text", "v": " & <b>tag</b>"}]
    assert first["cells"][1]["runs"] == [{"t": "i", "v": "it"}]
    assert second["cells"][0]["runs"] == [{"t": "i", "v": "e"}, {"t": "sup", "v": "**"}]
    html = texir.to_html(ir)
    assert "<strong>Bold</strong> &amp; &lt;b&gt;tag&lt;/b&gt;" in html and "<em>it</em>" in html
    assert "<b>" not in html
    # a stored IR with any other run type is still refused
    bad = {"columns": ["l"], "rows": [{"section": "body", "cells": [{"runs": [{"t": "html", "v": "<b>x</b>"}]}]}]}
    assert not texir.well_formed(bad)
