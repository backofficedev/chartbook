"""``the text says '0.0%', the data says '14.3%'``: the second is what to type in the place of the first, and then the check passes.

The page said that the check names what to write there, and it said ``expected 14.3 pct``: a reader had to
make ``14.3%`` of it, and ``December 31, 2023`` of ``'2023-12-31'``. Now the message has the text's own form,
and here it is typed, as the reader would, over every way of writing a number and a date that is read.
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

_SAID = re.compile(r"the text says '(?P<text>.*?)', the data says '(?P<data>.*?)'(?: \(exactly (?P<exactly>[^)]*)\))?\.")

#: Values of every size and sign, among them exact halves, zeros by rounding and the noise of binary arithmetic
VALUES = (14.285714285714286, 14.999999999999991, 0.30000000000000004, 2.675, 0.125, 0.0205, -0.0205, -0.5, -7.26, 99.96, 1234.5, -14213, 1234567.891, 7, 0)

#: Ways to write a number, each with a wrong one, and what may be stored for it: the unit, and what the values are multiplied by
MARKDOWN = [
    ("3.1%", "pct", 1), ("3%", "pct", 1), ("-3.25%", "pct", 1), ("+3.1%", "pct", 1), ("\u22123.1%", "pct", 1), ("3.1 percent", "pct", 1), ("3.1%", "decimal", 0.01), ("3.1%", "bps", 100),
    ("3.1 pct", "pct", 1), ("3.10 pp", "pp", 1), ("3.1 percentage points", "pp", 1), ("31 bps", "pct", 0.01), ("31 bps", "pp", 0.01), ("31 basis points", "bps", 1), ("0.31 pct/mo", "pct/mo", 1),
    ("3.1", None, 1), ("3", None, 1), ("-3.125", None, 1), ("3,100", None, 1), ("3,100.5", None, 1), ("-3,100.55", None, 1), ("3100", "count", 1), ("3.1", "pct", 1), ("3.1", "index points", 1),
    ("$3.1B", "USD", 1e9), ("$3.12M", "USD:B", 1e-3), ("-$3.1B", "USD:B", 1), ("$-3.1B", "USD:B", 1), ("$3,100", "USD", 1), ("\u20ac3.1M", "EUR", 1e6), ("\u00a33", "GBP", 1), ("$3.1T/yr", "USD:B/yr", 1e3),
]
LATEX = [
    ("3.1\\%", "pct", 1), ("$3.1$\\%", "pct", 1), ("$-3.1$\\%", "pct", 1), ("3.1~\\%", "pct", 1), ("3.1\\,\\%", "pct", 1), ("\\textbf{3.1\\%}", "pct", 1), ("\\textbf{31} basis points", "pp", 0.01),
    ("3{,}100", None, 1), ("3\\,100", None, 1), ("$3{,}100.5$", None, 1), ("--3.1", None, 1), ("\\num{3.12}", None, 1), ("\\num[round-precision=2]{3.12}", None, 1), ("{-}3.12", None, 1), (".312", None, 0.01),
    ("\\$3.1B", "USD:B", 1), ("-\\$3.1B", "USD:B", 1), ("\\textbf{\\$3,100}", "USD", 1),
]
DATES = (datetime.date(2023, 12, 31), datetime.date(2026, 5, 4), datetime.date(2024, 2, 29), datetime.datetime(2025, 9, 10, 16, 30), "2021-06-30", "2024-07")
MARKDOWN_DATES = (
    "January 1, 2000", "Jan 1, 2000", "Jan. 1, 2000", "1 January 2000", "1 Jan 2000", "01 January 2000", "JAN 1, 2000", "january 2000", "January 2000", "Sept 2000", "May 2000", "2000-01-01", "2000-01",
    "Q1 2000", "2000Q1", "2000 Q1", "2000-Q1", "2000",
)
LATEX_DATES = ("January~1, 2000", "January 1,~2000", "\\textbf{January 2000}", "1~Jan~2000", "2000--01--01", "2000-01-01", "Q1~2000")


def _typed(label: str, message: str) -> list[str]:
    """What a person has typed after reading *message*: its second quote for its first, and its second quote alone."""
    said = _SAID.search(message)
    assert said, f"it says nothing to type: {message}"
    assert said["text"] in label, message
    return [label.replace(said["text"], said["data"], 1), said["data"]]


def _hold(value, label, unit, *, latex, query=None) -> bool:
    """Whether what is said of a wrong *label* is right when typed; False where *label* is right as it is."""
    first = units.check_prose_match(value, label, stored_unit=unit, latex=latex, query=query)
    if first.ok:
        return False
    for typed in _typed(label, first.message):
        again = units.check_prose_match(value, typed, stored_unit=unit, latex=latex, query=query)
        assert again.ok, f"{first.message}\nthen, typed as {typed!r}: {again.message}"
    assert first.expected_written == _SAID.search(first.message)["data"], first  # and --json has the same
    return True


@pytest.mark.parametrize("latex, label, unit, times", [(False, *one) for one in MARKDOWN] + [(True, *one) for one in LATEX])
def test_a_number_typed_as_the_message_says_passes(latex, label, unit, times):
    assert sum(_hold(value * times, label, unit, latex=latex) for value in VALUES) >= 10


@pytest.mark.parametrize("latex, label", [(False, one) for one in MARKDOWN_DATES] + [(True, one) for one in LATEX_DATES])
def test_a_date_typed_as_the_message_says_passes(latex, label):
    parsed = units.parse_prose_value(label, latex=latex).parsed_date  # None for 2000, a number until it is held to a date
    has_a_day = parsed is not None and parsed.granularity == "day"
    for stored in DATES:
        if stored == "2024-07" and has_a_day:
            said = units.check_prose_match(stored, label, latex=latex)
            assert said.message == f"the text says '{label}', and the stored value has a month and no day: 2024-07." and said.expected_written is None
        else:
            assert _hold(stored, label, None, latex=latex)


@pytest.mark.parametrize(
    ("value", "label", "unit", "query"),
    [
        (4.3663, "4.9%", "pct", {"tol": "0.25"}), (4.3663, "~4.9%", "pct", {"tol": "0.25"}), (0.6073, "79.0", "pp", {"as": "bps"}),
        (0.142857, "13.0", None, {"scale": "100"}), (0.142857, "13.0", "index points", {"scale": "100"}), (-0.0004, "2", None, {"scale": "100"}),
    ],
)
def test_what_a_link_asks_for_is_in_what_to_type(value, label, unit, query):
    assert _hold(value, label, unit, latex=False, query=query)


@pytest.mark.parametrize(("stored", "label", "latex"), [("AR(2)", "AR(1)", False), ("S&P 500", "S\\&P 400", True), ("17275R10", "17275R1", False), ("01001", "1002", False), ("01001", "01002", True)])
def test_a_text_or_a_code_typed_as_the_message_says_passes(stored, label, latex):
    assert _hold(stored, label, None, latex=latex)


@pytest.mark.parametrize(
    ("value", "unit", "label", "latex", "message"),
    [
        (14.28571428571429, "pct", "0.0%", False, "the text says '0.0%', the data says '14.3%' (exactly 14.28571428571429 pct)."),
        (4.3663, "pct", "4.26\\%", True, "the text says '4.26\\%', the data says '4.37\\%' (exactly 4.3663 pct)."),
        (datetime.date(2023, 12, 31), None, "January 1, 2000", False, "the text says 'January 1, 2000', the data says 'December 31, 2023'."),
        # What is beside it says more than it does: the digits left out, or the day of a quarter. Never the noise of binary arithmetic
        (14.999999999999991, "pct", "0.0%", False, "the text says '0.0%', the data says '15.0%'."),
        (60, "bps", "0.79 pp", False, "the text says '0.79 pp', the data says '0.60 pp'."),
        (0.6073, "pp", "79 bps", False, "the text says '79 bps', the data says '61 bps' (exactly 0.6073 pp)."),
        (0.043663, "decimal", "4.26%", False, "the text says '4.26%', the data says '4.37%' (exactly 0.043663)."),
        (datetime.date(2023, 12, 31), None, "Q1 2000", False, "the text says 'Q1 2000', the data says 'Q4 2023' (exactly 2023-12-31)."),
        # Where the unit alone is wrong, the stored one is said, however short the number
        (1.2, "USD:T", "$1.2", False, "the text says '$1.2', the data says '$1200000000000.0' (exactly 1.2 USD:T)."),
        (425.68, "bps", "425.68%", False, "the text says '425.68%', the data says '4.26%' (exactly 425.68 bps)."),
        (0.03, "pct", "-0.0%", False, "the text says '-0.0%', the data says '0.0%' (exactly 0.03 pct)."),
    ],
)
def test_the_words(value, unit, label, latex, message):
    assert units.check_prose_match(value, label, stored_unit=unit, latex=latex).message == message


@pytest.mark.parametrize(
    ("value", "unit", "label", "latex", "query", "message"),
    [
        (0.05, None, "5%", False, None, "the text says '5%', and the stored value is 0.05, with no unit. If it is a share, store it with one: { value = 0.05, unit = \"decimal\" }. If it is in percent: unit = \"pct\"."),
        ("AR(1)", None, "4.37", False, None, "the text says '4.37', a number, and the stored value is text: 'AR(1)'."),
        ("5.4", None, "4.37", False, None, "the text says '4.37', a number, and the stored value is text: '5.4'."),
        ("Q4 2023", None, "March 2026", False, None, "the text says 'March 2026', a date, and the stored value is text: 'Q4 2023'."),
        (4.37, "pct", "March 2026", False, None, "the text says 'March 2026', a date, and the stored value is not one: 4.37."),
        (datetime.date(2023, 12, 31), None, "13", False, None, "the text says '13', a number, and the stored value is not one: 2023-12-31."),
        (2344.4, None, "2,000", False, {"tol": "0.1"}, "the text says '2,000', and the stored value is 2344.4. They are further apart than ?tol=0.1 allows."),
        ("a^2", None, "a3", True, None, "the text says 'a3', and the stored value is 'a^2'."),
        # What somebody else stored never reaches the terminal as an escape
        ("x\x1b[31m2", None, "x1", False, None, "the text says 'x1', and the stored value is 'x\\x1b[31m2'."),
    ],
)
def test_where_there_is_nothing_to_type_the_stored_value_is_said_plainly(value, unit, label, latex, query, message):
    match = units.check_prose_match(value, label, stored_unit=unit, latex=latex, query=query)
    assert (match.message, match.expected_written) == (message, None)


def test_a_unit_that_does_not_convert_is_said_with_the_stored_value():
    said = units.check_prose_match(4.37, "$4.37", stored_unit="pct").message
    assert said.startswith("the text says '$4.37', and the stored value is 4.37 pct. ") and "cannot convert" in said


MANIFEST = """\
[project]
id = "acme/p"
name = "P"
tex_files = ["paper.tex"]

[notes.outlook]
name = "Outlook"
path = "notes/outlook.md"

[tables.fit]
name = "Fit"
path = "fit.csv"
key_col = "k"
docs = "The first is [1.0](cb:table/fit#h1/rmse)."

[claims.curve]
name = "Curve"
body = "On [January 1, 2000](#as_of) it rose [0.0%](#rise)."

[claims.curve.data]
as_of = 2023-12-31
rise = { value = 14.28571428571429, unit = "pct", se = 0.0915 }
count = 14213
"""
NOTE = """\
# Outlook

It rose [**0.0%**](cb:claim/curve#rise), or [**0.0**%](cb:claim/curve#rise), to <a href="cb:claim/curve#rise">0.0&#37;</a>, over [13,900](cb:claim/curve#count) days
to [*Q1 2000*](cb:claim/curve#as_of). A cell is [\\-3.1](cb:table/fit#h1/rmse).
"""
PAPER = """\
\\documentclass{article}\\begin{document}
\\cbcheck{0.0\\sym{***}}{claim/curve\\#rise} (\\cbcheck{(0.01)}{claim/curve\\#rise/se}) to \\cbcheck{January~1,
2000}{claim/curve\\#as_of} over \\cbcheck{13{,}900}{claim/curve\\#count}, or \\cbcheck{0.0\\%}{claim/curve\\#rise}.
\\end{document}
"""


def _run(*words):
    return CliRunner().invoke(main, list(words))


def test_every_command_says_what_to_type_and_typed_it_passes(tmp_path, monkeypatch):
    """In a claim's text, a table's, a note and a paper, with marks round the number: each file is edited by hand from the lines alone."""
    base = tmp_path / "p"
    (base / "notes").mkdir(parents=True)
    texts = {"chartbook.toml": MANIFEST, "notes/outlook.md": NOTE, "paper.tex": PAPER, "fit.csv": "k,rmse\nh1,5.4667\n", "README.md": "# P\n"}
    for name, text in texts.items():
        (base / name).write_text(text, encoding="utf-8", newline="\n")
    monkeypatch.chdir(base)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))

    checked = _run("run", "--check")
    lines = [line.strip() for line in checked.output.splitlines() if "the text says" in line]
    assert checked.exit_code == 1 and len(lines) == 14, checked.output
    for words in (("claims", "check-tex"), ("audit",)):
        said = _run(*words)
        those = [line for line in lines if words[0] == "audit" or line.startswith("paper.tex")]
        assert said.exit_code == 1 and all(line in said.output for line in those), said.output
    given = json.loads(_run("run", "--check", "--json").stdout)["result"]["problems"]
    assert len([one for one in given if one["fault"]]) == 14 and all(one["message"] in checked.output for one in given if one["fault"])

    # A minus escaped in Markdown takes its backslash with it, for whoever types and for a program
    assert [one["expected"] for one in given if one["cited"] == "\\-3.1"] == ["5.5"]
    for line in lines:
        name = line.split(":")[0]
        text, said = Path(name).read_text(encoding="utf-8"), _SAID.search(line)
        assert said, line
        for old in (said["text"].replace("-", "\\-"), said["text"], said["text"].replace("%", "&#37;"), "**0.0**%", said["text"].replace(", 2000", ",\n2000")):
            # The first link of the file that still has it: the lines are in the file's order
            if old in text:
                text = text.replace(old, said["data"], 1)
                break
        else:
            raise AssertionError((line, text))
        Path(name).write_text(text, encoding="utf-8", newline="\n")
    after = _run("run", "--check")
    assert after.exit_code == 0, after.output
    assert "[**14.3%**]" in Path("notes/outlook.md").read_text(encoding="utf-8") and "{14{,}213}" in Path("paper.tex").read_text(encoding="utf-8")
