"""A person is not told to commit a lockfile that git ignores.

`chartbook lock inputs --check` and `chartbook audit` said "Run `chartbook lock inputs` and commit the lockfile"
in a project whose .gitignore leaves chartbook.lock out, where `git add` refuses it. They say what that
means now: the pins hold on this computer only.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

import chartbook
from chartbook import lock
from chartbook.cli import main
from tests.test_claims_review_fixes import _init_git

HERE_ONLY = ".gitignore leaves chartbook.lock out, so the pins hold on this computer only"
LOCKS_HERE_ONLY = HERE_ONLY.replace("pins", "locks")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _pipeline(base: Path, ignored: bool, **more) -> Path:
    _write(base / "chartbook.toml", tomli_w.dumps({
        "project": {"id": "acme/paper"},
        "scripts": {"build": "echo built"},
        **more,
    }))
    _write(base / "README.md", "# Paper\n")
    _write(base / ".gitignore", "rates.csv\n" + ("chartbook.lock\n" if ignored else ""))
    _init_git(base)
    return base


READS = {
    "dependencies": {"acme/up": {}},
    "claims": {"peak": {"name": "Peak", "body": "It is [1.5](#peak).", "data": {"peak": 1.5}, "depends_on": ["acme/up:claim/peak"]}},
}


def _said(base: Path, monkeypatch, *typed: str) -> str:
    monkeypatch.chdir(base)
    result = CliRunner().invoke(main, list(typed))
    assert result.exit_code == 1, result.output
    return re.sub(r"\s+", " ", result.output)  # lines are folded at the width of a terminal


@pytest.mark.parametrize("typed", [("run", "--frozen"), ("audit",), ("lock", "inputs", "--check"), ("snapshot", "--as-is")], ids=" ".join)
def test_where_there_is_no_lockfile(tmp_path, monkeypatch, typed):
    said = _said(_pipeline(tmp_path / "ignored", True, **READS), monkeypatch, *typed)
    assert HERE_ONLY in said and "chartbook lock inputs" in said, said
    assert not re.search(r"commit (the lockfile|chartbook\.lock)", said), said
    said = _said(_pipeline(tmp_path / "taken", False, **READS), monkeypatch, *typed)
    assert re.search(r"commit (the lockfile|chartbook\.lock)", said) and "this computer only" not in said, said


def test_where_an_output_is_not_as_locked(tmp_path, monkeypatch):
    for ignored in (True, False):
        base = _pipeline(tmp_path / str(ignored), ignored, dataframes={"rates": {"name": "Rates", "path": "./rates.csv", "lock_output": True}})
        _write(base / "rates.csv", "date,rate\n2020-01-01,1.0\n")
        monkeypatch.chdir(base)
        frozen = _said(base, monkeypatch, "run", "--frozen")
        locked = CliRunner().invoke(main, ["lock", "outputs", "--as-is"])
        assert locked.exit_code == 0, locked.output
        if not ignored:
            _init_git(base)  # the lockfile, which git takes, is committed
        _write(base / "rates.csv", "date,rate\n2020-01-01,2.0\n")
        said = (frozen, _said(base, monkeypatch, "snapshot", "--as-is"))
        for one in said:
            assert (LOCKS_HERE_ONLY in one) is ignored, one
            assert ("commit chartbook.lock" in one) is not ignored, one


def test_a_lockfile_that_git_tracks_is_one_to_commit_whatever_gitignore_says(tmp_path):
    base = _pipeline(tmp_path / "paper", False)
    _write(base / "chartbook.lock", "")
    _init_git(base)
    _write(base / ".gitignore", "chartbook.lock\n")
    assert lock.kept_here_only(base) == ""
    assert lock.kept_here_only(tmp_path) == "", "no repository: nothing says that git leaves it out"


#: Where the sentence rests on something else: the message it was read from, and git's own list of what is not committed
ELSEWHERE = {"cli.py:_echo_frozen_report", "cli.py:_parted_from_its_command", "cli.py:snapshot", "run.py:run"}


def test_every_sentence_that_says_to_commit_the_lockfile_asks_whether_git_ignores_it():
    """A new one is caught here: the function that writes it calls `lock.kept_here_only`, or is named above with why it need not."""
    found = {}
    for file in sorted(Path(chartbook.__file__).parent.glob("*.py")):
        tree = ast.parse(file.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = function.body[1:] if ast.get_docstring(function) else function.body
            words = " ".join(
                node.value for part in body for node in ast.walk(part) if isinstance(node, ast.Constant) and isinstance(node.value, str)
            )
            if re.search(r"(?<!the )commit (the lockfile|chartbook\.lock)|Commit both files|Only chartbook\.lock is not committed", words):
                found[f"{file.name}:{function.name}"] = any(
                    isinstance(node, (ast.Name, ast.Attribute)) and (getattr(node, "id", None) or getattr(node, "attr", None)) in ("kept_here_only", "pins_kept_here_only")
                    for part in body for node in ast.walk(part)
                )
    assert len(found) > 6, found
    assert {name for name, asks in found.items() if not asks} - ELSEWHERE == set()
