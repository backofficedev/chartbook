"""Every command answers in JSON with ``--json``: one document, in one form, whatever happens.

``chartbook/_answers.py`` runs a command that way, and ``chartbook/_answer_shapes.py`` has the keys of every
answer. This walks the tree of commands and holds each to both, so a command added later without an answer
fails here, and :data:`LINES` is where it is told how to run it.

Each command is run in a process of its own on a small computer of the test's own, where it does what it is
for, where it refuses, and where it finds something wrong. Everything around it prints on standard output as
it runs: a script, a library, a program it starts. Beside it, on another such computer, the same commands run
without ``--json``: the exit codes are the same.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import click
import pytest
from click.testing import CliRunner

from chartbook import _answer_results, _answers, cli
from chartbook._answer_shapes import CODES, FINDS, KEYS, OBJECTS, RESULTS, STATUSES, TYPES, as_page, fields, variants, wrong_with
from chartbook.cli import JSON_HELP, main
from chartbook.refs import KIND_TABLES
from chartbook.snapshot import SCHEMA as SNAPSHOT
from chartbook.store import FolderStore
from tests.every_command import Line as Typed
from tests.fixtures import copy_under_test
from tests.test_cli_speed import _cli_env
from tests.test_every_command_is_fast import World, _command_of, _commands, _world

#: Runs a command as ``chartbook`` does, in a process where everything else prints too
NOISY = """
import os, subprocess, sys, warnings, webbrowser
import click
from chartbook.cli import main
webbrowser.open = lambda *args, **kwargs: True

def loud(command):
    does = command.callback
    def run(*args, **kwargs):
        print("a line of a script")
        sys.stdout.write("half a line")
        os.write(1, b"a library's own\\n")
        subprocess.run([sys.executable, "-c", "print('a program it started')"])
        warnings.warn("a library's warning")
        try:
            return does(*args, **kwargs)
        finally:
            print("and at the end")
    command.callback = run
    for one in getattr(command, "commands", {}).values():
        loud(one)

loud(main)
main(prog_name="chartbook")
"""


class Line(NamedTuple):
    """One command as it is typed."""

    args: str
    #: The exit code, with ``--json`` and without
    code: int = 0
    #: The folder it is run in, on the test's computer
    folder: str = "study"
    #: Whether it finds something wrong, and so has a ``result`` though it fails
    finds: bool = False


def does(args: str, folder: str = "study") -> Line:
    return Line(args, 0, folder)


def refused(args: str, code: int = 1, folder: str = "study") -> Line:
    return Line(args, code, folder)


def finds(args: str, folder: str = "study") -> Line:
    return Line(args, 1, folder, True)


def _write(file: Path, text: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8", newline="\n")


def _add_to(file: Path, text: str) -> None:
    _write(file, file.read_text(encoding="utf-8") + text)


def _the_stores_of_the_catalog(world: World) -> None:
    """And not the one store that a variable names."""
    del world.env["CHARTBOOK_STORE"]


def _a_store_of_a_later_version(world: World) -> None:
    """One of the catalog's stores cannot be read, and the commands that go through all of them say which."""
    _write(world.root / "later" / "store.json", '{"schema": "chartbook/store/v99"}\n')
    (world.root / "later" / "snapshots").mkdir()
    _add_to(world.root / "home" / ".chartbook" / "catalog.toml", f"\n[stores.later]\nurl = {json.dumps(str(world.root / 'later'))}\n")
    _the_stores_of_the_catalog(world)


def _back_to_one_store(world: World) -> None:
    world.env["CHARTBOOK_STORE"] = str(world.root / "others" / "store")


def _another_value_than_the_paper_has(world: World) -> None:
    _write(world.project / "claims" / "slope.toml", "slope = 0.31\n")


def _a_file_of_a_snapshot_is_damaged(world: World) -> None:
    """In the store, and in the folder that was sent."""
    for store in (world.root / "others" / "store", world.root / "sent"):
        for file in (store / "snapshots").glob("acme+study/*/**/plot.html"):
            file.chmod(0o644)
            file.write_text("another page", encoding="utf-8")


def _another_output_than_the_lock_has(world: World) -> None:
    import polars as pl

    pl.DataFrame({"day": ["2026-01-01"], "ret": [0.5]}).with_columns(pl.col("day").str.to_date()).write_parquet(world.project / "_output" / "copy.parquet")


def _a_dependency_with_no_snapshot(world: World) -> None:
    _add_to(world.project / "chartbook.toml", '\n[dependencies."acme/nobody"]\n')


def _a_manifest_with_a_mistake(world: World) -> None:
    _add_to(world.project / "chartbook.toml", '\n[charts.other]\nname = "Other"\npath = "_output/plot.html"\ndocs_path = "nowhere.md"\n')


#: How each command is run, in this order: once where it does what it is for, and once where it refuses. One of
#: ``FINDS`` is run where it finds something too. A function in between changes the computer. A new command goes here
LINES = [
    does("ls"), refused("ls --catalog nowhere"),
    does("ls pipelines"), refused("ls pipelines --catalog nowhere", 2),
    *(line for kind in KIND_TABLES.values() for line in (does(f"ls {kind}"), does(f"ls {kind}", folder="empty"), refused(f"ls {kind} --catalog nowhere", 2))),
    does("ls versions"), refused("ls versions --catalog nowhere", 2),
    does("ls stores"), refused("ls stores --catalog nowhere", 2),
    does("search returns"), refused("search returns --type nothing", 2),
    does("get-docs acme/up"), does("get-docs acme/up:dataframe/returns"), refused("get-docs acme/nobody"),
    does("data get-docs --pipeline acme/up --dataframe returns"), refused("data get-docs --pipeline acme/up --dataframe nothing"),
    does("data get-docs-path --pipeline acme/up --dataframe returns"), refused("data get-docs-path --pipeline acme/up --dataframe nothing"),
    does("data get-path --pipeline acme/up --dataframe returns"), refused("data get-path --pipeline acme/up --dataframe nothing"),
    does("path dataframe/copy"), does("path acme/up:dataframe/returns --files"), refused("path dataframe/nothing"),
    does("lineage"), does("lineage --check"), refused("lineage", 2, "empty"),
    does("claims show claim/slope"), refused("claims show claim/nothing"),
    does("claims get claim/slope#slope"), refused("claims get claim/slope#nothing"),
    does("charts draw", "third"), refused("charts draw nothing", folder="third"),
    does("charts get chart/few#b/1", "third"), refused("charts get chart/few#b/3", folder="third"),
    does("tables show table/fit"), refused("tables show table/nothing"),
    does("tables get table/fit#ols/beta"), refused("tables get table/fit#nothing"),
    does("claims check-tex paper.tex"), refused("claims check-tex nothing.tex", 2),
    does("claims unlinked"), does("claims unlinked paper.tex --all"), refused("claims unlinked nothing.md", 2), refused("claims unlinked", folder="wrong"),
    does("audit"), does("audit --impact dataframe/copy"), refused("audit claim/nothing"),
    does("audit --impact acme/up:dataframe/returns", folder="empty"), refused("audit --impact dataframe/returns", folder="empty"),
    does("claims audit"), does("claims audit --impact dataframe/copy"), refused("claims audit claim/nothing"),
    does("lock"), does("lock --check"), does("lock inputs --check"), does("lock outputs --check"), refused("lock --check", folder="empty"),
    does("upgrade"), refused("upgrade nowhere", 2),
    does("run --check"), does("run"), refused("run nothing"),
    does("snapshot"), refused("snapshot", folder="empty"),
    does("lock inputs"), refused("lock inputs", folder="empty"),
    does("add acme/study", folder="third"), refused("add up", folder="empty"),
    does("link acme/study ../study", "third"), refused("link acme/study nowhere", 2, "third"),
    does("lock outputs"), refused("lock outputs", folder="empty"),
    does("export tex out.tex"), refused("export tex out.tex", folder="empty"),
    does("publish"), refused("publish", folder="empty"),
    does("create-data-glimpses"), refused("create-data-glimpses", folder="empty"),
    does("docs build -f"), refused("docs build", folder="empty"),
    does("docs open"), refused("docs open", folder="empty"),
    does("catalog init"), refused("catalog init --nothing", 2),
    does("catalog build"), does("catalog build --gc"), refused("catalog build --watch-interval 0", 2),
    does("catalog migrate --catalog ../old-catalog"), refused("catalog migrate --catalog nowhere"),
    does("catalog open"), refused("catalog open extra", 2),
    does("catalog disable acme/up"), does("catalog enable acme/up"), refused("catalog disable up"), refused("catalog enable acme/up --catalog nowhere"),
    does("config --catalog ../home/.chartbook/catalog.toml"), refused("config --catalog nowhere"),
    does("index diff ../old ../new"), finds("index diff ../old ../new --exit-code"), refused("index diff nowhere nowhere", 2),
    does("trust"), does("trust --list"), does("trust", "third"), does("trust --forget", "third"), refused("trust nowhere"),
    does("restore"), refused("restore", folder="empty"), finds("restore dataframe/nothing"),
    does("review add claim/slope --scope text --verdict approved --set reviewer=Ann"), refused("review add claim/nothing --scope text --verdict approved"),
    does("review ls"), refused("review ls", folder="empty"),
    does("claims write claim/slope --set slope=0.42"), refused("claims write claim/nothing --set slope=0.42"),
    does("tables write fit --from-json fit.json"), refused("tables write nothing --from-json fit.json"),
    refused("push"),
    does("store ls"), refused("store ls --store nothing"),
    does("store info"), refused("store info --store nothing"),
    does("store verify"), refused("store verify --store nothing"),
    does("store migrate"), refused("store migrate --store nothing"),
    does("store own default"), refused("store own nothing"),
    does("store export acme/study --to ../sent"), refused("store export acme/nobody --to ../sent"),
    does("store import ../sent"), refused("store import nowhere", 2),
    does("store add second ../second"), refused("store add second ../second"),
    does("store gc --dry-run"), does("store gc --yes"), does("store gc --undo"), refused("store gc --undo --verbose", 2),
    _the_stores_of_the_catalog,
    does("store move acme/up --to second --dry-run"), does("store move acme/up --to second --keep --no-route"), refused("store move acme/up --to nothing"),
    _back_to_one_store,
    does("store forget t@example.invalid acme/study --yes"), refused("store forget nobody@example.invalid --yes"),
    does("store remove second"), refused("store remove second"),
    does("install claude-skill"), refused("install claude-skill --nothing", 2),
    does("install agents"), refused("install agents", folder="wrong"),
    does("init --name New", folder="empty"), refused("init --name New", folder="empty"),
    # What finds something wrong, once it is
    _a_store_of_a_later_version,
    finds("store ls"), finds("store info"), finds("store verify"),
    _back_to_one_store,
    _another_value_than_the_paper_has,
    finds("claims check-tex paper.tex"), finds("audit"), finds("claims audit"),
    _a_file_of_a_snapshot_is_damaged,
    finds("store verify"), finds("store export acme/study --to ../again"), finds("store import ../sent"),
    _another_output_than_the_lock_has,
    finds("lock outputs --check"),
    _a_dependency_with_no_snapshot,
    finds("lock inputs"), finds("lock --check"), finds("add acme/nobody --project-dir ../up"),
    _a_manifest_with_a_mistake,
    finds("run --check"),
]


#: The commands that ``FINDS`` has and nothing here makes find something, each with why
NOT_FOUND = {"store forget": "a note that cannot be removed needs a folder that cannot be written, which not every system has"}

#: The commands that never do what they are for, each with why
NEVER = {"push": "was removed: it says what to type"}


def _to_run() -> list:
    return [line for line in LINES if isinstance(line, Line)]


def _computer(root: Path) -> World:
    """The computer the lines are run on, with what a few of them read."""
    world = _world(root, 2)
    (root / "empty").mkdir()
    (root / "second").mkdir()
    _write(root / "third" / "chartbook.toml", '[project]\nid = "acme/third"\nname = "Third"\n'
           '[dataframes.few]\npath = "few.csv"\n[charts.few]\ndata = "dataframe/few"\nx = "a"\ny = ["b"]\n')
    _write(root / "third" / "few.csv", "a,b\n1,2\n")
    _write(root / "old-catalog" / "chartbook.toml", '[catalog]\nname = "Old"\n[pipelines.study]\npath = "../study"\n')
    _write(root / "wrong" / "chartbook.toml", "this is = = no TOML\n")
    for name, rows in (("old", 1), ("new", 2)):
        records = [{"kind": "Dataframe", "id": "acme/up:returns", "name": "Returns", "content_hash": f"sha256:{rows}", "row_count": rows}]
        _write(root / name / "index.json", json.dumps({"records": records}))
    return world


def _run(world: World, line: Line, *more: str) -> subprocess.CompletedProcess:
    env = {**world.env, "PYTHONPATH": copy_under_test(world.root / "stand-in"), "PYTHONIOENCODING": "cp1252" if "ls" in line.args else "utf-8"}
    return subprocess.run(
        [sys.executable, "-c", NOISY, *line.args.split(), *more], cwd=world.root / line.folder, env=env, capture_output=True, stdin=subprocess.DEVNULL,
    )


def _run_all(world: World, *more: str) -> list:
    done = []
    for line in LINES:
        if isinstance(line, Line):
            done.append(_run(world, line, *more))
        else:
            line(world)
    return done


def test_every_command_has_a_line_here():
    every, lines = set(_commands()), _to_run()
    well = {_command_of(line.args) for line in lines if line.code == 0}
    badly = {_command_of(line.args) for line in lines if line.code and not line.finds}
    found = {_command_of(line.args) for line in lines if line.finds}
    where = f"Give it a line in LINES, in {Path(__file__).name}"
    assert not every - well - set(NEVER), f"No test knows how to run these commands. {where}, as `does(...)`"
    assert not every - badly, f"No test knows how these commands refuse. {where}, as `refused(...)`"
    assert not set(FINDS) - found - set(NOT_FOUND), f"These commands can find something wrong, and no test has them do so. {where}, as `finds(...)`"
    assert not (well | badly | found) - every


def test_every_command_answers_in_one_document_whatever_happens(tmp_path):
    """All in one test, since they share two computers that take seconds to make; everything wrong is said at once."""
    with ThreadPoolExecutor(2) as pool:
        in_json, as_text = pool.map(
            lambda one: _run_all(_computer(tmp_path.resolve() / one[0]), *one[1]), (("json", ["--json"]), ("text", [])),
        )
    wrong, answered = [], set()
    for line, ran, beside in zip(_to_run(), in_json, as_text):
        said = f"chartbook {line.args} --json"
        printed, errors = ran.stdout.decode("utf-8"), ran.stderr.decode("utf-8", "replace")
        try:
            document = json.loads(printed, parse_constant=lambda name: pytest.fail(f"{said}: {name} is not JSON"))
        except ValueError:
            wrong.append(f"{said}: standard output is no JSON document: {printed[:300]!r}\n{errors[-1500:]}")
            continue
        if ran.returncode != line.code:
            wrong.append(f"{said}: exit {ran.returncode}, and not {line.code}: {printed[:600]}\n{errors[-600:]}")
        if beside.returncode != ran.returncode:
            wrong.append(f"{said}: exit {ran.returncode}, and {beside.returncode} without --json: {beside.stderr.decode('utf-8', 'replace')[-600:]}")
        wrong += [f"{said}: {one}" for one in wrong_with(document)]
        if document["ok"] is not (ran.returncode == 0):
            wrong.append(f"{said}: ok is {document['ok']}, and the exit code {ran.returncode}")
        if document["command"] != _command_of(line.args):
            wrong.append(f"{said}: command is {document['command']!r}")
        if ("result" in document) is not (line.code == 0 or line.finds):
            wrong.append(f"{said}: has {'a result' if 'result' in document else 'an error'}: {printed[:600]}")
        if not printed.endswith("}\n") or printed != json.dumps(document, indent=2, ensure_ascii=False) + "\n":
            wrong.append(f"{said}: is not written as every document is, indented by two")
        if "Traceback" in errors:
            wrong.append(f"{said}: {errors[-1500:]}")
        if "a line of a script" in errors and "a program it started" not in errors:
            wrong.append(f"{said}: what a program printed is lost")
        if document.get("result") is not None:
            command = document["command"]
            answered |= {
                name for name in variants(command) if {field.key for field in fields(RESULTS[name])} == set(document["result"])
            }
    assert not wrong, f"{len(wrong)} wrong:\n" + "\n".join(wrong)
    shapes = {name for name, shape in RESULTS.items() if shape is not None}
    assert not shapes - answered, f"No line in LINES gives these answers of RESULTS: {sorted(shapes - answered)}"


@pytest.fixture
def in_an_empty_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


class TestTheOption:
    def test_every_command_and_every_group_that_does_something_alone_has_it(self):
        def walk(command, path):
            if isinstance(command, click.Group):
                for name, one in command.commands.items():
                    yield from walk(one, (*path, name))
                if not command.invoke_without_command:
                    return
            yield " ".join(path), command

        for name, command in walk(main, ()):
            (option,) = [one for one in command.params if "--json" in getattr(one, "opts", ())]
            assert (option.opts, option.secondary_opts, option.help, option.is_flag, option.hidden) == (["--json"], [], JSON_HELP, True, False), name

    def test_one_added_later_has_it_too(self):
        """The groups put it on, so that nobody has to think of it."""
        group = type(main)("later")

        @group.command("one")
        def one():
            pass

        @group.group("many", invoke_without_command=True)
        def many():
            pass

        @many.command("two")
        def two():
            pass

        for command in (one, many, two):
            assert [option.help for option in command.params] == [JSON_HELP]

    @pytest.mark.parametrize("command", sorted(_commands()))
    def test_a_wrong_option_is_answered_in_json(self, command, in_an_empty_folder):
        ran = CliRunner().invoke(main, [*command.split(), "--no-such-option", "--json"])
        document = json.loads(ran.stdout[ran.stdout.find('{\n  "schema"'):])
        assert (ran.exit_code, document["ok"], document["command"]) == (2, False, command)
        assert "--no-such-option" in document["error"]["message"] and "--help" in document["error"]["hint"]

    def test_what_builds_until_it_is_stopped_refuses_it(self, in_an_empty_folder):
        def walk(command, path):
            for name, one in getattr(command, "commands", {}).items():
                yield from walk(one, [*path, name])
            if any(option.name == "watch" for option in command.params):
                yield path

        watching = list(walk(main, []))
        assert len(watching) >= 2, watching
        for path in watching:
            needed = ["x" for one in main.commands[path[0]].params if isinstance(one, click.Argument) and one.required]
            ran = CliRunner().invoke(main, [*path, *needed, "--watch", "--json"])
            document = json.loads(ran.stdout[ran.stdout.find('{\n  "schema"'):])
            assert ran.exit_code == 2 and "--watch builds until you stop it" in document["error"]["message"], (path, document)

    @pytest.mark.parametrize("words", (["--json", "ls"], ["ls", "--json", "pipelines"], ["store", "--json"], ["--json"]))
    def test_before_the_command_it_says_where_it_goes(self, words, in_an_empty_folder):
        ran = CliRunner().invoke(main, words)
        document = json.loads(ran.stdout[ran.stdout.find('{\n  "schema"'):])
        assert ran.exit_code == 2 and "`--json` goes after the command. Try: " in document["error"]["message"]

    def test_help_and_the_version_are_answered_too(self):
        for words, key in ((["ls", "--help"], "help"), (["--version"], "version"), (["--help"], "help")):
            ran = CliRunner().invoke(main, [*words, "--json"])
            document = json.loads(ran.stdout)
            assert ran.exit_code == 0 and list(document["result"]) == [key], document
        assert "Traceback" not in ran.output

    def test_after_two_dashes_it_is_a_word(self, in_an_empty_folder):
        ran = CliRunner().invoke(main, ["search", "--", "--json"])
        assert '"schema"' not in ran.output


class TestNothingIsAsked:
    def test_a_question_is_an_error_that_names_the_option(self):
        @click.command()
        @click.option("--yes", is_flag=True)
        def asks(yes):
            yes or click.confirm("Go on?")

        said = []
        assert _answers.run(main, lambda: asks.main([], standalone_mode=False), [], said.append, own_process=False) == 1
        assert click.confirm.__module__ == "click.termui"  # as it was

    def test_no_command_waits_for_an_answer(self, monkeypatch, in_an_empty_folder):
        """`chartbook init` and `chartbook config` ask first of all, and name what to type here."""
        monkeypatch.setattr(cli, "_can_ask", lambda: True)
        for words, option in ((["init"], "--name"), (["config"], "--catalog")):
            ran = CliRunner().invoke(main, [*words, "--json"], input="yes\n")
            document = json.loads(ran.stdout[ran.stdout.find('{\n  "schema"'):])
            assert ran.exit_code == 1 and option in document["error"]["hint"], document


    @pytest.mark.skipif(os.name == "nt", reason="Needs a terminal of the test's own")
    def test_a_program_that_a_command_starts_has_no_terminal_to_ask_at(self):
        """A build script that calls ``input()`` ends, where it waited for ever for a person nobody had told."""
        code = (
            "import subprocess, sys; from chartbook import _answers; from chartbook.cli import main\n"
            "asks = lambda: subprocess.run([sys.executable, '-c', 'input()'], stderr=subprocess.DEVNULL).returncode\n"
            "_answers.run(main, asks, [], lambda said: None, own_process=False)\n"
            "print(__import__('os').isatty(0))"
        )
        terminal, its_end = os.openpty()
        try:
            ran = subprocess.run([sys.executable, "-c", code], stdin=its_end, capture_output=True, timeout=60, text=True, encoding="utf-8")
        finally:
            os.close(terminal)
            os.close(its_end)
        assert ran.stdout.rstrip().endswith("}\nTrue"), ran.stdout + ran.stderr  # and it is there again


class TestWhereItCannotBeWritten:
    """The document goes to standard output, whole or in part, and never anywhere else."""

    CODE = "from chartbook.cli import main; main(prog_name='chartbook')"

    def test_a_reader_that_stopped_reading_is_told_nothing(self):
        reads, writes = os.pipe()
        os.close(reads)
        try:
            ran = subprocess.run([sys.executable, "-c", self.CODE, "--version", "--json"], stdout=writes, stderr=subprocess.PIPE)
        finally:
            os.close(writes)
        assert (ran.returncode, ran.stderr.decode().split()) == (0, ["chartbook,", "version", _answers.__version__])

    @pytest.mark.skipif(os.name == "nt", reason="No limit on the size of a file")
    def test_a_full_disk_is_said_in_a_line(self, tmp_path):
        code = "import resource, signal; signal.signal(signal.SIGXFSZ, signal.SIG_IGN); resource.setrlimit(resource.RLIMIT_FSIZE, (20, 20)); "
        with open(tmp_path / "answer.json", "wb") as answer:
            ran = subprocess.run([sys.executable, "-c", code + self.CODE, "--version", "--json"], stdout=answer, stderr=subprocess.PIPE)
        said = ran.stderr.decode()
        assert ran.returncode == 1 and "Error: The answer could not be written to standard output: " in said
        assert "schema" not in said and "Traceback" not in said


class TestAnErrorHasACode:
    """What stopped a command, told without reading its words."""

    @staticmethod
    def _error(words: list) -> tuple:
        ran = CliRunner().invoke(main, [*words, "--json"])
        document = json.loads(ran.stdout[ran.stdout.find('{\n  "schema"'):])
        assert wrong_with(document) == []
        return ran.exit_code, document["error"]["code"]

    def test_by_what_is_wrong(self, in_an_empty_folder):
        for words, code in (
            (["ls", "--nothing"], "usage"), (["nothing"], "usage"), (["init"], "question"), (["path", "dataframe/x"], "not_found"),
            (["run"], "not_found"), (["lock", "--check"], "not_found"), (["lineage"], "not_found"), (["ls", "--catalog", "nowhere"], "not_found"),
            (["push"], "failed"),
        ):
            assert self._error(words)[1] == code, words

    def test_of_a_script(self, in_an_empty_folder, monkeypatch):
        """Not trusted, then failed: the exit code is its own."""
        _write(Path("chartbook.toml"), '[project]\nid = "acme/x"\nname = "X"\n[scripts]\nbuild = "python build.py"\n')
        _write(Path("build.py"), "raise SystemExit(3)\n")
        monkeypatch.delenv("CHARTBOOK_TRUST", raising=False)
        assert self._error(["run"]) == (1, "not_trusted")
        assert self._error(["run", "nothing"]) == (1, "not_found")
        assert CliRunner().invoke(main, ["trust"]).exit_code == 0
        assert self._error(["run"]) == (3, "script_failed")

    def test_of_a_name_that_is_nothing_in_the_project(self, computer, monkeypatch):
        monkeypatch.chdir(computer.study)
        for words in (["claims", "get", "claim/slope#other"], ["tables", "get", "table/fit#ols/gamma"]):
            assert self._error(words) == (1, "not_found"), words

    def test_a_pin_that_could_not_be_made_is_in_the_answer(self, computer):
        """The command ends with 1, and what it found is a result, as a check's is: which pin, and why."""
        for file in computer.team.rglob("part-0.parquet"):
            file.chmod(0o644)
            file.write_bytes(b"part of")
        ended = computer.run(Typed("lock inputs --json"))
        document = json.loads(ended.said[ended.said.find('{\n  "schema"'):])
        assert ended.code == 1 and not document["ok"] and "error" not in document
        assert {event["id"]: event["status"] for event in document["result"]["events"]}["acme/up:dataframe/parts"] == "unsynced"

    def test_of_a_folder_with_no_project(self, in_an_empty_folder):
        assert self._error(["create-data-glimpses"]) == (1, "not_found")

    def test_each_is_written_down(self):
        assert set(_answers._CODES) <= set(CODES)


class TestWhatARunSays:
    """What a person is told by a run is in its answer."""

    def test_an_output_that_is_not_the_locked_one(self, tmp_path):
        from types import SimpleNamespace as Some

        step = Some(id="acme/x", directory=tmp_path, source="asked")
        check = Some(kind="dataframe", name="returns", status="MISMATCH", detail="the rows differ", drift_source=None)
        verified = Some(ok=False, require_outputs=False, checks=[check], orphans=[], unlocked=[], optional_unlocked=[], date_col_drift=[], skipped_sources=[])
        said = _answers.Answer()
        said.ran(Some(script="build", ran=[step], to_snapshot=[step], skipped=[], output_locks=[], output_verify=[(step, verified)], older={}, snapshots=[]), [])
        printed = "acme/x: build\nWarning: 1 output(s) differ from chartbook.lock.\n  What to do.\nacme/x: warning: could not lock outputs: no\n"
        document = _answers.document("run", result=said.result, ok=True, warnings=said.warnings(printed))
        assert wrong_with(document) == []
        (ran,) = document["result"]["ran"]
        assert ran["outputs_check"]["passed"] is False and ran["outputs_check"]["checks"][0]["status"] == "mismatch"
        assert document["warnings"] == ["1 output(s) differ from chartbook.lock.", "acme/x: could not lock outputs: no"]

    def test_a_dependency_that_was_pinned_before_says_to_what(self, tmp_path):
        from types import SimpleNamespace as Some

        from chartbook import lock

        entry = {"id": "rates", "via": "store", "location": {"kind": "store", "commit": "c" * 40}, "snapshot": "2026-01-02T12:00:00Z", "pinned_from": "acme/rates"}
        lock.write_lock(lock.Lock("acme/x", [entry]), tmp_path / "chartbook.lock")
        report = Some(
            lockfile=tmp_path / "chartbook.lock", written=False, linked=(), snapshots={}, rows_said={}, files_said={},
            events=[Some(dependency="rates", asset="rates:returns", status="kept", old="sha256:1", new="sha256:1", detail="")],
        )
        (found,) = _answer_results.pins(report, None)["dependencies"]
        assert found["snapshot"] == {"pipeline": "acme/rates", "commit": "c" * 40, "made_at": "2026-01-02T12:00:00Z", "store": None}


class TestTheDocument:
    def test_is_strict_json(self):
        import datetime

        import polars as pl

        said = _answers.plain({
            "nan": float("nan"), "inf": float("-inf"), "time": datetime.datetime(2026, 1, 2, tzinfo=datetime.timezone.utc), "day": datetime.date(2026, 1, 2),
            "path": Path("x"), "set": {"b", "a"}, "one": pl.Series([1.5])[0], "tuple": (1, True, None),
        })
        assert said == {
            "nan": None, "inf": None, "time": "2026-01-02T00:00:00Z", "day": "2026-01-02", "path": os.path.abspath("x"), "set": ["a", "b"],
            "one": 1.5, "tuple": [1, True, None],
        }

    def test_an_exception_nobody_thought_of_is_an_error_and_its_traceback_is_beside_it(self, monkeypatch):
        monkeypatch.setattr(cli, "_catalog_or_make_one", lambda *args, **kwargs: 1 / 0)
        ran = CliRunner().invoke(main, ["ls", "--json"])
        document = json.loads(ran.stdout[ran.stdout.find('{\n  "schema"'):])
        assert ran.exit_code == 1 and document["error"]["message"] == "ZeroDivisionError: division by zero"
        assert "Traceback" in ran.output and "Traceback" not in json.dumps(document)

    def test_nothing_of_it_is_loaded_where_it_is_not_asked_for(self):
        code = "import sys; from chartbook.cli import main; main(['--version'], standalone_mode=False); print([m for m in sys.modules if '_answer' in m])"
        ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8")
        assert ran.stdout.splitlines()[-1] == "[]", ran.stdout + ran.stderr


class TestTheShapes:
    """What is written down says what it means, and names nothing that is not there."""

    def test_every_key_is_written_down_once_and_used(self):
        used = {field.key for shape in (*RESULTS.values(), *OBJECTS.values()) if shape for field in fields(shape)}
        assert not used - set(KEYS), "A key has no type and no meaning in KEYS"
        assert not set(KEYS) - used, "KEYS has a key that nothing answers with"
        assert list(KEYS) == sorted(KEYS), "KEYS is in the order of the alphabet, so that two people adding to it seldom meet"
        assert all(kind in TYPES and words and not words.endswith(".") for kind, words in KEYS.values())

    def test_a_list_or_an_object_says_of_what_and_nothing_else_does(self):
        for name, shape in {**RESULTS, **OBJECTS}.items():
            for field in fields(shape or ""):
                assert (field.of is not None) == (KEYS[field.key][0] in ("list", "object")), (name, field)
                assert field.of is None or field.of in OBJECTS, (name, field)

    def test_a_keys_name_says_its_type(self):
        for key, (kind, _) in KEYS.items():
            assert key == key.lower() and " " not in key
            for ending, wanted in (("_count", "count"), ("_bytes", "bytes"), ("_at", "time"), ("_hash", "text"), ("_ids", ("ids", "texts"))):
                assert not key.endswith(ending) or kind in (wanted if isinstance(wanted, tuple) else (wanted,)), key

    def test_every_command_is_written_down_and_no_other(self):
        every = set(_commands())
        assert {name.split(" --")[0] for name in RESULTS} == every
        assert set(FINDS) <= every and all(key in KEYS for key in FINDS.values())

    def test_every_status_is_written_down(self):
        """Those that the lockfile's code gives an event, read from its source: a new one is added to STATUSES."""
        import ast

        given: dict = {"PinEvent": set(), "OutputEvent": set()}
        for call in ast.walk(ast.parse((ROOT / "src" / "chartbook" / "lock.py").read_text(encoding="utf-8"))):
            if isinstance(call, ast.Call) and getattr(call.func, "id", "") in given:
                found = [one.value for one in call.keywords if one.arg == "status"] or call.args[0 if call.func.id == "PinEvent" else 2:][:1]
                given[call.func.id] |= {one.value for one in ast.walk(found[0]) if isinstance(one, ast.Constant) and isinstance(one.value, str)}
        assert len(given["PinEvent"]) > 20 and not given["PinEvent"] - set(STATUSES["pin"].split())
        assert given["OutputEvent"] and not given["OutputEvent"] - set(STATUSES["output"].split())
        assert all("status" in {field.key for field in fields(OBJECTS[name])} for name in STATUSES)

    def test_the_reference_page_has_them_as_they_are_here(self):
        page = Path(__file__).parent.parent / "docs_src" / "reference" / "json.md"
        said = page.read_text(encoding="utf-8")
        assert as_page() in said, f"{page} is not of today's keys. `python -m chartbook._answer_shapes` writes it"

    def test_a_document_that_is_not_as_written_down_is_found(self):
        good = _answers.document("config", result={"catalog": Path("c.toml"), "catalog_before": None}, ok=True)
        assert wrong_with(good) == []
        for change, said in (
            (lambda d: d["result"].pop("catalog"), "has no 'catalog'"),
            (lambda d: d["result"].update(more=1), "written down nowhere"),
            (lambda d: d["result"].update(catalog=None), "is null"),
            (lambda d: d["result"].update(catalog="c.toml"), "is not a path"),
            (lambda d: d["result"].update(catalog_before=""), "is not a path"),
            (lambda d: d.update(ok=False), "FINDS does not say"),
            (lambda d: d.update(schema="another"), "schema"),
            (lambda d: d.update(more=1), "the document has the keys"),
        ):
            changed = json.loads(json.dumps(good))
            change(changed)
            assert any(said in one for one in wrong_with(changed)), (said, wrong_with(changed))


ROOT = Path(__file__).parent.parent

#: Every page that teaches: the site's, the README files, the files for agents, and the skill with its copies
PAGES = [
    page for page in (
        *ROOT.glob("*.md"), ROOT / "llms.txt", *(ROOT / "llm").glob("*.txt"), *(ROOT / "docs_src").rglob("*.md"),
        *(ROOT / "packages").glob("*/README.md"), *(ROOT / "src" / "chartbook").rglob("*.md"), *(ROOT / "template").rglob("*.md"),
    )
    if not {"design", ".venv"} & set(page.parts) and page.name != "changelog.md"  # these tell of other forms too
]


def _samples() -> list:
    """Every whole answer that a page shows, with the page."""
    found = []
    for page in PAGES:
        text = page.read_text(encoding="utf-8")
        for start in re.finditer(r'\{\s*"schema": "chartbook/cli/', text):
            found.append((str(page.relative_to(ROOT)), json.JSONDecoder().raw_decode(text, start.start())[0]))
    return found


class TestThePages:
    """What a page shows is what a command prints: nobody keeps a sample right by hand."""

    @pytest.fixture(scope="class")
    def ana(self, tmp_path_factory) -> World:
        """The computer the samples are of: a store of ``acme/rates``, with five snapshots from January."""
        root = tmp_path_factory.mktemp("ana").resolve()
        env = {name: value for name, value in _cli_env(root).items() if not name.startswith(("CHARTBOOK_", "GIT_"))}
        home, store = Path(env["HOME"]), FolderStore(root / "store")
        _write(root / "organization.toml", "")
        _write(home / ".gitconfig", "[user]\n\tname = Ana\n\temail = ana@example.invalid\n")
        env.update(
            CHARTBOOK_STORE=str(root / "store"), CHARTBOOK_CACHE=str(root / "cache"), CHARTBOOK_SYSTEM_SETTINGS=str(root / "organization.toml"),
            GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1", PYTHONIOENCODING="utf-8",
        )
        records = [
            {"kind": "Pipeline", "id": "acme/rates", "name": "Rates", "description": "Interest rates"},
            {"kind": "Dataframe", "id": "acme/rates:returns", "name": "Returns", "description": "Daily returns", "content_hash": "sha256:" + "5" * 64,
             "row_count": 2500, "columns": [{"name": "day", "dtype": "date"}, {"name": "ret", "dtype": "float64"}]},
        ]
        _write(root / "index.json", json.dumps({"schema": "chartbook/index/v1", "records": records}))
        for day in range(1, 6):
            commit, made_at = f"{day:040x}", f"2026-01-{day:02d}T12:00:00Z"
            pending = store.begin("acme/rates", commit, made_at)
            index = pending.put(root / "index.json", "_chartbook/index.json")
            pending.write({
                "schema": SNAPSHOT, "root": "acme/rates", "made_at": made_at, "repository": "https://example.com/acme/rates", "code": {"commit": commit},
                "records": [], "index": {"content_hash": index.content_hash, "size_bytes": index.size_bytes, "stored": index.stored},
            })
        world = World(root, root, root, home / ".chartbook" / "catalog.toml", env)
        assert self._ran(world, "store own default").returncode == 0
        return world

    @staticmethod
    def _ran(world: World, line: str) -> subprocess.CompletedProcess:
        code = "from chartbook.cli import main; main(prog_name='chartbook')"
        return subprocess.run(
            [sys.executable, "-c", code, *line.split(), "--json"], cwd=world.root, env=world.env, capture_output=True, stdin=subprocess.DEVNULL,
        )

    def test_a_sample_is_what_the_command_prints(self, ana):
        samples = _samples()
        assert "docs_src/reference/json.md" in {page.replace(os.sep, "/") for page, _ in samples}
        printed = {}
        for page, sample in samples:
            command = sample["command"]
            if command not in printed:
                printed[command] = self._ran(ana, command).stdout.decode("utf-8")
            home = json.dumps(str(ana.root / "home"))[1:-1]
            answer = json.loads(printed[command].replace(home, "/home/ana").replace("\\\\", "/"))
            answer["chartbook"] = sample["chartbook"]  # the version of the page
            assert json.dumps(sample, indent=2) == json.dumps(answer, indent=2), (
                f"{page} shows an answer of `chartbook {command} --json` that is not what it prints on the computer of this test. "
                "Copy the second of the two into the page"
            )

    def test_a_key_that_an_example_reads_is_there(self):
        """``.result.dataframes[].id`` for jq, ``answer$result$path`` for R, and so on."""
        read = [
            (str(page.relative_to(ROOT)), key) for page in PAGES
            for key in re.findall(r"""(?<![\w-])result(?:\.|\$|"\]\[")([a-z_]+)""", page.read_text(encoding="utf-8"))
        ]
        assert len(read) > 5
        assert not [one for one in read if one[1] not in KEYS]
