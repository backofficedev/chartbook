"""The version of a ``keep = true`` output that is put back, told, and kept is the right one, or the command stops.

Found on Windows, each through the command line, and each said nothing or said ``OK``: a model put back beside the scores of
another branch's; a pipeline's folder whose name on disk differs from git's in letter case; an output
renamed on one branch of two; the store with the newest version away; and versions that a branch alone marks, which ``store gc`` let go.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
import tomli_w

from chartbook import config, snapshot
from chartbook import store as stores
from tests.test_two_coauthors import _chartbook, _commit, _project

#: Makes the model only where it is not there, from what the branch has in m.txt, with its scores
BUILD = """
import json, pathlib
model, said = pathlib.Path("_o/m.bin"), pathlib.Path("m.txt").read_text(encoding="utf-8")
if not model.exists():
    model.parent.mkdir(exist_ok=True)
    model.write_text(said, encoding="utf-8")
    model.with_suffix(".json").write_text(json.dumps({"words": said}), encoding="utf-8")
"""
MODEL = {"path": "./_o/m.bin", "metrics_path": "./_o/m.json", "keep": True, "aliases": {}}


def _git(folder: Path, *words: str) -> str:
    found = subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *words], cwd=folder, capture_output=True, text=True, encoding="utf-8")
    assert found.returncode == 0, found.stderr
    return found.stdout.strip()


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    (tmp_path / "store").mkdir()
    return tmp_path.resolve()


def _manifest(folder: Path, name: str = "m", **changes) -> None:
    entry = {key: value for key, value in {**MODEL, **changes}.items() if value is not None}
    table = {"project": {"id": "acme/p"}, "models": {name: entry}, "scripts": {"build": f'"{Path(sys.executable).as_posix()}" build.py'}}
    (folder / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")


def _trained(folder: Path, said: str) -> str:
    """The model trained anew on this branch, committed and snapshotted; the commit."""
    (folder / "m.txt").write_text(said, encoding="utf-8")
    _gone(folder)
    _commit(folder)
    for typed in (["run", "--remake"], ["snapshot"]):
        told = _chartbook(folder, *typed)
        assert told.exit_code == 0, told.output
    return _git(folder, "rev-parse", "--short=7", "HEAD")


def _gone(folder: Path) -> None:
    for name in ("m.bin", "m.json"):
        (folder / "_o" / name).unlink(missing_ok=True)


def _model(folder: Path) -> str:
    return (folder / "_o" / "m.bin").read_text(encoding="utf-8")


def _scores(folder: Path) -> str:
    return json.loads((folder / "_o" / "m.json").read_text(encoding="utf-8"))["words"]


def _restore(folder: Path):
    told = _chartbook(folder, "restore")
    assert told.exit_code == 0, told.output
    return told.output


@pytest.fixture
def p(work) -> Path:
    """On ``main``, with the model ``one``."""
    folder = _project(work / "p", {"project": {"id": "acme/p"}}, "/_o/\n")
    (folder / "build.py").write_text(BUILD, encoding="utf-8", newline="\n")
    _manifest(folder)
    _git(folder, "branch", "-M", "main")
    _trained(folder, "one")
    return folder


@pytest.fixture
def two(p) -> Path:
    """On ``main``, with what ``side`` trained on disk."""
    _git(p, "checkout", "-qb", "side")
    _trained(p, "two")
    _git(p, "checkout", "-q", "main")
    return p


class TestTheScoresGoWithTheModel:
    def test_the_way_back_names_them(self, two):
        told = _chartbook(two, "run").output
        assert "back, delete ./_o/m.bin and ./_o/m.json, then:\n  chartbook restore" in told, told
        _gone(two)
        _restore(two)
        assert (_model(two), _scores(two)) == ("one", "one")

    def test_a_model_put_back_beside_anothers_is_said_and_nothing_is_written_over(self, two):
        (two / "_o" / "m.bin").unlink()
        said = _restore(two)
        assert "The scores on disk, _o/m.json, are not this version's. To have its own, delete that file, and restore again." in said
        assert (_model(two), _scores(two)) == ("one", "two")
        (two / "_o" / "m.json").unlink()
        assert "The scores" not in _restore(two)
        assert _scores(two) == "one"

    def test_its_own_are_not_named(self, two):
        """As where git keeps the scores: the switch brought this branch's, however they are written."""
        (two / "_o" / "m.json").write_text('{\n "words":   "one"}', encoding="utf-8")
        assert "back, delete ./_o/m.bin, then:" in _chartbook(two, "run").output
        (two / "_o" / "m.bin").unlink()
        assert "The scores" not in _restore(two)


    def test_the_right_model_beside_anothers_scores_is_said_and_stops_nothing(self, two):
        side = _git(two, "rev-parse", "--short=7", "side")
        (two / "_o" / "m.bin").unlink()
        _restore(two)
        for typed in ("run", "snapshot"):
            told = _chartbook(two, typed)
            assert told.exit_code == 0, told.output
            assert f"what is on disk is this branch's version with the scores of the version of {side}" in told.output, told.output
            assert "back, delete ./_o/m.json, then:" in told.output

    @pytest.mark.parametrize("typed", [[["run"], ["snapshot"]], [["run", "--snapshot"]]], ids=["snapshot", "run --snapshot"])
    def test_a_snapshot_has_the_scores_of_the_version_and_not_those_beside_it(self, two, typed):
        """It had the other branch's, and a restore gave them back with nothing to warn of."""
        (two / "_o" / "m.bin").unlink()
        _restore(two)
        for words in typed:
            told = _chartbook(two, *words)
            assert told.exit_code == 0, told.output
        newest = snapshot.history(two)[-1]
        assert newest.commit == _git(two, "rev-parse", "main") and newest.assets["model/m"]["metrics"] == {"words": "one"}
        [model] = [one for one in snapshot.stored_index(newest, stores.default_store())[0] if one["kind"] == "Model"]
        assert model["metrics"] == {"words": "one"}
        assert snapshot.ITS_OWN_SCORES in " ".join(told.output.split()), told.output
        _gone(two)
        _restore(two)
        assert (_model(two), _scores(two)) == ("one", "one")

    def test_a_snapshot_that_has_anothers_scores_gives_way_to_the_one_that_has_its_own(self, two):
        """As 0.9.1 made it, with no word of the scores to record."""
        (two / "_o" / "m.bin").unlink()
        _restore(two)
        made = snapshot.make(two)
        assert made.made and made.snapshot.assets["model/m"]["metrics"] == {"words": "two"}
        _gone(two)
        _restore(two)
        assert (_model(two), _scores(two)) == ("one", "one")
        (two / "_o" / "m.json").unlink()
        _restore(two)
        assert _scores(two) == "one"

    def test_scores_made_anew_of_it_are_the_ones_put_back(self, two):
        _gone(two)
        _restore(two)
        (two / "_o" / "m.json").write_text('{"words": "one", "more": 1}', encoding="utf-8")
        assert snapshot.make(two).made
        _gone(two)
        _restore(two)
        assert json.loads((two / "_o" / "m.json").read_text(encoding="utf-8")) == {"words": "one", "more": 1}

    def test_beside_an_older_ones_of_this_branch_it_is_said_alone(self, p):
        _trained(p, "two")
        (p / "_o" / "m.json").write_text('{"words": "one"}', encoding="utf-8")
        for typed in ("run", "snapshot"):
            told = _chartbook(p, typed)
            assert told.exit_code == 0 and "with the scores of the version of" in told.output, told.output

    def test_scores_made_anew_of_the_same_model_are_no_fault(self, two):
        _gone(two)
        _restore(two)
        (two / "_o" / "m.json").write_text('{"words": "one", "more": 1}', encoding="utf-8")
        assert "is kept" not in _chartbook(two, "run").output


class TestAFolderInAnotherLetterCase:
    @pytest.fixture
    def mono(self, work, p) -> Path:
        """A repository with the pipeline in ``Filings``."""
        (work / "probe").mkdir()
        if not (work / "PROBE").is_dir():
            pytest.skip("this disk tells letter cases apart")
        top = work / "mono"
        folder = top / "Filings"
        folder.mkdir(parents=True)
        for name in ("build.py", "m.txt", ".gitignore"):
            (folder / name).write_bytes((p / name).read_bytes())
        _manifest(folder)
        _git(top, "init", "-q", "-b", "main")
        _trained(folder, "one")
        return top

    @staticmethod
    def _renamed_on_disk(top: Path, old: str, new: str) -> Path:
        (top / old).rename(top / "between")
        (top / "between").rename(top / new)
        return top / new

    def test_renamed_on_disk_alone_its_snapshots_are_found(self, mono):
        folder = self._renamed_on_disk(mono, "Filings", "filings")
        assert _git(mono, "status", "--short") == "" and snapshot.code_of(folder).subdirectory == "Filings"
        _gone(folder)
        told = _chartbook(folder, "run")
        assert told.exit_code == 1 and "model/m is kept, and is not on disk" in told.output, told.output
        _restore(folder)
        assert _model(folder) == "one"

    def test_renamed_in_git_alone_the_newest_is_found(self, mono):
        """A colleague's commit, pulled: git leaves the old name on disk, since the folder holds what git ignores."""
        _git(mono, "mv", "Filings", "between")
        _git(mono, "mv", "between", "filings")
        folder = mono / "filings"
        _trained(folder, "two")
        self._renamed_on_disk(mono, "filings", "Filings")
        assert snapshot.code_of(folder).subdirectory == "filings"
        _gone(folder)
        assert "from the snapshot of " + _git(mono, "rev-parse", "--short=7", "HEAD") in _restore(folder)
        assert _model(folder) == "two"

    def test_those_made_under_either_spelling_are_one_history(self, mono):
        _git(mono, "mv", "Filings", "between")
        _git(mono, "mv", "between", "filings")
        _trained(mono / "filings", "two")
        for on_disk in ("filings", "Filings"):
            folder = self._renamed_on_disk(mono, "filings", on_disk)
            assert [taken.subdirectory for taken in snapshot.history(folder)] == ["Filings", "filings"]

    def test_a_snapshot_is_refused_and_says_the_two_spellings(self, mono):
        """From such a folder ``git status`` leaves out a change; and it was said that ``chartbook.toml`` is not committed."""
        folder = self._renamed_on_disk(mono, "Filings", "filings")
        with pytest.raises(snapshot.SnapshotError, match="its folder is filings on disk and Filings in git"):
            snapshot.require_committed(folder, "P")

    @pytest.mark.skipif(os.name != "nt", reason="git takes an unset core.ignorecase for a disk that tells them apart")
    def test_so_they_are_on_windows_where_git_does_not_say(self, mono):
        """A repository made on Linux has no ``core.ignorecase``."""
        _git(mono, "config", "--unset", "core.ignorecase")
        assert snapshot.code_of(self._renamed_on_disk(mono, "Filings", "filings")).subdirectory == "Filings"

    def test_not_where_git_tells_letter_cases_apart(self, mono):
        _git(mono, "config", "core.ignorecase", "false")
        folder = self._renamed_on_disk(mono, "Filings", "filings")
        assert snapshot.code_of(folder).subdirectory == "filings"

    def test_nor_where_two_names_would_do(self, mono, monkeypatch):
        blob = _git(mono, "rev-parse", "HEAD:Filings/m.txt")
        for name in ("FILINGS/m.txt",):
            _git(mono, "-c", "core.ignorecase=false", "update-index", "--add", "--cacheinfo", f"100644,{blob},{name}")
        _git(mono, "commit", "-qm", "both")
        folder = self._renamed_on_disk(mono, "Filings", "filings")
        assert snapshot.code_of(folder).subdirectory == "filings"

    def test_git_is_asked_once_for_a_commit(self, mono, monkeypatch):
        folder, asked, git = mono / "Filings", [], snapshot._git
        monkeypatch.setattr(snapshot, "_git", lambda *words, **more: asked.append(words[1:]) or git(*words, **more))
        for _ in range(3):
            snapshot.code_of(folder)
        assert len([words for words in asked if words[-1].endswith(":Filings")]) <= 1


class TestAnOutputRenamedOnOneBranch:
    def test_a_different_model_that_had_the_path_is_not_taken_for_it(self, p):
        """Its commit was reverted: the older model is right, and the newer one is said."""
        _manifest(p, "other")
        other = _trained(p, "two")
        _git(p, "revert", "--no-edit", "HEAD")
        _gone(p)
        assert f"The snapshot of {other} is newer, and has model/other at this path." in _restore(p)
        assert _model(p) == "one"
        assert "is kept" not in _chartbook(p, "run").output
        assert _chartbook(p, "snapshot").exit_code == 0

    def test_nor_by_a_branch_that_a_newer_one_was_merged_into(self, p):
        """``run`` and ``restore`` agree."""
        _git(p, "branch", "side")
        _manifest(p, "big")
        _commit(p)
        assert _chartbook(p, "run").exit_code == 0
        assert _chartbook(p, "snapshot").exit_code == 0
        _git(p, "checkout", "-q", "side")
        _trained(p, "two")
        _git(p, "checkout", "-q", "main")
        _git(p, "merge", "-q", "side", "-m", "merge")
        _gone(p)
        assert "is newer, and has model/m at this path." in _restore(p)
        assert _model(p) == "one"
        assert "is kept" not in _chartbook(p, "run").output

    def test_a_different_model_squashed_in_is_put_back(self, p):
        """This branch has no snapshot of it, and has one of the model that it took the place of."""
        _git(p, "checkout", "-qb", "side")
        _manifest(p, "other")
        _trained(p, "two")
        _git(p, "checkout", "-q", "main")
        _git(p, "merge", "-q", "--squash", "side")
        _commit(p)
        _gone(p)
        _restore(p)
        assert _model(p) == "two"

    def test_anothers_version_on_disk_is_told(self, two):
        side = _git(two, "rev-parse", "--short=7", "side")
        _manifest(two, "big")
        _commit(two)
        told = _chartbook(two, "run").output
        assert f"model/big is kept, and what is on disk is the version of {side}, a commit of another branch." in told, told
        refused = _chartbook(two, "snapshot")
        assert refused.exit_code == 1 and "so no snapshot was made" in refused.output, refused.output

    def test_nothing_is_said_of_a_rename_alone(self, p):
        _manifest(p, "big")
        _commit(p)
        assert "is kept" not in _chartbook(p, "run").output
        assert _chartbook(p, "snapshot").exit_code == 0

    def test_where_both_have_the_new_name_this_branchs_is_put_back(self, p):
        """Only ``side`` has a snapshot by the new name, and ``main`` was told that it has none."""
        _git(p, "checkout", "-qb", "side")
        _manifest(p, "big")
        _commit(p)
        renamed = _git(p, "rev-parse", "HEAD")
        _trained(p, "two")
        _git(p, "checkout", "-q", "main")
        _git(p, "cherry-pick", renamed)
        _gone(p)
        said = _restore(p)
        assert _model(p) == "one" and "It is called model/m there, its name before." in said and "no snapshot of this branch" not in said


def test_an_older_version_is_not_put_back_while_the_store_with_the_newest_is_away(work, p, monkeypatch):
    monkeypatch.delenv(config.STORE_ENV_VAR)
    for name in ("a", "b"):
        (work / name).mkdir()
    catalog = config.get_global_catalog_path()
    catalog.parent.mkdir(parents=True, exist_ok=True)

    def sent_to(name: str) -> None:
        catalog.write_text(tomli_w.dumps({
            "project": {"type": "catalog", "name": "C"},
            "stores": {one: {"url": str(work / one), **({"pipelines": ["acme/p"]} if one == name else {})} for one in ("a", "b")},
        }), encoding="utf-8", newline="\n")

    sent_to("a")
    _trained(p, "two")
    sent_to("b")
    _trained(p, "three")
    (work / "b").rename(work / "b-away")
    _gone(p)
    told = _chartbook(p, "restore")
    assert told.exit_code == 1 and "which version is the newest cannot be told while the store 'b'" in told.output, told.output
    assert not (p / "_o" / "m.bin").exists()
    told = _chartbook(p, "run")
    assert told.exit_code == 1 and "Nothing was built." in told.output, told.output
    (work / "b-away").rename(work / "b")
    _restore(p)
    assert _model(p) == "three"
    # One that the catalog sends it elsewhere from stops nothing
    (work / "a").rename(work / "a-away")
    _gone(p)
    _restore(p)
    assert _model(p) == "three"


@pytest.mark.parametrize("away, at_hand", [("b", "two"), ("a", "three")])
def test_where_the_catalog_sends_it_nowhere_the_store_that_is_away_is_said(work, p, monkeypatch, away, at_hand):
    monkeypatch.delenv(config.STORE_ENV_VAR)
    for name in ("a", "b"):
        (work / name).mkdir()
    catalog = config.get_global_catalog_path()
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.write_text(tomli_w.dumps({
        "project": {"type": "catalog", "name": "C"}, "stores": {one: {"url": str(work / one)} for one in ("a", "b")},
    }), encoding="utf-8", newline="\n")
    for name, said in (("a", "two"), ("b", "three")):
        (p / "m.txt").write_text(said, encoding="utf-8")
        _gone(p)
        _commit(p)
        for typed in (["run", "--remake"], ["snapshot", "--store", name]):
            told = _chartbook(p, *typed)
            assert told.exit_code == 0, told.output
    (work / away).rename(work / f"{away}-away")
    for more in ([], ["--json"]):
        _gone(p)
        told = _chartbook(p, "restore", *more)
        assert told.exit_code == 0, told.output
        assert f"There may be a newer version: which one is the newest cannot be told while the store '{away}'" in told.output, told.output
        assert _model(p) == at_hand


class TestASnapshotWithNoRecordYet:
    """A sync brings the files of a snapshot in any order: one is there, and its record is not."""

    @staticmethod
    def _newest(work) -> Path:
        """The folder of the snapshot made last."""
        return max((path.parent.parent for path in (work / "store").glob("*/acme+p/*/_chartbook/snapshot.json")), key=lambda folder: folder.name)

    def _arriving(self, work) -> None:
        os.replace(self._newest(work) / "_chartbook" / "snapshot.json", work / "record.json")

    def test_of_another_branch_stops_nothing_where_this_one_has_its_own(self, two, work):
        _git(two, "checkout", "-q", "side")
        time.sleep(1.1)  # a snapshot's folder is named by the second
        _trained(two, "side again")
        self._arriving(work)
        _git(two, "checkout", "-q", "main")
        _gone(two)
        told = _chartbook(two, "run")
        assert told.exit_code == 1 and "The store has its version" in " ".join(told.output.split()), told.output
        _restore(two)
        assert _model(two) == "one"

    def test_of_this_branch_stops(self, p, work):
        time.sleep(1.1)
        _trained(p, "two")
        self._arriving(work)
        for command in ("restore", "run"):
            _gone(p)
            told = _chartbook(p, command)
            assert told.exit_code == 1 and "has files and no record yet" in " ".join(told.output.split()), told.output
            assert not (p / "_o" / "m.bin").exists()

    def test_of_this_branch_is_not_passed_over_for_a_newer_one_of_another(self, p, work):
        """It said that no snapshot of this branch holds one, and gave the other's."""
        self._arriving(work)
        _git(p, "checkout", "-q", "-b", "side")
        time.sleep(1.1)
        (p / "side.txt").write_text("x", encoding="utf-8")
        _trained(p, "side")
        _git(p, "checkout", "-q", "main")
        _gone(p)
        told = _chartbook(p, "restore")
        assert told.exit_code == 1 and "has files and no record yet" in " ".join(told.output.split()), told.output
        assert not (p / "_o" / "m.bin").exists()

    def test_the_only_one_whole_under_a_syncs_name_is_not_a_leftover(self, p, work, monkeypatch):
        """After a day a costly output was made again, with the snapshot that holds it whole in the store."""
        monkeypatch.setattr(stores, "_newest_in", lambda folder: time.time() - 2 * stores.PENDING_FOLDER_SECONDS)
        there = work / "store" / "snapshots" / "acme+p"
        os.rename(there, there.with_name("acme+p (1)"))
        (p / "m.txt").write_text("made again", encoding="utf-8")
        _gone(p)
        for command in ("run", "restore"):
            told = _chartbook(p, command)
            assert told.exit_code == 1 and "acme+p (1)" in told.output, told.output
            assert not (p / "_o" / "m.bin").exists()
        os.rename(there.with_name("acme+p (1)"), there)
        _restore(p)
        assert _model(p) == "one"


class TestAMarkThatABranchGives:
    """``main`` never had the mark and took nothing out, and its next snapshot let the branch's versions go."""

    @pytest.fixture
    def marked(self, p) -> Path:
        _manifest(p, keep=None)
        _git(p, "checkout", "-q", "--orphan", "plain")  # a main that never had the mark
        _trained(p, "none")
        _git(p, "branch", "-M", "main")
        _git(p, "checkout", "-qb", "side")
        _manifest(p)
        _trained(p, "first")
        _trained(p, "second")
        _git(p, "checkout", "-q", "main")
        _trained(p, "newest")
        return p

    @staticmethod
    def _kept() -> set:
        plan = snapshot.plan_removals(stores.default_store(), set(), set(), keep_days=0, aggressive=True)
        return {taken.assets["model/m"]["metrics"]["words"] for taken, _ in plan.keep}

    def test_holds_the_branchs_versions(self, marked):
        assert {"first", "second", "newest"} <= self._kept()

    def test_also_where_the_newest_is_of_a_commit_git_does_not_have(self, marked, work):
        """A colleague's snapshot of ``main``, not fetched yet."""
        _git(work, "clone", "-q", str(marked), "mate")
        _trained(work / "mate", "newer")
        assert {"first", "second", "newer"} <= self._kept()

    def test_also_where_main_had_the_mark_once(self, p):
        _manifest(p, keep=None)
        _trained(p, "none")
        _git(p, "checkout", "-qb", "side")
        _manifest(p)
        _trained(p, "first")
        _trained(p, "second")
        _git(p, "checkout", "-q", "main")
        _trained(p, "newest")
        assert {"first", "second"} <= self._kept()

    def test_the_branch_is_named(self, marked):
        plan = snapshot.plan_removals(stores.default_store(), set(), set(), keep_days=0, aggressive=True)
        said = {taken.assets["model/m"]["metrics"]["words"]: why for taken, why in plan.keep}
        assert "`keep = true` in its chartbook.toml on the branch side" in said["first"], said

    def test_git_is_asked_no_more_with_many_branches(self, marked, monkeypatch):
        git, asked = snapshot._git, []
        monkeypatch.setattr(snapshot, "_git", lambda *words, **more: asked.append(words[1:]) or git(*words, **more))
        self._kept()
        few = len(asked)
        for number in range(20):
            _git(marked, "branch", f"b{number}", _git(marked, "commit-tree", "HEAD^{tree}", "-p", "HEAD~1", "-m", str(number)))
        asked.clear()
        self._kept()
        assert len(asked) == few

    def test_until_the_branch_is_gone(self, marked):
        _git(marked, "branch", "-D", "side")
        assert "first" not in self._kept()

    def test_a_branch_left_behind_after_its_merge_holds_its_own_until_it_is_gone(self, marked):
        """``main`` took the mark out after the merge, and the branch still has it at its end: it says what its own versions
        cost while it is there, as ``main`` does for a branch that comes after it. Until 2026-12-29 the merge let them go."""
        _git(marked, "merge", "-q", "-X", "theirs", "side")
        _manifest(marked)
        _trained(marked, "merged")
        _git(marked, "checkout", "-q", "side")
        (marked / "late.txt").write_text("late", encoding="utf-8")
        _commit(marked)
        _git(marked, "checkout", "-q", "main")
        _manifest(marked, keep=None)
        _trained(marked, "after")
        assert {"first", "second"} <= self._kept()
        _git(marked, "branch", "-D", "side")
        assert not {"first", "second"} & self._kept()


def test_a_kept_table_whose_picture_no_snapshot_has_stops_the_build_for_its_data(work):
    table = {
        "project": {"id": "acme/p"}, "scripts": {"build": "echo built>built.log"},
        "tables": {"t": {"path": "./_o/t.html", "data_path": "./t.csv", "key_col": "a", "units": {"b": "decimal"}, "keep": True}},
    }
    folder = _project(work / "p", table, "/_o/\n*.log\n")
    (folder / "t.csv").write_text("a,b\nx,0.5\n", encoding="utf-8", newline="\n")
    (folder / "_o" / "t.html").write_text("<table></table>", encoding="utf-8")
    _commit(folder)
    assert _chartbook(folder, "snapshot", "--as-is").exit_code == 0
    table["tables"]["t"]["preview_path"] = "./_o/t.png"
    (folder / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")
    _commit(folder)
    (folder / "t.csv").unlink()
    (folder / "_o" / "t.html").unlink()
    told = _chartbook(folder, "run")
    assert told.exit_code == 1 and "table/t is kept, and is not on disk" in told.output and not (folder / "built.log").exists(), told.output
    said = _restore(folder)
    assert "No snapshot of this version has its preview file, ./_o/t.png: the build makes it." in said
    assert (folder / "t.csv").is_file()
    assert "is not on disk" not in _chartbook(folder, "run").output
