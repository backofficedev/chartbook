"""Tests for universal ``cb:<ref>`` cross-linking, backlinks, and writers (Slice 1)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import check, crosslinks, index
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.writers.react import ReactWriter
from chartbook.writers.sphinx import SphinxWriter
from chartbook.writers.stored import inert_markdown


# --- Extraction, math/code masking, MyST directive fences, query parsing -----


def test_extract_links_handles_inline_reference_autolink_and_ignores_code_and_math():
    md = """\
See [the data](cb:dataframe/fred), [Exhibit 1](cb:chart/ex1), and <cb:note/method>.
Also [ref style][f].

Ignore inline code `[nope](cb:missing)` and `$a[0](cb:math_fake)$`.

$$
f(x) = [x](cb:display_math_fake)
$$

```python
x = "[nope](cb:code_fence_fake)"
```

```{math}
y = [z](cb:myst_math_fake)
```

```{note}
Inside a MyST note directive, [this link](cb:model/ar1) MUST be found!
```

<!-- [commented](cb:comment_fake) -->

[f]: cb:dataframe/fred#dgs10?as=bps&tol=0.5
"""
    found = crosslinks.extract_links(md)
    hrefs = [lnk.raw_href for lnk in found]
    assert hrefs == [
        "cb:dataframe/fred",
        "cb:chart/ex1",
        "cb:note/method",
        "cb:dataframe/fred#dgs10?as=bps&tol=0.5",
        "cb:model/ar1",
    ]
    assert all(lnk.error is None for lnk in found)
    # Exact line numbers
    assert found[0].line == 1
    assert found[3].line == 2
    assert found[3].query == {"as": "bps", "tol": "0.5"}
    assert found[3].ref.kind == "dataframe" and found[3].ref.part == "dgs10"
    assert found[4].ref.kind == "model" and found[4].ref.name == "ar1"


def test_parse_cb_href_rejects_unknown_query_and_bad_refs():
    with pytest.raises(crosslinks.CrosslinkError, match="Unknown query parameter"):
        crosslinks.parse_cb_href("cb:fred?foo=bar")
    with pytest.raises(crosslinks.CrosslinkError, match="Duplicate query parameter"):
        crosslinks.parse_cb_href("cb:fred?tol=0.1&tol=0.2")
    with pytest.raises(crosslinks.CrosslinkError, match="Empty reference"):
        crosslinks.parse_cb_href("cb:?tol=0.1")


@pytest.mark.parametrize("name", ["Rates, Spreads", "A & B <b>x</b> [y](z) *s* `c`"])
def test_a_project_that_cites_something_is_named_as_it_is_written(name):
    """Under "Cited By", the README of a project called `Rates, Spreads` was `Rates and #44; Spreads`: its name from a store, made text twice."""
    import html

    citing = {"kind": "Pipeline", "version": "x", "id": "acme/spreads", "name": name, "location": {"kind": "store"}, "assets": [], "snapshots": []}
    cited = {"kind": "Claim", "version": "x", "id": "acme/rates:claim/ten", "pipeline": "acme/rates", "name": "ten", "ref": {"kind": "claim", "name": "ten"}, "location": {"kind": "store"}, "cited_by": ["acme/spreads"]}
    writer = SphinxWriter({"records": [citing, cited]})
    (line,) = [one for one in writer.cited_by_section(cited, writer.page_path(cited)).splitlines() if one.startswith("- ")]
    label = line[line.index("[") + 1 : line.index("](")]
    assert html.unescape(label) == {"Rates, Spreads": "Rates, Spreads"}.get(name, "A and B \u2039b\u203ax\u2039/b\u203a [y](z) *s* \u2018c\u2018")
    assert not set("<>[]*`") & set(label)  # and nothing in it is read as markup


def test_untrusted_stored_inert_markdown_resolves_only_trusted_cb_links():
    raw = "See [FRED](cb:fred), [Bad](cb:evil_missing), and [Web](https://example.org)."
    # Without callback, cb: links degrade cleanly to plain text while web links stay
    plain = inert_markdown(raw)
    assert "cb:" not in plain
    assert '<a href="https://example.org">' in plain
    # With trusted callback, valid cb: link resolves and unknown cb: degrades to plain text
    resolved = inert_markdown(
        raw,
        resolve_cb=lambda href: "../dataframes/p/fred.html" if href == "cb:fred" else None,
    )
    assert '<a href="../dataframes/p/fred.html">FRED</a>' in resolved
    assert "evil_missing" not in resolved
    assert "Bad" in resolved


# --- Integration: check_crosslinks, index backlinks, Sphinx & React ----------


def test_crosslinks_check_backlinks_sphinx_and_react(pipeline_project_with_notes, tmp_path):
    project = pipeline_project_with_notes
    # Add a note that cites dataframe_0 and chart_0 via cb: links
    notes_dir = project / "docs_src"
    note_file = notes_dir / "note1.md"
    note_file.write_text(
        "# Methodology Note\n\n"
        "Built from [the main dataset](cb:dataframe/dataframe_0) and plotted in [Chart 0](cb:chart/chart_0_0).\n"
        "Also checks [a specific column](cb:dataframe/dataframe_0#col_a) and [this note](cb:note/note1).\n",
        encoding="utf-8",
    )
    # Add a site page citing note1 and dataframe_0
    site_dir = project / "docs_src" / "site"
    site_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "guide.md").write_text(
        "# Guide\n\nRead [Methodology](cb:note/note1) and [Data](cb:dataframe/dataframe_0).\n",
        encoding="utf-8",
    )
    # Declare series col_a on dataframe_0 so cb:dataframe_0#col_a validates cleanly
    toml_path = project / "chartbook.toml"
    toml_path.write_text(
        toml_path.read_text(encoding="utf-8")
        + "\n[dataframes.dataframe_0.series.col_a]\nname = 'Col A'\nunit = 'pct'\n",
        encoding="utf-8",
    )

    manifest = load_manifest(project)
    assert check.check_crosslinks(manifest, project) == []

    # Build index and confirm links_out & cited_by backlinks are populated
    built = index.build_index(manifest)
    by_id = {r["id"]: r for r in built["records"]}
    pid = manifest["project"]["id"]
    df_rec = by_id[f"{pid}:dataframe_0"]
    chart_rec = by_id[f"{pid}:chart/chart_0_0"]
    note_rec = by_id[f"{pid}:note/note1"]

    assert f"{pid}:note/note1" in df_rec["cited_by"]
    assert f"{pid}:site/guide.md" in df_rec["cited_by"]
    assert f"{pid}:note/note1" in chart_rec["cited_by"]
    assert f"{pid}:site/guide.md" in note_rec["cited_by"]
    assert f"{pid}:note/note1" not in note_rec.get("cited_by", [])  # no self-citation

    # Sphinx rewriting produces relative .md paths (and raw HTML <a href="...html#part"> for #part)
    sw = SphinxWriter(built, theme="pipeline")
    rewritten = sw.rewrite_cb(note_file.read_text(encoding="utf-8"), "cb/note1.md", pid)
    assert "](dataframes/notes_pipeline/dataframe_0.md)" in rewritten
    assert "](charts/notes_pipeline.chart_0_0.md)" in rewritten
    # A dataframe's page has no place of its own for a column
    assert "[a specific column](dataframes/notes_pipeline/dataframe_0.md)" in rewritten
    cited_md = sw.cited_by_section(df_rec, sw.dataframe_page_path(df_rec))
    assert "## Cited By" in cited_md and "note1.md" in cited_md

    # ReactWriter emits cb_links route payloads, Note views, cited_by, and series_meta
    shell_dir = tmp_path / "shell"
    (shell_dir / "vendor").mkdir(parents=True)
    for rel in ("index.html", "vendor/myst.js", "vendor/plotly.min.js", "vendor/widgets.js"):
        (shell_dir / rel).write_text("ok", encoding="utf-8")
    out_dir = tmp_path / "react_out"
    rw = ReactWriter(built, theme="pipeline")
    rw.write(out_dir, shell=shell_dir)
    site_js = (out_dir / "site.js").read_text(encoding="utf-8")
    payload = json.loads(site_js.split("window.__CHARTBOOK__=", 1)[1].rstrip(";\n"))
    views_by_id = {v["id"]: v for v in payload["records"]}
    assert f"{pid}:note/note1" in views_by_id
    note_view = views_by_id[f"{pid}:note/note1"]
    assert note_view["cb_links"]["cb:dataframe/dataframe_0"]["to"] == "/p/$pipe/data/$name"
    assert note_view["cb_links"]["cb:dataframe/dataframe_0#col_a"]["search"] == {"tab": "columns", "part": "col_a"}
    assert note_view["cb_links"]["cb:note/note1"]["to"] == "/p/$pipe/note/$name"
    df_view = views_by_id[f"{pid}:dataframe_0"]
    assert f"{pid}:note/note1" in df_view["cited_by"]
    assert df_view["series_meta"]["col_a"]["unit"] == "pct"


def test_broken_crosslinks_and_undeclared_deps_reported(pipeline_project_with_notes):
    project = pipeline_project_with_notes
    note_file = project / "docs_src" / "note1.md"
    note_file.write_text(
        "Broken [missing](cb:chart/does_not_exist) and [undeclared](cb:other_pipe:dataframe/df).\n",
        encoding="utf-8",
    )
    manifest = load_manifest(project)
    problems = check.check_crosslinks(manifest, project)
    messages = "\n".join(p.message for p in problems)
    assert "does_not_exist" in messages
    assert "not declared in [dependencies]" in messages


def test_a_link_into_a_path_dependency_finds_what_it_declares(tmp_path):
    # check looked names up by kind ("chart") in a table keyed by table ("charts"), so every
    # cb: link into a dependency's folder was called broken; claims in [project] includes files too
    upstream = tmp_path / "rates"
    (upstream / "claims").mkdir(parents=True)
    (upstream / "chartbook.toml").write_text(
        '[project]\nid = "acme/rates"\nincludes = ["./claims/*.toml"]\n\n'
        '[charts.curve]\npath = "./curve.html"\n\n'
        '[claims.inline_claim]\nbody = "Inline."\n',
        encoding="utf-8",
    )
    (upstream / "claims" / "more.toml").write_text('[claims.filed_claim]\nbody = "In a file."\n', encoding="utf-8")
    report = tmp_path / "report"
    report.mkdir()
    (report / "README.md").write_text("# Report\n", encoding="utf-8")
    (report / "chartbook.toml").write_text(
        '[project]\nid = "acme/report"\n\n'
        '[dependencies]\n"acme/rates" = { path = "../rates" }\n\n'
        '[notes.n]\npath = "./n.md"\n',
        encoding="utf-8",
    )
    note = report / "n.md"

    def problems(text):
        note.write_text(text, encoding="utf-8")
        return [p.message for p in check.check_crosslinks(load_manifest(report), report)]

    assert problems(
        "[c](cb:acme/rates:chart/curve) [i](cb:acme/rates:claim/inline_claim) [f](cb:acme/rates:claim/filed_claim)\n"
    ) == []
    found = problems("[x](cb:acme/rates:chart/no_such_chart)\n")
    assert len(found) == 1 and "chart 'no_such_chart' is not declared in dependency 'acme/rates'" in found[0]


# ---- round 3 review, 2026-12-12: no quadratic or recursive reading -------------------------------


def test_many_pictures_on_one_line_are_read_once():
    import time

    text = "![a](cb:chart/x) " * (200_000 // 17)
    started = time.monotonic()
    embeds = crosslinks.extract_embeds(text)
    assert time.monotonic() - started < 8  # linear: well under a second here; the quadratic reading took 38 s (a slow CI runner may take a few)
    assert len(embeds) == 200_000 // 17 and all(e.prefix == "" and not e.is_block for e in embeds)


def test_a_block_in_a_quote_still_has_its_prefix():
    (embed,) = crosslinks.extract_embeds("> ![a](cb:chart/x)\n")
    assert embed.is_block and embed.prefix == "> "


def test_deeply_nested_directives_are_read_without_recursion():
    text = ":::{note}\n" * 2000 + "See [x](cb:chart/x).\n"
    (link,) = crosslinks.extract_links(text)
    assert link.ref_text == "chart/x"
    # a code fence inside a directive is still code, at any depth
    nested = "::::{note}\n:::{tip}\n[w](cb:chart/w)\n```\n[y](cb:chart/y)\n```\n:::\n::::\n[z](cb:chart/z)\n"
    assert [l.ref_text for l in crosslinks.extract_links(nested)] == ["chart/w", "chart/z"]
    assert len(crosslinks.blank_non_prose(nested)) == len(nested)


def test_many_fences_left_open_are_read_once():
    import time

    started = time.monotonic()
    crosslinks.blank_non_prose(":::{note}\n" * 50_000)
    crosslinks.blank_non_prose("```\n" * 50_000)
    crosslinks.blank_non_prose("````\n```\n" * 25_000)
    assert time.monotonic() - started < 8  # the quadratic reading took 20 s


# ---- round 4 review, 2026-12-12: long fences left open, then many short closers --------------------


def test_long_fences_never_closed_by_short_closers_are_read_in_linear_time():
    import time

    n = 24_000
    text = "::::::::::{note}\n" * n + ":::\n" * n  # about 0.5 MB
    assert len(text) > 500_000
    started = time.monotonic()
    blanked = crosslinks.blank_non_prose(text)
    assert time.monotonic() - started < 8  # a slow CI runner took 1.08 s once (2026-12-12): the bound is what tells linear from quadratic
    assert len(blanked) == len(text)


def test_first_at_least_finds_the_first_long_enough_closer():
    import random

    rng = random.Random(4)
    for _ in range(300):
        values = [rng.randint(3, 12) for _ in range(rng.randint(0, 40))]
        tree = crosslinks._FirstAtLeast(values)
        for start in range(len(values) + 2):
            for least in (3, 5, 8, 12, 13):
                want = next((k for k in range(start, len(values)) if values[k] >= least), -1)
                assert tree.find(start, least) == want


def test_a_build_of_the_site_says_once_that_links_are_broken_and_builds(tmp_path, monkeypatch):
    """`docs build` drew a page whose links led nowhere without a word, and only `run --check` said so."""
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "react")  # Sphinx has a warning of its own for each
    monkeypatch.delenv("CHARTBOOK_SITE_THEME", raising=False)
    folder = tmp_path / "x"
    folder.mkdir()
    (folder / "chartbook.toml").write_text(
        '[project]\nid = "acme/x"\nname = "X"\n[dataframes.a]\npath = "a.csv"\ndocs = "See [b](cb:chart/b)."\n[notes.n]\npath = "n.md"\n',
        encoding="utf-8", newline="\n",
    )
    (folder / "a.csv").write_text("i\n1\n", encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# X\n\n[a](cb:dataframe/a), [gone](cb:dataframe/gone)\n", encoding="utf-8", newline="\n")
    (folder / "n.md").write_text("# N\n\n[one](cb:chart/one)\n\n[two](cb:chart/two)\n\n[three](cb:chart/three)\n\n[a](cb:dataframe/a)\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["docs", "build", "-f"])
    assert result.exit_code == 0 and "Built the site" in result.output, result.output
    said = result.output.splitlines()
    at = said.index("Warning: 5 broken `cb:` links: README.md:3, chartbook.toml:6, n.md:3 and 2 more.")
    assert [line.strip() for line in said[at + 1:at + 3]] == ["To see each:", "chartbook run --check"] and result.output.count("cb:") == 1
    checked = CliRunner().invoke(main, ["run", "--check"])
    assert checked.exit_code == 1 and all(name in checked.output for name in ("cb:dataframe/gone", "cb:chart/b", "cb:chart/one", "cb:chart/two", "cb:chart/three")), checked.output

    # Mended, nothing is said
    (folder / "README.md").write_text("# X\n\n[a](cb:dataframe/a)\n", encoding="utf-8", newline="\n")
    (folder / "n.md").write_text("# N\n", encoding="utf-8", newline="\n")
    manifest = folder / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("cb:chart/b", "cb:dataframe/a"), encoding="utf-8", newline="\n")
    again = CliRunner().invoke(main, ["docs", "build"])
    assert again.exit_code == 0 and "broken" not in again.output, again.output
