"""Holes in the care of a ``keep = true`` output, each seen at the command line, where a costly output was taken wrongly or made again with nothing said.

- A renamed output took another branch's version as its own (see also ``test_review_of_the_windows_fixes.py``).
- ``store gc`` let go the versions that a branch still marks, once a branch that comes after it took the mark out.
- A snapshot in the store with no record for a day was passed over, and the build made the output again.
- A store that only ``CHARTBOOK_STORE`` names, on a drive that is away, was taken for a new one.
- The stop for a first build into a named store that is not there did not say what to type.
"""

from chartbook import snapshot
from chartbook import store as stores
from tests.test_keep_right_version import _git, _gone, _manifest, _model, _restore, _trained, p, work  # noqa: F401 - fixtures
from tests.test_two_coauthors import _chartbook, _commit


class TestARenamedOutputAfterASwitchOfBranches:
    def test_mains_older_version_is_told_on_a_branch_that_renamed_it_and_trained_another(self, p):  # noqa: F811
        """From ``main`` to a branch ahead of it: what is on disk is ``main``'s, which this branch has by the old name."""
        one = _git(p, "rev-parse", "--short=7", "HEAD")
        _git(p, "checkout", "-qb", "side")
        _manifest(p, "big")
        _trained(p, "two")
        _git(p, "checkout", "-q", "main")
        _gone(p)
        _restore(p)
        _git(p, "checkout", "-q", "side")
        assert _model(p) == "one"
        told = _chartbook(p, "run").output
        assert f"model/big is kept, and what is on disk is the version of {one}, an older commit of this branch" in told, told
        refused = _chartbook(p, "snapshot")
        assert refused.exit_code == 1 and "so no snapshot was made" in refused.output, refused.output

    def test_its_own_version_put_back_is_not_told(self, p):  # noqa: F811
        _git(p, "checkout", "-qb", "side")
        _manifest(p, "big")
        _commit(p)
        for typed in ("run", "snapshot"):
            assert _chartbook(p, typed).exit_code == 0
        _git(p, "checkout", "-q", "main")
        _trained(p, "two")
        _git(p, "checkout", "-q", "side")
        _gone(p)
        said = _restore(p)
        assert _model(p) == "one", said
        for typed in ("run", "snapshot"):
            told = _chartbook(p, typed)
            assert told.exit_code == 0 and "what is on disk" not in told.output, told.output

    def test_a_rename_alone_tells_nothing(self, p):  # noqa: F811
        _trained(p, "two")
        _manifest(p, "big")
        _commit(p)
        for typed in ("run", "snapshot", "run"):
            told = _chartbook(p, typed)
            assert told.exit_code == 0 and "what is on disk" not in told.output, told.output
        taken = snapshot.history(p, stores.default_store())[-1]
        assert taken.assets["model/big"]["metrics"]["words"] == "two"


def _kept_for_the_mark(folder) -> dict:
    """What ``store gc --aggressive --keep-days 0`` keeps for a mark: by the words of each model's version, why."""
    plan = snapshot.plan_removals(stores.default_store(), set(), set(), keep_days=0, aggressive=True)
    return {taken.assets["model/m"]["metrics"]["words"]: why for taken, why in plan.keep if "`keep = true`" in why}


class TestGcAndTheMarkOfABranchThatIsThere:
    """``main`` marks the model; ``side`` comes after it, takes the mark out and makes the newest snapshots."""

    def _side(self, p) -> None:
        _trained(p, "two")
        _git(p, "checkout", "-qb", "side")
        _manifest(p, keep=None)
        _trained(p, "experiment")
        _trained(p, "another")

    def test_mains_versions_stay_and_the_reason_names_main(self, p):  # noqa: F811
        self._side(p)
        kept = _kept_for_the_mark(p)
        assert set(kept) == {"one", "two"}, kept
        assert all(why.endswith("on the branch main)") for why in kept.values()), kept

    def test_the_versions_made_without_the_mark_are_not_kept_for_it(self, p):  # noqa: F811
        """``side`` says that what it makes costs nothing: only ``main``'s snapshots made what ``main`` marks."""
        self._side(p)
        assert "experiment" not in _kept_for_the_mark(p)

    def test_from_main_too(self, p):  # noqa: F811
        """The folder is back on ``main``, whose manifest has the mark: every version stays, as the manifest in the folder says."""
        self._side(p)
        _git(p, "checkout", "-q", "main")
        assert {"one", "two"} <= set(_kept_for_the_mark(p))

    def test_they_go_once_main_has_no_mark_either(self, p):  # noqa: F811
        self._side(p)
        _git(p, "checkout", "-q", "main")
        _git(p, "merge", "-q", "--ff-only", "side")
        _git(p, "checkout", "-q", "side")
        assert _kept_for_the_mark(p) == {}

    def test_a_branch_left_behind_keeps_its_own_and_no_more(self, p):  # noqa: F811
        """``main`` took the mark out and went on; ``old``, merged long ago, still has it."""
        _git(p, "branch", "old")
        _manifest(p, keep=None)
        _trained(p, "two")
        _trained(p, "three")
        kept = _kept_for_the_mark(p)
        assert set(kept) == {"one"} and kept["one"].endswith("on the branch old)"), kept
        _git(p, "branch", "-D", "old")
        assert _kept_for_the_mark(p) == {}

    def test_the_command_says_so(self, p):  # noqa: F811
        from click.testing import CliRunner

        from chartbook.cli import main

        self._side(p)
        told = CliRunner().invoke(main, ["store", "gc", "--dry-run", "--keep-days", "0", "--aggressive", "--verbose"])
        assert told.exit_code == 0, told.output
        assert "`keep = true` keeps 2 versions of acme/p:model/m" in told.output, told.output
        assert told.output.count("on the branch main)") == 2, told.output
