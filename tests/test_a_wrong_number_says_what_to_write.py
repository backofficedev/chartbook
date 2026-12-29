"""A number that is not the stored one is said one way by every command, in the order of the file, with what to write in its place.

After a refresh moves the data, a paper has dozens of stale numbers at once.
``chartbook run --check``, ``chartbook claims check-tex`` and ``chartbook audit``
each name them: here they do it in the same words, ``file:line: ...``, lines
counted as numbers, and in JSON with the same fields, of which ``cited`` and
``expected`` are enough for a program to bring the text up to date: putting
one for the other at each ``file``, ``line`` and ``position`` leaves the check
passing. ChartBook itself changes no text.
"""

from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import units
from chartbook.cli import main
from chartbook.units import check_prose_match
from tests.test_a_number_as_it_is_written import WRITTEN

MANIFEST = """\
[project]
id = "acme/p"
name = "P"
tex_files = ["paper.tex"]

[notes.outlook]
name = "Outlook"
path = "notes/outlook.md"

[claims.curve]
name = "Curve"
body = "On [December 31, 2025](#as_of) the ten-year was [4.26%](#ten_year) and the two-year [4.26%](#two_year): [79 bps](#slope)."

[claims.curve.data]
as_of = 2026-03-31
ten_year = { value = 4.3663, unit = "pct" }
two_year = { value = 4.2649, unit = "pct" }
slope = { value = 0.6073, unit = "pp" }
count = 14213
"""

#: The note, by line: lines 3, 20 and 100 each have a number that is not the stored one
NOTE = {
    1: "# Outlook",
    3: "The ten-year stood at [4.26%](cb:claim/curve#ten_year) and the two-year at [4.26%](cb:claim/curve#two_year).",
    20: "The slope was [0.79 pp](cb:claim/curve#slope), in [Dec 2025](cb:claim/curve#as_of).",
    100: "Over [13,900](cb:claim/curve#count) days.",
}
PAPER = {
    1: "\\documentclass{article}\\begin{document}",
    2: "The yield was \\cbcheck{4.26\\%}{claim/curve\\#ten_year} on \\cbcheck{December~31, 2025}{claim/curve\\#as_of}.",
    12: "A slope of \\cbcheck{\\textbf{79} basis points}{claim/curve\\#slope} over \\cbcheck{13{,}900}{claim/curve\\#count} days.",
    13: "\\end{document}",
}
#: Each text as it is once every number is the stored one, in the form it was written in
RIGHT = {
    "chartbook.toml": MANIFEST.replace("December 31, 2025", "March 31, 2026").replace("[4.26%](#ten_year)", "[4.37%](#ten_year)").replace("79 bps", "61 bps"),
    "notes/outlook.md": {
        3: "The ten-year stood at [4.37%](cb:claim/curve#ten_year) and the two-year at [4.26%](cb:claim/curve#two_year).",
        20: "The slope was [0.61 pp](cb:claim/curve#slope), in [Mar 2026](cb:claim/curve#as_of).",
        100: "Over [14,213](cb:claim/curve#count) days.",
    },
    "paper.tex": {
        2: "The yield was \\cbcheck{4.37\\%}{claim/curve\\#ten_year} on \\cbcheck{March~31, 2026}{claim/curve\\#as_of}.",
        12: "A slope of \\cbcheck{\\textbf{61} basis points}{claim/curve\\#slope} over \\cbcheck{14{,}213}{claim/curve\\#count} days.",
    },
}
FIELDS = ("file", "line", "position", "ref", "cited", "expected", "fault", "stored_value", "stored_unit")


def _text(lines: dict[int, str]) -> str:
    return "".join(lines.get(number, "") + "\n" for number in range(1, max(lines) + 1))


@pytest.fixture()
def project(tmp_path, monkeypatch):
    base = tmp_path.resolve() / "p"
    (base / "notes").mkdir(parents=True)
    (base / "chartbook.toml").write_text(MANIFEST, encoding="utf-8", newline="\n")
    (base / "notes" / "outlook.md").write_text(_text(NOTE), encoding="utf-8", newline="\n")
    (base / "paper.tex").write_text(_text(PAPER), encoding="utf-8", newline="\n")
    (base / "README.md").write_text("# P\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(base)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    return base


def _said(*words) -> str:
    return CliRunner().invoke(main, list(words)).output


def _answer(*words) -> dict:
    said = CliRunner().invoke(main, [*words, "--json"])
    return json.loads(said.stdout)["result"]


def _problems(output: str) -> list[str]:
    """Each line of what a command printed that names a place in a file, from the file on."""
    found = (re.search(r"(?:chartbook\.toml|notes/outlook\.md|paper\.tex):\d+: .*", line) for line in output.splitlines())
    return [one.group(0) for one in found if one]


def test_the_problems_stand_in_the_order_of_the_file(project):
    """Line 3 before line 20 before line 100, and on a line from left to right: sorted as text, 100 came first."""
    listed = _problems(_said("run", "--check"))
    places = [(one.split(":")[0], int(one.split(":")[1])) for one in listed]
    assert places == sorted(places) and len(set(places)) == 6, listed
    assert [place for name, place in places if name == "notes/outlook.md"] == [3, 20, 20, 100]
    in_the_paper = [one for one in listed if one.startswith("paper.tex:")]
    assert ["ten_year" in in_the_paper[0], "as_of" in in_the_paper[1], "slope" in in_the_paper[2], "count" in in_the_paper[3]] == [True] * 4, in_the_paper


def test_every_command_says_a_problem_in_the_same_words(project):
    checked = _problems(_said("run", "--check"))
    assert len(checked) == 11, checked
    in_the_paper = [one for one in checked if one.startswith("paper.tex:")]
    assert _problems(_said("claims", "check-tex")) == in_the_paper
    audited = _problems(_said("audit"))
    assert sorted(audited) == sorted(checked), audited
    # What it is: the place an editor opens, the citation as written, what is wrong
    assert "paper.tex:2: \\cbcheck{4.26\\%}{claim/curve#ten_year}: Value mismatch: prose wrote '4.26\\%', expected 4.37 pct (exact 4.3663 pct)." in checked
    assert "notes/outlook.md:20: [0.79 pp](cb:claim/curve#slope): Value mismatch: prose wrote '0.79 pp', expected 0.61 pp (exact 0.6073 pp)." in checked
    assert any(one.startswith("chartbook.toml:12: [claims.curve] body: [December 31, 2025](#as_of): Date mismatch") for one in checked), checked


def _numbers(found: list[dict]) -> list[tuple]:
    return [tuple(one[key] for key in FIELDS) for one in found]


def test_json_gives_each_number_the_same_fields_in_every_command(project):
    checked = [one for one in _answer("run", "--check")["problems"] if one["fault"]]
    assert len(checked) == 11 and all(set(FIELDS) <= set(one) for one in checked)
    cited = [one for one in _answer("claims", "check-tex")["citations"] if not one["passed"]]
    assert _numbers(cited) == _numbers([one for one in checked if one["file"].endswith("paper.tex")])
    assert sorted(_numbers(_answer("audit")["numbers"]), key=repr) == sorted(_numbers(checked), key=repr)
    one = next(one for one in checked if one["file"].endswith("outlook.md") and one["line"] == 20 and one["cited"] == "0.79 pp")
    assert (one["position"], one["expected"], one["fault"], one["stored_value"], one["stored_unit"]) == (16, "0.61 pp", "value", 0.6073, "pp")
    assert one["ref"] == "acme/p:claim/curve#slope" and "0.79 pp" in one["message"]


def _put_expected_for_cited(problems: list[dict]) -> None:
    """What a program does with the answer: at each file, line and position, ``expected`` for ``cited``. From the right, so each place holds."""
    for one in sorted(problems, key=lambda one: (one["file"], one["line"], -one["position"])):
        path = Path(one["file"])
        lines = path.read_text(encoding="utf-8").split("\n")
        text, at = lines[one["line"] - 1], one["position"] - 1
        assert text[at:at + len(one["cited"])] == one["cited"], (one, text)
        lines[one["line"] - 1] = text[:at] + one["expected"] + text[at + len(one["cited"]):]
        path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def test_expected_put_for_cited_leaves_the_check_passing(project):
    """Among them a line with the same characters twice, of which one is right: the position says which to change."""
    assert CliRunner().invoke(main, ["run", "--check"]).exit_code == 1
    _put_expected_for_cited(_answer("run", "--check")["problems"])
    after = CliRunner().invoke(main, ["run", "--check"])
    assert after.exit_code == 0, after.output
    assert (project / "chartbook.toml").read_text(encoding="utf-8") == RIGHT["chartbook.toml"]
    assert (project / "notes" / "outlook.md").read_text(encoding="utf-8") == _text({**NOTE, **RIGHT["notes/outlook.md"]})
    assert (project / "paper.tex").read_text(encoding="utf-8") == _text({**PAPER, **RIGHT["paper.tex"]})


def test_the_check_changes_no_text_itself(project):
    before = {path: path.read_bytes() for path in (project / "chartbook.toml", project / "notes" / "outlook.md", project / "paper.tex")}
    for words in (("run", "--check"), ("run", "--check", "--json"), ("claims", "check-tex", "--json"), ("audit", "--json")):
        CliRunner().invoke(main, list(words))
    assert {path: path.read_bytes() for path in before} == before


@pytest.mark.parametrize(
    ("stored", "unit", "written", "said"),
    [
        # the exact value, where it says more than the expected one; the stored one, where its unit is another
        (4.37, "pct", "4.26%", "Value mismatch: prose wrote '4.26%', expected 4.37 pct."),
        (4.3663, "pct", "4.26%", "Value mismatch: prose wrote '4.26%', expected 4.37 pct (exact 4.3663 pct)."),
        (0.6073, "pp", "79 bps", "Value mismatch: prose wrote '79 bps', expected 61 bps (exact 60.73 bps, stored 0.6073 pp)."),
        (60, "bps", "0.79 pp", "Value mismatch: prose wrote '0.79 pp', expected 0.60 pp (stored 60 bps)."),
        (14213, None, "13,900", "Value mismatch: prose wrote '13,900', expected 14213."),
    ],
)
def test_a_message_says_each_number_once(stored, unit, written, said):
    """It said ``expected 4.37 pct (exact 4.37 pct, stored 4.37 pct)``: one number, three times."""
    assert check_prose_match(stored, written, stored_unit=unit).message == said


WRONG = [(label, value, unit) for label, value, unit, kind in WRITTEN if kind == "wrong"]


@pytest.mark.parametrize(("label", "value", "unit"), WRONG, ids=[f"{label} for {value} {unit or ''}".strip() for label, value, unit in WRONG])
def test_what_is_offered_for_a_wrong_number_of_the_page_is_right(label, value, unit):
    """Each wrong number of the reference page: what the check offers in its place passes the check, or it offers nothing."""
    match = check_prose_match(value, label, stored_unit=unit)
    assert not match.ok and match.fault in units.FAULTS, match
    if match.expected_written is not None:
        again = check_prose_match(value, match.expected_written, stored_unit=unit)
        assert again.ok and match.expected_written != label, (match.expected_written, again.message)


@pytest.mark.parametrize(
    ("stored", "unit", "written", "expected", "latex"),
    [
        (4.3663, "pct", "4.26%", "4.37%", False),
        (4.3663, "pct", "4.3 percent", "4.4 percent", False),
        (0.6073, "pp", "79 bps", "61 bps", False),
        (0.6073, "pp", "79 basis points", "61 basis points", False),
        (0.043663, "decimal", "4.26%", "4.37%", False),
        (14213, None, "13,900", "14,213", False),
        (-1.26, None, "1.3", "-1.3", False),
        (1.2e12, "USD", "$1.3T", "$1.2T", False),
        (datetime.date(2026, 3, 31), None, "December 31, 2025", "March 31, 2026", False),
        (datetime.date(2026, 3, 31), None, "Dec 2025", "Mar 2026", False),
        (datetime.date(2026, 3, 31), None, "Q4 2025", "Q1 2026", False),
        (datetime.date(2026, 3, 31), None, "2025-12-31", "2026-03-31", False),
        (4.3663, "pct", "4.26\\%", "4.37\\%", True),
        (4.3663, "pct", "$4.26$\\%", "$4.37$\\%", True),
        (14213, None, "13{,}900", "14{,}213", True),
        (0.4213, None, "\\num[round-precision=2]{0.38}", "\\num[round-precision=2]{0.42}", True),
        (datetime.date(2026, 3, 31), None, "December~31, 2025", "March~31, 2026", True),
    ],
)
def test_the_stored_value_is_offered_as_the_text_wrote_it(stored, unit, written, expected, latex):
    """The same unit words, decimals, separators and decoration: only the number moves."""
    match = check_prose_match(stored, written, stored_unit=unit, latex=latex)
    assert not match.ok and match.expected_written == expected, match
    assert check_prose_match(stored, expected, stored_unit=unit, latex=latex).ok


@pytest.mark.parametrize(
    ("stored", "unit", "written", "fault"),
    [
        (0.05, None, "5%", "missing_unit"),  # which of 0.05 and 5 is meant is the author's to say, by a unit
        (4.37, "pct", "$4.37", "unit"),
        ("AR(1)", None, "4.37", "type"),
        (4.37, "pct", "about 4", "form"),
    ],
)
def test_nothing_is_offered_where_no_number_would_be_right(stored, unit, written, fault):
    match = check_prose_match(stored, written, stored_unit=unit)
    assert not match.ok and (match.fault, match.expected_written) == (fault, None), match


SEVERAL_LINES = '''\
[project]
id = "acme/q"
name = "Q"

[notebooks.nb]
name = "NB"
path = "nb.ipynb"

[claims.curve]
name = "Curve"
body = """
The ten-year was [4.26%](#ten_year).
And again [4.26%](#ten_year), which rounds to [4.3%](#ten_year).
"""

[claims.curve.data]
ten_year = { value = 4.3663, unit = "pct" }
'''


def test_the_same_number_on_two_lines_of_a_text_is_each_on_its_own(tmp_path, monkeypatch):
    """A body of several lines, and a notebook with the number in two cells: the line of the file, and not ``body: line 2``."""
    base = tmp_path.resolve() / "q"
    base.mkdir()
    (base / "chartbook.toml").write_text(SEVERAL_LINES, encoding="utf-8", newline="\n")
    (base / "README.md").write_text("# Q\n", encoding="utf-8", newline="\n")
    cells = [["# NB\n", "\n", 'Yield [4.26%](cb:claim/curve#ten_year), "quoted".\n'], ["Again [4.26%](cb:claim/curve#ten_year)."]]
    notebook = {"cells": [{"cell_type": "markdown", "metadata": {}, "source": one} for one in cells], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    (base / "nb.ipynb").write_text(json.dumps(notebook, indent=1) + "\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(base)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))

    said = CliRunner().invoke(main, ["run", "--check"]).output
    assert [one.partition(": ")[0] for one in said.splitlines() if "Value mismatch" in one] == ["chartbook.toml:12", "chartbook.toml:13", "chartbook.toml:13", "nb.ipynb:9", "nb.ipynb:16"], said
    assert "nb.ipynb:9: cell[1]: [4.26%](cb:claim/curve#ten_year): Value mismatch" in said and "chartbook.toml:12: [claims.curve] body: [4.26%]" in said
    _put_expected_for_cited(_answer("run", "--check")["problems"])
    after = CliRunner().invoke(main, ["run", "--check"])
    assert after.exit_code == 0, after.output
    assert (base / "chartbook.toml").read_text(encoding="utf-8") == SEVERAL_LINES.replace("4.26%", "4.37%").replace("4.3%", "4.4%")
    assert json.loads((base / "nb.ipynb").read_text(encoding="utf-8"))["cells"][0]["source"][2] == 'Yield [4.37%](cb:claim/curve#ten_year), "quoted".\n'
