"""Run and snapshot bugs found by the third overnight pass (2026-12-05).

Each let a snapshot hold what its commit's code did not build:

- a source file changed with its time of last change and its size kept (cp -p, rsync -a, unzip);
- a submodule moved to another commit;
- a pipeline in a folder git ignores, whose commit holds none of its code;
- a build whose failing command was in a pipe (`make | tee build.log`).
"""

import os
import shutil
from pathlib import Path

import pytest

from tests.test_lock_by_kind import _git
from tests.test_run_builds_and_snapshot_is_typed import (  # noqa: F401 - fixtures among them
    DEMO,
    _committed,
    _folder,
    _run,
    _snapshot,
    _snapshots,
    _write,
    store,
    work,
)

posix = pytest.mark.skipif(os.name == "nt", reason="the build scripts here are POSIX shell")


def _reads(source: str) -> dict:
    return {**DEMO, "scripts": {"build": f"cat {source} > out.csv"}}


@posix
def test_a_source_edit_that_keeps_time_and_size_is_seen(work, store, monkeypatch):
    demo = _folder(work / "demo", _reads("rate.txt"))
    rate = demo / "rate.txt"
    rate.write_text("rate=1\n", encoding="utf-8")
    os.utime(rate, ns=(1_767_225_600_000_000_000, 1_767_225_600_000_000_000))
    _committed(demo)
    monkeypatch.chdir(demo)
    assert _run().exit_code == 0
    rate.write_text("rate=2\n", encoding="utf-8")  # the same size, and the same time of last change below
    os.utime(rate, ns=(1_767_225_600_000_000_000, 1_767_225_600_000_000_000))
    _committed(demo)
    result = _snapshot()
    assert result.exit_code == 1 and "these differ from what it was built from: rate.txt" in result.output
    assert _snapshots(store) == []


@posix
def test_a_submodule_at_another_commit_is_seen(work, store, monkeypatch):
    lib = work / "lib"
    lib.mkdir()
    (lib / "util.txt").write_text("v1\n", encoding="utf-8")
    _committed(lib)
    demo = _folder(work / "demo", _reads("lib/util.txt"))
    _git(demo, "init", "--quiet", "-b", "main")
    _git(demo, "-c", "protocol.file.allow=always", "submodule", "add", "--quiet", str(lib), "lib")
    _committed(demo)
    monkeypatch.chdir(demo)
    assert _run().exit_code == 0
    (demo / "lib" / "util.txt").write_text("v2\n", encoding="utf-8")
    _committed(demo / "lib")
    _committed(demo)
    result = _snapshot()
    assert result.exit_code == 1 and "these differ from what it was built from: lib" in result.output, result.output
    assert _run().exit_code == 0 and _snapshot().exit_code == 0


@posix
def test_a_pipeline_in_a_folder_git_ignores_has_no_snapshot(work, store, monkeypatch):
    repository = work / "repo"
    repository.mkdir()
    (repository / ".gitignore").write_text("/sandbox/\n", encoding="utf-8")
    (repository / "README.md").write_text("r\n", encoding="utf-8")
    _committed(repository)
    demo = _folder(repository / "sandbox" / "p", _reads("load.txt"))
    (demo / "load.txt").write_text("v1\n", encoding="utf-8")
    monkeypatch.chdir(demo)
    assert _run().exit_code == 0
    result = _snapshot()
    assert result.exit_code == 1, result.output
    assert "its chartbook.toml is not committed" in result.output and "git check-ignore -v chartbook.toml" in result.output
    assert _snapshots(store) == []


@posix
@pytest.mark.skipif(shutil.which("bash") is None, reason="pipefail is bash's")
def test_a_failing_command_in_a_pipe_fails_the_build(work, store, monkeypatch):
    demo = _folder(work / "demo", {**DEMO, "scripts": {"build": "sh make.sh 2>&1 | tee build.log"}})
    (demo / "make.sh").write_text("echo a,b > out.csv\n", encoding="utf-8")
    _committed(demo)
    monkeypatch.chdir(demo)
    assert _run().exit_code == 0
    (demo / "make.sh").write_text("exit 1\necho c,d > out.csv\n", encoding="utf-8")
    _committed(demo)
    result = _run()
    assert result.exit_code != 0, result.output
    assert (demo / "out.csv").read_text(encoding="utf-8") == "a,b\n"
    assert _snapshot().exit_code == 1


@posix
@pytest.mark.skipif(shutil.which("bash") is None, reason="pipefail is bash's")
def test_a_pipe_cut_short_says_why_and_how(work, store, monkeypatch):
    demo = _folder(work / "demo", {**DEMO, "scripts": {"build": "yes | head -1 >/dev/null && echo a,b > out.csv"}})
    _committed(demo)
    monkeypatch.chdir(demo)
    result = _run()
    assert result.exit_code != 0 and "exited with 141 (SIGPIPE" in result.output and "|| true" in result.output, result.output
    _write(demo, {**DEMO, "scripts": {"build": "(yes || true) | head -1 >/dev/null && echo a,b > out.csv"}})
    _committed(demo)
    assert _run().exit_code == 0
