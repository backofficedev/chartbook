"""What is wrong before a build is said before it, and what is not there is not said to be: a manifest that does not load, a Git LFS pointer, a lockfile git could not merge."""

import json

import pytest

from chartbook import config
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
