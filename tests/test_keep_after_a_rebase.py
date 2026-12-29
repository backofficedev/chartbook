"""After a rebase, a branch's own version of a ``keep = true`` output is still its own.

A snapshot is labelled with its commit, and a rebase gives the branch other commits. The log of the branch tells of it
only in the clone where the rebase was typed, and for a while. In a colleague's clone, ``chartbook restore`` put back
the version of the branch that it was rebased on, and ``chartbook run`` named that one; and ``chartbook store gc``
let go the versions that only the branch marks, as if the branch had been deleted.
"""

from pathlib import Path

import pytest

from chartbook import snapshot
from chartbook import store as stores
from tests.test_keep_right_version import _git, _gone, _manifest, _model, _restore, _trained, p, work  # noqa: F401 - fixtures
from tests.test_two_coauthors import _chartbook, _commit


def _main_moves_on(folder: Path) -> None:
    _git(folder, "checkout", "-q", "main")
    (folder / "README.md").write_text("# P\n\nMore.\n", encoding="utf-8")
    _commit(folder)


def _no_log(folder: Path) -> None:
    """As in a clone that got the branch by a fetch: git's log of the branch says nothing of the rebase."""
    _git(folder, "reflog", "expire", "--expire=now", "--all")


@pytest.fixture
def rebased(p) -> Path:
    """On ``side``, which trained ``two`` and was then rebased on a ``main`` that had moved on."""
    _git(p, "checkout", "-qb", "side")
    _trained(p, "two")
    _main_moves_on(p)
    _git(p, "checkout", "-q", "side")
    _git(p, "rebase", "-q", "main")
    _no_log(p)
    _gone(p)
    return p


class TestRestore:
    def test_puts_back_the_branchs_own(self, rebased):
        said = _restore(rebased)
        assert _model(rebased) == "two", said
        assert "whose work this branch has: by a rebase, a squash or a cherry-pick" in said

    def test_the_run_names_the_branchs_own(self, rebased):
        two = next(taken for taken in snapshot.history(rebased, stores.default_store()) if taken.assets["model/m"]["metrics"]["words"] == "two")
        told = _chartbook(rebased, "run")
        assert told.exit_code == 1 and f"The store has its version from {two.commit[:7]}" in told.output, told.output

    def test_what_it_put_back_is_not_said_to_be_another_branchs(self, rebased):
        _restore(rebased)
        told = _chartbook(rebased, "run")
        assert told.exit_code == 0 and "is kept, and what is on disk" not in told.output, told.output

    def test_main_still_gets_its_own(self, rebased):
        """What the branch changed is not on ``main``: its version is another branch's there."""
        _git(rebased, "checkout", "-q", "main")
        said = _restore(rebased)
        assert _model(rebased) == "one", said

    def test_a_branch_that_is_not_merged_is_not_taken_for_this_ones(self, p):
        _git(p, "checkout", "-qb", "side")
        _trained(p, "two")
        _main_moves_on(p)
        _no_log(p)
        _gone(p)
        said = _restore(p)
        assert _model(p) == "one" and "One made later" in said, said

    def test_after_a_squash_the_branchs_version_came_with_its_work(self, p):
        _git(p, "checkout", "-qb", "side")
        _trained(p, "two")
        _main_moves_on(p)
        _git(p, "merge", "-q", "--squash", "side")
        _commit(p)
        _git(p, "branch", "-D", "side")
        _no_log(p)
        _gone(p)
        said = _restore(p)
        assert _model(p) == "two", said

    @pytest.mark.parametrize("log", [True, False])
    def test_where_main_trained_another_later_the_branch_ended_with_its_own(self, p, log):
        """Both changed what the model is made from; the rebase put the branch's on top, and the one made later is main's."""
        _git(p, "checkout", "-qb", "side")
        _trained(p, "two")
        _git(p, "checkout", "-q", "main")
        _trained(p, "three")
        _git(p, "checkout", "-q", "side")
        _git(p, "rebase", "-q", "-X", "theirs", "main")
        assert (p / "m.txt").read_text(encoding="utf-8") == "two"
        if not log:
            _no_log(p)
        _gone(p)
        said = _restore(p)
        assert _model(p) == "two", said
        assert "One made later" in said and "an older commit of this branch" in said, said

    def test_where_the_rebase_kept_mains_the_one_made_later_stays(self, p):
        """The branch changed only another file, so its model is no more its code's than main's is: newest first."""
        _git(p, "checkout", "-qb", "side")
        (p / "notes.txt").write_text("a note", encoding="utf-8")
        _trained(p, "one")  # trained again from the same m.txt, with a note beside it
        (p / "_o" / "m.bin").write_text("side", encoding="utf-8")
        assert _chartbook(p, "snapshot", "--as-is").exit_code == 0
        _git(p, "checkout", "-q", "main")
        _trained(p, "three")
        _git(p, "checkout", "-q", "side")
        _git(p, "rebase", "-q", "main")
        _no_log(p)
        _gone(p)
        said = _restore(p)
        assert _model(p) == "three", said


class TestGc:
    """Only ``side`` marks the model, and ``main`` has the newest snapshot."""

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
        (p / "README.md").write_text("# P\n\nMore.\n", encoding="utf-8")
        _trained(p, "newest")
        return p

    @staticmethod
    def _kept() -> dict:
        plan = snapshot.plan_removals(stores.default_store(), set(), set(), keep_days=0, aggressive=True)
        return {taken.assets["model/m"]["metrics"]["words"]: why for taken, why in plan.keep}

    def test_keeps_the_versions_of_a_branch_that_was_rebased(self, marked):
        _git(marked, "checkout", "-q", "side")
        _git(marked, "rebase", "-q", "-X", "theirs", "main")
        _git(marked, "checkout", "-q", "main")
        kept = self._kept()
        assert {"first", "second"} <= set(kept), kept
        assert "`keep = true` in its chartbook.toml on the branch side" in kept["first"]

    def test_and_of_one_whose_commit_was_amended(self, marked):
        _git(marked, "checkout", "-q", "side")
        _git(marked, "commit", "-q", "--amend", "-m", "said better")
        _git(marked, "checkout", "-q", "main")
        assert {"first", "second"} <= set(self._kept())

    def test_until_the_rebased_branch_is_gone(self, marked):
        _git(marked, "checkout", "-q", "side")
        _git(marked, "rebase", "-q", "-X", "theirs", "main")
        _git(marked, "checkout", "-q", "main")
        _git(marked, "branch", "-D", "side")
        assert not {"first", "second"} & set(self._kept())

    def test_until_the_rebased_branch_takes_the_mark_out(self, marked):
        _git(marked, "checkout", "-q", "side")
        _git(marked, "rebase", "-q", "-X", "theirs", "main")
        _manifest(marked, keep=None)
        _commit(marked)
        _git(marked, "checkout", "-q", "main")
        assert not {"first", "second"} & set(self._kept())
