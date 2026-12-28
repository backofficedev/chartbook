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
#: Folders of files that a page shows or offers, and are no pages of the site: a chart's own HTML, a page's source
NO_PAGES = {"_static", "_sources", "_downloads", "assets", "download_chart"}
ELSEWHERE = re.compile(r"(?i)[a-z][a-z0-9+.-]*:|//")


class _Page(HTMLParser):
    """The links of a page and the places in it that a link may lead to."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.places, self.base = [], set(), None

    def handle_starttag(self, tag, attributes):
        said = dict(attributes)
        self.places.update(filter(None, (said.get("id"), said.get("name") if tag == "a" else None)))
        for name in (*NAMES_A_FILE["*"], *NAMES_A_FILE.get(tag, ())):
            if (value := said.get(name)) is None:
                continue
            for one in ([part.split()[0] for part in value.split(",") if part.strip()] if name == "srcset" else [value]):
                if (tag, name, one) not in self.links:
                    self.links.append((tag, name, one))

    handle_startendtag = handle_starttag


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


def assert_whole(site: Path, known: tuple = ()) -> None:
    """No page of *site* has a broken link, but for those with one of the *known* texts in them."""
    wrong = [one for one in dict.fromkeys(broken(site)) if not any(text in one for text in known)]
    assert not wrong, f"{len(wrong)} link(s) of the site lead nowhere:\n" + "\n".join(wrong[:12])

