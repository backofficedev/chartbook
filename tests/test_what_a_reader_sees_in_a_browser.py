"""The facts on a catalog's pages, read in a browser and compared with what is in the projects.

The four pipelines of tests/test_what_a_reader_is_told.py: their numbers, rows, dates and links are written there, and
what each page has to say of them here. A page may be drawn without an error and be wrong: it called a model up to
date with data that had two newer snapshots, and counted four of the five numbers that a note cites.

Skipped where there is no browser, as tests/test_sites_in_a_browser.py is.
"""

from __future__ import annotations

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
        assert cli("docs", "build", folder=folder).exit_code == 0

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


#: The last date of each dataframe of the project below, as it is stored
NEWEST = {"days": "2026-12-30", "months": "2026-12-01", "quarters": "2026-10-01", "years": "2026-01-01"}


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    """The site of a project of charts that are declared and not drawn by code: eight years, by the day, month, quarter and year, as bars and as lines."""
    import shutil
    from datetime import date, timedelta

    import polars as pl

    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp("drawn").resolve()
    dates = {
        "days": [date(2019, 1, 1) + timedelta(days=i) for i in range((date(2026, 12, 30) - date(2019, 1, 1)).days + 1)],
        "months": [date(y, m, 1) for y in range(2019, 2027) for m in range(1, 13)],
        "quarters": [date(y, m, 1) for y in range(2019, 2027) for m in (1, 4, 7, 10)],
        "years": [date(y, 1, 1) for y in range(2019, 2027)],
    }
    manifest = '[project]\nid = "acme/drawn"\nname = "Drawn"\n'
    with kept_out_of_home(root / "home"):
        folder = root / "drawn"
        (folder / "_data").mkdir(parents=True)
        for name, on in dates.items():
            assert str(on[-1]) == NEWEST[name]
            n = len(on)
            pl.DataFrame({"date": on, "a": [2 + 3 * i / n for i in range(n)], "b": [1 + 2 * i / n for i in range(n)], "c": [None if i in (1, 3) else 1 + i / n for i in range(n)]}).write_parquet(folder / f"_data/{name}.parquet")
            manifest += f"""
[dataframes.{name}]
path = "./_data/{name}.parquet"
date_col = "date"
series.a = {{ name = "10-year yield", unit = "pct" }}
series.b = {{ name = "2-year yield", unit = "pct" }}
"""
            for kind in ("bar", "line"):
                manifest += f'\n[charts.{name}_{kind}]\nname = "{name}, {kind}"\ndata = "dataframe/{name}"\ntype = "{kind}"\ny = ["a"]\n'
        manifest += """
[charts.bands]
name = "Yields, with two bands"
caption = "Daily, constant maturity."
data = "dataframe/days"
y = ["a", "b"]
shade = [
  { label = "Out-of-sample", x = ["2020-01", "2024-12"] },
  { label = "Target band", y = [1.5, 2.5] },
]

[charts.holidays]
name = "With days of no value"
data = "dataframe/days"
y = ["c"]

[charts.recessions]
name = "The slope"
caption = "Shaded: two recessions."
data = "dataframe/days"
y.slope = { formula = "100 * (a - b)", label = "10-year less 2-year", unit = "bps" }

[claims.cites]
name = "The end of the year"
body = "The ten-year ended the year at [5.0%](cb:chart/bands#a/2026-12-30)."
shown_by = ["chart/bands"]

[claims.words]
name = "The direction"
body = "Yields [rose](cb:chart/bands) through the year."
"""
        _text(folder / "chartbook.toml", manifest)
        _text(folder / "README.md", "# Drawn\n")
        _text(folder / ".gitignore", "docs/\n_docs*/\n")
        _git(folder, "init", "--quiet", "-b", "main")
        chartbook(folder, "charts draw")
        chartbook(folder, "docs build")
        _commit(folder, "Charts")
        chartbook(folder, "run --snapshot")
        chartbook(folder, "catalog build")
        shutil.copytree(Path.home() / ".chartbook" / "docs", root / "catalog")
        yield folder / "docs"


DRAWN = "document.querySelector('.js-plotly-plot')?._fullLayout?.xaxis?.range"
#: What is on the chart now: its bands, its lines, their colours and what is hidden, and the ends of its axis
ON_THE_CHART = """() => {
    const gd = document.querySelector('.js-plotly-plot');
    return {
        bands: gd._fullLayout.shapes.filter((s) => s.type === 'rect').map((s) => ({ name: s.name, hidden: s.visible !== true, colour: s.fillcolor })),
        lines: gd._fullData.filter((t) => t.name && t.showlegend !== false).map((t) => ({ name: t.name, hidden: t.visible !== true })),
        meta: JSON.stringify((gd.layout.shapes || []).filter((s) => s.type === 'rect').map((s) => s.meta ?? null)),
        axis: gd._fullLayout.xaxis.range,
    };
}"""


def _chart(page, site, name):
    _open(page, site, f"/p/acme--drawn/chart/{name}")
    page.wait_for_function(DRAWN, timeout=20_000)


@pytest.mark.parametrize("kind", ["bar", "line"])
@pytest.mark.parametrize("every", list(NEWEST))
def test_each_range_button_shows_the_newest_observation_whole_and_no_time_without_data(drawn, page, every, kind):
    """1Y of quarterly bars ended on the first day of the newest quarter, in the middle of nothing, and its bar was cut off."""
    _chart(page, drawn, f"{every}_{kind}")
    for button in ("1Y", "5Y", "10Y", "All"):
        page.get_by_role("button", name=button, exact=True).click()
        page.wait_for_timeout(400)
        seen = page.evaluate(
            """() => {
                const gd = document.querySelector('.js-plotly-plot');
                const { xaxis } = gd._fullLayout, points = gd.calcdata[0], wide = gd._fullData[0].type === 'bar';
                const edges = (p) => (wide ? [p.p0, p.p1] : [p.x, p.x]).map((v) => xaxis.c2p(v));
                const at = points.map(edges), room = xaxis._length;
                return { newest: at[at.length - 1], first: at[0], cut: at.filter(([from, to]) => (from < -1 && to > 1) || (from < room - 1 && to > room + 1)).length, room, shown: at.filter(([from, to]) => (wide ? to > 1 && from < room - 1 : to > -1 && from < room + 1)).length };
            }"""
        )
        what = (button, seen)
        assert seen["newest"][1] <= seen["room"] + 1 and seen["newest"][0] >= 0, what
        assert seen["cut"] == 0, what
        empty = max(seen["room"] * 0.07, 0.25 * (seen["newest"][1] - seen["newest"][0]))  # no stretch of the axis has no data but the space between two bars
        assert seen["first"][0] <= empty and seen["room"] - seen["newest"][1] <= empty, what
        per_year = {"days": 365, "months": 12, "quarters": 4, "years": 1}[every]
        wanted = {"1Y": per_year, "5Y": 5 * per_year}.get(button, 8 * per_year)
        assert abs(seen["shown"] - wanted) <= (2 + wanted // 300 if every == "days" else 1 if kind == "line" else 0), what


def test_a_line_with_days_of_no_value_has_no_empty_space_at_its_ends(drawn, page):
    """A day between two holidays is drawn as a dot, and a dot made Plotly leave years of room at each end of a long chart."""
    _chart(page, drawn, "holidays")
    assert page.evaluate("document.querySelector('.js-plotly-plot')._fullData[0].mode") == "lines+markers"
    assert [str(end)[:10] for end in page.evaluate(ON_THE_CHART)["axis"]] == ["2019-01-01", NEWEST["days"]]


def test_what_a_reader_hid_stays_hidden_and_the_bands_keep_their_own_colours(drawn, page):
    """Plotly was given the page's own figure and wrote in it: after a click and a change of theme, both bands were one grey and the hidden one was back."""
    _chart(page, drawn, "bands")
    opened = page.evaluate(ON_THE_CHART)
    assert [b["name"] for b in opened["bands"]] == ["Out-of-sample", "Target band"]
    assert opened["bands"][0]["colour"] != opened["bands"][1]["colour"] and "null" not in opened["meta"]
    for name in ("Out-of-sample", "2-year"):
        page.locator(".legend .traces", has_text=name).locator("rect.legendtoggle").click(force=True)
        page.wait_for_timeout(600)  # Plotly waits for a second click before it takes the first as one

    def check(after):
        now = page.evaluate(ON_THE_CHART)
        assert [b["hidden"] for b in now["bands"]] == [True, False][-len(now["bands"]):], after  # 1Y has no time of the first band
        assert [line["hidden"] for line in now["lines"] if "2-year" in line["name"]] == [True], after
        assert [line["hidden"] for line in now["lines"] if "10-year" in line["name"]] == [False], after
        return now

    check("the legend")
    box = page.locator(".js-plotly-plot .nsewdrag").first.bounding_box()
    for share in (0.4, 0.7):
        page.mouse.click(box["x"] + box["width"] * share, box["y"] + box["height"] / 2)
        page.wait_for_timeout(400)
    check("two clicks on the chart")
    for button in ("1Y", "All"):
        page.get_by_role("button", name=button, exact=True).click()
        page.wait_for_timeout(400)
        check(button)
    for scheme in ("dark", "light"):
        page.emulate_media(color_scheme=scheme)
        page.wait_for_timeout(800)
        now = check(scheme)
        assert now["bands"][0]["colour"] != now["bands"][1]["colour"], scheme
    assert now["meta"] == opened["meta"] and now["axis"] == opened["axis"]
    assert [b["colour"] for b in now["bands"]] == [b["colour"] for b in opened["bands"]]


def test_a_downloaded_picture_is_dark_ink_on_white_whatever_the_page_shows(drawn, page):
    """From a dark page it was pale grey letters on nothing: unreadable in a paper."""
    import base64

    page.emulate_media(color_scheme="dark")
    _chart(page, drawn, "bands")
    names = set()
    for button in ("main button[title='Download PNG']", ".modebar-btn[data-title='Download PNG']"):
        with page.expect_download(timeout=20_000) as got:
            page.locator(button).first.evaluate("(e) => e.dispatchEvent(new MouseEvent('click', { bubbles: true }))")
        names.add(got.value.suggested_filename)
        picture = base64.b64encode(Path(got.value.path()).read_bytes()).decode()
        seen = page.evaluate(
            """async (data) => {
                const img = new Image();
                img.src = `data:image/png;base64,${data}`;
                await img.decode();
                const canvas = Object.assign(document.createElement('canvas'), { width: img.width, height: img.height });
                const ctx = canvas.getContext('2d');
                ctx.drawImage(img, 0, 0);
                const all = ctx.getImageData(0, 0, img.width, img.height).data;
                // The letters under the axis: the lowest tenth of the picture
                let darkest = 255, clear = 0;
                for (let i = 0; i < all.length; i += 4) {
                    if (all[i + 3] < 255) clear++;
                    if (i > all.length * 0.9) darkest = Math.min(darkest, Math.max(all[i], all[i + 1], all[i + 2]));
                }
                return { corner: [...all.slice(0, 4)], clear, darkest };
            }""",
            picture,
        )
        assert seen["corner"] == [255, 255, 255, 255] and seen["clear"] == 0 and seen["darkest"] < 130, (button, seen)
    assert len(names) == 1  # two buttons, one picture
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") != "rgb(255, 255, 255)"  # and the page is dark still


def test_a_charts_page_says_what_its_lines_are_made_from(drawn, page):
    _chart(page, drawn, "recessions")
    said = page.locator("main [data-lines]").inner_text()
    assert "10-year less 2-year" in said and "100 * (a - b)" in said and "bps" in said


@pytest.mark.parametrize("where", ["its own site", "the catalog"])
@pytest.mark.parametrize(("claim", "says", "not_this"), [("cites", "Cites 1 number", "Words only"), ("words", "Words only", "Cites")])
def test_a_claim_is_words_only_where_no_number_of_it_is_checked(drawn, page, where, claim, says, not_this):
    """A claim whose number ChartBook compares with its chart at every audit said "Words only"."""
    site = drawn if where == "its own site" else drawn.parents[1] / "catalog"
    _open(page, site, f"/p/acme--drawn/claim/{claim}")
    said = page.locator("main").inner_text()
    assert says in said and not_this not in said
    _chart(page, site, "recessions")
    assert "100 * (a - b)" in page.locator("main [data-lines]").inner_text()
    _open(page, site, "/claims")
    rows = page.locator("main").inner_text().lower()
    assert "cites 1 number" in rows and "words only" in rows


@pytest.mark.parametrize(("typed", "name"), [("recession", "The slope"), ("out-of-sample", "Yields, with two bands"), ("10-year less", "The slope")])
def test_the_sites_search_finds_a_chart_by_its_caption_bands_and_lines(drawn, page, typed, name):
    _open(page, drawn, f"/search?q={typed}")
    page.wait_for_function("(name) => document.querySelector('main').innerText.includes(name)", arg=name, timeout=10_000)


def test_the_years_under_the_coverage_bars_do_not_touch_on_a_phone(drawn, page):
    page.set_viewport_size({"width": 390, "height": 844})
    _open(page, drawn, "/p/acme--drawn/data/days")
    page.wait_for_selector("[data-years] span", state="attached")
    page.wait_for_timeout(300)
    boxes = page.evaluate("[...document.querySelectorAll('[data-years] span')].filter((s) => /^\\d{4}$/.test(s.innerText)).map((s) => s.getBoundingClientRect()).filter((b) => b.width).map((b) => [b.left, b.right]).sort((a, b) => a[0] - b[0])")
    assert len(boxes) >= 2 and boxes[-1][1] <= 390
    assert all(after[0] >= before[1] for before, after in zip(boxes, boxes[1:])), boxes
