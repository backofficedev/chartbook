"""What a paper reads in and the build has not written yet is said once: the cause, a few of the files, and the one line that builds.

In a fresh clone ``chartbook audit`` printed two lines for each ``\\input``
of a file the build writes, six times the same advice. ``audit``,
``run --check`` and ``claims check-tex`` say it in the same words, once;
``--json`` lists a text for each of them. What is of another cause (a path
made of a macro, a file outside the project) is said for each, as before.
"""

from __future__ import annotations

import json
import warnings

import pytest

from chartbook import check
from chartbook.manifest import load_manifest
from chartbook.missing import _quoted
from tests.test_a_number_that_looks_linked_is_checked import _put, _run
from tests.test_a_paper_outside_tex_files_is_said import ASSEMBLED_MANIFEST, _commit, _git, _write

NAMES = ["sections_01", "sections_02", "t1", "t2", "t3", "t4"]
COMMANDS = [("run", "--check"), ("audit",), ("claims", "check-tex")]
IDS = ["run --check", "audit", "claims check-tex"]
SIX = (
    "paper.tex reads in 6 files that git ignores and the build has not written yet, so their citations are unchecked: "
    "_output/sections_01.tex, _output/sections_02.tex, _output/t1.tex, _output/t2.tex and 2 more."
)


def _paper(names) -> str:
    return "\\documentclass{article}\n\\begin{document}\n" + "".join(f"\\input{{{name}}}\n" for name in names) + "\\end{document}\n"


@pytest.fixture()
def fresh(tmp_path, monkeypatch):
    """A clone not built yet: its paper reads in six files that the build writes."""
    base = tmp_path.resolve() / "a clone"
    _write(base / "chartbook.toml", ASSEMBLED_MANIFEST)
    _write(base / "README.md", "# Outlook\n")
    _write(base / ".gitignore", "_output/\n")
    _write(base / "build.py", "print('built')\n")
    _write(base / "paper.tex", _paper(f"_output/{name}" for name in NAMES))
    _git(base, "init", "-q")
    _commit(base)
    monkeypatch.chdir(base)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    return base


def _said(*words) -> list[str]:
    """What a command prints to a person, each line without its indent and the mark before it."""
    ran = _run(*words)
    assert ran.exit_code == 0, ran.output
    return [line.strip().removeprefix("Warning: ").removeprefix("Note: ").removeprefix("! ") for line in ran.output.splitlines()]


def _noted(*words) -> list[str]:
    """The texts of ``--json`` that are of an ``\\input``."""
    answer = json.loads(_run(*words, "--json").stdout)
    return [text for text in answer["warnings"] if "\\input" in text or "reads in" in text]


@pytest.mark.parametrize("words", COMMANDS, ids=IDS)
def test_six_files_not_written_yet_are_one_cause_and_one_line_to_type(fresh, words):
    said = _said(*words)
    at = said.index(SIX)
    assert said[at + 1 : at + 3] == ["To build:", "chartbook run"], said
    assert sum("unchecked" in line for line in said) == 1 and said.count("chartbook run") == 1, said
    assert not any("export tex" in line or "\\input" in line for line in said), said


@pytest.mark.parametrize("words", COMMANDS, ids=IDS)
def test_json_has_each_of_them_with_its_file_and_line(fresh, words):
    assert _noted(*words) == [
        f"paper.tex:{number}: \\input{{_output/{name}}} names _output/{name}.tex, which git ignores and the build has not written yet, "
        "so its citations are unchecked. To build: `chartbook run`"
        for number, name in enumerate(NAMES, start=3)
    ]


@pytest.mark.parametrize("words", COMMANDS, ids=IDS)
def test_one_file_is_said_with_its_line(fresh, words):
    _write(fresh / "paper.tex", _paper(["_output/t1"]))
    said = _said(*words)
    at = said.index(
        "paper.tex:3: \\input{_output/t1} names _output/t1.tex, which git ignores and the build has not written yet, so its citations are unchecked."
    )
    assert said[at + 1 : at + 3] == ["To build:", "chartbook run"], said


@pytest.mark.parametrize("words", COMMANDS, ids=IDS)
def test_from_another_folder_the_line_names_the_project(fresh, words, monkeypatch):
    monkeypatch.chdir(fresh.parent)
    said = _said(*words, "--project-dir", str(fresh))
    assert f"chartbook run --project-dir {_quoted(fresh)}" in said and "chartbook run" not in said, said


@pytest.mark.parametrize("words", COMMANDS, ids=IDS)
def test_with_no_build_script_no_run_is_the_line_to_type(fresh, words):
    """`chartbook run` would write nothing: what writes such a file is said, once for them all, and with its path for one."""
    _put(fresh / "chartbook.toml", '[scripts]\nbuild = "python build.py"\n', "")
    _commit(fresh)
    said = _said(*words)
    assert SIX.replace("the build has not written yet", "are not there yet") in said and "chartbook run" not in said, said
    (advice,) = [line for line in said if "export tex" in line]
    assert advice.startswith("chartbook.toml has no [scripts] build that would write them. "), advice
    assert len(_noted(*words)) == 6
    _write(fresh / "paper.tex", _paper(["_output/t1"]))
    assert "`chartbook export tex _output/t1.tex`" in " ".join(_said(*words))


@pytest.mark.parametrize("words", COMMANDS, ids=IDS)
def test_what_is_of_another_cause_is_said_for_itself(fresh, words):
    """A path made of a macro and a file outside the project: no build writes them, and each is said as it is."""
    _write(fresh.parent / "shared.tex", "Shared.\n")
    _write(fresh / "paper.tex", _paper(["_output/t1", "\\Out/t9", "../shared.tex", "_output/t2"]))
    said = _said(*words)
    assert "paper.tex reads in 2 files that git ignores and the build has not written yet, so their citations are unchecked: _output/t1.tex, _output/t2.tex." in said, said
    whole = " ".join(said)
    assert "paper.tex:4: \\input{\\Out/t9} has a path made of a macro, which is not followed" in whole, said
    assert "paper.tex:5: \\input{../shared.tex} names a file outside the project, which is never read, so its citations are unchecked." in whole, said
    assert len(_noted(*words)) == 4


@pytest.mark.parametrize("words", COMMANDS, ids=IDS)
def test_with_no_git_a_name_may_be_misspelled_and_that_is_said(tmp_path, monkeypatch, words):
    base = tmp_path.resolve() / "q"
    _write(base / "chartbook.toml", ASSEMBLED_MANIFEST)
    _write(base / "README.md", "# Outlook\n")
    _write(base / "paper.tex", _paper(["_output/t1", "_output/t2"]))
    monkeypatch.chdir(base)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.resolve()))
    said = _said(*words)
    at = said.index("paper.tex reads in 2 files that are not there yet, so their citations are unchecked: _output/t1.tex, _output/t2.tex.")
    assert said[at + 1 : at + 3] == ["To build, where the build writes them (else correct the paths):", "chartbook run"], said


def test_a_run_whose_build_did_not_write_them_does_not_say_to_run_again(fresh):
    ran = _run("run")
    assert ran.exit_code == 0 and "Built acme/outlook." in ran.output, ran.output
    assert SIX.replace("the build has not written yet", "the build did not write") in ran.output, ran.output
    lines = [line.strip() for line in ran.output.splitlines()]
    assert "Have the build script write them, or correct the paths." in lines and "chartbook run" not in lines, ran.output
    noted = _noted("run")
    assert len(noted) == 6 and noted[0] == (
        "acme/outlook: paper.tex:3: \\input{_output/sections_01} names _output/sections_01.tex, which git ignores and the build did not write, "
        "so its citations are unchecked. Have the build script write it, or correct the path."
    ), noted


def test_the_warning_itself_carries_each(fresh):
    """What `check_claims` warns is one warning, for a program too, with the list."""
    with warnings.catch_warnings(record=True) as heard:
        warnings.simplefilter("always")
        assert check.check_claims(load_manifest(fresh), fresh, allow_untracked=True) == []
    (one,) = [found.message for found in heard if isinstance(found.message, check.UnreadInputs)]
    assert str(one).startswith(SIX) and len(one.each) == 6
