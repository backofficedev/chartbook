"""The MkDocs writer: pages for MkDocs, from the same index the Sphinx writer reads.

The second site tool, and the proof that the index is what it claims to
be: nothing above the writer changes. The pages are the Sphinx writer's,
rendered through a theme folder of this writer's own
(``chartbook/docs_src_mkdocs/<theme>``) where a template needs MkDocs'
dialect: freshness and the chart's top, which Sphinx wrote as ``{raw}``
fences and MkDocs takes as the HTML it is; the front pages and the lists,
which Sphinx wrote as toctrees and MkDocs writes as lists of links, with
its navigation in ``mkdocs.yml`` instead. The provenance panel, the
manifests, the specs and the model and files pages are plain Markdown and shared.

MkDocs does not come with ChartBook; the tool's ``mkdocs`` extra
(``chartbook-cli[mkdocs]``) brings it, with the Material theme and the notebook
plugin. The writer itself needs none of them: it writes files.

What MkDocs does not have, and how the pages do without: Sphinx's blog
carries the notes and the chart listing; here the notes are pages listed
on the front page and the chart listing is written from the records.
Pages keep their ``.md`` paths and the site keeps ``.html`` files
(``use_directory_urls: false``), so every relative link and iframe path
the Sphinx pages use holds.
"""

from __future__ import annotations

import re
import functools
import importlib.resources
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import jinja2

from chartbook.writers import PIPELINE_SITE_PAGES
from chartbook.writers.sphinx import _readme_body, SphinxWriter, _laid_out_version, _literal, _local_name, _sandboxed, _slug

#: The tool's extra that brings MkDocs, the Material theme and the notebook plugin.
EXTRA = "mkdocs"
#: The folder under the MkDocs project that holds the pages; ``mkdocs.yml`` sits beside it.
PAGES_DIR = "pages"
#: The Sphinx theme's templates this writer shares, found when its own folder has none.
_SPHINX_THEMES = {"pipeline": "docs_src_pipeline", "catalog": "docs_src_catalog"}


class MkDocsWriter(SphinxWriter):
    """Pages for MkDocs, from one index. The parameters are :class:`SphinxWriter`'s."""

    #: MkDocs writes no page of its own at a site page's name: Sphinx's search, genindex and py-modindex are no concern here
    RESERVED_PAGES: frozenset = frozenset()

    #: MkDocs would render the templates as pages: they stay out of the site tree.
    THEME_TEMPLATES_IN_SITE = False
    #: Python-Markdown reads a pipe in code as text, and would show the backslash.
    ESCAPE_PIPES_IN_CODE = False
    #: The pages the writer renders besides the records': the catalog's own, and the chart listing.
    CATALOG_PAGES = (
        "index.md", "cb/charts.md", "cb/dataframes.md", "cb/tables.md", "cb/claims.md", "cb/models.md", "cb/files.md", "cb/pipelines.md",
        "cb/diagnostics.md", "cb/versions.md",
    )

    def _environment(self, base_dir: Path) -> jinja2.Environment:
        """The Sphinx writer's search path, with this writer's theme folder first, in the sandbox."""
        from chartbook.config import untrusted_source

        package = Path(str(importlib.resources.files("chartbook")))
        own = package / "docs_src_mkdocs" / self.theme
        sphinx_theme = package / _SPHINX_THEMES[self.theme]
        paths = []
        if self.docs_src_dir is not None:
            paths += [Path(self.docs_src_dir), Path(self.docs_src_dir) / "_templates"]
        paths += [own, own / "_templates", sphinx_theme / "_templates"]
        environment = _sandboxed(paths, own=None if untrusted_source() else base_dir)
        # Python-Markdown reads a pipe in code as text, in a table cell too
        environment.filters["literal"] = functools.partial(_literal, escape_pipes=False)
        environment.filters["link_text"] = _link_text
        return environment

    # --- the pages this writer renders besides the records' -------------------

    def own_page_paths(self) -> list:
        """The site's own pages: the chart listing in a pipeline site, the catalog's pages in a catalog."""
        if self.theme == "pipeline":
            return list(PIPELINE_SITE_PAGES)
        return self.catalog_page_paths()

    def own_page(self, page_path: str) -> str:
        if page_path == "cb/charts.md":
            return self._charts_page()
        return self.catalog_page(page_path)

    def resolve_cb_url(self, link, from_page: str, pipeline_id: str):
        """As Sphinx's, but for a link in a notebook: the notebook plugin leaves it as written, so it names the page as built."""
        resolved = super().resolve_cb_url(link, from_page, pipeline_id)
        if resolved is None or not resolved[0] or not from_page.endswith(".ipynb"):
            return resolved
        return (self.notebook_link(resolved[0]), *resolved[1:])

    def notebook_link(self, page: str) -> str:
        """The page as built: the notebook plugin leaves a link as written."""
        path, hash_mark, part = page.partition("#")
        for ending in (".md", ".ipynb"):
            if path.endswith(ending):
                path = path.removesuffix(ending) + ".html"
                break
        return path + hash_mark + part

    def _pages(self, kind: str, from_root: bool = True, plain: bool = False) -> list:
        """The pages of one kind, as a list of titles and links, by pipeline then name."""
        records = sorted(
            (r for r in self.records.values() if r["kind"] == kind and r.get("current", True)),
            key=lambda r: (r.get("pipeline", ""), _local_name(r)),
        )
        from chartbook.writers.sphinx import _as_text, _name_text, _without_markup

        entries = []
        for record in records:
            if (record.get("location") or {}).get("kind") == "store" and record.get("kind") != "Pipeline":
                name = _without_markup(record.get("name")) if plain else _as_text(record.get("name"))
                record = {**record, "name": name, "description": _as_text(record.get("description"))}
            elif record.get("name") and not plain:  # a line break in a name ended the list, and no page after it was linked
                record = {**record, "name": _name_text(record["name"])}
            path = self.page_path(record)
            entries.append(
                {
                    "title": record.get("name") or _local_name(record),
                    "link": path if from_root else path.removeprefix("cb/"),
                    "pipeline": record.get("pipeline", ""),
                    "description": _one_line_text(record.get("description")),
                }
            )
        return entries

    def _charts_page(self) -> str:
        catalog = next((r for r in self.records.values() if r["kind"] == "Catalog"), None)
        base_dir = Path(
            ((catalog or {}).get("location") or {}).get("value")
            or next((r["location"]["value"] for r in self.records.values() if r["kind"] == "Pipeline"), self.docs_src_dir)
        )
        environment = self._environment(base_dir)
        return environment.get_template("charts.md").render(charts=self._pages("Chart", from_root=False))

    def catalog_page(self, page_path: str) -> str:
        """The catalog's pages, with the lists as titles and links rather than toctree paths."""
        if page_path == "cb/charts.md":
            return self._charts_page()
        catalog = next((r for r in self.records.values() if r["kind"] == "Catalog"), None)
        if catalog is None:
            raise ValueError("This index has no Catalog record: it is a pipeline's, and a pipeline site has no catalog pages.")
        base_dir = Path((catalog.get("location") or {}).get("value") or self.docs_src_dir)
        environment = self._environment(base_dir)
        if page_path == "index.md":
            return environment.get_template("index.md").render(
                manifest={"project": {"name": catalog.get("name", "")}},
                table_file_list=self._pages("Table"),
                claim_file_list=self._pages("Claim"),
                model_file_list=self._pages("Model"),
                files_file_list=self._pages("File"),
                readme_text="",
                today=_built_at(),
                has_versions=self._has_versions(),
                has_stores=self.index.get("stores") is not None,
            )
        if page_path == "cb/dataframes.md":
            return environment.get_template("dataframes.md").render(
                dataframe_pages=self._pages("Dataframe", from_root=False),
                stored_dataframes=self.from_the_store_assets(("dataframe",), page_path, exclude_indexed=True),
            )
        if page_path == "cb/tables.md":
            return environment.get_template("tables.md").render(table_pages=self._pages("Table", from_root=False))
        if page_path == "cb/claims.md":
            return environment.get_template("claims.md").render(claim_pages=self._pages("Claim", from_root=False))
        if page_path == "cb/models.md":
            return environment.get_template("models.md").render(model_pages=self._pages("Model", from_root=False))
        if page_path == "cb/files.md":
            return environment.get_template("files.md").render(files_pages=self._pages("File", from_root=False))
        return super().catalog_page(page_path)

    def pipeline_page(self, pipeline_id: str) -> str:
        """The front page of a pipeline site as lists of links; a pipeline's README page in a catalog, as Sphinx's."""
        from chartbook.writers.sphinx import _name_text

        if self.theme == "catalog":
            return super().pipeline_page(pipeline_id)
        pipeline = self.records[pipeline_id]
        base_dir = Path(pipeline["location"]["value"])
        readme = self._readme_with_pictures(pipeline, base_dir, self._readme_lines(pipeline, base_dir))
        environment = self._environment(base_dir)
        own = [self.records[i] for i in pipeline.get("assets", []) if i in self.records]
        slug = _slug(pipeline_id)
        notebooks = [
            {
                "title": _name_text(r.get("name") or _local_name(r)),
                "link": f"cb/notebooks/{slug}/{Path((r.get('location') or {}).get('path', '')).stem}.ipynb",
            }
            for r in sorted((r for r in own if r["kind"] == "Notebook"), key=_local_name)
        ]
        notes = self._notes(pipeline, own)
        return environment.get_template("index.md").render(
            pipeline_manifest=self._pipeline_manifest(pipeline),
            pipeline_id=pipeline_id,
            pipeline_page_link="./index.md",
            dot_or_dotdot="cb",
            show_code_updated=True,
            readme_text=self.rewrite_cb(_readme_body(readme), "index.md", pipeline_id),
            today=_built_at(),
            site_pages=self._site_pages(pipeline),
            notebooks=notebooks,
            notes=notes,
            charts=[{"title": "All charts", "link": "cb/charts.md"}, *self._pages("Chart")],
            dataframes=self._pages("Dataframe"),
            tables=self._pages("Table"),
            claims=self._pages("Claim"),
            models=self._pages("Model"),
            files=self._pages("File"),
            freshness=[fact for fact in [_freshness_of(pipeline)] if fact],
            version=_laid_out_version(pipeline),
            dependencies=self._dependencies(pipeline, self.pipeline_page_path(pipeline)),
        )

    def _notes(self, pipeline: dict, own: list) -> list:
        """A pipeline's notes as titles and links: a note's title is its first heading, as Sphinx titles its page, else its name."""
        from chartbook.config import untrusted_source
        from chartbook.hashing import escapes
        from chartbook.writers.sphinx import _name_text

        untrusted = untrusted_source()
        root = (pipeline.get("location") or {}).get("value")
        entries = []
        for r in sorted((r for r in own if r["kind"] == "Note"), key=_local_name):
            title = None
            written = (r.get("location") or {}).get("path")
            if root and isinstance(written, str) and written:
                source = Path(root) / written
                if source.is_file() and (not untrusted or escapes(source, Path(root)) is None):
                    title = _first_heading(source)
            entries.append({"title": title or _name_text(r.get("name") or _local_name(r)), "link": f"cb/{_local_name(r)}.md"})
        return entries

    def _site_pages(self, pipeline: dict) -> list:
        """A pipeline's own site pages as titles and links: in the order of its `index_toc.md`, else by path.

        Sphinx reads `index_toc.md` as a toctree; here its entries, one page
        per line, give the order and the set, and a page's title is its first
        heading, else its file name.
        """
        from chartbook.config import untrusted_source
        from chartbook.hashing import escapes
        from chartbook.sitefiles import _a_site_page

        untrusted = untrusted_source()
        pages = [
            p for p in (pipeline.get("site_pages") or [])
            if p.lower() not in ("index_toc.md", "index.md") and _a_site_page(Path(p))
        ]
        # MkDocs takes a README.md for its folder's index.md, and leaves it out where there is one (the site's
        # top always has one): listed, it was a link to nothing on every page
        # (only README.md as written: MkDocs builds a readme.md as a page of its own)
        names = set(pipeline.get("site_pages") or [])
        pages = [
            p for p in pages
            if Path(p).name != "README.md"
            or (Path(p).parent != Path(".") and (Path(p).parent / "index.md").as_posix() not in names)
        ]
        site_dir = (pipeline.get("site_dir") or {}).get("resolved_path")
        site_root = Path(site_dir) if site_dir else None
        toc = site_root / "index_toc.md" if site_root else None
        if toc is not None and toc.is_file() and (not untrusted or escapes(toc, site_root) is None):
            listed = []
            for line in toc.read_text(encoding="utf-8", errors="replace").splitlines():
                entry = line.strip()
                if not entry or entry.startswith((":", "```", "#", "%")):
                    continue
                entry = entry.rsplit("<", 1)[-1].rstrip(">").strip()  # a toctree's "Title <path>" form
                for page in pages:
                    if page == entry or page == entry + ".md" or Path(page).with_suffix("").as_posix() == entry:
                        listed.append(page)
            pages = listed + [p for p in pages if p not in listed]
        entries = []
        for page in pages:
            title = " ".join(word[:1].upper() + word[1:] for word in re.split(r"[_\-\s]+", Path(page).stem))  # "GDP_notes" is "GDP Notes"
            page_path = site_root / page if site_root else None
            if page_path is not None and page_path.is_file() and (not untrusted or escapes(page_path, site_root) is None):
                title = _first_heading(page_path) or title
            entries.append({"title": title, "link": page})
        return entries

    # --- mkdocs.yml ------------------------------------------------------------

    def config(self, site_name: str, site_url: str = "", copyright: str = "", site_dir: str = "_build/html") -> dict:
        """The MkDocs configuration for this site, with the navigation written from the records.

        Written beside the pages folder as ``mkdocs.yml``. Pages keep their
        ``.md`` names and the site its ``.html`` files, so the relative links
        the pages carry hold; the Material theme, search and the notebook
        plugin are what the extra installs.
        """
        nav: list = [{"Home": "index.md"}]
        if self.theme == "pipeline":
            pipeline = next(r for r in self.records.values() if r["kind"] == "Pipeline")
            own = [self.records[i] for i in pipeline.get("assets", []) if i in self.records]
            slug = _slug(pipeline["id"])
            charts = [{p["title"]: p["link"]} for p in self._pages("Chart", plain=True)]
            nav.append({"Charts": [{"All charts": "cb/charts.md"}, *charts]})
            _append(nav, "Dataframes", self._pages("Dataframe", plain=True))
            _append(nav, "Tables", self._pages("Table", plain=True))
            _append(nav, "Claims", self._pages("Claim", plain=True))
            _append(nav, "Models", self._pages("Model", plain=True))
            _append(nav, "Files", self._pages("File", plain=True))
            _append(
                nav,
                "Notebooks",
                [
                    {
                        "title": r.get("name") or _local_name(r),
                        "link": f"cb/notebooks/{slug}/{Path((r.get('location') or {}).get('path', '')).stem}.ipynb",
                    }
                    for r in sorted((r for r in own if r["kind"] == "Notebook"), key=_local_name)
                ],
            )
            _append(nav, "Notes", self._notes(pipeline, own))
            _append(nav, "Site Pages", self._site_pages(pipeline))
        else:
            # Two pipelines may each have a chart of one name: the entry says whose
            def titled(pages):
                return [{f"{p['title']} ({p['pipeline']})": p["link"]} for p in pages]

            nav.append({"Charts": [{"All charts": "cb/charts.md"}, *titled(self._pages("Chart", plain=True))]})
            nav.append({"Dataframes": [{"All dataframes": "cb/dataframes.md"}, *titled(self._pages("Dataframe", plain=True))]})
            for heading, kind in (("Tables", "Table"), ("Claims", "Claim")):
                if any(r["kind"] == kind for r in self.records.values()):
                    nav.append({heading: [{f"All {heading.lower()}": f"cb/{heading.lower()}.md"}, *titled(self._pages(kind, plain=True))]})
            if any(r["kind"] == "Model" for r in self.records.values()):
                nav.append({"Models": [{"All models": "cb/models.md"}, *titled(self._pages("Model", plain=True))]})
            if any(r["kind"] == "File" for r in self.records.values()):
                nav.append({"Files": [{"All files": "cb/files.md"}, *titled(self._pages("File", plain=True))]})
            from chartbook.writers.sphinx import _without_markup

            raw_pipelines = {
                r["id"]: r for r in self.index.get("records", [])
                if isinstance(r, dict) and r.get("kind") == "Pipeline" and "id" in r
            }
            pipelines = sorted((r for r in self.records.values() if r["kind"] == "Pipeline"), key=lambda r: r["id"])
            pipeline_nav = []
            for r in pipelines:
                if (r.get("location") or {}).get("kind") == "store":
                    raw = raw_pipelines.get(r["id"], r)
                    title = _without_markup(raw.get("name")) or r["id"]
                else:
                    title = r.get("name") or r["id"]
                pipeline_nav.append({title: self.pipeline_page_path(r)})
            nav.append({"Pipelines": [{"All pipelines": "cb/pipelines.md"}, *pipeline_nav]})
            if self._has_versions():
                nav.append({"Versions": "cb/versions.md"})
            if self.index.get("stores") is not None:
                nav.append({"Stores": "cb/stores.md"})
            nav.append({"Diagnostics": "cb/diagnostics.md"})
            nav.append({"Contributing": "contributing.md"})
        # Material sets each title in the page as HTML: `Spread <!-- draft` commented out the rest of every page
        nav = _plain_titles(nav)
        configuration = {
            "site_name": site_name or "ChartBook",
            "docs_dir": PAGES_DIR,
            "site_dir": site_dir,
            "use_directory_urls": False,
            "theme": {
                "name": "material",
                "logo": "_static/logo.png",
                "favicon": "_static/favicon.ico",
                "features": ["navigation.sections", "navigation.top", "search.suggest", "content.code.copy"],
            },
            "markdown_extensions": ["admonition", "attr_list", "md_in_html", "tables", {"toc": {"permalink": True}}],
            "plugins": ["search", {"mkdocs-jupyter": {"include": ["*.ipynb"], "execute": False, "include_source": False}}],
            "extra_css": ["_static/custom.css"],
            "extra_javascript": ["_static/chartbook-freshness.js"],
            "nav": nav,
        }
        if site_url.startswith(("http://", "https://")):
            configuration["site_url"] = site_url  # MkDocs refuses one without a scheme; a manifest's may be a bare host
        if copyright:
            configuration["copyright"] = copyright
        return configuration


def _plain_titles(entries):
    """The navigation with every title as text: ``<`` and ``>`` as ‹ and ›, as the catalog shows a store's names.

    Material puts a title in the page unescaped. Escaped (``&lt;``), it is decoded again in the page's
    ``<title>`` (Jinja's ``striptags``), where ``</title><!--`` would end the title and hide the page.
    """
    if isinstance(entries, list):
        return [_plain_titles(entry) for entry in entries]
    if isinstance(entries, dict):
        return {str(title).replace("<", "‹").replace(">", "›"): _plain_titles(value) for title, value in entries.items()}
    return entries


def _first_heading(path: Path) -> Optional[str]:
    """A Markdown page's first heading of the first level, as its title; None if it has none.

    A line in front matter or in a fence of code is not one: ``# a comment`` in
    a block of Python at the top of a page is not its title.
    """
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").removeprefix("\ufeff").splitlines()
    except OSError:
        return None
    fence = ""
    if lines and lines[0].strip() == "---":
        closing = next((i for i, line in enumerate(lines[1:], 1) if line.strip() in ("---", "...")), None)
        if closing is not None:
            lines = lines[closing + 1:]
    for number, line in enumerate(lines):
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence) and not stripped.lstrip(fence[0]).strip():
                fence = ""  # closed by a fence as long or longer
            continue
        if stripped.startswith(("```", "~~~")):
            fence = stripped[:len(stripped) - len(stripped.lstrip(stripped[0]))]
            continue
        heading = re.match(r"^ {0,3}#[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*\Z", line)
        if heading and heading.group(1).strip():
            # attr_list's braces (`# Intro {#intro .lead}`) are the heading's attributes, not its title
            # attr_list's own pattern for a heading's attributes: any trailing {…} that does not begin with a space
            title = re.sub(r"[ ]+\{\:?[ ]*[^\}\n ][^\n]*?[ ]*\}[ ]*$", "", heading.group(1).strip())
            return title or heading.group(1).strip()
        # A setext heading: a line of text with a line of = under it
        # (one line of text that starts a paragraph: after a blank line or at the top, not indented as code, no other block)
        following = lines[number + 1] if number + 1 < len(lines) else ""
        starts_paragraph = number == 0 or not lines[number - 1].strip()
        if (
            stripped and starts_paragraph and re.match(r"^ {0,3}=+[ \t]*\Z", following)
            and re.match(r"^ {0,3}\S", line) and not re.match(r"^ {0,3}([-*+>#]|\d+[.)])", line)
        ):
            return stripped
    return None


def _link_text(value: object) -> str:
    """A title set between a link's brackets, so that the whole title is the link's text.

    A bracket outside code is escaped; in a code span a backslash would show,
    so it is left as written there. A backslash that ends the title is
    doubled, so it cannot escape the closing bracket.
    """
    parts = re.split(r"(`+[^`]*?`+)", str(value))
    text = "".join(part if part.startswith("`") else re.sub(r"([\[\]])", r"\\\1", part) for part in parts)
    trailing = len(text) - len(text.rstrip("\\"))
    return text + "\\" * trailing if trailing % 2 else text


def _one_line_text(value: object) -> str:
    """A description as one line, for a list item: a heading or a list in it would break the list it is set in."""
    from chartbook.identity import plain_line

    return plain_line(value or "")


def _append(nav: list, title: str, pages: list) -> None:
    if pages:
        nav.append({title: [{p["title"]: p["link"]} for p in pages]})


def _freshness_of(pipeline: dict) -> Optional[dict]:
    from chartbook.writers.sphinx import _freshness

    return _freshness("Code updated", pipeline.get("code_changed_at"))


def _built_at() -> str:
    """The front page's "Last updated": now, in UTC and said so, as every time on the site is."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def is_installed() -> bool:
    """Whether MkDocs and what the writer's configuration names are installed."""
    import importlib.util

    return all(importlib.util.find_spec(name) is not None for name in ("mkdocs", "material", "mkdocs_jupyter"))
