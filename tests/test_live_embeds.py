"""Live embeds ``![caption](cb:...)`` and the frame policy of a store's ``.html`` exhibits (0.7.0, spec §5).

A picture whose address is ``cb:`` and stands alone on its line draws the
asset in place: a chart in a sandboxed frame, a ``.tex`` table from its IR, a
claim's or table's values. Anywhere else it is a link. A write-up from a store
keeps an embed only in canonical form, its alt text inert.
"""

import json
import re
from pathlib import Path

from click.testing import CliRunner

from chartbook import crosslinks, framepolicy, index
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.writers.sphinx import SphinxWriter
from chartbook.writers.stored import inert_markdown

from tests.test_texir import _pipeline


# ---- the frame policy ------------------------------------------------------------


def test_the_policy_goes_first_once():
    page = b"<html><head></head><body>x</body></html>"
    once = framepolicy.with_policy(page)
    assert once.startswith(framepolicy.META.encode("utf-8"))
    assert framepolicy.with_policy(once) == once
    assert once.endswith(page)


def test_after_a_byte_order_mark():
    page = b"\xef\xbb\xbf<html></html>"
    once = framepolicy.with_policy(page)
    assert once.startswith(b"\xef\xbb\xbf" + framepolicy.META.encode("utf-8"))
    assert framepolicy.with_policy(once) == once


def test_a_file_that_writes_the_mark_later_still_gets_the_policy_first():
    """Only the file's first bytes say it has the policy: the words anywhere else are the file's own."""
    page = ("<html>" + framepolicy.META + "</html>").encode("utf-8")
    assert framepolicy.with_policy(page).startswith(framepolicy.META.encode("utf-8") + b"\n<html>")


def test_the_policy_reaches_nothing_outside_the_frame():
    policy = framepolicy.UNTRUSTED_IFRAME_POLICY
    assert "default-src 'none'" in policy and "connect-src 'none'" in policy
    assert "http" not in policy and "'self'" not in policy
    # Plotly's WebGL charts and Vega make code from text, which no more leaves the frame than what they are given as text
    assert "script-src 'unsafe-inline' 'unsafe-eval';" in policy


def test_only_html_in_a_store_built_site_needs_it(tmp_path, monkeypatch):
    monkeypatch.delenv("CHARTBOOK_UNTRUSTED_SOURCE", raising=False)
    assert not framepolicy.needs_policy(tmp_path / "a.html")
    monkeypatch.setenv("CHARTBOOK_UNTRUSTED_SOURCE", "1")
    assert framepolicy.needs_policy(tmp_path / "a.HTML") and framepolicy.needs_policy(tmp_path / "a.htm")
    assert not framepolicy.needs_policy(tmp_path / "a.png")


def test_copy_with_policy(tmp_path):
    source = tmp_path / "a.html"
    source.write_bytes(b"<p>x</p>")
    size = framepolicy.copy_with_policy(source, tmp_path / "out" / "a.html")
    written = (tmp_path / "out" / "a.html").read_bytes()
    assert size == len(written) and written.startswith(framepolicy.META.encode("utf-8"))


# ---- finding embeds ---------------------------------------------------------------


def _route(link):
    return {"to": "/p/$pipe/chart/$name", "params": {"pipe": "acme--paper", "name": link.ref_text}}


def test_the_react_map_gives_each_href_once_and_leaves_where_it_stands_to_the_shell():
    """The shell reads the tree it draws (web/src/embedBudget.ts): the map says only what each href is."""
    text = "![Yields](cb:chart/yields)\n\nSee ![the fit](cb:claim/fit) here.\n\n![Yields](cb:chart/yields)\n"
    embeds = crosslinks.build_react_cb_embeds(text, _route)
    assert set(embeds) == {"cb:chart/yields", "cb:claim/fit"}
    for entry in embeds.values():
        assert entry["drawable"] is True and "block" not in entry and "blocks" not in entry


def test_a_page_lists_every_href_however_many():
    text = "\n\n".join(f"![c{i}](cb:chart/c{i})" for i in range(crosslinks.MAX_EMBEDS_PER_PAGE + 5))
    assert len(crosslinks.build_react_cb_embeds(text, _route)) == crosslinks.MAX_EMBEDS_PER_PAGE + 5


def test_an_embed_in_code_is_not_one():
    text = "```\n![Yields](cb:chart/yields)\n```\n\n`![x](cb:chart/x)`\n"
    assert crosslinks.build_react_cb_embeds(text, _route) == {}


def test_rewrite_embeds_replaces_each_in_place():
    text = "Intro.\n\n![Yields](cb:chart/yields)\n\n```\n![no](cb:chart/no)\n```\n"
    out = crosslinks.rewrite_embeds(text, lambda embed, block: f"<EMBED {embed.ref_text} {block}>")
    assert "<EMBED chart/yields True>" in out
    assert "![no](cb:chart/no)" in out and out.startswith("Intro.")


# ---- a write-up from a store --------------------------------------------------------


def test_a_stored_embed_is_kept_only_canonical_and_its_alt_inert():
    text = '![<img src=x onerror="alert(1)">](cb:chart/yields)\n'
    out = inert_markdown(text, resolve_cb=lambda h: "cb:acme/paper:chart/yields", resolve_cb_embed=lambda h: "cb:acme/paper:chart/yields")
    assert "](cb:acme/paper:chart/yields)" in out
    assert "<img" not in out


def test_a_stored_embed_that_resolves_to_nothing_is_its_words():
    out = inert_markdown("![Yields](cb:chart/missing)\n", resolve_cb=lambda h: None, resolve_cb_embed=lambda h: None)
    assert "cb:" not in out and "Yields" in out


def test_a_stored_picture_with_no_resolver_is_its_words():
    out = inert_markdown("![Yields](cb:chart/yields)\n")
    assert "cb:" not in out and "Yields" in out


def test_a_resolver_that_returns_something_else_is_refused():
    """Only a canonical cb: href comes back as an address: a resolver's mistake is no javascript: link."""
    out = inert_markdown("![x](cb:chart/x)\n", resolve_cb_embed=lambda h: "javascript:alert(1)")
    assert "javascript:" not in out


# ---- the sites ------------------------------------------------------------------------

PAGE = """\
# paper

![Yields over time](cb:chart/yields)

![Table 2](cb:table/t2)

The fit is in ![the claim](cb:claim/fit).
"""


def _paper(tmp_path: Path) -> Path:
    folder = _pipeline(tmp_path / "paper")
    (folder / "_output" / "yields.html").write_text("<html><body>chart</body></html>\n", encoding="utf-8")
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(raw + '\n[charts.yields]\npath = "./_output/yields.html"\n', encoding="utf-8", newline="\n")
    (folder / "README.md").write_text(PAGE, encoding="utf-8", newline="\n")
    return folder


def test_sphinx_draws_each_embed_in_place(tmp_path):
    folder = _paper(tmp_path)
    built = index.build_index(load_manifest(folder))
    writer = SphinxWriter(built, theme="pipeline")
    out = writer.rewrite_cb(PAGE, "index.md", "acme/paper")
    assert 'sandbox="allow-scripts"' in out and "yields.html" in out
    assert 'class="cb-tex docutils"' in out and "OLS" in out
    # in a sentence: a link, never drawn
    assert out.count("<iframe") == 1 and "the claim" in out


def test_the_react_site_lists_its_embeds_and_the_table(tmp_path, monkeypatch):
    from tests.test_writer_mkdocs import _set_writer
    from tests.test_writer_react import _site, stand_in_shell

    folder = _paper(tmp_path)
    stand_in_shell(tmp_path, monkeypatch)
    _set_writer(folder, "react")
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    site = _site(folder / "docs")
    records = {r["id"]: r for r in site["records"]}
    pipe = records["acme/paper"]
    embeds = pipe["cb_embeds"]
    assert embeds["cb:chart/yields"]["kind"] == "Chart" and embeds["cb:chart/yields"]["drawable"] is True
    assert embeds["cb:table/t2"]["kind"] == "Table" and embeds["cb:table/t2"]["id"] == "acme/paper:table/t2"
    assert embeds["cb:claim/fit"]["kind"] == "Claim"
    table = records["acme/paper:table/t2"]
    assert table["tex"]["caption"] == [{"t": "text", "v": "OLS"}]
    assert "file" not in table  # a .tex table is drawn from its IR, never from its file
    json.dumps(site)  # the payload is plain JSON


def test_a_store_built_react_site_gives_each_html_exhibit_the_policy(tmp_path, monkeypatch):
    from tests.test_writer_mkdocs import _set_writer
    from tests.test_writer_react import stand_in_shell

    folder = _paper(tmp_path)
    stand_in_shell(tmp_path, monkeypatch)
    _set_writer(folder, "react")
    monkeypatch.chdir(folder)
    monkeypatch.setenv("CHARTBOOK_UNTRUSTED_SOURCE", "1")
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    copies = [p for p in (folder / "docs").rglob("yields*.html")]
    assert copies, "the chart's file is copied into the site"
    for copy in copies:
        assert copy.read_bytes().startswith(framepolicy.META.encode("utf-8")), copy


def test_an_html_table_is_copied_to_show_in_a_frame(tmp_path, monkeypatch):
    from tests.test_writer_mkdocs import _set_writer
    from tests.test_writer_react import _site, stand_in_shell

    folder = _paper(tmp_path)
    (folder / "_output" / "page.html").write_text("<table><tr><td>1</td></tr></table>\n", encoding="utf-8")
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(raw + '\n[tables.page]\npath = "./_output/page.html"\n', encoding="utf-8", newline="\n")
    stand_in_shell(tmp_path, monkeypatch)
    _set_writer(folder, "react")
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    table = {r["id"]: r for r in _site(folder / "docs")["records"]}["acme/paper:table/page"]
    assert table["file_kind"] == "html" and table["file"].endswith("tables/page.html")
    assert (folder / "docs" / table["file"]).is_file()


def test_a_sphinx_page_whose_only_math_is_a_tex_tables_loads_mathjax(tmp_path, monkeypatch):
    import pytest

    pytest.importorskip("sphinx")
    from tests.test_writer_mkdocs import _set_writer

    folder = _paper(tmp_path)
    tex = (folder / "_output" / "t2.tex").read_text(encoding="utf-8").replace("R2 &", "$R^2$ &")
    (folder / "_output" / "t2.tex").write_text(tex, encoding="utf-8")
    (folder / "README.md").write_text("# paper\n\n![Table 2](cb:table/t2)\n", encoding="utf-8")
    _set_writer(folder, "sphinx")
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    page = (folder / "docs" / "index.html").read_text(encoding="utf-8")
    assert 'class="cb-tex docutils"' in page and r"\(R^2\)" in page
    assert "mathjax" in page.lower()
    # and only where it is needed: a page with no math loads none
    others = [p for p in (folder / "docs").rglob("*.html") if p.name != "index.html" and "_static" not in p.parts]
    assert any("mathjax" not in p.read_text(encoding="utf-8").lower() for p in others)


# ---- found by the security review of 0.7.0 (2026-12-11) ------------------------------------


def test_the_policy_makes_the_file_inert_outside_a_sandboxed_frame():
    """A store's chart opened by its address, or framed without a sandbox, ran its scripts in the site's origin."""
    once = framepolicy.with_policy(b"<script>steal()</script>")
    head = once.split(b"\n", 1)[0].decode("utf-8")
    assert head.endswith(framepolicy.DEFUSE) and "<plaintext hidden>" in framepolicy.DEFUSE
    assert 'self===top||self.origin!=="null"' in framepolicy.DEFUSE


def test_sphinx_frames_a_chart_in_a_sandbox(tmp_path, monkeypatch):
    import pytest

    pytest.importorskip("sphinx")
    from tests.test_writer_mkdocs import _set_writer

    folder = _paper(tmp_path)
    _set_writer(folder, "sphinx")
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    frames = [line for page in (folder / "docs").rglob("*.html") if "_static" not in page.parts
              for line in page.read_text(encoding="utf-8").splitlines() if "<iframe" in line]
    assert frames and all('sandbox="allow-scripts"' in line for line in frames)


def test_a_store_built_site_copies_no_svg_table(tmp_path, monkeypatch):
    from tests.test_writer_mkdocs import _set_writer
    from tests.test_writer_react import _site, stand_in_shell

    folder = _paper(tmp_path)
    (folder / "_output" / "page.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', encoding="utf-8")
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(raw + '\n[tables.page]\npath = "./_output/page.svg"\n', encoding="utf-8", newline="\n")
    stand_in_shell(tmp_path, monkeypatch)
    _set_writer(folder, "react")
    monkeypatch.chdir(folder)
    monkeypatch.setenv("CHARTBOOK_UNTRUSTED_SOURCE", "1")
    assert CliRunner().invoke(main, ["docs", "build", "./docs", "-f"]).exit_code == 0
    table = {r["id"]: r for r in _site(folder / "docs")["records"]}["acme/paper:table/page"]
    assert "file" not in table
    assert not list((folder / "docs").rglob("page.svg"))


def test_a_site_built_again_from_a_store_gives_its_copies_the_policy(tmp_path, monkeypatch):
    """The copy memo did not know a copy without the policy from one with it."""
    from tests.test_writer_mkdocs import _set_writer
    from tests.test_writer_react import stand_in_shell

    folder = _paper(tmp_path)
    stand_in_shell(tmp_path, monkeypatch)
    _set_writer(folder, "react")
    monkeypatch.chdir(folder)
    assert CliRunner().invoke(main, ["docs", "build", "./docs", "-f"]).exit_code == 0
    monkeypatch.setenv("CHARTBOOK_UNTRUSTED_SOURCE", "1")
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    copies = list((folder / "docs").rglob("yields*.html"))
    assert copies and all(c.read_bytes().startswith(framepolicy.META.encode("utf-8")) for c in copies)


# ---- one reading of an embed, for check, React and Sphinx/MkDocs (review of PR #325) -----------------


def _drawn(text: str) -> list:
    """What rewrite_embeds draws (True) or links (False), in order."""
    seen: list = []
    crosslinks.rewrite_embeds(text, lambda embed, block: seen.append(block) or ("<figure>X</figure>" if block else "<a>x</a>"))
    return seen


def test_sphinx_reads_each_form_of_picture_the_check_and_react_read():
    for text in (
        "x\n\n![the [10y] spread](cb:chart/yields)\n",
        "x\n\n![Y](<cb:chart/yields>)\n",
        'x\n\n![Y](cb:chart/yields "a title")\n',
    ):
        out = crosslinks.rewrite_embeds(text, lambda embed, block: "<figure>X</figure>" if block else "<a>x</a>")
        assert "cb:" not in out and "<figure>X</figure>" in out, text
        assert [e.is_block for e in crosslinks.extract_embeds(text)] == [True]


def test_a_reference_style_picture_is_a_link_everywhere():
    text = "![Y][r]\n\n[r]: cb:chart/yields\n"
    assert [e.is_block for e in crosslinks.extract_embeds(text)] == [False]
    assert crosslinks.build_react_cb_embeds(text, _route) == {}  # the shell cannot tell it in the tree: no payload, a link
    out = crosslinks.rewrite_embeds(text, lambda embed, block: "<figure>X</figure>" if block else "<a>Y</a>")
    assert out.startswith("<a>Y</a>")


def test_alone_in_its_paragraph_is_alone_wherever_the_paragraph_is():
    for text in ("# H\n![Y](cb:chart/yields)\n", "![Y](cb:chart/yields)\n# H\n", "- ![Y](cb:chart/yields)\n", "> ![Y](cb:chart/yields)\n",
                 ":::{note}\n![Y](cb:chart/yields)\n:::\n"):
        assert _drawn(text) == [True], text
        assert [e.is_block for e in crosslinks.extract_embeds(text)] == [True], text
    assert _drawn("> ![Y](cb:chart/yields)\n> and more\n") == [False]


def test_a_block_put_in_place_ends_before_what_follows():
    out = crosslinks.rewrite_embeds("![Y](cb:chart/yields)\n# H\n", lambda e, b: "<figure>\nX</figure>")
    assert out == "<figure>\nX</figure>\n\n# H\n"  # an HTML block runs to a blank line: the heading stays a heading
    out = crosslinks.rewrite_embeds("> ![Y](cb:chart/yields)\n>\n> more\n", lambda e, b: "<figure>\nX</figure>")
    assert out.startswith("> <figure>\n> X</figure>\n")  # its lines stay in the quote
    out = crosslinks.rewrite_embeds(":::{note}\n![Y](cb:chart/yields)\n:::\n", lambda e, b: "<figure>X</figure>")
    assert out == ":::{note}\n<figure>X</figure>\n\n:::\n"


def test_code_is_never_rewritten():
    for text in ("x\n\n    ![Y](cb:chart/yields)\n", "```\n![Y](cb:chart/yields)\n```\n", "`![Y](cb:chart/yields)`\n"):
        assert crosslinks.rewrite_embeds(text, lambda e, b: "<figure>X</figure>") == text
        assert crosslinks.extract_embeds(text) == []


def test_sphinx_draws_the_first_fifty_alone_and_links_the_rest():
    many = "\n\n".join(["![c](cb:chart/a)"] * 60)
    assert _drawn(many).count(True) == crosslinks.MAX_EMBEDS_PER_PAGE
    assert _drawn("See ![c](cb:chart/a) here.\n\n![c](cb:chart/a)\n") == [False, True]


def test_rewrite_embeds_with_no_drawable_rule_counts_every_picture():
    # Sphinx passes its drawable rule (only what it can draw counts, as in React); with none, every embed counts
    text = "\n\n".join(["![x](cb:chart/missing)"] * 50 + ["![c](cb:chart/a)"])
    assert _drawn(text)[-1] is False


def test_a_record_with_nothing_to_draw_is_a_link():
    entry = crosslinks.build_react_cb_embeds("![n](cb:note/n)\n", lambda link: {**_route(link), "drawable": False})["cb:note/n"]
    assert entry["drawable"] is False


def test_the_texts_of_one_sphinx_page_share_the_cap():
    half = "\n\n".join(["![c](cb:chart/a)"] * 30)
    budget, seen = crosslinks.EmbedBudget(), []
    for _ in range(2):
        crosslinks.rewrite_embeds(half, lambda e, b: seen.append(b) or "x", budget=budget)
    assert seen.count(True) == crosslinks.MAX_EMBEDS_PER_PAGE


def test_a_sphinx_claim_page_draws_so_many_in_its_body_and_write_up_together(tmp_path):
    folder = _paper(tmp_path)
    half = "\n\n".join(["![Y](cb:chart/yields)"] * 30)
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    raw = raw.replace('body = "The fit."', f"body = '''\n{half}\n'''\ndocs = '''\n{half}\n'''", 1)
    (folder / "chartbook.toml").write_text(raw, encoding="utf-8", newline="\n")
    built = index.build_index(load_manifest(folder))
    page = SphinxWriter(built, theme="pipeline").claim_page("acme/paper:claim/fit")
    assert page.count("<iframe") == crosslinks.MAX_EMBEDS_PER_PAGE


def _with_table(folder: Path, name: str, file: str, content: bytes) -> None:
    (folder / "_output" / file).write_bytes(content)
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(raw + f'\n[tables.{name}]\npath = "./_output/{file}"\n', encoding="utf-8", newline="\n")


def test_sphinx_draws_a_table_from_its_display_file(tmp_path):
    from chartbook.sitefiles import copy_plan

    folder = _paper(tmp_path)
    _with_table(folder, "page", "page.html", b"<table><tr><td>1</td></tr></table>\n")
    _with_table(folder, "pic", "pic.png", b"\x89PNG\r\n\x1a\n")
    _with_table(folder, "doc", "doc.pdf", b"%PDF-1.4\n")
    built = index.build_index(load_manifest(folder))
    writer = SphinxWriter(built, theme="pipeline")
    page = writer.rewrite_cb("![T](cb:table/page)\n", "index.md", "acme/paper")
    assert '<iframe src="_static/acme--paper/tables/page.html"' in page and 'sandbox="allow-scripts"' in page
    assert '<img src="_static/acme--paper/tables/pic.png"' in writer.rewrite_cb("![T](cb:table/pic)\n", "index.md", "acme/paper")
    # A sandboxed frame shows no PDF in Chrome: the user's own site frames it with no sandbox
    pdf = writer.rewrite_cb("![T](cb:table/doc)\n", "index.md", "acme/paper")
    assert '<iframe src="_static/acme--paper/tables/doc.pdf"' in pdf and "sandbox" not in pdf
    copied = {d.relative_to(tmp_path / "site").as_posix() for _, d in copy_plan(built, tmp_path / "site")}
    assert {"_static/acme--paper/tables/page.html", "_static/acme--paper/tables/pic.png", "_static/acme--paper/tables/doc.pdf"} <= copied


def test_an_svg_table_from_a_store_is_neither_copied_nor_drawn(tmp_path, monkeypatch):
    from chartbook.sitefiles import copy_plan

    folder = _paper(tmp_path)
    _with_table(folder, "page", "page.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
    built = index.build_index(load_manifest(folder))
    monkeypatch.setenv("CHARTBOOK_UNTRUSTED_SOURCE", "1")
    assert not [d for _, d in copy_plan(built, tmp_path / "site") if d.suffix == ".svg"]
    assert "<img" not in SphinxWriter(built, theme="pipeline").rewrite_cb("![T](cb:table/page)\n", "index.md", "acme/paper")


def test_sphinx_shows_a_vector_value_as_react_does(tmp_path):
    folder = _paper(tmp_path)
    (folder / "claims" / "fit.toml").write_text('r2 = 0.3\nvec = { values = [1, 2, 3], unit = "bp" }\n', encoding="utf-8", newline="\n")
    out = SphinxWriter(index.build_index(load_manifest(folder)), theme="pipeline").rewrite_cb("![C](cb:claim/fit)\n", "index.md", "acme/paper")
    assert "None" not in out and "[1, 2, 3] bp" in out


def test_sphinx_rewrites_index_toc(tmp_path):
    folder = _paper(tmp_path)
    (folder / "docs_src" / "site").mkdir(parents=True)
    (folder / "docs_src" / "site" / "index_toc.md").write_text(
        "## Start\n\n![Y](cb:chart/yields)\n\nSee [the fit](cb:claim/fit).\n", encoding="utf-8", newline="\n"
    )
    page = SphinxWriter(index.build_index(load_manifest(folder)), theme="pipeline").pipeline_page("acme/paper")
    assert "cb:" not in page and page.count("<iframe") == 2  # index_toc's and the README's


def test_a_store_built_sphinx_page_draws_its_write_ups_embeds(tmp_path):
    folder = _paper(tmp_path)
    built = index.build_index(load_manifest(folder))
    fit = {r["id"]: r for r in built["records"]}["acme/paper:claim/fit"]
    fit["location"] = {"kind": "store"}
    fit["write_up"] = "Intro.\n\n![The table](cb:table/t2)\n"
    fit["stored"] = {"body": "In ![Y](cb:chart/yields) a sentence.\n\n![Y](cb:chart/yields)\n", "values": fit.get("values")}
    page = SphinxWriter(built, theme="pipeline").page(fit)
    assert "(picture:" not in page and "cb:" not in page
    assert 'class="cb-tex docutils"' in page and page.count("<iframe") == 1


def test_a_react_claim_draws_so_many_in_its_body_and_write_up_together(tmp_path, monkeypatch):
    from tests.test_writer_mkdocs import _set_writer
    from tests.test_writer_react import _site, stand_in_shell

    folder = _paper(tmp_path)
    half = "\n\n".join(["![Y](cb:chart/yields)"] * 30)
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    raw = raw.replace('body = "The fit."', f"body = '''\n{half}\n'''\ndocs = '''\n{half}\n'''", 1)
    (folder / "chartbook.toml").write_text(raw, encoding="utf-8", newline="\n")
    stand_in_shell(tmp_path, monkeypatch)
    _set_writer(folder, "react")
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    fit = {r["id"]: r for r in _site(folder / "docs")["records"]}["acme/paper:claim/fit"]
    # the shell counts the two together (web/test/embedBudget.test.ts); the writer gives each text its map
    assert fit["body_cb_embeds"]["cb:chart/yields"]["drawable"] is True
    assert fit["cb_embeds"]["cb:chart/yields"]["drawable"] is True


# ---- where each picture is written (second review of PR #325) ------------------------------------


def _spans(text: str) -> list:
    return [text[e.start:e.end] for e in crosslinks.extract_embeds(text)]


def test_an_escaped_picture_before_a_real_one_is_left_alone():
    text = "\\![a](cb:chart/x) and ![a](cb:chart/x)\n"
    [embed] = crosslinks.extract_embeds(text)
    assert embed.start == text.index(" and ") + len(" and ")
    out = crosslinks.rewrite_embeds(text, lambda e, b: "<a>LINK</a>")
    assert out == "\\![a](cb:chart/x) and <a>LINK</a>\n"


def test_the_same_words_in_inline_html_before_the_picture_are_left_alone():
    text = '<span title="![a](cb:chart/x)">t</span> ![a](cb:chart/x)\n'
    [embed] = crosslinks.extract_embeds(text)
    assert embed.start == text.rindex("![a]")
    assert crosslinks.rewrite_embeds(text, lambda e, b: "LINK").startswith('<span title="![a](cb:chart/x)">t</span> LINK')


def test_each_of_two_alike_pictures_is_found_where_it_is():
    text = "![a](cb:chart/x) then ![a](cb:chart/x)\n> ![a](cb:chart/x) and\n> ![a](cb:chart/x)\n"
    starts = [e.start for e in crosslinks.extract_embeds(text)]
    assert starts == [0, text.index(" then ") + 6, text.index("> ") + 2, text.rindex("![a]")]


def test_a_picture_split_over_crlf_lines_is_found():
    text = "Intro.\r\n\r\n![a\r\nb](cb:chart/x)\r\n"
    [embed] = crosslinks.extract_embeds(text)
    assert embed.start == text.index("![a") and text[embed.start:embed.end] == "![a\r\nb](cb:chart/x)"
    assert embed.line == 3 and embed.is_block


def test_a_lone_carriage_return_is_a_line_break_as_markdown_it_reads_it():
    text = "Intro.\r\r![a](cb:chart/x)\r\rafter ![b](cb:chart/y)\n"
    first, second = crosslinks.extract_embeds(text)
    assert _spans(text) == ["![a](cb:chart/x)", "![b](cb:chart/y)"]
    assert (first.line, first.is_block, second.line, second.is_block) == (3, True, 5, False)
    out = crosslinks.rewrite_embeds(text, lambda e, b: "<figure>X</figure>" if b else "<a>y</a>")
    assert out == "Intro.\r\r<figure>X</figure>\r\rafter <a>y</a>\n"


def test_a_crlf_page_is_rewritten_in_place():
    text = "# T\r\n\r\n- ![a](cb:chart/x)\r\n- b\r\n"
    out = crosslinks.rewrite_embeds(text, lambda e, b: "<figure>X</figure>")
    assert out == "# T\r\n\r\n- <figure>X</figure>\r\n- b\r\n"


def test_a_tight_list_stays_tight():
    out = crosslinks.rewrite_embeds("- ![a](cb:chart/x)\n- b\n", lambda e, b: "<figure>\nX</figure>")
    assert out == "- <figure>\n  X</figure>\n- b\n"
    out = crosslinks.rewrite_embeds("1. ![a](cb:chart/x)\n2. b\n", lambda e, b: "<figure>X</figure>")
    assert out == "1. <figure>X</figure>\n2. b\n"
    out = crosslinks.rewrite_embeds("> ![a](cb:chart/x)\nout of the quote\n", lambda e, b: "<figure>X</figure>")
    assert out == "> <figure>X</figure>\nout of the quote\n"


def test_what_would_be_swallowed_still_gets_its_blank_line():
    render = lambda e, b: "<figure>X</figure>"  # noqa: E731
    # more of the same item, a list nested in it, the same quote, a heading: each would join the HTML block
    assert crosslinks.rewrite_embeds("- ![a](cb:chart/x)\n\n  more\n", render) == "- <figure>X</figure>\n\n  more\n"
    assert crosslinks.rewrite_embeds("- ![a](cb:chart/x)\n  - nested\n", render) == "- <figure>X</figure>\n\n  - nested\n"
    assert crosslinks.rewrite_embeds("> ![a](cb:chart/x)\n> # H\n", render) == "> <figure>X</figure>\n>\n> # H\n"
    assert crosslinks.rewrite_embeds("![a](cb:chart/x)\n# H\n", render) == "<figure>X</figure>\n\n# H\n"
    assert crosslinks.rewrite_embeds("![a](cb:chart/x)\n> q\n", render) == "<figure>X</figure>\n\n> q\n"


def test_line_numbers_on_a_long_page():
    text = "".join(f"line {i}\n\n![c{i}](cb:chart/c{i})\n\n" for i in range(2000))
    embeds = crosslinks.extract_embeds(text)
    assert [e.line for e in embeds[:3]] == [3, 7, 11] and embeds[-1].line == 4 * 1999 + 3


def test_two_alike_pictures_in_one_table_row_are_each_found():
    text = "| a | b |\n|---|---|\n| ![c](cb:chart/x) | ![c](cb:chart/x) |\n"
    first, second = (e.start for e in crosslinks.extract_embeds(text))
    assert (first, second) == (text.index("![c]"), text.rindex("![c]"))


# ---- round 3 review, 2026-12-12: raw HTML in a page is one line; tables have pages --------------

#: A value that, set into a page's Markdown with a blank line in it, ended the HTML block, and the rest was a directive
_BREAKOUT = "u\n\n```{literalinclude} /etc/hosts\n```\n\nv"


def _no_breakout(page: str) -> None:
    assert not re.search(r"\n\s*\n```\{literalinclude\}", page)
    for line in page.splitlines():
        if "<figure" in line:
            assert "</figure>" in line  # the whole figure on its line


def test_a_stored_ir_with_line_ends_is_refused_and_draws_no_directive(tmp_path):
    """The reviewer's payload: a store's IR with ``\\n\\n`` in a math run and a tip ran a literalinclude in a trusted catalog build."""
    from chartbook import texir

    folder = _paper(tmp_path)
    built = index.build_index(load_manifest(folder))
    recs = {r["id"]: r for r in built["records"]}
    ir = {"columns": ["l"], "rows": [{"section": "body", "cells": [{"runs": [{"t": "math", "v": _BREAKOUT}], "tip": _BREAKOUT}]}]}
    assert not texir.well_formed(ir)
    recs["acme/paper:table/t2"]["tex"] = ir
    recs["acme/paper:table/t2"]["location"] = {"kind": "store"}
    fit = recs["acme/paper:claim/fit"]
    fit["location"] = {"kind": "store"}
    fit["write_up"] = "Intro.\n\n![The table](cb:table/t2)\n"
    fit["stored"] = {"body": "x", "values": fit.get("values")}
    page = SphinxWriter(built, theme="pipeline").page(fit)
    _no_breakout(page)
    assert "literalinclude" not in page


def test_values_and_rows_with_line_ends_stay_on_one_line(tmp_path):
    folder = _paper(tmp_path)
    built = index.build_index(load_manifest(folder))
    recs = {r["id"]: r for r in built["records"]}
    recs["acme/paper:claim/fit"]["values"] = {"note": {"value": _BREAKOUT, "unit": "a\n\nb"}, _BREAKOUT: 1}
    recs["acme/paper:table/t2"].pop("tex")
    recs["acme/paper:table/t2"].pop("values")
    recs["acme/paper:table/t2"]["location"] = {"kind": "table"}
    recs["acme/paper:table/t2"]["table"] = {"columns": ["k", "v\n\nw"], "rows": [{"k": _BREAKOUT, "v\n\nw": "1\r\n\r\n2"}]}
    writer = SphinxWriter(built, theme="pipeline")
    out = writer.rewrite_cb("Intro.\n\n![C](cb:claim/fit)\n\n![T](cb:table/t2)\n\n- ![C](cb:claim/fit)\n", "index.md", "acme/paper")
    _no_breakout(out)
    assert out.count("<figure") == 3 and "\r" not in out
    assert "{literalinclude} /etc/hosts" in out  # shown as the value's words, inside the HTML


def test_a_sphinx_build_runs_no_directive_from_a_value(tmp_path, monkeypatch):
    """The whole build, as the reviewer ran it: the value's directive never reads the file it names."""
    folder = _paper(tmp_path)
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRETLINE\n", encoding="utf-8", newline="\n")
    # the build tree is paper/_docs: from its front page, ../../secret.txt
    payload = "u\n\n```{literalinclude} ../../secret.txt\n```\n\n```{raw} html\n<script>alert(1)</script>\n```\n\nv"
    (folder / "claims" / "fit.toml").write_text(
        "r2 = 0.3\nnote = " + json.dumps(payload) + "\n", encoding="utf-8", newline="\n"
    )
    (folder / "README.md").write_text(PAGE + "\n![The fit](cb:claim/fit)\n\nSee [the table](cb:table/t2).\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f", "--keep-build-dirs"])
    assert result.exit_code == 0, result.output
    built = "".join(p.read_text(encoding="utf-8") for p in (folder / "docs").rglob("*.html"))
    assert "TOPSECRETLINE" not in built and "<script>alert(1)</script>" not in built
    assert "xref_missing" not in result.output
    # the table has a page of its own, which the README's link and the embed's caption name
    page = folder / "docs" / "cb" / "tables" / "acme--paper" / "t2.html"
    assert page.is_file() and "OLS" in page.read_text(encoding="utf-8")


def test_a_table_has_a_page(tmp_path):
    folder = _paper(tmp_path)
    built = index.build_index(load_manifest(folder))
    writer = SphinxWriter(built, theme="pipeline")
    record = writer.records["acme/paper:table/t2"]
    assert writer.page_path(record) == "cb/tables/acme--paper/t2.md"
    page = writer.page(record)
    assert page.startswith("# Table: `acme/paper:table/t2` — t2")  # no name: its key
    assert 'class="cb-tex docutils"' in page and "## Values" in page and "## Source" in page
    assert "_output/t2.tex" in page and "## Cited By" in page
    _no_breakout(page)


def test_a_csv_table_is_drawn_from_its_preview(tmp_path):
    folder = _paper(tmp_path)
    (folder / "_output" / "t3.csv").write_text("k,v\na,1\n", encoding="utf-8", newline="\n")
    (folder / "_output" / "t3_preview.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(
        raw + '\n[tables.t3]\npath = "./_output/t3.csv"\nkey_col = "k"\npreview_path = "./_output/t3_preview.png"\n', encoding="utf-8", newline="\n"
    )
    built = index.build_index(load_manifest(folder))
    out = SphinxWriter(built, theme="pipeline").rewrite_cb("![T](cb:table/t3)\n", "index.md", "acme/paper")
    assert '<img src="_static/acme--paper/tables/t3.png"' in out


def test_a_pdf_in_a_site_from_a_store_is_a_link(tmp_path, monkeypatch):
    folder = _paper(tmp_path)
    _with_table(folder, "doc", "doc.pdf", b"%PDF-1.4\n")
    built = index.build_index(load_manifest(folder))
    monkeypatch.setenv("CHARTBOOK_UNTRUSTED_SOURCE", "1")
    out = SphinxWriter(built, theme="pipeline").rewrite_cb("![T](cb:table/doc)\n", "index.md", "acme/paper")
    assert "<iframe" not in out and '<a href="_static/acme--paper/tables/doc.pdf">Open the PDF of doc</a>' in out


def test_the_react_site_titles_a_nameless_table_and_claim_by_key(tmp_path):
    from chartbook.writers.react import ReactWriter

    folder = _paper(tmp_path)
    built = index.build_index(load_manifest(folder))
    recs = {r["id"]: r for r in built["records"]}
    assert "name" not in recs["acme/paper:table/t2"] and "name" not in recs["acme/paper:claim/fit"]  # the index keeps what was said
    writer = ReactWriter(built, theme="pipeline")
    assert writer._view(writer.records["acme/paper:table/t2"])["name"] == "t2"
    assert writer._view(writer.records["acme/paper:claim/fit"])["name"] == "fit"


def test_a_refresh_is_taken_out_of_a_stored_exhibit():
    """A frame can navigate itself (an accepted risk); a file with no script at least cannot, by a <meta> refresh."""
    for page in (
        b'<head><meta http-equiv="refresh" content="0;url=https://x.example/"></head>',
        b'<head><META content="0;url=https://x.example/" HTTP-EQUIV="&#114;efresh"></head>',
        b'<head><meta content="a>b" http-equiv=refresh></head>',
        b"<head><meta x'" + b" " * 5000 + b" http-equiv=refresh content=0></head>",
        b"<head><meta/http-equiv=refresh content=0></head>",
        framepolicy.META.encode("utf-8") + b'<meta http-equiv="refresh" content="0">',  # the prefix, forged
    ):
        out = framepolicy.with_policy(page)
        assert out.startswith(framepolicy.META.encode("utf-8"))
        assert b"refresh" not in out[len(framepolicy.META):].lower().replace(b"&#114;efresh", b"refresh")
        assert framepolicy.with_policy(out) == out
    kept = b'<head><meta charset="utf-8"><meta http-equiv="Content-Type" content="text/html"></head>'
    assert framepolicy.with_policy(kept).endswith(kept)


def test_many_meta_tags_are_read_once():
    import time

    started = time.monotonic()
    framepolicy.with_policy(b'<meta ="' * (512 * 1024))
    framepolicy.with_policy(b"<meta x>" * (512 * 1024))
    assert time.monotonic() - started < 8  # the quadratic reading took far longer; a slow CI runner needs room




def test_the_assistant_file_lists_tables_and_says_the_0_7_0_grammar(tmp_path):
    folder = _paper(tmp_path)
    text = SphinxWriter(index.build_index(load_manifest(folder)), theme="pipeline").assistant_file()
    assert "## Tables\n\n- [t2](cb/tables/acme--paper/t2.html): `acme/paper:table/t2`." in text
    assert "## Claims\n\n- [fit](cb/claims/acme--paper/fit.html): `acme/paper:claim/fit`." in text
    for said in ("`pipeline:dataframe/name`", "`pipeline:table/name`", "`pipeline:claim/name`", "`chartbook path dataframe/name`"):
        assert said in text
    assert "`pipeline:name` for a dataframe" not in text and "`chartbook path name`" not in text


def test_a_tables_page_from_a_store_draws_its_ir_and_refuses_a_bad_one(tmp_path):
    from chartbook import texir

    folder = _paper(tmp_path)
    built = index.build_index(load_manifest(folder))
    recs = {r["id"]: r for r in built["records"]}
    t2 = recs["acme/paper:table/t2"]
    good = t2["tex"]
    t2["location"] = {"kind": "store"}
    t2["stored"] = {"tex": good}
    page = SphinxWriter(built, theme="pipeline").page(t2)
    assert 'class="cb-tex docutils"' in page and "OLS" in page
    _no_breakout(page)
    bad = json.loads(json.dumps(good))
    bad["rows"][0]["cells"][0]["tip"] = _BREAKOUT
    assert not texir.well_formed(bad)
    t2["stored"] = {"tex": bad}
    page = SphinxWriter(built, theme="pipeline").page(t2)
    assert "cb-tex" not in page and "literalinclude" not in page


# ---- round 4 review, 2026-12-12: .md tables, a preview beside a .tex table, a dependency's table ---------


def _react_site(folder: Path, tmp_path, monkeypatch) -> dict:
    from tests.test_writer_mkdocs import _set_writer
    from tests.test_writer_react import _site, stand_in_shell

    stand_in_shell(tmp_path, monkeypatch)
    _set_writer(folder, "react")
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    return _site(folder / "docs")


MD_TABLE = "| a | b |\n|---|---|\n| 1 | <script>x</script> |\n\n[bad](javascript:alert(1))\n"


def test_a_md_table_is_drawn_from_its_text_in_react(tmp_path, monkeypatch):
    folder = _paper(tmp_path)
    _with_table(folder, "mdt", "t.md", MD_TABLE.encode("utf-8"))
    site = _react_site(folder, tmp_path, monkeypatch)
    table = {r["id"]: r for r in site["records"]}["acme/paper:table/mdt"]
    assert table["file_kind"] == "md" and table["md_text"] == MD_TABLE
    assert "file" not in table  # its text is rendered by the shell's safe renderer, never framed or opened


def test_a_md_table_is_drawn_as_html_in_sphinx_with_its_html_escaped(tmp_path):
    folder = _paper(tmp_path)
    _with_table(folder, "mdt", "t.md", MD_TABLE.encode("utf-8"))
    built = index.build_index(load_manifest(folder))
    writer = SphinxWriter(built, theme="pipeline")
    out = writer.rewrite_cb("![T](cb:table/mdt)\n", "index.md", "acme/paper")
    assert '<div class="cb-embed-md"><table>' in out and "<td>1</td>" in out
    assert "<script>" not in out and "&lt;script&gt;" in out and 'href="javascript' not in out
    assert "\n\n" not in out.strip()
    page = writer.page(writer.records["acme/paper:table/mdt"])
    assert "cb-embed-md" in page and "<script>" not in page


def test_a_tex_table_with_a_preview_keeps_its_kind_and_the_preview_apart(tmp_path, monkeypatch):
    folder = _paper(tmp_path)
    (folder / "_output" / "t2_preview.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    raw = raw.replace('path = "./_output/t2.tex"', 'path = "./_output/t2.tex"\npreview_path = "./_output/t2_preview.png"', 1)
    assert "preview_path" in raw
    (folder / "chartbook.toml").write_text(raw, encoding="utf-8", newline="\n")
    site = _react_site(folder, tmp_path, monkeypatch)
    table = {r["id"]: r for r in site["records"]}["acme/paper:table/t2"]
    # the display file says what the table is (so its page keeps a Source tab); the preview is its own
    assert table["file_kind"] == "tex" and "file" not in table and table["tex"]
    assert table["preview_kind"] == "image" and table["preview_file"].endswith("tables/t2.preview.png")
    assert (folder / "docs" / table["preview_file"]).is_file()
    assert table["preview_path"] == "./_output/t2_preview.png"


def test_a_csv_table_shows_its_preview_and_says_it_is_csv(tmp_path, monkeypatch):
    folder = _paper(tmp_path)
    (folder / "_output" / "t3.csv").write_text("k,v\na,1\n", encoding="utf-8", newline="\n")
    (folder / "_output" / "t3_preview.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(
        raw + '\n[tables.t3]\npath = "./_output/t3.csv"\nkey_col = "k"\npreview_path = "./_output/t3_preview.png"\n', encoding="utf-8", newline="\n"
    )
    table = {r["id"]: r for r in _react_site(folder, tmp_path, monkeypatch)["records"]}["acme/paper:table/t3"]
    assert table["file_kind"] == "csv" and table["preview_kind"] == "image" and "file" not in table


def _with_dependency(tmp_path: Path) -> Path:
    folder = _paper(tmp_path)
    raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
    raw = raw.replace("[tables.", '[dependencies]\n"acme/up" = { path = "../up" }\n\n[tables.', 1)
    (folder / "chartbook.toml").write_text(raw, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# paper\n\n![upstream](cb:acme/up:table/upt)\n\nSee [it](cb:acme/up:table/upt).\n", encoding="utf-8", newline="\n")
    return folder


def test_an_embed_of_a_dependencys_table_is_a_link_saying_why_it_is_not_drawn(tmp_path):
    from chartbook.writers.react import ReactWriter

    folder = _with_dependency(tmp_path)
    built = index.build_index(load_manifest(folder))
    writer = ReactWriter(built, theme="pipeline")
    link = crosslinks.link_from_href("cb:acme/up:table/upt")
    embed = writer._embed_route(link, "acme/paper")
    assert embed is not None and embed["drawable"] is False and embed["id"] == "acme/up:table/upt" and embed["kind"] == "Table"
    assert embed["to"] == "/p/$pipe" and embed["params"] == {"pipe": writer.pipeline_key("acme/paper")}
    assert "pinned dependency acme/up" in embed["tooltip"] and "not drawn" in embed["tooltip"]
    # a pipeline that is no dependency is never linked so
    assert writer._embed_route(crosslinks.link_from_href("cb:acme/other:table/upt"), "acme/paper") is None
    embeds = crosslinks.build_react_cb_embeds(
        (folder / "README.md").read_text(encoding="utf-8"), lambda lnk: writer._embed_route(lnk, "acme/paper")
    )
    assert "cb:acme/up:table/upt" in embeds


def test_sphinx_links_a_dependencys_table_with_a_title_never_a_bare_word(tmp_path):
    folder = _with_dependency(tmp_path)
    built = index.build_index(load_manifest(folder))
    writer = SphinxWriter(built, theme="pipeline")
    out = writer.rewrite_cb((folder / "README.md").read_text(encoding="utf-8"), "index.md", "acme/paper")
    assert "*upstream*" not in out and "cb:acme/up" not in out
    assert '<a href="index.html" title="acme/up:table/upt is in the pinned dependency acme/up' in out and ">upstream</a>" in out
    assert "[it](index.md)" in out
    # a pipeline that is no dependency is left as it was
    assert writer.rewrite_cb("![x](cb:acme/other:table/upt)\n", "index.md", "acme/paper") == "*x*\n"
