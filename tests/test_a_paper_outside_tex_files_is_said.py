"""A paper that git tracks, with citations, that ``tex_files`` does not reach fails: its numbers look checked, and are not.

A person wrote ``paper/outlook.tex`` with two ``\\cbcheck`` citations,
committed it, declared it under ``[files.paper]``, and never wrote
``tex_files``. Every command said OK of two numbers nobody had looked at.
Beside each case stands what is like it and is right: a file that one of
``tex_files`` reads in, a draft git does not track, a file that only
defines the macro or has it in a comment, the file ``chartbook export
tex`` writes, a project that is not in git.
"""

from __future__ import annotations

import json
import subprocess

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
        'To check it, under [project] in chartbook.toml: tex_files = ["paper/main.tex", "paper/outlook.tex"]',
        "paper/slides.tex:3: 2 \\cbcheck and \\cbval citations here are not checked: the file is not in tex_files, and no file there reads it in. "
        'To check them, under [project] in chartbook.toml: tex_files = ["paper/main.tex", "paper/slides.tex"]',
    ], checked.output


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
        "The citations in paper/outlook.tex are not checked, since it is not in tex_files, and the snapshot has their numbers as written.\n"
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
