"""A `mode = "results"` dependency pinned from git is told that the store has a newer snapshot of it.

A dependency pinned from the store heard `1 changed upstream (claim/peak)` and the line that moves the
pin; one pinned from git with `mode = "results"` heard nothing, since a pin that stays fetches nothing.
The store is asked now, and never the network: where it holds a snapshot of that repository that is
newer than the commit pinned, `chartbook run` and `chartbook lock inputs` say so in the same words.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import lock, snapshot
from chartbook.cli import main
from chartbook.gitcache import GitCache
from chartbook.store import FolderStore

MOVES = ["To move the pins to what is newest:", "  chartbook lock inputs --update"]


def _git(directory: Path, *arguments: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *arguments],
        cwd=directory, capture_output=True, text=True, check=True, encoding="utf-8", errors="replace",
    )
    return done.stdout.strip()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _upstream_says(repository: Path, peak: float, trough: float = 1.0) -> str:
    """The upstream pipeline with two claims whose numbers are committed; the commit."""
    manifest = {
        "project": {"id": "acme/up"},
        "claims": {
            "peak": {"name": "Peak", "body": f"The peak is [{peak}](#peak).", "data_path": "./claims/peak.toml"},
            "trough": {"name": "Trough", "body": f"The trough is [{trough}](#trough).", "data_path": "./claims/trough.toml"},
        },
    }
    _write(repository / "chartbook.toml", tomli_w.dumps(manifest))
    _write(repository / "README.md", "# Up\n")
    _write(repository / "claims" / "peak.toml", f"peak = {peak}\n")
    _write(repository / "claims" / "trough.toml", f"trough = {trough}\n")
    if not (repository / ".git").exists():
        _git(repository, "init", "--quiet", "-b", "main")
    _git(repository, "add", "-A")
    _git(repository, "commit", "--quiet", "-m", f"Peak {peak}")
    return _git(repository, "rev-parse", "HEAD")


@pytest.fixture
def work(tmp_path, monkeypatch):
    """An upstream repository, a bare one that stands for where it is pushed, a store and a project that pins its results from git."""
    root = tmp_path.resolve()
    store = FolderStore(root / "store")
    monkeypatch.setenv("CHARTBOOK_STORE", str(store.root))
    monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(GitCache(root / "git-cache").root))
    _upstream_says(root / "up", 14.0)
    _git(root, "clone", "--quiet", "--bare", "up", "up.git")
    _write(root / "paper" / "chartbook.toml", tomli_w.dumps({
        "project": {"id": "acme/paper"},
        "scripts": {"build": "echo built"},
        "dependencies": {"acme/up": {"git": "../up.git", "mode": "results"}},
    }))
    _write(root / "paper" / "README.md", "# Paper\n")
    _git(root / "paper", "init", "--quiet", "-b", "main")
    monkeypatch.chdir(root / "paper")
    pinned = CliRunner().invoke(main, ["lock", "inputs"])
    assert pinned.exit_code == 0 and "acme/up: 2 pinned" in pinned.output, pinned.output
    return root


def _typed(*args: str):
    return CliRunner().invoke(main, list(args))


def _snapshot(root: Path, made_at=None) -> None:
    snapshot.make(root / "up", FolderStore(root / "store"), made_at=made_at, ask=False)


def test_a_newer_snapshot_in_the_store_is_said_as_of_a_store_dependency(work):
    _upstream_says(work / "up", 15.0)
    _snapshot(work)  # in the store, and not pushed: nothing but the store can tell of it
    for command in (("lock", "inputs"), ("run",)):
        said = _typed(*command)
        assert said.exit_code == 0, said.output
        lines = said.output.splitlines()
        at = lines.index("acme/up: 1 already pinned, 1 changed upstream (claim/peak)")
        assert [line for line in lines[at:] if line in MOVES] == MOVES, said.output
    events = json.loads((out := _typed("lock", "inputs", "--json").output)[out.index('{\n  "schema"'):])["result"]["events"]
    assert {one["id"].rpartition(":")[2]: one["status"] for one in events if one["id"]} == {"claim/peak": "stale", "claim/trough": "kept"}


def test_the_update_moves_the_pin_once_the_commit_is_pushed_and_nothing_more_is_said(work):
    _upstream_says(work / "up", 15.0)
    _snapshot(work)
    _git(work / "up", "push", "--quiet", "../up.git", "HEAD:main")
    moved = _typed("lock", "inputs", "--update")
    assert moved.exit_code == 0 and "acme/up: 1 moved, 1 already pinned" in moved.output, moved.output
    after = _typed("lock", "inputs")
    assert "changed upstream" not in after.output and "acme/up: 2 already pinned" in after.output, after.output


def test_where_the_commit_is_not_pushed_the_update_and_the_next_run_say_so_and_give_no_line_that_does_nothing(work):
    """Else the update moves nothing, and every run after it says "changed upstream" and names the update again."""
    commit = _upstream_says(work / "up", 15.0)
    _snapshot(work)
    assert "1 changed upstream (claim/peak)" in _typed("run").output  # nobody asked the repository since the snapshot was made
    for command in (("lock", "inputs", "--update"), ("run",), ("lock", "inputs")):
        said = _typed(*command)
        assert said.exit_code == 0, said.output
        assert f"The store has a newer snapshot of it, at {commit[:7]}" in said.output and "did not have that commit when it was last asked" in said.output, said.output
        assert "changed upstream" not in said.output and "--update" not in said.output, said.output
    _git(work / "up", "push", "--quiet", "../up.git", "HEAD:main")
    assert "acme/up: 1 moved, 1 already pinned" in _typed("lock", "inputs", "--update").output
    after = _typed("run").output
    assert "newer snapshot" not in after and "changed upstream" not in after, after


def test_an_update_that_could_not_ask_the_repository_does_not_say_that_it_was_asked(work):
    _upstream_says(work / "up", 15.0)
    _snapshot(work)
    (work / "up.git").rename(work / "away.git")
    assert _typed("lock", "inputs", "--update").exit_code == 1
    said = _typed("lock", "inputs").output
    assert "1 changed upstream (claim/peak)" in said and "last asked" not in said, said


def test_a_snapshot_of_a_branch_that_the_pin_does_not_follow_is_no_news_and_hides_none(work):
    """An update goes to the default branch: "changed upstream" for another branch would be said for ever."""
    _upstream_says(work / "up", 15.0)
    _git(work / "up", "push", "--quiet", "../up.git", "HEAD:main")
    _snapshot(work)
    _git(work / "up", "checkout", "--quiet", "-b", "aside")
    _upstream_says(work / "up", 13.0, trough=0.5)
    _git(work / "up", "push", "--quiet", "../up.git", "HEAD:aside")
    _snapshot(work)
    # The clone hears of both branches from another project's pin, and this pin is still where it was
    GitCache(work / "git-cache").fetch(str(work / "up.git"))
    assert "1 changed upstream (claim/peak)" in _typed("lock", "inputs").output  # of main, though the one of aside was made later
    assert "1 moved" in _typed("lock", "inputs", "--update").output
    said = _typed("run").output
    assert "changed upstream" not in said and "newer snapshot" not in said, said


def test_nothing_is_said_without_a_snapshot_whatever_the_repository_has(work):
    """No network, ever, for this: a commit pushed to the repository and in no store is not asked for."""
    _upstream_says(work / "up", 15.0)
    _git(work / "up", "push", "--quiet", "../up.git", "HEAD:main")
    fetched = []
    real = GitCache.fetch
    GitCache.fetch = lambda self, *args, **kwargs: fetched.append(args) or real(self, *args, **kwargs)  # type: ignore[method-assign]
    try:
        said = _typed("lock", "inputs")
    finally:
        GitCache.fetch = real  # type: ignore[method-assign]
    assert said.exit_code == 0 and "changed upstream" not in said.output and not fetched, said.output


def test_a_snapshot_of_an_earlier_commit_is_no_news(work):
    """The pin is moved past the newest snapshot: upstream committed again and made none."""
    _upstream_says(work / "up", 15.0)
    _snapshot(work)
    _upstream_says(work / "up", 16.0)
    _git(work / "up", "push", "--quiet", "../up.git", "HEAD:main")
    assert _typed("lock", "inputs", "--update").exit_code == 0
    said = _typed("lock", "inputs")
    assert said.exit_code == 0 and "changed upstream" not in said.output, said.output


def test_a_snapshot_made_before_the_pinned_commit_of_a_commit_the_clone_lacks_is_no_news(work):
    """A branch left behind, snapshotted long ago and never pushed: not newer than the pin, though it is another commit."""
    _git(work / "up", "checkout", "--quiet", "-b", "aside")
    _upstream_says(work / "up", 13.0)
    _snapshot(work, made_at="2001-01-01T00:00:00.000000Z")
    said = _typed("lock", "inputs")
    assert said.exit_code == 0 and "changed upstream" not in said.output, said.output


def test_a_snapshot_of_another_repository_that_claims_the_id_is_not_taken(work):
    other = work / "copy"
    _upstream_says(other, 99.0)  # a project of its own, with a history of its own, under the same ID
    snapshot.make(other, FolderStore(work / "store"), ask=False)
    said = _typed("lock", "inputs")
    assert said.exit_code == 0 and "changed upstream" not in said.output, said.output


def _with_rev(root: Path, rev: str) -> None:
    manifest = root / "paper" / "chartbook.toml"
    _write(manifest, manifest.read_text(encoding="utf-8").replace('mode = "results"', f'mode = "results"\nrev = "{rev}"'))
    assert _typed("lock", "inputs", "--update").exit_code == 0


def test_a_pin_at_a_tag_is_told_nothing_and_one_that_follows_a_branch_is(work):
    _git(work / "up", "tag", "v1")
    _git(work / "up", "push", "--quiet", "../up.git", "v1")
    _with_rev(work, "v1")
    _upstream_says(work / "up", 15.0)
    _snapshot(work)
    assert "changed upstream" not in _typed("lock", "inputs").output, "an update of a pin at a tag moves nothing"
    manifest = work / "paper" / "chartbook.toml"
    _write(manifest, manifest.read_text(encoding="utf-8").replace('rev = "v1"', 'rev = "main"'))
    assert _typed("lock", "inputs", "--update").exit_code == 0
    _upstream_says(work / "up", 16.0)
    _snapshot(work)
    assert "1 changed upstream (claim/peak)" in _typed("lock", "inputs").output


def test_a_fork_is_told_by_its_address(work):
    """A fork has the same first commit and the same ID. A dependency names an address, and only what was made there is news of it."""
    cache = GitCache(work / "git-cache")
    at = "https://git.example.org/acme/up"
    _git(work, "clone", "--quiet", "--bare", "up.git", str(cache.repo_path(at)))
    _git(cache.repo_path(at), "update-ref", "refs/chartbook/default", "main")
    commit = _git(work / "up", "rev-parse", "HEAD")
    store = FolderStore(work / "store")

    def newer():
        return lock._newer_in_store("acme/up", None, at, None, commit, cache, store, lambda: snapshot.readable_snapshots(store)[0])

    made = {}
    for whose in ("somebody", "acme"):
        _git(work, "clone", "--quiet", "up.git", whose)
        _git(work / whose, "remote", "set-url", "origin", f"git@git.example.org:{whose}/up.git")
        made[whose] = _upstream_says(work / whose, 15.0 if whose == "acme" else 99.0)
        snapshot.make(work / whose, store, ask=False)
        taken, _ = newer()
        assert (taken and taken.commit) == made.get("acme")


def test_what_fills_the_store_from_git_says_nothing_of_a_newer_snapshot(work):
    """Only a pin in a project is told: the function that pins is given what lists the store, and no other caller is."""
    import inspect

    assert inspect.signature(lock._sync_results_only_git).parameters["found"].default is None
