"""A number that a page shows as linked to a claim's value is one that ``chartbook run --check`` holds to that value.

ChartBook's one promise about a number in a text: linked to its value, it
cannot go out of step without a word. It was broken a dozen times, each time
in one place or one way of writing alone: a Quarto div, a number after an
escaped bracket, an HTML anchor, a notebook of the site folder, a table that
is a Markdown file. The page showed the link and the check read past it.

So here is one project whose every stored value is 1.0 and whose every
number is wrong: 4.001, 4.002 and on, each written another way
(:data:`WAYS`) or in another place (:func:`_places`). The site is built, its
pages are read as a browser reads them, and each number they link to its
value has to be one the check called wrong. What is left out is listed in
:data:`NOT_READ` with why, and is taken off that list when it is read.

A new way to write a text, or a new place for one, needs a line here.
About 6 s.
"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner
from sites import PICTURE, commit, notebook, put

from chartbook import config, crosslinks

#: The ways to write a linked number: L is the link [4.001](cb:claim/c#k001), and NN its three digits.
#: (A number linked in the title of a whole page is not here: Sphinx repeats it in every page's list of pages, where it leads astray.)
WAYS = {
    "plain": "It was L.",
    "emphasis": "It was **L** and _so_.",
    "bold in the label": "It was [**4.NN**](cb:claim/c#kNN).",
    "code in the label": "It was [`4.NN`](cb:claim/c#kNN).",
    "a picture in the label": "It was [![4.NN](pic.png)](cb:claim/c#kNN).",
    "a label over two lines": "It was [about\n4.NN](cb:claim/c#kNN).",
    "an escaped point": "It was [4\\.NN](cb:claim/c#kNN).",
    "a point as an entity": "It was [4&#46;NN](cb:claim/c#kNN).",
    "after an escaped bracket": "It was \\[so\\] L.",
    "after an escaped backquote": "It was \\`so L.",
    "in brackets": "It was (L) and [L].",
    "a reference": "It was [4.NN][rNN].\n\n[rNN]: cb:claim/c#kNN",
    "a shortcut reference": "It was [4.NN].\n\n[4.NN]: cb:claim/c#kNN",
    "a collapsed reference": "It was [4.NN][].\n\n[4.NN]: cb:claim/c#kNN",
    "a definition over two lines": "It was [4.NN][rNN].\n\n[rNN]:\n  cb:claim/c#kNN",
    "with a title": 'It was [4.NN](cb:claim/c#kNN "the peak").',
    "with a title in brackets": "It was [4.NN](cb:claim/c#kNN (the peak)).",
    "an address in angle brackets": "It was [4.NN](<cb:claim/c#kNN>).",
    "an address on the next line": "It was [4.NN](\ncb:claim/c#kNN).",
    "an address on the next line of a quotation": "> It was [4.NN](\n> cb:claim/c#kNN).",
    "a bracket on the next line": "It was [4.NN](cb:claim/c#kNN\n).",
    "an HTML anchor": 'It was <a href="cb:claim/c#kNN">4.NN</a>.',
    "an HTML anchor of two attributes": "It was <a class='x' href='cb:claim/c#kNN'>4.NN</a>.",
    "an HTML anchor in a block": '<div>\n<p>It was <a href="cb:claim/c#kNN">4.NN</a>.</p>\n</div>',
    "in a div with blank lines": "<div>\n\nIt was L.\n\n</div>",
    "in details": "<details><summary>More</summary>\n\nIt was L.\n\n</details>",
    "in an HTML table": "<table><tr><td>\n\nL\n\n</td></tr></table>",
    "raised": "It was <sup>L</sup>.",
    "a list": "- one\n- it was L\n",
    "a list in a list": "- one\n\n  - two\n\n    - three L\n",
    "a numbered list by four": "1.  It was\n\n    L",
    "far into a list": "- a\n\n      L",
    "a task": "- [ ] it was L",
    "a definition list": "Term\n: it was L",
    "a quotation": "> It was L.",
    "a heading": "## It was L",
    "a heading with a rule": "Title L\n-----",
    "a cell": "| a | b |\n|---|---|\n| x | L |",
    "a footnote": "Words[^fNN].\n\n[^fNN]: It was L.",
    "after a hard break": "One\\\nit was L",
    "three spaces in": "   It was L.",
    "after code by a tab": "\tcode\n\nIt was L.",
    "after a lone backquote": "A lone ` and it was L.",
    "between dollars": "It cost $5 and L; then $7.",
    "after math": "$x_1$ costs $5 and it was L of $6.",
    "after display math": "$$\nx\n$$\nIt was L.",
    "after a comment": "<!-- a --> It was L. <!-- b -->",
    "after a comment of two lines": "<!--\n-->\nIt was L.",
    "after a comment that is code": "`<!--` It was L. `-->`",
    "after a comment of MyST's": "% a comment\nIt was L.",
    "after a block break": "+++\nIt was L.",
    "struck through": "It was ~~L~~.",
    "with attributes": "It was L{.big}.",
    "a span of Quarto's": "It was [L]{.big}.",
    "a div of Quarto's": "::: {.callout-note}\nIt was L.\n:::",
    "a div of Quarto's with a title": '::: {.callout-note title="Rates"}\nIt was L.\n:::',
    "a named div": "::: warning\nIt was L.\n:::",
    "a note": ":::{note}\nIt was L.\n:::",
    "a note by backquotes": "```{note}\nIt was L.\n```",
    "a note by tildes": "~~~{warning}\nIt was L.\n~~~",
    "the first line of a note": ":::{note} It was L\nWords.\n:::",
    "a note in a note": "::::{note}\n:::{tip}\nIt was L.\n:::\n::::",
    "a note in a list": "- one\n\n  :::{note}\n  It was L.\n  :::",
    "an admonition": ":::{admonition} Title\n:class: tip\nIt was L.\n:::",
    "the title of an admonition": ":::{admonition} It was L\nWords.\n:::",
    "the title of an admonition in a list": "- one\n\n  :::{admonition} It was L\n  Words.\n  :::",
    "the title of a table": "```{table} It was L\n| a |\n|---|\n| x |\n```",
    "the caption of a figure": "```{figure} pic.png\nIt was L.\n```",
    "a table by lists": "```{list-table}\n* - a\n  - L\n```",
    "an epigraph": "```{epigraph}\nIt was L.\n```",
    "a dropdown": ":::{dropdown} T\nIt was L.\n:::",
    "a card": "::::{grid} 2\n:::{grid-item-card} T\nIt was L.\n:::\n::::",
    "for HTML alone": "```{only} html\nIt was L.\n```",
}

#: What a page links and the check does not read, with why
NOT_READ = {
    "way: far into a list": "six spaces are code to CommonMark, which Sphinx and the React site follow, and text to MkDocs alone",
    "place: an HTML output of a notebook": "is a program's own HTML, which may be anything: only Markdown is read",
}


def _link(n: int) -> str:
    return f"[4.{n:03}](cb:claim/c#k{n:03})"


class _Numbers:
    """Hands out the numbers, and remembers what each is written in."""

    def __init__(self):
        self.of: dict = {}

    def __call__(self, name: str, written: str = "It was L.") -> str:
        assert name not in self.of.values()
        n = len(self.of) + 1
        self.of[n] = name
        return re.sub(r"\bL\b", _link(n), written).replace("NN", f"{n:03}")


def _places(folder: Path, at: _Numbers) -> dict:
    """The files of a project with a number in every place whose text a page of its site shows; its manifest."""
    import polars as pl

    pl.DataFrame({"d": [1.0]}).write_parquet(folder / "d.parquet")
    put(folder, "pic.png", PICTURE)
    put(folder, "chart.html", "<html><body>c</body></html>")
    put(folder, "keyed.csv", "key,v\na,1\n")
    put(folder, "model.bin", b"m")
    put(folder, "file.txt", "f")
    put(folder, ".gitignore", "out/\n_docs*/\n")
    put(folder, "README.md", "# R\n\n" + at("place: the README"))
    put(folder, "ways.md", "\n".join(f"# Ways\n\nWay {way}.\n\n{at('way: ' + way, written)}\n" for way, written in WAYS.items()))
    put(folder, "note.md", "# N\n\n" + at("place: a note"))
    put(folder, "note.ipynb", notebook("# N\n\n" + at("place: a note that is a notebook")))
    put(folder, "work.ipynb", notebook(
        "# W\n\n" + at("place: a cell of a notebook"),
        ("1", {"text/markdown": at("place: a Markdown output of a notebook"), "text/plain": "x"}),
        ("1", {"text/html": at("place: an HTML output of a notebook", '<a href="cb:claim/c#kNN">4.NN</a>')}),
    ))
    put(folder, "docs_src/site/more.md", "# M\n\n" + at("place: a page of the site folder"))
    put(folder, "docs_src/site/deep/x.md", "# D\n\n" + at("place: a page of a folder of it"))
    put(folder, "docs_src/site/index_toc.md", "# T\n\n" + at("place: index_toc.md") + "\n")
    put(folder, "docs_src/site/own.ipynb", notebook("# S\n\n" + at("place: a notebook of the site folder")))
    put(folder, "table.md", "| a | v |\n|---|---|\n| x | " + at("place: a table that is a Markdown file", "L") + " |\n")
    put(folder, "body.md", at("place: body_path"))
    raw: dict = {
        "project": {"id": "acme/p", "name": "P"},
        "notes": {"ways": {"path": "ways.md"}, "n": {"path": "note.md"}, "b": {"path": "note.ipynb"}},
        "notebooks": {"w": {"path": "work.ipynb"}},
        "dataframes": {"d": {"path": "d.parquet"}},
        "charts": {"h": {"path": "chart.html"}},
        "tables": {"t": {"path": "keyed.csv", "key_col": "key"}, "m": {"path": "table.md"}},
        "models": {"m": {"path": "model.bin"}},
        "files": {"f": {"path": "file.txt"}},
        "claims": {"o": {"body": at("place: body")}, "p": {"body_path": "body.md"}},
    }
    for section, entries in list(raw.items()):
        if section in ("project", "notes", "notebooks"):
            continue  # a note's and a notebook's text is its file
        for name, entry in list(entries.items())[:1]:
            entry["docs"] = at(f"place: docs of {section}")
            put(folder, f"docs/{section}.md", at(f"place: docs_path of {section}"))
            entries[f"{name}2"] = {**{k: v for k, v in entry.items() if k != "docs"}, "docs_path": f"docs/{section}.md"}
            if section == "claims":
                entries["o2"]["body"] = "b"
    put(folder, "values.toml", "".join(f"k{n:03} = 1.0\n" for n in at.of))
    raw["claims"]["c"] = {"body": "b", "data_path": "values.toml"}
    return raw


class _Links(HTMLParser):
    """Every link of a page, with the text and the pictures' words in it."""

    def __init__(self):
        super().__init__()
        self.open = None
        self.text = ""
        self.found: list = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.open, self.text = dict(attrs).get("href") or "", ""
        elif tag == "img":
            self.text += dict(attrs).get("alt") or ""

    def handle_data(self, data):
        self.text += data

    def handle_endtag(self, tag):
        if tag == "a" and self.open is not None:
            self.found.append((self.open, self.text))
            self.open = None


def _linked_on(site: Path) -> set:
    """The numbers that the pages of a built site show as links to their own value."""
    found = set()
    for page in site.rglob("*.html"):
        reader = _Links()
        reader.feed(page.read_text(encoding="utf-8"))
        for address, text in reader.found:
            for digits in re.findall(r"4\.(\d\d\d)", text):
                if f"k{digits}" in address:
                    found.add(int(digits))
    return found


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    folder = tmp_path_factory.mktemp("linked") / "p"
    folder.mkdir()
    at = _Numbers()
    raw = _places(folder, at)
    put(folder, "chartbook.toml", tomli_w.dumps(raw))
    commit(folder)
    return folder, at.of, raw


@pytest.fixture
def run(project, monkeypatch, tmp_path):
    from chartbook.cli import main

    monkeypatch.chdir(project[0])
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))

    def typed(*line: str, code: int = 0) -> str:
        result = CliRunner().invoke(main, list(line))
        assert result.exit_code == code, result.output
        return result.stdout

    return typed


def _called_wrong(answer: str) -> set:
    return {int(n) for n in re.findall(r"claim/c#k(\d\d\d)", answer)}


def test_the_check_and_the_audit_read_the_same_numbers(project, run):
    folder, of, _ = project
    checked = _called_wrong(json.dumps(json.loads(run("run", "--check", "--json", code=1))["result"]["problems"]))
    audited = _called_wrong(json.dumps(json.loads(run("audit", "--json", code=1))["result"]))
    assert {of[n] for n in checked ^ audited} == set()
    unread = {name for n, name in of.items() if n not in checked}
    assert unread == set(NOT_READ), "read by no check, or listed in NOT_READ and read"


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_every_number_a_page_links_is_one_the_check_read(project, run, monkeypatch, tmp_path, writer):
    folder, of, _ = project
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", writer)
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.delenv("CHARTBOOK_SITE_THEME", raising=False)
    run("docs", "build", str(tmp_path / "site"))
    linked = _linked_on(tmp_path / "site")
    assert len(linked) > 0.8 * len(of), f"the pages show {len(linked)} of {len(of)} numbers: they were not read"
    checked = _called_wrong(run("run", "--check", "--json", code=1))
    unheld = {of[n] for n in linked - checked}
    assert unheld <= set(NOT_READ), f"{writer} links these to their value, and no check read them: {sorted(unheld - set(NOT_READ))}"


def test_publish_looks_through_the_same_texts(project):
    """A link to an asset with ``publish = false`` is refused in each place that a page shows it."""
    from chartbook import publish
    from chartbook.manifest import load_manifest

    folder, of, raw = project
    manifest = load_manifest(folder)
    hidden = json.loads(json.dumps(raw["claims"]["c"]))
    manifest["claims"]["c"] = {**manifest["claims"]["c"], **hidden, "publish": False}
    with pytest.raises(Exception) as said:
        publish._check_publish_crossrefs(manifest, folder)
    refused = str(said.value).count("links to unpublished asset 'claim/c'")
    read = sum(len(crosslinks.extract_links(page.text, owner_claim=page.owner_claim)) for page in crosslinks.prose_of(load_manifest(folder), folder))
    assert refused == read >= len(of) - len(NOT_READ)
