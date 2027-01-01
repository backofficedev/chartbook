"""A catalog's inputs survive removal of every working repository."""
import json
import pytest

from chartbook import index, snapshot
from chartbook.manifest import load_manifest
from chartbook.store import FolderStore
from tests.test_several_stores import configure, pipeline


def test_catalog_discovers_stored_pipelines_and_ignores_working_folders(tmp_path, monkeypatch):
    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    snapshot.make(folder, store)
    path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
    from tests.fixtures import remove_tree
    remove_tree(folder)
    manifest = load_manifest(path.parent)
    assert manifest["pipelines"] == {}
    assert manifest["store_pipelines"] == ["acme/upstream"]
    built = index.build_index(manifest)
    record = next(r for r in built["records"] if r["kind"] == "Pipeline")
    assert record["snapshots"][0]["store"] == "mine"
    assert record["assets"]


def test_catalog_site_builds_from_stores(tmp_path, monkeypatch):
    from click.testing import CliRunner
    from chartbook.cli import main
    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    snapshot.make(folder, store)
    path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
    from tests.fixtures import remove_tree
    remove_tree(folder)
    result = CliRunner().invoke(main, ["catalog", "build", "-f", "--clean"])
    assert result.exit_code == 0, result.output
    assert "Building the pages of 1 snapshot" in result.output
    assert "1/1 acme/upstream at" in result.output
    docs = path.parent / "docs"
    assert (docs / "index.html").is_file()
    assert (docs / "cb" / "versions.html").is_file()
    # A stored chart is listed on the Charts page, and its hub shows the chart from its newest version
    hub = "acme--upstream.chart_0_0.html"
    assert f"charts/{hub}" in (docs / "cb" / "charts.html").read_text(encoding="utf-8")
    import re
    page = docs / "cb" / "charts" / hub
    (src,) = re.findall(r'<iframe src="([^"]+)"', page.read_text(encoding="utf-8"))
    assert "/_static/acme--upstream/chart_0_0.html" in src
    assert (page.parent / src).resolve().is_file()
    again = CliRunner().invoke(main, ["catalog", "build", "-f"])
    assert again.exit_code == 0, again.output
    assert "Building the pages" not in again.output


from tests.test_tables_across_pipelines import work as table_pipeline


def test_tables_and_queries_render_from_parquet_without_database(table_pipeline, tmp_path, monkeypatch):
    from click.testing import CliRunner
    from chartbook.cli import main
    from chartbook.store import default_store
    from tests.fixtures import remove_tree
    rates, _ = table_pipeline
    taken = snapshot.make(rates).snapshot
    stored = snapshot._stored_records(taken, default_store())
    remove_tree(rates)
    laid = snapshot.materialize(taken, tmp_path / "laid")
    manifest = load_manifest(laid.folder)
    assert manifest["dataframes"]["curve"]["path"] == "_chartbook/tables/curve.parquet"
    assert (laid.folder / "_chartbook/tables/slopes.parquet").is_file()
    result = CliRunner().invoke(main, ["docs", "build", str(laid.folder / "docs"), "--project-dir", str(laid.folder), "-f"])
    assert result.exit_code == 0, result.output
    built = json.loads((laid.folder / "docs/index.json").read_text())
    curve = next(r for r in built["records"] if r["id"] == "acme/rates:curve")
    assert curve["columns"] and curve["row_count"] == 2
    prior = next(r for r in stored if r["id"] == curve["id"])
    if prior.get("location", {}).get("modified_at"):
        assert curve["location"]["modified_at"] == prior["location"]["modified_at"]


def test_store_catalog_records_match_published_schemas(tmp_path, monkeypatch):
    import jsonschema
    from pathlib import Path
    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    snapshot.make(folder, store)
    path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
    built = index.published(index.build_index(load_manifest(path.parent)))
    schemas = Path(__file__).parents[1] / "src/chartbook/schemas/chartbook"
    jsonschema.validate(built, json.loads((schemas / "index/v1.json").read_text()))
    for record in built["records"]:
        jsonschema.validate(record, json.loads((schemas / "v1" / (record["kind"] + ".json")).read_text()))
    assert built["records"][0]["pipelines"] == ["acme/upstream"]
    assert "url" not in built["stores"][0]


@pytest.mark.parametrize("has_index", [True, False], ids=["with_an_index", "without"])
def test_the_records_of_every_kind_in_a_catalog_match_their_schemas(computer, has_index):
    """A claim, a note and a notebook of a catalog are in the store alone, and their schemas knew them in a folder."""
    import jsonschema

    if not has_index:
        newest = list(computer.team.glob("increments/*/*/_chartbook/index.json"))
        assert newest
        for kept in newest:
            kept.chmod(0o644)  # a store's file may not be written to, and Windows then removes none
            kept.unlink()
    records = index.build_index(load_manifest(computer.user / ".chartbook"))["records"]
    assert {"Claim", "Note", "Notebook", "Table", "Chart", "Model", "File", "Dataframe"} <= {one["kind"] for one in records}
    wrong = []
    for record in records:
        for error in jsonschema.Draft202012Validator(json.loads(index.schema_path(record["kind"]).read_text(encoding="utf-8"))).iter_errors(json.loads(json.dumps(record))):
            wrong.append(f"{record['id']}: {error.message[:200]}")
    assert not wrong, "\n".join(wrong)


def test_catalog_reads_no_working_members_and_needs_no_member_trust(tmp_path, monkeypatch):
    from click.testing import CliRunner
    from chartbook.cli import main
    from chartbook import config
    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    snapshot.make(folder, store)
    path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
    monkeypatch.delenv("CHARTBOOK_TRUST", raising=False)
    result = CliRunner().invoke(main, ["catalog", "build", "-f"])
    assert result.exit_code == 0, result.output
    assert "Trust" not in result.output and config.read_trust() == []
    for words, hint in ((["run"], "stored snapshots"), (["run", "--check"], "Diagnostics")):
        result = CliRunner().invoke(main, [*words, "--project-dir", str(path.parent)])
        assert result.exit_code != 0
        assert hint in result.output
    assert config.read_trust() == []


def test_run_and_plan_refuse_catalogs(tmp_path):
    import pytest
    from chartbook import run
    (tmp_path / "catalog.toml").write_text('[project]\nname="Catalog"\n[stores.mine]\nurl="store"\n')
    for action in (run.plan, run.run):
        with pytest.raises(run.RunError, match="A catalog lists stored snapshots"):
            action(tmp_path)


def test_repository_note_selects_the_catalog_read_as_well_as_the_hub(tmp_path, monkeypatch):
    import pytest
    import polars as pl
    import tomli
    import tomli_w
    from chartbook import data
    from tests.test_model_versions import _git
    first = pipeline(tmp_path / "first")
    second = pipeline(tmp_path / "second")
    _git(second, "commit", "--amend", "--quiet", "-m", "Unrelated repository")
    for folder, owner, number in ((first, "one", 1), (second, "two", 2)):
        _git(folder, "remote", "add", "origin", f"https://github.com/{owner}/upstream")
        path = next((folder / "_data").rglob("*.parquet"))
        pl.DataFrame({"chosen": [number]}).write_parquet(path)
        _git(folder, "add", "-A")
        _git(folder, "commit", "--quiet", "-m", "Data")
    a, b = FolderStore(tmp_path / "a"), FolderStore(tmp_path / "b")
    snapshot.make(first, a)
    snapshot.make(second, b)
    path = configure(tmp_path, monkeypatch, {"one": {"url": str(a)}, "two": {"url": str(b)}})
    with pytest.raises(ValueError, match="2 projects have this ID"):
        index.build_index(load_manifest(path.parent))
    doc = tomli.loads(path.read_text())
    doc["pipelines"] = {"acme/upstream": {"repository": "https://github.com/one/upstream"}}
    path.write_text(tomli_w.dumps(doc))
    monkeypatch.chdir(path.parent)
    assert data.load(dataframe="dataframe_0", pipeline="acme/upstream", catalog_path=path).collect()["chosen"].to_list() == [1]
    built = index.build_index(load_manifest(path.parent))
    own = next(r for r in built["records"] if r["id"] == "acme/upstream")
    assert len(own["snapshots"]) == 1
    assert own["snapshots"][0]["store"] == "one"


@pytest.mark.parametrize("note", [{"path": "../work"}, {"members": ["*"]}, {"disabled": "yes"}, "../work", 5])
def test_catalog_notes_cannot_register_working_folders(tmp_path, note):
    import tomli_w
    (tmp_path / "catalog.toml").write_text(tomli_w.dumps({"pipelines": {"acme/upstream": note}}))
    with pytest.raises(ValueError, match="takes only|boolean") as raised:
        load_manifest(tmp_path)
    # It is a catalog.toml already, which `chartbook catalog migrate` refuses: the message names the file, not that
    assert "catalog migrate" not in str(raised.value)
    assert str(tmp_path / "catalog.toml") in str(raised.value) or "boolean" in str(raised.value)


def test_a_catalog_toml_note_with_an_unknown_key_names_it(tmp_path):
    (tmp_path / "catalog.toml").write_text('[pipelines."acme/upstream"]\ndisable = true\n')
    with pytest.raises(ValueError) as raised:
        load_manifest(tmp_path)
    assert str(raised.value) == (
        f'{tmp_path / "catalog.toml"}: [pipelines."acme/upstream"] takes only disabled, repository and first_commit, '
        "not disable."
    )


def test_legacy_catalog_requires_explicit_migration(tmp_path):
    (tmp_path / "chartbook.toml").write_text('[project]\ntype="catalog"\n[pipelines]\n')
    with pytest.raises(ValueError, match="chartbook catalog migrate"):
        load_manifest(tmp_path)


def test_pipeline_hub_lists_tags_and_who_pins_each_version(tmp_path, monkeypatch):
    from chartbook.writers.sphinx import SphinxWriter
    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    taken = snapshot.make(folder, store).snapshot
    path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
    built = index.build_index(load_manifest(path.parent))
    own = next(r for r in built["records"] if r["id"] == taken.pipeline)
    own["snapshots"][0]["tags"] = ["v1"]
    built["records"].append({"kind": "Pipeline", "id": "acme/downstream", "location": {"kind": "store"}, "dependencies": [{"id": taken.pipeline, "location": {"commit": taken.commit}, "snapshot": taken.made_at}]})
    page = SphinxWriter(built, theme="catalog").pipeline_page(taken.pipeline)
    import html
    shown = html.unescape(page)
    assert "tagged v1" in shown and "pinned by acme/downstream" in shown


@pytest.mark.parametrize("backend", ["sphinx", "mkdocs"])
def test_dataframe_page_keeps_its_history_out_of_its_columns(tmp_path, monkeypatch, backend):
    """The page of a dataframe is the whole page since 0.6.0 (tests/test_catalog_full_pages.py): its columns in
    one section, and in another its history, which lists the snapshots that changed it and counts the rest."""
    import html
    import re
    from chartbook.writers.sphinx import SphinxWriter
    from chartbook.writers.mkdocs import MkDocsWriter

    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    snapshot.make(folder, store, made_at="2026-01-01T00:00:00Z")
    from tests.test_model_versions import _git
    _git(folder, "commit", "--allow-empty", "-m", "New version, same data")
    snapshot.make(folder, store, made_at="2026-01-02T00:00:00Z")
    path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
    built = index.build_index(load_manifest(path.parent))
    record = next(r for r in built["records"] if r["kind"] == "Dataframe")
    writer = (SphinxWriter if backend == "sphinx" else MkDocsWriter)(built, theme="catalog")
    page = html.unescape(writer.page(record))
    sections = dict(re.findall(r"^## ([^\n]+)\n(.*?)(?=^## |\Z)", page, re.M | re.S))
    columns = sections["Columns"]
    history = sections["History"]
    assert "| Column | Type |" in columns
    assert "versions/" not in columns and "Nothing changed" not in page
    assert len(record["snapshots"]) == 2
    for entry in record["snapshots"]:
        assert entry["commit"][:7] in history
    assert history.count('<a href="') == 2
    assert len([line for line in history.splitlines() if line.startswith("- ")]) == 1


def test_chart_hub_front_matter_and_embed(tmp_path, monkeypatch):
    import yaml
    from chartbook.writers.sphinx import SphinxWriter
    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    snapshot.make(folder, store)
    path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
    built = index.build_index(load_manifest(path.parent))
    chart = next(r for r in built["records"] if r["kind"] == "Chart")
    own = next(r for r in built["records"] if r["id"] == chart["pipeline"])
    chart["tags"] = ["Fed: policy", "<b>bold</b>"]

    def front(page):
        return yaml.safe_load(page.split("---", 2)[1]) if page.startswith("---") else None

    # Not built (or gone from the store): listed, but nothing embedded
    page = SphinxWriter(built, theme="catalog").page(chart)
    said = front(page)
    assert said["category"] == "Fed: policy, ‹b›bold‹/b›"
    assert said["tags"] == "Test Source"
    assert "<b>" not in page and "<iframe" not in page
    own["snapshots"][0]["rendered"] = True
    page = SphinxWriter(built, theme="catalog").page(chart)
    assert 'sandbox="allow-scripts"' in page and "/_static/acme--upstream/" in page
    # A chart gone from the newest version is shown but not listed
    chart["current"] = False
    assert front(SphinxWriter(built, theme="catalog").page(chart)) is None
