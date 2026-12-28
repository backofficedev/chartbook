"""A site shows what a pipeline declares and records, and says so where it cannot.

A catalog is laid out from a store, so it runs less than a pipeline's own site does: a chart that it
does not show has words, or its picture, in its place. A value cited from a pinned snapshot is said to
be of that snapshot. And the fields of ``chartbook.toml`` that the docs call shown are on a page.
"""

import json
from pathlib import Path

import polars as pl
import pytest
import tomli_w

from chartbook import index, indexdiff, lock, reviews, snapshot
from chartbook.manifest import load_manifest
from chartbook.store import FolderStore
from chartbook.writers.react import MAX_FILES_LISTED, ReactWriter, _typed
from chartbook.writers.stored import inert_markdown
from tests.test_model_versions import _git
from tests.test_several_stores import configure
from tests.test_writer_react import _site, stand_in_shell

_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c636060606000000005000157"
    "a2b1d50000000049454e44ae426082"
)
ALTAIR = '<script src="https://cdn.jsdelivr.net/npm/vega@5"></script><div id="vis"></div><script>vegaEmbed("#vis", {});</script>'
#: Altair with ``inline=True``: no address, and code made from text as it runs all the same
INLINE = '<script>/* vega */</script><div id="vis"></div><script>vegaEmbed("#vis", {});</script>'
BOKEH = "<script type='text/javascript' src='https://cdn.bokeh.org/bokeh/release/bokeh-3.6.0.min.js'></script><div></div>"
PLAIN = "<html><body><svg width='10' height='10'></svg><script>document.title = 'x';</script></body></html>"


def _commit(folder: Path, message: str) -> None:
    if not (folder / ".git").exists():
        _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", message)


def _write(folder: Path, table: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "README.md").write_text(f"# {table['project']['name']}\n", encoding="utf-8", newline="\n")
    (folder / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")


def _rates(folder: Path) -> Path:
    """A pipeline with a claim, a dataframe and a chart that carry the fields an owner may declare."""
    _write(folder, {
        "project": {"id": "acme/rates", "name": "Rates"},
        "dataframes": {"yields": {
            "path": "./yields.parquet", "date_col": "date", "docs": "| a | b |\n|:-:|--:|\n| 1 | 2 |\n",
            "license": "Public domain", "license_expiration": "2099-12-31", "restrictions": "Cite the Board",
            "excel_path": "./yields.xlsx",
        }},
        "charts": {"curve": {
            "path": "./curve.html", "docs": "The curve.", "publications": ["[Q4 Report](https://example.org/q4)", "A memo"],
            "start_date": "1990-01-01", "seasonal_adjustment": "None", "mnemonic": "CURVE", "series": ["2-year", "10-year"],
        }},
        "claims": {"peak": {"body": "The peak was [8.21%](#peak).", "data_path": "./peak.toml"}},
    })
    pl.DataFrame({"date": ["2025-01-01", "2025-01-02"], "y": [1.0, 2.0]}).write_parquet(folder / "yields.parquet")
    (folder / "yields.xlsx").write_bytes(b"not a real workbook")
    (folder / "curve.html").write_text(PLAIN, encoding="utf-8")
    (folder / "peak.toml").write_text('peak = { value = 8.21, unit = "pct" }\n', encoding="utf-8")
    _commit(folder, "One")
    return folder


def _reader(folder: Path) -> Path:
    """A pipeline that cites and embeds the claim it pins."""
    _write(folder, {
        "project": {"id": "desk/outlook", "name": "Outlook"},
        "dependencies": {"acme/rates": {}},
        "notes": {"report": {"path": "./report.md"}},
    })
    (folder / "report.md").write_text(
        "# Report\n\nIt peaked at [8.21%](cb:acme/rates:claim/peak#peak).\n\n![The claim](cb:acme/rates:claim/peak)\n", encoding="utf-8"
    )
    return folder


def _records(site: Path) -> dict:
    return {r["id"]: r for r in _site(site)["records"]}


@pytest.fixture
def two(tmp_path, monkeypatch):
    """Rates, and Outlook which pins its first snapshot and reviewed the whole of it; then a second of Rates that says 8.44."""
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    stand_in_shell(tmp_path, monkeypatch)
    store = FolderStore(tmp_path / "store")
    catalog = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}}).parent
    rates = _rates(tmp_path.resolve() / "rates")
    first = snapshot.make(rates, store, made_at="2026-01-01T00:00:00Z").snapshot
    outlook = _reader(tmp_path.resolve() / "outlook")
    assert not lock.pin(outlook, store=store).problems
    reviews.add_review(outlook, "acme/rates", extra_fields={"reviewer": "Maya Example", "verdict": "approved"})
    _commit(outlook, "One")
    snapshot.make(outlook, store, made_at="2026-01-02T00:00:00Z")
    (rates / "peak.toml").write_text('peak = { value = 8.44, unit = "pct" }\n', encoding="utf-8")
    _commit(rates, "Two")
    snapshot.make(rates, store, made_at="2026-01-03T00:00:00Z")
    return {"catalog": catalog, "rates": rates, "first": first, "out": tmp_path / "site"}


# --- a value cited from a pinned snapshot ----------------------------------------


def test_a_citation_of_a_pinned_claim_says_which_snapshot_it_is_of(two):
    built = index.build_index(load_manifest(two["catalog"]))
    ReactWriter(built, theme="catalog").write(two["out"])
    note = _records(two["out"])["desk/outlook:note/report"]
    link = note["cb_links"]["cb:acme/rates:claim/peak#peak"]
    commit = two["first"].commit[:7]
    assert link["tooltip"] == f"peak = 8.21 pct, as pinned at {commit} (2026-01-01). The newest snapshot says 8.44 pct"
    assert "href" not in link  # this catalog built no site of that snapshot: the newest page
    # The embed draws what the pinned snapshot says
    embed = note["cb_embeds"]["cb:acme/rates:claim/peak"]
    assert embed["held"]["values"]["peak"]["value"] == 8.21 and embed["pinned"].startswith(commit)
    # What it is made of is the catalog's own, and in no published index
    assert "_pinned" in json.dumps(built)
    assert "_pinned" not in json.dumps(index.published(built)) and "_pinned" not in (two["out"] / "site.js").read_text(encoding="utf-8")


def test_the_link_leads_to_the_pinned_snapshots_own_site_where_there_is_one(two):
    from chartbook.versions import site_path

    built = index.build_index(load_manifest(two["catalog"]))
    claim = next(r for r in built["records"] if r["id"] == "acme/rates:claim/peak")
    name = next(s["name"] for s in claim["snapshots"] if s["commit"] == two["first"].commit)
    page = two["out"] / site_path("acme/rates", name) / "index.html"
    page.parent.mkdir(parents=True)
    page.write_text("", encoding="utf-8")
    ReactWriter(built, theme="catalog").write(two["out"])
    link = _records(two["out"])["desk/outlook:note/report"]["cb_links"]["cb:acme/rates:claim/peak#peak"]
    assert link["href"] == f"{site_path('acme/rates', name)}/index.html#/p/acme--rates/claim/peak?part=peak"


def test_a_review_of_a_whole_dependency_is_on_the_page_of_who_recorded_it(two):
    ReactWriter(index.build_index(load_manifest(two["catalog"])), theme="catalog").write(two["out"])
    records = _records(two["out"])
    (review,) = records["desk/outlook"]["reviews"]
    assert (review["scope"], review["asset"], review["current"]) == ("pipeline", "acme/rates", True)
    assert review["fields"]["reviewer"] == "Maya Example"
    assert not records["acme/rates"].get("reviews")


def test_the_declared_fields_are_in_the_pipelines_site_and_the_catalogs(two, tmp_path):
    ReactWriter(index.build_index(load_manifest(two["catalog"])), theme="catalog").write(two["out"])
    own = tmp_path / "own"
    ReactWriter(index.build_index(load_manifest(two["rates"]))).write(own)
    for records in (_records(two["out"]), _records(own)):
        yields, curve = records["acme/rates:yields"], records["acme/rates:chart/curve"]
        assert (yields["license"], yields["license_expiration"], yields["restrictions"]) == ("Public domain", "2099-12-31", "Cite the Board")
        assert yields["excel_path"].endswith("yields.xlsx")
        assert curve["publications"] == ["[Q4 Report](https://example.org/q4)", "A memo"]
        assert (curve["start_date"], curve["seasonal_adjustment"], curve["mnemonic"]) == ("1990-01-01", "None", "CURVE")
        assert curve["series"] == ["2-year", "10-year"]


def test_what_a_store_says_of_these_fields_is_taken_for_its_type():
    view = _typed({
        "kind": "Dataframe", "license": {"x": 1}, "publications": ["ok", {"x": 1}], "restrictions": 5, "series": {"x": 1},
        "extensions": {".txt": 3, ".x": "many"}, "preview": {"kind": "text", "path": "a", "text": "b"},
    })
    assert not {"license", "restrictions", "series", "preview"} & set(view)
    assert view["publications"] == ["ok"] and view["extensions"] == {".txt": 3}


# --- charts a catalog does not run ------------------------------------------------


def _chart_view(tmp_path, monkeypatch, html: str, *, preview: bool, untrusted: bool) -> tuple:
    """The view of a chart whose file is *html*, as its version's site in a catalog, or its own site, has it."""
    folder = tmp_path.resolve() / "charts"
    entry = {"path": "./c.html", "docs": "A chart."}
    _write(folder, {"project": {"id": "acme/charts", "name": "Charts"}, "charts": {"c": {**entry, **({"preview_path": "./c.png"} if preview else {})}}})
    (folder / "c.html").write_text(html, encoding="utf-8")
    (folder / "c.png").write_bytes(_PNG)
    stand_in_shell(tmp_path, monkeypatch)
    if untrusted:
        from chartbook import config

        monkeypatch.setattr(config, "untrusted_source", lambda: True)
    writer = ReactWriter(index.build_index(load_manifest(folder)))
    writer.write(tmp_path / "site")
    return _records(tmp_path / "site")["acme/charts:chart/c"], writer


@pytest.mark.parametrize("html", [ALTAIR, BOKEH])
def test_a_chart_whose_scripts_a_catalog_does_not_run_is_withheld_with_its_reason(tmp_path, monkeypatch, html):
    view, writer = _chart_view(tmp_path, monkeypatch, html, preview=True, untrusted=True)
    assert view["withheld"] == "scripts" and "file" not in view
    assert view["preview_file"].endswith(".png") and (tmp_path / "site" / view["preview_file"]).is_file()
    # The copy stays among the site's files: a catalog's page of the chart looks for it in this version's site
    (copied,) = writer._not_framed
    assert copied in writer.produced and (tmp_path / "site" / copied).is_file()


def test_a_chart_with_no_such_script_and_the_pipelines_own_site_are_as_they_were(tmp_path, monkeypatch):
    view, _ = _chart_view(tmp_path, monkeypatch, ALTAIR, preview=False, untrusted=False)
    assert "withheld" not in view and view["file"].endswith("c.html")


@pytest.mark.parametrize("html", [PLAIN, INLINE])
def test_a_chart_that_holds_all_it_needs_is_drawn_in_a_catalog(tmp_path, monkeypatch, html):
    """Vega, and Plotly for its WebGL charts, make code from text: the frame lets them."""
    view, _ = _chart_view(tmp_path, monkeypatch, html, preview=False, untrusted=True)
    assert "withheld" not in view and view["file"].endswith("c.html")


# --- models, files and tables -----------------------------------------------------


def test_a_model_says_the_hash_it_was_trained_on_and_every_score(two):
    writer = ReactWriter(index.build_index(load_manifest(two["rates"])))
    record = {"pipeline": "acme/rates", "kind": "Model", "location": {}}
    view = {"trained_with": {"yields": "sha256:ab", "acme/other:gdp": "sha256:cd"}}
    writer._model(record, view)
    assert view["trained_with"] == {"acme/rates:yields": "sha256:ab", "acme/other:gdp": "sha256:cd"}
    scores = {"rmse": 25.0, "beats": False, "method": "OLS", "bad": float("nan"), "worse": [1]}
    assert _typed({"kind": "Model", "metrics": scores})["metrics"] == {"rmse": 25.0, "beats": False, "method": "OLS", "bad": "NaN"}


def test_a_files_asset_says_its_kinds_and_lists_its_first_files(tmp_path, monkeypatch):
    folder = tmp_path.resolve() / "raw"
    _write(folder, {"project": {"id": "acme/raw", "name": "Raw"}, "files": {"notes": {"path": "./data", "docs": "Text."}}})
    for i in range(MAX_FILES_LISTED + 5):
        (folder / "data" / f"year={2000 + i}").mkdir(parents=True)
        (folder / "data" / f"year={2000 + i}" / "x.txt").write_text("words\n", encoding="utf-8")
    stand_in_shell(tmp_path, monkeypatch)
    ReactWriter(index.build_index(load_manifest(folder))).write(tmp_path / "site")
    view = _records(tmp_path / "site")["acme/raw:file/notes"]
    assert view["extensions"] == {".txt": MAX_FILES_LISTED + 5} and view["file_count"] == MAX_FILES_LISTED + 5
    assert len(view["files"]) == MAX_FILES_LISTED and view["files"][0]["partitions"] == {"year": "2000"}
    assert view["preview"]["text"].startswith("words")


def test_a_stored_tables_columns_keep_their_alignment():
    shown = inert_markdown("| a | b | c | d |\n|:--|:-:|--:|---|\n| 1 | 2 | 3 | 4 |\n")
    assert "|:---|:---:|---:|---|" in shown


def test_a_table_whose_data_changed_is_not_said_to_be_declared_differently():
    tex = ("\\begin{tabular}{r}1\\end{tabular}", "\\begin{tabular}{r}2\\end{tabular}")
    words = indexdiff.Change("Table", "t", {"tex": tex, "content_hash": ("sha256:a", "sha256:b")}).words
    assert words and not any("declared differently" in w for w in words)
    assert indexdiff.Change("Table", "t", {"tex": tex}).words == ["rendered differently"]
