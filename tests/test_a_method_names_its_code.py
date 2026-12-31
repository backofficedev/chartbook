"""Lee approves how the payrolls are made, having read `src/payrolls.py`: once Ana changes that file, Lee is called back and told which.

Naming the code is the project's choice: `code` on an asset's entry, or in
`[project]` for all, as a file, a folder, a glob or a list of them. A
project that names none is told nothing of code but on the line of a review
of a method. The bank and its reviewers are those of
`test_reviews_of_method_and_text.py`.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import tomli

from chartbook import index
from chartbook.manifest import load_manifest
from tests.test_reviews_of_method_and_text import (  # noqa: F401 - outlook and reviewed are fixtures
    CLAIM, HOLDS, LEE, NOTE, SAM, TABLE, _commit, _data, _git, _replace, _run, _write, everywhere, outlook, reviewed,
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
    commit = review["at_commit"]
    assert set(review["reviewed_code"]) == {"src/payrolls.py", "src/pull_jobs.py"}
    _write(named / "src/payrolls.py", "RATE = 2\n")
    said = _run(named, "audit", TABLE, ok=False).output
    line = f"git diff {commit[:7]} -- src/payrolls.py"
    assert f"To see the change: {line}" in said
    assert "+RATE = 2" in subprocess.run(line.split(), cwd=named, check=True, capture_output=True, text=True).stdout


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
    assert _run(named, "run", "--check", ok=False).output.count("names no file") == 0
    (named / "src/pull_new.py").unlink()
    _commit(named)
    for command in (("run", "--check"), ("audit",)):
        ran = _run(named, *command, ok=False)
        assert ran.exit_code == 1 and 'code: "src/pull_*.py" names no file of this project that git knows.' in ran.output, ran.output


def test_code_that_is_named_later_ends_the_reviews_of_the_method_once(reviewed):  # noqa: F811
    assert "method reviewed by lee (approved), no code named" in _line(reviewed)
    _names(reviewed, '"src/payrolls.py"')
    assert everywhere(reviewed) == LAPSED
    assert "is out of date: its code was named since, and was no part of this review" in _line(reviewed)
    _run(reviewed, "review", "add", TABLE, *LEE)
    assert everywhere(reviewed) == HOLDS
    assert "no code named" not in _line(reviewed)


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


def test_a_project_that_names_no_code_is_told_so_on_the_line_of_a_method_alone(outlook):  # noqa: F811
    assert "code" not in _run(outlook, "review", "ls").output and "code" not in _run(outlook, "audit").output
    said = _run(outlook, "review", "add", TABLE, *LEE).output
    assert "No code is named for table/payrolls, so a change of code does not end this review." in said
    assert "code" not in _run(outlook, "review", "add", CLAIM, *SAM).output
    assert _run(outlook, "review", "ls").output.count("code") == _run(outlook, "audit").output.count("code") == 1
    records = index.build_index(load_manifest(outlook))["records"]
    assert not any(key in record for record in records for key in ("code", "code_hash", "code_files", "reviewed_code", "at_commit"))


def test_a_policy_can_ask_that_the_code_of_every_table_is_named(outlook):  # noqa: F811
    manifest = outlook / "chartbook.toml"
    _write(manifest, manifest.read_text(encoding="utf-8") + '\n[policy.required]\ntables = ["code"]\n')
    ran = _run(outlook, "run", "--check", ok=False)
    assert ran.exit_code == 1 and "code" in ran.output
    _names(outlook, '"src"', "project")
    assert _run(outlook, "run", "--check", ok=False).exit_code == 0


@pytest.mark.parametrize("code", ['""', "[]", "3", '["src/payrolls.py", 3]', '"../other/fit.py"', '"/etc/hosts"', '"C:/fit.py"', '"src\\\\payrolls.py"'])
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
        return {one["id"]: (one.get("spec_hash"), one.get("content_hash"), one.get("method_hash")) for one in index.build_index(load_manifest(reviewed))["records"] if one["kind"] in ("Table", "Claim")}

    before = hashes()
    _names(_names(reviewed, '"src/payrolls.py"'), '"src"', "claims.payrolls")
    assert hashes() == before


def test_a_long_list_of_files_is_kept_as_one_hash(outlook):  # noqa: F811
    for i in range(51):
        _write(outlook / f"src/part_{i}.py", f"x = {i}\n")
    _names(outlook, '"src"')
    _run(outlook, "review", "add", TABLE, *LEE)
    _write(outlook / "src/part_7.py", "x = 70\n")
    assert "its method is out of date: its code changed since" in _line(outlook)


# The desk's numbers, reviewed there and adopted here ---------------------------------------------------------------


def _adopting(tmp_path: Path, source: str) -> Path:
    folder = tmp_path / "letter"
    _write(folder / "chartbook.toml", (
        '[project]\nid = "acme/letter"\nname = "Letter"\n\n'
        f'[dependencies]\n"acme/outlook" = {{ {source} }}\n\n'
        '[claims.strong]\nname = "Strong"\nbody = "It was a strong month."\ndepends_on = ["acme/outlook:table/payrolls"]\n\n'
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
    assert "method reviewed by lee (approved)" in _adopted(letter) and "no code named" not in _adopted(letter)

    _write(named / "src/settings.py", "YEAR = 2028\n")  # another commit, with the same code and method
    published()
    _run(letter, "lock", "inputs", "--update")
    assert "method reviewed by lee (approved)" in _adopted(letter)

    _write(named / "src/payrolls.py", "RATE = 2\n")
    published()
    assert "method reviewed by lee (approved)" in _adopted(letter)  # until the pin moves
    _run(letter, "lock", "inputs", "--update")
    assert "the review of its method is out of date: src/payrolls.py changed since" in _adopted(letter)
