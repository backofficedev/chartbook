"""What stands round the drawing of a chart, its title, its legend and the units of its axes, lies on nothing else, at any width and with names of any length.

The title of a chart with two rows in its legend was printed over them: neither could be read. So every chart of
``tests/charts_with_many_words.py`` is opened as its own file, and on the React site, and the boxes of its words are
measured, and not only looked for.

Skipped where there is no browser, as tests/test_sites_in_a_browser.py is.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess

import pytest

from chartbook.writers import react
from tests import charts_with_many_words
from tests.browsing import browser, cannot_run, chartbook, commit  # noqa: F401 (browser is a fixture)

if missing := [name for name in ("sphinx", "mkdocs") if importlib.util.find_spec(name) is None]:
    cannot_run(f"{' and '.join(missing)} is not installed: chartbook-cli[sphinx,mkdocs]")
if not react.is_installed():
    cannot_run("the React shell is not built here: cd web && npm ci && npm run build")

USES_THE_BUILT_SHELL = True  # and not the stand-in that every other test is given (tests/conftest.py)
WIDTHS = [320, 576, 746, 1280]
CHARTS = list(charts_with_many_words.charts())

#: The words round a chart that lie on others, or outside the page or the box that shows them; and how many names its legend has, and how high the drawing is
WORDS = """(chart) => {
    const box = (e) => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; };
    const rows = (e) => { const lines = [...e.querySelectorAll('tspan.line')]; return (lines.length ? lines : [e]).map(box).filter((b) => b[2] > b[0]); };
    const all = [], add = (what, e) => rows(e).forEach((b) => all.push([what, b, e.textContent]));
    chart.querySelectorAll('.gtitle').forEach((e) => add('title', e));
    chart.querySelectorAll('.legend .traces').forEach((e) => { add('legend', e.querySelector('text')); all.push(['sign', box(e.querySelector('.layers')), e.textContent]); });
    chart.querySelectorAll('.annotation-text').forEach((e, i) => add(`unit ${i}`, e));
    chart.querySelectorAll('.xtitle').forEach((e) => add('under', e));
    chart.querySelectorAll('.xtick text, .ytick text, .y2tick text').forEach((e) => add('tick', e));
    const { _size: size, width, height, legend } = chart._fullLayout, { left, top } = chart.getBoundingClientRect();
    const drawing = [left + size.l, top + size.t, left + width - size.r, top + height - size.b];
    const hit = (a, b) => a[0] < b[2] - 1 && b[0] < a[2] - 1 && a[1] < b[3] - 1 && b[1] < a[3] - 1;
    const wrong = [];
    all.forEach(([what, b, said], i) => {
        if (what !== 'tick' && hit(b, drawing)) wrong.push(`${what} over the drawing: ${said}`);
        if (b[0] < left - 1 || b[2] > left + width + 1 || b[1] < top - 1 || b[3] > top + height + 1) wrong.push(`${what} is cut off: ${said}: ${b.map(Math.round)}`);
        for (const [other, c, its] of all.slice(i + 1)) if ((what !== other || what === 'legend') && hit(b, c)) wrong.push(`${what} over ${other}: ${said} | ${its}`);
    });
    const scrolls = chart.querySelector('.legend .scrollbox') && legend._height > chart.querySelector('.legend .bg').getBoundingClientRect().height + 2;
    if (scrolls) wrong.push('the legend is cut off');
    const words = (s) => s.replaceAll('<br>', '').replaceAll(' ', '');
    const wanted = chart._fullLayout.showlegend ? [...chart._fullData.filter((t) => t.showlegend), ...chart._fullLayout.shapes.filter((s) => s.showlegend)].map((t) => words(t.name)) : [];
    const named = [...chart.querySelectorAll('.legendtext')].map((e) => words(e.textContent));
    if (String(wanted.sort()) !== String(named.sort())) wrong.push(`the legend has ${named}, and not ${wanted}`);
    return { wrong, names: named.length, drawing: drawing[3] - drawing[1], wide: document.documentElement.scrollWidth - innerWidth };
}"""


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    """The project, its charts' own files, and its React site."""
    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp("words").resolve()
    with kept_out_of_home(root / "home"):
        folder = charts_with_many_words.project(root / "words")
        subprocess.run(["git", "init", "--quiet", "-b", "main"], cwd=folder, check=True)
        commit(folder, "Charts")
        chartbook(folder, "charts draw")
        chartbook(folder, "docs build")
        yield folder


@pytest.fixture
def page(browser):  # noqa: F811
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    plotly = react.shell_path() / "vendor" / "plotly.min.js"
    context.route(re.compile(r"^https?:"), lambda route: route.fulfill(path=plotly) if "cdn.plot.ly" in route.request.url else route.abort())
    yield context.new_page()
    context.close()


def _measured(frame, page):
    """What :data:`WORDS` says of the chart in a frame, once it says the same twice."""
    frame.wait_for_function("document.querySelector('.js-plotly-plot')?._fullLayout?._size", timeout=20_000)
    was = None
    for _ in range(50):
        page.wait_for_timeout(120)
        now = frame.evaluate(f"({WORDS})(document.querySelector('.js-plotly-plot'))")
        if now == was:
            break
        was = now
    return now


def _said(wrong):
    return "\n".join(f"{name}, {found.get('drawing', 0):.0f} high, {found.get('wide', 0)} too wide: {'; '.join(found['wrong'][:4])}" for name, found in wrong.items())


@pytest.mark.parametrize("width", WIDTHS)
def test_in_the_charts_own_file(drawn, page, width):
    page.set_viewport_size({"width": width, "height": 500})
    wrong = {}
    for name in CHARTS:
        page.goto("about:blank")
        page.goto((drawn / f"_output/charts/{name}.html").as_uri())
        found = _measured(page, page)
        if found["wrong"] or found["drawing"] < 150 or found["wide"] > 0:
            wrong[name] = found
    assert not wrong, _said(wrong)


@pytest.mark.parametrize("width", WIDTHS)
def test_on_the_react_site(drawn, page, width):
    page.set_viewport_size({"width": width, "height": 900})
    wrong = {}
    for name in CHARTS:
        page.goto("about:blank")
        page.goto(f"{(drawn / 'docs/index.html').as_uri()}#/p/acme--words/chart/{name}")
        found = _measured(page, page)
        if found["wrong"] or found["drawing"] < 130:
            wrong[name] = found
    assert not wrong, _said(wrong)


@pytest.mark.parametrize("where", ["_output/charts/a_formula.html", "docs/index.html#/p/acme--words/chart/a_formula"])
def test_when_the_window_is_made_narrower_and_wider_again(drawn, page, where):
    file, _, route = where.partition("#")
    page.goto((drawn / file).as_uri() + (f"#{route}" if route else ""))
    opened = _measured(page, page)
    for width in (400, 800, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_timeout(700)  # Plotly waits a little, and so does the page
        now = _measured(page, page)
        assert not now["wrong"], (width, now)
    assert now == opened


def test_a_part_of_a_chart_has_no_empty_row_for_a_band_out_of_sight(drawn, page):
    """A claim shows a chart of Sphinx's with limits by its address (``chartbook.shown.in_address``): a legend comes or goes, and its room with it."""
    from chartbook import shown

    file = drawn / "_output/charts/a_log_axis.html"
    for years in (["2019-01-01", "2020-12-01"], ["2021-01-01", "2022-12-01"]):
        page.goto("about:blank")
        page.goto(file.as_uri() + shown.in_address({"xaxis": years}, page=file))
        page.wait_for_function("(year) => document.querySelector('.js-plotly-plot')?._fullLayout?.xaxis.range[0].startsWith(year)", arg=years[0][:4], timeout=20_000)
        found = _measured(page, page)
        assert not found["wrong"] and found["names"] == (5 if years[0] == "2019-01-01" else 4)


def test_the_range_buttons_move_no_word_onto_another(drawn, page):
    page.set_viewport_size({"width": 576, "height": 900})
    page.goto(f"{(drawn / 'docs/index.html').as_uri()}#/p/acme--words/chart/everything")
    opened = _measured(page, page)
    for button in ("1Y", "All"):
        page.get_by_role("button", name=button, exact=True).click()
        page.wait_for_timeout(500)
        now = _measured(page, page)
        assert not now["wrong"] and now["drawing"] == opened["drawing"], button


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_in_its_frame_on_a_site_of_sphinx_and_of_mkdocs(drawn, page, tmp_path, writer):
    import shutil

    folder = shutil.copytree(drawn, tmp_path / "words", ignore=shutil.ignore_patterns("docs", "_docs*"))
    chartbook(folder, "docs build", writer)
    for name in ("a_formula", "everything", "bars"):
        (at,) = [one for one in (folder / "docs").rglob(f"*{name}.html") if "charts" in one.relative_to(folder / "docs").parts and "<iframe" in one.read_text(encoding="utf-8")]
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 900})
            page.goto("about:blank")
            page.goto(at.as_uri())
            page.wait_for_function("document.querySelector('iframe')", timeout=20_000)
            for _ in range(100):
                frame = next((one for one in page.frames[1:] if one.evaluate("Boolean(document.querySelector('.js-plotly-plot')?._fullLayout?._size)")), None)
                if frame:
                    break
                page.wait_for_timeout(100)
            assert frame, (name, page.frames)
            found = _measured(frame, page)
            assert not found["wrong"] and found["wide"] <= 0, (name, width, found)
