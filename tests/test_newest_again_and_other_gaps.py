"""Faults found by two people using one shared store for some weeks.

- After a snapshot of a side branch, or of an old commit made again for
  somebody's pin, the current commit could not be made the newest again:
  its files were in the store already, and ``chartbook snapshot`` said "No
  new snapshot", so whoever depended on the pipeline was given the
  experiment's data.
- A kept asset that was renamed lost its earlier versions at ``store gc``.
- Two IDs that differ only in capitals stopped every catalog over a store.
- ``chartbook audit`` named who reviewed a claim, and not that they rejected it.
"""

import re
import warnings
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import check, config, lock, sitefiles, snapshot
from chartbook.audit import _format_review_tags, evaluate_review_policies
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.missing import _quoted
from chartbook.store import FolderStore, default_store
from tests.test_lock_by_kind import _git


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    return tmp_path.resolve()


def _manifest(folder, table):
    (folder / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")


def _commit(folder, message="work"):
    _git(folder, "add", "-A")
    _git(folder, "commit", "-q", "-m", message)
    return _git(folder, "rev-parse", "HEAD").strip()


def _pipeline(work, name="up", pipeline_id="acme/up", **entry):
    folder = work / name
    folder.mkdir()
    (folder / "README.md").write_text("# Up\n", encoding="utf-8")
    (folder / "x.csv").write_text("a\n2\n", encoding="utf-8")
    _manifest(folder, {"project": {"id": pipeline_id, "lock_outputs": False}, "dataframes": {"x": {"path": "./x.csv", "docs": "d", **entry}}})
    _git(folder, "init", "-q", "-b", "main")
    _commit(folder)
    return folder


def _snapshot(folder, *more):
    result = CliRunner().invoke(main, ["snapshot", "--as-is", "--no-gc-reminder", "--project-dir", str(folder), *more])
    assert result.exit_code == 0, result.output
    return result.output


def _newest(work):
    return snapshot.readable_snapshots(FolderStore(work / "store"))[0][-1]


def _said(output):
    return " ".join(output.split())


class TestTheNewestAgain:
    def test_main_is_the_newest_again_after_a_side_branch(self, work):
        up = _pipeline(work)
        on_main = _git(up, "rev-parse", "HEAD").strip()
        _snapshot(up)
        _git(up, "switch", "-q", "-c", "try")
        (up / "x.csv").write_text("a\n999\n", encoding="utf-8")
        tried = _commit(up)
        _snapshot(up)
        assert _newest(work).commit == tried
        _git(up, "switch", "-q", "main")
        said = _said(_snapshot(up))
        assert "Snapshot made" in said and f"The newest was one of {tried[:7]}" in said
        assert _newest(work).commit == on_main
        # Once: it is the newest now
        assert "No new snapshot" in _snapshot(up)

    def test_so_is_the_current_commit_after_an_old_one_was_made_again(self, work):
        up = _pipeline(work)
        old = _git(up, "rev-parse", "HEAD").strip()
        (up / "x.csv").write_text("a\n3\n", encoding="utf-8")
        now = _commit(up)
        _snapshot(up)
        _git(up, "checkout", "-q", old)
        _snapshot(up)
        assert _newest(work).commit == old
        _git(up, "checkout", "-q", "main")
        assert "Snapshot made" in _snapshot(up) and _newest(work).commit == now

    def test_a_folder_behind_the_newest_does_not_move_everybody_back(self, work):
        up = _pipeline(work)
        old = _git(up, "rev-parse", "HEAD").strip()
        _snapshot(up)
        (up / "x.csv").write_text("a\n3\n", encoding="utf-8")
        now = _commit(up)
        _snapshot(up)
        _git(up, "checkout", "-q", old)
        said = _said(_snapshot(up))
        assert "No new snapshot" in said and f"The newest snapshot is of {now[:7]}, a later commit" in said
        assert _newest(work).commit == now

    def test_nor_does_a_branch_that_is_only_behind_the_one_it_is_pulled_from(self, work):
        up = _pipeline(work)
        _snapshot(up)
        _git(work, "clone", "-q", str(up), str(work / "theirs"))
        (up / "x.csv").write_text("a\n3\n", encoding="utf-8")
        now = _commit(up)
        _snapshot(up)
        _git(work / "theirs", "fetch", "-q")
        said = _said(_snapshot(work / "theirs"))
        assert "No new snapshot" in said and f"The newest snapshot is of {now[:7]}, a later commit" in said

    def test_nor_does_a_feature_branch_or_a_worktree_that_main_has_left_behind(self, work):
        up = _pipeline(work)
        _git(up, "switch", "-q", "-c", "feat")
        (up / "x.csv").write_text("a\n3\n", encoding="utf-8")
        _commit(up)
        _snapshot(up)
        _git(up, "switch", "-q", "main")
        _git(up, "merge", "-q", "feat")
        (up / "x.csv").write_text("a\n4\n", encoding="utf-8")
        now = _commit(up)
        _snapshot(up)
        _git(up, "switch", "-q", "feat")
        said = _said(_snapshot(up))
        assert "No new snapshot" in said and f"The newest snapshot is of {now[:7]}, a later commit" in said
        # From another folder, each command names this one
        assert f'git -C {_quoted(up)} commit --allow-empty -m "Same data, new version" chartbook run --snapshot --project-dir {_quoted(up)}' in said
        # With a commit of its own, snapshotted before main's: another line of work, and still not main's
        (up / "x.csv").write_text("a\n5\n", encoding="utf-8")
        _commit(up)
        _snapshot(up)
        _git(up, "switch", "-q", "main")
        assert "Snapshot made" in _snapshot(up) and _newest(work).commit == now
        _git(up, "switch", "-q", "feat")
        assert "a commit of the main branch, which this folder is not on" in _said(_snapshot(up))
        assert _newest(work).commit == now

    def test_mains_tip_checked_out_by_its_hash_is_main(self, work):
        """As a CI checkout has it."""
        up = _pipeline(work)
        tip = _git(up, "rev-parse", "HEAD").strip()
        _snapshot(up)
        _git(up, "switch", "-q", "-c", "try")
        (up / "x.csv").write_text("a\n3\n", encoding="utf-8")
        _commit(up)
        _snapshot(up)
        _git(up, "checkout", "-q", tip)
        assert "Snapshot made" in _snapshot(up) and _newest(work).commit == tip

    def test_a_clock_that_is_ahead_makes_no_record_at_every_call(self, work):
        from datetime import datetime, timedelta, timezone

        up = _pipeline(work)
        _snapshot(up)
        _git(up, "switch", "-q", "-c", "try")
        (up / "x.csv").write_text("a\n3\n", encoding="utf-8")
        _commit(up)
        snapshot.make(up, made_at=(datetime.now(timezone.utc) + timedelta(minutes=4)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        _git(up, "switch", "-q", "main")
        assert "by a clock that is ahead of this computer's" in _said(_snapshot(up))
        _snapshot(up)
        assert len(snapshot.readable_snapshots(FolderStore(work / "store"))[0]) == 2

    def test_a_complete_one_asked_for_in_a_folder_that_is_behind_says_what_it_did(self, work):
        up = _pipeline(work)
        (up / "big.csv").write_text("b\n" + "1\n" * 5000, encoding="utf-8")
        old = _commit(up)
        table = {"project": {"id": "acme/up", "lock_outputs": False}, "dataframes": {n: {"path": f"./{n}.csv", "docs": "d"} for n in ("x", "big")}}
        _manifest(up, table)
        first = _commit(up)
        _snapshot(up)
        commits = []
        for value in (3, 4):
            (up / "x.csv").write_text(f"a\n{value}\n", encoding="utf-8")
            commits.append(_commit(up))
            _snapshot(up)
        _git(up, "checkout", "-q", commits[0])
        said = _said(_snapshot(up, "--complete"))
        assert "Snapshot made" in said and "This is the newest snapshot now" in said and f"The newest was one of {commits[1][:7]}" in said
        assert old != first

    def test_nor_does_a_clone_without_the_newest_ones_commit(self, work):
        up = _pipeline(work)
        _snapshot(up)
        _git(work, "clone", "-q", str(up), str(work / "theirs"))
        (work / "theirs" / "x.csv").write_text("a\n3\n", encoding="utf-8")
        now = _commit(work / "theirs")
        _snapshot(work / "theirs")
        said = _said(_snapshot(up))
        assert "No new snapshot" in said and "a commit this clone does not have (`git fetch` may bring it)" in said
        assert _newest(work).commit == now

    def test_an_update_says_that_it_moved_back_to_an_earlier_commit(self, work):
        up = _pipeline(work)
        old = _git(up, "rev-parse", "HEAD").strip()
        (up / "x.csv").write_text("a\n3\n", encoding="utf-8")
        now = _commit(up)
        _snapshot(up)
        down = work / "down"
        down.mkdir()
        _manifest(down, {"project": {"id": "acme/down"}, "dependencies": {"acme/up": {}}})
        assert not [e for e in lock.pin(down).events if e.status == "behind"]
        _git(up, "checkout", "-q", old)
        _snapshot(up)
        (event,) = [e for e in lock.update(down).events if e.status == "behind"]
        assert f"the newest snapshot is of {old[:7]}, an earlier commit than the {now[:7]} pinned before" in event.detail


class TestAKeptAssetThatWasRenamed:
    def _renamed(self, work, entry):
        up = _pipeline(work, keep=True)
        for at, value in (("2026-01-01T00:00:00Z", 1), ("2026-01-02T00:00:00Z", 2)):
            (up / "x.csv").write_text(f"a\n{value}\n", encoding="utf-8")
            _git(up, "add", "-A")
            _git(up, "commit", "-q", "--allow-empty", "-m", "data")
            snapshot.make(up, made_at=at)
        _manifest(up, {"project": {"id": "acme/up", "lock_outputs": False}, "dataframes": entry})
        _commit(up)
        snapshot.make(up, made_at="2026-01-03T00:00:00Z")
        return up

    def test_its_versions_stay_and_the_screen_says_why(self, work):
        self._renamed(work, {"X": {"path": "./x.csv", "docs": "d", "keep": True}})
        plan = lock.plan_gc(keep_days=0)
        assert sorted((kept.name, kept.gone) for kept in plan.kept_versions) == [("X", False), ("x", True), ("x", True)]
        said = _said(CliRunner().invoke(main, ["store", "gc", "--dry-run", "--verbose", "--keep-days", "0"]).output)
        assert "Nothing can go." in said and "It was renamed or taken out of chartbook.toml since" in said

    def test_the_entry_put_back_without_the_mark_lets_them_go(self, work):
        up = self._renamed(work, {"y": {"path": "./x.csv", "docs": "d"}})
        for day, entries in (("04", {"x": {"path": "./gone.csv", "docs": "d"}, "y": {"path": "./x.csv", "docs": "d"}}), ("05", {"y": {"path": "./x.csv", "docs": "d"}})):
            _manifest(up, {"project": {"id": "acme/up", "lock_outputs": False}, "dataframes": entries})
            _commit(up)
            snapshot.make(up, made_at=f"2026-01-{day}T00:00:00Z")
        assert lock.plan_gc(keep_days=0).kept_versions == []


class TestAnIdInOtherCapitals:
    def test_its_first_snapshot_is_refused_and_the_store_is_as_it_was(self, work):
        up = _pipeline(work)
        _snapshot(up)
        _manifest(up, {"project": {"id": "acme/Up", "lock_outputs": False}, "dataframes": {"x": {"path": "./x.csv", "docs": "d"}}})
        _commit(up)
        with pytest.raises(snapshot.SnapshotError, match="has snapshots of acme/up, and this pipeline's ID is acme/Up"):
            snapshot.make(up)
        assert len(snapshot.readable_snapshots(FolderStore(work / "store"))[0]) == 1

    def test_a_run_says_so_before_it_builds(self, work):
        up = _pipeline(work)
        _snapshot(up)
        _manifest(up, {"project": {"id": "acme/Up", "lock_outputs": False}, "scripts": {"build": "echo ran > ran.txt"}, "dataframes": {"x": {"path": "./x.csv", "docs": "d"}}})
        _commit(up)
        result = CliRunner().invoke(main, ["run", "--snapshot", "--no-gc-reminder", "--project-dir", str(up)])
        assert result.exit_code == 1 and "Nothing was built." in _said(result.output) and not (up / "ran.txt").exists()

    def test_one_the_store_has_already_goes_on(self, work, monkeypatch):
        up = _pipeline(work)
        _snapshot(up)
        other = _pipeline(work, "other", "acme/Up")
        with monkeypatch.context() as before:
            before.setattr(snapshot, "_refuse_an_id_in_other_capitals", lambda *a: None)
            snapshot.make(other)
        for folder in (up, other):
            (folder / "x.csv").write_text("a\n7\n", encoding="utf-8")
            _commit(folder)
            assert snapshot.make(folder).made

    def test_a_catalog_names_the_one_whose_snapshots_are_older(self):
        index = {"records": [
            {"kind": "Pipeline", "id": "acme/Up", "snapshots": [{"made_at": "2026-02-01T00:00:00Z"}]},
            {"kind": "Pipeline", "id": "acme/up", "snapshots": [{"made_at": "2026-01-01T00:00:00Z"}]},
        ]}
        with pytest.raises(ValueError, match="chartbook catalog disable acme/up`"):
            sitefiles.refuse_pages_that_would_collide(index)


def _review(verdict, at, who="Bob", scope="value", asset="acme/up:claim/k", **fields):
    return {
        "kind": "Review", "id": f"r{at}", "asset": asset, "scope": scope, "current": True,
        "fields": {"reviewer": who, "reviewed_at": f"2026-01-0{at}T00:00:00Z", **({"verdict": verdict} if verdict else {}), **fields},
    }


class TestWhatAReviewerSaidLast:
    CLAIM = {"kind": "Claim", "id": "acme/up:claim/k", "ref": {"kind": "claim", "name": "k"}}
    POLICY = {"reviews": [{"kinds": ["claim"], "scope": "text", "match": {"verdict": "approved"}}]}

    def _passes(self, *reviews):
        return not evaluate_review_policies([self.CLAIM, *reviews], self.POLICY)

    def test_the_audit_says_the_verdict_and_the_latest_of_each_person(self):
        assert _format_review_tags([_review("rejected", 1)]) == "Bob (rejected)"
        assert _format_review_tags([_review("approved", 1, role="lead"), _review("rejected", 2)]) == "Bob (rejected)"
        assert _format_review_tags([_review("rejected", 2), _review("approved", 1)]) == "Bob (rejected)"

    def test_an_approval_taken_back_meets_no_rule(self):
        assert self._passes(_review("approved", 1))
        assert not self._passes(_review("approved", 1), _review("rejected", 2))
        assert self._passes(_review("rejected", 1), _review("approved", 2))
        # Another person's word is their own, and so is one of the definition alone
        assert self._passes(_review("approved", 1), _review("rejected", 2, who="Maya"))
        assert self._passes(_review("approved", 1), _review("rejected", 2, scope="definition"))
        # In two roles, two verdicts are two findings, and neither takes the other back
        replicated = {"reviews": [{"kinds": ["claim"], "scope": "text", "match": {"verdict": "replicated", "role": "replicator"}}, *self.POLICY["reviews"]]}
        both = [_review("replicated", 1, role="replicator"), _review("approved", 2, role="editor")]
        assert not evaluate_review_policies([self.CLAIM, *both], replicated)
        # Two roles, one verdict; and a later note with no verdict takes nothing back
        assert self._passes(_review("approved", 1, role="lead"), _review("approved", 2, role="ivv"))
        assert self._passes(_review("approved", 1), _review(None, 2))

    def test_an_approval_of_the_whole_is_taken_back_for_the_one_rejected(self):
        whole = _review("approved", 1, scope="pipeline", asset="acme/up")
        assert self._passes(whole)
        assert not self._passes(whole, _review("rejected", 2))


class TestRestoreKeepsToTheBranch:
    def _model(self, work):
        folder = work / "m"
        folder.mkdir()
        (folder / "README.md").write_text("# M\n", encoding="utf-8")
        (folder / ".gitignore").write_text("m.bin\n", encoding="utf-8")
        (folder / "m.bin").write_text("A", encoding="utf-8")
        _manifest(folder, {"project": {"id": "acme/m", "lock_outputs": False}, "models": {"m": {"path": "./m.bin", "keep": True}}})
        _git(folder, "init", "-q", "-b", "main")
        _commit(folder)
        return folder

    def test_another_branchs_newer_model_is_not_put_back_here(self, work):
        folder = self._model(work)
        snapshot.make(folder, made_at="2026-01-01T00:00:00Z")
        _git(folder, "switch", "-q", "-c", "side")
        (folder / "note.txt").write_text("b", encoding="utf-8")
        _commit(folder)
        (folder / "m.bin").write_text("B", encoding="utf-8")
        snapshot.make(folder, made_at="2026-01-02T00:00:00Z")
        _git(folder, "switch", "-q", "main")
        (folder / "m.bin").unlink()
        snapshot.restore(folder)
        assert (folder / "m.bin").read_text(encoding="utf-8") == "A"
        # A commit after it, with no snapshot of its own: still this branch's
        (folder / "more.txt").write_text("c", encoding="utf-8")
        _commit(folder)
        (folder / "m.bin").unlink()
        assert "One made later, on 2026-01-02, is of" in snapshot.restore(folder).remarks["model/m"]
        assert (folder / "m.bin").read_text(encoding="utf-8") == "A"

    def test_an_amended_commits_version_is_newer_than_the_one_before(self, work):
        folder = self._model(work)
        snapshot.make(folder, made_at="2026-01-01T00:00:00Z")
        (folder / "note.txt").write_text("b", encoding="utf-8")
        _commit(folder)
        (folder / "m.bin").write_text("B", encoding="utf-8")
        snapshot.make(folder, made_at="2026-01-02T00:00:00Z")
        _git(folder, "commit", "-q", "--amend", "-m", "better words")
        (folder / "m.bin").unlink()
        said = snapshot.restore(folder).remarks["model/m"]
        assert (folder / "m.bin").read_text(encoding="utf-8") == "B" and "a commit this branch had before it was amended or rebased" in said

    def test_a_deleted_branchs_model_is_named_and_not_put_back(self, work):
        folder = self._model(work)
        snapshot.make(folder, made_at="2026-01-01T00:00:00Z")
        _git(folder, "switch", "-q", "-c", "exp")
        (folder / "note.txt").write_text("b", encoding="utf-8")
        _commit(folder)
        (folder / "m.bin").write_text("B", encoding="utf-8")
        snapshot.make(folder, made_at="2026-01-02T00:00:00Z")
        _git(folder, "switch", "-q", "main")
        _git(folder, "branch", "-q", "-D", "exp")
        (folder / "more.txt").write_text("c", encoding="utf-8")
        _commit(folder)
        (folder / "m.bin").unlink()
        said = snapshot.restore(folder).remarks["model/m"]
        assert (folder / "m.bin").read_text(encoding="utf-8") == "A" and "a commit no branch has now" in said

    @pytest.mark.parametrize("moved", [True, False])
    def test_a_commit_that_a_reset_took_off_is_not_this_branchs(self, work, moved):
        """`git branch exp; git reset --hard HEAD~1` moves a commit made on the wrong branch; without the first, it throws an experiment away."""
        folder = self._model(work)
        snapshot.make(folder, made_at="2026-01-01T00:00:00Z")
        (folder / "docs.txt").write_text("d", encoding="utf-8")
        _commit(folder)
        (folder / "note.txt").write_text("b", encoding="utf-8")
        _commit(folder)
        _git(folder, "commit", "-q", "--amend", "-m", "an experiment")
        (folder / "m.bin").write_text("B", encoding="utf-8")
        snapshot.make(folder, made_at="2026-01-02T00:00:00Z")
        if moved:
            _git(folder, "branch", "exp")
        _git(folder, "reset", "-q", "--hard", "HEAD~1")
        (folder / "m.bin").unlink()
        said = snapshot.restore(folder).remarks["model/m"]
        assert (folder / "m.bin").read_text(encoding="utf-8") == "A" and "One made later" in said
        assert ("a commit of another branch" if moved else "a commit no branch has now") in said

    @pytest.mark.parametrize("said, counts", [
        ("commit (amend): x", True), ("rebase (finish): refs/heads/main onto 1234", True), ("rebase -i (finish): refs/heads/main onto 1", True),
        ("pull --rebase https://x.org/up.git main (finish): refs/heads/main onto 1", True), ("rebase finished: refs/heads/main onto 1", True),
        ("reset: moving to HEAD~1", False), ("commit: rebase (finish)", False), ("pull: Fast-forward", False), ("merge x: Fast-forward", False),
    ])
    def test_what_the_log_says_of_a_commit_in_place_of_others(self, said, counts):
        assert bool(snapshot._IN_PLACE_OF_OTHERS.match(said)) is counts

    def test_a_rebased_commits_version_is_this_branchs(self, work):
        folder = self._model(work)
        snapshot.make(folder, made_at="2026-01-01T00:00:00Z")
        _git(folder, "branch", "base")
        for name in ("one", "two"):
            (folder / f"{name}.txt").write_text(name, encoding="utf-8")
            _commit(folder)
            if name == "one":
                (folder / "m.bin").write_text("B", encoding="utf-8")
                snapshot.make(folder, made_at="2026-01-02T00:00:00Z")
        _git(folder, "switch", "-q", "base")
        (folder / "theirs.txt").write_text("t", encoding="utf-8")
        _commit(folder)
        _git(folder, "switch", "-q", "main")
        _git(folder, "rebase", "-q", "base")
        (folder / "m.bin").unlink()
        said = snapshot.restore(folder).remarks["model/m"]
        assert (folder / "m.bin").read_text(encoding="utf-8") == "B" and "before it was amended or rebased" in said

    def test_a_later_snapshot_of_an_older_commit_is_not_called_another_branchs(self, work):
        folder = self._model(work)
        first = _git(folder, "rev-parse", "HEAD").strip()
        (folder / "note.txt").write_text("b", encoding="utf-8")
        _commit(folder)
        snapshot.make(folder, made_at="2026-01-01T00:00:00Z")
        _git(folder, "checkout", "-q", first)
        (folder / "m.bin").write_text("B", encoding="utf-8")
        snapshot.make(folder, made_at="2026-01-02T00:00:00Z")
        _git(folder, "switch", "-q", "main")
        (folder / "m.bin").unlink()
        said = snapshot.restore(folder).remarks["model/m"]
        assert (folder / "m.bin").read_text(encoding="utf-8") == "A" and "an older commit of this branch" in said

    def test_a_table_put_back_first_keeps_to_the_branch_and_stops_nothing(self, work):
        folder = work / "m"
        (folder / "_o").mkdir(parents=True)
        (folder / "README.md").write_text("# M\n", encoding="utf-8")
        (folder / ".gitignore").write_text("/_o/\n", encoding="utf-8")
        _manifest(folder, {
            "project": {"id": "acme/m", "lock_outputs": False},
            "tables": {"t": {"path": "./_o/t.toml", "keep": True}}, "dataframes": {"zed": {"path": "./_o/zed.csv", "keep": True}},
        })

        def built(value: int) -> None:
            (folder / "_o").mkdir(exist_ok=True)
            (folder / "_o" / "t.toml").write_text(f"a = {value}\n", encoding="utf-8")
            (folder / "_o" / "zed.csv").write_text(f"a\n{value}\n", encoding="utf-8")

        built(1)
        _git(folder, "init", "-q", "-b", "main")
        _commit(folder)
        snapshot.make(folder, made_at="2026-01-01T00:00:00Z")
        _git(folder, "switch", "-q", "-c", "side")
        (folder / "note.txt").write_text("b", encoding="utf-8")
        _commit(folder)
        built(999)
        snapshot.make(folder, made_at="2026-01-02T00:00:00Z")
        _git(folder, "switch", "-q", "main")
        for file in ("t.toml", "zed.csv"):
            (folder / "_o" / file).unlink()
        done = snapshot.restore(folder)
        assert [name for name, *_ in done.put_back] == ["table/t", "zed"] or len(done.put_back) == 2
        assert (folder / "_o" / "t.toml").read_text(encoding="utf-8") == "a = 1\n"
        assert (folder / "_o" / "zed.csv").read_text(encoding="utf-8") == "a\n1\n"

    def test_where_only_another_branch_has_one_it_is_said(self, work):
        folder = self._model(work)
        _git(folder, "switch", "-q", "-c", "side")
        (folder / "note.txt").write_text("b", encoding="utf-8")
        theirs = _commit(folder)
        snapshot.make(folder)
        _git(folder, "switch", "-q", "main")
        (folder / "m.bin").unlink()
        said = snapshot.restore(folder).remarks["model/m"]
        assert f"It is of {theirs[:7]}, a commit of another branch" in said


class TestAResultsPin:
    def test_a_display_file_git_ignores_does_not_go_in_and_out_of_the_lockfile(self, work):
        up = work / "up"
        (up / "tables").mkdir(parents=True)
        (up / "_o").mkdir()
        (up / "README.md").write_text("# Up\n", encoding="utf-8")
        (up / ".gitignore").write_text("/_o/\n", encoding="utf-8")
        (up / "tables" / "t.toml").write_text("a = 1\n", encoding="utf-8")
        (up / "_o" / "t.tex").write_text("\\begin{tabular}{l}1\\\\\\end{tabular}\n", encoding="utf-8")
        _manifest(up, {"project": {"id": "acme/up", "lock_outputs": False}, "tables": {"t": {"path": "./_o/t.tex", "data_path": "./tables/t.toml"}}})
        _git(up, "init", "-q", "-b", "main")
        _commit(up)
        snapshot.make(up)
        down = work / "down"
        down.mkdir()
        _manifest(down, {"project": {"id": "acme/down"}, "dependencies": {"acme/up": {"path": "../up", "mode": "results"}}})
        lock.pin(down)
        first = (down / "chartbook.lock").read_text(encoding="utf-8")
        for again in (lock.pin, lock.update, lock.pin, lock.update):
            again(down)
            assert (down / "chartbook.lock").read_text(encoding="utf-8") == first


class TestSearchReadsTheNewest:
    def test_a_text_and_a_tag_that_changed_since_the_site_was_built(self, work, monkeypatch):
        home = work / "home"
        home.mkdir()
        monkeypatch.setattr(config, "get_config_dir", lambda: home, raising=False)
        up = _pipeline(work)
        claim = {"name": "Share", "body": "The share is [50%](#x).", "data": {"x": {"value": 50.0, "unit": "pct"}}, "tags": ["CRSP"]}
        table = {"project": {"id": "acme/up", "lock_outputs": False}, "claims": {"c": claim}, "dataframes": {"x": {"path": "./x.csv", "docs": "d"}}}
        _manifest(up, table)
        _commit(up)
        old = snapshot.make(up, made_at="2026-01-01T00:00:00Z").snapshot
        from chartbook import cli

        catalog = {"project": {"type": "catalog"}, "store_pipelines": ["acme/up"], "pipelines": {}}
        site = [
            {"kind": "Pipeline", "id": "acme/up", "snapshots": [{"commit": old.commit, "made_at": old.made_at}]},
            {"kind": "Claim", "id": "acme/up:claim/c", "pipeline": "acme/up", "body": claim["body"], "tags": ["CRSP"]},
        ]
        assert cli._of_the_newest_snapshots(catalog, site) == site
        table["claims"]["c"] = {**claim, "body": "The share is [60%](#x).", "data": {"x": {"value": 60.0, "unit": "pct"}}, "tags": ["WRDS"]}
        _manifest(up, table)
        _commit(up)
        snapshot.make(up)
        (now,) = [r for r in cli._of_the_newest_snapshots(catalog, site) if r["kind"] == "Claim"]
        assert "60%" in now["body"] and now["tags"] == ["WRDS"]

    def test_the_tags_of_a_snapshot_an_older_chartbook_made_are_as_written(self, work, monkeypatch):
        from chartbook import index, manifest

        up = _pipeline(work)
        (up / "more.toml").write_text('[claims.c]\nname = "C"\nbody = "It rose."\ntags = ["driver\'s GDP", "repo"]\n', encoding="utf-8")
        _manifest(up, {
            "project": {"id": "acme/up", "lock_outputs": False, "includes": ["more.toml"]},
            "dataframes": {"x": {"path": "./x.csv", "docs": "d", "tags": ["GDP", "MiB"]}},
        })
        _commit(up)
        with monkeypatch.context() as older:
            older.setattr(manifest, "tags_as_written", lambda tags, where="": [tag.title() for tag in tags])
            older.setattr(index, "__version__", "0.8.0")
            taken = snapshot.make(up).snapshot
        own = default_store()
        held = own.files(taken.index["content_hash"], taken.pipeline, name=snapshot.INDEX_FILE, snapshot=(taken.commit, taken.made_at)).one.location
        assert '"Gdp"' in Path(held).read_text(encoding="utf-8")
        tags = {r["id"]: r["tags"] for r in snapshot.stored_index(taken, own)[0] if r.get("tags")}
        assert tags == {"acme/up:x": ["GDP", "MiB"], "acme/up:claim/c": ["driver's GDP", "repo"]}

    def test_a_manifest_whose_file_has_not_arrived_is_not_kept_as_one_with_no_tags(self, work, monkeypatch):
        from chartbook import index, manifest

        up = _pipeline(work)
        _manifest(up, {"project": {"id": "acme/up", "lock_outputs": False}, "dataframes": {"x": {"path": "./x.csv", "docs": "d", "tags": ["GDP"]}}})
        _commit(up)
        with monkeypatch.context() as older:
            older.setattr(manifest, "tags_as_written", lambda tags, where="": [tag.title() for tag in tags])
            older.setattr(index, "__version__", "0.8.0")
            taken = snapshot.make(up).snapshot
        own = default_store()
        real = snapshot._read_regular_file

        def away(path, *a, **k):
            if Path(path).name == "chartbook.toml":
                raise OSError("still arriving")
            return real(path, *a, **k)

        with monkeypatch.context() as syncing:
            syncing.setattr(snapshot, "_read_regular_file", away)
            assert any(r.get("tags") == ["Gdp"] for r in snapshot.stored_index(taken, own)[0])
        assert any(r.get("tags") == ["GDP"] for r in snapshot.stored_index(taken, own)[0])

    def test_a_manifest_file_is_read_once_for_all_the_snapshots_that_have_it(self, work, monkeypatch):
        from chartbook.config import get_cache_path
        from chartbook import index, manifest

        up = _pipeline(work)
        (up / "t.toml").write_text("a = 1\n", encoding="utf-8")
        _manifest(up, {
            "project": {"id": "acme/up", "lock_outputs": False}, "tables": {"t": {"path": "./t.toml"}},
            "dataframes": {"x": {"path": "./x.csv", "docs": "d", "tags": ["GDP"]}},
        })
        with monkeypatch.context() as older:
            older.setattr(manifest, "tags_as_written", lambda tags, where="": [tag.title() for tag in tags])
            older.setattr(index, "__version__", "0.8.0")
            for i in range(3):
                (up / "note.txt").write_text(str(i), encoding="utf-8")
                _commit(up)
                snapshot.make(up)
        read = []
        real = snapshot._read_regular_file
        monkeypatch.setattr(snapshot, "_read_regular_file", lambda path, *a, **k: (read.append(Path(path).name), real(path, *a, **k))[1])
        monkeypatch.setattr(snapshot, "_MANIFEST_TAGS", {})
        own = default_store()
        for taken in snapshot.readable_snapshots(own)[0]:
            assert any(r.get("tags") == ["GDP"] for r in snapshot.stored_index(taken, own)[0])
        assert read.count("chartbook.toml") == 1 and "t.toml" not in read
        # And by the next command not at all: `ls` and `search` read those of every pipeline, each time
        monkeypatch.setattr(snapshot, "_MANIFEST_TAGS", {})
        for taken in snapshot.readable_snapshots(own)[0]:
            assert any(r.get("tags") == ["GDP"] for r in snapshot.stored_index(taken, own)[0])
        assert read.count("chartbook.toml") == 1
        kept = sorted((get_cache_path() / "tags").glob("*.json"))
        assert len(kept) == 1  # the three have the same documents
        for times, broken in enumerate(("{", "[[1, 2, 3]]", "", '{"a": 1}'), 2):
            kept[0].write_text(broken, encoding="utf-8")
            monkeypatch.setattr(snapshot, "_MANIFEST_TAGS", {})
            for taken in snapshot.readable_snapshots(own)[0]:
                assert any(r.get("tags") == ["GDP"] for r in snapshot.stored_index(taken, own)[0])
            assert read.count("chartbook.toml") == times

    def test_records_of_the_wrong_types_do_not_stop_a_search(self):
        from chartbook.cli import _of_plain_types

        assert _of_plain_types({"id": "a", "tags": 5, "body": ["x"], "pages": "p"}) == {"id": "a"}
        assert _of_plain_types({"id": "a", "tags": ["GDP", 5]}) == {"id": "a", "tags": ["GDP"]}

    def test_a_type_that_does_not_exist_is_refused(self, work):
        up = _pipeline(work)
        result = CliRunner().invoke(main, ["search", "x", "--type", "nope", "--project-dir", str(up)])
        assert result.exit_code == 2 and "There is no type 'nope'" in _said(result.output)


class TestACitationOfAPin:
    """What a catalog says of a value whose pinned snapshot is not the newest (``ReactWriter._pinned_entry``)."""

    DEPS = {"acme/up": {"id": "acme/up", "location": {"commit": "a" * 40}, "snapshot": "2026-01-01T00:00:00Z"}}
    LINE = {"commit": "a" * 40, "made_at": "2026-01-01T00:00:00Z", "name": "v1", "content_hash": "h1", "spec_hash": "s1"}

    def _entry(self, **target):
        from chartbook.writers.react import ReactWriter

        return ReactWriter._pinned_entry({"pipeline": "acme/up", "snapshots": [self.LINE], **target}, "acme/down", self.DEPS)

    def test_what_differs(self):
        assert self._entry(content_hash="h1", spec_hash="s2") is None  # its tags alone changed
        assert self._entry(content_hash="h2", spec_hash="s1") == self.LINE
        assert self._entry(content_hash="h1", _pinned={"v1": {"same": False}}) == self.LINE  # a claim's sentence
        assert self._entry(content_hash="h2", _pinned={"v1": {"same": True}}) is None

    def test_a_pin_the_catalog_has_no_snapshot_of(self):
        other = {**self.LINE, "commit": "b" * 40}
        assert self._entry(snapshots=[other], content_hash="h2") == {"commit": "a" * 40, "absent": True}

    def test_scripts_a_frame_does_not_run(self):
        from chartbook.writers.react import draws_with_blocked_scripts as blocked

        assert blocked('<script src="https://cdn.x/a.js"></script>') and not blocked("<script>vegaEmbed('#v', spec)</script>")
        assert blocked('<script type="module">import x from "https://cdn.x/a.js"</script>')
        assert blocked("<script>import('https://cdn.x/a.js')</script>")
        assert not blocked('<!-- <script src="https://cdn.x/a.js"></script> --><svg/>')
        assert not blocked("<script>\n// import('https://x.org')\n/* import('https://x.org') */ let u = 'https://x.org';</script><svg/>")

    def test_what_a_string_or_a_comment_holds(self):
        from chartbook.writers.react import draws_with_blocked_scripts as blocked

        assert blocked("""<script>var a = "<!--";</script><script>import('https://x.org')</script><p>--></p>""")
        assert blocked('<script>/* a note */ import("https://x.org")</script>')

    @pytest.mark.parametrize("piece", ["<!--", " /*", "import ", "<script ", "<script>", " //", "import{a", "import(/*"])
    def test_a_file_written_to_be_slow_is_not(self, piece):
        import time

        from chartbook.writers.react import _from_the_web
        from chartbook.writers.react import draws_with_blocked_scripts as blocked

        for html in (piece * 60_000, "<script>" + piece * 60_000, "<script>import" + " " * 200_000 + piece):
            began = time.perf_counter()
            blocked(html), _from_the_web(html)
            assert time.perf_counter() - began < 5, html[:40]


class TestSmallThings:
    def test_the_impact_names_every_macro_of_the_paper(self, work):
        up = _pipeline(work)
        (up / "fig.png").write_bytes(b"png")
        (up / "paper.tex").write_text("\\cbchart{fig} text\n\\cbval{table/t}{a}\n% \\cbchart{fig}\n", encoding="utf-8")
        (up / "t.toml").write_text("a = 1\n", encoding="utf-8")
        _manifest(up, {
            "project": {"id": "acme/up", "lock_outputs": False, "tex_files": ["paper.tex"]}, "tables": {"t": {"path": "./t.toml"}},
            "charts": {"fig": {"path": "./fig.png", "depends_on": ["dataframe/x"]}}, "dataframes": {"x": {"path": "./x.csv", "docs": "d"}},
        })
        _commit(up)
        for asset, line in (("chart/fig", "paper.tex:1   \\cbchart{fig}"), ("dataframe/x", "paper.tex:1   \\cbchart{fig}"), ("table/t", "paper.tex:2   \\cbval{table/t}{a}")):
            said = CliRunner().invoke(main, ["audit", "--impact", asset, "--project-dir", str(up)]).output
            assert re.search(r"1 citation in the paper depends? on ", said) and line in said, said

    def test_publish_does_not_count_what_is_in_a_database(self):
        from chartbook.publish import in_a_source, staged_asset_summary

        manifest = {"dataframes": {"a": {"path": "./a.parquet"}, "b": {"source": "db", "table": "b"}, "c": {"source": "db", "table": "c", "publish": False}}}
        assert in_a_source(manifest) == ["b"] and staged_asset_summary(manifest) == {"dataframes": ["a"]}

    def test_a_date_col_that_is_a_list_is_refused_with_its_place(self, work):
        up = _pipeline(work, date_col=["a"])
        with pytest.raises(ValueError, match=r"\[dataframes.x\] date_col must be the name of one column"):
            load_manifest(up)

    @pytest.mark.parametrize("section, entry, said", [
        ("tables", {"data_path": "./x.csv", "key_cols": 1}, "key_cols must be a list of column names"),
        ("claims", {"data_path": 1}, "data_path must be a path in quotes"),
    ])
    def test_a_snapshot_says_a_wrong_type_in_a_sentence(self, work, section, entry, said):
        up = _pipeline(work)
        _manifest(up, {"project": {"id": "acme/up", "lock_outputs": False}, section: {"k": {"name": "K", **entry}}, "dataframes": {"x": {"path": "./x.csv", "docs": "d"}}})
        _commit(up)
        result = CliRunner().invoke(main, ["snapshot", "--as-is", "--project-dir", str(up)])
        assert result.exit_code == 1 and said in _said(result.output) and "Traceback" not in result.output
        assert result.exception is None or isinstance(result.exception, SystemExit)

    def test_columns_that_differ_in_capitals_are_said(self, work):
        up = _pipeline(work)
        (up / "x.csv").write_text("Beta,beta,z\n1,2,3\n", encoding="utf-8")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            check.check_index_columns(load_manifest(up), up)
        assert any("differ only in capitals: 'Beta', 'beta'" in str(one.message) for one in caught)

    def test_the_impact_of_an_asset_no_pin_has_is_refused(self, work):
        up = _pipeline(work)
        _snapshot(up)
        down = work / "down"
        down.mkdir()
        _manifest(down, {"project": {"id": "acme/down"}, "dependencies": {"up": {"path": "../up"}}})
        early = CliRunner().invoke(main, ["audit", "--impact", "up:dataframe/x", "--project-dir", str(down)])
        assert "Run `chartbook lock inputs` first" in _said(early.output)
        lock.pin(down)
        said = _said(CliRunner().invoke(main, ["audit", "--impact", "up:dataframe/X", "--project-dir", str(down)]).output)
        assert "is not an asset chartbook.lock pins from" in said and "did you mean" in said and "Nothing depends on" not in said
        fine = CliRunner().invoke(main, ["audit", "--impact", "up:dataframe/x", "--project-dir", str(down)])
        assert fine.exit_code == 0, fine.output
