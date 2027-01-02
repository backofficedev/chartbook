"""Every ``chartbook`` command that a message tells a person to type works where they stand (about 20 past bugs).

Every command is typed in each of a few states that make it say what to do: nothing built, no lockfile, a store away, a store of ChartBook
0.5. One that takes ``--project-dir`` is typed from another folder with it, which is where a message that forgets the folder shows. Then
each command that the message names:

- exists, with the words and options it is named with;
- says the folder, if it works on a project and the message was given for one in another folder;
- says the store, if it works on one and there are several: one that takes no folder is typed as it is named, and is not answered with
  "Select a store", with itself, or with itself and more words;
- is not the command that was just typed, refused or not: it says the same again.

One that is alone on its line is typed (:func:`_where_it_leads`): it does what it was said to be for, or is refused with another that does,
and so on, and never back to one that was typed before. What is said to show something has something to show.

And no line of what a command says has a word of the program's own in it: ``None``, ``,,``, ``.;``, a ``{name}`` not filled in.

Name a command in a message with ``missing.command_in`` or ``run.in_its_folder(folder)`` after it. A place said in words will do too:
"in a clone of it", "in FOLDER".
"""

from __future__ import annotations

import re
import shlex

import click
import pytest

from chartbook import cli
from chartbook.cli import main
from tests.every_command import LINES, Computer, Line
from tests.fixtures import remove_tree
from tests.links_of_a_site import A_PROGRAMS
from tests.test_every_command_reads_well import FOR_ANOTHER_PROJECT, to_type


def _nothing_built(computer: Computer) -> None:
    remove_tree(computer.study / "_output")
    remove_tree(computer.up / "_data")


def _no_lockfile(computer: Computer) -> None:
    (computer.study / "chartbook.lock").unlink()


def _edited(computer: Computer) -> None:
    for file in (computer.study / "build.py", computer.up / "build.py", computer.lone / "README.md"):
        file.write_text(file.read_text(encoding="utf-8") + "\n# Edited\n", encoding="utf-8", newline="\n")


def _store_away(computer: Computer) -> None:
    remove_tree(computer.team)


def _a_pin_no_store_has(computer: Computer) -> None:
    """acme/study rests on, links to and draws a dataframe and a chart of acme/up, whose pinned snapshot is in no store of this computer."""
    _with(computer.up / "chartbook.toml", "[project]", "[charts.seen]\nname = \"Seen\"\ndata = \"dataframe/returns\"\nx = \"day\"\ny = [\"ret\"]\n\n[project]")
    computer.commit(computer.up)
    _typed(computer, "up", "run --remake", "snapshot --as-is --store team")
    manifest = computer.study / "chartbook.toml"
    _with(manifest, 'body = "The slope is', 'body = "As [theirs](cb:acme/up:chart/seen) shows, the slope is')
    _with(manifest, 'data_path = "claims/slope.toml"', 'data_path = "claims/slope.toml"\ndepends_on = ["acme/up:chart/seen", "dataframe/copy"]')
    with open(manifest, "a", encoding="utf-8", newline="\n") as file:
        file.write('[charts.ours]\nname = "Ours"\ndata = "acme/up:dataframe/returns"\nx = "day"\ny = ["ret"]\n')
    _typed(computer, "study", "lock inputs --update", "run")
    computer.commit(computer.study)
    _typed(computer, "study", "run")
    for held in computer.stores.values():  # each store is there, with nothing in it
        for one in held.iterdir() if held.is_dir() else ():
            if one.is_dir():
                remove_tree(one)


def _no_catalog(computer: Computer) -> None:
    (computer.user / ".chartbook" / "catalog.toml").unlink()


def _older_store(computer: Computer) -> None:
    from tests.store_of_0_5 import laid_out_as_0_5

    for held in (computer.team / "_chartbook").iterdir():
        if held.is_dir() and held.name not in ("roots", "origins", "tmp", "unowned"):  # 0.5 kept no more than these
            remove_tree(held)
        elif held.is_file():
            held.chmod(0o600)
            held.unlink()
    laid_out_as_0_5(computer.team)


def _by_its_folder(computer: Computer) -> None:
    """``acme/up`` is named by its folder now, and the pins are of the store's."""
    manifest = computer.study / "chartbook.toml"
    text = manifest.read_text(encoding="utf-8")
    assert '"acme/up" = {}' in text
    manifest.write_text(text.replace('"acme/up" = {}', '"acme/up" = { path = "../up" }'), encoding="utf-8", newline="\n")


def _another_dependency(computer: Computer) -> None:
    manifest = computer.study / "chartbook.toml"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(text.replace('"acme/up" = {}', '"acme/up" = {}\n"acme/lone" = {}'), encoding="utf-8", newline="\n")


def _not_trusted(computer: Computer) -> None:
    (computer.user / ".chartbook" / "trust.toml").unlink()


#: Who reviews what in acme/study: each kind of asset is in a rule, with a role and without, and what it reads of another project is too
ITS_RULES = """
[policy.dependencies]
reviews = "adopt"
[[policy.reviews]]
kinds = ["claim", "table", "model", "chart", "dataframe", "notebook"]
scope = "method"
label = "A lead approved how it is made"
match = { role = "lead" }
[[policy.reviews]]
kinds = ["claim"]
scope = "text"
label = "Somebody read it"
[[policy.reviews]]
kinds = ["note", "file"]
scope = "text"
label = "Signed"
match = { role = "signoff", reviewer_type = "human" }
"""
A_CLAIM_OF_ITS_OWN = '[claims.level]\nname = "Level"\nbody = "It is [1.5](#v)."\ndata = { v = 1.5 }\n'


def _with(file, old: str, new: str) -> None:
    text = file.read_text(encoding="utf-8")
    assert old in text, f"{file.name} has no {old!r}"
    file.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def _typed(computer: Computer, where: str, *lines: str) -> None:
    for args in lines:
        ended = computer.run(Line(args, where=where))
        assert ended.code == 0 and not ended.crash, f"chartbook {args}: {ended.crash}{ended.said}"


def _reviews_asked_for(computer: Computer) -> None:
    """A policy asks for reviews that nobody gave, one of a claim of acme/up among them, and a table names its code."""
    with open(computer.up / "chartbook.toml", "a", encoding="utf-8", newline="\n") as file:
        file.write(A_CLAIM_OF_ITS_OWN)
    computer.commit(computer.up)
    _typed(computer, "up", "snapshot --as-is --store team")
    manifest = computer.study / "chartbook.toml"
    (computer.study / "claims" / "slope.toml").write_text('slope = { value = 0.42, unit = "pct" }\n', encoding="utf-8", newline="\n")
    _with(manifest, "[0.42](#slope)", "[0.42 pct](#slope)")
    _with(manifest, 'path = "tables/fit.toml"', 'path = "tables/fit.toml"\ncode = "build.py"')
    _with(manifest, 'data_path = "claims/slope.toml"', 'data_path = "claims/slope.toml"\ndepends_on = ["acme/up:claim/level", "dataframe/copy"]')
    with open(manifest, "a", encoding="utf-8", newline="\n") as file:
        file.write(ITS_RULES)
    _typed(computer, "study", "lock inputs --update", "run")
    computer.commit(computer.study)


def _reviews_out_of_date(computer: Computer) -> None:
    """Every kind of asset was reviewed, and then: new data that is not typed again, other words, other code, a rejection."""
    _reviews_asked_for(computer)
    for ref in ("claim/slope", "table/fit", "model/ar", "chart/plot", "dataframe/copy", "notebook/look"):
        _typed(computer, "study", f"review add {ref} --scope method --verdict approved --set role=lead --set reviewer=Lee")
    for ref in ("claim/slope", "note/report", "file/parameters"):
        _typed(computer, "study", f"review add {ref} --scope text --verdict approved --set role=signoff --set reviewer=Kim")
    computer.commit(computer.study)
    (computer.study / "claims" / "slope.toml").write_text('slope = { value = 0.30000000000000004, unit = "pct" }\n', encoding="utf-8", newline="\n")
    _with(computer.study / "chartbook.toml", 'docs = "A model."', 'docs = "A **model** of [the slope](cb:claim/slope)."')
    _with(computer.study / "report.md", "And more.", "And *less*.")
    _with(computer.study / "build.py", "import shutil", "import shutil  # as before")
    _typed(computer, "study", "review add chart/plot --scope method --verdict rejected --set reviewer=Ben --set role=lead")


def _typed_again(computer: Computer) -> None:
    """The same, once the number is typed again: what is left is for the reviewers."""
    _reviews_out_of_date(computer)
    _with(computer.study / "chartbook.toml", "[0.42 pct](#slope)", "[0.3 pct](#slope)")
    _with(computer.study / "paper.tex", "{0.42}", "{0.30\\%}")
    _typed(computer, "study", "run")


def _their_review_out_of_date(computer: Computer) -> None:
    """A claim of acme/up was reviewed there, and then its words changed; acme/study rests on it, takes its reviews for its own and has no rule."""
    with open(computer.up / "chartbook.toml", "a", encoding="utf-8", newline="\n") as file:
        file.write(A_CLAIM_OF_ITS_OWN)
    _typed(computer, "up", "review add claim/level --scope text --verdict approved --set reviewer=Kim")
    _with(computer.up / "chartbook.toml", "It is [1.5]", "It was [1.5]")
    computer.commit(computer.up)
    _typed(computer, "up", "snapshot --as-is --store team")
    _with(computer.study / "chartbook.toml", 'data_path = "claims/slope.toml"', 'data_path = "claims/slope.toml"\ndepends_on = ["acme/up:claim/level"]')
    with open(computer.study / "chartbook.toml", "a", encoding="utf-8", newline="\n") as file:
        file.write('[policy.dependencies]\nreviews = "adopt"\n')
    _typed(computer, "study", "lock inputs --update", "run")


STATES = {
    "nothing built": _nothing_built,
    "no lockfile": _no_lockfile,
    "edited": _edited,
    "a store away": _store_away,
    "a pin that no store has": _a_pin_no_store_has,
    "no catalog": _no_catalog,
    "a store of ChartBook 0.5": _older_store,
    "not trusted": _not_trusted,
    "named by its folder": _by_its_folder,
    "another dependency": _another_dependency,
    "reviews asked for": _reviews_asked_for,
    "reviews out of date": _reviews_out_of_date,
    "a number typed again": _typed_again,
    "a review of theirs out of date": _their_review_out_of_date,
}
#: In these, only the commands that work on acme/study are typed: the rest say what they say in the other states
OF_THE_STUDY = ("reviews asked for", "reviews out of date", "a number typed again", "a review of theirs out of date")
#: They ask, or make a site: other checks have them
LEFT_OUT = ("init", "catalog build", "docs build")
#: And in what is said at a terminal: a Python object, two full stops, a name in braces; and, in what is quoted of a text, the marks that a page does
#: not show. The texts of "reviews out of date" have such marks
ODD = re.compile(A_PROGRAMS.pattern + r"|\bnan\b|(?<![.\w/\\])\.\.(?![./\w\\])|\{[a-z_]+\}| [,;](?=\s)|<[\w.]+ object at|(?:Windows|Posix)Path\("
                 r"|“[^”]*(?:\*\*|\]\(|`)[^”]*”|“\s|\s”|“”")
#: The noise of a sum in binary, as the data of "reviews out of date" has it; and what gives a value to a program, which takes it as it is stored
NOISE, GIVES_IT_AS_STORED = re.compile(r"\d\.\d*(?:0{8,}|9{8,})\d"), ("--json", "claims get", "tables get")
#: They ask, open a browser or an installer
NOT_TYPED = ("chartbook upgrade", "chartbook config", "chartbook init", "chartbook store gc", "chartbook catalog")
#: A command in backquotes, or alone on its line up to two spaces
NAMED = re.compile(r"`+(chartbook [^`]+)`+|^[ \t>$]*(chartbook [a-z][^\n]*?)(?=  |[.,;:]?$)", re.M)
#: A word that stands for one of the person's: NAME, <folder>, …
STANDS_FOR = re.compile(r"(?:^|[\s:/])(?:[A-Z][A-Z_]+\b|<[^>]*>|…|\.\.\.|\{[^}]*\}|\[)")
#: Around a command, what says the place in words
PLACE = re.compile(
    r"\bclone\b|\bin (?:its|that|their|the pipeline's|the) (?:folder|repository)|\bin (?:[A-Z]:|/)\S+|\bThen here again:|\b(?:A|In a) pipeline that depends on (?:this one|it)\b"
)
#: What tells what a command does, where nobody is asked to type it
TOLD_ABOUT = ("`chartbook run` refuses to run",)
#: What is said of a command that is typed on another machine, with a folder that is there
ELSEWHERE = "To take it in, where it arrives:"


def named(said: str) -> list[tuple[str, str]]:
    """Each command that a message names, once, with the text around it."""
    found = {}
    for match in NAMED.finditer(said):
        if any(said.startswith(about, match.start()) for about in TOLD_ABOUT) or said[: match.start()].rstrip().endswith(ELSEWHERE):
            continue
        typed = re.split(r"\s(?:&&|\||;|#|>)\s", re.sub(r"\s+", " ", match[1] or match[2]).strip())[0]
        found.setdefault(typed, said[max(0, match.start() - 120): match.end() + 160])
    return list(found.items())


def _command(words: list[str]):
    """The command that *words* name, and the words after its name."""
    command, rest = main, list(words)
    while isinstance(command, click.Group) and rest and rest[0] in command.commands:
        command = command.commands[rest.pop(0)]
    return command, rest


def _in_another_folder(line: Line) -> Line:
    """*line* with ``--project-dir``, typed from the folder ``out``, if it takes one."""
    command, _ = _command(line.args.split())
    if any("--project-dir" in option.opts for option in command.params):
        return line._replace(args=f"{line.args} --project-dir ../{line.where}", where="out")
    return line


def _wrong_as_named(typed: str, around: str, elsewhere: bool) -> str:
    """What is wrong with a command as it is named, without running it."""
    try:
        words = shlex.split(typed)[1:]
    except ValueError:
        return "is not quoted so that a shell takes it"
    if STANDS_FOR.search(typed[len("chartbook"):]):
        return ""
    command, rest = _command(words)
    if isinstance(command, click.Group) and rest and not rest[0].startswith("-"):
        return f"names no command {rest[0]!r}"
    if rest:  # a bare name is a name; with a word after it, it is to be typed
        try:
            command.make_context(command.name, list(rest), resilient_parsing=False)
        except click.exceptions.Exit:
            return ""  # --help
        except click.UsageError as error:
            return f"is not taken: {error.format_message()}"
    if elsewhere and any("--project-dir" in option.opts for option in command.params) and "--project-dir" not in rest and not PLACE.search(around):
        return "does not say the folder: it was asked about a project in another folder"
    return ""


def _refused_for_a_word(computer: Computer, line: Line, typed: str) -> str:
    """What is wrong with a command that works on no project, once it is typed there."""
    words = shlex.split(typed)[1:]
    command, rest = _command(words)
    if isinstance(command, click.Group) or STANDS_FOR.search(typed) or any("--project-dir" in option.opts for option in command.params):
        return ""
    if not rest and any(option.required for option in command.params) or typed.startswith(NOT_TYPED):
        return ""
    ended = computer.run(Line(shlex.join(words), where=line.where))
    if ended.crash:
        return f"ends in a traceback: {ended.crash}"
    if "Nobody is at a terminal here to answer." in ended.said:
        return ""  # a person is asked there, and a program is told what to type
    if ended.code and ("Select a store" in ended.said or any(f"{other} ".startswith(typed + " ") for other, _ in named(ended.said))):
        return f"is refused for a word that it could have been named with: {ended.said.strip()[-400:]}"
    return ""


#: What is said where there is nothing to show
NOTHING = re.compile(r"^(?:Nothing|No |Not one |None )|\bdeclares no\b|\bnothing is\b")
#: What leads to a command that is for later, or for where another one was typed first; and to one that is a choice, which changes nothing for the command before it
LATER, A_CHOICE = ("Once ", "Then ", "Until "), ("Or ", "If ")
#: Commands that are gone: they say what there is now, each time
GONE = ("push",)


def _lines_of(said: str) -> list[tuple[str, str]]:
    """Each command of ChartBook's that is alone on its line and is for here and now, with the line before it, and without what a list says of it."""
    found = [(lead, re.split(r"  +", typed)[0]) for lead, typed in to_type(said) if typed.startswith("chartbook ") and not typed.startswith(NOT_TYPED)]
    return [
        (lead, typed) for lead, typed in found
        if lead and not STANDS_FOR.search(typed[len("chartbook"):]) and not lead.startswith((ELSEWHERE, *LATER, *FOR_ANOTHER_PROJECT)) and not PLACE.search(lead)
    ]


def _where_it_leads(computer: Computer, ended, lead: str, typed: str) -> str:
    """What is wrong with where a line to type leads, typed after the command that says it; empty where it leads on."""
    line, before = ended.line, []
    while True:
        if re.match(r"Commit\b", lead):
            computer.commit(computer.study)
            computer.commit(computer.up)
        words = shlex.split(typed)[1:]
        with pytest.MonkeyPatch.context() as patch:
            if words[:2] == ["review", "add"]:  # it asks of each, at a terminal alone: and is told to skip it
                patch.setattr(cli, "_can_ask", lambda: True)
            then = computer.run(Line(" ".join(words), where=line.where, typed=("s\n" if words[:1] == ["review"] else "y\n") * 30))
        if then.crash:
            return f"ends in a traceback: {then.crash}"
        if "To see" in lead or not then.code or "Error: " not in then.said:
            break
        before.append(typed)
        after = _lines_of(then.said)
        if not after:  # or what there is to do is elsewhere, or later, or names what the person has
            return "" if to_type(then.said) else f"is refused, and nothing is said to type then: {then.said.strip()[-400:]}"
        if after[0][1] in before:
            return f"leads in a circle: {' -> '.join([*before, after[0][1]])}"
        lead, typed = after[0]
    if "To see" in lead:
        return f"has nothing to show: {then.said.strip()[:400]}" if NOTHING.search(then.said) else ""
    if ended.code and "Error: " in ended.said and not lead.startswith(A_CHOICE) and not line.args.startswith(GONE) and computer.run(line).said == ended.said:
        return "was typed, and the same is said again"
    return ""


def _cut(said: str) -> bool:
    """Whether a line quotes a number without the unit it is typed with, in one link: “0.42” of `[0.42 pct](#slope)`."""
    return any(f"“{number}”" in said for number in ("0.42", "0.3")) and " pct”" not in said  # Maya read 0.42 before its unit was typed


@pytest.mark.parametrize("state", STATES)
def test_what_a_message_says_to_type_is_right(computer, state):
    wrong, tried, followed = {}, set(), set()
    STATES[state](computer)
    made = computer.difference()

    def again() -> None:
        if state == "a store of ChartBook 0.5":
            remove_tree(computer.team)
        computer.put_back()
        computer.make_differ(made)

    for line in LINES:
        if line.args.startswith(LEFT_OUT) or state in OF_THE_STUDY and (line.where != "study" or _in_another_folder(line) == line):
            continue
        line = _in_another_folder(line)
        again()
        ended = computer.run(line)
        odd = [said_line for said_line in ended.said.splitlines() if ODD.search(said_line)]
        odd += [] if any(one in line.args for one in GIVES_IT_AS_STORED) else [said_line for said_line in ended.said.splitlines() if NOISE.search(said_line) or _cut(said_line)]
        if odd:
            wrong.setdefault((odd[0].strip()[:300], "is no sentence a person wrote"), (line, ended.said))
        commands = [] if ended.said.startswith("Usage:") else named(ended.said)
        for typed, around in commands:
            problem = _wrong_as_named(typed, around, line.where == "out")
            if not problem and shlex.split(typed)[1:] == line.args.split():
                problem = "is the command that was just typed"
            if not problem and typed not in tried:
                tried.add(typed)
                problem = _refused_for_a_word(computer, line, typed)
            if problem:
                wrong.setdefault((typed, problem), (line, ended.said))
        for lead, typed in _lines_of(ended.said) if "--json" not in line.args else ():
            if (lead, typed) not in followed:
                followed.add((lead, typed))
                again()
                problem = _where_it_leads(computer, computer.run(line), lead, typed)
                if problem:
                    wrong.setdefault((typed, problem), (line, ended.said))
    if state == "a store of ChartBook 0.5":
        remove_tree(computer.team)
    assert not wrong, "\n\n".join(
        f"`{typed}` {problem}. It is named by `chartbook {line.args}`, which says:\n{said.strip()[-1200:]}" for (typed, problem), (line, said) in wrong.items()
    )
