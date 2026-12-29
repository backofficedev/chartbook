"""What a person who only reads is told of a number: which data it was made from, whether that moved since, and who cites it.

Four pipelines with a history, whose facts are written out in this file, are built into one catalog. ``acme/rates``
and ``acme/prices`` each have an older snapshot and a newer one with other numbers. ``acme/model`` has a model trained
on the older ones, which it still pins. ``acme/outlook`` has a note that cites a claim of each, and pins the older
prices. Here the index is compared with what was written; tests/test_what_a_reader_sees_in_a_browser.py opens the pages.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_claims_lock import _commit, _git
from tests.three_pipelines import _text, cli, snapshot

RATES = """[project]
id = "acme/rates"
name = "Rates"
[dataframes.daily]
name = "Yields, Daily"
path = "daily.csv"
date_col = "day"
[claims.now]
name = "The yield now"
body = "The 10-year yield is [{yield_now}%](#ten_year)."
data = {{ ten_year = {{ value = {yield_now}, unit = "pct" }} }}
depends_on = ["dataframe/daily"]
"""
PRICES = """[project]
id = "acme/prices"
name = "Prices"
[dataframes.cpi]
name = "Consumer Prices"
path = "cpi.csv"
date_col = "month"
[claims.inflation]
name = "Inflation now"
body = "Prices rose [{inflation}%](#yoy)."
data = {{ yoy = {{ value = {inflation}, unit = "pct" }} }}
depends_on = ["dataframe/cpi"]
"""
MODEL = """[project]
id = "acme/model"
name = "Rate Model"
[dependencies]
rates = { id = "acme/rates" }
"acme/prices" = {}
[models.forecaster]
name = "Forecaster"
path = "model.json"
depends_on = ["rates:dataframe/daily", "acme/prices:dataframe/cpi"]
[tables.forecast]
name = "The forecast"
path = "forecast.csv"
key_col = "horizon"
depends_on = ["model/forecaster", "rates:dataframe/daily"]
"""
OUTLOOK = """[project]
id = "acme/outlook"
name = "Outlook"
[dependencies]
"acme/rates" = {}
"acme/prices" = {}
[notes.summary]
name = "The summary"
path = "summary.md"
[claims.ahead]
name = "The yield ahead"
body = "It will be [1.9%](#mid)."
data = { mid = { value = 1.9, unit = "pct" } }
depends_on = ["acme/rates:claim/now"]
"""
NOTE = """# The summary

The yield is [1.8%](cb:acme/rates:claim/now#ten_year), prices rose [2.9%](cb:acme/prices:claim/inflation#yoy),
and we expect [1.9%](cb:claim/ahead#mid).
"""


def _rows(column, days):
    return f"{column},value\n" + "".join(f"{day},{1 + n / 10}\n" for n, day in enumerate(days))


def history(root: Path) -> dict:
    """Make the four under *root* in this user's store, and a catalog of them: each one's commits, by its ID, oldest first."""
    commits: dict = {}

    def taken(name, message):
        snapshot(root / name, message)
        commits.setdefault(f"acme/{name}", []).append(_git(root / name, "rev-parse", "HEAD").strip()[:7])

    files = {
        "rates": {"chartbook.toml": RATES.format(yield_now=2.1), "daily.csv": _rows("day", ["2026-01-02", "2026-01-05"])},
        "prices": {"chartbook.toml": PRICES.format(inflation=2.9), "cpi.csv": _rows("month", ["2025-12-01", "2026-01-01", "2026-02-01"])},
        "model": {"chartbook.toml": MODEL, "model.json": '{"slope": 0.9}\n', "forecast.csv": "horizon,mid\n3,1.9\n"},
        "outlook": {"chartbook.toml": OUTLOOK, "summary.md": NOTE},
    }
    for name, held in files.items():
        for file, text in {"README.md": f"# {name}\n", ".gitignore": "docs/\n_docs*/\n", **held}.items():
            _text(root / name / file, text)
        _git(root / name, "init", "--quiet", "-b", "main")
    taken("rates", "First")
    taken("prices", "First")
    assert cli("lock", "inputs", "--project-dir", root / "model").exit_code == 0
    taken("model", "First")
    _text(root / "rates" / "chartbook.toml", RATES.format(yield_now=1.8))
    _text(root / "rates" / "daily.csv", _rows("day", ["2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07"]))
    taken("rates", "Two more days")
    assert cli("lock", "inputs", "--project-dir", root / "outlook").exit_code == 0
    taken("outlook", "First")
    _text(root / "prices" / "chartbook.toml", PRICES.format(inflation=3.4))
    _text(root / "prices" / "cpi.csv", _rows("month", ["2025-12-01", "2026-01-01", "2026-02-01", "2026-03-01"]))
    taken("prices", "March")
    return commits


@pytest.fixture(scope="module")
def told(tmp_path_factory):
    """The records of the catalog's index by ID, each pipeline's commits, and what the audit says rests on a claim."""
    from chartbook.index import build_index
    from chartbook.manifest import load_manifest
    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp("told").resolve()
    with kept_out_of_home(root / "home"):
        commits = history(root)
        cited = cli("audit", "--impact", "claim/now", "--json", folder=root / "rates")
        assert cited.exit_code == 0, cited.output
        index = build_index(load_manifest(Path.home() / ".chartbook"))
        records = index["records"]
        yield {"index": index, "records": {r["id"]: r for r in records}, "commits": commits, "impact": json.loads(cited.stdout)["result"]["assets"]}


class TestTheCatalogsIndex:
    def test_a_model_says_what_it_was_trained_on_from_its_first_snapshot(self, told):
        """Its index was made before it was in the store, so said nothing; the catalog's page then called it up to date in green."""
        model = told["records"]["acme/model:model/forecaster"]
        then = {key: [s["content_hash"] for s in told["records"][asset]["snapshots"]][-1] for key, asset in (("rates:daily", "acme/rates:daily"), ("acme/prices:cpi", "acme/prices:cpi"))}
        assert model["trained_with"] == then
        assert {asset: at["commit"][:7] for asset, at in model["trained_from"].items()} == {
            "acme/rates:daily": told["commits"]["acme/rates"][0], "acme/prices:cpi": told["commits"]["acme/prices"][0],
        }

    def test_a_claim_is_cited_by_the_note_of_another_pipeline_that_links_to_one_of_its_numbers(self, told):
        """Only the number was: the claim, whose page a reader opens, listed no note, or nothing at all."""
        records = told["records"]
        for claim in ("acme/rates:claim/now", "acme/prices:claim/inflation", "acme/outlook:claim/ahead"):
            assert records[claim].get("cited_by") == ["acme/outlook:note/summary"], claim
        assert records["acme/outlook:note/summary"].get("cited_by") is None

    def test_what_the_index_says_cites_a_claim_is_what_the_audit_says(self, told):
        linked = {one["id"] for one in told["impact"] if one["via"] == "cb_link"}
        assert linked == set(told["records"]["acme/rates:claim/now"]["cited_by"])


class TestASphinxOrMkDocsCatalog:
    def test_a_pipelines_page_lists_its_claims_and_tables_with_what_else_it_holds(self, told):
        """No page of a Sphinx catalog led to a claim's or a table's: "What its newest snapshot holds" left them out."""
        from chartbook.writers.sphinx import SphinxWriter

        writer = SphinxWriter(told["index"], theme="catalog")
        for pipeline, held in (("acme/rates", ["dataframes/acme--rates/daily", "claims/acme--rates/now"]), ("acme/model", ["tables/acme--model/forecast", "models/acme--model/forecaster"])):
            said = writer.pipeline_page(pipeline).partition("What its newest snapshot holds:")[2]
            for page in held:
                assert f'href="../{page}.html"' in said, page

    def test_a_models_versions_have_the_one_that_its_page_shows(self, told):
        """The first snapshot to hold it was made after its index: the list had only the versions before, or was not there."""
        from chartbook.writers.sphinx import SphinxWriter

        page = SphinxWriter(told["index"], theme="catalog").model_page("acme/model:model/forecaster")
        version = told["records"]["acme/model:model/forecaster"]["content_hash"].partition(":")[2][:12]
        assert f"| `{version}` (this page) |" in page.partition("## Versions")[2] and told["commits"]["acme/model"][0] in page
