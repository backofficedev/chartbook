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
from tests.fixtures import as_printed

PERSON = {"reviewer": "ann", "reviewer_type": "human", "verdict": "approved"}
RULE = {"label": "A person approved how the claim is defined", "kinds": ["claim"], "scope": "definition", "min_count": 1, "match": {"reviewer_type": "human"}}
#: Each claim cites a number that the check holds to its stored value: what 0.9.0 leaves out of a definition's hash
CLAIMS = {
    "slope": ("The curve slopes up by [79 bps](#slope).", {"slope": {"value": 79.0, "unit": "bps"}}),
    "band": ("The band is [42 bps](#width) wide.", {"width": {"value": 42.0, "unit": "bps"}, "draws": 5000}),
    "growth": ("Errors grow by [1.8 bps](#step) a month.", {"step": {"value": 1.8, "unit": "bps"}}),
    "ratio": ("The ratio of the two errors is [0.81](#ratio).", {"ratio": 0.81}),
}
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
    """A project that pins another, with four claims, a table and a model, reviewed with ChartBook 0.8 and not since."""
    root = tmp_path_factory.mktemp("reads_well")
    up = root / "curve"
    _toml(up / "claims" / "curve_at_end.toml", {"ten_year": {"value": 4.26, "unit": "pct"}})
    _text(up / "README.md", "# Curve\n")
    _toml(up / "chartbook.toml", {
        "project": {"id": "acme/curve", "name": "Curve", "description": "The yield curve.", "readme": "README.md"},
        "claims": {"curve_at_end": {"name": "The curve at the end of the year", "body": "The 10-year yield was [4.26%](#ten_year).", "data_path": "./claims/curve_at_end.toml"}},
    })
    _commit(up, "The curve")
    reviews.add_review(up, "claim/curve_at_end", scope="definition", extra_fields=PERSON)
    _commit(up, "Its review")

    folder = root / "outlook"
    for name, (_, data) in CLAIMS.items():
        _toml(folder / "claims" / f"{name}.toml", data)
    _text(folder / "README.md", "# Outlook\n")
    _text(folder / ".gitignore", "_output/\n")
    _text(folder / "tables" / "fit.csv", "model,rmse\nar1,23.8\n")
    _text(folder / "paper" / "main.tex", TEX)
    (folder / "_output").mkdir()
    (folder / "_output" / "net.bin").write_bytes(b"weights")
    _text(folder / "_output" / "net.json", '{"rmse": 0.214, "n": 5120}\n')
    _toml(folder / "chartbook.toml", {
        "project": {"id": "acme/outlook", "name": "Outlook", "description": "A small paper.", "readme": "README.md", "tex_files": ["paper/main.tex"], "lock_outputs": False},
        "dependencies": {"curve": {"git": str(up), "mode": "results"}},
        "claims": {
            name: {"name": name.title(), "body": body, "data_path": f"./claims/{name}.toml", **({"depends_on": ["curve:claim/curve_at_end"]} if name == "slope" else {})}
            for name, (body, _) in CLAIMS.items()
        },
        "tables": {"fit": {"name": "Fit", "path": "./tables/fit.csv", "key_cols": ["model"], "units": {"rmse": "bps"}, "depends_on": ["model/net"]}},
        "models": {"net": {"name": "Net", "path": "./_output/net.bin", "metrics_path": "./_output/net.json", "docs": "A small net."}},
        "policy": {"reviews": [RULE], "dependencies": {"reviews": "adopt"}},
    })
    _commit(folder, "The paper")
    assert not lock.pin(folder).problems

    # The reviews 0.8 wrote: a definition's by the hash of its text with the numbers as typed, a model's with no record of its scores
    manifest = load_manifest(folder)
    for name in CLAIMS:
        typed = hashing.spec_hash_as_typed("claim", manifest["claims"][name], folder)
        _toml(folder / "reviews" / f"{name}.toml", {"review": [
            {"asset": f"claim/{name}", "target_hash": typed, "scope": "definition", **PERSON, "reviewed_at": "2026-12-14T05:34:17Z"},
        ]})
    reviews.add_review(folder, "claim/band", scope="value", extra_fields=PERSON)
    reviews.add_review(folder, "model/net", scope="value", extra_fields=PERSON)
    held = tomli.loads((folder / "reviews" / "net.toml").read_text(encoding="utf-8"))["review"]
    _toml(folder / "reviews" / "net.toml", {"review": [{k: v for k, v in r.items() if k not in ("scores_hash", "scores")} for r in held]})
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
def recorded_again(made, tmp_path_factory) -> Path:
    """The project after each line its audit printed was typed: nothing is wrong with it."""
    folder = _copy(made, tmp_path_factory.mktemp("calm"))
    lines = _typed(_said(folder, "audit"))
    assert len(lines) == 5 and all(line.startswith("chartbook review add ") for line in lines), lines
    _paste(folder, lines)
    _commit(folder, "Reviews, recorded again")
    return folder


def _wrong_numbers(folder: Path) -> None:
    _text(folder / "paper" / "main.tex", TEX.replace("79 bps", "61 bps").replace("4.26", "4.37"))


def _numbers_changed(folder: Path) -> None:
    """A number of a claim that its sentence does not cite: the review of its numbers is of others now, and no check fails."""
    _toml(folder / "claims" / "band.toml", {**CLAIMS["band"][1], "draws": 6000})


def _much_wrong(folder: Path) -> None:
    _wrong_numbers(folder)
    _numbers_changed(folder)


def _no_lockfile(folder: Path) -> None:
    _much_wrong(folder)
    (folder / "chartbook.lock").unlink()


def _no_reviews(folder: Path) -> None:
    shutil.rmtree(folder / "reviews")
    raw = tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))
    del raw["policy"]
    _toml(folder / "chartbook.toml", raw)


#: Each state: whether it starts from the project with its reviews recorded again, and what is done to it
STATES = {
    "reviews of 0.8": (False, lambda folder: None),
    "much wrong": (False, _much_wrong),
    "no lockfile": (False, _no_lockfile),
    "one wrong number": (True, lambda folder: _text(folder / "paper" / "main.tex", TEX.replace("79 bps", "61 bps"))),
    "one review out of date": (True, _numbers_changed),
    "no reviews": (False, _no_reviews),
    "nothing wrong": (True, lambda folder: None),
}


@pytest.fixture
def project(request, made, recorded_again, tmp_path) -> Path:
    again, change = STATES[request.param]
    folder = _fetched(Path(shutil.copytree(recorded_again, tmp_path / "outlook"))) if again else _copy(made, tmp_path)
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


def test_reviews_of_0_8_are_one_cause_and_five_lines(made, tmp_path):
    """Both causes of 0.9.0, a definition hashed otherwise and a model with no record of its scores, are one section."""
    folder = _copy(made, tmp_path)
    cause = (
        "5 reviews were recorded before 0.9.0, which leaves the checked numbers out of a definition's hash and keeps a model's scores with a review of it.\n"
        "No file they reviewed has changed. To record them again (a model's, if its scores are the ones reviewed):\n"
        + as_printed("  chartbook review add claim/band --scope definition --verdict approved --set reviewer=ann --set reviewer_type=human --project-dir ")
    )
    for command in ("audit", "review ls"):
        said = _said(folder, command)
        assert said.count(cause) == 1 and said.count("recorded before") == 1, said
        assert len(_typed(said)) == 5
        # A line of an asset says that its review is out of date, in a few words, and not why
        assert "  ! claim/slope" in said or "  ✗ claim/slope" in said
        assert not [line for line in said.splitlines() if "claim/slope  " in line and "0.9.0" in line]
    # What the policy asks is met by those reviews: counted, with the rule once, and not a finding for each claim
    said = _said(folder, "audit")
    assert said.rstrip().endswith(
        "4 findings of the policy, which those reviews meet once they are recorded again:\n"
        "  ✗ A person approved how the claim is defined: requires >= 1 current definition review matching reviewer_type='human' (4 claims)"
    )
    assert "found 0" not in said and "see below" not in said


def test_a_dependencys_claim_reviewed_here_with_0_8_has_one_line_to_type(made, tmp_path):
    """The policy's finding gave a second line for the same review, without the reviewer's fields that the rule asks for."""
    folder = _copy(made, tmp_path)
    raw = tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))
    del raw["policy"]["dependencies"]  # what is read is reviewed here
    _toml(folder / "chartbook.toml", raw)
    up = made / "curve"
    typed = hashing.spec_hash_as_typed("claim", load_manifest(up)["claims"]["curve_at_end"], up)
    _toml(folder / "reviews" / "curve_at_end.toml", {"review": [
        {"asset": "curve:claim/curve_at_end", "target_hash": typed, "scope": "definition", **PERSON, "reviewed_at": "2026-12-14T05:34:17Z"},
    ]})
    said = _said(folder, "audit")
    lines = _typed(said)
    assert len(lines) == len(set(lines)) == 6 and "To review it here" not in said, said
    assert "\n5 findings of the policy, which those reviews meet once they are recorded again:\n" in said, said
    _paste(folder, lines)
    assert _run(folder, "audit").exit_code == 0


def test_run_check_says_a_rule_once_for_the_claims_it_fails_alike(made, tmp_path):
    folder = _copy(made, tmp_path)
    said = _said(folder, "run --check")
    line = (
        "[A person approved how the claim is defined] acme/outlook: each of 4 assets (claim/band, claim/growth, claim/ratio, claim/slope): "
        "requires >= 1 current definition review matching reviewer_type='human', found 0. The review by ann (approved) was recorded before 0.9.0: see below.\n"
        "4 reviews were recorded before 0.9.0, which leaves the checked numbers out of a definition's hash.\n"
        "Nothing they reviewed has changed. To record them again:\n"
        "  chartbook review add claim/band --scope definition "
    )
    assert said.count(line) == 1 and said.count("found 0") == 1, said
    assert "\n4 problems in " in said  # a problem for each claim, as it counts them
    # --json has each, whole: the sentence with the line in it
    problems = _answer(folder, "run", "--check")["problems"]
    assert sorted(one["field"] for one in problems) == [f"acme/outlook:claim/{name}" for name in sorted(CLAIMS)]
    for one in problems:
        name = one["field"].rpartition("/")[2]
        assert one["message"] == (
            "requires >= 1 current definition review matching reviewer_type='human', found 0. The review by ann (approved) is out of date: "
            "it was recorded before ChartBook 0.9.0, which leaves the checked numbers out of a definition's hash. Nothing it reviewed has changed: "
            + as_printed(f"record it again, `chartbook review add claim/{name} --scope definition --verdict approved --set reviewer=ann --set reviewer_type=human`.")
        )


def test_the_answers_for_a_program_have_each_finding_whole(made, tmp_path):
    """What a person reads is shorter; `--json` is as it was, with the reason and the line in one field."""
    folder = _copy(made, tmp_path)
    why = (
        "it was recorded before ChartBook 0.9.0, which leaves the checked numbers out of a definition's hash. Nothing it reviewed has changed: "
        + as_printed("record it again, `chartbook review add claim/band --scope definition --verdict approved --set reviewer=ann --set reviewer_type=human`.")
    )
    audited = _answer(folder, "audit")
    (band,) = [one for one in audited["assets"] if one["id"] == "acme/outlook:claim/band"]
    assert [r["why"] for r in band["own_reviews"]["stale_definition"]] == [why]
    assert len(audited["violations"]) == 4 and all("record it again, `chartbook review add claim/" in one["message"] for one in audited["violations"])
    (listed,) = [one for one in _answer(folder, "review", "ls")["assets"] if one["id"] == "acme/outlook:claim/band"]
    assert [r["why"] for r in listed["stale_definition"]] == [why]


# The order: what explains many lines first, then the lines, then a section for each thing to do ------------------------


def test_much_wrong_is_said_in_the_order_it_is_done(made, tmp_path):
    folder = _copy(made, tmp_path)
    _much_wrong(folder)
    said = _said(folder, "audit")
    lines = said.splitlines()
    assert lines[0].startswith("Audit of acme/outlook: ") and "FAILED (4 claims, 1 table, 2 \\cbcheck citations)" in lines[0]
    sections = [line for line in lines[1:] if not line.startswith(" ")]
    assert sections == [
        "1 other asset has a review that is out of date:",  # the model, which no claim rests on: the last of the lines
        "2 values written in the text are not the stored ones:",
        "1 review is out of date because what it reviewed changed. Someone has to look at it again:",
        "5 reviews were recorded before 0.9.0, which leaves the checked numbers out of a definition's hash and keeps a model's scores with a review of it.",
        "No file they reviewed has changed. To record them again (a model's, if its scores are the ones reviewed):",
        "4 findings of the policy, which those reviews meet once they are recorded again:",
    ], said
    # A wrong number is said as every command says it, by its file and line, with what to write: those that cite a claim
    # above and those that cite what is upstream are one list, and the line of the claim says how many are its own
    assert (
        "2 values written in the text are not the stored ones:\n"
        "  ✗ paper/main.tex:1: \\cbcheck{61 bps}{claim/slope#slope}: Value mismatch: prose wrote '61 bps', expected 79 bps.\n"
        "  ✗ paper/main.tex:1: \\cbcheck{4.37\\%}{curve:claim/curve_at_end#ten_year}: Value mismatch: prose wrote '4.37\\%', expected 4.26 pct.\n"
    ) in said
    (slope,) = [line for line in lines if line.startswith("  ✗ claim/slope ")]
    assert slope.endswith("1 value written is not the stored one; the review of its definition is out of date") and said.count("Value mismatch") == 2
    assert "\n  claim/band (its numbers)\n" in said
    # The line of the claim says which review, and why, where there is a reason of its own
    (band,) = [line for line in lines if line.startswith("  ✗ claim/band ")]
    assert band.endswith("numbers match; the review of its numbers is out of date: they changed since: draws was 5000 and is 6000; the review of its definition is out of date")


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
    listed = _said(project, "review ls").splitlines()
    assert listed[0] == "Reviews of acme/outlook: 6 assets, 1 not reviewed" and len(listed) == 7
    assert _run(project, "run", "--check").exit_code == 0


@pytest.mark.parametrize("project", ["one wrong number"], indirect=True)
def test_one_wrong_number_is_one_line_more(project):
    said = _said(project, "audit")
    lines = said.splitlines()
    assert "FAILED" in lines[0] and len(lines) == 9, said
    assert "  ✗ claim/slope    1 value written is not the stored one; definition reviewed by ann (approved)" in lines
    assert lines[-2:] == [
        "1 value written in the text is not the stored one:",
        "  ✗ paper/main.tex:1: \\cbcheck{61 bps}{claim/slope#slope}: Value mismatch: prose wrote '61 bps', expected 79 bps.",
    ]


@pytest.mark.parametrize("project", ["one review out of date"], indirect=True)
def test_one_review_out_of_date_is_said_on_its_line(project):
    for command in ("audit", "review ls"):
        said = _said(project, command)
        (line,) = [line for line in said.splitlines() if "out of date" in line and line.startswith("  ")]
        assert line.startswith("  ! claim/band ") and line.endswith("the review of its numbers is out of date: they changed since: draws was 5000 and is 6000")
        assert not _typed(said) and "Someone has to look" not in said  # nothing to tell it apart from: the line has said it
    assert "OK, 1 review out of date (" in _said(project, "audit").splitlines()[0]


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


def test_the_lines_record_each_review_again_when_pasted(made, recorded_again):
    """`recorded_again` typed the five lines the audit printed: every review holds, and every command says so."""
    folder = _fetched(recorded_again)
    assert _run(folder, "audit").exit_code == 0 and _run(folder, "run", "--check").exit_code == 0
    for command in COMMANDS:
        said = _said(folder, command)
        assert "out of date" not in said and "recorded before" not in said and not [line for line in _typed(said) if "review add" in line], said


def test_each_command_lists_the_same_lines_under_the_same_words(made, tmp_path):
    folder = _copy(made, tmp_path)
    audit, listed, checked, one = (_said(folder, command) for command in ("audit", "review ls", "run --check", "audit ASSET"))

    def block(said: str) -> str:
        """From the cause to the last line to type, without the count it starts with."""
        lines = said.splitlines()
        start = next(i for i, line in enumerate(lines) if "recorded before 0.9.0, which" in line)
        end = max(i for i, line in enumerate(lines) if line.startswith("  chartbook review add "))
        return "\n".join(lines[start:end + 1])

    assert block(audit) == block(listed)
    # `run --check` lists those its policy names, and the audit of one asset its own: the same lines, under the same sentences
    again = [line for line in _typed(audit) if "review add" in line]
    assert [line for line in _typed(checked) if "review add" in line] == [line for line in again if "--scope definition" in line]
    assert [line for line in _typed(one) if "review add" in line] == [line for line in again if "claim/band" in line]
    for said, many in ((checked, "4 reviews were"), (one, "1 review was")):
        assert f"\n{many} recorded before 0.9.0, which leaves the checked numbers out of a definition's hash.\n" in said
        assert f"\nNothing {'it' if many[0] == '1' else 'they'} reviewed has changed. To record {'it' if many[0] == '1' else 'them'} again:\n  chartbook review add " in said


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


# The parts of a reason ------------------------------------------------------------------------------


RECORD = {"content_hash": "sha256:" + "c" * 64, "spec_hash": "sha256:" + "d" * 64, "files": [{"path": "definition.json", "content_hash": "sha256:" + "a" * 64}]}


@pytest.mark.parametrize("fields", [
    {"reviewer": "ann", "verdict": "approved"},
    {"reviewer": "Ann Lee", "verdict": "needs work", "notes": "Read it. `twice`. Its numbers hold."},
    {"reviewer": "ann"},  # no verdict: the line has none, and a sentence says to add one
    {"reviewer": "ann", "verdict": "approved", "score": 95, "tags": ["method", "units"], "blind": True},
    {"reviewer": "ann", "verdict": "fine`. It gave no verdict"},
])
@pytest.mark.parametrize("adopted", [False, True])
def test_the_line_is_read_back_out_of_the_reason_as_it_was_put_in(fields, adopted):
    """A report lists the lines, so it takes each out of the sentence the review's record has: the same characters, whatever the review said."""
    why = reviews.hashed_before_0_9("definition", "sha256:" + "a" * 64, None, RECORD, "claim/peak", "acme/rates", adopted=adopted, fields=fields)
    old = reviews.recorded_before({"why": why})
    assert old is not None and (old.version, old.why, old.owner) == ("0.9.0", "hashed", "acme/rates" if adopted else None)
    assert old.typed.startswith("chartbook review add claim/peak --scope definition") and f"`{old.typed}`" in why
    # (a verdict that no one spelling makes text in every shell of Windows is left to be copied by hand there)
    assert ("--verdict" in old.typed) is ("verdict" in fields and not old.more.startswith("Its verdict"))
    assert old.more.startswith("It gave no verdict, and a review now says what was found") is ("verdict" not in fields)
    assert why.endswith(old.more)
    if os.name == "nt":
        return  # a field with a quote or a backtick is left to be copied there, and the line is quoted otherwise
    # the line is whole: typed, it says each field again as the review has it
    assert old.typed.count("`") == sum(str(value).count("`") for value in fields.values())
    said = shlex.split(old.typed)
    assert [word for word in said if word.startswith(("reviewer=", "notes="))] == [f"{key}={fields[key]}" for key in ("reviewer", "notes") if key in fields]
    assert ("--verdict" not in said) or said[said.index("--verdict") + 1] == fields["verdict"]
    # and a review that is out of date for another reason has no such line
    assert reviews.recorded_before({"why": "it changed since"}) is None and reviews.recorded_before({}) is None
