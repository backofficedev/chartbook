"""A number that is typed and not linked is held to nothing: ``chartbook claims unlinked`` lists the ones that sit beside a cited value.

After a refresh of the data every linked number of a paper was named and
corrected, and a section title kept ``95.2 basis points`` while the checked
value in the paragraph below became 94.8. The command reads what the check
reads and lists such a number, by file and line, with the citation it is
beside. It is a report: it ends with 0 whatever it finds, and no other
command says a word of it.
"""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from chartbook import claims, crosslinks, unlinked
from chartbook.cli import main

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
body = "The ten-year was [4.26%](#ten_year), a slope of [95.2 basis points](#slope). A slope of 95.2 basis points is steep."

[claims.curve.data]
ten_year = { value = 4.2631, unit = "pct" }
slope = { value = 95.19, unit = "bps" }
r2 = 0.4213
"""

NOTE = """\
# Outlook for 2026

The slope was [95.2 basis points](cb:claim/curve#slope) on December 31, 2025.

## A slope of 95.2 basis points

History: about 110 basis points on average, and 250 bps in 2010.
See Table 2 and Section 3.1, and `95.2 basis points` in code, $95.2$ in mathematics,
<https://example.org/95.2%> and [95.2 basis points](https://example.org) in a link.

| Year | Slope |
|---|---|
| 2024 | 94.9 bps |
| 2025 | 95.2 bps |
"""

PAPER = r"""\documentclass[11pt]{article}
\usepackage[margin=1.25in]{geometry}
\begin{document}
\section{A slope of 95.2 basis points}
\label{sec:95.2}
The slope was \cbcheck{95.2 basis points}{claim/curve\#slope}, see Section~\ref{sec:95.2}
and \url{https://example.org/95.2}, with $R^2 = 0.42$ and 2.7\% inflation in 2025.
% a comment with 95.2 basis points
\begin{equation}
  s = 95.2
\end{equation}
\includegraphics[width=0.85\textwidth]{curve.pdf}
About 96 basis points a year before.
\end{document}
"""


@pytest.fixture()
def project(tmp_path, monkeypatch):
    base = tmp_path.resolve() / "p"
    (base / "notes").mkdir(parents=True)
    (base / "chartbook.toml").write_text(MANIFEST, encoding="utf-8", newline="\n")
    (base / "notes" / "outlook.md").write_text(NOTE, encoding="utf-8", newline="\n")
    (base / "paper.tex").write_text(PAPER, encoding="utf-8", newline="\n")
    monkeypatch.chdir(base)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    return base


def _run(*words):
    return CliRunner().invoke(main, ["claims", "unlinked", *words])


def _listed(*words) -> list[str]:
    """Each line that names a place in a file, up to the citation's name."""
    said = _run(*words)
    assert said.exit_code == 0, said.output
    return [line.split(" on line ")[0].split(", stored ")[0] for line in said.output.splitlines() if ": " in line and line[:1] not in ("N", "W") and ":" in line.split(" ")[0]]


def test_a_number_typed_again_without_its_link_is_listed_in_the_order_of_the_files(project):
    assert _listed() == [
        "chartbook.toml:12: 95.2 basis points: written as acme/p:claim/curve#slope",
        "notes/outlook.md:5: 95.2 basis points: written as acme/p:claim/curve#slope",
        "notes/outlook.md:14: 95.2 bps: written as acme/p:claim/curve#slope",
        "paper.tex:4: 95.2 basis points: written as claim/curve#slope",
        "paper.tex:13: 96 basis points: close to claim/curve#slope",
    ]
    said = _run().output
    assert "notes/outlook.md:5: 95.2 basis points: written as acme/p:claim/curve#slope on line 3, stored 95.19 bps" in said
    assert "5 numbers typed without a link beside a cited value (3 files read, 4 cited numbers)." in said


def test_after_a_refresh_the_number_that_stayed_is_listed_beside_the_new_value(project):
    """The data moves, the linked numbers are corrected, the check passes: the title still says 95.2."""
    for name in ("chartbook.toml", "notes/outlook.md", "paper.tex"):
        text = (project / name).read_text(encoding="utf-8")
        text = text.replace("value = 95.19", "value = 94.83").replace("[95.2 basis points](", "[94.8 basis points](")
        (project / name).write_text(text.replace("\\cbcheck{95.2 basis points}", "\\cbcheck{94.8 basis points}"), encoding="utf-8", newline="\n")
    checked = CliRunner().invoke(main, ["run", "--check"])
    assert "mismatch" not in checked.output, checked.output
    said = _run().output
    assert "paper.tex:4: 95.2 basis points: close to claim/curve#slope on line 6, stored 94.83 bps" in said
    assert "chartbook.toml:12: 95.2 basis points: close to acme/p:claim/curve#slope on line 12, stored 94.83 bps" in said
    assert "notes/outlook.md:5: 95.2 basis points: close to acme/p:claim/curve#slope on line 3, stored 94.83 bps" in said


def test_all_lists_every_number_with_a_unit_or_decimals_and_never_a_year_a_part_code_or_a_link(project):
    every = _listed("--all")
    assert "notes/outlook.md:7: 110 basis points" in every and "notes/outlook.md:7: 250 bps" in every
    assert "paper.tex:7: 2.7\\%" in every
    assert "notes/outlook.md:13: 94.9 bps" in every
    assert len(every) == 9, every
    typed = [line.split(": ")[1] for line in every]
    assert sorted(set(typed)) == ["110 basis points", "2.7\\%", "250 bps", "94.9 bps", "95.2 basis points", "95.2 bps", "96 basis points"]
    assert "9 numbers typed without a link, 5 beside a cited value (3 files read)." in _run("--all").output


@pytest.mark.parametrize("text", [
    "In 2025, on December 31, 2025 and 2025-12-31.", "See Table 2, Figure 3, Section 3.1 and page 12.", "Version 1.4.2 of Python 3.12.",
    "Code `4.26%` here.", "Mathematics $4.26$ here.", "A link [4.26%](https://example.org/4.26) here.", "<https://example.org/4.26%>",
    "![4.26%](curve-4.26.png)", "```\n4.26%\n```", "The 10-year yield and COVID-19.", "## 3.1 Results", "[4.26%](cb:claim/curve#ten_year)",
    "<!-- 4.26% -->", ":width: 80%",
])
def test_what_is_no_typed_quantity_is_never_a_number_of_a_page(text):
    assert unlinked.numbers_in(crosslinks.prose_alone(text)) == []


@pytest.mark.parametrize("text", [
    r"\label{sec:4.26} and \ref{tab:4.26}", r"\url{https://example.org/4.26}", r"$y = 4.26$ and \(4.26\%\)", "\\[\n4.26\n\\]",
    "\\begin{align*}\n4.26\n\\end{align*}", r"\includegraphics[width=0.85\textwidth]{f-4.26.pdf}", r"\vspace{1.5em} \\[2.5ex]",
    r"\cbcheck{4.26\%}{claim/curve\#ten_year} \cbval{claim/curve}{ten_year}", "% 4.26\\%\n", "\\iffalse 4.26\\% \\fi", r"\cite{smith2025} in 2025",
    r"Table~2 and Section 3.1", "\\documentclass[11pt]{article}\n\\setlength{\\parskip}{0.5em}\n\\begin{document}\n\\begin{tabular}{p{3.5cm}r}\\end{tabular}",
    "\\begin{verbatim}\n4.26%\n\\end{verbatim}", r"\verb|4.26\%|",
])
def test_what_is_no_typed_quantity_is_never_a_number_of_a_paper(text):
    assert unlinked.numbers_in(claims.tex_prose(text), latex=True) == []


@pytest.mark.parametrize("text, latex, typed", [
    ("A slope of 95.2 basis points.", False, ["95.2 basis points"]), ("Up 4.26% and -0.3 pp, or $1.9T.", False, ["4.26%", "-0.3 pp", "$1.9T"]),
    ("Over 1,250 days at 0.42.", False, ["1,250 days", "0.42"]), (r"\section{A slope of 95.2~basis points}", True, ["95.2~basis points"]),
    (r"At 4.26\% and \$1.9T\footnote{Or 25\,bps.}", True, [r"4.26\%", r"\$1.9T", r"25\,bps"]), ("From 3.78% to 4.74%.", False, ["3.78%", "4.74%"]),
])
def test_a_quantity_is_read_with_its_sign_and_unit_where_it_stands(text, latex, typed):
    prose = claims.tex_prose(text) if latex else crosslinks.prose_alone(text)
    assert len(prose) == len(text)
    assert [text[start:end] for start, end, _ in unlinked.numbers_in(prose, latex=latex)] == typed


def test_a_cell_of_a_table_sits_beside_a_citation_only_where_it_is_written_the_same(project):
    """A column sets like beside like: 94.9 bps of another year is near the cited slope, and is not listed for it."""
    listed = _listed()
    assert any(line.startswith("notes/outlook.md:14: 95.2 bps") for line in listed)
    assert not any("94.9" in line for line in listed)


def test_a_number_with_another_unit_or_far_from_every_citation_is_not_listed(project):
    listed = "\n".join(_listed())
    assert "110 basis points" not in listed and "250 bps" not in listed and "2.7" not in listed


def test_it_ends_with_0_and_says_none_plainly(project):
    (project / "notes" / "outlook.md").write_text("# Outlook\n\nThe slope was [95.2 basis points](cb:claim/curve#slope).\n", encoding="utf-8", newline="\n")
    said = _run("notes/outlook.md")
    assert said.exit_code == 0
    assert said.output == "None: no number typed without a link sits beside a cited value (1 file read, 1 cited number).\n"
    every = _run("notes/outlook.md", "--all")
    assert every.exit_code == 0 and every.output == "None: no number is typed without a link (1 file read, 1 cited number).\n"


def test_with_files_only_those_are_listed(project):
    assert [line.split(":")[0] for line in _listed("paper.tex")] == ["paper.tex", "paper.tex"]
    assert [line.split(":")[0] for line in _listed("chartbook.toml", "notes/outlook.md")] == ["chartbook.toml", "notes/outlook.md", "notes/outlook.md"]


def test_a_latex_file_the_manifest_does_not_name_is_read_and_another_file_is_refused(project):
    (project / "draft.tex").write_text("A slope of 95.2 basis points, linked: \\cbcheck{95.2 basis points}{claim/curve\\#slope}.\n", encoding="utf-8", newline="\n")
    assert _listed("draft.tex") == ["draft.tex:1: 95.2 basis points: written as claim/curve#slope"]
    (project / "draft.md").write_text("A slope of 95.2 basis points.\n", encoding="utf-8", newline="\n")
    said = _run("draft.md")
    assert said.exit_code == 1
    assert "draft.md is no file whose numbers are checked" in said.output and "[notes.NAME]" in said.output
    assert _run("nothing.md").exit_code == 2


def test_in_json_each_number_has_its_place_and_the_citation_it_is_beside(project):
    said = CliRunner().invoke(main, ["claims", "unlinked", "--all", "--json"])
    answer = json.loads(said.stdout)
    assert said.exit_code == 0 and answer["ok"] is True
    result = answer["result"]
    assert list(result) == ["unlinked", "read_files", "cited_count"]
    assert result["read_files"] == [str(project / "chartbook.toml"), str(project / "notes" / "outlook.md"), str(project / "paper.tex")]
    title = next(one for one in result["unlinked"] if one["file"] == str(project / "paper.tex") and one["line"] == 4)
    assert title == {
        "file": str(project / "paper.tex"), "line": 4, "position": 21, "section": "tex", "typed": "95.2 basis points",
        "beside": {
            "ref": "claim/curve#slope", "cited": "95.2 basis points", "file": str(project / "paper.tex"), "line": 6,
            "stored_value": 95.19, "stored_unit": "bps", "as_cited": True,
        },
    }
    # The place is where the number starts on its line, in a manifest too
    in_manifest = next(one for one in result["unlinked"] if one["file"] == str(project / "chartbook.toml"))
    line = MANIFEST.splitlines()[in_manifest["line"] - 1]
    assert line[in_manifest["position"] - 1:].startswith("95.2 basis points is steep") and in_manifest["section"] == "claims.curve"
    far = next(one for one in result["unlinked"] if one["typed"] == "250 bps")
    assert far["beside"] is None


def test_no_other_command_says_a_word_of_it(project):
    """The report is asked for, never pushed: the check and the audit are as they were."""
    for words in (["run", "--check"], ["audit"]):
        said = CliRunner().invoke(main, words).output
        assert "claims unlinked" not in said and "without a link" not in said, said
