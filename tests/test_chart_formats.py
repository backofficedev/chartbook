"""Tests for first-class image/PDF charts and ``preview_path`` on ``[charts.*]``."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import build_docs, config, export_tex, index, manifest, publish, snapshot
from chartbook.cli import main as cli
from chartbook.writers.react import ReactWriter


def _init_git(repo: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)


def _commit_all(repo: Path, msg: str = "init") -> None:
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=repo, check=True)


_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00"
    b"\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)
_TINY_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'
_TINY_PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
_TINY_HTML = b"<!DOCTYPE html><html><body><div>chart</div></body></html>"


def _make_chart_project(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "README.md").write_text("# Charts Demo\n", encoding="utf-8")
    (root / ".gitignore").write_text("_output/\ndocs/\n_build/\n", encoding="utf-8")
    out = root / "_output"
    out.mkdir()
    (out / "fig.png").write_bytes(_TINY_PNG)
    (out / "fig.svg").write_bytes(_TINY_SVG)
    (out / "fig.pdf").write_bytes(_TINY_PDF)
    (out / "interactive.html").write_bytes(_TINY_HTML)
    (out / "interactive_preview.png").write_bytes(_TINY_PNG)
    (root / "note.md").write_text(
        "# Note\n\n![PNG](cb:chart/png_fig)\n\n![PDF](cb:chart/pdf_fig)\n\n![HTML](cb:chart/html_fig)\n",
        encoding="utf-8",
    )
    (root / "chartbook.toml").write_text(
        """[project]
name = "Charts Demo"
description = "Image, SVG, PDF, and HTML+preview charts"

[charts.png_fig]
name = "PNG Figure"
path = "./_output/fig.png"
docs = "A PNG figure."

[charts.svg_fig]
name = "SVG Figure"
path = "./_output/fig.svg"
docs = "An SVG figure."

[charts.pdf_fig]
name = "PDF Figure"
path = "./_output/fig.pdf"
docs = "A PDF figure."

[charts.html_fig]
name = "Interactive Figure"
path = "./_output/interactive.html"
preview_path = "./_output/interactive_preview.png"
docs = "An HTML figure with a PNG preview."

[notes.summary]
name = "Summary"
path = "./note.md"
""",
        encoding="utf-8",
    )
    _init_git(root)
    _commit_all(root)
    return root


def _read_site_js(site_dir: Path) -> dict:
    raw = (site_dir / "site.js").read_text(encoding="utf-8")
    prefix = "window.__CHARTBOOK__="
    assert prefix in raw
    payload = raw.split(prefix, 1)[1].strip()
    if payload.endswith(";"):
        payload = payload[:-1]
    return json.loads(payload)


def test_chart_formats_manifest_check_publish_and_export_tex(tmp_path):
    proj = _make_chart_project(tmp_path / "proj")

    m = manifest.load_manifest(proj)
    assert m["charts"]["html_fig"]["_resolved_preview_path"] == proj / "_output" / "interactive_preview.png"

    # Missing preview_path is reported by check_paths (and fails `run` when build doesn't write it)
    (proj / "_output" / "interactive_preview.png").unlink()
    from chartbook import conf_validation
    missing_list = conf_validation.validate_source_files(manifest.load_manifest(proj), proj)
    assert any(m.file_type == "chart_preview" and m.item_id == "html_fig" for m in missing_list)
    (proj / "_output" / "interactive_preview.png").write_bytes(_TINY_PNG)

    res_ok = CliRunner().invoke(cli, ["run", "--check", "--project-dir", str(proj)])
    assert res_ok.exit_code == 0, res_ok.output

    # Publish stages both chart path and preview_path
    pub_dir = tmp_path / "pub"
    res_pub = CliRunner().invoke(cli, ["publish", "--publish-dir", str(pub_dir), "--project-dir", str(proj)])
    assert res_pub.exit_code == 0, res_pub.output
    staged_root = pub_dir / "proj"
    assert (staged_root / "_output" / "fig.png").is_file()
    assert (staged_root / "_output" / "fig.pdf").is_file()
    assert (staged_root / "_output" / "interactive.html").is_file()
    assert (staged_root / "_output" / "interactive_preview.png").is_file()

    # LaTeX export: PNG, PDF, and HTML+preview_path all export \cbchart cleanly
    paper_dir = proj / "paper"
    paper_dir.mkdir()
    tex_out = paper_dir / "cb-values.tex"
    report = export_tex.export_tex(proj, tex_out, relative_to=paper_dir)
    tex_text = tex_out.read_text(encoding="utf-8")
    assert len(report.warnings) == 1 and "svg_fig" in report.warnings[0]
    assert "png_fig" in tex_text and "../_output/fig.png" in tex_text
    assert "pdf_fig" in tex_text and "../_output/fig.pdf" in tex_text
    assert "html_fig" in tex_text and "../_output/interactive_preview.png" in tex_text


def test_chart_formats_react_site_and_untrusted_svg_guard(tmp_path, monkeypatch):
    proj = _make_chart_project(tmp_path / "proj")
    idx = index.build_index(manifest.load_manifest(proj))
    site_dir = tmp_path / "site"
    ReactWriter(idx, docs_src_dir=proj / "docs_src").write(site_dir)
    site = _read_site_js(site_dir)
    by_key = {r["id"]: r for r in site["records"]}

    png = by_key["proj:chart/png_fig"]
    assert png["file_kind"] == "image"
    assert png["file"].endswith("png_fig.png")
    assert (site_dir / png["file"]).is_file()

    svg = by_key["proj:chart/svg_fig"]
    assert svg["file_kind"] == "image"
    assert svg["file"].endswith("svg_fig.svg")
    assert (site_dir / svg["file"]).is_file()

    pdf = by_key["proj:chart/pdf_fig"]
    assert pdf["file_kind"] == "pdf"
    assert pdf["file"].endswith("pdf_fig.pdf")
    assert (site_dir / pdf["file"]).is_file()

    html_fig = by_key["proj:chart/html_fig"]
    assert html_fig["file_kind"] == "html"
    assert html_fig["file"].endswith("html_fig.html")
    assert html_fig["preview_kind"] == "image"
    assert html_fig["preview_file"].endswith("html_fig.preview.png")
    assert (site_dir / html_fig["preview_file"]).is_file()

    # Note embeds resolve to the chart records
    note = by_key["proj:note/summary"]
    assert set(note["cb_embeds"]) >= {"cb:chart/png_fig", "cb:chart/pdf_fig", "cb:chart/html_fig"}

    # Untrusted store build must withhold raw .svg files
    untrusted_dir = tmp_path / "untrusted_site"
    monkeypatch.setattr(config, "untrusted_source", lambda: True)
    ReactWriter(idx, docs_src_dir=proj / "docs_src").write(untrusted_dir)
    untrusted_site = _read_site_js(untrusted_dir)
    u_by_key = {r["id"]: r for r in untrusted_site["records"]}
    assert u_by_key["proj:chart/svg_fig"].get("file") is None
    assert u_by_key["proj:chart/png_fig"]["file"].endswith("png_fig.png")


def test_chart_formats_snapshot_and_sphinx_build(tmp_path, monkeypatch):
    proj = _make_chart_project(tmp_path / "proj")
    store_dir = tmp_path / "store"
    monkeypatch.setenv("CHARTBOOK_STORE", str(store_dir))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")

    taken = snapshot.make(proj)
    assert "preview" in taken.snapshot.assets["chart/html_fig"]

    # Render Sphinx site from working dir
    from chartbook import sitefiles
    from chartbook.writers.sphinx import SphinxWriter

    docs_dir = tmp_path / "sphinx_docs"
    idx = index.build_index(manifest.load_manifest(proj))
    sw = SphinxWriter(idx, docs_src_dir=proj / "docs_src")
    sitefiles.copy_files(sitefiles.copy_plan(idx, docs_dir))
    assert (docs_dir / "_static" / "proj" / "png_fig.png").is_file()
    assert (docs_dir / "_static" / "proj" / "pdf_fig.pdf").is_file()
    assert (docs_dir / "cb" / "download_chart" / "proj" / "png_fig.png").is_file()
    assert (docs_dir / "cb" / "download_chart" / "proj" / "pdf_fig.pdf").is_file()
    png_rec = next(r for r in idx["records"] if r["id"] == "proj:chart/png_fig")
    png_md = sw.page(png_rec)
    assert '<img src="../../_static/proj/png_fig.png"' in png_md
    assert "../download_chart/proj/png_fig.png" in png_md

    # Untrusted SphinxWriter withholds .svg and renders PDF as a link (never unsandboxed iframe)
    monkeypatch.setattr(config, "untrusted_source", lambda: True)
    svg_rec = next(r for r in idx["records"] if r["id"] == "proj:chart/svg_fig")
    pdf_rec = next(r for r in idx["records"] if r["id"] == "proj:chart/pdf_fig")
    assert "withheld" in sw.page(svg_rec).lower()
    pdf_md = sw.page(pdf_rec)
    assert "<iframe" not in pdf_md and "Open PDF chart" in pdf_md
    assert sw.drawn_html(png_rec, "cb/notes").startswith("<img ")
    assert sw.drawn_html(svg_rec, "cb/notes") is None

    # Restore recovers a missing chart preview_path even when the primary chart path is still on disk
    monkeypatch.setattr(config, "untrusted_source", lambda: False)
    (proj / "_output" / "interactive_preview.png").unlink()
    rep = snapshot.restore(proj, names=["chart/html_fig"])
    assert not rep.lost
    assert (proj / "_output" / "interactive_preview.png").is_file()
