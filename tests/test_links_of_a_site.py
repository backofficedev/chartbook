"""Links between a pipeline's own pages, by the file as it lies in the project and by ``cb:``, on a Sphinx and an MkDocs site; and the check itself.

``tests/conftest.py`` fails any test whose site has a link that leads nowhere. Here every kind of page has every kind of link.
"""

import re
from urllib.parse import quote, unquote

import pytest

from tests import sites
from tests.links_of_a_site import broken, read

pytestmark = pytest.mark.usefixtures("shell_in_other_processes")

#: Every page links to these: the file a person writes, from the project's root, and the page's title there
FILES = {
    "README.md": None, "notes/method.md": "A note", "src/model.ipynb": "A notebook", "site_pages/data.md": "A page of the site",
    "site_pages/two words.md": "A page of two words", "site_pages/not named.ipynb": "A notebook that chartbook.toml does not name",
}
CB = ["cb:chart/c", "cb:dataframe/d", "cb:dataframe/d#x", "cb:table/t", "cb:table/t#a", "cb:claim/peak", "cb:claim/peak#peak", "cb:model/m", "cb:file/f", "cb:note/method", "cb:notebook/model"]


def _links(folder: str) -> str:
    up = "../" if folder else ""
    return "\n\n".join([*(f"[to {file}]({up}{quote(file)})" for file in FILES), *(f"[to {link}]({link})" for link in CB), f"![]({'' if folder else 'pictures/'}a%20picture.png)"]) + "\n"


@pytest.fixture
def project(tmp_path):
    import polars as pl

    folder = tmp_path / "p"
    for name, title in FILES.items():
        text = f"# {title or 'A pipeline'}\n\n{_links(name.rpartition('/')[0])}"
        sites.put(folder, name, sites.notebook(text) if name.endswith(".ipynb") else text)
        sites.put(folder, f"{name.rpartition('/')[0] or 'pictures'}/a picture.png", sites.PICTURE)
    sites.put(folder, "write_ups/a picture.png", sites.PICTURE)
    # What a site tool makes no page of, or one of another name: a menu listed them all the same
    for name in ("README.md", "more/README.md", "more/index.md", "alone/README.md"):
        sites.put(folder, f"site_pages/{name}", f"# Of {name}\n")
    sites.put(folder, "write_ups/of_an_asset.md", f"## Of an asset\n\n{_links('write_ups')}")
    sites.put(folder, "chart.html", "<html><body><p>a chart</p></body></html>")
    sites.put(folder, "model.bin", b"model")
    sites.put(folder, "files/a.txt", "a")
    sites.put(folder, "table.csv", "key,value\na,1\n")
    sites.put(folder, "values.toml", "peak = 5.02\n")
    sites.put(folder, ".gitignore", "docs/\n_docs*/\n")
    pl.DataFrame({"date": ["2020-01-01"], "x": [1.5]}).write_parquet(folder / "d.parquet")
    docs = 'docs_path = "write_ups/of_an_asset.md"\n'
    sites.put(folder, "chartbook.toml", (
        '[project]\nid = "acme/links"\nname = "Links"\nsite_dir = "site_pages"\n[scripts]\nbuild = "echo built"\n'
        f'[charts.c]\nname = "C"\npath = "chart.html"\n{docs}[dataframes.d]\nname = "D"\npath = "d.parquet"\n{docs}'
        f'[tables.t]\nname = "T"\npath = "table.csv"\nkey_col = "key"\n{docs}'
        f'[claims.peak]\nname = "P"\nbody = "It was [5.02](#peak)."\ndata_path = "values.toml"\n{docs}'
        f'[models.m]\nname = "M"\npath = "model.bin"\n{docs}[files.f]\nname = "F"\npath = "files"\n{docs}'
        '[notes.method]\npath = "notes/method.md"\n[notebooks.model]\npath = "src/model.ipynb"\n'
    ))
    sites.commit(folder)
    return folder


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_every_page_leads_to_every_other(writer, project, tmp_path):
    """The conftest check has read the site already: no link of it is dead. Here each is there, and leads to the page it names."""
    site = tmp_path / "site"
    sites.chartbook(project, f"docs build -f {site}", writer)
    pages = {
        "index.html", "data.html", "two words.html", "not named.html", "cb/method.html", "cb/notebooks/acme--links/model.html", "cb/charts/acme--links.c.html",
        *(f"cb/{kind}/acme--links/{name}.html" for kind, name in (("dataframes", "d"), ("tables", "t"), ("claims", "peak"), ("models", "m"), ("files", "f"))),
    }
    for page in pages:
        text = (site / page).read_text(encoding="utf-8")
        for file, title in FILES.items():
            link = re.search(rf'<a [^>]*href="([^"]*)"[^>]*>\s*(?:<[^>]*>)*to {re.escape(file)}<', text)
            assert link, f"{page} has no link to {file}"
            target = (site / page).parent / unquote(link[1].partition("#")[0]) if link[1].partition("#")[0] else site / page
            shown = target.read_text(encoding="utf-8")
            assert re.search(rf"<h1[^>]*>\s*{title or 'Links'}<", shown), f"{page} leads to {link[1]} for {file}"
        for link in CB:
            assert re.search(rf"<a [^>]*>\s*(?:<[^>]*>)*to {re.escape(link)}<", text), f"{page} has no link to {link}"


@pytest.mark.a_dead_link("not%20named.ipynb")  # of a store's files a site has pages and pictures alone, and no notebook that the manifest does not name
@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_a_catalog_leads_on_to_a_versions_pages_and_places(writer, project):
    sites.chartbook(project, "run --snapshot", writer)
    sites.chartbook(project, "catalog build", writer)


def test_the_check_finds_every_kind_of_dead_link(tmp_path):
    site = tmp_path / "site"
    sites.put(site, "a.png", b"")
    sites.put(site, "in/other.html", '<p id="here"></p><a href="../index.html#top">x</a>')
    sites.put(site, "index.html", """
        <a href="in/other.html#here">x</a><a href="#top">x</a><a href="https://example.com/no">x</a><a href="mailto:x@y.z">x</a><img src="data:,"><img src="a.png?v=1">
        <a href="in/other.html#gone">1</a><a href="in/Other.html">2</a><img src="b.png"><img srcset="a.png 1x, c.png 2x"><a href="../outside.html">5</a>
        <script src="s.js"></script><link href="s.css"><iframe src="f.html"></iframe><a href="file:///Users/x/a.html">9</a><a href="#nowhere">10</a><svg><image href="i.png"/></svg>
    """)
    found = "\n".join(broken(site))
    named = ["#gone", "in/Other.html", "b.png", "c.png", "../outside.html", "s.js", "s.css", "f.html", "file:///Users", "#nowhere", "i.png"]
    assert [one for one in named if f"{one}" not in found] == [] and len(broken(site)) == len(named)
    assert "here" in read(site / "in/other.html").places


@pytest.mark.a_dead_link("no_such_page.html")
def test_a_test_may_have_a_dead_link_of_its_own_and_no_other(project, tmp_path):
    sites.put(project, "README.md", "# A pipeline\n\n<a href=\"no_such_page.html\">x</a>\n")
    sites.chartbook(project, f"docs build -f {tmp_path / 'one'}", "mkdocs")
    sites.put(project, "README.md", "# A pipeline\n\n<a href=\"another.html\">x</a>\n")
    with pytest.raises(AssertionError, match="another.html"):
        sites.chartbook(project, f"docs build -f {tmp_path / 'two'}", "mkdocs")
