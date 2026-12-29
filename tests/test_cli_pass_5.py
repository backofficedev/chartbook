"""CLI bugs found by the fifth overnight pass (2026-12-05).

- Dropping a pipeline's last dependency left its pin: ``chartbook run`` said "built", and the snapshot it sent the
  user to was refused for the pin of what is no longer a dependency.
"""

import os
import subprocess
import sys

import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import lock
from chartbook.cli import main
from tests.test_lock_by_kind import _git
from tests.test_pin_update import consumer, store, work  # noqa: F401 - fixtures


def test_a_run_lets_go_of_the_pins_of_the_last_dependency_dropped(consumer):  # noqa: F811
    raw = tomli.loads((consumer / "chartbook.toml").read_text(encoding="utf-8"))
    del raw["dependencies"]
    raw["scripts"] = {"build": f'"{sys.executable}" -c "pass"'}
    (consumer / "chartbook.toml").write_text(tomli_w.dumps(raw), encoding="utf-8", newline="\n")
    _git(consumer, "add", "-A")
    _git(consumer, "commit", "--quiet", "-m", "No dependencies")
    result = CliRunner().invoke(main, ["run"])
    assert result.exit_code == 0, result.output
    assert "no longer a dependency" in result.output
    path = consumer / lock.LOCK_FILE
    assert not path.is_file() or not lock.read_lock(path).dependencies


def test_an_add_whose_commit_has_no_snapshot_names_the_add_to_come_back_with(consumer, work):  # noqa: F811
    """Found: it named `chartbook lock inputs`, which adds nothing, after it had taken the entry out again."""
    rates = work / "rates"
    (rates / "note.txt").write_text("x", encoding="utf-8")
    _git(rates, "add", "-A")
    _git(rates, "commit", "--quiet", "-m", "No snapshot of this")
    commit = _git(rates, "rev-parse", "--short", "HEAD").strip()
    raw = tomli.loads((consumer / "chartbook.toml").read_text(encoding="utf-8"))
    del raw["dependencies"]["acme/rates"]
    (consumer / "chartbook.toml").write_text(tomli_w.dumps(raw), encoding="utf-8", newline="\n")
    (consumer / lock.LOCK_FILE).unlink()
    result = CliRunner().invoke(main, ["add", "acme/rates", "--commit", commit])
    assert result.exit_code == 1, result.output
    assert "was not added" in result.output
    assert f"chartbook add acme/rates --commit {commit}" in result.output
    assert "Then here again: chartbook lock inputs" not in result.output


def test_an_add_of_a_pipeline_with_no_snapshot_names_the_pin_to_come_back_with(consumer, work, monkeypatch, tmp_path):  # noqa: F811
    """Found before 0.8.0: the entry stays, and it named the same `chartbook add`, which is then refused."""
    raw = tomli.loads((consumer / "chartbook.toml").read_text(encoding="utf-8"))
    del raw["dependencies"]["acme/rates"]
    (consumer / "chartbook.toml").write_text(tomli_w.dumps(raw), encoding="utf-8", newline="\n")
    (consumer / lock.LOCK_FILE).unlink()
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "a store with nothing in it"))
    result = CliRunner().invoke(main, ["add", "acme/rates"])
    assert result.exit_code == 1, result.output
    assert "acme/rates" in tomli.loads((consumer / "chartbook.toml").read_text(encoding="utf-8"))["dependencies"]
    after = result.output.split("Then here again:", 1)[1]
    assert "chartbook lock inputs" in after and "chartbook add" not in after


@pytest.fixture
def small(tmp_path, monkeypatch):
    """A pipeline with one output, whose build says nothing."""
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    folder = tmp_path / "small"
    folder.mkdir()
    build = f'build = \'"{sys.executable}" build.py\'' if os.name == "nt" else f"build = '{sys.executable} build.py'"
    (folder / "chartbook.toml").write_text(
        f'[project]\nid = "acme/small"\nname = "Small"\n[scripts]\n{build}\n[dataframes.plain]\npath = "./plain.csv"\n', encoding="utf-8", newline="\n",
    )
    (folder / "build.py").write_text('open("plain.csv", "w").write("a,b\\n1,2\\n")\n', encoding="utf-8", newline="\n")
    (folder / ".gitignore").write_text("plain.csv\n", encoding="utf-8", newline="\n")
    _git(folder, "init", "--quiet")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "One")
    return folder


def _read_and_leave(folder, typed, lines, merged=False):
    """The exit code of a command whose reader closes the pipe after some lines, and what it said on standard error."""
    with subprocess.Popen(
        [sys.executable, "-m", "chartbook._launcher", *typed], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT if merged else subprocess.PIPE,
    ) as command:
        for _ in range(lines):
            command.stdout.readline()
        command.stdout.close()
        said = "" if merged else command.stderr.read().decode("utf-8", "replace")
        return command.wait(), said


@pytest.mark.parametrize("lines", [0, 1, 2])
@pytest.mark.parametrize("merged", [False, True])
def test_a_run_whose_reader_stops_reading_does_all_its_work(small, lines, merged):
    """`chartbook run | head -1`: on Windows it stopped where it stood, with a traceback, and on any system it locked nothing."""
    code, said = _read_and_leave(small, ["run"], lines, merged)
    assert code == 0, said
    assert "Errno" not in said and "Traceback" not in said
    assert ("dataframe", "plain") in lock.read_lock(small / lock.LOCK_FILE).outputs


@pytest.mark.parametrize("lines", [0, 1, 2])
@pytest.mark.parametrize("merged", [False, True])
def test_a_check_that_fails_fails_whoever_reads_it(small, lines, merged):
    assert _read_and_leave(small, ["run"], 99)[0] == 0
    (small / "plain.csv").write_text("a,b\n1,999\n", encoding="utf-8", newline="\n")
    for typed in (["lock", "outputs", "--check"], ["run", "--check"]):
        if typed[0] == "run":  # what it finds wrong is the manifest's
            with open(small / "chartbook.toml", "a", encoding="utf-8", newline="\n") as manifest:
                manifest.write('[charts.none]\npath = "./none.html"\ndataframes = ["nobody"]\n')
        code, said = _read_and_leave(small, typed, lines, merged)
        assert code == 1, (typed, said)
        assert "Errno" not in said and "Traceback" not in said


def test_only_a_pipe_that_nobody_reads_is_written_to_no_more(tmp_path):
    """A disk that is full, or a file that may not be written to, is still an error."""
    import io

    from chartbook import _launcher

    read, write = os.pipe()
    with io.FileIO(write, "w") as pipe, open(tmp_path / "x", "wb") as other:
        guarded = _launcher._UntilItsReaderGoes(pipe)
        assert guarded.write(b"one") == 3 and os.read(read, 9) == b"one"
        for number in (22, 28):  # EINVAL, which Windows says of a closed pipe too, and ENOSPC
            assert not _launcher._says_the_reader_is_gone(OSError(number, "x"), pipe.fileno())
            assert not _launcher._says_the_reader_is_gone(OSError(number, "x"), other.fileno())
        os.close(read)
        assert guarded.write(b"two") == 3 and guarded.write(b"three") == 5


def test_frozen_with_snapshot_or_upstream_is_a_usage_error(consumer):  # noqa: F811
    for other in ("--snapshot", "--upstream"):
        result = CliRunner().invoke(main, ["run", "--frozen", other])
        assert result.exit_code == 2, result.output
        assert "One or the other." in result.output


def test_a_clone_line_names_the_pipelines_folder_within_its_repository():
    from chartbook import missing

    source = open(missing.__file__, encoding="utf-8").read()
    assert 'within = f", in its folder {line.subdirectory}/" if line.subdirectory else ""' in source


def test_a_lock_in_a_catalog_names_the_file_it_read(tmp_path):
    (tmp_path / "catalog.toml").write_text('[project]\ntype = "catalog"\nname = "All"\n', encoding="utf-8")
    result = CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(tmp_path)])
    assert result.exit_code == 1 and "catalog.toml is a catalog" in result.output, result.output
