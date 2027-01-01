"""After a build, `chartbook run` says in one line that reviews are out of date or a review rule is not met.

A run said `Built` and exited 0 beside a review that no longer held and a `[[policy.reviews]]` rule that
was not met: only `chartbook audit` and `chartbook run --check` said so. The run still exits 0, since a
run builds and the audit judges; it says how many, as the audit counts them, and the command to type.
"""

import json
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import audit
from chartbook.cli import main
from chartbook.missing import _quoted
from tests.test_claims_review_fixes import _init_git

RULE = {"reviews": [{"kinds": ["claim"], "scope": "method", "label": "how it is made"}]}


def _pipeline(base: Path, policy: bool = False) -> Path:
    """A pipeline with two claims, each with its numbers in a file of its own."""
    (base / "claims").mkdir(parents=True)
    (base / "README.md").write_text("# Paper\n", encoding="utf-8", newline="\n")
    manifest = {
        "project": {"id": "acme/paper"},
        "scripts": {"build": "echo built"},
        "claims": {
            name: {"name": name.title(), "body": f"It is [1.5](#{name}).", "data_path": f"./claims/{name}.toml"} for name in ("peak", "trough")
        },
        **({"policy": RULE} if policy else {}),
    }
    (base / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    for name in ("peak", "trough"):
        _numbers(base, name, 1.5)
    _init_git(base)
    return base


def _numbers(base: Path, name: str, value: float) -> None:
    (base / "claims" / f"{name}.toml").write_text(f"{name} = {value}\n", encoding="utf-8", newline="\n")
    manifest = base / "chartbook.toml"
    if manifest.is_file():  # the text says the number that the file has
        manifest.write_text(manifest.read_text(encoding="utf-8").replace(f"[1.5](#{name})", f"[{value}](#{name})"), encoding="utf-8", newline="\n")


def _typed(base: Path, *args: str):
    return CliRunner().invoke(main, [*args, "--project-dir", str(base)])


def _reviewed(base: Path) -> None:
    for name in ("peak", "trough"):
        added = _typed(base, "review", "add", f"claim/{name}", "--scope", "text", "--verdict", "approved", "--set", "reviewer=ann")
        assert added.exit_code == 0, added.output


def _lines(ran) -> list:
    return ran.output.splitlines()


def test_a_run_says_how_many_reviews_are_out_of_date_and_how_many_rules_are_not_met(tmp_path, monkeypatch):
    base = _pipeline(tmp_path / "paper", policy=True)
    monkeypatch.chdir(base)
    _reviewed(base)
    for name in ("peak", "trough"):
        _numbers(base, name, 2.5)
    ran = _typed(base, "run")
    assert ran.exit_code == 0, ran.output  # a run builds; the audit judges
    lines = _lines(ran)
    at = lines.index("2 reviews are out of date, and 1 review rule is not met. To see what is to review:")
    assert lines[at - 1] == "Built acme/paper." and lines[at + 1] == "  chartbook review ls"
    # ... and the audit, typed, says the same: it fails, of those two reviews and of that rule
    audited = _typed(base, "audit")
    assert audited.exit_code == 1
    assert audited.output.count("the review of its text is out of date") == 2 and "how it is made: claim/peak, claim/trough need a method review" in audited.output


def test_in_json_the_counts_are_named_fields_of_the_pipeline_that_was_built(tmp_path, monkeypatch):
    base = _pipeline(tmp_path / "paper", policy=True)
    monkeypatch.chdir(base)
    _reviewed(base)
    _numbers(base, "peak", 2.5)
    ran = _typed(base, "run", "--json")
    assert ran.exit_code == 0, ran.output
    document = json.loads(ran.output[ran.output.index('{\n  "schema"'):])
    step = document["result"]["ran"][0]
    assert (step["reviews_out_of_date_count"], step["review_rules_not_met_count"]) == (1, 1)


def test_one_of_the_two_is_said_alone(tmp_path, monkeypatch):
    base = _pipeline(tmp_path / "paper")
    monkeypatch.chdir(base)
    _reviewed(base)
    _numbers(base, "trough", 2.5)
    lines = _lines(_typed(base, "run"))
    assert "1 review is out of date. To see what is to review:" in lines and not any("rule" in line for line in lines)
    policy = _pipeline(tmp_path / "policy", policy=True)
    lines = _lines(_typed(policy, "run"))
    at = lines.index("1 review rule is not met. To see what is to review:")
    assert lines[at + 1] == f"  chartbook review ls --project-dir {_quoted(policy)}", "the command works from where the run was typed"


def test_what_is_gone_and_has_reviews_is_named_since_the_audit_fails_on_it(tmp_path, monkeypatch):
    """A claim was renamed. The run said that all was well, and the audit failed."""
    base = _pipeline(tmp_path / "paper")
    monkeypatch.chdir(base)
    _reviewed(base)
    manifest = base / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("[claims.peak]", "[claims.top]"), encoding="utf-8", newline="\n")
    lines = _lines(_typed(base, "run"))
    (said,) = [line for line in lines if "1 asset has reviews and is not there, which fails `chartbook audit`" in line]
    assert _typed(base, "audit").exit_code == 1
    step = json.loads((out := _typed(base, "run", "--json").output)[out.index('{\n  "schema"'):])["result"]["ran"][0]
    assert step["reviewed_and_gone_count"] == 1


def test_nothing_is_said_where_all_is_well(tmp_path, monkeypatch):
    base = _pipeline(tmp_path / "paper")
    monkeypatch.chdir(base)
    _reviewed(base)
    ran = _typed(base, "run")
    assert ran.exit_code == 0 and "review" not in ran.output and "chartbook audit" not in ran.output, ran.output
    step = json.loads((out := _typed(base, "run", "--json").output)[out.index('{\n  "schema"'):])["result"]["ran"][0]
    assert (step["reviews_out_of_date_count"], step["review_rules_not_met_count"]) == (0, 0)


def test_a_pipeline_with_no_review_and_no_policy_is_told_nothing_and_the_audit_is_not_asked(tmp_path, monkeypatch):
    base = _pipeline(tmp_path / "paper")
    monkeypatch.chdir(base)
    monkeypatch.setattr(audit, "audit_assets", lambda *args, **kwargs: pytest.fail("the audit was asked, of a pipeline with nothing to say"))
    ran = _typed(base, "run")
    assert ran.exit_code == 0 and "review" not in ran.output and "chartbook audit" not in ran.output, ran.output
    step = json.loads((out := _typed(base, "run", "--json").output)[out.index('{\n  "schema"'):])["result"]["ran"][0]
    assert step["reviews_out_of_date_count"] is None and step["review_rules_not_met_count"] is None


def test_the_count_is_the_audits_own(tmp_path, monkeypatch):
    """One rule: what the run says is what :func:`chartbook.audit.reviews_to_see` counts in the audit's report, and nothing counted another way."""
    base = _pipeline(tmp_path / "paper", policy=True)
    monkeypatch.chdir(base)
    monkeypatch.setattr(audit, "reviews_to_see", lambda report: (7, 3))
    assert "7 reviews are out of date, and 3 review rules are not met. To see what is to review:" in _lines(_typed(base, "run"))
    monkeypatch.undo()
    monkeypatch.chdir(base)
    _reviewed(base)
    _numbers(base, "peak", 2.5)
    report = audit.audit_assets(base)
    assert audit.reviews_to_see(report) == (1, 1)
    # The first line of an audit that passes counts the reviews the same way
    assert audit._out_of_date(report) == 1


def test_a_build_that_fails_says_nothing_of_reviews(tmp_path, monkeypatch):
    base = _pipeline(tmp_path / "paper", policy=True)
    monkeypatch.chdir(base)
    manifest = base / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("echo built", "exit 3"), encoding="utf-8", newline="\n")
    ran = _typed(base, "run")
    assert ran.exit_code == 3 and "review rule" not in ran.output and "chartbook audit" not in ran.output, ran.output


def test_reviews_that_cannot_be_read_are_said_and_the_run_still_exits_0(tmp_path, monkeypatch):
    """A review file with a merge's marks in it leaves no review counted: silence there would read as "all is well"."""
    base = _pipeline(tmp_path / "paper", policy=True)
    monkeypatch.chdir(base)
    _reviewed(base)
    one = next((base / "reviews").rglob("*.toml"))
    one.write_text("<<<<<<< HEAD\n" + one.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    ran = _typed(base, "run")
    assert ran.exit_code == 0, ran.output
    lines = _lines(ran)
    at = next(n for n, line in enumerate(lines) if line.startswith("The reviews could not be read: "))
    assert one.name in lines[at] and "conflict marks" in lines[at], "the file and the cause, here: the audit would say no more"
    assert lines[at - 1] == "Built acme/paper." and lines[at + 1:at + 3] == ["To check them again:", "  chartbook audit"]
    assert "review rule" not in ran.output, "no rule is said to be unmet for reviews that nobody could read"
    step = json.loads((out := _typed(base, "run", "--json").output)[out.index('{\n  "schema"'):])["result"]["ran"][0]
    assert step["reviews_out_of_date_count"] is None and step["review_rules_not_met_count"] is None and one.name in step["reviews_problem"]
    audited = _typed(base, "audit")
    assert audited.exit_code == 1 and one.name in audited.output


def test_an_audit_that_cannot_be_made_is_said_too(tmp_path, monkeypatch):
    base = _pipeline(tmp_path / "paper", policy=True)
    monkeypatch.chdir(base)

    def refuses(*args, **kwargs):
        raise OSError("the disk said no")

    monkeypatch.setattr(audit, "audit_assets", refuses)
    ran = _typed(base, "run")
    assert ran.exit_code == 0 and "The reviews could not be checked: the disk said no" in ran.output, ran.output
