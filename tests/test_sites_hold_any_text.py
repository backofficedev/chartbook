"""Any text in any field of ``chartbook.toml`` shows on a page as it was written, and leaves the page's structure as it was.

41 bugs were a character in one field on one kind of page: a pipe ended a table's cell, ``$5 to $6`` was a formula,
``<!--`` commented out the rest of the page. Here every field of every kind of asset is given each of a few texts that
hold what Markdown, HTML, YAML and TeX give a meaning to. The same pipeline is made a second time with a plain word in
each field's place, and the two sites are compared: page by page, the same headings, tables, cells and lists, and in
each the text where the plain word is.

The fields come from the manifest's own lists (``tests/sites.py``), so a new one is in this without anybody's thinking of it.
"""

import json
import os
import re
from collections import Counter
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest

from chartbook import manifest
from chartbook.identity import plain_line
from chartbook.writers.sphinx import _without_html
from tests import sites
from tests.fixtures import kept_out_of_home
from tests.links_of_a_site import assert_whole, pages_of

pytestmark = pytest.mark.usefixtures("shell_in_other_processes")

#: Each shorter than what a data preview shows of a column's name
TEXTS = {
    "html": "S&P <A&B> </td></script> &#36; <img onerror=x>",
    "signs": "a_t a_f|$5 to $9 [y](#top) {{7*7}} -- 1% `c`*s*",
    "more--a_b": "100% #1 @word [[x]] ~~s~~ ==m== :x: 1) ^2^",
    "start": "# - ::: {note} &amp; x <!-- two",
    "breaks": "one\n\n# two\n- three\n| a | b |\n---\nfour # \\",
    "letters": "\u202e rtl \uff1cb\uff1e \ufb00 \u00e9 \u540d\u524d \u2028 x",
}
#: What the site tools' own configuration takes of a title: they refuse the rest, and say so
OF_A_TITLE = "S&P 500: r_t, r_f -- 'c'?"
#: A project's own site made with Sphinx or MkDocs reads what the project wrote as Markdown, HTML and all: the owner's own
#: blocks and tags are the owner's. A chart's name is Markdown too, but in a heading, a list and a cell, which it must not end.
OF_THE_OWNERS_OWN = {"description": "S&P 500 a_t a_f | $5 or 9 -- 1% #1 @word < 3 & 4 > 2"}
NO_TAGS = "S&P < A & B > &#36; 1 <2 3> 2"

#: The elements that make a page's structure; the others are part of a line of text
BLOCKS = {
    "h1", "h2", "h3", "h4", "h5", "h6", "table", "thead", "tbody", "tr", "th", "td", "ul", "ol", "li", "dl", "dt", "dd", "p", "pre", "blockquote",
    "div", "section", "article", "figure", "figcaption", "iframe", "img", "hr", "details", "summary", "form", "input", "button", "title", "nav", "main",
    "header", "footer", "aside", "link", "meta", "base", "object", "embed",
}
NO_END = {"img", "hr", "input", "link", "meta", "base", "embed", "br"}


class _Shown(HTMLParser):
    """A page as blocks, each with its text: what a comparison of two pages needs."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.skipping, self.depth = [("", "")], None, 0

    def handle_starttag(self, tag, attributes):
        said = dict(attributes)
        if self.skipping is not None:
            self.depth += tag == self.skipping
        elif tag in ("script", "style", "svg") or "prev-next" in (said.get("class") or "") or "md-footer__inner" in (said.get("class") or ""):
            self.skipping, self.depth = tag, 1  # the pages before and after this one are in the order of their names
        elif tag in BLOCKS:
            handlers = " ".join(sorted(name for name in said if name.startswith("on")))
            # What a page says in its head, and beside a picture, is text of it too
            self.blocks.append((f"{tag} {handlers}".strip(), said.get("alt") or (said.get("content") or "" if tag == "meta" else "")))

    def handle_startendtag(self, tag, attributes):
        self.handle_starttag(tag, attributes)

    def handle_endtag(self, tag):
        if tag == self.skipping:
            self.depth -= 1
            self.skipping = self.skipping if self.depth else None
        elif self.skipping is None and tag in BLOCKS and tag not in NO_END:
            self.blocks.append((f"/{tag}", ""))

    def handle_data(self, data):
        if self.skipping is None:
            self.blocks[-1] = (self.blocks[-1][0], self.blocks[-1][1] + data)


def _blocks(page: Path) -> list:
    shown = _Shown()
    shown.feed(page.read_text(encoding="utf-8"))
    shown.close()
    return shown.blocks


def _one_way(text: str) -> str:
    """Without what a site tool does to any text, and what no two builds share: curly quotes, long dashes, times, sizes and hashes."""
    text = re.sub(r"-{2,3}|[\u2013\u2014]", "-", re.sub("[\u2018\u2019\u201c\u201d'\"`]", "\u2019", text))
    text = re.sub(r"\d{4}-\d\d-\d\d[T ]?(\d\d:\d\d(:\d\d)?[.\d]*)?|\b\d+ [A-Z][a-z]+ 20\d\d|\b[0-9a-f]{7,64}\b|\b[\d.]+ (bytes|KB)", "...", text)
    return " ".join(text.replace("\u2019", " ").split())


def _as_shown(text: str) -> str:
    """A text as a page made for anyone's text has it: one line, HTML's own characters as their look-alikes."""
    return _one_way("".join(map(_without_html, plain_line(text, 100_000)))).replace("( ", "(")  # a text in brackets that begins with a mark nobody sees


def _rendered(text: str) -> str:
    """A text without what Markdown takes for marks: on a project's own site, where a name is Markdown."""
    text = re.sub(r"\]\(#\w+\)|[<\u2039]/?s[>\u203a]|[*\[\]\s~=^:\\\u2039\u203a<>]", "", unescape(unescape(re.sub(" and (?=#|amp;)", "&", _as_shown(text)))))
    return text.replace("and", "&")


class _Words:
    """A plain word for each field that a text is given to, and the text."""

    def __init__(self):
        self.text = {}

    def of(self, name: str, text: str, plain: bool, instead: dict, tags: bool = True):
        def said(field: str) -> str:
            word = re.sub("[^a-z]", "", f"q{name}{field}q".lower())
            own = f"{text} c" if field == "column" else instead.get(field, text if tags or field == "name" else NO_TAGS)  # a frame's columns are told apart
            assert self.text.setdefault(word, own) == own
            return word if plain else own

        return said

    def filled(self, text: str, on_a_page: bool = False) -> str:
        def said(word) -> str:
            own = self.text.get(word[0].lower(), word[0])
            own = plain_line(own, 100_000) if on_a_page and word[0].lower() in self.text else own  # with no blank before it
            return own[:1].upper() + own[1:] if word[0][0] == "Q" else own  # a verdict begins its line, with a capital

        return re.sub("[qQ][a-z]+q", said, text)


def _made_twice(root: Path, writer: str, own: bool) -> tuple:
    """The words, and a site made with them and one with the texts: the pipeline's own site, or a catalog of it."""
    words, made = _Words(), []
    markdown = own and writer != "react"
    for which in ("plain", "texts"):  # of one length, which is that of a path a page shows
        plain, folder = which == "plain", root / which / "p"
        with kept_out_of_home(root / which / "home"):
            Path(os.environ["CHARTBOOK_SYSTEM_SETTINGS"]).write_text("", encoding="utf-8")
            instead = OF_THE_OWNERS_OWN if markdown else {}
            title = {} if writer == "react" else dict.fromkeys(("name", "maintainer", "copyright"), OF_A_TITLE)
            if not markdown:
                title["description"] = TEXTS["start"]  # which llms.txt and a catalog's home page say too
            sites.pipeline(folder, {name: words.of(name, text, plain, instead, not (markdown and name == "html")) for name, text in TEXTS.items()},
                           words.of("project", TEXTS["signs"], plain, {**instead, **title}))
            if own:
                sites.chartbook(folder, f"docs build -f {root / which / 'site'}", writer)
                made.append(root / which / "site")
            else:
                sites.chartbook(folder, "run --snapshot", writer)
                sites.chartbook(folder, "catalog build", writer)
                made.append(Path.home() / ".chartbook/docs")
    return words, *made


def _named(site: Path) -> dict:
    # A tag's page is named for the tag, and a version's own site is one of a pipeline's own, of which the other tests are
    return {page.relative_to(site).as_posix(): page for page in pages_of(site)
            if "/index/" not in page.relative_to(site).as_posix() and page.relative_to(site).parts[0] != "versions"}


def _differences(words: _Words, plain: Path, texts: Path, alike) -> list:
    """Where a page of the site with the texts is not the one with the plain words, with each text in its word's place."""
    before, after = _named(plain), _named(texts)
    assert before.keys() == after.keys() and len(before) > 30
    # An ID as it is written, too: two hyphens were a dash
    wrong = [name for name, page in after.items() if re.search("more(?:\u2013|\u2014|&#8211;|&#8212;|&ndash;)a_b", page.read_text(encoding="utf-8"))]
    for name in before:
        one, two = _blocks(before[name]), _blocks(after[name])
        blocks = Counter(kind for kind, _ in one), Counter(kind for kind, _ in two)
        if blocks[0] != blocks[1]:
            wrong.append(f"{name}: more {dict(blocks[1] - blocks[0])}, fewer {dict(blocks[0] - blocks[1])}")
            continue
        # In any order: a list in the order of its names is another with other names
        said = (Counter(alike(words.filled(text.replace(str(plain.parents[0 if plain.name == "site" else 2]), ""), on_a_page=True)) for _, text in one),
                Counter(alike(text.replace(str(texts.parents[0 if texts.name == "site" else 2]), "")) for _, text in two))
        if said[0] != said[1]:
            wrong.append(f"{name}: shows {list(said[1] - said[0])[:4]}, not {list(said[0] - said[1])[:4]}")
    return wrong


def _which(record, number: int) -> str:
    """What tells one record of a list from the others: its ID. A review's is made of its words, so it goes by its time."""
    said = {**record, **(record.get("fields") or {})} if isinstance(record, dict) else {}
    return str(said.get("reviewed_at") or said.get("id") or number)


def _strings(value, at: str = "") -> list:
    """Every string in a JSON value, with where it is."""
    if isinstance(value, dict):
        return [found for key, inside in value.items() for found in _strings(inside, f"{at}.{key}")]
    if isinstance(value, list):
        # An asset by its ID: a list in the order of the names has another order with other names
        return [found for number, inside in enumerate(value) for found in _strings(inside, f"{at}[{_which(inside, number)}]")]
    return [(at, value)] if isinstance(value, str) else []


def _one_line(text: str) -> str:
    """A text as a catalog keeps it, which is of anyone's making."""
    return plain_line(text, 100_000)


def _given_whole(words: _Words, plain: dict, texts: dict, as_written) -> None:
    """The one JSON file is the other with each text in its word's place."""
    one, two = dict(_strings(plain)), dict(_strings(texts))
    # A preview of a frame is laid out by the width of its names, and a column whose name no address can hold has no record of its own
    given = {words.filled(place): as_written(words.filled(text)) for place, text in one.items()
             if words.filled(text) != text and not place.endswith(".glimpse") and not re.search(r"#q\w+columnq", place)}
    wrong = [(place, two.get(place), text) for place, text in given.items() if as_written(two.get(place) or "") != text]
    assert len(given) > 100 and wrong == []


def _lists_are_whole(words: _Words, plain: Path, texts: Path, as_written=str) -> None:
    """``index.json`` holds each text as it was written, and ``llms.txt`` has as many lines of each kind."""
    _given_whole(words, *(json.loads((site / "index.json").read_text(encoding="utf-8")) for site in (plain, texts)), as_written)
    starts = [Counter(re.match(r"(> ?)*(#+|  - |- )?", line)[0] for line in (site / "llms.txt").read_text(encoding="utf-8").splitlines()) for site in (plain, texts)]
    assert starts[0] == starts[1]


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_a_pipelines_own_site_holds_any_text(writer, tmp_path):
    words, plain, texts = _made_twice(tmp_path, writer, own=True)
    assert _differences(words, plain, texts, _rendered) == []
    _lists_are_whole(words, plain, texts)


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_a_catalog_shows_any_text_as_it_was_written(writer, tmp_path):
    """A catalog shows what other people wrote: nothing of it is Markdown."""
    words, plain, texts = _made_twice(tmp_path, writer, own=False)
    assert _differences(words, plain, texts, _as_shown) == []
    _lists_are_whole(words, plain, texts, _one_line)
    assert_whole(texts)


@pytest.mark.parametrize("own", [True, False], ids=["own", "catalog"])
def test_a_react_site_is_given_any_text_as_it_was_written(own, tmp_path):
    """The shell shows a text as text (``tests/test_sites_in_a_browser.py``), so what matters is that it is given the text whole."""
    words, plain, texts = _made_twice(tmp_path, "react", own)
    as_written = str if own else _one_line
    _lists_are_whole(words, plain, texts, as_written)
    data = [json.loads(re.search(r"= *(\{.*\});?\s*$", (site / "site.js").read_text(encoding="utf-8"), re.DOTALL)[1]) for site in (plain, texts)]
    _given_whole(words, *data, as_written)


def test_every_field_in_the_reference_is_given_a_text_or_says_why_not():
    """A field that the documentation names and the manifest's lists do not is one that no check of them sees."""
    reference = (Path(__file__).parents[1] / "docs_src/reference/configuration.md").read_text(encoding="utf-8")
    parts = dict(re.findall(r"^##+ (.*?)\n(.*?)(?=^##+ |\Z)", reference, re.MULTILINE | re.DOTALL))
    kinds = [text for title, text in parts.items() if title == "Keys Every Asset Takes" or any(title.startswith(f"`[{section}]`") for section in sites.SECTIONS)]
    assert len(kinds) == 1 + len(sites.SECTIONS)
    named = {field for text in kinds for field in re.findall(r"^\| *`([a-z_]+)`", text, re.MULTILINE)}
    assert len(named) > 15 and named - set(manifest._ASSET_KEYS) == set()
    of_a_project = set(re.findall(r"^\| *`([a-z_]+)`", parts["The `[project]` Table"], re.MULTILINE))
    assert len(of_a_project) > 10 and of_a_project - set(manifest.PROJECT_DEFAULTS) - {"id", "requires_chartbook"} == set()


def test_no_reason_is_kept_for_a_field_that_is_gone():
    assert set(sites.NOT_TEXT) - set(manifest._ASSET_KEYS) == set()
    assert set(sites.PROJECT_NOT_TEXT) - set(manifest.PROJECT_DEFAULTS) - {"id", "requires_chartbook"} == set()


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_a_description_of_several_blocks_makes_none_in_a_list(writer, tmp_path):
    """On its own page a description is Markdown, headings and all. In the list of the charts it is one line."""
    sites.one_of_each(tmp_path / "p")
    raw = (tmp_path / "p/chartbook.toml").read_text(encoding="utf-8")
    lists = []
    for name, said in (("one", "Words."), ("several", "First.\\n\\n# Second\\n\\n- third\\n\\n| a | b |\\n|---|---|\\n| c | d |")):
        sites.put(tmp_path / "p", "chartbook.toml", raw.replace("[charts.one]\n", f'[charts.one]\ndescription = "{said}"\n'))
        sites.chartbook(tmp_path / "p", f"docs build -f {tmp_path / name}", writer)
        lists.append(Counter(kind for page in ("index.html", "cb/charts.html") for kind, _ in _blocks(tmp_path / name / page)))
    assert lists[0] == lists[1]


def test_a_notebook_of_the_site_folder_that_printed_half_of_a_character_is_shown(tmp_path):
    """Its copy is written again for the site, and no file takes half of a character: MkDocs, which reads its escape, was stopped."""
    folder = tmp_path / "p"
    sites.put(folder, "README.md", "# A pipeline\n")
    sites.put(folder, "pages/printed.ipynb", sites.notebook("# Printed", ("print(name)", {"text/plain": "a name: \ud800 and é"})))
    sites.put(folder, "chartbook.toml", '[project]\nid = "acme/half"\nsite_dir = "pages"\n[scripts]\nbuild = "echo built"\n')
    sites.commit(folder)
    sites.chartbook(folder, f"docs build -f {tmp_path / 'site'}", "mkdocs")
    assert "a name: " in (tmp_path / "site/printed.html").read_text(encoding="utf-8", errors="replace")
