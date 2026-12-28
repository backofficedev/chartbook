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


def test_a_reader_that_stops_reading_is_no_error(consumer, monkeypatch):  # noqa: F811
    from chartbook import cli

    def gone(*args, **kwargs):
        raise BrokenPipeError(32, "Broken pipe")

    monkeypatch.setattr(cli, "_reader_gone", lambda: (_ for _ in ()).throw(SystemExit(0)))
    monkeypatch.setattr(cli.click, "echo", gone)
    result = CliRunner().invoke(main, ["ls"])
    assert result.exit_code == 0


@pytest.mark.parametrize("typed", [["--help"], ["ls"], ["run", "--check"]])
def test_a_pipe_that_is_closed_is_no_error_on_any_system(consumer, typed):  # noqa: F811
    """`chartbook run | head -3` ended in a traceback on Windows, which has no error of its own for a closed pipe."""
    read, write = os.pipe()
    os.close(read)
    try:
        done = subprocess.run([sys.executable, "-m", "chartbook._launcher", *typed], cwd=consumer, stdout=write, stderr=subprocess.PIPE)
    finally:
        os.close(write)
    assert "Traceback" not in done.stderr.decode() and "Invalid argument" not in done.stderr.decode(), done.stderr.decode()
    assert done.returncode in (0, 1)  # click says 1 of it where the system names a closed pipe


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
