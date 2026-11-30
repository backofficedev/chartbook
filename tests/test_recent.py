"""A catalog's "Recently worked on": each pipeline's commits, read from git where this machine can (chartbook.recent)."""

import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from chartbook import recent
from chartbook.config import record_trust

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def _git(folder: Path, *arguments: str, when: str = "2026-11-28T10:00:00Z") -> str:
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(name, None)
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", *arguments],
        cwd=folder, env=env, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _commit(repo: Path, path: str, subject: str, when: str) -> str:
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(subject, encoding="utf-8", newline="\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", subject, when=when)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    """A repository with two pipelines in it, one commit each at different dates, and one on another branch."""
    folder = tmp_path / "work"
    folder.mkdir()
    _git(folder, "init", "-q", "-b", "main")
    _commit(folder, "rates/a.py", "rates: first", "2026-08-01T00:00:00Z")
    _commit(folder, "credit/a.py", "credit: first", "2026-11-20T00:00:00Z")
    _commit(folder, "rates/b.py", "rates: this week", "2026-11-27T09:00:00Z")
    _git(folder, "checkout", "-q", "-b", "agent")
    _commit(folder, "rates/c.py", "rates: on a branch, not pushed", "2026-11-28T09:00:00Z")
    _git(folder, "checkout", "-q", "main")
    return folder


def _first(repo: Path) -> str:
    return _git(repo, "rev-list", "--max-parents=0", "HEAD")


def _snapshot(pipeline, commit, made_at, subdirectory="", repository="", first_commit=""):
    return SimpleNamespace(
        pipeline=pipeline, commit=commit, made_at=made_at, subdirectory=subdirectory,
        repository=repository, first_commit=first_commit,
    )


def _records(snapshots):
    by = {}
    for s in snapshots:
        by.setdefault(s.pipeline, []).append({"commit": s.commit, "made_at": s.made_at})
    return [{"kind": "Pipeline", "id": pid, "snapshots": listed} for pid, listed in by.items()]


def _with_store(monkeypatch, snapshots):
    from chartbook import snapshot

    monkeypatch.setattr(snapshot, "readable_snapshots", lambda store: (list(snapshots), []))


class TestWhereItIsRead:
    def test_a_trusted_folder_of_the_repository_gives_every_branchs_commits_at_the_pipelines_place(self, repo, monkeypatch):
        head = _git(repo, "rev-parse", "HEAD")
        taken = [_snapshot("acme/rates", head, "2026-11-27T10:00:00Z", "rates", first_commit=_first(repo))]
        _with_store(monkeypatch, taken)
        record_trust(repo / "rates", "render")
        found = recent.recent_work(_records(taken), store=None, now=NOW)["acme/rates"]
        assert found["source"] == "local"
        subjects = [c["subject"] for c in found["commits"]]
        assert subjects == ["rates: on a branch, not pushed", "rates: this week"]  # credit's is another pipeline's; August is past the lookback
        assert found["commits"][0]["at"] == "2026-11-28T09:00:00Z"

    def test_the_repository_is_known_by_its_remote_as_well(self, repo, monkeypatch):
        _git(repo, "remote", "add", "origin", "git@github.com:Acme/Work.git")
        head = _git(repo, "rev-parse", "HEAD")
        taken = [_snapshot("acme/credit", head, "2026-11-27T10:00:00Z", "credit", repository="https://github.com/acme/work")]
        _with_store(monkeypatch, taken)
        record_trust(repo, "run")
        found = recent.recent_work(_records(taken), store=None, now=NOW)["acme/credit"]
        assert found["source"] == "local" and [c["subject"] for c in found["commits"]] == ["credit: first"]
        assert found["repository"] == "https://github.com/acme/work"

    def test_with_no_folder_here_the_snapshots_are_what_it_says(self, repo, monkeypatch):
        taken = [
            _snapshot("acme/rates", "a" * 40, "2026-11-20T10:00:00.123Z", "rates", first_commit="b" * 40),
            _snapshot("acme/rates", "c" * 40, "2026-11-26T10:00:00Z", "rates", first_commit="b" * 40),
        ]
        _with_store(monkeypatch, taken)
        record_trust(repo, "run")  # another repository
        found = recent.recent_work(_records(taken), store=None, now=NOW)["acme/rates"]
        assert found["source"] == "snapshots"
        assert [c["at"] for c in found["commits"]] == ["2026-11-26T10:00:00Z", "2026-11-20T10:00:00Z"]

    def test_snapshots_alone_when_the_settings_say_so(self, repo, monkeypatch):
        head = _git(repo, "rev-parse", "HEAD")
        taken = [_snapshot("acme/rates", head, "2026-11-27T10:00:00Z", "rates", first_commit=_first(repo))]
        _with_store(monkeypatch, taken)
        record_trust(repo, "run")
        assert recent.recent_work(_records(taken), store=None, source="snapshots", now=NOW)["acme/rates"]["source"] == "snapshots"

    def test_a_pipeline_moved_within_its_repository_falls_back_to_its_snapshots(self, repo, monkeypatch):
        head = _git(repo, "rev-parse", "HEAD")
        taken = [_snapshot("acme/rates", head, "2026-11-27T10:00:00Z", "gone", first_commit=_first(repo))]
        _with_store(monkeypatch, taken)
        record_trust(repo, "run")
        assert recent.recent_work(_records(taken), store=None, now=NOW)["acme/rates"]["source"] == "snapshots"

    def test_the_remote_is_fetched_into_the_git_cache_only_when_asked(self, repo, monkeypatch, tmp_path):
        from chartbook.gitcache import GitCache

        head = _git(repo, "rev-parse", "HEAD")
        url = repo.as_uri()
        taken = [_snapshot("acme/rates", head, "2026-11-27T10:00:00Z", "rates", repository=url)]
        _with_store(monkeypatch, taken)
        monkeypatch.setattr("chartbook.identity.web_link", lambda value: value)  # a file:// remote stands in for a host
        cache = GitCache(tmp_path / "gitcache")
        assert recent.recent_work(_records(taken), store=None, source="local", git_cache=cache, now=NOW)["acme/rates"]["source"] == "snapshots"
        assert not (tmp_path / "gitcache").exists()
        found = recent.recent_work(_records(taken), store=None, source="remote", git_cache=cache, now=NOW)["acme/rates"]
        assert found["source"] == "remote"
        assert "rates: on a branch, not pushed" in [c["subject"] for c in found["commits"]]

    def test_an_unreachable_remote_falls_back_to_the_snapshots(self, monkeypatch, tmp_path):
        from chartbook.gitcache import GitCache

        taken = [_snapshot("acme/rates", "a" * 40, "2026-11-27T10:00:00Z", "", repository=(tmp_path / "none").as_uri())]
        _with_store(monkeypatch, taken)
        monkeypatch.setattr("chartbook.identity.web_link", lambda value: value)
        found = recent.recent_work(_records(taken), store=None, source="remote", git_cache=GitCache(tmp_path / "c"), now=NOW)
        assert found["acme/rates"]["source"] == "snapshots"


class TestWhatIsSent:
    def test_an_old_pipeline_still_gives_its_newest_commit_for_the_last_worked_on(self, repo, monkeypatch):
        taken = [_snapshot("acme/rates", "a" * 40, "2026-01-02T00:00:00Z")]
        _with_store(monkeypatch, taken)
        found = recent.recent_work(_records(taken), store=None, now=NOW)["acme/rates"]
        assert [c["at"] for c in found["commits"]] == ["2026-01-02T00:00:00Z"]

    def test_a_record_of_another_shape_is_passed_over(self, monkeypatch):
        taken = [_snapshot("acme/rates", "not a commit", "never")]
        _with_store(monkeypatch, taken)
        assert recent.recent_work(_records(taken), store=None, now=NOW)["acme/rates"]["commits"] == []

    def test_a_pipeline_with_no_snapshot_is_not_listed(self, monkeypatch):
        _with_store(monkeypatch, [])
        assert recent.recent_work([{"kind": "Pipeline", "id": "acme/rates"}], store=None, now=NOW) == {}


class TestTheSettings:
    def _settings(self, monkeypatch, catalog):
        monkeypatch.setattr("chartbook.config.read_settings", lambda: {"catalog": catalog})
        return recent.settings()

    def test_the_defaults(self, monkeypatch):
        assert self._settings(monkeypatch, {}) == {"source": "local", "days": 7, "count": 10}

    def test_each_can_be_set(self, monkeypatch):
        assert self._settings(monkeypatch, {"recent": "remote", "recent_days": 30, "recent_count": 5}) == {
            "source": "remote", "days": 30, "count": 5,
        }

    @pytest.mark.parametrize(
        "catalog",
        [{"recent": "github"}, {"recent_days": 0}, {"recent_days": 91}, {"recent_days": True}, {"recent_count": "10"}],
    )
    def test_a_value_it_cannot_be_is_refused(self, monkeypatch, catalog):
        with pytest.raises(ValueError, match=r"\[catalog\] recent"):
            self._settings(monkeypatch, catalog)


class TestTheSite:
    def test_the_react_catalog_carries_it_for_the_front_page(self, tmp_path, monkeypatch):
        from chartbook.writers import react
        from chartbook.writers.react import ReactWriter

        folder = tmp_path / "_shell"
        for name in react.SHELL_FILES:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text("", encoding="utf-8")
        said = {"days": 7, "count": 10, "pipelines": {"acme/rates": {"source": "local", "repository": "", "commits": []}}}
        writer = ReactWriter({"records": []}, theme="catalog")
        writer.recent = said
        writer.write(tmp_path / "html", shell=folder)
        text = (tmp_path / "html" / react.DATA_FILE).read_text(encoding="utf-8")
        assert '"recent":{"days":7,"count":10,"pipelines":{"acme/rates"' in text
        ReactWriter({"records": []}, theme="pipeline").write(tmp_path / "own", shell=folder)
        assert '"recent":null' in (tmp_path / "own" / react.DATA_FILE).read_text(encoding="utf-8")
