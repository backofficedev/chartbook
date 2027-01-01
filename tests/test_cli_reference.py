"""The CLI reference page generates its command reference from click via sphinx-click.

``docs_src/reference/cli.md`` keeps ``## The everyday commands`` and a
one-line "why" summary per top-level command by hand, and delegates every
command's options, arguments, and subcommands to ``{click} chartbook.cli:main``.
These tests verify that the hand-written summary covers every top-level
non-hidden command, names no removed command, and that the click help
itself has no raw docstring markup.
"""

import re
from pathlib import Path

import click
import pytest

from chartbook.cli import main

PAGE = Path(__file__).parent.parent / "docs_src" / "reference" / "cli.md"
IMPLIED = frozenset({"--help"})


def _runnable(group, path=()):
    """Every command a user can run, as its words after ``chartbook``, with the command."""
    if path and (group.invoke_without_command or any(isinstance(p, click.Option) for p in group.params)):
        yield path, group
    for name, command in sorted(group.commands.items()):
        if command.hidden:
            continue
        words = (*path, name)
        if isinstance(command, click.Group):
            yield from _runnable(command, words)
        else:
            yield words, command


COMMANDS = list(_runnable(main))
IDS = ["-".join(words) for words, _ in COMMANDS]
TOPS = sorted({words[0] for words, _ in COMMANDS})


@pytest.fixture(scope="module")
def page() -> str:
    return PAGE.read_text(encoding="utf-8")


def test_uses_sphinx_click_directive(page):
    assert "```{click} chartbook.cli:main" in page
    assert ":nested: full" in page


@pytest.mark.parametrize("top", TOPS)
def test_the_command_has_a_why_line(top, page):
    assert re.search(rf"^\| `chartbook {re.escape(top)}` \| .+\|$", page, re.M), (
        f"no one-line summary for `chartbook {top}` in `docs_src/reference/cli.md`"
    )


def test_summary_table_names_no_removed_command(page):
    for name in re.findall(r"^\| `chartbook ([a-z-]+)` \|", page, re.M):
        assert name in main.commands, f"`chartbook {name}` in `cli.md` is not in the CLI"
        assert not main.commands[name].hidden, f"`chartbook {name}` is hidden"


@pytest.mark.parametrize("words,command", COMMANDS, ids=IDS)
def test_no_help_shows_docstring_markup(words, command):
    """`--help` prints a command's docstring: a `:param` field list there is noise to a reader."""
    for field in (":param", ":type", ":returns", ":raises"):
        assert field not in (command.help or ""), f"`chartbook {' '.join(words)} --help` shows {field}"


@pytest.mark.parametrize("words,command", [((), main), *COMMANDS], ids=["chartbook", *IDS])
def test_every_option_and_argument_has_help(words, command):
    """An option by its `help=`; an argument, which click gives none, by a word on it in what the command says."""
    without = [one.opts[0] for one in command.params if isinstance(one, click.Option) and not one.hidden and not (one.help or "").strip()]
    arguments = [(one.metavar or one.name.upper()).strip("[].") for one in command.params if isinstance(one, click.Argument)]
    without += [one for one in arguments if not re.search(rf"\b{re.escape(one)}\b", command.help or "")]
    assert not without, f"`chartbook {' '.join(words)} --help` does not say what {', '.join(without)} is"


def test_the_size_threshold_says_what_it_governs():
    """Found by a reviewer: `docs --help` still said "memory-efficient loading" after
    the glimpse stopped depending on the size; the help now says date range."""
    (option,) = [p for p in main.commands["docs"].commands["build"].params if "--size-threshold" in getattr(p, "opts", [])]
    assert "date range" in option.help and "memory-efficient" not in option.help
