"""`NO_COLOR` (https://no-color.org): set to anything, no command prints colour, even at a terminal."""

from click.testing import CliRunner

from chartbook.cli import main

ESCAPE = "\x1b["


def _run(args, env):
    # color=True: the runner keeps what a terminal would get, escape codes and all
    return CliRunner().invoke(main, args, env=env, color=True, prog_name="chartbook")


def test_an_error_is_coloured_at_a_terminal(tmp_path):
    result = _run(["lineage", "--project-dir", str(tmp_path)], env={"NO_COLOR": None})
    assert result.exit_code != 0 and ESCAPE in result.output


def test_no_color_takes_the_colour_out_of_an_error(tmp_path):
    result = _run(["lineage", "--project-dir", str(tmp_path)], env={"NO_COLOR": "1"})
    assert result.exit_code != 0
    assert "Error: No chartbook.toml" in result.output
    assert ESCAPE not in result.output


def test_no_color_takes_the_colour_out_of_a_usage_error():
    result = _run(["no-such-command"], env={"NO_COLOR": "1"})
    assert result.exit_code == 2
    assert "No such command" in result.output
    assert ESCAPE not in result.output


def test_an_empty_no_color_is_not_set(tmp_path):
    """The convention: NO_COLOR counts when it is set and not empty."""
    result = _run(["lineage", "--project-dir", str(tmp_path)], env={"NO_COLOR": ""})
    assert result.exit_code != 0 and ESCAPE in result.output
