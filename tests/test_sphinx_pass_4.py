"""The Sphinx site, fourth pass: found by a bug hunt, each reproduced on a built site first."""

import re
from pathlib import Path
from urllib.parse import unquote

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import provenance, sitefiles, snapshot
from chartbook.cli import main
from tests.test_model_versions import _git

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16


def _pipeline(work: Path) -> Path:
    """A pipeline whose write-up, note and README each show a picture, with a chart; committed."""
    (work / "docs_src" / "fig").mkdir(parents=True)
    (work / "_data").mkdir()
    (work / "_output").mkdir()
    for name in ("a.png", "b.png", "c.png"):
        (work / "docs_src" / "fig" / name).write_bytes(PNG)
    (work / "readme_pic.png").write_bytes(PNG)
    (work / "README.md").write_text("# P\n\n![r](readme_pic.png)\n", encoding="utf-8", newline="\n")
    (work / "docs_src" / "d.md").write_text("Write-up ![a](fig/a.png)\n", encoding="utf-8", newline="\n")
    (work / "docs_src" / "n.md").write_text("# N\n\n![b](fig/b.png)\n", encoding="utf-8", newline="\n")
    pl.DataFrame({"date": ["2024-01-01"], "x": [1.0]}).write_parquet(work / "_data" / "d.parquet")
    (work / "_output" / "c.html").write_text("<div>chart</div>", encoding="utf-8", newline="\n")
    manifest = {
        "project": {"id": "p7", "name": "P seven"},
        "dataframes": {"d": {"path": "./_data/d.parquet", "docs_path": "./docs_src/d.md", "date_col": "date"}},
        "charts": {"c": {"path": "./_output/c.html", "depends_on": ["dataframe/d"], "docs": "Inline ![c](docs_src/fig/c.png)"}},
        "notes": {"n": {"path": "./docs_src/n.md"}},
    }
    (work / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    (work / ".gitignore").write_text("docs/\n_docs*/\nchartbook.lock\n", encoding="utf-8", newline="\n")
    _git(work, "init", "--quiet", "-b", "main")
    _git(work, "add", "-A")
    _git(work, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--quiet", "-m", "i")
    return work


def test_a_snapshot_keeps_the_pictures_write_ups_notes_and_the_readme_show(tmp_path):
    """A version's site is built from what its snapshot keeps: a picture only a write-up showed was dropped."""
    work = _pipeline(tmp_path.resolve() / "p7")
    kept, _ = snapshot.document_paths(work)
    assert {"docs_src/fig/a.png", "docs_src/fig/b.png", "docs_src/fig/c.png", "readme_pic.png"} <= set(kept)


def test_an_untracked_picture_a_write_up_shows_is_not_kept(tmp_path):
    work = _pipeline(tmp_path.resolve() / "p7")
    (work / "docs_src" / "fig" / "new.png").write_bytes(PNG + b"new")
    (work / "docs_src" / "d.md").write_text("![n](fig/new.png) ![out](../../elsewhere.png)\n", encoding="utf-8", newline="\n")
    kept, _ = snapshot.document_paths(work)
    assert "docs_src/fig/new.png" not in kept and not any("elsewhere" in k for k in kept)


def test_series_documented_counts_only_columns_a_series_table_documents():
    records = {
        "p:d": {"kind": "Dataframe"},
        "p:d.x": {"kind": "Series", "dataframe": "p:d", "declared": False},
        "p:d.y": {"kind": "Series", "dataframe": "p:d", "declared": True},
    }
    assert provenance.reverse(records)["series"] == {"p:d": 1}


def test_a_site_pages_picture_with_a_space_or_a_letter_past_ascii_is_found(tmp_path):
    """Sphinx reads ``my%20pic.png`` percent-encoded and found no file: the page now links a plain-named copy."""
    work = tmp_path.resolve() / "p"
    site = work / "docs_src" / "site"
    site.mkdir(parents=True)
    (work / "img").mkdir()
    (site / "my pic.png").write_bytes(PNG)
    (site / "ü.png").write_bytes(PNG)
    (site / "plain.png").write_bytes(PNG)
    (work / "img" / "out.png").write_bytes(PNG)
    (site / "method.md").write_text(
        "# M\n\n![s](my%20pic.png) ![a](<my pic.png>) ![u](ü.png) ![e](%C3%BC.png) ![p](plain.png) ![o](../../img/out.png)\n",
        encoding="utf-8", newline="\n",
    )
    out = tmp_path / "out"
    index = {"records": [{"kind": "Pipeline", "id": "p", "site_dir": {"resolved_path": str(site)}, "location": {"kind": "folder", "value": str(work)}}]}
    sitefiles.copy_site_pages(index, out)
    page = (out / "method.md").read_text(encoding="utf-8")
    links = re.findall(r"\]\(<?([^)>]+)>?\)", page)
    assert "plain.png" in links  # a plain name in the site folder is left as written
    for link in links:
        assert re.fullmatch(r"[A-Za-z0-9._/+-]+", link), link
        assert (out / unquote(link)).is_file(), link


def test_a_catalog_version_site_shows_its_pictures_and_its_chart_listing_links_its_pipeline(tmp_path, monkeypatch):
    """Two broken things in a catalog's site: a version's write-up pictures (not in the snapshot), and the
    chart listings' link to the pipeline, written out relative to the chart's page and copied by ABlog into
    listing pages at other depths."""
    root = tmp_path.resolve()
    monkeypatch.setenv("HOME", str(root / "home"))
    monkeypatch.setenv("CHARTBOOK_STORE", str(root / "store"))
    monkeypatch.setenv("CHARTBOOK_CACHE", str(root / "cache"))
    (root / "home").mkdir()
    (root / "store").mkdir()
    work = _pipeline(root / "p7")
    monkeypatch.chdir(work)
    result = CliRunner().invoke(main, ["snapshot", "--as-is"])
    assert result.exit_code == 0, result.output
    catalog = root / "cat"
    catalog.mkdir()
    (catalog / "catalog.toml").write_text(
        tomli_w.dumps({"project": {"id": "cat", "name": "C"}, "stores": {"default": {"url": str(root / "store")}}}),
        encoding="utf-8", newline="\n",
    )
    monkeypatch.chdir(catalog)
    result = CliRunner().invoke(main, ["docs", "build", "-f"])
    assert result.exit_code == 0, result.output
    site = catalog / "docs"
    broken = []
    for page in site.rglob("*.html"):
        if "_static" in page.parts or "_sources" in page.parts:
            continue
        text = re.sub(r"<!--.*?-->", "", page.read_text(encoding="utf-8", errors="replace"), flags=re.S)
        for target in re.findall(r'(?:src|href)="([^"#?]+)', text):
            if re.match(r"^[a-z]+:|^/", target):
                continue
            if not (page.parent / unquote(target)).exists():
                broken.append(f"{page.relative_to(site)} -> {target}")
    assert not broken, broken
    for listing in (site / "cb" / "charts.html", *(site / "cb" / "charts" / "index").glob("2*.html")):
        assert "pipelines/p7.html" in listing.read_text(encoding="utf-8"), listing


def test_the_front_pages_readme_and_index_toc_and_site_pictures_each_show_their_own(tmp_path, monkeypatch):
    """Review of the fix: the README's rewrite reached the index_toc's links on the same page, and a site page's
    picture in a folder named as the pipeline met the README's under `_files/<pipeline>/`."""
    work = tmp_path.resolve() / "p"
    site = work / "docs_src" / "site"
    site.mkdir(parents=True)
    (work / "p").mkdir()
    (work / "logo.png").write_bytes(PNG + b"ROOT")
    (site / "logo.png").write_bytes(PNG + b"SITE")
    (work / "x.png").write_bytes(PNG + b"README-X")
    (work / "p" / "x.png").write_bytes(PNG + b"SITE-X")
    (work / "README.md").write_text("# P\n\n![r](logo.png) ![rx](x.png)\n", encoding="utf-8", newline="\n")
    (site / "index_toc.md").write_text("![t](logo.png)\n", encoding="utf-8", newline="\n")
    (site / "page.md").write_text("# Page\n\n![s](../../p/x.png)\n", encoding="utf-8", newline="\n")
    (work / "chartbook.toml").write_text(tomli_w.dumps({"project": {"id": "p", "name": "P"}}), encoding="utf-8", newline="\n")
    monkeypatch.chdir(work)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output

    def shown(page: str) -> dict:
        html = (work / "docs" / page).read_text(encoding="utf-8")
        found = {}
        for tag in re.findall(r"<img[^>]*>", html):
            alt, src = re.search(r'alt="([^"]*)"', tag), re.search(r'src="([^"]+)"', tag)
            if alt and src:
                found[alt.group(1)] = (work / "docs" / Path(page).parent / unquote(src.group(1))).read_bytes()[len(PNG):]
        return found

    front = shown("index.html")
    assert front.get("r") == b"ROOT" and front.get("rx") == b"README-X" and front.get("t") == b"SITE", front
    assert shown("page.html").get("s") == b"SITE-X"


def test_a_snapshot_keeps_a_picture_a_site_page_shows_from_outside_the_site_folder(tmp_path):
    work = _pipeline(tmp_path.resolve() / "p7")
    (work / "docs_src" / "site").mkdir()
    (work / "docs_src" / "site" / "page.md").write_text("![o](../fig/a.png) ![x](../../readme_pic.png)\n", encoding="utf-8", newline="\n")
    (work / "docs_src" / "d.md").write_text("No pictures.\n", encoding="utf-8", newline="\n")
    (work / "README.md").write_text("# P\n", encoding="utf-8", newline="\n")
    _git(work, "add", "-A")
    _git(work, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--quiet", "-m", "site")
    kept, _ = snapshot.document_paths(work)
    assert {"docs_src/fig/a.png", "readme_pic.png"} <= set(kept)
