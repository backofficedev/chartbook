"""What the pages of a site show of files that people do write: found by opening pages in a browser (2026-12-27).

``tests/test_sites_in_a_browser.py`` opens them; these read what the writers wrote, and need no browser.
"""

import base64
import json
import re
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

pytestmark = pytest.mark.usefixtures("shell_in_other_processes")
PICTURE = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c49444154789c63f8cfc00000030101"
    "00c9fe92ef0000000049454e44ae426082"
)


def _chartbook(folder, line, writer="react"):
    from chartbook.cli import main

    with pytest.MonkeyPatch.context() as here:
        here.chdir(folder)
        here.setenv("CHARTBOOK_SITE_WRITER", writer)
        here.delenv("CHARTBOOK_SITE_THEME", raising=False)
        result = CliRunner().invoke(main, line.split())
    assert result.exit_code == 0, f"chartbook {line}: {result.output}"
    return result.output


def _project(folder, manifest, files):
    """A committed pipeline of *files*, by their paths, with *manifest* after its ``[project]``."""
    for name, content in {"README.md": "# P\n", **files}.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/shown"\n[scripts]\nbuild = "echo built"\n' + manifest, encoding="utf-8")
    (folder / ".gitignore").write_text("docs/\n_docs*/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    subprocess.run(["git", "add", "-A"], cwd=folder, check=True)
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "-qm", "first"], cwd=folder, check=True)
    return folder


def _records(site):
    said = (site / "site.js").read_text(encoding="utf-8")
    return {record["id"]: record for record in json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))["records"]}


def _catalog(folder, writer="react"):
    _chartbook(folder, "run --snapshot", writer)
    _chartbook(folder, "catalog build", writer)
    return Path.home() / ".chartbook" / "docs"


def test_a_catalog_shows_a_table_that_is_a_display_file(tmp_path):
    """Its page said that nothing was recorded to show, though the snapshot has the file."""
    folder = _project(tmp_path, "\n".join(
        f'[tables.{name}]\npath = "./{file}"' + ('\npreview_path = "./a.png"' if name == "data" else "")
        for name, file in {"picture": "a.png", "page": "b.html", "text": "c.md", "paper": "d.pdf", "data": "e.csv"}.items()
    ).replace('"./e.csv"', '"./e.csv"\nkey_cols = ["k"]') + "\n", {
        "a.png": PICTURE, "b.html": "<table><tr><td>1</td></tr></table>", "d.pdf": b"%PDF-1.4\n", "e.csv": "k,v\na,1\n",
        "c.md": "| a | b |\n|---|--:|\n| 1 | <b onclick=x()>2</b> |\n",
    })
    site = _catalog(folder)
    records = _records(site)
    shown = {name: records[f"acme/shown:table/{name}"] for name in ("picture", "page", "text", "paper", "data")}
    assert {name: shown[name].get("file_kind") for name in ("picture", "page", "text", "paper")} == {"picture": "image", "page": "html", "text": "md", "paper": "pdf"}
    for name in ("picture", "page", "paper"):
        assert (site / shown[name]["file"]).is_file(), name
    assert (site / shown["picture"]["file"]).read_bytes() == PICTURE
    assert "Content-Security-Policy" in (site / shown["page"]["file"]).read_text(encoding="utf-8")
    assert "| a | b |" in shown["text"]["md_text"] and "<b onclick" not in shown["text"]["md_text"]
    assert shown["data"]["preview_kind"] == "image" and (site / shown["data"]["preview_file"]).is_file()


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_a_catalog_of_another_writer_shows_it_too(tmp_path, writer):
    folder = _project(tmp_path, '[tables.picture]\npath = "./a.png"\n[tables.data]\npath = "./e.csv"\nkey_cols = ["k"]\npreview_path = "./a.png"\n', {"a.png": PICTURE, "e.csv": "k,v\na,1\n"})
    site = _catalog(folder, writer)
    for name in ("picture", "data"):
        page = next(site.glob(f"cb/tables/acme--shown/{name}*/index.html"), site / f"cb/tables/acme--shown/{name}.html")
        named = re.findall(r'<img[^>]* src="([^"]*versions/[^"]*)"', page.read_text(encoding="utf-8"))
        assert named and all((page.parent / one).resolve().read_bytes() == PICTURE for one in named), name


def _pie(folder, include):
    import plotly.graph_objects as go

    go.Figure(go.Pie(labels=["a", "b"], values=[1, 2])).write_html(folder / "pie.html", include_plotlyjs=include)
    return {}


@pytest.mark.parametrize(("writer", "build"), [
    ("react", "docs build"), ("sphinx", "docs build"), ("mkdocs", "docs build"),
    ("react", "docs build --incremental"), ("sphinx", "docs build --incremental"),
])
def test_a_script_beside_a_chart_goes_with_it(tmp_path, writer, build):
    """``include_plotlyjs="directory"`` was an empty box in every site: the chart was copied, and plotly.min.js was not."""
    _pie(tmp_path, "directory")
    (tmp_path / "plotly.min.js").write_text("window.Plotly = 1", encoding="utf-8")
    folder = _project(tmp_path, '[charts.pie]\ndepends_on = []\npath = "./pie.html"\n[tables.page]\npath = "./pie.html"\n', {})
    said = _chartbook(folder, "run --check", writer)
    assert "which is not there" not in said
    for content in ("window.Plotly = 1", "window.Plotly = 2"):  # another release of it, written over the first
        (tmp_path / "plotly.min.js").write_text(content, encoding="utf-8")
        _chartbook(folder, build, writer)
        for name in ("pie.html", "tables/page.html"):
            chart = folder / "docs" / "_static" / "acme--shown" / name
            text = chart.read_text(encoding="utf-8")
            # In the file that a page frames: a sandboxed frame loads no other from the disk. React's page draws a Plotly chart itself
            if writer != "react" or name != "pie.html":
                assert f"<script>{content}</script>" in re.sub(r"<script[^>]*>window\.Plotly", "<script>window.Plotly", text) and "src=" not in text
                continue
            loaded = re.search(r'<script[^>]* src="([^"]+)"', text)[1]
            assert (chart.parent / loaded).read_text(encoding="utf-8") == content
        if "incremental" in build:
            before = {path: path.stat().st_mtime_ns for path in (folder / "docs").rglob("*") if path.is_file()}
            _chartbook(folder, build, writer)
            assert {path: path.stat().st_mtime_ns for path in (folder / "docs").rglob("*") if path.is_file()} == before


def test_a_plotly_chart_whose_script_is_not_there_is_drawn_from_its_figure_and_said(tmp_path):
    _pie(tmp_path, "directory")
    (tmp_path / "plotly.min.js").unlink()
    folder = _project(tmp_path, '[charts.pie]\ndepends_on = []\npath = "./pie.html"\n', {})
    said = _chartbook(folder, "run --check")
    assert "pie.html loads plotly.min.js, which is not there" in said and "include_plotlyjs=True" in said
    _chartbook(folder, "docs build")
    chart = _records(folder / "docs")["acme/shown:chart/pie"]
    assert chart["loads"] == "missing" and chart["figure"]


def test_a_catalog_draws_a_chart_whose_script_was_beside_it(tmp_path):
    """Its frame runs no script that is not in the file, so the page draws the figure."""
    _pie(tmp_path, "directory")
    chart = _records(_catalog(_project(tmp_path, '[charts.pie]\ndepends_on = []\npath = "./pie.html"\n', {})))["acme/shown:chart/pie"]
    assert chart["external_script"] and chart["figure"]


def test_a_script_put_in_a_file_does_not_end_its_element(tmp_path):
    from chartbook.sitefiles import copy_with_scripts, scripts_beside

    (tmp_path / "a.js").write_text('let s = "</script>\\1";', encoding="utf-8")
    (tmp_path / "x.html").write_text('<script charset="utf-8" src="a.js"></script><p>after</p>', encoding="utf-8")
    copy_with_scripts(tmp_path / "x.html", tmp_path / "y.html", scripts_beside(tmp_path / "x.html")[0], inside=True)
    assert (tmp_path / "y.html").read_text(encoding="utf-8") == '<script>let s = "<\\/script>\\1";</script><p>after</p>'


@pytest.mark.parametrize("tag", ['<script defer src="a.js">', "<script SRC='a.js' defer>", '<script type="module" src=a.js>', '<script type=module src="a.js" crossorigin>'])
def test_a_script_that_waits_for_the_page_still_does_in_the_file(tmp_path, tag):
    """As the text of its element it ran before there was anything to draw in, and a module's ``import`` was an error: an empty box."""
    from chartbook.sitefiles import copy_with_scripts, scripts_beside

    (tmp_path / "a.js").write_text("draw()", encoding="utf-8")
    (tmp_path / "x.html").write_text(tag + "</script><p>after</p>", encoding="utf-8")
    copy_with_scripts(tmp_path / "x.html", tmp_path / "y.html", scripts_beside(tmp_path / "x.html")[0], inside=True)
    held = '"data:text/javascript;base64,' + base64.b64encode(b"draw()").decode("ascii") + '"'
    assert (tmp_path / "y.html").read_text(encoding="utf-8") == re.sub("""["']?a\\.js["']?""", held, tag) + "</script><p>after</p>"


@pytest.mark.parametrize("writer", ["react", "sphinx"])
def test_a_script_outside_the_pipelines_folder_is_not_published(tmp_path, writer):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "x.js").write_text("window.PRIVATE = 1", encoding="utf-8")
    folder = tmp_path / "work" / "p"
    (folder / "_output").mkdir(parents=True)
    tags = '<script src="../../../elsewhere/x.js"></script><script src="../lib/own.js"></script>'
    try:
        (folder / "_output" / "linked.js").symlink_to(tmp_path / "elsewhere" / "x.js")
        tags += '<script src="linked.js"></script>'
    except OSError:
        pass  # no links here
    _project(folder, '[charts.c]\ndepends_on = []\npath = "_output/c.html"\n[tables.t]\npath = "_output/c.html"\n', {"_output/c.html": tags, "lib/own.js": "window.OWN = 1"})
    assert "loads ../../../elsewhere/x.js" in " ".join(_chartbook(folder, "run --check", writer).split())
    _chartbook(folder, "docs build", writer)
    texts = [path.read_text(encoding="utf-8", errors="replace") for path in (folder / "docs").rglob("*") if path.is_file()]
    assert any("window.OWN = 1" in text for text in texts) and not any("window.PRIVATE" in text for text in texts)


def test_the_scripts_an_html_file_loads(tmp_path):
    from chartbook.sitefiles import scripts_beside

    (tmp_path / "a b.js").write_text("1", encoding="utf-8")
    page = tmp_path / "x.html"
    page.write_text(
        '<!-- <script src="gone.js"></script> --><script src="a%20b.js?v=1"></script><script SRC=\'https://x.org/y.js\'></script>'
        '<script src="//x.org/z.js"></script><script data-src="no.js">let s = "<script src=in.js>"</script><script src=lib/none.js></script>'
        '<script src="data:text/javascript,1"></script><script src="../.env"></script>', encoding="utf-8")
    found, missing = scripts_beside(page)
    assert found == {"a%20b.js?v=1": tmp_path / "a b.js"} and missing == ["lib/none.js", "../.env"]


def test_a_link_opens_what_the_site_has_at_its_section_and_is_words_otherwise(tmp_path):
    """A link to a folder or to a file that is not there left the site for an error, and ``other.md#costs`` opened the page's top."""
    readme = """# P

[folder](src/) [missing](gone.csv) [hidden](.env) [outside](../x.csv) [from the top](/src/run.py) [web](//example.com/a)
[a note](notes/found.md#the-costs) [a notebook](nb.ipynb#two) [a page](site/method.md#costs) [here](#p)
"""
    folder = _project(tmp_path, '[notes.found]\npath = "notes/found.md"\n[notebooks.nb]\npath = "nb.ipynb"\n', {
        "README.md": readme, "src/run.py": "print(1)\n", ".env": "KEY=1\n", "notes/found.md": "# Found\n\n[up](../src/run.py) [top](/src/)\n",
        "site/method.md": "# Method\n",
        "nb.ipynb": json.dumps({"cells": [{"cell_type": "markdown", "metadata": {}, "source": "[a note](notes/found.md) [none](gone.md)"}], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}),
    })
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(text.replace("[scripts]", 'site_dir = "./site/"\n[scripts]', 1), encoding="utf-8")
    _chartbook(folder, "docs build")
    records = _records(folder / "docs")
    assert records["acme/shown"]["docs_links"] == {
        "src/": "asset:", "gone.csv": "asset:", ".env": "asset:", "../x.csv": "asset:", "/src/run.py": "_files/acme--shown/src/run.py",
        "notes/found.md#the-costs": "asset:note/found#the-costs", "nb.ipynb#two": "asset:notebook/nb#two", "site/method.md#costs": "page:method.md#costs",
    }
    assert records["acme/shown:note/found"]["docs_links"] == {"../src/run.py": "_files/acme--shown/src/run.py", "/src/": "asset:"}
    assert records["acme/shown:notebook/nb"]["docs_links"] == {"notes/found.md": "asset:note/found", "gone.md": "asset:"}


@pytest.mark.parametrize(("printed", "shown"), [
    (["\r  0%| | 0/2", "\r 50%|# | 1/2", "\r100%|##| 2/2\n"], "100%|##| 2/2\n"),
    (["a long line\rshort"], "shortg line"), (["one\r\ntwo\r"], "one\ntwo"), (["no return\n", "at all"], "no return\nat all"),
])
def test_a_progress_bar_is_shown_once_as_it_ended(printed, shown):
    """Every step of a bar was one line after another, a hundred for one loop; Jupyter shows the last."""
    from chartbook.sitefiles import settle_progress_bars, settled_streams

    streams = [{"output_type": "stream", "name": "stderr", "text": text} for text in printed]
    other = {"output_type": "stream", "name": "stdout", "text": ["x\n", "y\n"]}
    assert [o["text"] for o in settled_streams([*streams, other])] == [shown, "x\ny\n"]
    assert settle_progress_bars({"cells": [{"outputs": [*streams, other]}, {"cell_type": "markdown"}]}) == ("\r" in "".join(printed))
    assert streams[0]["text"] == printed[0]  # the notebook read is not changed


def test_a_progress_bar_that_printed_a_million_steps_is_read_at_once():
    from chartbook.sitefiles import settled_streams

    (one,) = settled_streams([{"output_type": "stream", "name": "stdout", "text": "x" * 1_000_000 + "\rab" * 1_000_000}])
    assert one["text"].startswith("abx") and len(one["text"]) == 1_000_000


@pytest.mark.parametrize("writer", ["react", "sphinx", "mkdocs"])
def test_each_writer_shows_a_progress_bar_once(tmp_path, writer):
    bar = {"cell_type": "code", "metadata": {}, "source": "fit()", "execution_count": 1,
           "outputs": [{"output_type": "stream", "name": "stderr", "text": "\r step 1 of 2\r step 2 of 2\n"}]}
    folder = _project(tmp_path, '[notebooks.bar]\npath = "bar.ipynb"\n', {
        "bar.ipynb": json.dumps({"cells": [bar], "metadata": {}, "nbformat": 4, "nbformat_minor": 4}),
    })
    _chartbook(folder, "docs build", writer)
    pages = [p.read_text(encoding="utf-8") for p in (folder / "docs").rglob("*") if p.is_file() and "notebooks" in p.parts and p.suffix in (".html", ".js")]
    assert any("step 2 of 2" in page for page in pages) and not any("step 1 of 2" in page for page in pages)


FRONT = "---\ntitle: Its title\ntags: [a, b]\n---\n\n"


@pytest.mark.parametrize("writer", ["react", "sphinx", "mkdocs"])
def test_the_front_matter_of_a_text_is_no_part_of_it(tmp_path, writer):
    """``title: Its title`` was the first line of a note's page, a model card's and a README's, between two rules."""
    folder = _project(tmp_path, '[notes.found]\npath = "found.md"\n[tables.picture]\npath = "./a.png"\ndocs_path = "table.md"\n', {
        "README.md": FRONT + "# P\n\nthe readme\n", "found.md": FRONT + "# Found\n\nthe note\n", "table.md": FRONT + "the table\n", "site/method.md": FRONT + "# Method\n\nthe page\n",
        "site/index_toc.md": "```{toctree}\nmethod\n```\n", "a.png": PICTURE,
    })
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(text.replace("[scripts]", 'site_dir = "./site/"\n[scripts]', 1), encoding="utf-8")
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "-qam", "site"], cwd=folder, check=True)
    _chartbook(folder, "docs build", writer)
    for site in (folder / "docs", _catalog(folder, writer)):
        if writer == "react":
            pages = [json.dumps(_records(site))]
        else:
            pages = [re.sub(r"(?s)<(script|style|head)\b.*?</\1>", "", p.read_text(encoding="utf-8")) for p in site.rglob("*.html")]
        for words in ("the readme", "the note", "the table"):
            assert any(words in page for page in pages), (site, words)
        assert not [page for page in pages if "title: Its title" in page], site


def test_text_between_two_rules_is_not_front_matter():
    from chartbook.writers.stored import without_front_matter

    assert without_front_matter(FRONT + "# P\n") == "# P\n"
    assert without_front_matter(FRONT.replace("\n", "\r\n") + "# P\r\n") == "# P\r\n"
    for kept in ("---\nSome words.\n---\n\nMore\n", "---\n\n---\nx\n", "---\na: [\n---\nx\n", "---\na: 1\n", "# P\n\n---\na: 1\n---\n", ""):
        assert without_front_matter(kept) == kept


@pytest.mark.parametrize("value", [
    "2020-13-45", "!!timestamp x", "!!int ''", "!!bool x",
    "1\n" + "\n".join(f"k{i}: &k{i} " + (f"{{<<: [*k{i - 1}, *k{i - 1}]}}" if i else "{b: 1}") for i in range(60)),
], ids=["no date", "no time", "no number", "no truth", "a merge of merges"])
def test_front_matter_of_another_person_stops_no_catalog(value):
    """Each is well-formed, and cannot be made into a value: an error of the YAML reader's own, or 2 to the 60 steps."""
    from chartbook.writers.stored import inert_markdown

    assert inert_markdown(f"---\na: {value}\n---\nwords\n").strip() == "words"


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_a_readmes_links_to_its_headings_and_its_dollars(tmp_path, writer):
    """On a Sphinx site a README's own list of contents went nowhere, and the words between two prices were a formula."""
    folder = _project(tmp_path, '[notes.found]\npath = "found.md"\n', {name: (
        "# P\n\n- [One](#1-introduction)\n- [Two](#the-costs)\n\n## 1. Introduction\n\nIt cost $5 and $6 then, and $a_1 < b$ holds.\n\n### The costs\n\nmoney\n"
    ) for name in ("README.md", "found.md")})
    said = _chartbook(folder, "docs build", writer)
    assert "1-introduction" not in said
    for page in (folder / "docs" / "index.html", next((folder / "docs").rglob("found.html"), folder / "docs" / "cb" / "found" / "index.html")):
        html = page.read_text(encoding="utf-8")
        ids = set(re.findall(r'\bid="([^"]*)"', html))
        for words in ("One", "Two"):
            (to,) = re.findall(rf'<a [^>]*href="#([^"]*)"[^>]*>(?:<span[^>]*>)?{words}<', html)
            assert to in ids, (page, words, to)
        assert "It cost $5 and $6 then, and " in html
        if writer == "sphinx":  # MkDocs draws no formula
            assert len(re.findall(r'class="math', html)) == 1


@pytest.mark.parametrize(("writer", "build"), [("sphinx", "docs build"), ("sphinx", "docs build --incremental"), ("mkdocs", "docs build")])
def test_a_picture_in_a_block_of_html_is_in_the_site(tmp_path, writer, build):
    """``<p align="center"><img src="figures/a.png"></p>``, as many a README begins, was a broken picture on a Sphinx site."""
    block = '<p align="center">\n  <img src="%s" width="200">\n</p>\n'
    folder = _project(tmp_path, '[notes.found]\npath = "notes/found.md"\n[tables.picture]\npath = "./t.png"\ndocs_path = "table.md"\n', {
        "README.md": "# P\n\n" + block % "figures/a.png", "notes/found.md": "# Found\n\n" + block % "../figures/b.png", "table.md": "Words\n\n" + block % "figures/c.png",
        "site/method.md": "# Method\n\n" + block % "figs/d%20e.png", "site/index_toc.md": "```{toctree}\nmethod\n```\n",
        "figures/a.png": PICTURE + b"a", "figures/b.png": PICTURE + b"b", "figures/c.png": PICTURE + b"c", "site/figs/d e.png": PICTURE + b"d", "t.png": PICTURE,
    })
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(text.replace("[scripts]", 'site_dir = "./site/"\n[scripts]', 1), encoding="utf-8")

    def shown():
        ends, broken = set(), []
        for page in (folder / "docs").rglob("*.html"):
            for src in re.findall(r'<img src="([^"]*)" width="200"', page.read_text(encoding="utf-8")):
                picture = page.parent / src.replace("%20", " ")
                if picture.is_file():
                    ends.add(picture.read_bytes()[len(PICTURE):])
                else:
                    broken.append((page.name, src))
        assert not broken
        return ends

    _chartbook(folder, build, writer)
    assert shown() == {b"a", b"b", b"c", b"d"}
    (folder / "figures" / "a.png").write_bytes(PICTURE + b"again")  # changed, with the page as it was
    (folder / "table.md").write_text("Words\n", encoding="utf-8")
    _chartbook(folder, build, writer)
    assert shown() == {b"again", b"b", b"d"}
    if writer == "sphinx":
        assert not [p for p in (folder / "docs").rglob("c*.png") if p.read_bytes() == PICTURE + b"c"]


def test_a_picture_in_html_with_a_name_no_disk_takes_stops_no_build(tmp_path):
    from chartbook.sitefiles import copy_pictures_in_html

    page = tmp_path / "docs" / "_build" / "html" / "index.html"
    page.parent.mkdir(parents=True)
    page.write_text(f'<p><img src="{"a" * 400}.png"><img src="b.png"></p>', encoding="utf-8")
    (tmp_path / "docs" / "b.png").write_bytes(PICTURE)
    copy_pictures_in_html(tmp_path / "docs", page.parent)
    assert (page.parent / "b.png").read_bytes() == PICTURE


@pytest.mark.parametrize("writer", ["react", "sphinx", "mkdocs"])
def test_a_picture_pasted_into_a_notebook_shows(tmp_path, writer):
    """Jupyter keeps a pasted picture in its cell, under ``attachment:``; a Sphinx site showed a broken picture."""
    def cell(end, name, link):
        return {"cell_type": "markdown", "metadata": {}, "source": f"# Pasted\n\n![a picture]({link})\n",
                "attachments": {name: {"image/png": base64.b64encode(PICTURE + end).decode("ascii")}}}

    alike = cell(b"four", "image.png", "attachment:image.png)\n\n![a picture](attachment:image.jpg")  # another picture, of the same type
    alike["source"] += f"\n![a picture](attachment:{'n' * 300}.png)\n"  # a name no disk takes
    alike["attachments"]["n" * 300 + ".png"] = {"image/png": base64.b64encode(PICTURE + b"six").decode("ascii")}
    alike["attachments"]["image.jpg"] = {"image/png": base64.b64encode(PICTURE + b"five").decode("ascii")}
    cells = [cell(b"one", "image.png", "attachment:image.png"), cell(b"two", "image.png", "attachment:image.png"), cell(b"three", "my shot.png", "attachment:my%20shot.png"), alike]
    folder = _project(tmp_path, '[notebooks.nb]\npath = "nb.ipynb"\n', {"nb.ipynb": json.dumps({"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 4})})
    _chartbook(folder, "docs build", writer)
    if writer == "react":
        said = "".join(p.read_text(encoding="utf-8") for p in (folder / "docs" / "data" / "notebooks").glob("*.js"))
        assert "attachment:" not in said and all(base64.b64encode(PICTURE + end).decode("ascii") in said for end in (b"one", b"two", b"three", b"four", b"five", b"six"))
        return
    page = next(p for p in (folder / "docs").rglob("*.html") if "notebooks" in p.parts and "a picture" in p.read_text(encoding="utf-8"))
    shown = []
    for tag in re.findall(r'<img[^>]*alt="a picture"[^>]*>', page.read_text(encoding="utf-8")):
        src = re.search(r'src="([^"]*)"', tag)[1]
        shown.append(base64.b64decode(src.split(",", 1)[1]) if src.startswith("data:") else (page.parent / src).read_bytes())
    assert [one[len(PICTURE):] for one in shown] == [b"one", b"two", b"three", b"four", b"five", b"six"]


# --- What a Sphinx or an MkDocs site did not show, found by opening one with every kind of exhibit (2026-12-27) ---

OLD = {"nbformat": 3, "nbformat_minor": 0, "metadata": {"name": "x"}, "worksheets": [
    {"metadata": {}, "cells": [
        {"cell_type": "heading", "level": 1, "metadata": {}, "source": ["An old notebook"]},
        {"cell_type": "markdown", "metadata": {}, "source": "See [the chart](cb:chart/pie).\n"},
        {"cell_type": "code", "language": "python", "collapsed": False, "metadata": {}, "prompt_number": 1, "input": ["forty_two()"], "outputs": [
            {"output_type": "stream", "stream": "stdout", "text": ["printed\n"]},
            {"output_type": "pyout", "prompt_number": 1, "metadata": {}, "text": ["42"], "png": base64.b64encode(PICTURE).decode()},
        ]},
    ]},
    {"metadata": {}, "cells": [
        {"cell_type": "code", "language": "python", "collapsed": False, "metadata": {}, "input": "1/0", "outputs": [{"output_type": "pyerr", "ename": "ZeroDivisionError", "evalue": "no", "traceback": ["ZeroDivisionError: no"]}]},
    ]},
]}


def test_a_notebook_of_an_old_jupyter_is_read_as_a_new_one():
    import nbformat

    from chartbook.utils import current_notebook

    new = current_notebook(json.loads(json.dumps(OLD)))
    nbformat.validate(nbformat.from_dict({**new, "cells": [{k: v for k, v in cell.items() if k != "id"} for cell in new["cells"]], "nbformat_minor": 4}))
    assert [cell["cell_type"] for cell in new["cells"]] == ["markdown", "markdown", "code", "code"]
    assert "".join(new["cells"][0]["source"]) == "# An old notebook"
    assert [one["output_type"] for one in new["cells"][2]["outputs"]] == ["stream", "execute_result"]
    assert set(new["cells"][2]["outputs"][1]["data"]) == {"text/plain", "image/png"}
    assert new["cells"][3]["outputs"][0]["output_type"] == "error"
    assert current_notebook(new) == new and current_notebook([1]) == [1]
    # A damaged one is read as far as it goes: what reads it catches no TypeError
    for cells in (5, [{"cell_type": "code", "input": "x", "outputs": 3}], [{"cell_type": "heading", "source": ["a", 3]}]):
        assert "cells" in current_notebook({"nbformat": 3, "worksheets": [{"cells": cells}]})


@pytest.mark.parametrize("writer", ["react", "sphinx", "mkdocs"])
def test_a_notebook_of_an_old_jupyter_has_its_page(tmp_path, writer):
    """It stopped the whole of an MkDocs build ("AttributeError: cells"), and a React site said that it has no cells."""
    _pie(tmp_path, "directory")
    (tmp_path / "plotly.min.js").write_text("window.Plotly = 1", encoding="utf-8")
    folder = _project(tmp_path, '[charts.pie]\ndepends_on = []\npath = "./pie.html"\n[notebooks.old]\npath = "./old.ipynb"\n', {"old.ipynb": json.dumps(OLD)})
    _chartbook(folder, "docs build", writer)
    site = folder / "docs"
    pages = [path for path in site.rglob("*") if path.suffix in (".html", ".js") and "old" in path.as_posix().replace(folder.as_posix(), "")]
    assert any("forty_two" in text and "printed" in text and "ZeroDivisionError" in text for text in (path.read_text(encoding="utf-8") for path in pages))
    front = (site / ("site.js" if writer == "react" else "index.html")).read_text(encoding="utf-8")
    assert "An old notebook" in front


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_an_old_notebook_in_the_site_folder_has_its_page_too(tmp_path, writer):
    """It is copied by another way than one that the manifest names, and still stopped an MkDocs build."""
    folder = _project(tmp_path, '[charts.pie]\ndepends_on = []\nname = "Pie"\npath = "./pie.html"\n', {
        "docs_src/site/index_toc.md": "```{toctree}\nold\n```\n", "docs_src/site/old.ipynb": json.dumps(OLD), "pie.html": "<p>pie</p>",
    })
    _chartbook(folder, "trust", writer)
    _chartbook(folder, "docs build", writer)
    (page,) = (path for path in (folder / "docs/old.html", folder / "docs/old/index.html") if path.is_file())
    text = page.read_text(encoding="utf-8")
    assert "An old notebook" in text and "forty_two" in text and "ZeroDivisionError" in text
    # As one that the manifest names is shown: its link leads to the chart, its code is Python
    assert re.search(r'href="[^"]*pie[^"]*"', text) and "cb:chart/pie" not in text and "highlight-none" not in text
    assert json.loads((folder / "docs_src/site/old.ipynb").read_text(encoding="utf-8")) == OLD


ALTAIR = '<html><head><script src="https://cdn.jsdelivr.net/npm/vega@5"></script></head><body><div id="vis"></div></body></html>'


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_a_catalog_says_why_a_chart_is_not_drawn(tmp_path, writer):
    """An empty white box stood there, or nothing for an SVG file, where the React site and the reference say why and show the preview."""
    folder = _project(tmp_path, "\n".join(
        f'[charts.{name}]\npath = "./{file}"' + ('\npreview_path = "./a.png"' if shown else "")
        for name, file, shown in (("web", "web.html", True), ("bare", "web.html", False), ("drawing", "a.svg", True), ("whole", "whole.html", False))
    ) + "\n", {"web.html": ALTAIR, "whole.html": "<html><body><p>all of it</p></body></html>", "a.png": PICTURE, "a.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>"})
    site = _catalog(folder, writer)

    def frame(name):
        (file,) = site.glob(f"versions/*/*/_static/acme--shown/{name}.html")
        return file.read_text(encoding="utf-8")

    assert "drawn by scripts that are not in its file" in frame("web") and "Content-Security-Policy" in frame("web")
    assert base64.b64encode(PICTURE).decode() in frame("web")
    assert "preview_path" in frame("bare") and "<img" not in frame("bare")
    assert "all of it" in frame("whole")
    page = next(iter(site.glob("cb/charts/acme--shown.drawing*"))).read_text(encoding="utf-8")
    assert "can hold a script" in page
    (picture,) = re.findall(r'<img[^>]* src="([^"]*versions/[^"]*)"', page)
    assert (site / "cb/charts" / picture).resolve().read_bytes() == PICTURE
    # The pipeline's own site draws its own chart as it is
    _chartbook(folder, "docs build", writer)
    assert (folder / "docs/_static/acme--shown/web.html").read_text(encoding="utf-8") == ALTAIR


def test_a_chart_that_asks_the_web_only_for_its_formulas_is_drawn(tmp_path):
    """Plotly's ``write_html(include_mathjax="cdn")`` has the chart whole: its frame draws it, with the formulas as they were typed."""
    import plotly.graph_objects as go

    from chartbook.sitefiles import withheld_chart_page

    chart = tmp_path / "chart.html"
    whole = go.Figure(go.Bar(x=["a"], y=[1])).to_html(include_plotlyjs=True, include_mathjax="cdn")
    assert re.search(r"src=.{0,60}mathjax", whole, re.IGNORECASE)
    chart.write_text(whole, encoding="utf-8")
    assert withheld_chart_page(chart) is None
    chart.write_text(go.Figure(go.Bar(x=["a"], y=[1])).to_html(include_plotlyjs="cdn", include_mathjax="cdn"), encoding="utf-8")
    assert "drawn by scripts that are not in its file" in withheld_chart_page(chart)


def test_publish_stages_the_script_beside_a_chart(tmp_path):
    """The staged chart was an empty box: ``include_plotlyjs="directory"`` leaves plotly.min.js beside it."""
    folder = tmp_path / "pipe"
    folder.mkdir()
    _pie(folder, "directory")
    (tmp_path / "outside.js").write_text("secret", encoding="utf-8")
    _project(folder, '[charts.pie]\ndepends_on = []\npath = "./pie.html"\n[charts.out]\npath = "./out.html"\n', {
        "plotly.min.js": "window.Plotly = 1", "out.html": '<script src="../outside.js"></script>',
    })
    _chartbook(folder, f"publish --publish-dir {(tmp_path / 'staged').as_posix()}")
    staged = {path.name for path in (tmp_path / "staged").rglob("*") if path.is_file()}
    assert {"pie.html", "plotly.min.js"} <= staged and "outside.js" not in staged


@pytest.mark.filterwarnings("default")
def test_publish_stages_no_script_that_the_project_keeps_back(tmp_path):
    """``publish = false`` keeps a file out of the staged folder, also where a chart that is staged loads it."""
    folder = tmp_path / "pipe"
    folder.mkdir()
    page = '<script src="../inner/data.js"></script><script src="rows.js"></script><script src="draw.js"></script>'
    _project(folder, '[charts.c]\ndepends_on = []\npath = "./out/c.html"\n[files.inner]\npath = "./inner"\npublish = false\n[files.rows]\npath = "./out/rows.js"\npublish = false\n', {
        "out/c.html": page, "out/draw.js": "draw()", "out/rows.js": "rows = 1", "inner/data.js": "data = 1",
    })
    said = _chartbook(folder, f"publish --publish-dir {(tmp_path / 'staged').as_posix()}")
    staged = {path.name for path in (tmp_path / "staged").rglob("*") if path.is_file()}
    assert {"c.html", "draw.js"} <= staged and not {"rows.js", "data.js"} & staged
    # Said, and once each: what is staged may be an empty box
    assert said.count("loads inner/data.js, which publish = false keeps back") == 1 == said.count("loads out/rows.js, which publish = false keeps back"), said


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_a_dataframe_with_no_name_has_no_dash_after_its_id(tmp_path, writer):
    folder = _project(tmp_path, '[dataframes.d]\npath = "./d.csv"\n', {"d.csv": "a\n1\n"})
    _chartbook(folder, "docs build", writer)
    (page,) = (path for path in (folder / "docs").rglob("*.html") if path.as_posix().endswith(("dataframes/acme--shown/d.html", "dataframes/acme--shown/d/index.html")))
    title = re.search(r"<h1[^>]*>(.*?)</h1>", page.read_text(encoding="utf-8"), re.DOTALL)[1]
    assert re.sub(r"<a class=\"headerlink.*|<[^>]*>", "", title, flags=re.DOTALL).strip().endswith("acme/shown:d")


def test_a_notebook_that_names_no_language_is_read_as_python():
    """Sphinx warned once for each of its cells, and coloured none: jupytext writes such a notebook."""
    from chartbook.sitefiles import name_the_language

    bare = {"cells": [], "metadata": {}}
    name_the_language(bare)
    assert bare["metadata"]["language_info"]["name"] == "python"
    said = {"cells": [], "metadata": {"jupytext": {"main_language": "R"}}}
    name_the_language(said)
    assert said["metadata"]["language_info"]["name"] == "R"
    for kept in ({"kernelspec": {"name": "ir", "language": "R"}}, {"language_info": {"name": "julia"}}):
        one = {"cells": [], "metadata": dict(kept)}
        name_the_language(one)
        assert one["metadata"] == kept
