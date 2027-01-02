"""``chartbook run --check`` ends in OK where all was looked at, and nowhere else.

It warned that a dependency was not pinned yet, and ended in OK, which a reader and a script took for the numbers too. There is one
way to say that something was not looked at, :class:`chartbook.check.NotLookedAt`, and the last line goes by it alone. So each
warning of the checks is made one of three: that, a :class:`chartbook.check.Remark` or a :class:`chartbook.check.Recommended`.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
from pathlib import Path

import pytest

from chartbook import audit, check, sourcing
from tests.conftest import an_ok_of_what_was_not_looked_at
from tests.test_text_charts_over_a_dependency import _commit, _study, _typed, _write, sandbox  # noqa: F401 - a fixture

#: The modules whose warnings a check gives: what the rest say is of a file or a setting that they read
SOURCES = [Path(check.__file__), Path(audit.__file__)]
NOT_OK = ": no problem found, but not all of it could be checked ("
#: What a warning says of a thing that no check looked at
UNSEEN = re.compile(r"\b(?:not|nothing|unread|never) (?:\w+ )?(?:checked|compared|looked at|pinned yet|fetched|read)\b|\bunchecked\b|\bskipp|\bcannot be (?:read|reached|checked|told)\b")


def _warnings() -> list:
    """Each ``warnings.warn`` of the checks: where it is, the kind it is made, and the words in it."""
    found = []
    for source in SOURCES:
        for call in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(call, ast.Call) and ast.unparse(call.func) == "warnings.warn":
                first = call.args[0]
                made = ast.unparse(first.func).rpartition(".")[2] if isinstance(first, ast.Call) else ""
                if not isinstance(getattr(check, made, None), type):
                    made = ast.unparse(call.args[1]) if len(call.args) > 1 else "nothing"
                words = "".join(one.value for one in ast.walk(first) if isinstance(one, ast.Constant) and isinstance(one.value, str))
                found.append((f"{source.name}:{call.lineno}", made, words))
    return found


def test_each_warning_of_the_checks_says_whether_something_was_looked_at():
    found = _warnings()
    assert len(found) > 30
    wrong = [f"{at}: {words[:90]}" for at, made, words in found if made not in ("NotLookedAt", "UnreadInputs", "Remark", "Recommended")]
    assert not wrong, "Make it a NotLookedAt (the check then does not end in OK) or a Remark:\n" + "\n".join(wrong)
    wrong = [f"{at}: {words[:200]}" for at, made, words in found if made == "Remark" and UNSEEN.search(words)]
    assert not wrong, "It says that something was not looked at, so make it a NotLookedAt:\n" + "\n".join(wrong)


def test_the_suite_sees_an_ok_of_what_was_not_looked_at():
    """Every test that runs a check is held to it (tests/conftest.py)."""
    unseen = "Warning: chartbook.toml: [dependencies.\"a/b\"] not pinned yet. `chartbook lock inputs` pins it.\n"
    assert an_ok_of_what_was_not_looked_at(unseen + "chartbook.toml: OK (1 dependency)")
    assert not an_ok_of_what_was_not_looked_at(unseen + "chartbook.toml" + NOT_OK + "1 dependency)")
    assert not an_ok_of_what_was_not_looked_at("chartbook.toml: OK (1 dependency)")


def _away(sandbox: Path, monkeypatch, *variables: str) -> None:
    shutil.move(sandbox / "rates", sandbox / "rates_away")
    for variable in variables:
        monkeypatch.setenv(variable, str(sandbox / "nothing" / variable))


def _no_pin(study: Path, sandbox: Path, monkeypatch) -> None:
    (study / "chartbook.lock").unlink()


def _pinned_for_nothing(study: Path, sandbox: Path, monkeypatch) -> None:
    lockfile = json.loads((study / "chartbook.lock").read_text(encoding="utf-8"))
    lockfile["inputs"] = {**lockfile["inputs"], "dependencies": [], "records": []}
    _write(study / "chartbook.lock", json.dumps(lockfile, indent=2) + "\n")


def _no_snapshot_here(study: Path, sandbox: Path, monkeypatch) -> None:
    _away(sandbox, monkeypatch, "CHARTBOOK_STORE")


def _a_file_gone_from_the_store(study: Path, sandbox: Path, monkeypatch) -> None:
    gone = [one for one in (sandbox / "store").rglob("rates*.parquet") if one.is_file()]
    assert gone
    for one in gone:
        one.chmod(0o600)
        one.unlink()


def _not_fetched(study: Path, sandbox: Path, monkeypatch) -> None:
    _away(sandbox, monkeypatch, "CHARTBOOK_STORE", "CHARTBOOK_GIT_CACHE")


def _not_written(study: Path, sandbox: Path, monkeypatch) -> None:
    _write(study / "chartbook.toml", (study / "chartbook.toml").read_text(encoding="utf-8").replace('id = "bank/study"\n', 'id = "bank/study"\ntex_files = ["paper.tex"]\n'))
    _write(study / "paper.tex", "\\input{_output/body}\n")
    _commit(study)


@pytest.mark.parametrize("how, state", [
    ("store", _no_pin), ("path", _no_pin), ("git", _no_pin), ("results", _no_pin),
    ("store", _pinned_for_nothing), ("path", _pinned_for_nothing),
    ("store", _no_snapshot_here), ("store", _a_file_gone_from_the_store), ("path", _a_file_gone_from_the_store),
    ("git", _not_fetched), ("results", _not_fetched), ("store", _not_written),
], ids=lambda one: one if isinstance(one, str) else one.__name__.strip("_"))
def test_what_is_not_here_to_be_looked_at_is_said_and_is_not_ok(sandbox, monkeypatch, how, state):  # noqa: F811
    """Nothing in the project cites the dependency: what is not here is said of the dependency itself."""
    monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(sandbox / "cache"))
    study = _study(sandbox, how, "")
    _typed(study, "lock", "inputs")
    _typed(study, "run", "--check")
    state(study, sandbox, monkeypatch)
    sourcing._read.clear()
    said = _typed(study, "run", "--check")
    assert NOT_OK in said and "OK (" not in said, said
    why = [line for line in said.splitlines() if line.startswith("Warning: ") and ("bank/macro" in line or "chartbook.lock" in line or "paper.tex" in line)]
    assert why and "chartbook run --check" not in said, said


@pytest.mark.parametrize("how", ["store", "path", "git"])
def test_and_where_all_is_here_it_is_ok(sandbox, monkeypatch, how):  # noqa: F811
    monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(sandbox / "cache"))
    study = _study(sandbox, how, "")
    _typed(study, "lock", "inputs")
    said = _typed(study, "run", "--check")
    assert ": OK (" in said and "could be checked" not in said
