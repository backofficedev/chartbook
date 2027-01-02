"""A bank writes its outlook: Lee answers for how the numbers are made, Sam for what the sentences say, Kim signs.

A review is of the *method*, how a thing is made, which covers its numbers
since the method makes them; or of the *text*, what is written, typed
numbers and all. So the data can be refreshed every month and Lee is not
called back, while Sam reads again each sentence whose number was typed
again. Each story here is asked of every place that says how reviews stand:
`chartbook audit`, `chartbook review ls`, the site, and `chartbook get-docs`.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import click
import pytest
import tomli
from click.testing import CliRunner

from chartbook import cli, config, indexdiff
from chartbook.cli import main
from chartbook.index import build_index
from chartbook.manifest import load_manifest
from chartbook.missing import _quoted
from tests.fixtures import use_site

MANIFEST = """\
[project]
id = "acme/outlook"
name = "Outlook"

[dataframes.jobs]
name = "Jobs"
path = "./_data/jobs.csv"
date_col = "date"
docs = "Monthly payrolls."

[tables.payrolls]
name = "Payrolls"
path = "./tables/payrolls.csv"
key_cols = ["month"]
units = { jobs = "persons" }
depends_on = ["dataframe/jobs"]

[claims.payrolls]
name = "Payrolls"
body = "Employers added [175,000](#jobs) jobs in May, a strong month."
data_path = "./claims/payrolls.toml"
depends_on = ["dataframe/jobs"]
docs = "The change in the level, seasonally adjusted."

[notes.outlook]
name = "Outlook"
path = "./notes/outlook.md"
"""
LEE = ("--scope", "method", "--verdict", "approved", "--set", "reviewer=lee")
SAM = ("--scope", "text", "--verdict", "approved", "--set", "reviewer=sam", "--set", "role=factcheck")
TABLE, CLAIM, NOTE = "table/payrolls", "claim/payrolls", "note/outlook"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    _write(path, text.replace(old, new))


def _git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *args], cwd=folder, check=True, capture_output=True)


def _commit(folder: Path, said: str = "x") -> None:
    if not (folder / ".git").exists():
        _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "--allow-empty", "-m", said)


def _run(folder: Path, *args: str, ok: bool = True):
    ran = CliRunner().invoke(main, [*args, "--project-dir", str(folder)])
    assert not ok or ran.exit_code == 0, ran.output
    return ran


def _result(ran) -> dict:
    return json.loads(ran.stdout[max(ran.stdout.find('{\n  "schema"'), 0):])["result"]


def _data(folder: Path, jobs: int) -> None:
    """The month's number, wherever a build writes it."""
    _write(folder / "_data/jobs.csv", f"date,jobs\n2027-05-31,{jobs}\n")
    _write(folder / "tables/payrolls.csv", f"month,jobs\n2027-05,{jobs}\n")
    _write(folder / "claims/payrolls.toml", f'jobs = {{ value = {jobs}, unit = "persons" }}\n')


@pytest.fixture(autouse=True)
def at_their_desks(monkeypatch):
    """Lee, Sam and Kim each type their reviews at a terminal; `test_an_agent_...` is of who does not."""
    monkeypatch.setattr(cli, "_can_ask", lambda: click.get_current_context().command.name == "add")


@pytest.fixture
def outlook(tmp_path) -> Path:
    folder = tmp_path / "outlook"
    _write(folder / "chartbook.toml", MANIFEST)
    _write(folder / "README.md", "# Outlook\n")
    _write(folder / ".gitignore", "_data/\n")
    _write(folder / "src/payrolls.py", "RATE = 1\n")
    _write(folder / "src/settings.py", "YEAR = 2027\n")
    _write(folder / "notes/outlook.md", "# Outlook\n\nThe labor market is strong.\n\n![](cb:table/payrolls)\n")
    _data(folder, 175000)
    _commit(folder)
    return folder


@pytest.fixture
def reviewed(outlook) -> Path:
    """Lee approved how the table and the claim are made, Sam read the claim's sentence, and Kim signed the note."""
    _run(outlook, "review", "add", TABLE, *LEE)
    _run(outlook, "review", "add", CLAIM, *LEE)
    _run(outlook, "review", "add", CLAIM, *SAM)
    _run(outlook, "review", "add", NOTE, "--verdict", "approved", "--set", "reviewer=kim", "--set", "role=signoff")
    _commit(outlook, "reviewed")
    return outlook


def _standing(said: str) -> dict[str, str]:
    """What a line says of each kind of review: ``{"method": "current", "text": "out of date"}``."""
    found = {word: "current" for word in ("method", "text", "numbers", "file") if f"{word} reviewed by" in said}
    return {**found, **{word: "out of date" for word in re.findall(r"the review of its (\w+) is out of date", said)}}


def everywhere(folder: Path) -> dict[str, dict[str, str]]:
    """How the reviews of each asset stand, having asked every place that says it: they are to agree."""
    use_site(writer="react")
    _commit(folder)
    assets = [f"{table[:-1]}/{name}" for table, entries in tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8")).items()
              if table in ("dataframes", "tables", "claims", "notes", "models", "charts") for name in entries]
    answer = _result(_run(folder, "review", "ls", "--json", ok=False))
    listed = {one["id"].rpartition(":")[2].removeprefix("dataframe/"): one for one in answer["assets"]}
    site = folder.parent / "site"
    _run(folder, "docs", "build", "-f", str(site))
    pages = {page["id"].rpartition(":")[2].removeprefix("dataframe/"): page for page in json.loads((site / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]}
    _run(folder, "snapshot", "--as-is")
    found = {}
    for ref in assets:
        key = ref.removeprefix("dataframe/")
        said = {
            "review ls --json": {word: listed[key][f"{word}_review"] for word in ("method", "text", "numbers") if listed[key][f"{word}_review"] not in (None, "none")},
            "audit": _standing(_run(folder, "audit", ref, ok=False).output.split(" rests on:")[0]),
            "the site": _standing(pages[key].get("review", {}).get("title", "")),
            "get-docs": {
                word: "out of date" if "out of date" in rest else "current"
                # The newest first: of two by one reviewer it is the one that counts
                for word, rest in reversed(re.findall(r"^- \w+(?: \([\w, ]+\))?: .*\((\w+)(.*)\)$", CliRunner().invoke(main, ["get-docs", f"acme/outlook:{ref}"]).output, re.M))
            },
        }
        assert len({json.dumps(one, sort_keys=True) for one in said.values()}) == 1, f"{ref}: {json.dumps(said, indent=1)}"
        badge = pages[key].get("review", {}).get("words", "Not reviewed")
        states = said["audit"]
        left = {"numbers" if "numbers" in states else one["scope"] for one in answer["todo"] if one["id"].rpartition(":")[2] == ref}
        assert left == {word for word, state in states.items() if state != "current"}, ref
        takes = {"claim": {"method", "text"}, "note": {"text"}}.get(ref.partition("/")[0], {"method"})
        assert "review" not in pages[key] or {*pages[key]["review"]["lacks"]} == takes - {word for word, state in states.items() if state == "current"}, ref
        lead = "Out of date" if "out of date" in states.values() else "Reviewed"
        assert badge == (f"{lead}: {', '.join(w for w, s in states.items() if (s == 'current') == (lead == 'Reviewed'))}" if states else "Not reviewed"), ref
        found[ref] = states
    return found


HOLDS = {"dataframe/jobs": {}, TABLE: {"method": "current"}, CLAIM: {"method": "current", "text": "current"}, NOTE: {"text": "current"}}


def test_each_review_is_of_the_method_or_of_the_text(reviewed):
    assert everywhere(reviewed) == HOLDS
    said = _run(reviewed, "audit").output
    assert f"{CLAIM}      numbers match; method reviewed by lee (approved); text reviewed by sam (factcheck, approved)" in re.sub(r" {3,}", "      ", said)


def test_a_refresh_of_the_data_calls_back_who_read_the_sentence_and_not_who_approved_the_method(reviewed):
    _data(reviewed, 142000)
    _replace(reviewed / "chartbook.toml", "[175,000]", "[142,000]")
    assert everywhere(reviewed) == {**HOLDS, CLAIM: {"method": "current", "text": "out of date"}}
    said = _run(reviewed, "audit", ok=False).output
    assert "method reviewed by lee (approved); the review of its text is out of date: it said “175,000” and says “142,000”" in said


def test_a_sentence_is_not_reviewed_while_its_number_is_not_the_stored_one(reviewed):
    """The month's number is in, and nobody has typed it: no page says that the sentence was read."""
    _data(reviewed, 142000)
    assert everywhere(reviewed) == {**HOLDS, CLAIM: {"method": "current", "text": "out of date"}}
    said = _run(reviewed, "audit", ok=False).output
    assert "the review of its text is out of date: it says “175,000” and the data says “142,000”" in said and "text reviewed by sam" not in said
    assert _list(reviewed).splitlines()[:5] == [
        "acme/outlook: 1 number to type again",
        "Typed numbers that are not the stored ones: 1",
        "  ! claim/payrolls   it says “175,000” and the data says “142,000”",
        "  Type each again, and then the text can be reviewed. To see where they are:",
        f"    chartbook run --check --project-dir {_quoted(reviewed)}",
    ]
    ran = _run(reviewed, "review", "add", CLAIM, *SAM, ok=False)
    assert ran.exit_code == 1 and "claim/payrolls is not as the data is: it says “175,000” and the data says “142,000”.\nType it again" in ran.output
    # Its snapshot and a catalog say the same, whatever is typed in the project since
    _data(reviewed, 175000)
    assert everywhere(reviewed) == HOLDS


def test_two_wrong_numbers_of_one_claim_are_two_in_both_lines_of_the_list(reviewed):
    """"2 numbers to type again" stood above "Typed numbers that are not the stored ones: 1": one counted numbers, and the other claims."""
    _replace(reviewed / "chartbook.toml", "[175,000](#jobs)", "[175,000](#jobs), or [175.0k](#jobs),")
    _data(reviewed, 142000)
    assert _list(reviewed).splitlines()[:2] == ["acme/outlook: 2 numbers to type again", "Typed numbers that are not the stored ones: 2 in 1 text"]


def test_a_note_is_not_signed_while_a_number_it_cites_is_not_the_stored_one(reviewed):
    _replace(reviewed / "notes/outlook.md", "is strong", "added [175,000](cb:claim/payrolls#jobs) jobs")
    _run(reviewed, "review", "add", NOTE, "--verdict", "approved", "--set", "reviewer=kim", "--set", "role=signoff")
    assert everywhere(reviewed)[NOTE] == {"text": "current"}
    _data(reviewed, 142000)
    assert everywhere(reviewed)[NOTE] == {"text": "out of date"}


def test_one_word_calls_back_the_reader_alone(reviewed):
    _replace(reviewed / "chartbook.toml", "a strong month", "a weak month")
    assert everywhere(reviewed) == {**HOLDS, CLAIM: {"method": "current", "text": "out of date"}}
    assert "since sam approved: it said “strong” and says “weak”" in _run(reviewed, "review", "ls").output


def test_a_number_is_quoted_whole_with_its_unit_and_without_the_marks_of_bold(outlook):
    """`it said “up 79” and says “down -5”`, of 79 and -5 basis points."""
    _replace(outlook / "chartbook.toml", "added [175,000](#jobs) jobs in May, a strong month", "were **up** [79 bps](#move) in _May_")
    _write(outlook / "claims/payrolls.toml", 'move = { value = 79, unit = "bps" }\n')
    _run(outlook, "review", "add", CLAIM, *SAM)
    _write(outlook / "claims/payrolls.toml", 'move = { value = -5, unit = "bps" }\n')
    _replace(outlook / "chartbook.toml", "**up** [79 bps]", "**down** [-5 bps]")
    assert "since sam approved: it said “up 79 bps” and says “down -5 bps”; as factcheck\n" in _list(outlook)


def test_a_snapshots_history_says_a_wrong_number_in_words(reviewed):
    _write(reviewed / ".gitignore", "")
    _commit(reviewed)
    _run(reviewed, "snapshot", "--as-is")
    before = json.loads(json.dumps(build_index(load_manifest(reviewed))))
    _data(reviewed, 142000)
    after = json.loads(json.dumps(build_index(load_manifest(reviewed))))
    [claim] = [one for one in indexdiff.diff(before, after).changed if one.id.endswith(CLAIM)]
    assert "a typed number is not the stored one" in claim.words and "declared differently" not in " ".join(claim.words)


def test_a_number_typed_again_never_leaves_a_sentence_reviewed(outlook):
    """`a -5 bps positive slope`: the review once held, since a checked number was no part of what it covered."""
    _write(outlook / "claims/payrolls.toml", 'slope = { value = 79, unit = "bps" }\n')
    _replace(outlook / "chartbook.toml", "Employers added [175,000](#jobs) jobs in May, a strong month.", "The slope is [79 bps](#slope), positive.")
    _run(outlook, "review", "add", CLAIM, *SAM)
    _write(outlook / "claims/payrolls.toml", 'slope = { value = -5, unit = "bps" }\n')
    _replace(outlook / "chartbook.toml", "[79 bps]", "[-5 bps]")
    assert everywhere(outlook)[CLAIM] == {"text": "out of date"}


def test_a_value_that_rounds_to_the_number_typed_calls_nobody_back(outlook):
    _write(outlook / "claims/payrolls.toml", 'rate = { value = 4.26, unit = "pct" }\n')
    _replace(outlook / "chartbook.toml", "Employers added [175,000](#jobs) jobs in May, a strong month.", "The rate is [4.26%](#rate).")
    _run(outlook, "review", "add", CLAIM, *LEE)
    _run(outlook, "review", "add", CLAIM, *SAM)
    _write(outlook / "claims/payrolls.toml", 'rate = { value = 4.262, unit = "pct" }\n')
    assert everywhere(outlook)[CLAIM] == {"method": "current", "text": "current"}


def test_the_write_up_of_a_claim_is_its_method(reviewed):
    _replace(reviewed / "chartbook.toml", "seasonally adjusted", "not adjusted")
    assert everywhere(reviewed) == {**HOLDS, CLAIM: {"method": "out of date", "text": "current"}}
    assert "since lee approved: its method changed: its write-up said “seasonally” and says “not”" in _run(reviewed, "review", "ls").output


def test_a_signed_note_is_signed_again_once_a_sentence_changes_and_not_when_a_table_in_it_is_drawn_anew(reviewed):
    _data(reviewed, 142000)
    _replace(reviewed / "chartbook.toml", "[175,000]", "[142,000]")
    assert everywhere(reviewed)[NOTE] == {"text": "current"}
    _replace(reviewed / "notes/outlook.md", "is strong", "has cooled")
    assert everywhere(reviewed)[NOTE] == {"text": "out of date"}


# What is typed ------------------------------------------------------------------------------------------------------


def test_a_claim_is_asked_which_kind_and_each_line_can_be_typed(outlook):
    ran = _run(outlook, "review", "add", CLAIM, "--verdict", "approved", "--set", "reviewer=sam", ok=False)
    assert ran.exit_code == 1 and not (outlook / "reviews").exists()
    lines = [line.strip() for line in ran.output.splitlines() if line.startswith("  chartbook review add")]
    assert [line.split("--scope ")[1].split()[0] for line in lines] == ["method", "text"], ran.output
    assert all("--verdict approved" in line and "reviewer=sam" in line for line in lines)


@pytest.mark.parametrize(("ref", "typed", "said"), [
    (TABLE, "value", "The numbers of table/payrolls are made by its method: `--scope method`."),
    (TABLE, "numbers", "The numbers of table/payrolls are made by its method: `--scope method`."),
    (TABLE, "text", "table/payrolls has no text of its own: `--scope method`."),
    (NOTE, "method", "note/outlook is a text: `--scope text`."),
    (CLAIM, "wording", "--scope is `method` or `text`, not 'wording'."),
])
def test_a_kind_that_an_asset_does_not_take_is_refused_with_the_one_it_takes(outlook, ref, typed, said):
    ran = _run(outlook, "review", "add", ref, "--scope", typed, "--verdict", "approved", "--set", "reviewer=sam", ok=False)
    assert ran.exit_code == 1 and said in ran.output, ran.output
    assert not (outlook / "reviews").exists()


@pytest.mark.parametrize(("typed", "word"), [("value", "text"), ("definition", "method")])
def test_the_words_from_before_are_read_for_a_claim_with_a_line_that_names_the_new_one(outlook, typed, word):
    ran = _run(outlook, "review", "add", CLAIM, "--scope", typed, "--verdict", "approved", "--set", "reviewer=sam")
    assert f"`--scope {typed}` is `--scope {word}` since ChartBook 0.9.2." in ran.output
    (entry,) = tomli.loads((outlook / "reviews/payrolls.toml").read_text(encoding="utf-8"))["review"]
    assert entry["scope"] == word


def test_what_a_review_keeps(reviewed):
    method, text = (entry for entry in tomli.loads((reviewed / "reviews/payrolls.toml").read_text(encoding="utf-8"))["review"] if entry["asset"] == CLAIM)
    assert "body" not in method["reviewed_definition"] and method["reviewed_definition"]["docs"].startswith("The change")
    assert text["reviewed_body"] == "Employers added [175,000](#jobs) jobs in May, a strong month." and text["reviewed_text"] == {"#jobs": "175,000"}


def test_a_project_that_admits_an_earlier_chartbook_asks_for_one_that_reads_the_review(outlook):
    _replace(outlook / "chartbook.toml", 'name = "Outlook"\n\n[dataframes', 'name = "Outlook"\nrequires_chartbook = ">=0.8.0"\n\n[dataframes')
    _write(outlook / "chartbook.toml", (outlook / "chartbook.toml").read_text(encoding="utf-8"))
    said = _run(outlook, "review", "add", TABLE, *LEE).output
    needs = tomli.loads((outlook / "chartbook.toml").read_text(encoding="utf-8"))["project"]["requires_chartbook"]
    assert needs.startswith(">=0.9.2") and f'requires_chartbook = "{needs}" (it was ">=0.8.0")' in said
    assert "requires_chartbook" not in _run(outlook, "review", "add", CLAIM, *LEE).output  # said once


# Reviews from before ------------------------------------------------------------------------------------------------


def _as_before(folder: Path, scope: str) -> None:
    """The reviews of a table, as ChartBook 0.9.1 wrote one of its *scope*."""
    from chartbook.index import build_index

    record = next(r for r in build_index(load_manifest(folder))["records"] if r.get("id") == "acme/outlook:table/payrolls")
    named = {"value": f'target_hash = "{record["content_hash"]}"\nspec_hash = "{record["spec_hash"]}"', "definition": f'target_hash = "{record["spec_hash"]}"'}
    _write(folder / "reviews/old.toml", f'[[review]]\nasset = "{TABLE}"\nscope = "{scope}"\n{named[scope]}\nreviewer = "ann"\nverdict = "approved"\nreviewed_at = "2026-12-01"\n')


def test_a_review_of_a_tables_numbers_from_before_is_still_read_and_still_lapses(outlook):
    _as_before(outlook, "value")
    assert everywhere(outlook)[TABLE] == {"numbers": "current"}
    _data(outlook, 142000)
    assert everywhere(outlook)[TABLE] == {"numbers": "out of date"}


def test_a_definition_review_from_before_counts_as_one_of_the_method(outlook):
    _as_before(outlook, "definition")
    _data(outlook, 142000)
    assert everywhere(outlook)[TABLE] == {"method": "current"}


# The policy ---------------------------------------------------------------------------------------------------------


def _policy(folder: Path, kinds: str, scope: str) -> None:
    _write(folder / "chartbook.toml", MANIFEST + f'\n[[policy.reviews]]\nkinds = [{kinds}]\n{scope}\nlabel = "asked"\n')


def test_a_rule_asks_for_a_review_of_the_method_or_of_the_text(outlook):
    _run(outlook, "review", "add", CLAIM, *LEE)
    _policy(outlook, '"claim"', 'scope = "method"')
    assert _run(outlook, "audit").exit_code == 0
    _policy(outlook, '"claim"', 'scope = "text"')
    ran = _run(outlook, "audit", ok=False)
    assert ran.exit_code == 1 and "asked" in ran.output


@pytest.mark.parametrize(("kinds", "scope", "read_as"), [('"claim", "table"', "definition", "method"), ('"claim", "note"', "value", "text"), ('"note"', "", "text")])
def test_a_rule_in_the_words_from_before_is_read_with_the_line_to_write(outlook, kinds, scope, read_as):
    _policy(outlook, kinds, f'scope = "{scope}"' if scope else "")
    with pytest.warns(UserWarning, match=f'read as `scope = "{read_as}"`. Write that, and `requires_chartbook = '):
        assert load_manifest(outlook)["policy"]["reviews"][0]["scope"] == read_as


@pytest.mark.parametrize("kinds", ['"table"', '"claim", "dataframe"'])
def test_a_rule_that_no_review_could_meet_is_refused(outlook, kinds):
    """In the words of now: an old one is read for each kind (:mod:`tests.test_files_of_earlier_releases`)."""
    _policy(outlook, kinds, 'scope = "text"')
    ran = _run(outlook, "audit", ok=False)
    assert ran.exit_code == 1 and 'takes a method review: write `scope = "method"`' in ran.output, ran.output


# What is left to review ---------------------------------------------------------------------------------------------


def _bank(folder: Path) -> Path:
    """The rules of the bank: each claim's text is read by a fact-checker and cleared by compliance, its method approved, the note signed."""
    _write(folder / "chartbook.toml", (folder / "chartbook.toml").read_text(encoding="utf-8") + """
[[policy.reviews]]
kinds = ["claim", "table"]
scope = "method"
label = "Someone approved how it is made"

[[policy.reviews]]
kinds = ["claim"]
scope = "text"
match = { role = "factcheck" }
label = "A fact-checker read the sentence"

[[policy.reviews]]
kinds = ["claim"]
scope = "text"
match = { role = "compliance" }
label = "Compliance cleared the sentence"

[[policy.reviews]]
kinds = ["note"]
scope = "text"
match = { role = "signoff" }
label = "Signed"
""")
    return folder


def _list(folder: Path) -> str:
    return _run(folder, "review", "ls").output


def test_the_list_says_what_is_left_and_who_asks_for_it(reviewed):
    assert _list(reviewed) == "Nothing to review: 2 methods and 2 texts hold.\n"
    _bank(reviewed)
    assert _list(reviewed) == (
        "acme/outlook: 1 to review\n"
        "Text, not yet read: 1\n"
        "  · claim/payrolls   as compliance\n"
        "Holding: 2 methods, 1 text.\n"
        "To go through them one at a time:\n"
        f"  chartbook review add --set {_quoted('role=compliance')} --project-dir {_quoted(reviewed)}\n"
    )
    _data(reviewed, 142000)
    _replace(reviewed / "chartbook.toml", "175,000", "142,000")
    _replace(reviewed / "notes/outlook.md", "strong", "weak")
    _replace(reviewed / "chartbook.toml", 'units = { jobs = "persons" }', 'units = { jobs = "people" }')
    assert _list(reviewed).splitlines()[:9] == [
        "acme/outlook: 4 to review",
        "Method, to review again: 1",
        "  ! table/payrolls   since lee approved: its method changed: the unit of jobs was persons and is people",
        "Text, to read again: 1",
        "  ! claim/payrolls   since sam approved: it said “175,000” and says “142,000”; as factcheck",
        "Text, not yet read: 1",
        "  · claim/payrolls   as compliance",
        "Sign-off, to give again: 1",
        "  ! note/outlook   since kim approved: its text changed; as signoff",
    ]


def test_each_line_of_the_list_can_be_typed_and_then_nothing_is_left(outlook):
    _bank(outlook)
    todo = _result(_run(outlook, "review", "ls", "--json"))["todo"]
    assert [(one["id"].partition(":")[2], one["scope"], one["state"]) for one in todo] == [
        (TABLE, "method", "none"), (CLAIM, "method", "none"), (CLAIM, "text", "none"), (CLAIM, "text", "none"), (NOTE, "text", "none"),
    ]
    for one in todo:
        _run(outlook, *shlex.split(one["to_type"])[1:], "--set", "reviewer=lee")
    assert _list(outlook) == "Nothing to review: 2 methods and 2 texts hold.\n"
    assert _run(outlook, "audit").exit_code == 0


def test_what_nobody_reviewed_and_no_rule_asks_for_is_not_left_to_do(outlook):
    named = f"--set {_quoted('reviewer=NAME')} --set {_quoted('reviewer_type=ai')}"  # nobody is at a terminal here
    begin = f"chartbook review add claim/payrolls --scope text --verdict approved {named} --project-dir {_quoted(outlook)}"
    assert _list(outlook) == f"acme/outlook: nothing is reviewed, and no rule asks for a review. To begin with one:\n  {begin}\n"
    assert _run(outlook, *shlex.split(begin)[1:-2], ok=False).exit_code == 0
    assert _list(outlook) == "Nothing to review: 1 text holds.\n"


def test_what_a_reviewer_rejected_is_its_authors_until_it_changes(outlook):
    _run(outlook, "review", "add", CLAIM, "--scope", "text", "--verdict", "rejected", "--set", "reviewer=sam", "--set", "note=May is a preliminary figure")
    assert _list(outlook) == (
        "acme/outlook: 1 to change\n"
        "Not approved, to change first: 1\n"
        "  ! claim/payrolls   sam rejected it: “May is a preliminary figure”\n"
        "  Whoever writes it changes it, and then it is reviewed again.\n"
    )
    _replace(outlook / "chartbook.toml", "a strong month", "a fair month")
    assert "Text, to read again: 1\n  ! claim/payrolls   since sam rejected it: " in _list(outlook)


def test_what_changed_is_said_of_the_last_word_and_not_of_the_approval_before_it(outlook):
    _bank(outlook)
    for verdict, body in (("approved", "175,000"), ("rejected", "142,000")):
        _data(outlook, int(body.replace(",", "")))
        if body not in (outlook / "chartbook.toml").read_text(encoding="utf-8"):
            _replace(outlook / "chartbook.toml", "175,000", body)
        _run(outlook, "review", "add", CLAIM, "--scope", "text", "--verdict", verdict, "--set", "reviewer=sam", "--set", "role=factcheck")
    _replace(outlook / "chartbook.toml", "a strong month", "a weak month")
    assert "claim/payrolls   since sam rejected it: it said “strong” and says “weak”; as factcheck\n" in _list(outlook)


def test_where_one_role_has_all_that_is_left_its_line_is_the_one_to_type(outlook):
    _bank(outlook)
    for asset, scope, role in ((TABLE, "method", ""), (CLAIM, "method", ""), (CLAIM, "text", "factcheck"), (CLAIM, "text", "compliance")):
        _run(outlook, "review", "add", asset, "--scope", scope, "--verdict", "approved", "--set", "reviewer=lee", *(["--set", f"role={role}"] if role else []))
    assert _list(outlook).endswith(f"  chartbook review add --set {_quoted('role=signoff')} --project-dir {_quoted(outlook)}\n")


def test_an_approval_that_names_no_role_is_told_which_is_asked(outlook):
    _bank(outlook)
    said = _run(outlook, "review", "add", CLAIM, "--scope", "text", "--verdict", "approved", "--set", "reviewer=lee").output
    line = f"chartbook review add claim/payrolls --scope text --set {_quoted('reviewer=lee')} --project-dir {_quoted(outlook)} --verdict approved --set {_quoted('role=factcheck')}"
    assert f"A rule asks for this review as factcheck, and yours names no role. If that is you:\n  {line}\n" in said
    assert "claim/payrolls   approved by lee, not as factcheck\n" in _list(outlook)
    _run(outlook, *shlex.split(line)[1:])
    assert "not as factcheck" not in _list(outlook)


def test_a_rule_that_is_not_met_is_one_line_with_the_list_to_open(outlook):
    _bank(outlook)
    _run(outlook, "review", "add", CLAIM, "--scope", "text", "--verdict", "rejected", "--set", "reviewer=sam", "--set", "role=factcheck")
    said = _run(outlook, "audit", ok=False).output
    assert said.endswith(
        "4 rules of the policy are not met:\n"
        "  ✗ Someone approved how it is made: table/payrolls, claim/payrolls need a method review\n"
        "  ✗ A fact-checker read the sentence: claim/payrolls needs a text review as factcheck\n"
        "  ✗ Compliance cleared the sentence: claim/payrolls needs a text review as compliance\n"
        "  ✗ Signed: note/outlook needs a text review as signoff\n"
        f"To see what is to review:\n  chartbook review ls --project-dir {_quoted(outlook)}\n"
    ), said


# One after the other# One after the other, by the person who answers --------------------------------------------------------------------


@pytest.fixture
def at_a_terminal(monkeypatch):
    """Sam is at a terminal, in a repository where git has Sam's name."""
    monkeypatch.setattr(cli, "_can_ask", lambda: True)
    monkeypatch.setattr(config, "get_person_name", lambda folder=None: "Sam")


def _walk(folder: Path, typed: str, *args: str):
    ran = CliRunner().invoke(main, ["review", "add", *args, "--project-dir", str(folder)], input=typed)
    assert ran.exit_code == 0, ran.output
    return ran.output


def _recorded(folder: Path) -> list[dict]:
    return [one for file in sorted((folder / "reviews").glob("*.toml")) for one in tomli.loads(file.read_text(encoding="utf-8"))["review"]]


def test_each_is_shown_and_each_answer_is_recorded_as_a_persons(outlook, at_a_terminal):
    _bank(outlook)
    _run(outlook, "review", "add", "dataframe/jobs", *LEE)
    before = _recorded(outlook)
    # Enter is no answer, and nor is a key held down; quitting keeps what was recorded
    said = _walk(outlook, "\naaaa\na\nr\nThe source is wrong\n")
    first, second = said.split("\n[2 of 2] ")
    assert first.startswith("[1 of 2] table/payrolls: method\n") and first.count("Approve, reject, skip or quit?") == 3
    assert "Units: jobs: persons" in first and "Made from dataframe/jobs (method reviewed by lee)." in first
    # The method of a claim is shown with what it makes
    shown = "claim/payrolls: method\n  Employers added [175,000](#jobs) jobs in May, a strong month.\n  jobs = 175,000 persons\n  Write-up: The change in"
    assert second.startswith(shown) and "Made from dataframe/jobs" in second
    # What a rule asks of a role is nobody's to give by pressing `a` once more
    ends = said.split("1 approved, 1 rejected.\n")[1].splitlines()
    assert ends[0].startswith("Commit ") and ends[1:] == [
        "Left for a role: 1 as factcheck, 1 as compliance, 1 as signoff. If that is you:",
        *(f"  chartbook review add --set {_quoted(f'role={role}')} --project-dir {_quoted(outlook)}" for role in ("factcheck", "compliance", "signoff")),
    ]
    new = [one for one in _recorded(outlook) if one not in before]
    assert sorted((one["asset"], one["scope"], one["verdict"], one["reviewer"], one["reviewer_type"], one.get("notes")) for one in new) == [
        (CLAIM, "method", "rejected", "Sam", "human", "The source is wrong"), (TABLE, "method", "approved", "Sam", "human", None),
    ]


def test_what_changed_is_shown_and_a_role_goes_through_its_own(reviewed, at_a_terminal):
    _bank(reviewed)
    _data(reviewed, 142000)
    _replace(reviewed / "chartbook.toml", "175,000", "142,000")
    said = _walk(reviewed, "a\n", "--set", "role=factcheck")
    assert said.startswith("[1 of 1] claim/payrolls: text, as factcheck\n") and "it said “175,000” and says “142,000”.\n" in said and "Since sam approved (20" in said
    assert _walk(reviewed, "", "--scope", "text").startswith("Left for a role: 1 as compliance. If that is you:\n")
    said = _walk(reviewed, "a\n", "--set", "role=compliance")
    assert said.startswith("[1 of 1] claim/payrolls: text, as compliance\n  Employers added") and "  jobs = 142,000 persons\n" in said
    assert _walk(reviewed, "") == "Nothing to review.\n"


def test_the_walk_says_how_to_begin_and_leaves_out_what_its_author_has_to_type(outlook, at_a_terminal):
    assert _walk(outlook, "").startswith("acme/outlook: nothing is reviewed, and no rule asks for a review. To begin with one:\n  chartbook review add claim/payrolls ")
    _run(outlook, "review", "add", CLAIM, *SAM)
    _data(outlook, 142000)
    assert _walk(outlook, "") == f"Left until its number is typed again: 1 text. To see where:\n  chartbook run --check --project-dir {_quoted(outlook)}\n"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps the folder that a command stands in")
def test_a_folder_that_goes_while_the_walk_asks_ends_it_with_what_was_recorded(outlook, at_a_terminal, monkeypatch):
    _bank(outlook)
    monkeypatch.chdir(outlook)
    typed = []

    def read(prompt):
        typed.append(prompt)
        if len(typed) == 2:
            shutil.rmtree(outlook)
        return "a"

    monkeypatch.setattr(cli, "_read_answer", read)
    ran = CliRunner().invoke(main, ["review", "add"])
    assert isinstance(ran.exception, SystemExit) and ran.exit_code == 1, repr(ran.exception)
    assert "1 approved.\n" in ran.output and "\nCommit " in ran.output and "chartbook.toml is gone." in ran.output


def test_a_number_cited_in_a_write_up_is_shown_by_its_key(outlook, at_a_terminal):
    _replace(outlook / "chartbook.toml", 'docs = "Monthly payrolls."', 'docs = "Monthly payrolls, at [175,000](cb:claim/payrolls#jobs)."')
    _write(outlook / "chartbook.toml", (outlook / "chartbook.toml").read_text(encoding="utf-8") + '\n[[policy.reviews]]\nkinds = ["dataframe"]\nscope = "method"\n')
    assert "  Write-up: Monthly payrolls, at [jobs].\n" in _walk(outlook, "s\n")


def test_a_number_that_moves_while_its_text_is_shown_is_said_in_a_line_and_the_walk_goes_on(outlook, at_a_terminal, monkeypatch):
    _run(outlook, "review", "add", CLAIM, *SAM[:-2])
    _run(outlook, "review", "add", NOTE, "--verdict", "approved", "--set", "reviewer=kim")
    _replace(outlook / "chartbook.toml", "a strong month", "a fair month")
    _replace(outlook / "notes/outlook.md", "strong", "weak")
    typed = iter(["a", "a"])

    def read(prompt):
        _data(outlook, 142000)
        return next(typed)

    monkeypatch.setattr(cli, "_read_answer", read)
    said = _walk(outlook, "")
    assert "\nclaim/payrolls is not as the data is: it says “175,000” and the data says “142,000”. Not recorded: its number is typed again first.\n\n[2 of 2] note/outlook" in said, said
    assert "1 approved, 1 skipped.\n" in said


def _a_claim_and_a_note_to_read_again(folder: Path) -> None:
    _run(folder, "review", "add", CLAIM, *SAM[:-2])
    _run(folder, "review", "add", NOTE, "--verdict", "approved", "--set", "reviewer=kim")
    _replace(folder / "chartbook.toml", "a strong month", "a fair month")
    _replace(folder / "notes/outlook.md", "is strong", "is weak: [175,000](cb:claim/payrolls#jobs)")


def test_a_text_whose_number_cannot_be_checked_here_is_shown_with_why(outlook, at_a_terminal):
    _a_claim_and_a_note_to_read_again(outlook)
    assert "could not be checked" not in _walk(outlook, "s\ns\n")
    (outlook / "claims/payrolls.toml").unlink()
    said = _walk(outlook, "s\ns\n")
    lines = [line for line in said.splitlines() if line.startswith("  1 number in it could not be checked: ")]
    assert len(lines) == 2 and all("no file exists at" in line and str(outlook) not in line for line in lines), said


@pytest.mark.parametrize("spoilt", ["jobs = {", "people = 1\n"], ids=["cut short", "without the key"])
def test_a_text_whose_number_is_gone_is_its_authors_first(outlook, at_a_terminal, spoilt):
    _a_claim_and_a_note_to_read_again(outlook)
    _write(outlook / "claims/payrolls.toml", spoilt)
    assert _list(outlook).splitlines()[1:4] == [
        "Typed numbers that are not the stored ones: 2",
        "  ! note/outlook     it says “175,000”, whose stored value is gone or cannot be read",
        "  ! claim/payrolls   it says “175,000”, whose stored value is gone or cannot be read",
    ]
    assert "[1 of" not in _walk(outlook, "")


def test_a_method_that_was_rejected_is_offered_again_to_who_rejected_it(outlook, at_a_terminal):
    _run(outlook, "review", "add", TABLE, "--scope", "method", "--verdict", "rejected", "--set", "reviewer=lee", "--set", "notes=The wrong source")
    said = _list(outlook)
    line = f"chartbook review add table/payrolls --scope method --verdict approved --project-dir {_quoted(outlook)}"
    assert f"! table/payrolls   lee rejected it: “The wrong source”\n  Once the method is changed, lee reviews it again:\n    {line}\n" in said
    assert "Whoever writes it" not in said
    _run(outlook, "review", "add", CLAIM, "--scope", "text", "--verdict", "rejected", "--set", "reviewer=sam")
    assert _walk(outlook, "") == "table/payrolls: lee rejected it: “The wrong source”, and it waits for lee.\n"
    said = _walk(outlook, "a\n", "--set", "reviewer=Lee")
    assert said.startswith("[1 of 1] table/payrolls: method\n") and "  lee rejected it: “The wrong source”.\n" in said and "1 approved." in said, said
    assert "table/payrolls" not in _list(outlook) and "claim/payrolls   sam rejected it" in _list(outlook)


def test_what_somebody_else_rejected_in_a_role_is_said_and_not_the_line_that_was_typed(outlook, at_a_terminal):
    """It said `Left for a role: 1 as validation. If that is you:` and the command that was just typed, and so on for ever."""
    _run(outlook, "review", "add", TABLE, "--scope", "method", "--verdict", "rejected", "--set", "reviewer=Ada", "--set", "role=validation", "--set", "notes=Too short")
    assert _walk(outlook, "", "--set", "role=validation") == "table/payrolls: Ada rejected it: “Too short”, and it waits for Ada.\n"
    assert "[1 of 1] table/payrolls: method, as validation\n" in _walk(outlook, "s\n", "--set", "role=validation", "--set", "reviewer=ada")


def test_who_approved_it_is_not_asked_again_where_a_rule_asks_for_two(outlook, at_a_terminal):
    """The walk took a second approval from the same person and wrote nothing, and the list said `since Cleo approved: it said 162`, of a Cleo who had approved 156 since."""
    _policy(outlook, '"claim"', 'scope = "text"\nmin_count = 2')
    assert "1 approved." in _walk(outlook, "a\n", "--set", "reviewer=Cleo")
    _data(outlook, 142000)
    _replace(outlook / "chartbook.toml", "175,000", "142,000")
    assert "since Cleo approved: it said “175,000” and says “142,000”" in _list(outlook)
    assert "1 approved." in _walk(outlook, "a\n", "--set", "reviewer=Cleo")
    before = _recorded(outlook)
    assert "approved by Cleo, and the rule asks for 2" in _list(outlook) and "175,000" not in _list(outlook)
    assert _walk(outlook, "a\n", "--set", "reviewer=cleo") == "1 that you approved already waits for someone else: claim/payrolls.\n"
    assert _recorded(outlook) == before
    assert "1 approved." in _walk(outlook, "a\n") and "Nothing to review" in _list(outlook)


def test_one_asset_and_kind_of_review_is_in_one_place_of_the_list(outlook, at_a_terminal):
    """A claim whose text changed since a person approved it, and of which an agent then said `needs a person`, was under `to read again` and under `to change first`."""
    _policy(outlook, '"claim"', 'scope = "text"\nmatch = { reviewer_type = "human" }')
    _run(outlook, "review", "add", CLAIM, "--scope", "text", "--verdict", "approved")
    _replace(outlook / "chartbook.toml", "a strong month", "a fair month")
    _run(outlook, "review", "add", CLAIM, "--scope", "text", "--verdict", "needs a person", "--set", "reviewer=codex", "--set", "reviewer_type=ai")
    (one,) = _result(_run(outlook, "review", "ls", "--json"))["todo"]
    assert one["state"] == "out of date" and "Sam approved" in one["why"] and "codex (ai) says “needs a person”" in one["why"]
    assert _list(outlook).count("claim/payrolls") == 1 and "Text, to read again: 1\n" in _list(outlook)
    # What was rejected is changed first, whoever rejected it
    _run(outlook, "review", "add", CLAIM, "--scope", "text", "--verdict", "rejected", "--set", "reviewer=codex", "--set", "reviewer_type=ai")
    (one,) = _result(_run(outlook, "review", "ls", "--json"))["todo"]
    assert one["to_type"] is None and _list(outlook).count("claim/payrolls") == 1 and "Not approved, to change first: 1\n" in _list(outlook)


def test_a_line_for_a_program_has_a_place_for_its_name_and_none_approves_what_was_rejected(outlook, monkeypatch):
    """`to_type` named no reviewer, so an agent that typed it was refused; and of a rejected table it was the line that approves it as it stands."""
    monkeypatch.setattr(cli, "_can_ask", lambda: False)
    monkeypatch.setattr(config, "get_person_name", lambda folder=None: "Sam")
    _bank(outlook)
    _run(outlook, "review", "add", TABLE, "--scope", "method", "--verdict", "rejected", "--set", "reviewer=codex")
    todo = _result(_run(outlook, "review", "ls", "--json"))["todo"]
    assert [one["id"].partition(":")[2] for one in todo if one["to_type"] is None] == [TABLE] and len(todo) == 5
    for line in filter(None, [one["to_type"] for one in todo]):
        typed = shlex.split(line)
        assert typed[-4:] == ["--set", "reviewer=NAME", "--set", "reviewer_type=ai"], line
        _run(outlook, *typed[1:])
    # As text it is the same, once the method is changed
    assert f"--set {_quoted('reviewer=NAME')} --set {_quoted('reviewer_type=ai')}" in _list(outlook)


def test_a_person_who_reviews_here_is_no_name_for_a_program(outlook, monkeypatch):
    """Git has Sam's name on this computer. Ada reviews in this project too, and an agent could record a review as Ada."""
    _run(outlook, "review", "add", TABLE, "--scope", "method", "--verdict", "rejected", "--set", "reviewer=Ada Quill")
    monkeypatch.setattr(cli, "_can_ask", lambda: False)
    monkeypatch.setattr(config, "get_person_name", lambda folder=None: "Sam")
    typed = ("review", "add", TABLE, "--scope", "method", "--verdict", "approved", "--set", "reviewer_type=ai")
    ran = _run(outlook, *typed, "--set", "reviewer=ada  quill", ok=False)
    assert ran.exit_code == 1 and "ada  quill is a person who reviews here, and a person's review is typed at a terminal. Name who reviews:" in " ".join(ran.output.split("\n")), ran.output
    line = ran.output.splitlines()[-1].strip()
    assert len(_recorded(outlook)) == 1 and f"--set {_quoted('reviewer=NAME')}" in line and CliRunner().invoke(main, shlex.split(line)[1:]).exit_code == 0
    # A name that only a program reviewed by is the program's
    _run(outlook, *typed, "--set", "reviewer=codex")
    _run(outlook, *typed, "--set", "reviewer=codex", "--set", "notes=Once more")


def test_a_site_counts_a_pinned_number_by_the_reviews_it_has_here(tmp_path, monkeypatch):
    """Under a note's title it said `1 of a pipeline that records no reviews` of a number that two people had reviewed in this very project."""
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    up = tmp_path / "up"
    _write(up / "chartbook.toml", '[project]\nid = "acme/rates"\nname = "Rates"\n[claims.ten]\nname = "Ten"\nbody = "It is [4.2 pct](#v)."\ndata = { v = { value = 4.2, unit = "pct" } }\n'
           '[claims.two]\nname = "Two"\nbody = "It is [3.9 pct](#v)."\ndata = { v = { value = 3.9, unit = "pct" } }\n')
    _write(up / "README.md", "# Rates\n")
    _commit(up)
    here = tmp_path / "here"
    _write(here / "chartbook.toml", '[project]\nid = "acme/outlook"\nname = "Outlook"\n[dependencies]\n"acme/rates" = { path = "../up", mode = "results" }\n[notes.outlook]\nname = "Outlook"\npath = "outlook.md"\n')
    _write(here / "README.md", "# Outlook\n")
    _write(here / "outlook.md", "It is [4.2 pct](cb:acme/rates:claim/ten#v) and [3.9 pct](cb:acme/rates:claim/two#v).\n")
    _commit(here)
    _run(here, "lock", "inputs")
    for scope in ("method", "text"):
        _run(here, "review", "add", "acme/rates:claim/ten", "--scope", scope, "--verdict", "approved", "--set", "reviewer=Sam")
    use_site(writer="react")
    _run(here, "docs", "build")
    records = json.loads((here / "docs" / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]
    (note,) = [one for one in records if one["kind"] == "Note"]
    assert {asset: (one["state"], one["words"]) for asset, one in note["cited_reviews"].items()} == {"acme/rates:claim/ten": ("reviewed", "Reviewed: method, text")}


def test_a_review_given_in_a_role_is_offered_again_to_that_role_alone(reviewed, at_a_terminal):
    _replace(reviewed / "chartbook.toml", "a strong month", "a fair month")
    assert "; as factcheck\n" in _list(reviewed)
    assert _walk(reviewed, "").startswith("Left for a role: 1 as factcheck. If that is you:\n")
    assert "1 approved." in _walk(reviewed, "a\n", "--set", "role=factcheck") and _list(reviewed).startswith("Nothing to review: ")


def test_what_changes_while_it_is_shown_is_shown_again(outlook, at_a_terminal, monkeypatch):
    _run(outlook, "review", "add", CLAIM, *SAM[:-2])
    _replace(outlook / "chartbook.toml", "a strong month", "a fair month")
    typed = iter(["a", "s"])

    def read(prompt):
        if (answer := next(typed)) == "a":
            _replace(outlook / "chartbook.toml", "a fair month", "a weak month")
        return answer

    monkeypatch.setattr(cli, "_read_answer", read)
    said = _walk(outlook, "")
    assert "claim/payrolls changed while it was shown. Here it is as it is now.\n" in said and said.index("a fair month") < said.index("a weak month")
    assert len(_recorded(outlook)) == 1


def test_an_agent_records_nothing_as_a_person(outlook, monkeypatch):
    monkeypatch.setattr(cli, "_can_ask", lambda: False)
    monkeypatch.setattr(config, "get_person_name", lambda folder=None: "Sam")
    _bank(outlook)
    ran = _run(outlook, "review", "add", ok=False)
    assert ran.exit_code == 1 and "Text, not yet read: 2" in ran.output and "A review is recorded one at a time:" in ran.output
    ran = CliRunner().invoke(main, ["review", "add", "--json", "--project-dir", str(outlook)])
    error = json.loads(ran.stdout)["error"]
    assert (ran.exit_code, error["code"], len(error["todo"])) == (1, "not_at_a_terminal", 5)
    typed = ("review", "add", CLAIM, "--scope", "text", "--verdict", "approved")
    ran = _run(outlook, *typed, ok=False)
    assert ran.exit_code == 1 and "Git's name here is a person's, and nobody is at a terminal." in ran.output
    line = ran.output.splitlines()[-1].strip()
    assert line.startswith("chartbook review add claim/payrolls ") and f"--set {_quoted('reviewer=NAME')} --set {_quoted('reviewer_type=ai')}" in line
    ran = _run(outlook, *typed, "--set", "reviewer=sam", "--set", "reviewer_type=human", ok=False)
    assert ran.exit_code == 1 and "A person's review is typed at a terminal" in ran.output
    assert not (outlook / "reviews").exists()
    assert CliRunner().invoke(main, shlex.split(line)[1:]).exit_code == 0
    assert [one["reviewer_type"] for one in _recorded(outlook)] == ["ai"]
    # In the name that git has it is a person's word, whatever type is said beside it
    ran = _run(outlook, *typed, "--set", "reviewer=sam", "--set", "reviewer_type=ai", ok=False)
    assert ran.exit_code == 1 and "sam is who git says works here, and a person's review is typed at a terminal." in ran.output
    line = ran.output.splitlines()[-1].strip()
    assert f"--set {_quoted('reviewer=NAME')}" in line and "reviewer=sam" not in line and CliRunner().invoke(main, shlex.split(line)[1:]).exit_code == 0
    # Any other name is a script's or an agent's, and the audit says so
    _run(outlook, "review", "add", TABLE, *LEE)
    assert _recorded(outlook)[-1]["reviewer_type"] == "ai" and "method reviewed by lee (ai, approved)" in _run(outlook, "audit", ok=False).output


def test_an_old_review_of_a_notes_definition_is_history(outlook):
    """ChartBook 0.9.1 took one of a note, and no review of now could take its place."""
    from chartbook.index import build_index

    record = next(r for r in build_index(load_manifest(outlook))["records"] if r.get("id") == "acme/outlook:note/outlook")
    _write(outlook / "reviews/old.toml", f'[[review]]\nasset = "{NOTE}"\nscope = "definition"\ntarget_hash = "{record["spec_hash"]}"\nreviewer = "ann"\nverdict = "approved"\n')
    _replace(outlook / "notes/outlook.md", "strong", "weak")
    assert "note/outlook" not in _list(outlook)
