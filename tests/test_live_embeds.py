"""Live embeds ``![caption](cb:...)`` and the frame policy of a store's ``.html`` exhibits (0.7.0, spec §5).

A picture whose address is ``cb:`` and stands alone on its line draws the
asset in place: a chart in a sandboxed frame, a ``.tex`` table from its IR, a
claim's or table's values. Anywhere else it is a link. A write-up from a store
keeps an embed only in canonical form, its alt text inert.
"""

import json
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


def test_an_embed_alone_on_its_line_is_drawn_and_one_in_a_sentence_is_a_link():
    text = "![Yields](cb:chart/yields)\n\nSee ![the fit](cb:claim/fit) here.\n"
    embeds = crosslinks.build_react_cb_embeds(text, _route)
    assert embeds["cb:chart/yields"]["block"] is True
    assert embeds["cb:claim/fit"]["block"] is False


def test_a_page_draws_at_most_so_many():
    text = "\n\n".join(f"![c{i}](cb:chart/c{i})" for i in range(crosslinks.MAX_EMBEDS_PER_PAGE + 5))
    embeds = crosslinks.build_react_cb_embeds(text, _route)
    assert sum(e["block"] for e in embeds.values()) == crosslinks.MAX_EMBEDS_PER_PAGE
    assert len(embeds) == crosslinks.MAX_EMBEDS_PER_PAGE + 5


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
    assert embeds["cb:chart/yields"]["kind"] == "Chart" and embeds["cb:chart/yields"]["block"] is True
    assert embeds["cb:table/t2"]["kind"] == "Table" and embeds["cb:table/t2"]["id"] == "acme/paper:table/t2"
    assert embeds["cb:claim/fit"]["block"] is False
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
