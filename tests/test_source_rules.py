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

from chartbook import _say, config, resolve
from chartbook.cli import main
from chartbook.utils import and_also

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
        for path, node in _calls() if ast.unparse(node.func) in ("json.load", "json.loads", "_json.load", "_json.loads")
        # _newer.py runs with nothing of ChartBook around it as it asks, and passes over whatever a note or an answer raises
        and path.name not in ("jsonfile.py", "_newer.py")
    ]
    assert not wrong, "\n".join(wrong)


def test_toml_is_read_for_an_edit_by_its_own_reader():
    """`chartbook upgrade` said "Empty key at line 12 col 0" of git's conflict marks, which every other command names."""
    wrong = [
        _at(path, node) + ": read it with chartbook.tomlfile.editable or parse_for_edit, whose errors say what is wrong"
        for path, node in _calls() if ast.unparse(node.func) in ("tomlkit.parse", "tomlkit.load", "tomlkit.loads") and path.name != "tomlfile.py"
    ]
    assert not wrong, "\n".join(wrong)


def test_json_is_written_as_json():
    """json.dumps writes a bare NaN, which is no JSON: one model whose training diverged, and no other program could read a site's index.json."""
    wrong = [
        _at(path, node) + ": write it with chartbook.jsonfile, which says NaN in words, or say `allow_nan=True` where it is no JSON of ChartBook's: a hash, a script, a person's notebook"
        for path, node in _calls() if ast.unparse(node.func) in ("json.dump", "json.dumps", "_json.dump", "_json.dumps")
        and path.name not in ("jsonfile.py", "_newer.py") and not any(word.arg == "allow_nan" for word in node.keywords)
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


# --- Whether one of ChartBook's own files is there -------------------------------

#: What gives the place of a file that ChartBook keeps for itself: the catalog, the settings, the trust record, a store's
#: marker, the note a run leaves and a store's note of where a commit's snapshots were made
_OWN_FILE = re.compile(
    r"get_(global_catalog|default_catalog|trust|global_settings|system_settings)_path\(|\bMARKER_FILE\b|['\"]store\.json['\"]|\bnote_path\(|\borigins_file\("
)
_ASKS_IF_THERE = {"is_file", "exists", "is_symlink"}
_OS_ASKS_IF_THERE = {"os.path.isfile", "os.path.exists", "os.path.lexists", "os.path.islink"}
#: Where one is asked all the same, and why it is no question of whether the file is there
_MAY_ASK = {
    ("migrate_0_5.py", "_tells_case_apart"): "whether the disk tells STORE.JSON from store.json, of a marker that has been read",
}


def _own_nodes(tree):
    """Each function of a module, and the module, with the nodes that are its own: not those of a function inside it."""
    functions = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
    for scope in [tree, *(node for node in ast.walk(tree) if isinstance(node, functions))]:
        nodes, waiting = [], list(ast.iter_child_nodes(scope))
        while waiting:
            node = waiting.pop()
            nodes.append(node)
            if not isinstance(node, functions):
                waiting.extend(ast.iter_child_nodes(node))
        yield getattr(scope, "name", ""), nodes


def _asked_if_there(tree) -> list:
    """The questions of whether a file of ChartBook's own is there: of what gives its place, or of a name that was given it in the same function."""
    found = []
    for function, nodes in _own_nodes(tree):
        own = set()
        for node in nodes:
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None and _OWN_FILE.search(ast.unparse(node.value)):
                own |= {target.id for target in (node.targets if isinstance(node, ast.Assign) else [node.target]) if isinstance(target, ast.Name)}
        for node in nodes:
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Attribute) and node.func.attr in _ASKS_IF_THERE and not node.args:
                asked = node.func.value
            elif ast.unparse(node.func) in _OS_ASKS_IF_THERE and node.args:
                asked = node.args[0]
            else:
                continue
            if _OWN_FILE.search(ast.unparse(asked)) or own & {one.id for one in ast.walk(asked) if isinstance(one, ast.Name)}:
                found.append((function, node))
    return found


def test_whether_a_file_of_chartbooks_own_is_there_is_asked_in_one_place():
    """``catalog.is_file()`` says no of a folder in the catalog's place, and of a link that leads to no file: a command
    then answered as if the computer had no catalog, exit 0, without a word. So did ``os.path.isfile(root / MARKER_FILE)``
    of a store, which was then one with nothing in it yet (175 command lines, with every fault tried on every file).

    ``chartbook.jsonfile.is_file(path)`` says no only where nothing is there, and raises, naming the file, for what is
    there and is no file; ``chartbook.store.marker_there(root)`` asks it of a store's marker.
    """
    wrong = [
        _at(path, node) for path in SOURCE for function, node in _asked_if_there(_tree(path))
        if (path.name, function) not in _MAY_ASK and (path.name, function) not in {("jsonfile.py", "is_file"), ("store.py", "marker_there")}
    ]
    assert not wrong, "ask `jsonfile.is_file(path)` (or `store.marker_there(root)`), which tell a folder in the file's place from no file:\n" + "\n".join(wrong)
    asked = {(path.name, function) for path in SOURCE for function, _ in _asked_if_there(_tree(path))}
    assert not set(_MAY_ASK) - asked, "a line in _MAY_ASK that can go"


def test_the_rule_for_own_files_finds_a_wrong_one():
    def asked(source):
        return sorted(ast.unparse(node) for _, node in _asked_if_there(ast.parse(source)))

    assert asked("def f():\n    path = get_global_catalog_path()\n    if not path.is_file():\n        return {}") == ["path.is_file()"]
    assert asked("os.path.isfile(root / MARKER_FILE)\n(folder / 'store.json').exists()\nget_trust_path().is_symlink()") == [
        "(folder / 'store.json').exists()", "get_trust_path().is_symlink()", "os.path.isfile(root / MARKER_FILE)",
    ]
    # A name that another function gave one's place is not this function's; and a file of a person's project is not ChartBook's own
    assert not asked("path = get_trust_path()\ndef g(path):\n    return path.is_file()\n(project / 'chartbook.toml').is_file()\njsonfile.is_file(get_trust_path())")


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
    line = line.replace(" | --", " --")  # one or the other, in a list of what a command takes: [--strict | --no-strict]
    for word in re.split(r"\s+", re.split(r"\s(?:&&|\||;|#|>|2>)\s?", line.strip() + " ")[0].strip()):
        word = word.rstrip(",;:")
        if re.match(r"\[+-|[^\[]*\]$", word):
            word = word.strip("[]")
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
    # The texts for assistants are .txt: asked for as .md, not one of them was ever read here
    places = [("", "README.md"), ("docs_src", "**/*.md"), ("src/chartbook/skills", "*.md"), ("llm", "*.txt"), ("template", "**/*.md")]
    found = [sorted((ROOT / folder).glob(pattern)) for folder, pattern in places]
    assert all(found), "a place with no page in it: this looks at nothing there"
    for path in (path for pages in found for path in pages):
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
    # As a page lists what a command takes
    assert _wrong_command("docs build [OUTPUT_DIR] [-f, --force-write] [--strict | --no-strict] [--size-threshold MB]") is None
    assert _wrong_command("docs build [--strict | --no-strict] [--publish-dir DIR]") == "`chartbook docs build` has no option --publish-dir"


# --- Patterns, exceptions and what is quoted ----------------------------------------

_OF_RE = {"compile", "match", "search", "fullmatch", "sub", "subn", "findall", "finditer", "split"}


def _lets_a_line_end_through(pattern: str, flags: str) -> bool:
    """Whether a pattern is of a whole text, from ``^`` to ``$``, and ``$`` is before a last line end too."""
    many_lines = re.search(r"\bre\.(M|MULTILINE)\b", flags) or re.match(r"\(\?[a-z]*m[a-z]*\)", pattern)
    return bool(re.match(r"(\(\?[a-z]+\))?(\^|\\A)", pattern)) and bool(re.search(r"(?<!\\)(\\\\)*\$\Z", pattern)) and not many_lines


def test_a_pattern_of_a_whole_text_ends_where_the_text_does():
    r"""``^[a-z]+$`` takes ``a\n``: a commit, a hash and an ID with a line end were each taken for one (4 bugs). ``\Z`` is the end."""
    wrong = []
    for path, node in _calls():
        if isinstance(node.func, ast.Attribute) and ast.unparse(node.func.value) == "re" and node.func.attr in _OF_RE and node.args:
            pattern = node.args[0]
            if isinstance(pattern, ast.Constant) and isinstance(pattern.value, str) and _lets_a_line_end_through(pattern.value, " ".join(ast.unparse(one) for one in [*node.args[1:], *(word.value for word in node.keywords)])):
                wrong.append(_at(path, node) + r": end it with \Z (\s*\Z for a line that has its line end), or say re.fullmatch without ^ and $")
    assert not wrong, "\n".join(wrong)
    assert _lets_a_line_end_through("^[a-z]+$", "") and _lets_a_line_end_through("(?i)^x$", "re.I")
    assert not any(_lets_a_line_end_through(*one) for one in [("^x$", "re.M"), ("(?m)^x$", ""), (r"^x\$", ""), (r"^x\Z", ""), ("x$", "")])


#: Handlers that pass over a store's error, a store that is away with it, and do not say why: as they were on
#: 2026-12-28. None is known to be wrong. A line goes when its handler says why, and none is added
_PASS_OVER_A_STORE = {
    ("cli.py", "_files_it_lacks"), ("cli.py", "_held_by_no_store"), ("cli.py", "_plans_by_notes"), ("cli.py", "_say_how_long_paths_are"), ("cli.py", "_say_kept_to_restore_first"), ("cli.py", "_wrong_by_snapshot"), ("cli.py", "holds_any"), ("cli.py", "store_add"),
    ("lineage.py", "_label_records"), ("lineage.py", "check_objects"),
    ("lock.py", "_as_the_store_lists_it"), ("lock.py", "_companions_from_git"), ("lock.py", "_sync_from_snapshots"), ("lock.py", "_taken_by_an_update"), ("lock.py", "as_0_8_0_listed_it"), ("lock.py", "known_tops"), ("lock.py", "made_there"), ("lock.py", "one_to_move_to"),
    ("multi_store.py", "only_shown_by_read_only"),
    ("resolve.py", "_companion_named"), ("resolve.py", "_newest_companion"), ("resolve.py", "pinned_companion"),
    ("snapshot.py", "_complete_and_reads_right"), ("snapshot.py", "_holes_there"), ("snapshot.py", "_kept_as_an_increment"), ("snapshot.py", "document_files"), ("snapshot.py", "repositories_under"), ("snapshot.py", "stored_asset_text"), ("snapshot.py", "stored_document"), ("snapshot.py", "stored_index"), ("snapshot.py", "stored_pictures"),
    ("store.py", "_gone_meanwhile"),
}


def _caught(handler) -> set:
    kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type] if handler.type else []
    return {ast.unparse(kind).rsplit(".", 1)[-1] for kind in kinds}


#: A comment that has a store being away in mind: one of another matter stood beside two of the past bugs
_SAYS_AWAY = re.compile(r"#.*\b(away|reach\w*|mounted|available)\b")


def _passes_over(path: Path):
    """The handlers of a file that take a StoreError, and with it a store that is away, and say neither that nor why not."""
    lines = path.read_text(encoding="utf-8").split("\n")
    for node in ast.walk(_tree(path)):
        before: set = set()
        for handler in getattr(node, "handlers", ()):
            caught = _caught(handler)
            if "StoreError" in caught and "StoreNotAvailableError" not in caught | before:
                used = any(isinstance(one, ast.Raise) or isinstance(one, ast.Name) and one.id == handler.name for body in handler.body for one in ast.walk(body))
                if not used and not any(_SAYS_AWAY.search(line) for line in lines[handler.lineno - 1 : handler.body[0].end_lineno]):
                    yield handler
            before |= caught


def _function_of(path: Path, node) -> str:
    """The innermost function a node is in."""
    around = [one for one in ast.walk(_tree(path)) if isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)) and one.lineno <= node.lineno <= one.end_lineno]
    return max(around, key=lambda one: one.lineno).name if around else ""


def test_a_store_that_is_away_is_not_passed_over():
    """StoreNotAvailableError is a StoreError: a store on a drive that is not mounted was one with no snapshots (12 bugs).

    ``except StoreNotAvailableError: raise`` before it, or the error said, or a comment there that says why a store that is away may be passed over.
    """
    found = {(path.name, _function_of(path, handler)): _at(path, handler) for path in SOURCE for handler in _passes_over(path)}
    new = [where for name, where in found.items() if name not in _PASS_OVER_A_STORE]
    assert not new, "say why a store that is away may be passed over, or raise it:\n" + "\n".join(new)
    assert not _PASS_OVER_A_STORE - set(found), "a line in _PASS_OVER_A_STORE that can go"


#: What needs no quotes in a command: a name that is letters, digits and `. _ - /`, by its own rule
_NEEDS_NO_QUOTES = {
    "key", "dependency", "dependency.id", "pipeline", "ref.pipeline", "newest.pipeline", "member", "matching[0]", "own", "one",  # IDs of pipelines
    "sitefiles.older_of(ids, built)", "older_of([first, second], index)",
    "name", "entry.name", "away[0]", "away[0].name", "other",  # names of stores and assets
    "script", "ctx.invoked_subcommand", "built.AS_IS", "AS_IS", "__version__",  # names of scripts, ChartBook's own words
    "here", "where", "there", "as_named", "with_options",  # ` --project-dir FOLDER`, made with _quoted
    "offered.typed()",  # a store's folder, quoted there, with its `~` outside the quotes
}


def _unquoted(tree, name: str = ""):
    """The values put into a command of ChartBook's that a person is to type, as they are."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.JoinedStr):
            continue
        text, places = "", []
        for part in node.values:
            if isinstance(part, ast.FormattedValue):
                places.append((len(text), ast.unparse(part.value)))
            text += part.value if isinstance(part, ast.Constant) else "\0"
        for typed in re.finditer(r"`chartbook [^`]*`|(?:^|\n|: ) *chartbook [^`\n]*\Z", text):
            for at, value in places:
                if typed.start() <= at < typed.end() and value not in _NEEDS_NO_QUOTES and not re.search(r"_quoted\(|in_its_folder\(", value):
                    yield node, value


#: The code that lists a store's folders, and in it what is listed that is not one: a folder of this machine's own, or the one an export goes to
_LISTS_A_STORE = {"store.py", "multi_store.py", "sharing.py", "snapshot.py"}
_NOT_A_STORES = {
    ("store.py", "here.iterdir()"), ("store.py", "os.scandir(folder)"), ("store.py", "staging.iterdir()"), ("store.py", "final.iterdir()"),
    ("sharing.py", "os.listdir(to)"), ("sharing.py", "there.iterdir()"),
    ("snapshot.py", "os.listdir(parent)"), ("snapshot.py", "os.scandir(here)"), ("snapshot.py", "folder.iterdir()"),
}


def _bare_listings(name: str, tree: ast.Module) -> list:
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        said = ast.unparse(node)
        if node.func.attr == "iterdir" or (
            ast.unparse(node.func) in ("os.listdir", "os.scandir") and not re.match(r"os\.\w+\((_any_length|_long_form)\(", said)
        ):
            if (name, said) not in _NOT_A_STORES:
                found.append(node)
    return found


def test_a_folder_of_a_store_is_listed_whatever_its_length():
    """Windows says of a folder past its limit that there is none, and a store with a long path was taken for an empty one."""
    wrong = [_at(path, node) for path in SOURCE if path.name in _LISTS_A_STORE for node in _bare_listings(path.name, _tree(path))]
    assert not wrong, "List it by `os.listdir(_any_length(folder))`:\n" + "\n".join(wrong)


def test_the_rule_for_a_listing_finds_a_bare_one():
    tree = ast.parse("os.listdir(tree)\nos.scandir(root / 'x')\nplace.iterdir()\nos.listdir(_any_length(tree))\nos.listdir(to)")
    assert len(_bare_listings("store.py", tree)) == 4 and len(_bare_listings("sharing.py", tree)) == 3


def test_what_is_put_into_a_command_to_type_is_quoted():
    """A folder with a space, a ``$`` or a ``&`` made a printed command another one, in one shell or another (11 bugs)."""
    wrong = [f"{path.relative_to(ROOT).as_posix()}:{node.lineno}: {{{value}}}: {{_quoted({value})}} (chartbook.missing)" for path in SOURCE for node, value in _unquoted(_tree(path))]
    assert not wrong, "\n".join(wrong)
    assert [value for _, value in _unquoted(ast.parse('f"run `chartbook run --project-dir {folder}`"'))] == ["folder"]


#: `pip install chartbook[mkdocs]`: zsh takes `[…]` for a pattern, and says "no matches found"
_BARE_EXTRA = re.compile(r"\b(?:pip3?|pipx|uv) (?:tool )?(?:install|add|run)\b[^\"'`\n]* [A-Za-z0-9_.-]+\[[a-z0-9,{}]+\]")


@pytest.mark.parametrize("said", [_said_in_the_source, _said_in_the_pages])
def test_an_extra_to_install_is_quoted(said):
    wrong = [f"{path.relative_to(ROOT).as_posix()}:{line}: {match.group(0)}" for path, line, text in said() for match in _BARE_EXTRA.finditer(text)]
    assert not wrong, "\n".join(wrong)
    assert _BARE_EXTRA.search("pip install chartbook[mkdocs]") and not _BARE_EXTRA.search('pip install "chartbook[mkdocs]"')


#: A block of a page that a shell is to read, by what its fence says
_SHELL_BLOCK = re.compile(r"(?ms)^[ \t]*```(?:bash|sh|shell|console|powershell)\s*?\n(.*?)^[ \t]*```")


def test_no_block_to_paste_joins_its_commands():
    """Windows PowerShell has no ``&&``: the tutorial's first block made no folder, and cloned four repositories where the reader stood."""
    pages = [path for path, _, _ in _said_in_the_pages()]
    pages += [ROOT / "docs_src" / "upgrading-to-0.9.0.md", ROOT / "template" / "README.md", *(ROOT / "template").glob("{{*/README.md")]
    blocks = [(path, block.group(1)) for path in pages for block in _SHELL_BLOCK.finditer(path.read_text(encoding="utf-8"))]
    assert len(blocks) > 50
    wrong = [f"{path.relative_to(ROOT).as_posix()}: {line.strip()}" for path, block in blocks for line in block.splitlines() if "&&" in line]
    assert not wrong, "One command a line:\n" + "\n".join(wrong)


#: Two commands to type, joined
_JOINED = re.compile(r"&& (?:cd|chartbook|git|mkdir|npm|pip|python3?|uv)\b")


@functools.lru_cache(maxsize=None)
def _docstrings() -> frozenset:
    documented = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    return frozenset(ast.get_docstring(node, clean=False) for path in SOURCE for node in ast.walk(_tree(path)) if isinstance(node, documented))


def test_no_message_joins_the_commands_it_gives():
    said = [(path, line, text) for path, line, text in _said_in_the_source() if text not in _docstrings()]
    wrong = [f"{path.relative_to(ROOT).as_posix()}:{line}: {text.strip()[:100]}" for path, line, text in said if _JOINED.search(text)]
    assert not wrong, "Windows PowerShell has no &&:\n" + "\n".join(wrong)
    assert _JOINED.search("finish by hand with: git init && git add --all")


#: A command alone on its line, with a full stop that would be pasted with it
_ENDED = re.compile(r"(?m)^ {2,}(?:chartbook|git|uv|pipx?) [^\n]*(?<!\.)\.$")


def test_no_command_to_type_ends_with_a_full_stop():
    """``chartbook lock inputs --update.`` was pasted as it was printed: there is no option --update. (with the stop)."""
    wrong = [
        f"{path.relative_to(ROOT).as_posix()}:{line}: {text.strip()[-100:]}"
        for path, line, text in _said_in_the_source() if text not in _docstrings() and _ENDED.search(text)
    ]
    # Lines joined with a full stop between them, or behind the last of them, have it behind a command too
    wrong += [_at(path, node) for path, node in _calls() if ast.unparse(node.func).startswith("'.\\n") and node.func.attr == "join"]
    assert not wrong, "Use _say.ended(said), which adds none behind a command:\n" + "\n".join(wrong)
    assert _ENDED.search("If it has one since:\n  chartbook lock inputs --update.") and not _ENDED.search("To see it:\n  chartbook ls")


def test_a_message_that_ends_in_a_command_is_given_no_full_stop():
    typed = "It is gone:\n  chartbook lock inputs --update"
    assert _say.ended(typed) == typed and _say.ended("It is gone") == _say.ended("It is gone.") == "It is gone."
    assert and_also(typed, "Nothing was built") == "It is gone:\n  chartbook lock inputs --update\nNothing was built."
    assert and_also("Is it x?\nTo see them:\n  chartbook ls", "None is") == "Is it x? None is.\nTo see them:\n  chartbook ls"


def test_an_exception_of_any_kind_that_is_dropped_says_why():
    """ruff's BLE001 finds ``except Exception``. One that says nothing of the error has the reason beside it: a wrong date_col only left a page without its dates (3 bugs)."""
    wrong = []
    for path in SOURCE:
        lines = path.read_text(encoding="utf-8").split("\n")
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.ExceptHandler) and (node.type is None or _caught(node) & {"Exception", "BaseException"}):
                used = any(isinstance(one, ast.Raise) or isinstance(one, ast.Name) and one.id == node.name for body in node.body for one in ast.walk(body))
                if not used and not re.search(r"# noqa: [A-Z0-9, ]+ - \S", lines[node.lineno - 1]):
                    wrong.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}: {lines[node.lineno - 1].strip()}")
    assert not wrong, "write the reason after it, `# noqa: BLE001 - why`:\n" + "\n".join(wrong)


#: Set by ChartBook alone, for what it starts: a person sets none of them
SET_FOR_ITS_OWN = {
    "CHARTBOOK_RUN_DIR", "CHARTBOOK_RUN_SCRIPT", "CHARTBOOK_RUN_STACK", "CHARTBOOK_FROZEN", "CHARTBOOK_UNTRUSTED_SOURCE",
    "CHARTBOOK_TESTS_UPDATE_INDEX",
}
#: Yes or no: read by ``config.says_yes``, which knows what says no, and asked by these alone
YES_OR_NO = {"CI": config.in_ci, "CHARTBOOK_BATCH": resolve.batch}
_A_PERSONS = re.compile(r"CI|CHARTBOOK_\w+|DATABRICKS_\w+|\*")


@functools.lru_cache(maxsize=None)
def _named_variables() -> dict:
    """Each constant that names an environment variable, in any module: ``STORE_ENV_VAR`` -> ``CHARTBOOK_STORE``."""
    return {
        target.id: node.value.value
        for path in SOURCE for node in _tree(path).body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        for target in node.targets if isinstance(target, ast.Name) and target.id.endswith("ENV_VAR")
    }


def _variables_read(tree):
    """Each ``os.environ.get(…)``, ``os.environ[…]`` and ``… in os.environ`` with the variable's name, ``*`` for a source's own, and the method called on what it gives."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.args and ast.unparse(node.func) in ("os.environ.get", "os.getenv"):
            named = node.args[0]
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and ast.unparse(node.value) == "os.environ":
            named = node.slice
        elif isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)) and ast.unparse(node.comparators[0]) == "os.environ":
            named = node.left
        else:
            continue
        if isinstance(named, ast.Call):
            name = "*" if ast.unparse(named.func).endswith("env_var") else ""
        elif isinstance(named, ast.Constant):
            name = named.value
        else:
            name = _named_variables().get(ast.unparse(named).rpartition(".")[2].lstrip("_"), "")
        above = parents.get(node)
        yield node, name, above.attr if isinstance(above, ast.Attribute) else ""


def test_a_variable_of_the_environment_is_read_the_same_way_everywhere():
    """A variable that a person sets is stripped wherever it is read, and one that says yes or no is read by one function.

    Set to spaces it is not set, and ``CI=false`` is no. One place that asked ``if os.environ.get("CI")`` took ``false`` for yes
    and ran the code of a folder that nobody had trusted; another took a store named by spaces for one. Write
    ``os.environ.get(NAME, "").strip()``, or call ``config.in_ci()``, ``resolve.batch()`` or ``config.says_yes(NAME)``.
    """
    wrong = []
    for path in SOURCE:
        for node, name, method in _variables_read(_tree(path)):
            if not _A_PERSONS.fullmatch(name) or name in SET_FOR_ITS_OWN:
                continue
            if method != "strip" or name in YES_OR_NO:
                wrong.append(f"{_at(path, node)} [{name}]")
    assert not wrong, "read with `.strip()`, or by config.says_yes:\n" + "\n".join(wrong)


@pytest.mark.parametrize("variable", YES_OR_NO)
def test_yes_and_no_are_the_same_words_for_every_variable(variable, monkeypatch):
    said = {}
    for word in ("", " ", "0", "false", "False", "no", "off", "1", "true", "TRUE", "yes", "on"):
        monkeypatch.setenv(variable, word)
        said[word] = YES_OR_NO[variable]()
    assert [word for word, yes in said.items() if yes] == ["1", "true", "TRUE", "yes", "on"]


def test_the_notice_of_a_later_version_reads_ci_as_every_command_does(monkeypatch):
    """It has the words itself, since importing ``chartbook.config`` takes long."""
    from chartbook import _newer

    monkeypatch.setattr(_newer, "at_a_terminal", lambda: True)
    for word in ("", " ", "0", "False", "no", "off", "1", "true", "on", "woodpecker"):
        monkeypatch.setenv("CI", word)
        assert _newer._nobody_to_tell([], {"CI": word}) == config.in_ci(), word


def test_the_rule_for_variables_finds_a_wrong_one():
    def read(source):
        return [(name, method) for _, name, method in _variables_read(ast.parse(source))]

    assert read('os.environ.get("CI")') == [("CI", "")]
    assert read('os.environ.get(config.STORE_ENV_VAR, "").strip()') == [("CHARTBOOK_STORE", "strip")]
    assert read("os.environ.get(source_env_var(name))") == [("*", "")]
    assert read('"CI" in os.environ') == [("CI", "")] and read('os.environ["CI"].strip()') == [("CI", "strip")]
    assert not read('os.environ["CI"] = "1"')


#: Who a path of an example may be of
NOBODY = {"you", "me", "x", "ana", "sam", "maya", "jdoe", "Jane", "data"}
_HOME_OF = re.compile(r"(?<![\w.}])(?:/Users/|/home/|[A-Za-z]:[\\/]+Users[\\/]+)(\w[\w.-]*)")
_NO_TEXT = {".png", ".svg", ".ico", ".pdf", ".parquet", ".pyc", ".woff", ".woff2", ".map", ".js", ".css", ".gz"}


def _paths_of_a_person(text: str) -> list:
    return [found[0] for found in _HOME_OF.finditer(text) if found[1] not in NOBODY]


def test_nothing_that_is_shipped_names_a_folder_of_its_authors():
    """The template once shipped with a path of the computer it was written on, and a page of the docs showed another.

    An example's path is of nobody: ``/Users/you/…``, ``C:/Users/jdoe/…`` (:data:`NOBODY`).
    """
    wrong = [
        f"{path.relative_to(ROOT).as_posix()}:{number}: {', '.join(found)}"
        for folder in ("template", "src/chartbook", "docs_src", "llm") for path in sorted((ROOT / folder).rglob("*"))
        if path.is_file() and path.suffix not in _NO_TEXT and not {"node_modules", "web", "apidocs", "_build"} & set(path.relative_to(ROOT).parts)
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1)
        if (found := _paths_of_a_person(line))
    ]
    assert not wrong, "write a path of nobody's, as /Users/you/…:\n" + "\n".join(wrong)


def test_the_rule_for_paths_finds_one():
    assert _paths_of_a_person("--f=/Users/pat.lee/Library/k.json") == ["/Users/pat.lee"]
    assert _paths_of_a_person(r'"C:\\Users\\pat\\x"') and not _paths_of_a_person("/home/you/x and {here}/home/user/x")


def _written_beside(function):
    """Each variable of a function that is given a name that ends in ``.tmp``: its line, its name, and what it is given."""
    for node in ast.walk(function):
        if not isinstance(node, ast.Assign) or not isinstance(node.targets[0], ast.Name):
            continue
        for text in ast.walk(node.value):
            last = text.values[-1] if isinstance(text, ast.JoinedStr) and text.values else text
            if isinstance(last, ast.Constant) and isinstance(last.value, str) and last.value.endswith(".tmp"):
                yield node, node.targets[0].id
                break


def _left_behind_or_shared(function) -> list:
    """What is wrong with each file that a function writes beside another."""
    wrong = []
    for node, name in _written_beside(function):
        if "uuid4" not in ast.unparse(node.value):
            wrong.append((node, "another command may write the same one: put uuid.uuid4().hex in its name"))
        put_away = [
            said for tried in ast.walk(function) if isinstance(tried, ast.Try)
            for said in [*(line for handler in tried.handlers for line in handler.body), *tried.finalbody]
        ]
        if not any(isinstance(one, ast.Name) and one.id == name for said in put_away for one in ast.walk(said)):
            wrong.append((node, "a write that fails leaves it: remove it in an `except BaseException` or a `finally`"))
    return wrong


def test_a_file_written_beside_another_is_ones_own_and_does_not_stay():
    """Two commands at once wrote one temporary file, and three writes that failed left theirs (5 past bugs).

    ``chartbook.replacing.write_whole(path, content)`` does both.
    """
    wrong = [
        f"{_at(path, node)}\n    {why}" for path in SOURCE for function in ast.walk(_tree(path))
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)) for node, why in _left_behind_or_shared(function)
    ]
    assert not wrong, "write it with chartbook.replacing.write_whole, or:\n" + "\n".join(dict.fromkeys(wrong))


def test_the_rule_for_a_file_beside_another_finds_a_wrong_one():
    def wrong(source):
        return len(_left_behind_or_shared(ast.parse(source).body[0]))

    assert wrong('def w(path):\n    new = path.with_name(f"{path.name}.tmp")\n    new.write_text("x")\n    new.replace(path)') == 2
    assert wrong('def w(path):\n    new = path.with_name(f"{uuid.uuid4().hex}.tmp")\n    try:\n        new.replace(path)\n    finally:\n        new.unlink()') == 0


def _exact(text: str) -> list:
    """Each requirement of *text* that names one version alone."""
    return re.findall(r"(?m)^[^#\n]*?\b([\w.-]+(?:\[[\w,.-]+\])?\s*===?\s*\d[\w.]*)", text)


@pytest.mark.parametrize("name", ["pyproject.toml", "requirements.txt"])
def test_a_new_project_names_no_exact_version(name):
    """One exact version had no wheel for a new Python, and one held NumPy at a version another package refused (2 past bugs).

    uv and pip then stop, or build for minutes, in a project a person has just made. A lockfile is where one version is named.
    (``pixi.toml`` and ``environment.yml`` name exact ones, for which the template refuses a Python that they do not have.)
    """
    wrong = _exact((ROOT / "template" / "{{cookiecutter.project_slug}}" / name).read_text(encoding="utf-8"))
    assert not wrong, f"template/…/{name}: write the oldest version that will do, with >=: {', '.join(wrong)}"


def test_the_rule_for_exact_versions_finds_one():
    assert _exact('    "pandas==2.2.3",\nwrds == 3.1.6\n"polars>=1.33",\n# numpy==1\n{% if a == "b" %}\n') == ["pandas==2.2.3", "wrds == 3.1.6"]


#: Where a test keeps what a command printed
_PRINTED = {"output", "stdout", "stderr", "said", "out", "err"}


def _expects_a_slash_of_a_persons_folder(tree) -> list:
    """The comparisons of what was printed with a path from ``~`` written with ``/``: on Windows it is printed with ``\\``."""
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        sides = [node.left, *node.comparators]
        names = {getattr(one, "attr", getattr(one, "id", None)) for side in sides for one in ast.walk(side)}
        # In what is worked out on this computer (`Path("~/x")`) the path has the computer's own separator
        worked_out = {id(inner) for side in sides for call in ast.walk(side) if isinstance(call, ast.Call) for inner in ast.walk(call)}
        texts = [one for side in sides for one in ast.walk(side) if isinstance(one, ast.Constant) and isinstance(one.value, str)]
        if names & _PRINTED and any("~/" in one.value and id(one) not in worked_out for one in texts):
            found.append(node)
    return found


def test_a_test_expects_a_persons_path_as_the_computer_writes_it():
    """Seen only on Windows, half an hour after the push, time and again: ``"~/.chartbook/store" in result.output``."""
    wrong = [f"{path.name}:{node.lineno}" for path in sorted((ROOT / "tests").glob("*.py")) for node in _expects_a_slash_of_a_persons_folder(_tree(path))]
    assert not wrong, f"Write it as f\"{{Path('~/.chartbook/store')}}\", which has the separator of the computer: {wrong}"


def test_the_rule_for_a_persons_path_finds_a_wrong_one():
    assert _expects_a_slash_of_a_persons_folder(ast.parse('assert "Your store: ~/x" in result.output'))
    assert not _expects_a_slash_of_a_persons_folder(ast.parse("assert f\"Your store: {Path('~/x')}\" in result.output"))


#: What gives a path from a folder: a ``Path``, whose text has ``\\`` on Windows
_GIVES_A_RELATIVE_PATH = {"display_path", "relative_to", "relpath"}


def _written_as_the_system_does(tree) -> list:
    """The paths from a folder that are put into a text as they are: ``f"{file.relative_to(folder)}: ..."``, or by a name that was given one in the same function."""
    def gives(node) -> bool:
        if isinstance(node, ast.IfExp):
            return gives(node.body) or gives(node.orelse)
        name = getattr(getattr(node, "func", None), "attr", getattr(getattr(node, "func", None), "id", ""))
        if not isinstance(node, ast.Call) or ast.unparse(node.func).startswith("posixpath."):
            return False
        return name in _GIVES_A_RELATIVE_PATH or (name in ("Path", "str") and any(map(gives, node.args)))

    found = []
    for _, nodes in _own_nodes(tree):
        given = {
            target.id for node in nodes if isinstance(node, ast.Assign) and gives(node.value) for target in node.targets if isinstance(target, ast.Name)
        }
        found += [
            node.value for node in nodes if isinstance(node, ast.FormattedValue) and node.conversion == -1
            and (gives(node.value) or (isinstance(node.value, ast.Name) and node.value.id in given))
        ]
        found += [  # and what goes into a list of files, which is joined: str(display_path(problem.file, folder))
            node for node in nodes if isinstance(node, ast.Call) and ast.unparse(node.func) == "str" and node.args
            and isinstance(node.args[0], ast.Call) and "display_path" in ast.unparse(node.args[0].func)
        ]
    return found


def test_a_file_of_a_project_is_named_in_one_way():
    """On Windows one answer said ``notes\\outlook.md: ...`` and then ``1 problem in notes/outlook.md`` (3 bugs), which CI's Windows alone showed.

    ``check.shown_file(file, folder)`` names one as every command does, and ``.as_posix()`` writes any other.
    """
    wrong = [_at(path, node) for path in SOURCE for node in _written_as_the_system_does(_tree(path))]
    assert not wrong, "Name a file in a message by check.shown_file(file, folder), or write .as_posix():\n" + "\n".join(wrong)


def test_the_rule_for_a_files_name_finds_a_wrong_one():
    def found(source: str) -> list:
        return [ast.unparse(node) for node in _written_as_the_system_does(ast.parse(source))]

    assert found('f"{display_path(problem.file, here)}: wrong"') == ["display_path(problem.file, here)"]
    assert found("shown = display_path(self.file, relative_to)\nreturned = f'{shown}: [{table}]'") == ["shown"]
    assert found('f"{file.relative_to(top) if file.is_relative_to(top) else file} is a pointer"')
    assert found("pages = [str(display_path(problem.file, folder)) for problem in wrong]") == ["str(display_path(problem.file, folder))"]
    assert not found('f"{shown_file(file, here)} and {file.relative_to(top).as_posix()} and {_quoted(display_path(folder))}"')


#: Pairs of lists or maps that are alike today and answer two questions, each with why
_ALIKE_AND_APART = {
    ("config.py _TRUE_OR_FALSE", "formats.py _BOOLEANS"): "a variable of the environment typed by hand; a cell of a CSV",
    ("search.py _KIND_ALIASES", "writers/sphinx.py _REACT_SEGMENT"): "a word typed to search; a folder in the address of a page",
}


def _lists_of_a_module(tree) -> dict:
    """The items of each list or map of five or more that a module writes out at its top, with the value of each where it is a map."""
    found = {}
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
            continue
        value, name = node.value, ast.unparse(node.targets[0] if isinstance(node, ast.Assign) else node.target)
        if isinstance(value, ast.Call) and ast.unparse(value.func) in ("frozenset", "set", "tuple", "list", "dict") and len(value.args) == 1:
            value = value.args[0]
        if isinstance(value, ast.Dict):
            items = {(ast.unparse(k), ast.unparse(v)) for k, v in zip(value.keys, value.values) if isinstance(k, ast.Constant)}
        elif isinstance(value, (ast.Tuple, ast.List, ast.Set)) and all(isinstance(item, ast.Constant) for item in value.elts):
            items = {ast.unparse(item) for item in value.elts}
        else:
            continue
        if len(items) >= 5:
            found[name] = items
    return found


def _written_twice(modules: dict) -> list:
    """The pairs of lists with the same items in any order, and of maps that say the same of five things or more: one is a copy, which goes out of date."""
    lists = [(f"{module} {name}", items) for module, tree in modules.items() for name, items in _lists_of_a_module(tree).items()]
    return [
        (one, other) for place, (one, items) in enumerate(lists) for other, others in lists[place + 1:]
        if items == others or len({item for item in items & others if isinstance(item, tuple)}) >= 5
    ]


def test_a_list_is_written_once():
    """The map of missing files was written twice, and the shorter one named `table_docs.u` for `tables.u.docs_path`."""
    found = _written_twice({path.relative_to(ROOT / "src" / "chartbook").as_posix(): _tree(path) for path in SOURCE})
    assert set(found) - set(_ALIKE_AND_APART) == set()
    assert set(_ALIKE_AND_APART) - set(found) == set(), "no longer alike: take it out of the list"


def test_the_rule_for_a_list_written_twice_finds_one():
    kinds = '("chart", "table", "note", "model", "file")'
    whole = '{"a": 1, "b": 2, "c": 3, "d": 4, "e": 5, "f": 6}'
    short = '{"a": 1, "b": 2, "c": 3, "d": 4, "e": 5}'
    other = '{"a": 9, "b": 8, "c": 7, "d": 6, "e": 5}'
    modules = {"m.py": ast.parse(f"A = {kinds}\nB = {whole}"), "n.py": ast.parse(f"C = frozenset({kinds})\nD: dict = {short}\nE = {other}\nF = B")}
    assert _written_twice(modules) == [("m.py A", "n.py C"), ("m.py B", "n.py D")]


@pytest.mark.parametrize("reason, should_have", [
    ("Skipped: could not import 'moto': No module named 'moto'", True),
    ("Skipped: MkDocs is not installed", True),
    ("Skipped: git not installed", True),
    ("Skipped: pdflatex is not installed", False),
    ("Skipped: Playwright is not installed: uv run --with playwright pytest", False),
    ("Skipped: this disk tells letter cases apart", False),
])
def test_a_test_ci_skips_for_a_library_it_should_have_fails(reason, should_have):
    from tests.conftest import skipped_for_what_ci_should_have

    assert skipped_for_what_ci_should_have(reason) is should_have


def test_no_line_of_the_source_is_broken_by_a_character_nobody_sees():
    """``export_tex.py`` had U+2028 itself in a string: every line after it was numbered wrong by an editor, and Sphinx left the file's page out of the API reference."""
    files = [*SOURCE, *Path(__file__).parent.rglob("*.py")]
    seen = [
        f"{path.name}:{number}: {character!r}" for path in files
        for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1)
        for character in "\v\f\x1c\x1d\x1e\x85\u2028\u2029" if character in line
    ]
    assert files and not seen, "write it as an escape (\\u2028): " + ", ".join(seen)
