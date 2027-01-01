"""What `chartbook audit`, `chartbook review ls` and `chartbook run --check` print is short, in order, and says a thing once.

A project whose reviews were recorded before 0.9.0 had one sentence, with
the line to type inside it, printed twice under each claim of the audit and
once more under each asset of `chartbook review ls`: 71 lines and 14,000
characters for ten claims, with the wrong numbers of the paper in between.
The rules that undid that are held here, over a project in each state a
person meets: much wrong at once, no lockfile, one wrong number, one review
out of date, no review at all, and nothing wrong.

* A cause is said once, however many claims it is the cause for.
* A line to type is on a line of its own, whole, and does what it says when pasted.
* At a terminal 100 columns wide no line is wider, but for a line to type and a word that cannot be broken.
* The audit, the audit of one asset, `chartbook review ls` and `chartbook run --check` say it in the same words.
* What is for a program (`--json`) has each finding whole, as before.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import _say, hashing, lock, reviews
from chartbook.cli import main
from chartbook.manifest import load_manifest
from tests import old_reviews
from tests.fixtures import as_printed

PERSON = {"reviewer": "ann", "reviewer_type": "human", "verdict": "approved"}
RULE = {"label": "A person approved how the claim is made", "kinds": ["claim"], "scope": "method", "min_count": 1, "match": {"reviewer_type": "human"}}
SCORES_RULE = {"label": "A person approved how the model is made", "kinds": ["model"], "scope": "method", "min_count": 1, "match": {"reviewer_type": "human"}}
#: Each claim cites a number that the check holds to its stored value: what 0.9.0 leaves out of a definition's hash
CLAIMS = {
    "slope": ("The curve slopes up by [79 bps](#slope).", {"slope": {"value": 79.0, "unit": "bps"}}),
    "band": ("The band is [42 bps](#width) wide.", {"width": {"value": 42.0, "unit": "bps"}, "draws": 5000}),
    "growth": ("Errors grow by [1.8 bps](#step) a month.", {"step": {"value": 1.8, "unit": "bps"}}),
    "ratio": ("The ratio of the two errors is [0.81](#ratio).", {"ratio": 0.81}),
}
#: Each model has scores, which a review of 0.8 has no record of
MODELS = {"ar1": '{"rmse": 0.31, "n": 5120}', "net": '{"rmse": 0.214, "n": 5120}', "var": '{"rmse": 0.27, "n": 5120}'}
TEX = "The slope is \\cbcheck{79 bps}{claim/slope\\#slope}, and the 10-year yield \\cbcheck{4.26\\%}{curve:claim/curve_at_end\\#ten_year}.\n"
#: The commands that say how a project stands
COMMANDS = {"audit": ("audit",), "audit ASSET": ("audit", "claim/band"), "review ls": ("review", "ls"), "run --check": ("run", "--check")}
AUDIT = "audit of everything"


def _git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *args], cwd=folder, check=True, capture_output=True)


def _commit(folder: Path, message: str) -> None:
    if not (folder / ".git").exists():
        _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", message)


def _toml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomli_w.dumps(data), encoding="utf-8", newline="\n")


def _text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _run(folder: Path, *args: str):
    return CliRunner().invoke(main, [*args, "--project-dir", str(folder)])


def _said(folder: Path, command: str) -> str:
    """What a command prints for a person, on both streams."""
    return _run(folder, *COMMANDS[command]).output


def _answer(folder: Path, *args: str) -> dict:
    said = _run(folder, *args, "--json").stdout
    return json.loads(said[max(said.find('{\n  "schema"'), 0):])["result"]


def _typed(printed: str) -> list[str]:
    """The lines to type that a report prints, each without the folder it names: a line of its own, set in, that starts with ``chartbook``."""
    return [re.sub(r" --project-dir .*$", "", line.strip()) for line in printed.splitlines() if line.startswith("  chartbook ")]


def _paste(folder: Path, lines: list) -> None:
    """Type each line as printed, in the project."""
    for line in lines:
        done = _run(folder, *shlex.split(line)[1:])
        assert done.exit_code == 0, f"{line}\n{done.output}"


@pytest.fixture(scope="module")
def made(tmp_path_factory) -> Path:
    """A project that pins another, with four claims, a table and three models, reviewed with ChartBook 0.8 and not since."""
    root = tmp_path_factory.mktemp("reads_well")
    up = root / "curve"
    _toml(up / "claims" / "curve_at_end.toml", {"ten_year": {"value": 4.26, "unit": "pct"}})
    _text(up / "README.md", "# Curve\n")
    _toml(up / "chartbook.toml", {
        "project": {"id": "acme/curve", "name": "Curve", "description": "The yield curve.", "readme": "README.md"},
        "claims": {"curve_at_end": {"name": "The curve at the end of the year", "body": "The 10-year yield was [4.26%](#ten_year).", "data_path": "./claims/curve_at_end.toml"}},
    })
    _commit(up, "The curve")
    reviews.add_review(up, "claim/curve_at_end", scope="method", extra_fields=PERSON)
    _commit(up, "Its review")

    folder = root / "outlook"
    for name, (_, data) in CLAIMS.items():
        _toml(folder / "claims" / f"{name}.toml", data)
    _text(folder / "README.md", "# Outlook\n")
    _text(folder / ".gitignore", "_output/\n")
    _text(folder / "tables" / "fit.csv", "model,rmse\nar1,23.8\n")
    _text(folder / "paper" / "main.tex", TEX)
    (folder / "_output").mkdir()
    for name, scores in MODELS.items():
        (folder / "_output" / f"{name}.bin").write_bytes(b"weights")
        _text(folder / "_output" / f"{name}.json", f"{scores}\n")
    _toml(folder / "chartbook.toml", {
        "project": {"id": "acme/outlook", "name": "Outlook", "description": "A small paper.", "readme": "README.md", "tex_files": ["paper/main.tex"], "lock_outputs": False},
        "dependencies": {"curve": {"git": str(up), "mode": "results"}},
        "claims": {
            name: {"name": name.title(), "body": body, "data_path": f"./claims/{name}.toml", **({"depends_on": ["curve:claim/curve_at_end"]} if name == "slope" else {})}
            for name, (body, _) in CLAIMS.items()
        },
        "tables": {"fit": {"name": "Fit", "path": "./tables/fit.csv", "key_cols": ["model"], "units": {"rmse": "bps"}, "depends_on": ["model/net"]}},
        "models": {name: {"name": name.title(), "path": f"./_output/{name}.bin", "metrics_path": f"./_output/{name}.json", "docs": "A small one."} for name in MODELS},
        "policy": {"reviews": [RULE, SCORES_RULE], "dependencies": {"reviews": "adopt"}},
    })
    _commit(folder, "The paper")
    assert not lock.pin(folder).problems

    # The reviews 0.8 wrote: a definition's by the hash of its text with the numbers as typed, a model's with no record of its scores
    manifest = load_manifest(folder)
    for name in CLAIMS:
        typed = hashing.definition_hashes("claim", manifest["claims"][name], folder)[1]
        _toml(folder / "reviews" / f"{name}.toml", {"review": [
            {"asset": f"claim/{name}", "target_hash": typed, "scope": "definition", **PERSON, "reviewed_at": "2026-12-14T05:34:17Z"},
        ]})
    reviews.add_review(folder, "claim/band", scope="text", extra_fields=PERSON)
    for name in MODELS:
        old_reviews.add(folder, f"model/{name}", scores_hash=None, scores=None, **PERSON)
    _commit(folder, "Reviews, recorded with 0.8")
    return root


def _fetched(folder: Path) -> Path:
    """Each test has a cache of its own: what the project pins is fetched into it, as on a machine that has just cloned the project."""
    if (folder / "chartbook.lock").exists():
        done = _run(folder, "lock", "inputs")
        assert done.exit_code == 0, done.output
    return folder


def _copy(made: Path, tmp_path: Path) -> Path:
    return _fetched(Path(shutil.copytree(made / "outlook", tmp_path / "outlook")))


@pytest.fixture(scope="module")
def reviewed_again(made, tmp_path_factory) -> Path:
    """The project after a person reviewed how each claim and each model is made: nothing is wrong with it."""
    folder = _copy(made, tmp_path_factory.mktemp("calm"))
    for asset in [*(f"claim/{name}" for name in CLAIMS), *(f"model/{name}" for name in MODELS)]:
        reviews.add_review(folder, asset, scope="method", extra_fields=PERSON)
    _commit(folder, "Reviews of 0.9.2")
    return folder


def _wrong_numbers(folder: Path) -> None:
    _text(folder / "paper" / "main.tex", TEX.replace("79 bps", "61 bps").replace("4.26", "4.37"))


def _sentence_changed(folder: Path) -> None:
    """A word of a claim's sentence: the review of its text is of another sentence now, and no check fails."""
    path = folder / "chartbook.toml"
    _text(path, path.read_text(encoding="utf-8").replace("The band is [42 bps]", "The band is about [42 bps]"))


def _much_wrong(folder: Path) -> None:
    _wrong_numbers(folder)
    _sentence_changed(folder)


def _no_lockfile(folder: Path) -> None:
    _much_wrong(folder)
    (folder / "chartbook.lock").unlink()


def _no_reviews(folder: Path) -> None:
    shutil.rmtree(folder / "reviews")
    raw = tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))
    del raw["policy"]
    _toml(folder / "chartbook.toml", raw)


#: Each state: whether it starts from the project with its reviews of 0.9.2, and what is done to it
STATES = {
    "reviews of 0.8": (False, lambda folder: None),
    "much wrong": (False, _much_wrong),
    "no lockfile": (False, _no_lockfile),
    "one wrong number": (True, lambda folder: _text(folder / "paper" / "main.tex", TEX.replace("79 bps", "61 bps"))),
    "one review out of date": (True, _sentence_changed),
    "no reviews": (False, _no_reviews),
    "nothing wrong": (True, lambda folder: None),
}


@pytest.fixture
def project(request, made, reviewed_again, tmp_path) -> Path:
    again, change = STATES[request.param]
    folder = _fetched(Path(shutil.copytree(reviewed_again, tmp_path / "outlook"))) if again else _copy(made, tmp_path)
    change(folder)
    return folder


every_state = pytest.mark.parametrize("project", list(STATES), indirect=True)


# A cause is said once ------------------------------------------------------------------------------


def _sentences(printed: str) -> list[str]:
    """The lines of a report, and the sentences of each, that are long enough to say something."""
    found = []
    for line in printed.splitlines():
        line = line.strip()
        found += [part for part in {line, *re.split(r"(?<=\.) ", line)} if len(part) >= 60]
    return found


@every_state
@pytest.mark.parametrize("command", list(COMMANDS))
def test_nothing_is_said_twice(project, command):
    said = _sentences(_said(project, command))
    assert not sorted({one for one in said if said.count(one) > 1})


# The order: what explains many lines first, then the lines, then a section for each thing to do ------------------------


def test_much_wrong_is_said_in_the_order_it_is_done(made, tmp_path):
    folder = _copy(made, tmp_path)
    _much_wrong(folder)
    said = _said(folder, "audit")
    lines = said.splitlines()
    assert lines[0].startswith("Audit of acme/outlook: ") and "FAILED (4 claims, 1 table, 2 \\cbcheck citations)" in lines[0]
    sections = [line for line in lines[1:] if not line.startswith(" ")]
    assert sections == [
        "3 other assets have a review that is out of date:",  # the models, which no claim rests on: the last of the lines
        "2 values written in the text are not the stored ones:",
        "2 rules of the policy are not met:",
        "To see what is to review:",
    ], said
    # A wrong number is said as every command says it, by its file and line, with what to write: those that cite a claim
    # above and those that cite what is upstream are one list, and the line of the claim says how many are its own
    assert (
        "2 values written in the text are not the stored ones:\n"
        "  ✗ paper/main.tex:1: \\cbcheck{61 bps}{claim/slope#slope}: the text says '61 bps', the data says '79 bps'.\n"
        "  ✗ paper/main.tex:1: \\cbcheck{4.37\\%}{curve:claim/curve_at_end#ten_year}: the text says '4.37\\%', the data says '4.26\\%'.\n"
    ) in said
    (slope,) = [line for line in lines if line.startswith("  ✗ claim/slope ")]
    assert slope.endswith("1 value written is not the stored one; method reviewed by ann (approved)") and said.count("the text says") == 2
    # The line of the claim says which review, and why, where there is a reason of its own
    (band,) = [line for line in lines if line.startswith("  ✗ claim/band ")]
    assert band.endswith("; the review of its text is out of date: it says “about” too")


def test_no_lockfile_is_said_first_and_once(made, tmp_path):
    """Every claim that rests on a dependency, and every citation of one, failed for it: nine lines and a paragraph under each claim."""
    folder = _copy(made, tmp_path)
    _no_lockfile(folder)
    said = _said(folder, "audit")
    lines = said.splitlines()
    assert lines[1:4] == [
        "chartbook.lock does not exist, and chartbook.toml declares 1 dependency, so nothing is pinned.",
        "What rests on them or cites them is not checked. To pin them, and then commit chartbook.lock:",
        f"  chartbook lock inputs --project-dir {lines[3].partition(' --project-dir ')[2]}",
    ], said
    assert lines[4].startswith("  ✗ claim/band     nothing is pinned; ") and said.count("chartbook.lock does not exist") == 1
    assert "declares no claim" not in said and "lock inputs --update" not in said  # what follows from it is not said of each claim
    # Typed, the line pins the dependency, and the audit says no more of it
    _paste(folder, [line for line in _typed(said) if line.startswith("chartbook lock inputs")])
    assert "chartbook.lock" not in _said(folder, "audit")


# The small states -----------------------------------------------------------------------------------


@pytest.mark.parametrize("project", ["nothing wrong"], indirect=True)
def test_nothing_wrong_is_a_line_for_each_and_no_more(project):
    said = _said(project, "audit")
    lines = said.splitlines()
    assert lines[0].startswith("Audit of acme/outlook: ") and "OK (4 claims, 1 table, 2 \\cbcheck citations)" in lines[0]
    # a line for each, and a note under the one that rests on a claim whose owner names no source for it
    assert len(lines) == 7 and all(line.startswith(("  ✓ claim/", "  · table/fit", "      - upstream, with no `depends_on`: ")) for line in lines[1:]), said
    assert _said(project, "review ls") == "Nothing to review: 7 methods and 1 text hold.\n"
    assert _run(project, "run", "--check").exit_code == 0


@pytest.mark.parametrize("project", ["one wrong number"], indirect=True)
def test_one_wrong_number_is_one_line_more(project):
    said = _said(project, "audit")
    lines = said.splitlines()
    assert "FAILED" in lines[0] and len(lines) == 9, said
    assert "  ✗ claim/slope    1 value written is not the stored one; method reviewed by ann (approved)" in lines
    assert lines[-2:] == [
        "1 value written in the text is not the stored one:",
        "  ✗ paper/main.tex:1: \\cbcheck{61 bps}{claim/slope#slope}: the text says '61 bps', the data says '79 bps'.",
    ]


@pytest.mark.parametrize("project", ["one review out of date"], indirect=True)
def test_one_review_out_of_date_is_said_on_its_line(project):
    said = _said(project, "audit")
    (line,) = [line for line in said.splitlines() if "out of date" in line and line.startswith("  ")]
    assert line.startswith("  ! claim/band ") and line.endswith("the review of its text is out of date: it says “about” too")
    assert _typed(said) == ["chartbook review ls"] and "OK, 1 review out of date (" in said.splitlines()[0]
    listed = _said(project, "review ls")
    assert listed.startswith("acme/outlook: 1 to review\nText, to read again: 1\n  ! claim/band   since ann approved: it says “about” too\nHolding: 7 methods.\n"), listed
    assert _typed(listed) == ["chartbook review add"]


@pytest.mark.parametrize("project", ["no reviews"], indirect=True)
def test_a_project_with_no_review_and_no_policy_is_a_line_for_each(project):
    said = _said(project, "audit")
    lines = said.splitlines()
    assert "OK (4 claims, 1 table, 2 \\cbcheck citations)" in lines[0], said
    assert [line for line in lines[1:] if line.startswith("  ")] == [
        "  · claim/band     numbers match; not reviewed",
        "  · claim/growth   numbers match; not reviewed",
        "  · claim/ratio    numbers match; not reviewed",
        "  · claim/slope    numbers match; not reviewed",
        "      - upstream, with no `depends_on`: curve:claim/curve_at_end",
        "  · table/fit      numbers match; not reviewed",
    ]


# A line to type -------------------------------------------------------------------------------------


@every_state
@pytest.mark.parametrize("command", list(COMMANDS))
def test_a_line_to_type_is_alone_on_its_line(project, command):
    """Never inside a sentence, in backticks, where it cannot be pasted and a long one is broken by the terminal."""
    said = _said(project, command)
    assert "`chartbook review add" not in said, said
    for line in said.splitlines():
        if "chartbook review add " in line or line.lstrip().startswith("chartbook "):
            assert re.fullmatch(r"  chartbook \S.*", line) and "`" not in line, line


# The width ------------------------------------------------------------------------------------------


@every_state
@pytest.mark.parametrize("command", ["audit", "audit ASSET", "review ls"])
def test_at_a_terminal_no_line_is_wider_than_it(project, command, monkeypatch):
    """Prose is folded between words; a line to type is never broken, nor a word (a path, an ID) that is wider than the rest of its line."""
    monkeypatch.setattr(_say, "columns", lambda: 100)
    said = _said(project, command)
    wide = [line for line in said.splitlines() if len(line) > 100 and not line.startswith("  chartbook ") and len(line.split()) > 1 and "──" not in line]
    assert not wide, wide
    # and folded, it says what it says in one piece
    monkeypatch.setattr(_say, "columns", lambda: None)
    assert " ".join(said.split()) == " ".join(_said(project, command).split())


@every_state
@pytest.mark.parametrize("command", ["audit", "audit ASSET", "review ls"])
def test_in_a_file_no_line_is_a_paragraph(project, command):
    """Whole lines, for `grep` and a log: none is longer than a wrong number with what to write, but for a line to type."""
    said = _said(project, command)
    assert not [line for line in said.splitlines() if len(line) > 200 and not line.startswith("  chartbook ")], said
