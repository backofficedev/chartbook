"""The first screen: ``chartbook --help`` and the pages a person reads first open with the commands to start with (``docs_src/design/one-command.md``).

Twenty-one commands in one alphabetical list say nothing of which matter.
Six are what most people type: ``chartbook init``, ``chartbook run``,
``chartbook snapshot``, ``chartbook pin --update``, ``chartbook catalog
open`` and ``chartbook install agents``. The help lists them first, as
they are typed; the README, the Quickstart, the reference, the skill and
``llms.txt`` each have them in a section of their own; and these tests
hold the words of all of it, as they are written here, and each of the
six to the CLI.

They were five until 2026-11-20, while a run ended with a snapshot. The
section's heading names no number, so that the next change is of a row.
"""

import re
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from chartbook import cli
from chartbook.cli import main

ROOT = Path(__file__).parent.parent
KNOWN = [words for words, _ in cli.TO_KNOW]
#: The help's six lines, as a terminal of eighty columns shows them. Written here, and not read from
#: the code: what each line says is held, and not only which command it names
HELP = [
    "  chartbook init            Start a project from the template",
    "  chartbook run             Build pipeline, lock inputs & outputs",
    "  chartbook lock inputs     Lock the snapshots this project reads",
    "  chartbook lock outputs    Update locked output data hashes",
    "  chartbook snapshot        Make this build what other pipelines read",
    "  chartbook catalog open    Browse every snapshot in your stores",
    "  chartbook install agents  Teach your coding agent ChartBook",
]
#: The table every first page has, word for word
TABLE = """\
| You type | It does |
|---|---|
| `chartbook init` | Once: starts a project from the template, in a new folder |
| `chartbook run` | Builds this pipeline: locks inputs and outputs, runs its build script, and checks declared assets |
| `chartbook lock inputs` | Locks unlocked upstream dependencies in `chartbook.lock` (`--update` moves existing locks forward) |
| `chartbook lock outputs` | Updates or clears this pipeline's own output data hashes in `chartbook.lock` |
| `chartbook snapshot` | Puts that build in your store, labelled with its commit, where other pipelines read it and the catalog shows it. Commit first |
| `chartbook catalog open` | Opens the catalog in your browser: every snapshot in your stores |
| `chartbook install agents` | Once per project: teaches your coding agent ChartBook |
"""
#: Skill and full-reference pages that carry the verbatim `## Start with these` table
SKILL_PAGES = [
    "llm/llms-full.txt",
    "src/chartbook/skills/SKILL.md", ".claude/skills/chartbook/SKILL.md",
    "template/{{cookiecutter.project_slug}}/.claude/skills/chartbook/SKILL.md",
]
#: What a person reads first has fewer of them, in plainer words, and those of every day first
FOR_PEOPLE = """\
| You type | It does |
|---|---|
| `chartbook run` | Builds this project with your own build command, and checks that it made everything you declared |
| `chartbook snapshot` | After a commit: keeps a copy of what was built, where your other projects and the catalog find it |
| `chartbook catalog open` | Opens the catalog in your browser: every snapshot in your stores |
| `chartbook init` | Once: starts a project from the template, in a new folder |
| `chartbook lock inputs --update` | Moves this project to newer data of the projects it reads |
| `chartbook install agents` | Once per project: teaches your coding agent ChartBook |
"""
PEOPLE_PAGES = ["README.md", "docs_src/index.md", "docs_src/getting-started.md"]
#: The CLI reference, and what an agent reads, have all seven
SITE_PAGES = PEOPLE_PAGES + ["docs_src/reference/cli.md", "llm/llms.txt", "llms.txt"]
#: Where a person, or an agent, starts reading
FIRST_PAGES = SITE_PAGES + SKILL_PAGES
_EVERYDAY_HEADING = re.compile(
    r"^## (?:Four commands cover 95% of your day|The everyday commands|Everyday commands)\n(.*?)(?=^## |\Z)",
    re.M | re.S,
)


def _help() -> list[str]:
    result = CliRunner().invoke(main, ["--help"], prog_name="chartbook")
    assert result.exit_code == 0, result.output
    return result.output.splitlines()


def _help_in_a_terminal_of(columns: int) -> list[str]:
    """The help as a process told its terminal is so wide prints it: click takes two columns off, and never goes over eighty.

    In a process of its own: what a test's runner passes for a width is not what a terminal gives.
    """
    import os
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, "-c", "from chartbook.cli import main; main(prog_name='chartbook')", "--help"],
        env={**os.environ, "COLUMNS": str(columns), "NO_COLOR": "1"}, capture_output=True, text=True, encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()


def _section(lines: list[str], heading: str) -> list[str]:
    """The lines under a heading of the help, down to the blank line that ends it."""
    start = lines.index(heading) + 1
    end = next((number for number in range(start, len(lines)) if not lines[number].strip()), len(lines))
    return lines[start:end]


class TestTheHelp:
    def test_they_are_what_they_are(self):
        assert KNOWN == [
            "chartbook init", "chartbook run", "chartbook lock inputs", "chartbook lock outputs",
            "chartbook snapshot", "chartbook catalog open", "chartbook install agents",
        ]

    def test_no_line_says_that_a_run_makes_a_snapshot(self):
        """A run builds, and a snapshot is typed: the line for `run` says nothing of one, and `snapshot` has a line of its own."""
        said = dict(cli.TO_KNOW)
        assert "snapshot" not in said["chartbook run"].lower()
        assert "other pipelines read" in said["chartbook snapshot"]

    def test_it_opens_with_them_as_they_are_typed(self):
        lines = _help()
        assert lines.index("Start with these:") < lines.index("More:")
        assert _section(lines, "Start with these:") == HELP

    def test_each_is_one_line_in_a_terminal_of_eighty_with_room_to_spare(self):
        """Found by review: the test asked click for a width no terminal of eighty has, and one line had no room at all."""
        assert all(len(line) <= 72 for line in HELP)
        assert _section(_help_in_a_terminal_of(80), "Start with these:") == HELP
        assert _section(_help_in_a_terminal_of(200), "Start with these:") == HELP
        assert len(_section(_help_in_a_terminal_of(60), "Start with these:")) > 7  # and this does see a narrower one

    def test_the_rest_are_all_there_by_name(self):
        """`init`, `run` and `snapshot` are whole in the first list; a command with more to it than its form there is listed again."""
        more = [line.split()[0] for line in _section(_help(), "More:")]
        listed = sorted(name for name, command in main.commands.items() if not command.hidden)
        assert more == [name for name in listed if name not in ("init", "run", "snapshot")]
        assert {"lock", "catalog", "install"} <= set(more)

    def test_a_command_that_is_hidden_stays_hidden(self):
        hidden = [name for name, command in main.commands.items() if command.hidden]
        said = "\n".join(_help())
        assert all(not re.search(rf"^  {re.escape(name)}\b", said, re.M) for name in hidden)

    @pytest.mark.parametrize("words", KNOWN)
    def test_each_is_a_command_there_is(self, words):
        group = main
        for word in words.split()[1:]:
            if word.startswith("--"):
                assert any(word in parameter.opts for parameter in group.params), f"{words}: no option {word}"
                continue
            assert isinstance(group, click.Group) and word in group.commands, f"{words}: no command {word}"
            group = group.commands[word]
        assert not group.hidden

    def test_a_commands_own_help_is_as_it_was(self):
        result = CliRunner().invoke(main, ["lock", "--help"], prog_name="chartbook")
        assert result.exit_code == 0 and "Start with these" not in result.output and "Commands:" in result.output
        inputs = CliRunner().invoke(main, ["lock", "inputs", "--help"], prog_name="chartbook")
        assert inputs.exit_code == 0 and "Start with these" not in inputs.output and "--update" in inputs.output
        group = CliRunner().invoke(main, ["catalog", "--help"], prog_name="chartbook")
        assert "Commands:" in group.output and "Start with these" not in group.output


class TestThePagesReadFirst:
    @pytest.mark.parametrize("page", SKILL_PAGES)
    def test_each_has_them_in_a_section_of_their_own_word_for_word(self, page):
        """Found by review: the names were held, and a row could say anything of its command."""
        text = (ROOT / page).read_text(encoding="utf-8")
        found = re.search(r"^## Start with these\n(.*?)(?=^## )", text, re.M | re.S)
        assert found, f"{page} has no section `## Start with these`"
        assert TABLE in found.group(1), f"{page}: its table is not the one every first page has"
        assert re.findall(r"^\| `(chartbook [^`]+)` \|", found.group(1), re.M) == KNOWN

    @pytest.mark.parametrize("page", SITE_PAGES)
    def test_each_site_page_has_a_section_with_them(self, page):
        """The pages for people hold one table word for word; the reference and llms.txt name all seven."""
        found = _EVERYDAY_HEADING.search((ROOT / page).read_text(encoding="utf-8"))
        assert found, f"{page} has no everyday-commands section"
        if page in PEOPLE_PAGES:
            assert FOR_PEOPLE in found.group(1), f"{page}: its table is not the one the pages for people have"
            assert "Three commands for every day, and three for now and then" in found.group(1)
        else:
            assert TABLE in found.group(1), f"{page}: its table is not the one every first page has"

    def test_a_page_for_people_names_only_commands_the_help_opens_with(self):
        named = re.findall(r"^\| `(chartbook [^`]+)` \|", FOR_PEOPLE, re.M)
        assert {name.removesuffix(" --update") for name in named} < set(KNOWN) and len(named) == 6

    def test_the_table_and_the_help_are_of_the_same_commands(self):
        assert re.findall(r"^\| `(chartbook [^`]+)` \|", TABLE, re.M) == KNOWN == [line[2:26].strip() for line in HELP]

    @pytest.mark.parametrize("page", FIRST_PAGES)
    def test_no_page_counts_them_wrong(self, page):
        """No page keeps the stale five- or six-command wording; skill pages hold the seven-command sentence."""
        text = (ROOT / page).read_text(encoding="utf-8")
        assert "The five commands" not in text and "Five commands cover" not in text and "Six commands cover" not in text
        if page in SKILL_PAGES:
            assert "Seven commands cover most of what people do" in text

    @pytest.mark.parametrize("page", [p for p in FIRST_PAGES if p != "docs_src/getting-started.md"])
    def test_that_section_comes_before_the_long_list(self, page):
        """The first screen is these. Whatever lists every command comes after."""
        text = (ROOT / page).read_text(encoding="utf-8")
        if page in SKILL_PAGES:
            first = text.index("## Start with these")
        else:
            match = _EVERYDAY_HEADING.search(text)
            assert match, f"{page} has no everyday-commands section"
            first = match.start()
        for later in ("## Key CLI Commands", "## More commands", "## CLI Reference", "## Get started", "## A pipeline, in three files", "## Next", "## Where to go next"):
            if later in text:
                assert first < text.index(later), f"{page}: `{later}` comes before the commands to start with"
