"""Federation above the unchanged folder and plugin store contracts."""
import json
import os
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, snapshot
from chartbook.cli import main
from chartbook.missing import _quoted
from chartbook.multi_store import Stores
from chartbook.store import FolderStore, ReadOnlyStoreError, StoreUnreachableError
from tests.fixtures import answer, create_pipeline_project
from tests.test_model_versions import _git


def configure(tmp_path, monkeypatch, definitions):
    monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
    path = home / "catalog.toml"
    path.write_text(tomli_w.dumps({"project": {"name": "Catalog"}, "stores": definitions}))
    return path


def pipeline(tmp_path):
    folder = create_pipeline_project(tmp_path / "upstream", pipeline_id="acme/upstream")
    _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "Initial")
    return folder


def test_reads_every_store_and_newest_wins(tmp_path, monkeypatch):
    folder = pipeline(tmp_path)
    a, b = FolderStore(tmp_path / "a"), FolderStore(tmp_path / "b")
    first = snapshot.make(folder, a, made_at="2026-01-01T00:00:00Z").snapshot
    second = snapshot.make(folder, b, made_at="2026-01-02T00:00:00Z").snapshot
    configure(tmp_path, monkeypatch, {"one": {"url": str(a)}, "two": {"url": str(b)}})
    stores = Stores.configured()
    found, errors = snapshot.readable_snapshots(stores)
    assert not errors
    assert [t.made_at for t in found] == [first.made_at, second.made_at]
    assert stores.name_of(second.path) == "two"
    assert stores.has(next(iter(second.hashes())))
    assert all(f.location.exists() for f in stores.files(next(iter(second.hashes()))).files)


def test_override_is_the_only_store(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch, {"real": {"url": str(tmp_path / "real")}})
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "scratch"))
    stores = Stores.configured()
    assert [str(s) for s in stores.in_order()] == [str(tmp_path / "scratch")]


def test_duplicate_locations_and_invalid_options(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch, {"one": {"url": "../same"}, "two": {"url": "../same/."}})
    with pytest.raises(ValueError, match="already listed"):
        Stores.configured()
    configure(tmp_path, monkeypatch, {"one": {"url": "../same", "read_only": "yes"}})
    with pytest.raises(ValueError, match="boolean"):
        Stores.configured()


def test_missing_named_store_is_not_created(tmp_path, monkeypatch):
    missing = tmp_path / "missing"
    configure(tmp_path, monkeypatch, {"one": {"url": str(tmp_path / "default")}, "two": {"url": str(missing)}})
    stores = Stores.configured()
    with pytest.warns(UserWarning, match="cannot be reached"):
        assert stores.all_snapshot_files() == []
    with pytest.raises(StoreUnreachableError):
        stores.for_writing("acme/upstream", ["two"])
    assert not missing.exists()


def test_routes_and_fanout_preserve_snapshot(tmp_path, monkeypatch):
    folder = pipeline(tmp_path)
    second = tmp_path / "two"
    second.mkdir()
    configure(tmp_path, monkeypatch, {
        "one": {"url": str(tmp_path / "one"), "pipelines": ["acme/upstream"]},
        "two": {"url": str(second), "pipelines": ["acme/upstream"]},
    })
    report = snapshot.make(folder)
    assert report.stores == ["one", "two"]
    stores = Stores.configured()
    assert len(snapshot.readable_snapshots(stores)[0]) == 1
    assert len(FolderStore(second).all_snapshot_files()) == 1


def test_read_only_routing_fails_before_any_write(tmp_path, monkeypatch):
    folder = pipeline(tmp_path)
    first = tmp_path / "one"
    configure(tmp_path, monkeypatch, {
        "one": {"url": str(first), "pipelines": ["acme/upstream"]},
        "two": {"url": str(tmp_path / "two"), "read_only": True, "pipelines": ["acme/upstream"]},
    })
    with pytest.raises(ReadOnlyStoreError):
        snapshot.make(folder)
    assert not first.exists()


def test_catalog_migration_retains_backup_and_reports_unsnapshotted(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
    original = '[project]\ntype="catalog"\nname="Mine"\n[pipelines."acme/upstream"]\npath="../upstream"\n'
    (home / "chartbook.toml").write_text(original)
    result = CliRunner().invoke(main, ["catalog", "migrate"])
    assert result.exit_code == 0, result.output
    assert "has no snapshot" in result.output
    assert (home / "chartbook.toml.pre-0.4.bak").read_text() == original
    assert (home / "catalog.toml").exists()
    assert not (home / "chartbook.toml").exists()


def test_move_copies_verifies_and_routes_before_source_disappears(tmp_path, monkeypatch):
    from chartbook.transfer import move
    folder = pipeline(tmp_path)
    source = FolderStore(tmp_path / "one")
    taken = snapshot.make(folder, source).snapshot
    destination = tmp_path / "two"
    destination.mkdir()
    path = configure(tmp_path, monkeypatch, {"one": {"url": str(source)}, "two": {"url": str(destination)}})
    stores = Stores.configured()
    count, size, _ = move("acme/upstream", stores, "two", dry_run=True)
    assert count == 1 and size > 0 and taken.path.exists()
    count, *_ = move("acme/upstream", stores, "two")
    assert count == 1
    assert not source.all_snapshot_files()
    target = FolderStore(destination)
    assert len(target.all_snapshot_files()) == 1
    assert not target.verify(taken.hashes())
    assert "acme/upstream" in Stores.configured().named("two").pipelines


def _files_under(folder):
    return sorted(p.relative_to(folder).as_posix() for p in Path(folder).rglob("*") if p.is_file())


def test_move_leaves_no_files_of_the_pipeline_in_its_source(tmp_path):
    import os
    from chartbook.multi_store import NamedStore
    from chartbook.store import pipeline_folder
    from chartbook.transfer import move
    folder = pipeline(tmp_path)
    other = create_pipeline_project(tmp_path / "other", pipeline_id="acme/other")
    _git(other, "init", "--quiet", "-b", "main")
    _git(other, "add", "-A")
    _git(other, "commit", "--quiet", "-m", "Initial")
    (tmp_path / "two").mkdir()
    source, target = FolderStore(tmp_path / "one"), FolderStore(tmp_path / "two")
    # Two snapshots, each with every file of it in its own folder
    first = snapshot.make(folder, source, made_at="2026-01-01T00:00:00Z").snapshot
    (folder / "README.md").write_text("Changed\n")
    _git(folder, "commit", "--quiet", "-am", "Change the README")
    second = snapshot.make(folder, source, made_at="2026-01-02T00:00:00Z").snapshot
    assert first.commit != second.commit
    kept = snapshot.make(other, source).snapshot
    # A sync service's copy beside another pipeline's files, an hour old: only gc removes it
    stray = Path(kept.path).parent.parent / "README (1).md"
    stray.write_text("copy")
    os.utime(stray, (0, 0))
    before = _files_under(source.root / "snapshots" / pipeline_folder("acme/other"))
    stores = Stores([NamedStore("one", str(source), source), NamedStore("two", str(target), target)])
    count, *_ = move("acme/upstream", stores, "two")
    assert count == 2
    assert not _files_under(source.root / "snapshots" / pipeline_folder("acme/upstream"))
    assert _files_under(source.root / "snapshots" / pipeline_folder("acme/other")) == before
    assert not source.verify(kept.hashes())
    assert not target.verify(first.hashes() | second.hashes())


def test_move_that_cannot_remove_files_still_routes_and_says_what_moved(tmp_path, monkeypatch):
    from chartbook.store import StoreError, TidyError
    from chartbook.transfer import move
    folder = pipeline(tmp_path)
    source = FolderStore(tmp_path / "one")
    snapshot.make(folder, source)
    (tmp_path / "two").mkdir()
    configure(tmp_path, monkeypatch, {"one": {"url": str(source)}, "two": {"url": str(tmp_path / "two")}})

    def refuse(self, pipeline, dry_run=False):
        raise TidyError("Cannot remove one/snapshots/acme+upstream/x: Permission denied.", [], [("x", "Permission denied")])

    monkeypatch.setattr(FolderStore, "tidy_pipeline", refuse)
    with pytest.raises(StoreError, match="Moved 1 snapshot.*left behind.*Permission denied"):
        move("acme/upstream", Stores.configured(), "two")
    assert not source.all_snapshot_files()
    assert "acme/upstream" in Stores.configured().named("two").pipelines


def test_move_refuses_one_store_under_two_names(tmp_path):
    import os
    from chartbook.multi_store import NamedStore
    from chartbook.store import StoreError, pipeline_folder
    from chartbook.transfer import move
    folder = pipeline(tmp_path)
    source = FolderStore(tmp_path / "one")
    taken = snapshot.make(folder, source).snapshot
    try:
        os.symlink(tmp_path / "one", tmp_path / "alias")
    except OSError:
        pytest.skip("no symlinks here")
    alias = FolderStore(tmp_path / "alias")
    before = _files_under(source.root / "snapshots" / pipeline_folder("acme/upstream"))
    stores = Stores([NamedStore("one", str(source), source), NamedStore("two", str(alias), alias)])
    with pytest.raises(StoreError, match="one store under two names"):
        move("acme/upstream", stores, "two")
    assert _files_under(source.root / "snapshots" / pipeline_folder("acme/upstream")) == before
    assert not source.verify(taken.hashes())


def test_one_bucket_is_one_store_but_another_endpoint_is_not(tmp_path):
    from types import SimpleNamespace
    from chartbook.stores.s3 import S3Store
    from chartbook.transfer import _same_place
    aws = S3Store("s3://chartbook/data", cache=tmp_path / "a")
    assert _same_place(aws, S3Store("s3://chartbook/data/?region=us-east-1", cache=tmp_path / "b"))
    assert not _same_place(aws, S3Store("s3://chartbook/data?endpoint=https://minio.example.org", cache=tmp_path / "c"))
    assert not _same_place(aws, S3Store("s3://chartbook/other", cache=tmp_path / "d"))
    assert not _same_place(aws, FolderStore(tmp_path / "folder"))
    assert not _same_place(SimpleNamespace(bucket="chartbook"), aws)  # a plugin's store with no prefix


def test_move_whose_source_cannot_be_tidied_still_routes(tmp_path, monkeypatch):
    from chartbook.store import StoreError
    from chartbook.transfer import move
    folder = pipeline(tmp_path)
    source = FolderStore(tmp_path / "one")
    snapshot.make(folder, source)
    (tmp_path / "two").mkdir()
    configure(tmp_path, monkeypatch, {"one": {"url": str(source)}, "two": {"url": str(tmp_path / "two")}})
    stores = Stores.configured()
    # Its tidy is refused, as for a store whose move from 0.2 has not finished (a tmp/ at the top of a store of this
    # layout is refused whole now, before anything is copied: tests/test_migrate_0_5.py)
    real = FolderStore._check_migrated

    def not_finished(self):
        if self.root == source.root:
            raise StoreError(f"The store at {self} has not finished moving.")
        return real(self)

    monkeypatch.setattr(FolderStore, "_check_migrated", not_finished)
    with pytest.raises(StoreError, match="Moved 1 snapshot.*left behind"):
        move("acme/upstream", stores, "two")
    assert "acme/upstream" in Stores.configured().named("two").pipelines
    assert FolderStore(tmp_path / "two").all_snapshot_files()


def test_move_with_keep_leaves_the_source_whole(tmp_path):
    from chartbook.multi_store import NamedStore
    from chartbook.store import pipeline_folder
    from chartbook.transfer import move
    folder = pipeline(tmp_path)
    (tmp_path / "two").mkdir()
    source, target = FolderStore(tmp_path / "one"), FolderStore(tmp_path / "two")
    taken = snapshot.make(folder, source).snapshot
    before = _files_under(source.root / "snapshots" / pipeline_folder("acme/upstream"))
    stores = Stores([NamedStore("one", str(source), source), NamedStore("two", str(target), target)])
    move("acme/upstream", stores, "two", keep=True)
    assert _files_under(source.root / "snapshots" / pipeline_folder("acme/upstream")) == before
    assert not source.verify(taken.hashes())


def test_pin_and_frozen_find_newest_in_second_store(tmp_path, monkeypatch):
    from chartbook import lock
    folder = pipeline(tmp_path)
    first, second = FolderStore(tmp_path / "one"), FolderStore(tmp_path / "two")
    snapshot.make(folder, first, made_at="2026-01-01T00:00:00Z")
    latest = snapshot.make(folder, second, made_at="2026-01-02T00:00:00Z").snapshot
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    (consumer / "chartbook.toml").write_text('[project]\nid="acme/consumer"\n[dependencies]\n"acme/upstream"={}\n')
    configure(tmp_path, monkeypatch, {"one": {"url": str(first)}, "two": {"url": str(second)}})
    report = lock.pin(consumer, clone_missing=False)
    assert not report.problems
    assert report.snapshots["acme/upstream"].made_at == latest.made_at
    assert not lock.verify(consumer, note=True).problems
    assert first.roots() and second.roots()


def test_relative_store_is_relative_to_catalog_not_cwd(tmp_path, monkeypatch):
    path = configure(tmp_path, monkeypatch, {"one": {"url": "../storage"}})
    monkeypatch.chdir(tmp_path.parent)
    assert Stores.configured().default().root == path.parent.parent / "storage"


def test_a_dependency_that_names_a_bucket_as_its_store_is_refused_with_the_line(tmp_path, monkeypatch):
    """A store in a bucket is withdrawn in ChartBook 0.6, for a dependency's own store as for any."""
    from chartbook import lock
    from chartbook.store import StoreNotAvailableError
    configure(tmp_path, monkeypatch, {"mine": {"url": str(tmp_path / "local")}})
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    (consumer / "chartbook.toml").write_text('[project]\nid="acme/consumer"\n[dependencies]\n"acme/upstream"={store="s3://chartbook-public-test/data"}\n')
    with pytest.raises(StoreNotAvailableError, match="is in a bucket, which is not available in ChartBook 0.6"):
        lock.pin(consumer, clone_missing=False)


def test_dependency_store_is_read_only_and_frozen_reads_it(tmp_path, monkeypatch):
    import boto3
    from moto import mock_aws
    from chartbook.stores.s3 import S3Store
    from chartbook import lock
    from chartbook.resolve import resolve
    import tomli
    folder = pipeline(tmp_path)
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="chartbook-public-test")
        # Withdrawn in 0.6 and refused by its URL: made directly here, as the class's own tests make it, until a
        # bucket is brought to this version's layout
        from chartbook import multi_store
        opened = multi_store.store_for_url
        monkeypatch.setattr(multi_store, "store_for_url", lambda url: S3Store(url, client=client) if str(url).startswith("s3://") else opened(url))
        remote = S3Store("s3://chartbook-public-test/data", client=client)
        snapshot.make(folder, remote)
        before = {o["Key"] for o in client.list_objects_v2(Bucket="chartbook-public-test")["Contents"]}
        configure(tmp_path, monkeypatch, {"mine": {"url": str(tmp_path / "local")}})
        consumer = tmp_path / "consumer"
        consumer.mkdir()
        (consumer / "chartbook.toml").write_text('[project]\nid="acme/consumer"\n[dependencies]\n"acme/upstream"={store="s3://chartbook-public-test/data"}\n')
        report = lock.pin(consumer, clone_missing=False)
        assert not report.problems
        assert not lock.verify(consumer, note=True).problems
        name = next(iter(tomli.loads((folder / "chartbook.toml").read_text())["dataframes"]))
        location = resolve(f"acme/upstream:{name}", start_dirs=[consumer])
        assert location.path.is_file()
        after = {o["Key"] for o in client.list_objects_v2(Bucket="chartbook-public-test")["Contents"]}
        assert before == after


def test_anonymous_s3_client_does_not_sign_requests(tmp_path):
    from chartbook.stores.s3 import S3Store
    from botocore import UNSIGNED
    store = S3Store("s3://public-chartbook/data?anonymous=true", cache=tmp_path)
    assert store._client.meta.config.signature_version == UNSIGNED


def test_move_between_folder_and_s3_preserves_files_and_retention_notes(tmp_path):
    import boto3
    from moto import mock_aws
    from chartbook.multi_store import NamedStore
    from chartbook.stores.s3 import S3Store
    from chartbook.transfer import move
    folder = pipeline(tmp_path)
    local = FolderStore(tmp_path / "local")
    taken = snapshot.make(folder, local).snapshot
    lockfile = tmp_path / "consumer/chartbook.lock"
    local.add_root(lockfile, taken.hashes(), [(taken.commit, taken.made_at)], machine="colleague")
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="chartbook-move-test")
        remote = S3Store("s3://chartbook-move-test/data", client=client)
        stores = Stores([NamedStore("local", str(local), local), NamedStore("remote", str(remote), remote)])
        move("acme/upstream", stores, "remote")
        assert not local.all_snapshot_files()
        assert not _files_under(local.root / "snapshots" / "acme+upstream")
        assert remote.all_snapshot_files()
        assert not remote.verify(taken.hashes())
        root = remote.root_of(lockfile, "colleague")
        assert root is not None and set(root.hashes) == taken.hashes()
        move("acme/upstream", stores, "local")
        assert not remote.all_snapshot_files()
        left = client.list_objects_v2(Bucket="chartbook-move-test", Prefix="data/pipelines/acme+upstream/")
        assert not left.get("Contents")
        assert local.all_snapshot_files()
        assert not local.verify(taken.hashes())


def test_migration_keeps_disabled_aliases_under_the_pipeline_identity(tmp_path, monkeypatch):
    import tomli
    from chartbook.catalog_config import migrate
    folder = pipeline(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
    legacy = home / "chartbook.toml"
    legacy.write_text(tomli_w.dumps({"project": {"type": "catalog"}, "pipelines": {"disabled": ["old-alias"], "old-alias": {"path": "../upstream"}}}))
    path, missing = migrate()
    doc = tomli.loads(path.read_text())
    assert doc["pipelines"] == {"acme/upstream": {"disabled": True}}
    assert missing == []
    assert (home / "chartbook.toml.pre-0.4.bak").exists()


def test_maintenance_unknown_selection_is_an_actionable_error(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch, {"mine": {"url": str(tmp_path / "store")}})
    for command in ("verify", "info"):
        result = CliRunner().invoke(main, ["store", command, "--store", "typo"])
        assert result.exit_code != 0
        assert "No store is named 'typo'." in result.output and "You have: mine." in result.output


def test_an_unavailable_remote_does_not_hide_a_second_copy(tmp_path):
    from chartbook.multi_store import NamedStore
    folder = pipeline(tmp_path)
    good = FolderStore(tmp_path / "good")
    taken = snapshot.make(folder, good).snapshot
    class Offline:
        def all_snapshot_files(self):
            raise StoreUnreachableError("Disconnected")
        def has(self, key):
            raise StoreUnreachableError("Disconnected")
    stores = Stores([NamedStore("offline", "plugin://offline", Offline()), NamedStore("good", str(good), good)])
    with pytest.warns(UserWarning, match="offline.*cannot be reached") as messages:
        assert stores.snapshots()[0].commit == taken.commit
        assert all(f.location.exists() for f in stores.files(next(iter(taken.hashes()))).files)
        stores.snapshots()
    assert len(messages) == 1


def test_migration_follows_a_configured_catalog_and_updates_its_path(tmp_path, monkeypatch):
    from chartbook.catalog_config import migrate
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
    custom = tmp_path / "team"
    custom.mkdir()
    old = custom / "chartbook.toml"
    old.write_text('[project]\ntype="catalog"\nname="Team"\n[pipelines]\n')
    config.write_global_settings({"catalog": {"path": str(old)}})
    target, _ = migrate()
    assert target == custom / "catalog.toml"
    assert config.get_default_catalog_path() == target
    assert old.with_suffix(".toml.pre-0.4.bak").exists()


@pytest.mark.parametrize("origin", ["user", "system"])
def test_catalog_migration_explains_how_to_retire_old_store_settings(tmp_path, monkeypatch, origin):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
    monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
    settings = home / "settings.toml" if origin == "user" else tmp_path / "system-settings.toml"
    if origin == "system":
        monkeypatch.setenv("CHARTBOOK_SYSTEM_SETTINGS", str(settings))
    original_settings = tomli_w.dumps({"store": {"url": str(tmp_path / "store")}})
    settings.write_text(original_settings)
    (home / "chartbook.toml").write_text('[project]\ntype="catalog"\n[pipelines]\n')
    result = CliRunner().invoke(main, ["catalog", "migrate"])
    assert result.exit_code == 0, result.output
    assert "Remove the obsolete [store] table" in result.output
    assert str(settings) in result.output
    assert "fallback for other catalogs" in result.output
    assert settings.read_text() == original_settings


def _consumer_of_upstream(tmp_path):
    """``acme/consumer``, built and committed, which depends by ID on ``acme/upstream``."""
    import polars as pl
    folder = create_pipeline_project(tmp_path / "consumer", pipeline_id="acme/consumer")
    # Bytes of its own, not the upstream's: the fixture makes the same files for both
    for file in folder.rglob("*.parquet"):
        pl.read_parquet(file).with_columns(pl.lit("consumer").alias("made_by")).write_parquet(file)
    for file in folder.rglob("*.html"):
        file.write_text(file.read_text(encoding="utf-8") + "<!-- consumer -->\n", encoding="utf-8")
    manifest = folder / "chartbook.toml"
    manifest.write_text(manifest.read_text() + '\n[scripts]\nbuild = "true"\n\n[dependencies]\n"acme/upstream" = {}\n')
    _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "Initial")
    return folder


def _pinned_from_a_read_only_store(tmp_path, monkeypatch):
    """``acme/upstream`` snapshotted into a read-only ``class`` store, and ``acme/consumer`` pinned from it, its lockfile committed; the first store, ``mine``, is where a snapshot goes."""
    from chartbook import lock
    upstream = pipeline(tmp_path)
    shared = FolderStore(tmp_path / "class")
    snapshot.make(upstream, shared)
    consumer = _consumer_of_upstream(tmp_path)
    configure(tmp_path, monkeypatch, {"mine": {"url": str(tmp_path / "mine")}, "class": {"url": str(shared), "read_only": True}})
    assert not lock.pin(consumer, clone_missing=False).problems
    _git(consumer, "add", "-A")
    _git(consumer, "commit", "--quiet", "-m", "Pin")
    return upstream, consumer, shared


def test_snapshot_into_one_store_of_a_pipeline_pinned_from_another(tmp_path, monkeypatch):
    """The pins are read in every store of the catalog; the snapshot is written to its own."""
    from chartbook import lineage
    upstream, consumer, shared = _pinned_from_a_read_only_store(tmp_path, monkeypatch)
    before = _files_under(shared.root)
    report = snapshot.make(consumer)
    assert report.made and report.stores == ["mine"]
    (taken,) = snapshot.readable_snapshots(FolderStore(tmp_path / "mine"))[0]
    assert taken.pipeline == "acme/consumer"
    assert [entry["id"] for entry in taken.inputs] == ["acme/upstream"]
    assert _files_under(shared.root) == before
    # Its lineage, read from the catalog's stores, reaches the snapshot it was pinned from
    found = lineage.walk(consumer)
    assert not found.gaps(), found.gaps()
    assert [(child.pipeline, child.kind) for child in found.root.children] == [("acme/upstream", "snapshot")]


def test_snapshot_deep_into_one_store_of_a_pipeline_pinned_from_another(tmp_path, monkeypatch):
    upstream, consumer, shared = _pinned_from_a_read_only_store(tmp_path, monkeypatch)
    assert snapshot.make(consumer, deep=True).stores == ["mine"]


@pytest.mark.parametrize("command", [["snapshot", "--as-is"], ["run", "--snapshot"]])
def test_the_commands_snapshot_into_one_store_a_pipeline_pinned_from_another(tmp_path, monkeypatch, command):
    upstream, consumer, shared = _pinned_from_a_read_only_store(tmp_path, monkeypatch)
    monkeypatch.chdir(consumer)
    result = CliRunner().invoke(main, command)
    assert result.exit_code == 0, result.output
    assert ", in store mine\n" in result.output
    assert len(FolderStore(tmp_path / "mine").all_snapshot_files()) == 1


def test_a_pin_no_store_of_the_catalog_has_still_stops_a_snapshot(tmp_path, monkeypatch):
    from chartbook import lock
    upstream, consumer, shared = _pinned_from_a_read_only_store(tmp_path, monkeypatch)
    pinned = next(
        record["content_hash"] for record in lock.read_lock(consumer / lock.LOCK_FILE).assets.values()
        if record.get("content_hash")
    )
    assert shared.delete(pinned)
    with pytest.raises(snapshot.SnapshotError, match=r"its one pin is not in your stores \(mine, class\): "):
        snapshot.make(consumer)
    assert not (tmp_path / "mine").exists() or not FolderStore(tmp_path / "mine").all_snapshot_files()


def test_lineage_reads_a_snapshot_in_one_store_and_what_it_was_pinned_from_in_another(tmp_path, monkeypatch):
    """A pipeline downstream of the consumer walks its snapshot, in ``mine``, up to the one in ``class``."""
    import json
    from chartbook import lock
    upstream, consumer, shared = _pinned_from_a_read_only_store(tmp_path, monkeypatch)
    snapshot.make(consumer)
    report = create_pipeline_project(tmp_path / "report", pipeline_id="acme/report")
    manifest = report / "chartbook.toml"
    manifest.write_text(manifest.read_text() + '\n[dependencies]\n"acme/consumer" = {}\n')
    _git(report, "init", "--quiet", "-b", "main")
    _git(report, "add", "-A")
    _git(report, "commit", "--quiet", "-m", "Initial")
    assert not lock.pin(report, clone_missing=False).problems
    monkeypatch.chdir(report)
    result = CliRunner().invoke(main, ["lineage", "--check", "--json"])
    assert result.exit_code == 0, result.output
    walked = answer(result)
    assert walked["gap_count"] == 0
    (consumer_node,) = walked["root"]["children"]
    assert (consumer_node["pipeline"], consumer_node["status"], consumer_node["checked"]) == ("acme/consumer", "snapshot", "pins")
    (upstream_node,) = consumer_node["children"]
    assert (upstream_node["pipeline"], upstream_node["status"]) == ("acme/upstream", "snapshot")


def test_lineage_rehash_reads_each_object_in_the_store_that_holds_it(tmp_path, monkeypatch):
    """`chartbook lineage --rehash` over two stores: an object in one is not a gap of the other; a changed one still is."""
    import json
    import os
    import stat
    upstream, consumer, shared = _pinned_from_a_read_only_store(tmp_path, monkeypatch)
    snapshot.make(consumer)
    monkeypatch.chdir(consumer)
    result = CliRunner().invoke(main, ["lineage", "--rehash", "--json"])
    assert result.exit_code == 0, result.output
    walked = answer(result)
    assert walked["gap_count"] == 0 and walked["rehashed_count"] > 0, result.output
    # A file changed in the read-only store is still found, once
    (taken,) = snapshot.readable_snapshots(shared)[0]
    changed = next(record["content_hash"] for record in taken.assets.values() if record.get("content_hash"))
    for file in (f.location for f in shared.files(changed).files):
        os.chmod(file, stat.S_IRUSR | stat.S_IWUSR)
        file.write_bytes(b"changed")
    result = CliRunner().invoke(main, ["lineage", "--rehash", "--json"])
    walked = answer(result)
    assert walked["gap_count"] == 1, result.output
    (upstream_node,) = walked["root"]["children"]
    assert "is not what its name says" in upstream_node["gaps"][0]


def test_verify_of_named_objects_asks_each_store_of_its_own(tmp_path):
    from chartbook.multi_store import NamedStore
    folder = pipeline(tmp_path)
    one, two = FolderStore(tmp_path / "one"), FolderStore(tmp_path / "two")
    (tmp_path / "two").mkdir()
    taken = snapshot.make(folder, one).snapshot
    stores = Stores([NamedStore("two", str(two), two), NamedStore("one", str(one), one)])
    assert stores.verify(taken.hashes()) == []
    nowhere = "sha256:" + "0" * 64
    (problem,) = stores.verify([nowhere])
    assert problem.content_hash == nowhere and problem.message == "not in the store"


def test_verify_of_named_objects_says_what_no_store_holds_past_an_unreachable_first_store(tmp_path):
    from chartbook.multi_store import NamedStore

    class Disconnected(FolderStore):
        def has(self, content_hash):
            raise StoreUnreachableError("Disconnected")

        def verify(self, content_hashes=None):
            raise StoreUnreachableError("Disconnected")

    folder = pipeline(tmp_path)
    one = FolderStore(tmp_path / "one")
    taken = snapshot.make(folder, one).snapshot
    stores = Stores([NamedStore("away", str(tmp_path / "away"), Disconnected(tmp_path / "away")), NamedStore("one", str(one), one)])
    nowhere = "sha256:" + "0" * 64
    with pytest.warns(UserWarning, match="cannot be reached"):
        (problem,) = stores.verify(list(taken.hashes()) + [nowhere])
    assert problem.content_hash == nowhere and problem.message == "not in the store"


@pytest.mark.parametrize("made", ["a folder", "a link to itself"])
def test_something_else_where_a_stores_marker_belongs_is_a_store_that_is_damaged(tmp_path, monkeypatch, made):
    """A folder or a link in the place of ``store.json`` was a folder with no store in it yet, and the store was passed over without a word.

    ``store gc --undo`` said that the trash was empty and ``store own`` that there was nothing in the store, with its snapshots beside it.
    """
    from chartbook.store import MARKER_FILE, marker_there
    from tests.fixtures import symlinks_work

    folder = pipeline(tmp_path)
    one, two = FolderStore(tmp_path / "one"), FolderStore(tmp_path / "two")
    snapshot.make(folder, one, made_at="2026-01-01T00:00:00Z")
    snapshot.make(folder, two, made_at="2026-01-02T00:00:00Z")
    configure(tmp_path, monkeypatch, {"one": {"url": str(one)}, "two": {"url": str(two)}})
    marker = two.root / MARKER_FILE
    marker.unlink()
    if made == "a folder":
        marker.mkdir()
    elif not symlinks_work():
        pytest.skip("this user may not make a symlink here (Windows without Developer Mode)")
    else:
        marker.symlink_to(MARKER_FILE)
    assert marker_there(two.root) and marker_there(one.root) and not marker_there(tmp_path / "none")
    entry = Stores.configured().named("two")
    assert entry.reachable and entry.store.is_made() and not entry.store.has_no_marker_yet()
    for line in (["store", "own", "two"], ["store", "gc", "--dry-run"], ["store", "ls", "--store", "two"]):
        result = CliRunner().invoke(main, line)
        assert result.exit_code == 1 and MARKER_FILE in result.output, result.output
        assert "nothing in" not in result.output, result.output
    result = CliRunner().invoke(main, ["store", "gc", "--undo", "--yes"])
    assert "two is left as it is: Cannot read" in " ".join(result.output.split()), result.output


def test_a_store_named_that_a_catalog_with_no_stores_does_not_list_names_the_catalog(tmp_path, monkeypatch):
    """With catalog.toml emptied, `chartbook snapshot --store team` said "No store is named 'team'. You have: default.", and nothing of the file that lists them."""
    path = configure(tmp_path, monkeypatch, {})
    monkeypatch.setattr(config, "get_global_settings_path", lambda: tmp_path / "home" / "settings.toml")
    with pytest.raises(ValueError) as said:
        Stores.configured().named("team")
    assert str(said.value) == (
        f"No store is named 'team'. {path} lists no store, so the only one is the store of your settings, 'default'.\n"
        "To list one in the catalog:\n  chartbook store add team FOLDER"
    )
    result = CliRunner().invoke(main, ["store", "remove", "team"])
    assert result.exit_code == 1 and "No store is named 'team'." in result.output and "catalog.toml lists no store." in result.output, result.output


@pytest.mark.parametrize("command", ["disable", "enable"])
def test_a_catalog_that_is_no_toml_is_named_by_the_command_that_edits_it(tmp_path, monkeypatch, command):
    """`chartbook catalog disable` said "Expected ']' at the end of a table declaration (at line 1, column 3)", of no file."""
    path = configure(tmp_path, monkeypatch, {})
    path.write_text("[1, 2, 3]", encoding="utf-8")
    result = CliRunner().invoke(main, ["catalog", command, "acme/upstream"])
    assert result.exit_code == 1 and "catalog.toml is not valid TOML: " in result.output, result.output


NEXT_ASKS = "The next `chartbook snapshot` of each project asks which one it goes to. `chartbook run --snapshot` does not ask: it goes to {}."


class TestTheStoreThatTakesNewSnapshots:
    """The first of the catalog that is not read-only (#412)."""

    def test_a_read_only_store_added_to_a_catalog_that_lists_none_leaves_one_to_write_to(self, tmp_path, monkeypatch):
        path = configure(tmp_path, monkeypatch, {})
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: path)
        (tmp_path / "class").mkdir()
        before = str(Stores.configured().default())
        added = CliRunner().invoke(main, ["store", "add", "class", str(tmp_path / "class"), "--read-only"])
        assert added.exit_code == 0 and added.output.splitlines() == [
            "Added class, read-only.", "class has no snapshots yet. If it is shared, its sync may not be done.", f"Your snapshots go to default, at {before}.",
        ], added.output
        stores = Stores.configured()
        assert [entry.name for entry in stores.entries] == ["default", "class"]
        assert str(stores.for_writing("acme/upstream")[0]) == before

    def test_remove_says_where_new_snapshots_go_only_where_that_changed(self, tmp_path, monkeypatch):
        path = configure(tmp_path, monkeypatch, {
            "class": {"url": str(tmp_path / "class"), "read_only": True}, "mine": {"url": str(tmp_path / "mine")},
            "team": {"url": str(tmp_path / "team")}, "old": {"url": str(tmp_path / "old"), "read_only": True},
        })
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: path)

        def removed(name):
            result = CliRunner().invoke(main, ["store", "remove", name])
            assert result.exit_code == 0, result.output
            return result.output

        assert removed("mine").splitlines() == ["Removed mine; its files are untouched.", f"Your snapshots go to team, at {tmp_path / 'team'}."]
        assert removed("class").splitlines() == ["Removed class; its files are untouched."]
        assert "is read-only now, so your snapshots need a store of your own." in (said := removed("team"))
        assert said.splitlines()[-2:] == ["To open a store:", f"  chartbook store add default {_quoted(tmp_path / 'home' / 'store')}"]
        # The line works as it is typed
        assert CliRunner().invoke(main, ["store", "add", "default", str(tmp_path / "home" / "store")]).exit_code == 0
        assert [str(one) for one in Stores.configured().for_writing("acme/any")] == [str(tmp_path / "home" / "store")]

    def test_what_is_put_in_them_as_one_goes_there_too(self, tmp_path, monkeypatch):
        """A git dependency's files, and the note of a lockfile."""
        configure(tmp_path, monkeypatch, {"class": {"url": str(tmp_path / "class"), "read_only": True}, "mine": {"url": str(tmp_path / "mine")}})
        stores = Stores.configured()
        mine = stores.entries[1].store
        mine.root.mkdir()
        assert stores.default() is mine and stores.for_writing("acme/any") == [mine]
        assert stores.note_targets(["sha256:" + "0" * 64]) == [mine]

    def test_a_move_there_with_nothing_to_move_changes_no_route(self, tmp_path, monkeypatch):
        folder = pipeline(tmp_path)
        path = configure(tmp_path, monkeypatch, {"class": {"url": str(tmp_path / "class"), "read_only": True}, "mine": {"url": str(tmp_path / "mine")}})
        (tmp_path / "mine").mkdir()
        snapshot.make(folder)
        (tmp_path / "class").mkdir()  # one that is not there may hold some, and stops a move
        from chartbook.transfer import move, sends_to

        before = path.read_bytes()
        assert sends_to(Stores.configured(), "acme/upstream") == ["mine"]
        assert move("acme/upstream", Stores.configured(), "mine") == (0, 0, ()) and path.read_bytes() == before

    def test_so_does_one_that_is_named_default(self, tmp_path, monkeypatch):
        path = configure(tmp_path, monkeypatch, {})
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: path)
        (tmp_path / "class").mkdir()
        before = str(Stores.configured().default())
        added = CliRunner().invoke(main, ["store", "add", "default", str(tmp_path / "class"), "--read-only"])
        assert added.exit_code == 0 and f"Your snapshots go to mine, at {before}." in added.output.splitlines(), added.output
        assert [str(one) for one in Stores.configured().for_writing("acme/upstream")] == [before]

    def test_the_line_that_adds_one_names_the_catalog_that_was_named(self, tmp_path, monkeypatch):
        configure(tmp_path, monkeypatch, {"own": {"url": str(tmp_path / "own")}})
        team = tmp_path / "team" / "catalog.toml"
        team.parent.mkdir()
        team.write_text(tomli_w.dumps({"project": {"name": "Team"}, "stores": {
            "class": {"url": str(tmp_path / "class"), "read_only": True}, "mine": {"url": str(tmp_path / "mine")},
        }}), encoding="utf-8")
        said = CliRunner().invoke(main, ["store", "remove", "mine", "--catalog", str(team)])
        assert said.exit_code == 0
        assert said.output.splitlines()[-1] == f"  chartbook store add default {_quoted(tmp_path / 'home' / 'store')} --catalog {_quoted(team)}"

    @pytest.mark.parametrize("name, kept", [("team", "default"), ("default", "mine")])
    def test_a_store_added_to_a_catalog_that_lists_none_takes_them_and_that_is_said(self, tmp_path, monkeypatch, name, kept):
        """They went to the store that was in use, a professor's perhaps, and nothing said so."""
        folder = pipeline(tmp_path)
        path = configure(tmp_path, monkeypatch, {})
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: path)
        snapshot.make(folder)
        before = str(Stores.configured().default())
        (tmp_path / "team").mkdir()
        added = CliRunner().invoke(main, ["store", "add", name, str(tmp_path / "team")])
        assert added.exit_code == 0 and added.output.splitlines() == [
            f"Added {name} to {path}.", f"Also listed {kept}, the store this catalog was using, at {before}.",
            f"{name} has no snapshots yet. If it is shared, its sync may not be done.", f"You can write to {name} and {kept}.", NEXT_ASKS.format(name),
        ]
        assert [(entry.name, entry.read_only) for entry in Stores.configured().entries] == [(name, False), (kept, False)]
        assert [str(one) for one in Stores.configured().for_writing("acme/any")] == [str(tmp_path / "team")]
        # One more changes nothing, and that is said too
        (tmp_path / "third").mkdir()
        more = CliRunner().invoke(main, ["store", "add", "third", str(tmp_path / "third")])
        assert more.output.splitlines()[-2:] == [f"You can write to {name}, {kept} and third.", NEXT_ASKS.format(name)]

    @pytest.mark.posix
    @pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="the administrator may write anywhere")
    @pytest.mark.parametrize("more", [[], ["--read-only"]])
    def test_the_store_that_was_in_use_is_marked_where_it_cannot_be_written(self, tmp_path, monkeypatch, more):
        folder = pipeline(tmp_path)
        path = configure(tmp_path, monkeypatch, {})
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: path)
        snapshot.make(folder)
        held = Stores.configured().default().root / "_chartbook"
        (tmp_path / "team").mkdir()
        held.chmod(0o555)
        try:
            added = CliRunner().invoke(main, ["store", "add", "team", str(tmp_path / "team"), *more])
        finally:
            held.chmod(0o755)
        assert added.exit_code == 0 and f"at {held.parent}, read-only: you cannot write to its folder." in added.output, added.output
        assert Stores.configured().named("default").read_only
        assert (f"Your snapshots go to team, at {tmp_path / 'team'}." in added.output) is not bool(more)

    @pytest.mark.posix
    @pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="the administrator may write anywhere")
    def test_a_catalog_that_is_made_over_a_store_somebody_shared_marks_it(self, tmp_path, monkeypatch):
        """The settings name the class's folder, and there is no catalog yet: snapshots were said to go there, and each failed after its build."""
        shared = tmp_path / "class"
        (shared / "_chartbook").mkdir(parents=True)
        monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
        monkeypatch.setattr(config, "get_store_url", lambda: str(shared))
        (shared / "_chartbook").chmod(0o555)
        try:
            path = config.create_global_catalog()
        finally:
            (shared / "_chartbook").chmod(0o755)
        (entry,) = Stores.configured(path, ignore_env=True).entries
        assert entry.read_only and str(entry.store) == str(shared)

    def test_ones_own_store_is_written_from_the_home_folder_in_every_catalog(self, tmp_path, monkeypatch):
        """A catalog may be shared or synced: the path of one person's home is wrong for the next."""
        from chartbook import catalog_config

        own = tmp_path / ".chartbook"
        own.mkdir()
        monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        monkeypatch.setattr(config, "get_global_config_dir", lambda: own)
        path = own / "catalog.toml"

        def listed():
            return {name: table["url"] for name, table in config.tomlfile.read(path)["stores"].items()}

        def bare():
            path.write_text('[project]\nname = "Catalog"\n', encoding="utf-8", newline="\n")

        config.create_global_catalog()
        assert listed() == {"default": "~/.chartbook/store"} and Stores.configured().default().root == own / "store"
        path.unlink()
        (own / "chartbook.toml").write_text('[project]\ntype = "catalog"\nname = "Old"\n', encoding="utf-8", newline="\n")
        catalog_config.migrate()
        assert listed() == {"default": "~/.chartbook/store"}
        for typed in (str(own / "store"), "~/.chartbook/store", (own / "store").as_uri()):
            bare()
            catalog_config.edit_store("mine", {"url": typed})
            assert listed() == {"mine": "~/.chartbook/store"}, typed
        bare()  # the one that was in use, kept beside a store that is only read
        (tmp_path / "class").mkdir()
        catalog_config.edit_store("class", {"url": str(tmp_path / "class"), "read_only": True})
        assert listed() == {"default": "~/.chartbook/store", "class": str(tmp_path / "class")}

    def test_adding_the_class_says_what_it_has_and_where_ones_own_go(self, tmp_path, monkeypatch):
        folder = pipeline(tmp_path)
        snapshot.make(folder, FolderStore(tmp_path / "class"))
        path = configure(tmp_path, monkeypatch, {"mine": {"url": str(tmp_path / "mine")}})
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: path)
        added = CliRunner().invoke(main, ["store", "add", "class", str(tmp_path / "class"), "--read-only"])
        assert added.exit_code == 0 and added.output.splitlines() == [
            "Added class, read-only. It has 1 pipeline:", "  acme/upstream", f"Your snapshots go to mine, at {tmp_path / 'mine'}.",
        ]

    @pytest.mark.posix
    @pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="the administrator may write anywhere")
    def test_one_that_may_not_be_written_is_marked_by_itself(self, tmp_path, monkeypatch):
        """A folder shared to look at: the first snapshot sent there failed after all its work."""
        folder = pipeline(tmp_path)
        snapshot.make(folder, FolderStore(tmp_path / "class"))
        path = configure(tmp_path, monkeypatch, {"mine": {"url": str(tmp_path / "mine")}})
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: path)
        held = tmp_path / "class" / "_chartbook"
        held.chmod(0o555)
        try:
            added = CliRunner().invoke(main, ["store", "add", "class", str(tmp_path / "class")])
        finally:
            held.chmod(0o755)
        assert added.exit_code == 0 and added.output.splitlines()[0] == "Added class, read-only: you cannot write to its folder. It has 1 pipeline:"
        assert Stores.configured().named("class").read_only

    @pytest.fixture
    def rosas(self, tmp_path, monkeypatch):
        """A catalog of two stores to write to, one of which has a project of its own already, and a third folder that a friend shares."""
        path = configure(tmp_path, monkeypatch, {"mine": {"url": str(tmp_path / "mine")}, "lab": {"url": str(tmp_path / "lab"), "pipelines": ["rainfall"]}})
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: path)
        for name in ("mine", "lab", "kim"):
            (tmp_path / name).mkdir()
        return path

    def test_a_store_that_is_added_says_which_projects_have_theirs_already(self, rosas, tmp_path, monkeypatch):
        """`Your snapshots go to mine`, of a catalog that sent a project to lab, and where a new project was asked."""
        added = CliRunner().invoke(main, ["store", "add", "kim", str(tmp_path / "kim"), "--read-only"])
        assert added.exit_code == 0 and added.output.splitlines()[-3:] == [
            "You can write to mine and lab.", "Chosen already: rainfall goes to lab.", "The next `chartbook snapshot` of any other project asks which one it goes to. `chartbook run --snapshot` does not ask: it goes to mine.",
        ], added.output
        # And that is what a snapshot does, at a terminal
        import chartbook.resolve

        monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
        monkeypatch.setattr(config, "in_ci", lambda: False)
        monkeypatch.setattr(chartbook.resolve, "batch", lambda: False)
        stores = Stores.configured()
        assert [one.name for one in snapshot._asked_which_stores(stores, "new", None)] == ["mine", "lab"]
        assert snapshot._asked_which_stores(stores, "rainfall", None) == [] and stores.for_writing("rainfall") == [stores.named("lab").store]

    def test_ls_stores_says_which_projects_go_to_each(self, rosas, tmp_path, monkeypatch):
        """`new snapshots go here` beside one of two, and nothing beside the one that a project went to."""
        def listed():
            lines = CliRunner().invoke(main, ["ls", "stores"]).output.splitlines()
            return [line.split("   ")[-1].strip() for line in lines]

        assert listed() == ["you can write to it", "rainfall goes here", "The next `chartbook snapshot` of any other project asks which one it goes to. `chartbook run --snapshot` does not ask: it goes to mine."]
        told = json.loads(CliRunner().invoke(main, ["ls", "stores", "--json"]).stdout)["result"]["stores"]
        assert [(one["store"], one["takes_new_snapshots"], one["routed"]) for one in told] == [("mine", True, []), ("lab", True, ["rainfall"])]
        from chartbook.catalog_config import route

        for pipeline_id in ("a", "b", "c", "d"):
            route(pipeline_id, ["mine"], rosas)
        assert listed()[0] == "a, b, c and 1 more go here"

    def test_a_first_store_that_cannot_be_written_and_is_not_marked_stops_a_snapshot_before_the_build(self, tmp_path, monkeypatch):
        """`ls stores` said that new snapshots go there, and `run --snapshot` failed after the whole build, with the advice to add a store: one's own was listed."""
        from chartbook import multi_store
        from chartbook._say import near

        path = configure(tmp_path, monkeypatch, {"prof": {"url": str(tmp_path / "prof")}, "mine": {"url": str(tmp_path / "mine")}})
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: path)
        monkeypatch.setenv("CHARTBOOK_TRUST", "all")
        for name in ("prof", "mine", "more"):
            (tmp_path / name).mkdir()
        folder = pipeline(tmp_path)
        with open(folder / "chartbook.toml", "a", encoding="utf-8", newline="\n") as manifest:
            manifest.write('\n[scripts]\nbuild = "python build.py"\n')
        _git(folder, "commit", "--quiet", "-am", "Build")
        monkeypatch.chdir(folder)
        monkeypatch.setattr(multi_store, "may_write", lambda store: getattr(store, "root", None) != tmp_path / "prof")
        mark = [f"If prof is only for reading, write this under [stores.prof] in {near(path)}:", "  read_only = true"]
        lines = CliRunner().invoke(main, ["ls", "stores"]).output.splitlines()
        assert lines[0].endswith("   you cannot write to it") and lines[1].endswith("   you can write to it") and lines[2:] == mark
        told = json.loads(CliRunner().invoke(main, ["ls", "stores", "--json"]).stdout)["result"]["stores"]
        assert [one["takes_new_snapshots"] for one in told] == [False, False]
        why = "Error: You cannot write to prof, so no snapshot goes into it."
        said = CliRunner().invoke(main, ["snapshot"])
        assert said.exit_code == 1 and said.output.splitlines() == [why, "To send this one to mine:", "  chartbook snapshot --store mine", *mark]
        said = CliRunner().invoke(main, ["run", "--snapshot"])
        assert said.exit_code == 1 and said.output.splitlines() == [
            why, "Nothing was built.", "To send this one to mine:", "  chartbook run", "  chartbook snapshot --store mine", *mark,
        ]
        added = CliRunner().invoke(main, ["store", "add", "more", str(tmp_path / "more"), "--read-only"])
        assert added.output.splitlines()[-3:] == ["You cannot write to prof, where your snapshots would go.", *mark]
        # Each of the two ways works, and nothing went anywhere before it was typed
        assert not Stores.configured().snapshots()
        assert snapshot.make(folder, store_names=["mine"]).stores == ["mine"]
        path.write_text(path.read_text(encoding="utf-8").replace("[stores.prof]\n", "[stores.prof]\nread_only = true\n"), encoding="utf-8", newline="\n")
        assert [str(one) for one in Stores.configured().for_writing("acme/new")] == [str(tmp_path / "mine")]

    def test_ls_stores_says_which_takes_new_snapshots(self, tmp_path, monkeypatch):
        path = configure(tmp_path, monkeypatch, {"class": {"url": str(tmp_path / "class"), "read_only": True}, "mine": {"url": str(tmp_path / "mine")}})
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: path)
        (tmp_path / "class").mkdir()
        (tmp_path / "mine").mkdir()

        def in_json():
            told = json.loads(CliRunner().invoke(main, ["ls", "stores", "--json"]).stdout)["result"]["stores"]
            return [(one["store"], one["takes_new_snapshots"]) for one in told]

        assert in_json() == [("class", False), ("mine", True)]
        lines = CliRunner().invoke(main, ["ls", "stores"]).output.splitlines()
        assert [(line.split()[0], line.endswith(end)) for line, end in zip(lines, ("read-only", "new snapshots go here"))] == [("class", True), ("mine", True)]
        # With one there is nothing to tell apart
        configure(tmp_path, monkeypatch, {"mine": {"url": str(tmp_path / "mine")}})
        assert "new snapshots" not in CliRunner().invoke(main, ["ls", "stores"]).output
        # None goes to one that was there and is not now
        configure(tmp_path, monkeypatch, {"mine": {"url": str(tmp_path / "mine")}, "class": {"url": str(tmp_path / "class"), "read_only": True}})
        snapshot.make(pipeline(tmp_path))
        assert in_json() == [("mine", True), ("class", False)]
        (tmp_path / "mine").rename(tmp_path / "unmounted")
        assert in_json() == [("mine", False), ("class", False)]
        assert "new snapshots" not in CliRunner().invoke(main, ["ls", "stores"]).output

    def test_ones_own_store_that_was_lost_is_started_again_by_the_line_that_is_printed(self, tmp_path, monkeypatch):
        """Added with its folder not made yet, it was refused by the next snapshot: this machine had seen a store there."""
        from chartbook.multi_store import _remember, seen_and_missing

        path = configure(tmp_path, monkeypatch, {"class": {"url": str(tmp_path / "class"), "read_only": True}})
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: path)
        folder = pipeline(tmp_path)
        own = tmp_path / "home" / "store"
        snapshot.make(folder, FolderStore(own))
        _remember(own)
        own.rename(tmp_path / "lost")
        assert seen_and_missing(FolderStore(own))
        assert CliRunner().invoke(main, ["store", "add", "default", str(own)]).exit_code == 0
        assert snapshot.make(folder).stores == ["default"]

    def test_one_that_may_not_be_written_is_no_choice(self, tmp_path, monkeypatch):
        """`ls stores` said that you cannot write to it, and the question offered it. A move into one marked read-only spoke of `--store`."""
        from chartbook import multi_store

        stores = {name: {"url": str(tmp_path / name)} for name in ("mine", "team", "other")}
        for name in stores:
            (tmp_path / name).mkdir()
        configure(tmp_path, monkeypatch, stores)
        monkeypatch.setattr(multi_store, "may_write", lambda store: store.root.name != "team")
        assert Stores.configured().goes().asks("acme/p") == ("mine", "other")
        configure(tmp_path, monkeypatch, {name: stores[name] for name in ("mine", "team")})
        assert Stores.configured().goes().asks("acme/p") == () and Stores.configured().goes().next_one() == ""
        configure(tmp_path, monkeypatch, {"mine": stores["mine"], "team": {**stores["team"], "read_only": True}})
        said = CliRunner().invoke(main, ["store", "move", "acme/p", "--to", "team"])
        assert said.exit_code == 1 and said.output == "Error: team is read-only for you, so nothing is moved into it.\n"

    def test_an_answer_that_names_a_store_that_may_not_be_written_is_not_kept(self, tmp_path, monkeypatch):
        """Kept in the catalog, each later snapshot failed on it, and nothing asked again."""
        import click

        from chartbook import multi_store

        folder = pipeline(tmp_path)
        path = configure(tmp_path, monkeypatch, {"mine": {"url": str(tmp_path / "mine")}, "team": {"url": str(tmp_path / "team")}})
        monkeypatch.setattr(snapshot, "_asked_which_stores", lambda stores, *_: stores.entries)
        monkeypatch.setattr(click, "prompt", lambda *_, **__: "team")
        (tmp_path / "team").mkdir()
        monkeypatch.setattr(multi_store, "may_write", lambda store: store.root.name != "team")
        before = path.read_bytes()
        with pytest.raises(snapshot.SnapshotError, match="^You cannot write to team, so no snapshot goes into it. `chartbook snapshot` asks again.$"):
            snapshot.make(folder)
        assert path.read_bytes() == before and not list((tmp_path / "team").iterdir())
