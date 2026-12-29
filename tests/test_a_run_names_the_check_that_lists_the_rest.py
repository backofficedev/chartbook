"""A run that shows five problems of many names the command that lists them all.

After a data refresh, 23 numbers in an outlook's prose were wrong. `chartbook run` showed five and ended
"and 18 more", with no word of where the 18 were.
"""

from pathlib import Path

import tomli_w

from chartbook import run
from chartbook.missing import _quoted
from chartbook.utils import and_also
from tests.test_claims_review_fixes import _init_git


def _outlook(base: Path, wrong: int) -> Path:
    """A pipeline whose one claim writes *wrong* numbers that its data does not hold."""
    base.mkdir(parents=True)
    (base / "README.md").write_text("# Outlook\n", encoding="utf-8", newline="\n")
    manifest = {
        "project": {"id": "acme/outlook"},
        "scripts": {"build": "echo built"},
        "claims": {
            "n": {
                "name": "N",
                "body": " ".join(f"[{number}](#k{number})" for number in range(wrong)),
                "data": {f"k{number}": {"value": 100 + number} for number in range(wrong)},
            }
        },
    }
    (base / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    _init_git(base)
    return base


def test_more_problems_than_are_shown_end_with_the_command_that_lists_them(tmp_path, monkeypatch):
    base = _outlook(tmp_path / "outlook", wrong=7)
    monkeypatch.chdir(base)
    report = run.run(base, echo=lambda line: None)
    assert report.exit_code == 1
    lines = report.reason.split("\n")
    assert lines[0] == "post-build check failed:"
    assert len(lines) == 1 + 5 + 2 and all("Value mismatch" in line for line in lines[1:6])
    assert all(line.endswith(".") for line in lines[1:6])
    assert lines[6:] == ["  and 2 more. To see them all:", "  chartbook run --check"]


def test_the_command_works_from_the_folder_it_is_read_in(tmp_path, monkeypatch):
    base = _outlook(tmp_path / "outlook", wrong=6)
    monkeypatch.chdir(tmp_path)
    report = run.run(base, echo=lambda line: None)
    assert report.reason.split("\n")[-1] == f"  chartbook run --check --project-dir {_quoted(base)}"


def test_five_problems_or_fewer_are_all_shown_and_name_no_command(tmp_path, monkeypatch):
    base = _outlook(tmp_path / "outlook", wrong=5)
    monkeypatch.chdir(base)
    report = run.run(base, echo=lambda line: None)
    lines = report.reason.split("\n")
    assert len(lines) == 1 + 5 and "chartbook run --check" not in report.reason and "more" not in report.reason
    assert all(line.endswith(".") for line in lines[1:]), "each is a sentence, the last one too"


def test_what_is_said_after_the_reason_leaves_the_command_alone_on_its_line(tmp_path, monkeypatch):
    base = _outlook(tmp_path / "outlook", wrong=7)
    monkeypatch.chdir(base)
    report = run.run(base, echo=lambda line: None)
    said = and_also(f"acme/outlook: {report.reason}", "Nothing after it was run").split("\n")
    assert said[-2:] == ["  chartbook run --check", "Nothing after it was run."]
