"""A fault of the manifest is said once in a command, and what is said of an output's ``date_col`` is true.

A newcomer read one warning four times in a run, was told of one output both
that it matches the lockfile and that it does not, and was given, for a
misspelt ``date_col``, the command that locks the mistake in.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

MANIFEST = """\
[project]
id = "acme/rides"
name = "Rides"

[scripts]
build = '''
"{python}" build.py
"{python}" -m chartbook._launcher run --check || true
"{python}" -m chartbook._launcher docs build
'''

[dataframes.rides]
name = "Rides"
path = "_data/rides.csv"
date_col = "month"

[dataframes.stops]
name = "Stops"
path = "_data/stops.csv"
"""
BUILD = """\
from pathlib import Path

Path("_data").mkdir(exist_ok=True)
Path("_data/rides.csv").write_text("month,seen,rides\\n2024-01-01,2024-01-02,10\\n2024-02-01,2024-02-02,12\\n", encoding="utf-8")
Path("_data/stops.csv").write_text("stop\\nA\\nB\\n", encoding="utf-8")
"""
OLD_WORD = '\n[[policy.reviews]]\nkinds = ["dataframe"]\nscope = "definition"\n'


@pytest.fixture()
def rides(tmp_path, monkeypatch):
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "home"))
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    for name, value in {"AUTHOR_NAME": "T", "AUTHOR_EMAIL": "t@example.com", "COMMITTER_NAME": "T", "COMMITTER_EMAIL": "t@example.com"}.items():
        monkeypatch.setenv(f"GIT_{name}", value)
    folder = tmp_path.resolve() / "rides"
    folder.mkdir()
    for name, text in {
        "chartbook.toml": MANIFEST.replace("{python}", sys.executable), "build.py": BUILD, "README.md": "# Rides\n", ".gitignore": "_data/\ndocs/\n_docs*/\n",
    }.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    _commit(folder)
    return folder


def _commit(folder):
    subprocess.run(["git", "add", "-A"], cwd=folder, check=True)
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "a change"], cwd=folder, check=True)


def _said(folder, *words, code=0):
    """What a command prints, with what the programs it starts print."""
    ran = subprocess.run(
        [sys.executable, "-m", "chartbook._launcher", *words], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", check=False,
    )
    assert ran.returncode == code, ran.stdout
    return ran.stdout


def _edit(folder, old, new):
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    assert old in text
    (folder / "chartbook.toml").write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


@pytest.mark.posix
def test_a_warning_about_the_manifest_is_said_once_in_a_command(rides):
    """Also where the build starts `chartbook` twice, and where a snapshot loads the file again for its index."""
    (rides / "chartbook.toml").write_text((rides / "chartbook.toml").read_text(encoding="utf-8") + OLD_WORD, encoding="utf-8", newline="\n")
    _commit(rides)
    assert _said(rides, "run").count("is read as") == 1
    _commit(rides)
    assert _said(rides, "snapshot").count("is read as") == 1
    (rides / "README.md").write_text("# The rides\n", encoding="utf-8", newline="\n")
    _commit(rides)
    assert _said(rides, "run", "--snapshot").count("is read as") == 1


@pytest.mark.posix
def test_the_json_of_a_command_that_a_build_starts_has_each_warning(rides):
    """Its document is read by a program, which did not see what the run said."""
    (rides / "chartbook.toml").write_text((rides / "chartbook.toml").read_text(encoding="utf-8") + OLD_WORD, encoding="utf-8", newline="\n")
    _edit(rides, "run --check || true", "ls dataframes --json > told.json")
    _said(rides, "run")
    warned = json.loads((rides / "told.json").read_text(encoding="utf-8"))["warnings"]
    assert sum("is read as" in one for one in warned) == 1, warned


@pytest.mark.posix
def test_an_output_with_another_date_col_is_counted_once_and_as_wrong(rides):
    _said(rides, "run")
    _edit(rides, 'date_col = "month"', 'date_col = "seen"')
    wrong = "✗ rides (dataframe): date_col is 'seen' in chartbook.toml but 'month' in chartbook.lock"
    said = _said(rides, "lock", "--check", code=1)
    assert f"1 of 2 outputs does not match chartbook.lock:\n  {wrong}\n" in said, said
    assert f"1 of 2 outputs does not match chartbook.lock:\n  {wrong}\n" in _said(rides, "run")
    said = _said(rides, "audit", code=1)
    assert f"1 output matches chartbook.lock.\nThe other outputs do not match chartbook.lock:\n  {wrong}\n" in said, said
    # Wrong in its rows too, it is still one output
    (rides / "_data" / "rides.csv").write_text("month,seen,rides\n2024-01-01,2024-01-02,11\n", encoding="utf-8", newline="\n")
    assert "1 of 2 outputs does not match chartbook.lock:\n" in _said(rides, "lock", "--check", code=1)


@pytest.mark.posix
def test_a_misspelt_date_col_is_not_answered_with_the_command_that_locks_it_in(rides):
    _said(rides, "run")
    _commit(rides)
    _edit(rides, 'date_col = "month"', 'datecol = "month"')
    said = _said(rides, "run", "--check", code=1)
    assert "chartbook.toml: [dataframes.rides] date_col: 'datecol' is not read by ChartBook. Did you mean 'date_col'?\n" in said, said
    assert said.count("datecol") == 1 and "1 problem in chartbook.toml." in said, said
    _commit(rides)
    for words, code in ((("lock", "--check"), 1), (("audit",), 1), (("run",), 0), (("run", "--frozen"), 1), (("snapshot",), 1)):
        said = _said(rides, *words, code=code)
        assert "datecol" in said and "lock outputs" not in said and "None" not in said, said
    assert "date_col is not set in chartbook.toml but 'month' in chartbook.lock" in _said(rides, "lock", "--check", code=1)


@pytest.mark.posix
def test_a_date_col_that_was_taken_out_is_not_set_and_can_be_locked(rides):
    _said(rides, "run")
    _edit(rides, 'date_col = "month"\n', "")
    said = _said(rides, "run", "--check", code=1)
    assert "date_col is not set in chartbook.toml but 'month' in chartbook.lock. Run `chartbook lock outputs --update rides`" in said, said


def test_a_paper_that_is_not_there_is_said_once_and_in_few_words(rides):
    _edit(rides, 'name = "Rides"\n', 'name = "Rides"\ntex_files = ["paper/main.tex"]\n')
    line = "chartbook.toml: [project] tex_files[0] = 'paper/main.tex' does not exist.\n"
    assert line in _said(rides, "run", "--check", code=1).splitlines(keepends=True)
    assert _said(rides, "claims", "check-tex", code=1) == f"Error: {line}"
    said = _said(rides, "audit", code=1)
    assert said.count("main.tex") == 1 and f"  ✗ {line}" in said, said


def test_a_lockfile_that_cannot_be_read_is_named_once(rides):
    (rides / "chartbook.lock").write_text("{", encoding="utf-8", newline="\n")
    found = [line for line in _said(rides, "run", "--check", code=1).splitlines() if line.startswith("chartbook.lock: [lock] ")]
    assert len(found) == 1 and found[0].startswith("chartbook.lock: [lock] cannot be read: ") and str(rides) not in found[0], found
