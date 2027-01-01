"""Every option of every command is typed, ends in words, and does something.

``chartbook claims check-tex --appendix FILE`` ended in a traceback on every
project for two days: a change of how the file is written broke the one line
that only this option runs. Every command was typed by the checks of every
command, and four in five options by none of them. So each is typed here on
their computer (``tests/every_command.py``), as text and with ``--json``.

What an option does is seen by typing the line again without it: the two say
or write something else. One that makes no difference there has to say why
(:data:`THE_SAME`), so that an option which is read and then forgotten is
found too. A new option fails this until it has a line.

``--project-dir`` is typed for every command by
``test_every_command_by_another_path.py``. About 40 s.
"""

from __future__ import annotations

import json
import re
from typing import NamedTuple

import click
import pytest

from chartbook.cli import main
from sites import put

from tests.every_command import COMMANDS, Line, commands, without_times
from tests.fixtures import remove_tree

#: Typed elsewhere for every command that has it: another folder, the answer as JSON, the help
NOT_HERE = {"--project-dir", "--json", "--help"}
#: Typed by no line, and why
NOT_TYPED = {
    "catalog build --watch": "goes on until Ctrl-C", "catalog build --watch-interval": "is of --watch",
    "docs build --watch": "goes on until Ctrl-C", "docs build --watch-interval": "is of --watch",
    "init --github": "makes a repository on GitHub", "init --private": "is of --github",
    " --version": "is of no command",
}
#: What some of them read: in {here}/extra
EXTRA = {
    "policy.toml": '[policy]\nrequire_reviews = 3\nrequired_fields = ["license"]\n',
    "catalog.toml": '[project]\ntype = "catalog"\nname = "Another"\n[stores.course]\nurl = "{here}/course"\n',
    "slope.json": '{"slope": 0.5}\n',
    "old/chartbook.toml": '[project]\nid = "acme/older"\nname = "Of 0.6"\n[notebooks.look]\nnotebook_path = "look.ipynb"\n',
    "licensed/chartbook.toml": '[project]\nid = "acme/licensed"\nname = "L"\n[dataframes.few]\npath = "few.csv"\nlicense_expiration = 2040-01-01\n',
    "licensed/few.csv": "a\n1\n",
}


class Typed(NamedTuple):
    """A line with options that no line of ``COMMANDS`` has."""

    line: Line
    #: The options it is here for; the first word of each is taken out, with its value, for the line without it
    options: tuple


def _of(args: str, *options: str, changes: str = "", where: str = "study", typed: str = "", code: int = 0) -> Typed:
    return Typed(Line(args, changes, where, typed, code), options)


OTHER = "--catalog {here}/extra/catalog.toml"
TYPED = [
    _of("add acme/lone --as alone", "--as", changes="project default team"),
    _of("add acme/lone --commit 0000000", "--commit", code=1),
    *(_of(f"{audit} {options}", options.split()[0], code=code) for audit in ("audit", "claims audit") for options, code in {
        "--policy {here}/extra/policy.toml": 1, "--auditor none-such": 1, "--auditor-opt none-such.strict=yes": 2, "--run-verifiers": 0, "--allow-untracked": 0,
    }.items()),
    _of("claims audit --impact claim/slope", "--impact"),
    # In one line, since a site of the catalog takes a second: the options that change nothing here are in it too
    _of("catalog build --strict --clean --no-gc-reminder --force-write --gc --all-versions", "--gc", "--all-versions", changes="home default team"),
    _of(f"catalog disable acme/lone {OTHER}", "--catalog"),
    _of(f"catalog enable acme/off {OTHER}", "--catalog"),
    _of(f"catalog migrate {OTHER}", "--catalog", code=1),
    _of("claims check-tex paper.tex --appendix out.tex", "--appendix", changes="project"),
    _of("claims check-tex paper.tex --appendix out.md", "--appendix", changes="project"),
    _of("claims check-tex paper.tex --appendix out.xlsx --catalog-url https://example.org/x", "--appendix", "--catalog-url", changes="project"),
    _of("claims check-tex paper.tex --no-follow-inputs", "--no-follow-inputs"),
    _of("charts draw few --style bright", "--style", changes="drawn", where="drawn"),
    _of("charts get chart/few#b/1 --as pct", "--as", code=1, where="drawn"),
    _of("claims get claim/slope#slope --as pct", "--as", code=1),
    _of("claims write claim/slope --from-json {here}/extra/slope.json", "--from-json", changes="project"),
    _of("config --catalog {here}/extra", "--catalog", changes="home"),
    _of("create-data-glimpses --no-samples", "--no-samples", changes="project"),
    _of("create-data-glimpses --no-stats", "--no-stats", changes="project"),
    _of("create-data-glimpses --output-dir glimpses", "--output-dir", changes="project"),
    _of("create-data-glimpses --size-threshold 0", "--size-threshold", changes="project"),
    *(_of(f"data {get} --pipeline acme/up --dataframe returns {OTHER}", "--catalog", code=1, where="out") for get in ("get-docs", "get-docs-path", "get-path")),
    _of("docs build -f --docs-build-dir _elsewhere --keep-build-dirs", "--docs-build-dir", "--keep-build-dirs", changes="project"),
    _of("docs build -f --temp-docs-src-dir _sources --keep-build-dirs", "--temp-docs-src-dir", changes="project"),
    _of("docs build -f --size-threshold 0", "--size-threshold", changes="project"),
    _of("docs build -f --strict", "--strict", changes="project"),
    _of("docs build -f --no-strip-mathjax2", "--no-strip-mathjax2", changes="project"),
    _of("docs build -f --incremental", "--incremental", changes="project"),
    _of("docs build -f --all-versions", "--all-versions", code=1),
    _of("export tex paper/out.tex --relative-to .", "--relative-to", changes="project"),
    _of("export tex out.tex --catalog-url https://example.org/x", "--catalog-url", changes="project"),
    _of("export tex out.tex --catalog-url https://example.org/x --underline-links", "--underline-links", changes="project"),
    *(_of(f"get-docs --pipeline {pipeline} --{kind} {name}", f"--{kind}", "--pipeline") for kind, pipeline, name in (
        ("dataframe", "acme/study", "copy"), ("chart", "acme/study", "plot"), ("table", "acme/study", "fit"), ("model", "acme/study", "ar"),
        ("file", "acme/study", "parameters"), ("note", "acme/study", "report"), ("claim", "acme/study", "slope"),
    )),
    _of("get-docs acme/up --path", "--path"),
    _of(f"get-docs acme/up {OTHER}", "--catalog", code=1, where="out"),
    _of("index diff before.json after.json --exit-code", "--exit-code", code=1),
    _of("init --name Mine --git", "--git", "--name", changes="out home", where="out"),
    _of("lock --check --strict-dates", "--strict-dates"),
    _of("lock --check --strict-bytes", "--strict-bytes"),
    _of("lock outputs --clear", "--clear", changes="lone", where="lone"),
    _of("lock outputs --as-is", "--as-is", changes="lone", where="lone"),
    _of("lock outputs --check --strict-dates", "--strict-dates"),
    _of("lock outputs --check --strict-bytes", "--strict-bytes"),
    _of(f"ls {OTHER}", "--catalog"),
    _of("path copy --kind dataframe", "--kind"),
    _of("path acme/up:dataframe/parts --files", "--files"),
    _of("publish --publish-dir staged", "--publish-dir", changes="project"),
    _of("publish --allow-unpublished-links", "--allow-unpublished-links", changes="project"),
    _of("publish --verbose", "--verbose", changes="project"),
    _of("review add claim/slope --verdict approved --scope method --set reviewer=Maya", "--scope", changes="project"),
    _of("review add claim/slope --scope text --verdict approved --set reviewer=Maya --file reviews/others.toml", "--file", changes="project"),
    _of("review add claim/slope --scope text --verdict approved --set reviewer=Maya --set seen=all --set-toml score=95", "--set", "--set-toml", changes="project"),
    _of("run --force", "--force", changes="up", where="up"),
    _of("run --snapshot --complete --no-gc-reminder", "--snapshot", "--complete", "--no-gc-reminder", changes="up default team", where="up"),
    _of("run --upstream", "--upstream", changes="project default team up"),
    _of("run --no-output-lock", "--no-output-lock", changes="project default team"),
    _of("run --check --within 9000", "--within", code=1, where="extra/licensed"),
    _of("run --check --policy {here}/extra/policy.toml", "--policy", code=1),
    _of("run --check --allow-untracked", "--allow-untracked"),
    _of("search returns --type chart", "--type"),
    _of("search a --pipeline acme/lone", "--pipeline"),
    _of("search returns --tag none-such", "--tag"),
    _of("search a --sort name", "--sort"),
    _of("search a --limit 1", "--limit"),
    _of(f"search returns {OTHER}", "--catalog"),
    _of("snapshot --store team --deep", "--deep", changes="project team default"),
    _of("snapshot --store team --complete --no-gc-reminder", "--complete", changes="project team default"),
    _of("snapshot --store team --as-is", "--as-is", changes="project team default"),
    _of("store add more {here}/more --pipelines acme/up --read-only", "--pipelines", "--read-only", changes="home more"),
    _of(f"store add more {{here}}/more {OTHER}", "--catalog", changes="more"),
    _of("store export acme/up --latest --snapshot 0 --store team --to {here}/sent", "--snapshot", code=1),
    _of("store forget someone@example.edu --yes", "--yes", changes="home default team"),
    _of("store gc --dry-run --verbose", "--verbose"),
    _of("store gc --dry-run --keep-days 0 --keep-lineage", "--keep-lineage"),
    _of("store gc --dry-run --keep-days 0 --aggressive", "--aggressive"),
    _of("store info --store team", "--store"),
    _of("store ls --store team", "--store"),
    _of("store migrate --store team --yes", "--yes", changes="team"),
    _of("store move acme/lone --to team --keep", "--keep", changes="default team home"),
    _of("store move acme/lone --to team --no-route", "--no-route", changes="default team home"),
    _of(f"store remove team {OTHER}", "--catalog", code=1),
    _of("store verify --store team", "--store"),
    _of("tables get table/fit#ols/beta --as pct", "--as", code=1),
    _of("tables write fit --set note=seen", "--set", changes="project"),
    _of("trust --render", "--render", changes="home", where="lone"),
    _of("trust --repository", "--repository", code=1, where="lone"),
    _of("upgrade --write --private-notebooks", "--private-notebooks", where="extra/old"),
    _of("upgrade --write --publish-notebooks", "--publish-notebooks", where="extra/old"),
]
#: Options that make no difference on this computer, and why
THE_SAME = {
    "--run-verifiers": "nothing here has a check of its own (verified_by)",
    "--allow-untracked": "git tracks every file that it is about",
    "--no-follow-inputs": "the paper reads in no other file",
    "--strict": "no source file is missing",
    "--no-strip-mathjax2": "the notebook has no Plotly chart",
    "run --no-gc-reminder": "there is nothing to remind of",
    "--strict-dates": "no locked output has other dates", "--strict-bytes": "every locked output has the bytes that were locked",
    "publish --allow-unpublished-links": "no text links to an asset that is not published",
    "lock outputs --as-is": "the files are as they were made",
    "snapshot --as-is": "they are as the last run left them, so nothing is let through",
    "run --no-output-lock": "every output is locked already",
    "run --force": "is of a dependency in git, and this one is a folder",
    "run --upstream": "each pipeline upstream has its snapshot",
    "store gc --keep-lineage": "no snapshot that may go is one that a kept snapshot was made from",
    "store gc --aggressive": "no name keeps a snapshot",
    "store migrate --yes": "the store is of this version, so nothing is asked",
    "docs build --temp-docs-src-dir": "is of the Sphinx writer, and this one is React's",
}


def _options_of(command: click.Command) -> dict:
    """Each option of a command, by every way to write it."""
    return {name: one for one in command.params if isinstance(one, click.Option) and not one.hidden for name in (*one.opts, *one.secondary_opts)}


def _command(words: list) -> tuple:
    """The command that a line is of, and its path."""
    command, path = main, []
    for word in words:
        if not isinstance(command, click.Group) or word not in command.commands:
            break
        command = command.commands[word]
        path.append(word)
    return command, " ".join(path)


def _without(args: str, option: str) -> str:
    """The line with *option* taken out, and its value with it."""
    words = args.split()
    at = words.index(option)
    takes = not _options_of(_command(words)[0])[option].is_flag
    return " ".join(words[:at] + words[at + 1 + takes:])


def _typed_options() -> dict:
    found: dict = {}
    for line in [one for lines in COMMANDS.values() for one in lines] + [one.line for one in TYPED]:
        words = line.args.split()
        command, path = _command(words)
        named = _options_of(command)
        found.setdefault(path, set()).update(named[word.split("=")[0]].name for word in words if word.split("=")[0] in named)
    return found


def test_every_option_is_in_a_line():
    typed, missing = _typed_options(), []
    for path in commands():
        command = _command(path.split())[0]
        for one in {id(one): one for one in _options_of(command).values()}.values():
            if one.name not in typed.get(path, set()) and not set(one.opts) & NOT_HERE and not {f"{path} {way}" for way in (*one.opts, *one.secondary_opts)} & set(NOT_TYPED):
                missing.append(f"chartbook {path} {one.opts[-1]}")
    assert not missing, "Give each of these a line in TYPED, with what it may change:\n" + "\n".join(missing)


#: What a line without its option said and wrote, on this computer: one of them stands beside many
_plain: dict = {}


def _seen(computer, line: Line) -> tuple:
    """How a line ended, and what is left of it: its words, and each file it changed by its bytes, without what is of the moment."""
    for name, text in EXTRA.items():
        put(computer.here / "extra", name, text.replace("{here}", computer.here.as_posix()))
    ended = computer.run(line)
    files = {}
    for name, there in computer.changed_files().items():
        for one in there:
            file = computer.here / one
            files.setdefault(name, []).append(without_times(file.read_bytes().decode("utf-8", "replace")) if file.is_file() else None)
    changed = computer.changed()
    if (computer.out / "mine").exists():  # `init --git`: what git keeps for itself is in no list of what changed
        remove_tree(computer.out / "mine")
    computer.put_back()
    return ended, changed, (ended.code, without_times(ended.said), files)


@pytest.mark.parametrize("one", TYPED, ids=lambda one: one.line.args)
def test_an_option_is_answered_in_words_and_makes_a_difference(computer, one):
    line = one.line
    ended, changed, said = _seen(computer, line)
    assert not ended.crash and ended.code == line.code, f"exit {ended.code}, {ended.crash or ended.said[-900:]}"
    more = [name for name in changed if computer.place(name) not in (*line.changes.split(), "extra")]
    assert not more, f"changed {more[:5]}"
    if "--json" in _options_of(_command(line.args.split())[0]):
        in_json, _, _ = _seen(computer, line._replace(args=f"{line.args} --json"))
        assert not in_json.crash and in_json.code == line.code, f"with --json: exit {in_json.code}, {in_json.crash or in_json.said[-900:]}"
    for option in one.options:
        without = line._replace(args=_without(line.args, option), changes="", code=0)
        if (computer.root, without) not in _plain:
            _plain[computer.root, without] = _seen(computer, without)[2]
        plain = _plain[computer.root, without]
        if option in THE_SAME or f"{_command(line.args.split())[1]} {option}" in THE_SAME:
            assert plain == said, f"{option} makes a difference now: take it off THE_SAME"
        else:
            assert plain != said, f"{option} changed nothing: neither what is said nor what is written.\n{ended.said[-600:]}"
