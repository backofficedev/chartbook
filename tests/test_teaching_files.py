"""The files that teach an assistant ChartBook name every command, and stay in step.

Three sets of files say what ChartBook can do to a language model: the
Claude Code skill (``src/chartbook/skills/``, installed by ``chartbook
install claude-skill``), and the llms files (``llm/llms.txt`` and
``llm/llms-full.txt``, copied into the published site; ``llms.txt`` at the
repository's root is a copy of the first). They are written by hand, and
this release's ``keep = true`` and ``chartbook restore`` reached neither
until these tests: a command added to the CLI without a line in each fails here.
"""

import importlib.util
import re
from pathlib import Path

import click
import pytest

from chartbook import formats, manifest, multi_store
from chartbook.cli import main
from chartbook.refs import KIND_TABLES

ROOT = Path(__file__).parent.parent
SKILL = [ROOT / "src" / "chartbook" / "skills" / name for name in ("SKILL.md", "catalog_system.md", "manifest_files.md")]
LLMS = [ROOT / "llm" / "llms.txt", ROOT / "llm" / "llms-full.txt"]


def _commands(group, path=()):
    """Every command and subcommand a user can run, as its words after ``chartbook``; hidden ones left out."""
    for name, command in sorted(group.commands.items()):
        if command.hidden:
            continue
        words = (*path, name)
        yield words
        if isinstance(command, click.Group):
            yield from _commands(command, words)


COMMANDS = list(_commands(main))


def _names(text: str, words: tuple) -> bool:
    return re.search(rf"(?<![\w-])chartbook {re.escape(' '.join(words))}(?![\w-])", text) is not None


@pytest.mark.parametrize("words", COMMANDS, ids=["-".join(w) for w in COMMANDS])
def test_the_skill_names_every_command(words):
    text = "\n".join(path.read_text(encoding="utf-8") for path in SKILL)
    assert _names(text, words), f"`chartbook {' '.join(words)}` is in the CLI and in none of src/chartbook/skills/*.md"


@pytest.mark.parametrize("words", COMMANDS, ids=["-".join(w) for w in COMMANDS])
def test_the_llms_files_name_every_command(words):
    text = "\n".join(path.read_text(encoding="utf-8") for path in LLMS)
    assert _names(text, words), f"`chartbook {' '.join(words)}` is in the CLI and in neither llm/llms.txt nor llm/llms-full.txt"


# ---------------------------------------------------------------------------
# Every option, key, page and command that a reader may look for
# ---------------------------------------------------------------------------

FULL = ROOT / "llm" / "llms-full.txt"
CONFIGURATION = ROOT / "docs_src" / "reference" / "configuration.md"

#: Options that llms-full.txt says once, for every command that takes them
SAID_ONCE = {
    "--help": "every command takes it",
    "--json": "every command that prints facts takes it, and it means the same on each",
}


def _options(group, path=()):
    """Every option a user sees, as (the command's words, how it may be written)."""
    if not path or not isinstance(group, click.Group) or group.invoke_without_command:
        for option in group.params:
            if isinstance(option, click.Option) and not option.hidden:
                for names in (option.opts, option.secondary_opts):
                    if names and not set(names) & set(SAID_ONCE):
                        yield path, tuple(names)
    if isinstance(group, click.Group):
        for name, command in sorted(group.commands.items()):
            if not command.hidden:
                yield from _options(command, (*path, name))


def _untaught_options(group, text: str) -> list:
    """The options of *group* that no line of *text* names beside their command."""
    lines = text.splitlines()

    def is_said(words, names):
        command = re.compile(rf"(?<![\w-])chartbook{''.join(' ' + re.escape(w) for w in words)}(?![\w-])(.*)")
        option = re.compile("|".join(rf"(?<![\w-]){re.escape(name)}(?![\w-])" for name in names if name.startswith("--")))
        return any(option.search(found.group(1)) for line in lines for found in [command.search(line)] if found)

    return [f"chartbook {' '.join((*words, max(names, key=len)))}" for words, names in _options(group) if not is_said(words, names)]


def test_llms_full_names_every_option_beside_its_command():
    """22 options were in no line of it, `catalog build --watch` and `store add --read-only` among them."""
    missing = _untaught_options(main, FULL.read_text(encoding="utf-8"))
    assert not missing, (
        "not in llm/llms-full.txt, on a line that begins with the command (see \"Options by command\" there):\n  " + "\n  ".join(missing)
    )


def test_an_option_that_is_added_or_a_line_that_is_taken_out_is_found():
    """The check above finds what it is for: tried on a small command and a small page."""

    @click.group()
    def tool():
        pass

    @tool.command()
    @click.option("-n", "--name")
    @click.option("--dry-run", is_flag=True)
    @click.option("--secret", hidden=True)
    @click.option("--json", is_flag=True)
    def make(name, dry_run, secret, json):
        pass

    assert _untaught_options(tool, "chartbook make [-n, --name NAME] [--dry-run]\n") == []
    assert _untaught_options(tool, "chartbook make [-n, --name NAME]\n") == ["chartbook make --dry-run"]
    assert _untaught_options(tool, "chartbook make [--name NAME] [--dry-run-all]\n") == ["chartbook make --dry-run"]
    # Named, but of another command
    assert _untaught_options(tool, "chartbook make-all [--name NAME] [--dry-run]\n") == ["chartbook make --name", "chartbook make --dry-run"]


#: Fields the manifest knows by name and reads nothing from: no page has to teach them
NOT_FOR_AN_ENTRY = {
    "tier": "worked out by ChartBook, for a table's record in the index",
    "as_of": "a field of the lockfile and the index; in an entry it would only be shown",
    "end_date": "a field of someone's own, shown on the page and not read",
    "order_by": "a field of someone's own, shown on the page and not read",
    "table_path": "refused since 0.7.0 with what to write",
    "trained_on": "refused since 0.7.0 with what to write",
    "derived_from": "refused since 0.7.0 with what to write",
    "dataframe": "of a chart: refused since 0.7.0 with what to write",
    "values": "of a claim: refused since 0.7.0 with what to write",
}

KEYS = {
    "a table at the top": manifest._TOP_TABLES,
    "[project]": tuple(manifest.PROJECT_DEFAULTS),
    "an asset": tuple(key for key in manifest._ASSET_KEYS if key not in NOT_FOR_AN_ENTRY),
    "read_options": tuple(formats._OPTIONS),
    "[dependencies]": manifest.DEPENDENCY_KEYS,
    "[sources.x]": manifest.SOURCE_KEYS,
    "[policy]": manifest.POLICY_KEYS,
    "[[policy.reviews]]": manifest.POLICY_REVIEW_KEYS,
    "[stores.x] of a catalog.toml": multi_store.STORE_KEYS,
    '[pipelines."ID"] of a catalog.toml': manifest.CATALOG_NOTE_KEYS,
}


def _code_of(text: str) -> str:
    """What a page writes as code: its blocks, then its spans, so that a word of a sentence is not taken for a key."""
    blocks = re.findall(r"^(`{3,})[^\n]*\n(.*?)^\1", text, re.M | re.S)
    rest = re.sub(r"^(`{3,})[^\n]*\n.*?^\1", "", text, flags=re.M | re.S)
    return "\n".join([body for _, body in blocks] + re.findall(r"`([^`\n]+)`", rest))


def _untaught_keys(keys, text: str) -> list:
    code = _code_of(text)
    return [key for key in keys if not re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", code)]


@pytest.mark.parametrize("page", [CONFIGURATION, FULL], ids=lambda page: page.name)
@pytest.mark.parametrize("where", KEYS)
def test_every_key_that_is_read_is_taught(where, page):
    missing = _untaught_keys(KEYS[where], page.read_text(encoding="utf-8"))
    assert not missing, f"{where} may have {', '.join(missing)}, and {page.relative_to(ROOT).as_posix()} does not say so"


def test_a_key_no_page_writes_as_code_is_found():
    assert _untaught_keys(("path", "keep"), "To keep it, write `path`.\n") == ["keep"]
    assert _untaught_keys(("path", "keep"), "```toml\npath = 'x'\nkeep = true\n```\n") == []


def test_the_exceptions_are_still_known_names():
    assert set(NOT_FOR_AN_ENTRY) <= set(manifest._ASSET_KEYS)


def _pages_a_reader_is_sent_to() -> list:
    """The pages in the site's own list: the toctrees of docs_src/index.md."""
    text = (ROOT / "docs_src" / "index.md").read_text(encoding="utf-8")
    trees = re.findall(r"^```\{toctree\}\n(.*?)^```", text, re.M | re.S)
    return [line.strip() for tree in trees for line in tree.splitlines() if line.strip() and not line.startswith(":")]


PAGES = _pages_a_reader_is_sent_to()


def test_the_sites_page_list_is_read():
    assert {"getting-started", "guide/agents", "reference/configuration"} <= set(PAGES)


@pytest.mark.parametrize("page", PAGES)
def test_llms_txt_links_every_page_of_the_site(page):
    text = (ROOT / "llm" / "llms.txt").read_text(encoding="utf-8")
    assert f"](docs_src/{page}.md)" in text, f"docs_src/{page}.md is in the site's list of pages and not in llm/llms.txt"


def test_a_page_that_moved_still_answers_at_its_old_address():
    """A released ChartBook prints the address of an upgrade page, and the README on PyPI links one: both are read for years."""
    conf = (ROOT / "docs_src" / "conf.py").read_text(encoding="utf-8")
    moved = dict(re.findall(r'^    "([^"]+)": "([^"]+\.html[^"]*)",$', conf[conf.index("\nredirects = {"):], re.M))
    assert {f"upgrading-to-{version}" for version in ("0.7.0", "0.8.0", "0.9.0")} <= set(moved)
    for old, new in moved.items():
        assert not (ROOT / "docs_src" / f"{old}.md").exists(), f"{old}.md is a page, and conf.py sends its readers elsewhere"
        page = (ROOT / "docs_src" / old).parent / new.partition("#")[0]
        assert page.with_suffix(".md").resolve().is_file(), f"{old} is sent to {new}, which is no page"


#: Commands that change nothing, so that a guide may leave them to the command reference
ONLY_READS = {
    ("audit",), ("claims", "audit"), ("claims", "get"), ("claims", "show"), ("data", "get-docs"), ("data", "get-docs-path"),
    ("data", "get-path"), ("get-docs",), ("index", "diff"), ("lineage",), ("ls",), ("review", "ls"), *(("ls", table) for table in KIND_TABLES.values()),
    ("ls", "pipelines"), ("ls", "stores"), ("ls", "versions"), ("path",), ("search",),
    ("store", "info"), ("store", "ls"), ("store", "verify"), ("tables", "get"), ("tables", "show"),
}

TAUGHT_IN = [
    ROOT / "docs_src" / "getting-started.md",
    *sorted((ROOT / "docs_src" / "guide").glob("*.md")),
    *sorted((ROOT / "docs_src" / "reference").glob("*.md")),
]


def _runnable(group, path=()):
    """Every command that does something itself: a group that only holds others is left out."""
    if path and (not isinstance(group, click.Group) or group.invoke_without_command):
        yield path
    if isinstance(group, click.Group):
        for name, command in sorted(group.commands.items()):
            if not command.hidden:
                yield from _runnable(command, (*path, name))


CHANGES = [words for words in _runnable(main) if words not in ONLY_READS]


def _outside_tables(text: str) -> str:
    """A page without its tables: the lists of commands, whose one line is not yet telling anybody when to type it."""
    return "\n".join(line for line in text.splitlines() if not line.startswith("|"))


@pytest.mark.parametrize("words", CHANGES, ids=["-".join(w) for w in CHANGES])
def test_a_command_that_changes_something_is_in_a_guide(words):
    """`catalog disable`, `store remove` and others were in the generated reference alone."""
    assert any(_names(_outside_tables(page.read_text(encoding="utf-8")), words) for page in TAUGHT_IN), (
        f"`chartbook {' '.join(words)}` changes something, and no page of docs_src/guide or docs_src/reference says so in words of its "
        "own. If it changes nothing, add it to ONLY_READS."
    )


def test_what_only_reads_is_still_a_command():
    assert ONLY_READS <= set(_runnable(main))


def test_the_root_llms_file_is_the_one_in_llm():
    """The root copy is for an agent reading the repository, whose links (`docs_src/...`) are from the root."""
    assert (ROOT / "llms.txt").read_text(encoding="utf-8") == (ROOT / "llm" / "llms.txt").read_text(encoding="utf-8"), (
        "llms.txt differs from llm/llms.txt. Edit the one in llm/, then copy it to the root."
    )


def _dodo():
    spec = importlib.util.spec_from_file_location("chartbook_dodo", ROOT / "dodo.py")
    dodo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dodo)
    return dodo


@pytest.mark.parametrize("name", ["llms.txt", "llms-full.txt"])
def test_the_sites_llms_files_link_its_pages(tmp_path, name):
    """Found while checking the llms files: the site's copy linked `docs_src/...md`, which is not in the site."""
    out = tmp_path / name
    _dodo().copy_llms_file(ROOT / "llm" / name, out)()
    text = out.read_text(encoding="utf-8")
    assert "](docs_src/" not in text  # a link; a manifest example may still name a docs_src path
    for link in re.findall(r"\]\(([^)#:]+\.html)(?:#[^)]*)?\)", text):
        source = ROOT / "docs_src" / link.removesuffix(".html")
        assert Path(f"{source}.md").is_file() or Path(f"{source}.ipynb").is_file(), link


def test_a_link_to_a_section_keeps_its_anchor(tmp_path):
    source = tmp_path / "in.txt"
    source.write_text("[a](docs_src/guide/plotting.md#backends) [b](docs_src/guide/gallery.ipynb) [c](https://x.org/a.md)\n", encoding="utf-8", newline="\n")
    _dodo().copy_llms_file(source, tmp_path / "out.txt")()
    assert (tmp_path / "out.txt").read_text(encoding="utf-8") == "[a](guide/plotting.html#backends) [b](guide/gallery.html) [c](https://x.org/a.md)\n"


#: What an assistant has to be told of charts and papers, whichever file it reads
TOLD = {
    "a value is printed with every digit, and how it is rounded": r"every digit.*\\num\[round-mode=places",
    "a name with a space goes by a short one in a formula": r'name with a space.*y\.us = \{ column = "United States" \}',
}


@pytest.mark.parametrize("words", TOLD.values(), ids=TOLD)
def test_what_an_assistant_would_get_wrong_is_in_the_skill_and_in_both_llms_files(words):
    """A paper made with the skill read "US inflation 1.5040694469812044", and every check was content."""
    for path in (SKILL[0], *LLMS):
        assert re.search(words, path.read_text(encoding="utf-8")), path.name


def test_every_assistant_hears_of_a_chart_with_no_script():
    """AGENTS.md, all that Cursor and Codex read, said to declare a chart and to write a script for it, and nothing of `depends_on`."""
    for path in (SKILL[0], *LLMS, ROOT / "src" / "chartbook" / "agents_section.md"):
        text = path.read_text(encoding="utf-8")
        for said in (r'data = "dataframe/', r'y = \["dgs10", "dgs2"\]', r'y\.slope = "dgs10 - dgs2"', r'depends_on = \["dataframe/'):
            assert re.search(said, text), f"{path.name}: {said}"
