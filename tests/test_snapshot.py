"""Tests for snapshots: ``chartbook.snapshot``, ``chartbook snapshot``, and
pinning from one.

This is the second part of step 4 of ``docs_src/design/overview.md``, and
the model under "The snapshot model" there. A pipeline's owner declares a
build ready, at a commit, and that is what other pipelines pin. Nothing
reads a folder it depends on.

Two names run through these tests, as through the design: ``maker`` makes
data, and ``user`` uses it. They are in one repository unless a test says
otherwise.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import jsonschema
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import store as store_module
from chartbook import _say, config, data, index, lock, missing, snapshot
from chartbook.cli import _format_bytes, main
from chartbook.manifest import load_manifest
from chartbook.snapshot import SnapshotError
from chartbook.store import default_store
from tests.fixtures import name_no_snapshot


def _git(directory: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *arguments],
        cwd=directory,
        capture_output=True,
        text=True,
        check=True, encoding="utf-8", errors="replace"
    )
    return result.stdout.strip()


def _commit(repository: Path, message: str = "Work") -> str:
    """Commit everything in a repository, making it one first if need be."""
    if not (repository / ".git").exists():
        (repository / ".gitignore").write_text("chartbook.lock\n_data/\n_output/\n", encoding="utf-8", newline="\n")
        _git(repository, "init", "--quiet", "-b", "main")
    _git(repository, "add", "-A")
    _git(repository, "commit", "--quiet", "--allow-empty", "-m", message)
    return _git(repository, "rev-parse", "HEAD")


def _manifest(directory: Path, table: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")
    return directory


def _build(maker: Path, rates: bytes = b"rates-1", curve: bytes = b"curve-1") -> None:
    """Write the maker's built data, which git ignores, as a build would."""
    (maker / "_data").mkdir(exist_ok=True)
    (maker / "_data" / "rates.parquet").write_bytes(rates)
    (maker / "_output").mkdir(exist_ok=True)
    (maker / "_output" / "curve.html").write_bytes(curve)


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def maker(work):
    """A pipeline that declares a dataframe and a chart, built and committed.

    Its owner marks the chart ``lock = true``, so a pipeline that depends
    on it pins both: what a pin does with a chart that is not marked is in
    ``tests/test_lock_by_kind.py``.
    """
    directory = _manifest(
        work / "maker",
        {
            "project": {"id": "acme/maker"},
            "dataframes": {"rates": {"path": "./_data/rates.parquet", "docs": "d"}},
            "charts": {"curve": {"path": "./_output/curve.html", "depends_on": ["dataframe/rates"], "docs": "d", "lock": True}},
        },
    )
    _build(directory)
    _commit(work)
    return directory


@pytest.fixture
def user(work, maker):
    """A pipeline that depends on ``maker``, in the same repository."""
    directory = _manifest(
        work / "user",
        {"project": {"id": "acme/user"}, "dependencies": {"acme/maker": {"path": "../maker"}}},
    )
    _commit(work)
    return directory


def _origins_note(taken) -> Path:
    """The store's note of the folders a snapshot's commit was made from, its folder made."""
    note = default_store().origins_file(taken.commit, snapshot.record_name(taken.subdirectory))
    note.parent.mkdir(parents=True, exist_ok=True)
    return note


def _statuses(report) -> dict:
    return {e.asset.split(":")[1]: e.status for e in report.events if e.asset}


class TestMaking:
    def test_a_snapshot_is_what_a_commit_built(self, maker, work):
        commit = _git(work, "rev-parse", "HEAD")
        report = snapshot.make(maker)
        taken = report.snapshot
        assert report.made and report.not_built == []
        assert (taken.pipeline, taken.commit, taken.subdirectory) == ("acme/maker", commit, "maker")
        assert sorted(taken.assets) == ["chart/curve", "rates"]
        # In the pipeline's folder, in a folder named by when it was made and its commit
        store = default_store()
        folder = store.root / "snapshots" / "acme+maker" / store_module.snapshot_folder_name(taken.made_at, commit)
        assert taken.path == folder / "_chartbook" / "snapshot.json"

        # The bytes are in the store, at their path in the pipeline, under the hash the record gives
        rates = taken.assets["rates"]
        assert rates["id"] == "acme/maker:rates"
        assert (folder / "_data" / "rates.parquet").read_bytes() == b"rates-1"
        held = store.files(rates["content_hash"])
        assert held.home == folder / "_data" and held.one.location == folder / "_data" / "rates.parquet"  # read where it is kept
        assert held.one.location.read_bytes() == b"rates-1"
        assert taken.asset_hashes() == {record["content_hash"] for record in taken.assets.values()}
        # The store keeps the version's index and documents too
        assert taken.hashes() == taken.asset_hashes() | {taken.index["content_hash"], taken.documents["content_hash"]}

    def test_the_record_is_json_in_the_index_format(self, maker):
        taken = snapshot.make(maker).snapshot
        document = json.loads(taken.path.read_text(encoding="utf-8"))
        assert list(document) == ["schema", "root", "code", "made_at", "built_with", "first_commit", "index", "documents", "records"]
        assert document["schema"] == "chartbook/snapshot/v3"
        assert document["code"] == {"commit": taken.commit, "subdirectory": "maker"}
        assert [record["id"] for record in document["records"]] == [
            "acme/maker:chart/curve",
            "acme/maker:rates",
        ]
        jsonschema.validate(document, json.loads(snapshot.schema_path().read_text(encoding="utf-8")))
        for record in document["records"]:
            jsonschema.validate(record, json.loads(index.schema_path(record["kind"]).read_text(encoding="utf-8")))
        assert snapshot.read(taken.path) == taken

    def test_it_gives_up_nothing_but_the_pipelines_own_files(self, maker, work):
        """A declared path that reaches outside the folder is refused."""
        secret = work / "secret.txt"
        secret.write_text("mine\n", encoding="utf-8", newline="\n")
        _manifest(
            maker,
            {
                "project": {"id": "acme/maker"},
                "dataframes": {
                    "rates": {"path": "./_data/rates.parquet", "docs": "d"},
                    "other": {"path": "../secret.txt", "docs": "d"},
                },
            },
        )
        _commit(work)
        with pytest.raises(SnapshotError) as e:
            snapshot.make(maker)
        assert "'acme/maker:other' at '../secret.txt'" in str(e.value)
        assert "outside the pipeline's folder" in str(e.value)
        assert not (default_store().root / "snapshots").exists()

    def test_a_path_naming_a_folder_with_a_glob_character_is_refused(self, maker, work):
        """Found by a reviewer: `_data/[raw]` was stored as the folder, and its record read back as a pattern."""
        (maker / "_data" / "[raw]").mkdir(parents=True)
        (maker / "_data" / "[raw]" / "part.parquet").write_bytes(b"part")
        _manifest(
            maker,
            {
                "project": {"id": "acme/maker"},
                "dataframes": {
                    "rates": {"path": "./_data/rates.parquet", "docs": "d"},
                    "raw": {"path": "./_data/[raw]/*.parquet", "docs": "d"},
                },
            },
        )
        _commit(work)
        with pytest.raises(SnapshotError) as e:
            snapshot.make(maker)
        assert "'acme/maker:raw', and its path './_data/[raw]/*.parquet' names '_data/[raw]'" in str(e.value)
        assert "which a reader would take for a pattern; rename it" in str(e.value)
        assert not (default_store().root / "snapshots").exists()

    def test_it_is_frozen(self, maker):
        """Its owner rewrites the file in place. The snapshot keeps what it had."""
        taken = snapshot.make(maker).snapshot
        with open(maker / "_data" / "rates.parquet", "r+b") as f:
            f.write(b"RATES-9")
        held = default_store().files(taken.assets["rates"]["content_hash"]).one.location
        assert held.read_bytes() == b"rates-1"

    def test_a_pipeline_at_the_top_of_its_repository(self, work):
        directory = _manifest(work, {"dataframes": {"x": {"path": "./x.parquet", "docs": "d"}}})
        (directory / "x.parquet").write_bytes(b"x")
        commit = _commit(directory)
        taken = snapshot.make(directory).snapshot
        assert taken.subdirectory == "" and taken.commit == commit
        assert taken.path.parent.parent.parent == default_store().pipeline_path(taken.pipeline)
        assert (taken.path.parent.parent / "x.parquet").read_bytes() == b"x"
        assert "subdirectory" not in json.loads(taken.path.read_text(encoding="utf-8"))["code"]

    def test_two_pipelines_never_share_a_folder_in_the_store(self, work):
        """A folder is named by the ID, ``/`` as ``+``; letter case, which macOS and Windows do not tell apart, and a name Windows keeps, get a hash."""
        ids = ["acme/rates", "Acme/rates", "acme/Rates", "acme_rates", "a/b_c", "a_b/c", "con", "nul.x", "acme."]
        folders = [store_module.pipeline_folder(pipeline) for pipeline in ids]
        assert len({folder.lower() for folder in folders}) == len(ids)
        assert folders[0] == "acme+rates" and folders[3] == "acme_rates"
        assert folders[1].startswith("acme+rates~") and folders[6].startswith("con~") and folders[8].startswith("acme.~")

    def test_two_pipelines_in_one_repository_are_told_apart(self, work):
        """``a--b/c`` and ``a/b--c`` would both be ``a--b--c``; so would ``_top`` and the top."""
        names = ["", "_top", "a--b/c", "a/b--c", "a/b/c"]
        recorded = [snapshot.record_name(name) for name in names]
        assert len(set(recorded)) == len(names)
        assert recorded[0] == "_top" and recorded[4] == "a--b--c"
        assert recorded[1].startswith("_top~") and recorded[2].startswith("a--b--c~")

    def test_a_pipeline_deep_in_its_repository(self, work):
        directory = _manifest(
            work / "pipelines" / "macro" / "rates",
            {"dataframes": {"x": {"path": "./x.parquet", "docs": "d"}}},
        )
        (directory / "x.parquet").write_bytes(b"x")
        commit = _commit(work)
        taken = snapshot.make(directory).snapshot
        assert taken.subdirectory == "pipelines/macro/rates"
        # Its files at their paths in the pipeline's own folder, not the repository's
        assert (taken.path.parent.parent / "x.parquet").read_bytes() == b"x"
        assert snapshot.find(default_store(), commit, "pipelines/macro/rates") == [taken]

    def test_a_folder_and_a_glob(self, work):
        directory = _manifest(
            work / "maker",
            {
                "dataframes": {"parts": {"path": "./parts/*.parquet", "docs": "d"}},
                "models": {"m": {"path": "./model"}},
            },
        )
        (directory / "parts").mkdir()
        (directory / "parts" / "a.parquet").write_bytes(b"a")
        (directory / "parts" / "b.parquet").write_bytes(b"b")
        (directory / "model").mkdir()
        (directory / "model" / "weights.bin").write_bytes(b"w")
        _commit(work)
        taken = snapshot.make(directory).snapshot
        assert [f["path"] for f in taken.assets["model/m"]["files"]] == ["weights.bin"]
        assert "files" not in taken.assets["parts"]  # a glob says which files by itself
        held = default_store().files(taken.assets["parts"]["content_hash"])
        assert [f.relative for f in held.files] == ["a.parquet", "b.parquet"]


class TestEverythingMustBeCommitted:
    """The label says "this is what that commit built". It has to be true."""

    def test_a_changed_file(self, maker):
        (maker / "chartbook.toml").write_text((maker / "chartbook.toml").read_text(encoding="utf-8") + "\n# x\n", encoding="utf-8", newline="\n")
        with pytest.raises(SnapshotError) as e:
            snapshot.make(maker)
        said = str(e.value)
        assert "acme/maker has changes that are not committed:" in said
        assert " M chartbook.toml" in said
        assert "everything in the pipeline's folder must be committed first." in said
        assert not (default_store().root / "snapshots").exists()

    def test_a_new_file_git_does_not_ignore(self, maker):
        (maker / "pull.py").write_text("print('new')\n", encoding="utf-8", newline="\n")
        with pytest.raises(SnapshotError, match=r"\?\? pull.py"):
            snapshot.make(maker)

    def test_a_staged_change(self, maker, work):
        (maker / "pull.py").write_text("print('new')\n", encoding="utf-8", newline="\n")
        _git(work, "add", "-A")
        with pytest.raises(SnapshotError, match="A  pull.py"):
            snapshot.make(maker)

    def test_a_deleted_file(self, maker, work):
        (maker / "pull.py").write_text("print('new')\n", encoding="utf-8", newline="\n")
        _commit(work)
        (maker / "pull.py").unlink()
        with pytest.raises(SnapshotError, match=" D pull.py"):
            snapshot.make(maker)

    def test_many_are_cut_short(self, maker):
        for number in range(14):
            (maker / f"new_{number:02}.py").write_text("", encoding="utf-8", newline="\n")
        with pytest.raises(SnapshotError) as e:
            snapshot.make(maker)
        assert "?? new_09.py" in str(e.value) and "new_10.py" not in str(e.value)
        assert "and 4 more" in str(e.value)

    def test_what_git_ignores_does_not_count(self, maker):
        """Built data is rewritten by every build, and is not code."""
        _build(maker, rates=b"rates-2")
        (maker / "_data" / "scratch.tmp").write_bytes(b"x")
        assert snapshot.make(maker).made

    def test_other_work_in_the_same_repository_does_not_count(self, maker, work):
        """Somebody else is half-way through a change, in another pipeline."""
        _manifest(work / "other", {"project": {"id": "acme/other"}})
        (work / "notes.txt").write_text("not committed", encoding="utf-8", newline="\n")
        assert snapshot.uncommitted(maker) == []
        assert snapshot.make(maker).made

    def test_committing_is_what_lets_it_through(self, maker, work):
        (maker / "pull.py").write_text("print('new')\n", encoding="utf-8", newline="\n")
        with pytest.raises(SnapshotError):
            snapshot.make(maker)
        commit = _commit(work)
        assert snapshot.make(maker).snapshot.commit == commit


class TestWhatCannotHaveOne:
    def test_a_folder_that_is_not_in_git(self, work):
        directory = _manifest(work / "loose", {"dataframes": {"x": {"path": "./x.parquet", "docs": "d"}}})
        (directory / "x.parquet").write_bytes(b"x")
        with pytest.raises(SnapshotError) as e:
            snapshot.make(directory)
        assert "loose cannot have a snapshot" in str(e.value)
        assert "is not in a git repository" in str(e.value)

    def test_a_repository_with_no_commit(self, work):
        directory = _manifest(work, {"dataframes": {"x": {"path": "./x.parquet", "docs": "d"}}})
        _git(directory, "init", "--quiet", "-b", "main")
        with pytest.raises(SnapshotError, match="has no commit yet"):
            snapshot.make(directory)

    def test_a_pipeline_that_has_built_nothing(self, maker):
        (maker / "_data" / "rates.parquet").unlink()
        (maker / "_output" / "curve.html").unlink()
        with pytest.raises(SnapshotError, match="has built nothing it declares") as e:
            snapshot.make(maker)
        assert "Build it first: `chartbook run`." in str(e.value)

    def test_a_pipeline_that_declares_nothing(self, work):
        directory = _manifest(work / "empty", {"project": {"id": "empty"}})
        _commit(work)
        with pytest.raises(SnapshotError, match="declares nothing with a path"):
            snapshot.make(directory)

    def test_a_catalog(self, maker, work):
        _manifest(work, {"project": {"type": "catalog"}, "pipelines": {"maker": {"path": "maker"}}})
        (work / "chartbook.toml").rename(work / "catalog.toml")
        with pytest.raises(SnapshotError, match="is a catalog"):
            snapshot.make(work)

    def test_no_manifest(self, work):
        with pytest.raises(SnapshotError, match="No chartbook.toml in"):
            snapshot.make(work)


class TestSeveral:
    def test_what_is_not_built_is_in_it_without_a_hash(self, maker):
        (maker / "_output" / "curve.html").unlink()
        report = snapshot.make(maker)
        assert report.made
        assert report.not_built == [("acme/maker:chart/curve", "./_output/curve.html")]
        assert report.snapshot.content()["chart/curve"] is None
        assert "content_hash" not in report.snapshot.assets["chart/curve"]

    def test_nothing_changed_makes_no_new_one(self, maker):
        first = snapshot.make(maker)
        again = snapshot.make(maker)
        assert not again.made and again.snapshot == first.snapshot
        assert len([p for p in default_store().pipeline_path("acme/maker").iterdir() if p.is_dir()]) == 1

    def test_new_data_at_the_same_commit_is_a_new_one(self, maker, work):
        """A pipeline that pulls from outside: other bytes, and no file changed."""
        first = snapshot.make(maker).snapshot
        _build(maker, rates=b"rates-2")
        second = snapshot.make(maker).snapshot
        assert second.commit == first.commit and second.made_at > first.made_at
        assert second.content()["rates"] != first.content()["rates"]
        assert second.content()["chart/curve"] == first.content()["chart/curve"]
        assert snapshot.find(default_store(), first.commit, "maker") == [second, first]

    def test_made_again_after_the_store_lost_everything_it_is_whole_again(self, maker):
        """Its index and documents too, not only its assets: a catalog shows the version from them.

        An index says when it was made, so it is not made again byte for
        byte: a new snapshot of the same bytes holds the new one.
        """
        taken = snapshot.make(maker).snapshot
        store = default_store()
        assert taken.index and taken.documents
        for content_hash in list(store.hashes()):
            store.delete(content_hash)
        again = snapshot.make(maker)
        assert again.made and again.snapshot.content() == taken.content()
        assert store.has(again.snapshot.index["content_hash"]) and store.has(again.snapshot.documents["content_hash"])
        assert all(store.has(content_hash) for content_hash in again.snapshot.hashes())
        assert snapshot.make(maker).made is False  # whole now: nothing new to make

    def test_two_made_at_one_instant_are_both_kept_in_order(self, maker):
        first = snapshot.make(maker, made_at="2026-10-13T18:22:05.000000Z").snapshot
        _build(maker, rates=b"rates-2")
        second = snapshot.make(maker, made_at="2026-10-13T18:22:05.000000Z").snapshot
        assert second.path != first.path
        assert snapshot.find(default_store(), first.commit, "maker") == [second, first]

    def test_a_record_that_cannot_be_read_is_an_error(self, maker):
        taken = snapshot.make(maker).snapshot
        for text, said in (('{"schema": "chartbook/snapshot/v9"}', r"Snapshot .* was written by a later ChartBook than this one .*\nUpgrade: "), ("{", "Cannot read the snapshot")):
            taken.path.write_text(text, encoding="utf-8", newline="\n")
            with pytest.raises(SnapshotError, match=said):
                snapshot.find(default_store(), taken.commit, "maker")


class TestBuiltWith:
    """A note of the conditions, to explain a difference. Not a copy of anything."""

    def test_it_says_what_made_it(self, maker):
        import platform

        import chartbook

        taken = snapshot.make(maker).snapshot
        assert taken.built_with == {
            "run": False,
            "lineage": "pins",
            "chartbook": chartbook.__version__,
            "python": platform.python_version(),
            "platform": platform.platform(),
        }
        assert not taken.built_by_run
        assert snapshot.read(taken.path).built_with == taken.built_with

    def test_nothing_of_the_environment_is_in_it(self, maker, monkeypatch):
        """A pipeline's .env holds secrets, and a store is something to share."""
        monkeypatch.setenv("FRED_API_KEY", "s3cret-value")
        (maker / "_data" / ".env").write_text("FRED_API_KEY=s3cret-value\n", encoding="utf-8", newline="\n")
        taken = snapshot.make(maker).snapshot
        assert "s3cret-value" not in taken.path.read_text(encoding="utf-8")

    def test_it_says_what_the_pipeline_was_itself_pinned_to(self, user, maker, work):
        """So a snapshot of ``user`` says which snapshot of ``maker`` it was built from."""
        of_maker = snapshot.make(maker).snapshot
        lock.pin(user)
        (user / "_output").mkdir()
        (user / "_output" / "result.parquet").write_bytes(b"result")
        _manifest(
            user,
            {
                "project": {"id": "acme/user"},
                "dependencies": {"acme/maker": {"path": "../maker"}},
                "dataframes": {"result": {"path": "./_output/result.parquet", "docs": "d"}},
            },
        )
        _commit(work)
        taken = snapshot.make(user).snapshot
        (was,) = taken.inputs
        assert was["id"] == "acme/maker"
        assert was["location"]["commit"] == of_maker.commit
        assert was["snapshot"] == of_maker.made_at
        assert was["pinned_hash"].startswith("sha256:")
        assert snapshot.read(taken.path).inputs == taken.inputs
        jsonschema.validate(
            json.loads(taken.path.read_text(encoding="utf-8")), json.loads(snapshot.schema_path().read_text(encoding="utf-8"))
        )

    def test_a_pipeline_with_no_lockfile_has_no_inputs(self, maker):
        taken = snapshot.make(maker).snapshot
        assert taken.inputs == [] and "inputs" not in json.loads(taken.path.read_text(encoding="utf-8"))

    def test_a_lockfile_that_cannot_be_read_stops_it(self, maker):
        (maker / "chartbook.lock").write_text("not json", encoding="utf-8", newline="\n")
        with pytest.raises(SnapshotError, match="Cannot read"):
            snapshot.make(maker)

    def test_one_that_follows_a_build_replaces_one_that_took_its_owners_word(self, maker):
        """The same bytes, and now ChartBook saw them built."""
        first = snapshot.make(maker)
        second = snapshot.make(maker, built_by_run=True)
        assert second.made and second.snapshot.built_by_run
        assert second.snapshot.content() == first.snapshot.content()
        assert snapshot.newest_for(maker)[0] == second.snapshot
        # ...and after that, nothing changed is nothing made, either way
        assert not snapshot.make(maker, built_by_run=True).made
        assert not snapshot.make(maker).made


class TestFinding:
    def test_at_the_commit_the_folder_is_on(self, maker):
        taken = snapshot.make(maker).snapshot
        found, code = snapshot.newest_for(maker)
        assert found == taken
        assert (code.commit, code.subdirectory) == (taken.commit, "maker")

    def test_none(self, maker):
        found, code = snapshot.newest_for(maker)
        assert found is None and code.subdirectory == "maker"

    def test_at_the_nearest_commit_before(self, maker, work):
        """Its owner is three commits past the last build they declared ready."""
        taken = snapshot.make(maker).snapshot
        for number in range(3):
            (maker / "pull.py").write_text(f"print({number})\n", encoding="utf-8", newline="\n")
            _commit(work)
        found, code = snapshot.newest_for(maker)
        assert found == taken and code.commit != taken.commit

    def test_the_newer_of_two_commits(self, maker, work):
        snapshot.make(maker)
        (maker / "pull.py").write_text("print('new')\n", encoding="utf-8", newline="\n")
        _commit(work)
        _build(maker, rates=b"rates-2")
        second = snapshot.make(maker).snapshot
        (maker / "pull.py").write_text("print('newer')\n", encoding="utf-8", newline="\n")
        _commit(work)
        assert snapshot.newest_for(maker)[0] == second

    def test_one_made_on_another_branch_is_not_found(self, maker, work):
        first = snapshot.make(maker).snapshot
        _git(work, "checkout", "--quiet", "-b", "experiment")
        (maker / "pull.py").write_text("print('experiment')\n", encoding="utf-8", newline="\n")
        _commit(work)
        _build(maker, rates=b"experimental")
        on_branch = snapshot.make(maker).snapshot
        assert snapshot.newest_for(maker)[0] == on_branch
        _git(work, "checkout", "--quiet", "main")
        assert snapshot.newest_for(maker)[0] == first

    def test_another_pipelines_at_the_same_commit_is_not_this_ones(self, maker, work):
        other = _manifest(work / "other", {"dataframes": {"x": {"path": "./x.parquet", "docs": "d"}}})
        (other / "x.parquet").write_bytes(b"x")
        _commit(work)
        snapshot.make(other)
        assert snapshot.newest_for(maker)[0] is None

    def test_from_another_clone_of_the_repository(self, maker, work, tmp_path_factory):
        """A commit is the same commit wherever it is checked out."""
        taken = snapshot.make(maker).snapshot
        elsewhere = tmp_path_factory.mktemp("clone").resolve() / "copy"
        _git(work, "clone", "--quiet", str(work), str(elsewhere))
        assert snapshot.newest_for(elsewhere / "maker")[0] == taken

    def test_a_folder_that_is_not_in_git(self, work):
        (work / "loose").mkdir()
        with pytest.raises(SnapshotError, match="is not in a git repository"):
            snapshot.newest_for(work / "loose")

    def test_a_folder_that_is_not_there(self, work):
        with pytest.raises(SnapshotError, match="there is no folder at"):
            snapshot.newest_for(work / "gone")


class TestPinning:
    """``pin`` and ``update`` take from a snapshot, and never from the folder."""

    def test_pin_takes_the_snapshot(self, user, maker, work):
        taken = snapshot.make(maker).snapshot
        report = lock.pin(user)
        assert _statuses(report) == {"rates": "pinned", "chart/curve": "pinned"}
        assert report.problems == [] and report.written
        assert report.snapshots == {"acme/maker": taken}

        locked = lock.read_lock(user)
        (listed,) = locked.dependencies
        assert listed["location"] == {"kind": "path", "path": "../maker", "commit": taken.commit}
        assert listed["snapshot"] == taken.made_at
        assert locked.hashes() == taken.asset_hashes()
        jsonschema.validate(
            json.loads((user / lock.LOCK_FILE).read_text(encoding="utf-8")),
            json.loads(lock.schema_path().read_text(encoding="utf-8")),
        )

    def test_the_folder_is_not_read(self, user, maker):
        """Half-built, emptied or rewritten since: what is pinned is the snapshot."""
        taken = snapshot.make(maker).snapshot
        (maker / "_data" / "rates.parquet").write_bytes(b"half way through a rebuild")
        (maker / "_output" / "curve.html").unlink()
        report = lock.pin(user)
        assert _statuses(report) == {"rates": "pinned", "chart/curve": "pinned"}
        assert lock.read_lock(user).hashes() == taken.asset_hashes()

    def test_code_reads_the_snapshot(self, user, maker, monkeypatch):
        snapshot.make(maker)
        lock.pin(user)
        (maker / "_data" / "rates.parquet").write_bytes(b"rewritten since")
        monkeypatch.chdir(user)
        path = data.path("maker:rates")
        assert path.read_bytes() == b"rates-1"
        assert default_store().root in path.parents

    def test_it_goes_by_the_name_it_is_declared_under(self, maker, work):
        """The maker calls itself acme/maker. This pipeline calls it upstream."""
        other = _manifest(work / "other", {"dependencies": {"upstream": {"path": "../maker"}}})
        _commit(work)
        snapshot.make(maker)
        lock.pin(other)
        locked = lock.read_lock(other)
        assert sorted(locked.assets) == ["upstream:chart/curve", "upstream:rates"]
        assert locked.assets["upstream:rates"]["pipeline"] == "upstream"
        assert locked.assets["upstream:rates"]["ref"] == {
            "pipeline": "upstream",
            "kind": "dataframe",
            "name": "rates",
        }

    def test_with_no_snapshot_nothing_can_be_pinned(self, user, maker, work):
        commit = _git(work, "rev-parse", "HEAD")
        report = lock.pin(user)
        (problem,) = report.problems
        assert problem.status == "no_snapshot" and problem.dependency == "acme/maker"
        assert problem.detail == (
            f"it has no snapshot at or before {commit[:7]}, the commit its folder is "
            f"on. In {maker.resolve()}: commit, then run `chartbook snapshot`"
        )
        assert lock.read_lock(user).hashes() == set()

    def test_a_folder_that_is_not_in_git_has_none(self, work):
        loose = _manifest(work / "loose", {"dataframes": {"x": {"path": "./x.parquet", "docs": "d"}}})
        (loose / "x.parquet").write_bytes(b"x")
        user = _manifest(work / "user", {"dependencies": {"loose": {"path": "../loose"}}})
        (problem,) = lock.pin(user).problems
        assert problem.status == "no_snapshot"
        assert "is not in a git repository" in problem.detail

    def test_pin_again_changes_nothing(self, user, maker):
        snapshot.make(maker)
        lock.pin(user)
        before = (user / lock.LOCK_FILE).read_bytes()
        report = lock.pin(user)
        assert _statuses(report) == {"rates": "kept", "chart/curve": "kept"}
        assert not report.written and (user / lock.LOCK_FILE).read_bytes() == before

    def test_pin_says_what_a_newer_snapshot_would_change_and_stays(self, user, maker):
        snapshot.make(maker)
        lock.pin(user)
        before = (user / lock.LOCK_FILE).read_bytes()
        _build(maker, rates=b"rates-2")
        snapshot.make(maker)
        report = lock.pin(user)
        assert _statuses(report) == {"rates": "stale", "chart/curve": "kept"}
        assert (user / lock.LOCK_FILE).read_bytes() == before

    def test_pin_says_a_newer_snapshot_no_longer_declares_a_pinned_asset(self, user, maker, work):
        """Found by a hunt: an asset renamed upstream was `1 already pinned`, and the update then dropped it."""
        snapshot.make(maker)
        lock.pin(user)
        _manifest(
            maker,
            {
                "project": {"id": "acme/maker"},
                "dataframes": {"yields": {"path": "./_data/rates.parquet", "docs": "d"}},
                "charts": {"curve": {"path": "./_output/curve.html", "depends_on": ["dataframe/yields"], "docs": "d", "lock": True}},
            },
        )
        _commit(work)
        snapshot.make(maker)
        report = lock.pin(user)
        assert _statuses(report) == {"rates": "stale", "chart/curve": "kept"}
        (stale,) = [e for e in report.events if e.status == "stale"]
        assert stale.detail == "the newest snapshot here no longer declares it"

    def test_a_rebuild_with_no_snapshot_is_not_seen_by_pin_or_update(self, user, maker):
        snapshot.make(maker)
        lock.pin(user)
        _build(maker, rates=b"rates-2", curve=b"curve-2")
        assert _statuses(lock.pin(user)) == {"rates": "kept", "chart/curve": "kept"}
        moved = lock.update(user)
        assert _statuses(moved) == {"rates": "kept", "chart/curve": "kept"}
        assert not moved.written

    def test_update_moves_to_the_newest(self, user, maker, work):
        first = snapshot.make(maker).snapshot
        lock.pin(user)
        (maker / "pull.py").write_text("print('new code')\n", encoding="utf-8", newline="\n")
        _commit(work)
        _build(maker, rates=b"rates-2")
        second = snapshot.make(maker).snapshot

        report = lock.update(user)
        assert _statuses(report) == {"rates": "moved", "chart/curve": "kept"}
        (moved,) = [e for e in report.events if e.status == "moved"]
        assert (moved.old, moved.new) == (first.content()["rates"], second.content()["rates"])
        (listed,) = lock.read_lock(user).dependencies
        assert listed["location"]["commit"] == second.commit != first.commit
        assert listed["snapshot"] == second.made_at

    def test_update_brings_what_the_newer_one_added_and_drops_what_it_lost(
        self, user, maker, work
    ):
        snapshot.make(maker)
        lock.pin(user)
        _manifest(
            maker,
            {
                "project": {"id": "acme/maker"},
                "dataframes": {
                    "rates": {"path": "./_data/rates.parquet", "docs": "d"},
                    "spreads": {"path": "./_data/spreads.parquet", "docs": "d"},
                },
            },
        )
        (maker / "_data" / "spreads.parquet").write_bytes(b"spreads")
        _commit(work)
        snapshot.make(maker)
        report = lock.update(user)
        assert _statuses(report) == {"rates": "kept", "spreads": "pinned", "chart/curve": "dropped"}
        assert sorted(lock.read_lock(user).assets) == ["acme/maker:rates", "acme/maker:spreads"]

    def test_what_the_newer_one_did_not_build_is_let_go(self, user, maker):
        """A pin from an older snapshot does not belong beside a newer one's commit."""
        snapshot.make(maker)
        lock.pin(user)
        (maker / "_output" / "curve.html").unlink()
        (maker / "_data" / "rates.parquet").write_bytes(b"rates-2")
        snapshot.make(maker)
        report = lock.update(user)
        assert _statuses(report) == {"rates": "moved", "chart/curve": "let_go"}
        assert "content_hash" not in lock.read_lock(user).assets["acme/maker:chart/curve"]

    def test_one_snapshot_whole(self, user, maker):
        """`pin` does not take one asset from a newer snapshot and leave the rest."""
        (maker / "_output" / "curve.html").unlink()
        snapshot.make(maker)
        lock.pin(user)
        _build(maker)  # the chart is built now, and declared ready
        snapshot.make(maker)
        report = lock.pin(user)
        assert _statuses(report) == {"rates": "kept", "chart/curve": "not_built"}
        assert _statuses(lock.update(user)) == {"rates": "kept", "chart/curve": "pinned"}

    def test_a_folder_that_has_gone_is_no_trouble_for_pin(self, user, maker, work):
        snapshot.make(maker)
        lock.pin(user)
        os.rename(maker, work / "moved_away")
        report = lock.pin(user)
        assert report.problems == []
        assert _statuses(report) == {"rates": "kept", "chart/curve": "kept"}

        # For an update it is: there is nowhere to look for something newer
        moved = lock.update(user)
        assert [e.status for e in moved.problems] == ["no_snapshot"]
        assert lock.read_lock(user).hashes()  # and the pins are kept

    def test_what_the_store_has_lost_is_reported(self, user, maker):
        taken = snapshot.make(maker).snapshot
        lock.pin(user)
        default_store().delete(taken.content()["rates"])
        report = lock.pin(user)
        assert _statuses(report) == {"rates": "lost", "chart/curve": "kept"}
        assert len(report.problems) == 1

    def test_update_to_a_snapshot_the_store_has_lost_part_of_moves_nothing(self, user, maker):
        """Found by a reviewer: the lockfile once named the new snapshot
        beside the old asset's bytes. A snapshot is taken whole or not at all."""
        first = snapshot.make(maker).snapshot
        lock.pin(user)
        before = (user / lock.LOCK_FILE).read_bytes()
        _build(maker, rates=b"rates-2")
        second = snapshot.make(maker).snapshot
        default_store().delete(second.content()["rates"])

        report = lock.update(user)
        assert _statuses(report) == {"rates": "lost", "chart/curve": "kept"}
        assert len(report.problems) == 1
        assert report.absent_said["acme/maker"][0].startswith(f"not moved: its newest snapshot, at {second.commit[:7]}, is in ")
        assert not report.written and (user / lock.LOCK_FILE).read_bytes() == before
        (listed,) = lock.read_lock(user).dependencies
        assert listed["location"]["commit"] == first.commit and listed["snapshot"] == first.made_at

    def test_moving_the_dependency_to_another_folder_is_followed_by_update_not_pin(
        self, user, maker, work
    ):
        snapshot.make(maker)
        lock.pin(user)
        other = _manifest(work / "elsewhere", {"project": {"id": "acme/maker"}, "dataframes": {"rates": {"path": "./_data/rates.parquet", "docs": "d"}}})
        _build(other, rates=b"elsewhere")
        _commit(work)
        snapshot.make(other)
        _manifest(user, {"project": {"id": "acme/user"}, "dependencies": {"acme/maker": {"path": "../elsewhere"}}})

        report = lock.pin(user)
        assert [e.status for e in report.events if e.asset is None] == ["relocated"]
        # It says what the new folder's snapshot would change (it has no chart), and stays put
        assert _statuses(report) == {"rates": "stale", "chart/curve": "stale"}
        (listed,) = lock.read_lock(user).dependencies
        assert listed["location"]["path"] == "../maker"  # still where the pins came from

        moved = lock.update(user)
        assert _statuses(moved) == {"rates": "moved", "chart/curve": "dropped"}
        (listed,) = lock.read_lock(user).dependencies
        assert listed["location"]["path"] == "../elsewhere"

    def test_the_index_names_the_snapshot(self, user, maker):
        taken = snapshot.make(maker).snapshot
        lock.pin(user)
        built = index.build_index(load_manifest(user))
        (dependency,) = built["records"][0]["dependencies"]
        assert dependency["location"]["commit"] == taken.commit
        assert dependency["snapshot"] == taken.made_at
        jsonschema.validate(
            built["records"][0], json.loads(index.schema_path("Pipeline").read_text(encoding="utf-8"))
        )


class TestAPinThatNamesNoSnapshot:
    """A lockfile from before every pin came from a snapshot, or changed by hand: a pin with no commit."""

    def test_pin_leaves_it_and_update_moves_to_a_snapshot(self, user, maker):
        snapshot.make(maker)
        lock.pin(user)
        name_no_snapshot(user, "acme/maker")
        _build(maker, rates=b"rates-2")
        taken = snapshot.make(maker).snapshot

        report = lock.pin(user)
        assert _statuses(report) == {"rates": "stale", "chart/curve": "kept"}
        assert "commit" not in lock.read_lock(user).dependencies[0]["location"]

        assert _statuses(lock.update(user)) == {"rates": "moved", "chart/curve": "kept"}
        (listed,) = lock.read_lock(user).dependencies
        assert listed["location"]["commit"] == taken.commit and listed["snapshot"] == taken.made_at


OLD = "2026-01-01T00:00:00.000000Z"  # long before any keep window
OLDER = "2025-12-01T00:00:00.000000Z"


def _plan(store, pinned=(), noted=(), keep_days=30):
    return snapshot.plan_removals(store, set(pinned), set(noted), keep_days=keep_days)


class TestKeeping:
    def test_a_new_snapshot_keeps_its_objects_from_being_cleared(self, maker):
        """Nothing pins it yet. It was declared ready, and that is enough."""
        taken = snapshot.make(maker).snapshot
        store = default_store()
        plan = lock.plan_gc(store, recent_seconds=0)
        assert plan.delete == [] and plan.kept == 4  # two assets, the index, the documents
        assert plan.snapshots_delete == []
        assert [why for _, why in plan.snapshots_kept] == ["it is the newest of its pipeline"]
        assert snapshot.all_hashes(store) == taken.hashes()

    def test_uncommitted_reads_a_path_git_would_quote(self, work):
        """A space or an accent in a folder name; the lockfile still does not count."""
        directory = _manifest(work / "my données", {"dataframes": {"x": {"path": "./x.parquet", "docs": "d"}}})
        (directory / "x.parquet").write_bytes(b"x")
        (work / ".gitignore").write_text("_data/\n_output/\n", encoding="utf-8", newline="\n")
        _git(work, "init", "--quiet", "-b", "main")
        _git(work, "add", "-A")
        _git(work, "commit", "--quiet", "-m", "Work")
        (directory / "chartbook.lock").write_text("{}", encoding="utf-8", newline="\n")
        (directory / "new file.txt").write_text("new", encoding="utf-8", newline="\n")
        assert snapshot.uncommitted(directory) == ["?? my données/chartbook.lock", "?? my données/new file.txt"]
        assert snapshot.uncommitted(directory, ignoring=("chartbook.lock",)) == ["?? my données/new file.txt"]
        # A rename shows both names
        _git(work, "add", "-A")
        _git(work, "commit", "--quiet", "-m", "More")
        _git(work, "mv", "my données/new file.txt", "my données/renamed.txt")
        assert snapshot.uncommitted(directory) == ["R  my données/new file.txt -> my données/renamed.txt"]

    def test_the_folder_a_snapshot_came_from_is_noted(self, maker, work):
        taken = snapshot.make(maker).snapshot
        assert snapshot.origins(default_store(), taken) == [work]
        snapshot.make(maker)  # again, with nothing changed: noted once
        assert _origins_note(taken).read_text(encoding="utf-8").splitlines() == [str(work)]

    @pytest.mark.parametrize("made", ["a folder", "a link to itself"])
    def test_something_else_where_the_note_of_the_folder_belongs_stops_it_before_a_record_is_written(self, maker, work, made):
        """The note is added to after the record is written: with a folder in its place the snapshot was made, and the command
        then ended on ``[Errno 21] Is a directory``, exit 1, as if none had been."""
        from tests.fixtures import symlinks_work

        first = snapshot.make(maker).snapshot
        (maker / "more.txt").write_text("more\n", encoding="utf-8")
        commit = _commit(work)
        note = default_store().origins_file(commit, snapshot.record_name(first.subdirectory))
        note.parent.mkdir(parents=True, exist_ok=True)
        if made == "a folder":
            note.mkdir()
        elif not symlinks_work():
            pytest.skip("this user may not make a symlink here (Windows without Developer Mode)")
        else:
            note.symlink_to(note.name)
        with pytest.raises(snapshot.SnapshotError) as said:
            snapshot.make(maker)
        assert str(said.value).startswith(f"No snapshot was made: {note}, the store's note of the folders") and "Move it away" in str(said.value)
        assert [taken.commit for taken in snapshot.readable_snapshots(default_store())[0]] == [first.commit]
        note.rmdir() if made == "a folder" else note.unlink()
        assert snapshot.make(maker).snapshot.commit == commit


class TestClearingOldSnapshots:
    """Which snapshots `chartbook store gc` keeps, and which it lets go."""

    @pytest.fixture
    def three(self, maker):
        """Three snapshots of ``maker``, oldest first; the first two long ago."""
        first = snapshot.make(maker, made_at=OLDER).snapshot
        _build(maker, rates=b"rates-2")
        second = snapshot.make(maker, made_at=OLD).snapshot
        _build(maker, rates=b"rates-3")
        third = snapshot.make(maker).snapshot
        return first, second, third

    def test_a_snapshot_from_a_checkout_that_is_gone_is_judged_like_any_other(self, three, tmp_path):
        """Found by a reviewer: a first design kept every such snapshot, and a
        CI runner's checkout is gone the moment the job ends."""
        first, second, third = three
        _origins_note(third).write_text(str(tmp_path / "ci-runner-checkout") + "\n", encoding="utf-8", newline="\n")
        plan = _plan(default_store())
        assert [t for t, _ in plan.remove] == [first, second]
        assert [t for t, _ in plan.keep] == [third]

    def test_a_record_dated_ahead_does_not_take_the_newest_snapshots_labels(self, work, tmp_path):
        """gc reads the labels of the newest snapshot that is not dated after now."""
        import dataclasses

        directory = _manifest(work / "forecast", {"project": {"id": "acme/forecast"}, "models": {"m": {"path": "./_output/m.json"}}})
        (directory / "_output").mkdir()
        (directory / "_output" / "m.json").write_bytes(b"v1")
        _commit(work)
        first = snapshot.make(directory, made_at=OLDER).snapshot
        version = first.assets["model/m"]["content_hash"].split(":", 1)[1][:12]
        _manifest(directory, {"project": {"id": "acme/forecast"}, "models": {"m": {"path": "./_output/m.json", "aliases": {"champion": version}}}})
        _commit(work)
        (directory / "_output" / "m.json").write_bytes(b"v2")
        newest = snapshot.make(directory).snapshot
        snapshot._write(dataclasses.replace(newest, made_at="2099-01-01T00:00:00.000000Z", labels={}), default_store())
        for taken in snapshot.all_snapshots(default_store()):
            _origins_note(taken).write_text(str(tmp_path / "elsewhere") + "\n", encoding="utf-8", newline="\n")
        assert (first, "a label points at a version in it") in _plan(default_store(), keep_days=7).keep

    def test_a_clock_behind_does_not_remove_a_new_snapshot(self, maker, tmp_path):
        """A store shared with a machine whose clock is ahead: what it just made stays."""
        from datetime import datetime, timedelta, timezone

        taken = snapshot.make(maker).snapshot
        _origins_note(taken).write_text(str(tmp_path / "elsewhere") + "\n", encoding="utf-8", newline="\n")
        behind = datetime.now(timezone.utc) - timedelta(minutes=15)
        plan = snapshot.plan_removals(default_store(), set(), set(), keep_days=7, now=behind)
        assert plan.remove == [] and plan.keep == [(taken, "it is dated after now, by less than 7 days")]

    def test_labels_travel_with_snapshots(self, work, tmp_path):
        """A label given on one machine is known to gc on another, through
        the snapshots made after it."""
        directory = _manifest(
            work / "forecast",
            {"project": {"id": "acme/forecast"}, "models": {"m": {"path": "./_output/m.json"}}},
        )
        (directory / "_output").mkdir()
        (directory / "_output" / "m.json").write_bytes(b"v1")
        _commit(work)
        first = snapshot.make(directory, made_at=OLDER).snapshot
        assert first.labels == {}
        version = first.assets["model/m"]["content_hash"].split(":", 1)[1][:12]
        (directory / "_output" / "m.json").write_bytes(b"v2")
        snapshot.make(directory, made_at=OLD)
        # The owner labels the first version, commits, and makes another snapshot
        _manifest(
            directory,
            {"project": {"id": "acme/forecast"}, "models": {"m": {"path": "./_output/m.json", "aliases": {"champion": version}}}},
        )
        _commit(work)
        (directory / "_output" / "m.json").write_bytes(b"v3")
        third = snapshot.make(directory).snapshot
        assert third.labels == {"model/m": {"champion": version}}
        assert snapshot.read(third.path).labels == {"model/m": {"champion": version}}
        # Another machine: the folder is not here. The label still keeps the first.
        for taken in snapshot.all_snapshots(default_store()):
            _origins_note(taken).write_text(str(tmp_path / "elsewhere") + "\n", encoding="utf-8", newline="\n")
        plan = _plan(default_store())
        assert (first, "a label points at a version in it") in plan.keep
        assert [t.made_at for t, _ in plan.remove] == [OLD]
        # The owner takes the label away and makes another snapshot: the
        # version is released. Only the newest snapshot's labels count.
        _manifest(
            directory,
            {"project": {"id": "acme/forecast"}, "models": {"m": {"path": "./_output/m.json"}}},
        )
        _commit(work)
        (directory / "_output" / "m.json").write_bytes(b"v4")
        fourth = snapshot.make(directory).snapshot
        assert fourth.labels == {}
        _origins_note(fourth).write_text(str(tmp_path / "elsewhere") + "\n", encoding="utf-8", newline="\n")
        plan = _plan(default_store())
        assert {t.made_at for t, _ in plan.remove} == {OLDER, OLD}

    def test_the_remedy_for_a_pin_lost_from_a_snapshot_names_the_snapshot(self, maker, user):
        snapshot.make(maker)
        store = default_store()
        report = lock.pin(user, store)
        content_hash = next(iter(report.events)).new or [e.new for e in report.events if e.new][0]
        store.delete(content_hash)
        ways = lock.verify(user, store).not_in_store["acme/maker"]
        # The store has the snapshot it was pinned from: that one is the pin, and no other build stands in for it
        assert "    chartbook snapshot" in ways and not any("--update" in line for line in ways), "there is no other to move to"
        assert not any("build it yourself" in line for line in ways)

    @pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a store this user cannot write")
    def test_pinning_from_a_snapshot_needs_no_write_to_the_store(self, maker, user):
        """A store a team shares, read-only for everyone but its owner."""
        snapshot.make(maker)
        store = default_store()
        modes = {}
        for path in [store.root, *store.root.rglob("*")]:
            if path.is_dir():
                modes[path] = path.stat().st_mode
                os.chmod(path, 0o555)
        try:
            report = lock.pin(user, store)
        finally:
            for path, mode in modes.items():
                os.chmod(path, mode)
        assert report.written and (user / lock.LOCK_FILE).exists()
        assert set(_statuses(report).values()) == {"pinned"}
        assert "is read-only for you, so its owner cannot see that acme/user uses it, and `chartbook store gc` there could clear" in report.unrooted
        assert lock.verify(user, store).problems == []

    def test_the_newest_is_kept_and_old_unpinned_ones_may_go(self, three):
        first, second, third = three
        plan = _plan(default_store())
        assert [t for t, _ in plan.keep] == [third]
        assert [(t, why) for t, why in plan.remove] == [
            (first, "no project uses it, it is not the newest, and it is older than 30 days"),
            (second, "no project uses it, it is not the newest, and it is older than 30 days"),
        ]

    def test_a_recent_one_is_kept(self, maker):
        snapshot.make(maker, made_at=OLD)
        _build(maker, rates=b"rates-2")
        recent = snapshot.make(maker).snapshot  # now
        _build(maker, rates=b"rates-3")
        snapshot.make(maker)
        plan = _plan(default_store())
        assert (recent, "it was made in the last 30 days") in plan.keep
        assert len(plan.remove) == 1
        # ...unless the window is shorter
        assert len(_plan(default_store(), keep_days=0).remove) == 2

    def test_one_a_project_uses_is_kept(self, three, user):
        first, second, third = three
        plan = _plan(default_store(), pinned={(first.commit, first.made_at)})
        assert (first, "a project uses it") in plan.keep
        assert [t for t, _ in plan.remove] == [second]

    def test_one_holding_what_a_note_names_by_hash_alone_is_kept(self, three):
        """A note from before notes named their snapshots names objects only."""
        first, second, third = three
        plan = _plan(default_store(), noted={first.content()["rates"]})
        assert (first, "a project uses what it holds") in plan.keep
        assert [t for t, _ in plan.remove] == [second]

    def test_one_a_label_points_into_is_kept(self, work):
        """The manifest in the folder the snapshots came from says which."""
        directory = _manifest(
            work / "forecast",
            {"project": {"id": "acme/forecast"}, "models": {"m": {"path": "./_output/m.json"}}},
        )
        (directory / "_output").mkdir()
        (directory / "_output" / "m.json").write_bytes(b"v1")
        _commit(work)
        first = snapshot.make(directory, made_at=OLDER).snapshot
        (directory / "_output" / "m.json").write_bytes(b"v2")
        second = snapshot.make(directory, made_at=OLD).snapshot
        (directory / "_output" / "m.json").write_bytes(b"v3")
        snapshot.make(directory)

        # The label is added afterwards and not committed: the manifest is
        # read as it is, since a label is what someone is relying on now
        champion = first.content()["model/m"].split(":")[1][:12]
        _manifest(
            directory,
            {
                "project": {"id": "acme/forecast"},
                "models": {"m": {"path": "./_output/m.json", "aliases": {"champion": champion}}},
            },
        )
        plan = _plan(default_store())
        assert (first, "a label points at a version in it") in plan.keep
        assert [t for t, _ in plan.remove] == [second]

    def test_a_folder_that_is_gone_says_nothing_about_labels(self, three, work):
        first, second, third = three
        os.rename(work / "maker", work / "moved")
        plan = _plan(default_store())
        assert [t for t, _ in plan.remove] == [first, second]

    def test_pipelines_are_kept_apart(self, three, work):
        other = _manifest(work / "other", {"dataframes": {"x": {"path": "./x.parquet", "docs": "d"}}})
        (other / "x.parquet").write_bytes(b"x")
        _commit(work)
        only = snapshot.make(other, made_at=OLDER).snapshot
        plan = _plan(default_store())
        assert (only, "it is the newest of its pipeline") in plan.keep

    @pytest.mark.parametrize("complete", [True, False], ids=["a complete one", "an increment on the first"])
    def test_a_pin_that_lands_while_someone_is_deciding_is_honoured(self, user, maker, work, complete):
        """Found by a reviewer: the plan was made before the yes, and run after.

        A `pin` in between took the old snapshot (the folder was checked out
        at that commit), and the removal then took the pin's only bytes.
        Where the snapshot the pin took is kept as an increment on the
        first, the first stays too: it keeps the rest of that one's files.
        """
        first = snapshot.make(maker, made_at=OLDER).snapshot
        (maker / "pull.py").write_text("print(1)\n", encoding="utf-8", newline="\n")
        second_commit = _commit(work)
        _build(maker, rates=b"rates-2")
        second = snapshot.make(maker, made_at=OLD, complete=complete).snapshot
        (maker / "pull.py").write_text("print(2)\n", encoding="utf-8", newline="\n")
        _commit(work)
        _build(maker, rates=b"rates-3")
        snapshot.make(maker, complete=True)  # complete: neither of the two before it is then kept for it
        store = default_store()
        assert (store.builds_on(second.path) is None) is complete
        plan = lock.plan_gc(store, recent_seconds=0)
        assert [t for t, _ in plan.snapshots_delete] == [first, second]

        # ...the user says yes slowly, and meanwhile a pin lands on `second`
        _git(work, "checkout", "--quiet", second_commit)
        report = lock.pin(user)
        _git(work, "checkout", "--quiet", "main")
        assert report.snapshots["acme/maker"] == second
        removed_snapshots, removed = lock.run_gc(plan, store)
        assert removed_snapshots == (1 if complete else 0) and second.path.exists() and first.path.exists() is not complete
        for content_hash in second.hashes():
            assert store.has(content_hash)
        assert default_store().holes_of(second.path) == []

    def test_the_newest_a_branch_or_tag_can_pin_from_is_kept(self, maker, work):
        """A release branch's last snapshot is what its users pin; it stays."""
        release = snapshot.make(maker, made_at=OLDER).snapshot
        _git(work, "tag", "v1")
        (maker / "pull.py").write_text("print('main moves on')\n", encoding="utf-8", newline="\n")
        _commit(work)
        _build(maker, rates=b"rates-2")
        snapshot.make(maker)
        plan = _plan(default_store())
        assert (release, "it is the newest a branch or tag can pin from") in plan.keep
        assert plan.remove == []
        # ...and not once the tag is gone
        _git(work, "tag", "-d", "v1")
        plan = _plan(default_store())
        assert [t for t, _ in plan.remove] == [release]

    def test_a_label_too_short_to_name_a_version_keeps_nothing(self, work):
        directory = _manifest(
            work / "forecast",
            {"project": {"id": "acme/forecast"}, "models": {"m": {"path": "./_output/m.json", "aliases": {"champion": "7f3a"}}}},
        )
        (directory / "_output").mkdir()
        (directory / "_output" / "m.json").write_bytes(b"v1")
        _commit(work)
        first = snapshot.make(directory, made_at=OLDER).snapshot
        (directory / "_output" / "m.json").write_bytes(b"v2")
        snapshot.make(directory)
        assert [t for t, _ in _plan(default_store()).remove] == [first]

    def test_a_line_in_origins_that_is_not_a_folder_says_nothing(self, three):
        first, second, third = three
        note = _origins_note(third)
        note.write_text("relative/thing\n" + note.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        assert all(path.is_absolute() for path in snapshot.origins(default_store(), third))
        plan = _plan(default_store())  # no crash, and the same answer
        assert [t for t, _ in plan.remove] == [first, second]

    def test_removing_a_snapshot_leaves_one_being_made_alone(self, maker, work):
        """Another process is making a snapshot: its folder has files and no record yet, and it may keep files in an older one."""
        first = snapshot.make(maker, made_at=OLDER).snapshot
        (maker / "pull.py").write_text("print(1)\n", encoding="utf-8", newline="\n")
        _commit(work)
        _build(maker, rates=b"rates-2")
        snapshot.make(maker, complete=True)  # complete, so that the first is one gc removes, and not one the newest builds on
        store = default_store()
        being_made = store.pipeline_path("acme/maker") / "2026-10-28T120000Z_0123456789ab"
        (being_made / "_data").mkdir(parents=True)
        (being_made / "_data" / "rates.parquet").write_bytes(b"rates-9")
        lock.run_gc(lock.plan_gc(store, recent_seconds=0), store)
        assert first.path.exists()
        assert (being_made / "_data" / "rates.parquet").read_bytes() == b"rates-9"
        shutil.rmtree(being_made)
        lock.run_gc(lock.plan_gc(store, recent_seconds=0), store)
        assert not first.path.exists() and not _origins_note(first).exists()

    def test_gc_removes_the_record_and_then_what_only_it_named(self, three):
        first, second, third = three
        store = default_store()
        plan = lock.plan_gc(store, recent_seconds=0)
        assert [t for t, _ in plan.snapshots_delete] == [first, second]
        gone = (first.hashes() | second.hashes()) - third.hashes()
        assert {first.content()["rates"], second.content()["rates"]} <= gone
        assert {h for h, _ in plan.delete} == gone  # the chart, and documents alike, are shared with the third
        lock.run_gc(plan, store)
        assert not first.path.exists() and not second.path.exists() and third.path.exists()
        assert all(not store.has(h) for h in gone)
        assert store.has(third.content()["rates"]) and store.has(third.content()["chart/curve"])
        assert snapshot.all_snapshots(store) == [third]

    def test_removing_the_last_record_at_a_commit_removes_its_folders(self, three, work):
        first, second, third = three
        (maker_dir,) = [work / "maker"]
        # Move on a commit so the old ones are alone at theirs
        store = default_store()
        plan = lock.plan_gc(store, recent_seconds=0)
        lock.run_gc(plan, store)
        # Its folder goes whole: every snapshot holds its own files, and no later one keeps any in it
        folder = first.path.parent.parent
        assert not first.path.exists()
        assert not folder.exists() and not second.path.parent.parent.exists()
        assert not list(store.root.rglob("CLEARED.txt"))
        assert third.path.exists() and _origins_note(third).exists()

    def test_the_command(self, three, monkeypatch):
        first, second, third = three
        result = CliRunner().invoke(main, ["store", "gc", "--dry-run"])
        assert result.exit_code == 0, result.output
        said = result.output
        assert said.startswith("Stores\n  default   yours\n\nKept: 1 snapshot, ") and "\n  1  the newest of its pipeline\n" in said
        # What only they hold goes with their folders, though it was stored a moment ago: a snapshot's
        # folder goes whole, and an object is spared for being new only where something of it stays.
        # One line says both, with the one size of all that goes
        plan = lock.plan_gc(default_store())
        assert {h for h, _ in plan.delete} == (first.hashes() | second.hashes()) - third.hashes() and plan.recent == []
        freed = _format_bytes(plan.freed_bytes)
        assert said.endswith(
            f"\nCan go: 2 snapshots, {freed}\n  default   acme/maker   2 snapshots   {freed}\n"
            "No project uses these, and each pipeline keeps a newer one.\n\nDry run: nothing was moved.\n"
        )
        # Which they are, and why, a line each
        told = CliRunner().invoke(main, ["store", "gc", "--dry-run", "--verbose"]).output.split("Can go: ")[1]
        for taken, made in ((first, "2025-12-01 00:00"), (second, "2026-01-01 00:00")):
            (line,) = [line for line in told.splitlines() if made in line]
            assert taken.commit[:7] in line and line.endswith("no project uses it, it is not the newest, and it is older than 7 days")
        assert first.path.exists()  # a dry run

        kept = CliRunner().invoke(main, ["store", "gc", "--dry-run", "--keep-days", "100000"])
        assert "Can go:" not in kept.output and kept.output.endswith("\nNothing can go.\n")
        assert "\n  2  made in the last 100000 days\n" in kept.output

        done = CliRunner().invoke(main, ["store", "gc", "--yes"])
        assert done.exit_code == 0, done.output
        assert done.output.splitlines()[-2:] == [f"Moved 2 snapshots, {freed}. To put them back:", "  chartbook store gc --undo"]
        assert not first.path.exists() and third.path.exists()
        assert not first.path.parent.parent.exists() and not second.path.parent.parent.exists()  # no folder left behind
        assert snapshot.all_snapshots(default_store()) == [third]

    def test_dry_run_says_the_stray_files_a_real_gc_removes(self, maker, monkeypatch):
        """A sync service's copy beside a kept snapshot: dry-run used to say nothing, and the real gc removed it."""
        import time
        import types

        kept = snapshot.make(maker).snapshot
        stray = Path(kept.path).parent.parent / "README (1).md"
        stray.write_text("copy", encoding="utf-8", newline="\n")
        # An hour on: the sweep asks mtime and ctime, and creating the file sets ctime to now
        later = time.time() + store_module.PENDING_SECONDS + 1
        clock = types.SimpleNamespace(**{name: getattr(time, name) for name in dir(time) if not name.startswith("_")})
        clock.time = lambda: later
        monkeypatch.setattr(store_module, "time", clock)
        store = default_store()
        name = stray.relative_to(store.root).as_posix()
        plan = lock.plan_gc(store, keep_days=100000)
        assert plan.unused == [(name, stray.stat().st_size)]
        assert plan.freed_bytes == plan.unused_bytes == stray.stat().st_size
        dry = CliRunner().invoke(main, ["store", "gc", "--dry-run", "--keep-days", "100000"])
        assert dry.exit_code == 0, dry.output
        size = _format_bytes(stray.stat().st_size)
        said = dry.output.splitlines()
        assert said[-5:-3] == ["", f"Can go: {size} of leftover files"] and said[-2:] == ["", "Dry run: nothing was moved."]
        assert said[-3].split() == ["default", "leftover", "files", *size.split()]
        assert stray.is_file()
        done = CliRunner().invoke(main, ["store", "gc", "--yes", "--keep-days", "100000"])
        assert done.exit_code == 0, done.output
        assert f"\nCan go: {size} of leftover files\n" in done.output
        assert done.output.splitlines()[-2:] == [f"Moved {size} of leftover files. To put them back:", "  chartbook store gc --undo"]
        assert not stray.exists() and kept.path.exists()

    def test_what_no_snapshot_and_no_lockfile_names_is_cleared(self, maker, work):
        snapshot.make(maker)
        store = default_store()
        (work / "stray.bin").write_bytes(b"stray")
        stray = store.put(work / "stray.bin")
        plan = lock.plan_gc(store, recent_seconds=0)
        assert [content_hash for content_hash, _ in plan.delete] == [stray.content_hash]

    def test_a_record_that_cannot_be_read_stops_the_clearing(self, maker):
        taken = snapshot.make(maker).snapshot
        taken.path.write_text("not json", encoding="utf-8", newline="\n")
        with pytest.raises(lock.LockError, match="Cannot read the snapshot"):
            lock.plan_gc(default_store())


class TestCommands:
    def _run(self, *arguments):
        return CliRunner().invoke(main, [str(argument) for argument in arguments])

    def test_snapshot(self, maker, work, monkeypatch):
        commit = _git(work, "rev-parse", "HEAD")
        monkeypatch.chdir(maker)
        result = self._run("snapshot", "--as-is")
        assert result.exit_code == 0, result.output
        (record,) = default_store().records()
        size = sum(file.size_bytes for asset in record.assets for file in asset.files)
        assert result.output.splitlines() == [
            f"Snapshot made: acme/maker at {commit[:7]}",
            # The first of a pipeline is complete: its two assets, its manifest and its index
            f"  2 assets; 4 files, {_format_bytes(size)}",
            "  Taken with --as-is: acme/maker has no build script, and declares files that are not committed: _data/rates.parquet, _output/curve.html.",
            f"There was no store at {_say.near(config.get_store_url())}, so a new one was made there.",
            # By default a store and a catalog are one unit: the first snapshot makes the catalog that shows it
            f"Made a catalog, {_say.near(config.get_global_catalog_path())}, of your store at {config.get_store_url()}.",
            "To see it in your catalog:",
            "  chartbook catalog open",
        ]
        assert config.get_global_catalog_path().is_file()

    def test_snapshot_again(self, maker, monkeypatch):
        monkeypatch.chdir(maker)
        self._run("snapshot", "--as-is")
        result = self._run("snapshot", "--as-is")
        assert result.exit_code == 0
        last = result.output.splitlines()[-1]  # and no line of which store, where there is one
        assert last.startswith("No new snapshot: nothing has changed since the one made 20")
        assert re.search(r" UTC, of [0-9a-f]{7}\.$", last)

    def test_snapshot_says_what_is_not_built(self, maker, work):
        (maker / "_output" / "curve.html").unlink()
        result = self._run("snapshot", "--as-is", "--project-dir", maker)
        assert result.exit_code == 0, result.output
        said = result.output.splitlines()
        assert said[0].startswith("Snapshot made: acme/maker at ") and said[1].startswith("  1 asset; ")
        assert said[3] == "  not built: chart/curve (./_output/curve.html)"

    def test_snapshot_with_uncommitted_changes_is_refused(self, maker, monkeypatch):
        (maker / "pull.py").write_text("print('new')\n", encoding="utf-8", newline="\n")
        monkeypatch.chdir(maker)
        result = self._run("snapshot", "--as-is")
        assert result.exit_code == 1
        assert result.output.startswith("Error: acme/maker has changes that are not committed:")
        assert "  ?? pull.py" in result.output.splitlines()

    def test_pin_says_which_snapshot(self, user, maker, work, monkeypatch):
        commit = _git(work, "rev-parse", "HEAD")
        snapshot.make(maker, made_at="2026-10-13T18:22:05.000000Z")
        monkeypatch.chdir(user)
        result = self._run("lock", "inputs")
        assert result.exit_code == 0, result.output
        assert result.output.splitlines() == [
            "acme/maker: 2 pinned",
            f"  From its snapshot at {commit[:7]}, made 2026-10-13 18:22 UTC.",
            "Wrote chartbook.lock.",
        ]

    def test_pin_with_no_snapshot(self, user, maker, work, monkeypatch):
        commit = _git(work, "rev-parse", "HEAD")
        monkeypatch.chdir(user)
        import shlex

        # A word of a command, as this system's shells take it
        typed = f'"{maker}"' if os.name == "nt" else shlex.quote(str(maker))
        result = self._run("lock", "inputs")
        assert result.exit_code == 1 and commit
        # The list of what is not in the store (tests/test_not_in_your_store.py). Its files are there and
        # committed, and no run of ChartBook's left them, so a snapshot of them would be refused: the list
        # says to build
        assert result.output.splitlines()[:7] == [
            "Wrote chartbook.lock.",
            f"Error: acme/user cannot be pinned yet: 1 pipeline it reads is not in the store at {default_store()}.",
            "Build it first, one command at a time:",
            "",
            f"1. acme/maker    {os.path.join('..', 'maker')} (a folder on this machine)",
            # It has no `build` script, and what it declares is not committed: taking its files as they are is typed
            f"     chartbook snapshot --as-is --project-dir {typed}",
            "",
        ]
        assert "could not be made" not in result.output

    def test_pin_then_update(self, user, maker, monkeypatch):
        snapshot.make(maker)
        monkeypatch.chdir(user)
        self._run("lock", "inputs")
        _build(maker, rates=b"rates-2")
        snapshot.make(maker)

        stays = self._run("lock", "inputs")
        assert "acme/maker: 1 already pinned, 1 changed upstream (rates)" in (
            stays.output
        )
        assert "chartbook.lock is unchanged." in stays.output
        assert "To move the pins to what is newest:\n  chartbook lock inputs --update\n" in stays.output

        moves = self._run("lock", "inputs", "--update")
        assert moves.exit_code == 0, moves.output
        assert "acme/maker: 1 moved, 1 already pinned" in moves.output
        assert "Wrote chartbook.lock." in moves.output

    def test_an_update_to_a_snapshot_with_the_same_files_says_that_the_pin_moved(self, user, maker, work, monkeypatch):
        """It said `2 already pinned`, and then that it wrote the lockfile."""
        snapshot.make(maker)
        monkeypatch.chdir(user)
        self._run("lock", "inputs")
        _git(work, "commit", "--quiet", "--allow-empty", "-m", "nothing that is read")
        taken = snapshot.make(maker).snapshot

        moves = self._run("lock", "inputs", "--update")
        assert moves.exit_code == 0, moves.output
        assert moves.output.splitlines() == [
            f"acme/maker: moved to its snapshot at {taken.commit[:7]}; the 2 things you read are the same",
            f"  It was made {taken.made_at[:10]} {taken.made_at[11:16]} UTC.",
            "Wrote chartbook.lock.",
        ]
        again = self._run("lock", "inputs", "--update")
        assert "acme/maker: 2 already pinned" in again.output and "chartbook.lock is unchanged." in again.output

    def test_an_update_says_that_the_pin_moved_beside_a_chart_that_no_lockfile_holds(self, user, maker, work, monkeypatch):
        """It said `1 already pinned` where the project also declares a chart, which almost every project does."""
        manifest = maker / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace("lock = true", ""), encoding="utf-8", newline="\n")
        _git(work, "commit", "--quiet", "-am", "the chart is not locked")
        snapshot.make(maker)
        monkeypatch.chdir(user)
        self._run("lock", "inputs")
        _git(work, "commit", "--quiet", "--allow-empty", "-m", "nothing that is read")
        taken = snapshot.make(maker).snapshot

        moves = self._run("lock", "inputs", "--update")
        assert moves.output.splitlines()[0] == (
            f"acme/maker: moved to its snapshot at {taken.commit[:7]}; the 1 thing you read is the same"
        )

    def test_update_says_what_was_let_go(self, user, maker, monkeypatch):
        snapshot.make(maker)
        monkeypatch.chdir(user)
        self._run("lock", "inputs")
        (maker / "_output" / "curve.html").unlink()
        (maker / "_data" / "rates.parquet").write_bytes(b"rates-2")
        snapshot.make(maker)
        result = self._run("lock", "inputs", "--update")
        assert "  let go: chart/curve (./_output/curve.html)" in result.output
        assert "  What was let go is not built in the snapshot this moved to." in result.output

    def test_gc_keeps_a_snapshot(self, maker):
        snapshot.make(maker)
        result = self._run("store", "gc", "--dry-run")
        assert result.exit_code == 0, result.output
        assert "Nothing can go." in result.output and "Can go:" not in result.output

    def test_it_is_in_help(self):
        assert "snapshot " in self._run("--help").output


def test_an_unneeded_snapshot_is_kept_a_week():
    """Decided 2026-10-16: 7 days, not 30, so a store stays small."""
    assert snapshot.KEEP_DAYS == 7


class TestNamesAndAggressiveGc:
    """A git tag is a version's name: recorded with the snapshot and shown; `store gc --aggressive`
    lets names keep nothing (decided 2026-10-16)."""

    def test_a_snapshot_records_the_tags_on_its_commit(self, maker, work):
        _git(work, "tag", "v1.0")
        _git(work, "tag", "paper-2026")
        taken = snapshot.make(maker).snapshot
        assert taken.tags == ["paper-2026", "v1.0"]
        assert snapshot.read(taken.path).tags == ["paper-2026", "v1.0"]

    def test_a_tag_not_in_a_tags_shape_is_left_out(self, maker, work):
        import json
        import os
        import stat

        taken = snapshot.make(maker).snapshot
        os.chmod(taken.path, stat.S_IRUSR | stat.S_IWUSR)
        document = json.loads(taken.path.read_text(encoding="utf-8"))
        document["tags"] = ["ok-1", "<script>", "a b", "..", 5, "x" * 200]
        taken.path.write_text(json.dumps(document), encoding="utf-8", newline="\n")
        assert snapshot.read(taken.path).tags == ["ok-1"]

    def test_aggressive_lets_a_tag_keep_nothing(self, maker, work):
        release = snapshot.make(maker, made_at=OLDER).snapshot
        _git(work, "tag", "v1")
        (maker / "pull.py").write_text("print('main moves on')\n", encoding="utf-8", newline="\n")
        _commit(work)
        _build(maker, rates=b"rates-2")
        newest = snapshot.make(maker).snapshot
        kept = snapshot.plan_removals(default_store(), set(), set(), keep_days=7)
        assert (release, "it is the newest a branch or tag can pin from") in kept.keep
        aggressive = snapshot.plan_removals(default_store(), set(), set(), keep_days=7, aggressive=True)
        assert [t for t, _ in aggressive.remove] == [release]
        assert (newest, "it is the newest of its pipeline") in aggressive.keep
        # A project that uses it still keeps it, whatever names say
        pinned = snapshot.plan_removals(default_store(), {(release.commit, release.made_at)}, set(), keep_days=7, aggressive=True)
        assert (release, "a project uses it") in pinned.keep

    def test_aggressive_lets_a_label_keep_nothing(self, work):
        directory = _manifest(work / "forecast", {"project": {"id": "acme/forecast"}, "models": {"m": {"path": "./_output/m.json"}}})
        (directory / "_output").mkdir()
        (directory / "_output" / "m.json").write_bytes(b"v1")
        _commit(work)
        first = snapshot.make(directory, made_at=OLDER).snapshot
        version = first.assets["model/m"]["content_hash"].split(":", 1)[1][:12]
        _manifest(directory, {"project": {"id": "acme/forecast"}, "models": {"m": {"path": "./_output/m.json", "aliases": {"champion": version}}}})
        _commit(work)
        (directory / "_output" / "m.json").write_bytes(b"v2")
        snapshot.make(directory)
        assert (first, "a label points at a version in it") in _plan(default_store()).keep
        aggressive = snapshot.plan_removals(default_store(), set(), set(), keep_days=7, aggressive=True)
        assert [t for t, _ in aggressive.remove] == [first]

    def test_the_command_takes_aggressive_and_plans_it_again_on_yes(self, maker, work, monkeypatch):
        from click.testing import CliRunner

        from chartbook.cli import main

        release = snapshot.make(maker, made_at=OLDER).snapshot
        _git(work, "tag", "v1")
        (maker / "pull.py").write_text("print('main moves on')\n", encoding="utf-8", newline="\n")
        _commit(work)
        _build(maker, rates=b"rates-2")
        snapshot.make(maker, complete=True)  # complete, so that it does not build on the release, which gc then keeps for it
        monkeypatch.chdir(maker)
        listed = CliRunner().invoke(main, ["store", "gc", "--dry-run", "--aggressive", "--verbose"])
        assert listed.exit_code == 0 and release.commit[:7] in listed.output.split("Can go: 1 snapshot, ")[1], listed.output
        plan = lock.plan_gc(default_store(), recent_seconds=0, aggressive=True)
        assert plan.aggressive and [t for t, _ in plan.snapshots_delete] == [release]
        removed, _ = lock.run_gc(plan, default_store())
        assert removed == 1 and not release.path.exists()


class TestARecordThatWouldReachOutsideItsObject:
    """A record may come from anyone who can write to a store: what a reader lays onto the object must be plain."""

    @staticmethod
    def _document(record):
        return {
            "schema": snapshot.SCHEMA,
            "root": "acme/evil",
            "code": {"commit": "c" * 40},
            "made_at": "2026-10-18T10:00:00.000000Z",
            "records": [record],
        }

    @staticmethod
    def _record(location, **more):
        return {
            "kind": "Dataframe",
            "version": "chartbook/v1",
            "id": "acme/evil:x",
            "ref": {"scope": "acme", "pipeline": "evil", "kind": "dataframe", "name": "x"},
            "pipeline": "acme/evil",
            "location": location,
            "content_hash": "sha256:" + "a" * 64,
            **more,
        }

    def _written(self, tmp_path, record):
        path = tmp_path / "20261018T100000.000000Z.json"
        path.write_text(json.dumps(self._document(record)), encoding="utf-8", newline="\n")
        return path

    def test_a_glob_that_climbs_after_its_wildcard_is_refused(self, tmp_path):
        record = self._record({"kind": "file", "path": "_data/*/../../../../outside/*.parquet"})
        with pytest.raises(SnapshotError, match=r"acme/evil:x.*not plain after its wildcard"):
            snapshot.read(self._written(tmp_path, record))

    def test_a_listed_file_that_is_not_plain_is_refused(self, tmp_path):
        record = self._record(
            {"kind": "file", "path": "_data/parts"}, files=[{"path": "../../outside/x.parquet", "size_bytes": 8}]
        )
        with pytest.raises(SnapshotError, match="not a plain path in its object"):
            snapshot.read(self._written(tmp_path, record))

    def test_a_plain_glob_a_climbing_prefix_and_plain_files_are_read(self, tmp_path):
        # A glob's fixed prefix may climb (the manifest's path is the real location); only its tail is laid onto the object
        for record in (
            self._record({"kind": "file", "path": "_data/*/part-*.parquet"}),
            self._record({"kind": "file", "path": "../shared/*.parquet"}),
            self._record({"kind": "file", "path": "_data/parts"}, files=[{"path": "year=2024/a.parquet", "size_bytes": 8}]),
            self._record({"kind": "table", "source": "db", "identifier": "t"}),
        ):
            assert "acme/evil:x" in snapshot.read(self._written(tmp_path, record)).assets.values().__iter__().__next__()["id"]

    def test_a_name_one_system_reads_otherwise_is_that_systems_concern(self, tmp_path):
        """Found by a reviewer: judged by the reader's own rule, a colon in a listed file's name
        (`part-2024-01-01T00:00`) made the whole snapshot unreadable on Windows, where before only
        that asset's read failed there. The snapshot's rule is the same on every system."""
        files = [{"path": "part-2024-01-01T00:00", "size_bytes": 8}, {"path": "a\\b.parquet", "size_bytes": 1}]
        record = self._record({"kind": "file", "path": "_data/parts"}, files=files)
        assert snapshot.improper_path(record) is None
        assert snapshot.read(self._written(tmp_path, record)).pipeline == "acme/evil"
        climbing = self._record({"kind": "file", "path": "_data/parts"}, files=[{"path": "a\\..\\b.parquet", "size_bytes": 1}])
        assert "not a plain path" in snapshot.improper_path(climbing)

    def test_improper_path_says_why(self):
        assert snapshot.improper_path(self._record({"kind": "file", "path": "_data/*/../x/*.parquet"})) == (
            "has the path '_data/*/../x/*.parquet', which is not plain after its wildcard"
        )
        assert snapshot.improper_path(self._record({"kind": "file", "path": "_data/x.parquet"})) is None
