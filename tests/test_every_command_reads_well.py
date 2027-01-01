"""What every command prints is short and easy to read: the rules of ``docs_src/contributing.md``, "What a command prints", that a test can hold.

Each line of :data:`tests.every_command.COMMANDS` is typed on the scratch computer as at a terminal of 100 columns, and so are the most
common mistakes (:data:`REFUSED`). :func:`wrong_with` has the rules, and :data:`LINES_AT_MOST` how much each command may say when all is well.
They are typed again from another folder, with a manifest that cannot be read, and in a project of hundreds of dataframes.

What is printed with ``--json`` is held by ``test_every_command_in_json.py``, and is not looked at here.
"""

from __future__ import annotations

import re
import shutil
import subprocess

import click
import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import _say
from chartbook.cli import main
from chartbook.missing import _quoted
from tests.every_command import COMMANDS, READS, Line
from tests.fixtures import remove_tree

#: How many lines each command may print here when it does what it was asked, the empty ones too. Say less before you raise one:
#: what only some need goes behind the command's ``--verbose``, or in the docs. The computer has three small projects, so a list is short.
#: Its snapshots are made with `--as-is`, and `lineage` and `ls versions` have a line under each that says what that let through
LINES_AT_MOST = {
    "add": 3, "audit": 4, "catalog build": 10, "catalog disable": 1, "catalog enable": 1, "catalog init": 1, "catalog migrate": 1, "catalog open": 3,
    "charts draw": 1, "charts get": 1, "claims audit": 3, "claims check-tex": 1, "claims get": 1, "claims show": 7, "claims unlinked": 1, "claims write": 1, "config": 5, "create-data-glimpses": 1,
    "data get-docs": 15, "data get-docs-path": 1, "data get-path": 1, "docs build": 2, "docs open": 1, "export tex": 3, "get-docs": 15, "index diff": 15,
    "init": 11, "install agents": 2, "install claude-skill": 1, "lineage": 4, "link": 2, "lock": 23, "lock inputs": 6, "lock outputs": 1, "ls": 18,
    "ls charts": 1, "ls claims": 1, "ls dataframes": 5, "ls files": 2, "ls models": 1, "ls notebooks": 1, "ls notes": 1, "ls pipelines": 3, "ls stores": 4, "ls tables": 1,
    "ls versions": 13, "path": 1, "publish": 10,
    "push": 3, "restore": 1, "review add": 1, "review ls": 9, "run": 8, "search": 3, "snapshot": 4, "store add": 4, "store export": 5, "store forget": 3, "store gc": 15,
    "store import": 2, "store info": 12, "store ls": 18, "store migrate": 2, "store move": 2, "store own": 1, "store remove": 1, "store verify": 3,
    "tables get": 1, "tables show": 6, "tables write": 1, "trust": 3, "upgrade": 23,
}
#: And how many a refusal may: what is wrong, and what to do
A_REFUSAL_AT_MOST = 8
#: But for one that lists each pipeline to build first, with its commands, and one that has a chartbook.toml to begin with
LONGER_REFUSALS = {"add acme/nobody": 18, "run": 14}

#: The mistakes that are made most, and where, with the exit code of each
REFUSED = (
    # Where there is no project, or it is not one yet
    *(Line(args, where="out", code=1) for args in (
        "run", "run --check", "lock inputs", "lock outputs", "lock --check", "snapshot", "add acme/up", "audit", "docs build", "docs open",
        "restore", "publish", "link acme/up ../up", "claims get claim/slope#slope", "tables get table/fit#ols/beta", "export tex out.tex",
        "create-data-glimpses", "review add claim/slope --scope text --verdict approved --set reviewer=Ann", "path dataframe/copy",
    )),
    Line("lineage", where="out", code=2), Line("trust", where="out"),
    # A name that is nothing here
    *(Line(args, code=1) for args in (
        "path dataframe/cpy", "path acme/up:dataframe/return", "path acme/nobody:dataframe/x", "path nonsense", "get-docs acme/nobody", "get-docs acme/up:dataframe/return",
        "add acme/nobody", "claims get claim/slope#other", "claims get claim/none#slope", "claims show claim/none", "tables get table/fit#ols/gamma", "tables show table/none", "charts get chart/plot#b/1", "charts draw none",
        "claims write claim/none --set a=1", "audit claim/none", "review add claim/none --scope text --verdict approved", "restore file/none", "run nothing",
        "data get-path --pipeline acme/up --dataframe none", "data get-path --pipeline acme/nobody --dataframe x", 
        "store own nowhere", "store remove nowhere", "store ls --store nowhere", "store move acme/nobody --to team",
        "store move acme/up --to nowhere", "store forget nobody@example.edu", "store export acme/nobody --latest --to {here}/sent", "store import {here}/study",
        "store add team {here}/more", "snapshot --store nowhere",
    )),
    Line("catalog disable acme/nobody"), Line("store ls acme/nobody"),
    # Mistyped
    *(Line(args, code=2) for args in (
        "nothing", "run --nothing", "lock inputs --only acme/nobody", "store gc --keep-days few", "claims check-tex none.tex", "index diff none.json after.json",
        "link acme/up {here}/nowhere",
    )),
    # Refused as things are, or with nothing to do
    Line("search nothing-has-this-word"), Line("run", where="lone", code=1), Line("snapshot", where="lone"), Line("snapshot", where="up"),
    Line("lock --check", where="lone"), Line("lock outputs --check", where="lone"), Line("run", where="old", code=1), Line("add acme/up", code=1), Line("ls", where="out"),
    Line("store gc --yes"), Line("restore"), Line("store add team {here}/team", code=1),
    Line("path acme/up:dataframe/other", code=1), Line("review add acme/lone:dataframe/few --verdict approved", code=1), Line("link acme/lone {here}/lone", code=1),
)

#: In a project of a few hundred dataframes, how many lines a command may print: on stdout and stderr together, as at a terminal
OF_HUNDREDS_AT_MOST = 25
#: But for one that is asked for a list of them all
LISTS_ALL = ("ls", "ls dataframes")

#: Typed in the study while stores cannot be reached, or no record in them can be read
OF_THE_STORES = (
    "ls", "ls versions", "ls dataframes", "store ls", "store ls acme/up", "store info", "store verify", "store gc --dry-run", "audit", "lineage", "lock --check",
    "run --frozen", "lock inputs --update", "path acme/up:dataframe/returns", "snapshot --store team", "snapshot --store default", "catalog build",
)

#: What a line to copy begins with
A_COMMAND = re.compile(r"^ {2,}(chartbook|git|uv|uvx|pip|pipx|python|cd|conda|export|set|\$env:\w+|setx)(?!\w) ?\S*")  # and no hash that begins with "cd"
#: What leads to a command that is typed in another project's folder, so that it does not name this one's
FOR_ANOTHER_PROJECT = ("In a pipeline that depends on it, move to it with:", "In a clone of it:")
#: The end of a sentence that another one follows on the same line
TWO_SENTENCES = re.compile(r"[^.][.!?] +[A-Z`]")
#: A command inside a sentence that tells the reader to type it
TOLD_IN_PROSE = re.compile(r"(?:\b(?:[Rr]un|[Tt]ype|[Uu]se|[Tt]ry|with) `(?:chartbook|git|uv|pip|pipx) [^`]+`|: `(?:chartbook|git|uv|pip|pipx) [^`]+`\.?$)")


def _without_paths(line: str) -> str:
    """A line without what cannot be made shorter: each path, address or other word of more than 30 letters, and the spaces that line up a list of them."""
    return " ".join(word if len(word) <= 30 else "…" for word in line.split())


def to_type(said: str) -> list[tuple[str, str]]:
    """Each command to type, with the line that leads to it: the one before it, or before the commands above it."""
    found, lead = [], ""
    for line in said.split("\n"):
        if A_COMMAND.match(line):
            found.append((lead.strip(), line.strip()))
        else:
            lead = line
    return found


def of_a_project(command: str) -> bool:
    """Whether a command is one of ChartBook's that takes --project-dir."""
    one, words = main, command.split()[1:]
    while isinstance(one, click.Group) and words and words[0] in one.commands:
        one = one.commands[words.pop(0)]
    return command.startswith("chartbook ") and any(option.name == "project_dir" for option in one.params)


def wrong_with(said: str, wide: int = 100) -> list[str]:
    """The rules that a command's words break, each with the line that breaks it."""
    wrong = []
    lines = said.split("\n")
    if "Usage: " not in said:  # and no help, which has examples
        wrong.extend(f"nothing says what this command is for: {command}" for lead, command in to_type(said) if not lead.endswith(":"))
    wrong.extend(f"a full stop behind a command: {command}" for _, command in to_type(said) if re.search(r" .*[^.]\.$", command))
    for line, after in zip(lines, [*lines[1:], ""]):
        if len(line) > wide and not A_COMMAND.match(line) and len(_without_paths(line)) > wide:
            wrong.append(f"{len(line)} columns: {line}")
        if line != line.rstrip():
            wrong.append(f"spaces at the end: {line!r}")
        if TOLD_IN_PROSE.search(line):
            wrong.append(f"a command to type is not alone on its line: {line}")
        if re.search(r"\w\((?:s|es|ies)\)", line):
            wrong.append(f"says neither one nor many: {line}")
        if not line.startswith("  ") and re.search(r"(?<![0-9a-f/\\])[0-9a-f]{40,64}(?![0-9a-f])", line):  # but whole on a line to copy
            wrong.append(f"a whole hash: {line}")
        if re.search(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", line):
            wrong.append(f"a control character: {line!r}")
        if line.startswith("Error: ") and not said.startswith("Usage: "):  # those are click's own words
            if len(line) > 120 and len(_without_paths(line)) > 120:
                wrong.append(f"an error's first line is {len(line)} letters: {line}")
            if TWO_SENTENCES.search(line):
                wrong.append(f"an error's first line is more than one sentence: {line}")
            folded = after and len(f"{line} {after.split(' ')[0]}") > wide  # the sentence goes on below, for it is longer than the terminal is wide
            if not line.endswith((".", ":", "?", "!")) and not folded and not _without_paths(line).endswith("…"):  # a path at the end is left as it is copied
                wrong.append(f"an error's first line is no sentence: {line}")
    if "\n\n\n" in said:
        wrong.append("two blank lines together")
    if said.startswith("\n"):
        wrong.append("begins with a blank line")
    if said.endswith("\n\n"):
        wrong.append("ends with a blank line")
    if "Traceback (most recent call last)" in said:
        wrong.append("a traceback")
    warned = [line for line in lines if re.match(r"(\w*Warning|Note): ", line)]
    wrong.extend(f"said twice: {line}" for line in sorted(set(warned)) if warned.count(line) > 1)
    if sum(line.startswith("Error: ") for line in lines) > 1:
        wrong.append("two errors")
    return wrong


@pytest.fixture
def said_by(computer, monkeypatch):
    """Types each line as at a terminal of 100 columns, and gives it back with what was said, the computer as it was before the first of them after each."""
    monkeypatch.setattr(_say, "columns", lambda err=False, widest=_say.WIDEST: min(100, widest))

    def each(lines):
        changed = computer.difference()  # by the test, since the computer was made
        for line in lines:
            ended = computer.run(line)
            computer.put_back()
            computer.make_differ(changed)
            assert not ended.crash, f"chartbook {line.args}, in {line.where}: {ended.crash}"
            # The questions of `init` and what was typed are on one line here, and each on its own at a terminal
            yield line, ended, ended.said.rpartition("[y/n] (n): ")[2] if line.args == "init" else ended.said
    return each


def test_every_command_has_its_number_of_lines():
    assert LINES_AT_MOST.keys() == COMMANDS.keys(), "Say in LINES_AT_MOST how many lines the command may print"


def test_what_is_said_when_all_is_well(said_by):
    wrong = []
    for name, lines in COMMANDS.items():
        for line, _, said in said_by(line for line in lines if "--json" not in line.args):
            found = wrong_with(said)
            if len(said.splitlines()) > LINES_AT_MOST[name]:
                found.append(f"{len(said.splitlines())} lines, and it may have {LINES_AT_MOST[name]}")
            if found:
                wrong.append("\n  ".join([f"chartbook {line.args}, in {line.where}:", *found, "It said:", *said.splitlines()]))
    assert not wrong, "\n\n".join(wrong)


def test_what_is_said_of_a_mistake(said_by):
    wrong = []
    for line, ended, said in said_by(REFUSED):
        found = wrong_with(said)
        if ended.code != line.code:
            found.append(f"exit {ended.code}, and it is {line.code} here")
        if ended.code and "Error: " not in said:
            found.append("it is refused, and no line begins with Error:")
        if ended.code and len(said.splitlines()) > LONGER_REFUSALS.get(line.args, A_REFUSAL_AT_MOST):
            found.append(f"{len(said.splitlines())} lines")
        if found:
            wrong.append("\n  ".join([f"chartbook {line.args}, in {line.where}:", *found, "It said:", *said.splitlines()]))
    assert not wrong, "\n\n".join(wrong)


def test_from_another_folder_a_command_to_type_names_the_project(computer, said_by):
    """Typed with --project-dir, a command says to type what works from where the person stands."""
    (computer.study / "extra.py").write_text("", encoding="utf-8")  # so that `lock outputs` asks for a build first
    lines = [line for line in dict.fromkeys([*READS, *REFUSED, *COMMANDS["snapshot"], *COMMANDS["lock inputs"], *COMMANDS["upgrade"], Line("lock outputs", code=1)])
             if line.where in ("study", "up", "lone", "old") and of_a_project(f"chartbook {line.args}") and "--json" not in line.args and line.args != "lock"]
    wrong, named = [], 0
    for line, _, said in said_by(line._replace(args=f"{line.args} --project-dir {{here}}/{line.where}", where="out") for line in lines):
        folder = _quoted(computer.here / line.args.rpartition("/")[2])
        as_typed = _quoted(f"{computer.here}/{line.args.rpartition('/')[2]}")  # `upgrade` says the folder as it was given
        for lead, command in to_type(said):
            option = "-C" if command.startswith("git ") else "--project-dir"
            if lead in FOR_ANOTHER_PROJECT or lead.startswith("In a clone of the repository of ") or not (of_a_project(command) or option == "-C"):
                continue
            named += 1
            if not any(f" {option} {one}" in command for one in (folder, as_typed)):
                wrong.append(f"chartbook {line.args}, in {line.where}, does not name the project in: {command}")
    assert not wrong, "\n".join(wrong)
    assert named > 12, "it looked at too few"


def test_a_manifest_that_cannot_be_read_is_said_one_way(computer, said_by):
    (computer.study / "chartbook.toml").write_text("[project\n", encoding="utf-8")
    wrong, errors = [], {}
    for line, ended, said in said_by(line for line in dict.fromkeys(line for lines in COMMANDS.values() for line in lines) if line.where == "study" and "--json" not in line.args):
        found = wrong_with(said)
        if "Error: " in said and of_a_project(f"chartbook {line.args}"):
            errors.setdefault(said[said.index("Error: "):].strip(), []).append(line.args)
        if found:
            wrong.append("\n  ".join([f"chartbook {line.args}:", *found, "It said:", *said.splitlines()]))
    assert not wrong, "\n\n".join(wrong)
    (most, of), *others = sorted(errors.items(), key=lambda one: -len(one[1]))
    assert most.startswith("Error: chartbook.toml is not valid TOML") and len(of) > 25
    assert not others, others


def test_a_review_of_a_pipeline_says_its_commit(computer, said_by):
    (_, ended, said), = said_by([Line("review add acme/up --verdict approved --set reviewer=Ann")])
    at = re.search(r", at commit (\S+): ", said)
    commits = subprocess.run(["git", "rev-list", "--all"], cwd=computer.up, capture_output=True, text=True, check=True).stdout
    assert ended.code == 0 and at and re.search(rf"(?m)^{re.escape(at[1])}", commits) and len(at[1]) == 7, said


def test_in_a_project_of_hundreds_of_dataframes(computer, said_by):
    """What was asked for is still on the screen: of a list that grows with the project, the first few are said, and how many more."""
    with (computer.up / "chartbook.toml").open("a", encoding="utf-8", newline="\n") as file:
        file.writelines(f'\n[dataframes.month_{number:03d}]\npath = "./_data/returns.parquet"\n' for number in range(200))
    computer.commit(computer.up)
    for line in (Line("snapshot --as-is --store team", where="up"), Line("lock inputs --update")):
        ended = computer.run(line)
        assert ended.code == 0 and len(ended.said.splitlines()) <= OF_HUNDREDS_AT_MOST, ended.said
    built = [Line(args, where="up") for args in (
        "lock outputs --as-is", "run --check", "run", "create-data-glimpses", "docs build -f", "publish", "lineage", "audit", "path dataframe/none", "restore file/none",
        "store info", "store ls acme/up", "store gc --dry-run",
    )] + [Line(args) for args in ("path acme/up:dataframe/none", "lock inputs --check", "get-docs acme/up", *LISTS_ALL)]
    not_built = [Line(args, where="up") for args in ("run --check", "create-data-glimpses", "docs build -f", "lock outputs --as-is", "lock --check", "snapshot --as-is", "publish")]
    rows_changed = [Line(args, where="up") for args in ("lock --check", "lock outputs", "lock outputs --update --as-is", "snapshot --as-is")]
    moved = [Line(args) for args in ("lock inputs --update", "audit", "store verify")]
    wrong = []

    def look(lines):
        for line, _, said in said_by(lines):
            found = wrong_with(said)
            if len(said.splitlines()) > OF_HUNDREDS_AT_MOST and line.args not in LISTS_ALL:
                found.append(f"{len(said.splitlines())} lines, and it may have {OF_HUNDREDS_AT_MOST}")
            if found:
                wrong.append("\n  ".join([f"chartbook {line.args}, in {line.where}:", *found, "It said:", *said.splitlines()[:40]]))

    look(built)
    shutil.copyfile(computer.up / "_data" / "returns.parquet", computer.root / "returns.parquet")
    assert computer.run(Line("lock outputs --as-is", where="up")).code == 0
    changed = pl.read_parquet(computer.root / "returns.parquet").with_columns(pl.col("ret") + 1)
    changed.write_parquet(computer.up / "_data" / "returns.parquet")
    look(rows_changed)
    assert computer.run(Line("lock outputs --update --as-is", where="up")).code == 0
    computer.commit(computer.up)
    assert computer.run(Line("snapshot --as-is --store team", where="up")).code == 0
    look(moved)
    (computer.up / "_data" / "returns.parquet").unlink()
    look(not_built)
    assert not wrong, "\n\n".join(wrong)


@pytest.mark.parametrize("state", ["stores away", "no record can be read"])
def test_when_the_stores_cannot_be_read(computer, said_by, state):
    if state == "stores away":
        for store in (computer.default, computer.team):
            store.rename(store.with_name(f"{store.name}-away"))
    else:
        for record in [*computer.default.rglob("snapshot.json"), *computer.team.rglob("snapshot.json")]:
            record.chmod(0o644)
            record.write_text("{not json", encoding="utf-8")
    wrong = []
    for line, ended, _ in said_by(Line(args) for args in OF_THE_STORES):
        found = [f"the program broke: {ended.crash}"] if ended.crash else []
        found += wrong_with(ended.said)
        lines = len(ended.said.splitlines())
        if lines > OF_HUNDREDS_AT_MOST and line.args != "store verify":  # which is asked for each file that is wrong
            found.append(f"{lines} lines")
        if line.args.startswith("ls") and re.search(r"\byet\b", ended.said):
            found.append("it says there is nothing yet, of what could not be read")
        if not re.search(r"cannot be read|cannot be reached|is not there|not listed|not in your stores|Cannot read|could not be read|unreadable", ended.said):
            found.append("it does not say that something could not be read")
        if found:
            wrong.append("\n".join([f"chartbook {line.args}:", *(f"  {one}" for one in found), ended.said]))
    assert not wrong, f"With {state}:\n\n" + "\n".join(wrong)


def test_help_has_a_whole_line_for_each_command():
    """At 80 columns: click ends one that does not fit in ``...``, which says nothing of the rest."""
    wrong = []
    groups = [((), main)]
    while groups:
        path, group = groups.pop()
        groups += [((*path, name), one) for name, one in group.commands.items() if isinstance(one, click.Group)]
        said = CliRunner().invoke(main, [*path, "--help"], terminal_width=80).output
        for name, one in group.commands.items():
            if one.hidden:
                continue
            listed = [line for line in said.splitlines() if re.match(rf"  (chartbook )?{' '.join([*path, name]) if path else name}  +\S|  {name}  +\S", line)]
            if not listed or listed[-1].rstrip().endswith(".") or len(listed[-1]) > 80:
                wrong.append(f"chartbook {' '.join([*path, name])}: {listed}")
    assert not wrong, "Give each a short_help of a few words, with no full stop:\n" + "\n".join(wrong)


# --- That each rule finds what breaks it ---------------------------------------------


@pytest.mark.parametrize("said, found", [
    ("word " * 25, "columns"),
    ("Done. \n", "spaces at the end"),
    ("Error: There is no pin. Run `chartbook lock inputs`.\n", "not alone"),
    ("To make one: `chartbook snapshot`\n", "not alone"),
    ("To move it:\n  chartbook lock inputs --update.\n", "a full stop behind a command"),
    ("3 snapshot(s)\n", "neither one nor many"),
    ("Snapshot of " + "0123456789" * 4 + "\n", "a whole hash"),
    ("Name: \x1b[31mred\n", "a control character"),
    (f"Error: {'word ' * 24}ends.\n", "an error's first line is"),
    ("Error: It is not there. It never was.\n", "more than one sentence"),
    ("Error: not there\n", "no sentence"),
    ("One\n\n\nTwo\n", "two blank lines"),
    ("\nOne\n", "begins with a blank line"),
    ("One\n\n", "ends with a blank line"),
    ("Traceback (most recent call last):\n", "a traceback"),
    ("Warning: it is old.\nDone\nWarning: it is old.\n", "said twice"),
    ("UserWarning: it is old.\nUserWarning: it is old.\n", "said twice"),
    ("Error: One.\nError: Two.\n", "two errors"),
    ("Error: There is no pin.\n  chartbook lock inputs\n", "nothing says what this command is for"),
    ("To make one:\n  chartbook snapshot\nOr:\n  chartbook run --snapshot\n\n  chartbook run\n", "nothing says what this command is for"),
])
def test_a_rule_that_is_broken_is_found(said, found):
    assert any(found in one for one in wrong_with(said)), wrong_with(said)


def test_what_may_be_long_is_let_be():
    assert not wrong_with("Error: No chartbook.toml in /a/" + "folder/" * 20 + "x.\nTo begin a project:\n  chartbook init --project-dir /a/" + "folder/" * 20 + "x\n")


def test_too_many_lines_and_a_new_command_are_found(said_by, monkeypatch):
    with monkeypatch.context() as patch:
        patch.delitem(LINES_AT_MOST, "run")
        with pytest.raises(AssertionError, match="LINES_AT_MOST"):
            test_every_command_has_its_number_of_lines()
    monkeypatch.setitem(LINES_AT_MOST, "run", 3)
    monkeypatch.setitem(globals(), "COMMANDS", {"run": COMMANDS["run"]})
    with pytest.raises(AssertionError, match="8 lines, and it may have 3"):
        test_what_is_said_when_all_is_well(said_by)


# --- One ID in two projects -----------------------------------------------------------


class TestTwoProjectsOfOneId:
    """What lists everything lists the rest, and says which is left out and why; what writes or reads by that ID stops."""

    @pytest.fixture
    def claimed(self, computer):
        """``acme/lone`` is another project's ID too, and that one's snapshot is in the store ``team``."""
        other = computer.here / "more" / "other"
        shutil.copytree(computer.lone, other, ignore=shutil.ignore_patterns(".git", "_data"))
        computer.git(other, "init", "-q", "-b", "main")
        computer.commit(other)
        made = computer.run(Line("snapshot --as-is --store team", where="more/other"))
        assert made.code == 0, made.said
        yield computer
        remove_tree(other)

    @pytest.mark.parametrize("args, rest", [("ls", "acme/study"), ("ls dataframes", "acme/up:dataframe/returns"), ("search returns", "acme/up:dataframe/returns"), ("catalog build", "acme/study")])
    def test_what_lists_all_lists_the_rest_and_says_it_once(self, claimed, args, rest):
        ended = claimed.run(Line(args))
        assert ended.code == 0 and not ended.crash, ended.said
        assert rest in ended.said
        assert "acme/lone:dataframe" not in ended.said and "\nacme/lone " not in ended.said
        warned = [line for line in ended.said.splitlines() if line.startswith("Warning: ")]
        assert len(warned) == 1 and "acme/lone" in warned[0], ended.said
        assert ended.said.count("  first_commit = ") == 2, "each of the two has the line that chooses it"
        assert "\n  chartbook catalog disable acme/lone\n" in ended.said
        assert not wrong_with(ended.said)

    @pytest.mark.parametrize("args, code", [("path acme/lone:dataframe/few", 1), ("get-docs acme/lone", 1), ("add acme/lone", 1)])
    def test_what_is_of_that_id_stops(self, claimed, args, code):
        ended = claimed.run(Line(args))
        assert ended.code == code and "Error: " in ended.said and "acme/lone" in ended.said, ended.said
        assert not claimed.pins().get("acme/lone"), "nothing is pinned of it"
