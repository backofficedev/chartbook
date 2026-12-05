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
    def _settings(self, monkeypatch, catalog, system=None, tmp_path=None):
        """recent.settings() with *catalog* as the user's [catalog] and *system* as the organization's, in scratch files."""
        import tomli_w

        home = tmp_path / "home"
        home.mkdir(exist_ok=True)
        monkeypatch.setattr("chartbook.config.get_global_config_dir", lambda: home)
        (home / "settings.toml").write_text(tomli_w.dumps({"catalog": catalog}), encoding="utf-8")
        system_file = tmp_path / "system.toml"
        system_file.write_text(tomli_w.dumps({"catalog": system or {}}), encoding="utf-8")
        monkeypatch.setenv("CHARTBOOK_SYSTEM_SETTINGS", str(system_file))
        return recent.settings()

    def test_the_organizations_are_read_where_the_user_is_silent(self, monkeypatch, tmp_path):
        assert self._settings(monkeypatch, {"recent_days": 30}, {"recent": "snapshots", "recent_days": 9}, tmp_path) == {
            "source": "snapshots", "days": 30, "count": 10,
        }

    def test_a_fault_of_the_organizations_file_is_said_and_passed_over(self, monkeypatch, tmp_path):
        # It must not stop every catalog build on the machine, as no fault of that file does
        with pytest.warns(UserWarning, match=r"system\.toml: \[catalog\] recent must be one of .* It is ignored"):
            said = self._settings(monkeypatch, {"recent_count": 5}, {"recent": "github", "recent_days": 0}, tmp_path)
        assert said == {"source": "local", "days": 7, "count": 5}

    def test_a_fault_of_the_users_file_names_it(self, monkeypatch, tmp_path):
        with pytest.raises(ValueError, match=r"settings\.toml: \[catalog\] recent_days must be"):
            self._settings(monkeypatch, {"recent_days": 0}, {}, tmp_path)

    def test_the_defaults(self, monkeypatch, tmp_path):
        assert self._settings(monkeypatch, {}, tmp_path=tmp_path) == {"source": "local", "days": 7, "count": 10}

    def test_each_can_be_set(self, monkeypatch, tmp_path):
        assert self._settings(monkeypatch, {"recent": "remote", "recent_days": 30, "recent_count": 5}, tmp_path=tmp_path) == {
            "source": "remote", "days": 30, "count": 5,
        }

    @pytest.mark.parametrize(
        "catalog",
        [{"recent": "github"}, {"recent_days": 0}, {"recent_days": 91}, {"recent_days": True}, {"recent_count": "10"}],
    )
    def test_a_value_it_cannot_be_is_refused(self, monkeypatch, catalog, tmp_path):
        with pytest.raises(ValueError, match=r"\[catalog\] recent"):
            self._settings(monkeypatch, catalog, tmp_path=tmp_path)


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


class TestWhatTheReviewFound:
    """Found by the review of the change, 2026-11-29."""

    def test_two_repositories_from_one_template_are_two(self, repo, tmp_path, monkeypatch):
        """One first commit, two remotes: the remote decides, as identity.same_pipeline_checked_out does."""
        other = tmp_path / "copy"
        _git(tmp_path, "clone", "-q", str(repo), str(other))
        _git(other, "remote", "set-url", "origin", "https://github.com/acme/other")
        _commit(other, "x.py", "the other repository's work", "2026-11-28T11:00:00Z")
        _git(repo, "remote", "add", "origin", "https://github.com/acme/work")
        taken = [_snapshot("acme/work", _git(repo, "rev-parse", "HEAD"), "2026-11-27T10:00:00Z", "",
                           repository="https://github.com/acme/work", first_commit=_first(repo))]
        _with_store(monkeypatch, taken)
        record_trust(other, "run")  # first in the record
        record_trust(repo, "run")
        subjects = [c["subject"] for c in recent.recent_work(_records(taken), store=None, now=NOW)["acme/work"]["commits"]]
        assert "the other repository's work" not in subjects and "rates: this week" in subjects

    def test_a_stash_is_not_work(self, repo, monkeypatch):
        (repo / "rates" / "b.py").write_text("half done", encoding="utf-8")
        _git(repo, "stash", "push", "-q", "-m", "try the new password", when="2026-11-28T12:00:00Z")
        taken = [_snapshot("acme/rates", _git(repo, "rev-parse", "HEAD"), "2026-11-27T10:00:00Z", "rates", first_commit=_first(repo))]
        _with_store(monkeypatch, taken)
        record_trust(repo, "run")
        subjects = [c["subject"] for c in recent.recent_work(_records(taken), store=None, now=NOW)["acme/rates"]["commits"]]
        assert not any("password" in s for s in subjects)

    def test_a_detached_worktree_is_work_too(self, repo, monkeypatch):
        """An agent's worktree made with --detach has its commits on no branch."""
        _git(repo, "worktree", "add", "-q", "--detach", str(repo.parent / "agent-wt"))
        _commit(repo.parent / "agent-wt", "rates/d.py", "rates: in a detached worktree", "2026-11-29T08:00:00Z")
        taken = [_snapshot("acme/rates", _git(repo, "rev-parse", "HEAD"), "2026-11-27T10:00:00Z", "rates", first_commit=_first(repo))]
        _with_store(monkeypatch, taken)
        record_trust(repo, "run")
        subjects = [c["subject"] for c in recent.recent_work(_records(taken), store=None, now=NOW)["acme/rates"]["commits"]]
        assert subjects[0] == "rates: in a detached worktree"

    def test_what_filter_branch_or_bisect_left_in_refs_is_not_work(self, repo):
        _git(repo, "checkout", "-q", "-b", "scratch")
        old = _commit(repo, "rates/f.py", "rates: rewritten away", "2026-11-28T11:00:00Z")
        _git(repo, "checkout", "-q", "main")
        _git(repo, "update-ref", "refs/original/refs/heads/scratch", old)
        _git(repo, "update-ref", "refs/bisect/bad", old)
        _git(repo, "branch", "-q", "-D", "scratch")
        subjects = [c["subject"] for c in recent.git_log(["-C", str(repo)], "rates")]
        assert "rates: rewritten away" not in subjects and "rates: on a branch, not pushed" in subjects

    def test_a_date_to_come_is_as_new_as_now_not_new_for_ever(self):
        commits = [
            {"commit": "a" * 40, "at": "2099-01-01T00:00:00Z", "subject": "a wrong clock"},
            {"commit": "b" * 40, "at": "2026-11-29T11:00:00Z", "subject": "this morning"},
        ]
        kept = recent._kept(commits, NOW)
        assert kept[0] == {"commit": "a" * 40, "at": "2026-11-29T12:00:00Z", "subject": "a wrong clock"}

    def test_a_rebased_commit_keeps_the_date_it_was_written(self, repo):
        _git(repo, "checkout", "-q", "-b", "old", "HEAD~2")
        _commit(repo, "rates/e.py", "rates: written in August", "2026-08-15T00:00:00Z")
        env_when = "2026-11-29T11:00:00Z"
        _git(repo, "rebase", "-q", "main", when=env_when)  # the committer date is today
        found = {c["subject"]: c["at"] for c in recent.git_log(["-C", str(repo)], "rates")}
        assert found["rates: written in August"] == "2026-08-15T00:00:00Z"

    def test_a_folder_named_like_a_glob_is_that_folder(self, repo, monkeypatch):
        _commit(repo, "r[1]/a.py", "the bracketed one", "2026-11-28T12:00:00Z")
        _commit(repo, "r1/a.py", "what a glob would match", "2026-11-28T13:00:00Z")
        taken = [_snapshot("acme/r", _git(repo, "rev-parse", "HEAD"), "2026-11-28T14:00:00Z", "r[1]", first_commit=_first(repo))]
        _with_store(monkeypatch, taken)
        record_trust(repo, "run")
        subjects = [c["subject"] for c in recent.recent_work(_records(taken), store=None, now=NOW)["acme/r"]["commits"]]
        assert subjects == ["the bracketed one"]

    def test_an_index_entry_of_another_shape_is_passed_over(self, monkeypatch):
        _with_store(monkeypatch, [])
        records = [{"kind": "Pipeline", "id": "a", "snapshots": [5, None]}, {"kind": "Pipeline", "id": "b", "snapshots": "x"}]
        assert recent.recent_work(records, store=None, now=NOW) == {"a": {"source": "snapshots", "repository": "", "commits": []}}

    def test_a_fetch_that_does_not_finish_is_stopped(self, tmp_path, monkeypatch):
        import subprocess as sp

        from chartbook.gitcache import GitCache, GitError

        def slow(*arguments, **options):
            assert options.get("timeout") == 3
            raise sp.TimeoutExpired(arguments[0], 3)

        monkeypatch.setattr("chartbook.gitcache.subprocess.run", slow)
        with pytest.raises(GitError, match="did not finish in 3 seconds"):
            GitCache(tmp_path / "c").fetch("https://example.org/acme/rates", timeout=3)


class TestAPipelineWhoseIdChanged:
    def test_a_catalog_of_thousands_stays_quick(self):
        """Every pipeline was compared with every other one: 2000 took eleven seconds."""
        import time
        from types import SimpleNamespace

        from chartbook.recent import _moved_on

        made = [
            SimpleNamespace(pipeline=f"org/p{n}", repository=f"https://github.com/org/p{n}", subdirectory="",
                            first_commit=f"{n:040x}", made_at=f"2026-01-01T00:00:{n % 60:02d}Z")
            for n in range(3000)
        ]
        renamed = SimpleNamespace(pipeline="org/p0-new", repository="https://github.com/org/p0", subdirectory="",
                                  first_commit=f"{0:040x}", made_at="2026-02-01T00:00:00Z")
        started = time.perf_counter()
        assert _moved_on([*made, renamed]) == {"org/p0"}
        assert time.perf_counter() - started < 2

    """Found by a catalog hunt, 2026-12-05: a pipeline given a [project] id went on under it, and the old ID was shown as worked on too."""

    def test_the_old_id_keeps_its_snapshots_and_the_new_one_reads_git(self, repo, monkeypatch):
        head = _git(repo, "rev-parse", "HEAD")
        first = _first(repo)
        taken = [
            _snapshot("rates", "a" * 40, "2026-11-20T10:00:00Z", "rates", first_commit=first),
            _snapshot("acme/rates", head, "2026-11-27T10:00:00Z", "rates", first_commit=first),
        ]
        _with_store(monkeypatch, taken)
        record_trust(repo, "run")
        found = recent.recent_work(_records(taken), store=None, now=NOW)
        assert found["acme/rates"]["source"] == "local"
        assert found["rates"]["source"] == "snapshots"
        assert [c["commit"] for c in found["rates"]["commits"]] == ["a" * 40]

    def test_another_pipeline_of_the_repository_still_reads_git(self, repo, monkeypatch):
        head = _git(repo, "rev-parse", "HEAD")
        first = _first(repo)
        taken = [
            _snapshot("acme/credit", head, "2026-11-20T10:00:00Z", "credit", first_commit=first),
            _snapshot("acme/rates", head, "2026-11-27T10:00:00Z", "rates", first_commit=first),
        ]
        _with_store(monkeypatch, taken)
        record_trust(repo, "run")
        found = recent.recent_work(_records(taken), store=None, now=NOW)
        assert found["acme/credit"]["source"] == "local" and found["acme/rates"]["source"] == "local"
