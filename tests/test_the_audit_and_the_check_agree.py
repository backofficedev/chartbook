"""``chartbook audit`` fails what ``chartbook run --check`` fails of a project's numbers and links, at the same file and line.

A set of small projects, one fault each: a link that cannot be read (in a
note, in a claim's text, in a table's write-up, in the README, on a page of
the site, in a notebook's cell), a number that is not the stored one, a
link one mark short of a ``cb:`` link, a key, a claim or a pipeline
misspelled, a number linked to a whole claim, an HTML anchor. For each one
the two commands give the same verdict and name the same places, in the
same order, in text and with ``--json``.

The audit used to read links only in a claim's or a table's own text, so
``[9.99%](cb:claims/curve_slope#ten_year)`` in a note failed the check and
passed the audit.
"""

from __future__ import annotations

import json
import re
import subprocess

import pytest
from click.testing import CliRunner

from chartbook import config
from chartbook.cli import main

MANIFEST = """\
[project]
id = "ann/paper"
name = "Paper"
description = "A small paper project."
readme = "README.md"
tex_files = ["paper/main.tex"]

[notes.outlook]
name = "Outlook"
path = "notes/outlook.md"

[notebooks.work]
name = "Work"
path = "work.ipynb"

[tables.yields]
name = "Yields"
path = "tables/yields.csv"
key_col = "maturity"
docs = "TABLE"

[claims.curve_slope]
name = "Curve slope"
body = "BODY"

[claims.curve_slope.data]
ten_year = { value = 4.26, unit = "pct" }
slope = { value = 57.46, unit = "bps" }
"""
RIGHT = {
    "BODY": "The ten-year yield was [4.26%](#ten_year) and the slope [57 bps](#slope).",
    "TABLE": "The ten-year yield, [4.26%](cb:claim/curve_slope#ten_year).",
    "README.md": "# Paper\n\nThe yield was [4.26%](cb:claim/curve_slope#ten_year); see [the slope claim](cb:claim/curve_slope).\n",
    "notes/outlook.md": "# Outlook\n\nThe yield was [4.26%](cb:claim/curve_slope#ten_year).\n",
    "docs_src/site/more.md": "# More\n\nThe slope was [57.46 bps](cb:claim/curve_slope#slope).\n",
    "paper/main.tex": "\\documentclass{article}\n\\begin{document}\nThe yield was \\cbcheck{4.26\\%}{claim/curve_slope\\#ten_year}.\n\\end{document}\n",
    "tables/yields.csv": "maturity,yield\ntwo_year,3.69\nten_year,4.26\n",
    "CELL": "The yield was [4.26%](cb:claim/curve_slope#ten_year).",
}
#: One fault each: where it is written, the right text there, the text with the fault, and words of what both commands say
FAULTS = {
    "a kind misspelled in a note": ("notes/outlook.md", "cb:claim/curve_slope#ten_year", "cb:claims/curve_slope#ten_year", "Unknown kind 'claims'"),
    "a kind misspelled in a claim's text": ("BODY", "[57 bps](#slope)", "[57 bps](cb:claims/curve_slope#slope)", "Unknown kind 'claims'"),
    "a kind misspelled in a table's write-up": ("TABLE", "cb:claim/", "cb:claims/", "Unknown kind 'claims'"),
    "a kind misspelled in the README": ("README.md", "cb:claim/curve_slope#ten_year", "cb:claims/curve_slope#ten_year", "Unknown kind 'claims'"),
    "a kind misspelled on a page of the site": ("docs_src/site/more.md", "cb:claim/", "cb:claims/", "Unknown kind 'claims'"),
    "a kind misspelled in a notebook": ("CELL", "cb:claim/", "cb:claims/", "Unknown kind 'claims'"),
    "no kind in a note": ("notes/outlook.md", "cb:claim/curve_slope#ten_year", "cb:curve_slope#ten_year", "must include an explicit asset kind"),
    "a stale number in a note": ("notes/outlook.md", "[4.26%]", "[4.31%]", "Value mismatch"),
    "a stale number in a claim's text": ("BODY", "[4.26%]", "[4.31%]", "Value mismatch"),
    "a stale number in a table's write-up": ("TABLE", "[4.26%]", "[4.31%]", "Value mismatch"),
    "a stale number in the README": ("README.md", "[4.26%]", "[4.31%]", "Value mismatch"),
    "a stale number on a page of the site": ("docs_src/site/more.md", "[57.46 bps]", "[58 bps]", "Value mismatch"),
    "a stale number in a notebook": ("CELL", "[4.26%]", "[4.31%]", "Value mismatch"),
    "a stale number in the paper": ("paper/main.tex", "4.26", "4.31", "Value mismatch"),
    "a link with no cb: in a note": ("notes/outlook.md", "(cb:claim/", "(claim/", "without cb: it is no link"),
    "a key with no # in a claim's text": ("BODY", "(#slope)", "(slope)", "a link to its value starts with #"),
    "a bare #key in a note": ("notes/outlook.md", "(cb:claim/curve_slope#ten_year)", "(#ten_year)", "names a key only in a claim's own body"),
    "a key misspelled in a note": ("notes/outlook.md", "#ten_year", "#ten_yaer", "ten_yaer"),
    "a key misspelled in a claim's text": ("BODY", "#ten_year", "#ten_yaer", "ten_yaer"),
    "a key misspelled in the paper": ("paper/main.tex", "ten_year", "ten_yaer", "ten_yaer"),
    "a claim misspelled in a note": ("notes/outlook.md", "claim/curve_slope", "claim/curve_slop", "claim 'curve_slop' is not declared"),
    "a claim misspelled in a table's write-up": ("TABLE", "claim/curve_slope", "claim/curve_slop", "claim 'curve_slop' is not declared"),
    "a claim misspelled in the paper": ("paper/main.tex", "claim/curve_slope", "claim/curve_slop", "curve_slop"),
    "a pipeline misspelled in a note": ("notes/outlook.md", "cb:claim/", "cb:ann/papers:claim/", "is not declared in [dependencies]"),
    "a pipeline misspelled in a claim's text": ("BODY", "[57 bps](#slope)", "[57 bps](cb:ann/papers:claim/curve_slope#slope)", "is not declared in [dependencies]"),
    "a pipeline misspelled in the paper": ("paper/main.tex", "{claim/", "{ann/papers:claim/", "ann/papers"),
    "a question the check does not know, in a note": ("notes/outlook.md", "#ten_year", "#ten_year?round=2", "Unknown query parameter 'round'"),
    "a number linked to a whole claim, in a note": ("notes/outlook.md", "#ten_year", "", "is checked against nothing"),
    "a number linked to a whole claim, in a claim's text": ("BODY", "[57 bps](#slope)", "[57 bps](cb:claim/curve_slope)", "is checked against nothing"),
    "a number checked against a whole claim, in the paper": ("paper/main.tex", "\\#ten_year", "", "must include a '#part' to check a value"),
    "a stale number in an HTML anchor, in a note": ("notes/outlook.md", "[4.26%](cb:claim/curve_slope#ten_year)", '<a href="cb:claim/curve_slope#ten_year">4.31%</a>', "Value mismatch"),
    "a stale number in an HTML anchor, in a claim's text": ("BODY", "[4.26%](#ten_year)", '<a href="#ten_year">4.31%</a>', "Value mismatch"),
    "a kind misspelled in an HTML anchor, in a note": ("notes/outlook.md", "[4.26%](cb:claim/curve_slope#ten_year)", '<a href="cb:claims/curve_slope#ten_year">4.26%</a>', "Unknown kind 'claims'"),
}


def _notebook(cell: str) -> str:
    return json.dumps({"cells": [{"cell_type": "markdown", "metadata": {}, "source": [cell]}], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}, indent=1)


def _write(folder, texts: dict) -> None:
    for name, text in {"chartbook.toml": MANIFEST.replace('"BODY"', json.dumps(texts["BODY"])).replace('"TABLE"', json.dumps(texts["TABLE"])),
                       "work.ipynb": _notebook(texts["CELL"]), **{name: text for name, text in texts.items() if "." in name}}.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))

    def made(texts: dict):
        folder = tmp_path / "proj"
        folder.mkdir()
        _write(folder, texts)
        for args in (["init", "--quiet", "-b", "main"], ["add", "-A"], ["commit", "--quiet", "-m", "The paper"]):
            subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *args], cwd=folder, check=True, capture_output=True)
        monkeypatch.chdir(folder)  # each place is named from where the person stands: notes/outlook.md:3
        return folder

    return made


def _run(folder, *arguments):
    return CliRunner().invoke(main, list(arguments), catch_exceptions=False)


def _places(output: str) -> list[str]:
    """Each ``file:line`` a command's text names, in the order it names them, each once."""
    found = re.findall(r"^\s*(?:✗ )?([\w./\-]+\.(?:toml|md|tex|ipynb):\d+): ", output, flags=re.M)
    return list(dict.fromkeys(found))


def test_a_project_with_no_fault_passes_both(project):
    folder = project(RIGHT)
    checked, audited = _run(folder, "run", "--check"), _run(folder, "audit")
    assert checked.exit_code == 0 and "chartbook.toml: OK (" in checked.output, checked.output
    assert audited.exit_code == 0 and "Audit of ann/paper: OK" in audited.output, audited.output


@pytest.mark.parametrize("fault", FAULTS)
def test_the_audit_and_the_check_give_one_verdict_at_one_place(project, fault):
    where, right, wrong, said = FAULTS[fault]
    assert right in RIGHT[where], (where, right)
    folder = project({**RIGHT, where: RIGHT[where].replace(right, wrong)})
    checked, audited = _run(folder, "run", "--check"), _run(folder, "audit")
    assert checked.exit_code == 1 and said in checked.output, checked.output
    assert audited.exit_code == 1 and "Audit of ann/paper: FAILED" in audited.output, audited.output
    assert said in audited.output, audited.output
    places = _places(checked.output)
    assert places and _places(audited.output) == places, (checked.output, audited.output)
    file = {"BODY": "chartbook.toml", "TABLE": "chartbook.toml", "CELL": "work.ipynb"}.get(where, where)
    assert all(place.rpartition(":")[0] == file for place in places), places
    # With --json: the check gives each problem with its file and line; the audit fails, and has the same lines of text
    answer = json.loads(_run(folder, "run", "--check", "--json").stdout)
    assert answer["ok"] is False
    lines = {(problem["file"].replace("\\", "/").rpartition("/proj/")[2], problem["line"]) for problem in answer["result"]["problems"]}
    assert {f"{name}:{line}" for name, line in lines} == set(places), (lines, places)
    audit = json.loads(_run(folder, "audit", "--json").stdout)
    assert (audit["ok"], audit["result"]["passed"]) == (False, False), audit
    told = json.dumps(audit["result"], ensure_ascii=False)
    assert all(f"{place}: " in told for place in places), (places, told)


@pytest.mark.parametrize("name, content, why", [
    ("work.ipynb", _notebook("[4.31%](cb:claim/curve_slope#ten_year)").encode()[:-40], "cannot be read, so its links and numbers are not checked: it is no whole notebook (JSON)."),
    ("notes/outlook.md", "# Outlook\n\nLe rendement \u00e9tait [4.31%](cb:claim/curve_slope#ten_year).\n".encode("latin-1"), "is not UTF-8 text (invalid continuation byte at byte 24), so its links and numbers are not checked. Save it as UTF-8."),
    ("README.md", "R\u00e9sum\u00e9: [4.31%](cb:claim/curve_slope#ten_year)\n".encode("latin-1"), "is not UTF-8 text (invalid continuation byte at byte 1), so its links and numbers are not checked. Save it as UTF-8."),
    ("docs_src/site/more.md", "R\u00e9sum\u00e9\n".encode("latin-1"), "is not UTF-8 text (invalid continuation byte at byte 1), so its links and numbers are not checked. Save it as UTF-8."),
])
def test_a_page_that_cannot_be_read_fails_both(project, name, content, why):
    """A notebook cut short, or a note in another encoding, was passed over: its stale number was checked by nothing, and both commands said OK."""
    folder = project(RIGHT)
    (folder / name).write_bytes(content)
    for command in (("run", "--check"), ("audit",)):
        ran = _run(folder, *command)
        flat = " ".join(ran.output.split())
        assert ran.exit_code == 1 and flat.count(why) == 1 and name in flat, ran.output
        # One fault is one problem: a note that is not UTF-8 text was counted twice, in two wordings
        assert "1 problem " in ran.output and flat.count("are not checked") == 1, ran.output


@pytest.mark.parametrize("name, kind", [("outlook.pdf", "a PDF"), ("outlook.docx", "a Word file")])
def test_a_pdf_or_a_word_file_declared_as_a_note_is_told_where_it_goes(project, name, kind):
    """It said to save the PDF as UTF-8."""
    folder = project(RIGHT)
    (folder / "notes" / name).write_bytes(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    manifest = folder / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + f'\n[notes.pdf]\nname = "The PDF"\npath = "notes/{name}"\n', encoding="utf-8", newline="\n")
    ran = _run(folder, "run", "--check")
    said = f"notes/{name}: [notes.pdf] path: is {kind}, and only Markdown and notebooks are read, so its links and numbers are not checked. Declare it under [files]."
    assert ran.exit_code == 1 and said in " ".join(ran.output.split()) and "UTF-8" not in ran.output, ran.output
