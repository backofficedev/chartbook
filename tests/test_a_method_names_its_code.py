"""Lee approves how the payrolls are made, having read `src/payrolls.py`: once Ana changes that file, Lee is called back and told which.

Naming the code is the project's choice: `code` on an asset's entry, or in
`[project]` for all, as a file, a folder, a glob or a list of them. A
project that names none is told nothing of code. The bank and its reviewers are those of
`test_reviews_of_method_and_text.py`.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest
import tomli
from click.testing import CliRunner

from chartbook import index
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.missing import _quoted
from tests.test_reviews_of_method_and_text import (  # noqa: F401 - outlook and reviewed are fixtures
    at_their_desks, CLAIM, HOLDS, LEE, MANIFEST, NOTE, SAM, TABLE, _commit, _data, _git, _replace, _result, _run, _write, everywhere, outlook, reviewed,
)

LAPSED = {**HOLDS, TABLE: {"method": "out of date"}}


def _names(folder: Path, code: str, table: str = "tables.payrolls") -> Path:
    _replace(folder / "chartbook.toml", f"[{table}]\n", f"[{table}]\ncode = {code}\n")
    return folder


def _line(folder: Path, ref: str = TABLE) -> str:
    """What `chartbook audit` says of *ref*, on its own line."""
    said = _run(folder, "audit", ok=False).output.splitlines()
    return next(line for line in said if ref in line)


@pytest.fixture
def named(outlook) -> Path:  # noqa: F811
    """The table names two files, and Lee approved its method, and the claim's, which names none; Sam and Kim read the texts."""
    _names(outlook, '["src/payrolls.py", "src/pull_*.py"]')
    _write(outlook / "src/pull_jobs.py", "pull = 1\n")
    _commit(outlook)
    for ref, by in ((TABLE, LEE), (CLAIM, LEE), (CLAIM, SAM), (NOTE, ("--verdict", "approved", "--set", "reviewer=kim"))):
        _run(outlook, "review", "add", ref, *by)
    _commit(outlook, "reviewed")
    return outlook


def test_a_file_that_is_named_calls_the_reviewer_back_with_its_name_and_no_other_does(named):
    assert everywhere(named) == HOLDS
    _write(named / "src/settings.py", "YEAR = 2028\n")  # no asset names it
    _data(named, 175000)
    assert everywhere(named) == HOLDS
    _write(named / "src/payrolls.py", "RATE = 2\n")
    assert everywhere(named) == LAPSED
    assert "the review of its method is out of date: src/payrolls.py changed since" in _line(named)


def test_the_audit_of_one_asset_gives_the_line_that_shows_the_change(named):
    review = tomli.loads((named / "reviews/payrolls.toml").read_text(encoding="utf-8"))["review"][0]
    assert review["code_named"] == ["src/payrolls.py", "src/pull_*.py"]
    commit = review["at_commit"]
    assert set(review["reviewed_code"]) == {"src/payrolls.py", "src/pull_jobs.py"}
    _write(named / "src/payrolls.py", "RATE = 2\n")
    said = _run(named, "audit", TABLE, ok=False).output
    line = f"git -C {_quoted(named, batch=False)} diff {commit[:7]} -- src/payrolls.py"
    assert f"To see the change: {line}" in said
    assert "+RATE = 2" in subprocess.run(shlex.split(line), cwd=named.parent, check=True, capture_output=True, text=True).stdout


def test_the_list_shows_what_changed_in_a_note_that_was_signed(named, monkeypatch):
    _replace(named / "notes/outlook.md", "strong", "weak")
    said = CliRunner().invoke(main, ["review", "add", "--set", "reviewer=kim", "--project-dir", str(named)], input="s\n").output
    assert re.search(r"To see the change: git -C .* diff [0-9a-f]{7} -- notes/outlook\.md\n", said), said


def test_a_comment_counts_and_the_line_endings_of_a_windows_checkout_do_not(named):
    code = named / "src/payrolls.py"
    code.write_bytes(b"\xef\xbb\xbf" + code.read_bytes().replace(b"\n", b"\r\n"))
    assert everywhere(named) == HOLDS
    _write(code, "RATE = 1\n# a comment\n")
    assert everywhere(named) == LAPSED


def test_a_file_that_comes_or_goes_is_named(named):
    _write(named / "src/pull_new.py", "pull = 2\n")
    assert "its method is out of date: src/pull_new.py was added" in _line(named)
    (named / "src/pull_jobs.py").unlink()
    assert "src/pull_jobs.py is gone; src/pull_new.py was added" in _line(named)
    _names(named, '"src/settings.py"', "project")
    assert "src/pull_jobs.py is gone; src/pull_new.py was added; src/settings.py was named since" in _line(named)
    _replace(named / "chartbook.toml", 'code = "src/settings.py"\n', "")
    assert _run(named, "run", "--check", ok=False).output.count("names no file") == 0
    (named / "src/pull_new.py").unlink()
    _commit(named)
    for command in (("run", "--check"), ("audit",)):
        ran = _run(named, *command, ok=False)
        assert ran.exit_code == 1 and 'code: "src/pull_*.py" names no file of this project that git knows.' in ran.output, ran.output


def test_the_one_file_that_is_named_and_gone_is_named(outlook):  # noqa: F811
    _run(_names(outlook, '"src/payrolls.py"'), "review", "add", TABLE, *LEE)
    (outlook / "src/payrolls.py").unlink()
    assert "its method is out of date: src/payrolls.py is gone" in _line(outlook)


def test_code_that_is_named_later_ends_the_reviews_of_the_method_once(reviewed):  # noqa: F811
    _names(reviewed, '"src/payrolls.py"')
    assert everywhere(reviewed) == LAPSED
    assert "is out of date: its code was named since, and was no part of this review" in _line(reviewed)
    _run(reviewed, "review", "add", TABLE, *LEE)
    assert everywhere(reviewed) == HOLDS


def test_code_that_is_named_no_longer_ends_the_review_that_read_it(named):
    _replace(named / "chartbook.toml", 'code = ["src/payrolls.py", "src/pull_*.py"]\n', "")
    assert "its method is out of date: its code is not named in this version" in _line(named)


def test_the_projects_code_is_that_of_each_asset(outlook):  # noqa: F811
    _names(outlook, '"src"', "project")
    _run(outlook, "review", "add", TABLE, *LEE)
    _run(outlook, "review", "add", CLAIM, *LEE)
    assert everywhere(outlook) == {**HOLDS, CLAIM: {"method": "current"}, NOTE: {}}
    _write(outlook / "src/settings.py", "YEAR = 2028\n")
    assert "src/settings.py changed since" in _line(outlook) and "src/settings.py changed since" in _line(outlook, CLAIM)


#: One asset of each kind that something makes, beside the table and the claim
MADE = """
[models.fit]
name = "Fit"
path = "./_output/fit.bin"

[charts.jobs]
name = "Jobs, drawn"
path = "./_output/jobs.html"

[notebooks.look]
name = "A look"
path = "./_output/look.html"
"""
EACH = ["dataframe/jobs", TABLE, CLAIM, "model/fit", "chart/jobs", "notebook/look"]


def _every_kind(folder: Path) -> Path:
    _write(folder / "chartbook.toml", (folder / "chartbook.toml").read_text(encoding="utf-8") + MADE)
    for name in ("fit.bin", "jobs.html", "look.html"):
        _write(folder / "_output" / name, f"<p>{name}</p>\n")
    return folder


@pytest.mark.parametrize("ref", EACH)
@pytest.mark.parametrize("whose", ["its own", "the project's"])
def test_the_code_of_every_kind_of_asset_is_held_to(outlook, ref, whose):  # noqa: F811
    kind, _, name = ref.partition("/")
    _names(_every_kind(outlook), '"src/payrolls.py"', f"{kind}s.{name}" if whose == "its own" else "project")
    _run(outlook, "review", "add", ref, *LEE)
    assert "method reviewed by lee (approved)" in _run(outlook, "audit", ref, ok=False).output
    _write(outlook / "src/payrolls.py", "RATE = 2\n")
    assert "its method is out of date: src/payrolls.py changed since" in _run(outlook, "audit", ref, ok=False).output


@pytest.mark.parametrize(("table", "kind"), [("notes.outlook", "note"), ("files.terms", "file")])
def test_a_text_names_no_code_since_nothing_makes_it(outlook, table, kind):  # noqa: F811
    _write(outlook / "chartbook.toml", (outlook / "chartbook.toml").read_text(encoding="utf-8") + '\n[files.terms]\nname = "Terms"\npath = "./README.md"\n')
    _names(outlook, '"src"', table)
    ran = _run(outlook, "audit", ok=False)
    assert ran.exit_code == 1 and f"[{table}] takes no code: a {kind} is reviewed as it stands, and nothing makes it." in ran.output, ran.output


def test_a_project_that_names_no_code_is_told_nothing_of_it(outlook):  # noqa: F811
    for command in (("review", "ls"), ("review", "add", TABLE, *LEE), ("review", "add", CLAIM, *SAM), ("review", "ls"), ("audit",), ("audit", TABLE)):
        assert "code" not in _run(outlook, *command).output
    records = index.build_index(load_manifest(outlook))["records"]
    assert not any(key in record for record in records for key in ("code", "code_hash", "code_files", "reviewed_code", "at_commit"))


def test_a_policy_can_ask_that_the_code_of_every_table_is_named(outlook):  # noqa: F811
    manifest = outlook / "chartbook.toml"
    _write(manifest, manifest.read_text(encoding="utf-8") + '\n[policy.required]\ntables = ["code"]\n')
    ran = _run(outlook, "run", "--check", ok=False)
    assert ran.exit_code == 1 and "code" in ran.output
    _names(outlook, '"src"', "project")
    assert _run(outlook, "run", "--check", ok=False).exit_code == 0


@pytest.mark.parametrize("code", ['""', "3", '["src/payrolls.py", 3]', '"../other/fit.py"', '"/etc/hosts"', '"C:/fit.py"', '"src\\\\payrolls.py"'])
def test_what_is_no_path_of_the_project_is_refused_with_what_to_write(outlook, code):  # noqa: F811
    ran = _run(_names(outlook, code), "audit", ok=False)
    assert ran.exit_code == 1 and "[tables.payrolls] code" in ran.output and "src/" in ran.output, ran.output


@pytest.mark.parametrize(("code", "said"), [
    ("src/payrol.py", "names no file of this project that git knows"),
    ("tables/payrolls.csv", "is what the build writes: name the code that writes it"),
    ("_data/notes.py", "is there, and git ignores it"),
])
def test_a_method_is_not_reviewed_whose_code_is_not_there(outlook, code, said):  # noqa: F811
    _write(outlook / "_data/notes.py", "x = 1\n")
    _names(outlook, f'"{code}"')
    ran = _run(outlook, "review", "add", TABLE, *LEE, ok=False)
    assert ran.exit_code == 1 and f'"{code}" {said}' in ran.output, ran.output
    assert not (outlook / "reviews").exists()


def test_naming_code_moves_no_hash_that_a_pin_or_a_review_names(reviewed):  # noqa: F811
    def hashes():
        return {one["id"]: (one.get("spec_hash"), one.get("content_hash"), one.get("method_hash")) for one in index.build_index(load_manifest(reviewed))["records"] if "spec_hash" in one}

    _every_kind(reviewed)
    before = hashes()
    assert len(before) == 7
    for ref in EACH:
        kind, _, name = ref.partition("/")
        _names(reviewed, '"src"', f"{kind}s.{name}")
    assert hashes() == before


def test_running_the_code_ends_no_review_in_a_folder_that_is_no_git_repository(tmp_path):
    folder = tmp_path / "plain"
    _write(folder / "chartbook.toml", MANIFEST)
    _write(folder / "src/payrolls.py", "RATE = 1\n")
    _write(folder / "notes/outlook.md", "Fine.\n")
    _data(folder, 175000)
    _run(_names(folder, '["src", "**/*.py"]'), "review", "add", TABLE, *LEE)
    _write(folder / "src/__pycache__/payrolls.cpython-313.pyc", "x")
    _write(folder / ".venv/lib/thing.py", "x = 1\n")
    assert "method reviewed by lee (approved)" in _line(folder)
    _write(folder / "src/payrolls.py", "RATE = 2\n")
    assert "src/payrolls.py changed since" in _line(folder)


def test_the_review_is_not_ended_by_its_own_recording(outlook):  # noqa: F811
    """Recording one may raise `requires_chartbook` in chartbook.toml, which a glob that is code would reach."""
    _replace(outlook / "chartbook.toml", 'name = "Outlook"\n\n[dataframes', 'name = "Outlook"\nrequires_chartbook = ">=0.8.0"\n\n[dataframes')
    _run(_names(outlook, '["src", "*.toml", "**/*.py"]'), "audit", ok=False)
    _replace(outlook / "chartbook.toml", '"*.toml", ', '"*", ')
    _run(outlook, "review", "add", TABLE, *LEE)
    assert "method reviewed by lee (approved)" in _line(outlook)
    _replace(outlook / "chartbook.toml", '"*", ', '"chartbook.toml", ')
    assert 'code = "chartbook.toml" is no code' in _run(outlook, "audit", ok=False).output


def test_a_file_that_an_editor_leaves_is_code_where_it_is_named_outright(outlook):  # noqa: F811
    from chartbook import code

    for name in ("src/.Rprofile", "src/.payrolls.py.swp", "src/payrolls.py~"):
        _write(outlook / name, "x = 1\n")
    _commit(_names(outlook, '["./src", "./src/payrolls.py~"]'))
    entries = {name: ("100644", "") for name in subprocess.run(["git", "ls-files"], cwd=outlook, check=True, capture_output=True, text=True).stdout.splitlines()}
    manifest = load_manifest(outlook)
    there = code.in_folder(manifest, outlook)
    assert {"src/.Rprofile", "src/payrolls.py", "src/payrolls.py~"} <= set(there) and "src/.payrolls.py.swp" not in there
    assert there == code.in_tree(manifest, entries, lambda names: {name: (outlook / name).read_bytes() for name in names})


@pytest.mark.skipif(os.name == "nt", reason="a symlink takes a right that few accounts have there")
def test_a_link_among_the_code_is_said_and_read_by_no_one(outlook, tmp_path):  # noqa: F811
    _write(tmp_path / "shared/fit.py", "x = 1\n")
    (outlook / "src/fit.py").symlink_to(tmp_path / "shared/fit.py")
    (outlook / "src/again.py").symlink_to(outlook / "src/settings.py")
    _commit(_names(outlook, '"src"'))
    said = _run(outlook, "run", "--check", ok=False).output
    assert '"src" reaches src/fit.py, which is a link, and a change of what it leads to is not seen: name the file itself' in said and "again.py" not in said
    from chartbook import code

    manifest = load_manifest(outlook)
    listed = subprocess.run(["git", "ls-tree", "-r", "HEAD"], cwd=outlook, check=True, capture_output=True, text=True).stdout.splitlines()
    entries = {line.split("\t")[1]: (line.split()[0], line.split()[2]) for line in listed}
    at_the_commit = code.in_tree(manifest, entries, lambda names: {name: (outlook / name).read_bytes() for name in names})
    assert at_the_commit == code.in_folder(manifest, outlook) and set(at_the_commit) == {"src/payrolls.py", "src/settings.py"}


def test_a_long_list_of_files_is_kept_as_one_hash(outlook):  # noqa: F811
    for i in range(51):
        _write(outlook / f"src/part_{i}.py", f"x = {i}\n")
    _names(outlook, '"src"')
    _run(outlook, "review", "add", TABLE, *LEE)
    _write(outlook / "src/part_7.py", "x = 70\n")
    assert "its method is out of date: its code changed since" in _line(outlook)


# The desk's numbers, reviewed there and adopted here ---------------------------------------------------------------


def _adopting(tmp_path: Path, source: str, rests_on=(TABLE,)) -> Path:
    folder = tmp_path / "letter"
    _write(folder / "chartbook.toml", (
        '[project]\nid = "acme/letter"\nname = "Letter"\n\n'
        f'[dependencies]\n"acme/outlook" = {{ {source} }}\n\n'
        '[claims.strong]\nname = "Strong"\nbody = "It was a strong month."\n'
        f'depends_on = {[f"acme/outlook:{ref}" for ref in rests_on]}\n\n'
        '[policy.dependencies]\nreviews = "adopt"\n'
    ))
    _commit(folder)
    return folder


def _adopted(folder: Path) -> str:
    """What the audit says of the desk's table."""
    said = _run(folder, "audit", "claim/strong", ok=False).output.splitlines()
    return [line for line in said if "outlook:table/payrolls" in line][-1]


@pytest.mark.parametrize("kind", ["snapshot", "git", "results"])
def test_the_reviews_of_a_dependency_are_held_to_its_code_where_it_is_pinned(named, tmp_path, kind):
    def published():
        _commit(named)
        if kind == "snapshot":
            _run(named, "snapshot", "--as-is")

    _write(named / ".gitignore", "")
    published()
    letter = _adopting(tmp_path, 'path = "../outlook"' if kind == "snapshot" else f'git = "{named.as_uri()}", rev = "main"' + (', mode = "results"' if kind == "results" else ""))
    _run(letter, "lock", "inputs")
    assert '"code_hash"' in (letter / "chartbook.lock").read_text(encoding="utf-8")
    assert "method reviewed by lee (approved)" in _adopted(letter)

    _write(named / "src/settings.py", "YEAR = 2028\n")  # another commit, with the same code and method
    published()
    _run(letter, "lock", "inputs", "--update")
    assert "method reviewed by lee (approved)" in _adopted(letter)

    _write(named / "src/payrolls.py", "RATE = 2\n")
    published()
    assert "method reviewed by lee (approved)" in _adopted(letter)  # until the pin moves
    _run(letter, "lock", "inputs", "--update")
    assert "the review of its method is out of date: src/payrolls.py changed since" in _adopted(letter)
    # Lee reviews it there: the list here has nothing to type, so no line sends anyone to it
    assert _run(letter, "review", "ls").output.startswith("acme/letter: nothing is reviewed")
    assert "chartbook review ls" not in _run(letter, "audit", ok=False).output
    _replace(letter / "chartbook.toml", "[policy.dependencies]", '[scripts]\nbuild = "git --version"\n\n[policy.dependencies]')
    assert "1 review is out of date. To see which:\n  chartbook audit" in _run(letter, "run").output


@pytest.mark.parametrize("kind", ["snapshot", "git"])
def test_every_asset_of_a_dependency_is_reviewed_there_and_here(outlook, tmp_path, kind):  # noqa: F811
    _names(_every_kind(outlook), '"src/payrolls.py"', "project")
    _write(outlook / ".gitignore", "")
    _commit(outlook)
    for ref in EACH:
        _run(outlook, "review", "add", ref, *LEE)
    _commit(outlook)
    if kind == "snapshot":
        _run(outlook, "snapshot", "--as-is")
    letter = _adopting(tmp_path, 'path = "../outlook"' if kind == "snapshot" else f'git = "{outlook.as_uri()}", rev = "main"', EACH)
    _run(letter, "lock", "inputs")
    said = _run(letter, "audit", "claim/strong", ok=False).output
    assert said.count("method reviewed by lee (approved)") == len(EACH), said
    pinned = [ref for ref in EACH if kind == "git" or not ref.startswith(("chart", "notebook"))]  # a store's are in its snapshot alone
    for ref in pinned:
        _run(letter, "review", "add", f"acme/outlook:{ref}", "--scope", "method", "--verdict", "approved", "--set", "reviewer=ann")
    for ref in {*EACH} - {*pinned}:
        said = _run(letter, "review", "add", f"acme/outlook:{ref}", "--verdict", "approved", ok=False)
        assert said.exit_code == 1 and "is reviewed in its own project" in said.output and 'reviews = "adopt"' in said.output and "lock inputs" not in said.output
    for ref in pinned:
        assert "method reviewed by ann (approved)" in _run(letter, "audit", f"acme/outlook:{ref}", ok=False).output


@pytest.mark.parametrize("kind", ["snapshot", "git"])
def test_a_rule_about_a_dependencys_claim_is_on_the_list_and_a_pin_of_an_older_chartbook_says_what_to_do(outlook, tmp_path, monkeypatch, kind):  # noqa: F811
    """`declares no asset to review` beside a rule that was not met, and a line to type that changed nothing where a snapshot is pinned."""
    monkeypatch.setattr("chartbook.config.get_person_name", lambda folder=None: "ann")
    _write(outlook / ".gitignore", "")
    _commit(outlook)
    if kind == "snapshot":
        _run(outlook, "snapshot", "--as-is")
    letter = tmp_path / "letter"
    _write(letter / "README.md", "# Letter\n")
    source = 'path = "../outlook"' if kind == "snapshot" else f'git = "{outlook.as_uri()}", rev = "main"'
    rule = '[[policy.reviews]]\nkinds = ["claim"]\nscope = "text"\nmatch = { reviewer_type = "human" }\n'
    _write(letter / "chartbook.toml", f'[project]\nid = "acme/letter"\n[dependencies]\n"acme/outlook" = {{ {source} }}\n{rule}')
    _run(letter, "lock", "inputs")
    assert "Text, not yet read: 1\n  · acme/outlook:claim/payrolls\n" in _run(letter, "review", "ls").output

    locked = (letter / "chartbook.lock").read_text(encoding="utf-8")
    _write(letter / "chartbook.lock", "".join(line for line in locked.splitlines(keepends=True) if '"text_hash"' not in line))
    review = ("review", "add", "acme/outlook:claim/payrolls", "--scope", "text", "--verdict", "approved")
    said = _run(letter, *review, ok=False).output
    assert "does not say the text of acme/outlook:claim/payrolls" in said and "chartbook lock inputs --update" in said
    assert ("chartbook snapshot" in said) == (kind == "snapshot"), said

    _write(letter / "chartbook.lock", locked)
    walked = CliRunner().invoke(main, ["review", "add", "--project-dir", str(letter)], input="a\n")
    assert walked.exit_code == 0 and "[1 of 1] acme/outlook:claim/payrolls: text\n  Employers added [175,000](#jobs) jobs in May, a strong month.\n  jobs = 175,000 persons\n" in walked.output and "1 approved." in walked.output, walked.output
    assert _run(letter, "review", "ls").output == "Nothing to review: 1 text holds.\n"


@pytest.mark.parametrize("kind", ["snapshot", "git"])
def test_a_wrong_number_in_a_dependencys_claim_is_its_owners_to_type(outlook, tmp_path, monkeypatch, kind):  # noqa: F811
    """The walk ended in a traceback at `a`, and the list called the claim `not yet read`."""
    monkeypatch.setattr("chartbook.config.get_person_name", lambda folder=None: "ann")
    _write(outlook / ".gitignore", "")
    _data(outlook, 142000)
    _commit(outlook)
    if kind == "snapshot":
        _run(outlook, "snapshot", "--as-is")
    letter = _adopting(tmp_path, 'path = "../outlook"' if kind == "snapshot" else f'git = "{outlook.as_uri()}", rev = "main"')
    _write(letter / "chartbook.toml", (letter / "chartbook.toml").read_text(encoding="utf-8") + '[[policy.reviews]]\nkinds = ["claim"]\nscope = "text"\n')
    _run(letter, "lock", "inputs")
    line = f"chartbook lock inputs --update acme/outlook --project-dir {_quoted(letter)}"
    said = _run(letter, "review", "ls").output
    assert (
        "Typed numbers that are not the stored ones: 1\n  ! acme/outlook:claim/payrolls   it says “175,000” and the data says “142,000”\n"
        f"  Once acme/outlook has typed its own again, pin that:\n    {line}\n"
    ) in said, said
    walked = CliRunner().invoke(main, ["review", "add", "--project-dir", str(letter)], input="s\n")
    assert walked.exit_code == 0 and walked.output.endswith(f"Left until its number is typed again: 1 text.\nOnce acme/outlook has typed its own again, pin that:\n  {line}\n"), walked.output
    _replace(outlook / "chartbook.toml", "175,000", "142,000")
    _commit(outlook)
    if kind == "snapshot":
        _run(outlook, "snapshot", "--as-is")
    _run(letter, *shlex.split(line)[1:-2])
    assert "  · acme/outlook:claim/payrolls\n" in _run(letter, "review", "ls").output
