"""Found by a second pass over pins and lockfiles, each by trying it.

- A repository whose HEAD names a branch it does not have (a bare one made
  with ``git init --bare``, whose HEAD is ``master``, and pushed only
  ``main``) could not be fetched at all: git refused the whole fetch for
  "couldn't find remote ref HEAD", even for a dependency at a tag.
- ``pin --check`` and a read offered ``chartbook run --snapshot`` to build a
  dependency yourself, and a pipeline with no ``build`` script stops at
  that for the script it lacks. ``chartbook lock inputs``'s own list said
  ``chartbook snapshot``.
- A lockfile that is JSON of another shape (``[]``) was said in Python's
  words: ``'list' object has no attribute 'get'``.
"""

import json
import re
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, data, lock, snapshot
from chartbook.cli import main
from chartbook.errors import AssetNotPinnedError
from chartbook.gitcache import GitCache, GitError
from chartbook.store import FolderStore
from tests.test_git_dependencies import _commit, _git


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def store(work, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "cache"))
    return FolderStore(work / "store")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _dangling_head_remote(work: Path) -> Path:
    """A bare repository whose HEAD names a branch it does not have: pushed `main` alone, with HEAD at `master`."""
    source = work / "ref"
    _write(source / "chartbook.toml", tomli_w.dumps({"project": {"id": "acme/ref"}, "dataframes": {"out": {"path": "./out.csv", "docs": "d"}}}))
    _write(source / "out.csv", "a,b\n1,2\n")
    _git(source, "init", "--quiet", "-b", "main")
    _commit(source, "One")
    _git(source, "tag", "v1")
    remote = work / "ref.git"
    _git(work, "init", "--quiet", "--bare", str(remote))
    _git(remote, "symbolic-ref", "HEAD", "refs/heads/master")
    _git(source, "push", "--quiet", str(remote), "main", "--tags")
    return remote


class TestARemoteWhoseHeadNamesNoBranch:
    def test_its_branches_and_tags_are_fetched(self, work):
        remote = _dangling_head_remote(work)
        cache = GitCache(work / "gitcache")
        cache.fetch(str(remote))
        assert cache.resolve(str(remote), "v1") == cache.resolve(str(remote), "main")

    def test_with_no_rev_it_says_it_has_no_default_branch(self, work):
        remote = _dangling_head_remote(work)
        cache = GitCache(work / "gitcache")
        cache.fetch(str(remote))
        with pytest.raises(GitError, match=r"has no default branch .*give the dependency a `rev`"):
            cache.resolve(str(remote))

    def test_a_default_branch_it_had_is_forgotten(self, work):
        """Its HEAD fetched once, and then pointing at no branch: the default noted before is not kept."""
        remote = _dangling_head_remote(work)
        _git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
        cache = GitCache(work / "gitcache")
        cache.fetch(str(remote))
        assert cache.resolve(str(remote))
        _git(remote, "symbolic-ref", "HEAD", "refs/heads/master")
        cache.fetch(str(remote))
        with pytest.raises(GitError, match="no default branch"):
            cache.resolve(str(remote))

    def test_a_dependency_at_a_tag_is_pinned(self, work, store, monkeypatch):
        remote = _dangling_head_remote(work)
        consumer = work / "consumer"
        _write(consumer / "chartbook.toml", tomli_w.dumps({
            "project": {"id": "acme/consumer"},
            "dependencies": {"acme/ref": {"git": remote.as_uri(), "rev": "v1"}},
        }))
        monkeypatch.chdir(consumer)
        result = CliRunner().invoke(main, ["lock", "inputs"])
        assert result.exit_code == 0, result.output
        assert "acme/ref: 1 pinned" in result.output

    def test_an_unreachable_repository_still_fails_once(self, work):
        """Only git's word for a missing HEAD is fetched again; any other failure is said as it was."""
        cache = GitCache(work / "gitcache")
        with pytest.raises(GitError):
            cache.fetch(str(work / "no_such_repository"))


def _scriptless_upstream(work: Path, store, build: bool = False) -> Path:
    """A pipeline that commits the file it declares, and has no `build` script unless asked; with a snapshot."""
    directory = work / "rates"
    table = {"project": {"id": "acme/rates"}, "dataframes": {"out": {"path": "./out.csv", "docs": "d"}}}
    if build:
        table["scripts"] = {"build": "python -c pass"}
    _write(directory / "chartbook.toml", tomli_w.dumps(table))
    _write(directory / "out.csv", "a,b\n1,2\n")
    _git(directory, "init", "--quiet", "-b", "main")
    _commit(directory, "Work")
    snapshot.make(directory, store=store)
    return directory


def _consumer_on_another_store(work: Path, monkeypatch) -> Path:
    """A pipeline that pinned acme/rates by its path, now on a machine whose store is empty."""
    consumer = work / "consumer"
    _write(consumer / "chartbook.toml", tomli_w.dumps({
        "project": {"id": "acme/consumer"},
        "dependencies": {"acme/rates": {"path": "../rates"}},
    }))
    monkeypatch.chdir(consumer)
    assert CliRunner().invoke(main, ["lock", "inputs"]).exit_code == 0
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "another-store"))
    return consumer


class TestBuildingItYourselfWithNoBuildScript:
    def test_pin_check_says_chartbook_snapshot(self, work, store, monkeypatch):
        _scriptless_upstream(work, store)
        _consumer_on_another_store(work, monkeypatch)
        result = CliRunner().invoke(main, ["lock", "inputs", "--check"])
        assert result.exit_code == 1
        assert re.search(r"\n    git checkout [0-9a-f]{7}\n    chartbook snapshot --as-is\n", result.output), result.output
        assert "chartbook run --snapshot" not in result.output

    def test_a_read_says_chartbook_snapshot(self, work, store, monkeypatch):
        _scriptless_upstream(work, store)
        _consumer_on_another_store(work, monkeypatch)
        with pytest.raises(AssetNotPinnedError) as raised:
            data.path("acme/rates:out")
        assert str(raised.value).endswith("and to see what to build if not:\n  chartbook lock inputs"), "which names the commands"
        said = CliRunner().invoke(main, ["lock", "inputs"]).output
        assert re.search(r"\n +chartbook snapshot( --|\n)", said) and "chartbook run --snapshot" not in said, said

    def test_one_with_a_build_script_is_still_told_to_run_it(self, work, store, monkeypatch):
        _scriptless_upstream(work, store, build=True)
        _consumer_on_another_store(work, monkeypatch)
        result = CliRunner().invoke(main, ["lock", "inputs", "--check"])
        assert result.exit_code == 1
        assert re.search(r"\n    git checkout [0-9a-f]{7}\n    chartbook run --snapshot\n", result.output), result.output


class TestALockfileOfAnotherShape:
    @pytest.mark.parametrize("text", ["[]", '"a lockfile"', "3", '{"schema": "chartbook/lock/v2", "records": []}', '{"schema": "chartbook/lock/v2", "root": "x", "records": [3]}'])
    def test_it_is_said_as_what_it_is(self, work, text):
        path = work / lock.LOCK_FILE
        _write(path, text)
        with pytest.raises(lock.LockError) as raised:
            lock.read_lock(path)
        said = str(raised.value)
        assert "it is JSON, and not a lockfile as ChartBook writes it" in said
        assert "remove it and run `chartbook lock inputs`" in said
        assert "object has no attribute" not in said

    def test_a_field_left_out_is_named(self, work):
        path = work / lock.LOCK_FILE
        _write(path, json.dumps({"schema": "chartbook/lock/v2", "records": []}))
        with pytest.raises(lock.LockError, match=r"\(it has no 'root'\)"):
            lock.read_lock(path)


def test_a_repository_named_with_head_is_not_taken_for_a_missing_head():
    """A URL or a folder that holds "HEAD" (HEADLINES) failing for another reason is not fetched twice."""
    from chartbook.gitcache import _names_a_missing_head

    url = "https://example.org/acme/HEADLINES.git"
    repo = "/cache/repos/example.org/acme/HEADLINES.git"
    assert not _names_a_missing_head(f"could not fetch {url}: repository not found ({repo})", url, repo)
    assert _names_a_missing_head(f"could not fetch {url}: fatal: couldn't find remote ref HEAD", url, repo)
    assert _names_a_missing_head("fatal: Konnte Remote-Referenz HEAD nicht finden", url, repo)
