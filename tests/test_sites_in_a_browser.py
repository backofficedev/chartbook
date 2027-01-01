"""Every kind of page of a React site, opened in a real browser: what a person sees, and what the console says.

The pages are drawn by scripts, so a test of the files a build writes cannot tell that one stops on its
content. Here a pipeline whose names and texts are chosen to break a page is built as its own site and in a
catalog, each page and each of its tabs is opened from the disk (``file://``), and each has to be drawn with
nothing on the console, no request that fails or leaves the site, and no scrolling to the side.

It is skipped where Playwright or a browser is missing: ``uv run --with playwright pytest`` with Google Chrome
installed (GitHub's Ubuntu runners have it), or with ``playwright install chromium``. With
``CHARTBOOK_BROWSER_TESTS=required``, as CI sets it in one job, what is missing is a failure and not a skip.
"""

import json
import re
import shutil
import subprocess
from urllib.parse import quote

import pytest

from chartbook.writers import react
from tests.browsing import PICTURE, browser, cannot_run, chartbook as _chartbook, commit as _commit, pipeline as _pipeline  # noqa: F401 (browser is a fixture)

if not react.is_installed():
    cannot_run("the React shell is not built here: cd web && npm ci && npm run build")

USES_THE_BUILT_SHELL = True  # and not the stand-in that every other test is given (tests/conftest.py)

KINDS = {"Chart": "chart", "Dataframe": "data", "Model": "model", "Notebook": "notebook", "Note": "note", "File": "file", "Claim": "claim", "Table": "table"}
LISTS = ["/", "/charts", "/data", "/tables", "/notes", "/claims", "/models", "/notebooks", "/files", "/pipelines", "/lineage", "/search", "/search?q=%245", "/search?tag=GDP", "/diagnostics"]


@pytest.fixture(scope="module")
def sites(tmp_path_factory):
    """The pipeline's own site, and a catalog of two snapshots of it, the second with a chart and a note less."""
    from pathlib import Path

    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp("browser")
    with kept_out_of_home(root / "home"):
        folder = root / "hostile"
        folder.mkdir()
        _pipeline(folder)
        _chartbook(folder, "docs build")
        _chartbook(folder, "review add claim/peak --scope text --set reviewer=<b>z</b> --set verdict=approved")
        _commit(folder, "reviewed")
        _chartbook(folder, "run --snapshot")
        manifest = folder / "chartbook.toml"
        text = re.sub(r"(?ms)^\[charts\.pie\]\n.*?(?=^\[)", "", manifest.read_text(encoding="utf-8"))
        manifest.write_text(text, encoding="utf-8")
        _commit(folder, "one chart less")
        _chartbook(folder, "run --snapshot")
        _chartbook(folder, "catalog build")
        yield {"own": folder / "docs", "catalog": Path.home() / ".chartbook" / "docs"}


def _records(site):
    said = (site / "site.js").read_text(encoding="utf-8")
    return json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))["records"]


def _pages(site):
    pages = list(LISTS)
    for record in _records(site):
        if record["kind"] == "Pipeline":
            tabs = ["readme", "snapshots", "pages", *(f"page:{page}" for page in record.get("pages") or {})]
            pages += [f"/p/{quote(record['key'])}", *(f"/p/{quote(record['key'])}?tab={quote(tab)}" for tab in tabs)]
        elif record["kind"] in KINDS:
            pipeline, _, name = record["id"].partition(":")
            pages.append(f"/p/{pipeline.replace('/', '--')}/{KINDS[record['kind']]}/{quote(name.split('/')[-1])}")
    return pages


class _Reader:
    """One window of the browser, which keeps what each page it opens complained of."""

    def __init__(self, browser, width, scheme, zone=None):
        self.context = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=scheme, timezone_id=zone)
        self.page, self.wrong = self.context.new_page(), []
        self.page.on("console", lambda m: self.wrong.append(f"console: {m.text[:200]}") if m.type == "error" else None)
        self.page.on("pageerror", lambda error: self.wrong.append(f"error: {str(error)[:200]}"))
        # A chart's frame still loading when its page is left is given up (ERR_ABORTED), and is no fault
        self.page.on("requestfailed", lambda request: self.wrong.append(f"not loaded: {request.url[-120:]}") if "ERR_ABORTED" not in str(request.failure) else None)
        # A site is read with no network: a page that asks for something elsewhere is told no, and said here
        self.context.route(re.compile(r"^https?:"), lambda route: route.abort())

    def open(self, site, page):
        self.wrong.clear()
        self.page.goto("about:blank")
        self.page.goto(f"{(site / 'index.html').as_uri()}#{page}")
        self.settle()

    def settle(self):
        self.page.wait_for_function("document.querySelector('main') && !document.querySelector('main .animate-pulse') || /went wrong|stopped on an error/.test(document.body.innerText)", timeout=20_000)
        self.page.wait_for_timeout(80)

    def look(self):
        """What is wrong with the page as it is now."""
        seen = self.page.evaluate("""() => ({
            text: document.body.innerText,
            drawn: document.querySelector('main')?.innerText.trim().length ?? 0,
            wide: document.documentElement.scrollWidth - document.documentElement.clientWidth,
            pictures: [...document.images].filter((i) => i.complete && !i.naturalWidth).map((i) => i.getAttribute('src')),
            ran: window.RAN,
        })""")
        wrong = list(dict.fromkeys(self.wrong))
        if "Something went wrong" in seen["text"] or "This page stopped on an error" in seen["text"]:
            wrong.append("the page stopped")
        if not seen["drawn"]:
            wrong.append("nothing is drawn")
        if seen["wide"] > 0:
            wrong.append(f"it scrolls {seen['wide']} px to the side")
        if seen["pictures"]:
            wrong.append(f"pictures not shown: {seen['pictures']}")
        if seen["ran"]:
            wrong.append("a script of a write-up ran")
        wrong += [f"it says {found!r}" for found in re.findall(r".{0,20}(?:\\\$|\[object |\bundefined\b|\bNaN\b|Invalid Date).{0,20}", seen["text"])[:3]]
        return wrong


@pytest.mark.parametrize("which", ["own", "catalog"])
@pytest.mark.parametrize(("width", "scheme"), [(1280, "light"), (375, "dark")])
def test_every_page_is_drawn(sites, browser, which, width, scheme):
    site, reader, wrong = sites[which], _Reader(browser, width, scheme), {}
    pages = _pages(site)
    assert len(pages) > 30
    for page in pages:
        reader.open(site, page)
        if said := reader.look():
            wrong[page] = said
    reader.context.close()
    assert not wrong, "\n".join(f"{page}: {'; '.join(said)}" for page, said in wrong.items())


@pytest.mark.parametrize("which", ["own", "catalog"])
def test_every_tab_is_drawn(sites, browser, which):
    site, reader, wrong, clicked = sites[which], _Reader(browser, 1280, "light"), {}, 0
    for page in (p for p in _pages(site) if re.search(r"/(data|table|note)/", p)):
        reader.open(site, page)
        # The page's tabs, each once: a sentence of a page may have a button to one of them too
        said_by = reader.page.locator("main button").all_inner_texts()
        tabs = dict.fromkeys(words[0] for text in said_by if (words := re.findall(r"^(Overview|Columns|Preview|Use it|Versions|Table|Data|Source|Note|Markdown)\s*\d*$", text)))
        for tab in tabs:
            reader.page.locator("main button", has_text=re.compile(rf"^{tab}")).first.click()
            clicked += 1
            reader.settle()
            if said := reader.look():
                wrong[f"{page}, tab {tab}"] = said
                break
    reader.context.close()
    assert clicked > 15
    assert not wrong, "\n".join(f"{page}: {'; '.join(said)}" for page, said in wrong.items())


def test_a_search_by_keyboard_opens_a_page_and_back_returns(sites, browser):
    reader = _Reader(browser, 1280, "light")
    reader.open(sites["own"], "/charts")
    page = reader.page
    page.keyboard.press("/")
    page.locator("[role=dialog] input").fill("heat")
    page.wait_for_timeout(150)
    page.keyboard.press("Enter")
    page.wait_for_function("location.hash.endsWith('/chart/heat')")
    page.go_back()
    page.wait_for_function("location.hash === '#/charts'")
    page.go_forward()
    page.wait_for_function("location.hash.endsWith('/chart/heat')")
    reader.settle()
    assert "heat" in page.locator("main h1").first.inner_text()
    assert not reader.look()
    reader.context.close()


def test_a_page_that_stops_leaves_the_menu_and_the_other_pages(sites, browser, tmp_path):
    """An error in one page took the place of the whole site, its menu and its search too."""
    import shutil

    site = tmp_path / "site"
    shutil.copytree(sites["own"], site)
    said = (site / "site.js").read_text(encoding="utf-8")
    broken = json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))
    chart = next(record for record in broken["records"] if record["id"].endswith("chart/heat"))
    chart["description"] = {"no": "text"}  # which React does not draw
    (site / "site.js").write_text(said[:said.index("=") + 1] + json.dumps(broken) + ";", encoding="utf-8")
    reader = _Reader(browser, 1280, "light")
    reader.open(site, "/p/acme--hostile/chart/heat")
    page = reader.page
    assert "This page stopped on an error" in page.locator("main").inner_text()
    page.locator("aside a", has_text="Notes").first.click()
    page.wait_for_function("location.hash === '#/notes' && !/stopped on an error/.test(document.body.innerText)")
    reader.context.close()


# --- bugs found by opening pages on 2026-12-27, each until it is mended ----------------------------


@pytest.fixture(scope="module")
def found(tmp_path_factory):
    """A small pipeline with what each bug needs: its own site, and a catalog of it."""
    import nbformat
    import plotly.graph_objects as go
    import polars as pl
    from pathlib import Path

    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp("found")
    with kept_out_of_home(root / "home"):
        folder = root / "found"
        folder.mkdir()
        pl.DataFrame({"season": ["2020-01-01", "2021-01-01"], "constructor": ["Ferrari", "McLaren"]}).with_columns(pl.col("season").str.to_date()).write_parquet(folder / "races.parquet")
        late = pl.Series("at", ["2025-01-01T23:30:00-0500", "2025-01-02T23:30:00-0500"]).str.to_datetime(time_zone="America/New_York")
        pl.DataFrame({"at": late, "x": [1, 2]}).write_parquet(folder / "trades.parquet")
        end = pl.Series("at", ["2025-01-31T23:30:00-0500"]).str.to_datetime(time_zone="America/New_York")
        pl.DataFrame({"at": end}).write_parquet(folder / "january.parquet")
        weeks = pl.date_range(pl.date(2015, 1, 1), pl.date(2021, 1, 1), "1w", eager=True)
        pl.DataFrame({"date": weeks, **{name: [((7 * i + at) % 13) / 4 for i in range(len(weeks))] for at, name in enumerate(LONG_COLUMNS)}}).write_parquet(folder / "weekly.parquet")
        (folder / "band.toml").write_text('width = {value = 0.4, unit = "pct"}\n', encoding="utf-8")
        (folder / "summary.csv").write_text("horizon,width\n20,0.4\n", encoding="utf-8")
        (folder / "fit.bin").write_bytes(b"fit")
        go.Figure(go.Pie(labels=["a", "b"], values=[1, 2])).write_html(folder / "pie.html", include_plotlyjs="directory")
        new = nbformat.v4
        nbformat.write(new.new_notebook(cells=[new.new_code_cell("fit()", execution_count=1, outputs=[new.new_output("stream", name="stderr", text="\r  0%| | 0/2\r 50%|# | 1/2\r100%|##| 2/2\n")])]), folder / "bar.ipynb")
        (folder / "pic.png").write_bytes(PICTURE)
        (folder / "README.md").write_text(
            "# R\n\n- [Introduction](#1-introduction)\n- [Résumé](#résumé)\n\n## 1. Introduction\n\n    export A=$HOME\n\n"
            '<table><tr><td colspan="2">Costs $5</td></tr><tr><td>a</td><td>b</td></tr></table>\n\n## Résumé\n\n'
            "[the costs](front.md#2-costs) and [a folder](src/) and [none](gone.txt)\n\n```mermaid\ngraph TD;\n  A-->B;\n```\n", encoding="utf-8")
        (folder / "front.md").write_text("---\ntitle: My title\n---\n\n# Real\n\n" + "text\n\n" * 60 + "## 2. Costs\n\nmoney\n\n" + "text\n\n" * 60, encoding="utf-8")
        (folder / ".gitignore").write_text("docs/\n_docs*/\n", encoding="utf-8")
        (folder / "chartbook.toml").write_text(
            '[project]\nid = "acme/found"\n[scripts]\nbuild = "echo built"\n[dataframes.races]\npath = "./races.parquet"\ndate_col = "season"\n'
            '[dataframes.trades]\npath = "./trades.parquet"\ndate_col = "at"\n[dataframes.january]\npath = "./january.parquet"\ndate_col = "at"\n'
            '[dataframes.weekly]\npath = "./weekly.parquet"\ndate_col = "date"\n'
            + "".join(f'[dataframes.weekly.series.{name}]\nunit = "percent per year"\ndescription = "{DESCRIBED}"\n' for name in LONG_COLUMNS) +
            # dataframe -> claim and model -> table -> chart: four columns of the lineage, and something that rests on each
            '[models.fit]\npath = "./fit.bin"\ndepends_on = ["dataframe/races"]\n'
            f'[claims.forecast_band]\nname = "{BAND}"\nbody = "It is [0.4](#width) wide."\ndata_path = "./band.toml"\ndepends_on = ["dataframe/races"]\n'
            '[tables.summary]\npath = "./summary.csv"\nkey_col = "horizon"\ndepends_on = ["claim/forecast_band", "model/fit"]\n'
            '[charts.pie]\npath = "./pie.html"\ndepends_on = ["table/summary"]\n[tables.picture]\npath = "./pic.png"\n[notes.front]\npath = "./front.md"\n[notebooks.bar]\npath = "./bar.ipynb"\n', encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        _commit(folder, "first")
        _chartbook(folder, "review add claim/forecast_band --scope text --set reviewer=ann --set verdict=approved")
        _commit(folder, "reviewed")
        _chartbook(folder, "docs build")
        _chartbook(folder, "run --snapshot")
        _chartbook(folder, "catalog build")
        yield {"own": folder / "docs", "catalog": Path.home() / ".chartbook" / "docs"}


BAND = "A band around the twenty-day forecast"
LONG_COLUMNS = ["treasury_yield_10_year_constant_maturity", "treasury_yield_2_year_constant_maturity", "term_spread_10y_minus_2y"]
DESCRIBED = "The constant maturity yield, as published in the release, averaged over the business days of each week and not seasonally adjusted."



def _used_by(name):
    """Whether the page lists, under "Used by", a link to *name*."""
    return f"() => [...document.querySelectorAll('main h2')].some((h) => /^Used by/.test(h.textContent) && [...h.closest('section').querySelectorAll('a')].some((a) => a.getAttribute('href').endsWith('{name}')))"


def _reviewed(state, within="main"):
    """Whether the page has, in *within*, one badge that says of the reviews what *state* is."""
    return f"() => {{ const said = [...document.querySelectorAll('{within} [data-review]')].map((b) => b.dataset.review); return said.length === 1 && said[0] === '{state}'; }}"


FOUND = {
    "a column named constructor": ("own", "/p/acme--found/data/races?tab=columns", "() => document.querySelectorAll('main tbody tr').length === 2"),
    "a dollar in code": ("own", "/p/acme--found?tab=readme", "() => !/\\\\\\$/.test(document.querySelector('main pre').innerText)"),
    "a dollar in an HTML table": ("own", "/p/acme--found?tab=readme", "() => !/\\\\\\$/.test(document.querySelector('main table').innerText)"),
    "a cell over two columns": ("own", "/p/acme--found?tab=readme", "() => document.querySelector('main td').colSpan === 2"),
    "a table's picture in a catalog": ("catalog", "/p/acme--found/table/picture", "() => !!document.querySelector('main img')"),
    "a drawing in mermaid": ("own", "/p/acme--found?tab=readme", "() => [...document.querySelectorAll('main pre')].some((pre) => /graph TD;\\n  A-->B;/.test(pre.textContent))"),
    "a link to a folder": ("own", "/p/acme--found?tab=readme", "() => !/src|gone/.test([...document.querySelectorAll('main .prose-cb a')].map((a) => a.getAttribute('href')))"),
    "a progress bar": ("own", "/p/acme--found/notebook/bar", "() => !/0\\/2/.test(document.querySelector('main').innerText)"),
    "a note's front matter": ("own", "/p/acme--found/note/front", "() => !/My title/.test(document.querySelector('main .prose-cb').innerText)"),
    # what rests on a claim, a table and a model was on no page of theirs: a reader had to draw the lineage
    "what is made from a claim": ("own", "/p/acme--found/claim/forecast_band", _used_by("/table/summary")),
    "what is made from a table": ("catalog", "/p/acme--found/table/summary", _used_by("/chart/pie")),
    "what is made from a model": ("own", "/p/acme--found/model/fit", _used_by("/table/summary")),
    # whether a thing was reviewed was said only far down its page
    "a claim's review beside its title": ("own", "/p/acme--found/claim/forecast_band", _reviewed("reviewed", "main header")),
    "a table with no review beside its title": ("catalog", "/p/acme--found/table/summary", _reviewed("none", "main header")),
    "a model with no review beside its title": ("own", "/p/acme--found/model/fit", _reviewed("none", "main header")),
    "a chart with no review beside its title": ("own", "/p/acme--found/chart/pie", _reviewed("none", "main header")),
    "a dataframe with no review beside its title": ("own", "/p/acme--found/data/races", _reviewed("none", "main header")),
    "a note has no badge of reviews": ("own", "/p/acme--found/note/front", "() => !document.querySelector('main [data-review]')"),
    "a claim's review in the list of claims": ("catalog", "/claims", _reviewed("reviewed", "main a")),
    "a table's review in the list of tables": ("own", "/tables", "() => document.querySelectorAll('main a [data-review=none]').length === 2"),
    # a description beside statistics was past the window's edge, and its row five lines tall
    "a column's description beside its statistics": ("own", "/p/acme--found/data/weekly?tab=columns", f"""() => {{
        const said = [...document.querySelectorAll('main td, main td *')].filter((e) => e.innerText?.trim() === '{DESCRIBED}');
        const whole = (e) => {{ const at = e.getBoundingClientRect(); return at.left >= 0 && at.right <= innerWidth; }};
        return !!document.querySelector('main td svg') && said.length >= {len(LONG_COLUMNS)} && said.every(whole); }}"""),
    # a month alone read as where the chart's data ends
    "a chart card says what its date is": ("own", "/charts", "() => /Updated \\w{3} \\d{4}/.test(document.querySelector('main a[href$=\"/chart/pie\"]').innerText)"),
}


@pytest.mark.parametrize("bug", FOUND)
def test_what_opening_pages_found(found, browser, bug):
    which, page, holds = FOUND[bug]
    reader = _Reader(browser, 1280, "light")
    try:
        reader.open(found[which], page)
        assert reader.page.evaluate(holds)
    finally:
        reader.context.close()


def test_a_page_says_the_same_of_the_data_wherever_it_is_read(found, browser):
    """Data to 23:30 in New York was "through Jan 2" there and "through Jan 3" in London."""
    said = {}
    for zone in ("America/New_York", "UTC", "Asia/Tokyo"):
        reader = _Reader(browser, 1280, "light", zone)
        for name in ("races", "trades"):
            for tab in ("", "?tab=columns", "?tab=preview"):
                reader.open(found["own"], f"/p/acme--found/data/{name}{tab}")
                text = reader.page.locator("main").inner_text()
                assert name != "trades" or "Jan 2, 2025" in text
                said.setdefault((name, tab), set()).add(tuple(re.findall(r"\w{3} \d+, \d{4}", text)))
        reader.open(found["own"], "/data")
        assert "Jan 2025 – Jan 2025" in reader.page.locator("main tr", has_text="january").inner_text(), zone
        reader.context.close()
    assert {page for page, texts in said.items() if len(texts) > 1} == set()


def test_a_link_to_a_heading_brings_it_into_view(found, browser):
    """Links of a table of contents did nothing where the heading begins with a number or has a letter past ASCII; one to another note opened its top."""
    reader = _Reader(browser, 1280, "light")
    page = reader.page
    in_view = """(words) => { const h = [...document.querySelectorAll('main .prose-cb h2')].find((h) => h.innerText === words);
        const at = h && h.getBoundingClientRect(); return !!at && at.top >= 0 && at.bottom <= innerHeight; }"""
    page.set_viewport_size({"width": 1280, "height": 300})
    for link, heading in {"Introduction": "1. Introduction", "Résumé": "Résumé", "the costs": "2. Costs"}.items():
        reader.open(found["own"], "/p/acme--found?tab=readme")
        page.evaluate("window.scrollTo(0, 0)")
        assert not page.evaluate(in_view, heading)
        page.locator("main .prose-cb a", has_text=re.compile(f"^{link}$")).click()
        page.wait_for_function(in_view, arg=heading, timeout=5_000)
        page.wait_for_timeout(300)
        assert page.evaluate(in_view, heading), f"{heading} did not stay in view"
    page.go_back()
    page.wait_for_function("/tab=readme/.test(location.hash)")
    # and the address itself, as a new tab or a copied link opens it
    reader.open(found["own"], "/p/acme--found/note/front?at=2-costs")
    page.wait_for_function(in_view, arg="2. Costs", timeout=5_000)
    reader.context.close()


@pytest.mark.parametrize("which", ["own", "catalog"])
def test_a_chart_whose_plotly_is_beside_it_is_drawn(found, browser, which):
    reader = _Reader(browser, 1280, "light")
    try:
        reader.open(found[which], "/p/acme--found/chart/pie")
        reader.page.wait_for_timeout(500)
        assert not reader.look()
        drawn = "() => !!document.querySelector('.js-plotly-plot .slice')"
        assert reader.page.evaluate(drawn) or reader.page.frames[-1].evaluate(drawn)
    finally:
        reader.context.close()


def test_a_row_of_tabs_wider_than_a_phone_says_that_there_is_more(found, browser):
    """A dataframe's last tabs were cut off at a phone's width, and nothing said that the row scrolls."""
    signs = "[...document.querySelector('[role=tablist]').parentElement.querySelectorAll(':scope > button')].map((sign) => sign.className.includes('right-0') ? 'after' : 'before')"
    whole = """() => { const row = document.querySelector('[role=tablist]').getBoundingClientRect();
        const open = document.querySelector('[role=tab][aria-selected=true]').getBoundingClientRect(); return open.left >= row.left && open.right <= row.right; }"""
    reader = _Reader(browser, 390, "light")
    page = reader.page
    try:
        reader.open(found["catalog"], "/p/acme--found/data/races")
        assert page.evaluate(signs) == ["after"]
        page.locator("[role=tablist] + button").click()  # the sign is a way there too
        page.wait_for_function(f"{signs}.includes('before')", timeout=5_000)
        # A tab opened by its address is in sight
        reader.open(found["catalog"], "/p/acme--found/data/races?tab=versions")
        assert page.locator("[role=tab][aria-selected=true]").inner_text().startswith("Versions") and page.evaluate(whole)
        assert page.evaluate(signs) == ["before"]
        page.set_viewport_size({"width": 1280, "height": 900})
        page.wait_for_function(f"!{signs}.length", timeout=5_000)
    finally:
        reader.context.close()


def test_a_page_that_is_not_there_has_a_link_to_the_first(found, browser):
    reader = _Reader(browser, 390, "light")
    try:
        reader.open(found["own"], "/nowhere/at/all")
        assert "Nothing is here." in reader.page.locator("main").inner_text()
        reader.page.locator("main a").click()
        reader.page.wait_for_function("location.hash === '#/' && !/Nothing is here/.test(document.body.innerText)", timeout=5_000)
    finally:
        reader.context.close()


# --- what a reader who asks what a number rests on, and who checked it, found on 2026-12-28 --------


def test_every_word_for_a_kind_opens_its_page(sites, browser):
    """A reference says ``dataframe/``, the page's address ``data/``: an address typed as the reference is written found nothing."""
    from chartbook.refs import KINDS as words

    reader, nowhere = _Reader(browser, 1280, "light"), {}
    one_of = {record["kind"].lower(): record["id"] for record in _records(sites["own"])}
    try:
        for word in words:
            pipeline, _, name = one_of[word].partition(":")
            page = f"/p/{pipeline.replace('/', '--')}/{word}/{quote(name.split('/')[-1])}"
            reader.open(sites["own"], page)
            if "Nothing is here." in reader.page.locator("main").inner_text() or reader.look():
                nowhere[page] = reader.look()
    finally:
        reader.context.close()
    assert not nowhere


def test_the_box_that_traces_finds_as_the_search_does(found, browser):
    """``forecast band`` did not offer the claim ``forecast_band``, which the site's search finds by those words."""
    reader = _Reader(browser, 1280, "light")
    page = reader.page
    try:
        reader.open(found["own"], "/lineage")
        box = page.locator("main input[placeholder^='Trace']")
        for typed in ("forecast band", "band forecast", "twenty-day band", "FORECAST_BAND"):
            box.fill(typed)
            page.wait_for_timeout(150)
            offered = box.locator("xpath=..").locator("button .font-medium").all_inner_texts()
            assert BAND in offered, f"{typed}: {offered}"
        page.keyboard.press("Enter")
        page.wait_for_function("/trace=.*forecast_band/.test(decodeURIComponent(location.hash))", timeout=5_000)
    finally:
        reader.context.close()


def test_a_box_of_the_lineage_has_two_lines_for_a_name_and_says_the_whole_of_it(found, browser):
    """A name was cut after some fifteen letters with nothing that said the rest, and four columns scrolled at 1280."""
    reader = _Reader(browser, 1280, "light")
    try:
        reader.open(found["own"], "/lineage?trace=" + quote("acme/found:claim/forecast_band", safe=""))
        drawn = reader.page.evaluate("""() => { const all = document.querySelector('.cb-lineage');
            return { columns: new Set([...all.querySelectorAll('[role=button]')].map((box) => Math.round(box.getBoundingClientRect().left))).size,
                scrolls: all.scrollWidth - all.clientWidth,
                boxes: [...all.querySelectorAll('[role=button]')].map((box) => { const name = box.querySelector('.font-medium');
                    return { title: box.getAttribute('title'), name: name.innerText, lines: Math.round(name.clientHeight / parseFloat(getComputedStyle(name).lineHeight)) }; }) }; }""")
        assert drawn["columns"] == 4 and drawn["scrolls"] <= 0, drawn
        assert {"title": f"{BAND}\nacme/found:claim/forecast_band", "name": BAND, "lines": 2} in drawn["boxes"], drawn
        assert {"title": "summary\nacme/found:table/summary", "name": "summary", "lines": 1} in drawn["boxes"], drawn
        assert all(box["title"] and box["title"].startswith(box["name"]) for box in drawn["boxes"]), drawn
        assert not reader.look()
    finally:
        reader.context.close()


def test_a_badge_of_reviews_goes_to_them_and_is_not_there_where_none_are_shown(found, browser, tmp_path):
    """Where a site shows no reviews, "Not reviewed" would say what the site does not know."""
    import shutil

    reader = _Reader(browser, 1280, "light")
    page = reader.page
    page.set_viewport_size({"width": 1280, "height": 400})
    in_view = "() => { const at = document.getElementById('reviews')?.getBoundingClientRect(); return !!at && at.top >= 0 && at.top < innerHeight; }"
    try:
        reader.open(found["catalog"], "/p/acme--found/claim/forecast_band")
        assert not page.evaluate(in_view)
        page.locator("main header button[data-review=reviewed]").click()
        page.wait_for_function(in_view, timeout=5_000)
        for which, hides in (("own", lambda said: said.update(reviews_shown=False)), ("catalog", lambda said: next(r for r in said["records"] if r["kind"] == "Pipeline").update(show_reviews=False))):
            site = tmp_path / which
            shutil.copytree(found[which], site)
            said = (site / "site.js").read_text(encoding="utf-8")
            told = json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))
            hides(told)
            for record in told["records"]:
                record.pop("reviews", None)  # as the writer leaves them out (tests/test_reviews_shown_and_capitals.py)
                record.pop("review", None)
            (site / "site.js").write_text(said[:said.index("=") + 1] + json.dumps(told) + ";", encoding="utf-8")
            for address in ("/p/acme--found/claim/forecast_band", "/p/acme--found/table/summary", "/claims", "/tables"):
                reader.open(site, address)
                assert not page.locator("main [data-review]").count(), f"{which} {address}"
                assert not reader.look()
    finally:
        reader.context.close()


def test_a_catalog_says_what_was_reviewed_and_what_was_not(found, browser, tmp_path):
    """Which claims, tables and models have a current review was on no page of a catalog."""
    import shutil

    reader = _Reader(browser, 1280, "light")
    page = reader.page
    part = "main [data-reviews-of-the-catalog]"
    try:
        reader.open(found["catalog"], "/diagnostics")
        said = page.locator(part).inner_text()
        for counted in (r"Claims: method reviewed\s+0 of 1", r"Claims: text reviewed\s+1 of 1", r"Tables: method reviewed\s+0 of 2", r"Models: method reviewed\s+0 of 1"):
            assert re.search(counted, said), said
        rows = page.locator(f"{part} li")
        assert sorted(row.locator("a").get_attribute("href").rpartition("/p/")[2] for row in rows.all()) == ["acme--found/claim/forecast_band", "acme--found/model/fit", "acme--found/table/picture", "acme--found/table/summary"]
        assert rows.locator("[data-review=none]").count() == 3 and rows.locator("[data-review=reviewed]").inner_text().strip() == "Reviewed: text (ai)"  # of the claim, whose method nobody reviewed
        assert not reader.look()
        rows.locator("a", has_text="summary").click()
        page.wait_for_function("location.hash.endsWith('/table/summary')", timeout=5_000)
        # A catalog that shows no reviews does not say that nothing was reviewed
        site = tmp_path / "site"
        shutil.copytree(found["catalog"], site)
        said = (site / "site.js").read_text(encoding="utf-8")
        told = json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))
        told["reviews_shown"] = False
        (site / "site.js").write_text(said[:said.index("=") + 1] + json.dumps(told) + ";", encoding="utf-8")
        reader.open(site, "/diagnostics")
        assert "Could say more" in page.locator("main").inner_text() and not page.locator(part).count()
        assert not reader.look()
    finally:
        reader.context.close()


# --- what a reader of a final document asks: where a number came from, and whether anyone checked it ----


def _pdf(words="Economic outlook"):
    """A small PDF of one page."""
    drawn = f"BT /F1 20 Tf 40 120 Td ({words}) Tj ET".encode()
    parts = [
        b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(drawn) + drawn + b"\nendstream", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, at = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        at.append(len(out))
        out += b"%d 0 obj\n" % number + part + b"\nendobj\n"
    table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(parts) + 1) + b"".join(b"%010d 00000 n \n" % place for place in at)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(parts) + 1, table)


OUTLOOK = """\
[project]
id = "acme/outlook"
name = "Economic outlook"
[scripts]
build = "echo built"
[dataframes.rates]
path = "./rates.parquet"
date_col = "date"
[claims.headline]
name = "The policy rate at the end of the year"
body = "The policy rate ends the year at [4.2%](#rate)."
data_path = "./claims/headline.toml"
depends_on = ["dataframe/rates"]
[claims.band]
name = "The band around the forecast"
body = "Between [3.6%](#low) and [4.8%](#high)."
data_path = "./claims/band.toml"
[claims.slope]
name = "How much the curve steepens"
body = "The curve steepens by [0.5](#slope) points."
data_path = "./claims/slope.toml"
[claims.growth]
name = "Growth this year"
body = "Growth holds at [2.1%](#growth)."
data_path = "./claims/growth.toml"
[tables.errors]
name = "Forecast errors by horizon"
path = "./tables/errors.csv"
key_cols = ["horizon"]
[tables.unchecked]
name = "Absolute errors by horizon"
path = "./tables/unchecked.csv"
key_cols = ["horizon"]
[notes.outlook]
name = "Economic outlook, March 2026"
path = "./notes/outlook.md"
[files.outlook]
name = "The outlook as published"
path = "./paper/outlook.pdf"
[files.backup]
name = "Backup workbook"
path = "./paper/backup.docx"
[files.filings]
name = "Filings"
path = "./filings"
"""
NOTE = """\
# Economic outlook

The policy rate ends the year at [4.2%](cb:claim/headline#rate), inside a band from
[3.6%](cb:claim/band#low) to [4.8%](cb:claim/band#high). The curve steepens by
[0.5](cb:claim/slope#slope) points and growth holds at [2.1%](cb:claim/growth#growth).

At twelve months the forecast misses by [0.31](cb:table/errors#12/rmse) on average
([0.25](cb:table/unchecked#12/mae) in absolute terms).
"""
QUICK = """\
[project]
id = "acme/quick"
name = "Quickstart"
[scripts]
build = "echo built"
[dataframes.cpi]
path = "./cpi.parquet"
date_col = "date"
[claims.last]
name = "The last reading"
body = "The index last read [314](#last)."
data_path = "./last.toml"
[tables.t]
path = "./t.csv"
key_cols = ["m"]
"""


@pytest.fixture(scope="module")
def desk(tmp_path_factory):
    """An outlook whose claims' reviews stand each way, with a note that cites them and the paper as a PDF, and a pipeline that records no review.

    Each as its own site, and both in one catalog. ``claim/headline``: its
    method approved and current, its text approved and a number typed again since.
    ``claim/band``: two reviewers, each of whom reviewed it again after it
    changed. ``claim/slope``: rejected. ``claim/growth``: nobody's.
    """
    import polars as pl
    from pathlib import Path

    from tests.fixtures import kept_out_of_home

    def put(folder, files):
        for name, content in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    def frame(path, column):
        pl.DataFrame({"date": ["2026-01-01", "2026-02-01"], column: [4.0, 4.2]}).with_columns(pl.col("date").str.to_date()).write_parquet(path)

    root = tmp_path_factory.mktemp("desk")
    with kept_out_of_home(root / "home"):
        outlook, quick = root / "outlook", root / "quick"
        put(outlook, {
            "chartbook.toml": OUTLOOK, "README.md": "# Outlook\n", ".gitignore": "docs/\n_docs*/\n", "notes/outlook.md": NOTE,
            "claims/headline.toml": 'rate = { value = 4.2, unit = "pct" }\n', "claims/band.toml": 'low = { value = 3.6, unit = "pct" }\nhigh = { value = 4.8, unit = "pct" }\n',
            "claims/slope.toml": 'slope = { value = 0.5, unit = "pct" }\n', "claims/growth.toml": 'growth = { value = 2.1, unit = "pct" }\n',
            "tables/errors.csv": "horizon,rmse\n3,0.12\n12,0.31\n", "tables/unchecked.csv": "horizon,mae\n3,0.10\n12,0.25\n",
            "paper/outlook.pdf": _pdf(), "paper/backup.docx": b"PK\x03\x04 a document", "filings/a.txt": "one\n", "filings/b.txt": "two\n",
        })
        frame(outlook / "rates.parquet", "rate")
        subprocess.run(["git", "init", "-q"], cwd=outlook, check=True)
        _commit(outlook, "first")
        for line in (
            "claim/headline --scope method --verdict approved --set reviewer=ann",
            "claim/headline --scope text --verdict approved --set reviewer=ben --set reviewed_at=2026-03-02T10:00:00Z",
            "claim/band --scope text --verdict approved --set reviewer=ben --set reviewed_at=2026-03-02T10:00:00Z",
            "claim/band --scope method --verdict approved --set reviewer=ann --set reviewed_at=2026-03-02T10:00:00Z",
            "claim/slope --scope text --verdict rejected --set reviewer=ben",
            "table/errors --verdict approved --set reviewer=ben",
        ):
            _chartbook(outlook, f"review add {line}")
        # The data moves, the band is made from more, and both review it again
        for name in ("claims/headline.toml", "claims/band.toml", "chartbook.toml", "notes/outlook.md"):
            text = (outlook / name).read_text(encoding="utf-8")
            text = text.replace("4.2", "4.3").replace("3.6", "3.5").replace("Between", "It lies between")
            (outlook / name).write_text(text.replace('"./claims/band.toml"', '"./claims/band.toml"\ndepends_on = ["dataframe/rates"]'), encoding="utf-8")
        for scope, who in (("text", "ben"), ("method", "ann")):
            _chartbook(outlook, f"review add claim/band --scope {scope} --verdict approved --set reviewer={who} --set reviewed_at=2026-03-20T10:00:00Z")
        _commit(outlook, "reviewed, moved, and the band reviewed again")
        put(quick, {"chartbook.toml": QUICK, "README.md": "# Quick\n", ".gitignore": "docs/\n_docs*/\n", "last.toml": 'last = { value = 314, unit = "index" }\n', "t.csv": "m,v\na,1\n"})
        frame(quick / "cpi.parquet", "cpi")
        subprocess.run(["git", "init", "-q"], cwd=quick, check=True)
        _commit(quick, "first")
        for folder in (outlook, quick):
            _chartbook(folder, "docs build")
            _chartbook(folder, "run --snapshot")
        _chartbook(outlook, "catalog build")
        yield {"outlook": outlook / "docs", "quick": quick / "docs", "catalog": Path.home() / ".chartbook" / "docs", "home": Path.home()}


#: What the badge of each claim says, which is what `chartbook audit` marks it: ! ✓ ! ·
STANDS = {"headline": ("out_of_date", "Out of date: text"), "band": ("reviewed", "Reviewed: method (ai), text (ai)"), "slope": ("not_approved", "Not approved: text"), "growth": ("none", "Not reviewed")}


@pytest.mark.parametrize("which", ["outlook", "catalog"])
def test_a_badge_says_of_the_reviews_what_the_audit_says(desk, browser, which):
    """Green "Reviewed · current" stood above a review of the numbers that the same page listed as stale, and that the audit marks `!`."""
    reader = _Reader(browser, 1280, "light")
    page = reader.page
    try:
        for name, (state, words) in STANDS.items():
            reader.open(desk[which], f"/p/acme--outlook/claim/{name}")
            badge = page.locator("main header [data-review]")
            assert (badge.count(), badge.get_attribute("data-review"), badge.inner_text().strip()) == (1, state, words), name
            assert not reader.look()
        # The list of claims says the same of each, in the same words
        reader.open(desk[which], "/claims")
        for name, (state, words) in STANDS.items():
            row = page.locator(f"main a[href$='/p/acme--outlook/claim/{name}'] [data-review]")
            assert (row.get_attribute("data-review"), row.inner_text().strip()) == (state, words), name
    finally:
        reader.context.close()


@pytest.mark.parametrize("which", ["own", "catalog"])
def test_a_badge_is_green_only_where_every_kind_of_review_is_there(desk, found, browser, which):
    """`Reviewed: method` of a claim had the green of a claim that was read: at a glance, somebody had read its sentence."""
    reader = _Reader(browser, 1280, "light")
    page = reader.page

    def looks(of, address, where="main header"):
        reader.open(of, address)
        badge = page.locator(f"{where} [data-review=reviewed]").first
        assert badge.locator("svg").count() == 1, address  # the check mark, either way
        return badge.inner_text().strip(), "green" if badge.evaluate("e => (e.querySelector('.text-good') || e).classList.contains('text-good')") else "grey"

    try:
        for of, pipeline, asset, words, colour in (
            (found[which], "found", "claim/forecast_band", "Reviewed: text (ai)", "grey"),
            (desk["outlook" if which == "own" else which], "outlook", "claim/band", "Reviewed: method (ai), text (ai)", "green"),
            (desk["outlook" if which == "own" else which], "outlook", "table/errors", "Reviewed: method (ai)", "green"),
        ):
            assert looks(of, f"/p/acme--{pipeline}/{asset}") == (words, colour)
            for address in (f"/{asset.partition('/')[0]}s", f"/p/acme--{pipeline}"):
                assert looks(of, address, f"main a[href$='/p/acme--{pipeline}/{asset}']") == (words, colour), address
    finally:
        reader.context.close()


def test_a_review_that_a_later_one_replaced_is_not_counted_and_is_folded_away(desk, browser):
    """A page said "2 of 4 current" of two reviewers' reviews and the two earlier ones of theirs, each marked stale as if it were to be mended."""
    reader = _Reader(browser, 1280, "light")
    page = reader.page
    try:
        reader.open(desk["catalog"], "/p/acme--outlook/claim/band")
        reviews = page.locator("#reviews")
        assert "2 of 2 current" in reviews.inner_text() and "stale" not in reviews.inner_text()
        assert reviews.locator("tr[data-review-row]:visible").count() == 2
        folded = reviews.locator("details[data-earlier-reviews]")
        assert "Earlier: 2 reviews" in folded.locator("summary").inner_text()
        folded.locator("summary").click()
        assert folded.locator("tr[data-review-row=earlier]:visible").count() == 2
        assert not reader.look()
        # One that nobody replaced is in force, and out of date: it is counted, and said
        reader.open(desk["catalog"], "/p/acme--outlook/claim/headline")
        reviews = page.locator("#reviews")
        assert "1 of 2 current" in reviews.inner_text() and not reviews.locator("details").count()
        assert reviews.locator("tr[data-review-row='out of date']").count() == 1
    finally:
        reader.context.close()


def test_a_review_that_is_out_of_date_says_why_in_its_row(desk, browser, tmp_path):
    """Why a review is out of date, which the writer says where there is more to say (which scores of a model changed), is read in its row."""
    why = "its scores changed since: rmse was 0.214 and is 0.198"

    def told(site):
        headline = next(record for record in site["records"] if record["id"] == "acme/outlook:claim/headline")
        next(review for review in headline["reviews"] if not review["current"])["why"] = why

    reader = _Reader(browser, 390, "light")
    try:
        reader.open(_with(desk["outlook"], tmp_path / "why", told), "/p/acme--outlook/claim/headline")
        row = reader.page.locator("#reviews tr[data-review-row='out of date']")
        assert "Its scores changed since: rmse was 0.214 and is 0.198." in row.inner_text()
        assert why.capitalize() not in reader.page.locator("#reviews tr[data-review-row=current]").inner_text()
        assert not reader.look()
    finally:
        reader.context.close()


def test_a_pipeline_that_records_no_review_has_no_badge_of_reviews(desk, browser):
    """"Not reviewed" on every claim, table and dataframe of a project that never set out to be reviewed read as a reproach."""
    reader = _Reader(browser, 1280, "light")
    page = reader.page
    try:
        for which in ("quick", "catalog"):
            for address in ("/p/acme--quick/claim/last", "/p/acme--quick/table/t", "/p/acme--quick/data/cpi"):
                reader.open(desk[which], address)
                assert not page.locator("main [data-review]").count(), f"{which} {address}"
        reader.open(desk["quick"], "/claims")
        assert not page.locator("main [data-review]").count()
        # In a catalog each pipeline is its own: the outlook's rows say how they stand, the quickstart's say nothing
        reader.open(desk["catalog"], "/claims")
        assert page.locator("main a[href*='/p/acme--outlook/'] [data-review]").count() == 4
        assert not page.locator("main a[href*='/p/acme--quick/'] [data-review]").count()
        reader.open(desk["catalog"], "/tables")
        assert page.locator("main a[href*='/p/acme--outlook/'] [data-review]").count() == 2
        assert not page.locator("main a[href*='/p/acme--quick/'] [data-review]").count()
        # And the catalog's count is of the pipelines that record reviews, and names the one that does not
        reader.open(desk["catalog"], "/diagnostics")
        said = page.locator("main [data-reviews-of-the-catalog]").inner_text()
        for counted in (r"Claims: method reviewed\s+2 of 4", r"Claims: text reviewed\s+1 of 4", r"Tables: method reviewed\s+1 of 2"):
            assert re.search(counted, said), said
        assert "Not counted: Quickstart, which records no review of anything." in said
        assert not page.locator("main [data-reviews-of-the-catalog] a[href*='/p/acme--quick/']").count()
    finally:
        reader.context.close()


def _with(site, target, change):
    """A copy of *site* at *target* whose data *change* has altered."""
    import shutil

    shutil.copytree(site, target)
    said = (target / "site.js").read_text(encoding="utf-8")
    told = json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))
    change(told)
    (target / "site.js").write_text(said[:said.index("=") + 1] + json.dumps(told) + ";", encoding="utf-8")
    return target


def _built_again(site, at, change=None):
    """What a build that ran again leaves in *site*: its data with *change* made and the time *at*, and the line beside it that says the time."""
    said = (site / "site.js").read_text(encoding="utf-8")
    told = json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))
    if change:
        change(told)
        (site / "site.js").write_text(said[:said.index("=") + 1] + json.dumps({**told, "generated_at": at}) + ";", encoding="utf-8")
    (site / "stamp.js").write_text(f"window.__cb_built&&window.__cb_built({json.dumps(at)});\n", encoding="utf-8")


def test_a_page_that_is_open_takes_the_site_that_was_built_again(desk, browser, tmp_path):
    """After `chartbook catalog build` ran again, a page that was open kept the lists and pages of the build before, until someone loaded it again."""
    import shutil

    site = shutil.copytree(desk["catalog"], tmp_path / "catalog")
    reader = _Reader(browser, 1280, "light")
    page = reader.page

    def go(name):
        page.locator(f"aside a[href$='/{name}']").first.click()
        page.wait_for_function(f"location.hash.endsWith('/{name}')")
        reader.settle()

    def stayed():
        """Whether the page is the one that was open: a page loaded again has lost what was put on it."""
        return page.evaluate("window.KEPT === true")

    def renamed(told):
        next(record for record in told["records"] if record["id"] == "acme/outlook:claim/headline")["name"] = "Growth, said again"

    try:
        reader.open(site, "/claims")
        assert "Growth, said again" not in page.locator("main").inner_text()
        page.evaluate("window.KEPT = true")
        # Nothing was built: moving from page to page loads nothing again
        go("tables")
        go("claims")
        assert stayed()
        # The catalog is built again while the page is open: the next move takes it
        _built_again(site, "2031-01-01T00:00:00+00:00", renamed)
        page.locator("aside a[href$='/tables']").first.click()
        page.wait_for_function("window.KEPT !== true && location.hash.endsWith('/tables') && document.querySelector('main')", timeout=20_000)
        reader.settle()
        go("claims")
        assert "Growth, said again" in page.locator("main").inner_text()
        # And then it stays: the page has the data of that build
        page.evaluate("window.KEPT = true")
        go("tables")
        go("claims")
        assert stayed()
        # A browser that hands the page its old data again: the page loads again once for a build, and does not go round
        _built_again(site, "2031-02-02T00:00:00+00:00")
        page.locator("aside a[href$='/tables']").first.click()
        page.wait_for_function("window.KEPT !== true && location.hash.endsWith('/tables') && document.querySelector('main')", timeout=20_000)
        reader.settle()
        page.evaluate("window.KEPT = true")
        go("claims")
        go("tables")
        assert stayed()
        assert not reader.look()
    finally:
        reader.context.close()


def test_diagnostics_says_that_nothing_fails_where_nothing_is_required(desk, browser, tmp_path):
    """"Complete 0 of 7, 0%" over amber fields, with a 7 in the menu, read as a catalog that fails: it counted optional write-ups."""
    reader = _Reader(browser, 1280, "light")
    page = reader.page
    warns = "() => [...document.querySelectorAll('main li span.font-mono')].filter((chip) => /warn/.test(chip.className)).length"
    try:
        reader.open(desk["catalog"], "/diagnostics")
        said = page.locator("main").inner_text()
        assert "none of these fields is required" in said and "nothing is required of them" in said and "Could say more" in said
        assert not re.search(r"Complete|Missing|\d%", said), said
        assert page.evaluate(warns) == 0
        assert page.locator("aside a[href$='/diagnostics']").inner_text().strip() == "Diagnostics"  # no count beside it
        # On a phone the words under a figure are read whole: "nothing is required of t..." was what said that nothing fails
        page.set_viewport_size({"width": 390, "height": 900})
        cut = page.evaluate("""() => [...document.querySelectorAll('main div')].filter((one) => !one.children.length
            && /nothing is required of them|optional fields they leave out/.test(one.textContent) && one.scrollWidth > one.clientWidth).length""")
        assert cut == 0 and "nothing is required of them" in page.locator("main").inner_text() and not reader.look()
        page.set_viewport_size({"width": 1280, "height": 900})
        # What a policy requires and a pipeline lacks is a failure, and is loud
        required = _with(desk["catalog"], tmp_path / "required", lambda told: told["catalog"].update(policy={"required": {"project": ["maintainer"]}}))
        reader.open(required, "/diagnostics")
        said = page.locator("main").inner_text()
        assert "Missing a required field" in said and re.search(r"Meet the policy\s+0 of \d+\s+0%", said), said
        assert page.evaluate(warns) > 0
        assert re.search(r"Diagnostics\s+\d+", page.locator("aside a[href$='/diagnostics']").inner_text())
        assert not reader.look()
    finally:
        reader.context.close()


@pytest.mark.parametrize("which", ["outlook", "catalog"])
def test_a_document_under_files_is_opened_from_its_page(desk, browser, which):
    """The paper, a PDF declared under ``[files]``, had a page that named it and its size, and no way to read it."""
    import functools
    import http.server
    import threading

    site = desk[which]
    reader = _Reader(browser, 1280, "light")
    page = reader.page
    try:
        reader.open(site, "/p/acme--outlook/file/outlook")
        offer = page.locator("main a[data-document]")
        assert (offer.get_attribute("data-document"), offer.get_attribute("target")) == ("open", "_blank")
        assert "outlook.pdf" in offer.inner_text() and "Open" in offer.inner_text() and re.search(r"\d+ B\b", offer.inner_text())
        # The site's own copy, beside its pages: there where the site is read from a disk
        paper = offer.get_attribute("href")
        assert not re.match(r"[a-z]+:|/", paper) and (site / paper).read_bytes() == _pdf()
        assert not reader.look()
        # Any other document is downloaded, under its own name
        reader.open(site, "/p/acme--outlook/file/backup")
        offer = page.locator("main a[data-document]")
        assert (offer.get_attribute("data-document"), offer.get_attribute("download")) == ("download", "backup.docx")
        with page.expect_download() as got:
            offer.click()
        assert got.value.suggested_filename == "backup.docx"
        # A folder of files is data: listed, and not copied
        reader.open(site, "/p/acme--outlook/file/filings")
        assert "a.txt" in page.locator("main").inner_text() and not page.locator("main a[data-document]").count()
    finally:
        reader.context.close()
    # And where the site is served
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *said):
            pass

    served = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(site)))
    threading.Thread(target=served.serve_forever, daemon=True).start()
    context = browser.new_context()
    try:
        there = context.new_page()
        there.goto(f"http://127.0.0.1:{served.server_port}/index.html#/p/acme--outlook/file/outlook")
        link = there.locator("main a[data-document=open]")
        link.wait_for(timeout=20_000)
        answer = there.request.get(there.evaluate("(a) => a.href", link.element_handle()))
        assert answer.status == 200 and answer.body() == _pdf() and answer.headers["content-type"] == "application/pdf"
    finally:
        context.close()
        served.shutdown()
        served.server_close()


def _standing_line(page):
    """What the line under a page's title counts, in its order."""
    return [part.inner_text().strip() for part in page.locator("main header [data-standing-line] [data-standing]").all()]


@pytest.mark.parametrize("which", ["outlook", "catalog"])
def test_a_note_and_a_pipeline_say_how_the_reviews_of_their_numbers_stand(desk, browser, which):
    """Where a reader lands first, the document with the numbers and its pipeline, nothing said whether anyone had checked them."""
    reader = _Reader(browser, 1280, "light")
    page = reader.page
    page.set_viewport_size({"width": 1280, "height": 500})
    in_view = "(row) => { const at = row.getBoundingClientRect(); return at.top >= 0 && at.bottom <= innerHeight; }"
    try:
        # The note cites seven numbers: two of the band, one each of three claims and two tables
        reader.open(desk[which], "/p/acme--outlook/note/outlook")
        assert "Of the 7 numbers it cites from claims and tables:" in page.locator("main header [data-standing-line]").inner_text()
        assert _standing_line(page) == ["2 reviewed: method (ai), text (ai)", "1 reviewed: method (ai)", "1 with a review out of date", "1 not approved", "2 not reviewed"]
        rows = page.locator("#numbers-cited a")
        assert rows.count() == 6 and sorted(row.get_attribute("data-review") for row in rows.locator("[data-review]").all()) == ["none", "none", "not_approved", "out_of_date", "reviewed", "reviewed"]
        assert "2 numbers" in rows.filter(has_text="The band around the forecast").inner_text()
        # Each count is a link to the list, at the first it counts
        page.locator("main header [data-standing=not_approved]").click()
        page.wait_for_function(in_view, arg=page.locator("#numbers-cited [data-review=not_approved]").element_handle(), timeout=5_000)
        assert not reader.look()
        rows.filter(has_text="How much the curve steepens").click()
        page.wait_for_function("location.hash.endsWith('/claim/slope')", timeout=5_000)
        # The pipeline: its four claims and two tables, and a badge on each of their rows
        reader.open(desk[which], "/p/acme--outlook")
        assert "Of its 6 claims and tables:" in page.locator("main header [data-standing-line]").inner_text()
        assert _standing_line(page) == ["1 reviewed: method (ai), text (ai)", "1 reviewed: method (ai)", "1 with a review out of date", "1 not approved", "2 not reviewed"]
        assert page.locator("main [data-kind-list=Claim] [data-review]").count() == 4 and page.locator("main [data-kind-list=Table] [data-review]").count() == 2
        page.locator("main header [data-standing=out_of_date]").click()
        page.wait_for_function(in_view, arg=page.locator("main [data-kind-list] [data-review=out_of_date]").element_handle(), timeout=5_000)
        assert not reader.look()
    finally:
        reader.context.close()


def test_a_count_under_a_pipelines_title_shows_what_it_counts(desk, browser, tmp_path):
    """"1 not approved" went to the first ten claims, and the one it meant was on a later page of the list."""
    def many(told):
        records = told["records"]
        at, like = next((i, one) for i, one in enumerate(records) if one["id"] == "acme/outlook:claim/growth")
        records[at:at] = [{**like, "id": f"{like['id']}_{n}", "key": f"{like['key']}_{n}", "name": f"Growth {n}"} for n in range(12)]

    reader = _Reader(browser, 1280, "light")
    page = reader.page
    page.set_viewport_size({"width": 1280, "height": 500})
    rows, tables = page.locator("main [data-kind-list=Claim] [data-review]"), page.locator("main [data-kind-list=Table]")
    try:
        reader.open(_with(desk["outlook"], tmp_path / "many", many), "/p/acme--outlook?tab=readme")
        page.locator("main header [data-standing=not_approved]").click()
        page.wait_for_function("document.querySelector('main [data-only]')?.getBoundingClientRect().top < innerHeight", timeout=5_000)
        assert rows.count() == 1 and rows.get_attribute("data-review") == "not_approved" and not tables.count()
        assert "1 of 16 not approved" in page.locator("main [data-only]").inner_text()
        assert not reader.look()
        # Another count takes its place, in both lists, and there is a way back to all
        page.locator("main header [data-standing=none]").click()
        page.wait_for_function("document.querySelector('main [data-only]')?.innerText.startsWith('13 of 16 not reviewed')", timeout=5_000)
        assert {row.get_attribute("data-review") for row in rows.all()} == {"none"} and tables.locator("[data-review]").count() == 1
        page.locator("main [data-only] button").first.click()
        page.wait_for_function("!document.querySelector('main [data-only]')", timeout=5_000)
        assert rows.count() == 10 and tables.locator("[data-review]").count() == 2
    finally:
        reader.context.close()


def test_a_table_that_a_note_shows_cut_says_so(sites, browser, tmp_path):
    """The first twenty rows of a hundred looked like the whole table."""
    def longer(told):
        of = next(one for one in told["records"] if one["id"] == "acme/hostile:table/tt")
        of["table"]["rows"] = [{**of["table"]["rows"][0], "portfolio": f"S{n}"} for n in range(100)]
        of["table"]["row_count"] = 100
        next(one for one in told["records"] if one["id"] == "acme/hostile:note/main")["cb_embeds"]["cb:table/fit"].update(id=of["id"], params={"pipe": "acme--hostile", "name": "tt"})

    reader = _Reader(browser, 390, "light")
    try:
        reader.open(_with(sites["own"], tmp_path / "long", longer), "/p/acme--hostile/note/main")
        said = reader.page.locator("main [data-cut]")
        assert said.inner_text() == "20 of 100 rows. See all" and not reader.look()
        said.locator("a").click()
        reader.page.wait_for_function("location.hash.endsWith('/table/tt')", timeout=5_000)
        reader.settle()
        assert reader.page.locator("main").inner_text().count("0.42") >= 100
    finally:
        reader.context.close()


@pytest.mark.parametrize("width", [1280, 390])
def test_the_first_stop_of_the_tab_key_skips_the_menu(sites, browser, width):
    """Fifteen stops of the menu came before the page's own first link, on every page."""
    reader = _Reader(browser, width, "light")
    page = reader.page
    link = page.get_by_text("Skip to content")
    try:
        reader.open(sites["catalog"], "/claims")
        assert link.bounding_box()["width"] <= 1
        page.keyboard.press("Tab")
        assert link.evaluate("e => e === document.activeElement") and link.bounding_box()["width"] > 80
        at = page.evaluate("location.hash")
        page.keyboard.press("Enter")
        assert page.evaluate("[document.activeElement.tagName, location.hash]") == ["MAIN", at] and link.bounding_box()["width"] <= 1
        page.keyboard.press("Tab")
        assert page.evaluate("document.querySelector('main').contains(document.activeElement) && document.activeElement.tagName !== 'MAIN'")
        assert not reader.look()
    finally:
        reader.context.close()


@pytest.mark.parametrize("which", ["own", "catalog"])
def test_a_link_to_a_heading_of_the_same_note_goes_there(sites, browser, which):
    """`[a part](#second-heading)` was plain text in a catalog."""
    reader = _Reader(browser, 1280, "light")
    page = reader.page
    try:
        reader.open(sites[which], "/p/acme--hostile/note/main")
        page.locator("main .prose-cb a", has_text="a part").first.click()
        page.wait_for_function("[...document.querySelectorAll('main h2')].some((h) => { const top = h.getBoundingClientRect().top; return h.innerText === 'Second heading' && top >= 0 && top < innerHeight; })", timeout=5_000)
        assert page.evaluate("location.hash").endswith("/note/main")
    finally:
        reader.context.close()


def test_a_number_of_a_pipeline_the_site_does_not_show_is_counted(desk, browser, tmp_path):
    """On a paper's own site, a note that cites two numbers, one of them its dependency's, read "The one number it cites": the
    other, whose reviews the site does not have, was not said to be left out."""
    site = tmp_path / "site"
    shutil.copytree(desk["outlook"], site)
    text = (site / "site.js").read_text(encoding="utf-8")
    # As the writer lists a link to a claim and to a dataset of a dependency, which this site has no record of
    changed = text.replace('"links_out":["acme/outlook:claim/band#high"', '"links_out":["acme/rates:claim/level#ten_year","acme/rates:yields","acme/outlook:claim/band#high"', 1)
    assert changed != text
    (site / "site.js").write_text(changed, encoding="utf-8")
    reader = _Reader(browser, 1280, "light")
    try:
        reader.open(site, "/p/acme--outlook/note/outlook")
        said = reader.page.locator("main header [data-standing-line]").inner_text()
        assert "Of the 8 numbers it cites from claims and tables:" in said and said.endswith("1 of another pipeline, with no review here")
        assert _standing_line(reader.page) == ["2 reviewed: method (ai), text (ai)", "1 reviewed: method (ai)", "1 with a review out of date", "1 not approved", "2 not reviewed"]
    finally:
        reader.context.close()


def test_a_pipeline_that_records_no_review_has_no_line_of_reviews(desk, browser):
    reader = _Reader(browser, 390, "dark")
    try:
        for which in ("quick", "catalog"):
            reader.open(desk[which], "/p/acme--quick")
            assert not reader.page.locator("main [data-standing-line], main [data-review]").count() and not reader.look()
        # At a phone's width the outlook's line wraps, and widens nothing
        for address in ("/p/acme--outlook", "/p/acme--outlook/note/outlook"):
            reader.open(desk["catalog"], address)
            assert reader.page.locator("main header [data-standing-line]").count() == 1 and not reader.look()
    finally:
        reader.context.close()


# --- what a reader who typed the words of a number found, 2026-12-29 -------------------------------

CURVE = "The curve on the last day of the sample"


@pytest.fixture(scope="module")
def searched(tmp_path_factory):
    """A site whose claim states a number in its body and under a key, beside more datasets whose descriptions have the words than the search's box shows."""
    import polars as pl

    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp("searched")
    with kept_out_of_home(root / "home"):
        folder = root / "curve"
        folder.mkdir()
        pl.DataFrame({"day": ["2025-12-31"], "sveny10": [4.2568]}).write_parquet(folder / "yields.parquet")
        (folder / "yields.md").write_text("Yields of all maturities, calculated at the end of each day.\n", encoding="utf-8")
        (folder / "end.toml").write_text('ten_year = {value = 4.2568, unit = "pct"}\ntwo_year = {value = 3.4717, unit = "pct"}\n', encoding="utf-8")
        (folder / "README.md").write_text("# Curve\n", encoding="utf-8")
        (folder / ".gitignore").write_text("docs/\n_docs*/\n", encoding="utf-8")
        spreads = "".join(f'[dataframes.spread_{i:02}]\nname = "A spread, {i:02}"\ndescription = "The 10-year yield less another, {i}."\npath = "./yields.parquet"\n' for i in range(13))
        (folder / "chartbook.toml").write_text(
            '[project]\nid = "acme/curve"\n[scripts]\nbuild = "echo built"\n'
            '[dataframes.yields]\nname = "Daily yield curve"\npath = "./yields.parquet"\ndocs_path = "./yields.md"\n'
            f'[claims.curve_at_end]\nname = "{CURVE}"\nbody = "On the last day, the 10-year zero-coupon yield was above the 2-year."\ndata_path = "./end.toml"\n' + spreads,
            encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        _commit(folder, "first")
        _chartbook(folder, "docs build")
        yield folder / "docs"


def test_a_search_finds_a_claim_by_what_it_says_and_marks_whole_words(searched, browser):
    """``10-year yield`` did not show the claim that states it among the twelve of the box, ``ten-year yield`` found it nowhere, and "at" was marked in "maturities"."""
    from chartbook.search import STOP_WORDS

    reader = _Reader(browser, 1280, "light")
    page = reader.page
    rows = page.locator("[role=dialog] ul li button")

    def typed(words):
        page.locator("[role=dialog] input").fill(words)
        page.wait_for_timeout(150)
        return rows.locator(".font-medium").all_inner_texts()

    def marked(within):
        """Each mark there: the letter before it, its words, and the line it is in."""
        return page.evaluate(f"""() => [...document.querySelectorAll('{within} mark')].map((mark) => {{
            const before = document.createRange();
            before.setStart(mark.parentElement, 0);
            before.setEndBefore(mark);
            return [before.toString().slice(-1), mark.textContent, mark.parentElement.textContent]; }})""")

    def whole_words(marks):
        assert {words.lower() for _, words, _ in marks} == {"yield", "end"}, marks
        assert not [mark for mark in marks if mark[0].isalnum() or mark[1].lower() in STOP_WORDS], marks
        assert [words for _, words, line in marks if "maturities, calculated at the" in line] == ["Yield", "end"], marks

    try:
        reader.open(searched, "/")
        page.keyboard.press("/")
        names = typed("10-year yield")
        assert len(names) == 12 and names[0] == CURVE, names
        assert typed("10-year zero-coupon yield")[0] == CURVE
        assert typed("yield curve at the end") == ["Daily yield curve", CURVE]
        whole_words(marked("[role=dialog]"))
        assert typed("ten-year yield") == [CURVE] and "Value ten_year" in rows.first.inner_text()
        page.keyboard.press("Enter")  # to the claim, at the value of that key
        page.wait_for_function("/claim\\/curve_at_end\\?.*part=ten_year/.test(decodeURIComponent(location.hash))", timeout=5_000)
        reader.settle()
        assert "ten_year" in page.locator("main [data-part-hit]").inner_text()
        assert not reader.look()
        # the page of the search finds, and marks, as the box does
        reader.open(searched, "/search?q=" + quote("10-year yield"))
        assert page.locator("main a.font-medium").first.inner_text() == CURVE
        reader.open(searched, "/search?q=" + quote("yield curve at the end"))
        assert page.locator("main a.font-medium").all_inner_texts() == ["Daily yield curve", CURVE]
        whole_words(marked("main"))
        assert not reader.look()
    finally:
        reader.context.close()
