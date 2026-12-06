"""MkDocs writer bugs found by the fifth overnight pass (2026-12-05).

- The README's pictures were broken on a MkDocs pipeline site's front page, and on a catalog's
  version sites: the Sphinx writer linked and copied them, the MkDocs writer did not.
- A site built inside the site folder (`docs build ./docs_src/site/out`) was copied into the next
  build's pages, and MkDocs, which publishes every file of its pages' folder, nested it again each time.
"""

import re
from pathlib import Path
from urllib.parse import unquote

import tomli_w
from click.testing import CliRunner

from chartbook.cli import main

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16


def _project(tmp_path: Path, **project) -> Path:
    work = tmp_path.resolve() / "p"
    (work / "figs").mkdir(parents=True)
    (work / "figs" / "plain.png").write_bytes(PNG)
    (work / "figs" / "my pic.png").write_bytes(PNG)
    (work / "README.md").write_text("# P\n\n![a](figs/plain.png) ![b](<figs/my pic.png>)\n", encoding="utf-8", newline="\n")
    (work / "chartbook.toml").write_text(tomli_w.dumps({"project": {"id": "p", "name": "P", **project}}), encoding="utf-8", newline="\n")
    return work


def _build(work: Path, monkeypatch, out: str = "./docs"):
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "mkdocs")
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "material")
    monkeypatch.chdir(work)
    result = CliRunner().invoke(main, ["docs", "build", out, "-f"])
    assert result.exit_code == 0, result.output
    return result


def test_the_readmes_pictures_show_on_a_mkdocs_front_page(tmp_path, monkeypatch):
    work = _project(tmp_path)
    _build(work, monkeypatch)
    html = (work / "docs" / "index.html").read_text(encoding="utf-8")
    sources = [s for s in re.findall(r'<img[^>]*src="([^"]+)"', html) if "figs" in s or "_files" in s]
    assert len(sources) == 2, sources
    for src in sources:
        assert (work / "docs" / unquote(src)).is_file(), src


def test_a_site_built_inside_the_site_folder_is_not_copied_into_the_next(tmp_path, monkeypatch):
    work = _project(tmp_path, site_dir="./docs_src/site/")
    (work / "docs_src" / "site").mkdir(parents=True)
    (work / "docs_src" / "site" / "guide.md").write_text("# Guide\n", encoding="utf-8", newline="\n")
    _build(work, monkeypatch, "./docs_src/site/out")
    first = sum(1 for _ in (work / "docs_src" / "site" / "out").rglob("*"))
    _build(work, monkeypatch, "./docs_src/site/out")
    second = sum(1 for _ in (work / "docs_src" / "site" / "out").rglob("*"))
    assert not (work / "docs_src" / "site" / "out" / "out").exists()
    assert second == first


def test_copy_site_pages_says_it_leaves_a_built_site_out(tmp_path):
    import pytest

    from chartbook import sitefiles
    from chartbook.incremental import OWN_FILE

    site = tmp_path / "site"
    (site / "out").mkdir(parents=True)
    (site / "guide.md").write_text("# G\n", encoding="utf-8")
    (site / "out" / OWN_FILE).write_text("", encoding="utf-8")
    (site / "out" / "index.html").write_text("<html/>", encoding="utf-8")
    index = {"records": [{"kind": "Pipeline", "id": "p", "site_dir": {"resolved_path": str(site)}, "location": {"kind": "folder", "value": str(tmp_path)}}]}
    with pytest.warns(UserWarning, match="it is a site ChartBook built"):
        sitefiles.copy_site_pages(index, tmp_path / "build")
    assert sorted(p.name for p in (tmp_path / "build").iterdir()) == ["guide.md"]


def test_a_sphinx_site_built_in_the_site_folder_is_not_listed_as_pages(tmp_path, monkeypatch):
    """Review: the index still listed a built Sphinx site's `_sources/*.md` as site pages, linked from the front page."""
    work = _project(tmp_path, site_dir="./docs_src/site/")
    (work / "docs_src" / "site").mkdir(parents=True)
    (work / "docs_src" / "site" / "guide.md").write_text("# Guide\n", encoding="utf-8", newline="\n")
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "sphinx")
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "classic")
    monkeypatch.chdir(work)
    result = CliRunner().invoke(main, ["docs", "build", "./docs_src/site/out", "-f"])
    assert result.exit_code == 0, result.output
    assert list((work / "docs_src" / "site" / "out").rglob("*.md"))  # a Sphinx site keeps its sources
    _build(work, monkeypatch)
    front = (work / "docs" / "index.html").read_text(encoding="utf-8")
    assert "out/" not in front and "guide" in front
