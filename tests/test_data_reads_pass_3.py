"""Data-read bugs found by the third overnight pass (2026-12-05).

- A reference read from no pipeline ignored the catalog's
  ``[pipelines."ID"]`` note of which repository an ID means, and told the
  user to fix a ``[dependencies]`` entry there is none of.
- The catalog form said "Run `chartbook snapshot`" for two repositories
  claiming one ID, which no snapshot fixes.
- A newest snapshot record that cannot be read (half synced) let an older
  snapshot be read as the newest, with nothing said.
- Two ``duckdb:///:memory:`` sources shared one connection.
- A literal brace in ``data.sql`` gave an error that never said to double it.
- A dataframe name with a trailing space was refused in the keyword form.
"""

import polars as pl
import pytest
import tomli
import tomli_w

from chartbook import data, snapshot
from chartbook.store import FolderStore
from tests.test_model_versions import _git
from tests.test_several_stores import configure, pipeline


def _two_repositories(tmp_path, monkeypatch):
    first = pipeline(tmp_path / "first")
    second = pipeline(tmp_path / "second")
    _git(second, "commit", "--amend", "--quiet", "-m", "Unrelated repository")
    for folder, number in ((first, 1), (second, 2)):
        path = next((folder / "_data").rglob("*.parquet"))
        pl.DataFrame({"chosen": [number]}).write_parquet(path)
        _git(folder, "add", "-A")
        _git(folder, "commit", "--quiet", "-m", "Data")
    store = FolderStore(tmp_path / "store")
    snapshot.make(first, store)
    snapshot.make(second, store)
    path = configure(tmp_path, monkeypatch, {"one": {"url": str(store.root)}})
    monkeypatch.setenv("CHARTBOOK_STORE", str(store.root))
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    monkeypatch.chdir(nowhere)
    first_commit = _git(first, "rev-list", "--max-parents=0", "HEAD").strip()
    return path, first_commit


def test_a_reference_from_no_pipeline_reads_the_catalog_note(tmp_path, monkeypatch):
    path, first_commit = _two_repositories(tmp_path, monkeypatch)
    with pytest.raises(Exception) as said:
        data.load("acme/upstream:dataframe_0")
    assert '[pipelines."acme/upstream"] of the catalog' in str(said.value)
    assert "[dependencies]" not in str(said.value) and "commit = " not in str(said.value).split("first_commit")[-1]
    doc = tomli.loads(path.read_text())
    doc["pipelines"] = {"acme/upstream": {"first_commit": first_commit}}
    path.write_text(tomli_w.dumps(doc))
    assert data.load("acme/upstream:dataframe_0").collect()["chosen"].to_list() == [1]


def test_the_catalog_form_does_not_ask_for_a_snapshot_when_two_repositories_claim_an_id(tmp_path, monkeypatch):
    path, _ = _two_repositories(tmp_path, monkeypatch)
    monkeypatch.delenv("CHARTBOOK_STORE")
    with pytest.raises(Exception) as said:
        data.load(pipeline="acme/upstream", dataframe="dataframe_0", catalog_path=path)
    assert "repositories claim the ID" in str(said.value)
    assert "Run `chartbook snapshot`" not in str(said.value) and "[dependencies]" not in str(said.value)


def test_an_unreadable_newest_record_is_not_passed_over(tmp_path, monkeypatch):
    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    snapshot.make(folder, store, made_at="2026-01-01T00:00:00.000000Z")
    pl.DataFrame({"chosen": [42]}).write_parquet(next((folder / "_data").rglob("*.parquet")))
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "Newer data")
    newest = snapshot.make(folder, store, made_at="2026-02-01T00:00:00.000000Z").snapshot
    configure(tmp_path, monkeypatch, {"one": {"url": str(store.root)}})
    monkeypatch.setenv("CHARTBOOK_STORE", str(store.root))
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    monkeypatch.chdir(nowhere)
    assert data.load("acme/upstream:dataframe_0").collect()["chosen"].to_list() == [42]
    record = newest.path
    record.chmod(0o644)
    record.write_bytes(record.read_bytes()[:100])
    with pytest.raises(Exception, match="cannot be read .*If a sync is still bringing it"):
        data.load("acme/upstream:dataframe_0")


def test_two_memory_sources_are_two_connections(tmp_path, monkeypatch):
    from chartbook.backends import open_backend

    a = open_backend("duckdb", "duckdb:///:memory:", "a")
    b = open_backend("duckdb", "duckdb:///:memory:", "b")
    assert a.connect() is not b.connect()
    assert a.connect() is open_backend("duckdb", "duckdb:///:memory:", "a").connect()
    assert a.engine() != b.engine()


def test_a_literal_brace_in_sql_is_said_to_be_doubled():
    with pytest.raises(ValueError, match=r"write each brace twice"):
        data.sql("select {'a': 1} as s")


def test_a_trailing_space_in_a_dataframe_name_is_dropped(tmp_path, monkeypatch):
    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    snapshot.make(folder, store)
    configure(tmp_path, monkeypatch, {"one": {"url": str(store.root)}})
    path = tmp_path / "home" / "catalog.toml"
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    monkeypatch.chdir(nowhere)
    assert data.load(pipeline="acme/upstream", dataframe="dataframe_0 ", catalog_path=path) is not None


def test_a_stale_catalog_note_does_not_stop_a_read_that_needs_none(tmp_path, monkeypatch):
    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    snapshot.make(folder, store)
    path = configure(tmp_path, monkeypatch, {"one": {"url": str(store.root)}})
    doc = tomli.loads(path.read_text())
    doc["pipelines"] = {"acme/upstream": {"repository": "https://github.com/acme/moved-away"}}
    path.write_text(tomli_w.dumps(doc))
    monkeypatch.setenv("CHARTBOOK_STORE", str(store.root))
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    monkeypatch.chdir(nowhere)
    assert data.load("acme/upstream:dataframe_0") is not None


def test_a_record_of_a_later_version_says_so(tmp_path, monkeypatch):
    import json

    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    snapshot.make(folder, store, made_at="2026-01-01T00:00:00.000000Z")
    pl.DataFrame({"chosen": [42]}).write_parquet(next((folder / "_data").rglob("*.parquet")))
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "Newer data")
    newest = snapshot.make(folder, store, made_at="2026-02-01T00:00:00.000000Z").snapshot
    configure(tmp_path, monkeypatch, {"one": {"url": str(store.root)}})
    monkeypatch.setenv("CHARTBOOK_STORE", str(store.root))
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    monkeypatch.chdir(nowhere)
    record = newest.path
    record.chmod(0o644)
    document = json.loads(record.read_text(encoding="utf-8"))
    document["schema"] = "chartbook/snapshot/v99"
    record.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(Exception) as said:
        data.load("acme/upstream:dataframe_0")
    first, _, typed = str(said.value).partition("\n")
    assert "was written by a later ChartBook than this one" in first and first.endswith("An older one is not read in its place."), first
    assert typed.startswith("Upgrade: ") and typed.count("\n") == 0 and not typed.endswith((")", ".")), typed
