"""A paper that git tracks, with citations, that ``tex_files`` does not reach fails: its numbers look checked, and are not.

A person wrote ``paper/outlook.tex`` with two ``\\cbcheck`` citations,
committed it, declared it under ``[files.paper]``, and never wrote
``tex_files``. Every command said OK of two numbers nobody had looked at.
Beside each case stands what is like it and is right: a file that one of
``tex_files`` reads in, a draft git does not track, a file that only
defines the macro or has it in a comment, the file ``chartbook export
tex`` writes, a project that is not in git.

And the sections of a paper that a build puts together: git tracks
``reports/sections/**/*.tex``, the build writes ``_output/sections_01.tex``
of them, which git ignores, and the paper reads that in. Each citation is
checked in the file that was made; a section the build leaves out is said.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tests.test_a_number_that_looks_linked_is_checked import _put, _run

MANIFEST = """\
[project]
id = "acme/outlook"
name = "Outlook"

[files.paper]
name = "The paper"
path = "paper/outlook.tex"

[claims.peak]
name = "Peak"
body = "The peak was [4.31%](#peak)."

[claims.peak.data]
peak = { value = 4.31, unit = "pct" }
low = { value = 1.2, unit = "pct" }
"""
PAPER = """\
\\documentclass{article}
\\begin{document}
The peak was \\cbcheck{0.00\\%}{claim/peak\\#peak},
and the low \\cbcheck{0.00\\%}{claim/peak\\#low}.
\\end{document}
"""
SAID = (
    "paper/outlook.tex:3: 2 \\cbcheck citations here are not checked: the file is not in tex_files, and no file there reads it in. "
    'To check them, under [project] in chartbook.toml: tex_files = ["paper/outlook.tex"]'
)


def _git(folder, *words):
    subprocess.run(["git", "-c", "user.name=Lee", "-c", "user.email=lee@example.invalid", *words], cwd=folder, check=True, capture_output=True)


def _write(path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _commit(folder) -> None:
    _git(folder, "add", "-A")
    _git(folder, "commit", "-qm", "work")


@pytest.fixture()
def project(tmp_path, monkeypatch):
    base = tmp_path.resolve() / "p"
    _write(base / "chartbook.toml", MANIFEST)
    _write(base / "README.md", "# Outlook\n")
    _write(base / "paper" / "outlook.tex", PAPER)
    _git(base, "init", "-q")
    _commit(base)
    monkeypatch.chdir(base)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    return base


def test_a_tracked_paper_that_tex_files_does_not_name_fails_with_the_line_to_write(project):
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and SAID in checked.output.splitlines(), checked.output
    assert "1 problem in paper/outlook.tex." in checked.output, checked.output
    # The line it says, written: the numbers are checked now, and are wrong
    _put(project / "chartbook.toml", 'name = "Outlook"\n', 'name = "Outlook"\ntex_files = ["paper/outlook.tex"]\n')
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "not checked" not in checked.output, checked.output
    assert "paper/outlook.tex:3: \\cbcheck{0.00\\%}{claim/peak#peak}: Value mismatch" in checked.output, checked.output
    assert "2 problems in paper/outlook.tex." in checked.output, checked.output
    _put(project / "paper/outlook.tex", "\\cbcheck{0.00\\%}{claim/peak\\#peak}", "\\cbcheck{4.31\\%}{claim/peak\\#peak}")
    _put(project / "paper/outlook.tex", "\\cbcheck{0.00\\%}{claim/peak\\#low}", "\\cbcheck{1.2\\%}{claim/peak\\#low}")
    checked = _run("run", "--check")
    assert checked.exit_code == 0, checked.output


def test_the_line_to_write_keeps_what_tex_files_has(project):
    """One file, at the line of its first citation, with each macro it uses; the list is whole, so it is pasted over the old one."""
    _write(project / "paper" / "main.tex", "\\documentclass{article}\\begin{document}\n\\cbcheck{4.31\\%}{claim/peak\\#peak}\n\\end{document}\n")
    _write(project / "paper" / "slides.tex", "% the talk\n\nPeak \\cbval{claim/peak}{peak}, low \\cbcheck{1.2\\%}{claim/peak\\#low}.\n")
    _put(project / "chartbook.toml", 'name = "Outlook"\n', 'name = "Outlook"\ntex_files = ["paper/main.tex"]\n')
    _put(project / "paper/outlook.tex", "and the low \\cbcheck{0.00\\%}{claim/peak\\#low}", "and the low 1.2\\%")
    _commit(project)
    checked = _run("run", "--check")
    assert checked.exit_code == 1, checked.output
    said = [line for line in checked.output.splitlines() if "not checked" in line]
    assert said == [
        "paper/outlook.tex:3: 1 \\cbcheck citation here is not checked: the file is not in tex_files, and no file there reads it in. "
        'To check it, under [project] in chartbook.toml: tex_files = ["paper/main.tex", "paper/outlook.tex", "paper/slides.tex"]',
        "paper/slides.tex:3: 2 \\cbcheck and \\cbval citations here are not checked: the file is not in tex_files, and no file there reads it in. "
        'To check them, under [project] in chartbook.toml: tex_files = ["paper/main.tex", "paper/outlook.tex", "paper/slides.tex"]',
    ], checked.output


def test_several_files_are_told_one_line_that_lists_them_all(project):
    """Each said a line with only itself added: pasted one after the other, the second took the first out again. A section that another of them reads in needs no place there."""
    _write(project / "paper" / "slides.tex", "\\cbcheck{1.2\\%}{claim/peak\\#low}\n")
    _write(project / "paper" / "sections" / "intro.tex", "\\cbcheck{1.20\\%}{claim/peak\\#low}\n")
    _put(project / "paper/outlook.tex", "\\end{document}", "\\input{sections/intro}\n\\end{document}")
    _commit(project)
    checked = _run("run", "--check")
    lines = [line.split("in chartbook.toml: ")[1] for line in checked.output.splitlines() if "not checked" in line]
    assert lines == ['tex_files = ["paper/outlook.tex", "paper/slides.tex"]'] * 3, checked.output
    _put(project / "chartbook.toml", 'name = "Outlook"\n', f'name = "Outlook"\n{lines[0]}\n')
    assert "not checked" not in _run("run", "--check").output


def test_a_file_that_one_of_tex_files_reads_in_is_checked_and_not_said(project):
    _write(project / "paper" / "main.tex", "\\documentclass{article}\\begin{document}\n\\input{outlook}\n\\end{document}\n")
    _write(project / "paper" / "outlook.tex", "The peak was \\cbcheck{4.31\\%}{claim/peak\\#peak}.\n")
    _put(project / "chartbook.toml", 'name = "Outlook"\n', 'name = "Outlook"\ntex_files = ["paper/main.tex"]\n')
    _commit(project)
    checked = _run("run", "--check")
    assert checked.exit_code == 0, checked.output
    # ... and is said once the paper no longer reads it in
    _put(project / "paper/main.tex", "\\input{outlook}", "% \\input{outlook}")
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "paper/outlook.tex:1: 1 \\cbcheck citation here is not checked" in checked.output, checked.output


@pytest.mark.parametrize("order", [("paper/main.tex", "paper/sections/results.tex"), ("paper/sections/results.tex", "paper/main.tex")])
def test_a_section_added_as_the_message_says_reads_its_own_inputs_where_the_paper_does(project, order):
    """A paper that reads its sections in by a macro of its own is told to list them. What a section reads in is named from the paper's folder, where LaTeX runs: listed, it failed on a file that is there, and nothing could be typed that passed."""
    _write(project / "paper" / "main.tex", "\\documentclass{article}\n\\newcommand{\\sect}[1]{\\input{sections/#1}}\n\\begin{document}\n\\sect{results}\n\\end{document}\n")
    _write(project / "paper" / "sections" / "results.tex", "The peak was \\cbcheck{4.31\\%}{claim/peak\\#peak}.\n\\input{tables/low}\n")
    _write(project / "paper" / "tables" / "low.tex", "Low & \\cbcheck{1.2\\%}{claim/peak\\#low} \\\\\n")
    (project / "paper" / "outlook.tex").unlink()
    _put(project / "chartbook.toml", 'path = "paper/outlook.tex"', 'path = "paper/main.tex"')
    _put(project / "chartbook.toml", 'name = "Outlook"\n', 'name = "Outlook"\ntex_files = ["paper/main.tex"]\n')
    _commit(project)
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "paper/sections/results.tex:1: 1 \\cbcheck citation here is not checked" in checked.output, checked.output
    _put(project / "chartbook.toml", 'tex_files = ["paper/main.tex"]', f"tex_files = {json.dumps(order)}")
    checked = _run("run", "--check")
    assert checked.exit_code == 0 and "2 \\cbcheck citations" in checked.output, checked.output
    # ... and each is held to its value there, and a file that is in neither folder is still a failure
    _put(project / "paper/tables/low.tex", "1.2\\%", "1.3\\%")
    _put(project / "paper/sections/results.tex", "\\input{tables/low}", "\\input{tables/low}\n\\input{tables/lwo}")
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "paper/tables/low.tex:1: \\cbcheck{1.3\\%}{claim/peak#low}: Value mismatch" in checked.output, checked.output
    assert "\\input{tables/lwo} names paper/tables/lwo.tex, which is not in the project" in checked.output, checked.output


def test_a_document_of_its_own_does_not_read_in_the_files_of_another(project):
    """Slides beside a paper: a name misspelled in the slides is a failure, though the paper's folder has a file of that name."""
    _write(project / "slides" / "talk.tex", "\\documentclass{beamer}\\begin{document}\n\\input{sections/results}\n\\end{document}\n")
    _write(project / "paper" / "sections" / "results.tex", "Nothing.\n")
    _put(project / "chartbook.toml", 'name = "Outlook"\n', 'name = "Outlook"\ntex_files = ["paper/outlook.tex", "slides/talk.tex"]\n')
    checked = _run("run", "--check")
    assert "\\input{sections/results} names slides/sections/results.tex, which is not in the project" in checked.output, checked.output


def test_a_table_in_latex_that_the_manifest_declares_is_checked_and_not_said(project):
    _git(project, "rm", "-q", "paper/outlook.tex")
    _write(project / "tables" / "t.tex", "\\begin{tabular}{l}\n\\cbcheck{4.31\\%}{claim/peak\\#peak}\n\\end{tabular}\n")
    _put(project / "chartbook.toml", "[files.paper]\nname = \"The paper\"\npath = \"paper/outlook.tex\"\n", '[tables.t]\nname = "T"\npath = "tables/t.tex"\n')
    _commit(project)
    checked = _run("run", "--check")
    assert checked.exit_code == 0, checked.output


def test_a_draft_that_git_does_not_track_is_not_said(project):
    _git(project, "rm", "-q", "--cached", "paper/outlook.tex")
    _git(project, "commit", "-qm", "the draft is out of git")
    assert (project / "paper/outlook.tex").is_file()
    checked = _run("run", "--check", "--allow-untracked")
    assert checked.exit_code == 0 and "not checked" not in checked.output, checked.output


def test_a_project_that_is_not_in_git_is_as_it_was(tmp_path, monkeypatch):
    base = tmp_path.resolve() / "q"
    _write(base / "chartbook.toml", MANIFEST)
    _write(base / "README.md", "# Outlook\n")
    _write(base / "paper" / "outlook.tex", PAPER)
    monkeypatch.chdir(base)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.resolve()))  # a scratch folder inside a repository is in none
    checked = _run("run", "--check")
    assert checked.exit_code == 0 and "not checked" not in checked.output, checked.output


def test_what_only_names_the_macro_is_not_a_use_of_it(project):
    """A definition of the macro, a comment, a listing, the file ``chartbook export tex`` writes, a file of bytes, another project's paper."""
    _git(project, "rm", "-q", "paper/outlook.tex")
    _write(project / "paper" / "macros.tex", "\\providecommand{\\cbcheck}[2]{#1}\n\\newcommand{\\cbval}[2]{??}\n\\newcommand{\\chk}[2]{\\cbcheck{#1}{claim/peak\\##2}}\n")
    _write(project / "paper" / "notes.tex", "% \\cbcheck{0.00\\%}{claim/peak\\#peak}\nA peak. % \\cbval{claim/peak}{peak}\n\\iffalse \\cbcheck{0.00\\%}{claim/peak\\#low} \\fi\n")
    _write(project / "paper" / "howto.tex", "\\begin{verbatim}\n\\cbcheck{0.00\\%}{claim/peak\\#peak}\n\\end{verbatim}\nType \\verb|\\cbval{claim/peak}{peak}|.\n")
    (project / "paper" / "bytes.tex").write_bytes(b"\\cbcheck{0.00\\%}{claim/peak\\#peak}\x00\x00\x01")
    _write(project / "sub" / "chartbook.toml", '[project]\nid = "acme/sub"\nname = "Sub"\n')
    _write(project / "sub" / "paper.tex", "\\cbcheck{0.00\\%}{claim/other\\#peak}\n")
    _put(project / "chartbook.toml", "[files.paper]\nname = \"The paper\"\npath = \"paper/outlook.tex\"\n", "")
    exported = _run("export", "tex", "paper/values.tex")
    assert exported.exit_code == 0 and (project / "paper/values.tex").read_text(encoding="utf-8").startswith("% Written by `chartbook export tex`"), exported.output
    _commit(project)
    checked = _run("run", "--check")
    assert checked.exit_code == 0 and "not checked" not in checked.output, checked.output


def test_it_is_an_entry_of_the_problems_in_json_with_a_fault_of_its_own(project):
    (one,) = json.loads(_run("run", "--check", "--json").stdout)["result"]["problems"]
    assert (one["fault"], one["line"], one["section"], one["cited"], one["expected"]) == ("unlisted", 3, "tex", None, None), one
    assert one["file"].replace("\\", "/").endswith("p/paper/outlook.tex") and one["message"] == SAID.split(": ", 1)[1], one


def test_the_audit_lists_it_and_fails(project):
    audited = _run("audit")
    assert audited.exit_code == 1 and f"  ✗ {SAID}" in audited.output.splitlines(), audited.output
    answer = json.loads(_run("audit", "--json").stdout)["result"]
    assert answer["passed"] is False and {"message": SAID} in answer["problems"], answer["problems"]


def test_a_snapshot_warns_of_it(project):
    said = _run("snapshot")
    assert said.exit_code == 0 and "Snapshot made" in said.output, said.output
    assert (
        "Citations in paper/outlook.tex are not checked, since it is not in tex_files, and the snapshot has their numbers as written.\n"
        "To see each:\n  chartbook run --check\n"
    ) in said.output, said.output


def test_a_run_says_it_after_its_build(project, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    _write(project / "build.py", "print('built')\n")
    _put(project / "chartbook.toml", "[files.paper]", '[scripts]\nbuild = "python build.py"\n\n[files.paper]')
    _commit(project)
    ran = _run("run")
    assert ran.exit_code == 1 and SAID in ran.output, ran.output


def test_a_tex_files_that_is_refused_is_the_one_thing_said(project):
    """What tex_files names is not known then: no file is said to be outside it."""
    _put(project / "chartbook.toml", 'name = "Outlook"\n', 'name = "Outlook"\ntex_files = ["../outlook.tex"]\n')
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "tex_files[0] = '../outlook.tex' is not a plain relative path" in checked.output, checked.output
    assert "not checked" not in checked.output and "1 problem in chartbook.toml." in checked.output, checked.output


# --- Sections that a build puts together into the file the paper reads in ---------------------------------------------

ASSEMBLED_MANIFEST = MANIFEST.replace('name = "Outlook"\n', 'name = "Outlook"\ntex_files = ["paper.tex"]\n\n[scripts]\nbuild = "python build.py"\n').replace(
    '[files.paper]\nname = "The paper"\npath = "paper/outlook.tex"\n\n', ""
)
ASSEMBLED_PAPER = "\\documentclass{article}\n\\begin{document}\n\\input{_output/sections_01}\n\\input{_output/sections_02}\n\\end{document}\n"
#: The build: each folder of sections becomes one file, a section whose name begins ``draft_`` left out
ASSEMBLE = """\
from pathlib import Path

here = Path(__file__).resolve().parent
(here / "_output").mkdir(exist_ok=True)
for number, part in enumerate(["intro", "results"], start=1):
    pieces = sorted((here / "reports" / "sections" / part).glob("*.tex"))
    text = "".join(piece.read_text(encoding="utf-8") for piece in pieces if not piece.name.startswith("draft_"))
    (here / "_output" / f"sections_{number:02d}.tex").write_text(text, encoding="utf-8", newline="\\n")
"""
NOT_WRITTEN = "git ignores"


def _assemble(base) -> None:
    subprocess.run([sys.executable, "build.py"], cwd=base, check=True, capture_output=True)


@pytest.fixture()
def assembled(tmp_path, monkeypatch):
    """A paper in ``tex_files`` that reads in two files the build writes from sections git tracks; not built yet."""
    base = tmp_path.resolve() / "a"
    _write(base / "chartbook.toml", ASSEMBLED_MANIFEST)
    _write(base / "README.md", "# Outlook\n")
    _write(base / ".gitignore", "_output/\n")
    _write(base / "build.py", ASSEMBLE)
    _write(base / "paper.tex", ASSEMBLED_PAPER)
    _write(base / "reports/sections/intro/a.tex", "The peak was \\cbcheck{4.31\\%}{claim/peak\\#peak}.\n")
    _write(base / "reports/sections/results/b.tex", "The low was \\cbcheck{1.2\\%}{claim/peak\\#low}, or \\cbval{claim/peak}{low}.\n")
    _git(base, "init", "-q")
    _commit(base)
    monkeypatch.chdir(base)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    return base


def test_sections_that_the_build_put_together_are_checked_in_the_file_made_of_them(assembled):
    """Each citation of a section is in the file that was read: nothing is said of the sections, by any command."""
    _assemble(assembled)
    for words in (("run", "--check"), ("audit",), ("claims", "check-tex")):
        said = _run(*words)
        assert said.exit_code == 0 and "not checked" not in said.output and NOT_WRITTEN not in said.output, (words, said.output)
    assert "chartbook.toml: OK (1 claim, 2 \\cbcheck citations)" in _run("run", "--check").output
    answer = json.loads(_run("run", "--check", "--json").stdout)
    assert answer["ok"] is True and answer["result"]["problems"] == [], answer


def test_a_run_builds_them_and_then_checks_the_whole(assembled):
    ran = _run("run")
    assert ran.exit_code == 0 and "Built acme/outlook." in ran.output and "not checked" not in ran.output, ran.output
    made = _run("snapshot")
    assert made.exit_code == 0 and "Snapshot made" in made.output and "not checked" not in made.output, made.output


def test_before_the_build_no_section_fails_and_the_note_of_the_file_not_written_stands(assembled):
    """What the paper reads is not known whole: the sections may all be in the files that are not there yet."""
    assert not (assembled / "_output").exists()
    for words in (("run", "--check"), ("audit",)):
        said = _run(*words)
        assert said.exit_code == 0 and "not checked" not in said.output, (words, said.output)
        assert NOT_WRITTEN in said.output and "_output/sections_01.tex" in said.output, (words, said.output)
    # ... and a paper of no tex_files beside them is not said either until then: said once the build has run
    _write(assembled / "talk.tex", "Peak \\cbcheck{0.00\\%}{claim/peak\\#peak}.\n")
    _commit(assembled)
    assert _run("run", "--check").exit_code == 0
    _assemble(assembled)
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and [line.split(": ")[0] for line in checked.output.splitlines() if "not checked" in line] == ["talk.tex:1"], checked.output


def test_a_section_that_the_build_leaves_out_fails_once_built_and_only_it_is_named(assembled):
    """One of its two citations is in no file that is read; the other is one that a section in the paper has too."""
    _write(
        assembled / "reports/sections/results/draft_c.tex",
        "Kept out.\nThe peak, again, \\cbcheck{9.99\\%}{claim/peak\\#peak}, the low \\cbcheck{1.2\\%}{claim/peak\\#low}.\n",
    )
    _commit(assembled)
    assert _run("run", "--check").exit_code == 0  # not built yet
    _assemble(assembled)
    said = (
        "reports/sections/results/draft_c.tex:2: 1 \\cbcheck citation here is not checked: the file is not in tex_files, and it is in no file "
        "that is read, as the file's 1 other citation is. "
        'To check it, under [project] in chartbook.toml: tex_files = ["paper.tex", "reports/sections/results/draft_c.tex"]'
    )
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and [line for line in checked.output.splitlines() if "not checked" in line] == [said], checked.output
    assert "1 problem in reports/sections/results/draft_c.tex." in checked.output, checked.output
    (one,) = json.loads(_run("run", "--check", "--json").stdout)["result"]["problems"]
    assert (one["fault"], one["line"], one["message"]) == ("unlisted", 2, said.split(": ", 1)[1]), one
    audited = _run("audit")
    assert audited.exit_code == 1 and f"  ✗ {said}" in audited.output.splitlines(), audited.output
    ran = _run("run")
    assert ran.exit_code == 1 and said in ran.output, ran.output
    # The line it says, written: the number is checked now, and is wrong
    _put(assembled / "chartbook.toml", 'tex_files = ["paper.tex"]', 'tex_files = ["paper.tex", "reports/sections/results/draft_c.tex"]')
    checked = _run("run", "--check")
    assert "not checked" not in checked.output and "draft_c.tex:2: \\cbcheck{9.99\\%}{claim/peak#peak}: Value mismatch" in checked.output, checked.output


def test_a_citation_is_the_same_only_with_the_same_macro_and_the_same_arguments(assembled):
    """Another number written, another part, a query, \\cbval for \\cbcheck: each is a citation that no file read has."""
    _assemble(assembled)
    _write(
        assembled / "reports/notes.tex",
        "\\cbcheck{4.31\\%}{claim/peak\\#peak}\n"  # the same: checked in _output/sections_01.tex
        "\\cbcheck{4.3\\%}{claim/peak\\#peak}\n"
        "\\cbcheck{4.31\\%}{claim/peak\\#peak?tol=0.1}\n"
        "\\cbval{claim/peak}{low}\n"  # the same: in _output/sections_02.tex
        "\\cbval{claim/peak}{peak}\n"
        "\\cbvallink{claim/peak}{low}\n",
    )
    _commit(assembled)
    checked = _run("run", "--check")
    (line,) = [line for line in checked.output.splitlines() if "not checked" in line]
    assert line.startswith(
        "reports/notes.tex:2: 4 \\cbcheck, \\cbval and \\cbvallink citations here are not checked: the file is not in tex_files, and they are in "
        "no file that is read, as the file's 2 other citations are. "
    ), checked.output


def test_a_number_that_is_old_in_the_file_made_of_the_sections_fails_as_any_number_does(assembled):
    _put(assembled / "reports/sections/intro/a.tex", "4.31", "4.13")
    _commit(assembled)
    _assemble(assembled)
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "not checked" not in checked.output, checked.output
    assert "_output/sections_01.tex:1: \\cbcheck{4.13\\%}{claim/peak#peak}: Value mismatch" in checked.output, checked.output
    assert "1 problem in _output/sections_01.tex." in checked.output, checked.output
    # The section corrected and the file made of it not built again: its number is in no file that is read, and is said
    _put(assembled / "reports/sections/intro/a.tex", "4.13", "4.31")
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "reports/sections/intro/a.tex:1: 1 \\cbcheck citation here is not checked" in checked.output, checked.output
    _assemble(assembled)
    assert _run("run", "--check").exit_code == 0


def test_a_misspelled_input_is_the_one_thing_said(assembled):
    """What the paper reads is not known whole: to put the section in tex_files is not what is to be done, but to correct the name."""
    _assemble(assembled)
    _put(assembled / "paper.tex", "\\input{_output/sections_01}\n", "\\input{_output/sections_01}\n\\input{reports/tlak}\n")
    _write(assembled / "reports/talk.tex", "Peak \\cbcheck{0.00\\%}{claim/peak\\#peak}.\n")
    _commit(assembled)
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "paper.tex:4: \\input{reports/tlak} names reports/tlak.tex, which is not in the project" in checked.output, checked.output
    assert "tex_files" not in checked.output and "1 problem in paper.tex." in checked.output, checked.output


def test_a_citation_checked_in_one_pipeline_is_not_checked_in_another(tmp_path, monkeypatch):
    """``claim/peak#peak`` is each pipeline's own claim: that one's paper has it says nothing of the other's, in one check of both."""
    from chartbook import check
    from chartbook.manifest import load_manifest

    root = tmp_path.resolve()
    monkeypatch.setenv("CHARTBOOK_STORE", str(root / "store"))
    pipelines = {}
    for name, value, listed in (("one", "4.31", 'tex_files = ["paper.tex"]\n'), ("two", "7.77", "")):
        base = root / name
        _write(base / "chartbook.toml", MANIFEST.split("[files.paper]")[0].replace("acme/outlook", f"acme/{name}") + listed + "\n"
               f'[claims.peak]\nname = "Peak"\nbody = "At [{value}%](#peak)."\n[claims.peak.data]\npeak = {{ value = {value}, unit = "pct" }}\n')
        _write(base / "paper.tex", "At \\cbcheck{4.31\\%}{claim/peak\\#peak}.\n")
        _git(base, "init", "-q")
        _commit(base)
        pipelines[f"acme/{name}"] = {**load_manifest(base), "pipeline_base_dir": str(base)}
    for order in (pipelines, dict(reversed(pipelines.items()))):
        problems = check.check_claims({"project": {"type": "catalog", "id": "acme/both"}, "pipelines": order}, root)
        assert [(one.file, one.fault) for one in problems] == [(root / "two" / "paper.tex", "unlisted")], problems
