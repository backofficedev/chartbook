"""A pipeline's Sphinx site in each look of ``[project] theme``.

"classic" is the theme folder itself; every other theme is a folder of
``docs_src_pipeline/themes`` laid over it. These tests hold the setting's
checks, the overlay, and that a theme shows everything the classic look does.
"""

import os
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

import pytest

from chartbook import incremental
from chartbook.build_docs import (
    THEME_SOURCE_ONLY,
    _retrieve_correct_docs_src_dir,
    generate_docs,
    get_docs_src_path,
    site_theme_dirs,
)
from chartbook.manifest import SITE_THEMES, load_manifest


def _set_project(project: Path, line: str) -> None:
    """Add a line under ``[project]`` in a project's manifest: a catalog's catalog.toml, a pipeline's chartbook.toml."""
    path = project / "catalog.toml"
    if not path.is_file():
        path = project / "chartbook.toml"
    text = path.read_text(encoding="utf-8")
    assert "[project]\n" in text
    path.write_text(text.replace("[project]\n", f"[project]\n{line}\n", 1), encoding="utf-8", newline="\n")


def _themes_dir() -> Path:
    return get_docs_src_path("pipeline") / "themes"


# --- the setting -------------------------------------------------------------


def test_the_default_is_classic(pipeline_project):
    assert load_manifest(pipeline_project)["project"]["theme"] == "classic"


@pytest.mark.parametrize("theme", SITE_THEMES)
def test_each_theme_loads(pipeline_project, theme):
    _set_project(pipeline_project, f'theme = "{theme}"')
    assert load_manifest(pipeline_project)["project"]["theme"] == theme


@pytest.mark.parametrize("value", ["Report", "fancy", "", "../report"])
def test_a_theme_chartbook_does_not_have_is_refused(pipeline_project, value):
    _set_project(pipeline_project, f'theme = "{value}"')
    with pytest.raises(ValueError, match=r"\[project\] theme = .* the themes are: classic, report"):
        load_manifest(pipeline_project)


@pytest.mark.parametrize("writer", ["mkdocs", "react"])
def test_a_theme_is_of_the_sphinx_site_only(pipeline_project, writer):
    _set_project(pipeline_project, f'theme = "report"\nwriter = "{writer}"')
    with pytest.raises(ValueError, match=rf"is a look of the Sphinx site, and this pipeline's writer is '{writer}'"):
        load_manifest(pipeline_project)


@pytest.mark.parametrize("writer", ["mkdocs", "react"])
def test_classic_goes_with_any_writer(pipeline_project, writer):
    _set_project(pipeline_project, f'theme = "classic"\nwriter = "{writer}"')
    assert load_manifest(pipeline_project)["project"]["writer"] == writer


def test_a_catalog_has_one_look(catalog_project):
    _set_project(catalog_project, 'theme = "report"')
    with pytest.raises(ValueError, match=r"a catalog has one look"):
        load_manifest(catalog_project)


def test_every_theme_has_a_folder_and_every_folder_is_a_theme():
    folders = {path.name for path in _themes_dir().iterdir() if path.is_dir() and not path.name.startswith(("_", "."))}
    assert folders == set(SITE_THEMES) - {"classic"}


# --- the overlay -------------------------------------------------------------


def test_classic_is_the_theme_folder_alone(pipeline_project):
    manifest = load_manifest(pipeline_project)
    assert site_theme_dirs(manifest) == [get_docs_src_path("pipeline")]


def test_another_theme_comes_first(pipeline_project):
    _set_project(pipeline_project, 'theme = "report"')
    manifest = load_manifest(pipeline_project)
    base = get_docs_src_path("pipeline")
    assert site_theme_dirs(manifest) == [base / "themes" / "report", base]
    # A catalog's site and a MkDocs one take the classic folder whatever the field says
    assert site_theme_dirs(manifest, "catalog") == [get_docs_src_path("catalog")]


def test_the_theme_files_are_laid_over_the_classic_ones(pipeline_project, tmp_path):
    _set_project(pipeline_project, 'theme = "report"')
    manifest = load_manifest(pipeline_project)
    tree = tmp_path / "_docs_src"
    tree.mkdir()
    _retrieve_correct_docs_src_dir(tree, manifest, pipeline_project, "pipeline")

    base = get_docs_src_path("pipeline")
    report = base / "themes" / "report"
    # The theme's own index.md and chart template replace the classic ones
    assert (tree / "index.md").read_text(encoding="utf-8") == (report / "index.md").read_text(encoding="utf-8")
    assert (tree / "_templates" / "chart_entry_top.md").read_text(encoding="utf-8") == (
        report / "_templates" / "chart_entry_top.md"
    ).read_text(encoding="utf-8")
    # The classic files it does not replace are still there, beside its own
    assert (tree / "_static" / "custom.css").is_file()
    assert (tree / "_static" / "report.css").is_file()
    assert (tree / "_templates" / "dataframe_manifest.md").is_file()
    # Neither the other themes nor the theme's configuration are files of the site
    for name in THEME_SOURCE_ONLY:
        assert not (tree / name).exists()


def test_classic_copies_no_theme_folder(pipeline_project, tmp_path):
    tree = tmp_path / "_docs_src"
    tree.mkdir()
    _retrieve_correct_docs_src_dir(tree, load_manifest(pipeline_project), pipeline_project, "pipeline")
    assert not (tree / "themes").exists()
    assert not (tree / "_static" / "report.css").exists()


def test_changing_the_theme_rebuilds_every_page(pipeline_project):
    manifest = load_manifest(pipeline_project)
    theme_dir = get_docs_src_path("pipeline")
    classic = incremental.global_fingerprint(manifest, theme_dir, {})
    manifest["project"]["theme"] = "report"
    assert incremental.global_fingerprint(manifest, theme_dir, {}) != classic


# --- the sites ---------------------------------------------------------------


#: The headings of the classic template a theme words otherwise or draws as something else
RENAMED_SECTIONS = {
    # "Table of Contents" is "Contents"; a chart's "Chart" heading is its figure's title
    "report": {"table-of-contents", "chart"},
}


class _Article(HTMLParser):
    """The links and table cells of a page's article: what the page says, not how."""

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.links = Counter()
        self.sections = []
        self.rubrics = 0
        self.cells = []
        self._cell = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "article" and "bd-article" in (attrs.get("class") or ""):
            self.depth = 1
            return
        if not self.depth:
            return
        if tag == "article":
            self.depth += 1
        if tag == "section" and attrs.get("id"):
            self.sections.append(attrs["id"])
        if tag == "p" and "rubric" in (attrs.get("class") or "").split():
            self.rubrics += 1
        if tag == "a" and attrs.get("href") and not attrs["href"].startswith("#"):
            self.links[attrs["href"]] += 1
        if tag in ("td", "th"):
            self._cell = []

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag == "article":
            self.depth -= 1
        if tag in ("td", "th") and self._cell is not None:
            text = " ".join("".join(self._cell).split())
            if text:
                self.cells.append(text)
            self._cell = None

    def handle_data(self, data):
        if self.depth and self._cell is not None:
            self._cell.append(data)


#: A cell that holds when the site was built: it differs between any two builds
_BUILD_TIME = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC")


def _article(page: Path, site: Path) -> _Article:
    """The page's links and cells, less what differs between two builds: the site's own address, the build's time."""
    parser = _Article()
    parser.feed(page.read_text(encoding="utf-8"))
    project = site.parent.resolve().as_uri()
    parser.links = Counter({link.replace(project, "<project>"): count for link, count in parser.links.items()})
    parser.cells = [cell for cell in parser.cells if not _BUILD_TIME.fullmatch(cell)]
    return parser


def _pages(site: Path) -> set:
    skip = {"search.html", "genindex.html"}
    return {p.relative_to(site).as_posix() for p in site.rglob("*.html") if p.name not in skip and "_static" not in p.parts and "download_chart" not in p.parts}


@pytest.fixture(scope="module")
def sites(tmp_path_factory):
    """The test pipeline's site in the classic look and in each other one."""
    from tests.fixtures import create_pipeline_project

    built = {}
    for theme in SITE_THEMES:
        project = create_pipeline_project(
            tmp_path_factory.mktemp(theme) / "project",
            pipeline_id="test_pipeline",
            pipeline_name="Test Pipeline",
            include_dataframes=True,
            include_charts=True,
            include_notes=True,
            include_site_dir=True,
        )
        # A pipeline's own front-page text with a note and a heading of its own: a
        # theme's front page holds it as classic does, its sections still sections
        (project / "docs_src" / "site" / "index_toc.md").write_text(
            ":::{note}\nRead the method first.\n:::\n\n## Start here\n\n"
            "```{toctree}\n:maxdepth: 2\n:caption: Site Pages\nsample_page.md\n```\n",
            encoding="utf-8",
            newline="\n",
        )
        _set_project(project, f'theme = "{theme}"')
        cwd = Path.cwd()
        try:
            os.chdir(project)
            generate_docs(output_dir=project / "docs", project_dir=Path("."), keep_build_dirs=False)
        finally:
            os.chdir(cwd)
        built[theme] = project / "docs"
    return built


@pytest.mark.parametrize("theme", [t for t in SITE_THEMES if t != "classic"])
def test_a_theme_has_every_page_classic_has(sites, theme):
    assert _pages(sites[theme]) == _pages(sites["classic"])


@pytest.mark.parametrize("theme", [t for t in SITE_THEMES if t != "classic"])
def test_a_theme_shows_every_link_and_value_classic_shows(sites, theme):
    """Restyled and rearranged, never dropped: each page links, tabulates and has the sections the classic page does.

    A heading MyST meets inside a directive is drawn as a rubric, not a
    section; a theme that wraps a pipeline's own text in one loses its sections.
    """
    missing = {}
    for page in sorted(_pages(sites["classic"])):
        classic = _article(sites["classic"] / page, sites["classic"])
        themed = _article(sites[theme] / page, sites[theme])
        lost_links = classic.links - themed.links  # each time a link is there, not only whether
        lost_cells = [cell for cell in classic.cells if cell not in themed.cells]
        # The first section is the page's own, its id the title's wording; past it, only the theme's own renames
        lost_sections = [
            section
            for section in classic.sections[1:]
            if section not in themed.sections and section not in RENAMED_SECTIONS[theme]
        ]
        if lost_links or lost_cells or lost_sections or themed.rubrics > classic.rubrics:
            missing[page] = {
                "links": sorted(lost_links),
                "cells": lost_cells,
                "sections": lost_sections,
                "rubrics": (classic.rubrics, themed.rubrics),
            }
    assert not missing, missing


def test_report_reads_as_a_report(sites):
    site = sites["report"]
    index = (site / "index.html").read_text(encoding="utf-8")
    assert "rp-titlepage" in index and "rp-contents-mark" in index
    assert "Read the method first." in index and 'id="start-here"' in index
    assert "_static/report.css" in index
    chart = site / "cb" / "charts" / "test_pipeline.chart_0_0.html"
    text = chart.read_text(encoding="utf-8")
    assert "rp-figure" in text and 'class="rp-figure-label">Figure<' in text


def test_classic_is_as_it_was(sites):
    site = sites["classic"]
    index = (site / "index.html").read_text(encoding="utf-8")
    assert "report.css" not in index and "rp-" not in index
    assert not (site / "_static" / "report.css").exists()
    assert re.search(r"<h1>Chart: ", (site / "cb" / "charts" / "test_pipeline.chart_0_0.html").read_text(encoding="utf-8"))


@pytest.mark.parametrize("theme", SITE_THEMES)
def test_one_search_box_in_the_page(sites, theme):
    """sphinx-book-theme 1.4 leaves the header bar's search to pydata-sphinx-theme, which adds a second."""
    index = (sites[theme] / "index.html").read_text(encoding="utf-8")
    assert index.count("search-button-field") == 1
