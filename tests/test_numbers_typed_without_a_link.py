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

import re
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import claims, crosslinks, units, unlinked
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
    return [line.split(", now ")[0].replace("[claims.curve] body: ", "") for line in said.output.splitlines() if ":" in line.split(" ")[0] and line[0] != "N"]


def test_a_number_typed_again_without_its_link_is_listed_in_the_order_of_the_files(project):
    assert _listed() == [
        "chartbook.toml:12: 95.2 basis points: matches claim/curve#slope",
        "notes/outlook.md:5: 95.2 basis points: matches claim/curve#slope",
        "notes/outlook.md:14: 95.2 bps: matches claim/curve#slope",
        "paper.tex:4: 95.2 basis points: matches claim/curve#slope",
        "paper.tex:13: 96 basis points: differs from claim/curve#slope",
    ]
    said = _run().output
    assert "chartbook.toml:12: [claims.curve] body: 95.2 basis points: matches claim/curve#slope, now 95.19 bps (linked on line 12)\n" in said
    assert "notes/outlook.md:5: 95.2 basis points: matches claim/curve#slope, now 95.19 bps (linked on line 3)\n" in said
    assert "5 numbers typed without a link beside a cited value: 1 differs from it (3 files read, 4 cited numbers)." in said


def test_a_stored_value_is_shown_without_the_noise_of_binary_arithmetic(project):
    toml = project / "chartbook.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("95.19", "95.19000000000001", 1), encoding="utf-8", newline="\n")
    said = _run().output
    assert "now 95.19 bps" in said and "000000" not in said, said


def test_after_a_refresh_the_number_that_stayed_is_listed_beside_the_new_value(project):
    """The data moves, the linked numbers are corrected, the check passes: the title still says 95.2."""
    for name in ("chartbook.toml", "notes/outlook.md", "paper.tex"):
        text = (project / name).read_text(encoding="utf-8")
        text = text.replace("value = 95.19", "value = 94.83").replace("[95.2 basis points](", "[94.8 basis points](")
        (project / name).write_text(text.replace("\\cbcheck{95.2 basis points}", "\\cbcheck{94.8 basis points}"), encoding="utf-8", newline="\n")
    checked = CliRunner().invoke(main, ["run", "--check"])
    assert "the text says" not in checked.output, checked.output
    said = _run().output
    assert "paper.tex:4: 95.2 basis points: differs from claim/curve#slope, now 94.83 bps (linked on line 6)" in said
    assert "chartbook.toml:12: [claims.curve] body: 95.2 basis points: differs from claim/curve#slope, now 94.83 bps (linked on line 12)" in said
    assert "notes/outlook.md:5: 95.2 basis points: differs from claim/curve#slope, now 94.83 bps (linked on line 3)" in said


def test_before_the_linked_numbers_are_corrected_a_copy_is_listed_however_far_the_value_moved(project):
    text = (project / "chartbook.toml").read_text(encoding="utf-8")
    (project / "chartbook.toml").write_text(text.replace("value = 95.19", "value = 140.2"), encoding="utf-8", newline="\n")
    assert "paper.tex:4: 95.2 basis points: differs from claim/curve#slope, now 140.2 bps (linked on line 6)\n" in _run().output


def test_a_number_is_set_beside_the_citation_written_to_its_places(project):
    """The table of the paper cites the slope as 95, and the text as 94.8: a stale 95.2 is a copy of the second."""
    paper = r"The table: \cbcheck{95}{claim/curve\#slope}." + "\n" + r"The slope: \cbcheck{95.2 bps}{claim/curve\#slope}." + "\n\n" + r"Up from 95.4 bps and near 96 bps."
    (project / "paper.tex").write_text(paper, encoding="utf-8", newline="\n")
    said = _run("paper.tex").output
    assert "2 differ from it (1 file read, 2 cited numbers)." in said
    assert "paper.tex:4: 95.4 bps: differs from claim/curve#slope, now 95.19 bps (linked on line 2)\n" in said
    assert "paper.tex:4: 96 bps: differs from claim/curve#slope, now 95.19 bps (linked on line 1)\n" in said


def test_a_number_written_as_a_citation_is_beside_that_one_and_not_beside_a_nearer_value(project):
    """The slope has moved to 140 and its citations still say 95.2, as the copy does; another value of 95.21 is no reason to name that one."""
    manifest = (project / "chartbook.toml").read_text(encoding="utf-8").replace("value = 95.19", "value = 140.2").replace("r2 = 0.4213", 'r2 = 0.4213\nold = { value = 95.21, unit = "bps" }')
    (project / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
    note = "Then [95.21 bps](cb:claim/curve#old), now [95.2 bps](cb:claim/curve#slope).\n\nAt 95.2 bps, and [7.1 bps](cb:claim/gone#x) or 7.1 bps.\n"
    (project / "notes" / "outlook.md").write_text(note, encoding="utf-8", newline="\n")
    assert _listed("notes/outlook.md")[-1:] == ["notes/outlook.md:3: 95.2 bps: differs from claim/curve#slope"]
    assert "Warning: 1 citation has no stored value, so no number is set beside it." in _run("notes/outlook.md").output


def _rides(project, text, stored="-12.2"):
    """The paper *text* beside a linked change of -12.2%, and what is listed of it."""
    toml = project / "chartbook.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("r2 = 0.4213", f'change = {{ value = {stored}, unit = "pct" }}'), encoding="utf-8", newline="\n")
    (project / "paper.tex").write_text(text, encoding="utf-8", newline="\n")
    return _run("paper.tex").output


def test_a_fall_written_in_words_is_a_copy_of_the_number_with_its_minus(project):
    """"Rides fell by 12.2%" is -12.2, linked once: when the data moved to +9.6 the copy was not listed."""
    paper = r"\section{Rides fell by 12.2\%}" + "\n" + r"The change is \cbcheck{-12.2\%}{claim/curve\#change}." + "\n"
    assert r"paper.tex:1: 12.2\%: matches claim/curve#change, now -12.2 pct (linked on line 2 as -12.2\%, with the other sign)" in _rides(project, paper)


@pytest.mark.parametrize("stored", ["9.6", "12.2", "-15.0"])
def test_a_fall_written_in_words_differs_once_the_data_moves(project, stored):
    """Also where the size is the same and only the sign moved: it fell no longer."""
    paper = r"\section{Rides fell by 12.2\%}" + "\n" + r"The change is \cbcheck{-12.2\%}{claim/curve\#change}." + "\n"
    said = _rides(project, paper, stored)
    assert rf"paper.tex:1: 12.2\%: differs from claim/curve#change, now {stored} pct (linked on line 2 as -12.2\%, with the other sign)" in said, said


@pytest.mark.parametrize("cited, text", [
    (r"-12.2\%", r"It rose by +12.2\%."),  # a plus is no fall in words
    (r"-12.2\%", r"It fell by 12.3\%."),  # another size
    (r"-12.2\%", r"It fell by 12.2 bps."),
    (r"-12.2\%", r"\begin{tabular}{ll} A & 12.2\% \\ \end{tabular}"),  # the cells of a column are of any sign
], ids=["a plus", "another size", "another unit", "a cell"])
def test_a_number_that_is_no_fall_in_words_is_not_listed_for_its_size(project, cited, text):
    assert "No number typed without a link" in _rides(project, rf"The change is \cbcheck{{{cited}}}{{claim/curve\#change}}. {text}" + "\n")


def test_a_citation_with_the_sign_of_the_number_is_named_before_one_with_the_other(project):
    (project / "paper.tex").write_text(r"\cbcheck{-95.2 bps}{claim/curve\#slope} \cbcheck{95.2 bps}{claim/curve\#slope}, 95.2 bps." + "\n", encoding="utf-8", newline="\n")
    said = _run("paper.tex").output
    assert "95.2 bps: matches claim/curve#slope" in said and "other sign" not in said, said


def test_a_number_written_as_two_citations_names_both_and_first_the_one_it_differs_from(project):
    """Growth of 2.1% and a forecast of 2.1%: after a refresh the title was set beside the forecast alone, which it still matched, or was nearer to."""
    manifest = (project / "chartbook.toml").read_text(encoding="utf-8")
    values = '{ value = 4.2631, unit = "pct" }\ngrowth = { value = -0.35, unit = "pct" }\nnext = { value = NEXT, unit = "pct" }'
    paper = r"""\title{Growth of 2.1\%}
Growth was \cbcheck{2.1\%}{claim/curve\#growth}, and by the forecast \cbcheck{2.1\%}{claim/curve\#next}.

Then \cbcheck{2.1\%}{claim/curve\#growth} again.
"""
    (project / "paper.tex").write_text(paper, encoding="utf-8", newline="\n")
    for forecast, how in (("2.14", "matches"), ("1.94", "differs from")):
        text = manifest.replace('{ value = 4.2631, unit = "pct" }', values.replace("NEXT", forecast))
        (project / "chartbook.toml").write_text(text, encoding="utf-8", newline="\n")
        said = _run("paper.tex").output
        assert (
            f"paper.tex:1: 2.1\\%: differs from claim/curve#growth, now -0.35 pct (linked on line 2); {how} claim/curve#next, now {forecast} pct (linked on line 2)\n"
        ) in said, said
        assert "1 number typed without a link beside a cited value: 1 differs from it" in said
        one, = json.loads(CliRunner().invoke(main, ["claims", "unlinked", "paper.tex", "--json"]).stdout)["result"]["unlinked"]
        assert one["beside"]["ref"] == "acme/p:claim/curve#growth" and not one["beside"]["matches"]
        assert [(other["ref"], other["matches"]) for other in one["also_beside"]] == [("acme/p:claim/curve#next", how == "matches")]


def test_a_citation_with_stars_is_the_number_before_them_and_one_that_cannot_be_read_is_none(project):
    paper = r"\cbcheck{0.42***}{claim/curve\#r2} and \cbcheck{7.1 bps}{claim/gone\#x}." + "\n\nA fit of 0.42, or 7.1 bps.\n"
    (project / "paper.tex").write_text(paper, encoding="utf-8", newline="\n")
    assert _listed("paper.tex")[-1:] == ["paper.tex:3: 0.42: matches claim/curve#r2"]
    assert "Warning: 1 citation has no stored value, so no number is set beside it." in _run("paper.tex").output
    assert "no stored value" not in _run("notes/outlook.md").output  # of the files that are listed


def test_the_lines_are_in_the_order_of_the_file_and_a_file_that_two_entries_declare_is_read_once(project):
    more = "".join(f'\n[tables.{name}]\nname = "{name}"\npath = "{name}.csv"\nkey_col = "k"\ndocs_path = "shared.md"\n' for name in ("a", "b"))
    more += '\n[charts.c]\nname = "C"\npath = "c.html"\ndocs = "A slope of 95.2 bps."\n'
    (project / "chartbook.toml").write_text(MANIFEST + more, encoding="utf-8", newline="\n")
    (project / "shared.md").write_text("At [95.2 bps](cb:claim/curve#slope).\n\nStill 95.2 bps.\n", encoding="utf-8", newline="\n")
    assert "(1 file read, 1 cited number)" in _run("shared.md").output
    listed = [line.split(": ")[0] for line in _listed("shared.md", "chartbook.toml")]
    assert listed == ["chartbook.toml:12", f"chartbook.toml:{len((MANIFEST + more).splitlines())}", "shared.md:3"]


def test_a_unit_on_the_next_line_is_the_unit_of_the_number(project):
    """Text is wrapped where the line is full, and between a number and its unit as anywhere."""
    note = "The slope is [95.2 bps](cb:claim/curve#slope).\n\n> Up to 95.2\n  basis points, or 95.3 basis\npoints.\n\nNo. 95.2\n\nbasis points\n"
    (project / "notes" / "outlook.md").write_text(note, encoding="utf-8", newline="\n")
    assert _listed("notes/outlook.md") == [
        "notes/outlook.md:3: 95.2 basis points: matches claim/curve#slope", "notes/outlook.md:4: 95.3 basis points: differs from claim/curve#slope",
    ]


def test_a_number_with_no_unit_is_near_only_one_with_as_many_decimals(project):
    note = "The fit has [0.42](cb:claim/curve#r2), and 0.43 before; 0.425 of the days, and 0.42 in all.\n"
    (project / "notes" / "outlook.md").write_text(note, encoding="utf-8", newline="\n")
    assert _listed("notes/outlook.md") == ["notes/outlook.md:1: 0.43: differs from claim/curve#r2", "notes/outlook.md:1: 0.42: matches claim/curve#r2"]


def test_a_citation_with_a_scale_is_near_what_it_writes(project):
    note = "In all [380.8 bps](cb:claim/curve#slope?scale=4), up from 379.5 bps, and 95.3 bps a quarter.\n"
    (project / "notes" / "outlook.md").write_text(note, encoding="utf-8", newline="\n")
    assert _run("notes/outlook.md").output.splitlines()[:2] == [
        "notes/outlook.md:1: 379.5 bps: differs from claim/curve#slope, now 95.19 bps (linked on line 1 with ?scale=4)", "",
    ]


def test_a_file_that_the_build_or_an_export_writes_is_not_listed(project):
    """No person typed the numbers of a table the build wrote, nor those of `chartbook export tex`."""
    manifest = (project / "chartbook.toml").read_text(encoding="utf-8") + '\n[tables.fit]\nname = "Fit"\npath = "fit.tex"\n'
    (project / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
    row = "\\begin{tabular}{lr}\nSlope & 95.2 bps \\\\\n\\end{tabular}\n"
    (project / "fit.tex").write_text(row, encoding="utf-8", newline="\n")
    (project / "values.tex").write_text("% Written by `chartbook export tex`: values.\n95.2 bps\n", encoding="utf-8", newline="\n")
    (project / "body.tex").write_text(row, encoding="utf-8", newline="\n")
    paper = PAPER.replace("About 96", "\\input{fit}\n\\input{values}\n\\input{body}\nAbout 96")
    (project / "paper.tex").write_text(paper, encoding="utf-8", newline="\n")
    listed = _listed("paper.tex")
    assert "body.tex:2: 95.2 bps: matches claim/curve#slope" in listed  # typed by hand, and read in
    assert not any(line.startswith(("fit.tex", "values.tex")) for line in listed), listed


def test_a_number_in_a_notebook_and_in_a_text_with_escapes_has_its_line(project):
    cell = {"cell_type": "markdown", "metadata": {}, "source": ["# Slope\n", "At [95.2 bps](cb:claim/curve#slope), \"steep\";\n", "a slope of 95.2 bps.\n", "a \"steep\" one of 95.2 bps.\n"]}
    (project / "nb.ipynb").write_text(json.dumps({"cells": [cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}, indent=1), encoding="utf-8", newline="\n")
    manifest = MANIFEST.replace("A slope of 95.2 basis points is steep.", 'A \\"slope\\" of 95.2 bps is steep.') + '\n[notes.nb]\nname = "Nb"\npath = "nb.ipynb"\n'
    (project / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
    row = 1 + (project / "nb.ipynb").read_text(encoding="utf-8").splitlines().index('    "a slope of 95.2 bps.\\n",')
    result = json.loads(CliRunner().invoke(main, ["claims", "unlinked", "nb.ipynb", "--json"]).stdout)["result"]
    assert [(one["line"], one["position"]) for one in result["unlinked"]] == [(row, 17), (row + 1, None)]
    said = _run("nb.ipynb", "chartbook.toml").output
    assert f"nb.ipynb:{row}: cell[1]: 95.2 bps: matches claim/curve#slope" in said
    assert "chartbook.toml:12: [claims.curve] body: 95.2 bps: matches claim/curve#slope" in said


def test_all_lists_every_number_with_a_unit_or_decimals_and_never_a_year_a_part_code_or_a_link(project):
    every = _listed("--all")
    assert "notes/outlook.md:7: 110 basis points" in every and "notes/outlook.md:7: 250 bps" in every
    assert "paper.tex:7: 2.7\\%" in every
    assert "notes/outlook.md:13: 94.9 bps" in every
    assert len(every) == 9, every
    typed = [line.split(": ")[1] for line in every]
    assert sorted(set(typed)) == ["110 basis points", "2.7\\%", "250 bps", "94.9 bps", "95.2 basis points", "95.2 bps", "96 basis points"]
    assert "9 numbers typed without a link, 5 beside a cited value: 1 differs from it (3 files read, 4 cited numbers)." in _run("--all").output


@pytest.mark.parametrize("text", [
    "In 2025, on December 31, 2025 and 2025-12-31.", "See Table 2, Figure 3, Section 3.1 and page 12.", "Version 1.4.2 of Python 3.12.",
    "Code `4.26%` here.", "Mathematics $4.26$ here.", "A link [4.26%](https://example.org/4.26) here.", "<https://example.org/4.26%>",
    "![The curve](curve?at=4.26)", "```\n4.26%\n```", "The 10-year yield and COVID-19.", "## 3.1 Results", "See Sections 3.1 and 3.2.", "The 2s10s slope.", "On 31.12.2025.", "The v2.5 file.", "<https://example.org/?x=4.26>", "At https://example.org/?x=4.26 now.",
    "[4.26%][source]\n\n[source]: https://example.org", "[4.26%]\n\n[4.26%]: https://example.org", "<td data-x='4.26'>",
    "[4.26%](cb:claim/curve#ten_year)",
    '<a href="cb:claim/curve#ten_year">4.26%</a>', 'At <a href="cb:claim/curve#ten_year"><b>4.26%</b></a> now.', '<a href="https://example.org">4.26%</a>',
    "<!-- 4.26% -->", ":width: 80%",
])
def test_what_is_no_typed_quantity_is_never_a_number_of_a_page(text):
    assert unlinked.numbers_in(crosslinks.prose_alone(text)) == []


@pytest.mark.parametrize("text", [
    r"\label{sec:4.26} and \ref{tab:4.26}", r"\url{https://example.org/4.26}", r"$y = 4.26$ and \(4.26\%\)", "\\[\n4.26\n\\]",
    "\\begin{align*}\n4.26\n\\end{align*}", r"\includegraphics[width=0.85\textwidth]{f-4.26.pdf}", r"\vspace{1.5em} \\[2.5ex]", r"\begin{minipage}{0.48\textwidth} \scalebox{0.85}{x} \renewcommand{\arraystretch}{1.25} \newcommand{\f}[1]{4.26 #1}",
    r"\cbcheck{4.26\%}{claim/curve\#ten_year} \cbval{claim/curve}{ten_year}", "% 4.26\\%\n", "\\iffalse 4.26\\% \\fi", r"\cite{smith2025} in 2025",
    r"Table~2 and Section 3.1", "\\documentclass[11pt]{article}\n\\setlength{\\parskip}{0.5em}\n\\begin{document}\n\\begin{tabular}{p{3.5cm}r}\\end{tabular}",
    "\\begin{verbatim}\n4.26%\n\\end{verbatim}", r"\verb|4.26\%|",
])
def test_what_is_no_typed_quantity_is_never_a_number_of_a_paper(text):
    assert unlinked.numbers_in(claims.tex_prose(text), latex=True) == []


@pytest.mark.parametrize("text, latex, typed", [
    ("A slope of 95.2 basis points.", False, ["95.2 basis points"]), ("Up 4.26% and -0.3 pp, or $1.9T.", False, ["4.26%", "-0.3 pp", "$1.9T"]),
    ("Over 1,250 days at 0.42.", False, ["1,250 days", "0.42"]), ("Up \u00a31.9B and \u20ac2.5B.", False, ["\u00a31.9B", "\u20ac2.5B"]), ("---\ntitle: At 4.26%\n---\n\n[^1]: Or 4.27%.", False, ["4.26%", "4.27%"]),
    (r"\title{A yield of 4.26\%}\begin{document}", True, [r"4.26\%"]), (r"\section{A slope of 95.2~basis points}", True, ["95.2~basis points"]),
    (r"At 4.26\% and \$1.9T\footnote{Or 25\,bps.}", True, [r"4.26\%", r"\$1.9T", r"25\,bps"]), ("![A slope of 95.2 bps](curve.png)", False, ["95.2 bps"]), ("From 3.78% to 4.74%.", False, ["3.78%", "4.74%"]),
    ("A band of 3.78-4.74%.", False, ["3.78", "4.74%"]), (r"A band of 10--15 bps, or $x$ -0.42.", True, ["15 bps", "-0.42"]),
])
def test_a_quantity_is_read_with_its_sign_and_unit_where_it_stands(text, latex, typed):
    prose = claims.tex_prose(text) if latex else crosslinks.prose_alone(text)
    assert len(prose) == len(text)
    assert [text[one.start:one.end] for one in unlinked.numbers_in(prose, latex=latex)] == typed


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
    assert said.output == "No number typed without a link sits beside a cited value (1 file read, 1 cited number).\n"
    every = _run("notes/outlook.md", "--all")
    assert every.exit_code == 0 and every.output == "No number is typed without a link (1 file read, 1 cited number).\n"


def test_with_files_only_those_are_listed(project):
    assert [line.split(":")[0] for line in _listed("paper.tex")] == ["paper.tex", "paper.tex"]
    assert [line.split(":")[0] for line in _listed("chartbook.toml", "notes/outlook.md")] == ["chartbook.toml", "notes/outlook.md", "notes/outlook.md"]


def test_a_latex_file_the_manifest_does_not_name_is_read_and_another_file_is_refused(project):
    (project / "draft.tex").write_text("A slope of 95.2 basis points, linked: \\cbcheck{95.2 basis points}{claim/curve\\#slope}.\n", encoding="utf-8", newline="\n")
    assert "beside a cited value: none differs from it (1 file read, 2 cited numbers)." in _run("draft.tex").output
    assert "(linked on line 1)" in _run("draft.tex").output  # its own, before the one of the paper
    assert "(2 files read, 2 cited numbers)" in _run("draft.tex", "paper.tex").output
    assert _listed("draft.tex") == ["draft.tex:1: 95.2 basis points: matches claim/curve#slope"]
    (project / "draft.md").write_text("A slope of 95.2 basis points.\n", encoding="utf-8", newline="\n")
    said = _run("draft.md")
    assert said.exit_code == 1
    assert "draft.md is no file whose numbers are checked" in said.output and "[notes.NAME]" in said.output
    assert _run("nothing.md").exit_code == 2
    (project / "chartbook.toml").write_text('[project]\nid = "acme/p"\nname = "P"\n', encoding="utf-8", newline="\n")
    assert _run("chartbook.toml").output == "No number typed without a link sits beside a cited value (0 files read, 0 cited numbers).\n"


def test_a_page_that_cannot_be_read_is_named(project):
    """The answer is of the files that were read, and says which was not."""
    manifest = MANIFEST + '\n[notes.nb]\nname = "Nb"\npath = "nb.ipynb"\n\n[notes.old]\nname = "Old"\npath = "old.md"\n'
    (project / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
    (project / "nb.ipynb").write_text('{"cells": [', encoding="utf-8", newline="\n")
    (project / "old.md").write_bytes(b"A slope of 95.2 bps, \xe9.\n")
    (project / "paper.tex").write_bytes(b"%PDF-1.7\x00\x01")
    said = _run()
    assert said.exit_code == 0
    for name in ("nb.ipynb", "old.md", "paper.tex"):
        assert f"Warning: {name} cannot be read, so its numbers are not listed.\n" in said.output
    assert "nb.ipynb cannot be read" in _run("nb.ipynb").output and "old.md" not in _run("nb.ipynb").output


def test_before_the_values_are_there_it_says_that_nothing_could_be_set_beside_them(project):
    """In a clone not built yet it said that no typed number sits beside a cited value, of a page where one does."""
    manifest = MANIFEST + '\n[claims.later]\nname = "Later"\nbody = "It is [1.23%](#x)."\ndata_path = "later.toml"\n\n[notes.new]\nname = "New"\npath = "new.md"\n'
    (project / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
    (project / "new.md").write_text("At 1.23%, or [1.23%](cb:claim/later#x).\n", encoding="utf-8", newline="\n")
    said = _run("new.md")
    assert said.exit_code == 0 and "1 citation has no stored value, so no number is set beside it.\n  Claim 'claim/later' declares data_path, but no file exists at later.toml.\n" in said.output, said.output
    assert "To see each:\n  chartbook run --check\n" in said.output, said.output
    assert "2 citations have no stored value, so no number is set beside them." in _run().output  # the claim's own text has one
    (project / "later.toml").write_text('x = { value = 1.23, unit = "pct" }\n', encoding="utf-8", newline="\n")
    said = _run("new.md")
    assert "no stored value" not in said.output and "new.md:1: 1.23%: matches claim/later#x, now 1.23 pct" in said.output, said.output


def test_a_word_file_is_not_told_to_be_a_note(project):
    (project / "draft.docx").write_bytes(b"PK\x03\x04")
    said = _run("draft.docx")
    assert said.exit_code == 1 and "draft.docx is a Word file" in said.output and "Declare it" not in said.output, said.output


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
            "ref": "acme/p:claim/curve#slope", "cited": "95.2 basis points", "file": str(project / "paper.tex"), "line": 6,
            "stored_value": 95.19, "stored_unit": "bps", "matches": True,
        },
        "also_beside": [],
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


def test_a_number_in_an_html_link_is_a_citation_and_a_copy_of_it_is_beside_it(project):
    """`<a href="cb:...">` is checked as the Markdown link is: its number is no typed one, and a copy typed without it is."""
    note = 'A slope of <a href="cb:claim/curve#slope">95.2 bps</a>.\n\nThat is 95.2 bps again.\n'
    (project / "notes" / "outlook.md").write_text(note, encoding="utf-8", newline="\n")
    assert _listed("notes/outlook.md") == ["notes/outlook.md:3: 95.2 bps: matches claim/curve#slope"]


def test_a_value_that_cannot_be_loaded_is_said_with_its_file(project):
    """"2 citations have no stored value" named no file: which one to put right was for another command to say."""
    toml = project / "chartbook.toml"
    toml.write_text(re.sub(r"(?ms)^\[claims\.curve\.data\].*?(?=^\[|\Z)", "", toml.read_text(encoding="utf-8")).replace(
        "[claims.curve]\n", '[claims.curve]\ndata_path = "claims/curve.toml"\n'), encoding="utf-8", newline="\n")
    (project / "claims").mkdir(exist_ok=True)
    (project / "claims" / "curve.toml").write_text("slope = {", encoding="utf-8", newline="\n")
    said = _run().output
    assert "have no stored value" in said and said.count("claims/curve.toml is not valid TOML") == 1 and "\n  chartbook run --check" in said, said


@pytest.mark.parametrize("content", ["null", "[]", None], ids=["null", "a list", "a folder"])
def test_what_is_no_notebook_is_said(project, content):
    """JSON that is no notebook was read as one with no text, and a folder in its place was passed over."""
    toml = project / "chartbook.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + '\n[notebooks.work]\nname = "Work"\npath = "work.ipynb"\n', encoding="utf-8", newline="\n")
    if content is None:
        (project / "work.ipynb").mkdir()
    else:
        (project / "work.ipynb").write_text(content, encoding="utf-8", newline="\n")
    assert "Warning: work.ipynb cannot be read, so its numbers are not listed." in _run().output
    if content is not None:  # and the check fails it, as one that is cut short
        assert "work.ipynb" in (checked := CliRunner().invoke(main, ["run", "--check"])).output and "no whole notebook" in checked.output, checked.output


def test_the_citations_a_number_may_sit_beside_are_found_by_value():
    """As holding it to each of them finds them, which took half a minute in a project of 800 claims."""
    from pathlib import Path

    written = [f"{sign}{size * near:.{places}f}{unit}" for sign in ("", "-") for size in (0, 1, 9.5, 95) for near in (0.94, 1, 1.05)
               for places in (1, 2) for unit in ("", "%", " bps")]
    pool = [
        unlinked.Cited(Path("a.md"), 1, text, "r", stored * float(number.value), unit, query, number)
        for text in written for number in [units.parse_prose_value(text)]
        for stored, unit, query in ((1, number.unit and number.unit.canonical, None), (1 / 1.05, "bps", None), (7, None, {"scale": "100"}))
    ]
    near, pairs = unlinked._Near(pool), 0
    for number in (one for text in written for one in unlinked.numbers_in(f"was {text} then")):
        for in_table in (False, True):
            beside = [at for at, cited in enumerate(pool) if unlinked._rank(number, in_table, cited)]
            assert [at for at in near.to(number) if unlinked._rank(number, in_table, pool[at])] == beside, number
            pairs += len(beside)
    assert pairs > 500


def test_an_old_number_in_a_title_is_found_before_the_linked_one_is_corrected_and_not_after(tmp_path):
    """Why the order matters that the test below asks of every text that teaches it."""
    (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/n"\n[claims.oil]\nbody = "Oil rose [9.6%](#rise)."\ndata = { rise = { value = 9.6, unit = "pct" } }\n[notes.n]\npath = "n.md"\n', encoding="utf-8")
    note = tmp_path / "n.md"
    note.write_text("# Oil rose 15.0% this year\n\nOil rose [15.0%](cb:claim/oil#rise) in the year.\n", encoding="utf-8")

    def listed() -> list:
        ran = CliRunner().invoke(main, ["claims", "unlinked", "--json", "--project-dir", str(tmp_path)])
        assert ran.exit_code == 0, ran.output
        return json.loads(ran.stdout)["result"]["unlinked"]

    assert len(listed()) == 1
    note.write_text(note.read_text(encoding="utf-8").replace("[15.0%]", "[9.6%]"), encoding="utf-8")
    assert listed() == []


def test_an_old_number_in_the_title_of_a_page_is_found(tmp_path):
    """The `name` of a claim, a note or a chart was not read, with `--all` either: the page said 15.0% on top of 13.0%, and the audit OK."""
    manifest = tmp_path / "chartbook.toml"
    manifest.write_text('''[project]
id = "acme/n"

[claims.oil]
name = "Oil rose 15.0%"
body = "It rose [15.0%](#rise)."
data = { rise = { value = 13.0, unit = "pct" } }

[notes.n]
name = "A rise of 15.0% this year"
path = "n.md"

[notes.area_51]
path = "m.md"
''', encoding="utf-8")
    (tmp_path / "n.md").write_text("# News\n\nOil rose [15.0%](cb:claim/oil#rise).\n", encoding="utf-8")
    (tmp_path / "m.md").write_text("# News\n", encoding="utf-8")
    ran = CliRunner().invoke(main, ["claims", "unlinked", "--json", "--project-dir", str(tmp_path)])
    found = json.loads(ran.stdout)["result"]
    assert [(one["line"], one["typed"], one["beside"]["matches"]) for one in found["unlinked"]] == [(5, "15.0%", False), (10, "15.0%", False)]
    assert found["cited_count"] == 2


@pytest.mark.parametrize("taught_in, begins, ends", [
    ("src/chartbook/skills/SKILL.md", "### When a number in the text is wrong", "### Reviews"),
    ("llms.txt", "### When a number in the text is wrong", "### Reviews"),
    ("llm/llms-full.txt", "### When a number in the text is wrong", "### Reviews"),
    ("src/chartbook/agents_section.md", "**When a number in the text is wrong:**", "\n"),
    ("docs_src/guide/a-whole-paper.md", "(paper-agent)=", "(paper-reviewer)="),
])
def test_an_agent_is_told_to_look_for_the_copies_before_it_corrects_a_number(taught_in, begins, ends):
    """The skill ran it last: the title kept the old number, and every check said OK."""
    text = (Path(__file__).resolve().parents[1] / taught_in).read_text(encoding="utf-8")
    steps = text[text.index(begins):].partition(ends)[0]
    assert 0 < steps.index("chartbook claims unlinked") < steps.index("in place of `cited`")
