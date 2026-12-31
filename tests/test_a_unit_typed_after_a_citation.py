r"""The unit typed after a cited number is held to the stored one, as a unit inside the citation is.

A data provider went from percent to basis points. The number in
``[3.12](cb:claim/credit#hy) percent`` was corrected to the stored one, and
the text then said 341.2 percent with every check passing. ``\cbval``, which
prints the stored number and no unit, said so by itself after the build,
with no number to correct.
"""

from __future__ import annotations

import json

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

[claims.credit]
name = "Credit"
body = "Spreads were BODY."

[claims.credit.data]
hy = { value = 341.2, unit = "bps" }
jobs = { value = 2344, unit = "count:k" }
"""


def project(folder, monkeypatch, *, body="[341.2](#hy) basis points", note="none", paper="none"):
    (folder / "chartbook.toml").write_text(MANIFEST.replace("BODY", body), encoding="utf-8")
    (folder / "README.md").write_text("# P\n", encoding="utf-8")
    (folder / "outlook.md").write_text(f"# Outlook\n\nSpreads: {note}.\n", encoding="utf-8")
    (folder / "paper.tex").write_text(f"\\documentclass{{article}}\n\\begin{{document}}\nSpreads: {paper}.\n\\end{{document}}\n", encoding="utf-8")
    monkeypatch.chdir(folder)


def answer(*command):
    result = CliRunner().invoke(main, list(command))
    return result.exit_code, " ".join(result.output.split())


WRONG = [
    ("body", "[341.2](#hy) percent", "Write basis points after it, or [3.412](#hy?as=pct)."),
    ("note", "[341.2](cb:claim/credit#hy)%", "Write basis points after it, or [3.412](cb:claim/credit#hy?as=pct)."),
    ("note", "**[341.2](cb:claim/credit#hy)** percentage points", "or [3.412](cb:claim/credit#hy?as=pp)."),
    ("note", "[2,344](cb:claim/credit#jobs) million", "Write thousand after it, or [2.344](cb:claim/credit#jobs?as=count:M)."),
    ("paper", r"\cbcheck{341.2}{claim/credit\#hy} per cent", r"or \cbcheck{3.412}{claim/credit\#hy?as=pct}."),
    ("paper", r"\cbcheck{341.2}{claim/credit\#hy}\,\%", r"or \cbcheck{3.412}{claim/credit\#hy?as=pct}."),
    ("paper", r"\cbval{claim/credit}{hy}\%", r"or \cbcheck{3.412}{claim/credit\#hy?as=pct}."),
    ("paper", "\\cbval{claim/credit}{hy}\npercent", r"or \cbcheck{3.412}{claim/credit\#hy?as=pct}."),
    ("paper", r"\textbf{\cbval{claim/credit}{jobs}} million", r"or \cbcheck{2.344}{claim/credit\#jobs?as=count:M}."),
]


@pytest.mark.parametrize("where, text, todo", WRONG)
def test_a_unit_after_the_number_that_is_not_its_own_fails_the_check_and_the_audit(tmp_path, monkeypatch, where, text, todo):
    project(tmp_path, monkeypatch, **{where: text})
    code, said = answer("run", "--check")
    assert code == 1, said
    assert "the text after the number says" in said and todo in said, said
    code, said = answer("audit")
    assert code == 1, said
    if where == "paper":
        code, said = answer("claims", "check-tex", "paper.tex")
        assert code == 1 and todo in said, said


@pytest.mark.parametrize("where, text, todo", WRONG)
def test_what_the_message_offers_passes(tmp_path, monkeypatch, where, text, todo):
    """The citation offered, put in place of the one written, with the words after it as they are."""
    offered = todo.removesuffix(".").split("or ", 1)[1]
    ending = ")" if where != "paper" else "}"
    after = text[text.rindex(ending) + 1:] if not text.startswith(("**", "\\textbf")) else " million" if "jobs" in text else " percentage points"
    project(tmp_path, monkeypatch, **{where: offered + after})
    code, said = answer("run", "--check")
    assert code == 0, said


@pytest.mark.parametrize("where, text", [
    ("body", "[341.2](#hy) basis points"),
    ("body", "[341](#hy) bps, and 3 percent of the rest"),
    ("note", "[3.41](cb:claim/credit#hy?as=pct) percent"),
    ("note", "[341.2 bps](cb:claim/credit#hy) (percent of nothing)"),
    ("note", "[2,344](cb:claim/credit#jobs) thousand"),
    ("note", "[2,344](cb:claim/credit#jobs), a million fewer"),
    ("paper", r"\cbval{claim/credit}{hy}~basis points"),
    ("paper", "\\cbval{claim/credit}{hy}% percent, in a comment\n"),
    ("paper", "\\cbval{claim/credit}{hy}\n\npercent"),
])
def test_a_unit_that_is_right_or_is_none_of_the_number_s_passes(tmp_path, monkeypatch, where, text):
    project(tmp_path, monkeypatch, **{where: text})
    code, said = answer("run", "--check")
    assert code == 0, said


def test_no_number_is_offered_alone_since_the_words_after_it_would_make_it_wrong(tmp_path, monkeypatch):
    """A script that writes ``expected`` over ``cited`` made ``[3.12] percent`` into ``[341.20] percent``."""
    project(tmp_path, monkeypatch, note="[3.12](cb:claim/credit#hy) percent", paper=r"\cbcheck{3.12}{claim/credit\#hy} percent")
    result = CliRunner().invoke(main, ["run", "--check", "--json"])
    problems = [p for p in json.loads(result.stdout)["result"]["problems"] if p.get("cited") == "3.12"]
    assert len(problems) == 2, result.output
    for problem in problems:
        assert problem["fault"] == "unit" and not problem.get("expected"), problem
        assert "3.41" in problem["message"] and "Write basis points" not in problem["message"], problem


@pytest.mark.parametrize("value, unit, label, after, query", [
    (2.1, "pct/yr", "2.1", " percent a year", None),
    (2.1, "pct", "2.1", "-percent", None),
    (2.1, "pct", "2.1", " percentage points", None),
    (3, "count", "3", " million-dollar grants", None),
    (3.4, None, "3.4", " percent", None),
    (104.2, "index", "104.2", " percent", None),
    (104, "count", "104", " percent", None),
    (0, "pct", "0", " basis points", None),
    (341.2, "bps", "341.2", " percentages", None),
    ("n/a", "pct", "n/a", " basis points", None),
])
def test_what_is_not_compared(value, unit, label, after, query):
    assert units.other_unit_after(value, label, after, 0, stored_unit=unit, query=query) is None


@pytest.mark.parametrize("after", ["\n- percent of GDP", "\n\n- Percent", " - percent terms", "\n  - % of all"])
@pytest.mark.parametrize("latex", [False, True])
def test_a_dash_or_the_next_item_of_a_list_is_no_unit(after, latex):
    """A list whose next item begins with "- percent" gave its word to the number above."""
    assert units.unit_words_after(after, 0, latex=latex) == ""
    assert units.unit_words_after("-percent", 0, latex=latex) == "percent"  # "a 341.2-percent rise"


@pytest.mark.parametrize("label, latex, letter, outside", [
    ("$8.1 billion", False, "'$8.1B'", "$[8.1](...?as=USD:B) billion."),
    (r"\$8.1 billion", True, r"'\$8.1B'", r"\$\cbcheck{8.1}{...?as=USD:B} billion."),
    ("€3.10 mn", False, "'€3.10M'", "€[3.10](...?as=EUR:M) mn."),
    ("-$8.1 billion", False, "'-$8.1B'", None),
    (r"\textbf{\$8.1 billion}", True, None, r"\$\cbcheck{8.1}{...?as=USD:B} billion."),
])
def test_money_with_its_word_in_the_link_is_told_both_ways_that_pass(label, latex, letter, outside):
    """`$8.1 billion` is how a report writes money. The two messages it met sent its author in a circle."""
    error = units.parse_prose_value(label, latex=latex).error
    assert (f"Write the scale as a letter: {letter}." in error) if letter else ("letter" not in error)
    assert error.endswith(outside) if outside else "outside" not in error


def test_both_ways_do_pass(tmp_path, monkeypatch):
    project(tmp_path, monkeypatch, note="$[2.3](cb:claim/credit#debt?as=USD:B) billion and [$2.3B](cb:claim/credit#debt)",
            paper=r"\$\cbcheck{2.3}{claim/credit\#debt?as=USD:B} billion and \cbcheck{\$2.3B}{claim/credit\#debt}")
    manifest = tmp_path / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + 'debt = { value = 2344000000, unit = "USD" }\n', encoding="utf-8")
    code, said = answer("run", "--check")
    assert code == 0, said


@pytest.mark.parametrize("after, latex, caught", [
    ("M", False, True), ("**M", False, True), ("}$M", True, True), ("k", False, True),
    ("Mč", False, False), ("B", False, False), (" M", False, False), ("Many", False, False), ("", False, False),
])
def test_a_letter_right_after_the_link_is_a_scale_and_a_word_is_not(after, latex, caught):
    """`$[8.1](#debt)M` for a stored 8.05 billion passed."""
    assert (units.other_unit_after(8.05, "8.1", after, 0, stored_unit="USD:B", latex=latex) is not None) is caught


@pytest.mark.parametrize("stored, unit, label, after, latex", [(2, "count", "2", "K$ parameters", True), (3, None, "2", "T$ observations", True), (100, "count", "100", "M&A deals", False)])
def test_a_letter_after_a_count_is_of_a_formula_or_a_name(stored, unit, label, after, latex):
    assert units.other_unit_after(stored, label, after, 0, stored_unit=unit, latex=latex) is None


def test_a_letter_after_a_currency_sign_in_the_link_is_a_scale():
    assert "write LINK" in units.other_unit_after(8.05e9, "$7.9", "B", 0, stored_unit="USD").message("LINK")
