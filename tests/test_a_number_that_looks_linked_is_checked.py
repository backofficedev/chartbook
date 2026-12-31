"""A number that looks linked to its value and is not fails, with the line and the form to write.

Each of these passed without a word: a link with no ``cb:``, a bare ``#key``
in a note, a claim's key with no ``#``, a macro one letter off ``\\cbcheck``,
a file ``claims check-tex`` cannot read. The reader saw a pass for a number
nobody checked. Beside each case stands what is like it and is right: a link
to a file that is there, to a heading of the page, a macro of the paper's own.
"""

from __future__ import annotations

import json
import subprocess

import pytest
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.units import check_prose_match

MANIFEST = """\
[project]
id = "acme/p"
name = "P"
tex_files = ["paper.tex"]

[notes.outlook]
name = "Outlook"
path = "notes/outlook.md"

[notebooks.nb]
name = "NB"
path = "nb.ipynb"

[claims.growth]
name = "Growth"
body = "BODY"

[claims.growth.data]
latest = { value = 2.5, unit = "pct" }
year_ago = { value = 1.9, unit = "pct" }
payrolls_added = 2344

[claims.growth.data.ols]
beta = 0.42
"""
RIGHT_BODY = "Growth was [2.5%](#latest), from [1.9%](#year_ago); see [the readme](claims/readme.md) and [a word](somewhere). A {nokey}, `{latest}`, $x_{latest}$ and {abbr}`GDP`."
RIGHT_NOTE = """\
# Outlook

## Growth

(my-target)=
Growth was [2.5%](cb:claim/growth#latest); see [Growth](#growth), [1](#growth), [2](#methods), [2.5](#my-target) and [1.5](#fn1).
<a id="fn1"></a>Mail [me](mailto:a@example.invalid), a footnote[^1], a [file](../claims/readme.md), a [folder's file](claim/kept.md),
a [page of the site](chart/curve.html),
the [web](https://example.invalid/claim/growth#latest) and code: `[9.9%](claim/growth#latest)`.

[^1]: A footnote.
"""
RIGHT_PAPER = """\
\\documentclass{article}
\\usepackage{changebar}
\\usepackage{mine}
\\newcommand{\\cbnote}[1]{\\emph{#1}}
\\newcommand{\\mycheck}[2]{\\cbcheck{#1}{claim/growth\\##2}}
\\begin{document}
\\cbLinksfalse
Growth \\cbcheck{2.5\\%}{claim/growth\\#latest}, \\cbnote{noted}, \\cbvalue{x}, \\cbar. % \\cbchek{9\\%}{claim/growth\\#latest}
\\cbstart changed \\cbend
\\end{document}
"""


def _notebook(*cells: str) -> str:
    return json.dumps({"cells": [{"cell_type": "markdown", "metadata": {}, "source": [one]} for one in cells], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}, indent=1)


@pytest.fixture()
def project(tmp_path, monkeypatch):
    base = tmp_path.resolve() / "p"
    for folder in ("notes", "claims", "notes/claim"):
        (base / folder).mkdir(parents=True)
    files = {
        "chartbook.toml": MANIFEST.replace("BODY", RIGHT_BODY), "README.md": "# P\n", "claims/readme.md": "# About\n", "notes/claim/kept.md": "# Kept\n",
        "notes/outlook.md": RIGHT_NOTE, "paper.tex": RIGHT_PAPER, "mine.sty": "\\newcommand{\\cbvalue}[1]{#1}\n",
        "nb.ipynb": _notebook("# Growth\n", "Growth was [2.5%](cb:claim/growth#latest), see [1.5](#growth).\n"),
    }
    for name, text in files.items():
        (base / name).write_text(text, encoding="utf-8", newline="\n")
    monkeypatch.chdir(base)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    return base


def _run(*words):
    return CliRunner().invoke(main, list(words))


def _put(path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def test_what_is_like_a_near_miss_and_right_passes(project):
    """A heading of the page, a file that is there, mail, the web, a footnote, a macro of the paper's own or of a package: nothing is said."""
    checked = _run("run", "--check")
    assert checked.exit_code == 0, checked.output
    cited = _run("claims", "check-tex")
    assert cited.exit_code == 0 and "OK: 1 \\cbcheck citation verified." in cited.output, cited.output


@pytest.mark.parametrize(
    ("file", "right", "wrong", "says"),
    [
        # In a note: a reference with no cb:, of this pipeline and of another, with a number and without
        ("notes/outlook.md", "[2.5%](cb:claim/growth#latest)", "[9.9%](claim/growth#latest)", "notes/outlook.md:6: [9.9%](claim/growth#latest): this reads as a reference, and without cb: it is no link to one: nothing is checked. Write [9.9%](cb:claim/growth#latest)."),
        ("notes/outlook.md", "[2.5%](cb:claim/growth#latest)", "[9.99%](rates:claim/curve_at_end#ten_year)", "Write [9.99%](cb:rates:claim/curve_at_end#ten_year)."),
        ("notes/outlook.md", "[2.5%](cb:claim/growth#latest)", "[the claim](claim/growth)", "Write [the claim](cb:claim/growth)."),
        ("notes/outlook.md", "[2.5%](cb:claim/growth#latest)", "[9.9%](CB:claim/growth#latest)", "Write [9.9%](cb:claim/growth#latest)."),
        # In a note: #key, which is a key only in a claim's own body
        ("notes/outlook.md", "[2.5%](cb:claim/growth#latest)", "[8.8%](#latest)", "notes/outlook.md:6: [8.8%](#latest): #latest names a key only in a claim's own body. Here it is an anchor of the page, which has no such heading: nothing is checked. Name the claim: [8.8%](cb:claim/growth#latest)."),
        ("notes/outlook.md", "[2.5%](cb:claim/growth#latest)", "[8.8%](#latset)", "Name the claim: [8.8%](cb:claim/NAME#latset)."),
        ("notes/outlook.md", "[2](#methods)", "[2,300](#payrolls_added)", "Name the claim: [2,300](cb:claim/growth#payrolls_added)."),
        ("nb.ipynb", "[1.5](#growth)", "[8.8%](#latest)", "nb.ipynb:14: cell[2]: [8.8%](#latest): #latest names a key only in a claim's own body."),
        # In a claim's body: a key with no #, a word that is no key, another pipeline's with no cb:
        ("chartbook.toml", "[1.9%](#year_ago)", "[9.9%](year_ago)", "chartbook.toml:16: [claims.growth] body: [9.9%](year_ago): year_ago is a key of this claim, and a link to its value starts with #. Write [9.9%](#year_ago)."),
        ("chartbook.toml", "[1.9%](#year_ago)", "[0.5](ols/beta)", "Write [0.5](#ols/beta)."),
        # A key in braces, as Python's own format has it: the page showed the braces
        ("chartbook.toml", "[1.9%](#year_ago)", "{year_ago}", "chartbook.toml:16: [claims.growth] body: {year_ago} is shown as it is typed, and no value is put there. Write the number, linked to its key: [0.0](#year_ago)."),
        ("chartbook.toml", "[1.9%](#year_ago)", "[9.8%](yaer_ago)", "[9.8%](yaer_ago): a value linked to 'yaer_ago', which is no key of this claim, no file and no address: nothing is checked. A value of this claim is linked as [9.8%](#KEY); its keys: latest, year_ago, payrolls_added, ols."),
        ("chartbook.toml", "[1.9%](#year_ago)", "[9.99%](rates:claim/curve_at_end#ten_year)", "Write [9.99%](cb:rates:claim/curve_at_end#ten_year)."),
    ],
)
def test_a_link_that_reads_as_a_reference_and_is_none_fails_with_the_form_to_write(project, file, right, wrong, says):
    _put(project / file, right, wrong)
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and says in checked.output, checked.output
    assert f"1 problem in {file}." in checked.output, checked.output


def test_such_a_link_is_a_fault_of_its_own_in_json_and_audit_fails_on_it(project):
    _put(project / "notes/outlook.md", "[2.5%](cb:claim/growth#latest)", "[9.9%](claim/growth#latest)")
    (one,) = json.loads(_run("run", "--check", "--json").stdout)["result"]["problems"]
    assert (one["fault"], one["cited"], one["expected"], one["line"]) == ("link", "9.9%", None, 6)
    audited = _run("audit")
    assert audited.exit_code == 1 and "notes/outlook.md:6: [9.9%](claim/growth#latest)" in audited.output, audited.output


@pytest.mark.parametrize(
    ("right", "wrong", "says"),
    [
        ("\\cbcheck{2.5\\%}{claim/growth\\#latest}", "\\cbchek{7.5\\%}{claim/growth\\#latest}", "paper.tex:8: \\cbchek{7.5\\%}{claim/growth\\#latest}: \\cbchek is no macro of ChartBook's, so nothing here is checked; did you mean \\cbcheck?"),
        ("\\cbnote{noted}", "\\cbvall{claim/growth}{latest}", "\\cbvall is no macro of ChartBook's, so nothing here is checked; did you mean \\cbval?"),
        ("\\cbnote{noted}", "\\cbnumber{7.5\\%}{claim/growth\\#latest}", "\\cbnumber is no macro of ChartBook's, so nothing here is checked. Its macros: \\cbcheck, \\cbval, \\cbvallink, \\cbtable, \\cbchart."),
    ],
)
def test_a_macro_that_is_nearly_chartbooks_fails_and_names_the_one_meant(project, right, wrong, says):
    _put(project / "paper.tex", right, wrong)
    for words in (("claims", "check-tex"), ("run", "--check"), ("audit",)):
        said = _run(*words)
        assert said.exit_code == 1 and says in said.output, (words, said.output)
    assert "OK:" not in _run("claims", "check-tex").output


def test_a_reference_with_a_bare_hash_is_checked_and_is_no_mistake(project):
    """``{claim/growth#latest}`` is a form the export file defines beside ``\\#``, and LaTeX takes it in running text."""
    _put(project / "paper.tex", "\\cbcheck{2.5\\%}{claim/growth\\#latest}", "\\cbcheck{2.5\\%}{claim/growth#latest}")
    assert _run("claims", "check-tex").output.splitlines()[-1] == "OK: 1 \\cbcheck citation verified."
    _put(project / "paper.tex", "\\cbcheck{2.5\\%}{claim/growth#latest}", "\\cbcheck{7.5\\%}{claim/growth#latest}")
    said = _run("claims", "check-tex")
    assert said.exit_code == 1 and "the data says '2.5\\%'" in said.output and "1 of 1" in said.output, said.output


def test_one_mistake_is_one_problem(project):
    """A claim's name mistyped was a broken link and a value that could not be loaded, eight lines in all."""
    _put(project / "notes/outlook.md", "[2.5%](cb:claim/growth#latest)", "[2.5%](cb:claim/grwoth#latest)")
    checked = _run("run", "--check")
    about = [line for line in checked.output.splitlines() if "grwoth" in line]
    assert about == ["notes/outlook.md:6: broken cross-link 'cb:claim/grwoth#latest' — claim 'grwoth' is not declared in pipeline 'acme/p'. Did you mean 'growth'?"], checked.output
    assert "1 problem in notes/outlook.md." in checked.output


def test_a_file_that_was_deleted_is_said_to_be(project):
    """`file does not exist`, with nothing to type, of files that git has."""
    _put(project / "chartbook.toml", "[claims.growth.data]", '[claims.later]\nname = "Later"\nbody = "It is [1](#a)."\ndata_path = "claims/later.toml"\n\n[claims.growth.data]')
    (project / "claims/later.toml").write_text("a = 1\n", encoding="utf-8", newline="\n")
    git = ["git", "-C", str(project), "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid"]
    for args in (["init", "--quiet"], ["add", "-A"], ["commit", "--quiet", "-m", "First"]):
        subprocess.run([*git, *args], check=True, capture_output=True)
    for name in ("claims/later.toml", "notes/outlook.md"):
        (project / name).unlink()
    said = [line.split(": ", 2)[2] for line in _run("run", "--check").output.splitlines() if "is deleted" in line]
    assert sorted(said) == [f"{name} is deleted (`git checkout HEAD -- {name}` brings it back)" for name in ("claims/later.toml", "notes/outlook.md")]


def test_a_claim_not_built_yet_is_said_once(project):
    """Before the first build a claim's data file is not there: that was said once, and again for each number of the sentence."""
    _put(project / "chartbook.toml", "[claims.growth.data]", '[claims.later]\nname = "Later"\nbody = "[0.0%](#a), [0.0%](#b) and [0](#c)."\ndata_path = "claims/later.toml"\n\n[claims.growth.data]')
    checked = _run("run", "--check", "--allow-untracked")
    about = [line for line in checked.output.splitlines() if "later" in line]
    assert about == ["chartbook.toml: [claims.later] data_path: file does not exist: claims/later.toml"], checked.output
    (project / "claims/later.toml").write_text('a = { value = 1.26, unit = "pct" }\nb = { value = 2.0, unit = "pct" }\nc = 3\n', encoding="utf-8", newline="\n")
    checked = _run("run", "--check", "--allow-untracked")
    about = [line.split("body: ")[1] for line in checked.output.splitlines() if "later" in line]
    # The file there, each placeholder is answered with the number to write
    assert about == [
        "[0.0%](#a): the text says '0.0%', the data says '1.3%' (exactly 1.26 pct).",
        "[0.0%](#b): the text says '0.0%', the data says '2.0%'.",
        "[0](#c): the text says '0', the data says '3'.",
    ], checked.output


@pytest.mark.parametrize(
    ("stored", "written", "hint"),
    [
        (2344, "2,000", " If '2,000' is a round figure, say how round it is: ?tol=500 after the key."),
        (2344, "2,300", " If '2,300' is a round figure, say how round it is: ?tol=50 after the key."),
        (2344, "3,000", ""),  # further off than a round figure is
        (2344, "2,345", ""),  # no round figure
        (2344, "2,344.5", ""),
    ],
)
def test_a_round_figure_is_told_of_the_tolerance(stored, written, hint):
    """``[2,000](#payrolls_added)`` for 2344 was answered with 2344 alone, with no word that ``?tol=`` is how a round figure is written."""
    match = check_prose_match(stored, written)
    assert not match.ok and match.message == f"the text says '{written}', the data says '{match.expected_written}'.{hint}", match.message
    if hint:
        assert check_prose_match(stored, written, query={"tol": hint.split("?tol=")[1].split()[0]}).ok


# -- A file that claims check-tex cannot check ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "content", "kind"),
    [
        ("paper.docx", b"PK\x03\x04 not really a docx", "paper.docx is a Word file"),
        ("slides.pptx", b"PK\x03\x04", "slides.pptx is a PowerPoint file"),
        ("book.xlsx", b"PK\x03\x04", "book.xlsx is an Excel file"),
        ("paper.pdf", b"%PDF-1.7\n", "paper.pdf is a PDF"),
        ("words.docx", b"only text\n", "words.docx is a Word file"),  # by its name, whatever is in it
    ],
)
def test_a_file_that_is_no_latex_source_is_refused_by_its_name(project, name, content, kind):
    (project / name).write_bytes(content)
    said = _run("claims", "check-tex", name)
    assert said.exit_code == 1 and "OK" not in said.output, said.output
    assert f"Error: {kind}, and check-tex reads LaTeX source (.tex): no number in it was checked." in said.output
    assert said.output.rstrip().endswith("To check the notes:\n  chartbook run --check")
    answer = json.loads(_run("claims", "check-tex", name, "--json").stdout)
    assert answer["ok"] is False and kind in answer["error"]["message"]


@pytest.mark.parametrize(
    ("name", "content", "kind"),
    [("odd.tex", b"%PDF-1.7 \xff\xfe", "a PDF"), ("zipped.txt", b"PK\x03\x04\x00\x00", "a zip file"), ("bytes.tex", b"\\cbcheck\x00\x00\x01", "not a file of text")],
)
def test_a_file_that_is_no_text_is_refused_whatever_its_name(project, name, content, kind):
    (project / name).write_bytes(content)
    said = _run("claims", "check-tex", name)
    assert said.exit_code == 1 and "OK" not in said.output and f"FAIL {name}:1: {name} is {kind}" in said.output, said.output
    assert "LaTeX source (.tex): no number in it was read" in said.output


def test_a_paper_named_in_the_manifest_that_is_a_word_file_fails_the_check(project):
    (project / "paper.docx").write_bytes(b"PK\x03\x04")
    _put(project / "chartbook.toml", 'tex_files = ["paper.tex"]', 'tex_files = ["paper.docx"]')
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "paper.docx:1: paper.docx is a Word file and what is checked is LaTeX source (.tex)" in checked.output, checked.output


def test_a_file_typed_to_be_checked_with_nothing_to_check_is_no_pass(project):
    (project / "empty.tex").write_text("\\documentclass{article}\\begin{document}\nNothing.\n\\end{document}\n", encoding="utf-8", newline="\n")
    said = _run("claims", "check-tex", "empty.tex")
    assert said.exit_code == 1 and said.output.strip() == "empty.tex holds no \\cbcheck citation: nothing was checked.", said.output
    answer = json.loads(_run("claims", "check-tex", "empty.tex", "--json").stdout)
    assert answer["result"]["passed"] is False and answer["result"]["citation_count"] == 0 and answer["result"]["citations"] == []
    assert [one.rsplit("/", 1)[-1].rsplit("\\", 1)[-1] for one in answer["result"]["tex_files"]] == ["empty.tex"]
    assert answer["warnings"] == ["empty.tex holds no \\cbcheck citation: nothing was checked."]


def test_the_papers_own_files_with_no_citation_yet_pass_and_say_that_nothing_was_checked(project):
    """What chartbook.toml names is checked at every run: a paper with no citation yet is no failure, and no "OK" either."""
    _put(project / "paper.tex", "\\cbcheck{2.5\\%}{claim/growth\\#latest}", "2.5\\%")
    said = _run("claims", "check-tex")
    assert said.exit_code == 0 and said.output.splitlines()[-1] == "paper.tex holds no \\cbcheck citation: nothing was checked.", said.output
    assert "OK" not in said.output and _run("run", "--check").exit_code == 0


def test_a_paper_of_values_alone_says_what_was_checked(project):
    (project / "vals.tex").write_text("Growth \\cbval{claim/growth}{latest}.\n", encoding="utf-8", newline="\n")
    said = _run("claims", "check-tex", "vals.tex")
    assert said.exit_code == 0 and said.output.strip() == "vals.tex holds no \\cbcheck citation; its 1 other macro was checked (\\cbval, \\cbtable, \\cbchart).", said.output


def test_a_file_of_text_with_a_citation_is_checked_whatever_its_name(project):
    (project / "EXAMPLE.md").write_text("Write `\\cbcheck{2.5\\%}{claim/growth\\#latest}`.\n\n\\cbcheck{2.5\\%}{claim/growth\\#latest}\n", encoding="utf-8", newline="\n")
    said = _run("claims", "check-tex", "EXAMPLE.md")
    assert said.exit_code == 0 and "\\cbcheck citation" in said.output and "verified" in said.output, said.output


@pytest.mark.parametrize(
    "text",
    [
        "A {latest}`x` and `x`{latest}.",  # a MyST role: it was said to be a key, since the code beside the braces was blanked first
        "It is $y^{latest}$7 more.",  # Pandoc's rule: a digit after it, and no math
        "So\n\n\\begin{align}\ny^{latest} &= {latest}\n\\end{align}\n\nholds.",
        "So:\n\n    print(f'{latest}')\n\nThat is all.",
        "See https://example.invalid/{latest}/x.csv and [the data](https://example.invalid/?day={latest}).",
        "Is {{latest}}, {{ latest }}, \\{latest\\} and [x]{latest}.",
    ],
)
def test_a_key_in_braces_that_are_part_of_something_else_passes(project, text):
    (project / "claims").mkdir(exist_ok=True)
    (project / "claims/body.md").write_text(text, encoding="utf-8", newline="\n")
    _put(project / "chartbook.toml", next(line for line in (project / "chartbook.toml").read_text(encoding="utf-8").splitlines() if line.startswith("body = ")), 'body_path = "claims/body.md"')
    checked = _run("run", "--check", "--allow-untracked")
    assert checked.exit_code == 0, checked.output
    _put(project / "claims/body.md", text, text + "\n\nIt is {latest} now.")
    assert "claims/body.md:" in (said := _run("run", "--check", "--allow-untracked").output) and said.count("is shown as it is typed") == 1, said


@pytest.mark.parametrize(("typed", "key"), [("{latest}", "latest"), ("{latest:.2f}", "latest"), ("{latest!r}", "latest"), ("{latest:,.1f}%", "latest"), ("{other:.2f}", ""), ("{latest: a word}", "")])
def test_a_key_in_braces_is_found_with_a_format_after_it(project, typed, key):
    """`{ten_year:.2f}` is as natural to type as `{ten_year}`, and the page showed either as it is."""
    text = (project / "chartbook.toml").read_text(encoding="utf-8")
    _put(project / "chartbook.toml", next(line for line in text.splitlines() if line.startswith("body = ")), f"body = 'It is {typed} now.'")
    checked = _run("run", "--check", "--allow-untracked")
    assert (checked.exit_code == 1 and f"[0.0](#{key})" in checked.output) if key else checked.exit_code == 0, checked.output
