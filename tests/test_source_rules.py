"""Rules the source keeps to, each of which past bugs broke, where no linter has the rule.

``uv run ruff check`` holds the rest (``[tool.ruff.lint]`` in ``pyproject.toml``). On 2026-12-27 every fix in
the history was sorted by the cheapest check that would have found the bug first: each rule here stands for
several, named with it. A rule reads the code, so it holds for the code that is written next.
"""

from __future__ import annotations

import ast
import functools
import re
from pathlib import Path

import click
import pytest

from chartbook.cli import main

ROOT = Path(__file__).resolve().parents[1]
SOURCE = sorted((ROOT / "src" / "chartbook").rglob("*.py"))  # the client's and the tool's: one package has all the code


@functools.lru_cache(maxsize=None)
def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _calls():
    for path in SOURCE:
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Call):
                yield path, node


def _at(path: Path, node) -> str:
    return f"{path.relative_to(ROOT).as_posix()}:{node.lineno}: {ast.unparse(node)[:120]}"


#: The methods of a frame that take a column by its name, and read `^x$` as a pattern there too
_BY_NAME = {"select", "sort", "group_by", "drop", "unique", "with_columns"}
#: polars' own functions that do
_OF_POLARS = {"pl.col", "pl.max", "pl.min", "pl.sum", "pl.mean", "pl.first", "pl.last", "pl.count", "pl.n_unique"}
#: What is given to one by a name of its own, and is no column's name from the data: expressions, or names ChartBook made
_NO_NAME = {
    ("check.py", "lf.select(exprs)"), ("index.py", "frame.select(column)"), ("create_data_glimpses.py", "lf.select(stats_exprs)"),
    ("create_data_glimpses.py", "lf.select(null_count_exprs)"), ("formats.py", "frame.with_columns(put)"), ("formats.py", "frame.with_columns(given)"), ("formats.py", "frame.with_columns(put).drop(_FILE)"),
    ("rowhash.py", "frame.select(columns)"), ("rowhash.py", "frame.sort(by, nulls_last=True)"), ("rowhash.py", "pieces.drop(key)"),
    ("rowhash.py", "np.unique(index, return_index=True)"), ("cli.py", "select.select([sys.stdin], [], [], 0.2)"),
    ("formats.py", "joined.with_columns((_this_column(name).alias(key) for name, (key, _, _) in held.items())).drop([_FILE, *held])"),
}


def test_a_column_named_by_a_variable_is_read_by_that_name():
    """polars reads ``^x$`` as a pattern and ``*`` as every column, so a bound was checked against another column (8 bugs)."""
    wrong = []
    for path, node in _calls():
        if not isinstance(node.func, ast.Attribute) or not (node.args or node.keywords) or path.name == "formats.py" and _within(path, node, "_this_column"):
            continue
        if ast.unparse(node.func) in _OF_POLARS:
            named = [one for one in node.args if not isinstance(one, ast.Constant)]
        elif node.func.attr in _BY_NAME and not _is_no_name(path, node):
            given = [*node.args, *(word.value for word in node.keywords if word.arg in ("by", "subset", "on", "left_on", "right_on"))]
            named = [one for each in given for one in _each_of(each) if isinstance(one, (ast.Name, ast.Attribute, ast.Subscript))]
        else:
            continue
        if any(not (isinstance(one, ast.Name) and one.id.startswith("_") and one.id.isupper()) for one in named):
            wrong.append(_at(path, node))
    for path in SOURCE:
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.ImportFrom) and node.module == "polars" and any(one.name == "col" for one in node.names):
                wrong.append(_at(path, node) + ": as pl.col, which is looked for above")
    assert not wrong, "Use formats._this_column(name) for a column whose name is the data's (or list what is no name in _NO_NAME):\n" + "\n".join(wrong)


def _is_no_name(path: Path, node) -> bool:
    """Whether a call is one of ``_NO_NAME``, brackets aside: Python 3.10 writes some that later ones do not."""
    return (path.name, _bare(ast.unparse(node))) in {(name, _bare(call)) for name, call in _NO_NAME}


def _bare(text: str) -> str:
    return re.sub(r"[()]", "", text)


def _each_of(given):
    """What is in a list written out, or made of each of something; else the thing itself."""
    if isinstance(given, (ast.List, ast.Tuple, ast.Set)):
        return [one for part in given.elts for one in _each_of(part)]
    if isinstance(given, (ast.ListComp, ast.GeneratorExp)):
        return _each_of(given.elt)
    return _each_of(given.value) if isinstance(given, ast.Starred) else [given]


def _within(path: Path, node, function: str) -> bool:
    return any(isinstance(one, ast.FunctionDef) and one.name == function and node in ast.walk(one) for one in ast.walk(_tree(path)))


#: The functions that start a command they are given, or make in parts, and whether it may be git
_STARTS = {
    ("_launcher.py", "_start_and_wait"): False, ("audit.py", "run_verifier"): False, ("build_docs.py", "run_sphinx_build"): False,
    ("run.py", "_to_its_end"): False, ("recent.py", "git_log"): True, ("scaffold.py", "_run"): True,
}
_GITS_OWN = ("_git_environment()", "_bare_git_env()", "environment", "git_environment_for(")
#: What git answers without reading a file of the folder or an object of its history, and so runs no program that the
#: folder's own .git/config names (``ls-files`` would run core.fsmonitor, which ``_git_environment`` shuts for all)
_READS_NO_FILE = {"config", "rev-parse", "ls-files", "check-ignore", "worktree", "var"}
#: Only ever asked of folders in the trust record and ChartBook's own clones, or of the template's clone
_ASKS_TRUSTED_FOLDERS = ("recent.py", "scaffold.py")


def test_git_is_told_whose_folder_it_reads():
    """`git status` runs a filter that .git/config names, and git fetches what a partial clone lacks by its core.sshCommand:
    a command in an unpacked folder ran code that way before anyone trusted it."""
    wrong = []
    for path, node in _calls():
        command = node.args[0] if node.args else None
        if not ast.unparse(node.func).startswith("subprocess.") or not isinstance(command, ast.List) or ast.unparse(command.elts[0]) != "'git'":
            continue
        words = [one.value if isinstance(one, ast.Constant) else one for one in command.elts[1:]]
        while words and isinstance(words[0], str) and words[0] in ("-C", "-c"):
            words = words[2:]
        asked = words[0] if words else None
        if isinstance(asked, str) and asked in _READS_NO_FILE:
            continue
        given = next((word.value for word in node.keywords if word.arg == "env"), None)
        said = ast.unparse(given) if given is not None else ""
        if said == "environment":  # made above the call, in the same function
            function = next(one for one in ast.walk(_tree(path)) if isinstance(one, ast.FunctionDef) and node in ast.walk(one))
            said = " ".join(ast.unparse(one.value) for one in ast.walk(function) if isinstance(one, ast.Assign) and ast.unparse(one.targets[0]) == "environment")
        if "git_environment_for(" not in said and path.name not in _ASKS_TRUSTED_FOLDERS:
            wrong.append(_at(path, node) + ": give it `env=git_environment_for(folder)` (chartbook.identity)")
    assert not wrong, "\n".join(wrong)


def test_git_is_never_asked_with_the_callers_own_repository():
    """A git hook exports GIT_DIR, and git then answers for that repository, whatever folder it is asked about."""
    wrong = []
    for path in SOURCE:
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Import) and any(one.name == "subprocess" and one.asname for one in node.names):
                wrong.append(_at(path, node) + ": import subprocess by its own name, which is looked for here")
            if isinstance(node, ast.ImportFrom) and node.module == "subprocess":
                if any(one.name in ("run", "Popen", "call", "check_call", "check_output") for one in node.names):
                    wrong.append(_at(path, node) + ": start a program as subprocess.run(...), which is looked for here")
    for path, node in _calls():
        if ast.unparse(node.func) not in ("subprocess.run", "subprocess.Popen", "subprocess.check_output", "subprocess.call", "subprocess.check_call"):
            continue
        command = node.args[0] if node.args else None
        if isinstance(command, (ast.List, ast.Tuple)) and command.elts:
            asks_git = "git" in ast.unparse(command.elts[0]).lower()
        else:
            function = next((name for file, name in _STARTS if file == path.name and _within(path, node, name)), None)
            if function is None:
                wrong.append(_at(path, node) + ": what it starts is not seen here. Write the command out, or list the function in _STARTS")
                continue
            asks_git = _STARTS[path.name, function]
        given = next((ast.unparse(word.value) for word in node.keywords if word.arg == "env"), "")
        if asks_git and not any(own in given.replace("os.environ", "") for own in _GITS_OWN):
            wrong.append(_at(path, node) + ": give it `env=_git_environment()` (chartbook.identity)")
    assert not wrong, "\n".join(wrong)


def test_json_is_read_by_its_own_reader():
    """json.load raises RecursionError, and not ValueError, for a file nested too deep: one such record in a shared store
    ended every command that lists the store in a traceback."""
    wrong = [
        _at(path, node) + ": read it with chartbook.jsonfile, which raises a ValueError for any JSON that cannot be read"
        for path, node in _calls() if ast.unparse(node.func) in ("json.load", "json.loads", "_json.load", "_json.loads") and path.name != "jsonfile.py"
    ]
    assert not wrong, "\n".join(wrong)


#: What reads the files of a store, which whoever shares it can write
_READS_A_STORE = ("store.py", "snapshot.py", "multi_store.py", "sharing.py", "transfer.py", "tomlfile.py", "jsonfile.py")


def test_a_stores_file_is_opened_as_a_regular_file_or_not_at_all():
    """In place of a record in a shared store, a pipe was waited on for ever, and a link to a device filled the memory: 16 GB in seconds."""
    wrong = []
    for path, node in _calls():
        name = ast.unparse(node.func)
        if path.name not in _READS_A_STORE or path.parent.name != "chartbook" or not (name == "open" or name.endswith((".read_text", ".read_bytes"))):
            continue
        if name == "open":
            mode = next((one for one in [*node.args[1:2], *(word.value for word in node.keywords if word.arg == "mode")]), None)
            reads = mode is None or (isinstance(mode, ast.Constant) and mode.value in ("r", "rb", "rt"))
            opener = next((ast.unparse(word.value) for word in node.keywords if word.arg == "opener"), "")
            if reads and opener not in ("small", "jsonfile.small", "jsonfile.regular"):
                wrong.append(_at(path, node) + ": give it `opener=jsonfile.small`, or `jsonfile.regular` where it is read in parts")
        elif name != "open" and name not in ("jsonfile.read_text", "tomlfile.read_text"):
            wrong.append(_at(path, node) + ": read it with `jsonfile.read_text`, or `open(..., opener=jsonfile.small)`")
    assert not wrong, "\n".join(wrong)


# --- What ChartBook tells a person to type --------------------------------------

#: Written in backticks, on one line or folded over two: `chartbook store add NAME FOLDER`
_TYPED = re.compile(r"`+chartbook ([^`]+)`+")
#: A word that stands for something: NAME, <name>, {name}, ..., [OPTIONS], "a b", a/path, x.toml, claim/x#y
_STANDS_FOR = re.compile(r"^[A-Z<{\[\"'.$~@]|[/.#={}|…*]|\.\.\.")


#: Commands that are gone, named by the code that finds one in a person's files, or says what it is now
GONE = {
    "chartbook build": {"check.py", "cli.py", "run.py"},
    "chartbook pin": {"cli.py"}, "chartbook update": {"cli.py"}, "chartbook check": {"cli.py"}, "chartbook catalog add": {"cli.py"},
}


def _wrong_command(line: str):
    """What is wrong with a line as typed after ``chartbook``: a command, an option or a word more than there is. None for a whole one."""
    command, path, words_left, takes_value = main, "chartbook", 0, False
    for word in re.split(r"\s+", re.split(r"\s(?:&&|\||;|#|>|2>)\s?", line.strip() + " ")[0].strip()):
        word = word.rstrip(",;:")
        if not word:
            continue
        if word.startswith("-") and word.strip("-"):
            name = word.split("=")[0]
            options = {name: one for one in command.params if isinstance(one, click.Option) for name in (*one.opts, *one.secondary_opts)}
            if not re.fullmatch(r"--?[a-z][a-z-]*", name) or name in ("--help", "-h"):
                continue
            if name not in options:
                return f"`{path}` has no option {name}"
            takes_value = "=" not in word and not options[name].is_flag and not options[name].count
        elif takes_value:
            takes_value = False
        elif isinstance(command, click.Group):
            if word in command.commands:
                command, path = command.commands[word], f"{path} {word}"
                words_left = sum(one.nargs if one.nargs > 0 else 1000 for one in command.params if isinstance(one, click.Argument))
            elif _STANDS_FOR.search(word) or not re.fullmatch(r"[a-z][a-z-]*", word):
                return None  # nothing that can be told
            else:
                return f"`{path}` has no command {word}"
        elif not words_left:
            if re.fullmatch(r"[a-z][a-z-]*", word) and path != "chartbook":
                return f"`{path}` takes no {word}"
        else:
            words_left -= 1
    return None


def _said_in_the_source():
    for path in SOURCE:
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield path, node.lineno, node.value
            elif isinstance(node, ast.JoinedStr):
                yield path, node.lineno, "".join(one.value if isinstance(one, ast.Constant) else "{x}" for one in node.values)


def _said_in_the_pages():
    pages = [ROOT / "README.md", *(ROOT / "docs_src").rglob("*.md"), *(ROOT / "src" / "chartbook" / "skills").glob("*.md"), *(ROOT / "llm").rglob("*.md")]
    for path in pages:
        relative = path.relative_to(ROOT).as_posix()
        # What was decided or changed when, and how to come from an earlier version, name what is gone
        if path.is_file() and not re.search(r"docs_src/(design/|changelog|roadmap|upgrading-to)|/_", relative):
            text = path.read_text(encoding="utf-8")
            # A line of a block of commands is read as if it were in backticks, up to what is said beside it
            yield path, 0, re.sub(
                r"(?ms)^([ \t]*)```.*?^\1```",
                lambda block: re.sub(r"(?m)^([ \t]*(?:\$ |> )?(?:uv run )?)(chartbook [^`\n]+?)(?=  |$)", r"\1`\2`", block.group(0)), text,
            )


@pytest.mark.parametrize("said", [_said_in_the_source, _said_in_the_pages])
def test_every_command_a_person_is_told_to_type_is_one(said):
    """A message named an option its command did not have, and a page a command that was renamed (13 bugs)."""
    wrong, seen = [], 0
    for path, line, text in said():
        for match in _TYPED.finditer(text):
            seen += 1
            why = _wrong_command(match.group(1))
            if why and not any(match.group(0).strip("`").startswith(gone) and path.name in names for gone, names in GONE.items()):
                wrong.append(f"{path.relative_to(ROOT).as_posix()}:{line or text.count(chr(10), 0, match.start()) + 1}: {match.group(0)!r}: {why}")
    assert seen > 100
    assert not wrong, "\n".join(wrong)


def test_the_rule_for_commands_finds_a_wrong_one():
    assert _wrong_command("store add NAME FOLDER") is None and _wrong_command("run --check && git push") is None
    assert _wrong_command("lock inputs --update {x}") is None and _wrong_command("ls versions acme/rates --json") is None
    assert _wrong_command("run --project-dir there --force") is None and _wrong_command("store gc # what goes") is None
    assert _wrong_command("store info foo") == "`chartbook store info` takes no foo" and _wrong_command("store ls -z") == "`chartbook store ls` has no option -z"
    assert _wrong_command("pin --update") == "`chartbook` has no command pin"
    assert _wrong_command("store gc --members") == "`chartbook store gc` has no option --members"
