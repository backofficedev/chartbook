"""Tests for first-class image/PDF charts and ``preview_path`` on ``[charts.*]``."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import build_docs, config, export_tex, index, manifest, publish, snapshot
from chartbook.cli import main as cli
from chartbook.writers.react import SHELL_FILES, ReactWriter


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
depends_on = []
name = "PNG Figure"
path = "./_output/fig.png"
docs = "A PNG figure."

[charts.svg_fig]
depends_on = []
name = "SVG Figure"
path = "./_output/fig.svg"
docs = "An SVG figure."

[charts.pdf_fig]
depends_on = []
name = "PDF Figure"
path = "./_output/fig.pdf"
docs = "A PDF figure."

[charts.html_fig]
depends_on = []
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
    shell = tmp_path / "shell"  # a stand-in: a checkout has none until web/ is built, as in CI
    for name in SHELL_FILES:
        (shell / name).parent.mkdir(parents=True, exist_ok=True)
        (shell / name).write_text("ok", encoding="utf-8")
    ReactWriter(idx, docs_src_dir=proj / "docs_src").write(site_dir, shell=shell)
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
    ReactWriter(idx, docs_src_dir=proj / "docs_src").write(untrusted_dir, shell=shell)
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
    assert "can hold a script" in sw.page(svg_rec)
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


def _store_catalog(tmp_path, monkeypatch, proj):
    """The index of a catalog over a store that holds one snapshot of *proj*, whose version's site is there."""
    from chartbook.store import FolderStore
    from tests.test_several_stores import configure

    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    store = FolderStore(tmp_path / "named")
    snapshot.make(proj, store)
    path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
    built = index.build_index(manifest.load_manifest(path.parent))
    own = next(r for r in built["records"] if r["kind"] == "Pipeline")
    for entry in own["snapshots"]:
        entry["rendered"] = True
    return built, own["snapshots"][0]["name"]


@pytest.mark.parametrize("mkdocs", [False, True])
def test_a_catalogs_page_links_a_charts_file_by_its_own_ending(tmp_path, monkeypatch, mkdocs):
    from chartbook.writers.mkdocs import MkDocsWriter
    from chartbook.writers.sphinx import SphinxWriter

    built, version = _store_catalog(tmp_path, monkeypatch, _make_chart_project(tmp_path / "proj"))
    writer = (MkDocsWriter if mkdocs else SphinxWriter)(built, theme="catalog")
    page = {r["ref"]["name"]: writer.page(r) for r in built["records"] if r["kind"] == "Chart"}
    for name, file in (("png_fig", "png_fig.png"), ("pdf_fig", "pdf_fig.pdf"), ("html_fig", "html_fig.html")):
        specs = page[name].split("## Chart Specs", 1)[1]
        assert f"_static/proj/{file}" in specs, "it linked every chart as .html"
    assert "svg_fig." not in page["svg_fig"].split("## Chart Specs", 1)[1].split("##", 1)[0]
    # MyST takes a bare <img> for an image of its own and finds no such file: the picture was broken
    assert '<p><img src="' in page["png_fig"]


def test_a_react_catalog_shows_a_preview_where_it_withholds_the_chart(tmp_path, monkeypatch):
    proj = _make_chart_project(tmp_path / "proj")
    (proj / "chartbook.toml").write_text(
        (proj / "chartbook.toml").read_text(encoding="utf-8").replace(
            'path = "./_output/fig.svg"\n', 'path = "./_output/fig.svg"\npreview_path = "./_output/fig.png"\n'
        ),
        encoding="utf-8",
    )
    _commit_all(proj, "A preview of the SVG")
    built, version = _store_catalog(tmp_path, monkeypatch, proj)
    site = tmp_path / "site"
    static = site / "versions" / "proj" / version / "_static" / "proj"
    static.mkdir(parents=True)
    (static / "svg_fig.preview.png").write_bytes(_TINY_PNG)
    record = next(r for r in built["records"] if r["id"] == "proj:chart/svg_fig")
    view = {"key": "k", "from_store": True}
    ReactWriter(built, theme="catalog")._chart(record, view, site, {})
    assert "file" not in view and view["withheld"] == "svg"
    assert view["preview_file"] == f"versions/proj/{version}/_static/proj/svg_fig.preview.png"


def test_an_unbuilt_picture_chart_says_so_and_links_nothing(tmp_path):
    from chartbook.writers.sphinx import SphinxWriter

    proj = _make_chart_project(tmp_path / "proj")
    for file in ("fig.png", "fig.pdf", "fig.svg"):
        (proj / "_output" / file).unlink()
    built = index.build_index(manifest.load_manifest(proj))
    writer = SphinxWriter(built, docs_src_dir=proj / "docs_src")
    for name in ("png_fig", "pdf_fig", "svg_fig"):
        record = next(r for r in built["records"] if r["id"] == f"proj:chart/{name}")
        page = writer.page(record)
        assert "Not built yet" in page and "download_chart" not in page and "<img" not in page and "<iframe" not in page
        assert writer.drawn_html(record, "cb/notes") is None


class TestRestoringAChartWithAPreview:
    def _snapshotted(self, tmp_path, monkeypatch):
        proj = _make_chart_project(tmp_path / "proj")
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
        monkeypatch.setenv("CHARTBOOK_TRUST", "all")
        snapshot.make(proj)
        return proj, proj / "_output" / "interactive.html", proj / "_output" / "interactive_preview.png"

    def _edit(self, proj, old, new):
        path = proj / "chartbook.toml"
        text = path.read_text(encoding="utf-8")
        assert old in text
        path.write_text(text.replace(old, new), encoding="utf-8")

    def test_a_chart_whose_snapshot_has_no_preview_is_put_back(self, tmp_path, monkeypatch):
        """A snapshot ChartBook 0.7 made: the chart was put back, `not put back` was said, and every later restore failed."""
        proj, chart, _ = self._snapshotted(tmp_path, monkeypatch)
        self._edit(proj, 'path = "./_output/fig.svg"\n', 'path = "./_output/fig.svg"\npreview_path = "./_output/drawn.png"\nkeep = true\n')
        (proj / "_output" / "fig.svg").unlink()
        result = CliRunner().invoke(cli, ["restore", "--project-dir", str(proj)])
        assert result.exit_code == 0, result.output
        assert "Put back chart/svg_fig: ./_output/fig.svg" in result.output and "No snapshot of this version has its preview" in result.output
        assert (proj / "_output" / "fig.svg").read_bytes() == _TINY_SVG
        again = CliRunner().invoke(cli, ["restore", "--project-dir", str(proj)])
        assert again.exit_code == 0 and "no snapshot has its preview" in again.output

    def test_a_preview_comes_back_only_beside_the_chart_it_is_of(self, tmp_path, monkeypatch):
        proj, chart, preview = self._snapshotted(tmp_path, monkeypatch)
        preview.unlink()
        report = snapshot.restore(proj, names=["chart/html_fig"])
        assert [(name, path, size) for name, path, _, size in report.put_back] == [
            ("chart/html_fig", "./_output/interactive_preview.png", len(_TINY_PNG))
        ]
        preview.unlink()
        chart.write_bytes(_TINY_HTML + b"<!-- drawn again -->")
        report = snapshot.restore(proj, names=["chart/html_fig"])
        assert not preview.exists() and not report.put_back and "no snapshot has its preview" in report.left[0][1]

    def _again(self, proj, preview, content):
        """Another snapshot of the same chart, with its preview drawn otherwise."""
        preview.write_bytes(content)
        (proj / "README.md").write_text("# Charts Demo, again\n", encoding="utf-8")
        _commit_all(proj, "again")
        snapshot.make(proj)

    def test_a_damaged_preview_is_passed_over_for_an_older_one_of_the_same_chart(self, tmp_path, monkeypatch):
        proj, chart, preview = self._snapshotted(tmp_path, monkeypatch)
        drawn_again = _TINY_PNG + b"drawn again"
        self._again(proj, preview, drawn_again)
        held = [file for file in (tmp_path / "store").rglob("*") if file.is_file() and file.read_bytes() == drawn_again]
        assert held
        for file in held:
            file.chmod(0o644)
            file.write_bytes(_TINY_PNG + b"DRAWN AGAIN")
        preview.unlink()
        report = snapshot.restore(proj, names=["chart/html_fig"])
        assert not report.lost and preview.read_bytes() == _TINY_PNG

    def test_a_preview_of_another_version_beside_a_chart_put_back_is_said(self, tmp_path, monkeypatch):
        proj, chart, preview = self._snapshotted(tmp_path, monkeypatch)
        chart.unlink()
        preview.write_bytes(_TINY_PNG + b"of a later build")
        report = snapshot.restore(proj, names=["chart/html_fig"])
        assert chart.read_bytes() == _TINY_HTML and "the build draws it again" in report.remarks["chart/html_fig"]

    def test_two_charts_that_share_a_file_are_both_put_back_in_either_order(self, tmp_path, monkeypatch):
        """The second was said to be `not put back`, being on disk: this restore had just put it there."""
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
        proj = _make_chart_project(tmp_path / "proj")
        self._edit(
            proj, '[charts.png_fig]\n',
            '[charts.same]\nname = "The preview"\npath = "./_output/interactive_preview.png"\ndocs = "It."\n\n'
            '[charts.png_too]\nname = "PNG again"\npath = "./_output/fig.png"\ndocs = "It."\n\n[charts.png_fig]\n',
        )
        _init_git(proj)
        _commit_all(proj)
        snapshot.make(proj)
        for names in (["chart/html_fig", "chart/same"], ["chart/same", "chart/html_fig"], ["chart/png_too", "chart/png_fig"]):
            for file in (proj / "_output").iterdir():
                file.unlink()
            result = CliRunner().invoke(cli, ["restore", *names, "--project-dir", str(proj)])
            assert result.exit_code == 0 and "not put back" not in result.output, result.output
            assert all(f"Put back {name}: ./" in result.output for name in names), result.output

    def test_jpeg_and_jpg_are_one_format_for_a_preview_too(self, tmp_path, monkeypatch):
        assert snapshot._preview_companion(
            {"content_hash": "sha256:" + "0" * 64, "preview": {"path": "_output/p.jpeg", "content_hash": "sha256:" + "1" * 64}}, "_output/p.jpg"
        )

    def test_a_chart_is_not_put_back_under_another_format(self, tmp_path, monkeypatch):
        proj, chart, _ = self._snapshotted(tmp_path, monkeypatch)
        self._edit(proj, 'path = "./_output/interactive.html"', 'path = "./_output/now.png"')
        report = snapshot.restore(proj, names=["chart/html_fig"])
        assert not (proj / "_output" / "now.png").exists() and "another format" in report.left[0][1]


def test_a_preview_path_that_names_a_folder_is_said_by_its_own_key(tmp_path):
    from chartbook.conf_validation import FolderNotFileError, validate_source_files

    proj = _make_chart_project(tmp_path / "proj")
    path = proj / "chartbook.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace('"./_output/interactive_preview.png"', '"./_output"'), encoding="utf-8"
    )
    with pytest.raises(FolderNotFileError, match="preview_path = './_output' names a folder"):
        validate_source_files(manifest.load_manifest(proj), proj)


def test_a_chart_that_is_another_charts_preview_is_laid_out_with_it(tmp_path, monkeypatch):
    """The second of the two was left out of a version's site: its file was there already, put there by the first."""
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    proj = _make_chart_project(tmp_path / "proj")
    path = proj / "chartbook.toml"
    text = path.read_text(encoding="utf-8")
    for name in ("a_same", "z_same"):
        text += f'\n[charts.{name}]\nname = "The preview itself"\npath = "./_output/interactive_preview.png"\ndocs = "It."\n'
    path.write_text(text, encoding="utf-8")
    _init_git(proj)
    _commit_all(proj)
    snapshot.make(proj)
    laid = snapshot.materialize(snapshot.history(proj)[-1], tmp_path / "laid")
    assert not laid.left_out
    assert {"a_same", "html_fig", "z_same"} <= {asset.rsplit("/", 1)[-1] for asset in laid.assets}


def test_a_preview_written_again_is_seen_while_a_snapshot_is_made(tmp_path):
    proj = _make_chart_project(tmp_path / "proj")
    raw, _ = manifest.read_merged_manifest(proj)
    before = snapshot._outputs_as_they_are(proj, raw)
    (proj / "_output" / "interactive_preview.png").write_bytes(_TINY_PNG + b"again")
    assert snapshot._outputs_as_they_are(proj, raw) != before


def test_importing_the_plotting_module_that_was_removed_says_what_to_do():
    with pytest.raises(ImportError, match="removed in ChartBook 0.8.0.*install it too"):
        import chartbook.plotting  # noqa: F401
