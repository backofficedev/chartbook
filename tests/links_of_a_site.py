"""Whether every link, picture, frame, script and anchor of a built site's pages is there: read from the files, with no browser.

``tests/conftest.py`` asks it of every Sphinx and MkDocs site that a test builds in its own process.
"""

import os
import re
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

#: What names another file, by element: `*` is any element
NAMES_A_FILE = {
    "*": ("src", "poster"), "a": ("href",), "area": ("href",), "link": ("href",), "object": ("data",), "form": ("action",),
    "image": ("href", "xlink:href"), "img": ("src", "srcset"), "source": ("src", "srcset"),
}
#: The elements that do not end a line of text
IN_A_LINE = {"a", "span", "b", "i", "em", "strong", "small", "sup", "sub", "abbr", "code", "mark", "time", "img", "br", "wbr", "cite", "q", "s", "u"}
#: Folders of files that a page shows or offers, and are no pages of the site: a chart's own HTML, a page's source
NO_PAGES = {"_static", "_sources", "_downloads", "assets", "download_chart"}
#: What is of a program's and no person wrote: a value that is not there put into a sentence. ("None" by itself answers "Linked charts")
A_PROGRAMS = re.compile(
    r"(?!^None$)\bNone\b(?!-)|\bundefined\b|\bNaN\b(?=[.,;:)])|\[object |,\s*(?:[,;)]|\.(?!\w))|(?<!\w)\(\s*[,;)]|[:;]\s*\.(?![\w./])|\.;"
)
#: What shows a file, a formula or code as it is
AS_IT_IS = {"pre", "code", "script", "style", "svg", "textarea", "math", "noscript", "samp"}
ELSEWHERE = re.compile(r"(?i)[a-z][a-z0-9+.-]*:|//")


class _Page(HTMLParser):
    """The links of a page and the places in it that a link may lead to."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.places, self.base = [], set(), None
        self.text, self.inside = [""], []

    def handle_starttag(self, tag, attributes):
        said = dict(attributes)
        if tag in AS_IT_IS or "math" in (said.get("class") or "").split() or tag in self.inside[-1:]:
            self.inside.append(tag)
        elif tag not in IN_A_LINE:
            self.text.append("")
        self.places.update(filter(None, (said.get("id"), said.get("name") if tag == "a" else None)))
        for name in (*NAMES_A_FILE["*"], *NAMES_A_FILE.get(tag, ())):
            if (value := said.get(name)) is None:
                continue
            for one in ([part.split()[0] for part in value.split(",") if part.strip()] if name == "srcset" else [value]):
                if (tag, name, one) not in self.links:
                    self.links.append((tag, name, one))

    def handle_startendtag(self, tag, attributes):
        self.handle_starttag(tag, attributes)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.inside and self.inside[-1] == tag:
            self.inside.pop()
        elif not self.inside and tag not in IN_A_LINE:
            self.text.append("")

    def handle_data(self, data):
        self.text[-1] += "x" if self.inside else data  # a word of its own, whatever it is


def read(path: Path) -> _Page:
    stat = path.stat()
    return _read(str(path), stat.st_size, stat.st_mtime_ns)


@lru_cache(maxsize=4096)
def _read(path: str, *_stamp) -> _Page:
    page = _Page()
    page.feed(Path(path).read_text(encoding="utf-8", errors="replace"))
    page.close()
    return page


def pages_of(site: Path) -> list:
    """The pages of a site, the React sites of a catalog's snapshots left out: those are drawn by scripts."""
    drawn = [folder.parent for folder in site.rglob("site.js")]
    return sorted(
        path for path in site.rglob("*.html")
        if not NO_PAGES & set(path.relative_to(site).parts) and not any(path.is_relative_to(folder) for folder in drawn)
    )


def broken(site: Path) -> list:
    """Each link of a page of *site* that leads nowhere, as ``page: what it names, and why``."""
    site = Path(site)
    wrong, names = [], {}

    def there(path: Path) -> bool:
        """Whether it is a file, by the very name: one disk ignores case, and the web server's does not."""
        folder, name = os.path.split(path)
        if folder not in names:
            names[folder] = set(os.listdir(folder)) if os.path.isdir(folder) else set()
        return name in names[folder]

    root = os.path.abspath(site)
    for page in pages_of(site):
        for tag, attribute, link in read(page).links:
            said, _, place = link.strip().partition("#")
            said, place = unquote(said.split("?")[0]), unquote(place)
            where = f"{page.relative_to(site).as_posix()}: <{tag} {attribute}={link[:120]!r}>"
            if ELSEWHERE.match(link.strip()):
                if link.strip().lower().startswith("file:"):
                    wrong.append(f"{where} is a folder of the computer it was built on")
                continue
            if page.name == "404.html" and said.startswith("/"):
                continue  # served for any address, so by its place from the site's root, which its owner knows
            target = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(page)), said)) if said else os.path.abspath(page)
            if os.path.isdir(target) and said.endswith("/"):
                target = os.path.join(target, "index.html")
            if target != root and not target.startswith(root + os.sep):
                wrong.append(f"{where} leaves the site")
            elif not there(Path(target)):
                wrong.append(f"{where} is not there")
            elif place and tag in ("a", "area") and target.endswith(".html") and place != "top" and not place.startswith("/"):
                if place not in read(Path(target)).places:
                    wrong.append(f"{where} names a place that its page does not have")
    return wrong


def odd_words(site: Path) -> list:
    """Each line of a page of *site* with what no person wrote in it (:data:`A_PROGRAMS`), as ``page: the line``."""
    return [
        f"{page.relative_to(site).as_posix()}: {' '.join(line.split())[:200]}"
        for page in pages_of(Path(site)) for line in read(page).text if A_PROGRAMS.search(line.strip())
    ]


def assert_whole(site: Path, known: tuple = ()) -> None:
    """No page of *site* has a broken link or a word that is a program's, but for those with one of the *known* texts in them."""
    wrong = [one for one in dict.fromkeys(broken(site)) if not any(text in one for text in known)]
    assert not wrong, f"{len(wrong)} link(s) of the site lead nowhere:\n" + "\n".join(wrong[:12])
    odd = [one for one in dict.fromkeys(odd_words(site)) if not any(text in one for text in known)]
    assert not odd, "a page shows what no person wrote, as where a value is not there:\n" + "\n".join(odd[:12])

