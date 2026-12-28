"""A pipeline's own site pages in the React site: the page list from index_toc.md, toctrees, glue, and what is not drawn.

The gaps the 0.7.0 fleet check found (every pipeline of the maintainer's built
with ``writer = "react"``): the shell drew a toctree as nothing, ignored
``index_toc.md`` (a flat strip of 20 to 43 tabs, in path order), dropped a
bare ``@word``, showed ``{glue:text}`` literally, and said nothing of the
Sphinx syntax it skipped. What the shell draws is held by ``web/test``; here,
the data the writer gives it.
"""

import warnings
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.writers import react_nav
from chartbook.writers.react import glued, notebook_page
from tests.test_writer_mkdocs import _set_writer
from tests.test_writer_react import _build, _set_project, _site, shell  # noqa: F401  (the fixture)

INDEX_TOC = """\
Read the plan first.

```{toctree}
:maxdepth: 1
:caption: The paper

plan/index
Reading list <literature>
```

```{toctree}
:maxdepth: 1
:caption: Notes

notes/index
https://example.org
missing_page
```
"""

PAGES = {
    "plan/index.md": "# The Paper\n\n```{toctree}\n:hidden:\n\nr1\nr2\n```\n",
    "plan/r1.md": "# R1\n",
    "plan/r2.md": "# R2\n",
    "literature.md": "# Literature\n",
    "notes/index.md": "# Notes\n\n```{toctree}\n:maxdepth: 1\n\nunits\n../plan/index\n```\n",
    "notes/units.md": "# Units\n",
    "charts/repo_rates.md": "# A template's write-up\n",
}


class TestToctrees:
    def test_entries_options_and_where_each_lies(self):
        text = "intro\n\n```{toctree}\n:caption: Notes\n:maxdepth: 2\n:hidden:\n:glob:\n\na\nTitled <b/c.md>\n```\n\nafter\n"
        [toc] = react_nav.toctrees(text)
        assert toc["entries"] == [(None, "a"), ("Titled", "b/c.md")]
        assert (toc["caption"], toc["maxdepth"], toc["hidden"], toc["glob"]) == ("Notes", 2, True, True)
        assert text[toc["span"][0]:toc["span"][1]].startswith("```{toctree}")
        assert react_nav.without_toctrees(text) == "intro\n\nafter"

    def test_colon_fences_a_yaml_block_and_never_code(self):
        text = ":::{toctree}\n---\ncaption: Yaml\n---\nx\n:::\n\n````markdown\n```{toctree}\nnot_a_page\n```\n````\n"
        tocs = react_nav.toctrees(text)
        assert [(t["caption"], t["entries"]) for t in tocs] == [("Yaml", [(None, "x")])]

    @pytest.mark.parametrize("target, page, expected", [
        ("literature", "index_toc.md", ["literature.md"]),
        ("literature.md", "index_toc.md", ["literature.md"]),
        ("units", "notes/index.md", ["notes/units.md"]),
        ("../literature", "notes/index.md", ["literature.md"]),
        ("/plan/r1", "notes/index.md", ["plan/r1.md"]),
        ("../../outside", "notes/index.md", []),
        ("self", "notes/index.md", []),
        ("https://example.org", "index_toc.md", []),
        ("missing", "index_toc.md", []),
    ])
    def test_an_entry_names_a_page_as_sphinx_reads_a_documents_name(self, target, page, expected):
        assert react_nav.resolve(target, page, PAGES) == expected

    def test_a_glob_reads_as_sphinx_reads_it(self):
        pages = ["a.md", "sub/b.md", "guide/index.md", "a[x.md", "ab.md"]
        assert react_nav.resolve("*", "index_toc.md", pages, glob=True) == ["a.md", "a[x.md", "ab.md"]
        assert react_nav.resolve("**", "index_toc.md", pages, glob=True) == sorted(pages)
        assert react_nav.resolve("a[*", "index_toc.md", pages, glob=True) == ["a[x.md"]
        assert react_nav.resolve("a[bc]", "index_toc.md", pages, glob=True) == ["ab.md"]
        assert not react_nav.glob_regex("a[!b]").match("a/")

    def test_a_toctree_shown_in_a_code_block_is_code(self):
        text = "before\n\n````{code-block} markdown\n```{toctree}\na\n```\n````\n\nafter {cite}`x`\n"
        assert react_nav.toctrees(text) == []
        assert react_nav.without_toctrees(text) == text.strip()
        assert [what for _, what in react_nav.not_drawn("````{code-cell} python\n{cite}`x`\n````\n")] == []

    def test_a_glob_skips_what_an_entry_before_it_named_and_a_titled_entry_is_no_pattern(self):
        pages = {"intro.md": "# Intro\n", "a.md": "# A\n", "b.md": "# B\n"}
        nav = react_nav.navigation(pages, "```{toctree}\n:glob:\nintro\n*\n```\n")
        assert [i["page"] for i in nav[0]["items"]] == ["intro.md", "a.md", "b.md"]
        assert react_nav.navigation(pages, "```{toctree}\n:glob:\nAll <*>\n```\n") == []

    def test_a_tilde_fence_is_a_directive_too(self):
        assert [t["entries"] for t in react_nav.toctrees("~~~{toctree}\na\n~~~\n")] == [[(None, "a")]]
        assert react_nav.not_drawn("~~~{eval-rst}\nx\n~~~\n")

    @pytest.mark.parametrize(
        "text",
        [
            "```{note}\ntext\n  ```\n\n```{toctree}\ngood\n```\n",
            "- item\n\n  ```{note}\n  text\n   ```\n\n```{toctree}\ngood\n```\n",
            "```python\nx\n  ```\n\n```{toctree}\ngood\n```\n",
        ],
    )
    def test_a_fence_closed_at_another_indent_ends_there(self, text):
        assert [t["entries"] for t in react_nav.toctrees(text)] == [[(None, "good")]]

    def test_code_inside_a_directive_is_code(self):
        text = "````{note}\nSee:\n\n```python\nx = {cite}`k`\n```\n\n{cite}`real`\n````\n"
        assert [line for line, _ in react_nav.not_drawn(text)] == [8]

    def test_a_glob_names_the_pages_it_matches_sorted_but_its_own(self):
        assert react_nav.resolve("r*", "plan/index.md", PAGES, glob=True) == ["plan/r1.md", "plan/r2.md"]


class TestNavigation:
    def test_index_toc_decides_the_list_its_order_and_captions(self):
        nav = react_nav.navigation(PAGES, INDEX_TOC)
        assert [g["caption"] for g in nav] == ["The paper", "Notes"]
        paper, notes = nav
        assert paper["items"][0] == {"page": "plan/index.md", "children": [{"page": "plan/r1.md"}, {"page": "plan/r2.md"}]}
        assert paper["items"][1] == {"page": "literature.md", "title": "Reading list"}
        # a page's own toctree nests its pages; one already above it (a loop) is not listed again
        assert notes["items"][0]["children"][0] == {"page": "notes/units.md"}
        assert notes["items"][0]["children"][1]["page"] == "plan/index.md"
        assert notes["items"][1] == {"url": "https://example.org", "title": "https://example.org"}
        assert len(notes["items"]) == 2, "an entry naming no page is left out"
        listed = repr(nav)
        assert "charts/repo_rates.md" not in listed, "a page index_toc.md does not reach is not in the list"

    def test_an_index_toc_that_lists_nothing_lists_nothing(self):
        assert react_nav.navigation(PAGES, "```{toctree}\n:caption: Project Notes\n```\n") == []

    def test_without_index_toc_every_page_by_folder_index_first(self):
        nav = react_nav.navigation(PAGES, None, unlisted={"charts/repo_rates.md"})
        assert [(g["caption"], [i["page"] for i in g["items"]]) for g in nav] == [
            (None, ["literature.md"]),
            ("Notes", ["notes/index.md", "notes/units.md"]),
            ("Plan", ["plan/index.md", "plan/r1.md", "plan/r2.md"]),
        ]

    def test_toc_children(self):
        assert react_nav.toc_children(PAGES) == {
            "plan/index.md": ["plan/r1.md", "plan/r2.md"],
            "notes/index.md": ["notes/units.md", "plan/index.md"],
        }


class TestNotebooksInTheList:
    NOTEBOOKS = {
        "cb/notebooks/acme--p/analysis.ipynb": {"id": "acme/p:analysis", "title": "Analysis"},
        "nb/inner.ipynb": {"id": "acme/p:inner", "title": "Inner"},
    }

    def test_the_names_sphinx_gives_a_notebook_and_its_path_in_the_site_folder(self):
        names = react_nav.notebook_names(
            "acme--p",
            [("acme/p:analysis", "/w/p/_output/analysis.ipynb", "Analysis"), ("acme/p:inner", "/w/p/site/nb/inner.ipynb", None)],
            "/w/p/site",
        )
        assert names == {
            "cb/notebooks/acme--p/analysis.ipynb": {"id": "acme/p:analysis", "title": "Analysis"},
            "cb/notebooks/acme--p/inner.ipynb": {"id": "acme/p:inner", "title": "inner"},
            "nb/inner.ipynb": {"id": "acme/p:inner", "title": "inner"},
        }

    def test_an_entry_naming_a_notebook_links_to_its_page(self):
        index_toc = "```{toctree}\n:caption: Work\nplan/index\ncb/notebooks/acme--p/analysis\nThe inner one <nb/inner.ipynb>\n```\n"
        nav = react_nav.navigation(PAGES, index_toc, notebooks=self.NOTEBOOKS)
        items = nav[0]["items"]
        assert items[1] == {"notebook": "acme/p:analysis", "title": "Analysis"}
        assert items[2] == {"notebook": "acme/p:inner", "title": "The inner one"}

    def test_a_pages_toctree_may_name_a_notebook(self):
        pages = {"guide.md": "# Guide\n\n```{toctree}\nnb/inner\n```\n"}
        assert react_nav.toc_children(pages, self.NOTEBOOKS) == {"guide.md": ["nb/inner.ipynb"]}
        nav = react_nav.navigation(pages, "```{toctree}\nguide\n```\n", notebooks=self.NOTEBOOKS)
        assert nav[0]["items"][0]["children"] == [{"notebook": "acme/p:inner", "title": "Inner"}]

    def test_a_notebook_that_is_none_of_the_pipelines_is_said(self):
        index_toc = "```{toctree}\nnb/inner\nnb/loose\nmissing\n```\n"
        files = ["index_toc.md", "nb/inner.ipynb", "nb/loose.ipynb"]
        assert react_nav.unshown_notebooks(index_toc, PAGES, self.NOTEBOOKS, files) == ["nb/loose.ipynb"]
        assert react_nav.unshown_notebooks(None, PAGES, self.NOTEBOOKS, files) == []

    def test_a_name_that_is_no_page_is_said(self):
        index_toc = "```{toctree}\n:glob:\nnb/inner\nnb/loose\nmissing\nThe other <mising2>\nself\nhttps://example.org\nzz/*\n```\n"
        files = ["index_toc.md", "nb/inner.ipynb", "nb/loose.ipynb"]
        assert react_nav.unfound_entries(index_toc, PAGES, self.NOTEBOOKS, files) == ["missing", "mising2"]
        assert react_nav.unfound_entries(None, PAGES, self.NOTEBOOKS, files) == []

    def test_the_site_gets_them(self, pipeline_project, shell, monkeypatch):
        import json as _json

        import tomli
        import tomli_w

        project = pipeline_project.resolve()
        _set_writer(project, "react")
        _set_project(project, 'site_dir = "./site/"')
        notebook = {"cells": [{"cell_type": "markdown", "metadata": {}, "source": ["# A"]}], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
        for path in ("_output/analysis.ipynb", "site/nb/inner.ipynb", "site/nb/loose.ipynb"):
            (project / path).parent.mkdir(parents=True, exist_ok=True)
            (project / path).write_text(_json.dumps(notebook), encoding="utf-8", newline="\n")
        config = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
        config.setdefault("notebooks", {}).update(
            {"analysis": {"path": "_output/analysis.ipynb"}, "inner": {"path": "site/nb/inner.ipynb"}}
        )
        (project / "chartbook.toml").write_text(tomli_w.dumps(config), encoding="utf-8", newline="\n")
        (project / "site" / "guide.md").write_text("# Guide\n", encoding="utf-8", newline="\n")
        slug = config["project"]["id"].replace("/", "--")
        (project / "site" / "index_toc.md").write_text(
            f"```{{toctree}}\nguide\ncb/notebooks/{slug}/analysis\nnb/inner.ipynb\nnb/loose\n```\n", encoding="utf-8", newline="\n"
        )
        monkeypatch.chdir(project)
        with warnings.catch_warnings():
            warnings.simplefilter("always")
            result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        site = _site(project / "docs")
        pipeline = next(r for r in site["records"] if r["kind"] == "Pipeline")
        items = pipeline["nav"][0]["items"]
        assert items[0] == {"page": "guide.md"}
        assert [i.get("notebook", "").split("/")[-1] for i in items[1:]] == ["analysis", "inner"]
        notebook_ids = {r["id"] for r in site["records"] if r["kind"] == "Notebook"}
        assert {i["notebook"] for i in items[1:]} <= notebook_ids
        assert "nb/inner.ipynb" in pipeline["site_notebooks"]
        lines = result.output.splitlines()
        said = [number for number, line in enumerate(lines) if "index_toc.md lists" in line]
        assert len(said) == 1 and "nb/loose.ipynb" in lines[said[0]] and "chartbook.toml" in lines[said[0] + 1], result.output


class TestNotDrawn:
    def test_what_the_shell_does_not_draw_by_line(self):
        text = (
            "# Page\n\n"
            "```{eval-rst}\n.. note:: x\n```\n\n"
            "As {cite}`smith2020` and {cite:p}`a,b` say, see {func}`f`.\n\n"
            "```{include} other.md\n```\n\n"
            "::::{grid} 2\n:::{grid-item-card} A\n:::\n::::\n"
        )
        found = react_nav.not_drawn(text)
        assert [line for line, _ in found] == [3, 7, 7, 7, 9, 12, 13]
        said = react_nav.describe(found)
        assert "the {eval-rst} directive (not drawn) on line 3" in said
        assert "the {cite} role (no bibliography: shown as its key) on line 7" in said
        assert "the {func} role (shown as written) on line 7" in said
        assert "the {include} directive (another file's text is not included) on line 9" in said
        assert "the {grid} directive (not drawn) on line 12" in said

    def test_what_it_draws_and_code_are_never_said(self):
        text = (
            "```{toctree}\na\n```\n\n```{note}\nx\n```\n\n:::{figure} a.png\n:::\n\n"
            "{ref}`x`, {doc}`y`, {math}`z`, {sub}`2`, a bare @word, and `{eval-rst}` as code.\n\n"
            "```markdown\n```{eval-rst}\n```\n```\n\n<!-- ```{include} x.md``` -->\n"
        )
        assert react_nav.not_drawn(text) == []

    def test_glue_on_a_site_page_is_said(self):
        found = react_nav.not_drawn("value: {glue:text}`x`\n")
        assert found == [(1, "the {glue:text} role (a value glued in a notebook, which a site page cannot read)")]


class TestTheSiteGetsIt:
    def test_the_page_list_front_text_and_warnings_reach_site_js(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        _set_project(project, 'site_dir = "./site/"')
        site_dir = project / "site"
        for page, text in {**PAGES, "index_toc.md": INDEX_TOC}.items():
            (site_dir / page).parent.mkdir(parents=True, exist_ok=True)
            (site_dir / page).write_text(text, encoding="utf-8", newline="\n")
        (site_dir / "notes" / "units.md").write_text("# Units\n\n```{eval-rst}\nx\n```\n", encoding="utf-8", newline="\n")
        monkeypatch.chdir(project)
        with warnings.catch_warnings():
            warnings.simplefilter("always")  # the suite ignores warnings; the CLI says this one as a line of its own
            result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        site = _site(project / "docs")
        pipeline = next(r for r in site["records"] if r["kind"] == "Pipeline")
        assert [g["caption"] for g in pipeline["nav"]] == ["The paper", "Notes"]
        assert "index_toc.md" not in pipeline["pages"], "Sphinx's file is the list and the front page's text, no page"
        assert "charts/repo_rates.md" in pipeline["pages"], "a page not listed is still built, for its links"
        assert pipeline["front_text"] == "Read the plan first."
        assert pipeline["toc_children"]["plan/index.md"] == ["plan/r1.md", "plan/r2.md"]
        said = [line for line in result.output.splitlines() if "Sphinx syntax" in line]
        assert said == ["Warning: site/notes/units.md uses Sphinx syntax the React site does not draw: the {eval-rst} directive (not drawn) on line 3."]

    def test_without_index_toc_a_records_write_up_is_left_out_of_the_list(self, pipeline_project, shell, monkeypatch):
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        _set_project(project, 'site_dir = "./docs_src/"')
        (project / "docs_src" / "guide.md").write_text("# Guide\n", encoding="utf-8", newline="\n")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            site = _build(project, monkeypatch)
        pipeline = next(r for r in site["records"] if r["kind"] == "Pipeline")
        listed = [i["page"] for g in pipeline["nav"] for i in g["items"]]
        assert "guide.md" in listed
        assert "dataframes/dataframe_0.md" in pipeline["pages"]
        assert "dataframes/dataframe_0.md" not in listed, "a dataframe's write-up is on its own page"
        assert "front_text" not in pipeline


class TestGlue:
    @pytest.mark.parametrize(
        "text, spec, shown",
        [
            ("0.125", ".0%", "12%"),
            ("2.5", ".0f", "2"),
            ("123.456", ".3", "1.23e+02"),
            ("1e22", ".2f", "10000000000000000000000.00"),
            ("12345678901234567890", ",d", "12,345,678,901,234,567,890"),
            ("1234567", "n", "1.23457e+06"),
            ("123.456", "d", "123"),
            ("'abc'", "6s", "abc   "),
            ("0.5", " .2f", " 0.50"),
            ('"it\'s"', "", "it's"),
            ("'a\\\\b'", "", "a\\b"),
            ("x", ".2f", None),
            ("1", ".5000f", None),
        ],
    )
    def test_a_value_is_formatted_as_myst_nb_formats_it(self, text, spec, shown):
        from chartbook.writers.react import glue_plain_text

        assert glue_plain_text(text, spec) == shown

    def test_a_values_markdown_is_kept_when_it_shows_as_html(self):
        _, value = glued(self._output("t", {"text/plain": "<T>", "text/html": "<b>x</b>", "text/markdown": "**x**"}))
        assert value["out"]["t"] == "html" and value["md"] == "**x**"
        _, value = glued(self._output("t", {"text/plain": "<T>", "text/markdown": "**x**"}))
        assert value["out"] == {"t": "md", "v": "**x**"} and "md" not in value

    def test_the_page_carries_each_spec_its_markdown_asks_for(self):
        notebook = {
            "cells": [
                {"cell_type": "code", "source": "", "metadata": {}, "outputs": [self._output("v", {"text/plain": "0.125"}), self._output("s", {"text/plain": "'Apple'"})]},
                {"cell_type": "markdown", "source": "{glue:text}`v:.0%` and {glue:text}`v: .2f`, {glue:text}`s`.", "metadata": {}},
            ]
        }
        glue = notebook_page(notebook)["glue"]
        assert glue["v"]["formats"] == {".0%": "12%", " .2f": " 0.12"}
        assert glue["s"]["formats"] == {"": "Apple"}

    def _output(self, name, data):
        return {
            "output_type": "display_data",
            "metadata": {"scrapbook": {"name": name, "mime_prefix": "application/papermill.record/"}},
            "data": {f"application/papermill.record/{mime}": value for mime, value in data.items()},
        }

    def test_a_glued_value_is_kept_by_its_name(self):
        assert glued(self._output("stock_list", {"text/plain": "'Apple, Disney'"})) == ("stock_list", {"text": "'Apple, Disney'"})
        name, value = glued(self._output("fig", {"image/png": "iVBOR", "text/plain": "<Figure>"}))
        assert name == "fig" and value["out"] == {"t": "image", "mime": "image/png", "v": "iVBOR"} and value["text"] == "<Figure>"
        assert glued({"output_type": "stream", "text": "x"}) == (None, None)

    def test_the_notebooks_page_carries_its_glue(self):
        notebook = {
            "cells": [
                {"cell_type": "code", "source": "glue('x', 1990)", "metadata": {}, "outputs": [self._output("sample_start", {"text/plain": "1990"})]},
                {"cell_type": "markdown", "source": "From {glue:text}`sample_start`.", "metadata": {}},
            ]
        }
        page = notebook_page(notebook)
        assert page["glue"] == {"sample_start": {"text": "1990"}}
        assert page["cells"][0]["out"] == [], "a glued value shows where the text names it, not under its cell"
        assert "glue" not in notebook_page({"cells": []})


def test_the_check_lists_match_the_shell():
    """The directives the warning calls drawn are ones Myst.tsx draws, or the parser turns into nodes it draws."""
    myst = (Path(__file__).parent.parent / "web" / "src" / "components" / "Myst.tsx").read_text(encoding="utf-8")
    for node in ("toc", "cite", "citeGroup", "crossReference", "admonition", "container", "details", "math", "code", "aside"):
        assert f'case "{node}"' in myst, node
