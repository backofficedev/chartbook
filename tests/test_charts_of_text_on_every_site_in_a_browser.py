"""A chart written as a few lines of ``chartbook.toml`` is drawn on every page that shows it, with no network.

ChartBook's own page of such a chart loads Plotly from the web, so that it is no five megabytes. On a catalog's pages
made by Sphinx or MkDocs its frame was an empty box: the frame's policy lets it ask for nothing. So each writer builds
each kind of site, and the chart's page and the page of a claim that shows it are opened with the network cut.

Skipped where there is no browser, as tests/test_sites_in_a_browser.py is.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
from datetime import date
from pathlib import Path

import pytest

from chartbook.writers import react
from tests.browsing import browser, cannot_run, chartbook, commit  # noqa: F401 (browser is a fixture)
from tests.three_pipelines import _text

if missing := [name for name in ("sphinx", "mkdocs") if importlib.util.find_spec(name) is None]:
    cannot_run(f"{' and '.join(missing)} is not installed: chartbook-cli[sphinx,mkdocs]")
if not react.is_installed():
    cannot_run("the React shell is not built here: cd web && npm ci && npm run build")

USES_THE_BUILT_SHELL = True  # and not the stand-in that every other test is given (tests/conftest.py)

PROJECT = """[project]
id = "acme/drawn"
name = "Drawn"
code = "src/settings.py"

[dataframes.yields]
path = "./_data/yields.parquet"
date_col = "date"
sources = ["Bureau of Things"]
code = ["./src/pull.py", "src/sql/*.sql"]
series.a = { name = "Rendite, zehnjährig", unit = "pct" }
series.b = { name = "2-year yield", unit = "pct" }

[charts.both]
name = "Yields"
caption = "Average of each month."
data = "dataframe/yields"
y = ["a", "b"]

[claims.higher]
name = "The end of the year"
body = "The ten-year [ended](cb:chart/both) above the two-year."
shown_by = [{ asset = "chart/both", x_range = ["2024-01", "2026-12"] }, "chart/both"]
"""
SOURCES = "Sources: Bureau of Things"


@pytest.fixture(scope="module", params=["react", "sphinx", "mkdocs"])
def sites(request, tmp_path_factory):
    """A project's own site, its catalog's, and the pages of its snapshot."""
    import polars as pl

    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp(request.param).resolve()
    with kept_out_of_home(root / "home"):
        folder = root / "drawn"
        (folder / "_data").mkdir(parents=True)
        months = pl.date_range(date(2019, 1, 1), date(2026, 12, 1), "1mo", eager=True)
        pl.DataFrame({"date": months, "a": [3 + at / 96 for at in range(96)], "b": [2 + at / 96 for at in range(96)]}).write_parquet(folder / "_data/yields.parquet")
        _text(folder / "chartbook.toml", PROJECT)
        _text(folder / "README.md", "# Drawn\n")
        _text(folder / ".gitignore", "docs/\n_docs*/\n_output/\n")
        for name in ("settings.py", "pull.py", "sql/yields.sql"):
            _text(folder / "src" / name, "1\n")
        subprocess.run(["git", "init", "--quiet", "-b", "main"], cwd=folder, check=True)
        subprocess.run(["git", "remote", "add", "origin", "https://github.com/acme/drawn.git"], cwd=folder, check=True)
        commit(folder, "Charts")
        for line in ("docs build", "run --snapshot", "catalog build"):
            chartbook(folder, line, request.param)
        catalog = Path.home() / ".chartbook" / "docs"
        snapshot, = (one for one in (catalog / "versions" / "acme--drawn").iterdir() if (one / "index.html").is_file())
        yield request.param, {"project": folder / "docs", "catalog": catalog, "snapshot": snapshot}


def _page_of(writer, site, kind):
    name = {"chart": "both", "claim": "higher", "dataframe": "yields"}[kind]
    if writer == "react":
        return f"{(site / 'index.html').as_uri()}#/p/acme--drawn/{kind.removesuffix('frame')}/{name}"
    found = [one for one in site.rglob("*.html") if f"{kind}s" in one.relative_to(site).parts and name in one.name and "versions" not in one.relative_to(site).parts]
    assert len(found) == 1, found
    return found[0].as_uri()


@pytest.mark.parametrize("which", ["project", "catalog", "snapshot"])
@pytest.mark.parametrize("kind", ["chart", "claim"])
def test_it_is_drawn_with_the_network_cut_and_says_where_its_data_are_from(sites, browser, which, kind):  # noqa: F811
    writer, built = sites
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page, said = context.new_page(), []

    def no_network(route):
        if "plotly" in route.request.url or route.request.frame != page.main_frame:
            said.append(f"asked for {route.request.url}")
        route.fulfill(status=200, body="")  # a theme may ask for its own scripts

    context.route(re.compile(r"^https?:"), no_network)
    page.on("console", lambda m: said.append(f"console: {m.text[:300]}") if m.type == "error" and "invalid theme mode" not in m.text else None)  # that one is the theme's
    page.on("pageerror", lambda error: said.append(f"error: {str(error)[:300]}"))
    try:
        page.goto(_page_of(writer, built[which], kind))
        page.wait_for_function("document.querySelector('main h1, article h1, [role=main] h1')", timeout=20_000)
        drawn = "() => [...document.querySelectorAll('.js-plotly-plot')].map((one) => ({ lines: one.querySelectorAll('.scatterlayer .trace').length, names: [...one.querySelectorAll('.legendtext')].map((t) => t.textContent), from: String(one._fullLayout.xaxis.range[0]).slice(0, 4) }))"
        wanted = ["2024", "2019"] if kind == "claim" else ["2019"]
        if writer != "react" and which == "catalog" and kind == "claim":
            wanted = []  # such a catalog's page of a claim has a link to each chart, and its limits beside it
        plots: list = []
        for _ in range(100):
            plots = [plot for frame in page.frames for plot in frame.evaluate(drawn)]
            if len(plots) >= len(wanted) and [plot["from"] for plot in plots] == wanted:
                break
            page.wait_for_timeout(100)
        assert [plot["from"] for plot in plots] == wanted, (plots, said)
        assert all(plot["lines"] == 2 and plot["names"] == ["Rendite, zehnjährig", "2-year yield"] for plot in plots), plots
        assert not said
        words = page.evaluate("document.body.innerText")
        if wanted:
            assert words.count(SOURCES) >= len(wanted) and "Note: Average of each month." in words
        else:
            assert "Yields (2024-01 to 2026-12)" in words and page.locator("main a[href*='both.html'], article a[href*='both.html']").count() >= 2
        if kind == "chart":  # right under the chart, and not in a table further down
            under = page.evaluate(
                """(sources) => {
                    const chart = document.querySelector('main iframe, article iframe, .js-plotly-plot').getBoundingClientRect();
                    const line = [...document.querySelectorAll('p, span')].find((one) => one.innerText.includes(sources));
                    return line.getBoundingClientRect().top - chart.bottom;
                }""",
                SOURCES,
            )
            assert 0 <= under < 120, under
    finally:
        context.close()


@pytest.mark.parametrize("which", ["project", "catalog", "snapshot"])
def test_the_page_of_an_asset_leads_to_its_code_as_it_was_at_the_snapshot(sites, browser, which):  # noqa: F811
    """A reader of a chart found its dataframe, and nowhere the file that pulls it, which ``chartbook.toml`` names."""
    writer, built = sites
    at = subprocess.run(["git", "rev-parse", "HEAD"], cwd=built["project"].parent, check=True, capture_output=True, text=True).stdout.strip()
    links = {
        "src/pull.py": f"https://github.com/acme/drawn/blob/{at}/src/pull.py",
        "src/sql/*.sql": f"https://github.com/acme/drawn/tree/{at}/src/sql",
        "src/settings.py": f"https://github.com/acme/drawn/blob/{at}/src/settings.py",
    }
    context = browser.new_context()
    context.route(re.compile(r"^https?:"), lambda route: route.abort())
    page = context.new_page()
    try:
        for kind in ("dataframe", "chart") if writer == "react" else ("dataframe",):
            page.goto("about:blank")
            page.goto(_page_of(writer, built[which], kind))
            page.wait_for_function("document.querySelector('main h1, article h1, [role=main] h1')", timeout=20_000)
            found = page.evaluate("Object.fromEntries([...document.querySelectorAll('a[href^=\"https://github.com/\"]')].filter((a) => /\\/(blob|tree)\\//.test(a.href)).map((a) => [a.innerText.trim(), a.href]))")
            # a page of the folder itself may be of files that nobody has committed: it says them, and leads nowhere
            assert found == ({} if which == "project" else links), kind
            said = page.evaluate("document.body.innerText")
            assert all(path in said for path in links), kind
    finally:
        context.close()


def test_the_page_of_a_chart_by_itself_needs_no_network(sites, browser):  # noqa: F811
    """"The chart as made", or "Full Screen Chart", of a project's own site."""
    writer, built = sites
    files = [one for one in built["project"].rglob("*.html") if "chartbook-both" in one.read_text(encoding="utf-8", errors="replace")]
    assert files
    context = browser.new_context()
    page, said = context.new_page(), []
    context.route(re.compile(r"^https?:"), lambda route: (said.append(route.request.url), route.abort()))
    try:
        for file in files:
            page.goto(file.as_uri())
            page.wait_for_function("document.querySelectorAll('.scatterlayer .trace').length === 2", timeout=20_000)
            assert "Rendite, zehnjährig" in page.evaluate("document.body.textContent")
        assert not said
    finally:
        context.close()
