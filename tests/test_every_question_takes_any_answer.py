"""Every question ends well, whatever is typed at it, and whatever happened to the project while the person thought: no traceback.

`chartbook review add` showed a sentence, and the data moved before the person pressed `a`: what refused the review was a traceback. A person may
take an hour to answer. A build runs meanwhile, an editor saves half a file, a branch is switched.

The questions are found in the code. One that no command here comes to must be in ``ELSEWHERE``, with the file whose tests answer it.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import click
import pytest

import chartbook
from chartbook import cli
from tests.every_command import Computer, Line
from tests.test_every_command_it_names_works import STATES

CODE = Path(chartbook.__file__).parent
#: What asks a person, by the names that the code calls it by; and what only hands a question on
ASKS, HANDS_ON = ("confirm", "prompt", "_confirm", "_read_answer", "_line_typed"), ("_confirm", "_read_answer", "_line_typed")
#: The questions that no line of ASKED comes to: each function, with the file that answers it
ELSEWHERE = {
    "_render_site": "test_site_files_of_a_person.py",
    "_offer_to_add": "test_run_asks_to_add.py",
    "_open_a_store_of_yours": "test_run_builds_and_snapshot_is_typed.py",
    "make": "test_run_builds_and_snapshot_is_typed.py",
    "_offer_to_remove": "test_store_owners.py",
    "store_migrate": "test_migrate.py",
}
#: They are called so, and ask nobody: a store's writer, which makes sure that nothing changed; and what every command calls with `auto_confirm`
ASK_NOBODY = {"_before_record", "write", "validate_cli_paths"}


def _a_file_changed(computer: Computer) -> None:
    assert computer.run(Line("lock outputs", where="lone")).code == 0
    (computer.lone / "few.csv").write_text("a\n9\n", encoding="utf-8", newline="\n")
    (computer.lone / "_data" / "big.bin").write_bytes(b"other bytes")


def _by_hand(computer: Computer) -> None:
    """What ChartBook wrote for an agent was changed by hand."""
    for args in ("install agents -f", "install claude-skill -f"):
        assert computer.run(Line(args, where="lone")).code == 0
    for file in [*computer.lone.rglob("AGENTS.md"), *computer.home.rglob("SKILL.md")]:
        file.write_text(re.sub(r"(?m)^(#+ .*)$", r"\1 (ours)", file.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")


def _a_verifier(computer: Computer) -> None:
    with open(computer.study / "chartbook.toml", "a", encoding="utf-8", newline="\n") as file:
        file.write('[[claims.slope.verified_by]]\ntool = "pytest"\ntarget = "check.py::test_it"\n')
    STATES["not trusted"](computer)


#: The commands that ask, each in a state of the computer where it does
ASKED = [
    ("as it is", Line("catalog open"), "catalog_open"),
    ("as it is", Line("config"), "config"),
    ("as it is", Line("store gc --keep-days 0"), "store_gc"),
    ("as it is", Line("store forget someone@example.edu"), "store_forget"),
    ("no catalog", Line("ls"), "_catalog_or_make_one"),
    ("no catalog", Line("get-docs acme/up"), "_catalog_or_make_one"),
    ("not trusted", Line("run --frozen"), "_ask"),
    ("not trusted", Line("publish"), "_ask"),
    ("a store of ChartBook 0.5", Line("store migrate --store team"), "_move_from_0_5"),
    ("another dependency", Line("lock inputs"), "lock_inputs"),
    ("a file changed", Line("lock outputs", where="lone"), "confirm_changes"),
    ("changed by hand", Line("install agents", where="lone"), "install_agents"),
    ("changed by hand", Line("install claude-skill"), "install_claude_skill"),
    ("a verifier", Line("audit --run-verifiers"), "_audit_command_body"),
    ("reviews asked for", Line("review add --set reviewer=Zoe"), "_review_this"),
    ("a number typed again", Line("review add --set role=lead --set reviewer=Zoe"), "_verdict_typed"),
]
HERE = {"as it is": lambda computer: None, "a file changed": _a_file_changed, "changed by hand": _by_hand, "a verifier": _a_verifier, **STATES}
ANSWERS = {"yes": "y\n", "no": "n\n", "Enter": "\n", "no answer that it knows": "perhaps\n" * 2, "the end of input": "", "approve": "a\n", "reject": "r\nIt is wrong.\n"}


def _questions() -> set[str]:
    """The functions of ChartBook that ask a person something."""
    found = set()

    def read(node, inside):
        for child in ast.iter_child_nodes(node):
            called = getattr(child, "func", None)
            if (getattr(called, "id", None) or getattr(called, "attr", None)) in ASKS:
                found.add(inside)
            read(child, child.name if isinstance(child, ast.FunctionDef) else inside)

    for file in CODE.rglob("*.py"):
        read(ast.parse(file.read_text(encoding="utf-8")), "")
    return found - set(HANDS_ON) - ASK_NOBODY


@pytest.fixture
def at_a_terminal(computer, monkeypatch):
    """The computer, with a person at its terminal; the functions that asked, in order; and what happens as each is asked."""
    asked, meanwhile = [], []

    def heard(ask):
        def asks(*args, **kwargs):
            frame, by = sys._getframe(1), []
            while frame is not None:
                if Path(frame.f_code.co_filename).is_relative_to(CODE):
                    by.append(frame.f_code.co_name)
                frame = frame.f_back
            asked.append(by)
            happens = meanwhile.pop(0) if meanwhile else None
            if happens:
                happens()
            return ask(*args, **kwargs)
        return asks

    monkeypatch.setattr(cli, "_can_ask", lambda: True)
    for ask in ("confirm", "prompt"):
        monkeypatch.setattr(click, ask, heard(getattr(click, ask)))
    return computer, asked, meanwhile


@pytest.mark.parametrize("state, line, asks", ASKED, ids=lambda one: one if isinstance(one, str) else one.args)
def test_any_answer_ends_well(at_a_terminal, state, line, asks):
    computer, asked, _ = at_a_terminal
    HERE[state](computer)
    made, wrong = computer.difference(), []

    for what, answer in ANSWERS.items():
        computer.put_back()
        computer.make_differ(made)
        asked.clear()
        ended = computer.run(line._replace(typed=answer))
        assert asked, f"`chartbook {line.args}` asks nothing now:\n{ended.said}"
        wrong += [f"at {what!r}: {ended.crash}"] if ended.crash else []
    reached = {name for by in asked for name in by}
    assert asks in reached, f"`chartbook {line.args}` does not come to the question of `{asks}` now"
    assert not wrong, "\n".join(wrong)


#: And with them, the questions of ELSEWHERE that a line comes to at once
ASKED_TOO = [
    ("another's site", Line("docs build")),
    ("as it is", Line("init", where="out")),
]


def _anothers_site(computer: Computer) -> None:
    """A site's folder that an older ChartBook made: whose files are in it is not known."""
    from chartbook.incremental import SITE_LIST

    (computer.study / "docs" / SITE_LIST).unlink()


@pytest.mark.parametrize("state, line", [*(one[:2] for one in ASKED), *ASKED_TOO], ids=lambda one: one if isinstance(one, str) else one.args)
def test_nobody_is_asked_where_nobody_is(computer, monkeypatch, state, line):
    """A program that runs `chartbook docs build` with an open pipe waited for ever, and every later build for that one. What stops says what to type, and that asks nothing."""
    asked = []
    for ask in ("confirm", "prompt"):
        monkeypatch.setattr(click, ask, lambda text="", *_, **__: asked.append(text))
    monkeypatch.setattr("cookiecutter.prompt.read_user_variable", lambda *_, **__: asked.append("cookiecutter"))
    {**HERE, "another's site": _anothers_site}[state](computer)
    ended = computer.run(line._replace(typed=""))
    assert not asked and not ended.crash, f"`chartbook {line.args}` asks: {asked}\n{ended.crash}"
    assert "at a terminal here to answer" in ended.said or line not in {one for _, one in ASKED_TOO}, ended.said
    if "at a terminal here to answer" in ended.said:
        named = re.search(r"To do it without a question:\n  chartbook (.+)", ended.said)
        assert ended.code == 1 and named, ended.said
        # As a shell hands it on: on Windows an address is printed in quotation marks
        typed = named[1].replace('"', "").replace("path/to/catalog.toml", str(computer.user / ".chartbook" / "catalog.toml"))
        again = computer.run(line._replace(args=typed, typed=""))
        assert not asked and again.code == 0 and "at a terminal here" not in again.said, again.said


def test_a_site_is_not_waited_for_on_an_open_pipe(computer):
    """As an agent runs it: a pipe for the input that nobody writes to, and never closes."""
    import os
    import subprocess

    _anothers_site(computer)
    with subprocess.Popen(
        [sys.executable, "-m", "chartbook.cli", "docs", "build"], cwd=computer.study, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env={**os.environ, "CHARTBOOK_TRUST": "all"}, text=True, encoding="utf-8",
    ) as running:
        try:
            assert running.wait(timeout=90) == 1
            said = running.stdout.read()
        finally:
            running.kill()
    assert "chartbook docs build -f" in said and "earlier version of ChartBook built" in said, said


#: They are asked by who looked already whether a person is there
ASKED_ALREADY = {"_ask": "what calls `_ask_to_trust_a_folder`", "_review_this": "review_add", "_verdict_typed": "review_add", "make": "_asked_which_stores"}


def test_every_question_first_looks_whether_somebody_is_there():
    """Each function that asks has the look in itself, or is in ASKED_ALREADY with who has it."""
    without = set()
    for file in CODE.rglob("*.py"):
        for one in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if not isinstance(one, ast.FunctionDef) or one.name in {*HANDS_ON, *ASK_NOBODY}:
                continue
            calls = {getattr(call.func, "id", None) or getattr(call.func, "attr", None) for call in ast.walk(one) if isinstance(call, ast.Call)}
            if calls & set(ASKS) and not calls & {"_can_ask", "_needs_an_answer"}:
                without.add(one.name)
    assert without == set(ASKED_ALREADY)


def test_every_question_is_here_or_is_answered_elsewhere():
    here = {asks for _, _, asks in ASKED}
    assert _questions() == here | set(ELSEWHERE), "a question with no line in ASKED, or one that is gone"
    assert not [name for name in ELSEWHERE.values() if not (Path(__file__).parent / name).is_file()]
    assert not here & set(ELSEWHERE)


def _approvals(computer: Computer) -> list[str]:
    """Each review that Zoe or Kim gave, and of what."""
    from chartbook import tomlfile

    return sorted(f"{one['reviewer']}: {one['scope']} of {one['asset']}" for file in computer.study.glob("reviews/*.toml") for one in tomlfile.read(file)["review"] if one["reviewer"] in ("Zoe", "Kim"))


@pytest.mark.parametrize("asked_for", [1, 2], ids=["one approval asked for", "two asked for"])
def test_an_answer_that_is_taken_is_written_and_is_asked_for_once(at_a_terminal, asked_for):
    """Where a rule asks for two approvals, the walk offered an asset again to who had approved it, took the answer, and wrote nothing."""
    computer, asked, _ = at_a_terminal
    HERE["reviews asked for"](computer)
    manifest = computer.study / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace('label = "Somebody read it"', f'label = "Somebody read it"\nmin_count = {asked_for}'), encoding="utf-8", newline="\n")
    first = computer.run(Line("review add --set reviewer=Zoe", typed="a\n" * 50))
    given = _approvals(computer)
    assert len(given) == len(asked) == len(set(given)) == 2, first.said
    asked.clear()
    again = computer.run(Line("review add --set reviewer=Zoe", typed="a\n" * 50))
    assert _approvals(computer) == given and not asked, again.said
    assert ("2 that you approved already wait for someone else: " in again.said) == (asked_for == 2), again.said
    # And somebody else is asked, and told what it waits for
    other = computer.run(Line("review add --set reviewer=Kim", typed="a\n" * 50))
    assert len(_approvals(computer)) == 2 * asked_for and len(asked) == (2 if asked_for == 2 else 0), other.said


def _gone(file: Path) -> None:
    file.unlink()


def _half_written(file: Path) -> None:
    held = file.read_bytes()
    # And the start of a next table: the half alone may end with a whole one, by the length of the folder's name in it
    file.write_bytes(held[: len(held) // 2] + b"\n[")


def _another_number(file: Path) -> None:
    file.write_bytes(re.sub(rb"(?<=\d\.)\d", b"7", file.read_bytes()))


#: Those that read the project again once they are answered
READ_AGAIN = [("not trusted", "run --frozen"), ("another dependency", "lock inputs"), ("reviews asked for", "review add --set reviewer=Zoe")]


@pytest.mark.parametrize("state, args", READ_AGAIN)
def test_what_happens_to_the_project_meanwhile_ends_well(at_a_terminal, state, args):
    """A file that the command read is gone, half written or has another number, by the time that the answer is yes."""
    computer, asked, meanwhile = at_a_terminal
    review = args.startswith("review")
    HERE[state](computer)
    made, crashed = computer.difference(), {}
    questions = 1
    if review:
        computer.run(Line(args, typed="s\n" * 50))
        questions = len(asked)
        assert questions == 2, "one of a claim here, and one of acme/up's"
    for name in ("chartbook.toml", "chartbook.lock", "claims/slope.toml", "reviews/slope.toml"):
        for happens in (_gone, _half_written, _another_number):
            for at in range(1, questions + 1):
                computer.put_back()
                computer.make_differ(made)
                meanwhile[:] = [None] * (at - 1) + [lambda name=name, happens=happens: happens(computer.study / name)]
                ended = computer.run(Line(args, typed="s\n" * (at - 1) + ("a\nq\n" if review else "y\n")))
                assert not meanwhile, f"`chartbook {args}` asks nothing now:\n{ended.said}"
                if ended.crash:
                    crashed[name, happens.__name__] = ended.crash
                if review and name == "chartbook.toml" and happens is not _another_number:
                    said = ended.said[ended.said.rindex("Error: "):]
                    assert ended.code and "is not recorded: chartbook.toml is " in said, said
                    assert not [one for one in computer.study.glob("reviews/*.toml") if "Zoe" in one.read_text(encoding="utf-8")]
    assert not crashed, "\n".join(f"{name} {what}: {crash}" for (name, what), crash in crashed.items())
