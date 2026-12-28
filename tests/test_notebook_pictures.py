"""A notebook's markdown shows a picture from the pipeline's folder by a relative path (issue #160).

``ftsfr/fed_yield_curve`` builds ``_output/summary.ipynb``, whose markdown says
``![Figure 4](../assets/figure_4.png)``. The notebook is copied into the site;
the picture has to come with it, in the pipeline's own site (Sphinx and React)
and in a version's site built from the store.
"""

import json
import re
from pathlib import Path

import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import snapshot
from chartbook.cli import main
from chartbook.sitefiles import _rewritten, notebook_pictures
from tests.fixtures import remove_tree
from tests.test_model_versions import _git
from tests.test_writer_react import _site, stand_in_shell
from tests.test_writer_mkdocs import _set_writer

PNG = b"\x89PNG\r\n\x1a\nfigure"


def _notebook(*sources):
    return {
        "cells": [{"cell_type": "markdown", "metadata": {}, "source": source} for source in sources],
        "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}},
        "nbformat": 4,
        "nbformat_minor": 5,
    }


MARKDOWN = (
    "# Summary\n\n![Figure 4](../assets/figure_4.png)\n\n<img src=\"../assets/figure_5.png\" width=\"300\">\n\n"
    "```{figure} ../assets/figure_6.png\nA caption.\n```\n\n"
    "[web](https://example.com/a.png) [secret](../.hidden/a.png) [outside](../../elsewhere.png) "
    "[missing](../assets/none.png) [a table](../assets/table.csv)\n"
)


def _add_notebook(project: Path, markdown: str = MARKDOWN) -> Path:
    for name in ("figure_4.png", "figure_5.png", "figure_6.png"):
        (project / "assets").mkdir(exist_ok=True)
        (project / "assets" / name).write_bytes(PNG)
    (project / "assets" / "table.csv").write_text("a,b\n", encoding="utf-8", newline="\n")
    (project / ".hidden").mkdir(exist_ok=True)
    (project / ".hidden" / "a.png").write_bytes(PNG)
    (project.parent / "elsewhere.png").write_bytes(PNG)
    path = project / "_output" / "summary.ipynb"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_notebook(markdown)), encoding="utf-8", newline="\n")
    manifest_path = project / "chartbook.toml"
    manifest = tomli.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.setdefault("notebooks", {})["summary"] = {"path": "./_output/summary.ipynb", "description": "A summary."}
    manifest_path.write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    return path


class TestWhichPictures:
    def test_only_pictures_inside_the_folder_that_are_there(self, tmp_path):
        project = tmp_path / "p"
        project.mkdir()
        (project / "chartbook.toml").write_text('[project]\nid = "p"\n', encoding="utf-8")
        path = _add_notebook(project)
        found = notebook_pictures(json.loads(path.read_text(encoding="utf-8")), path, project)
        assert found == {f"../assets/figure_{n}.png": f"assets/figure_{n}.png" for n in (4, 5, 6)}

    def test_no_svg_in_a_site_from_the_store(self, tmp_path):
        project = tmp_path / "p"
        (project / "_output").mkdir(parents=True)
        (project / "a.svg").write_text("<svg/>", encoding="utf-8")
        notebook = _notebook("![](../a.svg)")
        assert notebook_pictures(notebook, project / "_output" / "n.ipynb", project) == {"../a.svg": "a.svg"}
        assert notebook_pictures(notebook, project / "_output" / "n.ipynb", project, untrusted=True) == {}

    @pytest.mark.parametrize(
        "written, expected",
        [
            ("![]( ../a.png)", "![]( _files/a.png)"),
            ("[r]:   ../a.png", "[r]:   _files/a.png"),
            ("[r]:\t<../a.png>", "[r]:\t<_files/a.png>"),
            ('![a](../a.png "a title")', '![a](_files/a.png "a title")'),
            ("```{figure} ../a.png\n:width: 50%\n\nA caption.\n```", "```{figure} _files/a.png\n:width: 50%\n\nA caption.\n```"),
            (":::{image} ../a.png\n:::", ":::{image} _files/a.png\n:::"),
            ("Code: `![](../a.png)`", "Code: `![](../a.png)`"),
            ("```python\nopen('../a.png')\n```", "```python\nopen('../a.png')\n```"),
            ("<!-- ![](../a.png) -->", "<!-- ![](../a.png) -->"),
        ],
    )
    def test_each_form_of_link_and_never_code(self, written, expected):
        assert _rewritten(written, {"../a.png": "_files/a.png"}) == expected

    def test_a_link_is_rewritten_only_where_it_is_a_link(self):
        text = "![F](../a.png) <img src='../a.png'> and xx../a.png ![](../a.png.bak) and '../a.png'\n[r]: ../a.png\n"
        assert _rewritten(text, {"../a.png": "_files/a.png"}) == (
            "![F](_files/a.png) <img src='_files/a.png'> and xx../a.png ![](../a.png.bak) and '../a.png'\n[r]: _files/a.png\n"
        )


class TestThePipelinesSite:
    @pytest.mark.a_dead_link("../.hidden/a.png", "elsewhere.png", "none.png", "table.csv", "untracked.png")
    def test_sphinx_copies_them_and_the_page_shows_them(self, pipeline_project, monkeypatch):
        project = pipeline_project.resolve()
        path = _add_notebook(project)
        before = path.read_text(encoding="utf-8")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        (page,) = list((project / "docs" / "cb" / "notebooks").rglob("summary.html"))
        html = page.read_text(encoding="utf-8")
        shown = [src for src in re.findall(r'<img[^>]*src="([^"]+)"', html) if "figure_" in src]
        assert len(shown) == 3, shown
        for src in shown:
            assert (page.parent / src).resolve().read_bytes() == PNG, src
        assert path.read_text(encoding="utf-8") == before  # the pipeline's notebook is never changed

    def test_react_copies_them_and_the_page_links_them(self, pipeline_project, tmp_path, monkeypatch):
        stand_in_shell(tmp_path, monkeypatch)
        project = pipeline_project.resolve()
        _set_writer(project, "react")
        _add_notebook(project)
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        notebook = next(r for r in _site(project / "docs")["records"] if r["kind"] == "Notebook")
        links = notebook["docs_links"]
        assert links["../assets/figure_4.png"] == "_files/test_pipeline/assets/figure_4.png"
        assert links["../assets/figure_5.png"] == "_files/test_pipeline/assets/figure_5.png"
        assert links["../assets/figure_6.png"] == "_files/test_pipeline/assets/figure_6.png"
        assert links["../assets/table.csv"] == "asset:"  # pictures only, as the Sphinx site takes: the link is its words
        assert (project / "docs" / "_files" / "test_pipeline" / "assets" / "figure_4.png").read_bytes() == PNG
        assert "https://example.com/a.png" not in links
        for left in ("../.hidden/a.png", "../../elsewhere.png", "../assets/none.png"):
            assert links[left] == "asset:"  # nothing the site has: a link to it is its words
        # Built again with nothing changed: the copies stay (the sweep keeps what this build linked)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "--incremental", "-f"])
        assert result.exit_code == 0, result.output
        assert (project / "docs" / "_files" / "test_pipeline" / "assets" / "figure_4.png").is_file()


class TestAVersionsSite:
    @pytest.mark.a_dead_link("../.hidden/a.png", "elsewhere.png", "none.png", "table.csv", "untracked.png")
    def test_the_snapshot_keeps_the_tracked_pictures_and_its_site_shows_them(self, pipeline_project, tmp_path, monkeypatch):
        project = pipeline_project.resolve()
        _add_notebook(project)
        (project / "assets" / "untracked.png").write_bytes(PNG + b"another")
        path = project / "_output" / "summary.ipynb"
        notebook = json.loads(path.read_text(encoding="utf-8"))
        notebook["cells"][0]["source"] += "\n![](../assets/untracked.png)\n"
        path.write_text(json.dumps(notebook), encoding="utf-8", newline="\n")
        (project / ".gitignore").write_text("_output/\n_data/\ndocs/\n_docs*/\nassets/untracked.png\n.hidden/\n", encoding="utf-8")
        _git(project, "init", "--quiet", "-b", "main")
        _git(project, "add", "-A")
        _git(project, "commit", "--quiet", "-m", "Work")
        monkeypatch.chdir(tmp_path)  # not the project, which is removed below (Windows keeps a working folder)
        taken = snapshot.make(project).snapshot
        files = taken.documents["files"]
        assert {"assets/figure_4.png", "assets/figure_5.png", "assets/figure_6.png"} <= set(files)
        assert "assets/untracked.png" not in files and "assets/table.csv" not in files
        remove_tree(project)  # the store is all there is
        laid = snapshot.materialize(taken, tmp_path / "v1")
        monkeypatch.chdir(laid.folder)
        monkeypatch.setenv("CHARTBOOK_UNTRUSTED_SOURCE", "1")
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        (page,) = list((laid.folder / "docs" / "cb" / "notebooks").rglob("summary.html"))
        import re

        shown = [src for src in re.findall(r'<img[^>]*src="([^"]+)"', page.read_text(encoding="utf-8")) if "figure_" in src]
        assert len(shown) == 3 and all((page.parent / src).resolve().read_bytes() == PNG for src in shown), shown


    @pytest.mark.a_dead_link("linked.png", "private.png")
    def test_a_copy_that_git_ignores_of_a_picture_it_tracks_is_kept_and_no_other(self, pipeline_project, tmp_path, monkeypatch):
        """A build copies ``assets/`` beside the notebook, where git ignores it: a broken picture in every catalog."""
        shown = "![a](./assets/figure.png)\n\n![b](./assets/private.png)\n\n![c](./assets/linked.png)\n"
        _add_notebook(pipeline_project, shown)
        built = pipeline_project / "_output" / "assets"
        built.mkdir()
        (pipeline_project / "assets" / "figure.png").write_bytes(PNG + b"1")
        (built / "figure.png").write_bytes(PNG + b"1")
        (built / "private.png").write_bytes(PNG + b"2")  # as long as the one git tracks, and another picture
        try:
            (built / "linked.png").symlink_to(pipeline_project / "assets" / "figure.png")
        except OSError:  # Windows, without the right to make one
            pass
        (pipeline_project / ".gitignore").write_text("_output/\n_data/\n", encoding="utf-8", newline="\n")
        _git(pipeline_project, "init", "-q")
        _git(pipeline_project, "add", "-A")
        _git(pipeline_project, "commit", "-q", "-m", "first")
        kept, _ = snapshot.document_paths(pipeline_project)
        assert [path for path in kept if path.startswith("_output/")] == ["_output/assets/figure.png"]
        monkeypatch.chdir(tmp_path)
        taken = snapshot.make(pipeline_project).snapshot
        remove_tree(pipeline_project)  # the store is all there is
        laid = snapshot.materialize(taken, tmp_path / "v1")
        assert (laid.folder / "_output" / "assets" / "figure.png").read_bytes() == PNG + b"1"
        assert not (laid.folder / "_output" / "assets" / "private.png").exists()
        monkeypatch.chdir(laid.folder)
        monkeypatch.setenv("CHARTBOOK_UNTRUSTED_SOURCE", "1")
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        (page,) = list((laid.folder / "docs" / "cb" / "notebooks").rglob("summary.html"))
        shown = re.findall(r'<img[^>]*src="([^"]*figure[^"]*)"', page.read_text(encoding="utf-8"))
        assert [(page.parent / src).resolve().read_bytes() for src in shown] == [PNG + b"1"]


class TestANotesPictures:
    """A note is copied to ``cb/<name>.md``: the pictures it names from where it was written come with it."""

    def _add_note(self, project: Path) -> Path:
        (project / "assets").mkdir(exist_ok=True)
        (project / "assets" / "figure_4.png").write_bytes(PNG)
        note = project / "docs_src" / "method.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("# Method\n\n![Figure 4](../assets/figure_4.png)\n", encoding="utf-8", newline="\n")
        manifest_path = project / "chartbook.toml"
        manifest = tomli.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.setdefault("notes", {})["method"] = {"path": "./docs_src/method.md"}
        manifest_path.write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        return note

    @pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
    def test_the_notes_page_shows_them(self, pipeline_project, monkeypatch, writer):
        import re

        if writer == "mkdocs":
            from chartbook.writers.mkdocs import is_installed

            if not is_installed():
                pytest.skip("MkDocs is not installed")
            _set_writer(pipeline_project, "mkdocs")
        project = pipeline_project.resolve()
        note = self._add_note(project)
        before = note.read_text(encoding="utf-8")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        assert "figure_4" not in result.output, result.output  # no warning that it is not there
        page = project / "docs" / "cb" / "method.html"
        shown = [src for src in re.findall(r'<img[^>]*src="([^"]+)"', page.read_text(encoding="utf-8")) if "figure_4" in src]
        assert len(shown) == 1, shown
        assert (page.parent / shown[0]).resolve().read_bytes() == PNG
        assert note.read_text(encoding="utf-8") == before  # the pipeline's note is never changed


    @pytest.mark.parametrize("name, link", [("a b.png", "<../assets/a b.png>"), ("a b.png", "../assets/a%20b.png"), ("ü.png", "../assets/ü.png")])
    def test_a_picture_named_with_a_space_or_a_letter_past_ascii_shows_in_sphinx(self, pipeline_project, monkeypatch, name, link):
        import re

        project = pipeline_project.resolve()
        note = self._add_note(project)
        (project / "assets" / name).write_bytes(PNG)
        note.write_text(f"# Method\n\n![Figure]({link})\n", encoding="utf-8", newline="\n")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        assert "not readable" not in result.output, result.output
        page = project / "docs" / "cb" / "method.html"
        shown = [src for src in re.findall(r'<img[^>]*src="([^"]+)"', page.read_text(encoding="utf-8")) if "logo" not in src]
        assert len(shown) == 1, shown
        assert (page.parent / shown[0]).resolve().read_bytes() == PNG


class TestAWriteUpsPictures:
    """A chart's or dataframe's write-up is read into its page, under ``cb/``: the pictures it names come with it."""

    @pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
    def test_the_assets_pages_show_them_and_an_incremental_build_keeps_them(self, pipeline_project, monkeypatch, writer):
        import re

        if writer == "mkdocs":
            from chartbook.writers.mkdocs import is_installed

            if not is_installed():
                pytest.skip("MkDocs is not installed")
            _set_writer(pipeline_project, "mkdocs")
        project = pipeline_project.resolve()
        (project / "assets").mkdir(exist_ok=True)
        (project / "assets" / "figure_4.png").write_bytes(PNG)
        for kind in ("charts/chart_0_0", "dataframes/dataframe_0"):
            write_up = project / "docs_src" / f"{kind}.md"
            write_up.write_text(write_up.read_text(encoding="utf-8") + "\n![Figure 4](../../assets/figure_4.png)\n", encoding="utf-8", newline="\n")
        monkeypatch.chdir(project)

        def shown():
            for page in (project / "docs" / "cb" / "charts").glob("*chart_0_0.html"), (project / "docs" / "cb" / "dataframes").rglob("dataframe_0.html"):
                (page,) = list(page)
                (src,) = [s for s in re.findall(r'<img[^>]*src="([^"]+)"', page.read_text(encoding="utf-8")) if "figure_4" in s]
                assert (page.parent / src).resolve().read_bytes() == PNG, (page, src)

        builds = [["docs", "build", "./docs", "-f"]]
        if writer == "sphinx":  # the pipeline is reused by the second incremental build, its pictures too
            builds += [["docs", "build", "./docs", "-f", "--incremental"]] * 2
        for build in builds:
            result = CliRunner().invoke(main, build)
            assert result.exit_code == 0, result.output
            assert "figure_4" not in result.output, result.output
            shown()
