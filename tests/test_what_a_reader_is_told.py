"""What a person who only reads is told of a number: which data it was made from, whether that moved since, and who cites it.

Four pipelines with a history, whose facts are written out in this file, are built into one catalog. ``acme/rates``
and ``acme/prices`` each have an older snapshot and a newer one with other numbers. ``acme/model`` has a model trained
on the older ones, which it still pins. ``acme/outlook`` has a note that cites a claim of each, and pins the older
prices. Here the index is compared with what was written; tests/test_what_a_reader_sees_in_a_browser.py opens the pages.
"""

from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path

import pytest

from tests.test_claims_lock import _commit, _git
from tests.three_pipelines import _text, cli, snapshot

RATES = """[project]
id = "acme/rates"
name = "Rates"
maintainer = "Rosa Lindqvist"
[dataframes.daily]
name = "Yields, Daily"
path = "daily.csv"
date_col = "day"
sources = ["Federal Reserve Board, H.15"]
providers = ["FRED"]
provider_links = ["https://fred.stlouisfed.org/series/DGS10"]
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
sources = ["Bureau of Labor Statistics"]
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
metrics_path = "scores.json"
depends_on = ["rates:dataframe/daily", "acme/prices:dataframe/cpi"]
[charts.path]
name = "Where the yield goes"
path = "path.png"
depends_on = ["model/forecaster", "rates:dataframe/daily"]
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

#: What a reader types, and an asset it is on the page of
SEARCHES = [("DGS10", "acme/rates:dataframe/daily"), ("H.15", "acme/rates:dataframe/daily"), ("Lindqvist", "acme/rates:claim/now"), ("3_months", "acme/model:table/forecast")]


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
        "model": {"chartbook.toml": MODEL, "model.json": '{"slope": 0.9}\n', "scores.json": '{"rmse": 0.31, "kind": "autoregression"}\n',
                  "path.png": "a picture", "forecast.csv": "horizon,mid\n3_months,1.9\n"},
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
    _text(root / "outlook" / "summary.md", NOTE + "\nNothing else moved.\n")
    taken("outlook", "A line more")
    return commits


def _facts(root: Path, records: list) -> dict:
    """What is true of each asset, asked of the store as a script would, of its files and of git: no word of it is from an index."""
    from chartbook import claims, data, models, tables

    by_id = {r["id"]: r for r in records}
    facts: dict = {}
    for r in records:
        if r["kind"] not in ("Dataframe", "Claim", "Table", "Model"):
            continue
        folder = root / r["pipeline"].partition("/")[2]
        file = (r.get("location") or {}).get("path") or r["id"]
        said = [_git(folder, "log", "-1", "--format=%h", "--abbrev=7", "--", file if (folder / file).is_file() else "chartbook.toml").strip()]
        if r["kind"] == "Dataframe":
            frame = data.load(r["id"]).collect()
            said += [f"{len(frame):,}", *frame.columns, str(frame[frame.columns[0]].max())[:10], *(r.get("sources") or ["nothing says its source"])]
        elif r["kind"] == "Claim":
            for key, value in claims.load(r["id"]).items.items():
                said += [key, str(getattr(value, "value", value)), str(getattr(value, "unit", None) or "")]
        elif r["kind"] == "Table":
            said += [cell for line in (folder / file).read_text(encoding="utf-8").splitlines() for cell in line.split(",")]
            assert tables.load(r["id"]) is not None
        else:
            said += [hashlib.sha256(Path(models.path(r["id"])).read_bytes()).hexdigest()[:12], "0.31", "autoregression"]
        # What it is made from, and what is made from it or cites it: by its name or its ID, as the page has it
        said += [(by_id[one]["name"], one) for one in r.get("inputs") or []]
        said += [(other["name"], other["id"]) for other in records if r["id"] in (other.get("inputs") or ()) or r["id"] in (other.get("links_out") or ())]
        facts[r["id"]] = [one for one in said if one]
    return facts


@pytest.fixture(scope="module")
def told(tmp_path_factory, shell_in_a_modules_processes):
    """The records of the catalog's index by ID, each pipeline's commits, and what the audit says rests on a claim."""
    from chartbook.index import build_index
    from chartbook.manifest import load_manifest
    from tests.fixtures import kept_out_of_home, site_look

    root = tmp_path_factory.mktemp("told").resolve()
    with kept_out_of_home(root / "home"):
        commits = history(root)
        cited = cli("audit", "--impact", "claim/now", "--json", folder=root / "rates")
        assert cited.exit_code == 0, cited.output
        index = build_index(load_manifest(Path.home() / ".chartbook"))
        own = build_index(load_manifest(root / "model"))
        searches = {
            (where, typed): [one["id"] for one in json.loads(cli("search", typed, "--json", folder=folder).stdout)["result"]["results"]]
            for typed, _ in SEARCHES for where, folder in (("the catalog", root), ("the project", root / "rates"), ("another project", root / "model"))
        }
        # And with the catalog's site built, whose files the command reads its words from then
        for writer in ("react", "mkdocs"):
            with site_look(writer=writer):
                assert cli("catalog", "build", "-f", folder=root).exit_code == 0
            searches |= {
                (f"a built {writer} catalog", typed): [one["id"] for one in json.loads(cli("search", typed, "--json", folder=root).stdout)["result"]["results"]]
                for typed, _ in SEARCHES
            }
        records = index["records"]
        yield {"facts": _facts(root, records), "own": own, "searches": searches, "index": index, "records": {r["id"]: r for r in records}, "commits": commits, "impact": json.loads(cited.stdout)["result"]["assets"]}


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

    @pytest.mark.parametrize("kind", ["Sphinx", "MkDocs"])
    def test_its_menu_leads_to_the_claims_and_the_tables(self, told, kind):
        """The menu had charts, dataframes, models and files: a claim was reached from its pipeline's page alone."""
        writer = _writer(kind, told["index"])
        for page, asset, menu in (("cb/claims.md", "now", "claims"), ("cb/tables.md", "forecast", "tables")):
            assert page in writer.catalog_page_paths()
            assert asset in writer.catalog_page(page)
            assert menu in writer.catalog_page("index.md")
        none = _writer(kind, {**told["index"], "records": [r for r in told["index"]["records"] if r["kind"] not in ("Claim", "Table")]})
        assert not {"cb/claims.md", "cb/tables.md"} & set(none.catalog_page_paths())

    def test_the_cards_of_a_sphinx_catalog_are_one_column_on_a_phone(self, told):
        """Three columns whatever the width broke each word in the middle: "Datafra mes"."""
        assert "{grid} 1 2 3" in _writer("Sphinx", told["index"]).catalog_page("index.md")

    @pytest.mark.parametrize("kind", ["Sphinx", "MkDocs"])
    def test_a_models_score_that_is_a_word_is_on_its_page(self, told, kind):
        """The React page showed it, and these left it out without a word."""
        page = html.unescape(_writer(kind, told["index"]).page(told["records"]["acme/model:model/forecaster"]))
        assert "| kind | autoregression |" in page and "| rmse | 0.31 |" in page

    @pytest.mark.parametrize("kind", ["Sphinx", "MkDocs"])
    def test_a_note_that_changed_is_linked_in_the_snapshots_own_site(self, told, kind):
        """Such a catalog has no page of a note: the link led to a file that is not there."""
        writer = _writer(kind, told["index"])
        for page, up in ((writer.catalog_page("cb/versions.md"), "../"), (writer.pipeline_page("acme/outlook"), "../../")):
            assert f'<a href="{up}versions/acme--outlook/{told["commits"]["acme/outlook"][-1]}-' in page.partition("Changed: ")[2].partition("The summary</a>")[0]

    @pytest.mark.parametrize("kind", ["Sphinx", "MkDocs"])
    def test_a_snapshot_names_what_it_changed(self, told, kind):
        writer = _writer(kind, told["index"])
        for page in (writer.catalog_page("cb/versions.md"), writer.pipeline_page("acme/rates")):
            line = next(line for line in html.unescape(page).splitlines() if "Changed: " in line and "Yields, Daily" in line)
            assert 'daily.html">Yields, Daily</a>' in line and 'now.html">The yield now</a> (claim values changed)' in line


def _writer(kind, index):
    from chartbook.writers.mkdocs import MkDocsWriter
    from chartbook.writers.sphinx import SphinxWriter

    return {"Sphinx": SphinxWriter, "MkDocs": MkDocsWriter}[kind](index, theme="catalog")


class TestEveryFactOfThePagesIsInTheStore:
    """A page may be drawn without a fault and be wrong. Each fact is read from the store, and looked for on each kind of page."""

    @pytest.mark.parametrize("kind", ["Sphinx", "MkDocs", "React"])
    def test_a_catalogs_page_has_them(self, told, kind, tmp_path):
        if kind == "React":
            from chartbook.writers.react import ReactWriter

            ReactWriter(told["index"], docs_src_dir=tmp_path / "src", theme="catalog").write(tmp_path / "site")
            site = (tmp_path / "site" / "site.js").read_text(encoding="utf-8")
            shown = json.loads(site[site.index("{"):].rstrip().removesuffix(";"))["records"]
            # What is made from an asset is found by the page, among the others' inputs (tests/test_what_a_reader_sees_in_a_browser.py looks at it)
            pages = {r["id"]: json.dumps([r, [o["id"] for o in shown if r["id"] in (o.get("inputs") or ())]], ensure_ascii=False) for r in shown}
        else:
            writer = _writer(kind, told["index"])
            pages = {asset: html.unescape(writer.page(told["records"][asset])) for asset in told["facts"]}
        missing = {asset: gone for asset, facts in told["facts"].items() if (gone := [one for one in facts if not any(w in pages[asset] for w in ((one,) if isinstance(one, str) else one))])}
        assert not missing


class TestTheSourcesBehindAChart:
    """A forecast's chart was made from one series and from a model of another, and its "Source:" line named the first."""

    def test_a_catalog_names_those_that_come_in_through_a_model(self, told):
        from chartbook.provenance import drawn_from

        chart = told["records"]["acme/model:chart/path"]
        assert drawn_from(chart, told["records"]) == {"sources": ["Federal Reserve Board, H.15", "Bureau of Labor Statistics"], "pipelines": []}
        for kind in ("Sphinx", "MkDocs"):
            assert "| Sources | Bureau of Labor Statistics, Federal Reserve Board, H.15 |" in html.unescape(_writer(kind, told["index"]).page(chart)), kind

    def test_a_pipelines_own_site_says_whose_data_it_is_where_it_cannot_name_the_source(self, told):
        from chartbook.provenance import drawn_from

        own = {r["id"]: r for r in told["own"]["records"]}
        found = drawn_from(own["acme/model:chart/path"], own)
        assert found == {"sources": [], "pipelines": ["acme/rates", "acme/prices"]}

    def test_each_is_named_once_and_a_circle_ends(self):
        from chartbook.provenance import drawn_from

        def of(name, inputs, sources=()):
            return {"id": f"a/b:{name}", "pipeline": "a/b", "inputs": [f"a/b:{one}" for one in inputs], "sources": list(sources)}

        records = {r["id"]: r for r in (of("chart/c", ["x", "model/m"]), of("model/m", ["y", "table/t"]), of("table/t", ["model/m", "x"]), of("x", [], ["S"]), of("y", ["x"], ["T", "S"]))}
        assert drawn_from(records["a/b:chart/c"], records) == {"sources": ["S", "T"], "pipelines": []}


class TestSearchByTheWordsAReaderHas:
    """Of the words on an asset's page, its maintainer, its source, its series code and a table's rows were found by no search."""

    @pytest.mark.parametrize(("typed", "found"), SEARCHES)
    @pytest.mark.parametrize("where", ["the catalog", "the project", "another project", "a built react catalog", "a built mkdocs catalog"])
    def test_the_command_finds_it(self, told, typed, found, where):
        assert found in told["searches"][where, typed]


@pytest.mark.parametrize(("kind", "fields", "words"), [
    ("Note", {"content_hash": ("a", "b"), "docs": ("x", "y")}, ["write-up changed"]),
    ("Note", {"content_hash": ("a", "b")}, ["write-up changed"]),
    ("File", {"content_hash": ("a", "b")}, ["files changed"]),
    ("Dataframe", {"content_hash": ("a", "b")}, ["data changed"]),
    ("Claim", {"content_hash": ("a", "b"), "body": ("It is [2.07%](cb:claim/x#y).", "It is [1.95%](cb:claim/x#y).")}, ["numbers in its text changed"]),
    ("Claim", {"content_hash": ("a", "b"), "values": ({"y": 1}, {"y": 2})}, ["claim values changed"]),
])
def test_what_a_snapshot_changed_is_said_of_what_the_asset_is(kind, fields, words):
    """A note and a PDF had "data changed", and a claim whose own values stood, "claim values changed"."""
    from chartbook.indexdiff import Change

    assert Change(kind, f"acme/x:{kind}", fields).words == words
