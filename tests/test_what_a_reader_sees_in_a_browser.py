"""The facts on a catalog's pages, read in a browser and compared with what is in the projects.

The four pipelines of tests/test_what_a_reader_is_told.py: their numbers, rows, dates and links are written there, and
what each page has to say of them here. A page may be drawn without an error and be wrong: it called a model up to
date with data that had two newer snapshots, and counted four of the five numbers that a note cites.

Skipped where there is no browser, as tests/test_sites_in_a_browser.py is.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from chartbook.writers import react
from tests.browsing import browser, cannot_run, chartbook  # noqa: F401 (browser is a fixture)
from tests.test_claims_lock import _commit, _git
from tests.test_what_a_reader_is_told import history
from tests.three_pipelines import _text, cli, snapshot

if not react.is_installed():
    cannot_run("the React shell is not built here: cd web && npm ci && npm run build")

USES_THE_BUILT_SHELL = True  # and not the stand-in that every other test is given (tests/conftest.py)


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp("read").resolve()
    with kept_out_of_home(root / "home"):
        commits = history(root)
        assert cli("review", "add", "claim/now", "--scope", "text", "--verdict", "approved", "--set", "reviewer=ann", folder=root / "rates").exit_code == 0
        snapshot(root / "rates", "Reviewed")
        commits["acme/rates"].append(_git(root / "rates", "rev-parse", "HEAD").strip()[:7])
        chartbook(root, "catalog build")
        yield Path.home() / ".chartbook" / "docs", commits


@pytest.fixture
def page(browser):  # noqa: F811
    context = browser.new_context(viewport={"width": 1280, "height": 700})
    context.route("http*://**", lambda route: route.abort())
    yield context.new_page()
    context.close()


def _open(page, site, where):
    page.goto("about:blank")
    page.goto(f"{(site / 'index.html').as_uri()}#{where}")
    page.wait_for_function("document.querySelector('main h1') && !document.querySelector('main .animate-pulse')", timeout=20_000)


def _under(page, heading):
    """The text under a section's heading, or None where the page has no such section."""
    return page.evaluate(
        """(wanted) => {
            const at = [...document.querySelectorAll('main h2')].find((h) => h.textContent.trim() === wanted);
            return at ? at.parentElement.parentElement.innerText : null;
        }""",
        heading,
    )


#: Of each page: the words it has to say, and the assets it has to name under a heading (all of them, and no other)
NAMES = ["Yields, Daily", "The yield now", "Consumer Prices", "Inflation now", "Forecaster", "The forecast", "The yield ahead", "The summary"]
PAGES = {
    "/p/acme--rates/data/daily": (["4", "through Jan 7, 2026"], {"Used by": ["The yield now", "Forecaster", "The forecast"]}),
    "/p/acme--prices/data/cpi": (["4", "through Mar 1, 2026"], {"Used by": ["Inflation now", "Forecaster"]}),
    "/p/acme--rates/claim/now": (["The 10-year yield is 1.8%.", "Reviewed"], {"Derived from": ["Yields, Daily"], "Used by": ["The yield ahead"], "Cited by": ["The summary"]}),
    "/p/acme--prices/claim/inflation": (["Prices rose 3.4%."], {"Derived from": ["Consumer Prices"], "Used by": None, "Cited by": ["The summary"]}),
    "/p/acme--outlook/claim/ahead": (["It will be 1.9%."], {"Derived from": ["The yield now"], "Used by": None, "Cited by": ["The summary"]}),
    "/p/acme--model/model/forecaster": (["Out of date: 2 inputs have changed since"], {"Trained on": ["Yields, Daily", "Consumer Prices"], "Used by": ["The forecast"], "Cited by": None}),
    "/p/acme--model/table/forecast": ([], {"Derived from": ["Forecaster", "Yields, Daily"], "Used by": None, "Cited by": None}),
}


@pytest.mark.parametrize("where", PAGES)
def test_a_page_says_what_is_in_the_projects(catalog, page, where):
    site, _ = catalog
    said, sections = PAGES[where]
    _open(page, site, where)
    text = page.locator("main").inner_text()
    for words in said:
        assert words in text, words
    for heading, names in sections.items():
        under = _under(page, heading)
        named = None if under is None else [name for name in NAMES if name in under]
        assert named == (None if names is None else [name for name in NAMES if name in names]), f"{heading}: {under}"


def test_each_snapshot_listed_is_a_commit_and_the_newest_is_first(catalog, page):
    site, commits = catalog
    for pipeline, made in commits.items():
        _open(page, site, f"/p/{pipeline.replace('/', '--')}?tab=snapshots")
        text = page.locator("main").inner_text()
        at = [text.index(commit) for commit in reversed(made)]
        assert at == sorted(at), pipeline
        assert text.index("Newest") < (at[1] if len(at) > 1 else len(text)), pipeline


class TestWhatWasReadFromAnEarlierSnapshot:
    def test_a_model_says_which_input_moved_and_its_list_says_it_too(self, catalog, page):
        """A green "Up to date with its data" stood there: the page looked for what had moved in a field that was not there."""
        site, commits = catalog
        _open(page, site, "/p/acme--model/model/forecaster")
        under = _under(page, "Trained on")
        assert under.count("Changed since the model was trained") == 2
        assert commits["acme/rates"][0] in under and commits["acme/prices"][0] in under
        assert "Up to date" not in page.locator("main").inner_text()
        _open(page, site, "/models")
        assert page.locator("main").get_by_text("Out of date", exact=True).count() == 1

    def test_a_table_says_so_beside_the_data_that_moved_and_not_beside_the_model(self, catalog, page):
        _open(page, catalog[0], "/p/acme--model/table/forecast")
        rows = page.locator("[data-related='Derived from'] a")
        told = {name: "Read from an earlier snapshot" in rows.filter(has_text=name).inner_text() for name in ("Yields, Daily", "Forecaster")}
        assert told == {"Yields, Daily": True, "Forecaster": False}

    def test_a_note_counts_every_number_it_cites(self, catalog, page):
        """"Of the 1 numbers … 1 reviewed · 1 of a pipeline whose reviews are not here": those not known were not in the sum."""
        _open(page, catalog[0], "/p/acme--outlook/note/summary")
        line = page.locator("main header [data-standing-line]").inner_text()
        assert line == "Of the 3 numbers it cites from claims and tables: 1 reviewed: text (ai) · 2 of a pipeline that records no reviews"

    @pytest.mark.parametrize("width", [1280, 390])
    def test_a_number_read_from_an_earlier_snapshot_is_never_shown_as_the_newest(self, catalog, page, width):
        """The link goes to the number (?part=), which scrolls the line that says which snapshot this is out of view."""
        site, commits = catalog
        page.set_viewport_size({"width": width, "height": 500})
        _open(page, site, "/p/acme--outlook/note/summary")
        link = page.get_by_role("link", name="2.9%", exact=True)
        assert link.get_attribute("title").endswith("The newest snapshot says 3.4 pct")
        link.click()
        page.wait_for_function("document.body.innerText.includes('Prices rose')", timeout=20_000)
        page.wait_for_function("scrollY > 60", timeout=5_000)
        said = page.locator("[data-earlier]" if width >= 1024 else "[data-earlier-bar]")
        in_view = said.evaluate("(line) => { const at = line.getBoundingClientRect(); const top = document.elementFromPoint(at.right - 30, at.top + 4); return at.top >= 0 && at.bottom <= innerHeight && (line.contains(top) || line.parentElement.contains(top)); }")
        assert in_view and commits["acme/prices"][0] in said.inner_text() and "earlier snapshot" in said.inner_text()
        # and one click leads to the same claim as it is now
        page.evaluate("scrollTo(0, 0)")
        page.locator("[data-earlier] a", has_text="Back to this page in the catalog").click()
        page.wait_for_function("document.body.innerText.includes('Prices rose 3.4%')", timeout=20_000)
        assert page.url.endswith("#/p/acme--prices/claim/inflation") and "/versions/" not in page.url


def test_a_snapshots_tab_names_what_changed_and_leads_to_it(catalog, page):
    """It said "2 changed", and not which."""
    site, commits = catalog
    _open(page, site, "/p/acme--rates?tab=snapshots")
    entry = page.locator("main ol > li").filter(has_text=commits["acme/rates"][1])
    assert "Yields, Daily: 2 more rows, through Jan 7, 2026" in entry.inner_text()
    assert "The yield now: claim values changed" in entry.inner_text()
    entry.get_by_role("link", name="The yield now").click()
    page.wait_for_function("document.querySelector('main h1').innerText === 'The yield now'", timeout=20_000)


def test_the_source_line_of_a_chart_names_what_comes_in_through_a_model(catalog, page):
    _open(page, catalog[0], "/p/acme--model/chart/path")
    assert "Sources: Bureau of Labor Statistics, Federal Reserve Board, H.15" in page.locator("main").inner_text()


@pytest.mark.parametrize(("typed", "name"), [("DGS10", "Yields, Daily"), ("Lindqvist", "The yield now"), ("3_months", "The forecast")])
def test_the_sites_search_finds_the_words_a_reader_has(catalog, page, typed, name):
    page.goto("about:blank")
    page.goto(f"{(catalog[0] / 'index.html').as_uri()}#/search?q={typed}")
    page.locator("main").get_by_role("link", name=name).first.wait_for(timeout=20_000)


BOOK = """[project]
id = "acme/all"
name = "All"
[dataframes.daily]
path = "daily.csv"
[claims.now]
body = "It is [{n}](#n)."
data = {{ n = {n} }}
[tables.fit]
path = "fit.csv"
key_col = "k"
depends_on = ["model/net"]
[models.net]
path = "net.txt"
code = "net.py"
[files.paper]
path = "paper.txt"
"""


def _all_kinds(folder, n):
    _text(folder / "chartbook.toml", BOOK.format(n=n))
    _text(folder / "daily.csv", f"n\n{n}\n")
    _text(folder / "fit.csv", f"k,n\na,{n}\n")
    _text(folder / "net.txt", str(n))
    _text(folder / "net.py", f"SEED = {n}\n")
    _text(folder / "paper.txt", str(n))


#: Of an asset's page: what the value its code loads is, read as a reader's script would. Not the whole table: its hash may have any two digits
LOADS = {
    "data/daily?tab=use": "frame.collect().item()", "claim/now": 'c["n"]', "table/fit": "t.table['a']['n'].value",
    "model/net": "open(path).read()", "file/paper": "open(paths[0]).read()",
}


class TestTheCodeOnAnEarlierSnapshotsPage:
    """Under "Use in Python" the pages of an earlier claim, table, model and file gave a line that loads the newest, and did not say so."""

    @pytest.fixture(scope="class")
    def earlier(self, tmp_path_factory):
        from tests.fixtures import kept_out_of_home

        root = tmp_path_factory.mktemp("earlier").resolve()
        with kept_out_of_home(root / "home"):
            folder = root / "all"
            _text(folder / "README.md", "# All\n")
            _text(folder / ".gitignore", "docs/\n_docs*/\n")
            _all_kinds(folder, 11)
            _git(folder, "init", "--quiet", "-b", "main")
            assert cli("review", "add", "model/net", "--verdict", "approved", "--set", "reviewer=ann", folder=folder).exit_code == 0
            _commit(folder, "First")
            _git(folder, "tag", "v1")  # so that its site is kept with the newest one's
            assert cli("snapshot", "--as-is", folder=folder).exit_code == 0
            _all_kinds(folder, 22)
            snapshot(folder, "Second")
            chartbook(root, "catalog build")
            yield root, Path.home() / ".chartbook" / "docs"

    @pytest.mark.parametrize("asset", LOADS)
    def test_it_loads_what_the_page_shows(self, earlier, page, asset, monkeypatch):
        from tests.fixtures import kept_out_of_home

        root, site = earlier
        first = _git(root / "all", "rev-parse", "v1").strip()[:7]
        (old,) = (site / "versions" / "acme--all").glob(f"{first}-*")
        _open(page, old, f"/p/acme--all/{asset}")
        code = [one.strip() for one in page.locator("main pre").all_inner_texts()]
        (toml,) = [one for one in code if "[dependencies]" in one]
        line = next(one for one in code if one.startswith("from chartbook import"))
        reader = root / f"reader-{asset.partition('/')[0]}"
        _text(reader / "chartbook.toml", f'[project]\nid = "acme/reader"\nname = "Reader"\n{toml}\n')
        with kept_out_of_home(root / "home"):
            assert cli("lock", "inputs", "--update", folder=reader).exit_code == 0
            monkeypatch.chdir(reader)
            held: dict = {}
            exec(line, held)
            loaded = str(eval(LOADS[asset], held))
        assert "11" in loaded and "22" not in loaded, line

    @pytest.mark.parametrize("asset", LOADS)
    def test_on_the_newest_ones_page_the_project_is_added_first(self, earlier, page, asset):
        """The Python alone, pasted into a script, stopped: the project it reads was no dependency yet."""
        _open(page, earlier[1], f"/p/acme--all/{asset}")
        code = [one.strip() for one in page.locator("main pre").all_inner_texts()]
        python = next(at for at, one in enumerate(code) if one.startswith("from chartbook import"))
        assert code[python - 1] == "chartbook add acme/all"

    def test_a_table_says_that_the_review_of_the_model_it_is_made_from_is_out_of_date(self, earlier, page):
        """`chartbook audit` lists it under the table; the table's page had its own badge, and no word of what it rests on."""
        _open(page, earlier[1], "/p/acme--all/table/fit")
        assert page.locator("[data-related='Derived from'] a").inner_text().endswith("Its review is out of date")
        (old,) = (earlier[1] / "versions" / "acme--all").glob(f"{_git(earlier[0] / 'all', 'rev-parse', 'v1').strip()[:7]}-*")
        _open(page, old, "/p/acme--all/table/fit")
        assert page.locator("[data-doubt]").count() == 0

    def test_one_whose_commit_has_a_later_snapshot_says_that_no_line_reads_it(self, tmp_path, page):
        """The data was made again and the code was not changed: the commit names the later snapshot, so the line would load that one."""
        folder = tmp_path / "again"
        _text(folder / "README.md", "# Again\n")
        _text(folder / ".gitignore", "docs/\n_docs*/\ndaily.csv\n")
        _text(folder / "chartbook.toml", '[project]\nid = "acme/again"\nname = "Again"\n[dataframes.daily]\npath = "daily.csv"\n')
        _git(folder, "init", "--quiet", "-b", "main")
        _commit(folder, "First")
        _git(folder, "tag", "v1")
        for n in (11, 22):
            _text(folder / "daily.csv", f"n\n{n}\n")
            assert cli("snapshot", "--as-is", folder=folder).exit_code == 0
        chartbook(folder, "catalog build")
        # Of two made in one second, the later has the fraction in its name: 05.918204Z is after 05Z
        old, newest = sorted((Path.home() / ".chartbook" / "docs" / "versions" / "acme--again").glob("*-*"), key=lambda one: one.name.rstrip("Z"))
        _open(page, old, "/p/acme--again/data/daily?tab=use")
        said = page.locator("main").inner_text()
        assert "the code below reads a later one" in said and "[dependencies]" not in said


def test_a_log_chart_with_interval_shading_and_pivot_renders_and_clips_on_zoom(tmp_path, page):
    """A log-scaled, pivoted chart with interval shading draws its ticks and rects in a real browser, and shown_by zoom clips out-of-range shading."""
    from datetime import date

    import polars as pl

    from tests.fixtures import kept_out_of_home

    with kept_out_of_home(tmp_path / "home"):
        folder = tmp_path / "vis"
        (folder / "_data").mkdir(parents=True)
        pl.DataFrame({
            "date": [date(y, m, 1) for y in (2020, 2021) for m in range(1, 13) for _ in range(2)],
            "country": ["Italy", "Spain"] * 24,
            "spread": [float(10 * m) if i == 0 else float(20 * m) for _ in (2020, 2021) for m in range(1, 13) for i in range(2)],
        }).write_parquet(folder / "_data/cds.parquet")
        _text(
            folder / "chartbook.toml",
            """
[project]
id = "acme/vis"
name = "Vis"

[dataframes.cds]
path = "./_data/cds.parquet"
date_col = "date"
series.spread = { name = "CDS spread", unit = "bps" }

[charts.cds_log]
name = "CDS spreads (log)"
data = "dataframe/cds"
pivot = { on = "country", values = "spread" }
y = ["Italy", "Spain"]
y_scale = "log"
shade = [
  { label = "Recession", x = ["2020-02", "2020-04"] },
  { label = "High zone", y = [50, 150] },
]

[claims.late_year]
body = "Spreads rose in the second half."
shown_by = [{ asset = "chart/cds_log", x_range = ["2020-07", "2020-12"] }]
""".strip()
            + "\n",
        )
        _text(folder / "README.md", "# Vis\n")
        _text(folder / ".gitignore", "docs/\n_docs*/\n")
        _git(folder, "init", "--quiet", "-b", "main")
        assert cli("charts", "draw", folder=folder).exit_code == 0
        _commit(folder, "Init")
        chartbook(folder, "docs build")

        site = folder / "docs"
        # Full chart page: log axis + 2 shaded rects (Recession + High zone)
        _open(page, site, "/p/acme--vis/chart/cds_log")
        page.wait_for_function("document.querySelector('.js-plotly-plot') && document.querySelector('.js-plotly-plot')._fullLayout", timeout=20_000)
        full = page.evaluate("""() => {
            const gd = document.querySelector('.js-plotly-plot');
            return {
                ytype: gd._fullLayout.yaxis.type,
                rects: (gd.layout.shapes || []).filter((s) => s.type === 'rect').map((s) => [s.name, s.showlegend]),
            };
        }""")
        assert full["ytype"] == "log"
        assert ["Recession", True] in full["rects"] and ["High zone", True] in full["rects"]

        # Clicking 1Y on the normal chart page (no shown_by) clips out the 2020 Recession; clicking All restores it
        page.get_by_role("button", name="1Y", exact=True).click()
        page.wait_for_function("!(document.querySelector('.js-plotly-plot').layout.shapes || []).some((s) => s.type === 'rect' && s.name === 'Recession')", timeout=10_000)
        page.get_by_role("button", name="All", exact=True).click()
        page.wait_for_function("(document.querySelector('.js-plotly-plot').layout.shapes || []).some((s) => s.type === 'rect' && s.name === 'Recession' && s.showlegend === true)", timeout=10_000)

        # Claim page zoomed to H2 2020: Recession rect is clipped out (no ghost legend!), High zone remains
        _open(page, site, "/p/acme--vis/claim/late_year")
        page.wait_for_function("document.querySelector('.js-plotly-plot') && document.querySelector('.js-plotly-plot')._fullLayout", timeout=20_000)
        zoomed = page.evaluate("""() => {
            const gd = document.querySelector('.js-plotly-plot');
            return {
                ytype: gd._fullLayout.yaxis.type,
                rects: (gd.layout.shapes || []).filter((s) => s.type === 'rect').map((s) => [s.name, s.showlegend]),
            };
        }""")
        assert zoomed["ytype"] == "log"
        assert all(name != "Recession" for name, _ in zoomed["rects"])
        assert ["High zone", True] in zoomed["rects"]


BY_ITSELF = """[project]
id = "acme/lone"
name = "Lone"
[dataframes.d]
path = "_data/d.parquet"
date_col = "date"
series.a = { name = "A rate", unit = "pct" }
series.b = { name = "B rate", unit = "pct" }
[charts.c]
name = "Rates"
data = "dataframe/d"
y = ["a", "b"]
"""


def test_a_lone_point_is_a_dot_of_its_line_and_the_line_has_no_other(tmp_path, page):
    """One of them made each point of a line of fifty years a marker, which the page drew again for each move of the pointer, and stretched the axis over years without data."""
    from datetime import date

    import polars as pl

    from chartbook import textcharts

    days = pl.date_range(date(2010, 1, 1), date(2024, 12, 31), eager=True)
    lone = days.to_list().index(date(2022, 6, 15))
    (tmp_path / "_data").mkdir()
    pl.DataFrame({"date": days, "a": [float(at % 7) if at < 4000 or at == lone else None for at in range(len(days))], "b": [3.0] * len(days)}).write_parquet(tmp_path / "_data/d.parquet")
    _text(tmp_path / "README.md", "# Lone\n")
    _text(tmp_path / "chartbook.toml", BY_ITSELF)
    textcharts.draw(tmp_path)
    chartbook(tmp_path, "docs build")
    _open(page, tmp_path / "docs", "/p/acme--lone/chart/c")
    page.wait_for_function("document.querySelectorAll('.js-plotly-plot .scatterlayer .point').length > 0", timeout=20_000)
    seen = page.evaluate("""() => {
        const gd = document.querySelector('.js-plotly-plot'), axis = gd._fullLayout.xaxis, its = gd._fullData[2];
        const dot = gd.querySelector('.scatterlayer .point').getBoundingClientRect();
        return {
            points: gd.querySelectorAll('.scatterlayer .point').length, legend: gd.querySelectorAll('.legendtext').length,
            range: axis.range.map((one) => String(one).slice(0, 10)), colors: [its.marker.color, gd._fullData[0].line.color], at: [dot.x + dot.width / 2, dot.y + dot.height / 2],
        };
    }""")
    assert (seen["points"], seen["legend"]) == (1, 2)
    assert seen["range"] == ["2010-01-01", "2024-12-31"]
    assert seen["colors"][0] == seen["colors"][1]
    page.mouse.click(*seen["at"])
    page.wait_for_function("decodeURIComponent(location.href).endsWith('part=a/2022-06-15')", timeout=10_000)
    # Zoomed by hand, two clicks go back to the whole: with 4,000 markers to draw, the second came too late
    box = page.locator(".js-plotly-plot .nsewdrag").first.bounding_box()
    begins, across = box["x"], box["width"]
    page.mouse.move(begins + 0.2 * across, box["y"] + 50)
    page.mouse.down()
    page.mouse.move(begins + 0.6 * across, box["y"] + 50, steps=4)
    page.mouse.up()
    first = "String(document.querySelector('.js-plotly-plot')._fullLayout.xaxis.range[0]).slice(0, 10)"
    page.wait_for_function(f"{first} > '2012'", timeout=10_000)
    page.mouse.dblclick(begins + 0.5 * across, box["y"] + 50)
    page.wait_for_function(f"{first} === '2010-01-01'", timeout=10_000)
    # and in the file by itself, which a document shows, the axis ends at the data too
    page.goto((tmp_path / "_output/charts/c.html").as_uri())
    page.wait_for_function("document.querySelector('.js-plotly-plot')?._fullLayout?.xaxis", timeout=20_000)
    assert page.evaluate("document.querySelector('.js-plotly-plot')._fullLayout.xaxis.range.map((one) => String(one).slice(0, 10))") == ["2010-01-01", "2024-12-31"]


MACRO = """[project]
id = "acme/macro"
name = "Macro"
[dataframes.m]
path = "_data/m.parquet"
date_col = "date"
series.gdp = { name = "Real gross domestic product", unit = "USD:B" }
series.other = { name = "Real gross domestic product of the euro area, average over twelve months", unit = "USD:B" }
[charts.gdp]
name = "GDP"
data = "dataframe/m"
y = ["gdp", "other"]
y_scale = "log"
shade = [{ label = "Recession", x = ["2020-03", "2020-04"] }]
[charts.share]
name = "Share"
data = "dataframe/m"
y.share = { formula = "gdp / 7", unit = "USD:B" }
"""


def test_a_log_axis_with_shading_is_read_on_a_phone_and_its_point_is_marked(tmp_path, browser):  # noqa: F811
    """The whole way from ``chartbook.toml`` to the screen: the ticks, what is shaded, long names in two rows, the axis again after a button, and what is said under the pointer."""
    from datetime import date

    import polars as pl

    from chartbook import textcharts

    (tmp_path / "_data").mkdir()
    months = pl.date_range(date(2010, 1, 1), date(2021, 12, 1), "1mo", eager=True)
    pl.DataFrame({"date": months, "gdp": [1.05 ** at for at in range(len(months))], "other": [1.04 ** at for at in range(len(months))]}).write_parquet(tmp_path / "_data/m.parquet")
    _text(tmp_path / "README.md", "# Macro\n")
    _text(tmp_path / "chartbook.toml", MACRO)
    textcharts.draw(tmp_path)
    chartbook(tmp_path, "docs build")
    context = browser.new_context(viewport={"width": 390, "height": 800}, color_scheme="dark")
    context.route("http*://**", lambda route: route.abort())
    page = context.new_page()
    try:
        _open(page, tmp_path / "docs", "/p/acme--macro/chart/gdp?part=gdp/2015-06-01")
        page.wait_for_function("document.querySelectorAll('.js-plotly-plot .ytick text').length > 2", timeout=20_000)
        ticks = "[...document.querySelectorAll('.js-plotly-plot .ytick text')].map((one) => one.textContent)"
        whole = page.evaluate(ticks)
        assert whole[0] == "1" and "1,000" in whole and len(whole) <= 9
        named = page.evaluate("[...document.querySelectorAll('.js-plotly-plot .legendtext')].map((one) => one.querySelectorAll('tspan.line').length)")
        assert named == [0, 2, 0], "the long name is in two rows, and the shading is named"
        assert page.evaluate("document.querySelector('.js-plotly-plot')._fullLayout.shapes.filter((one) => one.type === 'rect').length") == 1
        assert "2015-06-01" in page.inner_text("main") and page.evaluate("document.querySelector('.js-plotly-plot')._fullData.length") == 3
        page.get_by_role("button", name="5Y").click()
        page.wait_for_function("document.querySelector('.js-plotly-plot')._fullLayout.xaxis.range[0].startsWith('2016-12')", timeout=10_000)
        page.get_by_role("button", name="All").click()
        page.wait_for_function("document.querySelector('.js-plotly-plot')._fullLayout.xaxis.range[0].startsWith('2010-01')", timeout=10_000)
        assert page.evaluate(ticks) == whole
        assert page.evaluate("document.documentElement.scrollWidth") <= 390

        _open(page, tmp_path / "docs", "/p/acme--macro/chart/share")
        page.wait_for_function("document.querySelectorAll('.js-plotly-plot .ytick text').length > 2", timeout=20_000)
        box = page.locator(".js-plotly-plot .nsewdrag").first.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 3, box["y"] + box["height"] / 2)
        page.wait_for_selector(".js-plotly-plot .hoverlayer text", timeout=10_000)
        said = page.evaluate("[...document.querySelectorAll('.js-plotly-plot .hoverlayer text')].map((one) => one.textContent)")
        assert any(re.fullmatch("[A-Z][a-z]{2} 20[12][0-9]", one) for one in said), said  # a month, and no day
        assert any(re.fullmatch(r"(.* : )?[0-9]\.[0-9]{1,4}", one) for one in said), said  # and not ten digits
    finally:
        context.close()
