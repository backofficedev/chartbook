"""Tests for pinning: ``chartbook.lock``, ``chartbook.lock`` the file,
``chartbook lock inputs``, ``chartbook lock inputs --update`` and ``chartbook store gc``.

Pinning is the third part of step 3 of ``docs_src/design/overview.md``. A
pipeline freezes what its dependencies have: their files go in the store
and their hashes in a lockfile. References still do not resolve across
pipelines; that is the next part.
"""

import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

import jsonschema
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, hashing, index, lock, snapshot
from chartbook import store as store_module
from chartbook.cli import main
from chartbook.lock import LOCK_FILE, SCHEMA, Lock, LockError, PinEvent
from chartbook.store import FolderStore, Root, Store, StoreError
from tests.fixtures import (
    create_catalog_project,
    name_no_snapshot,
    pin_from_snapshots,
    snapshot_dependencies,
    update_from_snapshots,
)

HELLO = "sha256:2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"

# A dependency is pinned from a snapshot. These tests change the other
# pipeline's folder and pin again, so before each pin its owner does what
# an owner does: commits, and makes a snapshot of the folder as it stands.
# What a snapshot is, and how one is chosen, is tested in
# tests/test_snapshot.py.


def _write_manifest(directory: Path, config_table: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "chartbook.toml").write_text(tomli_w.dumps(config_table), encoding="utf-8", newline="\n")


def _replace(path: Path, content: bytes) -> None:
    """Put new bytes where a file is, as a new file.

    What every kind of link but a symlink survives, so that these tests say
    the same thing on a disk with copy-on-write clones and one without.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".new")
    temporary.write_bytes(content)
    os.replace(temporary, path)


def _depend(downstream: Path, **dependencies) -> None:
    """Set a pipeline's ``[dependencies]``. A ``/`` in a key is written ``__``."""
    table = {key.replace("__", "/"): entry for key, entry in dependencies.items()}
    _write_manifest(downstream, {"project": {"id": "downstream"}, "dependencies": table})


def _statuses(report, dependency=None) -> dict:
    """Each asset's status, by its ID with the dependency's name taken off."""
    return {
        event.asset.split(":", 1)[1]: event.status
        for event in report.events
        if event.asset and dependency in (None, event.dependency)
    }


def _age(store: Store, monkeypatch, seconds: float = 2 * lock.RECENT_SECONDS) -> None:
    """Make everything in a store look as if it was stored a while ago.

    A store goes by when a snapshot's record (or an object no pipeline
    owns) came to this machine as well as by its time
    (:meth:`chartbook.store.FolderStore.age_of`), and when it came cannot be
    set back: so for these, as long as nothing touches them again (a new
    record of the same bytes does), their time alone is their age.
    """
    then = time.time() - seconds
    aged = {}
    held = [record.path for record in store.records()] + [store.unowned_path(h) for h in store.unowned_hashes()]
    for path in held:
        os.utime(path, (then, then))
        aged[str(path)] = path.stat().st_mtime_ns
    told = FolderStore.age_of

    def age_of(self, content_hash, now=None):
        paths = [asset.record.path for asset in self._held(content_hash)] + [self.unowned_path(content_hash)]
        there = [path for path in paths if path.exists()]
        if there and all(aged.get(str(path)) == path.stat().st_mtime_ns for path in there):
            return (time.time() if now is None else now) - max(path.stat().st_mtime for path in there)
        return told(self, content_hash, now)

    monkeypatch.setattr(FolderStore, "age_of", age_of)


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def store(work):
    return FolderStore(work / "store")


@pytest.fixture
def rates(work):
    """An upstream pipeline: a file, a partitioned dataset, a chart, an unbuilt model.

    Its owner marks the chart ``lock = true``, so a pipeline that depends
    on it pins all four: what a pin does with a chart that is not marked is
    in ``tests/test_lock_by_kind.py``.
    """
    directory = work / "rates"
    _write_manifest(
        directory,
        {
            "project": {"id": "rates"},
            "dataframes": {
                "treasury": {"path": "./_data/treasury.parquet", "docs": "d"},
                "by_year": {"path": "./_data/by_year/**/*.parquet", "docs": "d"},
            },
            "charts": {
                "curve": {
                    "path": "./_output/curve.html",
                    "depends_on": ["dataframe/treasury"],
                    "docs": "d",
                    "lock": True,
                }
            },
            "models": {"ar1": {"path": "./_models/ar1"}},
        },
    )
    (directory / "_data" / "by_year" / "year=2024").mkdir(parents=True)
    (directory / "_data" / "treasury.parquet").write_bytes(b"hello")
    (directory / "_data" / "by_year" / "year=2024" / "part-0.parquet").write_bytes(b"a" * 10)
    (directory / "_output").mkdir()
    (directory / "_output" / "curve.html").write_bytes(b"<html>curve</html>")
    return directory


@pytest.fixture
def downstream(work, rates):
    """A pipeline that depends on ``rates``, under the name ``acme/rates``."""
    directory = work / "downstream"
    _depend(directory, acme__rates={"path": "../rates"})
    return directory


class TestFrozen:
    """`--frozen`: nothing written; either every pin can be had, or no."""

    def _ok(self, downstream, store):
        report = lock.verify(downstream, store)
        assert report.problems == [], [p.message for p in report.problems]
        return report

    def test_no_lockfile_is_a_problem_when_there_are_dependencies(self, downstream, store, work):
        report = lock.verify(downstream, store)
        assert report.dependencies == 1 and report.pins == 0
        (problem,) = report.problems
        assert "does not exist" in problem.message and "1 dependency" in problem.message
        assert not (downstream / lock.LOCK_FILE).exists() and not (work / "store").exists()
        # ...and no problem at all for a pipeline with nothing to pin
        alone = work / "alone"
        _write_manifest(alone, {"project": {"id": "alone"}})
        assert lock.verify(alone, store).problems == []

    def test_every_pin_in_the_store_is_no_problem_and_writes_nothing(self, downstream, rates, store):
        _train(rates)
        pin_from_snapshots(downstream, store)
        before = (downstream / lock.LOCK_FILE).read_bytes()
        report = self._ok(downstream, store)
        assert (report.dependencies, report.pins) == (1, 4)
        assert (downstream / lock.LOCK_FILE).read_bytes() == before

    def test_an_asset_not_built_when_pinned_is_a_problem(self, downstream, store):
        """The stricter choice the design kept for --frozen."""
        pin_from_snapshots(downstream, store)  # the model is declared and not built
        (problem,) = lock.verify(downstream, store).problems
        assert problem.asset == "acme/rates:model/ar1" and "not built when it was pinned" in problem.message

    def test_a_pin_the_store_has_lost_is_a_problem(self, downstream, rates, store):
        _train(rates)
        pin_from_snapshots(downstream, store)
        store.delete(HELLO)
        (problem,) = lock.verify(downstream, store).problems
        assert problem.asset == "acme/rates:treasury" and "does not have it" in problem.message
        assert "CHARTBOOK_STORE" in problem.message

    def test_the_manifest_and_the_lockfile_must_agree(self, downstream, rates, store, work):
        _train(rates)
        pin_from_snapshots(downstream, store)
        # A dependency added since
        _write_manifest(work / "other", {"project": {"id": "other"}})
        _depend(downstream, acme__rates={"path": "../rates"}, other={"path": "../other"})
        (problem,) = lock.verify(downstream, store).problems
        assert problem.dependency == "other" and "not in the lockfile" in problem.message
        # ...one taken away
        _depend(downstream)
        (problem,) = lock.verify(downstream, store).problems
        assert problem.dependency == "acme/rates" and "no longer in [dependencies]" in problem.message
        # ...one that moved
        _depend(downstream, acme__rates={"path": "../elsewhere"})
        problems = lock.verify(downstream, store).problems
        assert any("is pinned from ../rates and [dependencies] now says ../elsewhere" in p.message for p in problems)

    def test_the_command_exits_one_and_writes_nothing(self, downstream, rates, store, monkeypatch):
        from click.testing import CliRunner

        from chartbook.cli import main

        monkeypatch.setenv("CHARTBOOK_STORE", str(store.root))
        result = CliRunner().invoke(main, ["lock", "inputs", "--check", "--project-dir", str(downstream)])
        assert result.exit_code == 1 and "does not exist" in result.output
        assert "Nothing written" in result.output and not (downstream / lock.LOCK_FILE).exists()
        _train(rates)
        pin_from_snapshots(downstream, store)
        result = CliRunner().invoke(main, ["lock", "inputs", "--check", "--project-dir", str(downstream)])
        assert result.exit_code == 0, result.output
        assert "4 pin(s) of 1 dependency, all in the store. Nothing written." in result.output

    def test_a_full_disk_is_still_an_error_and_leaves_no_half_written_note(self, downstream, rates, store, monkeypatch):
        """Found by a reviewer: every OSError was read as "read-only"."""
        import errno
        import json

        _train(rates)
        pin_from_snapshots(downstream, store)
        store.remove_root(downstream / lock.LOCK_FILE)

        def full(*args, **kwargs):
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(json, "dump", full)
        with pytest.raises(lock.LockError, match="was written, and the store's note.*No space left"):
            pin_from_snapshots(downstream, store)
        assert not list((store.root / "_chartbook" / "roots").glob("*.tmp"))
        assert (downstream / lock.LOCK_FILE).exists()

    def test_a_lockfile_entry_without_an_id_is_a_lock_error(self, downstream, rates, store):
        import json

        _train(rates)
        pin_from_snapshots(downstream, store)
        path = downstream / lock.LOCK_FILE
        document = json.loads(path.read_text(encoding="utf-8"))
        del document["inputs"]["dependencies"][0]["id"]
        path.write_text(json.dumps(document), encoding="utf-8", newline="\n")
        with pytest.raises(lock.LockError, match="without an id"):
            lock.verify(downstream, store)

    def test_the_remedy_for_a_lost_pin_depends_on_the_kind(self, downstream, rates, store):
        """Found by a reviewer: `chartbook lock inputs` never re-stores a path dependency's lost pin."""
        _train(rates)
        pin_from_snapshots(downstream, store)
        store.delete(HELLO)
        checked = lock.verify(downstream, store)
        (problem,) = checked.problems
        # Pinned from a snapshot, which the store has: one the store has, or that snapshot made again.
        # No build of another's stands in for a snapshot that is here (tests/test_standins.py)
        commit = lock.read_lock(downstream).dependencies[0]["location"]["commit"][:7]
        assert problem.kind == "not_in_store"
        assert (
            "`chartbook lock inputs --update acme/rates` moves to a snapshot the store has, or `chartbook snapshot` "
            "in its folder at that commit makes it again" in problem.message
        )
        assert "build it yourself" not in problem.message
        # And said once for the dependency, with each way on in a line
        header, wait, lost = checked.not_in_store["acme/rates"]
        assert header.startswith("1 of its 4 pins is not in the store at ") and header.endswith(
            ", which has the snapshot it is of: treasury"
        )
        assert wait == "  In a synced folder, wait for the sync to finish, here and on the machine that made the snapshot."
        assert lost == (
            f"  Otherwise it is lost from the store: `chartbook snapshot` in its folder at {commit} puts back a file "
            f"that builds to the same bytes."
        )
        # A pin that names no commit, as one in a lockfile changed by hand
        name_no_snapshot(downstream, "acme/rates")
        (problem,) = lock.verify(downstream, store).problems
        assert (
            "or its owner's `chartbook snapshot` puts it back, then `chartbook lock inputs --update acme/rates` pins it."
            in problem.message
        )
        # ...which is what puts it back
        snapshot_dependencies(downstream, store)
        assert store.has(HELLO)
        assert lock.update(downstream, store=store).problems == []
        assert lock.verify(downstream, store).problems == []

    @pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a store this user cannot write")
    def test_a_read_only_roots_folder_is_a_note_not_a_failure(self, downstream, rates, store):
        """Only the note for gc could not be left; the pins are made."""
        _train(rates)
        pin_from_snapshots(downstream, store)  # the objects get into the store
        (downstream / lock.LOCK_FILE).unlink()
        store.remove_root(downstream / lock.LOCK_FILE)
        roots = store.root / "_chartbook" / "roots"
        mode = roots.stat().st_mode
        os.chmod(roots, 0o555)
        try:
            report = pin_from_snapshots(downstream, store)
        finally:
            os.chmod(roots, mode)
        assert report.written and "Permission denied" in report.unrooted
        assert set(_statuses(report).values()) == {"pinned"}
        assert lock.verify(downstream, store).problems == []


def _train(rates: Path) -> None:
    """Build the upstream's model: a directory of two files."""
    (rates / "_models" / "ar1" / "weights").mkdir(parents=True, exist_ok=True)
    (rates / "_models" / "ar1" / "config.json").write_bytes(b"{}")
    (rates / "_models" / "ar1" / "weights" / "best.pt").write_bytes(b"w" * 100)


class TestPin:
    def test_every_built_asset_of_a_dependency_is_pinned(self, downstream, rates, store):
        report = pin_from_snapshots(downstream, store)
        assert report.lockfile == downstream / LOCK_FILE and report.written
        assert _statuses(report) == {
            "treasury": "pinned",
            "by_year": "pinned",
            "chart/curve": "pinned",
            "model/ar1": "not_built",
        }
        assert report.problems == []

        locked = lock.read_lock(downstream)
        assert locked.root == "downstream"
        assert locked.assets["acme/rates:treasury"]["content_hash"] == HELLO
        # ...and the bytes are in the store, under the file's own name
        assert store.files(HELLO).one.location.read_bytes() == b"hello"
        partitioned = locked.assets["acme/rates:by_year"]["content_hash"]
        assert store.files(partitioned).by_relative()["year=2024/part-0.parquet"].is_file()
        # The store has what the snapshot holds: the assets the lockfile
        # names, and the version's index and documents
        (taken,) = snapshot.all_snapshots(store)
        assert locked.hashes() == taken.asset_hashes() and set(store.hashes()) == taken.hashes()

    def test_the_lockfile(self, downstream, rates, store):
        """The whole file, for a dependency with one asset built and one not."""
        _write_manifest(
            rates,
            {
                "project": {"id": "rates"},
                "dataframes": {"treasury": {"path": "./_data/treasury.parquet", "docs": "d"}},
                "models": {"ar1": {"path": "./_models/ar1"}},
            },
        )
        (made,) = snapshot_dependencies(downstream, store)
        lock.pin(downstream, store)
        taken = made.snapshot
        listing = f"{HELLO.split(':')[1]}  acme/rates:treasury\n"
        overall = "sha256:" + hashlib.sha256(listing.encode()).hexdigest()
        assert json.loads((downstream / LOCK_FILE).read_text(encoding="utf-8")) == {
            "schema": "chartbook/lock/v4",
            "root": "downstream",
            "inputs": {
                "dependencies": [
                    {
                        "id": "acme/rates",
                        "via": "path",
                        "location": {"kind": "path", "path": "../rates", "commit": taken.commit},
                        "snapshot": taken.made_at,
                        # The pipeline by its own ID, not by the key it is depended on under
                        "pinned_from": "rates",
                        "pinned_hash": overall,
                    }
                ],
                "records": [
                    {
                        "kind": "Model",
                        "version": "chartbook/v1",
                        "id": "acme/rates:model/ar1",
                        "ref": {
                            "scope": "acme",
                            "pipeline": "rates",
                            "kind": "model",
                            "name": "ar1",
                        },
                        "pipeline": "acme/rates",
                        "location": {"kind": "file", "path": "./_models/ar1"},
                    },
                    {
                        "kind": "Dataframe",
                        "version": "chartbook/v1",
                        "id": "acme/rates:treasury",
                        "ref": {
                            "scope": "acme",
                            "pipeline": "rates",
                            "kind": "dataframe",
                            "name": "treasury",
                        },
                        "pipeline": "acme/rates",
                        "location": {"kind": "file", "path": "./_data/treasury.parquet"},
                        "content_hash": HELLO,
                        "size_bytes": 5,
                    },
                ],
            },
        }

    def test_it_has_nothing_of_this_machine_or_this_moment_in_it(
        self, downstream, rates, store, work
    ):
        pin_from_snapshots(downstream, store)
        text = (downstream / LOCK_FILE).read_text(encoding="utf-8")
        assert str(work) not in text
        document = json.loads(text)
        assert set(document) == {"schema", "root", "inputs"}
        assert text.endswith("}\n")

    def test_pinning_twice_writes_the_same_bytes(self, downstream, rates, store):
        pin_from_snapshots(downstream, store)
        lockfile = downstream / LOCK_FILE
        first, written_at = lockfile.read_bytes(), lockfile.stat().st_mtime_ns
        report = pin_from_snapshots(downstream, store)
        assert report.written is False
        assert lockfile.read_bytes() == first
        assert lockfile.stat().st_mtime_ns == written_at
        assert _statuses(report)["treasury"] == "kept"

    def test_a_pin_is_never_moved_by_pinning_again(self, downstream, rates, store):
        """The decision: only `update` moves a pin."""
        pin_from_snapshots(downstream, store)
        before = (downstream / LOCK_FILE).read_bytes()
        _replace(rates / "_data" / "treasury.parquet", b"new numbers")

        report = pin_from_snapshots(downstream, store)
        assert _statuses(report)["treasury"] == "stale"
        assert report.count("stale") == 1 and report.problems == []
        assert report.written is False
        assert (downstream / LOCK_FILE).read_bytes() == before
        assert store.files(HELLO).one.location.read_bytes() == b"hello"

    def test_what_was_not_built_is_pinned_by_update_once_a_snapshot_has_it(self, downstream, rates, store):
        """A dependency is pinned to one snapshot, whole: `pin` moves none of it."""
        pin_from_snapshots(downstream, store)
        assert [e.detail for e in lock.pin(downstream, store).events if e.status == "not_built"] == ["./_models/ar1"]
        _train(rates)  # an asset that was declared and not built
        (event,) = [e for e in pin_from_snapshots(downstream, store).events if e.asset == "acme/rates:model/ar1"]
        assert (event.status, event.detail) == ("not_built", "a newer snapshot has it: `chartbook lock inputs --update` pins it")
        report = update_from_snapshots(downstream, store=store)
        assert _statuses(report) == {
            "treasury": "kept",
            "by_year": "kept",
            "chart/curve": "kept",
            "model/ar1": "pinned",
        }
        model = lock.read_lock(downstream).assets["acme/rates:model/ar1"]
        assert model["content_hash"] == hashing.hash_directory(rates / "_models" / "ar1").content_hash
        assert model["size_bytes"] == 102
        assert store.files(model["content_hash"]).by_relative()["weights/best.pt"].is_file()

    def test_an_asset_that_is_not_built_is_recorded_without_a_hash(
        self, downstream, rates, store
    ):
        report = pin_from_snapshots(downstream, store)
        (event,) = [e for e in report.events if e.status == "not_built"]
        assert event == PinEvent(
            "not_built", "acme/rates", "acme/rates:model/ar1", detail="./_models/ar1"
        )
        record = lock.read_lock(downstream).assets["acme/rates:model/ar1"]
        assert "content_hash" not in record and "size_bytes" not in record
        assert record["location"] == {"kind": "file", "path": "./_models/ar1"}

    def test_a_clean_clone_gets_its_pins_back(self, downstream, rates, store):
        """The lockfile is committed; the store is not. A snapshot fills it again."""
        pin_from_snapshots(downstream, store)
        before = (downstream / LOCK_FILE).read_bytes()
        for content_hash in list(store.hashes()):
            store.delete(content_hash)
        # `pin` reads nothing of the other pipeline's folder to put them back from
        lost = lock.pin(downstream, store).problems
        assert {p.status for p in lost} == {"lost"} and "a snapshot puts it there" in lost[0].detail

        report = pin_from_snapshots(downstream, store)  # its owner makes the snapshot again
        assert _statuses(report)["treasury"] == "kept"
        assert report.problems == [] and report.written is False
        assert (downstream / LOCK_FILE).read_bytes() == before
        assert store.has(HELLO)

    def test_a_pin_that_cannot_be_got_back_is_a_problem(self, downstream, rates, store):
        pin_from_snapshots(downstream, store)
        before = (downstream / LOCK_FILE).read_bytes()
        store.delete(HELLO)
        _replace(rates / "_data" / "treasury.parquet", b"new numbers")

        report = pin_from_snapshots(downstream, store)
        (problem,) = report.problems
        # The store has the snapshot that was pinned: its owner's new snapshot of that commit does not stand in
        assert problem.status == "lost" and problem.asset == "acme/rates:treasury"
        assert problem.old == HELLO
        assert "it is not in the store at " in problem.detail and "a sync that has not finished" in problem.detail
        assert "Otherwise a snapshot puts it there: `chartbook lock inputs --update`" in problem.detail
        assert "build it yourself" not in problem.detail
        # The pin is not quietly moved to what the newest snapshot has
        assert (downstream / LOCK_FILE).read_bytes() == before

    def test_a_dependency_that_is_no_longer_declared_is_let_go(self, downstream, rates, store, work):
        other = work / "macro"
        _write_manifest(other, {"dataframes": {"gdp": {"path": "./gdp.parquet", "docs": "d"}}})
        (other / "gdp.parquet").write_bytes(b"gdp")
        _depend(downstream, acme__rates={"path": "../rates"}, macro={"path": "../macro"})
        pin_from_snapshots(downstream, store)
        assert "macro:gdp" in lock.read_lock(downstream).assets

        _depend(downstream, acme__rates={"path": "../rates"})
        report = pin_from_snapshots(downstream, store)
        assert PinEvent("removed", "macro") in report.events
        locked = lock.read_lock(downstream)
        assert "macro:gdp" not in locked.assets
        assert [entry["id"] for entry in locked.dependencies] == ["acme/rates"]

    def test_a_dependency_that_is_not_there_cannot_be_pinned(self, downstream, store):
        _depend(downstream, acme__rates={"path": "../not_cloned_yet"})
        report = pin_from_snapshots(downstream, store)
        (problem,) = report.problems
        assert problem.status == "no_snapshot" and problem.dependency == "acme/rates"
        assert "there is no folder at" in problem.detail
        assert lock.read_lock(downstream).dependencies == [
            {
                "id": "acme/rates",
                "via": "path",
                "location": {"kind": "path", "path": "../not_cloned_yet"},
            }
        ]

    def test_a_pinned_dependency_can_go_away(self, downstream, rates, store):
        """What pinning is for: the pins are in the store."""
        pin_from_snapshots(downstream, store)
        before = (downstream / LOCK_FILE).read_bytes()
        os.rename(rates, rates.with_name("rates_moved_away"))

        report = pin_from_snapshots(downstream, store)
        assert report.problems == []
        assert _statuses(report) == {
            "treasury": "kept",
            "by_year": "kept",
            "chart/curve": "kept",
            "model/ar1": "not_built",
        }
        assert (downstream / LOCK_FILE).read_bytes() == before

    def test_an_asset_the_dependency_stops_declaring_stays_pinned(
        self, downstream, rates, store
    ):
        pin_from_snapshots(downstream, store)
        before = (downstream / LOCK_FILE).read_bytes()
        _write_manifest(
            rates,
            {"dataframes": {"treasury": {"path": "./_data/treasury.parquet", "docs": "d"}}},
        )
        report = pin_from_snapshots(downstream, store)
        # Still pinned, and said to have changed upstream: the newest snapshot here no longer declares them
        assert _statuses(report) == {
            "treasury": "kept",
            "by_year": "stale",
            "chart/curve": "stale",
            "model/ar1": "not_built",
        }
        assert {e.detail for e in report.events if e.status == "stale"} == {"the newest snapshot here no longer declares it"}
        assert "acme/rates:by_year" in lock.read_lock(downstream).assets
        # The snapshot pinned from is kept whole, the model it had not built too
        assert (downstream / LOCK_FILE).read_bytes() == before

    def test_a_pipeline_with_no_dependencies_gets_no_lockfile(self, work, store):
        alone = work / "alone"
        _write_manifest(alone, {"project": {"id": "alone"}})
        report = pin_from_snapshots(alone, store)
        assert report.events == [] and report.written is False
        assert not (alone / LOCK_FILE).exists()
        assert not store.root.exists()

    def test_the_last_dependency_removed_empties_the_lockfile(self, downstream, rates, store):
        pin_from_snapshots(downstream, store)
        _write_manifest(downstream, {"project": {"id": "downstream"}})
        report = pin_from_snapshots(downstream, store)
        assert report.events == [PinEvent("removed", "acme/rates")]
        assert lock.read_lock(downstream) is None
        assert not (downstream / LOCK_FILE).exists()
        assert store.roots() == []

    def test_the_store_is_told_which_lockfile_names_what(self, downstream, rates, store):
        pin_from_snapshots(downstream, store)
        assert store.roots() == [
            Root(downstream / LOCK_FILE, tuple(sorted(lock.read_lock(downstream).hashes())))
        ]

    def test_a_pin_is_a_clone_or_a_copy_and_never_a_link(
        self, downstream, rates, store, monkeypatch
    ):
        """Decided: a pin must not change when the upstream rewrites its file."""
        assert lock.PIN_LINKS == ("reflink", "copy")

        def refuse(*args, **kwargs):
            raise OSError(95, "not supported here")

        monkeypatch.setattr(store_module, "_reflink", refuse)  # a disk with no clones
        pin_from_snapshots(downstream, store)
        upstream = rates / "_data" / "treasury.parquet"
        held = store.files(HELLO).one.location
        assert not held.is_symlink() and not held.samefile(upstream)
        assert os.stat(held).st_nlink == 1

        # Rewritten in place, as pandas and polars rewrite a parquet file
        with open(upstream, "r+b") as f:
            f.write(b"new numbers")
            f.truncate()
        assert held.read_bytes() == b"hello"
        assert store.verify() == []

    def test_a_pin_replaces_an_object_that_was_stored_as_a_link(
        self, downstream, rates, store
    ):
        """Something else may have stored the same bytes more cheaply."""
        upstream = rates / "_data" / "treasury.parquet"
        store.put(upstream, links=("hardlink",))
        assert store.files(HELLO).one.location.samefile(upstream)

        pin_from_snapshots(downstream, store)
        held = store.files(HELLO).one.location
        assert not held.samefile(upstream)
        assert held.read_bytes() == b"hello" and store.verify() == []

    def test_only_what_pinning_needs_is_read_from_the_manifest(self, downstream, rates, store):
        """A dataframe with no write-up does not load, and can still be pinned from."""
        with open(downstream / "chartbook.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('\n[dataframes.broken]\npath = "./x.parquet"\n')
        assert pin_from_snapshots(downstream, store).problems == []

    def test_a_catalog_has_nothing_to_pin(self, work, store):
        catalog = create_catalog_project(work / "cat")
        (catalog / "chartbook.toml").rename(catalog / "catalog.toml")
        with pytest.raises(LockError, match="is a catalog"):
            pin_from_snapshots(catalog, store)

    def test_a_directory_with_no_manifest(self, work, store):
        (work / "empty").mkdir()
        with pytest.raises(LockError, match="No chartbook.toml in"):
            pin_from_snapshots(work / "empty", store)

    def test_a_malformed_dependencies_table_names_the_file(self, downstream, store):
        _depend(downstream, rates={"path": "../rates", "git": "https://x/y"})
        with pytest.raises(ValueError) as e:
            pin_from_snapshots(downstream, store)
        assert str(downstream / "chartbook.toml") in str(e.value)
        assert "both 'path' and 'git'" in str(e.value)


class TestUpdate:
    def test_it_moves_a_pin_to_what_the_dependency_has_now(self, downstream, rates, store):
        pin_from_snapshots(downstream, store)
        before = lock.read_lock(downstream)
        _replace(rates / "_data" / "treasury.parquet", b"new numbers")
        now = hashing.hash_file(rates / "_data" / "treasury.parquet").content_hash

        report = update_from_snapshots(downstream, store=store)
        assert report.written is True
        (moved,) = [e for e in report.events if e.status == "moved"]
        assert moved.asset == "acme/rates:treasury"
        assert (moved.old, moved.new) == (HELLO, now)
        assert _statuses(report)["by_year"] == "kept"

        after = lock.read_lock(downstream)
        assert after.assets["acme/rates:treasury"]["content_hash"] == now
        assert after.assets["acme/rates:treasury"]["size_bytes"] == 11
        assert after.dependencies[0]["pinned_hash"] != before.dependencies[0]["pinned_hash"]
        # The old object is still in the store, until it is cleared out
        assert store.has(HELLO) and store.has(now)

    def test_nothing_changed_writes_nothing(self, downstream, rates, store):
        pin_from_snapshots(downstream, store)
        report = update_from_snapshots(downstream, store=store)
        assert report.written is False
        assert set(_statuses(report).values()) == {"kept", "not_built"}

    def test_only_the_dependencies_named(self, downstream, rates, store, work):
        macro = work / "macro"
        _write_manifest(macro, {"dataframes": {"gdp": {"path": "./gdp.parquet", "docs": "d"}}})
        (macro / "gdp.parquet").write_bytes(b"gdp")
        _depend(downstream, acme__rates={"path": "../rates"}, macro={"path": "../macro"})
        pin_from_snapshots(downstream, store)
        _replace(rates / "_data" / "treasury.parquet", b"new numbers")
        _replace(macro / "gdp.parquet", b"new gdp")

        report = update_from_snapshots(downstream, ["rates"], store=store)  # the scope left off
        assert _statuses(report, "acme/rates")["treasury"] == "moved"
        assert _statuses(report, "macro")["gdp"] == "stale"

        report = update_from_snapshots(downstream, ["macro"], store=store)
        assert _statuses(report, "macro")["gdp"] == "moved"

    def test_a_name_that_is_not_a_dependency(self, downstream, rates, store):
        with pytest.raises(LockError) as e:
            update_from_snapshots(downstream, ["nope"], store=store)
        assert "Pipeline 'nope' not found" in str(e.value)
        assert "Declared in [dependencies]: acme/rates." in str(e.value)
        assert "In the catalog" not in str(e.value)

    def test_an_asset_no_longer_declared_is_dropped(self, downstream, rates, store):
        pin_from_snapshots(downstream, store)
        _write_manifest(
            rates,
            {"dataframes": {"treasury": {"path": "./_data/treasury.parquet", "docs": "d"}}},
        )
        report = update_from_snapshots(downstream, store=store)
        dropped = sorted(e.asset for e in report.events if e.status == "dropped")
        assert dropped == ["acme/rates:by_year", "acme/rates:chart/curve"]
        assert set(lock.read_lock(downstream).assets) == {"acme/rates:treasury"}

    def test_a_dependency_that_is_not_there_cannot_be_updated(self, downstream, rates, store):
        pin_from_snapshots(downstream, store)
        before = (downstream / LOCK_FILE).read_bytes()
        os.rename(rates, rates.with_name("rates_moved_away"))
        report = update_from_snapshots(downstream, store=store)
        assert [p.status for p in report.problems] == ["no_snapshot"]
        assert "there is no folder at" in report.problems[0].detail
        assert (downstream / LOCK_FILE).read_bytes() == before


class TestPinnedFrom:
    """Each dependency records the pipeline its pins came from, by that pipeline's own ID.

    The key a pipeline depends on another under is its own name for it;
    the store keeps a snapshot by the other's ID (docs_src/design/plan-0.3.0.md).
    """

    def test_it_is_the_pipeline_by_its_own_id_not_the_key(self, downstream, rates, store):
        _depend(downstream, curve={"path": "../rates"})
        pin_from_snapshots(downstream, store)
        (entry,) = lock.read_lock(downstream).dependencies
        assert entry["id"] == "curve" and entry["pinned_from"] == "rates"
        jsonschema.validate(
            json.loads((downstream / LOCK_FILE).read_text(encoding="utf-8")),
            json.loads(lock.schema_path().read_text(encoding="utf-8")),
        )

    def test_a_pin_kept_keeps_it(self, downstream, rates, store):
        pin_from_snapshots(downstream, store)
        _replace(rates / "_data" / "treasury.parquet", b"new numbers")
        report = pin_from_snapshots(downstream, store)
        assert _statuses(report)["treasury"] == "stale"
        assert lock.read_lock(downstream).dependencies[0]["pinned_from"] == "rates"

    def test_pin_leaves_a_lockfile_from_before_as_it_is(self, downstream, rates, store):
        """A pin that moves nothing writes nothing: a lockfile without it gains it when a pin is made or moved."""
        pin_from_snapshots(downstream, store)
        locked = lock.read_lock(downstream)
        for entry in locked.dependencies:
            del entry["pinned_from"]
        lock.write_lock(locked, downstream / LOCK_FILE)
        before = (downstream / LOCK_FILE).read_bytes()

        assert pin_from_snapshots(downstream, store).written is False
        assert (downstream / LOCK_FILE).read_bytes() == before
        update_from_snapshots(downstream, store=store)
        assert lock.read_lock(downstream).dependencies[0]["pinned_from"] == "rates"


class TestPinnedHash:
    def test_it_is_a_listing_of_the_pins(self):
        records = [
            {"id": "r:b", "content_hash": "sha256:" + "b" * 64},
            {"id": "r:a", "content_hash": "sha256:" + "a" * 64},
            {"id": "r:not_built"},
        ]
        listing = f"{'a' * 64}  r:a\n{'b' * 64}  r:b\n"
        assert lock.pinned_hash(records) == (
            "sha256:" + hashlib.sha256(listing.encode()).hexdigest()
        )
        assert lock.pinned_hash(reversed(records)) == lock.pinned_hash(records)

    def test_nothing_pinned_has_none(self):
        assert lock.pinned_hash([{"id": "r:not_built"}]) is None
        assert lock.pinned_hash([]) is None


class TestReadingAndWriting:
    def test_a_lockfile_reads_back_as_it_was_written(self, downstream, rates, store):
        pin_from_snapshots(downstream, store)
        locked = lock.read_lock(downstream / LOCK_FILE)
        assert isinstance(locked, Lock)
        assert lock.read_lock(downstream) == locked  # a directory will do
        assert locked.to_document() == json.loads((downstream / LOCK_FILE).read_text(encoding="utf-8"))
        assert set(locked.assets_of("acme/rates")) == set(locked.assets)
        assert locked.assets_of("nope") == {}

    def test_no_lockfile_is_none(self, work):
        assert lock.read_lock(work) is None
        assert lock.read_lock(work / LOCK_FILE) is None

    @pytest.mark.parametrize(
        "content",
        ["not json", "[]", '{"schema": "chartbook/lock/v9", "root": "x", "records": []}',
         '{"schema": "chartbook/lock/v1"}'],
    )
    def test_a_file_that_is_not_a_lockfile(self, work, content):
        (work / LOCK_FILE).write_text(content, encoding="utf-8", newline="\n")
        with pytest.raises(LockError, match="Cannot read"):
            lock.read_lock(work)

    def test_a_lockfile_from_a_later_version_says_so(self, work):
        (work / LOCK_FILE).write_text(
            '{"schema": "chartbook/lock/v9", "root": "x", "records": []}', encoding="utf-8", newline="\n"
        )
        with pytest.raises(LockError, match="reads 'chartbook/lock/v4'"):
            lock.read_lock(work)

    def test_write_lock_leaves_an_identical_file_alone(self, work):
        locked = Lock(root="p")
        assert lock.write_lock(locked, work / LOCK_FILE) is True
        assert lock.write_lock(locked, work / LOCK_FILE) is False
        assert json.loads((work / LOCK_FILE).read_text(encoding="utf-8"))["schema"] == SCHEMA
        assert not (work / (LOCK_FILE + ".tmp")).exists()


class TestSchemas:
    """The lockfile is in the index's format: no second one."""

    def test_the_file_fits_its_schema(self, downstream, rates, store):
        pin_from_snapshots(downstream, store)
        document = json.loads((downstream / LOCK_FILE).read_text(encoding="utf-8"))
        jsonschema.validate(document, json.loads(lock.schema_path().read_text(encoding="utf-8")))

    def test_each_asset_record_fits_the_indexs_schema_for_its_kind(
        self, downstream, rates, store
    ):
        _train(rates)
        pin_from_snapshots(downstream, store)
        records = json.loads((downstream / LOCK_FILE).read_text(encoding="utf-8"))["inputs"]["records"]
        kinds = set()
        for record in records[1:]:
            schema = json.loads(index.schema_path(record["kind"]).read_text(encoding="utf-8"))
            jsonschema.validate(record, schema)
            kinds.add(record["kind"])
        assert kinds == {"Dataframe", "Chart", "Model"}

    def test_each_dependency_fits_the_indexs_schema_for_one(self, downstream, rates, store):
        _depend(
            downstream,
            acme__rates={"path": "../rates"},
            crsp={"git": "https://example.org/acme/crsp.git"},
        )
        pin_from_snapshots(downstream, store)
        pipeline = json.loads(index.schema_path("Pipeline").read_text(encoding="utf-8"))
        dependency = pipeline["properties"]["dependencies"]["items"]
        for entry in lock.read_lock(downstream).dependencies:
            jsonschema.validate(entry, dependency)

    def test_the_schema_is_shipped_beside_the_indexs(self):
        assert lock.schema_path().parent.parent == index.SCHEMAS_DIR
        schema = json.loads(lock.schema_path().read_text(encoding="utf-8"))
        assert schema["properties"]["schema"] == {"const": SCHEMA}
        jsonschema.Draft202012Validator.check_schema(schema)


class TestStoreRoots:
    def test_a_lockfile_is_noted_and_the_note_replaced(self, store, work):
        lockfile = work / "p" / LOCK_FILE
        other = "sha256:" + "0" * 64
        store.add_root(lockfile, [HELLO])
        store.add_root(lockfile, [other, HELLO, other])
        assert store.roots() == [Root(lockfile, (other, HELLO))]

    def test_roots_are_listed_by_path(self, store, work):
        store.add_root(work / "b" / LOCK_FILE, [HELLO])
        store.add_root(work / "a" / LOCK_FILE, [HELLO])
        assert [root.lockfile.parent.name for root in store.roots()] == ["a", "b"]

    def test_forgetting_one(self, store, work):
        store.add_root(work / LOCK_FILE, [HELLO])
        assert store.remove_root(work / LOCK_FILE) is True
        assert store.remove_root(work / LOCK_FILE) is False
        assert store.roots() == []

    def test_a_store_with_no_notes(self, store):
        assert store.roots() == []
        assert store.remove_root("anything") is False
        assert not store.root.exists()

    def test_only_a_content_hash_is_noted(self, store, work):
        with pytest.raises(ValueError, match="is not a content hash"):
            store.add_root(work / LOCK_FILE, ["../../etc"])
        assert not store.root.exists()

    def test_a_note_that_cannot_be_read_stops_everything(self, store, work):
        store.add_root(work / LOCK_FILE, [HELLO])
        (note,) = (store.root / "_chartbook" / "roots").glob("*.json")
        note.write_text("not json", encoding="utf-8", newline="\n")
        with pytest.raises(StoreError, match="Cannot read"):
            store.roots()


def _commit_everything(directory: Path) -> None:
    """Commit everything in a pipeline's folder, its built data too, making it a repository first if need be.

    What a ``git`` dependency then pins from: its bytes come from its
    repository's commit, with no snapshot to keep them as well, so in the
    tests of ``store gc`` only lockfiles keep objects.
    """

    def git(*arguments: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *arguments],
            cwd=directory,
            capture_output=True,
            check=True,
        )

    if not (directory / ".git").exists():
        git("init", "--quiet", "-b", "main")
    git("add", "-A", "--", ".")
    git("commit", "--quiet", "-m", "Work", "--", ".")


def _pin_then_update(downstream: Path, rates: Path, pin, update) -> None:
    """Pin ``rates`` as a ``git`` dependency, then update it to a commit with new data.

    *pin* and *update* run the pin and the update, by the library or the
    command.
    """
    _commit_everything(rates)
    _depend(downstream, acme__rates={"git": "../rates"})
    pin()
    _replace(rates / "_data" / "treasury.parquet", b"new numbers")
    _commit_everything(rates)
    update()


class TestGc:
    """What no lockfile names can go.

    The dependency is a ``git`` one, so that nothing but a lockfile keeps
    an object; what a snapshot keeps is tested in tests/test_snapshot.py.
    """

    @pytest.fixture
    def moved(self, downstream, rates, store, monkeypatch):
        """A store with one object that an update left behind, an hour old."""
        _pin_then_update(downstream, rates, lambda: lock.pin(downstream, store), lambda: lock.update(downstream, store=store))
        _age(store, monkeypatch)
        return store

    def test_what_no_lockfile_names_can_go(self, moved, downstream):
        plan = lock.plan_gc(moved)
        assert plan.lockfiles == [(downstream / LOCK_FILE, True)]
        assert plan.kept == 3
        assert plan.delete == [(HELLO, 5)] and plan.size_bytes == 5
        assert plan.recent == [] and plan.forget == []
        # Planning removes nothing
        assert moved.has(HELLO)

        assert lock.run_gc(plan, moved) == (0, 1)
        assert not moved.has(HELLO)
        assert set(moved.hashes()) == lock.read_lock(downstream).hashes()
        assert moved.verify() == []
        assert lock.plan_gc(moved).delete == []

    def test_what_was_stored_in_the_last_hour_is_left_alone(self, downstream, rates, store):
        """A pin stores a file before it writes the lockfile that names it."""
        _pin_then_update(downstream, rates, lambda: lock.pin(downstream, store), lambda: lock.update(downstream, store=store))
        plan = lock.plan_gc(store)
        assert plan.delete == [] and plan.recent == [HELLO]
        assert lock.plan_gc(store, recent_seconds=0).delete == [(HELLO, 5)]

    def test_storing_an_object_again_makes_it_recent(self, moved, rates):
        _replace(rates / "_data" / "old.parquet", b"hello")
        moved.put(rates / "_data" / "old.parquet")
        assert lock.plan_gc(moved).recent == [HELLO]

    def test_another_projects_pins_are_kept(self, moved, downstream, rates, work, monkeypatch):
        """The store is shared. Clearing it out from one project spares the rest."""
        other = work / "other"
        old_rates = rates.with_name("old_rates")
        _write_manifest(old_rates, {"dataframes": {"t": {"path": "./t.parquet", "docs": "d"}}})
        (old_rates / "t.parquet").write_bytes(b"hello")
        _commit_everything(old_rates)
        _depend(other, old={"git": "../old_rates"})
        lock.pin(other, moved)
        _age(moved, monkeypatch)

        plan = lock.plan_gc(moved)
        assert [found for _, found in plan.lockfiles] == [True, True]
        assert plan.delete == [] and plan.kept == 4

    def test_a_lockfile_that_cannot_be_found_still_keeps_its_pins(self, moved, downstream):
        kept_before = lock.read_lock(downstream).hashes()
        os.rename(downstream, downstream.with_name("unplugged"))
        plan = lock.plan_gc(moved)
        assert plan.lockfiles == [(downstream / LOCK_FILE, False)]
        assert plan.kept == 3 and plan.delete == [(HELLO, 5)]
        lock.run_gc(plan, moved)
        assert set(moved.hashes()) == kept_before
        assert len(moved.roots()) == 1

    def test_unless_told_to_forget_it(self, moved, downstream):
        os.rename(downstream, downstream.with_name("deleted"))
        plan = lock.plan_gc(moved, forget_missing=True)
        assert plan.forget == [downstream / LOCK_FILE]
        assert plan.kept == 0 and len(plan.delete) == 4
        assert lock.run_gc(plan, moved) == (0, 4)
        assert list(moved.hashes()) == [] and moved.roots() == []

    def test_a_lockfile_is_read_as_it_is_now_and_its_note_still_keeps(self, moved, downstream):
        """Checked out at another commit, say, and not pinned again since: what the lockfile
        names now is kept, and so is what its note recorded at the last pin. A note only adds."""
        locked = lock.read_lock(downstream)
        by_year = locked.assets["acme/rates:by_year"]["content_hash"]
        del locked.assets["acme/rates:by_year"]
        lock.write_lock(locked, downstream / LOCK_FILE)
        assert by_year not in {h for h, _ in lock.plan_gc(moved).delete}
        moved.add_root(downstream / LOCK_FILE, locked.hashes())  # the next pin's note
        # Named by neither now; but where the pin keeps it is kept whole, as
        # any snapshot is, for the lockfile's other pins
        plan = lock.plan_gc(moved)
        assert by_year not in {h for h, _ in plan.delete} and len(plan.pinned_kept) == 1

    def test_a_lockfile_that_cannot_be_read_stops_it(self, moved, downstream):
        (downstream / LOCK_FILE).write_text("not json", encoding="utf-8", newline="\n")
        with pytest.raises(LockError, match="Cannot read"):
            lock.plan_gc(moved)
        assert moved.has(HELLO)

    def test_a_store_nobody_has_pinned_into(self, store, work, monkeypatch):
        (work / "f").write_bytes(b"hello")
        store.put(work / "f")
        _age(store, monkeypatch)
        plan = lock.plan_gc(store)
        assert plan.lockfiles == [] and plan.delete == [(HELLO, 5)]
        assert lock.plan_gc(FolderStore(work / "no_store")).delete == []


class TestCommands:
    @pytest.fixture
    def here(self, work, downstream, monkeypatch):
        """Run commands in the downstream pipeline, with a scratch store."""
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
        monkeypatch.chdir(downstream)
        return FolderStore(work / "store")

    def _run(self, *args, **kwargs):
        if args and args[0] in ("pin", "lock"):
            # What the other pipeline's owner does first
            project = Path(args[args.index("--project-dir") + 1]) if "--project-dir" in args else Path.cwd()
            snapshot_dependencies(project)
        return CliRunner().invoke(main, list(args), **kwargs)

    def test_pin(self, here, downstream):
        result = self._run("lock", "inputs")
        assert result.exit_code == 0, result.output
        (taken,) = snapshot.all_snapshots(here)
        assert result.output.splitlines() == [
            "acme/rates: 3 pinned, 1 not built",
            "  not built: acme/rates:model/ar1 (./_models/ar1)",
            f"  From its snapshot at {taken.commit[:7]}, made {taken.made_at[:10]} {taken.made_at[11:16]} UTC.",
            "Wrote chartbook.lock.",
        ]
        assert (downstream / LOCK_FILE).is_file()
        # The three pins, and the snapshot's index and documents
        assert set(here.hashes()) == taken.hashes() and len(taken.asset_hashes()) == 3

    def test_pin_again_says_nothing_moved(self, here, rates):
        self._run("lock", "inputs")
        _replace(rates / "_data" / "treasury.parquet", b"new numbers")
        result = self._run("lock", "inputs")
        assert result.exit_code == 0, result.output
        assert "acme/rates: 2 already pinned, 1 changed upstream since it was pinned, 1 not built" in (
            result.output
        )
        assert "  changed upstream: acme/rates:treasury" in result.output
        assert "chartbook.lock is unchanged." in result.output
        assert "1 pinned asset(s) have changed upstream. `chartbook lock inputs --update` moves the pins." in (
            result.output
        )

    def test_update_shows_what_moved(self, here, rates, downstream):
        self._run("lock", "inputs")
        _replace(rates / "_data" / "treasury.parquet", b"new numbers")
        now = hashing.hash_file(rates / "_data" / "treasury.parquet").content_hash
        result = self._run("lock", "inputs", "--update", "rates")
        assert result.exit_code == 0, result.output
        assert "acme/rates: 1 moved, 2 already pinned, 1 not built" in result.output
        # Found by a new user: 64 digits a line, where the docs show the start of each
        assert f"  acme/rates:treasury\n    {HELLO[:19]}… -> {now[:19]}…" in result.output
        assert now not in result.output and HELLO not in result.output
        assert "Wrote chartbook.lock." in result.output
        # The lockfile keeps the whole hash
        assert now in (downstream / LOCK_FILE).read_text(encoding="utf-8")

    def test_update_of_something_that_is_not_a_dependency(self, here):
        result = self._run("lock", "inputs", "--update", "nope")
        assert result.exit_code == 1
        assert result.output.startswith("Error: Pipeline 'nope' not found.")

    def test_a_dependency_that_cannot_be_pinned_fails(self, here, downstream):
        _depend(downstream, acme__rates={"path": "../not_cloned_yet"})
        result = self._run("lock", "inputs")
        assert result.exit_code == 1
        assert "acme/rates: cannot be pinned: there is no folder at" in result.output
        assert "1 thing(s) could not be pinned." in result.output

    def test_no_dependencies(self, here, downstream):
        _write_manifest(downstream, {"project": {"id": "downstream"}})
        result = self._run("lock", "inputs")
        assert result.exit_code == 0, result.output
        assert result.output.strip() == "No dependencies to pin."

    def test_pin_in_a_catalog_is_a_clean_error(self, here, work, monkeypatch):
        monkeypatch.chdir(create_catalog_project(work / "cat"))
        catalog = Path.cwd()
        (catalog / "chartbook.toml").rename(catalog / "catalog.toml")
        result = self._run("lock", "inputs")
        assert result.exit_code == 1
        assert result.output.startswith("Error: ") and "is a catalog" in result.output

    def test_project_dir(self, here, downstream, work, monkeypatch):
        monkeypatch.chdir(work)
        result = self._run("lock", "inputs", "--project-dir", str(downstream))
        assert result.exit_code == 0, result.output
        assert (downstream / LOCK_FILE).is_file()

    @pytest.fixture
    def garbage(self, here, downstream, rates, monkeypatch):
        """A store with one object that an update left behind, an hour old."""
        _pin_then_update(downstream, rates, lambda: self._run("lock", "inputs"), lambda: self._run("lock", "inputs", "--update"))
        _age(here, monkeypatch)
        return here

    def test_gc_dry_run_removes_nothing(self, garbage, downstream):
        result = self._run("store", "gc", "--dry-run")
        assert result.exit_code == 0, result.output
        said = result.output.splitlines()
        assert said[:3] == [
            "Kept: 3 object(s), named by 1 lockfile(s)",
            f"  {downstream / LOCK_FILE}",
            "Would remove 1 snapshot(s) a pin made from a repository and 1 object(s) that nothing names, 33 bytes:",
        ]
        # The folder the earlier pin kept them in is named, as any snapshot that goes is
        assert ", which a pin made " in said[3] and said[3].endswith(": no lockfile pins what it alone holds")
        assert said[4:] == [
            f"  {HELLO}  5 bytes",
            # With that folder: its own copies of the files the newer pin holds too
            "  and the removed snapshots' own copies of files a kept snapshot has too  28 bytes",
        ]
        assert garbage.has(HELLO)

    def test_gc_asks_first(self, garbage):
        result = self._run("store", "gc", input="n\n")
        assert result.exit_code == 0, result.output
        assert "Would remove 1 snapshot(s) a pin made from a repository and 1 object(s) that nothing names, 33 bytes:" in result.output
        assert "Remove them? [y/N]" in result.output
        assert "Nothing was removed." in result.output
        assert garbage.has(HELLO)

        result = self._run("store", "gc", input="y\n")
        assert "Moved 0 snapshot(s), 1 snapshot(s) a pin made from a repository and 1 object(s), 33 bytes, to the store's trash for 30 days: `chartbook store gc --undo` puts them back." in result.output
        assert not garbage.has(HELLO)

    def test_gc_with_no_answer_removes_nothing(self, garbage):
        result = self._run("store", "gc", input="")
        assert garbage.has(HELLO)
        assert "Removed" not in result.output

    def test_gc_yes(self, garbage):
        result = self._run("store", "gc", "--yes")
        assert result.exit_code == 0, result.output
        assert "Remove them?" not in result.output
        assert "Moved 0 snapshot(s), 1 snapshot(s) a pin made from a repository and 1 object(s), 33 bytes, to the store's trash for 30 days: `chartbook store gc --undo` puts them back." in result.output
        assert not garbage.has(HELLO)
        assert "Nothing to remove." in self._run("store", "gc").output

    def test_gc_says_what_it_spared_for_being_new(self, here, downstream, rates):
        _pin_then_update(downstream, rates, lambda: self._run("lock", "inputs"), lambda: self._run("lock", "inputs", "--update"))
        result = self._run("store", "gc", "--yes")
        assert "Kept: 1 object(s) nothing names, stored in the last hour" in result.output
        assert "Nothing to remove." in result.output
        assert here.has(HELLO)

    def test_gc_keeps_the_pins_of_a_lockfile_it_cannot_find(self, garbage, downstream):
        os.rename(downstream / LOCK_FILE, downstream / "moved.lock")
        result = self._run("store", "gc", "--yes")
        assert f"  {downstream / LOCK_FILE}  (not found; its pins are kept)" in result.output
        assert len(list(garbage.hashes())) == 3

        result = self._run("store", "gc", "--yes", "--forget-missing")
        assert f"  {downstream / LOCK_FILE}  (not found; forgotten)" in result.output
        assert "Moved 0 snapshot(s), 1 snapshot(s) a pin made from a repository and 3 object(s)" in result.output
        assert list(garbage.hashes()) == [] and garbage.roots() == []

    def test_gc_stops_at_a_lockfile_it_cannot_read(self, garbage, downstream):
        (downstream / LOCK_FILE).write_text("not json", encoding="utf-8", newline="\n")
        result = self._run("store", "gc", "--yes")
        assert result.exit_code == 1
        assert result.output.startswith("Error: Cannot read")
        assert "Nothing was removed." in result.output
        assert garbage.has(HELLO)

    def test_there_is_no_pinning_from_a_folder(self, here, downstream):
        """Decided 2026-10-16: a lockfile never records a read of another pipeline's working folder."""
        for command in (["lock", "inputs"], ["lock", "inputs", "--update"]):
            result = CliRunner().invoke(main, [*command, "--from-folder"])
            # Click words it "No such option: --from-folder" or "No such option '--from-folder'", by version
            assert result.exit_code == 2 and re.search(r"No such option:? '?--from-folder", result.output)
        with pytest.raises(TypeError, match="from_folder"):
            lock.pin(downstream, here, from_folder=True)
        with pytest.raises(TypeError, match="from_folder"):
            lock.update(downstream, store=here, from_folder=True)
        assert not (downstream / LOCK_FILE).exists()

    def test_sizes_are_written_for_people(self):
        from chartbook.cli import _format_bytes

        assert _format_bytes(5) == "5 bytes"
        assert _format_bytes(1536) == "1.5 KB"
        assert _format_bytes(5 * 1024**2) == "5.0 MB"
        assert _format_bytes(3 * 1024**4) == "3072.0 GB"

    def test_what_is_pinned_between_the_plan_and_the_yes_is_kept(self, here, downstream, work):
        """The plan is made again when the yes comes."""
        _write_manifest(work / "stray", {"dataframes": {"x": {"path": "./x.parquet", "docs": "d"}}})
        (work / "stray" / "x.parquet").write_bytes(b"stray bytes")
        stray = here.put(work / "stray" / "x.parquet")
        plan = lock.plan_gc(here, recent_seconds=0)
        assert [h for h, _ in plan.delete] == [stray.content_hash]
        # ...and before the yes, a project pins it
        _write_manifest(downstream, {"dependencies": {"stray": {"path": "../stray"}}})
        pin_from_snapshots(downstream, here)
        removed_snapshots, removed = lock.run_gc(plan, here)
        assert (removed_snapshots, removed) == (0, 0) and here.has(stray.content_hash)
