r"""Where the text has a unit and the stored value has none, no number is offered to type.

A share stored as ``0.1432``, and written ``12.0%``, was answered with "the
data says '0.1%'". Typed as told, it passed: the page then said a hundredth
of the truth, and the check agreed. Whether 0.1432 is a share or a percent
is not to be told from the number, so the message says that the stored value
has no unit, and gives the line that gives it one.
"""

from __future__ import annotations

import json
import re

import pytest
from click.testing import CliRunner

from chartbook import units
from chartbook.cli import main

MANIFEST = """\
[project]
id = "acme/p"
name = "P"
tex_files = ["paper.tex"]

[notes.outlook]
name = "Outlook"
path = "outlook.md"

[tables.fit]
name = "Fit"
path = "fit.csv"
key_col = "model"

[claims.c]
name = "C"
body = "None."

[claims.c.data]
share = SHARE
usd = { value = 4.2e9, unit = "USD" }
low = { value = -3.12, unit = "pct" }
"""


def project(folder, monkeypatch, *, note="none", paper="none", share="0.1432"):
    (folder / "chartbook.toml").write_text(MANIFEST.replace("SHARE", share), encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# P\n", encoding="utf-8", newline="\n")
    (folder / "fit.csv").write_text("model,rmse\nbase,0.1432\n", encoding="utf-8", newline="\n")
    (folder / "outlook.md").write_text(f"# Outlook\n\nIt was {note} then.\n", encoding="utf-8", newline="\n")
    (folder / "paper.tex").write_text(f"\\documentclass{{article}}\n\\begin{{document}}\nIt was {paper} then.\n\\end{{document}}\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(folder)


def answer(*command):
    result = CliRunner().invoke(main, list(command))
    return result.exit_code, " ".join(result.output.split())


A_SHARE = 'the stored value is 0.1432, with no unit. If it is a share, store it with one: { value = 0.1432, unit = "decimal" }. If it is in percent: unit = "pct".'


@pytest.mark.parametrize(
    ("value", "written", "said"),
    [
        (0.1432, "12.0%", A_SHARE),
        (0.1432, "14.3%", A_SHARE),  # right, if it is a share: the same words
        (-0.031, "-2.5%", 'the stored value is -0.031, with no unit. If it is a share, store it with one: { value = -0.031, unit = "decimal" }.'),
        (14.32, "12.0%", 'If it is in percent, store it with one: { value = 14.32, unit = "pct" }. If it is a share: unit = "decimal".'),
        (0.00143, "12 bps", 'the stored value is 0.00143, with no unit. If it is a share, store it with one: { value = 0.00143, unit = "decimal" }.'),
        (4.2e9, "$3.1B", 'If it is in USD, store it with one: { value = 4200000000.0, unit = "USD" }. If it is in billions of USD: unit = "USD:B".'),
        (4.2, "$3.1B", 'If it is in billions of USD, store it with one: { value = 4.2, unit = "USD:B" }. If it is in USD: unit = "USD".'),
        (0.001, "-$0.00", 'the stored value is 0.001, with no unit.'),
        ("01001", "12%", "a number with a unit, and the stored value is text: '01001'."),
    ],
)
def test_nothing_is_offered_and_the_unit_is_asked_for(value, written, said):
    for latex in (False, True):
        text = written.replace("%", "\\%").replace("$", "\\$") if latex else written
        match = units.check_prose_match(value, text, latex=latex)
        assert not match.ok
        assert said in match.message
        assert "the data says" not in match.message
        assert match.expected_written is None


@pytest.mark.parametrize(("value", "written", "right"), [(0.1432, "12.0%", "14.3%"), (4.2e9, "$3.1B", "$4.2B"), (4.2, "$3.1B", "$4.2B"), (14.32, "12.0%", "14.3%"), (0.00143, "12 bps", "14 bps")])
def test_with_the_unit_the_message_names_the_right_number_is_the_one_offered(value, written, right):
    """The first unit named is the likelier one."""
    unit = re.search(r'unit = "([^"]+)"', units.check_prose_match(value, written).message)[1]
    assert units.check_prose_match(value, written, stored_unit=unit).expected_written == right


def test_which_texts_pass_is_as_it_was():
    for value, written in [(0.1432, "0.14"), (0.1432, "0.1%"), (14.32, "14.3%"), (4.2, "$4.2"), (2344, "2,344")]:
        assert units.check_prose_match(value, written).ok, (value, written)


def test_a_table_gets_the_line_for_its_column():
    said = units.check_prose_match(0.1432, "12.0%", column="rmse").message
    assert 'If it is a share, give its column one: units = { rmse = "decimal" }. If it is in percent: "pct".' in said


@pytest.mark.parametrize(
    ("place", "text", "said"),
    [
        ("note", "[12.0%](cb:claim/c#share)", A_SHARE),
        ("note", "[12.0](cb:claim/c#share) percent", A_SHARE),
        ("note", "[12.0%](cb:table/fit#base/rmse)", 'units = { rmse = "decimal" }'),
        ("paper", r"\cbcheck{12.0\%}{claim/c\#share}", A_SHARE),
        ("paper", r"\cbcheck{12.0}{claim/c\#share} percent", A_SHARE),
        ("paper", r"\cbcheck{12.0\%}{table/fit\#base/rmse}", 'units = { rmse = "decimal" }'),
    ],
)
def test_the_check_and_the_audit_say_so_and_offer_nothing(tmp_path, monkeypatch, place, text, said):
    project(tmp_path, monkeypatch, **{place: text})
    for command in (("run", "--check"), ("audit",)):
        code, output = answer(*command)
        assert code == 1 and said in output and "the data says" not in output, output
    result = json.loads(CliRunner().invoke(main, ["run", "--check", "--json"]).stdout)
    (problem,) = [one for one in result["result"]["problems"] if "with no unit" in one["message"]]
    assert problem["expected"] is None


@pytest.mark.parametrize(
    ("place", "text", "offered"),
    [
        ("note", "[$3.1](cb:claim/c#usd) billion", "[$4.2B](cb:claim/c#usd)"),
        ("note", "[$4.2](cb:claim/c#usd) billion", "[$4.2B](cb:claim/c#usd)"),
        ("paper", r"\cbcheck{\$3.1}{claim/c\#usd} billion", r"\cbcheck{\$4.2B}{claim/c\#usd}"),
        ("paper", r"\cbcheck{\$3.1}{claim/c\#usd}~billion", r"\cbcheck{\$4.2B}{claim/c\#usd}"),
    ],
)
def test_a_unit_after_a_number_with_a_currency_goes_inside_the_link(tmp_path, monkeypatch, place, text, offered):
    """The word "billion" after the link is no part of what is held to the data: '$4200000000.0' was offered before it."""
    project(tmp_path, monkeypatch, **{place: text})
    code, output = answer("run", "--check")
    assert code == 1 and f"In place of the number and the unit after it, write {offered}." in output and "4200000000.0'" not in output, output
    project(tmp_path, monkeypatch, **{place: offered})
    code, output = answer("run", "--check")
    assert code == 0, output


@pytest.mark.parametrize(
    ("value", "written", "offered"),
    [
        (3.12, "$-$4.1", "3.1"), (3.12, "{-}4.1", "3.1"), (3.12, "$-4.1$", "$3.1$"),
        (-3.12, "$-$4.1", "$-$3.1"), (-3.12, "{-}4.1", "{-}3.1"), (-3.12, "$-4.1$", "$-3.1$"),
    ],
)
def test_a_minus_in_marks_of_its_own_goes_with_its_marks(value, written, offered):
    """``$-$4.1`` became ``$$3.1``, which begins a displayed equation."""
    match = units.check_prose_match(value, written, latex=True)
    assert match.expected_written == offered
    assert units.check_prose_match(value, offered, latex=True).ok


@pytest.mark.parametrize(
    ("label", "expected"),
    [("**-4.4**%", "**-3.1**%"), ("&minus;4.4%", "&minus;3.1%"), ("\u22124\\.4%", "\u22123.1%"), ("**&minus;4.4%**", "**&minus;3.1%**")],
)
def test_json_gives_the_label_to_type_with_its_marks(tmp_path, monkeypatch, label, expected):
    project(tmp_path, monkeypatch, note=f"[{label}](cb:claim/c#low)")
    result = json.loads(CliRunner().invoke(main, ["run", "--check", "--json"]).stdout)
    (problem,) = [one for one in result["result"]["problems"] if one.get("expected")]
    assert problem["expected"] == expected
