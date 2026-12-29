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
from tests.test_claims_lock import _git
from tests.test_what_a_reader_is_told import history
from tests.three_pipelines import cli, snapshot

if not react.is_installed():
    cannot_run("the React shell is not built here: cd web && npm ci && npm run build")

USES_THE_BUILT_SHELL = True  # and not the stand-in that every other test is given (tests/conftest.py)


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp("read").resolve()
    with kept_out_of_home(root / "home"):
        commits = history(root)
        assert cli("review", "add", "claim/now", "--verdict", "approved", "--set", "reviewer=ann", folder=root / "rates").exit_code == 0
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
        assert line == "Of the 3 numbers it cites from claims and tables: 1 reviewed · 2 of a pipeline that records no reviews"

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
