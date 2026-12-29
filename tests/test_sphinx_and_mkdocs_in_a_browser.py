"""Every page of a Sphinx and of an MkDocs site, opened in a real browser: on a screen, on a phone, and as it prints.

``tests/test_sites_in_a_browser.py`` does it for a React site. A pipeline whose names and texts are chosen to break
a page, with the exhibits people do make beside it (a chart that loads its scripts from the web, one with them in a
file next to it, an SVG, a notebook from before 2015), is built as its own site and in a catalog. Each page is opened
once from the disk, and has to have something on it, in every frame and picture too, with no error on the console,
no missing file, and nothing pushed off a phone's screen or a sheet of paper.

A theme and an exhibit ask the web for scripts, which these pages may do: each is answered here, with no network.
"""

import importlib.util
import re
from urllib.parse import unquote

import pytest

from tests.browsing import PICTURE, browser, cannot_run, chartbook, commit, pipeline  # noqa: F401 (browser is a fixture)

if missing := [name for name in ("sphinx", "mkdocs") if importlib.util.find_spec(name) is None]:
    cannot_run(f"{' and '.join(missing)} is not installed: chartbook-cli[sphinx,mkdocs]")

FROM_THE_WEB = (
    '<html><head><script src="https://cdn.jsdelivr.net/npm/vega@5"></script></head><body><div id="vis"></div>'
    "<script>vega.embed('#vis', {})</script></body></html>"
)
#: What the web answers here: enough of each library for its page to do what it does
STAND_INS = {
    "vega": "window.vega = {embed: (at) => { document.querySelector(at).textContent = 'a chart'; }};",
    "mathjax": "window.MathJax = Object.assign(window.MathJax || {}, {typesetPromise: async () => {}});",
}
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200"><rect width="300" height="200" fill="teal"/></svg>'


def _exhibits(folder):
    """What the pipeline that every writer is tried on does not have."""
    import json

    import plotly.graph_objects as go

    go.Figure(go.Bar(x=["a", "b"], y=[1, 3])).write_html(folder / "_data/beside.html", include_plotlyjs="directory")
    # In these sites a notebook's HTML is part of the page, as in Jupyter, and this would hide all of it
    book = folder / "_data/book.ipynb"
    book.write_text(book.read_text(encoding="utf-8").replace("<style>body{display:none}</style>", ""), encoding="utf-8")
    (folder / "_data/web.html").write_text(FROM_THE_WEB, encoding="utf-8")
    (folder / "_data/web.png").write_bytes(PICTURE)
    (folder / "_data/drawing.svg").write_text(SVG, encoding="utf-8")
    old = {"nbformat": 3, "nbformat_minor": 0, "metadata": {"name": ""}, "worksheets": [{"metadata": {}, "cells": [
        {"cell_type": "heading", "level": 1, "metadata": {}, "source": ["An old notebook"]},
        {"cell_type": "code", "language": "python", "collapsed": False, "metadata": {}, "prompt_number": 1, "input": ["1 + 1"],
         "outputs": [{"output_type": "pyout", "prompt_number": 1, "metadata": {}, "text": ["2"]}]},
    ]}]}
    (folder / "_data/old.ipynb").write_text(json.dumps(old), encoding="utf-8")
    manifest = folder / "chartbook.toml"
    # These writers refuse a title with a sign that means something in their configuration, and say so
    said = manifest.read_text(encoding="utf-8").replace('name = "Pipe <1> & $5"', 'name = "Pipe 1 & 5"')
    manifest.write_text(
        said
        + ('[charts.beside]\npath = "./_data/beside.html"\n'
            # Longer than a line: MkDocs's theme keeps it, unseen, in the bar at the top, and the page scrolled sideways
            f'name = "{"A Rate by Its Duration, Attainment and Reason, " * 5}Monthly"\n'
            '[charts.web]\npath = "./_data/web.html"\npreview_path = "./_data/web.png"\n'
            '[charts.drawing]\npath = "./_data/drawing.svg"\n'
            '[notebooks.old]\npath = "./_data/old.ipynb"\n'),
        encoding="utf-8",
    )
    commit(folder, "exhibits")


@pytest.fixture(scope="module", params=["sphinx", "mkdocs"])
def sites(request, tmp_path_factory):
    """The pipeline's own site, and a catalog of it."""
    from pathlib import Path

    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp(request.param)
    with kept_out_of_home(root / "home"):
        folder = root / "hostile"
        folder.mkdir()
        pipeline(folder)
        _exhibits(folder)
        for line in ("docs build", "run --snapshot", "catalog build"):
            chartbook(folder, line, request.param)
        yield {"own": folder / "docs", "catalog": Path.home() / ".chartbook" / "docs"}


#: What a page is asked, once at each width and once as it prints
LOOK = """() => {
    const main = document.querySelector('main, article, [role=main]');
    return {
        text: document.body.innerText,
        drawn: !main?.checkVisibility() ? 0 : (main?.innerText.trim().length ?? 0) + (main?.querySelectorAll('img, svg, iframe').length ?? 0),
        wide: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        pictures: [...document.images].filter((i) => i.complete && !i.naturalWidth).map((i) => i.getAttribute('src').slice(0, 80)),
        // Words of one column that touch those of the next, and a chart that is not as wide as the text it is in
        close: [...document.querySelectorAll('main table:not(.highlighttable) td + td, article table:not(.highlighttable) td + td')].filter((cell) => {
            const gap = parseFloat(getComputedStyle(cell).paddingLeft) + parseFloat(getComputedStyle(cell.previousElementSibling).paddingRight);
            return cell.checkVisibility() && gap < 4;
        }).length,
        narrow: [...document.querySelectorAll('.cb-embed > iframe')].filter((frame) => frame.clientWidth < 0.9 * frame.closest('.cb-embed').parentElement.clientWidth).length,
        ran: window.RAN,
    };
}"""
#: Whether a frame shows something: a chart drawn, a picture, or words
IN_A_FRAME = "() => !!document.querySelector('.main-svg, canvas, img, table, svg') || document.body.innerText.trim().length > 0"


#: Folders of files that pages show or offer, and are no pages themselves
NO_PAGES = {"_static", "_sources", "_downloads", "assets", "download_chart"}


def _answer(route):
    import plotly.offline

    url = route.request.url.lower()
    body = plotly.offline.get_plotlyjs() if "plotly" in url else next((said for name, said in STAND_INS.items() if name in url), "")
    route.fulfill(status=200, body=body, headers={"access-control-allow-origin": "*"})


@pytest.mark.parametrize("which", ["own", "catalog"])
def test_every_page_is_drawn(sites, browser, which):  # noqa: F811
    site, wrong = sites[which], {}
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    context.route(re.compile(r"^https?:"), _answer)
    page, said = context.new_page(), []
    page.on("console", lambda m: said.append(f"console: {m.text[:200]}") if m.type == "error" and "invalid theme mode" not in m.text else None)  # that one is the theme's, once
    page.on("pageerror", lambda error: said.append(f"error: {str(error)[:200]}"))
    page.on("requestfailed", lambda request: said.append(f"not loaded: {request.url[-120:]}") if "ERR_ABORTED" not in str(request.failure) else None)
    pages = sorted(path for path in site.rglob("*.html") if not NO_PAGES & set(path.relative_to(site).parts) and path.name != "404.html")
    assert len(pages) > 15
    for path in pages:
        page.set_viewport_size({"width": 1280, "height": 900})
        page.emulate_media(media="screen")
        said.clear()
        page.goto(path.as_uri())
        faults = []
        for name, width, media in (("", 1280, "screen"), (" on a phone", 400, "screen"), (" as it prints", 718, "print")):
            page.set_viewport_size({"width": width, "height": 900})
            page.emulate_media(media=media)
            seen = page.evaluate(LOOK)
            if seen["wide"] > 0:
                faults.append(f"it is {seen['wide']} px too wide{name}")
            if seen["close"]:
                faults.append(f"columns of a table run together{name}")
            if seen["narrow"]:
                faults.append(f"a chart in a note is narrower than the text{name}")
        faults += dict.fromkeys(said)
        if not seen["drawn"]:
            faults.append("nothing is drawn")
        if seen["pictures"]:
            faults.append(f"pictures not shown: {seen['pictures']}")
        # A version's own site shows its write-ups in full, as its owner's site does; the catalog's pages do not
        if seen["ran"] and which == "catalog" and "versions" not in path.relative_to(site).parts:
            faults.append("a script of a write-up ran")
        faults += [f"it says {found!r}" for found in re.findall(r".{0,20}(?:\\\$|\[object |\bundefined\b|\bNaN\b|Invalid Date).{0,20}", seen["text"])[:3]]
        for frame in page.frames[1:]:
            if frame.url.startswith("file:") and not frame.evaluate(IN_A_FRAME):
                faults.append(f"an empty frame: {unquote(frame.url)[-60:]}")
        if faults:
            wrong[path.relative_to(site).as_posix()] = faults
    context.close()
    assert not wrong, "\n".join(f"{name}: {'; '.join(faults)}" for name, faults in wrong.items())
