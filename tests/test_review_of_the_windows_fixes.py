"""What a review of the fixes found on Windows left open: each test here failed when it was written.

- A kept output that was renamed on a branch: once that branch has a snapshot by the new name, a file on disk that is
  another branch's (by the old name, at the same path) is not told, and ``chartbook snapshot`` takes it as this branch's own.
- ``store gc`` keeps what only a branch marks ``keep = true``, and not what ``main`` marks where a branch that comes
  after ``main`` took the mark out and has the newest snapshot.
"""

from chartbook import snapshot
from chartbook import store as stores
from tests.test_keep_right_version import _git, _manifest, _model, _trained, p, work  # noqa: F401
from tests.test_two_coauthors import _chartbook, _commit


def test_anothers_version_by_the_old_name_is_told_where_this_branch_has_one_by_the_new_name(p):  # noqa: F811
    """After a switch of branches the file on disk is the other branch's: ``run`` says so and ``snapshot`` refuses, a rename or not."""
    _git(p, "checkout", "-qb", "side")
    _manifest(p, "big")
    _commit(p)
    for typed in ("run", "snapshot"):  # side has the model, "one", by its new name
        told = _chartbook(p, typed)
        assert told.exit_code == 0, told.output
    _git(p, "checkout", "-q", "main")
    main = _trained(p, "two")  # main goes on under the old name, at the same path
    _git(p, "checkout", "-q", "side")
    assert _model(p) == "two"  # main's, left on disk by the switch
    told = _chartbook(p, "run").output
    assert f"model/big is kept, and what is on disk is the version of {main}" in told, told
    refused = _chartbook(p, "snapshot")
    assert refused.exit_code == 1 and "so no snapshot was made" in refused.output, refused.output


def test_a_mark_that_main_has_is_not_taken_out_by_a_branch_that_comes_after_it(p):  # noqa: F811
    """An experiment on a branch drops ``keep`` and makes a snapshot: ``main`` still marks the model, and its versions stay."""
    _trained(p, "two")
    _git(p, "checkout", "-qb", "side")
    _manifest(p, keep=None)
    _trained(p, "experiment")
    plan = snapshot.plan_removals(stores.default_store(), set(), set(), keep_days=0, aggressive=True)
    kept = {taken.assets["model/m"]["metrics"]["words"] for taken, _ in plan.keep}
    assert {"one", "two"} <= kept, kept
