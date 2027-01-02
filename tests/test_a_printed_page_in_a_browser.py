"""A page printed, or saved as a PDF, has each chart in its place, whole and in dark ink, whatever the window was.

Plotly sizes a drawing in pixels for the screen and writes the theme's colours in it. Printed from a wide window a chart
covered the note, the sources and what followed it, and from the dark theme its words were pale grey on white. So each
kind of page that shows a chart is printed from several windows, in both themes, on a sheet that stands and one that lies.

Skipped where there is no browser, as tests/test_sites_in_a_browser.py is.
"""

from __future__ import annotations

import re
from datetime import date

import pytest

from chartbook.writers import react
from tests.browsing import browser, cannot_run, chartbook  # noqa: F401 (browser is a fixture)
from tests.three_pipelines import _text

if not react.is_installed():
    cannot_run("the React shell is not built here: cd web && npm ci && npm run build")

USES_THE_BUILT_SHELL = True  # and not the stand-in that every other test is given (tests/conftest.py)

PROJECT = """[project]
id = "acme/drawn"
name = "Drawn"

[dataframes.yields]
name = "Yields by month"
path = "./_data/yields.parquet"
date_col = "date"
sources = ["Bureau of Things"]
series.a = { name = "10-year yield", unit = "pct" }
series.b = { name = "2-year yield", unit = "pct" }

[dataframes.slopes]
name = "Slopes"
path = "./_data/yields.parquet"
date_col = "date"
depends_on = ["dataframe/yields"]

[charts.both]
name = "Yields"
caption = "Average of each month."
data = "dataframe/yields"
y = ["a", "b"]
shade = [{ label = "Recession", x = ["2020-03", "2020-04"] }]

[charts.slope]
name = "The slope"
caption = "Ten years less two."
data = "dataframe/slopes"
y.slope = { formula = "100 * (a - b)", label = "10-year less 2-year", unit = "bps" }

[charts.framed]
name = "Made by a script"
path = "./framed.html"
caption = "As its script draws it."
depends_on = ["dataframe/slopes"]

[claims.higher]
name = "The end of the year"
body = "The ten-year [ended](cb:chart/both) above the two-year."
shown_by = [{ asset = "chart/both", x_range = ["2024-01", "2026-12"] }, "chart/slope"]

[notes.outlook]
name = "Outlook"
path = "./outlook.md"
"""
OUTLOOK = """# Outlook

Before the first chart.

![](cb:chart/both)

Between the two.

![](cb:chart/framed)

After the last.
"""
#: A chart that no page can draw again: a canvas as wide as its window, with a mark in its last corner
FRAMED = "<!doctype html><body style='margin:0'><canvas id=c></canvas><script>c.width=innerWidth;c.height=innerHeight;const x=c.getContext('2d');x.fillRect(innerWidth-20,innerHeight-20,20,20)</script>"

#: Each page, how many charts it has, and what it says under them
PAGES = {
    "chart/both": (1, ["Yields", "Note: Average of each month.", "Sources: Bureau of Things", "Percent"]),
    "chart/framed": (1, ["Made by a script", "As its script draws it.", "Sources: Bureau of Things"]),
    "claim/higher": (2, ["The end of the year", "Note: Average of each month.", "Note: Ten years less two.", "Sources: Bureau of Things", "Basis points"]),
    "note/outlook": (2, ["Before the first chart.", "Between the two.", "After the last.", "Note: Average of each month."]),
    "data/yields": (0, ["Yields by month", "Slopes"]),
}
#: As much of a sheet of Letter paper as its margins leave, standing and lying
SHEETS = {"portrait": (710, 950), "landscape": (950, 710)}

#: Of the page as it is printed: each word that stands on another, is pale or cut, and each chart that is not whole
ON_PAPER = """() => {
    const wrong = [], words = [], W = document.documentElement.clientWidth;
    if (document.documentElement.scrollWidth > W) wrong.push(`wider than the sheet: ${document.documentElement.scrollWidth} of ${W}`);
    const light = (colour) => {
        const [r, g, b, a = 1] = colour.match(/[\\d.]+/g).map(Number);
        return a * (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 + (1 - a);
    };
    const walk = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
    for (let node; (node = walk.nextNode());) {
        const of = node.parentElement, look = getComputedStyle(of), text = node.textContent.trim();
        if (!/[\\p{L}\\p{N}]/u.test(text) || of.closest('style, script, .katex-mathml, .sr-only, [data-years]') || !of.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) continue;
        const range = document.createRange();
        range.selectNodeContents(node);
        for (const box of range.getClientRects()) if (box.width > 1 && box.height > 1) words.push({ text: text.slice(0, 40), box });
        const ink = of.closest('svg') ? look.fill : look.color;
        if (/^rgb/.test(ink) && light(ink) > 0.55) wrong.push(`pale: ${text.slice(0, 40)} ${ink}`);
    }
    words.forEach((a, i) => words.slice(i + 1).forEach((b) => {
        const wide = Math.min(a.box.right, b.box.right) - Math.max(a.box.left, b.box.left);
        const high = Math.min(a.box.bottom, b.box.bottom) - Math.max(a.box.top, b.box.top);
        if (wide > 2 && high > 0.35 * Math.min(a.box.height, b.box.height)) wrong.push(`"${a.text}" on "${b.text}"`);
    }));
    const charts = [...document.querySelectorAll('main .js-plotly-plot, main iframe')].filter((one) => one.getBoundingClientRect().height > 0);
    for (const chart of charts) {
        const { left, right, top, bottom, width, height } = chart.getBoundingClientRect();
        if (left < -1 || right > W + 1 || width < 250 || height < 150) wrong.push(`a chart from ${left} to ${right}, ${height} high, on a sheet of ${W}`);
        for (const { text, box } of words) {
            const inside = box.left >= left - 1 && box.right <= right + 1 && box.top >= top - 1 && box.bottom <= bottom + 1;
            const beside = box.right <= left + 1 || box.left >= right - 1 || box.bottom <= top + 1 || box.top >= bottom - 1;
            if (!inside && !beside) wrong.push(`"${text}" on the edge of a chart`);
            if (inside && chart.tagName === 'IFRAME') wrong.push(`"${text}" on a framed chart`);
        }
        const lines = [...chart.querySelectorAll('.gridlayer path')].map((one) => light(getComputedStyle(one).stroke));
        if (lines.some((one) => one < 0.7)) wrong.push('a grid as dark as the lines');
    }
    const first = charts[0]?.getBoundingClientRect();
    return { wrong, charts: charts.length, ends: first ? first.bottom + scrollY : 0, said: document.querySelector('main').innerText + [...document.querySelectorAll('main .js-plotly-plot text')].map((one) => one.textContent).join(' ') };
}"""
#: What the screen shows, but for the names that Plotly gives to parts of a drawing
ON_SCREEN = "() => [...document.querySelectorAll('.js-plotly-plot')].map((one) => one.outerHTML).join() + [...document.querySelectorAll('main iframe')].map((one) => [one.clientWidth, one.clientHeight, one.parentElement.outerHTML]).join()"


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    import polars as pl

    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp("printed").resolve()
    with kept_out_of_home(root / "home"):
        folder = root / "drawn"
        (folder / "_data").mkdir(parents=True)
        months = pl.date_range(date(2019, 1, 1), date(2026, 12, 1), "1mo", eager=True)
        pl.DataFrame({"date": months, "a": [3 + at / 96 for at in range(96)], "b": [2 + at / 50 for at in range(96)]}).write_parquet(folder / "_data/yields.parquet")
        for name, text in {"chartbook.toml": PROJECT, "README.md": "# Drawn\n", "outlook.md": OUTLOOK, "framed.html": FRAMED}.items():
            _text(folder / name, text)
        chartbook(folder, "charts draw")
        chartbook(folder, "docs build")
        yield folder / "docs"


@pytest.mark.parametrize(("width", "scheme"), [(390, "light"), (1100, "dark"), (1440, "dark"), (1920, "light")])
@pytest.mark.parametrize("where", PAGES)
def test_a_printed_page_is_whole_and_the_screen_is_as_before(site, browser, where, width, scheme):  # noqa: F811
    charts, says = PAGES[where]
    window = {"width": width, "height": 900}
    context = browser.new_context(viewport=window, color_scheme=scheme)
    context.route(re.compile(r"^https?:"), lambda route: route.abort())
    page = context.new_page()
    try:
        page.goto(f"{(site / 'index.html').as_uri()}#/p/acme--drawn/{where}")
        page.wait_for_function("(n) => document.querySelector('main h1') && document.querySelectorAll('main .js-plotly-plot .main-svg, main iframe.cb-chart-frame').length >= n", arg=charts, timeout=20_000)
        page.wait_for_timeout(500)
        before = page.evaluate(ON_SCREEN)
        for lying in (False, True):  # as the browser itself prints
            assert len(page.pdf(format="Letter", landscape=lying)) > 10_000
        assert page.evaluate(ON_SCREEN) == before

        for sheet, (wide, high) in SHEETS.items():  # and as it can be measured
            page.evaluate("dispatchEvent(new Event('beforeprint'))")
            page.set_viewport_size({"width": wide, "height": high})
            page.emulate_media(media="print", color_scheme=scheme)
            page.evaluate("new Promise((then) => requestAnimationFrame(() => requestAnimationFrame(then)))")
            seen = page.evaluate(ON_PAPER)
            assert not seen["wrong"], (sheet, seen["wrong"][:12])
            assert seen["charts"] == charts, sheet
            assert not [words for words in says if words not in seen["said"]], (sheet, seen["said"])
            if where.startswith("chart/"):
                assert seen["ends"] < high, f"{sheet}: the chart is not on the sheet of its title"
            page.emulate_media(media="screen", color_scheme=scheme)
            page.set_viewport_size(window)
            page.evaluate("dispatchEvent(new Event('afterprint'))")
            page.wait_for_timeout(300)
    finally:
        context.close()
