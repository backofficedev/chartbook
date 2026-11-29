"""Regression tests for the pre-release 0.6.0 audit: what was found where the fixes of rounds 19 to 24 met."""

from __future__ import annotations

import click
import pytest
from click.testing import CliRunner

from chartbook.cli import main


def _commands(group: click.Group, above: tuple = ()):
    """Every command under *group*, as the words typed after ``chartbook``."""
    for name, command in sorted(group.commands.items()):
        words = (*above, name)
        if isinstance(command, click.Group):
            yield from _commands(command, words)
        yield words, command


_WITH_EXAMPLES = [
    words for words, command in _commands(main) if any(line.strip() in ("Examples:", "Example:", "Example usage:") for line in (command.help or "").splitlines())
]


class TestAudit25EveryHelpKeepsItsExamplesOnTheirOwnLines:
    """``chartbook path``, ``data get-path``, ``data get-docs-path`` and ``init`` ran their examples together, as ``store verify`` did."""

    def test_there_are_commands_with_examples(self):
        assert ("path",) in _WITH_EXAMPLES and ("init",) in _WITH_EXAMPLES

    @pytest.mark.parametrize("words", _WITH_EXAMPLES, ids=" ".join)
    def test_each_example_is_a_line_of_the_help(self, words):
        command = main
        for word in words:
            command = command.commands[word]
        written = (command.help or "").replace("\b", "").splitlines()
        start = next(index for index, line in enumerate(written) if line.strip() in ("Examples:", "Example:", "Example usage:"))
        examples = []
        for line in written[start + 1:]:
            if not line.strip():
                break
            examples.append(line.strip())
        assert examples, f"`chartbook {' '.join(words)}` says Examples: and gives none"
        result = CliRunner().invoke(main, [*words, "--help"], terminal_width=200)
        assert result.exit_code == 0, result.output
        shown = [line.strip() for line in result.output.splitlines()]
        for example in examples:
            assert example in shown, f"`chartbook {' '.join(words)} --help` does not show {example!r} on a line of its own"
