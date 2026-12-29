"""What is wrong before a build is said before it, and what is not there is not said to be: a manifest that does not load, a Git LFS pointer, a lockfile git could not merge."""

import dataclasses
import json

import pytest

from chartbook import config
from tests.test_lock_by_kind import _git
from tests.test_two_coauthors import _chartbook, _commit, _project

POINTER = "version https://git-lfs.github.com/spec/v1\noid sha256:" + "a" * 64 + "\nsize 12345\n"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    folder = _project(tmp_path.resolve() / "p", {
        "project": {"id": "acme/p"}, "scripts": {"build": "echo ran > ran.log"}, "models": {"m": {"path": "./m.bin"}},
    }, "*.log\n")
    (folder / "m.bin").write_text("a model", encoding="utf-8")
    _commit(folder)
    return folder


def _manifest(folder, *changes):
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    for one, other in changes:
        assert one in text
        text = text.replace(one, other)
    (folder / "chartbook.toml").write_text(text, encoding="utf-8", newline="\n")


@pytest.mark.parametrize("typed", [["run"], ["run", "--remake"], ["run", "--snapshot"]], ids=" ".join)
def test_a_manifest_that_does_not_load_is_said_before_the_build(folder, typed):
    """`keep = false` was said after the whole build, which then had no note, and had to be run again."""
    _manifest(folder, ("[models.m]\n", "[models.m]\nkeep = false\n"))
    _commit(folder)
    told = _chartbook(folder, *typed)
    assert told.exit_code == 1 and "keep = False is a boolean" in told.output and "Nothing was built." in told.output, told.output
    assert not (folder / "ran.log").exists()


def test_an_included_file_that_the_build_writes_does_not_stop_it(folder):
    _manifest(folder, ("[project]\n", "[project]\nincludes = [\"made.toml\"]\n"), ("echo ran > ran.log", "echo ran > ran.log && git show HEAD:good.toml > made.toml"))
    (folder / ".gitignore").write_text("*.log\nmade.toml\n", encoding="utf-8", newline="\n")
    (folder / "good.toml").write_text("[claims.c]\nbody = \"It rose.\"\n", encoding="utf-8", newline="\n")
    _commit(folder)
    (folder / "made.toml").write_text("[claims.c]\nbody = \"\"\n", encoding="utf-8")
    told = _chartbook(folder, "run")
    assert told.exit_code == 0 and (folder / "ran.log").exists(), told.output


def test_an_output_that_is_a_git_lfs_pointer_is_not_built(folder):
    """The run ended well and named `chartbook snapshot`, which refused it; the check said OK of it, and no more."""
    (folder / "m.bin").write_text(POINTER, encoding="utf-8", newline="\n")
    _commit(folder)
    checked = _chartbook(folder, "run", "--check")
    assert checked.exit_code == 0 and "1 output is a Git LFS pointer" in checked.output and "`git lfs pull` fetches it" in checked.output, checked.output
    told = _chartbook(folder, "run")
    assert told.exit_code == 1 and "1 output is a Git LFS pointer, and not the file itself" in told.output, told.output
    assert "model/m (./m.bin)" in told.output and "\n  git lfs pull\n  chartbook run" in told.output
    (folder / "m.bin").write_text("a model", encoding="utf-8")
    _commit(folder)
    assert _chartbook(folder, "run").exit_code == 0 and _chartbook(folder, "snapshot").exit_code == 0


def test_the_check_names_the_file_the_problem_is_in(folder):
    (folder / "chartbook.lock").write_text("<<<<<<< HEAD\na\n=======\nb\n>>>>>>> side\n", encoding="utf-8")
    told = _chartbook(folder, "run", "--check")
    last = [line for line in told.output.splitlines() if line.startswith("1 problem in ")]
    assert told.exit_code == 1 and len(last) == 1 and last[0].endswith("chartbook.lock."), told.output
    (problem,) = json.loads(_chartbook(folder, "run", "--check", "--json").stdout)["result"]["problems"]
    assert problem["file"].endswith("chartbook.lock")


class TestAShallowClone:
    """It finds no snapshot of the commits it lacks, so a costly output was made again with nothing said, as in CI."""

    @pytest.fixture
    def clone(self, tmp_path, monkeypatch):
        monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
        monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
        monkeypatch.setenv("CHARTBOOK_TRUST", "all")
        folder = _project(tmp_path.resolve() / "p", {
            "project": {"id": "acme/p"}, "scripts": {"build": "echo ran > ran.log && echo made > _o/m.bin"}, "models": {"m": {"path": "./_o/m.bin", "keep": True}},
        }, "*.log\n/_o/*.bin\n")
        (folder / "_o" / "kept.txt").write_text("the folder", encoding="utf-8")
        (folder / "_o" / "m.bin").write_text("costly", encoding="utf-8")
        _commit(folder)
        assert _chartbook(folder, "snapshot", "--as-is").exit_code == 0
        (folder / "more.txt").write_text("more", encoding="utf-8")
        _commit(folder)
        _git(tmp_path, "clone", "--quiet", "--depth", "1", folder.as_uri(), "clone")
        return tmp_path.resolve() / "clone"

    def test_the_run_stops_and_what_it_prints_leads_on(self, clone):
        told = _chartbook(clone, "run")
        assert told.exit_code == 1 and "this clone is shallow and does not have that commit" in told.output, told.output
        assert "fetch --unshallow\n  chartbook restore" in told.output and not (clone / "ran.log").exists()
        assert "fetch --unshallow" in _chartbook(clone, "restore").output
        _git(clone, "fetch", "--quiet", "--unshallow")
        assert _chartbook(clone, "restore").exit_code == 0
        assert (clone / "_o" / "m.bin").read_text(encoding="utf-8") == "costly"
        assert _chartbook(clone, "run").exit_code == 0

    def test_made_again_on_purpose_nothing_stops(self, clone):
        told = _chartbook(clone, "run", "--remake")
        assert told.exit_code == 0 and "shallow" not in told.output, told.output

    def test_where_the_store_has_none_it_is_said_and_built(self, clone, monkeypatch, tmp_path):
        monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "another"))
        (tmp_path / "another").mkdir()
        told = _chartbook(clone, "run")
        assert told.exit_code == 0 and "This clone is shallow" in told.output and (clone / "ran.log").exists(), told.output
        assert "shallow" not in _chartbook(clone, "run").output

    def test_a_snapshot_of_another_repository_of_that_name_does_not_stop_it(self, clone, monkeypatch):
        _git(clone, "remote", "set-url", "origin", "https://example.invalid/else/p.git")
        from chartbook import snapshot
        from chartbook.store import default_store

        assert [name for name, _ in snapshot.beyond_the_clone(clone, default_store(), ["model/m"])] == ["model/m"], "it has no address to tell by"
        theirs, unread = snapshot.readable_snapshots(default_store())
        elsewhere = [dataclasses.replace(one, repository="https://example.invalid/acme/p") for one in theirs]
        monkeypatch.setattr(snapshot, "readable_snapshots", lambda store: (elsewhere, unread))
        assert snapshot.beyond_the_clone(clone, default_store(), ["model/m"]) == []
