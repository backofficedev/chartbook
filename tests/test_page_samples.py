"""The samples of the pages, as a reader copies them: each TOML one loads, each Python one calls what is there, and each command is one.

A page is typed in by somebody who cannot tell a mistake of theirs from one
of the page. Nothing here runs a sample's work, so it takes a second.
"""

import ast
import importlib
import inspect
import re
import shlex
import textwrap
import warnings
from pathlib import Path

import click
import pytest

from chartbook.cli import main
from chartbook.config import read_system_settings
from chartbook.manifest import load_manifest

ROOT = Path(__file__).parent.parent
PAGES = [
    ROOT / "README.md", ROOT / "docs_src/index.md", ROOT / "docs_src/getting-started.md", ROOT / "docs_src/upgrading-to-0.9.0.md",
    *sorted((ROOT / "docs_src/guide").glob("*.md")), *sorted((ROOT / "docs_src/reference").glob("*.md")),
    *sorted((ROOT / "docs_src/tutorials").glob("*.md")), *sorted((ROOT / "src/chartbook/skills").glob("*.md")),
    ROOT / "llm/llms.txt", ROOT / "llm/llms-full.txt",
]
#: What a sample that shows one table of a manifest leaves to the rest of it
_THE_REST = re.compile(
    r"which is not declared in \[|is not declared in \[dependencies\]|\.aliases|has no 'path'|site_dir .* does not exist|a Databricks url's host"
)
MODULES = {name: importlib.import_module(f"chartbook.{name}") for name in ("assets", "claims", "data", "env", "files", "models", "tables")}


def _samples(language):
    for page in PAGES:
        text = page.read_text(encoding="utf-8")
        for block in re.finditer(rf"^[ ]*```{language}\n(.*?)^[ ]*```", text, re.S | re.M):
            yield pytest.param(textwrap.dedent(block[1]), id=f"{page.name}:{text[:block.start()].count(chr(10)) + 1}")


@pytest.mark.parametrize("sample", _samples("toml"))
def test_a_toml_sample_loads(sample, tmp_path, monkeypatch):
    if re.search(r"^\[(store|auditors)\]", sample, re.M):  # the settings file's
        (tmp_path / "settings.toml").write_text(sample, encoding="utf-8", newline="\n")
        monkeypatch.setenv("CHARTBOOK_SYSTEM_SETTINGS", str(tmp_path / "settings.toml"))
        assert read_system_settings()
        return
    name = "catalog.toml" if re.search(r"^\[(stores|pipelines)\b", sample, re.M) else "chartbook.toml"
    (tmp_path / name).write_text(sample, encoding="utf-8", newline="\n")
    (tmp_path / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # a key ChartBook does not know is said as a warning
        try:
            load_manifest(tmp_path)
        except ValueError as error:
            if not _THE_REST.search(str(error)):
                raise


def _wrong_calls(sample):
    """The calls of ChartBook's modules in a sample that their functions would refuse, by their signatures."""
    for call in (node for node in ast.walk(ast.parse(sample)) if isinstance(node, ast.Call)):
        named = call.func
        if not (isinstance(named, ast.Attribute) and isinstance(named.value, ast.Name) and named.value.id in MODULES):
            continue
        said = ast.unparse(call)
        function = getattr(MODULES[named.value.id], named.attr, None)
        if function is None:
            yield f"{said}: chartbook.{named.value.id} has no {named.attr}"
            continue
        if any(isinstance(node, ast.Starred) for node in call.args) or any(k.arg is None for k in call.keywords):
            continue
        try:
            inspect.signature(function).bind(*call.args, **{k.arg: k.value for k in call.keywords})
        except TypeError as error:
            yield f"{said}: {error}"


@pytest.mark.parametrize("sample", _samples("python"))
def test_a_python_sample_calls_what_is_there(sample):
    assert not list(_wrong_calls(sample))


@pytest.mark.parametrize("sample, wrong", [
    ("data.load('x', columns=['a'])", True), ("data.lod('x')", True), ("tables.write('x')", True),
    ("data.load('x', format='pandas')", False), ("df.load('x', columns=1)", False),
])
def test_the_rule_finds_a_wrong_call(sample, wrong):
    assert bool(list(_wrong_calls(sample))) == wrong


def _typed(line):
    """The `chartbook` commands of one line of a shell block, as lists of words: comments and other programs left out."""
    line = re.sub(r"\s#.*$", "", re.sub(r"^\s*(?:\$|>|PS>)\s+", "", line)).strip()
    line = re.sub(r"\[(-[^\]]*)\]", r"\1", line)  # [--check]: an option that may be left out
    for command in re.split(r"&&|\|\||;|\|(?!\|)", line):
        command = re.sub(r"^\s*(?:- run:\s*)?(?:[A-Z_]+=\S+\s+)*(?:uv run\s+)?", "", command).strip()
        if command.startswith("chartbook "):
            try:
                yield shlex.split(command)[1:]
            except ValueError:  # a quote that ends on a later line
                continue


def _commands():
    for page in [*PAGES, *sorted((ROOT / "template").glob("*/README.md"))]:
        text = page.read_text(encoding="utf-8")
        for block in re.finditer(r"^[ ]*```(?:bash|console|powershell|yaml)?\n(.*?)^[ ]*```", text, re.S | re.M):
            shown = re.search(r"^\s*\$ ", block[1], re.M)  # what is printed stands below the lines with a $
            for at, line in enumerate(block[1].splitlines()):
                if shown and not re.match(r"\s*\$ ", line):
                    continue
                for words in _typed(line):
                    yield pytest.param(words, id=f"{page.name}:{text[:block.start()].count(chr(10)) + at + 2}")


def _refused(words):
    """What click says of the command, its options and how many arguments it was given; "" where it takes them. Nothing is run."""
    command, named, words = main, [], list(words)
    while isinstance(command, click.Group) and words and words[0] in command.commands:
        command = command.commands[words[0]]
        named.append(words.pop(0))
    try:
        command.make_context(" ".join(["chartbook", *named]), words)
    except click.exceptions.Exit:  # --help, --version, or a group's own list
        pass
    except click.BadParameter as error:
        # A page's own file is not here; an option that wants another kind of value is a slip of the page
        if isinstance(error, click.MissingParameter) or "does not exist" not in error.message:
            return error.format_message()
    except click.UsageError as error:
        return error.format_message()
    return ""


@pytest.mark.parametrize("words", _commands())
def test_a_command_is_one_that_chartbook_takes(words):
    assert not _refused(words)


@pytest.mark.parametrize("line, wrong", [
    ("chartbook run --chek", True), ("$ chartbook pin", True), ("chartbook store export acme/rates --latest", True),
    ("chartbook data get-path rates yields", True), ("git add -A && chartbook snapshot --stor team", True),
    ("chartbook store export acme/rates --latest --to ~/for-lee  # to send", False), ("uv run chartbook docs build -f", False),
])
def test_the_rule_finds_a_wrong_command(line, wrong):
    assert any(_refused(words) for words in _typed(line)) == wrong
