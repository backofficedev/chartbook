from __future__ import annotations

import codecs
import contextlib
import math
import sys
import warnings
from pathlib import Path
from typing import NamedTuple, NoReturn

import click

from chartbook import _say, jsonfile, looking
from chartbook.__about__ import __version__
from chartbook._say import count as _counted
from chartbook._say import near as _near
from chartbook._say import plain as _plain
from chartbook._say import printable as _printable
from chartbook._say import rows as _table
from chartbook._say import short as _short_hash
from chartbook._say import size as _format_bytes
from chartbook._say import when as _when


def _check_sphinx_installed():
    """Check if Sphinx dependencies are installed.

    :raises SystemExit: If Sphinx dependencies are not installed.
    """
    from chartbook._installs import install_line
    from chartbook.writers import sphinx as sphinx_writer

    if not sphinx_writer.is_installed():
        _say.error("Sphinx dependencies are not installed.")
        click.echo("", err=True)
        click.echo(
            'The Sphinx site writer ([site] writer = "sphinx") is an optional extra. Install it with:',
            err=True,
        )
        click.echo(f"    {install_line(sphinx_writer.EXTRA)}", err=True)
        raise SystemExit(1)


def _check_sphinx_if_needed() -> None:
    """Check for Sphinx dependencies only when the effective site writer is ``sphinx``."""
    from chartbook.config import get_site_look

    try:
        writer = get_site_look()["writer"]
    except ValueError:
        return  # generate_docs reports the faulty [site] setting cleanly
    if writer == "sphinx":
        _check_sphinx_installed()


class _Path(click.Path):
    """The path of a file or folder, with ``~`` read as the home folder.

    The shell reads it on macOS and Linux, but not in quotes or in ``--to=~/x``, and cmd.exe never does: a folder
    named ``~`` was made in the project, which nobody should have to delete by hand. Every option and argument
    that takes a path is of this type (``./~`` is still a folder of that name).

    A path that is empty is refused. It is what ``"$OUT"`` gives where the variable is not set, and it read as the
    folder the command was typed in: ``chartbook export tex ""`` tried to write over the project's folder, and
    ``--project-dir ""`` ran in whatever folder that was.
    """

    def convert(self, value, param, ctx):
        if isinstance(value, str) and not value.strip():
            self.fail("it is empty, and a path belongs here. Is a variable not set?", param, ctx)
        if isinstance(value, str) and value.startswith("~"):
            import os

            value = os.path.expanduser(value)
        return super().convert(value, param, ctx)


class _Group(click.Group):
    """A group that tells a user who types a command's old name what it is called now.

    ``renamed`` maps a first word that used to be a command of the group
    to the words that stand in its place; ``arguments_go_to`` names the
    subcommand that takes what the group itself took while it was a
    command, so that ``chartbook docs ./site -f`` is told to say
    ``chartbook docs build ./site -f``. Either is one usage error with
    the line to type; nothing is run under the old name.
    """

    renamed: dict = {}
    arguments_go_to: str = ""

    def add_command(self, cmd, name=None):
        """Every command gets `--json` here, and so does a group that does something when it is typed alone: none is without it."""
        if not isinstance(cmd, click.Group) or cmd.invoke_without_command:
            cmd.params.append(click.Option(["--json"], is_flag=True, expose_value=False, help=JSON_HELP))
        super().add_command(cmd, name)

    def parse_args(self, ctx, args):
        if ctx.resilient_parsing:
            return super().parse_args(ctx, args)  # shell completion asking: nothing to say
        if _answer and not self.invoke_without_command:
            args = _json_goes_after_the_command(ctx, args)
        first = args[0] if args else None
        if first is not None and first not in self.commands and first != "--help":
            # The words as a person types them, whatever the program was invoked
            # as (`chartbook`, `main` under a test, `python -m chartbook.cli`)
            root = ctx.find_root().info_name or ""
            tail = ctx.command_path[len(root):] if ctx.command_path.startswith(root) else ""
            path = ("chartbook" + tail).strip()
            if first in self.renamed:
                old, new, rest = f"{path} {first}", f"{path} {self.renamed[first]}", args[1:]
            elif self.arguments_go_to and _reads_as_an_argument(first):
                # An option or a path, as the command took them; a word that is
                # neither may be a misspelt subcommand, which click says
                old, new, rest = path, f"{path} {self.arguments_go_to}", args
            else:
                return super().parse_args(ctx, args)
            raise click.UsageError(f"`{old}` is `{new}` now. Try: {' '.join([new, *rest])}", ctx)
        return super().parse_args(ctx, args)

    def resolve_command(self, ctx, args):
        """The command that follows, where `--json` was not typed before it: `chartbook ls --json charts` is told its order, as every other is."""
        found = super().resolve_command(ctx, args)
        if ctx.get_parameter_source("json") is click.core.ParameterSource.COMMANDLINE:
            _json_goes_after_the_command(ctx, ["--json", *args])
        return found


#: A group made with no class of its own is one too, so that its commands get `--json`
_Group.group_class = _Group

#: What `--help` says of `--json`, for every command
JSON_HELP = "Print the answer as JSON, for a script or an agent"

#: Where `--json` was typed: what the command gives its answer to (:class:`chartbook._answers.Answer`), by
#: `_answer.give(path=...)`, with the keys that chartbook._answer_shapes has for it. None otherwise
_answer = None


def _json_goes_after_the_command(ctx, args: list) -> list:
    """What was typed after a group that does nothing alone, without `--json`: beside --help or --version it is taken, and before a command it is refused."""
    first = next((at for at, word in enumerate(args) if not word.startswith("-")), len(args))
    if "--json" not in args[:first]:
        return args
    if {"--help", "--version"} & set(args[:first]):
        return [word for word in args[:first] if word != "--json"] + args[first:]
    after = " ".join(word for word in args[first:] if word != "--json") or "COMMAND"
    raise click.UsageError(f"`--json` goes after the command. Try: {ctx.command_path} {after} --json", ctx)


def _reads_as_an_argument(word: str) -> bool:
    """Whether a first word is an option or a path, rather than a possible subcommand."""
    import os

    return word.startswith(("-", ".")) or "/" in word or os.sep in word or os.path.exists(word)


#: What everyone learns (``docs_src/design/one-command.md``): the words to type, and what each is
#: for, in the order a person meets them. `chartbook --help` shows these first; the Quickstart,
#: the README and the skill teach them first; a test holds each to a command there is.
TO_KNOW = (
    ("chartbook init", "Start a project from the template"),
    ("chartbook run", "Build pipeline, lock inputs & outputs"),
    ("chartbook lock inputs", "Lock the snapshots this project reads"),
    ("chartbook lock outputs", "Update locked output data hashes"),
    ("chartbook snapshot", "Make this build what other pipelines read"),
    ("chartbook catalog open", "Browse every snapshot in your stores"),
    ("chartbook install agents", "Teach your coding agent ChartBook"),
)


class _Refused(click.ClickException):
    """An error that a command raised for click to say: said as every other is (:func:`chartbook._say.error`)."""

    @classmethod
    def of(cls, error: click.ClickException) -> "_Refused":
        refused = cls(_say.in_parts(error.format_message()))
        refused.exit_code = error.exit_code
        return refused

    def show(self, file=None) -> None:
        _say.error(self.message)


class _Main(_Group):
    renamed = {"browse": "docs open"}

    def main(self, args=None, prog_name=None, complete_var=None, standalone_mode=True, **extra):
        """Run what was typed; with `--json`, for the one JSON document it prints (:func:`chartbook._answers.run`)."""
        typed = list(sys.argv[1:] if args is None else args)
        if "--json" not in typed:
            return super().main(args, prog_name, complete_var, standalone_mode, **extra)
        from chartbook import _answers

        if not _answers.asked(typed):
            return super().main(args, prog_name, complete_var, standalone_mode, **extra)

        def begin(answer):
            global _answer
            _answer = answer

        run = super().main
        code = _answers.run(
            self, lambda: run(args, prog_name, complete_var, standalone_mode=False, **extra), typed, begin, own_process=args is None,
        )
        if standalone_mode:
            sys.exit(code)
        return code

    def make_context(self, info_name, args, parent=None, **extra):
        """A command's context; `NO_COLOR` set to anything (https://no-color.org), or a terminal that is `dumb`, prints no colour either, usage errors included."""
        import os

        if parent is None and "color" not in extra and (os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb"):
            extra["color"] = False
        return super().make_context(info_name, args, parent=parent, **extra)

    def invoke(self, ctx):
        """Run the command; a store that cannot be read, or that this version does not open, is said in one line, by whichever command meets it."""
        from chartbook.store import StoreError

        try:
            return super().invoke(ctx)
        except StoreError as error:
            _say.error(_said(error))
            raise SystemExit(1)
        except click.UsageError:
            raise  # which click says with how to ask for help
        except click.ClickException as error:
            raise _Refused.of(error) from None
        except RuntimeError as error:  # what Path.resolve raises before Python 3.13, where later ones leave it to whoever opens the file
            if not str(error).startswith("Symlink loop from "):
                raise
            raise _Refused(f"{str(error)[len('Symlink loop from '):].strip(chr(39))} is a link that leads back to itself. Delete it.") from None

    def format_commands(self, ctx, formatter):
        """The commands everyone learns, as they are typed, and then the rest by name.

        A command that is all there under its own name above (`init`,
        `run`, `snapshot`) is not listed again; one that has more to it
        than the form above (`pin`, `catalog`, `install`) is.
        """
        with formatter.section("Start with these"):
            formatter.write_dl(list(TO_KNOW))
        said_whole = {words.split()[1] for words, _ in TO_KNOW if len(words.split()) == 2}
        more = [
            (name, command) for name in self.list_commands(ctx)
            if (command := self.get_command(ctx, name)) is not None and not command.hidden and name not in said_whole
        ]
        if more:
            # Each in one line, cut to what is left beside the longest name, as click lists commands
            limit = formatter.width - 6 - max(len(name) for name, _ in more)
            with formatter.section("More"):
                formatter.write_dl([(name, command.get_short_help_str(limit)) for name, command in more])

    def parse_args(self, ctx, args):
        if args and args[0] == "build" and not ctx.resilient_parsing:
            raise click.UsageError("`chartbook build` is gone. `chartbook run` runs the project's build script; `chartbook docs build` renders its site.", ctx)
        if args and args[0] == "pin" and not ctx.resilient_parsing:
            from chartbook import missing

            rest = args[1:]
            frozen_hint = ""
            if any(word in ("--help", "-h") for word in rest):
                tried = ["chartbook", "lock", "--help"]
            elif "--check" in rest or "--frozen" in rest:
                kept: list[str] = []
                idx = 0
                while idx < len(rest):
                    tok = rest[idx]
                    if tok == "--project-dir" and idx + 1 < len(rest):
                        kept.extend([tok, rest[idx + 1]])
                        idx += 2
                        continue
                    if tok.startswith("--project-dir="):
                        kept.append(tok)
                    idx += 1
                tried = ["chartbook", "lock", "--check", *kept]
                if "--frozen" in rest:
                    frozen_hint = " (or `chartbook run --frozen` to build without changing chartbook.lock)"
            elif "--update" in rest:
                cleaned = [w for w in rest if w != "--update"]
                tried = ["chartbook", "lock", "inputs", "--update", *cleaned]
            else:
                tried = ["chartbook", "lock", "inputs", *rest]
            raise click.UsageError(
                "`chartbook pin` is now `chartbook lock`. Use `chartbook lock inputs` for upstream dependencies, "
                "`chartbook lock outputs` for this pipeline's own dataframes, or `chartbook lock --check` to verify "
                f"both. Try: {missing.typed(tried)}{frozen_hint}",
                ctx,
            )
        if args and args[0] == "update" and not ctx.resilient_parsing:
            from chartbook import missing

            # Its help was asked for: that of the command it became, and not a command that moves every pin
            asked_for_help = any(word in ("--help", "-h") for word in args[1:])
            tried = ["chartbook", "lock", "inputs", "--help"] if asked_for_help else ["chartbook", "lock", "inputs", "--update", *args[1:]]
            raise click.UsageError(
                "`chartbook update` is gone: `chartbook lock inputs --update`. It moves upstream dependency locks "
                f"to the newest snapshot, all of them or those named. Try: {missing.typed(tried)}",
                ctx,
            )
        if args and args[0] == "check" and not ctx.resilient_parsing:
            raise click.UsageError(
                "`chartbook check` is gone: `chartbook run --check`. It checks a pipeline without building it, with the "
                "same --within and --policy; an output that is not built is listed and is no problem, so --skip-outputs "
                "is gone too. `chartbook run` checks what it builds.",
                ctx,
            )
        return super().parse_args(ctx, args)


class _Docs(_Group):
    arguments_go_to = "build"
    renamed = {"generate": "build"}


class _Catalog(_Group):
    renamed = {"generate": "build", "browse": "open"}

    def parse_args(self, ctx, args):
        if args and args[0] == "add" and not ctx.resilient_parsing:
            raise click.UsageError(
                "`chartbook catalog add` is gone. Run `chartbook snapshot` in the pipeline's "
                "folder to add its snapshot to the catalog. To connect an existing store, "
                "use `chartbook store add NAME URL`.", ctx
            )
        return super().parse_args(ctx, args)


class _Install(_Group):
    renamed = {"skill": "claude-skill"}


class _Ls(_Group):
    """`chartbook ls` and each of its listings: a store that is not read is said plainly, with exit 1, by whichever of them meets it."""

    def invoke(self, ctx):
        from chartbook.store import StoreError

        try:
            return super().invoke(ctx)
        except (StoreError, ValueError, OSError) as error:  # a store this version does not read, or one with two layouts in it
            _say.error(_said(error))
            raise SystemExit(1)


@click.group(cls=_Main)
@click.version_option(version=__version__)
@click.pass_context
def main(ctx):
    """ChartBook builds a pipeline, keeps what it built as a snapshot that other pipelines pin, and shows every snapshot in a catalog.

    Every command takes --help.
    """
    _utf8_output()
    # A warning from the settings or a manifest is one line for a person,
    # not Python's file, line and source line
    warnings.showwarning = _show_warning
    # A question about trust is asked once per command, never carried to the next one in this process
    _trust_answers.clear()
    from chartbook.multi_store import settings_warnings
    settings_warnings.clear()
    # `install` is what mends it. `run` says it for itself once it has read its options: `run --check`
    # says it as a warning of its own, whether or not at a terminal
    if not ctx.resilient_parsing and ctx.invoked_subcommand not in (None, "install", "run"):
        _say_if_the_skill_is_stale()
    if not ctx.resilient_parsing:
        _remove_old_views()


def _utf8_output(streams=None) -> None:
    """Write a pipe or a file in UTF-8, whatever the system's code page.

    On Windows, Python writes a console as UTF-16, but a pipe or a file in
    the ANSI code page (cp1252), which has no ``├──``, ``→`` or ``…``: a
    command that prints one, such as `chartbook lineage`, raised
    UnicodeEncodeError the moment its output was piped, which is how an
    agent always reads it. A console keeps its encoding, which is what it
    shows: one that is not UTF-8 (a terminal whose locale is Latin-1, say)
    shows `?` for a character it has no room for, where the command used
    to stop with UnicodeEncodeError.

    :param streams: The streams to set, by default stdout and stderr.
    """
    for stream in (sys.stdout, sys.stderr) if streams is None else streams:
        try:
            if stream is None or codecs.lookup(stream.encoding or "ascii").name == "utf-8":
                continue
            if stream.isatty():
                if stream.errors == "strict":  # stderr's own backslashreplace says more than `?`
                    stream.reconfigure(errors="replace")
                continue
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, LookupError, OSError, ValueError):
            continue  # not a text stream that can be set (a test's runner, a closed stream): left as it is


def _remove_old_views() -> None:
    """Remove what ChartBook 0.4 gathered into this machine's cache for reading, once; this version reads files where the store keeps them.

    0.4 laid an asset whose files sit in several snapshot folders out
    together under ``cache/views/<hash>/``, and nothing removed the folder.
    The cache is disposable by definition, so the folder goes the first time
    a command finds it, and one line on stderr says so. A read-only file in
    it (Windows) goes too. Each asset's folder goes on its own: one a 0.4
    process is reading as this runs (Windows refuses to remove an open
    file) stays, the rest go, and the next command tries it again. Once
    nothing is left, a marker says it was done, so that a 0.4 install beside
    this one, which gathers again, is not undone under its feet on every
    command.

    Where ``[cache] path`` in the settings has moved the cache, 0.4 may
    have gathered into ``~/.chartbook/cache`` before it did, and nothing
    reads there now: its ``views/`` goes too. A cache that
    ``CHARTBOOK_CACHE`` moves for one process (a test, CI) leaves the
    default one alone.
    """
    import os

    from chartbook.config import CACHE_ENV_VAR, get_cache_path, get_global_config_dir

    try:
        cache = get_cache_path()
    except (ValueError, OSError):
        return
    _remove_old_views_in(cache)
    if os.environ.get(CACHE_ENV_VAR, "").strip():
        return
    former = get_global_config_dir() / "cache"
    if os.path.normcase(os.path.abspath(former)) != os.path.normcase(os.path.abspath(cache)):
        _remove_old_views_in(former, former=True)


def _remove_old_views_in(cache, former: bool = False) -> None:
    """Remove what ChartBook 0.4 gathered under one cache folder, as :func:`_remove_old_views` says.

    :param former: The default cache, which the settings have moved away
        from: its ``views/`` goes only when it holds nothing but what 0.4
        gathered, as a bucket's does.
    """
    import os

    from chartbook.store import OLD_VIEWS_DIR, OLD_VIEWS_REMOVED, _remove_tree

    marker = cache / OLD_VIEWS_REMOVED
    try:
        if not cache.is_dir() or marker.is_file():
            return  # nothing of 0.4's here, or seen to once already: a 0.4 install beside this one keeps its own
    except OSError:
        return
    leftovers = [cache / OLD_VIEWS_DIR] if not former or _only_gathered(cache / OLD_VIEWS_DIR) else []
    for depth in ("*", "*/*", "*/*/*", "*/*/*/*"):
        # A bucket's cache, laid out as a folder store: its views/ beside pipelines/, and holding only
        # what 0.4 gathered, never a pipeline or an asset of that name, or a bucket's prefix
        leftovers.extend(
            folder for folder in cache.glob(f"s3/{depth}/{OLD_VIEWS_DIR}")
            if "pipelines" not in folder.relative_to(cache).parts and _only_gathered(folder)
        )
    stayed = False
    for folder in leftovers:
        if not folder.is_dir() or folder.is_symlink():
            continue
        in_use = 0
        try:
            views = sorted(folder.iterdir())
        except OSError:
            stayed = True
            continue
        for view in views:
            try:
                if view.is_dir() and not view.is_symlink():
                    _remove_tree(view, own=True)
                else:
                    os.remove(view)
            except OSError:
                in_use += 1
        try:
            folder.rmdir()
        except OSError:
            pass
        if not os.path.lexists(folder):
            click.echo(
                f"Removed {folder}: ChartBook 0.4 gathered copies of data there for reading, and this version "
                f"reads files where the store keeps them.",
                err=True,
            )
        else:
            stayed = True
            click.echo(
                f"Not all of {folder} could be removed: {in_use} of what ChartBook 0.4 gathered there for reading "
                f"is in use, most likely by a 0.4 process reading it now. The next command removes it once that has finished.",
                err=True,
            )
    if stayed:
        return  # no marker yet: what stayed goes on a later command
    try:
        marker.write_text("ChartBook 0.5 removed what 0.4 gathered under views/ here, once.\n", encoding="utf-8", newline="\n")
    except OSError:
        pass


def _only_gathered(folder) -> bool:
    """Whether a folder holds nothing but what 0.4 gathered: one folder per asset, named by its hash, or one being made."""
    import re

    try:
        return all(re.fullmatch(r"\.?[0-9a-f]{64}(\.[0-9a-f]{12}\.(tmp|old))?", entry.name) for entry in folder.iterdir())
    except OSError:
        return False


def _stderr_is_a_terminal() -> bool:
    import sys

    try:
        return sys.stderr is not None and sys.stderr.isatty()
    except (AttributeError, ValueError, OSError):  # closed, or not a file
        return False


#: chartbook.run.RUN_DIR_ENV_VAR (a test holds the two together)
_RUN_DIR_ENV_VAR = "CHARTBOOK_RUN_DIR"


def _say_if_the_skill_is_stale():
    """One line on stderr for each installed copy of the Claude Code skill written for another ChartBook.

    Only for a person at a terminal: a script, CI or a test reading the
    output never sees it. Reading two small files costs nothing, and nothing
    here stops a command (``chartbook.claude_skill``).
    """
    try:
        import os

        # Not inside a script `chartbook run` is running: its own run said it. The variable is
        # chartbook.run.RUN_DIR_ENV_VAR, named here so that every command does not import the runner
        if not _stderr_is_a_terminal() or os.environ.get(_RUN_DIR_ENV_VAR):
            return
        from chartbook import claude_skill

        for copy in claude_skill.stale():
            _say.note(claude_skill.notice(copy))
        from chartbook import agents

        # And what other agents read of ChartBook in this project
        old = agents.stale()
        if old is not None:
            _say.note(agents.notice(*old))
    except Exception:  # noqa: BLE001 - a note about the skill never stops a command
        pass


def _show_warning(message, category, filename, lineno, file=None, line=None):
    """What a warning of the library's is at the command line: a sentence, once (:func:`chartbook._say.warning`), for a fault of the settings that are read more than once."""
    _say.warning(str(message), getattr(message, "same", None))


def _say_site_look() -> None:
    """Say which look a build uses and where it was set: the layers decide it, and nothing else shows which did."""
    from chartbook.config import describe_site_look

    line = describe_site_look()
    if line:
        click.echo(_say.paths_near(line), err=True)


def _default_catalog_path():
    """The default catalog from the settings, or a clean error if the settings are faulty."""
    from chartbook.config import get_default_catalog_path

    try:
        return get_default_catalog_path()
    except ValueError as error:
        raise click.ClickException(str(error)) from None


def _site_options(command):
    """Give a command the arguments of rendering the site.

    `docs build` renders it, and `build` renders it after running the
    build script, so both take the same ones.
    """
    options = [
        click.argument("output_dir", type=_Path(), default="./docs", required=False),
        click.option("--project-dir", type=_Path(), help="Path to project directory"),
        click.option(
            "--docs-build-dir",
            type=_Path(),
            default="./_docs",
            help="Directory where documentation will be built",
        ),
        click.option(
            "--temp-docs-src-dir",
            type=_Path(),
            default="./_docs_src",
            help="Directory where documentation source files are temporarily stored in two stage procedure",
        ),
        click.option(
            "--keep-build-dirs",
            is_flag=True,
            default=False,
            help="Keep temporary build directory after generation",
        ),
        click.option(
            "--force-write",
            "-f",
            is_flag=True,
            default=False,
            help="Replace the site in the output directory without asking, where a build asks: when it is another "
            "project's, or an earlier version of ChartBook built it. A directory that holds anything but a ChartBook "
            "site is refused, with or without this",
        ),
        click.option(
            "--size-threshold",
            type=float,
            default=50,
            help="File size in MB above which a dataframe page does not read the file for its date range; the glimpse reads only the first rows at any size (default: 50)",
        ),
        click.option(
            "--strict/--no-strict",
            default=True,
            help="Fail on missing source files (default), except in a lone pipeline that has built nothing yet, "
            "which is rendered with a warning; typed explicitly, --strict fails on that too. In a catalog, "
            "--no-strict skips the pipelines that have missing files instead.",
        ),
        click.option(
            "--strip-mathjax2/--no-strip-mathjax2",
            default=True,
            help="Strip Plotly's MathJax 2 scripts from notebook outputs to prevent conflicts with Sphinx's MathJax 3 (default: enabled)",
        ),
        click.option(
            "--incremental",
            is_flag=True,
            default=False,
            help="Keep the build directory between builds and redo only what changed since the last incremental build",
        ),
        click.option(
            "--watch",
            is_flag=True,
            default=False,
            help="Render incrementally, then again whenever the project's files change, until Ctrl-C",
        ),
        click.option(
            "--watch-interval",
            type=click.FloatRange(min=0.1),
            default=None,
            metavar="SECONDS",
            help="How often --watch checks for changes (default: 1)",
        ),
    ]
    for option in reversed(options):
        command = option(command)
    return command


@main.group(cls=_Docs, short_help="Build and open the project's site")
def docs():
    """The documentation site: `build` renders it, `open` opens it.

    `chartbook docs build` renders the site from what the project has
    built and writes index.json beside it. `chartbook docs open` opens the
    rendered site in your browser. `chartbook run` runs the pipeline build script.
    The script can render the site as its final step.
    """


@docs.command("build", short_help="Build the project's site")
@_site_options
@click.option(
    "--all-versions",
    is_flag=True,
    default=False,
    help="In a catalog: render a site of its own for every snapshot, not only each pipeline's newest and those pinned or tagged",
)
def docs_generate(all_versions, **site):
    """Render the documentation site, in OUTPUT_DIR (./docs by default).

    This renders the site and writes index.json beside it. It does not
    run the build script: `chartbook run` does that. A lone pipeline that has built none of
    its data, charts, notebooks and models yet, as a new project has not,
    is rendered with a warning and each shown as not built; with --strict
    typed, and in a catalog, that is an error.

    By default every render starts from nothing. With --incremental the
    intermediate build directory (--docs-build-dir) is kept, pipelines whose
    files have not changed are not regenerated, and only pages that differ
    are rendered again. --watch does that in a loop: render, then again each
    time a file changes. Open the site with `chartbook docs open` and
    refresh.

    \b
    Examples:
        chartbook docs build -f
        chartbook docs build -f --incremental
        chartbook docs build -f --watch
    """
    _render_site(**site, all_versions=all_versions)


@docs.command("open", short_help="Open the project's site in your browser")
@click.argument("output_dir", type=_Path(), default="./docs", required=False)
@click.option("--project-dir", type=_Path(), help="Path to project directory")
def docs_open(output_dir, project_dir):
    """Open the generated site in your default browser.

    Looks for index.html in OUTPUT_DIR (./docs by default) and opens it
    with the system's default web browser, on macOS, Windows and Linux.

    \b
    Examples:
        chartbook docs open
        chartbook docs open ./my-docs
        chartbook docs open --project-dir /path/to/project
    """
    # Validate paths for shell/platform mismatches
    from chartbook.path_validation import detect_shell_environment, validate_cli_paths

    shell_env = detect_shell_environment()
    path_args = [p for p in [output_dir, project_dir] if p is not None]
    if path_args:
        validate_cli_paths(path_args, shell_env, auto_confirm=True)

    project_given = project_dir
    project_dir = _enclosing_project(project_dir)
    index_path = (project_dir / _from_here(output_dir, "output_dir", project_given, project_dir) / "index.html").resolve()

    if not index_path.is_file():
        if not (project_dir / "catalog.toml").is_file():
            _stop_without_a_manifest(project_dir)
        from chartbook.missing import _quoted

        # The build puts the site where this looked, and only when told the same folders
        command = ["chartbook", "docs", "build"]
        if Path(output_dir) != Path("./docs"):
            command.append(_quoted(output_dir))
        if project_given:
            command += ["--project-dir", _quoted(project_given)]
        _say.error(_say.then(f"The site has not been built: there is no {_near(index_path)}.\nTo build it:", " ".join(command)))
        raise SystemExit(1)

    import webbrowser

    url = index_path.as_uri()
    click.echo(f"Opening {_near(index_path)}")
    opened = webbrowser.open(url)
    if not opened:
        _say.to_type("No browser could be opened. Its address:", url)
    if _answer:
        _answer.give(site=index_path.parent, url=url, opened=opened)


def _refuse_to_watch_in_json(watch) -> None:
    """`--watch` builds until it is stopped, and `--json` prints one answer, at the end."""
    if watch and _answer:
        raise click.UsageError("--watch builds until you stop it, so it has no answer to print with --json: leave one of them out.")


def _render_site(
    output_dir,
    project_dir,
    docs_build_dir,
    temp_docs_src_dir,
    keep_build_dirs,
    force_write,
    size_threshold,
    strict,
    strip_mathjax2,
    incremental,
    watch,
    watch_interval,
    after_build=False,
    all_versions=False,
):
    """Render the documentation site: what `docs` does, and `build` does last.

    :param output_dir: Directory where output will be generated.
    :param project_dir: Root directory of the project.
    :param docs_build_dir: Directory where documentation will be built.
    :param temp_docs_src_dir: Temporary directory for documentation source files.
    :param keep_build_dirs: If True, keeps temporary build directory after generation.
    :param force_write: If True, a site that is another project's, or that no list says the files of, is replaced without asking.
    :param size_threshold: File size in MB above which a dataframe page does not read the file for its date range.
    :param strict: If True, error and exit on missing source files. Only
        `--strict` typed on the command line makes a pipeline that has
        built nothing yet an error too.
    :param strip_mathjax2: If True, strip Plotly's MathJax 2 scripts from notebook outputs.
    :param incremental: If True, keep the build directory and redo only what changed.
    :param watch: If True, render incrementally and again on every change.
    :param watch_interval: Seconds between checks for changes in watch mode.
    :param after_build: The build script has just run, so a pipeline that
        has built nothing it declares is an error, not "not built yet".
    """
    from click.core import ParameterSource

    _refuse_to_watch_in_json(watch)
    context = click.get_current_context(silent=True)
    asked = context is not None and context.get_parameter_source("strict") is ParameterSource.COMMANDLINE
    if strict and not asked:
        # The default, not asked for: generate_docs then leaves room for a
        # pipeline that has not been built yet
        strict = None

    # Validate paths for shell/platform mismatches
    from chartbook.path_validation import detect_shell_environment, validate_cli_paths

    shell_env = detect_shell_environment()
    path_args = [p for p in [output_dir, project_dir, docs_build_dir, temp_docs_src_dir] if p is not None]
    if path_args:
        validate_cli_paths(path_args, shell_env, auto_confirm=True)

    # Check for Sphinx dependencies only when [site] writer = "sphinx"
    _check_sphinx_if_needed()

    # The project, before anything is asked or written: with no manifest
    # there is nothing to render, as `chartbook docs build` says it
    project_given = project_dir
    project_dir = _enclosing_project(project_dir)
    if not (project_dir / "chartbook.toml").is_file() and not (project_dir / "catalog.toml").is_file():
        from chartbook.errors import no_manifest_said

        if _answer:
            _answer.code = "not_found"
        _say.error(no_manifest_said(project_dir))
        raise SystemExit(1)
    # Before anything of the project is read: a folder the user has not
    # trusted is rendered as a build of files from a store is
    untrusted = _require_trust_to_render(project_dir)
    _say_site_look()
    output_dir = _from_here(output_dir, "output_dir", project_given, project_dir)
    docs_build_dir = _from_here(docs_build_dir, "docs_build_dir", project_given, project_dir)
    temp_docs_src_dir = _from_here(temp_docs_src_dir, "temp_docs_src_dir", project_given, project_dir)

    if untrusted:
        for given in (output_dir, docs_build_dir, temp_docs_src_dir):
            _refuse_a_link_out(project_dir, given, "no site was built", "build")
    # Convert output_dir and build dirs to Path (relative paths resolve against project_dir, matching `docs open`)
    output_dir = (project_dir / Path(output_dir)).resolve()
    docs_build_dir = (project_dir / Path(docs_build_dir)).resolve()
    temp_docs_src_dir = (project_dir / Path(temp_docs_src_dir)).resolve()

    # Prevent deleting the current working directory or project directory
    resolved_project = project_dir.resolve()
    resolved_cwd = Path.cwd().resolve()
    for label, target in (
        ("Output directory", output_dir),
        ("Docs build directory", docs_build_dir),
        ("Temp docs source directory", temp_docs_src_dir),
    ):
        if target == resolved_cwd or target in resolved_cwd.parents:
            raise click.UsageError(
                f"{label} cannot be or contain the current directory to prevent accidental project deletion"
            )
        if target == resolved_project or target in resolved_project.parents:
            raise click.UsageError(
                f"{label} cannot be or contain the project directory to prevent accidental project deletion"
            )

    for target, label in (
        (output_dir, "Output path"),
        (docs_build_dir, "Build directory"),
        (temp_docs_src_dir, "Temporary docs source directory"),
    ):
        if target is not None and target.exists() and not target.is_dir():
            raise click.UsageError(
                f"{label} '{target}' exists and is not a directory"
            )

    _one_build_at_a_time(docs_build_dir, watch)

    # Before anyone is asked, and before anything is read: a build replaces the site and empties its
    # two working folders, so one that holds files ChartBook did not write is refused, never emptied
    from chartbook.incremental import refuse_files_not_chartbooks, why_ask_before_replacing

    try:
        refuse_files_not_chartbooks(output_dir, docs_build_dir, temp_docs_src_dir)
    except (ValueError, OSError) as e:
        _say.error(_said(e))
        raise SystemExit(1)

    # This project's own site is replaced without a question, and a file that someone put in it stays: the site has
    # a list of what a build wrote. One with no list, or another project's, is asked about
    why = "" if force_write else why_ask_before_replacing(output_dir, project_dir)
    if why:
        from chartbook.manifest import _parse_toml_file

        try:
            _parse_toml_file(project_dir / "chartbook.toml")  # one that does not parse names no project, and builds nothing
        except (ValueError, OSError) as e:
            _say.error(_said(e))
            raise SystemExit(1)
        _needs_an_answer(f"{why} It is left as it is, and nothing was built.", "-f")
        try:
            go_on = click.confirm(f"{why}\nReplace it? (-f/--force-write replaces it without asking)", default=False)
        except click.Abort:
            click.echo(err=True)
            _say.error(
                "nobody answered, so nothing was built. Add -f to replace it, "
                "or build the site in another folder: `chartbook docs build SOME_OTHER_FOLDER`."
            )
            raise SystemExit(1)
        if not go_on:
            raise SystemExit(0)
    should_remove_existing = output_dir.exists()

    with _untrusted_mode(untrusted):
        _run_docs_build(
            project_dir,
            incremental=incremental,
            watch=watch,
            watch_interval=watch_interval,
            output_dir=output_dir,
            project_dir=project_dir,
            _docs_dir=docs_build_dir,
            temp_docs_src_dir=temp_docs_src_dir,
            keep_build_dirs=keep_build_dirs,
            should_remove_existing=should_remove_existing,
            size_threshold=size_threshold,
            strict=strict,
            strip_mathjax2=strip_mathjax2,
            after_build=after_build,
            all_versions=all_versions,
        )
    if not watch:
        click.echo(f"{_say.good('Built')} the site: {_near(output_dir / 'index.html')}")
        from chartbook import built

        of_its_data = built.not_to_be_shown_as_built(project_dir)
        if of_its_data:
            _say.warning(of_its_data)  # the site shows what is on disk, and would say nothing of it
        if _answer:
            _answer.give(site=output_dir, url=(output_dir / "index.html").as_uri())


# Asking to trust a folder, once, when a person is at a terminal
# (docs_src/design/trust.md, "Asked at a terminal")

#: What a person answered in this process, by folder: one command asks once
_trust_answers: dict = {}


def _stdin_is_a_terminal() -> bool:
    import sys

    try:
        return sys.stdin is not None and sys.stdin.isatty()
    except (AttributeError, ValueError, OSError):  # closed (`<&-`), or not a file
        return False


def _can_ask() -> bool:
    """Whether a person is there to answer: stdin and stderr are terminals, and this is no build ChartBook runs, and no CI.

    A script, a pipe, CI and a command inside a build script ChartBook is
    running never see a question: they behave as before, refused with the
    command that trusts, or rendered as files from a store are.
    """
    import os

    from chartbook import config
    from chartbook.config import untrusted_source
    from chartbook.resolve import batch
    from chartbook.run import RUN_DIR_ENV_VAR

    if config.in_ci() or batch() or os.environ.get(RUN_DIR_ENV_VAR) or untrusted_source():
        return False
    return _stdin_is_a_terminal() and _stderr_is_a_terminal()


def _let_ctrl_c_end_a_read() -> None:
    """Make a read at the terminal end at Ctrl-C, whatever a library loaded since has done to the signal."""
    import signal

    try:
        signal.siginterrupt(signal.SIGINT, True)
    except (AttributeError, ValueError, OSError):  # no such call on Windows; not the main thread
        pass


def _confirm(question: str, default: bool) -> bool:
    """Ask a yes-or-no question that comes after work has run, on stderr; `click.Abort` at Ctrl-C or the end of input.

    Two things a question asked first thing does not meet. A library
    loaded by then (polars) has installed a signal handler of its own in a
    way that restarts a read at the terminal, so Ctrl-C at the question
    did nothing until Enter: the read is made interruptible again. And a
    key pressed while a build ran, an Enter above all, would answer the
    question before it was shown: what was typed before is discarded.
    """
    import os

    _let_ctrl_c_end_a_read()
    try:
        if _stdin_is_a_terminal():
            if os.name == "nt":
                import msvcrt

                while msvcrt.kbhit():
                    msvcrt.getwch()
            else:
                import termios

                termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except Exception:  # noqa: BLE001 - a terminal that cannot be flushed is asked all the same
        pass
    return click.confirm(question, default=default, err=True)


def _needs_an_answer(why: str, *answers: str) -> None:
    """Stop where a question is next and nobody is there to answer it (:func:`_can_ask`): a program that waits for an answer on an open pipe waits for ever, with nothing shown.

    With ``--json`` the question itself is refused, with a code for the program.

    :param why: What was asked, and what was left as it is, as sentences.
    :param answers: What to add to the command that was typed, which then asks nothing.
    """
    if _answer is not None or _can_ask():
        return
    _say.error(f"{why} Nobody is at a terminal here to answer.")
    _say.to_type("To do it without a question:", _typed_with(*answers), err=True)
    raise SystemExit(1)


def _typed_with(*more: str) -> str:
    """The command that is running, as it was typed, with *more* words after it."""
    from click.core import ParameterSource

    from chartbook.missing import _quoted

    context = click.get_current_context()
    options, names = [], []
    for one in context.command.params:
        value = context.params.get(one.name)
        if context.get_parameter_source(one.name) is not ParameterSource.COMMANDLINE or set(one.opts) & set(more):
            continue
        values = value if isinstance(value, (tuple, list)) else [value]
        if isinstance(one, click.Argument):
            names += [str(each) for each in values]
        elif one.is_flag:
            options.append(one.opts[0] if value else one.secondary_opts[0])
        else:
            options += [word for each in values for word in (one.opts[0], str(each))]
    path, one = [], context
    while one.parent is not None:
        if one is context or isinstance(one.command, click.Group):  # not `install agents`, which calls another command beside it
            path.insert(0, str(one.info_name))
        one = one.parent
    return " ".join(["chartbook", *path, *(_quoted(word) for word in [*options, *names, *more])])


def _file_said(path) -> str:
    """A file a command wrote, as its line says it: relative to the current folder when inside it, quoted where a shell must have it quoted."""
    from chartbook.check import display_path
    from chartbook.missing import _quoted

    try:
        here = Path.cwd()
    except OSError:  # the folder went while a person was asked: the file by its whole path
        here = None
    return str(_quoted(display_path(Path(path), relative_to=here)))


def _wrote_or_unchanged(path, before) -> str:
    """``Wrote <file>``, or ``<file> is unchanged.`` where the write left it as it was (*before* is its stat beforehand, or None)."""
    return f"{_file_said(path)} is unchanged." if _as_it_was(path, before) else f"Wrote {_file_said(path)}"


def _as_it_was(path, before) -> bool:
    """Whether a file is the one it was: *before* is its stat then, or None where there was none."""
    after = _stat_or_none(path)
    return before is not None and after is not None and (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns)


def _stat_or_none(path):
    try:
        return Path(path).stat()
    except (OSError, TypeError):  # TypeError: a claim that declares no data file has no path
        return None


def _shown_text(text, width: int = 160) -> str:
    """Text from a folder, as a question shows it: no control or format character, runs of space folded, cut at *width*.

    A manifest is anyone's: a build command padded with blank lines or
    spaces, or holding a right-to-left mark or a zero-width space, must not
    hide or reorder what the person is agreeing to.
    """
    import re
    import unicodedata

    shown = "".join(
        f"<U+{ord(c):04X}>" if unicodedata.category(c)[0] == "C" and c not in "\t" else c for c in str(text)
    )
    shown = re.sub(r"\s+", " ", shown).strip()
    return shown if len(shown) <= width else shown[: width - 1] + "…"


def _shown_command(command, at_most: int = 10) -> list:
    """A build command as a question shows it: its lines that say something, each shown plainly, ten at most."""
    lines = [_shown_text(line) for line in str(command).splitlines()]
    lines = [line for line in lines if line]
    if len(lines) > at_most:
        lines = lines[:at_most] + [f"… and {_counted(len(lines) - at_most, 'more line')}: the whole command is in its chartbook.toml"]
    return lines or ["(empty)"]


def _pipeline_id_here(folder):
    """The pipeline ID a folder's manifest gives itself, or None; for the question and the record, never for a decision."""
    from chartbook.identity import derive_pipeline_id
    from chartbook.manifest import _read_manifest_file

    try:
        raw = _read_manifest_file(folder)
        project = raw.get("project") if isinstance(raw.get("project"), dict) else {}
        return derive_pipeline_id(project, folder)
    except Exception:  # noqa: BLE001 - the build says what is wrong with a manifest
        return None


def _described(folder, pipeline_id=None) -> str:
    """A folder as a question shows it: its path, then its pipeline ID and its repository, when it has them."""
    from chartbook.identity import get_git_remote_url, repository_key

    notes = [note for note in (pipeline_id or _pipeline_id_here(folder), repository_key(get_git_remote_url(folder))) if note]
    return _shown_text(folder, width=400) + (f"  ({', '.join(_shown_text(n, width=120) for n in notes)})" if notes else "")


def _record_trusted(folder, pipeline_id=None, catalog: bool = False) -> None:
    """Record a folder as the user's, at run, as `chartbook trust` there would (a catalog's own folder with no ID)."""
    from chartbook import config
    from chartbook.identity import get_git_remote_url, repository_key

    try:
        config.record_trust(
            folder, "run", id=None if catalog else (pipeline_id or _pipeline_id_here(folder)),
            repository=repository_key(get_git_remote_url(folder)) or None,
        )
    except (ValueError, OSError) as error:
        _say.error(
            f"could not record {_shown_text(folder, 400)} as trusted: "
            + _explain_os_error(error)
        )
        raise SystemExit(1)


_ANSWERS = {"y": "y", "yes": "y", "r": "r", "render": "r", "n": "n", "no": "n", "": "n"}


def _read_answer(prompt: str) -> str:
    """A line typed at the terminal, after *prompt*.

    Read in short waits rather than one blocking read: an interrupt that
    the system hands to another thread (polars runs its own) would otherwise
    not stop the read until Enter, and Ctrl-C must stop at once.

    :raises KeyboardInterrupt: On Ctrl-C.
    :raises EOFError: At the end of input.
    """
    import os
    import sys

    if os.name == "nt" or not _stdin_is_a_terminal():
        return click.prompt(prompt, default="", show_default=False, err=True, prompt_suffix=" ")
    import select

    click.echo(f"{prompt} ", nl=False, err=True)
    while True:
        ready, _, _ = select.select([sys.stdin], [], [], 0.2)
        if ready:
            line = sys.stdin.readline()
            if line == "":
                raise EOFError
            return line.rstrip("\r\n")


def _ask(question: str, choices: str) -> str:
    """One answer among *choices* (``"yrn"`` or ``"yn"``). Enter, end of input and Ctrl-C are n; anything else is asked again."""
    shown = "/".join(choice.upper() if choice == "n" else choice for choice in choices)
    while True:
        try:
            answer = _read_answer(f"{question} [{shown}]:")
        except (click.Abort, EOFError, KeyboardInterrupt):
            click.echo("", err=True)
            return "n"
        letter = _ANSWERS.get(answer.strip().lower())
        if letter is not None and letter in choices:
            return letter
        click.echo(f"  Type {', '.join(choices[:-1])} or {choices[-1]}.", err=True)


def _build_command_of(folder):
    """The build command a folder's manifest declares, or None; shown in a question, never run from here."""
    from chartbook.manifest import BUILD_SCRIPT, _read_manifest_file, read_scripts

    try:
        return read_scripts(_read_manifest_file(folder)).get(BUILD_SCRIPT)
    except Exception:  # noqa: BLE001 - the build says what is wrong with a manifest
        return None


def _ask_to_trust_a_folder(folder, command=None, may_render=True, script="build") -> str:
    """Ask once whether a pipeline's folder is the user's: ``y`` (recorded at run), ``r`` (render only) or ``n``.

    A yes is trust at `run`, as `chartbook trust` records it: the question
    says so, and shows the build command a later `chartbook run` would
    then run without asking, even where only the site is rendered now.

    :param command: The command about to run (the *script*), shown in the
        question; None when only the site is to be rendered.
    :param may_render: Whether ``r`` is offered: rendering the site without
        running the folder's code.
    """
    from chartbook.config import trust_of

    key = Path(folder).resolve()
    if key in _trust_answers:
        return _trust_answers[key]
    if trust_of(key) == "render":
        lines = ["This folder is trusted to render its site, not to run its code:"]
    elif command:
        lines = ["ChartBook has not run the code in this folder before:"]
    else:
        lines = ["ChartBook has not rendered this folder before:"]
    lines.append(f"  {_described(key)}")
    if command:
        said = "Its build command" if script == "build" else f"Its {_shown_text(script, 40)!r} script"
        lines.append(f"{said} runs on this machine:")
        lines += [f"    {line}" for line in _shown_command(command)]
    else:
        lines.append("Rendering it as your own runs its manifest's SQL queries and reads the files it names, wherever they are.")
        later = _build_command_of(key)
        if later:
            lines.append("Trusting it also lets `chartbook run` run its build command, without asking:")
            lines += [f"    {line}" for line in _shown_command(later)]
    lines.append("  y  I trust it, with the folders inside it and its git worktrees")
    if may_render:
        lines.append(
            "  r  render its site only, without running its code" if command
            else "  r  render it without its queries and without files from outside it"
        )
    lines.append("  n  stop")
    click.echo("\n".join(lines), err=True)
    answer = _ask("Trust this folder?", "yrn" if may_render else "yn")
    if answer == "y":
        _record_trusted(key)
        click.echo(f"Trusted: {_shown_text(key, 400)}\nTo take it back, in that folder:\n  chartbook trust --forget", err=True)
    _trust_answers[key] = answer
    return answer


def _ask_to_trust_folders(folders: list, running: bool, script: str = "build") -> bool:
    """Ask once whether every listed folder is the user's, a catalog's; True when they are, and recorded at run.

    Each folder is shown with the build command a later `chartbook run`
    would run without asking, since a yes is trust at `run`.

    :param folders: ``(folder, pipeline ID or None, what it is)`` for each;
        what it is ``"the catalog's own folder"`` for the catalog's.
    :param running: Whether their scripts run now, said in the question.
    """
    lines = ["These folders are not trusted yet:"]
    for folder, pipeline_id, note in folders:
        lines.append(f"  {_described(folder, pipeline_id)}{f'  {note}' if note else ''}")
        command = _build_command_of(folder)
        if command:
            first, *rest = _shown_command(command, at_most=3)
            lines.append(f"      build: {first}")
            lines += [f"             {line}" for line in rest]
    what = "build scripts" if script == "build" else f"{_shown_text(script, 40)!r} scripts"
    lines.append(
        f"Building them as your own runs their {what} and their manifests' SQL queries, and reads the files they "
        f"name, wherever they are." if running else
        "Rendering them as your own runs their manifests' SQL queries and reads the files they name, wherever they "
        "are; trusting them also lets `chartbook run` run their build commands, without asking."
    )
    lines += ["  y  I trust them: these folders, the folders inside them and their git worktrees, and don't ask again", "  n  stop"]
    click.echo("\n".join(lines), err=True)
    if _ask("Trust them?", "yn") != "y":
        return False
    for folder, pipeline_id, note in folders:
        _record_trusted(folder, pipeline_id, catalog=note == "the catalog's own folder")
        _trust_answers[Path(folder).resolve()] = "y"
    click.echo(f"Trusted: {_counted(len(folders), 'folder')} (`chartbook trust --list` shows them)", err=True)
    return True


def _ask_before_running(project_dir, script, may_render, upstream=False) -> str:
    """At a terminal, ask about each folder whose script would run and is not trusted to run: ``"go"`` or ``"render"``.

    ``"render"`` is the answer r when the caller allows rendering without
    running the folder's code. ``n`` stops here. Where no
    one can be asked, nothing is asked, and the run refuses as it always
    did (:func:`chartbook.run._require_trust_to_run`).
    """
    from chartbook import run as runner
    from chartbook.config import trust_of

    if not _can_ask():
        return "go"
    from chartbook.store import StoreError

    try:
        steps = runner.plan(project_dir, git=False, upstream=upstream)
    except (runner.RunError, ValueError, OSError, StoreError):
        return "go"  # the run says what is wrong, a store that is away too
    try:
        waiting = [
            step for step in steps
            if step.source in ("asked", "upstream") and step.directory is not None and script in step.scripts
            and trust_of(step.directory) != "run"
        ]
    except ValueError:
        return "go"  # a trust record that cannot be read: the run says so
    if not waiting:
        return "go"
    here = Path(project_dir).resolve()
    if len(waiting) == 1 and waiting[0].directory.resolve() == here:
        answer = _ask_to_trust_a_folder(here, waiting[0].scripts[script], may_render=may_render, script=script)
        if answer == "r":
            return "render"
        if answer == "n":
            click.echo("Nothing was run.", err=True)
            raise SystemExit(1)
        return "go"
    folders = [
        (step.directory, step.id, "an upstream: built, then snapshotted" if step.source == "upstream" else None)
        for step in waiting
    ]
    if not _ask_to_trust_folders(folders, running=True, script=script):
        click.echo("Nothing was run.", err=True)
        raise SystemExit(1)
    return "go"


def _refuse_a_link_out(project_dir, given, not_done: str, again: str) -> None:
    """Stop where what is written at a path in a folder that nobody trusted would land outside it, by a link.

    A stranger's repository may hold a link of the name that a command
    writes at by itself, and what the link leads to is written over. A path
    outside the folder is the one that the user typed, and is not asked about.
    """
    from chartbook.missing import _quoted
    from chartbook.snapshot import leads_out, safe_relative

    inside = safe_relative(str(given))
    if inside is not None and leads_out(Path(project_dir), inside, below=False):
        raise click.ClickException(
            f"{given} is a link, or under one, that leads out of {project_dir}, and nobody said that this folder is trusted, so {not_done}. "
            f"If the link is yours, `chartbook trust {_quoted(str(project_dir))}`, then {again} again."
        )


def _require_trust_to_render(project_dir, running: bool = False) -> bool:
    """Whether a site is rendered as one from a store is, by how far the user trusts its folder (``docs_src/design/trust.md``).

    A pipeline folder with no trust is rendered as a build of files from a
    store is (:func:`_untrusted_mode` sets ``CHARTBOOK_UNTRUSTED_SOURCE=1``
    for the render, before anything of the folder is read), and the user
    is told why. A catalog's folder is trusted as a pipeline's is (its own
    files, a logo, a favicon, site pages, go into the site); the snapshots it
    renders are builds of files from a store whatever the answer. The
    machine's own catalog in ``~/.chartbook`` asks for no trust.

    :returns: True to render as a build of files from a store.
    :raises SystemExit: If the user declines to render.
    """
    from chartbook.config import get_global_config_dir, trust_of

    project_dir = Path(project_dir)
    # The machine's own catalog, which ChartBook writes in ~/.chartbook: nobody else's files.
    # Any other catalog's folder is as trusted as the user says, as a pipeline's is: its
    # logo, favicon and site pages are files of that folder.
    if (project_dir / "catalog.toml").is_file() and project_dir.resolve() == get_global_config_dir().resolve():
        return False
    from chartbook.missing import _quoted

    is_here = project_dir.resolve() == Path.cwd().resolve()
    here, there = ("this folder", "") if is_here else (_near(project_dir), f" {_quoted(project_dir)}")
    answered = _trust_answers.get(Path(project_dir).resolve())
    try:
        current_trust = trust_of(project_dir)
    except ValueError as e:
        _say.error(_said(e))
        raise SystemExit(1)
    if current_trust is None and answered is None and _can_ask():
        answered = _ask_to_trust_a_folder(project_dir)
        if answered == "n":
            click.echo("Nothing was rendered.", err=True)
            raise SystemExit(1)
        try:
            current_trust = trust_of(project_dir)
        except ValueError as e:
            _say.error(_said(e))
            raise SystemExit(1)
    if current_trust is None and answered == "r":
        _say.note("as you answered, no query is run, and no file from outside the folder is read.")
        return True
    if current_trust is None:
        _say.warning(_say.then(
            f"{here} is not trusted, so no query is run and no file from outside it is read.\nIf it is yours:", f"chartbook trust{there}"
        ))
        return True
    return False


def _is_catalog_folder(project_dir) -> bool:
    """Whether the manifest in *project_dir* is a catalog's; False when there is none or it cannot be read."""
    from chartbook.manifest import _read_manifest_file, resolve_project_type

    try:
        raw = _read_manifest_file(project_dir)
        return resolve_project_type(raw, source=str(project_dir / "chartbook.toml")) == "catalog"
    except (ValueError, OSError):
        return False


@contextlib.contextmanager
def _untrusted_mode(untrusted: bool):
    """``CHARTBOOK_UNTRUSTED_SOURCE=1`` for the render of a folder the user has not trusted, and only for it.

    The mode is read from the environment wherever a build decides what it
    may read or run (:func:`chartbook.config.untrusted_source`), so it is
    set there; and it is put back after, since the process may be a test's,
    or a library's, that renders again.
    """
    import os

    from chartbook.config import UNTRUSTED_ENV_VAR

    if not untrusted:
        yield
        return
    before = os.environ.get(UNTRUSTED_ENV_VAR)
    os.environ[UNTRUSTED_ENV_VAR] = "1"
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(UNTRUSTED_ENV_VAR, None)
        else:
            os.environ[UNTRUSTED_ENV_VAR] = before


def _one_build_at_a_time(build_dir, watch=False):
    """Hold a site's working folder until the command ends, so that two builds of one site do not take files from under each other.

    Not for ``--watch``, which would hold it for as long as it runs.
    """
    from chartbook import lock as _lock

    if watch:
        return
    if _lock.held_elsewhere(Path(build_dir)):
        click.echo("Another build of this site is running: waiting for it to end.", err=True)
    click.get_current_context().with_resource(_lock._one_at_a_time(Path(build_dir)))


def _run_docs_build(manifest_dir, incremental, watch, watch_interval, **build_kwargs):
    """Run a documentation build once, or keep rebuilding it on change.

    :param manifest_dir: The directory holding the project's chartbook.toml.
    :param incremental: Keep the build directory and redo only what changed.
    :param watch: Build incrementally, then rebuild whenever inputs change.
    :param watch_interval: Seconds between checks in watch mode, or None.
    :param build_kwargs: Passed to ``generate_docs``.
    """
    from chartbook.build_docs import generate_docs
    from chartbook.store import StoreError

    if watch_interval is not None and not watch:
        raise click.UsageError("--watch-interval only applies with --watch.")

    def report(error):
        _say.error(_said(error))

    if not watch:
        try:
            summary = generate_docs(incremental=incremental, **build_kwargs)
        except (ValueError, OSError, StoreError) as e:
            report(e)
            raise SystemExit(1)
        if summary is not None:
            click.echo(summary.describe())
        return

    from chartbook import incremental as incremental_builds
    from chartbook.manifest import load_manifest

    # Said once, before the loop, which would otherwise take the refusal for a failed build and keep watching
    try:
        from chartbook.config import site_look_of

        writer = site_look_of(load_manifest(base_dir=manifest_dir))["writer"]
    except (ValueError, OSError, TypeError, KeyError, StoreError) as e:
        report(e)
        raise SystemExit(1)
    if writer == "mkdocs":
        report(
            f"--watch rebuilds with Sphinx or the React shell; this site is built with MkDocs ([site] writer = \"{writer}\"), "
            "whole, each time. Run `chartbook docs build` without --watch."
        )
        raise SystemExit(1)

    def build_once():
        try:
            summary = generate_docs(incremental=True, **build_kwargs)
        except (ValueError, OSError, StoreError) as e:
            report(e)
            raise SystemExit(1)
        if summary is not None:  # a React build says what it wrote itself
            click.echo(summary.describe())

    def snapshot():
        manifest = load_manifest(base_dir=manifest_dir)
        return incremental_builds.snapshot_inputs(manifest, manifest_dir)

    incremental_builds.watch(
        build_once, snapshot, interval=watch_interval or 1.0, echo=click.echo
    )


@main.command(short_help="Copy a pipeline's publishable files into a folder")
@click.option(
    "--publish-dir",
    type=_Path(),
    default=None,
    help="Stage into this directory's <pipeline id> folder (default: _output/to_be_published in the project)",
)
@click.option("--project-dir", type=_Path(), help="Path to project directory")
@click.option(
    "--allow-unpublished-links",
    is_flag=True,
    default=False,
    help="Permit cb: hyperlinks to publish = false assets (live embeds remain blocked)",
)
@click.option(
    "--verbose",
    "-v",
    is_flag=True,
    default=False,
    help="Enable verbose output",
)
def publish(
    publish_dir: Path | str | None,
    project_dir: Path | str,
    allow_unpublished_links: bool,
    verbose: bool,
):
    """Stage a pipeline's publishable files into a directory.

    With --publish-dir FOLDER the files are staged into FOLDER/<pipeline
    id>; without it, into _output/to_be_published in the project. The
    folder staged into is never the project's own or one that holds it,
    and inside the project it is a new or empty folder or one an earlier
    publish staged into: anything else is refused before a file is written.
    A folder an earlier publish staged into is emptied first.

    Publishing copies files and does nothing else: no network, no registry.
    Sending a pipeline to a registry is a different act with a different
    verb, `chartbook push`, which is reserved and not yet implemented.
    """
    # Validate paths for shell/platform mismatches
    from chartbook.path_validation import detect_shell_environment, validate_cli_paths

    shell_env = detect_shell_environment()
    path_args = [p for p in [publish_dir, project_dir] if p is not None]
    if path_args:
        validate_cli_paths(path_args, shell_env, auto_confirm=True)

    # Import here to keep CLI startup fast
    from chartbook.manifest import load_manifest
    from chartbook.publish import in_a_source, links_not_staged, publish_pipeline, staged_asset_summary

    project_given = project_dir
    project_dir = _enclosing_project(project_dir)
    if not (project_dir / "catalog.toml").is_file():  # a catalog is refused below, by what it is
        _stop_without_a_manifest(project_dir)
    if publish_dir is not None:
        publish_dir = _from_here(publish_dir, "publish_dir", project_given, project_dir)
    # Publishing copies the files the manifest names: in a folder the user
    # has not trusted, as a build of files from a store, nothing outside it
    from chartbook.store import StoreError

    untrusted = _require_trust_to_render(project_dir)
    try:
        with _untrusted_mode(untrusted):
            manifest = load_manifest(base_dir=project_dir)
            if manifest["project"]["type"] != "pipeline":
                raise ValueError("`chartbook publish` stages a pipeline, not a catalog.")
            pipeline_id = manifest["project"]["id"]

            if untrusted:
                _refuse_a_link_out(project_dir, publish_dir or "_output/to_be_published", "nothing was staged", "publish")
            if publish_dir is None:
                publish_dir = project_dir / Path("./_output/to_be_published")
            else:
                publish_dir = Path(publish_dir) / pipeline_id

            # if publish_dir is a relative path, convert it to an absolute path relative to the project directory
            if not publish_dir.is_absolute():
                publish_dir = project_dir / Path(publish_dir)
            reviews_left_out: list = []
            staged = publish_pipeline(
                publish_dir=publish_dir,
                base_dir=project_dir,
                verbose=verbose,
                allow_unpublished_links=allow_unpublished_links,
                reviews_left_out=reviews_left_out,
            )
        summary = staged_asset_summary(manifest)
        click.echo(f"Staged {_counted(staged, 'file')} in {_near(publish_dir)}")
        for line in _table([(_counted(len(names), section[:-1]), _printable(", ".join(names))) for section, names in summary.items()], titles=1):
            click.echo(line)
        click.echo("To keep one out, write `publish = false` in its entry.")
        unstaged = in_a_source(manifest)
        if unstaged:
            click.echo(
                f"Not staged: the data of {', '.join(unstaged)}, which {'is' if len(unstaged) == 1 else 'are'} in a database. The site "
                f"describes {'it' if len(unstaged) == 1 else 'them'} without rows. To publish the rows, have the build write a parquet file."
            )
        if reviews_left_out:
            click.echo(
                f"The reviews of {', '.join(reviews_left_out)} are not staged: each is of the whole entry, and what is "
                f"staged of it leaves something out (its verified_by tests, or what is not published), so the site "
                f"would call them stale."
            )
        dead = links_not_staged(publish_dir, project_dir)
        if dead:
            click.echo(f"{len(dead)} link{'' if len(dead) == 1 else 's'} in what is staged {'names a file that is' if len(dead) == 1 else 'name files that are'} not, and will not work there:")
            for line in _say.first(f"  {page}: {_printable(target)}" for page, target in dead):
                click.echo(line)
        if _answer:
            _answer.staged(pipeline_id, publish_dir, staged, summary, unstaged, reviews_left_out, dead)
    except (ValueError, OSError, StoreError) as e:
        _say.error(_said(e))
        raise SystemExit(1)


@main.command(hidden=True)
def push():
    """Reserved: send a pipeline to a registry. Not yet supported.

    `publish` already means "stage files into a directory", so the registry
    gets its own verb rather than a second meaning for that one. The name is
    claimed here so that nothing else takes it first.
    """
    _say.error(
        "This command does nothing yet: it is kept for sending a pipeline to a registry.\n"
        "To copy a pipeline's publishable files into a folder:\n  chartbook publish"
    )
    raise SystemExit(1)


def resolve_project_dir(project_dir: Path | None):
    """Resolve the project directory to an absolute path.

    :param project_dir: The project directory path, or None to use cwd.
    :type project_dir: Path, optional
    :returns: The resolved absolute path to the project directory.
    :rtype: Path
    """
    if project_dir is None:
        project_dir = Path.cwd()
    else:
        project_dir = Path(project_dir).resolve()
    return project_dir


def _enclosing_project(project_dir=None, *, say: bool = True) -> Path:
    """The project a command of one pipeline works on: every command does, so that none refuses where another goes on.

    With ``--project-dir``, that folder, whether or not it holds a
    ``chartbook.toml`` (the command then says none is found there). Without
    it, the current folder or the nearest folder above it with a
    ``chartbook.toml``, as git finds its repository, said in one
    line on stderr where it is not the current folder (*say*); the current
    folder itself where none is.
    """
    import os

    from chartbook.errors import ManifestNoFileError, ManifestNotFoundError
    from chartbook.missing import _quoted
    from chartbook.resolve import find_manifest_dir

    base = resolve_project_dir(project_dir)
    if project_dir is not None:
        return base
    try:
        found = find_manifest_dir(base)
    except ManifestNoFileError as error:  # the nearest project's, damaged: one further up is another project
        raise click.ClickException(_said(error)) from None
    except (ManifestNotFoundError, OSError):
        return base
    try:
        moved = not os.path.samefile(found, base)
    except OSError:
        moved = Path(found) != base
    if moved and say:
        try:
            shown = os.path.relpath(found, base)
        except ValueError:  # another drive, on Windows
            shown = str(found)
        click.echo(f"Using the project in {_quoted(shown)}, found above the current folder.", err=True)
    return found


def _project_named(project_dir, *, say: bool = True) -> Path:
    """The project a command that reads or writes one asset works on: :func:`_enclosing_project`, and with ``--project-dir`` never one above that folder.

    The functions such a command calls (``claims.load``, ``tables.write``)
    look above the folder they are given, as a script inside a project
    needs; a folder that a person named is that one, and a write to
    another project's file is not theirs.
    """
    base = _enclosing_project(project_dir, say=say)
    if project_dir is not None and not (base / "catalog.toml").is_file():
        _stop_without_a_manifest(base)
    return base


def _from_here(typed, name: str, project_given, project_dir):
    """An output folder as the project in *project_dir* names it: one typed on the command line in a folder inside the project is from that folder, where the shell completes it.

    A default is the project's (``./docs``), and so is one typed beside
    ``--project-dir``. Given from the project's folder, so that a path
    inside it is still seen to be (:func:`_refuse_a_link_out`).

    :param name: The parameter's name in the command.
    """
    import os

    from click.core import ParameterSource

    context = click.get_current_context(silent=True)
    if project_given is not None or context is None or context.get_parameter_source(name) is not ParameterSource.COMMANDLINE:
        return typed
    here = Path.cwd()
    if os.path.isabs(typed) or here == Path(project_dir):
        return typed
    try:
        return Path(os.path.relpath(here / typed, project_dir))
    except ValueError:  # another drive, on Windows
        return here / typed


def _as_named(path=None) -> Path:
    """A folder as the user named it, made absolute with its links kept; the current folder as the shell has it by default.

    For reading a catalog whose entries' paths were written from the
    folder as named through a link (:func:`chartbook.manifest.catalog_entry_dir`).
    The current folder is the shell's ``$PWD`` when that is it, since the
    one the system gives has every link followed.
    """
    import os

    if path is not None:
        return Path(os.path.abspath(path))
    here = Path.cwd()
    shell = os.environ.get("PWD", "")
    try:
        if shell and os.path.isabs(shell) and os.path.samefile(shell, here):
            return Path(shell)
    except OSError:
        pass
    return here


def _resolve_active_policy(manifest: dict, project_dir: Path, policy_path=None):
    """:func:`chartbook.check.active_policy`, and how to name that policy in a message."""
    from chartbook.check import active_policy

    return active_policy(manifest, policy_path)


def _check_pipeline(project_dir, within_days, policy_path, allow_untracked=False):
    """What `chartbook run --check` does: check a pipeline's manifest and folder, and exit nonzero on any problem.

    Nothing is run, pinned or built, and no data file is opened but to read
    a parquet file's own description of its columns. Five things are
    reported, each naming the chartbook.toml and field to edit: fields the
    policy requires that are missing or empty; a [project] name, maintainer
    or copyright that `chartbook docs build` would stop on; declared paths kept in the
    repository (a write-up, a note, the README) that point at no file;
    pipelines in [dependencies] that cannot be found where they are said
    to be, and training data they do not declare; and dataframe licenses
    that are expired, or expire within *within_days* days.

    An output that is not built is listed as "not built yet" and counted
    as no problem: a checkout that has not been built, as in CI, is no
    mistake, and `chartbook run` itself fails where its build did not
    write one.

    Required fields come from the [policy] of the pipeline, or from
    *policy_path*, which checks it against the catalog it is published to.
    With no policy anywhere, the default recommended fields are reported
    as warnings and do not fail the check.
    """
    import warnings

    from chartbook.check import NotLookedAt, Recommended, UnreadInputs, as_read, not_built_hint, nothing_is_built, run_checks, shown_file
    from chartbook.manifest import (
        _working_pipeline_ids,
        get_pipeline_manifest,
        load_manifest,
    )

    # Typed in a folder of the project: the project above it, as the other commands find it
    above = _enclosing_project(project_dir)
    if project_dir is None and above != Path.cwd():
        project_dir = above
    # A catalog is read from its folder as named too, links and all (_as_named)
    named_dir = _as_named(project_dir)
    project_dir = above
    manifest_path = project_dir / "chartbook.toml"
    # An installed Claude Code skill written for an older ChartBook teaches
    # the wrong commands: said first, before anything can stop the check,
    # and it fails nothing
    try:
        from chartbook import claude_skill

        for copy in claude_skill.stale(project_dir):
            _say.warning(f"{claude_skill.notice(copy)}")
        from chartbook import agents

        old = agents.stale(project_dir)
        if old is not None:
            _say.warning(f"{agents.notice(*old)}")
    except Exception:  # noqa: BLE001 - a note about the skill never stops a check
        pass
    from chartbook.store import StoreError

    caught: list = []  # the manifest's warnings
    try:
        # Manifest warnings (e.g. unknown [project] keys) belong in the
        # report, not in Python's warning format
        with warnings.catch_warnings(record=True) as heard:
            caught = heard
            warnings.simplefilter("always")
            manifest = load_manifest(base_dir=named_dir)
            if manifest["project"]["type"] == "catalog":
                raise ValueError("Catalog member checks are gone. `chartbook run --check` checks a pipeline; the catalog Diagnostics page checks snapshot metadata.")
        resolved_policy, policy_label = _resolve_active_policy(
            manifest, project_dir, policy_path
        )
        if resolved_policy is not None:
            manifest["policy"] = resolved_policy
    except FileNotFoundError as e:
        from chartbook.errors import no_manifest_said

        # No chartbook.toml where it was looked for: where one is, as `chartbook run` says it
        said = no_manifest_said(named_dir) if not (Path(named_dir) / "chartbook.toml").is_file() else _said(e)
        _say.error(said)
        raise SystemExit(1)
    except (ValueError, OSError, TypeError, KeyError, StoreError) as e:
        for warning in caught:  # first: a misspelled table is often why the rest does not load
            _say.warning(f"{warning.message}")
        _say.error(_said(e))
        raise SystemExit(1)

    # The checks warn about what they could not look at
    not_built: list = []
    with warnings.catch_warnings(record=True) as unchecked:
        warnings.simplefilter("always")
        try:
            problems = run_checks(
                manifest,
                project_dir,
                within_days=within_days,
                policy_label=policy_label,
                not_built=not_built,
                allow_untracked=allow_untracked,
            )
        except OSError as e:  # a folder of its files that may not be opened, or a drive that is away: not "not built yet"
            _say.error(_said(e))
            raise SystemExit(1)

    recommended = [one.message for one in unchecked if isinstance(one.message, Recommended)]
    # The files a paper reads in that are not written yet: to a person the cause once, and to --json each note
    unread = [one.message for one in unchecked if isinstance(one.message, UnreadInputs)] if _answer else []
    # A slip that is why a check fails is said there, and once
    caught = [one for one in caught if not any(str(one.message).replace(f" in [{problem.table}]", "").endswith(f": {problem.message}") for problem in problems)]
    # (What to do about several of them, as about a store that lacks a snapshot, is said once)
    for said in _say.advice_once([f"{one.message}" for one in (*caught, *unchecked) if one.message not in recommended and one.message not in unread]):
        _say.warning(said)
    if _answer:
        _answer.warn([text for one in unread for text in one.each])
        _answer.warn([str(one) for one in recommended])
        _answer.checked(manifest_path, problems, not_built)
    for line in as_read(problems, relative_to=Path.cwd()):
        click.echo(line)
    outputs = (
        "" if not not_built
        else "1 output is not built yet" if len(not_built) == 1
        else f"{len(not_built)} outputs are not built yet"
    )
    shown = shown_file(manifest_path, relative_to=Path.cwd())
    from chartbook.run import lfs_pointers

    try:
        away = lfs_pointers(project_dir)
    except (ValueError, OSError):
        away = []  # said by the checks
    for name, path in away:
        _say.warning(f"{shown}: {name}: {_near(path)} is a Git LFS pointer, and not the file itself. `git lfs pull` fetches it.")
    from chartbook import built

    failed = built.did_not_end(project_dir)
    if failed:
        _say.warning(f"{failed} What is checked is what it left.")
    if not problems:
        # What it has, each kind by its name, and none that it has none of
        pipelines = [get_pipeline_manifest(manifest, pid) for pid in _working_pipeline_ids(manifest)]
        sections = {
            "dataframes": "dataframe", "charts": "chart", "notebooks": "notebook", "notes": "note", "models": "model", "files": "file",
            "tables": "table", "claims": "claim", "dependencies": "dependency",
        }
        numbers = {what: sum(len(p.get(section) or {}) for p in pipelines) for section, what in sections.items()}
        has = [_counted(number, what) for what, number in numbers.items() if number]
        has = ", ".join(has or ["nothing declared yet"]) + _papers_checked(manifest, project_dir)
        not_there = [outputs, f"{len(away)} outputs are Git LFS pointers" if len(away) > 1 else "1 output is a Git LFS pointer" if away else ""]
        # (No OK of what could not be looked at: each is warned of above)
        found = _say.good("OK") if not any(isinstance(one.message, NotLookedAt) for one in unchecked) else "no problem found, but not all of it could be checked"
        _say.line(f"{shown}: {found} ({'; '.join(filter(None, [has, *not_there]))})")
    # What a build is to write and has not: listed, and no problem. A checkout that has not been built is no
    # mistake. On stderr, as a warning is: what is on stdout is a problem to mend, or the line that says there is none
    if not_built and not problems and nothing_is_built(manifest, project_dir):
        # A project just made, a fresh clone: one line on what builds it
        click.echo(not_built_hint(manifest, _in_its_folder(project_dir)), err=True)
    else:
        # One that `chartbook restore` puts back first: it says so
        in_order = sorted(not_built, key=lambda found: ("`chartbook restore`" not in found.message, str(found.file), found.table, found.field))
        parted = [output.format(relative_to=Path.cwd()).rpartition(": ") for output in in_order]
        for line in _say.first(f"{said}: {_near(path)}" for said, _, path in parted):
            click.echo(line, err=True)
    _echo_recommended(recommended)
    if problems:
        files = len({p.file for p in problems})
        only = shown_file(problems[0].file, relative_to=Path.cwd())  # as its lines above name it
        click.echo(
            f"\n{_say.bad(_counted(len(problems), 'problem'))} in {only if files == 1 else _counted(files, 'file')}."
            + (f" {outputs}, which is no problem." if outputs else ""),
            err=True,
        )
    _say_trust_level(manifest, project_dir)
    if problems:
        raise SystemExit(1)


def _echo_recommended(fields, most: int = 8) -> None:
    """The fields that are recommended and empty: how many, and which, an entry a line, the first *most* entries. ``--json`` has each."""
    if not fields:
        return
    entries: dict = {}
    for one in fields:
        entries.setdefault(one.table, []).append(one.field)
    click.echo(f"{_counted(len(fields), 'recommended field is', 'recommended fields are')} empty, which is no problem:", err=True)
    wide = _say.columns(err=True)
    for line in _table([(f"[{table}]", ", ".join(empty)) for table, empty in list(entries.items())[:most]]):
        click.echo(line if wide is None else _say.cut(line, wide), err=True)
    if len(entries) > most:
        click.echo(f"  and those of {_counted(len(entries) - most, 'more entry', 'more entries')}", err=True)


def _papers_checked(manifest, project_dir) -> str:
    """What else `run --check` held a pipeline to, for its OK line: the paper's citations and the review rules; empty where none."""
    said = []
    try:
        from chartbook import claims as claims_mod

        if (manifest.get("project") or {}).get("tex_files"):
            hits = claims_mod.scan_tex_cbchecks(claims_mod.tex_scan_paths(manifest, project_dir), root_dir=Path(project_dir), notes=[])
            said.append(_counted(len(hits), "\\cbcheck citation"))
    except Exception:  # noqa: BLE001 - the check itself has said what it could not read
        pass
    rules = (manifest.get("policy") or {}).get("reviews") if isinstance(manifest.get("policy"), dict) else None
    if isinstance(rules, list) and rules:
        said.append(_counted(len(rules), "review rule"))
    return "".join(f", {part}" for part in said)


def _say_trust_level(manifest, project_dir):
    """One last line of `chartbook run --check`, when a build here would not run as the user's own.

    The check reads and runs nothing, so it is not gated; it says the level
    the folder is trusted at (``docs_src/design/trust.md``) when that is
    not `run`, and the command that trusts it. A catalog never gets here:
    the check refuses one before, and a catalog's stores need no trust.
    """
    from chartbook import missing, textcharts
    from chartbook.config import trust_of

    try:
        lowest = trust_of(project_dir)
    except (ValueError, OSError):
        return  # the record is faulty: the build says so
    if lowest == "run" or (not (manifest.get("project") or {}).get("build") and textcharts.names_in(manifest)):
        return  # (with no build script nothing is held back: the charts are drawn with no trust)
    standing = "This pipeline is " + ("trusted to render, not to run" if lowest == "render" else "not trusted")
    # Beside the warnings: what the check puts on stdout is a problem to mend, or the line that says there is none
    where = f" {missing._quoted(project_dir)}" if _in_its_folder(project_dir) else ""
    _say.to_type(f"{standing}, so its build script is not run. If it is yours:", f"chartbook trust{where}", err=True)


def _kindless_ref_said(text, start_dir, command):
    """What to say of a reference to this pipeline's asset written with no kind; None if it names one.

    A cross-kind command names the kind (design §2.1: ``dataframe/yields``,
    not ``yields``). Where the enclosing ``chartbook.toml`` declares the
    name, the line to write is said whole: ``chartbook path dataframe/yields``.

    :param command: The command line, given the reference as it is to be typed (quoted already).
    """
    from chartbook.refs import KIND_TABLES, parse_asset_ref

    try:
        parse_asset_ref(text, require_kind=True)
        return None
    except ValueError as error:
        try:
            bare = parse_asset_ref(text)
        except ValueError:
            return None  # not a reference at all: the resolver says what is wrong
        if "must include an explicit asset kind" not in str(error):
            return None
    # This pipeline's own name, or a dependency's (up:chart_0_0): as its manifest, its pins or its snapshot declare it
    pipeline_text = text.split("#", 1)[0].split("@", 1)[0].rsplit(":", 1)[0] if ":" in text.split("#", 1)[0] else None
    allowed = ("claim", "table", "chart") if bare.part else tuple(KIND_TABLES)
    from dataclasses import replace

    try:
        from chartbook.resolve import declared_kinds, names_this_pipeline

        kinds = [kind for kind in declared_kinds(bare.name, pipeline_text, start_dir) if kind in allowed]
        if kinds and pipeline_text and names_this_pipeline(bare, start_dir):
            bare = replace(bare, scope=None, pipeline=None, registry=None)  # its own assets are read by their own names
    except Exception:  # noqa: BLE001 - nothing to read there: the kinds are listed
        kinds = []
    said = f"Reference {text!r} must include an explicit asset kind."
    if not kinds and bare.part:
        lines = [command(replace(bare, kind=kind).explicit_str()) for kind in allowed]
        return f"{said}\nA #part names a value, which a claim or a table holds. One of these:\n" + "\n".join(f"  {line}" for line in lines)
    if not kinds:
        prefix = f"{pipeline_text}:" if pipeline_text else ""
        return (
            f"{said} Nothing here declares {bare.name!r}: write it as {prefix}<kind>/{bare.name}, with the kind its "
            f"chartbook.toml gives it ({', '.join(KIND_TABLES)})."
        )
    lines = [command(replace(bare, kind=kind).explicit_str()) for kind in kinds]
    if len(lines) == 1:
        return f"{said} Type:\n  {lines[0]}"
    return f"{said}\n{bare.name!r} is declared as {len(lines)} kinds. One of these:\n" + "\n".join(f"  {line}" for line in lines)


@main.command("path", short_help="Print the path of an asset's file")
@click.argument("ref")
@click.option(
    "--kind",
    type=click.Choice(["dataframe", "chart", "table", "notebook", "note", "model", "file", "claim"]),
    help="The kind of asset REF names, when REF does not say. The same as writing KIND/REF.",
)
@click.option(
    "--project-dir",
    type=_Path(),
    help="Where to look for the pipeline: its chartbook.toml is found by "
    "walking up from here (default: the current directory)",
)
@click.option(
    "--files",
    "list_files",
    is_flag=True,
    default=False,
    help="Print the asset's files, one per line, sorted: the file, a "
    "folder's files or a glob's matches",
)
def path_command(ref, kind, project_dir, list_files):
    """Print the path of an asset: this pipeline's, or a pinned copy of another's.

    REF names an asset declared in the enclosing chartbook.toml, its kind
    in front (or the kind given with --kind):

    \b
        dataframe/treasury_rates  [dataframes.treasury_rates]
        chart/yield_curve         [charts.yield_curve]
        table/summary             [tables.summary]
        notebook/analysis         [notebooks.analysis]
        note/methodology          [notes.methodology]
        model/rate_forecaster     [models.rate_forecaster]
        file/filings              [files.filings]

    The path is printed absolute, whether or not the file exists yet, so a
    build tool can use it for inputs and outputs alike. This is
    `chartbook.assets.path()` for Make, shell, R and Stata:

    \b
        MERGED := $(shell chartbook path dataframe/merged_rates)

    An undeclared name fails, naming the table to add.

    An asset of another pipeline has that pipeline in front:

    \b
        fed_yield_curve:dataframe/treasury_rates
        fed_yield_curve:chart/curve_today

    The pipeline must be in [dependencies], and what is printed is the path
    of the copy that chartbook.lock pins, in the store: not the other
    pipeline's own directory. Run `chartbook lock inputs` first. It is the pinned
    snapshot's own copy (for a `git` dependency, the copy in the newest
    snapshot of the pinned commit), and the path stays the same while that
    snapshot is in the store and whole. Where it is not, the newest
    snapshot of that pipeline that holds the asset whole is printed, and
    never another pipeline's copy. Another pipeline's folder or glob of
    files has no one path, since a store may keep each file once, a
    snapshot's files then sitting in other snapshots' folders: print them
    with --files.

    With --files, the asset's files are printed instead, one per line: the
    file, a folder's files, or a glob's matches, as
    `chartbook.assets.files()` gives them.

    \b
    Examples:
        chartbook path dataframe/repo_public
        chartbook path chart/repo_rates
        chartbook path repo_rates --kind chart --project-dir ../yield_curve
        chartbook path fed_yield_curve:dataframe/treasury_rates
        chartbook path file/filings --files
    """
    from chartbook.assets import files as resolve_files
    from chartbook.assets import path as resolve_path
    from chartbook.errors import NoSinglePathError
    from chartbook.lock import LockError
    from chartbook.store import StoreError

    resolver = resolve_files if list_files else resolve_path
    if kind is None:
        from chartbook.missing import _quoted

        kindless = _kindless_ref_said(
            ref, project_dir or Path.cwd(),
            lambda written: f"chartbook path {_quoted(written)}" + (" --files" if list_files else "")
            + (f" --project-dir {_quoted(project_dir)}" if project_dir else ""),
        )
        if kindless:
            _say.error(kindless)
            raise SystemExit(1)
    try:
        found = resolver(ref, kind=kind, project_dir=project_dir or Path.cwd())
    except NoSinglePathError as e:
        from chartbook.missing import _quoted

        _say.error(
            _said(e) + f" `chartbook path {_quoted(ref)} --files"
            + (f" --project-dir {_quoted(project_dir)}" if project_dir else "") + "` prints them, one per line."
        )
        raise SystemExit(1)
    except (LookupError, OSError, ValueError, TypeError, StoreError, LockError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    if _answer:
        _answer.give(path=None if list_files else found, paths=list(found) if list_files else None)
        return
    # Nothing but the paths on stdout: this output gets captured
    for asset_path in found if list_files else [found]:
        click.echo(str(asset_path))


@main.command(short_help="Write a report that describes the project's data")
@click.option(
    "--no-samples",
    is_flag=True,
    default=False,
    help="Exclude sample values sections from the report",
)
@click.option(
    "--no-stats",
    is_flag=True,
    default=False,
    help="Exclude numeric column statistics sections from the report",
)
@click.option(
    "--output-dir",
    "-o",
    type=_Path(),
    default=None,
    help="Directory to write data_glimpses.md in, made if it does not exist "
    "(default: current directory)",
)
@click.option(
    "--size-threshold",
    type=float,
    default=50,
    help="File size threshold in MB above which to use memory-efficient loading (default: 50)",
)
@click.option("--project-dir", type=_Path(), help="Path to project directory")
def create_data_glimpses(no_samples, no_stats, output_dir, size_threshold, project_dir):
    """Create a data glimpses report for the project's declared dataframes.

    This command reads chartbook.toml, takes every dataframe it declares, and
    creates a comprehensive data glimpse report in Markdown format. The list
    comes from the manifest alone, so it works the same whether the project
    is built with doit, Snakemake, Make or plain scripts. Declared dataframes
    whose files do not exist yet are skipped.

    The report is data_glimpses.md in --output-dir, which is made if it does
    not exist. An --output-dir ending in .md is the report's own path.

    \b
    Example usage:
        chartbook create-data-glimpses
        chartbook create-data-glimpses --no-samples
        chartbook create-data-glimpses --no-samples --no-stats
        chartbook create-data-glimpses -o ./docs/
        chartbook create-data-glimpses --size-threshold 100
    """
    from chartbook.create_data_glimpses import main as create_data_glimpses_main

    project_dir = _enclosing_project(project_dir)
    if not any((project_dir / name).is_file() for name in ("chartbook.toml", "catalog.toml")):
        from chartbook.errors import no_manifest_said

        if _answer:
            _answer.code = "not_found"
        _say.error(no_manifest_said(project_dir))
        raise SystemExit(1)
    # The report reads the files the manifest names: in a folder the user
    # has not trusted, as a build of files from a store, nothing outside it
    untrusted = _require_trust_to_render(project_dir)
    if untrusted:
        import os

        report = Path.cwd() / (output_dir or "")
        if report.is_dir() or report.suffix.lower() != ".md":
            report /= "data_glimpses.md"
        _refuse_a_link_out(project_dir, Path(os.path.relpath(report, project_dir)).as_posix(), "no report was written", "write it")
    try:
        with _untrusted_mode(untrusted):
            report, changed, described = create_data_glimpses_main(
                output_dir=output_dir,
                no_samples=no_samples,
                no_stats=no_stats,
                size_threshold=size_threshold,
                project_dir=project_dir,
            )
        if _answer:
            _answer.give(path=report, changed=changed, asset_ids=[f"{one.pipeline_id}:dataframe/{one.dataframe_id}" for one in described])
    except (FileNotFoundError, NotADirectoryError) as e:
        _say.error(f"{e}")
        import sys

        sys.exit(1)
    except Exception as e:  # noqa: BLE001 - said on one line, with exit 1
        _say.error(_said(e))
        import sys

        sys.exit(1)


# =============================================================================
# ls command group - List catalog objects
# =============================================================================


def _load_catalog_for_cli(catalog_path=None):
    """Load manifest from catalog path or default settings.

    :param catalog_path: Optional path to catalog catalog.toml.
    :type catalog_path: str or Path, optional
    :returns: Tuple of (manifest, resolved_catalog_path).
    :rtype: tuple
    :raises SystemExit: If no catalog is configured.
    """
    from chartbook.manifest import load_manifest
    from chartbook.resolve import resolve_catalog_path as _resolve_catalog_path

    if catalog_path is None:
        _catalog_or_make_one()
    try:
        resolved = _resolve_catalog_path(catalog_path)
    except ValueError as error:  # the settings file that names the default catalog is faulty
        raise click.ClickException(str(error)) from None

    # Read from the folder as it was named, links and all, as well as the
    # folder itself: an entry's path written from the former still reads
    named = _as_named(catalog_path) if catalog_path is not None else resolved
    if named.is_dir():
        named = named / ("catalog.toml" if (named / "catalog.toml").is_file() else "chartbook.toml")
    if not named.is_file():
        if _answer:
            _answer.code = "not_found"
        _say.error(f"Catalog file not found: {resolved}")
        raise SystemExit(1)
    try:
        manifest = load_manifest(base_dir=named.parent)
    except (ValueError, OSError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    from chartbook.hubs import without_several
    from chartbook.snapshot import newest_unreadable, not_read_yet

    for error in without_several(manifest):
        _say.warning(_plain(error.said(left_out=True, catalog=_near(resolved), at=resolved)))
    found, unread = manifest.get("_snapshots") or ((), ())
    unreadable = newest_unreadable(found, [*unread, *(not_read_yet(manifest["stores"]) if manifest.get("stores") is not None else ())])
    if unreadable:
        # Else its pipeline is missing from the list, or shown as it was, with no word why
        from chartbook.utils import and_also

        why = unreadable[0][1]  # names the record
        others = f"So are {len(unreadable) - 1} more: `chartbook store verify` names each." if len(unreadable) > 1 else ""
        _say.warning("a snapshot is left out: " + and_also(why, others))
    return manifest, resolved


def _get_pipeline_name(pipeline_manifest):
    """Extract pipeline name from manifest.

    :param pipeline_manifest: The pipeline manifest dict.
    :type pipeline_manifest: dict
    :returns: The pipeline name or 'Unknown'.
    :rtype: str
    """
    return pipeline_manifest.get("project", {}).get("name", "Unknown")


@main.group("index", short_help="Compare the index.json of two builds")
def index_group():
    """Read the index.json a build writes beside the site."""


@index_group.command("diff", short_help="Say what changed between two builds")
@click.argument("before", type=_Path(exists=True))
@click.argument("after", type=_Path(exists=True))
@click.option(
    "--exit-code", is_flag=True, help="Exit 1 when the two differ, as `git diff --exit-code` does"
)
def index_diff(before, after, exit_code):
    """Say what changed between two builds, from their index.json files.

    BEFORE and AFTER are two index.json files, or the folders that hold
    them (the site folder, `docs/`). Records are matched by kind and ID;
    the two are compared as published, so a build directory's index and
    the site's compare as equals, and `generated_at` is ignored.

    \b
    Examples:
        chartbook index diff docs-main/ docs/
        chartbook index diff old.json docs/index.json --exit-code
    """
    from chartbook import indexdiff

    try:
        found = indexdiff.diff(indexdiff.read_index(before), indexdiff.read_index(after))
    except (OSError, ValueError) as e:
        _say.error(_said(e))
        raise SystemExit(2)
    if _answer:
        _answer.index_diff(found.to_dict())
    else:
        click.echo(indexdiff.format_diff(found))
    if exit_code and not found.empty:
        raise SystemExit(1)


def _newest_stored(manifest):
    """The newest snapshot of each pipeline a catalog names with no folder here, with the store it is read from.

    :returns: The store, and by pipeline ID its newest snapshot, None for
        one with none; a store that cannot be read gives None for each.
    """
    pipeline_ids = manifest.get("store_pipelines") or []
    if not pipeline_ids:
        return None, {}
    from chartbook import snapshot
    from chartbook.hubs import said_which, selected_snapshots
    from chartbook.store import StoreError, StoreNotAvailableError, default_store

    try:
        store = manifest.get("stores") or default_store()
        cached = manifest.get("_snapshots")
        if cached is not None and manifest.get("_snapshots_for") is store:
            found, unreadable = cached
        else:
            found, unreadable = snapshot.readable_snapshots(store)
    except StoreNotAvailableError:
        raise
    except (StoreError, OSError, ValueError):
        return None, {pipeline_id: None for pipeline_id in pipeline_ids}
    from chartbook.hubs import read_whole

    whole = read_whole(store, unreadable)
    newest = {}
    for pipeline_id in pipeline_ids:
        selected = selected_snapshots(found, pipeline_id, **said_which(manifest.get("pipeline_notes", {}).get(pipeline_id)), complete=whole)
        newest[pipeline_id] = max(selected, key=lambda t: t.made_at, default=None)
    return store, newest


def _index_once(taken, store) -> tuple:
    """A snapshot's index (:func:`chartbook.snapshot.stored_index`), read once for one command: ``search`` lists the assets and then reads their texts."""
    from chartbook import snapshot

    context = click.get_current_context(silent=True)
    if context is None:
        return snapshot.stored_index(taken, store)
    read = context.find_root().meta.setdefault("chartbook.indexes", {})
    if str(taken.path) not in read:
        read[str(taken.path)] = snapshot.stored_index(taken, store)
    return read[str(taken.path)]


def _say_no_index(pipeline_id, taken, store, *, why=None) -> None:
    """Say, on stderr, that a pipeline's newest snapshot has no index that can be read, and what the listing gives of it then.

    Its assets are listed all the same, from the snapshot's own record,
    which has their IDs and no names: a snapshot with no index still holds
    what it holds, and a listing that left them out said they were gone.
    """
    from chartbook import snapshot

    if taken is None:
        return
    if why is None:
        why = snapshot.stored_index(taken, store)[1]
    if why:
        made = f"{taken.made_at[:10]} {taken.made_at[11:16]} UTC"
        advice = "`chartbook run --check` in the pipeline's folder says what keeps an index from being recorded."
        if why == snapshot.INDEX_NOT_READ:
            name = store.name_of(taken.path) if hasattr(store, "name_of") else None
            why += f" in store {name or _said(store)}"
            advice = "Where the store is a synced folder, the file may still be on its way."
        click.echo(
            f"Note: the index of the newest snapshot of {pipeline_id} ({taken.commit[:7]}, made {made}) {why}, so its "
            f"assets are listed by ID, with no names or descriptions. {advice}",
            err=True,
        )


def _from_the_store(manifest, kinds):
    """The assets of these kinds of each pipeline a catalog names with no folder here, by pipeline ID.

    As the newest snapshot of each in the store lists them, each as
    ``(ID, name)``; its name is plain text, as its owner wrote it.
    At most :data:`chartbook.snapshot.STORED_ASSETS_SHOWN` of each, with how
    many more there are. A store that cannot be read gives none.

    :returns: By pipeline ID, its own name, the assets listed and how many are not.
    """
    from chartbook import snapshot
    from chartbook.identity import plain_line
    from chartbook.refs import parse_asset_ref

    store, newest = _newest_stored(manifest)
    listed = {}
    reading = store.reading() if store is not None else contextlib.nullcontext()
    with reading:
        for pipeline_id, taken in newest.items():
            own = {}
            if taken is not None:
                idx = _index_once(taken, store)
                _say_no_index(pipeline_id, taken, store, why=idx[1])
                assets = snapshot.stored_assets(taken, store, published_only=True, index_records=idx)
                own = snapshot.stored_pipeline_record(taken, store, index_records=idx[0])
            else:
                assets = []
            shown = sorted((a for a in assets if a["kind"] in kinds), key=lambda a: (kinds.index(a["kind"]), a["id"]))
            rows = [(parse_asset_ref(a["id"]).explicit_str(), a["name"] or "") for a in shown]
            listed[pipeline_id] = (
                plain_line(own.get("name"), 200), rows[: snapshot.STORED_ASSETS_SHOWN], max(len(rows) - snapshot.STORED_ASSETS_SHOWN, 0)
            )
    return listed


def _ls_records(manifest, kinds=None):
    """What `chartbook ls --json` prints: a record per pipeline and per asset, every kind, none left out.

    Each is ``{"kind", "id", "name", "description"}``, and an asset's also
    ``"pipeline"``; ``kind`` is ``pipeline`` or an asset's kind
    (``dataframe``, ``chart``, ``model``, ...), and ``id`` is what
    ``chartbook get-docs``, ``data.load`` and the index take. A pipeline
    known from the store alone is described by its newest snapshot's index,
    as its owner wrote it; its records have what they are read from beside
    that: ``"taken"``, the snapshot, ``"store"``, the store's name, and an
    asset's ``"indexed"``, its record in the index.

    :param kinds: Only records of these kinds; every kind if None.
    """
    from chartbook import snapshot
    from chartbook.identity import plain_line
    from chartbook.refs import KIND_TABLES, KINDS, parse_asset_ref

    records = []

    is_catalog = manifest["project"]["type"] == "catalog"

    def declared(pipeline_id, pipeline_manifest):
        project = pipeline_manifest.get("project", {})
        records.append({
            "kind": "pipeline", "id": pipeline_id,
            "name": project.get("name", ""), "description": project.get("description", ""),
        })
        for kind in KINDS:
            for name in sorted(pipeline_manifest.get(KIND_TABLES[kind]) or {}):
                entry = pipeline_manifest[KIND_TABLES[kind]][name]
                if is_catalog and isinstance(entry, dict) and entry.get("publish") is False:
                    continue
                records.append({
                    "kind": kind, "id": f"{pipeline_id}:{kind}/{name}", "pipeline": pipeline_id,
                    "name": entry.get("name", ""), "description": entry.get("description", ""),
                })

    if is_catalog:
        store, newest = _newest_stored(manifest)
        reading = store.reading() if store is not None else contextlib.nullcontext()
        with reading:
            for pipeline_id in sorted([*manifest["pipelines"], *newest]):
                if pipeline_id in manifest["pipelines"]:
                    declared(pipeline_id, manifest["pipelines"][pipeline_id])
                    continue
                taken = newest[pipeline_id]
                if taken is not None:
                    idx = _index_once(taken, store)
                    _say_no_index(pipeline_id, taken, store, why=idx[1])
                    own = snapshot.stored_pipeline_record(taken, store, index_records=idx[0])
                    stored = snapshot.stored_assets(taken, store, published_only=True, index_records=idx)
                    indexed = {one["id"]: one for one in idx[0] or () if isinstance(one, dict) and isinstance(one.get("id"), str)}
                    read_from = {"taken": taken, "store": store.name_of(taken.path) if hasattr(store, "name_of") else None}
                else:
                    own, stored, indexed, read_from = {}, [], {}, {}
                records.append({
                    "kind": "pipeline", "id": pipeline_id,
                    "name": plain_line(own.get("name"), 200), "description": plain_line(own.get("description"), 2000), **read_from,
                })
                for asset in stored:
                    # stored_assets lists only IDs that parse, of the kind the record says
                    parsed_ref = parse_asset_ref(asset["id"])
                    records.append({
                        **asset,
                        "id": parsed_ref.explicit_str(),
                        "kind": parsed_ref.kind,
                        "pipeline": pipeline_id,
                        **read_from,
                        "indexed": indexed.get(asset["id"], {}),
                    })
    else:
        declared(manifest["project"]["id"], manifest)
    return [record for record in records if kinds is None or record["kind"] in kinds]


@main.group(cls=_Ls, invoke_without_command=True, short_help="List the pipelines in your catalog, and what each has")
@click.option("--catalog", type=_Path(), help="Path to catalog.toml")
@click.pass_context
def ls(ctx, catalog):
    """List the pipelines in your catalog, and what each has.

    Under each pipeline is everything it declares: its dataframes, charts,
    tables, notebooks, notes, models, files and claims. A subcommand lists
    one kind, by the full ID that other commands take:
    `acme/rates:dataframe/yields`. In a project, it lists the project's own
    first, as its chartbook.toml has them now.

    With --json, a list for every kind, each asset with its id, kind,
    pipeline, name and description and the newest snapshot it is read from;
    `chartbook ls dataframes --json` has the columns too. The id is what
    `chartbook path`, `chartbook get-docs` and `data.load` take.

    \b
    Examples:
        chartbook ls
        chartbook ls pipelines
        chartbook ls dataframes
        chartbook ls claims
        chartbook ls --json
    """
    ctx.ensure_object(dict)
    ctx.obj["catalog"] = catalog

    if ctx.invoked_subcommand is None:
        if _nothing_yet(catalog):
            _say_nothing_yet()
            return
        manifest, catalog_path = _load_catalog_for_cli(catalog)
        if _answer:
            _answer.listed(catalog_path, _ls_records(manifest))
            return
        listed = _listed(manifest)
        if not listed:
            _say_nothing_listed(manifest, "pipelines")
            return
        for number, (pipeline_id, (name, assets, more)) in enumerate(listed.items()):
            if number:
                click.echo("")
            click.echo(_say.bold(_printable(pipeline_id)) + (f"   {name}" if name and name != pipeline_id else ""))
            # Beneath its pipeline, an asset is named as `chartbook get-docs PIPELINE:…` ends
            for line in _table([(asset.removeprefix(f"{pipeline_id}:"), title) for asset, title in assets], titles=1):
                click.echo(line)
            if more:
                click.echo(f"  and {more} more")


def _listed(manifest, kinds=None) -> dict:
    """What a listing shows, by pipeline ID: its name, the ID and name of each asset, and how many more there are.

    :param kinds: Only the assets of these kinds, in this order; every kind there is if None.
    """
    from chartbook.identity import plain_line
    from chartbook.refs import KIND_TABLES, KINDS

    kinds = kinds or KINDS

    def declared(pipeline_id, own, published_only):
        assets = []
        for kind in kinds:
            entries = own.get(KIND_TABLES[kind])
            for name, entry in sorted(entries.items()) if isinstance(entries, dict) else ():
                entry = entry if isinstance(entry, dict) else {}
                if not (published_only and entry.get("publish") is False):
                    assets.append((f"{pipeline_id}:{kind}/{name}", plain_line(entry.get("name"), 200)))
        return plain_line(own.get("project", {}).get("name"), 200), assets, 0

    if manifest["project"]["type"] != "catalog":
        pipeline_id = manifest["project"]["id"]
        return {pipeline_id: declared(pipeline_id, manifest, False)}
    listed = _from_the_store(manifest, tuple(kind.capitalize() for kind in kinds))
    listed.update((pipeline_id, declared(pipeline_id, own, True)) for pipeline_id, own in manifest["pipelines"].items())
    return dict(sorted(listed.items()))


def _not_all_read(stores, unreadable=()) -> bool:
    """Whether a list with nothing in it may be one of stores that are away, or of records that cannot be read: it is then not said that there is nothing yet."""
    return bool(unreadable) or any(entry.gone_from_here for entry in getattr(stores, "entries", None) or ())


def _no_snapshots_said(names: list) -> str:
    """Of stores that hold no snapshot: that, and that a shared one may not have come whole yet."""
    if len(names) == 1:
        return f"{_printable(names[0])} has no snapshots yet. If it is shared, its sync may not be done."
    return f"{_printable(', '.join(names[:-1]))} and {_printable(names[-1])} have no snapshots yet. If they are shared, their sync may not be done."


def _empty_and_may_be_shared(stores) -> list:
    """The names of a catalog's stores with a folder that is there, but for the one ChartBook makes by itself: asked where no store has a snapshot."""
    from chartbook.catalog_config import made_by_itself
    from chartbook.store import FolderStore

    return [
        entry.name for entry in getattr(stores, "entries", None) or ()
        if isinstance(entry.store, FolderStore) and looking.is_dir(entry.store.root) and not made_by_itself(entry.store.root)
    ]


def _nothing_yet(catalog=None) -> bool:
    """Whether this computer has no catalog, and nothing in its store that one would show: a list is empty then, and no catalog is made, or asked about, to say so.

    :param catalog: The catalog that was named, if any, which there is then.
    """
    from chartbook.config import get_store_url
    from chartbook.multi_store import seen_and_missing
    from chartbook.snapshot import readable_snapshots
    from chartbook.store import FolderStore, StoreError, StoreNotAvailableError, marker_there, store_for_url

    if catalog is not None or _answer or _default_catalog_path() is not None:
        return False
    try:
        store = store_for_url(get_store_url())
        if not isinstance(store, FolderStore) or seen_and_missing(store):
            return False
        if marker_there(store.root):
            return not any(readable_snapshots(store))
        return not looking.exists(store.root) or not any(store.root.iterdir())
    except StoreNotAvailableError:
        raise
    except (ValueError, OSError, StoreError):
        return False  # what is wrong with it is said by making the catalog


def _say_nothing_yet() -> None:
    """What a list says on a computer with nothing to list, and how something gets there."""
    click.echo("There is nothing to list yet. A project is listed once it has a snapshot.")
    _say.to_type("To make one, in the project's folder:", "chartbook snapshot")
    _say.to_type("To list what somebody shares with you, add their folder:", "chartbook store add NAME FOLDER")


def _say_nothing_listed(manifest, what) -> None:
    """That there is nothing to list, and, of a catalog with no pipeline in it, how one gets there."""
    is_catalog = manifest["project"]["type"] == "catalog"
    if is_catalog and not (manifest["pipelines"] or manifest.get("store_pipelines") or manifest.get("_left_out")):
        if _not_all_read(manifest.get("stores"), (manifest.get("_snapshots") or ((), ()))[1]):
            click.echo("No pipelines in what could be read of your stores.")
            return
        click.echo("The catalog has no pipelines yet.")
        empty = _empty_and_may_be_shared(manifest.get("stores"))
        if empty:
            _say.line(_no_snapshots_said(empty))
        _say.to_type("To put one in the catalog, in the pipeline's folder:", "chartbook snapshot")
        return
    click.echo(f"No {'other ' if manifest.get('_left_out') else ''}{what} in " + ("the catalog." if is_catalog else f"{manifest['project']['id']}."))


@ls.command("pipelines", short_help="List the pipelines")
@click.pass_context
def ls_pipelines(ctx):
    """List the pipelines."""
    if _nothing_yet(ctx.obj.get("catalog")):
        _say_nothing_yet()
        return
    manifest, catalog_path = _load_catalog_for_cli(ctx.obj.get("catalog"))
    if _answer:
        _answer.listed(catalog_path, _ls_records(manifest, ("pipeline",)), "pipeline")
        return
    from chartbook.identity import plain_line

    own = manifest["pipelines"] if manifest["project"]["type"] == "catalog" else {manifest["project"]["id"]: manifest}
    # One the store alone has is listed by its ID: its name is in its snapshot, which `chartbook ls` opens and this does not
    listed = {pipeline_id: "" for pipeline_id in manifest.get("store_pipelines") or ()}
    listed.update((pipeline_id, plain_line(one.get("project", {}).get("name"), 200)) for pipeline_id, one in own.items())
    if not listed:
        _say_nothing_listed(manifest, "pipelines")
    for line in _table([(_printable(pipeline_id), name) for pipeline_id, name in sorted(listed.items())], indent=0, titles=1):
        click.echo(line)


#: Beside an asset that `chartbook ls KIND` lists from the project's folder and not from a snapshot
THIS_FOLDER = "this folder"


def _in_no_project() -> bool:
    """Whether the current folder is in no project: none above it either, or a catalog's own folder, which has no assets.

    A ``chartbook.toml`` that is a folder is a project's, damaged: it is
    said, and its assets are not left out without a word.
    """
    from chartbook.errors import ManifestNoFileError, ManifestNotFoundError
    from chartbook.resolve import find_manifest_dir

    try:
        found = find_manifest_dir()
    except ManifestNoFileError as error:
        raise click.ClickException(_said(error)) from None
    except (ManifestNotFoundError, OSError):
        return True
    return not (found / "chartbook.toml").is_file()


def _this_folders(kind, project_dir=None):
    """The assets of a kind that the project here declares now, built or not, in a snapshot or not; None where there is no project.

    The project is the one the current folder is in, or ``--project-dir``,
    which has to be one. Each asset is a record as :func:`_ls_records`
    makes them, with the ``folder`` it is read from and its ``state``:
    ``no data`` for a table that is only shown, which has no value to cite.

    :returns: The pipeline's ID and its records, or None.
    """
    from chartbook import hashing
    from chartbook.identity import plain_line
    from chartbook.manifest import load_manifest
    from chartbook.refs import KIND_TABLES

    if project_dir is None and _in_no_project():
        return None
    base = _enclosing_project(project_dir, say=False)
    try:
        manifest = load_manifest(base_dir=base)
    except (FileNotFoundError, ValueError, OSError) as error:
        raise click.ClickException(_said(error)) from None
    if manifest["project"]["type"] == "catalog":
        return None
    _enclosing_project(project_dir)  # says which folder, where it is above this one
    pipeline_id = manifest["project"]["id"]
    declared = manifest.get(KIND_TABLES[kind])
    records = []
    for name, entry in sorted(declared.items()) if isinstance(declared, dict) else ():
        entry = entry if isinstance(entry, dict) else {}
        state, content_hash = "no data" if kind == "table" and hashing.table_data_format(entry) == "display" else "", None
        if kind in ("claim", "table") and not state:
            with contextlib.suppress(OSError, ValueError):
                content_hash = (hashing.hash_claim if kind == "claim" else hashing.hash_table)(entry, base)[1].content_hash
        records.append({
            "kind": kind, "id": f"{pipeline_id}:{kind}/{name}", "pipeline": pipeline_id, "name": plain_line(entry.get("name"), 200),
            "description": plain_line(entry.get("description"), 2000), "folder": base, "indexed": {"content_hash": content_hash}, "state": state,
        })
    return pipeline_id, records


def _list_assets(ctx, kind, project_dir=None) -> None:
    """One line for each asset of a kind, by its full ID: what `chartbook ls dataframes`, `chartbook ls claims` and the rest print.

    The catalog's, by the newest snapshot of each pipeline. In a project,
    its own come first, as its ``chartbook.toml`` declares them now, each
    marked :data:`THIS_FOLDER`: they stand for that pipeline, whose
    snapshot may be older than the folder, or not there yet.
    """
    here = _this_folders(kind, project_dir)
    own_id, own = here if here is not None else (None, [])
    catalog_arg = ctx.obj.get("catalog")
    nothing_yet = _nothing_yet(catalog_arg)
    if nothing_yet and here is None:
        _say_nothing_yet()
        return
    if nothing_yet or here is not None and catalog_arg is None and _catalog_or_make_one(required=False) is None:
        manifest, catalog_path = None, None  # no catalog, and none wanted: the project's own are all there is to list
    else:
        manifest, catalog_path = _load_catalog_for_cli(catalog_arg)
    if _answer:
        others = [record for record in _ls_records(manifest, (kind,)) if record["pipeline"] != own_id] if manifest is not None else []
        _answer.listed(catalog_path, [*own, *others], kind, pipeline=own_id)
        return
    listed = _listed(manifest, (kind,)) if manifest is not None else {}
    listed.pop(own_id, None)
    # As the audit names them: this folder's own by KIND/NAME, which its commands take, and another pipeline's by its full ID
    assets = [(record["id"].partition(":")[2], record["name"], ", ".join(word for word in (THIS_FOLDER, record["state"]) if word)) for record in own]
    assets += [(asset, title) for _, others, _ in listed.values() for asset, title in others]
    if not assets:
        if here is None:
            _say_nothing_listed(manifest, f"{kind}s")
        else:
            # Stores that are away, or records that cannot be read, may have some: it is not said that the catalog has none
            partly = manifest is not None and _not_all_read(manifest.get("stores"), (manifest.get("_snapshots") or ((), ()))[1])
            rest = "" if manifest is None else " or in what could be read of your stores" if partly else " or in the catalog"
            click.echo(f"No {kind}s in {_printable(own_id)} ({THIS_FOLDER}){rest}.")
    for line in _table(assets, indent=0, titles=1):
        click.echo(line)
    for pipeline_id, (_, _, more) in listed.items():
        if more:
            click.echo(f"and {more} more of {_printable(pipeline_id)}")


def _ls_of(kind: str) -> None:
    """`chartbook ls KINDs`: the same command for every kind there is, so that none lists another place than the rest."""

    @ls.command(
        f"{kind}s", short_help=f"List the {kind}s of every pipeline",
        help=f"""List the {kind}s of every pipeline in the catalog, by the full ID that other commands take.

        Each pipeline's are those of its newest snapshot. In a project, its
        own come first, as its chartbook.toml declares them now, whether or
        not a snapshot has them yet, each by its {kind.upper()}/NAME, as the
        project's commands take it, and marked `{THIS_FOLDER}`; they stand
        for that pipeline in the list.

        With --json, `pipeline` is the project's pipeline, and each of its
        own has the `folder` it is declared in, where one read from a
        snapshot has its `commit`, `made_at` and `store`.
        """,
    )
    @click.option("--project-dir", type=_Path(), default=None, help="The project whose own are listed first (default: the one the current folder is in, if any)")
    @click.pass_context
    def of_a_kind(ctx, project_dir):
        _list_assets(ctx, kind, project_dir)


def _ls_of_every_kind() -> None:
    from chartbook.refs import KINDS

    for kind in KINDS:
        _ls_of(kind)


_ls_of_every_kind()


def _of_the_newest_snapshots(manifest, site_records: list) -> list:
    """The records of a site built earlier that still say what a catalog's newest snapshots do, and for each pipeline snapshotted since, those of its newest snapshot's own index.

    ``search`` reads its texts from the site's index, one file, and a site
    is as old as its build: it found a claim by a number that had been
    changed, and printed it. Only for a pipeline whose newest snapshot is
    not the site's is the snapshot's index read from the store.
    """
    if manifest["project"]["type"] != "catalog":
        return site_records
    store, newest = _newest_stored(manifest)
    shown = {
        r["id"]: {(one.get("commit"), one.get("made_at")) for one in (r.get("snapshots") or [])[:1] if isinstance(one, dict)}
        for r in site_records if r.get("kind") == "Pipeline" and isinstance(r.get("id"), str)
    }
    since = {
        pipeline_id: taken for pipeline_id, taken in newest.items()
        if taken is not None and (taken.commit, taken.made_at) not in shown.get(pipeline_id, set())
    }
    if not since:
        return site_records
    documents: dict = {}  # where each snapshot keeps its documents, asked once for all its assets
    kept = [r for r in site_records if (r.get("id") if r.get("kind") == "Pipeline" else r.get("pipeline")) not in since]
    with store.reading() if store is not None else contextlib.nullcontext():
        for pipeline_id, taken in since.items():
            own = [r for r in _index_once(taken, store)[0] if isinstance(r, dict) and isinstance(r.get("id"), str)]
            kept += [_with_its_write_up(_of_plain_types(r), taken, store, documents) for r in own if r.get("pipeline") == pipeline_id or r["id"] == pipeline_id]
    unread = [pipeline_id for pipeline_id, taken in since.items() if documents.get(str(taken.path)) == {}]
    if unread:
        shown = ", ".join(unread[:5]) + (f" and {len(unread) - 5} more" if len(unread) > 5 else "")
        click.echo(
            f"note: the write-ups of {shown} are not searched: a file of them is missing from the store. "
            f"If a sync is still running, wait for it; `chartbook store verify` names each file.", err=True,
        )
    return kept


def _with_its_write_up(record: dict, taken, store, documents: dict) -> dict:
    """A snapshot's record with the text of its write-up, which its index names by the file."""
    from chartbook.hubs import _write_up

    text = "" if record.get("docs_text") else _write_up(record, taken, store, documents)
    return {**record, "docs_text": text} if text else record


def _write_up_in(folder, named: str) -> str:
    """The text of a write-up by its path in a project's folder; empty where it is not a plain file inside it, or is longer than a page shows.

    A folder that someone else made is searched too, trusted or not, and its
    path could name a file of yours, or a pipe that never ends.
    """
    from pathlib import Path

    from chartbook.hashing import escapes
    from chartbook.hubs import WRITE_UP_LIMIT
    from chartbook.snapshot import _read_regular_file, safe_relative

    path = safe_relative(named)
    if path is None or escapes(Path(folder) / path, Path(folder)) is not None:
        return ""
    with contextlib.suppress(OSError, ValueError):
        return _read_regular_file(Path(folder) / path, WRITE_UP_LIMIT * 4).decode("utf-8")
    return ""


def _table_in(folder, entry: dict) -> "dict | None":
    """A table's columns and rows, by its entry in a project's folder, where its data is a CSV with a key; else None."""
    from chartbook import hashing
    from chartbook.claims import parse_csv_payload

    keys = entry.get("key_cols") or ([entry["key_col"]] if isinstance(entry.get("key_col"), str) else None)
    named = hashing.table_data_file(entry)
    text = _write_up_in(folder, named) if keys and named and named.lower().endswith(".csv") else ""
    if text:
        with contextlib.suppress(ValueError):
            return parse_csv_payload(text.encode("utf-8"), keys, where=named, warn_size=False).to_index_dict()
    return None


def _with_the_sites_words(index: dict, site_file) -> "list | None":
    """The records of a site's index, each with the words its pages show, which a React site keeps in ``site.js`` and not in its index: its write-up, its pages, the text of its table, the links of its sources (a series code is in one). None where that file is not there or cannot be read."""

    from chartbook import chartwords

    records = [r for r in index.get("records") or [] if isinstance(r, dict)]
    with contextlib.suppress(OSError, ValueError, AttributeError, TypeError, KeyError, RecursionError):
        text = site_file.read_text(encoding="utf-8")
        site = jsonfile.loads(text[text.index("{"):].rstrip().removesuffix(";"))
        shown = {view["id"]: view for view in site["records"] if isinstance(view, dict) and isinstance(view.get("id"), str)}
        words = ("docs_text", "body", "search_text", "pages", "table", "values", "sources", "providers", "provider_links", "maintainer", "contributors", *chartwords.FIELDS)
        return [{**r, **{k: v for k in words if (v := shown.get(r.get("id"), {}).get(k)) and not r.get(k)}} for r in records]
    return None


def _of_plain_types(record: dict) -> dict:
    """A stored record without the fields ``search`` reads that are not of the type an index has: others can write to a store."""
    types = {"docs_text": str, "body": str, "search_text": str, "collection": str, "format": str, "pages": dict, "tags": list, "location": dict, "docs": dict, "columns": list, "values": dict,
             "table": dict, "maintainer": str, "contributors": list, "sources": list, "providers": list, "provider_links": list,
             "caption": str, "lines": list, "bands": list, "traces": list}
    kept = {k: v for k, v in record.items() if k not in types or isinstance(v, types[k])}
    if "columns" in kept:
        kept["columns"] = [column for column in kept["columns"] if isinstance(column, dict)]
    if "tags" in kept:
        kept["tags"] = [tag for tag in kept["tags"] if isinstance(tag, str)]
    return kept


def _search_records_from_manifest(manifest, base_dir=None):
    """Collect searchable records from a catalog or pipeline manifest, enriched with tags and built full-text."""
    from pathlib import Path

    from chartbook import chartwords, tomlfile
    from chartbook.refs import KIND_TABLES

    records = _ls_records(manifest)
    by_id = {r["id"]: r for r in records}

    def _enrich_declared(pipeline_id, pipeline_manifest, folder=None):
        whole = by_id.get(pipeline_id)
        if whole is not None:
            whole.update({k: v for k in ("maintainer", "contributors") if (v := (pipeline_manifest.get("project") or {}).get(k))})
        for kind, table in KIND_TABLES.items():
            for name, entry in (pipeline_manifest.get(table) or {}).items():
                if not isinstance(entry, dict):
                    continue
                rec = by_id.get(f"{pipeline_id}:{kind}/{name}")
                if rec is not None:
                    # As the manifest has it now, before anything a site built earlier says
                    for field, key in (("body", "body"), ("docs_text", "docs")):
                        if isinstance(entry.get(key), str) and entry[key].strip():
                            rec[field] = entry[key]
                    if folder is not None and not rec.get("docs_text") and isinstance(entry.get("docs_path"), str) and entry["docs_path"].strip():
                        rec["docs_text"] = _write_up_in(folder, entry["docs_path"])
                    rec.update({k: entry[k] for k in ("sources", "providers", "provider_links") if entry.get(k)})
                    if kind == "chart":
                        rec.update({**chartwords.shown_of(entry), **({"caption": entry["caption"]} if isinstance(entry.get("caption"), str) else {})})
                    if kind == "table" and folder is not None and (rows := _table_in(folder, entry)):
                        rec["table"] = rows
                    if kind in ("claim", "table"):
                        # The keys of its values, which it is found by: written in the manifest, or in its file of values
                        values = entry.get("data") if isinstance(entry.get("data"), dict) else entry.get("values")
                        if not isinstance(values, dict) and folder is not None and isinstance(entry.get("data_path"), str) and entry["data_path"].lower().endswith((".toml", ".json")):
                            with contextlib.suppress(ValueError):
                                text = _write_up_in(folder, entry["data_path"])
                                values = jsonfile.loads(text) if entry["data_path"].lower().endswith(".json") else tomlfile.loads(text)
                        if isinstance(values, dict) and values:
                            rec["values"] = values
                    if not rec.get("tags"):
                        tags = list(entry.get("tags") or entry.get("topic_tags") or [])
                        if tags:
                            rec["tags"] = tags
                    if kind in ("note", "notebook"):
                        if isinstance(entry.get("collection"), str) and entry["collection"].strip():
                            rec["collection"] = entry["collection"].strip()
                        if entry.get("lead") is True:
                            rec["lead"] = True
                        if isinstance(entry.get("path"), str) and entry["path"].strip():
                            rec.setdefault("location", {"path": entry["path"].strip()})

    if manifest["project"]["type"] == "catalog":
        for pipeline_id, pipeline_manifest in (manifest.get("pipelines") or {}).items():
            _enrich_declared(pipeline_id, pipeline_manifest)
    else:
        _enrich_declared(manifest["project"]["id"], manifest, base_dir)

    if base_dir is not None:
        from chartbook.refs import parse_asset_ref

        index_file = Path(base_dir) / "docs" / "index.json"
        site_records = []
        with contextlib.suppress(OSError, ValueError, AttributeError):
            index = jsonfile.loads(index_file.read_text(encoding="utf-8"))
            found = _with_the_sites_words(index, index_file.with_name("site.js"))
            if found is not None:
                site_records = found
            elif manifest["project"]["type"] != "catalog":
                site_records = [r for r in index.get("records") or [] if isinstance(r, dict)]
            # Else a Sphinx or MkDocs site, whose index has no words of write-ups, or one cut short: the snapshots have them
        site_records = _of_the_newest_snapshots(manifest, site_records)
        if site_records:
            try:
                for entry in site_records:
                    eid = entry.get("id")
                    if not eid:
                        continue
                    if entry.get("kind") == "Chart" and "lines" not in entry:
                        entry = {**entry, **chartwords.shown_of(entry)}  # of a snapshot's own index, which has its entry
                    rec = by_id.get(eid)
                    if rec is None and entry.get("kind") != "Pipeline":
                        try:
                            rec = by_id.get(parse_asset_ref(eid).explicit_str())
                        except ValueError:
                            rec = None
                    if rec is None:
                        continue
                    for field in ("docs_text", "body", "search_text", "pages", "collection", "lead", "order", "format", "location", "columns", "values", "table", "maintainer", "contributors", "sources", "providers", "provider_links", *chartwords.FIELDS):
                        if entry.get(field) and not rec.get(field):
                            rec[field] = entry[field]
                    docs_obj = entry.get("docs")
                    if isinstance(docs_obj, dict) and isinstance(docs_obj.get("text"), str) and docs_obj["text"] and not rec.get("docs_text"):
                        rec["docs_text"] = docs_obj["text"]
                    if entry.get("tags") and not rec.get("tags"):
                        rec["tags"] = list(entry["tags"])
            except (OSError, ValueError):
                pass
    return records


@main.command("search", short_help="Search the catalog, or this project")
@click.argument("query", nargs=-1)
@click.option(
    "-t",
    "--type",
    "kinds",
    multiple=True,
    help="Filter by asset type (chart, data/dataframe, note, table, claim, model, notebook, file, pipeline). Repeatable.",
)
@click.option(
    "-p",
    "--pipeline",
    "pipelines",
    multiple=True,
    help="Filter by pipeline ID or short name. Repeatable.",
)
@click.option("--tag", "tags", multiple=True, help="Filter by tag. Repeatable.")
@click.option(
    "--sort",
    type=click.Choice(["relevance", "name"], case_sensitive=False),
    default="relevance",
    help="Sort results by relevance (default) or name.",
)
@click.option(
    "-n",
    "--limit",
    type=int,
    default=25,
    show_default=True,
    help="Maximum number of results to show (0 for all).",
)
@click.option("--catalog", type=_Path(), default=None, help="Path to catalog.toml.")
@click.option(
    "--project-dir",
    type=_Path(),
    default=None,
    help="Search a single local pipeline directory instead of the catalog.",
)
def search_cmd(query, kinds, pipelines, tags, sort, limit, catalog, project_dir):
    """Search the names, the texts and the tags of the assets of the catalog, or of one pipeline.

    QUERY is the words to look for; without any, everything that the filters
    let through.

    Finds what the site's search finds, in its order: names first, then what
    a claim says (its body, and the keys of its values), then tags,
    descriptions, IDs, a dataset's columns, a table's rows and columns, the
    sources (`H.15`, or a series code such as `DGS10`), the maintainer and
    the words of write-ups, with filters by asset type, pipeline and tag.
    Several words are found in any order, with quotes around them or
    without, each where it starts a word, and a word typed with a hyphen is
    found written with an underscore or a space: `ten-year` finds the key
    `ten_year`. Letters may be left out of a name (`cyc` finds Current
    Yield Curve); a word with a wrong letter, or two in the wrong order, is
    not found.

    The words are those of the site as it was last built, and, for a
    pipeline snapshotted since, those of its newest snapshot.

    \b
    Examples:
        chartbook search "capex" --type claim
        chartbook search --type data --pipeline edgar_fundamentals
        chartbook search cpi inflation --tag Macro --json
    """
    from pathlib import Path
    from chartbook.manifest import load_manifest

    query = " ".join(query)  # `search term premium` is `search "term premium"`
    from chartbook.search import search_records, tags_in_other_capitals

    if project_dir is not None:
        base_dir = Path(resolve_project_dir(project_dir))
        try:
            manifest = load_manifest(base_dir=base_dir)
        except (ValueError, OSError) as e:
            _say.error(_said(e))
            raise SystemExit(1)
    else:
        manifest, catalog_path = _load_catalog_for_cli(catalog)
        base_dir = catalog_path.parent

    from chartbook.search import _KIND_ALIASES, normalize_kind

    unknown = [kind for kind in kinds if normalize_kind(kind) not in set(_KIND_ALIASES.values())]
    if unknown:
        raise click.UsageError(
            f"There is no type {unknown[0]!r}. The types are: chart, data (or dataframe), note, note_collection, table, claim, model, "
            f"notebook, file, pipeline."
        )
    try:
        records = _search_records_from_manifest(manifest, base_dir=base_dir)
    except (ValueError, OSError) as e:  # two repositories with one ID, as `chartbook ls` says it
        _say.error(_said(e))
        raise SystemExit(1)
    from chartbook.identity import plain_line

    res = search_records(
        records,
        query=query,
        kinds=kinds,
        pipelines=pipelines,
        tags=tags,
        sort=sort,
    )
    items = res["items"]
    shown = items if limit <= 0 else items[:limit]
    for tag, found in tags_in_other_capitals(records, tags).items():
        there = any(tag == str(t).strip() for record in records for t in (record.get("tags") or []))
        said = f"These are the assets with the tag {tag!r}. There is also" if there else f"No asset has the tag {tag!r}. There is"
        click.echo(f"{said} {' and '.join(repr(t) for t in found)}: a tag's capitals count.", err=True)

    if _answer:
        _answer.searched(query, res, shown)
        return

    if not shown:
        click.echo(f"Nothing matches {query!r}." if query else "Nothing matches.")
        return

    # What each is called and the ID to copy, and under it the words that were found
    wide = _say.columns() or _say.WIDEST
    for rec in shown:
        rec_id, name = plain_line(rec["id"]), plain_line(rec["name"] or "")  # a store's words can hold a terminal's codes
        click.echo(_say.bold(rec_id) + (f"   {name}" if name and name != rec_id else ""))
        tags = plain_line(" ".join(f"#{t}" for t in (rec.get("tags") or [])[:4]))
        detail = plain_line(rec.get("snippet") or rec.get("description") or "")
        room = max(wide - 2 - (len(tags) + 3 if tags else 0), 20)
        detail = _say.cut(detail, room)
        if detail or tags:
            click.echo("  " + detail + ("   " if detail and tags else "") + (_say.dim(tags) if tags else ""))
    if len(shown) < res["total"]:
        click.echo(f"{len(shown)} of {_counted(res['total'], 'match', 'matches')}. `--limit 0` shows them all.")


# =============================================================================
# catalog command group - Manage the catalog
# =============================================================================






def _load_raw_catalog(catalog_toml_path):
    """Load a catalog TOML file without full manifest processing.

    :param catalog_toml_path: Path to the catalog's catalog.toml.
    :type catalog_toml_path: Path
    :returns: The raw catalog dictionary.
    :rtype: dict
    :raises click.UsageError: If the file is not a catalog-type manifest.
    :raises ValueError: If it is not TOML; the message names the file.
    """
    from chartbook import tomlfile
    from chartbook.manifest import detect_v1_format, resolve_project_type

    try:
        data = tomlfile.read(catalog_toml_path)
    except tomlfile.TOMLDecodeError as error:  # which names no file
        raise ValueError(f"{catalog_toml_path} is not valid TOML: {error}") from None
    if detect_v1_format(data):
        from chartbook.upgrade import upgrade_said

        raise click.UsageError(
            f"{catalog_toml_path} uses the old v1 format. "
            f"{upgrade_said(catalog_toml_path.parent)}"
        )
    if catalog_toml_path.name == "catalog.toml":
        project = data.get("project")
        if project is not None and not isinstance(project, dict):
            raise click.ClickException(f"{catalog_toml_path}: [project] must be a table")
        data.setdefault("project", {}).setdefault("type", "catalog")
    try:
        config_type = resolve_project_type(data, source=str(catalog_toml_path))
    except ValueError as error:  # a requirement this ChartBook does not meet, or a type it cannot tell
        raise click.ClickException(str(error)) from None
    if config_type != "catalog":
        raise click.UsageError(
            f"{catalog_toml_path} is not a catalog (type={config_type!r})"
        )
    data.setdefault("pipelines", {})
    return data












def _catalog_or_make_one(required=True, ask=True):
    """The catalog this machine uses, made over its store if there is none yet.

    By default a store and a catalog are one unit, so the first command
    that needs the catalog makes it, `~/.chartbook/catalog.toml`, listing
    the machine's store and nothing else. At a terminal it asks first, and
    Enter says yes; a script, a pipe or CI gets it made and told so on
    stderr, since nothing is lost by making it. A catalog the settings
    name is used as it is.

    :param required: Whether the command cannot go on without one: a
        refusal then stops it with the commands that make or name one.
        Otherwise a refusal returns None.
    :returns: The catalog's path; None when it was declined and not required.
    """
    path = _default_catalog_path()
    if path is not None:
        return path
    from chartbook.config import get_store_url, make_default_catalog, shown_store_url

    def _handle_catalog_error(e: Exception):
        if not required:
            if not isinstance(e, PermissionError):
                _say.note(f"no catalog to show it in: {_said(e)}")
            return None
        _say.error(_said(e))
        raise SystemExit(1)

    def _later() -> None:
        _say.to_type("To make one later:", "chartbook catalog init", err=True)

    try:
        store = shown_store_url(get_store_url())
    except (ValueError, OSError) as e:
        return _handle_catalog_error(e)
    if ask and _answer is None and _can_ask():
        click.echo("You have no catalog yet, the site that shows your snapshots.", err=True)
        try:
            agreed = _confirm(f"Make one for your store at {_near(store)}?", default=True)
        except click.Abort:  # Ctrl-C, or the end of input
            if not required:
                click.echo("", err=True)
                return _later()
            raise
        if not agreed:
            if not required:
                return _later()
            click.echo(
                "Run `chartbook catalog init` to make one, or `chartbook config` to point at one you have.",
                err=True,
            )
            raise SystemExit(1)
        try:
            path, _ = make_default_catalog()
        except (ValueError, OSError) as e:
            return _handle_catalog_error(e)
        click.echo(f"Made {_near(path)}.", err=True)
        return path
    from chartbook.config import said_catalog_made

    try:
        path, made = make_default_catalog()
    except (ValueError, OSError) as e:
        return _handle_catalog_error(e)
    if made:
        click.echo(said_catalog_made(path), err=True)
    return path


def _say_another_repository_claims(report) -> None:
    """After a snapshot, say that the store holds its pipeline's ID from another repository too, and what that means.

    One ID is one pipeline, and a repository with no remote is told from
    another by its first commit alone. So a snapshot made after the first
    commit was amended, after a new ``git init``, or in another folder of
    the same name, is of another repository: from then on a catalog stops
    on the ID until it is told which is meant, and a first pin of it does.
    Said here, where it begins, with the line that settles it.

    Once the catalog says which repository the ID means, nothing is said
    of a snapshot made in that one. One made in another (the first commit
    amended a second time) is said louder: the catalog names a repository
    that is not this snapshot's, so the snapshot is in the store and
    nothing shows it or takes it, until the catalog's line is changed to
    the one printed. Nothing here fails the command: the snapshot is made.

    The store is asked nothing here. Which repositories the ID's
    snapshots were made in is what the making of the snapshot found, of
    this pipeline's records alone (:attr:`chartbook.snapshot.SnapshotReport.repositories`):
    a store may be a synced folder, and a pass over every record of it
    after each snapshot was hundreds of questions to it.
    """
    from chartbook import snapshot
    from chartbook.hubs import said_which
    from chartbook.identity import repository_key

    taken, theirs = report.snapshot, list(getattr(report, "repositories", None) or [])
    keys = snapshot.identity_keys(taken)
    mine = next((one for one in theirs if one["keys"] & keys), None)
    if mine is None:
        return  # a snapshot that names no repository: there is no line that names its own
    try:
        catalog = _default_catalog_path()
        named = {}
        if catalog is not None and catalog.is_file() and catalog.name == "catalog.toml":
            from chartbook import tomlfile

            notes = tomlfile.read(catalog).get("pipelines")
            named = {k: v for k, v in said_which(notes.get(taken.pipeline) if isinstance(notes, dict) else None).items() if isinstance(v, str) and v}
    except (ValueError, OSError, click.ClickException):
        return
    if named:
        if ("address", repository_key(named.get("repository"))) in mine["keys"] or ("first", named.get("first_commit")) in mine["keys"]:
            return  # the catalog says which, and it is this snapshot's
    elif len(theirs) < 2:
        return
    file = _near(catalog) if catalog else "catalog.toml"
    if named:
        was = next(f'{key} = "{value}"' for key, value in named.items())
        _say.warning(
            f"nothing shows this snapshot or takes it: the catalog says that {taken.pipeline} is another project.\n"
            f"{file} has {was}. This one: {snapshot.said_of_claiming(mine)}.\n"
            + _say.then("If it is the same pipeline (its first commit amended, or a new `git init`), write there, and in the [dependencies] entry of each "
                        "pipeline that reads it:", mine["line"])
            + "\nIf it is another pipeline, give it an ID of its own: [project] id in its chartbook.toml."
        )
        return
    others = [one for one in theirs if one is not mine]
    heading = f'[pipelines."{taken.pipeline}"]'
    _say.warning(
        f"{len(theirs)} projects have the ID {taken.pipeline} now: this one, and "
        + "; ".join(snapshot.said_of_claiming(one) for one in others)
        + ".\nUntil the catalog says which is meant, no listing shows it, and it cannot be pinned for the first time.\n"
        + _say.then(f"If they are one pipeline (its first commit amended, or a new `git init`), write in {file}:", heading, mine["line"])
        + "\nIf they are two, give this one an ID of its own for its next snapshot, [project] id in its chartbook.toml, and "
        + _say.then(f"write in {file}:", heading, others[0]["line"])
    )


def _say_where_a_snapshot_shows(first=False):
    """After a snapshot, make the catalog that shows it if there is none yet (asking at a terminal), and say how to see it.

    Said once there is a catalog to see it in: the line that opens one is
    no line for whoever answered that they want none.

    The snapshot is made: nothing here fails the command. A catalog that
    cannot be read (an old one, wanting `catalog migrate`) is said, as a
    note.

    :param first: Whether it is the first of its pipeline, on which nothing depends yet: whoever made it wants to see it.
    """
    try:
        had = _default_catalog_path() is not None
        if (had and first) or (not had and _catalog_or_make_one(required=False) is not None):
            # Of a catalog that was made besides, where that is said: what a command answers with stays its own (--complete ends with a folder)
            _say.to_type("To see it in your catalog:", "chartbook catalog open", err=not first)
    except click.ClickException as error:
        _say.note(f"no catalog to show it in: {error.format_message()}")
    except PermissionError:
        pass


def _resolve_catalog_toml_path(catalog_path):
    """Resolve the catalog TOML path from an option or global settings.

    :param catalog_path: Optional explicit path to catalog catalog.toml.
    :type catalog_path: str or Path, optional
    :returns: The resolved path to the catalog's catalog.toml.
    :rtype: Path
    :raises SystemExit: If no catalog is configured.
    """
    from chartbook.resolve import resolve_catalog_path as _resolve_catalog_path

    if catalog_path is None:
        _catalog_or_make_one()
    try:
        return _resolve_catalog_path(catalog_path)
    except ValueError as error:  # the settings file that names the default catalog is faulty
        raise click.ClickException(str(error)) from None


@main.group(cls=_Catalog, short_help="Build and open the catalog of every snapshot")
def catalog():
    """Manage the chartbook catalog."""
    pass


@catalog.command("init", short_help="Make your catalog, ~/.chartbook/catalog.toml")
@click.option("--title", default="My Catalog", show_default=True, help="The catalog site's title")
def catalog_init(title):
    """Make this machine's catalog, ~/.chartbook/catalog.toml, over its store.

    By default a store and a catalog are one unit: the first command that
    needs the catalog (`chartbook ls`, `catalog build`, a snapshot) makes
    this one for you. This makes it ahead of time, or with a title. A
    pipeline enters it when its owner runs `chartbook snapshot`; other
    stores join it with `chartbook store add`.
    """
    from chartbook.check import site_writer
    from chartbook.conf_validation import SiteConfig
    from chartbook.config import create_global_catalog, get_global_catalog_path, said_catalog_made
    from chartbook.errors import ValidationError

    # The title is the site's name, which is written into its configuration: one a build would
    # refuse is refused here, with the same rule, and not after a catalog was made that cannot be built
    try:
        SiteConfig(title=title, author="", copyright="", sphinx_theme="pydata_sphinx_theme", writer=site_writer())
    except ValidationError as error:
        raise click.BadParameter(f"{error}: {title!r}. {error.hint}", param_hint="'--title'") from None

    # The settings may name one, and an old ~/.chartbook/chartbook.toml wants `catalog migrate`
    named = _default_catalog_path()
    if named is not None and named.is_file():
        click.echo(f"There is a catalog already: {_near(named)}")
        if _answer:
            _answer.give(catalog=named, made=False)
        return
    try:
        catalog_path = create_global_catalog(title=title)
    except FileExistsError:  # this machine's own, where the settings name another that is not there
        click.echo(f"There is a catalog already: {_near(get_global_catalog_path())}")
        if _answer:
            _answer.give(catalog=get_global_catalog_path(), made=False)
        return
    except (ValueError, OSError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    click.echo(said_catalog_made(catalog_path))
    _say.to_type("To build its site:", "chartbook catalog build")
    if _answer:
        _answer.give(catalog=catalog_path, made=True)


def _set_pipeline_disabled(pipeline_id, catalog_path, disabled):
    """Set or clear the flag (:func:`_set_disabled_now`), one edit of the catalog at a time: two at once would each keep only their own."""
    from chartbook.lock import _one_at_a_time

    with _one_at_a_time(_resolve_catalog_toml_path(catalog_path)):
        _set_disabled_now(pipeline_id, catalog_path, disabled)


def _held_by_no_store(pipeline_id, catalog_toml) -> bool:
    """Whether the stores of a catalog can all be read and none has a pipeline of this ID.

    :raises ValueError: If one has a pipeline that this is the name part of, or that differs by letter case: hiding
        nothing, and saying it was hidden, left it in the catalog.
    """
    from chartbook.hubs import to_leave_out
    from chartbook.identity import in_another_case
    from chartbook.multi_store import Stores
    from chartbook.snapshot import readable_snapshots
    from chartbook.store import StoreError

    stores = Stores.configured(catalog_toml)
    if not stores.entries or any(entry.gone_from_here for entry in stores.entries):
        return False  # it may be in one that cannot be read now
    try:
        held = sorted({taken.pipeline for taken in readable_snapshots(stores)[0]})
    except (StoreError, OSError):
        return False
    if pipeline_id in held:
        return False
    meant = [one for one in held if one.rsplit("/", 1)[-1] == pipeline_id] or [one for one in [in_another_case(held, pipeline_id)] if one]
    if meant:
        raise ValueError(
            f"No store of this catalog has a pipeline called {pipeline_id}. It has {', '.join(meant)}:\n"
            f"  {to_leave_out(meant[0], catalog_toml)}\nNothing was changed."
        )
    return True


def _set_disabled_now(pipeline_id, catalog_path, disabled):
    """Set or clear the disabled flag on a pipeline in the catalog.

    :param pipeline_id: The pipeline key in the catalog.
    :type pipeline_id: str
    :param catalog_path: Optional explicit path to catalog catalog.toml.
    :type catalog_path: str or Path, optional
    :param disabled: Whether to disable (True) or enable (False) the pipeline.
    :type disabled: bool
    """


    catalog_toml = _resolve_catalog_toml_path(catalog_path)
    if not catalog_toml.is_file():
        raise click.ClickException(
            f"There is no catalog at {catalog_toml}. `chartbook catalog init` makes this machine's own; "
            f"`--catalog` names another."
        )
    try:
        _load_raw_catalog(catalog_toml)
    except (ValueError, OSError) as error:
        raise click.ClickException(str(error)) from None
    if catalog_toml.name == "catalog.toml":
        import tomlkit
        from chartbook.identity import validate_pipeline_id
        from chartbook.lock import _write_in_its_place
        try:
            validate_pipeline_id(pipeline_id)
            from chartbook import tomlfile

            document = tomlfile.parse_for_edit(catalog_toml)
            unheld = False
            if disabled:
                unheld = _held_by_no_store(pipeline_id, catalog_toml)
                notes = document.setdefault("pipelines", tomlkit.table())
                if not isinstance(notes, dict):
                    raise ValueError(f"{catalog_toml}: [pipelines] must be a table.")
                note = notes.setdefault(pipeline_id, tomlkit.table())
                if not isinstance(note, dict):
                    raise ValueError(f"{catalog_toml}: [pipelines.{pipeline_id!r}] must be a table.")
                changed = note.get("disabled") is not True
                note["disabled"] = True
                _write_in_its_place(catalog_toml, tomlkit.dumps(document))
            else:
                notes = document.get("pipelines")
                if notes is not None and not isinstance(notes, dict):
                    raise ValueError(f"{catalog_toml}: [pipelines] must be a table.")
                noted = (notes or {}).get(pipeline_id)
                if noted is None or (isinstance(noted, dict) and not noted.get("disabled")):
                    click.echo(f"{pipeline_id} is in the catalog already.")
                    if _answer:
                        _answer.give(catalog=catalog_toml, pipeline=pipeline_id, disabled=False, changed=False)
                    return
                changed = True
                if isinstance(notes, dict) and pipeline_id in notes:
                    note = notes[pipeline_id]
                    if not isinstance(note, dict):
                        raise ValueError(f"{catalog_toml}: [pipelines.{pipeline_id!r}] must be a table.")
                    if "disabled" in note:
                        note.pop("disabled", None)
                        _write_in_its_place(catalog_toml, tomlkit.dumps(document))
        except (ValueError, OSError) as error:
            raise click.ClickException(str(error)) from None
        click.echo(f"{pipeline_id} is {'left out of' if disabled else 'in'} the catalog now ({_near(catalog_toml)}).")
        if disabled and unheld:
            _say.note(f"no store of the catalog has a pipeline {pipeline_id}, so this hides nothing now.")
        if _answer:
            _answer.give(catalog=catalog_toml, pipeline=pipeline_id, disabled=disabled, changed=changed)
        return

    raise click.ClickException(f"{catalog_toml} is an old catalog. Run `chartbook catalog migrate`.")


@catalog.command("disable", short_help="Leave a pipeline out of the catalog")
@click.argument("pipeline_id")
@click.option(
    "--catalog",
    "catalog_path",
    type=_Path(),
    default=None,
    help="Path to catalog.toml (uses default from settings if omitted)",
)
def catalog_disable(pipeline_id, catalog_path):
    """Disable a pipeline in the catalog.

    PIPELINE_ID is the pipeline's ID, as `chartbook ls pipelines` shows it.

    The pipeline entry is kept but skipped during builds.
    Re-enable with `chartbook catalog enable`.
    """
    _set_pipeline_disabled(pipeline_id, catalog_path, disabled=True)


@catalog.command("enable", short_help="Take a pipeline back into the catalog")
@click.argument("pipeline_id")
@click.option(
    "--catalog",
    "catalog_path",
    type=_Path(),
    default=None,
    help="Path to catalog.toml (uses default from settings if omitted)",
)
def catalog_enable(pipeline_id, catalog_path):
    """Re-enable a previously disabled pipeline in the catalog.

    PIPELINE_ID is the ID that `chartbook catalog disable` was given.
    """
    _set_pipeline_disabled(pipeline_id, catalog_path, disabled=False)


def _refuse_an_empty_site(catalog_path, site):
    """Stop where the stores with snapshots are away and the site there shows pipelines: an empty one would take its place."""

    from chartbook.multi_store import Stores, away_said
    from chartbook.store import StoreError

    if catalog_path.name != "catalog.toml":
        return  # the settings name a pipeline: its site is of its own folder
    try:
        entries = Stores.configured().entries
    except (ValueError, OSError):
        return  # said by what reads the stores
    away = [entry for entry in entries if entry.away]

    def holds_any(entry) -> bool:
        try:
            return bool(entry.store.all_snapshot_files())
        except (StoreError, OSError):
            return False

    # One's own store with nothing in it yet, beside the shared one that is away, shows no pipeline either
    if not away or any(not entry.away and holds_any(entry) for entry in entries):
        return
    try:
        records = jsonfile.loads((site / "index.json").read_text(encoding="utf-8")).get("records") or []
        if not any(isinstance(record, dict) and record.get("kind") == "Pipeline" for record in records):
            return  # nothing in it to lose
    except (OSError, ValueError, AttributeError):
        if not (site / "index.html").is_file():
            return
    said = "; ".join(away_said(entry) for entry in away)
    _say.error(f"{said}. The site there is as it was. Build it again once {'the store' if len(away) == 1 else 'one of them'} can be read.")
    raise SystemExit(1)


def _no_catalog_there(path) -> None:
    """The settings name a catalog, and there is no file."""
    from chartbook.config import catalog_not_there_said

    _say.error(catalog_not_there_said(path))  # as every other command says it: `catalog init` makes this machine's own, which the settings then still pass over
    raise SystemExit(1)


@catalog.command("build", short_help="Build the catalog's site")
@click.option(
    "-f",
    "--force-write",
    is_flag=True,
    default=False,
    help="For a catalog built with MkDocs: replace the site whole, where the build otherwise writes over the one "
    "there. A Sphinx build brings the site in line with the stores by itself. Neither asks",
)
@click.option(
    "--strict/--no-strict",
    default=False,
    help="Skip pipelines with missing source files (default). Use --strict to fail on any missing file.",
)
@click.option(
    "--clean",
    is_flag=True,
    default=False,
    help="Throw away what was kept from earlier builds and rebuild everything",
)
@click.option(
    "--watch",
    is_flag=True,
    default=False,
    help="After building, rebuild whenever a pipeline's files change, until Ctrl-C",
)
@click.option(
    "--watch-interval",
    type=click.FloatRange(min=0.1),
    default=None,
    metavar="SECONDS",
    help="How often --watch checks for changes (default: 1)",
)
@click.option("--gc", "run_gc", is_flag=True, help="Run `chartbook store gc` (without asking) before the build, so the site shows what it leaves")
@click.option("--no-gc-reminder", is_flag=True, help="Do not say what `chartbook store gc` would clear")
@click.option(
    "--all-versions",
    is_flag=True,
    default=False,
    help="Render a site of its own for every snapshot, not only each pipeline's newest and those pinned or tagged",
)
@click.pass_context
def catalog_generate(ctx, force_write, strict, clean, watch, watch_interval, run_gc, no_gc_reminder, all_versions=False, to_open=False):
    """Render the global catalog's site, into docs/ beside its catalog.toml.

    The catalog is the one ~/.chartbook/settings.toml names, or else
    ~/.chartbook/catalog.toml. `chartbook catalog open` opens the site.

    The site shows each pipeline as its newest snapshot records it, and
    lists every snapshot. A snapshot has a site of its own, as it was
    then, when it is its pipeline's newest, or pinned by a pipeline of the
    catalog, or named by a git tag. --all-versions renders one for every
    snapshot, in this build: the next build without it takes them out
    again. Each is built once on this machine and kept.

    The site in docs/ is replaced without a question: the folder is the
    catalog's own. So are _docs/ and _docs_src/ beside it, which hold the
    build's working files. Where one of the three holds files that
    ChartBook did not write, a hand-written docs/ in a repository that
    keeps its catalog.toml for one, the build stops before it changes
    anything, and names the folder and what it found there.

    The build is incremental. Its working files are kept next to the catalog
    (in `_docs/`), and the next build redoes only the pipelines whose files
    changed since: for most of a large catalog, most of the time, nothing.
    Nothing runs in between; it is a record on disk that the next build
    reads. --clean discards it and rebuilds everything. --watch keeps
    rebuilding as files change.

    After the build, one line says what `chartbook store gc` would clear,
    if anything; --gc runs it first instead, as `chartbook store gc --yes`
    would, and the site shows what it leaves.
    Nothing is removed from the store unless you ask.
    """
    _refuse_to_watch_in_json(watch)
    _check_sphinx_if_needed()


    catalog_path = _catalog_or_make_one()
    if not catalog_path.is_file():
        _no_catalog_there(catalog_path)

    project_dir = catalog_path.parent
    config_dir = catalog_path.parent
    output_dir = config_dir / "docs"
    _docs_dir = config_dir / "_docs"
    temp_docs_src_dir = config_dir / "_docs_src"

    _say_site_look()

    # As `chartbook docs build` in the catalog's folder: every folder it
    # reads must be trusted. Before --clean, so that a refused build leaves
    # the kept tree. A settings file may point the catalog at a pipeline's
    # folder: that renders as `chartbook docs build` there would, trusted
    # or not
    untrusted = _require_trust_to_render(project_dir)

    _one_build_at_a_time(_docs_dir, watch)

    _refuse_an_empty_site(catalog_path, output_dir)

    # Before --clean and before anything is read: the three folders are the catalog's own or empty, or
    # the build stops. This command has no option that names another, so the advice is where they are
    from chartbook.incremental import refuse_files_not_chartbooks

    beside = (
        f"keep the catalog's catalog.toml in a folder of its own: `chartbook catalog build` writes the site to docs/ "
        f"and keeps its working files in _docs/ and _docs_src/, all beside {catalog_path}"
    )
    try:
        refuse_files_not_chartbooks(output_dir, _docs_dir, temp_docs_src_dir, advice=dict.fromkeys(("site", "build", "theme"), beside))
    except (ValueError, OSError) as e:
        _say.error(_said(e))
        raise SystemExit(1)

    if clean:
        from chartbook.incremental import KEPT_IN_A_TREE, looks_like_build_tree, remove_own

        if looks_like_build_tree(_docs_dir):
            try:
                remove_own(_docs_dir, keep=KEPT_IN_A_TREE, ignore_errors=False)
            except OSError as e:
                _say.error(_said(e))
                raise SystemExit(1)

    # A site built with MkDocs is built whole: the kept build directory is Sphinx's or the React shell's
    from chartbook.manifest import load_manifest

    from chartbook.store import StoreError

    try:
        from chartbook.config import site_look_of

        writer = site_look_of(load_manifest(project_dir))["writer"]
    except (ValueError, OSError, TypeError, KeyError, StoreError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    incremental = writer in ("sphinx", "react")
    if not incremental and watch:
        _say.error(
            f"--watch rebuilds with Sphinx or the React shell; this catalog is built with MkDocs ([site] writer = \"{writer}\"), "
            "whole, each time. Run it without --watch."
        )
        raise SystemExit(1)
    if run_gc and watch:
        raise click.UsageError("--gc runs once, and --watch keeps building: run `chartbook store gc` first, then watch.")
    gc_failed = cleared = None
    if run_gc and not to_open:
        # Before the build, so that the site shows the stores as gc leaves them: built first, it listed
        # the snapshots gc then moved to the trash, and `catalog open` called it behind at once
        try:
            ctx.invoke(
                store_gc, dry_run=False, yes=True, undo=False, verbose=False,
                keep_days=None, keep_lineage=False, aggressive=False,
            )
        except SystemExit as stopped:
            if stopped.code not in (None, 0):
                gc_failed = stopped.code  # said by gc; the site is built all the same, and the exit is gc's
        if _answer:
            cleared = _answer.taken()
    with _untrusted_mode(untrusted):
        _run_docs_build(
            project_dir,
            incremental=incremental,
            watch=watch,
            watch_interval=watch_interval,
            output_dir=output_dir,
            project_dir=project_dir,
            _docs_dir=_docs_dir,
            temp_docs_src_dir=temp_docs_src_dir,
            should_remove_existing=force_write,
            strict=strict,
            all_versions=all_versions,
        )
    if watch:
        return

    click.echo(f"{_say.good('Built')} the catalog's site: {_near(output_dir / 'index.html')}")
    if to_open:
        return  # built by `chartbook catalog open`, which opens it now
    _say.to_type("To open it:", "chartbook catalog open")
    if _answer and gc_failed is None:
        _answer.give(catalog=catalog_path, site=output_dir, url=(output_dir / "index.html").as_uri(), gc=cleared)
    if gc_failed is not None:
        raise SystemExit(gc_failed)
    if not run_gc:
        _remind_of_gc(no_gc_reminder)


@catalog.command("open", short_help="Open the catalog's site in your browser")
@click.pass_context
def catalog_open(ctx):
    """Open the global catalog's site in your default browser.

    The site shows the snapshots that were in your stores when it was last
    built. Where the stores have moved on since (a snapshot made or
    cleared, here or on a machine that shares a store with this one), or
    the site was never built, you are asked whether to build it first.
    Where nothing can ask, it opens the site as it is and says how far
    behind it is. `chartbook catalog build` builds it without opening.
    """
    from chartbook import versions
    from chartbook.store import StoreError, StoreNotAvailableError

    catalog_path = _catalog_or_make_one()
    if not catalog_path.is_file():
        _no_catalog_there(catalog_path)

    index_path = catalog_path.parent / "docs" / "index.html"
    said, unknown = "", ""
    # Of a catalog, which lists stores. Settings may name a pipeline's own manifest, whose site is its own
    if catalog_path.name == "catalog.toml":
        try:
            # Worked out now, from the stores as they are: no run leaves a mark for this
            state = versions.behind(catalog_path)
            said, unknown = state.said(), state.unknown
        except StoreNotAvailableError:
            raise  # a store in a bucket stops the command; the site is not opened over it
        except (ValueError, OSError, StoreError) as e:
            # A catalog or a store that cannot be read now: what there is is opened, and its build says what is wrong
            unknown = (str(e).strip().splitlines() or ["it could not be read"])[0].rstrip(".")
    if not index_path.is_file():
        said = said or "The catalog's site has not been built yet."
    elif unknown:
        # Nobody is asked to build a site that would lose the pages of what is only away
        click.echo(
            f"Opening the site as it is. Whether it shows what is in your stores cannot be told: {unknown}.", err=True
        )
        said = ""
    if said and _can_ask():
        try:
            build = _confirm(f"{said} Build it before opening?", default=True)
        except click.Abort:  # Ctrl-C, or the end of input
            click.echo("", err=True)
            raise SystemExit(1)
        if build:
            ctx.invoke(
                catalog_generate, force_write=False, strict=False, clean=False, watch=False, watch_interval=None,
                run_gc=False, no_gc_reminder=True, to_open=True,
            )
        elif not index_path.is_file():
            _say.to_type("Nothing to open. To build the site:", "chartbook catalog build", err=True)
            return
    elif said and index_path.is_file():
        _say.to_type(f"{said} Opening it as it is. To bring it up to date:", "chartbook catalog build", err=True)
    if not index_path.is_file():
        _say.error("The catalog's site has not been built yet. To build it: `chartbook catalog build`")
        raise SystemExit(1)

    import webbrowser

    url = index_path.as_uri()
    click.echo(f"Opening {_near(index_path)}")
    opened = webbrowser.open(url)
    if not opened:
        _say.to_type("No browser could be opened. Its address:", url)
    if _answer:
        _answer.give(catalog=catalog_path, site=index_path.parent, url=url, opened=opened, up_to_date=None if unknown else not said)


# =============================================================================
# data command group - Data operations
# =============================================================================


@main.group(short_help="Print the paths and pages of dataframes")
def data():
    """Data operations (get paths, docs)."""
    pass


@data.command("get-path", short_help="Print the path of a dataframe's file")
@click.option("--pipeline", required=True, help="Pipeline ID")
@click.option("--dataframe", required=True, help="Dataframe ID")
@click.option("--catalog", type=_Path(), help="Path to catalog.toml")
def data_get_path(pipeline, dataframe, catalog):
    """Get the path to a dataframe's file.

    \b
    Examples:
        chartbook data get-path --pipeline yield_curve --dataframe repo_public
    """
    from chartbook.data import get_data_path
    from chartbook.lock import LockError
    from chartbook.store import StoreError

    if catalog is None:
        _catalog_or_make_one()
    try:
        # The command is in the working directory's pipeline: the calling file is this one
        path = get_data_path(pipeline, dataframe, catalog_path=catalog, project_dir=Path.cwd())
        if _answer:
            _answer.give(path=path)
            return
        click.echo(str(path))
    except (LookupError, OSError, ValueError, StoreError, LockError) as e:
        _say.error(f"{_said(e)}")
        raise SystemExit(1)


@data.command("get-docs", short_help="Print a dataframe's page: its facts, write-up and columns")
@click.option("--pipeline", required=True, help="Pipeline ID")
@click.option("--dataframe", required=True, help="Dataframe ID")
@click.option("--catalog", type=_Path(), help="Path to catalog.toml")
def data_get_docs(pipeline, dataframe, catalog):
    """Print a dataframe's page: its facts, its write-up and its columns.

    `chartbook get-docs` does this for any asset, and a pipeline's README.

    \b
    Examples:
        chartbook data get-docs --pipeline yield_curve --dataframe repo_public
    """
    from chartbook.assets import get_docs_page
    from chartbook.refs import parse_asset_ref
    from chartbook.store import StoreError

    if catalog is None:
        _catalog_or_make_one()
    try:
        docs = get_docs_page(pipeline, parse_asset_ref(dataframe, kind="dataframe"), catalog_path=catalog)
        if _answer:
            _answer.give(text=docs, path=None)
            return
        click.echo(_plain(docs).rstrip("\n"))
    except (KeyError, ValueError, StoreError) as e:
        _say.error(f"{_said(e)}")
        raise SystemExit(1)
    except FileNotFoundError as e:
        _say.error(f"Documentation file not found: {_said(e)}")
        raise SystemExit(1)
    except OSError as e:
        _say.error(f"{_said(e)}")
        raise SystemExit(1)


@data.command("get-docs-path", short_help="Print the path of a dataframe's write-up")
@click.option("--pipeline", required=True, help="Pipeline ID")
@click.option("--dataframe", required=True, help="Dataframe ID")
@click.option("--catalog", type=_Path(), help="Path to catalog.toml")
def data_get_docs_path(pipeline, dataframe, catalog):
    """Get the path to a dataframe's documentation source.

    \b
    Examples:
        chartbook data get-docs-path --pipeline yield_curve --dataframe repo_public
    """
    from chartbook.data import get_docs_path
    from chartbook.store import StoreError

    if catalog is None:
        _catalog_or_make_one()
    try:
        path = get_docs_path(pipeline, dataframe, catalog_path=catalog)
        if _answer:
            _answer.give(path=path)
            return
        click.echo(str(path))
    except (OSError, KeyError, ValueError, StoreError) as e:
        _say.error(f"{_said(e)}")
        raise SystemExit(1)


#: The options of `chartbook get-docs` that name one asset of a pipeline by its kind
_KIND_OPTIONS = ("dataframe", "chart", "table", "model", "file", "note", "claim")


def _named_by_options(options):
    """The asset the kind options name, of the option's kind; None for none, the pipeline's README."""
    from chartbook.refs import parse_asset_ref

    given = [(kind, options[kind]) for kind in _KIND_OPTIONS if options[kind]]
    if len(given) > 1:
        raise click.UsageError(f"Name one asset, not {len(given)}: {', '.join('--' + kind for kind, _ in given)}.")
    if not given:
        return None
    kind, name = given[0]
    try:
        ref = parse_asset_ref(name, kind=kind)
    except ValueError as error:  # KindMismatchError too: --dataframe chart/x is not a dataframe
        raise click.UsageError(f"--{kind} {name}: {error}") from None
    if ref.pipeline is not None or ref.part or ref.rev:
        raise click.UsageError(f"--{kind} takes the {kind}'s name alone: give its pipeline with --pipeline.")
    return ref


def _kind_options(command):
    """`--dataframe`, `--chart`, `--model`, `--file` and `--note`, each a name."""
    for kind in reversed(_KIND_OPTIONS):
        shown = "files asset" if kind == "file" else kind
        command = click.option(f"--{kind}", metavar="NAME", help=f"A {shown}'s name")(command)
    return command


def _split_docs_id(text):
    """A `get-docs` ID as its pipeline and its asset; the asset None when the ID is a pipeline alone.

    An asset never holds a colon, so the last one divides the two, as in any
    reference (:func:`chartbook.refs.parse_asset_ref`): ``acme/yield_curve:chart/x``,
    ``https://github.com/acme/yield_curve:repo_public``. What follows the
    last colon is the asset only when it reads as one, so a repository URL
    alone (``https://github.com/acme/yield_curve``, ``git@github.com:acme/yield_curve.git``,
    a host with a port) is a pipeline.
    """
    import re

    from chartbook.refs import parse_asset_ref

    head, colon, tail = text.rpartition(":")
    if not colon or not head:
        return text, None
    try:
        parse_asset_ref(tail)
        # And what comes before is a pipeline: a URL (git's form has a path,
        # git@github.com:acme/rates), or an ID, which holds no "@"
        if "://" not in head and not re.fullmatch(r"[^\s/@:]+@[^\s/:]+:\S*/\S*", head):
            probe = parse_asset_ref(f"{head}:name")
            if probe.pipeline is None or probe.part or probe.rev:
                return text, None
    except ValueError:
        return text, None
    return head, tail


@main.command("get-docs", short_help="Print a pipeline's or an asset's documentation")
@click.argument("asset_id", metavar="[ID]", required=False)
@click.option("--pipeline", help="The pipeline: a bare name, a scoped ID or a repository URL")
@_kind_options
@click.option("--path", "as_path", is_flag=True, help="Print where the write-up's file is, not its text")
@click.option("--catalog", type=_Path(), help="Path to catalog.toml")
def get_docs_command(asset_id, pipeline, dataframe, chart, table, model, file, note, claim, as_path, catalog):
    """Print the documentation of a cataloged pipeline's asset, or with no asset its README.

    What a person reads on the asset's page in the catalog, for a script or
    an agent, in Markdown. It begins with the asset's name, description, ID
    and snapshot; then comes its write-up (its docs or docs_path), and a
    note's is its text. A dataframe's has its sources and license, its rows
    and dates and a table of its columns too, and a claim's what it states
    and its values. Its reviews are at the end. Name the asset by its ID, as `chartbook ls` prints it, or with keywords.
    A bare name is a pipeline, so `chartbook get-docs yield_curve` is its
    README. A notebook has no write-up: its page says where its file is.
    Read from the pipeline's newest snapshot in the catalog's stores.

    \b
    Examples:
        chartbook get-docs yield_curve
        chartbook get-docs yield_curve:chart/repo_rates
        chartbook get-docs --pipeline yield_curve --chart repo_rates
        chartbook get-docs --pipeline rate_forecast --model forecaster
        chartbook get-docs yield_curve:repo_public --path
    """
    from chartbook.assets import get_docs_page, get_docs_path
    from chartbook.store import StoreError

    keyword = _named_by_options(
        {"dataframe": dataframe, "chart": chart, "table": table, "model": model, "file": file, "note": note, "claim": claim}
    )
    if asset_id and pipeline:
        raise click.UsageError("Give the pipeline once: in the ID (yield_curve:chart/repo_rates) or with --pipeline.")
    pipeline_in_id, asset_in_id = _split_docs_id(asset_id) if asset_id else (None, None)
    if asset_in_id is not None:
        if keyword is not None:
            raise click.UsageError(f"{asset_id} names its asset already: leave out the asset option.")
        # The ID as `chartbook ls` prints it, or a wire ID: a bare name is a dataframe (design §2.1, get-docs)
        from chartbook.refs import parse_asset_ref

        pipeline, asset = pipeline_in_id, parse_asset_ref(asset_in_id, require_kind=False)
    else:
        pipeline, asset = asset_id or pipeline, keyword
    if not pipeline:
        raise click.UsageError("Name a pipeline: chartbook get-docs PIPELINE[:kind/name], or --pipeline PIPELINE.")
    if catalog is None:
        _catalog_or_make_one()
    try:
        if as_path:
            path = get_docs_path(pipeline, asset, catalog_path=catalog)
            if _answer:
                _answer.give(text=None, path=path)
                return
            click.echo(str(path))
        else:
            try:
                page = get_docs_page(pipeline, asset, catalog_path=catalog)
            except KeyError as e:
                # A claim with a body and no docs: its page is its statement and its values
                page = _claim_page(pipeline, asset, catalog) if "has no write-up" in str(e) else None
                if page is None:
                    raise
            if _answer:
                _answer.give(text=page, path=None)
                return
            click.echo(_plain(page).rstrip("\n"))
    except StoreError as e:
        # The store's own words, as a synced folder still downloading the snapshot
        _say.error(f"{_said(e)}")
        raise SystemExit(1)
    except (KeyError, ValueError) as e:
        named = _assets_called(asset_id, catalog) if asset_id and asset is None and "not found in catalog" in str(e) else []
        if named:
            _say.error(f"{asset_id} is no pipeline. It is an asset's name, and is asked for with its pipeline's:")
            for one in named[:5]:
                click.echo(f"    chartbook get-docs {one}", err=True)
        else:
            _say.error(f"{_said(e)}")
        raise SystemExit(1)
    except FileNotFoundError as e:
        _say.error(f"Documentation file not found: {_said(e)}")
        raise SystemExit(1)
    except OSError as e:
        _say.error(f"{_said(e)}")
        raise SystemExit(1)


def _assets_called(name, catalog) -> list:
    """The IDs of a catalog's assets that have this very name, or this kind and name (``claim/now``); none where the catalog cannot be read."""
    from chartbook.store import StoreError

    with contextlib.suppress(StoreError, OSError, ValueError, KeyError, SystemExit, click.ClickException):
        manifest, _ = _load_catalog_for_cli(catalog)
        return [r["id"] for r in _ls_records(manifest) if r["kind"] != "pipeline" and name in (r["id"].rpartition(":")[2], r["id"].rsplit("/", 1)[-1])]
    return []


def _claim_page(pipeline, asset, catalog):
    """What a claim's page shows, in Markdown, for `chartbook get-docs` of a claim with no docs; None if *asset* is no claim.

    Its name, its statement (``body``, with ``body_path`` read) and its
    values, from its folder, where the catalog has no stores: a page of a
    snapshot is :func:`chartbook.assets.get_docs_page`'s.
    """
    from chartbook.assets import _load_catalog_for_pipeline, claim_lines
    from chartbook.manifest import load_manifest
    from chartbook.refs import AssetRef, parse_asset_ref
    from chartbook.resolve import locate_in_catalog, resolve_catalog_path

    ref = asset if isinstance(asset, AssetRef) else parse_asset_ref(asset) if asset else None
    if ref is None or ref.kind != "claim":
        return None
    resolved = resolve_catalog_path(catalog)
    manifest = _load_catalog_for_pipeline(resolved, pipeline) or load_manifest(base_dir=resolved.parent)
    pipeline_key = locate_in_catalog(manifest, pipeline)
    if manifest.get("stores") is not None:
        return None  # get_docs_page has made it, from the snapshot's record of it
    from chartbook import claims as claims_mod

    pipeline_manifest = manifest["pipelines"][pipeline_key]
    entry = (pipeline_manifest.get("claims") or {}).get(ref.name)
    if not isinstance(entry, dict):
        return None
    base_dir = Path(pipeline_manifest["base_dir"])
    body = entry.get("body")
    if not body and isinstance(entry.get("body_path"), str):
        body = (base_dir / entry["body_path"]).read_text(encoding="utf-8")
    values = claims_mod.load(f"claim/{ref.name}", project_dir=base_dir).values_for_index()
    return "\n".join([f"# {entry.get('name') or ref.name}", "", *claim_lines(body, values)])


def _echo_pin_report(report, listed=(), *, only=None, moving=False, asked_next=False):
    """Print what a pin or an update did, one line per dependency and exception.

    :param listed: The dependencies that are on the list of what is not in
        the store (:mod:`chartbook.missing`): the list says what there is
        to say of them.
    :param only: The one dependency the command is about, as `chartbook add`
        is: of another, nothing is said where its pins are as they were.
    :param moving: Whether a run says it, before its build: that nothing was written is no news there.
    :param asked_next: Whether a question about what changed upstream follows, so that the command that moves the pins is not named.
    """
    from chartbook import lock
    from chartbook.links import read as read_links
    from chartbook.refs import KIND_TABLES
    from chartbook.store import NOT_AS_PINNED
    try:
        linked = read_links(report.lockfile.parent, active=False)
    except (ValueError, OSError) as error:
        _say.warning(_said(error))
        linked = {}
    followed = sorted(getattr(report, "linked", None) or {})
    if followed:
        # A run's pin: its build reads these from their working folders, whatever is pinned of them
        whose = "its working folder" if len(followed) == 1 else "their working folders"
        _say.note(f"the build reads {', '.join(followed)} from {whose} (chartbook.links.toml), not as pinned.")
    elif linked and not moving:
        _say.note(f"{_counted(len(linked), 'link')} in chartbook.links.toml, not used here.")

    by_dependency = {}
    for event in report.events:
        by_dependency.setdefault(event.dependency, []).append(event)

    for dependency, events in by_dependency.items():
        if dependency in listed or (only is not None and dependency != only and all(e.status in ("kept", "stale", "behind", "unlocked") for e in events)):
            continue
        whole = [e for e in events if e.asset is None]
        assets = [e for e in events if e.asset is not None]
        absent = report.absent_said.get(dependency)  # what the store does not have, said in lines of its own
        if absent:
            assets = [event for event in assets if not (event.status == "lost" and event.detail == lock.under_its_line(absent))]
        counts = {}
        for event in assets:
            counts[event.status] = counts.get(event.status, 0) + 1
        words = {
            "pinned": "pinned",
            "restored": "put back in the store",
            "moved": "moved",
            "rehashed": "hashed anew at the same commit (this ChartBook hashes it differently; its files did not change)",
            "redrawn": "drawn again upstream, with the same data",
            "kept": "already pinned",
            "stale": "changed upstream",
            "not_built": "not built",
            "outside": "outside the repository",
            "glob_name": "named like a pattern",
            "lfs": "kept in Git LFS",
            "let_go": "let go",
            "dropped": "no longer declared",
            "lost": "not in the store",
            "unsynced": "not as pinned" if any(NOT_AS_PINNED in e.detail for e in assets if e.status == "unsynced") else "not fully synced",
            "stood_in": "met by your own build",
            "differs": "not met by your own build",
        }
        # What changed upstream is named beside its number, where there is no more to say of it
        stale = [e for e in assets if e.status == "stale"]
        named = {"stale": f" ({_say.a_few(_in_its_pipeline(e.asset) for e in stale)})"} if stale and not any(e.detail for e in stale) else {}
        summary = ", ".join(
            f"{counts[status]} {words[status]}{named.get(status, '')}" for status in words if status in counts
        )
        same = dependency in getattr(report, "moved_on", ()) and set(counts) - {"unlocked"} == {"kept"} and not any(
            # What did change in the lockfile is said of these, below
            e.asset in getattr(report, "units_said", {}) or e.asset in getattr(report, "called_said", {}) or e.asset in getattr(report, "rows_now", ()) for e in assets
        )
        if same:
            # "6 already pinned" said nothing of the lockfile, which was written: the pin names another snapshot now.
            # A chart that no lockfile holds is not one of them
            things = "the 1 thing you read is" if counts["kept"] == 1 else f"the {counts['kept']:,} things you read are"
            summary = f"moved to its snapshot at {_short_hash(report.snapshots[dependency].commit)}; {things} the same"
        # What a lockfile does not hold, by kind: 2 charts and 1 notebook. Said where there is nothing else to say
        unlocked = {}
        for event in assets:
            if event.status == "unlocked":
                kind = KIND_TABLES.get(event.detail, "others")
                unlocked[kind] = unlocked.get(kind, 0) + 1
        if unlocked and not summary:
            one = sum(unlocked.values()) == 1
            # A chart and a notebook for what they are; a note or a plain file for want of its owner's mark
            why = (
                f"each build draws {'it' if one else 'them'} anew" if set(unlocked) <= {"charts", "notebooks"}
                else f"{'it is' if one else 'they are'} read from its snapshot"
            )
            summary = f"its {lock.left_out_said(unlocked)} {'is' if one else 'are'} not pinned: {why}"
        ways: list = []  # what to do about a dependency that was not pinned or not moved, below why
        if absent:
            summary, ways = (f"{absent[0]}; {summary}" if summary else absent[0]), [line.removeprefix("  ") for line in absent[1:]]
        for event in whole:
            if event.status == "fetched":
                click.echo(f"{dependency}: fetched {event.detail}")
            elif event.status == "at_snapshot":
                summary = (
                    f"pinned to its snapshot at {event.detail}; none of its assets is in the lockfile"
                    + (f"; {summary}" if summary else "")
                )
            elif event.status == "removed":
                summary = f"no longer a dependency; {event.detail or 'its pins are let go'}"
            elif event.status == "held":
                summary = f"no longer a dependency; its pins stay until {event.detail} can be pinned"
            elif event.status in ("unreachable", "unfetched", "no_snapshot", "store_away", "still_used"):
                why, *ways = event.detail.split("\n")
                note = f"{'not moved' if event.status in ('store_away', 'still_used') else 'cannot be pinned'}: {why}"
                summary = f"{note}; {summary}" if summary else note
        _say.line(f"{dependency}: {summary or 'declares nothing to pin'}")
        for line in ways:
            click.echo(f"  {line}")
        for event in whole:
            if event.status == "behind":
                click.echo(f"  {event.detail[:1].upper()}{event.detail[1:]}.")
            if event.status == "renamed":
                click.echo(f"  It was {event.detail} in {report.lockfile.name}: the pins are the ones it had.")
            if event.status == "other_side":
                click.echo(f"  From the other side of the merge, which alone changed it: now at {_short_hash(event.detail)}.")
            if event.status == "both_sides":
                kept, flag, other = event.detail.removeprefix("kept at ").replace("; ", " ").replace(" has ", " ").split(" ")
                click.echo(f"  Both sides of the merge changed it: kept at {_short_hash(kept)}, and the other side has {_short_hash(other)}. To take that one:")
                for line in lock.other_side_lines(report.lockfile.parent, flag):
                    click.echo(f"    {line}")
            if event.status == "relocated":
                click.echo(f"  [dependencies] now says {event.detail}, and it stays pinned where it was. To follow it:")
                click.echo(f"    chartbook lock inputs --update {dependency}{_in_its_folder(report.lockfile.parent)}")
            elif event.status in ("passed_over", "unchecked", "id_changed"):
                click.echo(f"  {event.detail}.")

        news, wrong = [], []  # a line or two for each asset there is more to say of; what is wrong with one is said before what is new
        for event in assets:
            name = _in_its_pipeline(event.asset)
            # The same file may have numbers that now mean something else, or that a chart calls otherwise
            words_said = [said[event.asset] for of in ("units_said", "called_said") if event.asset in (said := getattr(report, of, {}))]
            if event.status == "kept" and words_said:
                news.append(f"  {name}: " + "\n    ".join(words_said))
            elif event.status == "moved":
                rows_said = getattr(report, "rows_said", {}).get(event.asset)
                files_said = getattr(report, "files_said", {}).get(event.asset)
                told = [one for one in (*words_said, rows_said, files_said) if one] or [f"{_short_hash(event.old)} -> {_short_hash(event.new)}"]
                news.append(f"  {name}: " + "\n    ".join(told))
            elif event.status == "redrawn":
                news.append(f"  {name}: {event.detail}")
            elif event.status == "not_built":
                news.append(f"  not built: {name} ({event.detail})")
            elif event.status == "stale" and not named:
                news.append(f"  changed upstream: {name}" + (f" ({event.detail})" if event.detail else ""))
            elif event.status == "let_go":
                news.append(f"  let go: {name} ({event.detail})")
            elif event.status in ("outside", "glob_name", "lfs"):
                news.append(f"  not pinned: {name}: {event.detail}")
            elif event.status == "dropped":
                news.append(f"  no longer declared: {name}")
            elif event.status == "lost":
                # What is wrong with one is most often wrong with all of them: said once
                same = [e for e in assets if e.status == "lost" and e.detail == event.detail]
                if same[0] is not event:
                    continue
                if len(same) == 1:
                    pinned_at = f" ({_short_hash(event.old)})" if event.old else ""
                    wrong.append(f"  not in the store: {name}{pinned_at}: {event.detail}")
                else:
                    wrong.append(f"  not in the store, each of {_say.a_few((_in_its_pipeline(e.asset) for e in same), 10)}: {event.detail}")
            elif event.status == "unsynced":
                wrong.append(f"  {'not as pinned' if NOT_AS_PINNED in event.detail else 'not fully synced'}: {name}: {event.detail}")
            elif event.status == "differs":
                wrong.append(f"  differs: {name}: {event.detail}")
        for line in (*_say.first(wrong), *_say.first(news)):
            click.echo(line)
        stood = getattr(report, "stood_in", {}).get(dependency)
        if stood is not None and not stood.stands_in:
            from chartbook import standins

            with_index = [_in_its_pipeline(unmet.asset) for unmet in stood.unmet if unmet.index_column]
            if with_index:
                click.echo(f"  {lock.index_column_said(with_index)}")
            yours = lock.read_yours_said(dependency, stood)
            click.echo(
                f"  Your build of {standins.build_said(stood.snapshot)}, does not match the pin."
                + (f" {yours}" if yours else "")
            )
        elif stood is not None and counts.get("stood_in"):
            # The store does not have the pinned bytes, and a snapshot of yours holds the same rows
            from chartbook import standins

            click.echo(f"  Read from your own build of {standins.build_said(stood.snapshot)}.")
            for line in _say.first(_met_by_rows(stood)):
                click.echo(f"  {line}")
        if dependency in report.snapshots:
            taken = report.snapshots[dependency]
            made_in = f", which says it was made in {taken.repository}" if getattr(taken, "repository", "") else ""
            from chartbook.multi_store import with_dependencies
            sources = with_dependencies(report.lockfile.parent)
            if hasattr(sources, "name_of"):
                source_name = sources.name_of(taken.path)
                if source_name:
                    made_in += f", in store {source_name}"
            click.echo(
                f"  It was made {_when(taken.made_at)}{made_in}." if same
                else f"  From its snapshot at {_short_hash(taken.commit)}, made {_when(taken.made_at)}{made_in}."
            )
        if dependency in report.git and counts.get("let_go"):
            click.echo("  What was let go was built at the commit pinned before, and is not built at this one. To build it and pin it:")
            click.echo(f"    chartbook run{_in_its_folder(report.lockfile.parent)}")
        elif counts.get("let_go"):
            click.echo("  What was let go is not built in the snapshot this moved to.")
        if dependency in report.git and counts.get("not_built"):
            click.echo("  A git dependency has only what its repository commits.")
        for line in lock.to_have_it_again(report, dependency):
            click.echo(f"  {line}")

    for line in lock.displays_said((event.asset, event.detail) for event in report.displays_to_say if event.dependency not in listed):
        click.echo(line, err=True)
    if not report.events:
        click.echo("No dependencies to pin.")
    shown = _near(report.lockfile)
    if report.earlier:
        # Said once: the next pin finds it in this form
        _say.line(lock.written_again_said(shown, report.left_out, report.kept_earlier))
    if getattr(report, "without_rows", None):
        _say.line(lock.without_rows_said(report.without_rows))
    if getattr(report, "rows_now", None):
        _say.line(lock.rows_now_said(report.rows_now))
    if getattr(report, "companions_now", None):
        _say.line(lock.companions_now_said(report.companions_now))
    if getattr(report, "folders_now", None):
        _say.line(lock.folders_now_said(report.folders_now, report.lockfile.parent))
    for asset, why in getattr(report, "not_hashed_now", ()):
        # The other outcome of a snapshot made again: a table that cannot be hashed says why, and the lockfile with it
        click.echo(f"{asset}: its rows are not hashed ({why}): it stays pinned by its file alone.")
    floor = getattr(report, "floor", None)
    if floor is not None:
        _say.line(lock.floor_said(floor, _near(floor.manifest), report.lockfile.name, lock.where_to_pin(floor)))
    if report.written:
        if only is None:
            click.echo(f"Wrote {shown}." if report.lockfile.exists() else f"Removed {shown}, which held nothing else.")
    elif not moving and only is None and report.lockfile.exists() and not (listed and all(event.dependency in listed for event in report.events)):
        # With everything on the list of what is not in the store, the list says what there is to say
        click.echo(f"{shown} is unchanged.")
    if report.count("stale") and only is None and not asked_next:
        _say.to_type("To move the pins to what is newest:", f"chartbook lock inputs --update{_in_its_folder(report.lockfile.parent)}")


def _in_its_pipeline(asset: str) -> str:
    """An asset's name without its pipeline's ID, for a line under that pipeline: `returns`, `model/ar`."""
    return asset.split(":", 1)[-1]


def _say_not_pinned(events: list, others: bool) -> None:
    """How many could not be pinned, where the list of what to build does not say it."""
    left = [event for event in events if event.status in ("store_away", "still_used")]
    if left and len(left) == len(events) and not others:
        _say.error(f"{_counted(len(left), 'pin')} {'was' if len(left) == 1 else 'were'} not moved.")
    elif events:
        if others:  # the list has said what is wrong
            click.echo(f"{_counted(len(events), 'other pin')} could not be made.", err=True)
        else:
            _say.error(f"{_counted(len(events), 'pin')} could not be made.")


def _run_pin(project_dir, dependencies=None, on_refused=None, unpinned_refuses=None, again="chartbook lock inputs", slip=None, only=None):
    """Run a pin, or an update when *dependencies* is given; exit 1 on a problem.

    :param on_refused: Called before exiting when the lockfile was not
        written because its new pins would close a cycle, or lead into one,
        or could not be read or written at all.
    :param unpinned_refuses: A dependency's key that is refused too where it
        could not be pinned (`chartbook add --commit` of a commit no snapshot
        is at): *on_refused* is then called as well.
    :param again: The command to come back with once what is missing is built: `chartbook add … --commit …` for an
        add whose entry *on_refused* takes out again, so that `chartbook lock inputs` would add nothing.
    :param only: The one dependency the command is about (:func:`_echo_pin_report`).
    :param slip: The key and the ID of a dependency that is likely misspelled, and what to say of it. Where nothing of it is found, on
        this machine or at its host, that is said and *on_refused* is called.
    """
    from chartbook import lock
    from chartbook.store import StoreError

    project_dir = _enclosing_project(project_dir)
    try:
        # The two commands a person runs to change what the project pins: they see to the manifest's
        # requires_chartbook as well, which a build and a read never write
        if dependencies is None:
            report = lock.pin(project_dir, raise_floor=True)
        else:
            report = lock.update(project_dir, dependencies, raise_floor=True)
    except (lock.LockError, StoreError, ValueError, OSError) as e:
        _say.error(_explain_os_error(e))
        if on_refused is not None:
            on_refused(after_error=True)  # what was added for it is taken back, where nothing was written
        else:
            _say_frozen_builds(e, project_dir)
        raise SystemExit(1)
    if report.refused:
        # Nothing was written, so what it would have pinned is not shown as pinned
        _say.error(report.refused)
        if on_refused is not None:
            on_refused()
        raise SystemExit(1)
    from chartbook import missing

    listing, no_order = None, None
    if dependencies is None and report.problems:
        # What it reads that is not in the store, in the order to build it. Not for --update, which
        # wants the newest of each, and not the commit its pin names
        try:
            listing = missing.after_pin(project_dir, report, echo=click.echo)
        except missing.NoOrder as e:
            no_order = e
    said_of_it = {event.status for event in report.problems if slip is not None and event.dependency == slip[0]}
    if on_refused is not None and said_of_it & {"no_snapshot", "unfetched"}:
        # Its line in the list, where it has one, says whether a folder or a repository of it was found
        if "unfetched" in said_of_it or listing is None or not any(one.pipeline == slip[1] and (one.repository or one.folder or one.clone) for one in listing.wanted):
            _say.error(slip[2])
            on_refused()
            raise SystemExit(1)
    listed = listing.keys if listing is not None else set()
    # Always: its closing lines say what was written, the manifest's requires_chartbook among it
    _echo_pin_report(report, listed=listed, only=only)
    _say_unrooted(report.unrooted)
    if no_order is not None:
        # Said, and nothing undone: the cycle may be one the entry just added has no part in
        _say.error(f"{no_order.root}: {no_order}")
        raise SystemExit(1)
    build_first = missing.said(listing, again=again, done="pinned") if listing is not None else []
    if build_first:
        _say_not_in_store(build_first)
    # Before the answer: with --json that says which could not be, and an error said after it would take its place
    _say_not_pinned([event for event in report.problems if event.dependency not in listed], bool(listed))
    if _answer:
        _answer.pinned(report, listing, build_first)
    if report.problems:
        if unpinned_refuses is not None and on_refused is not None and any(
            event.dependency == unpinned_refuses for event in report.problems
        ):
            on_refused()
        raise SystemExit(1)


def _met_by_rows(stood) -> list:
    """A line for each pin a snapshot of yours meets by its rows: how far the pinned rows go, and how many it has after."""
    from chartbook.rowhash import stamp_said

    lines = []
    for asset_id in sorted(stood.met):
        met = stood.met[asset_id]
        if met.by != "rows":
            continue
        through = f", through {stamp_said(met.as_of, met.dates)}" if met.as_of else ""
        after = (
            f"; {met.newer:,} newer row{'' if met.newer == 1 else 's'}" if met.newer else ", in other bytes"
        )
        lines.append(f"{asset_id.split(':', 1)[-1]}: the pinned rows{through}{after}")
    return lines


def _say_unrooted(said) -> None:
    """Why a store has no note that this project uses it, or that its owner has to be told: a line of its own, and that of a store one may only read once."""
    from chartbook import lock

    said = lock.not_told_yet(said)
    if said:
        _say.note(said)


def _echo_frozen_report(step, report):
    """Print what `chartbook lock inputs --check` or `run --frozen` found: one line when all is well, else each problem."""
    from chartbook import lock

    who = f"{step.id}: " if step is not None else ""
    if not report.problems and not report.dependencies:
        click.echo(f"{who}no dependencies to check.")
        _say_unrooted(report.unrooted)
        return
    _say_unrooted(report.unrooted)  # only the note for gc: the pins are as they were
    if report.earlier:
        # Checked as this version would have written it; `chartbook lock inputs --check` writes nothing
        gone = lock.left_out_said(report.left_out)
        one = sum(report.left_out.values()) == 1
        why = (
            f"since no rebuild gives {'its' if one else 'their'} bytes again" if set(report.left_out) <= {"charts", "notebooks"}
            else f"since {'it is' if one else 'they are'} no longer pinned"
        )
        kept = getattr(report, "kept_earlier", 0)
        click.echo(
            f"{who}{report.lockfile.name} is in an earlier form, which pinned every asset"
            + (f": its {gone} {'is' if one else 'are'} not checked, {why}" if gone else "")
            + (
                f"; {kept} of its records of charts, notebooks, notes and files {'is' if kept == 1 else 'are'} checked "
                f"all the same, the store having {'its' if kept == 1 else 'their'} bytes and no snapshot to read "
                f"{'it' if kept == 1 else 'them'} from"
                if kept else ""
            )
            + ". `chartbook lock inputs` writes it again in the new form."
        )
    # A dependency read from a snapshot of yours, which holds the pinned rows in other bytes
    for key, stood in sorted(getattr(report, "stood_in", {}).items()):
        from chartbook import standins

        click.echo(f"{who}{key}: read from your own build of {standins.build_said(stood.snapshot)}")
        for line in _say.first(_met_by_rows(stood)):
            click.echo(f"  {line}")
    # A pinned table's display file that the store cannot give: a build says it and goes on, and a check
    # fails for one that a command would give (lock.FrozenReport.stops)
    warned = [one for one in report.warnings if one.kind == "display"] if step is None else report.without_displays
    for line in lock.displays_said(((one.asset or one.dependency, one.message) for one in warned), step.id if step is not None else ""):
        click.echo(line, err=True)
    for one in report.of_a_merge:
        _say.warning(f"{who}{one.dependency}: {one.message}.")
    problems = report.problems if step is None else report.stops
    if not problems:
        by_build = getattr(report, "by_your_build", 0)
        # With a display file missing, it is the data that is all there
        data = "the data of " if report.without_displays else ""
        where = (
            f": {data}{report.pins - by_build} in the store, {by_build} met by your own build" if by_build
            else f", {data}{'all ' if report.pins != 1 or data else ''}in the store"
        )
        by_entry = getattr(report, "by_entry", 0)
        alone = (
            f"; {by_entry} dependenc{'y is' if by_entry == 1 else 'ies are'} pinned by "
            f"{'its' if by_entry == 1 else 'their'} snapshot alone, which the store has a build of" if by_entry else ""
        )
        click.echo(
            f"{who}{_counted(report.pins, 'pin')} of {_counted(report.dependencies, 'dependency')}{where}{alone}."
        )
        return
    only_displays = not report.stops
    if step is None:  # a run says what it stopped for after them
        _say.error(
            f"{_counted(len(problems), 'display file')} missing from the store. The pipeline still builds: only a read of that file (tables.path) stops."
            if only_displays else f"the pipeline cannot be built from its lockfile alone: {_counted(len(problems), 'problem')}."
        )
    lines, to_type = _problems_said(report, problems, who, "" if step is not None else "  ")
    for line in _say.first(lines):
        _say.line(line, err=True)
    if to_type:
        _say.to_type(*to_type, err=True)


def _problems_said(report, problems, who: str = "", indent: str = "") -> tuple:
    """Each problem of a check of the lockfile in its lines, and what puts them right: what the commands are for, and each."""
    said, lines, remedies = set(), [], {}
    for problem in problems:
        once = getattr(report, "not_in_store", {}).get(problem.dependency) if problem.kind == "not_in_store" else None
        if once:
            # Pins the store does not have: said once for their dependency, with each way on
            if problem.dependency not in said:
                said.add(problem.dependency)
                lines.append(f"{who}{problem.dependency}: " + "\n".join(once))
            continue
        where = problem.asset or problem.dependency
        message, remedy, commit = _parted_from_its_command(problem.message)
        if remedy:
            remedies[remedy] = remedies.get(remedy) or commit
        lines.append(f"{indent or who}{where + ': ' if where else ''}{message}")
    to_type = ("To put it right, and then commit the lockfile:" if any(remedies.values()) else "To put it right:", *remedies) if remedies else ()
    return lines, to_type


def _answer_frozen(report, found) -> None:
    """With ``--json``, what stopped a frozen run before it built: as the run without ``--frozen`` has it where a pin is in no store, and else each problem."""
    from chartbook import missing
    from chartbook.snapshot import SnapshotError
    from chartbook.store import StoreError

    absent = {one.dependency for one in found.stops if one.kind == "not_in_store"}
    listing = None
    if absent & set(found.not_in_store):  # the others are from a repository, which the run without --frozen builds
        try:
            listing = missing.find(report.failed.directory, only=absent)
        except (missing.NoOrder, SnapshotError, StoreError, OSError, ValueError):
            pass  # a store that went away since the check, too: each problem that the check found is said all the same
    lines, to_type = _problems_said(found, found.stops)
    if absent == {one.dependency for one in found.stops} and listing is not None and listing.keys >= absent:
        said = missing.said(listing, again="chartbook run --frozen")
    else:
        said = [f"{report.failed.id}: {report.reason}.", *_say.first(lines), *([_say.then(*to_type)] if to_type else [])]
    if absent:
        _answer.not_in_store(said, listing)
    else:
        _answer.fail(*said)


def _parted_from_its_command(message: str) -> tuple:
    """A message without the ``Run `chartbook …`.`` it ends in, that command, and whether the lockfile is to be committed after it: one that several problems share is then said once."""
    import re

    found = re.search(r"\s*Run `(chartbook [^`]+)`( and commit the lockfile)?\.$", message)
    return (message[: found.start()], found[1], bool(found[2])) if found else (message, "", False)


def _echo_output_lock_report(report, *, asked_names=(), already_shown_pending=False, cleared=False) -> None:
    """Print the result of ``lock.lock_outputs`` or ``lock.clear_outputs``, asked of *asked_names*."""
    from chartbook import lock

    shown = _near(report.lockfile)
    locked = [e for e in report.events if e.status == "locked"]
    updated = [e for e in report.events if e.status == "updated"]
    removed = [e for e in report.events if e.status == "removed"]
    unbuilt = [e for e in report.events if e.status in ("skipped_unbuilt", "skipped_lfs")]
    for events, word in ((locked, "Locked"), (updated, "Updated")):
        if events:
            for line in lock.locked_said(events, shown, word):
                click.echo(line)
    if removed:
        click.echo(f"No longer locked: {_say.a_few((ev.name for ev in removed), 10)}")
    for line in _say.first(f"Not locked: {ev.name} ({ev.detail})" for ev in unbuilt):
        click.echo(line)
    for tip in lock.tips_said(report.tips):
        _say.line(tip)
    if report.skipped_sources:
        click.echo(f"Not locked, having no path: {', '.join(report.skipped_sources)}")
    floor = getattr(report, "floor", None)
    if floor is not None:
        _say.line(lock.floor_said(floor, _near(floor.manifest), report.lockfile.name, lock.where_to_pin(floor)))
    if report.deleted:
        click.echo(f"{shown} was empty, and is removed.")
    if report.pending_changes:
        if not already_shown_pending:
            _say_outputs_changed(report.pending_changes, shown)
        _say.to_type(
            "They stay locked as they were. To lock what is there now:",
            lock.to_lock_outputs(report.lockfile.parent, asked_names, update=True),
        )
    elif report.up_to_date and not locked and not updated and not removed and not unbuilt:
        if cleared and asked_names and lock.read_lock(report.lockfile) is not None and lock.read_lock(report.lockfile).outputs:
            click.echo(f"Not locked in {shown}: nothing to clear.")
        elif cleared:
            click.echo(f"No output locks in {shown}.")
        elif report.nothing_to_lock:
            click.echo("Nothing to lock. A dataframe with a path is locked by itself, and another asset with `lock_output = true`.")
        else:
            click.echo(f"The outputs in {shown} are up to date.")


def _say_outputs_changed(pending: list, shown: str = "chartbook.lock") -> None:
    click.echo(f"{_counted(len(pending), 'output')} changed since {shown}:")
    for line in _say.first(f"  {ev.name}: {ev.detail}" for ev in pending):
        click.echo(line)


def _echo_output_verify_report(report, *, fail_unbuilt: bool = False, asked: bool = False) -> bool:
    """Print ``lock.verify_outputs`` result; return True if verification failed.

    :param asked: Whether the outputs were named: one that is not locked is then a failure too.
    """
    from chartbook import lock

    req_unlocked = report.unlocked if report.require_outputs else []
    not_locked = sorted({*report.unlocked, *report.optional_unlocked} - set(req_unlocked)) if asked else []
    # Not a failure here, and one of `chartbook run --frozen`
    lacking = sorted({name for _, name in report.unlocked}) if not req_unlocked and not not_locked else []
    from chartbook.missing import _quoted

    for line in lock.outputs_said(report, report.checks, req_unlocked):
        click.echo(line)
    for kind, name in not_locked:
        click.echo(f"  ✗ {name} ({kind}): not locked")
    if lacking or not_locked:
        _say.to_type(
            f"Not locked yet: {', '.join(lacking)}. To lock {'it' if len(lacking) == 1 else 'them'}, once built:" if lacking else "To lock what was built:",
            f"chartbook lock outputs{''.join(' ' + _quoted(name) for _, name in not_locked)}{_in_its_folder(report.lockfile.parent)}",
        )
    elif not report.checks and not report.orphans and not report.date_col_drift and not req_unlocked:
        click.echo(f"No outputs are locked in {report.lockfile.name}.")
    if not_locked or (fail_unbuilt and report.unbuilt_checks):
        return True
    return not report.ok


@main.group("lock", invoke_without_command=True, short_help="Pin what is read, and lock what is built")
@click.option("--project-dir", type=_Path(), help="Path to the pipeline")
@click.option(
    "--check",
    "check_only",
    is_flag=True,
    help="Write nothing: verify inputs and any built outputs in chartbook.lock; exit 1 on mismatch",
)
@click.option(
    "--strict-dates",
    is_flag=True,
    help="With --check: treat newly appended dates after as_of as a mismatch",
)
@click.option(
    "--strict-bytes",
    is_flag=True,
    help="With --check: require exact content_hash match (no row-hash or newer-row stand-in)",
)
@click.pass_context
def lock_cmd(ctx, project_dir, check_only, strict_dates, strict_bytes):
    """Manage upstream dependency locks (inputs) and own output locks (outputs) in chartbook.lock.

    \b
    chartbook lock inputs     lock/update upstream [dependencies] (before run)
    chartbook lock outputs    lock/update own built dataframes (after run)
    chartbook lock --check    verify inputs and any built outputs without writing
    """
    if ctx.invoked_subcommand is not None:
        if check_only or strict_dates or strict_bytes or project_dir is not None:
            raise click.UsageError(
                f"Pass --check, --strict-dates, --strict-bytes, and --project-dir after `chartbook lock {ctx.invoked_subcommand}`."
            )
        return
    if not check_only:
        if strict_dates or strict_bytes:
            raise click.UsageError("--strict-dates and --strict-bytes go with --check.")
        click.echo(ctx.get_help())
        if _answer:
            _answer.give(help=ctx.get_help())
        return
    from chartbook import lock
    from chartbook.store import StoreError

    folder = _enclosing_project(project_dir)
    inputs_failed = False
    lock_corrupt = None
    said, in_report, loop = "", None, None
    try:
        in_report = lock.verify(folder, note=False)
    except (lock.LockError, StoreError, ValueError, OSError) as e:
        said = _said(e)
        _say.error(_explain_os_error(e))
        inputs_failed = True
        lock_corrupt = e if isinstance(e, lock.LockError) else None
    else:
        if in_report.dependencies or in_report.problems or in_report.pins:
            _echo_frozen_report(None, in_report)
            if in_report.problems:
                inputs_failed = True
        if not in_report.stops and in_report.dependencies:
            from chartbook import lineage
            from chartbook.snapshot import SnapshotError, pipeline_in

            try:
                loop, pipeline_id = lineage.cycle(folder), pipeline_in(folder)
            except (SnapshotError, ValueError, OSError):
                loop = pipeline_id = None
            if loop is not None:
                _say.error(
                    f"{pipeline_id}: {lineage.cycle_lead(loop)}, so there is no order to build in.\n"
                    + lineage.explain_cycle(loop)
                )
                inputs_failed = True
    if lock_corrupt is not None:
        raise SystemExit(1) from lock_corrupt
    try:
        out_report = lock.verify_outputs(folder, strict_dates=strict_dates, strict_bytes=strict_bytes)
    except (lock.LockError, ValueError, OSError, RuntimeError) as e:
        if _said(e) != said:  # the manifest's own trouble stops both, and is said once
            _say.error(_said(e))
        raise SystemExit(1)
    outputs_failed = _echo_output_verify_report(out_report, fail_unbuilt=False)
    if _answer and (in_report is not None or not said):
        _answer.lock_checked(folder, in_report, out_report, inputs_failed, outputs_failed, loop)
    if inputs_failed or outputs_failed:
        raise SystemExit(1)


@lock_cmd.command("inputs", short_help="Pin the dependencies that have no pin, or move pins (--update)")
@click.argument("names", nargs=-1)
@click.option("--project-dir", type=_Path(), help="Path to the pipeline")
@click.option(
    "--update",
    "-y",
    "moving",
    is_flag=True,
    help="Move existing upstream locks forward without prompting (all, or NAMES)",
)
@click.option(
    "--check",
    "check_only",
    is_flag=True,
    help="Write nothing: verify upstream input locks in chartbook.lock; exit 1 if incomplete",
)
def lock_inputs(names, project_dir, moving, check_only):
    """Lock upstream [dependencies] in chartbook.lock (inputs only; never touches outputs).

    Always locks newly declared unpinned dependencies without prompting (their
    dataframes, models, claims, and tables with data, plus assets marked
    `lock = true`). For already-locked dependencies whose upstream snapshot or
    revision has moved, prompts before updating in an interactive terminal, or
    updates immediately with --update / -y. When NAMES are given, newly declared
    unpinned dependencies are still locked, and NAMES filters which already-locked
    dependencies to prompt or update.

    \b
    Examples:
        chartbook lock inputs
        chartbook lock inputs --update
        chartbook lock inputs fed_yield_curve -y
        chartbook lock inputs --check
    """
    if moving and check_only:
        raise click.UsageError("--update and --check cannot be used together.")
    if names and check_only:
        raise click.UsageError("--check takes no name: it checks every input lock and writes nothing.")
    if check_only:
        _run_check(project_dir)
        return
    if moving:
        _run_pin(project_dir, dependencies=list(names), again="chartbook lock inputs")
        return
    from chartbook import lock
    from chartbook.resolve import locate_pipeline
    from chartbook.store import StoreError

    folder = _enclosing_project(project_dir)
    if names:
        try:
            _, deps = lock._read_pipeline(folder)
            selected = {locate_pipeline(n, dependencies=deps).id for n in names}
        except KeyError as error:
            raise click.ClickException(f"{error.args[0]}")
        except (lock.LockError, ValueError, OSError) as error:
            raise click.ClickException(_said(error))
    else:
        selected = None
    try:
        report = lock.pin(folder, raise_floor=True)
    except (lock.LockError, StoreError, ValueError, OSError) as e:
        _say.error(_explain_os_error(e))
        _say_frozen_builds(e, folder)
        raise SystemExit(1)
    if report.refused:
        _say.error(report.refused)
        raise SystemExit(1)
    from chartbook import missing

    listing, no_order = None, None
    if report.problems:
        try:
            listing = missing.after_pin(folder, report, echo=click.echo)
        except missing.NoOrder as e:
            no_order = e
    listed = listing.keys if listing is not None else set()
    moved = [
        ev for ev in report.events
        if ev.status in ("stale", "relocated") and (selected is None or ev.dependency in selected)
    ]
    if not report.events and not report.written and not report.problems and not moved and not report.earlier and report.floor is None:
        click.echo("No dependencies to pin.")
        _say_unrooted(report.unrooted)
        if _answer:
            _answer.pinned(report, None)
        return
    _echo_pin_report(report, listed=listed, asked_next=bool(moved) and not report.problems and _can_ask())
    _say_unrooted(report.unrooted)
    if no_order is not None:
        _say.error(f"{no_order.root}: {no_order}")
        raise SystemExit(1)
    build_first = missing.said(listing, again="chartbook lock inputs", done="pinned") if listing is not None else []
    if build_first:
        _say_not_in_store(build_first)
    _say_not_pinned([p for p in report.problems if p.dependency not in listed], bool(listed))
    if _answer:
        _answer.pinned(report, listing, build_first)
    if report.problems:
        raise SystemExit(1)
    if moved:
        if _can_ask() and _confirm("Move the pins to what is newest?", default=False):
            _run_pin(project_dir, dependencies=list(names), again="chartbook lock inputs")


@lock_cmd.command("outputs", short_help="Lock the dataframes this pipeline builds, or verify them")
@click.argument("names", nargs=-1)
@click.option("--project-dir", type=_Path(), help="Path to the pipeline")
@click.option(
    "--update",
    "-y",
    "moving",
    is_flag=True,
    help="Update changed or removed output locks without prompting",
)
@click.option(
    "--clear",
    "clear_flag",
    is_flag=True,
    help="Remove all (or named) entries from outputs; deletes chartbook.lock if inputs is also empty",
)
@click.option(
    "--as-is",
    "as_is",
    is_flag=True,
    help="Lock files currently on disk without checking the last `chartbook run` build note (still refuses linked builds)",
)
@click.option(
    "--check",
    "check_only",
    is_flag=True,
    help="Write nothing: verify locked outputs on disk; exit 1 on unbuilt, mismatch, unverifiable, or orphan",
)
@click.option(
    "--strict-dates",
    is_flag=True,
    help="Treat newly appended dates after as_of as a change/mismatch",
)
@click.option(
    "--strict-bytes",
    is_flag=True,
    help="Require exact content_hash match (no row-hash or newer-row stand-in)",
)
def lock_outputs_cmd(names, project_dir, moving, clear_flag, as_is, check_only, strict_dates, strict_bytes):
    """Lock or verify this pipeline's own outputs in chartbook.lock (zero store required).

    NAMES are the outputs to lock, as chartbook.toml names them (`rides`);
    all of them by default.

    \b
    Examples:
        chartbook lock outputs
        chartbook lock outputs --update
        chartbook lock outputs --clear
        chartbook lock outputs --clear crsp_treasury_daily
        chartbook lock outputs --check

    Exits 1 when nothing it would lock is built.
    """
    if clear_flag:
        conflict = [
            flag for flag, given in (
                ("--check", check_only), ("--update", moving), ("--as-is", as_is),
                ("--strict-dates", strict_dates), ("--strict-bytes", strict_bytes),
            ) if given
        ]
        if conflict:
            raise click.UsageError(f"--clear cannot be used with {', '.join(conflict)}.")
    if check_only:
        conflict = [flag for flag, given in (("--update", moving), ("--as-is", as_is)) if given]
        if conflict:
            raise click.UsageError(f"--check cannot be used with {', '.join(conflict)}.")
    from chartbook import lock

    folder = _enclosing_project(project_dir)
    if clear_flag:
        try:
            report = lock.clear_outputs(folder, names=list(names) or None)
        except (lock.LockError, ValueError, OSError, RuntimeError) as e:
            _say.error(_said(e))
            raise SystemExit(1)
        _echo_output_lock_report(report, asked_names=names, cleared=True)
        if _answer:
            _answer.locked(folder, report)
        return
    if check_only:
        try:
            report = lock.verify_outputs(
                folder, names=list(names) or None, strict_dates=strict_dates, strict_bytes=strict_bytes
            )
        except (lock.LockError, ValueError, OSError, RuntimeError) as e:
            _say.error(_said(e))
            raise SystemExit(1)
        failed = _echo_output_verify_report(report, fail_unbuilt=True, asked=bool(names))
        if _answer:
            _answer.lock_checked(folder, None, report, False, failed)
        if failed:
            raise SystemExit(1)
        return

    shown_pending = False

    def confirm_changes(pending) -> bool:
        nonlocal shown_pending
        if not _can_ask():
            return False
        shown_pending = True
        _say_outputs_changed(pending)
        return _confirm("Lock them as they are now?", default=False)

    try:
        report = lock.lock_outputs(
            folder,
            names=list(names) or None,
            update=moving,
            as_is=as_is,
            strict_dates=strict_dates,
            strict_bytes=strict_bytes,
            raise_floor=True,
            on_confirm=None if moving else confirm_changes,
        )
    except click.Abort:
        raise  # Ctrl-C at the question, which is a RuntimeError too: said as "Aborted!", not as an error with no words
    except (lock.LockError, ValueError, OSError, RuntimeError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    if report.refused:
        _say.error(report.refused)
        raise SystemExit(1)
    _echo_output_lock_report(report, asked_names=names, already_shown_pending=shown_pending)
    if _answer:
        _answer.locked(folder, report)
    if report.events and all(event.status == "skipped_unbuilt" for event in report.events):
        raise SystemExit(1)  # nothing is built, so nothing is locked
    if any(event.status == "skipped_lfs" for event in report.events):
        raise SystemExit(1)


def _echo_plain(text="", err: bool = False) -> None:
    """``click.echo`` for a module that says what it does, of files and names that are anyone's."""
    click.echo(_plain(text), err=err)


def _said(error) -> str:
    """An error as it may be printed: with no password that a path or URL in it carried (``//user:pw@host``), and nothing a terminal acts on.

    A ``KeyError`` is said in its own words: as a string it is the repr of
    what it was raised with, the whole message in quotes.
    """
    from chartbook.config import without_credentials

    if isinstance(error, KeyError) and len(error.args) == 1 and isinstance(error.args[0], str):
        return _plain(without_credentials(error.args[0]))
    return _plain(without_credentials(str(error)))


def _explain_os_error(error, snapshot: bool = False):
    """An OSError as a sentence: what a read-only store means, else the error.

    :param snapshot: Whether the command was to make a snapshot, which has to write the store: then
        `run --frozen`, which builds and writes nothing, is no way on, and is not named.
    """
    from chartbook import lock
    from chartbook.store import ReadOnlyStoreError, StoreError, default_store

    way_on = (
        "A snapshot is made only in a store that can be written." if snapshot else
        "Do it where the store can be written; or, if the store already has what the lockfile names, "
        "use `run --frozen` (or `chartbook lock inputs --check` to only check)."
    )
    if isinstance(error, ReadOnlyStoreError):
        return _said(error)  # which says why, and what to do
    refused = error.__cause__ if isinstance(error, StoreError) else error  # a file that could not be put in the store has why
    if isinstance(refused, OSError) and lock.is_read_only(refused):
        try:
            the_store = default_store()
            root = str(getattr(the_store, "root", ""))
        except Exception:  # noqa: BLE001 - the store path is unreadable
            the_store, root = None, ""
        place = str(getattr(refused, "filename", "") or "")
        if root and place.startswith(root):
            import os

            try:
                os.listdir(place)
            except PermissionError:  # it was not to be written: it may not be read
                return _said(f"The folder {place}, in your store, cannot be listed: its permissions keep you out ({refused.strerror})")
            except OSError:
                pass
            if snapshot:
                # A colleague who may read the team's store and not write to it: whom to ask, and the way on without them
                mine = (
                    "or set CHARTBOOK_STORE to the folder of a store of yours." if os.environ.get("CHARTBOOK_STORE", "").strip()  # no other is seen
                    else "or make the snapshot in a store of yours:\n  chartbook store add NAME FOLDER\n  chartbook snapshot --store NAME"
                )
                return _said(f"The store at {root} is read-only for you. No snapshot was made. Ask its owner to let you write to it, {mine}")
            return _said(
                f"The store at {the_store} is read-only for you, and this had to write "
                f"it: a git dependency's first pin and a snapshot "
                f"both put files into the store. {way_on} ({error})"
            )
    return _said(error)


def _say_frozen_builds(error, project_dir) -> None:
    """Where the files of a git dependency have no store to go to: that the pipeline builds without them, from what the lockfile names, where the stores have all of it."""
    from chartbook import lock
    from chartbook.store import NoWritableStoreError, StoreError

    if not isinstance(error, NoWritableStoreError):
        return
    try:
        report = lock.verify(project_dir, note=False)
    except (lock.LockError, StoreError, ValueError, OSError):
        return  # a store that is away, say: a way on that may not work is not named
    if report.pins and not report.problems:
        _say.to_type("Or build with the versions that chartbook.lock has:", f"chartbook run --frozen{_in_its_folder(project_dir)}", err=True)


def _run_check(project_dir):
    """Say whether a pipeline can be built from its lockfile alone, and write nothing; exit 1 if not."""
    from chartbook import lock
    from chartbook.store import StoreError

    folder = _enclosing_project(project_dir)
    try:
        report = lock.verify(folder, note=False)
    except (lock.LockError, StoreError, ValueError, OSError) as e:
        _say.error(_explain_os_error(e))
        raise SystemExit(1)
    # Built from its lockfile alone, as `chartbook run --frozen` would: not in a cycle. Found before the report,
    # whose last line says all is in the store, is said
    from chartbook import lineage
    from chartbook.snapshot import SnapshotError

    from chartbook.snapshot import pipeline_in

    loop = pipeline_id = None
    if not report.stops:
        try:
            loop, pipeline_id = lineage.cycle(folder), pipeline_in(folder)
        except (SnapshotError, ValueError, OSError):
            loop = None
    if loop is None:
        _echo_frozen_report(None, report)
        if _answer:
            _answer.lock_checked(folder, report, None, bool(report.problems), False)
    if report.problems and loop is None:
        raise SystemExit(1)
    if loop is not None:
        _say.error(
            f"{pipeline_id}: {lineage.cycle_lead(loop)}, so there is no order to build in.\n"
            + lineage.explain_cycle(loop)
        )
        raise SystemExit(1)


class _StoredIds:
    """The IDs of the pipelines a pipeline's stores hold snapshots of, read once, when first asked for."""

    def __init__(self, project_dir):
        self.project_dir = project_dir
        self._store = self._ids = None
        #: Whether a snapshot is there that cannot be read, whose pipeline is not among :attr:`ids`
        self.unread = False

    def _stores(self):
        if self._store is None:
            from chartbook.multi_store import with_dependencies
            self._store = with_dependencies(self.project_dir)
        return self._store

    @property
    def where(self) -> str:
        return str(self._stores())

    @property
    def unreachable(self) -> list:
        """The names of the stores that cannot be read now, whose pipelines are not among :attr:`ids`."""
        return [entry.name for entry in getattr(self._stores(), "entries", None) or [] if entry.gone_from_here]

    @property
    def ids(self) -> list:
        if self._ids is None:
            from chartbook.snapshot import readable_snapshots
            found, unreadable = readable_snapshots(self._stores())
            self._ids, self.unread = sorted({taken.pipeline for taken in found}), bool(unreadable)
        return self._ids


def _bare_name_in_stores(name, stored, itself, with_options=""):
    """The ID of the one pipeline in the stores that a bare name names; ValueError if none does, or several.

    As `chartbook get-docs` and `data.load(pipeline=...)` read a bare name:
    the ID itself if the stores hold a bare one, else the one whose name
    part it is. A bare ID is never cloned from a host, so one the stores
    do not hold could never be pinned.

    :param with_options: The options the command was typed with, for the one that is offered: `` --as rain``.
    """
    from chartbook.identity import close_to, match_pipeline_ref
    from chartbook.missing import _quoted

    others = [i for i in stored.ids if i != itself]  # never itself, when another has the name too
    matching = [i for i in others if i.rsplit("/", 1)[-1] == name]
    near = close_to(others, name)
    if stored.unreachable:
        # The one it names among those read may not be the only one
        from chartbook.lock import once_it_is_there

        scoped = [f"To take {'the one' if len(matching) == 1 else 'one'} that is in your other stores:", f"  chartbook add {_quoted(matching[0])}{with_options}"] if matching and "/" in matching[0] else []
        raise ValueError("\n".join([
            f"{_the_stores(stored.unreachable)} cannot be reached, and may have {'another' if matching else 'a'} pipeline named {name}. Nothing was written."
            + (f" Did you mean {near}?" if near and not matching else ""),
            *once_it_is_there(stored.unreachable, f"chartbook add {_quoted(name)}{with_options}"), *scoped,
        ]))
    try:
        found = match_pipeline_ref(others, name, where="your stores")
    except KeyError:
        raise ValueError(
            f"{name} names more than one pipeline in your stores: {', '.join(matching)}. Nothing was written.\n"
            f"Add one by its ID:\n  chartbook add {_quoted(matching[0])}{with_options}"
        ) from None
    if found is not None:
        return found
    if itself is not None and name == itself.rsplit("/", 1)[-1]:
        return itself
    if near:
        raise ValueError(f"No pipeline is named {name}. Did you mean {near}?\n  chartbook add {_quoted(near)}{with_options}")
    raise ValueError(
        f"No pipeline is named {name}. Nothing was written.\n"
        + (f"Your stores have: {_say.a_few(others, 8)}\n" if others else "Your stores have no snapshots yet.\n")
        + f"They are: {stored.where}\nIf it is in another store, add that one first:\n  chartbook store add NAME FOLDER"
    )


def _the_stores(names) -> str:
    """The subject of what is said of stores: ``The store lab``, ``The stores lab, team``."""
    return f"The store{'' if len(names) == 1 else 's'} {', '.join(names)}"


def _unpinnable_bare_name(declared, name, stored):
    """How a [dependencies] entry under a bare name that no store holds is described; None if it is not one.

    An older `chartbook add NAME` wrote such an entry and left it: it can
    never be pinned, and code naming NAME reads it rather than the pipeline
    meant.
    """
    entry = declared.get(name)
    if not isinstance(entry, dict) or "path" in entry or "git" in entry:
        return None
    named = entry.get("id", name)
    if not isinstance(named, str) or "/" in named or named in stored.ids:
        return None
    if stored.unreachable:
        return None  # it may be in one of those: deleted on this advice, its pin was lost
    return f"a bare ID the store at {stored.where} has no snapshot of, so it cannot be pinned"


@main.command("add", short_help="Declare a dependency on another pipeline, and pin it")
@click.argument("pipeline")
@click.option("--as", "key", metavar="NAME", help="The name to know it by in code, PIPELINE by default (`NAME:dataframe`)")
@click.option("--commit", metavar="COMMIT", help="Take its snapshots at this commit (the start of one), not the newest")
@click.option("--project-dir", type=_Path(), help="Path to the pipeline")
def add_command(pipeline, key, commit, project_dir):
    """Declare a dependency on another pipeline by its ID, and pin its newest snapshot from the store.

    Writes `"PIPELINE" = {}` under [dependencies] in this pipeline's
    chartbook.toml, leaving the rest of the file as it is, then runs
    `chartbook lock inputs`. The pipeline is read from its snapshots in the store
    alone: no folder of it here, and no clone. `chartbook lock inputs --update` moves the
    pin to a newer snapshot.

    A bare name (`rates`) is the one pipeline in the stores whose ID ends in
    it, and that ID is written. If several do, or none, nothing is written
    and the IDs the stores hold are listed.

    \b
    Examples:
        chartbook add acme/rates
        chartbook add rates
        chartbook add acme/rates --as rates
        chartbook add acme/rates --commit 3f2a9c1
    """
    _add_dependency(project_dir, pipeline, key=key, commit=commit)


def _stop_without_a_manifest(project_dir, code: int = 1) -> None:
    """Stop a command of a pipeline in a folder with no chartbook.toml, saying where one is."""
    from chartbook.errors import no_manifest_said

    if not (Path(project_dir) / "chartbook.toml").is_file():
        if _answer:
            _answer.code = "not_found"
        _say.error(no_manifest_said(project_dir))
        raise SystemExit(code)


def _add_dependency(project_dir, pipeline, key=None, commit=None):
    """Write a dependency into a pipeline's manifest and pin it, as `chartbook add` does; exit 1 where it cannot be.

    For the command, and for a run that offers to declare a pipeline its
    build read without declaring it (:func:`_offer_to_add`). One at a time:
    two at once would each keep only its own, and one that is taken back
    would take the other with it.
    """
    from chartbook.lock import _one_at_a_time

    project_dir = _enclosing_project(project_dir)
    with _one_at_a_time(Path(project_dir) / "chartbook.toml"):
        _add_dependency_now(project_dir, pipeline, key, commit)


def _add_dependency_now(project_dir, pipeline, key, commit):
    from chartbook import lock
    from chartbook.identity import validate_pipeline_id
    from chartbook.manifest import dependency_line, validate_dependencies, with_dependency
    from chartbook.missing import _quoted

    # The command to come back with once what is missing is built. With --commit the entry is taken out again, so it is
    # this one, as it was typed; else the entry stays, a second add of it would be refused, and what is left is to pin it
    again = " ".join(
        ["chartbook add", _quoted(pipeline)] + ([f"--as {_quoted(key)}"] if key else []) + [f"--commit {_quoted(commit)}"]
    ) if commit else "chartbook lock inputs"
    from chartbook.store import StoreError

    manifest_file = project_dir / "chartbook.toml"
    _stop_without_a_manifest(project_dir)
    try:
        # Before anything is written: a manifest for a newer ChartBook is not edited by this one
        from chartbook.manifest import _read_manifest_file, require_chartbook

        if manifest_file.is_file():
            require_chartbook(_read_manifest_file(project_dir), str(manifest_file))
            # An entry in an emptied file reads as "this project depends on that alone", and the other pins would go
            try:
                pins = lock.read_lock(project_dir)
            except (lock.LockError, ValueError, OSError):
                pins = None  # refused by the pin below, which also says that nothing was added
            if pins is not None:
                lock._refuse_an_emptied_manifest(project_dir, pins)
        repository = None
        if "://" in pipeline or pipeline.startswith("git@"):
            from chartbook.identity import id_from_address, remote_to_web_url
            repository = remote_to_web_url(pipeline)
            pipeline = id_from_address(pipeline)
            if pipeline is None:
                raise ValueError("The dependency must name a repository URL")
        validate_pipeline_id(pipeline)
        from chartbook.snapshot import SnapshotError, pipeline_in

        try:
            itself = pipeline_in(project_dir)
        except (SnapshotError, ValueError):
            itself = None
        with open(manifest_file, encoding="utf-8", newline="") as f:  # as it is, line endings included
            text = f.read()
        from chartbook import tomlfile

        declared = tomlfile.loads(text).get("dependencies")
        declared = declared if isinstance(declared, dict) else {}
        stored = _StoredIds(project_dir)
        as_named = f" --as {_quoted(key)}" if key else ""
        with_options = f"{as_named}{f' --commit {_quoted(commit)}' if commit else ''}"
        if not repository and "/" not in pipeline:
            if pipeline in declared and not key:
                stale = _unpinnable_bare_name(declared, pipeline, stored)
                if stale:
                    raise ValueError(
                        f"[dependencies] has {pipeline!r} already, as {stale}. Delete its line in "
                        f"{manifest_file}, then run `chartbook add {pipeline}` again."
                    )
            else:
                # A bare name is the one pipeline in the stores whose ID ends in it
                pipeline = _bare_name_in_stores(pipeline, stored, itself, with_options)
        if pipeline == itself:
            raise ValueError(f"{pipeline} is this pipeline itself: a pipeline cannot depend on itself.")
        in_capitals = next((one for one in declared if one != pipeline and one.casefold() == pipeline.casefold()), None)
        if in_capitals is not None and in_capitals != key:
            raise ValueError(
                f"[dependencies] in {manifest_file} has {in_capitals!r}, which differs from {pipeline} in capitals alone, and they count. "
                f"If {pipeline} is the one, delete the line of {in_capitals!r} and run `chartbook add {_quoted(pipeline)}{as_named}` again. "
                f"Nothing was written."
            )
        # What the ID was likely meant for, where every store was read and none has it: nothing is written for a slip
        from chartbook.identity import CAPITALS_COUNT, close_to

        meant = near = None
        if not repository:
            with contextlib.suppress(StoreError, OSError):  # a store that cannot be read is said by the pin
                if pipeline not in stored.ids and not _beside(project_dir, pipeline):
                    near = close_to([one for one in stored.ids if one != itself], pipeline)
                    meant = near if not stored.unread and not stored.unreachable else None
        if meant and meant.casefold() == pipeline.casefold():
            raise ValueError(f"No pipeline is named {pipeline}. Did you mean {meant}? {CAPITALS_COUNT}\n  chartbook add {_quoted(meant)}{with_options}")
        key = key or pipeline
        entry = {"repository": repository} if repository else {}
        if key != pipeline:
            entry["id"] = pipeline
        if commit:
            entry["commit"] = commit
        changed = with_dependency(text, key, entry, _in_its_folder(manifest_file.parent))
        validate_dependencies(tomlfile.loads(changed).get("dependencies") or {}, project_dir)
        # A bare name left by an older `chartbook add`, which code naming the bare name reads instead
        bare = pipeline.rsplit("/", 1)[-1]
        stale = _unpinnable_bare_name(declared, bare, stored) if bare != pipeline and bare != key else None
    except (ValueError, OSError, StoreError, lock.LockError) as e:
        _say.error(_explain_os_error(e))
        raise SystemExit(1)
    try:
        from chartbook.lock import _write_in_its_place

        _write_in_its_place(manifest_file, changed)
    except OSError as e:
        _say.error(f"{manifest_file} could not be written: {_explain_os_error(e)}")
        raise SystemExit(1)
    if stale:
        click.echo(
            f"[dependencies] also has {bare!r}, as {stale}: `{bare}:NAME` reads that entry, not "
            f"{pipeline}. Delete its line in {manifest_file}.",
            err=True,
        )

    from chartbook import lock as _lock

    lock_file = Path(manifest_file).parent / _lock.LOCK_FILE
    try:
        lock_before = lock_file.read_bytes()
    except FileNotFoundError:
        lock_before = None
    except OSError:
        lock_before = False  # not read: never put back

    refused: list = []
    slip_said = (
        f"No pipeline is named {pipeline}. Did you mean {meant}?\n  chartbook add {_quoted(meant)}{with_options}\n"
        f"If {pipeline} is right, and is still to be built, write its line under [dependencies] yourself:\n  {dependency_line(key, entry)}"
    ) if meant else ""

    def lock_now():
        try:
            return lock_file.read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            return False

    def put_back(after_error=False):
        try:
            put_back_or_raise(after_error)
        except OSError as error:  # a full disk: said, and what is left to do by hand
            click.echo(
                f"{pipeline} was not pinned, and its line could not be taken out of {manifest_file} again: {_explain_os_error(error)}. "
                f"Delete it there yourself: {dependency_line(key, entry)}",
                err=True,
            )

    def put_back_or_raise(after_error):
        # A dependency whose pin would close a cycle, or lead into one, or that has no pin, is not added either.
        # The lockfile goes back with the manifest, so that the two agree (a pin with problems writes it, and may
        # raise requires_chartbook); a pin that failed after its lockfile was written leaves the add standing
        if after_error and lock_now() != lock_before:
            return
        refused.append(key)
        relocked = lock_before is not False and lock_now() != lock_before
        if relocked:
            if lock_before is None:
                lock_file.unlink(missing_ok=True)
            else:
                _lock._write_in_its_place(lock_file, lock_before.decode("utf-8"))
        _lock._write_in_its_place(manifest_file, text)
        if relocked and lock_before is not None:
            # The pin wrote the store's note of the lockfile it put back, for `store gc`: the note goes back to
            # what the lockfile pins, so a pin it dropped is kept again. Best done: a note left as the pin wrote it
            # keeps less, and `chartbook lock inputs` writes it again
            try:
                from chartbook.multi_store import with_dependencies

                _lock.write_note(lock_file, _lock.read_lock(lock_file), with_dependencies(lock_file.parent))
            except Exception:  # noqa: BLE001 - the refusal below is what is said; the note is written again by the next pin
                pass
        click.echo(f"{pipeline} was not added: {_near(manifest_file)} is as it was.", err=True)
        if _answer:
            _answer.not_added(pipeline, manifest_file)
        if relocked:
            click.echo(f"{_near(lock_file)} is put back as it was too.", err=True)

    try:
        pinned = False
        _run_pin(project_dir, on_refused=put_back, unpinned_refuses=key if commit else None, again=again, slip=(key, pipeline, slip_said) if meant else None, only=key)
        pinned = True
    except KeyboardInterrupt:
        if meant and not refused:  # stopped while it was looked for: a likely slip is not left in the manifest
            put_back()
            click.echo(slip_said, err=True)
        raise
    finally:
        # Said once it is so: a pin that is refused takes it out again, and one that failed later leaves it
        if not refused:
            click.echo(f"{_say.good('Added')} to [dependencies] in {_near(manifest_file)}: {dependency_line(key, entry)}")
            if _answer and _answer.result is not None:
                _answer.give(pipeline=pipeline, dependency=key, path=manifest_file, pins=_answer.taken())
            if near and not meant and not pinned:
                click.echo(f"Did you mean {near}? A store that could not be read may have {pipeline}, so it is added.", err=True)
            try:
                nowhere = not repository and pipeline not in stored.ids and not stored.unread and not stored.unreachable
            except (StoreError, OSError, ValueError):
                nowhere = False  # a store that is away or cannot be read: said by the pin
            if nowhere and not pinned:
                # It may be one yet to be built here, or a slip: the project does not build until it is one or the other
                click.echo(f"If {pipeline} is not the ID you meant, delete that line and add the right one.", err=True)
                if stored.ids:
                    click.echo(f"Your stores have: {', '.join(stored.ids[:8])}{' and more' if len(stored.ids) > 8 else ''}", err=True)


def _say_not_in_store(said: list, is_the_error: bool = True) -> None:
    """The list of what is to be built first (:func:`chartbook.missing.said`): the error, unless another follows, and below it each pipeline with what to type."""
    first, *rest = said
    if is_the_error:
        _say.error(first)
    else:
        _say.line(first, err=True)
    for line in rest:
        _say.line(line, err=True)


def _beside(project_dir, pipeline: str) -> bool:
    """Whether a folder beside this project calls itself by an ID: the pipeline next door, not yet snapshotted, is no misspelling."""
    from pathlib import Path

    from chartbook.check import _id_at

    here = Path(project_dir).resolve()
    try:
        return any(_id_at(file.parent) == pipeline for file in here.parent.glob("*/chartbook.toml") if file.parent != here)
    except OSError:
        return False


@main.command()
@click.option("--project-dir", type=_Path(), help="Path to the pipeline")
@click.option(
    "--deep",
    is_flag=True,
    help="Also refuse if any snapshot upstream has a gap in its own lineage (see `chartbook lineage`)",
)
@click.option("--store", "store_names", multiple=True, help="Write to this catalog store (repeat for several)")
@click.option(
    "--complete",
    is_flag=True,
    help="Keep this snapshot complete: every file of it in one folder of the store, which is named. Without it the store may keep one as an increment, with only the files that changed",
)
@click.option(
    "--as-is",
    "as_is",
    is_flag=True,
    help="Take what is on disk as it is, without holding it against the last build `chartbook run` made here. Where that would have refused it, the snapshot says why",
)
@click.option("--no-gc-reminder", is_flag=True, help="Do not say what `chartbook store gc` would clear")
def snapshot(project_dir, deep, store_names, complete, as_is, no_gc_reminder):
    """Declare this pipeline's build ready for the pipelines that depend on it.

    Every asset the pipeline declares and has built is copied into the
    store, labelled with the commit the pipeline is at. That is a snapshot,
    and it is what other pipelines pin: they never read this folder. With
    the bytes go the pipeline's own index at that commit and the files a
    site needs (the manifest, the README, the write-ups, the site pages),
    only those git tracks, so a version's site can be built from the store.

    Everything in the pipeline's folder must be committed first. The label
    says "this is what that commit built", and with uncommitted changes it
    would not be true. What git ignores, such as built data, does not count.

    `chartbook run` builds and makes no snapshot: you type this when a
    build is one that others should read. It does not run the build. It
    holds what is committed, and what is on disk, against the note the
    last `chartbook run` left here: the files it built from, and the
    files it left. Where they differ it stops and names them, since the
    label would say that this commit built files it did not. Build again.
    --as-is takes what is on disk as it is: for files you built from this
    commit another way (doit by hand, a notebook, a long job), or where
    what changed does not bear on them (a README). A pipeline with no
    `build` script is not asked: it commits what it declares. It stops
    too where a `keep = true` output on disk is the version of a commit of
    another branch, as after a switch of branches.
    `chartbook run --snapshot` is the two in one command. Typed into the
    build that `chartbook run` runs (a Makefile's or a dodo.py's last
    step), it stops and says so, since that build has not ended: take it
    out and use `chartbook run --snapshot`, or make it --as-is there.

    A pipeline that depends on this one keeps the snapshot it pinned,
    however many you make after it. It gets a newer one with
    `chartbook lock inputs --update`, and not before.

    Where little has changed since an earlier snapshot, the store keeps
    this one in less room, as an increment: its folder there holds only
    the files that differ. To whatever reads or pins it, it is a snapshot
    like any other. --complete keeps it complete, a folder that stands by
    itself and can be copied as it is, and says where that folder is. A
    complete one of the same files that is there already is named only
    once each of its files has been read and found to be what its record
    says; otherwise a new one is made.

    \b
    Examples:
        chartbook snapshot
        chartbook snapshot --project-dir ../fed_yield_curve
        chartbook snapshot --complete
    """
    from chartbook import lock
    from chartbook import snapshot as snapshots
    from chartbook.store import NoWritableStoreError, StoreError

    project_dir = _enclosing_project(project_dir)
    here = _in_its_folder(project_dir)
    if not as_is:
        _refuse_inside_its_own_build(project_dir, here)
    try:
        # A store that takes no snapshot (one ChartBook 0.5 laid out, one that may only be read) says so first, as
        # `chartbook run --snapshot` has it say before it builds: a person told first to build would build for nothing
        try:
            stores = _stores_take_a_snapshot(project_dir, store_names)
        except NoWritableStoreError as none:
            if not _open_a_store_of_yours(none, "No snapshot was made."):
                raise
            stores = _stores_take_a_snapshot(project_dir, store_names)
        mixed: list = []
        ran_by_chartbook, let_through = _held_against_its_build(project_dir, here, deep, store_names, complete, as_is)
        if not as_is:
            from chartbook import built

            with_options = _options_typed(deep, store_names, complete) + here
            mixed = snapshots.refuse_another_branchs(project_dir, stores, f"chartbook snapshot {built.AS_IS}{with_options}")
            for one in mixed:
                _say.warning(f"{one.name} is kept, and what is on disk is {one.said}. {snapshots.ITS_OWN_SCORES}")
            if mixed:
                _say.to_type(*snapshots.put_back_said(mixed, project_dir))
        else:
            let_through += snapshots.another_branchs(project_dir, stores)
        # The stores the check asked, so that what it asked of each is not asked again
        report = snapshots.make(
            project_dir, store=stores, deep=deep, store_names=list(store_names) or None, complete=complete,
            built_by_run=ran_by_chartbook, let_through=tuple(let_through), own_scores=snapshots.own_scores_of(mixed),
        )
    except (snapshots.SnapshotError, StoreError, ValueError, OSError) as e:
        said = _explain_os_error(e, snapshot=True)
        if isinstance(e, snapshots.NothingToSnapshot) and here:
            # The command it names builds this pipeline from wherever the snapshot was typed
            said = said.replace("Build it first: `chartbook run`.", f"Build it first: `chartbook run{here}`.")
        _say.error(said)
        # Nothing of it is there to take: each thing, and why, since the run that built it said only
        # that this command makes a snapshot. A reason may run to several lines (an engine's own
        # message): its first says it
        not_built = list(getattr(e, "not_built", None) or ())
        for line in _say.first(f"  not built: {_in_its_pipeline(name)} ({(str(why).splitlines() or [''])[0]})" for name, why in not_built):
            click.echo(line, err=True)
        if isinstance(e, snapshots.NothingToSnapshot) and not_built:
            # Its line names `chartbook run`, which stops for a kept asset the store has
            _say_kept_to_restore_first(project_dir, here)
        marks = _a_merge_left_marks(project_dir)
        if marks is not None:
            click.echo(marks, err=True)
        elif _only_the_lockfile_is_uncommitted(project_dir, e):
            # A run wrote it, and its owner commits it. On no branch, at a commit that somebody pinned, a commit would be
            # one nobody else has, and a snapshot of that meets no pin: there the run that passes over the lockfile
            if snapshots.on_a_branch(project_dir):
                _say.line("Only chartbook.lock is not committed. Commit it, then snapshot again.", err=True)
            else:
                _say.to_type("Only chartbook.lock is not committed. This commit is on no branch, so leave it, and type:", f"chartbook run --snapshot{here}", err=True)
        raise SystemExit(1)

    _echo_snapshot(report, folder=project_dir)
    if _answer:
        _answer.snapshotted(report)
    _warn_of_numbers_not_stored(project_dir, here)
    for line in lock.displays_said((one.asset, one.message) for one in report.without_displays):
        click.echo(line, err=True)
    _say_another_repository_claims(report)
    _say_where_a_snapshot_shows(_is_a_first(report) and not getattr(report, "asked_complete", False))
    try:
        from chartbook.snapshot import pipeline_in

        which = pipeline_in(Path(project_dir) if project_dir else Path("."))
    except Exception:  # noqa: BLE001 - a reminder never fails the command; without an ID, say of the whole store
        which = None
    _remind_of_gc(no_gc_reminder, pipeline=which)


def _warn_of_numbers_not_stored(project_dir, here: str) -> None:
    """Say, in one warning, that the snapshot just made has numbers in its pages or its paper that are not the stored ones, or that nothing checks.

    `chartbook run` looks after its build, and stops. Nothing else looks
    before a snapshot of a pipeline with no `build` script, of one built
    another way (--as-is), or of one whose text changed after its build:
    the catalog would show the number, and nobody would have been told.
    """
    from chartbook.check import shown_file, wrong_numbers
    from chartbook.manifest import load_manifest

    unlisted: list = []
    uncompared: list = []
    try:
        folder = Path(project_dir or ".").resolve()
        wrong = wrong_numbers(load_manifest(folder), folder, tex=True, unlisted=unlisted, uncompared=uncompared)
    except Exception:  # noqa: BLE001 - what cannot be checked, `chartbook run --check` says; the snapshot is made
        return
    if not wrong and not unlisted and not uncompared:
        return
    said = []
    one = len(wrong) == 1
    if wrong:
        pages = list(dict.fromkeys(shown_file(problem.file, folder) for problem in wrong))
        said.append(
            f"{_say.count(len(wrong), 'number')} cited in {_say.a_few(pages)} {'is' if one else 'are'} not the stored "
            f"{'one' if one else 'ones'}, and the snapshot has {'it' if one else 'them'} as written."
        )
    if unlisted:
        # A paper that git tracks and tex_files does not reach: its numbers look checked, and are not
        papers = list(dict.fromkeys(shown_file(problem.file, folder) for problem in unlisted))
        said.append(
            f"Citations in {_say.a_few(papers)} are not checked, since {'it is' if len(papers) == 1 else 'they are'} "
            f"not in tex_files, and the snapshot has their numbers as written."
        )
    if uncompared:
        pages = list(dict.fromkeys(shown_file(one.file, folder) for one in uncompared))
        said.append(
            f"{_say.count(len(uncompared), 'number')} cited in {_say.a_few(pages)} {'has' if len(uncompared) == 1 else 'have'} no stored value here to be compared with, "
            f"and the snapshot has {'it' if len(uncompared) == 1 else 'them'} as written."
        )
    _say.warning(_say.then("\n".join([*said, f"To see {'it' if len(wrong) + len(uncompared) == 1 and not unlisted else 'each'}:"]), f"chartbook run --check{here}"))


def _refuse_inside_its_own_build(project_dir, here: str) -> None:
    """Stop a `chartbook snapshot` that the build `chartbook run` is running of this same pipeline runs (a Makefile's or a dodo.py's last step).

    The run's note of that build says it is still building until the build
    ends, so the snapshot could never be held against it: each run would
    fail. What to change is said instead.
    """
    from chartbook import built
    from chartbook import run as runner
    from chartbook import snapshot as snapshots
    from chartbook.manifest import BUILD_SCRIPT

    if not runner.running(project_dir or ".", BUILD_SCRIPT):
        return
    try:
        pipeline = snapshots.pipeline_in(project_dir)
    except (snapshots.SnapshotError, OSError, ValueError):
        pipeline = "This pipeline"
    _say.error(
        f"{pipeline}: `chartbook snapshot` is run by its own build, inside `chartbook run`, so the build it "
        f"would be held against has not ended."
    )
    click.echo(
        f"  Take `chartbook snapshot` out of the build script, and make the snapshot after the build: "
        f"`chartbook run --snapshot{here}` builds and then makes it. Or, to take what is on disk as it is, "
        f"make it `chartbook snapshot {built.AS_IS}` in the script.",
        err=True,
    )
    raise SystemExit(1)


def _stores_take_a_snapshot(project_dir, store_names):
    """Stop `chartbook snapshot` where a store it would write to takes no snapshot, in that store's own words (:func:`chartbook.snapshot.check_stores_take_one`); the stores, as asked, or None.

    Where the folder holds no pipeline, or its manifest cannot be read,
    nothing is asked: the snapshot itself says that, in its own words.
    """
    from chartbook import snapshot as snapshots

    try:
        pipeline = snapshots.pipeline_in(project_dir)
    except (snapshots.SnapshotError, OSError, ValueError):
        return None
    return snapshots.check_stores_take_one(pipeline, list(store_names) or None)


#: In the context of a command, once it has opened a store of the user's: the snapshot after it says nothing of it again
_OPENED = "chartbook.store_opened"


def _store_just_opened() -> bool:
    ctx = click.get_current_context(silent=True)
    return ctx is not None and bool(ctx.meta.get(_OPENED))


def _open_a_store_of_yours(none, nothing: str) -> bool:
    """Where every store of the catalog is read-only: offer to open one of the user's own; whether it was, and the command goes on.

    A project somebody shared is then in two stores, theirs to read and
    one's own to write, which is how it is meant to be. Asked where a
    person is there to answer, in two short lines. Enter opens the store
    that is offered, and a folder typed in its place is opened instead.
    Nobody to ask: False, and the command says what to type.

    :param none: The refusal (:class:`chartbook.store.NoWritableStoreError`).
    :param nothing: What a no leaves undone, in a sentence.
    """
    import os

    from chartbook.catalog_config import _is_a_folder_typed, open_own_store
    from chartbook.config import get_global_catalog_path
    from chartbook.multi_store import Stores
    from chartbook.store import NoWritableStoreError, StoreError, marker_there

    offered = getattr(none, "offered", None)
    if not isinstance(none, NoWritableStoreError) or offered is None or _answer is not None or not _can_ask():
        return False
    stores = Stores.configured()
    there = marker_there(os.path.expanduser(offered.url))
    click.echo(none.why, err=True)
    if os.path.realpath(stores.catalog) != os.path.realpath(get_global_catalog_path()):  # an organization's, say, which others read
        click.echo(f"It will be added to {_near(stores.catalog)}.", err=True)
    while True:
        try:
            answer = _read_answer(f"{'Use your store' if there else 'Open one'} at {_near(os.path.expanduser(offered.url))}? [Y/n, or another folder]:").strip()
        except (click.Abort, EOFError, KeyboardInterrupt):
            click.echo("", err=True)
            answer = "n"
        word = answer.lower()
        if word in ("n", "no"):
            click.echo(nothing, err=True)
            raise SystemExit(1)
        if word in ("", "y", "yes"):
            name, url = offered.name, offered.url
        elif _is_a_folder_typed(answer):
            name, url = "", answer
        else:
            click.echo("  Type y, n or a folder, such as ~/my-store.", err=True)
            continue
        try:
            opened = open_own_store(stores, url, name)
        except (ValueError, StoreError, OSError) as error:
            with contextlib.suppress(ValueError, StoreError, OSError):
                stores = Stores.configured()  # as another command may have left it while this one waited
            since = stores.default_entry()
            if since is not None:
                click.echo(f"Your catalog has a store to write to now: {_printable(since.name)}, at {_near(since.store)}.", err=True)
                return True
            click.echo("  " + _said(error).replace("\n", "\n  "), err=True)
            continue
        whose = f"{_printable(opened.owner)}'s" if opened.owner else "your"
        click.echo(f"{'Added' if opened.was_there else 'Opened'} {whose} store, {opened.name}, at {_near(opened.root)}.", err=True)
        click.get_current_context().meta[_OPENED] = True
        return True


def _options_typed(deep: bool, store_names, complete: bool) -> str:
    """The options of the snapshot command that was typed, for the one that is printed to be typed next."""
    from chartbook.missing import _quoted

    return "".join([
        " --deep" if deep else "", *(f" --store {_quoted(name)}" for name in store_names), " --complete" if complete else "",
    ])


def _held_against_its_build(project_dir, here: str, deep: bool, store_names, complete: bool, as_is: bool) -> "tuple[bool, list[str]]":
    """Hold a pipeline's folder against what the last `chartbook run` built here, before a snapshot of it is made; whether ChartBook ran the build, and what is let through.

    Stops the command where the files are not the build's
    (:mod:`chartbook.built`), with what differs and the two ways on. Not
    where something is uncommitted, or the folder cannot be read: the
    snapshot itself says that, in its own words. With ``--as-is`` nothing
    stops, and the snapshot records why it would have been refused.
    """
    from chartbook import built
    from chartbook import snapshot as snapshots

    try:
        if snapshots.uncommitted(project_dir):
            return False, []
        if not built.built_files(project_dir):
            from chartbook import hashing
            from chartbook.resolve import declared_files

            if not any((found := hashing.find_files(abs_path)) and found.files for _, _, abs_path in declared_files(project_dir)):
                return False, []  # not committed, or nothing built at all: the snapshot names each thing
        pipeline = snapshots.pipeline_in(project_dir)
    except (snapshots.SnapshotError, FileNotFoundError, NotADirectoryError, ValueError):
        return False, []  # no pipeline there, no repository, a manifest that is no TOML: the snapshot says so
    except OSError as error:  # an output in a folder that may not be opened: it was taken for one not built, and left out
        _say.error(_said(error))
        raise SystemExit(1) from None
    try:
        return built.check(project_dir, pipeline), []
    except built.NotHeld as refusal:
        if as_is:
            return False, built.let_through(refusal, pipeline)
        first, *rest = built.said(refusal, pipeline, here, _options_typed(deep, store_names, complete))
        _say.error(first)
        for line in rest:
            click.echo(line, err=True)
        _say_kept_to_restore_first(project_dir, here)
        raise SystemExit(1) from None


def _say_kept_to_restore_first(project_dir, here: str) -> None:
    """After a snapshot's refusal that names `chartbook run`: where a kept asset is not on disk and the store has it, that run stops before the build, so `chartbook restore` comes first.

    Said only where it is so (:func:`chartbook.run.kept_missing`); a
    manifest or a store that cannot be read says nothing more here.
    """
    from chartbook import run as runner
    from chartbook.snapshot import SnapshotError, in_another_format
    from chartbook.store import StoreError

    try:
        kept = runner.kept_missing(project_dir)
    except (ValueError, OSError, StoreError, SnapshotError):
        return
    if not kept:
        return
    names = ", ".join(name for name, _, _ in kept)
    it = "them" if len(kept) > 1 else "it"
    back = not all(in_another_format(project_dir, name, taken) for name, _, taken in kept)
    click.echo(
        f"  Kept, and not on disk: {names}. `chartbook run{here}` stops for {it} before the build: first "
        + (f"`chartbook restore{here}`, which puts {it} back from the store, or " if back else "")
        + f"`chartbook run --remake{here}`, which makes {it} again.",
        err=True,
    )


def _a_merge_left_marks(project_dir) -> "str | None":
    """What to do about a lockfile that holds a git merge's conflict marks; None where it holds none."""
    from chartbook import lock

    marks = lock.merge_marks_said(Path(project_dir or ".") / lock.LOCK_FILE)
    return f"{lock.LOCK_FILE}: {marks}" if marks else None


def _only_the_lockfile_is_uncommitted(project_dir, error) -> bool:
    """Whether a snapshot was refused for uncommitted work, and this pipeline's own lockfile, written, is all of it.

    Its own: asked of git by its path in the pipeline's folder, so not a
    file of that name in a folder below. Written: a lockfile that was
    removed is not one to commit, nor one a run would build "as it is".
    """
    from chartbook import lock
    from chartbook import snapshot as snapshots

    if not isinstance(error, snapshots.SnapshotError) or "has changes that are not committed" not in str(error):
        return False
    try:
        every = snapshots.uncommitted(project_dir)
        own = snapshots.uncommitted(project_dir, only=lock.LOCK_FILE)
        return bool(every) and every == own and all("D" not in line[:2] for line in own)
    except Exception:  # noqa: BLE001 - only to say more of an error already said
        return False


def _lineage_line(node, folder) -> str:
    """How one pipeline of a lineage is shown.

    :param folder: The folder of the pipeline whose lineage it is: this one, or that of ``--project-dir``.
    """
    made = _when(node.made_at)
    # The pipeline once, unless [dependencies] has it under another name
    named = node.label if node.label == node.pipeline else f"{node.label}: {node.pipeline}"
    if node.kind == "working":
        return f"{node.pipeline} ({f'in {_near(folder)}' if _in_its_folder(folder) else 'this folder'})"
    if node.kind == "snapshot":
        seen = " (shown above)" if node.seen else ""
        checked = "" if node.checked in ("pins", "deep") else ", made before pins were checked"
        tagged = f", tagged {', '.join(node.tags)}" if node.tags else ""
        stood = "; your build stands in for the pinned snapshot, which the store does not have" if getattr(node, "stands_in", False) else ""
        return f"{named} at {node.commit[:7]}{tagged}, made {made}{checked}{seen}{stood}"
    if node.kind == "git":
        at = f" at {node.commit[:7]}" if node.commit else ""
        return f"{node.label}: pinned from its git clone{at}; not walked further"
    if node.kind == "results":
        at = f" at {node.commit[:7]}" if node.commit else ""
        return f"{node.label}: claims and tables pinned from git{at} (mode = \"results\"); not walked further"
    if node.kind == "no_snapshot":
        return f"{node.label}: its pin names no snapshot"
    if node.kind == "nothing":
        return f"{node.label}: nothing pinned"
    if node.kind == "mismatch":
        return f"{node.label}: its snapshot at {node.commit[:7]} does not hold what was pinned"
    if node.kind == "unreadable":
        return f"{node.label}: a record that cannot be read"
    return f"{node.label}: not found in the store"


def _lineage_lines(node, folder, prefix: str = "", last: bool = True, top: bool = True) -> list:
    """A lineage as a tree, each gap under the pipeline it is at."""
    lines = [(prefix + ("" if top else ("└── " if last else "├── "))) + _lineage_line(node, folder)]
    inner = prefix + ("" if top else ("    " if last else "│   "))
    if node.taken is not None and not node.seen:
        lines += _let_through_lines(node.taken, f"{inner}{'│ ' if node.children else '  '} ")
    for gap in node.gaps:
        beside, wide = f"{inner}{'│ ' if node.children else '  '} ", _say.columns()
        why, *below = _say.short_hashes(gap).split("\n")  # below it, as the message has it: a command to copy is on its own line
        said = _say.folded(f"gap: {why}", None if wide is None else max(wide - len(beside), 30))
        lines += [f"{beside}{'  ' if number else ''}{line}" for number, line in enumerate(said.split("\n"))] + below
    for number, child in enumerate(node.children):
        lines += _lineage_lines(child, folder, inner, number == len(node.children) - 1, top=False)
    return lines


def _to_move_forward(keys, project_dir) -> str:
    """The line that moves these dependencies' pins."""
    from chartbook.missing import _quoted

    return f"chartbook lock inputs --update {' '.join(_quoted(key) for key in keys)}{_in_its_folder(project_dir)}"


# What follows the options is kept, so that `chartbook lineage claim/peak` is answered with the line that draws one asset's chain
@main.command("lineage", short_help="Show where this pipeline's data comes from", context_settings={"allow_extra_args": True})
@click.option("--project-dir", type=_Path(), help="Path to the pipeline")
@click.option("--check", is_flag=True, help="Exit 1 if there is any gap: for CI")
@click.option(
    "--rehash",
    is_flag=True,
    help="Also hash every asset of every snapshot again, with its display file and preview, which reads all of their bytes",
)
@click.pass_context
def lineage_command(ctx, project_dir, check, rehash):
    """Show where this pipeline's data comes from: every snapshot upstream, and any gap.

    Follows the pins up from this pipeline's lockfile: each snapshot it is
    pinned to, the snapshots those were pinned to, and so on. Each step is
    checked: the snapshot is in the store, what was pinned is what it
    holds (by hash), and its recorded pins cover every dependency its own
    manifest declares. Nothing is written.

    This is upstream. What rests on one of this pipeline's assets,
    downstream, is `chartbook audit --impact KIND/NAME`.

    \b
    Examples:
        chartbook lineage
        chartbook lineage --check
        chartbook lineage --rehash --json
    """
    from chartbook import lineage
    from chartbook import snapshot as snapshots
    from chartbook.store import StoreError

    if ctx.args:
        from chartbook.missing import _quoted

        raise click.UsageError(
            "`chartbook lineage` is of the whole pipeline: the snapshots it is pinned to, and theirs. For what one asset rests on:\n"
            f"  chartbook audit {' '.join(_quoted(one) for one in ctx.args)}{_in_its_folder(project_dir) if project_dir else ''}"
        )
    project_dir = _enclosing_project(project_dir)
    _stop_without_a_manifest(project_dir, code=2)
    try:
        found = lineage.walk(project_dir, rehash=rehash)
    except (snapshots.SnapshotError, StoreError, ValueError, OSError) as e:
        _say.error(_explain_os_error(e))
        raise SystemExit(2)
    gaps = found.gaps()
    if _answer:
        _answer.lineage(found, rehash, lambda keys: _to_move_forward(keys, project_dir))
    else:
        for line in _lineage_lines(found.root, project_dir):
            click.echo(line)
        rehashed = f"; {_counted(found.rehashed, 'object')} hashed again" if rehash else ""
        # One pinned from git is upstream too, and is no snapshot: none is no count to give
        walked = f"{_counted(found.snapshots, 'snapshot')} upstream" if found.snapshots else ""
        if gaps:
            click.echo(f"{_say.bad(_counted(len(gaps), 'gap'))}{f' in {walked}' if walked else ''}{rehashed}.")
        elif found.root.children:
            click.echo(f"{_say.good('No gaps')}{f': {walked}' if walked else ''}{rehashed}.")
        else:
            click.echo("It reads from no other pipeline.")
        for one in found.apart():
            first, keys = one.way()
            _say.line(one.said())
            _say.to_type(first, *([_to_move_forward(keys, project_dir)] if keys else []))
        if found.root.gaps:
            _say.to_type("To see what to do about this pipeline's own pins:", f"chartbook lock inputs --check{_in_its_folder(project_dir)}")
    if check and gaps:
        raise SystemExit(1)


@main.command("run")
@click.argument("script", required=False, default="build")
@click.option(
    "--project-dir",
    type=_Path(),
    help="Path to the pipeline, or to a catalog (default: the project the current folder is in)",
)
@click.option(
    "--force",
    is_flag=True,
    help="Build a git dependency again, even if it is built already",
)
@click.option(
    "--snapshot",
    "make_snapshot",
    is_flag=True,
    help="Build, then make a snapshot: refuse to build with anything uncommitted but chartbook.lock, and fail unless the build ends with a snapshot",
)
@click.option(
    "--frozen",
    is_flag=True,
    help="Pin nothing and write nothing before the build but the store's note for gc; refuse unless every pin is in the store and every output is locked",
)
@click.option(
    "--remake",
    is_flag=True,
    help="Build even though an asset marked keep = true is not on disk while the store has a version of it, or is not there to ask, so that the build makes it again (`chartbook restore` puts it back instead)",
)
@click.option(
    "--upstream",
    is_flag=True,
    help="First build and snapshot each pipeline this one depends on by path that has no snapshot to pin, its own first; each must be trusted and committed",
)
@click.option(
    "--complete",
    is_flag=True,
    help="With --snapshot: keep the snapshot complete, every file of it in one folder of the store, as `chartbook snapshot --complete` does",
)
@click.option("--no-gc-reminder", is_flag=True, help="After a snapshot, do not say what `chartbook store gc` would clear")
@click.option(
    "--no-output-lock",
    is_flag=True,
    help="Skip automatic locking of unlocked outputs after the build; still verifies already-locked outputs",
)
@click.option(
    "--check",
    "check_only",
    is_flag=True,
    help="Run nothing: check the manifest and the folder, and exit 1 on any problem. For CI. An output that is not built is listed, and is no problem",
)
@click.option(
    "--within",
    "within_days",
    type=click.IntRange(min=0),
    default=None,
    metavar="DAYS",
    help="With --check: fail on licenses that expire within this many days (default: 30)",
)
@click.option(
    "--policy",
    "policy_path",
    type=_Path(),
    default=None,
    help="With --check: check required fields against the [policy] of this catalog (its catalog.toml, or its folder) instead of the pipeline's own",
)
@click.option(
    "--allow-untracked",
    is_flag=True,
    default=False,
    help="With --check: allow claim and table data files and included manifests that git does not track yet (for drafting before `git add`)",
)
def run_command(script, project_dir, force, make_snapshot, frozen, remake, upstream, complete, no_gc_reminder, no_output_lock, check_only, within_days, policy_path, allow_untracked):
    """Build this pipeline: lock what it reads, run its build, look for what it made.

    \b
    What `chartbook run` does, in order:
      1. Pins whatever this pipeline depends on and has not pinned yet,
         so that its code can read it.
      2. Runs the `build` script of chartbook.toml.
      3. Looks for what chartbook.toml declares. Something with a path
         that the build did not write, or the file of a DuckDB source,
         fails the run. So does a number typed in a text or a paper
         and linked to a claim, where the data now says another.
      4. Locks the hash of each dataframe it made and has not locked yet
         in chartbook.lock, and checks the others against it. One that
         differs is a warning; --no-output-lock and --snapshot lock
         nothing.

    It makes no snapshot, which is what other pipelines read of this one
    and what the catalog shows: its last lines name the command that
    does, `chartbook snapshot`, typed once the work is committed.

    Where the build leaves reviews out of date, or a review rule of the
    policy is not met, one line after `Built` says how many, as
    `chartbook audit` counts them, and names that command. The run
    still exits 0: a run builds, and the audit judges.

    SCRIPT is a name from [scripts] in chartbook.toml, `build` unless you
    name another. Another script is only run: nothing is pinned for it or
    looked for after it.

    \b
        [scripts]
        build = "doit"
        test = "pytest"

    A pin that exists is never moved: you are told what has changed, and
    `chartbook lock inputs --update` moves pins.

    It never builds in a folder this pipeline depends on, unless you say
    --upstream (below). That folder is somebody's work, and this pipeline
    reads what is pinned, not what is there.

    A dependency that is a git repository is built once, in ChartBook's own
    clean copy of the commit, so that what it builds can be pinned. --force
    builds it again, which is how data it pulls from outside is refreshed.

    Run this in a pipeline. A catalog lists stored snapshots and runs no code.

    --snapshot is the build and a snapshot in one command, for a script
    that must end with one. It refuses to build with anything uncommitted
    but chartbook.lock, which its own pin is about to write, and where the
    catalog says the store its snapshot goes to may only be read; and it
    fails where no snapshot can be made. Its snapshot records that the
    build ran in the same command. With --complete the snapshot is kept
    complete, as `chartbook snapshot --complete` keeps one.

    \b
    Examples:
        chartbook run
        chartbook run test
        chartbook run --force
        chartbook run --snapshot
        chartbook run --snapshot --complete
        chartbook run --frozen
        chartbook run --upstream
        chartbook run --check
        chartbook run --check --within 90 --policy ../catalog

    --check runs nothing. It checks the manifest and the folder, in
    seconds, and exits 1 on any problem: a field the policy requires that
    is missing, a write-up or a note that is not there, a project name the
    site does not take, a dependency that cannot be found, a license that
    has expired or will within --within days. An output that is not built
    is listed and is no problem, since a checkout that has not been built
    is no mistake. For CI: what a run checks of its own build, a run
    checks; this asks for more (a policy, a license's date) and builds
    nothing. Whether what is pinned is in the store is `chartbook lock inputs
    --check`.

    --frozen pins nothing, and writes nothing before
    the build but, where the store can be written, its note that this
    project uses these pins: not the lockfile, no object, and no git
    dependency is fetched or built. The build runs only if the lockfile is
    complete, every pin is in the store and every output is locked, and
    the run fails if an output differs from its lock (`chartbook lock
    --check` says the same without building). For CI, and for a store you
    may only read.

    An asset chartbook.toml marks `keep = true` cost something to make. If
    one is not on disk while the store has a version of it, `build` stops
    before anything runs and says so: `chartbook restore` puts it back,
    and --remake runs the build without it, which makes it again.

    --upstream is for folders that are yours. A pipeline this one depends
    on by path, on this machine, that has no snapshot to pin and is not
    pinned yet is built first, and snapshotted once its build succeeds, so
    that this one can pin it; its own the same way, each before what
    depends on it. Each must be trusted to run, have a `build` script and
    have everything committed, and its build must leave it so. The first
    that fails stops the run.
    """
    if not script.strip():
        raise click.UsageError("The script's name is empty. Name one from [scripts] in chartbook.toml, or leave it out to run `build`.")
    if not check_only:
        _say_if_the_skill_is_stale()
    if check_only:
        with_it = [
            name for name, given in (
                (f"a script ({script})", script != "build"), ("--force", force), ("--snapshot", make_snapshot),
                ("--frozen", frozen), ("--remake", remake), ("--upstream", upstream), ("--complete", complete),
                ("--no-gc-reminder", no_gc_reminder), ("--no-output-lock", no_output_lock),
            ) if given
        ]
        if with_it:
            raise click.UsageError(
                f"--check runs nothing, so it does not go with {', '.join(with_it)}. It takes --within, --policy and --project-dir."
            )
        return _check_pipeline(project_dir, 30 if within_days is None else within_days, policy_path, allow_untracked=allow_untracked)
    if within_days is not None or policy_path is not None or allow_untracked:
        raise click.UsageError("--within, --policy and --allow-untracked go with --check: `chartbook run --check --within 90`.")
    if complete and not make_snapshot:
        # A run makes no snapshot unless it is asked for one, so there is none to keep complete
        raise click.UsageError("--complete goes with --snapshot: `chartbook run --snapshot --complete`.")
    # Options that do not go together are a usage error, exit 2, as every other pair is
    if frozen and make_snapshot:
        raise click.UsageError("--frozen pins nothing and writes no object, and --snapshot writes a snapshot. One or the other.")
    if frozen and upstream:
        raise click.UsageError("--frozen writes nothing, and --upstream builds and snapshots upstream pipelines. One or the other.")
    project_dir = _enclosing_project(project_dir)
    if _is_catalog_folder(project_dir):
        raise click.ClickException("A catalog lists stored snapshots. Run `chartbook run` in a pipeline, or orchestrate pipelines with doit.")
    from chartbook.manifest import BUILD_SCRIPT

    # Not for arguments the run refuses anyway: it says why, and nothing is recorded
    refused = (frozen and (make_snapshot or upstream)) or ((frozen or make_snapshot or upstream) and script != BUILD_SCRIPT)
    if not refused:
        _ask_before_running(project_dir, script, may_render=False, upstream=upstream)
    _run_script(
        project_dir,
        script,
        force=force,
        # Told nothing, a build makes no snapshot: its last line names the command that does
        snapshot=make_snapshot,
        frozen=frozen,
        remake=remake,
        # The command the stop for a kept asset names, as it was typed (--upstream is added by the stop itself)
        remake_command="chartbook run" + "".join(
            f" {flag}" for flag, given in (("--force", force), ("--frozen", frozen), ("--snapshot", make_snapshot), ("--complete", complete)) if given
        ) + " --remake",
        upstream=upstream,
        no_gc_reminder=no_gc_reminder,
        no_output_lock=no_output_lock,
        complete=complete,
    )


def _has_script(project_dir, script):
    """Whether a pipeline, or any pipeline of a catalog, has a script by this name."""
    from chartbook import run as runner

    try:
        steps = runner.plan(project_dir, git=False)
    except (runner.RunError, ValueError, OSError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    return any(script in step.scripts for step in steps if step.source == "asked")


#: Why a newer snapshot is left the newest (chartbook.snapshot._newer_than), as a line says of its commit
_LEFT_THE_NEWEST = {
    "follows": "a later commit",
    "main": "a commit of the main branch, which this folder is not on",
    "unknown": "a commit this clone does not have (`git fetch` may bring it)",
    "ahead": "by a clock that is ahead of this computer's",
}


def _others_wait_for_its_commit(report, folder) -> bool:
    """Whether a snapshot went to a store that other people use, by the notes in it, from a commit that is on no remote: git is asked first, and a store only then."""
    from chartbook import snapshot as snapshots
    from chartbook.config import is_this_user
    from chartbook.store import StoreError, default_store

    if not snapshots.not_pushed(folder, report.snapshot.commit):
        return False
    with contextlib.suppress(StoreError, OSError, ValueError):  # it is a remark: a store that cannot say who uses it has said so to the snapshot
        stores = default_store()
        written = [one.store for one in getattr(stores, "entries", ()) if one.name in report.stores] or [stores]
        return any(name and not is_this_user(name) for name in {root.person for one in written for root in one.roots()})
    return False


def _let_through_lines(taken, indent: str = "") -> list:
    """What a snapshot made with --as-is was let past, as a line under it says it, folded to the terminal; none for any other."""
    from chartbook.snapshot import let_through_said

    said, wide = let_through_said(taken.let_through), _say.columns()
    return [f"{indent}{line}" for line in _say.folded(said[0].upper() + said[1:], None if wide is None else max(wide - len(indent), 30)).split("\n")] if said else []


def _is_a_first(report) -> bool:
    """Whether a snapshot was made with none of its pipeline before it in the store, by what the making of it found there."""
    return bool(getattr(report, "is_a_first", False))


def _echo_snapshot(report, upstream=False, folder=None):
    """Print what making a snapshot did: that one was made, of what, and how the pipelines that depend on this one get it.

    :param folder: The pipeline's folder, for a command that is to be typed for it.
    """
    taken = report.snapshot
    built = sum(1 for record in taken.assets.values() if record.get("content_hash"))
    kept = getattr(report, "kept", None)
    newer = getattr(report, "newer", None)
    # The store is named where there is one to choose
    several = getattr(report, "stores", None) and getattr(report, "several", False)
    where = f", in store {', '.join(_printable(name) for name in report.stores)}" if several else ""
    if report.made:
        # How the store keeps it, as the report has it: complete, or as an increment on an earlier one
        how, sizes, rest = _kept_said(kept)
        click.echo(f"{_say.good('Snapshot made')}: {taken.pipeline} at {_short_hash(taken.commit)}{where}")
        click.echo(f"  {_counted(built, 'asset')}{'; ' + sizes if sizes else ''}{rest}")
        for line in _let_through_lines(taken, "  "):
            click.echo(line)
    else:
        click.echo(
            f"No new snapshot: nothing has changed since the one made {_when(taken.made_at)}, of {_short_hash(taken.commit)}{where}."
        )
    shared = getattr(report, "shared_in", None)
    if shared and not _answer and not _store_just_opened():  # --json has `passed_over`
        # Once, at the first: the project is in two stores from now on, and the first line of each snapshot names the store
        _say.note(
            f"{' and '.join(_printable(name) for name in shared)} {'is' if len(shared) == 1 else 'are'} read-only, "
            f"so your snapshots of {taken.pipeline} go to {_printable(report.stores[0])}."
        )
    for line in _say.first(f"  not built: {_in_its_pipeline(asset)} ({declared_path})" for asset, declared_path in report.not_built):
        click.echo(line)
    for model, version in report.new_versions:
        click.echo(f"  {model}: new version {version}")
    for asset, why in getattr(report, "not_hashed", ()):
        click.echo(f"  rows not hashed: {asset} ({why}). A pin of it is met by the same file, and by no rebuild.")
    for asset, why in getattr(report, "not_hashed_now", ()):
        click.echo(
            f"  rows not hashed this time: {asset} ({why}). Its bytes are in the snapshot; "
            f"`chartbook snapshot` again hashes its rows."
        )
    if getattr(report, "rows_first_said", None) is not None and report.made:
        # Made of the same files as one already here, for what that one does not say: an owner who
        # has just upgraded sees why a build that changed nothing has a new snapshot
        count = getattr(report, "rows_first_count", 0)
        click.echo(
            f"  The same files as the snapshot made {_when(report.rows_first_said.made_at)}, which says nothing of "
            f"the rows of {_counted(count, 'dataframe')}: this one records them, so that a rebuild can "
            f"meet a pin of {'it' if count == 1 else 'them'}."
        )
    if getattr(report, "reviews_first", None) and report.made:
        click.echo(
            f"  The same files as the snapshot before it, which does not say how {_say.a_few(report.reviews_first, 3)} "
            f"{'is' if len(report.reviews_first) == 1 else 'are'} made: this one does, so that another project can review {'it' if len(report.reviews_first) == 1 else 'them'}."
        )
    if getattr(report, "not_whole", None) and report.made:
        # Made of the same files as one already here, because that one lacks a file of its own in the store:
        # the one it is made in, or another this run sends it to, which is then named
        holed, files, where_it_is = report.not_whole
        more = f" and {len(files) - 1} more" if len(files) > 1 else ""
        there = f" at {_near(str(where_it_is))}" if where_it_is is not None else ""
        click.echo(
            f"  The same files as the snapshot made {_when(holed.made_at)} ({holed.path.parent.parent.name}), which "
            f"lacks {_printable(files[0])}{more} in the store{there}: this one is whole, and that one is left as it is."
        )
    if newer is not None and report.made and not report.newer_why:
        click.echo(
            f"  The same files as an earlier snapshot of this commit. The newest was one of {_short_hash(newer.commit)}, made "
            f"{_when(newer.made_at)}: this one is made so that what depends on {taken.pipeline} gets these files again."
        )
    elif newer is not None and report.made and report.newer_why != "ahead":
        # Asked for by --complete, or for what the one before lacks, in a folder that is behind
        click.echo(
            f"  This is the newest snapshot now, and what depends on {taken.pipeline} gets it. The newest was one of "
            f"{_short_hash(newer.commit)}, made {_when(newer.made_at)}, {_LEFT_THE_NEWEST[report.newer_why]}. "
            f"`chartbook snapshot` there puts that one first again."
        )
    if getattr(report, "rows_said", None):
        # Each dataframe whose file changed, beside the snapshot before this one
        # Named by its commit too: the one before may be of another branch, and its rows are then another's
        click.echo(f"  Since the one of {_short_hash(report.rows_beside.commit)}, made {_when(report.rows_beside.made_at)}:")
        for asset, told in report.rows_said:
            click.echo(f"    {_in_its_pipeline(asset)}: {told}")
    for asset in getattr(report, "index_columns", ()):
        from chartbook import rowhash

        click.echo(f"  {asset}: {rowhash.index_column_said(getattr(report, 'index_column_names', {}).get(asset) or ())}.")
    if report.index_skipped:
        click.echo(
            f"  index not recorded: {report.index_skipped}. The bytes and the documents are in the "
            f"store; `chartbook run --check` says what a docs build would refuse."
        )
    for path, why in report.documents_skipped:
        shown = path if path.isprintable() else ascii(path)  # a name may carry what a terminal would act on
        click.echo(f"  document not kept: {shown} ({why})")
    for model, label in report.skipped_labels:
        click.echo(
            f"  label not recorded: {model} {label!r}. A label is letters, digits, '.', "
            f"'_' and '-', does not read as a hash, and names a version by twelve or more "
            f"of its digits; `chartbook run --check` says the same."
        )
    if not report.made and newer is not None:
        # Not the newest, which is what a pipeline that depends on this one gets: said, or its owner would
        # take these files for what is read
        click.echo(
            f"  The newest snapshot is of {_short_hash(newer.commit)}, {_LEFT_THE_NEWEST[report.newer_why]}, made "
            f"{_when(newer.made_at)}: that is the one a pipeline that depends on this one gets."
        )
        if report.newer_why != "ahead":
            click.echo("  To have them get these files instead, make a new commit and a snapshot of it:")
            from chartbook.missing import _quoted

            there = _in_its_folder(folder) if folder is not None else ""
            click.echo(f"    git{f' -C {_quoted(folder)}' if there else ''} commit --allow-empty -m \"Same data, new version\"")
            click.echo(f"    chartbook run --snapshot{there}")
    if getattr(report, "asked_complete", False) and kept is not None and kept.folder is not None:
        # Asked for a complete one, to look at or to hand on: where it is
        click.echo(f"  {_printable(kept.folder)}")
    if report.made and folder is not None and _others_wait_for_its_commit(report, folder):
        there = _in_its_folder(folder)
        from chartbook.missing import _quoted
        from chartbook.snapshot import push_words

        _say.to_type(
            "Others use this store, and the commit is not pushed: they can read this snapshot, and not check out the code that made it. To push it:",
            " ".join([f"git{f' -C {_quoted(folder)}' if there else ''} push", *map(_quoted, push_words(folder))]),
        )
    if getattr(report, "new_store", ""):
        # A CHARTBOOK_STORE with a slip in it, or a shared folder that is not there, was made without a word
        click.echo(f"There was no store at {_near(report.new_store)}, so a new one was made there.")
    for name, other in getattr(report, "kept_otherwise", ()):
        # Each store decides for itself: one that keeps it the other way is named
        how, sizes, rest = _kept_said(other)
        click.echo(f"  Store {_printable(name)} keeps it {how}: {sizes}{rest}")
    if report.made and not upstream and not getattr(report, "asked_complete", False) and not _is_a_first(report):
        # Of a pipeline's first, on which nothing depends yet, how to see it is said (_say_where_a_snapshot_shows)
        _say.to_type("In a pipeline that depends on it, move to it with:", "chartbook lock inputs --update")


def _kept_said(kept) -> tuple:
    """How a store keeps a snapshot (:class:`chartbook.snapshot.Kept`), in the words of the lines that say one was made: how, its files and their size, and what follows.

    ``("complete", "5 files, 23.0 MB", "")``, or ``("as an increment", "2
    of 5 files, 409.6 KB", " (the rest is in the one made 2026-11-16
    09:15 UTC)")``. A count of files is of the files the record lists.
    Where the record of what an increment builds on could not be read for
    its time, no blank date is printed.
    """
    if kept is None:
        return "", "", ""
    files = _counted(kept.files, "file")
    if kept.increment:
        rest = f"the one made {_when(kept.rest_made_at)}" if kept.rest_made_at else "the one it builds on"
        return "as an increment", f"{kept.own_files} of {files} new, {_format_bytes(kept.own_bytes)}", f" (the rest is in {rest})"
    return "complete", f"{files}, {_format_bytes(kept.size_bytes)}", ""


def _offer_to_add(project_dir, report, strict, frozen, added):
    """After a build that stopped on reads of pipelines its manifest does not declare: offer to declare them, in one question; the IDs added, or none.

    Asked only where yes can work (``docs_src/design/one-command.md``): a
    person is there to answer; the run is a plain one, not ``--frozen``
    (which writes nothing) nor ``--snapshot`` (which a manifest just
    changed cannot end in); the read was made from this pipeline's own
    folder; and the stores have exactly one pipeline of that name. A name
    two pipelines share, or one the stores do not have (a folder or a
    repository, which is declared by hand), is left to the build's own
    error, as before. Yes does what `chartbook add` does.

    :param added: The IDs added before in this command: one is never
        asked of twice, so that a build that goes on failing ends.
    """
    if not report.undeclared or strict or frozen or report.failed is None or report.failed.source != "asked":
        return ()
    if not _can_ask():
        return ()
    from chartbook.snapshot import SnapshotError, pipeline_in, readable_snapshots, repository_groups
    from chartbook.store import StoreError

    try:
        itself = pipeline_in(project_dir)
    except (SnapshotError, ValueError, OSError):
        itself = None
    offered: dict = {}  # each ID, with its snapshots
    try:
        stored = _StoredIds(project_dir)
        every = readable_snapshots(stored._stores())[0]  # the stores are read once, for the names and for the lines
        stored._ids = sorted({one.pipeline for one in every})
    except (ValueError, StoreError, OSError):
        return ()  # a store that is away, or one that cannot be read: the build's error says the rest
    for asked in report.undeclared:
        try:
            found = (asked if asked in stored.ids else None) if "/" in asked else _bare_name_in_stores(asked, stored, itself)
            taken = [one for one in every if one.pipeline == found]
            # Two repositories claim the ID: which is meant is said by hand (`repository = "..."`), and a
            # bare entry could not be pinned
            if found is not None and found != itself and found not in added and len(repository_groups(taken)[0]) == 1:
                offered[found] = taken
        except (ValueError, StoreError, OSError):
            continue  # none of that name, or several, or a store that is away or cannot be read: the build's error says the rest
    if not offered:
        return ()
    one = len(offered) == 1
    click.echo(f"{report.failed.id}: its code reads from {'a pipeline' if one else f'{len(offered)} pipelines'} that chartbook.toml does not declare:", err=True)
    widest = max(map(len, offered))
    for found, taken in offered.items():
        newest = max(taken, key=lambda each: each.made_at)
        click.echo(f"  {found:<{widest}}   (in your store: {_counted(len(taken), 'snapshot')}, the newest of {newest.commit[:7]})", err=True)
    try:
        agreed = _confirm(f"Add {'it' if one else 'them'} to [dependencies] and build again?", default=True)
    except click.Abort:  # Ctrl-C, or the end of input
        click.echo("", err=True)
        return ()
    if not agreed:
        return ()
    for found in offered:
        _add_dependency(project_dir, found)
    return tuple(offered)


def _in_its_folder(folder) -> str:
    """`` --project-dir FOLDER`` for a pipeline that is not in the folder the command was typed in, to follow a command a message names; else empty.

    Quoted as this system's shell takes it, as the list of what is not in
    a store quotes a folder, so that the command can be pasted. A run's own
    stops say it the same way (:func:`chartbook.run.in_its_folder`).
    """
    from chartbook.run import in_its_folder

    return in_its_folder(folder)


def _as_a_run_says(said: str = "") -> None:
    """A line of a run as it goes on: a warning or a note goes to standard error, and looks as every other does."""
    if _answer and isinstance(said, _say.AsOne):
        return _answer.warn(said.each)
    for word, say in (("Warning: ", _say.warning), ("Note: ", _say.note)):
        if said.startswith(word):
            return say(_plain(said.removeprefix(word)))
    click.echo(said)


def _run_script(
    project_dir, script, force=False, snapshot=False, frozen=False, remake=False, remake_command="chartbook run --remake",
    upstream=False, no_gc_reminder=False, no_output_lock=False, added=(), complete=False,
):
    """Run a named script as `chartbook run` does; exit with its code if it fails.

    :param added: The dependencies this command has added to the manifest
        at the person's yes (:func:`_offer_to_add`), before running again.
    :param complete: With *snapshot*: keep the snapshot complete (``--complete``).
    """
    from chartbook import lock
    from chartbook import run as runner
    from chartbook.store import StoreError

    pinned: list = []
    checked: list = []  # what the check before each build of --frozen found

    def show_check(step, found):
        checked.append(found)
        _echo_frozen_report(step, found)

    def show_pins(step, pins):
        pinned.append((step, pins))
        # Said only when there is something to say: a pin that is not
        # simply still in place, or a lockfile that was written
        quiet = ("kept", "not_built")  # as they were the last time
        if step.source == "git":
            # ChartBook's own copy of a dependency: its lockfile goes nowhere, and its manifest is nobody's to write here
            pins.floor = None
        # What is on the list of what is not in the store is said there, once the run has stopped
        listing = getattr(pins, "not_in_store", None)
        listed = listing.keys if listing is not None else set()
        news = [event for event in pins.events if event.status != "display_away" or event in pins.displays_to_say]
        if pins.written or any(event.status not in quiet and event.dependency not in listed for event in news):
            if step.source != "asked":
                click.echo(f"{step.id}: pinning what it depends on")
            _echo_pin_report(pins, listed=listed, moving=True)
        elif getattr(pins, "floor", None) is not None:
            # Nothing of the pins to say, and a manifest that admits a ChartBook which cannot read the
            # lockfile: a run writes no manifest, and says each time which command does
            click.echo(f"{step.id}: {lock.floor_said(pins.floor, _near(pins.floor.manifest), pins.lockfile.name, lock.where_to_pin(pins.floor))}")
        if step.source != "git":
            _say_unrooted(pins.unrooted)

    try:
        report = runner.run(
            project_dir,
            script,
            echo=_as_a_run_says,
            on_pin=show_pins,
            force=force,
            snapshot=snapshot,
            on_snapshot=lambda step, made: (
                _echo_snapshot(made, upstream=step.snapshot_first, folder=step.directory),
                None if step.snapshot_first else _remind_of_gc(no_gc_reminder, pipeline=step.id),
            ),
            frozen=frozen,
            on_verify=show_check,
            remake=remake,
            remake_command=remake_command,
            upstream=upstream,
            complete=complete,
            no_output_lock=no_output_lock,
        )
    except (runner.RunError, lock.LockError, StoreError, ValueError, OSError) as e:
        if isinstance(e, runner.NoStoreToWriteError) and _open_a_store_of_yours(e.__cause__, "Nothing was built."):
            return _run_script(
                project_dir, script, force=force, snapshot=snapshot, frozen=frozen, remake=remake, remake_command=remake_command,
                upstream=upstream, no_gc_reminder=no_gc_reminder, no_output_lock=no_output_lock, added=added, complete=complete,
            )
        _say.error(_explain_os_error(e, snapshot=snapshot))
        if not snapshot:
            _say_frozen_builds(e, project_dir)
        raise SystemExit(1)

    if report.failed is not None:
        if _answer and report.script_failed:
            _answer.code = "script_failed"
        now_declared = _offer_to_add(project_dir, report, strict=snapshot, frozen=frozen, added=added)
        if now_declared:
            # Declared and pinned: the build again, which asks again if its code reads another. Not
            # --force a second time: what it rebuilds was rebuilt a moment ago, before the build that stopped
            return _run_script(
                project_dir, script, force=False, snapshot=snapshot, frozen=frozen, remake=remake,
                remake_command=remake_command, upstream=upstream, no_gc_reminder=no_gc_reminder,
                no_output_lock=no_output_lock, added=(*added, *now_declared), complete=complete,
            )
        if report.not_in_store is not None:
            from chartbook import missing

            # The command to come back with, as it was typed
            again = "chartbook run" + "".join(
                f" {flag}" for flag, given in (
                    ("--force", force), ("--snapshot", snapshot), ("--complete", complete), ("--remake", remake),
                    ("--upstream", upstream),
                ) if given
            )
            said = missing.said(report.not_in_store, again=again)
            _say_not_in_store(said, report.reason == runner.NOT_IN_STORE)
            if _answer:
                _answer.not_in_store(said, report.not_in_store)
            if report.reason == runner.NOT_IN_STORE:
                raise SystemExit(report.exit_code or 1)  # the list has said it
        if _answer and checked and checked[-1].stops:
            _answer_frozen(report, checked[-1])
        if _answer and report.not_as_it_says:
            _answer.check_failed(report, f"chartbook run --check{_in_its_folder(report.failed.directory)}")
        from chartbook.utils import and_also

        _say.error(
            # A reason that names the pipeline first already says whose it is
            and_also(
                report.reason if report.reason.startswith(f"{report.failed.id} ") else f"{report.failed.id}: {report.reason}",
                # Where others were to come after it. Not of one that is stopped by its version: what is said there is what is wrong
                "Nothing after it was run" if report.steps > 1 and "\nUpgrade: " not in report.reason else "",
            )
        )
        raise SystemExit(report.exit_code or 1)
    # How the reviews of what was built stand, as `chartbook audit` would say it now: a run builds, and the audit judges
    to_see = {step.id: _reviews_to_see(step.directory, report.manifests[step.id]) for step in report.ran if step.id in report.manifests}
    to_see = {pipeline: stand for pipeline, stand in to_see.items() if stand is not None}
    if _answer:
        _answer.ran(report, pinned, to_see)
    for step in report.to_snapshot:
        click.echo(f"{_say.good('Built')} {step.id}.")
    others = [step.id for step in report.ran if step not in report.to_snapshot]
    drew = [step.id for step in report.ran if step.id in others and not step.scripts.get(script)]  # with no script, its charts alone
    others = [one for one in others if one not in drew]
    if others:
        click.echo(f"{_say.good('Ran')} {script} in {_say.a_few(others)}.")
    if drew:
        click.echo(f"{_say.good('Drew')} the charts of {_say.a_few(drew)}.")
    for step in report.ran:
        said = _reviews_said(to_see.get(step.id, _ReviewsStand()))
        if said:
            _say.to_type(
                f"{step.id}: {said}" if len(to_see) > 1 else said,
                f"chartbook audit{_in_its_folder(step.directory)}" if to_see[step.id].problem or not to_see[step.id].listed else f"chartbook review ls{_in_its_folder(step.directory)}",
            )
    if report.snapshots:
        # Once the run is over, for the catalog that shows them: a run makes one only where it was asked to
        _say_where_a_snapshot_shows(bool(snapshot) and _is_a_first(report.snapshots[-1]))  # of an upstream's, only where a catalog is made
    # A run makes no snapshot of what it was asked to build, in whatever state the folder is: said
    # last, where it is seen, with no look at the store. To commit comes first, unless git says that
    # there is nothing to. Not under --frozen, which is for CI and for a store one may only read: a
    # snapshot is not what comes next there
    readable = "where other projects can read it too:"
    for step in () if frozen else report.to_snapshot:
        for line in runner.date_cols_missing(step.directory):
            _say.warning(line)
        there = _in_its_folder(step.directory)
        if step.id in report.not_noted:
            # A snapshot of it would be refused, for git's trust and then for the note this build could
            # not leave: what to do first is said (the note's, as the run went), and the run after it names
            # the command that makes one
            if report.not_noted[step.id]:
                click.echo(f"No note of this build was kept: {report.not_noted[step.id]}.")
            continue
        if step.id in report.linked:
            # A snapshot of it would be refused (chartbook.built): the command that makes one is not named
            from chartbook import built

            refusal = report.linked[step.id]
            what, to_do = built.linked_said(refusal, there)
            _say.line(f"It {what}, and is not a build to snapshot." if refusal.why == "links" else f"Not a build to snapshot: {what}.")
            _say.to_type(f"{to_do} Then commit, and put it in your catalog, {readable}", f"chartbook snapshot{there}")
            continue
        if step.id in report.older:
            from chartbook import older

            first, *rest = older.said(report.older[step.id])
            _say.warning(first)
            for line in (*rest, *older.to_do(report.older[step.id], there)):
                click.echo(line, err=True)  # beside the warning they are of, wherever that goes
        if step.id in report.not_as_locked and step.id not in report.misspelled:
            # A snapshot is refused until the lockfile says what was built: that comes first, and is committed with the rest
            _say.to_type("If the data was meant to change:", f"chartbook lock outputs --update{there}")
        otherwise = report.kept_otherwise.get(step.id)
        if otherwise:
            from chartbook import snapshot as snapshots

            for one in otherwise:
                _say.warning(f"{one.name} is kept, and what is on disk is {one.said}.")
            _say.to_type(*snapshots.put_back_said(otherwise, step.directory))
        if step.id in report.not_as_locked or to_see.get(step.id, _ReviewsStand()).rules_not_met:
            continue  # what comes first was said, and a snapshot is not next
        # What a build ran on is noted by asking git, so a build before there was a repository is no build to snapshot
        if step.id in report.not_in_git:
            _say.to_type(f"Put this folder in git and commit. Then, to put it in your catalog, {readable}", f"chartbook run{there}", f"chartbook snapshot{there}")
        elif step.id in report.older:
            pass  # a snapshot of it would be refused, as was just said
        elif step.id in report.build_again:
            _say.to_type(f"Commit, then build once more and put it in your catalog, {readable}", f"chartbook run{there}", f"chartbook snapshot{there}")
        elif _all_committed(step.directory):
            _say.to_type(f"To put it in your catalog, {readable}", f"chartbook snapshot{there}")
        else:
            _say.to_type(f"Commit, then put it in your catalog, {readable}", f"chartbook snapshot{there}")


class _ReviewsStand(NamedTuple):
    """How the reviews of a pipeline stand after its build, as `chartbook audit` would say it."""

    out_of_date: "int | None" = 0
    rules_not_met: "int | None" = 0
    problem: str = ""  # why neither is known
    unreadable: bool = False  # whether that is a review file that cannot be read
    listed: bool = True  # whether `chartbook review ls` has something to show
    gone: int = 0  # how many assets that are not there have reviews, which fails the audit


def _reviews_to_see(folder, manifest) -> "_ReviewsStand | None":
    """After a build: how many reviews `chartbook audit` would say are out of date, and how many review rules it would say are not met; None where it has nothing to ask.

    The audit itself is asked (:func:`chartbook.audit.reviews_to_see`),
    with the policy it would be held to, so the run's line and the audit
    cannot differ. Not where the pipeline records no review and its policy
    asks for none: there is nothing to say, and nothing is read for it but
    the policy. Where no review can be counted, a review file with the marks
    of a merge in it or a policy that cannot be read, that is what is said:
    the build succeeded all the same, and `chartbook audit` says what is
    wrong.

    :param manifest: The pipeline's manifest, as the check after the build loaded it.
    """
    import warnings

    from chartbook import audit as audit_mod

    try:
        policy, _ = _resolve_active_policy(manifest, Path(folder), None)
        if not audit_mod.may_say_of_reviews(manifest, folder, policy):
            return None
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # the audit's own warnings are the audit's to say
            # The outputs were held against chartbook.lock a moment ago, and an auditor of one's own is run by the audit
            found = audit_mod.audit_assets(folder, policy=policy, allow_auto_auditors=False, outputs=False)
    except Exception as error:  # noqa: BLE001 - it never fails a build that succeeded, and is said
        return _ReviewsStand(None, None, _said(error) or type(error).__name__)
    if found.reviews_not_read:
        return _ReviewsStand(None, None, found.reviews_not_read, unreadable=True)
    return _ReviewsStand(*audit_mod.reviews_to_see(found), listed=audit_mod.is_to_review(found), gone=found.reviewed_and_gone)


def _reviews_said(stand: _ReviewsStand) -> str:
    """The one line a run says of reviews after a build: ``2 reviews are out of date, and 1 review rule is not met. To see what is to review:``; empty where all is well."""
    if stand.problem:
        # The cause itself, with the file it names: `chartbook audit` would say no more
        return f"The reviews could not be {'read' if stand.unreadable else 'checked'}: {' '.join(stand.problem.split())}\nTo check them again:"
    parts = [
        f"{_counted(stand.out_of_date, 'review is', 'reviews are')} out of date" if stand.out_of_date else "",
        f"{_counted(stand.rules_not_met, 'review rule is', 'review rules are')} not met" if stand.rules_not_met else "",
    ]
    said = ", and ".join(filter(None, parts))
    # It fails the audit, and the numbers above may be none
    gone = f"{_counted(stand.gone, 'asset has', 'assets have')} reviews and {'is' if stand.gone == 1 else 'are'} not there, which fails `chartbook audit`" if stand.gone else ""
    said = ". ".join(filter(None, (said, gone)))
    return f"{said}. To see {'what is to review' if stand.listed else 'which'}:" if said else ""


def _all_committed(directory) -> bool:
    """Whether git has all of a pipeline's folder as it is, so that a snapshot asks for no commit; False where git does not say."""
    from chartbook import snapshot

    try:
        return not snapshot.uncommitted(directory)
    except (snapshot.SnapshotError, OSError, ValueError):
        return False


@main.command("restore", short_help="Put back files marked `keep = true` from a snapshot")
@click.argument("names", nargs=-1)
@click.option("--project-dir", type=_Path(), help="Path to the pipeline (default: the project the current folder is in)")
def restore_command(names, project_dir):
    """Put this pipeline's own assets back on disk, from its snapshots in the store.

    With no NAMES, every asset chartbook.toml marks `keep = true` that is
    not on disk: a costly output, after a clean or in a fresh clone. A
    folder that has lost some of its files gets them back beside the
    others, where those are the files of the version that comes back. Name
    assets to put those back, kept or not, as `chartbook path` names them,
    kind first: `dataframe/embeddings`, `model/forecaster`, `chart/curve`.

    Each comes from the newest snapshot of this pipeline that holds it and
    that passes chartbook.lock (its rows, for a dataframe, so newer rows
    are kept). A newer version whose file is missing or damaged in the store
    is passed over for an older one that passes, and the command says so. If
    none passes, the newest is put back, and the command says that. Where the
    newest snapshot's record cannot be read, nothing is put back. A table's
    picture comes only from a snapshot of the data that is on disk. An asset
    is written at the path the manifest declares now; the command says which
    commit and date it came from.
    The store's copy is hashed first: one that is not what its record
    says is not put back (the same bytes in an older snapshot are, where
    one holds them whole). Nothing on disk is written over: an asset that
    is there is left, and said. An asset arrives whole or not at all:
    interrupted, the command leaves no part of one at its path, and is run
    again. This is the
    mirror of `chartbook snapshot`, which copies the
    folder into the store. Whether your build tool then skips the step
    that makes the asset is its own rule; the guide on keeping costly
    outputs has the recipe for doit.

    Exits 1 if an asset named could not be put back. With no NAMES, a kept
    asset that is missing and that no snapshot holds yet (a first build) is
    said, and the command exits 0, so that CI may run it before every
    build. Where the store named by CHARTBOOK_STORE, the settings or the
    catalog is not there and a kept output is missing, it exits 1: for a
    new store, make its folder first, with the line it prints. It exits 1
    too where a snapshot with no record may hold the output, and where the
    store's folder is empty after this project's snapshots went there (a
    drive that is not mounted). The snapshots are found through the
    commits the clone has: a
    shallow clone (CI's `fetch-depth: 1`) needs `git fetch --unshallow`
    first, which the command says.

    \b
    Examples:
        chartbook restore
        chartbook restore dataframe/embeddings
        chartbook restore model/forecaster chart/curve
    """
    from chartbook import snapshot as snapshots
    from chartbook.store import StoreError, default_store

    directory = _enclosing_project(project_dir)
    # Named as `chartbook path` names them: with their kind (design §2.1)
    from chartbook.missing import _quoted

    for name in names:
        kindless = _kindless_ref_said(
            name, directory,
            lambda written: f"chartbook restore {_quoted(written)}" + (f" --project-dir {_quoted(project_dir)}" if project_dir else ""),
        )
        if kindless:
            _say.error(kindless)
            raise SystemExit(1)
    try:
        report = snapshots.restore(directory, list(names) or None, default_store())
    except (snapshots.SnapshotError, StoreError, ValueError, OSError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    for name, path, taken, size in report.put_back:
        click.echo(
            f"{_say.good('Put back')} {name}: {_near(path)}, {_format_bytes(size)}, from the snapshot of {taken.commit[:7]} made {_when(taken.made_at)}"
        )
        if name in report.remarks:
            click.echo(f"  {_printable(report.remarks[name])}")
    asked = bool(names and not report.put_back)
    for name, why in report.left:
        said = f"{name} was not put back: {_printable(why)}"
        _say.error(said) if asked and len(report.left) == 1 else click.echo(said, err=True)
        for words, command in report.ways.get(name, ()):
            _say.to_type(words, command, err=True)
    if any(why.startswith("on disk at ") for _, why in report.left):
        click.echo("To have the store's version in its place, move the file to another folder or delete it, and type this again.", err=True)
    if any(why == snapshots.NO_SNAPSHOT_HOLDS_IT for _, why in report.left) and snapshots.is_shallow(directory):
        _say.to_type("This clone is shallow, so a snapshot of an earlier commit is not found. To get the history:", snapshots.unshallow_command(directory), err=True)
    for path in report.arriving:
        click.echo(_printable(snapshots.arriving_said(path)), err=True)
    if _answer:
        _answer.restored(directory, report)
    if not names and not report.put_back and not report.left:
        click.echo("Nothing to restore: nothing marked `keep = true` is missing.")
    # Asked for by name and not put back: an error. Found missing on its own
    # and not put back (a first build, with no snapshot yet): said, and
    # nothing more, so that a CI step may run this before every build. One a
    # snapshot holds and the store could not give back is an error either way
    if (names and report.left) or report.lost:
        raise SystemExit(1)


@main.command("upgrade", short_help="Rewrite an older chartbook.toml for this ChartBook")
@click.option("--project-dir", type=_Path(), help="Path to the pipeline (default: the project the current folder is in)")
@click.option("--write", is_flag=True, help="Make the changes (by default they are only shown)")
@click.option("--private-notebooks", is_flag=True, help="Write publish = false on each notebook with neither publish nor publishable")
@click.option("--publish-notebooks", is_flag=True, help="Write publish = true on each notebook with neither publish nor publishable")
def upgrade_command(project_dir, write, private_notebooks, publish_notebooks):
    """Rewrite chartbook.toml from an older ChartBook in 0.7.0's grammar.

    Shows the changes as a diff and changes nothing; --write makes them.
    The files [project] includes names are upgraded with it, and comments,
    the order of the keys and the line endings are kept. A manifest in the
    v1 format ([config], [site], [pipeline]) is taken to 0.7.0 in one go.

    In ChartBook 0.6 a notebook with neither publish nor publishable was
    left out of `chartbook publish` but shown on sites and catalogs; 0.7.0
    publishes it everywhere unless it says publish = false. Where there is
    one, --write waits for a choice: --private-notebooks (publish = false)
    or --publish-notebooks (publish = true).

    What no rule can decide is listed for you to do by hand. Exits 0 when
    there is nothing to change, and 1 when there is (or something is left).

    This is about a project's files. ChartBook itself is upgraded by what
    installed it: `uv tool upgrade chartbook-cli`, for one.

    \b
    Examples:
        chartbook upgrade
        chartbook upgrade --write --private-notebooks
    """
    from chartbook import missing
    from chartbook import upgrade as upgrading

    if private_notebooks and publish_notebooks:
        raise click.UsageError("Choose one: --private-notebooks or --publish-notebooks.")

    def chartbook_itself() -> None:
        """For somebody who typed this to upgrade the command, and has nothing here that it changes."""
        from chartbook import _newer
        from chartbook._installs import install_line

        _newer.not_now()  # it would say the same line again
        click.echo(f"To upgrade ChartBook itself: {install_line(upgrade=True)}", err=True)

    directory = _enclosing_project(project_dir)
    notebooks = "private" if private_notebooks else "publish" if publish_notebooks else None
    try:
        plan = upgrading.plan(directory, notebooks)
    except (ValueError, OSError) as error:
        _say.error(_said(error))
        if isinstance(error, FileNotFoundError):
            chartbook_itself()
        raise SystemExit(1)

    def typed(*words) -> str:
        return missing.typed(
            ["chartbook", "upgrade", *words, *(("--project-dir", project_dir) if project_dir else ())]
        )

    # A notebook with neither publish nor publishable: 0.6 left it out of `chartbook publish`, 0.7.0 publishes
    # it everywhere. Asked of until a choice is written (either flag writes publish on each, so it is asked once)
    asked = bool(plan.keyless and not notebooks)
    said = ""
    if asked:
        names: dict = {}
        for path, name in plan.keyless:
            names.setdefault(upgrading.shown(path), []).append(name)
        listed = "; ".join(f"{', '.join(found)} (in {where})" for where, found in names.items())
        count = len(plan.keyless)
        said = (
            f"{count} notebook{'s have' if count != 1 else ' has'} neither publish nor publishable: {listed}. "
            f"In ChartBook 0.6 a notebook with neither key was left out of `chartbook publish` but shown on sites and "
            f"catalogs. In 0.7.0 it is published everywhere unless it says publish = false, which also keeps it off "
            f"shared catalogs. Choose: --private-notebooks (publish = false) or --publish-notebooks (publish = true)."
        )

    if write and asked:
        _say.error(said + " Nothing was written.")
        raise SystemExit(1)

    if write:
        try:
            written = upgrading.write(plan)
        except upgrading.NotWritten as error:
            _say.error(str(error))
            raise SystemExit(1)
        for path in written:
            click.echo(f"Upgraded {upgrading.shown(path)}")
    else:
        click.echo(upgrading.diff(plan), nl=False)
    if plan.by_hand:
        click.echo("Left for you to do by hand:")
        for path, line in plan.by_hand:
            click.echo(f"  {upgrading.shown(path)}: {line}")
    if said:
        click.echo(said)
    nothing = not plan.changed and not plan.by_hand and not asked
    if _answer:
        _answer.upgraded(plan, upgrading.diff(plan), written=write and bool(plan.changed), undecided=plan.keyless if asked else ())
    if nothing and not plan.old_catalog:
        click.echo(f"Nothing to change: {upgrading.shown(plan.files[0].path)} is written as this ChartBook reads it.")
        chartbook_itself()
        return
    if plan.old_catalog:
        # An old catalog, in its chartbook.toml: 0.7.0 reads one only as catalog.toml
        migrate = missing.typed(["chartbook", "catalog", "migrate", "--catalog", upgrading.shown(plan.files[0].path.parent)])
        then = ", after the upgrade" if plan.changed and not write else ""
        click.echo(f"{upgrading.shown(plan.files[0].path)} is an old catalog: {migrate} makes it a catalog.toml{then}.")
        if nothing:
            raise SystemExit(1)
    if write:
        if plan.files[0].path.name == "chartbook.toml" and not plan.by_hand and not plan.old_catalog:
            _say.to_type("To check it:", missing.typed(["chartbook", "run", "--check", *(("--project-dir", project_dir) if project_dir else ())]))
    elif plan.changed or asked:
        flag = ("--publish-notebooks",) if publish_notebooks else ("--private-notebooks",) if private_notebooks or asked else ()
        _say.to_type(
            f"Nothing was written. To make {'these changes' if plan.changed else 'the choice'}{' (or with --publish-notebooks)' if asked else ''}:",
            typed("--write", *flag),
        )
    if plan.by_hand or (not write and (plan.changed or asked)):
        raise SystemExit(1)


@main.group(short_help="Look after the stores that keep snapshots")
def store():
    """Look after the named stores that keep pinned files and snapshots.

    Define stores in catalog.toml under [stores]. Each is a folder, local
    or shared (a store in a bucket is not available in this version, and a
    command that meets one says so). CHARTBOOK_STORE selects the process's only
    store. Without catalog stores, [store] url in user or system settings
    is the fallback, then ~/.chartbook/store. `chartbook store info` lists
    the configured stores; --store NAME selects one for
    ls, info and verify.
    """


@store.command("ls", short_help="List the snapshots in your stores, with their sizes")
@click.argument("pipeline", required=False)
@click.option("--store", "store_name", help="List one named catalog store")
def store_ls(pipeline, store_name):
    """List the snapshots in the store, and how much each one's folder holds.

    PIPELINE is the ID of the one whose snapshots to list; all by default.

    One line per snapshot, newest last within its pipeline: when it was
    made, its commit, how the store keeps it, and how much its folder
    holds. A complete snapshot's folder holds every file of its version,
    and can be read or copied as it is. An increment's folder holds the
    files that the complete snapshot it builds on does not have; the rest
    are in that one's folder. A snapshot is removed with `chartbook store
    gc`, never by hand.

    The size is the one a snapshot's record gives, each file counted once
    however many of its assets name it. Where files its record
    names are not in the store, or not at their size, its line says how
    many of how many it lacks, and `chartbook store verify` names each.

    A store that ChartBook 0.5 laid out keeps each file once:
    there an increment's other files may be in several snapshots' folders.

    \b
    Examples:
        chartbook store ls
        chartbook store ls acme/news_headlines
        chartbook store ls --store team
    """
    from chartbook.store import StoreError, StoreUnreachableError

    try:
        stores = _stores_to_list(store_name)
    except (ValueError, OSError, StoreError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    from chartbook.multi_store import why_not_looked_at

    shown = unreachable = unread = failed = empty = 0
    advice = ""
    if _answer:
        _answer.give(pipeline=pipeline, stores=[], snapshots=[], not_listed=[])
    said_complete = said_shared = said_lacking = False
    for name, the_store, reachable in stores:
        records = getattr(the_store, "records", None)
        if records is None:
            continue  # a store of a kind that keeps no folders to list
        label = f"{_printable(name)}   {_near(the_store)}" if name else _near(the_store)
        about = {"store": name or "default", "url": str(the_store), "reachable": bool(reachable), "message": None}
        if _answer:
            _answer.add(stores=about)
        if not reachable:
            # A folder store that is not there lists nothing, which is not "no snapshots" (a Drive not mounted)
            closed = why_not_looked_at(the_store)
            click.echo(f"{label}: cannot be reached" + (f" ({closed})" if closed else ""), err=True)
            unreachable += 1
            if _answer and closed:
                about.update(message=closed)
            continue
        try:
            every = list(records())
            found = [r for r in every if r.readable and (pipeline is None or r.pipeline == pipeline)]
        except (StoreUnreachableError, OSError) as error:
            click.echo(f"{label}: cannot be reached ({_said(error)})", err=True)
            unreachable += 1
            if _answer:
                about.update(reachable=False, message=_said(error))
            continue
        except StoreError as error:
            click.echo(f"{label}: not read. {_said(error)}", err=True)
            failed += 1
            if _answer:
                about.update(message=_said(error))
            continue
        found.sort(key=lambda r: (r.pipeline, r.made_at))
        if (len(stores) > 1 or name) and (found or pipeline is None):
            click.echo(f"{_say.bold(name)}   {_near(the_store)}" if name else _near(the_store))
        # A record this ChartBook cannot read is not listed, and is not passed over in silence: one a
        # later ChartBook wrote says so, and how to get that one
        from chartbook import snapshot as snapshots
        from chartbook.store import pipeline_folder

        target_folder = None
        if pipeline is not None:
            try:
                target_folder = pipeline_folder(pipeline)
            except ValueError as e:
                _say.error(_said(e))
                raise SystemExit(1)

        unlisted = []
        waiting = the_store.awaiting() if hasattr(the_store, "awaiting") else []
        for record in every:
            if record.readable or (target_folder is not None and record.folder.parent.name != target_folder):
                continue
            if any(record.folder in one.folders for one in waiting):
                continue  # said below, with its snapshot
            try:
                snapshots.read(record.path)
                why = f"the snapshot record {record.path} is not where a record of what it says is kept"
            except snapshots.SnapshotError as error:
                why = _said(error)
            unlisted.append((record.path, why))
            if _answer:
                _answer.add(not_listed={"store": name or "default", "path": record.path, "message": why})
        lines, advised = snapshots.unread_said(unlisted)
        for one in waiting:
            if target_folder is None or one.own.parent.name == target_folder:
                unlisted.append((one.folder, one.why))
                lines.append(f"{_near(one.folder)} {one.why}.")
                advised = advised or "`chartbook store verify` says what to do."
                if _answer:
                    _answer.add(not_listed={"store": name or "default", "path": one.folder, "message": f"It {one.why}."})
        for line in _say.first(f"  not listed: {line}" for line in lines):
            click.echo(line, err=True)
        unread, advice = unread + len(unlisted), advice or advised
        if not every and (len(stores) > 1 or name) and pipeline is None and Path(getattr(the_store, "root", None) or ".").is_dir():
            click.echo("  No snapshots yet.")
            empty += 1
        current = None
        asked: dict = {}  # what the disk said of each file of this store: one that several snapshots name is asked about once
        for record in found:
            if record.pipeline != current:
                current = record.pipeline
                click.echo(_printable(current))
            here, elsewhere = _held_here_and_elsewhere(record)
            # Its record names files in another snapshot's folder: the one it builds on, or, as 0.5 wrote
            # one, any earlier ones
            kind = "increment" if record.increment or elsewhere else "complete"  # by what its record is
            said_shared = said_shared or bool(elsewhere)
            said_complete = said_complete or kind == "complete"
            note = ""
            if record.made_by != "snapshot":
                note += ", pinned from a clone of its repository"  # not one its owner made
            # The size is its record's. What its record names and is not where it says, by sizes as every
            # ordinary question of the store is asked, is said in the same words of either kind
            lacking = _files_it_lacks(the_store, record, asked)
            if lacking:
                note += f", lacks {lacking[0]:,} of its {_counted(lacking[1], 'file')}"
                said_lacking = True
            click.echo(f"  {record.commit[:7]}   {_printable(_when(record.made_at))}   {kind:<9}   {_format_bytes(here):>10}{note}")
            shown += 1
            if _answer:
                from chartbook._answer_results import kept_line

                _answer.add(snapshots=kept_line(record, name or "default", here, elsewhere, lacking))
    if advice:
        _say.line(advice, err=True)
    if not shown and empty == len(stores):
        return  # said of each
    if not shown:
        said = "No snapshots" if pipeline is None else f"No snapshot of {pipeline}"
        if unread:
            said += " that this ChartBook can read"
        click.echo(f"{said} in the stores that could be read." if (unreachable or failed) else f"{said}.")
        for name, the_store, reachable in stores:
            root = getattr(the_store, "root", None)
            own = getattr(the_store, "is_users_own", None)
            try:
                gone = reachable and root is not None and not looking.is_dir(root)
            except OSError:  # one that may not be opened is there, and is said above to be unread
                gone = False
            if gone and not (callable(own) and own()):
                # A store is made by its first snapshot; a synced folder not mounted lists nothing either
                if _answer:
                    _answer.store_not_there(name or "default", root)
                click.echo(f"The store's folder {root} is not there: not made yet, or a synced folder that is not mounted.")
        if failed or (unreachable and unreachable + failed == len(stores)):
            raise SystemExit(1)
        return
    if said_complete or said_shared:
        # One line: the store's README says how snapshots are removed
        if said_shared:
            _say.to_type("An increment needs the snapshot before it, so delete none by hand. To clear what can go:", "chartbook store gc")
    if said_lacking:
        _say.to_type("Some snapshots lack files. To see which:", "chartbook store verify")
    if failed:
        # A store that is there and cannot be read is a failure, even when another store listed snapshots.
        # One that is not mounted is said above and does not, on its own, fail a listing that showed the rest.
        raise SystemExit(1)


def _held_here_and_elsewhere(record) -> tuple:
    """For `store ls`: how many bytes a snapshot's record says its own folder holds, and how many of its files are kept in another snapshot's folder.

    A file is counted once, however many of the record's assets name it:
    a pipeline that declares a folder as one asset and a folder inside it
    as another lists the inner files under both, and the size summed over
    every entry of every asset was twice the folder's (58.1 GB said of a
    folder that holds 25.9). The size is of the places in its folder,
    each once, which is what the folder holds on disk; the count is of the
    names kept elsewhere, each once, as the snapshot's closing line counts
    files (:func:`chartbook.snapshot._files_listed`).
    """
    from chartbook.hashing import parts_below

    here = 0
    places: set = set()
    elsewhere: set = set()
    folder = record.folder
    for asset in record.assets:
        for file in asset.files:
            if parts_below(file.location, folder) is None:
                elsewhere.add(file.path)
            elif file.location not in places:
                places.add(file.location)
                here += file.size_bytes
    return here, len(elsewhere)


def _files_it_lacks(the_store, record, asked: dict):
    """For `store ls`: how many files a snapshot's record names that are not where it says, and how many it names in all; None where it lacks none.

    By sizes, with nothing read (:meth:`chartbook.store.Store.holes_of`),
    of a complete snapshot and of an increment alike: an increment's
    files are in two folders, and one missing from either is one it lacks.
    A store that cannot say (another kind, or a record it cannot follow
    now) says nothing here, and `store verify` is what checks a store.

    Both numbers are of the names the snapshot's record lists: a
    snapshot's files are its names. The store asks about a place once and
    says it once, under one of the names the record has for it; where a
    record keeps two names at one place (a store of ChartBook 0.5 kept
    two files of the same bytes once) and that place is missing, the
    snapshot lacks two files, and that is the number here. `store verify`
    says the place once, since its lines are of places in the store.

    :param asked: What the disk has said of each file of this store so
        far in the listing, which the store adds to: twenty snapshots
        that name the same files ask about each file once, not twenty
        times, and on a synced folder each question is a trip.
    """
    from chartbook.store import StoreError

    holes_of = getattr(the_store, "holes_of", None)
    try:
        holes = list(holes_of(record.path, asked)) if callable(holes_of) else []
    except (OSError, ValueError, StoreError):
        return None
    if not holes:
        return None
    names_at: dict = {}  # each place the record keeps a file at, with every name it has for the file there
    places_of: dict = {}  # and where each name is kept
    for asset in record.assets:
        for file in asset.files:
            names_at.setdefault(file.location, set()).add(file.path)
            places_of.setdefault(file.path, set()).add(file.location)
    lacked: set = set()
    for hole in holes:
        if hole in places_of:
            for place in places_of[hole]:
                lacked |= names_at[place]
        else:
            lacked.add(hole)  # what its record names without saying where it is: no place, and one file
    return len(lacked), len(lacked | set(places_of))


def _stores_to_list(store_name):
    """The stores a listing command looks in, each with its name and whether it can be reached: one named catalog store, or every configured one, or the default."""
    import os

    from chartbook.config import get_default_catalog_path
    from chartbook.multi_store import Stores
    from chartbook.store import default_store

    if store_name or (not os.environ.get("CHARTBOOK_STORE", "").strip() and get_default_catalog_path() is not None):
        configured = Stores.configured()
        configured.refuse_a_missing_catalog()
        if configured is not None and (configured.catalog is not None or store_name is not None):
            # An unreachable store is listed too, and said to be unreachable
            entries = [configured.named(store_name)] if store_name else configured.entries
            return [(entry.name, entry.store, entry.reachable) for entry in entries]
        if store_name:
            raise ValueError(f"--store {store_name}: no catalog names stores on this machine (`chartbook store info` says what it uses).")
    the_store = default_store()
    entries = getattr(the_store, "entries", None)
    if entries is not None:  # several stores read as one: each listed by its name
        return [(entry.name, entry.store, entry.reachable) for entry in entries]
    return [("", the_store, True)]


def _remind_of_gc(silenced: bool, pipeline: "str | None" = None) -> None:
    """One line on stderr when `chartbook store gc` would clear snapshots; nothing is removed unless asked.

    After `chartbook snapshot`, `chartbook run --snapshot` and `chartbook catalog build`, the
    commands that grow the store or read all of it: a store that nobody
    ever clears grows without bound, and this is where a person learns the
    command. After a snapshot of one pipeline, the line is of that pipeline
    only (*pipeline*). After a catalog build it is of the whole store. The
    plan is the one gc makes, read-only, and made to look at no file of the
    store: it goes by the records alone (:func:`_what_gc_would_clear`); a
    store that cannot be read says nothing, since a reminder never fails a
    command.
    """
    if silenced:
        return
    try:
        clearable = _what_gc_would_clear(pipeline=pipeline)
    except Exception:  # noqa: BLE001 - a reminder never fails the command it follows
        return
    if clearable:
        from chartbook import _newer

        _newer.not_now()
        click.echo(clearable, err=True)


@store.command("info", short_help="List your stores: where each is, and what it holds")
@click.option("--store", "store_name", help="Show one named catalog store")
def store_info(store_name):
    """List your stores: where each is, whether it can be reached, whose it is, and how many snapshots it holds.

    CHARTBOOK_STORE overrides the catalog's [stores]. Without catalog
    stores, user and system settings supply the fallback, then the default.
    Use --store NAME to inspect one named store.

    \b
    Examples:
        chartbook store info
        CHARTBOOK_STORE=/shared/store chartbook store info
    """
    from chartbook.multi_store import Stores
    try:
        import os
        from chartbook.config import get_default_catalog_path
        configured = Stores.configured() if store_name or (not os.environ.get("CHARTBOOK_STORE", "").strip() and get_default_catalog_path() is not None) else None
        if configured is not None:
            configured.refuse_a_missing_catalog()
        if configured is not None and (configured.catalog is not None or store_name is not None):
            from chartbook.snapshot import code_remembered, readable_snapshots
            entries = [configured.named(store_name)] if store_name else configured.entries
            refused = False
            if _answer:
                from chartbook.config import get_cache_path, shown_store_url

                _answer.give(catalog=configured.catalog, cache=shown_store_url(str(get_cache_path())), set_by="catalog", stores=[])
            with code_remembered():
                for entry in entries:
                    about = _answer.stores_info(entry) if _answer else {}
                    gone = entry.gone_from_here
                    status = ([_gone_said(entry)] if gone else []) + (["read-only"] if entry.read_only else [])
                    if not gone:
                        status.append(_whose(entry.store).lstrip(", "))
                    click.echo(f"{_say.bold(entry.name)}   {_near(entry.store)}" + (f"   {', '.join(filter(None, status))}" if any(status) else ""))
                    if entry.reachable:
                        from chartbook.store import FolderStore, StoreError, StoreUnreachableError

                        if isinstance(entry.store, FolderStore):
                            _say_how_long_paths_are(entry.store.root)
                        with entry.store.reading():
                            try:
                                found, unreadable = readable_snapshots(entry.store)
                            except (StoreUnreachableError, OSError) as error:
                                click.echo(f"  Unreachable: {error}")
                                about.update(reachable=False, message=_said(error))
                                continue
                            except StoreError as error:  # a layout this version does not read, or two in one folder
                                click.echo(f"  Not read: {_said(error)}")
                                about.update(message=_said(error))
                                refused = True
                                continue
                            counts = {}
                            for taken in found:
                                counts[taken.pipeline] = counts.get(taken.pipeline, 0) + 1
                            for line in _table([(_printable(pipeline), _counted(count, "snapshot")) for pipeline, count in sorted(counts.items())]):
                                click.echo(line)
                            if found:
                                click.echo(f"  The newest was made {_when(found[-1].made_at)}.")
                            elif not gone:
                                click.echo("  No snapshots that this ChartBook can read." if unreadable else "  No snapshots yet.")
                            if unreadable:
                                click.echo(f"  {_counted(len(unreadable), 'unreadable record')}")
                            if _answer:
                                _answer.held(about, found, unreadable)
                            clearable = _what_gc_would_clear(only=entry.name, found=about)
                            if clearable:
                                click.echo(f"  {clearable}")
                            in_trash = _trash_said(entry.store, found=about)
                            if in_trash:
                                click.echo(f"  {in_trash}")
                    if entry.pipelines:
                        click.echo("  Takes the snapshots of " + ", ".join(entry.pipelines))
            if refused:
                raise SystemExit(1)  # one of them is a store this version does not read, or has two layouts in it
            return
    except (ValueError, OSError) as error:
        raise click.ClickException(str(error)) from None

    from chartbook.config import (
        STORE_ENV_VAR,
        folder_of_store_url,
        get_cache_path,
        get_global_settings_path,
        get_store_setting,
        get_system_settings_path,
        shown_store_url,
        store_kind,
        without_credentials,
    )

    from chartbook.store import store_for_url

    try:
        url, origin = get_store_setting()
        kind = store_kind(url)
        folder = folder_of_store_url(url) if kind == "folder" else None
        # Never a user name or password, which a URL, its endpoint or a //host path may carry
        shown = shown_store_url(str(folder) if folder is not None else url)
        cache = get_cache_path()
    except ValueError as e:
        _say.error(without_credentials(str(e)))
        raise SystemExit(1)
    # The store of that kind, as the first pin or read would make it: one that is not available in this
    # version (a bucket), or of a kind nothing provides, is said here, and not only then
    from chartbook.store import StoreError

    try:
        store_for_url(url)
        not_usable = None
    except (ValueError, StoreError) as e:
        not_usable = e
    said_by = {
        "environment": f"set by {STORE_ENV_VAR}",
        "user": f"set by [store] url in {get_global_settings_path()}, your settings",
        "system": f"set by [store] url in {get_system_settings_path()}, the organization's settings",
        "default": f"the default: neither {STORE_ENV_VAR} nor a [store] url in a settings file says otherwise",
    }[origin]
    try:
        there = folder is None or looking.exists(folder)
    except OSError as error:
        _say.error(f"Your store, {_near(shown)}, cannot be looked at: {error.strerror or error}")
        raise SystemExit(1)
    if not there:
        said_by += "; nothing is there yet"
    what = {"folder": "a folder", "s3": "an S3 bucket"}.get(kind, f"a {kind}:// store")
    if _answer:
        _answer.give(catalog=None, cache=shown_store_url(str(cache)), set_by=origin, stores=[])
    click.echo(f"Your store: {_near(shown)}")
    click.echo(f"  {what}, {said_by}")
    if not_usable is not None:
        _say.error(without_credentials(str(not_usable)))
        raise SystemExit(1)
    if kind != "folder":
        click.echo(f"Read from it, and kept on this machine: {_near(shown_store_url(str(cache)))}")
    _say_how_long_paths_are(folder)
    if _answer:
        from chartbook.multi_store import NamedStore

        about = _answer.stores_info(NamedStore("default", url, store_for_url(url)), url=shown, reachable=there)
    else:
        about = {}
    if there:
        from chartbook.store import StoreError

        the_store = None
        try:
            the_store = store_for_url(url)
            if folder is not None:
                # Asked which layout it has: one this version does not read, or two in one folder, is said here too
                the_store.earlier_layout()
            if _answer:
                from chartbook.snapshot import readable_snapshots

                _answer.held(about, *readable_snapshots(the_store))
            whose = _whose(the_store)
            if whose:
                said = whose.lstrip(", ")
                click.echo(f"Owner: {'you' if said == 'yours' else 'no one' if said == 'no owner' else said[:-2]}")
            clearable = _what_gc_would_clear(found=about)
        except StoreError as e:
            _say.error(_said(e))
            raise SystemExit(1)
        except (ValueError, OSError):
            clearable = None
        if clearable:
            click.echo(clearable)
        in_trash = _trash_said(the_store, found=about)
        if in_trash:
            click.echo(in_trash)


def _gone_said(entry) -> str:
    """What a list of the stores says beside one that cannot be reached now: that, or that it may not be opened."""
    from chartbook.multi_store import why_not_looked_at

    why = why_not_looked_at(entry.store)
    return "cannot be reached" + (f" ({why})" if why else "")


def _whose(the_store) -> str:
    """Who a store belongs to, to follow what else `store info` says of it: ``, yours``; empty where it cannot be told or there is no store yet."""
    from chartbook.config import get_person, same_person
    from chartbook.store import FolderStore

    try:
        if isinstance(the_store, FolderStore) and not looking.is_dir(the_store.root):
            return ""
        owner = the_store.owner()
    except Exception:  # noqa: BLE001 - a store that cannot be read is said as such by the command
        return ""
    if not owner:
        return ", no owner"
    return ", yours" if same_person(owner, get_person()) else f", {_printable(owner)}'s"


#: What a plan says of a snapshot whose pipeline keeps a newer one (:func:`chartbook.snapshot.plan_removals`).
_NOT_THE_NEWEST = "it is not the newest"


def _what_gc_would_clear(pipeline: "str | None" = None, only: "str | None" = None, found: "dict | None" = None) -> "str | None":
    """In a few words, what `chartbook store gc` would move out of this user's stores; None when nothing, or when that cannot be told.

    The plan asks nothing of the disk about a snapshot's files
    (``looks=False``): it goes by the records and the notes alone. It walks
    no folder for what no snapshot uses, which is no part of the line; and
    it does not ask whether each snapshot that stays holds its files, which
    is what keeps a real gc from moving a pipeline's snapshots while one
    that stays lacks a file. Either asks about every file of many
    snapshots, at each snapshot of any pipeline, and a reminder moves
    nothing. So the line may count a snapshot that ``store gc`` would leave
    alone; ``store gc --dry-run`` and the real one look, and are exact.

    :param pipeline: When set, only that pipeline's snapshots (the line
        after ``chartbook snapshot`` of it).
    :param only: When set, only the store of this name.
    """
    from chartbook import lock
    from chartbook.config import get_person, same_person

    try:
        entries, notes_only = _all_stores()
        if _unread(entries, notes_only):
            return None  # gc stops there: a note it cannot read may name what is in the others
        every = entries + notes_only
        entries, every = ([entry for entry in some if not _not_made_yet(entry)] for some in (entries, every))
        person = get_person()
        size, going = 0, []
        for entry in entries:
            if entry.read_only or only not in (None, entry.name) or not same_person(entry.store.owner(), person):
                continue
            plan = lock.plan_gc(entry.store, others=[e.store for e in every if e is not entry], looks=False, pipeline=pipeline)
            going += [why for _, why in plan.snapshots_delete + plan.pinned_delete]
            size += plan.freed_bytes
    except (Exception, click.ClickException):  # noqa: BLE001 - a store that cannot be planned for says nothing here; gc itself says why
        return None
    count = len(going)
    if not count and not size:
        return None
    if found is not None:  # the same in numbers, for the answer in JSON
        found["clearable"] = {"snapshot_count": count, "size_bytes": size}
    of = f" of {pipeline}" if pipeline else ""
    what = f"{_counted(count, 'snapshot')}{of}, {_format_bytes(size)}," if count else f"{_format_bytes(size)} of leftover files"
    why = ": no project uses " + ("it" if count == 1 else "them") if count else ""
    if count and all(_NOT_THE_NEWEST in reason for reason in going):
        why += ", and there is a newer one"
    return f"`chartbook store gc` can clear {what.rstrip(',')}{why}."


def _trash_said(the_store, found: "dict | None" = None) -> "str | None":
    """In one line, what the store's trash holds, for `store info`; None where it holds nothing, or cannot be read."""
    from chartbook.snapshot import TRASH_DAYS
    from chartbook.store import FolderStore

    if not isinstance(the_store, FolderStore):
        return None
    try:
        runs = the_store.trash_runs()
        if not runs:
            return None
        size = sum(run.size()[1] for run in runs)
        whose = _whose(the_store)
    except OSError:
        return None
    if found is not None:
        found["trash"] = {"run_count": len(runs), "size_bytes": size}
    return (
        f"In the trash: {_format_bytes(size)}, for {TRASH_DAYS} days. `chartbook store gc --undo` puts the last gc back"
        + ("." if whose == ", yours" else ", for its owner.")
    )


def _say_how_long_paths_are(folder) -> None:
    """On Windows, say when the store's folder leaves its paths too little room (#136)."""
    from chartbook import store as stores

    if folder is None or not stores._ON_WINDOWS or stores.long_paths_enabled():
        return
    try:
        longest, made = stores.FolderStore(folder).longest_paths()
    except (stores.StoreError, OSError):
        return
    # Before any snapshot: an ID of 34 characters, and an ordinary file 30 deep in its pipeline
    expected = max(longest, made, len(str(folder)) + len("\\snapshots\\") + 34 + 33 + 30)
    if expected < stores.WINDOWS_PATH_LIMIT - 20:
        return
    _say.warning(
        f"the store's folder is {len(str(folder))} characters long, and its paths reach about {expected}: Windows "
        f"refuses a path of {stores.WINDOWS_PATH_LIMIT} or more on this machine, where long paths are not turned on. "
        f"{stores.LONG_PATHS_REMEDY}."
    )


def _move_from_0_5(the_store, dry_run: bool, yes: bool) -> None:
    """`chartbook store migrate` for a store that ChartBook 0.5 laid out, for one whose move was cut short, and for a moved one with what 0.5 keeps at its top: say what would happen, ask, move, and say what the whole move came to."""
    from chartbook import migrate_0_5
    from chartbook.store import FOLDER_SCHEMA, StoreError, migrate_command, this_machine

    # The command as it is to be typed again: with the store's name where the catalog has several
    command = migrate_command(the_store)

    def said_under(folders, most: int = 5) -> str:
        """Where files are, for a line: the folders they are under with how many each holds, the largest first, at most five, and how many folders more (:func:`chartbook.migrate_0_5.under`)."""
        folders = list(folders)
        named = ", ".join(f"{folder} ({count:,})" for folder, count in folders[:most])
        return named + (f" and {len(folders) - most:,} more" if len(folders) > most else "")

    def in_its_snapshot(path: str, before: int) -> str:
        """A file's path in its snapshot, from its path in the store: without the *before* folders that lead to the snapshot's own."""
        return path.split("/", before)[-1]

    def counts(found, verb: str) -> tuple:
        """What a move would do, or did, as lines in three lists: what is missing, which is said first; what is moved in; and the rest."""
        now = verb == "become"
        are = "are" if now else "were"

        def be(many) -> str:
            """The verb for this many: 1 file is, or was; 2 files are, or were."""
            return ("is" if now else "was") if many == 1 else are

        def go(many) -> str:
            """``goes`` for one, ``go`` for several, and ``went`` once it is done."""
            return "went" if not now else "goes" if many == 1 else "go"

        def hold(many) -> str:
            """``holds`` for one, ``hold`` for several, and ``held`` once it is done."""
            return "held" if not now else "holds" if many == 1 else "hold"

        aside = f"{migrate_0_5.LEFT_ASIDE}/"
        first = []
        if found.missing:
            # By snapshot, and before the other counts: folders that a sync never brought whole are one line each, not
            # thousands of names; and a person is to ask whether a sync is still at work before saying yes
            first.append(
                f"  {_counted(len(found.missing), 'file')} that a record names {'is' if len(found.missing) == 1 else 'are'} missing or of another size, as before the move, in "
                f"{_counted(len(found.missing_in), 'snapshot')}:"
            )
            first += [f"    {pipeline}/{snapshot}: {lacks:,} of {_counted(of, 'file')}" for pipeline, snapshot, lacks, of in found.missing_in[:5]]
            if len(found.missing_in) > 5:
                first.append(f"    and {len(found.missing_in) - 5:,} more")
            # And which they are, by the folders they are under: three names of 58,325 said nothing, and less where a
            # file's name is a hash
            first.append(f"    under {said_under(migrate_0_5.under(path for _, _, path in found.missing))}")
            first.append(
                "  If a sync may still be bringing these files, wait for it to finish before the move: a file that arrives "
                "afterwards goes aside, and does not reach its snapshot. `chartbook store verify` lists every one."
                if now
                else f"  `chartbook store verify` lists every one. A file that a sync brings now goes aside when `{command}` "
                f"is run again, and does not reach its snapshot."
            )
        moved_in = [
            f"  {_counted(found.complete, 'snapshot')} {verb if found.complete != 1 or not now else 'becomes'} complete ({found.by_pins:,} of them made by a pin), {found.increments:,} "
            f"{verb if found.increments != 1 or not now else 'becomes'} {'an increment' if found.increments == 1 else 'increments'} on the newest of {'its' if found.increments == 1 else 'their'} pipeline.",
            f"  {_counted(found.renamed, 'file')}, {_format_bytes(found.renamed_bytes)}, {be(found.renamed)} moved inside the store by rename: "
            f"nothing is copied or uploaded again for these.",
            f"  {_counted(found.copied, 'file')}, {_format_bytes(found.copied_bytes)}, {be(found.copied)} copied: each is in two folders that must each hold it."
            + (" In a synced folder every copied byte is uploaded again." if found.copied else ""),
        ]
        # Where the copies are much (a hundredth of the store, or 100 MB): what the store takes with them, and which
        # snapshots are given them, since one that is removed before the move is not copied
        if found.copied and (found.copied_bytes >= 100 * 1024 * 1024 or found.copied_bytes * 100 >= found.store_bytes):
            moved_in.append(
                f"  The store {'takes' if now else 'took'} {_format_bytes(found.store_bytes)} {'now' if now else 'before the move'}, "
                f"and {'will take' if now else 'takes'} {_format_bytes(found.store_after)}{'' if now else ' now'}. The copies "
                f"{'go' if now else 'went'} to {_counted(len(found.copied_into), 'snapshot')}{', the largest first' if len(found.copied_into) > 1 else ''}:"
            )
            moved_in += [f"    {pipeline}/{snapshot}: {_format_bytes(size)} in {_counted(files, 'file')}" for pipeline, snapshot, files, size in found.copied_into[:5]]
            if len(found.copied_into) > 5:
                moved_in.append(f"    and {len(found.copied_into) - 5:,} more")
            if now:
                moved_in.append(
                    "  A snapshot that is removed before the move is not copied: `chartbook store gc` of ChartBook 0.5 removes "
                    "old ones (this version removes nothing from a store of 0.5)."
                )
        lines = [
            f"  What is left of pipelines/ {'goes' if verb == 'become' else 'went'} aside whole, under {aside}: its old records and "
            f"notes, and {_counted(found.aside, 'file')} that no record names. Nothing is removed.",
        ]
        if found.doubled:
            lines.append(
                f"  {_counted(found.doubled, 'file')} that a record names {go(found.doubled)} aside with the old folder "
                f"too: each is a second copy, or part of one, of bytes that {are} moved in from another place a record names."
            )
        if found.elsewhere:
            lines.append(
                f"  {_counted(found.elsewhere, 'file')} {be(found.elsewhere)} not where {'its' if found.elsewhere == 1 else 'their'} record says, and {be(found.elsewhere)} taken from where another "
                f"snapshot of {'its' if found.elsewhere == 1 else 'their'} pipeline keeps the same bytes: under {said_under(found.elsewhere_under)}."
            )
        if found.no_record:
            named = ", ".join(f"{pipeline}/{folder} ({_counted(files, 'file')})" for pipeline, folder, files in found.no_record[:3])
            lines.append(
                f"  {_counted(len(found.no_record), 'folder')} {hold(len(found.no_record))} files and "
                f"{'had' if not now else 'has' if len(found.no_record) == 1 else 'have'} no record: {named}{' and more' if len(found.no_record) > 3 else ''}. "
                f"The files in such a folder that a record names {are} moved with that record, and the rest "
                f"{'goes' if verb == 'become' else 'went'} aside. "
                + (
                    "If a sync may still be bringing a folder's record, wait for it and run this again: a record that "
                    "arrives after the move goes aside, and that snapshot has to be made again."
                    if verb == "become"
                    else f"A record that a sync brings for one now goes aside when `{command}` is run again, "
                    "and that snapshot has to be made again."
                )
            )
        if found.second_folders:
            # Named for a snapshot the store has the record of, in another folder: no record of its own is to be waited for
            named = ", ".join(
                f"{pipeline}/{folder} ({_counted(files, 'file')}; its record {'is' if verb == 'become' else 'was'} in {other})"
                for pipeline, folder, files, other in found.second_folders[:3]
            )
            lines.append(
                f"  {_counted(len(found.second_folders), 'folder')} {hold(len(found.second_folders))} files and no record, and {be(len(found.second_folders))} "
                f"named for a snapshot whose record {'is' if verb == 'become' else 'was'} in another folder: {named}"
                f"{' and more' if len(found.second_folders) > 3 else ''}. The files in such a folder that a record names {are} "
                f"moved with that record, and the rest {'goes' if verb == 'become' else 'went'} aside."
            )
        if found.not_pipelines:
            lines.append(
                f"  {_counted(len(found.not_pipelines), 'folder')} under pipelines/ {be(len(found.not_pipelines))} named as no pipeline's folder is, and "
                f"{go(len(found.not_pipelines))} aside whole with it: {', '.join(found.not_pipelines[:3])}"
                f"{' and more' if len(found.not_pipelines) > 3 else ''}. ChartBook 0.5 read no record in such a folder, and "
                f"nothing in it {'is' if verb == 'become' else 'was'} moved in."
            )
        if found.set_aside:
            named = ", ".join(f"{pipeline}/{snapshot}" for pipeline, snapshot in found.set_aside[:3])
            lines.append(
                f"  {_counted(len(found.set_aside), 'snapshot')} {go(len(found.set_aside))} aside without being moved in: {named}"
                f"{' and more' if len(found.set_aside) > 3 else ''}. Run that pipeline again with this ChartBook."
            )
        if found.second:
            named = ", ".join(f"{pipeline}/{folder}" for pipeline, folder in found.second[:3])
            lines.append(
                f"  {_counted(len(found.second), 'second record')} of a snapshot that {'is' if verb == 'become' else 'was'} moved in "
                f"{go(len(found.second))} aside: {named}{' and more' if len(found.second) > 3 else ''}."
            )
        in_place = {pair[0] for pair in found.in_place}  # once: a set made for each file is the square of the files
        arrived = [path for path in found.late if path not in in_place]
        if arrived:
            # Each is where the old folder is kept, under its pipeline's and its snapshot's folders: five folders deep
            where = said_under(migrate_0_5.under(in_its_snapshot(path, 5) for path in arrived))
            lines.append(
                f"  {_counted(len(arrived), 'file')} arrived for a snapshot that is moved already, and {go(len(arrived))} "
                f"aside with the old folder: under {where}. `chartbook store verify` names the snapshot that lacks each."
            )
        if found.in_place:
            where = said_under(migrate_0_5.under(in_its_snapshot(place, 3) for _, place, _, _ in found.in_place))
            other_size = sum(1 for _, _, there, here in found.in_place if here != there)
            lines.append(
                f"  {_counted(len(found.in_place), 'file')} a record names {be(len(found.in_place))} not moved, a file being where each goes already: under "
                f"{where}."
                + (f" {other_size:,} of them {be(other_size)} not of the size of the file at the old place." if other_size else "")
                + f" What is in place stays, and the file at the old place {'goes' if verb == 'become' else 'went'} aside with "
                f"the old folder. `chartbook store verify` says whether what is in place is right."
            )
        if found.copied_as_is:
            where = said_under(migrate_0_5.under(in_its_snapshot(place, 3) for place in found.copied_as_is))
            lines.append(
                f"  {_counted(len(found.copied_as_is), 'file')} {'was copied as it is, though its bytes are not what its record' if len(found.copied_as_is) == 1 else 'were copied as they are, though their bytes are not what their records'} "
                f"{'says' if len(found.copied_as_is) == 1 else 'say'}: under {where}. `chartbook store verify` says more."
            )
        return first, moved_in, lines

    root = the_store.root
    synced = "In a synced folder, let the sync finish before another machine uses the store."
    try:
        started = migrate_0_5.journal_of(root, command)
        migrate_0_5._check_before_plan(root, command)
        found = migrate_0_5.plan(root)
        migrate_0_5.check(root, found)
        moved = migrate_0_5.marker_of(root) == FOLDER_SCHEMA
        # Its old folder is aside, and store.json does not say so yet: a move cut short at its end, which is planned as a moved store is
        ended = not moved and migrate_0_5.is_moved(root)
        # The question is skipped only where this machine's own journal says a move is under way
        mine = started is not None and started.get("machine") == this_machine(create=False)
        if moved and started is None and not found.steps:
            # A moved store with nothing of 0.5 at its top and no journal: what is left to do is the move's own folder of
            # temporaries, which a run killed as it ended left. It is the move's own, and no question is asked
            click.echo(
                f"The store at {the_store} has this version's layout, and the folder a move keeps its own temporary files in "
                f"is still there ({migrate_0_5.MOVING}/): a move was cut short as it ended. "
                + ("It would be removed: nothing in it is a file of the store's." if dry_run else "It is removed: nothing in it is a file of the store's.")
            )
            if dry_run:
                click.echo("Nothing was moved.")
            else:
                migrate_0_5.run(root, command=command)
            if _answer:
                _answer.migrated(the_store, needed=dry_run, moved=not dry_run)
            return
        again = ", ".join(name + "/" for name in migrate_0_5.old_left(root))
        # No journal of this machine says whose move left its signs in a store of 0.5. One made on another machine and
        # finished there has none either, and a sync may have brought its folders before its store.json: said before
        # the question, as every other command says of such a store
        wait = "If another machine moved it, a sync may still be bringing the rest: wait for the sync to finish, and move nothing here."
        if mine and ended:
            click.echo(
                f"A move of the store at {the_store} to this version's layout was cut short at its end, its old folder "
                f"aside already: it is finished now."
                + (
                    f" What ChartBook 0.5 keeps at a store's top is there again ({again}): its notes are moved under "
                    f"_chartbook/, and pipelines/ goes aside whole: nothing under it is moved in."
                    if again else ""
                )
            )
        elif mine:
            click.echo(f"A move of the store at {the_store} to this version's layout was cut short: it goes on where it stopped.")
        elif moved:
            click.echo(
                f"The store at {the_store} has this version's layout, and at its top what ChartBook 0.5 keeps there "
                f"({again}). Its notes are moved under _chartbook/, and "
                f"pipelines/ goes aside whole: nothing under it is moved in."
            )
        elif ended:
            # The old folder is aside and store.json does not say the new layout: this machine's own move, cut short at
            # its end, where its journal says so (above). Without one it may as well be what a sync has brought so far
            # of another machine's move, and then what is at the top is this machine's whole store: the line does not
            # say that a move is finished, and says what a yes does
            click.echo(
                f"The store at {the_store} has the layout of ChartBook 0.5, and what a move to this version's layout puts "
                f"aside is there already ({migrate_0_5.LEFT_ASIDE}/), with no journal of a move on this machine. {wait} "
                f"If a move on this machine was cut short at its end, this finishes it."
                + (
                    f" What ChartBook 0.5 keeps at a store's top is there ({again}): a yes moves its notes under "
                    f"_chartbook/ and puts pipelines/ aside whole. Nothing under it is moved in, and a file there that a "
                    f"snapshot lacks does not reach it."
                    if again else ""
                )
            )
        elif migrate_0_5.new_there(root):
            click.echo(
                f"The store at {the_store} has the layout of ChartBook 0.5, and folders of this version's beside it: it "
                f"looks half moved, and the move goes on from the folders as they are. {wait} "
                f"{_counted(found.pipelines, 'pipeline')}, {_counted(found.snapshots, 'snapshot')}."
            )
        else:
            click.echo(f"The store at {the_store} has the layout of ChartBook 0.5: {_counted(found.pipelines, 'pipeline')}, {_counted(found.snapshots, 'snapshot')}.")
        if not mine:
            first, moved_in, rest = counts(found, "become")
            for line in first + ([] if moved or ended else moved_in) + rest:
                click.echo(line)
        if dry_run:
            click.echo("Nothing was moved.")
            if _answer:
                _answer.migrated(the_store, needed=True, moved=False, pipeline_count=found.pipelines, snapshot_count=found.snapshots, missing=found.missing)
            return
        if not mine:
            click.echo("Nothing else may use the store while this runs, on this machine or another.")
            click.echo("Afterwards every machine that uses it needs this ChartBook: an earlier one will not read it.")
            click.echo(synced)
            if not yes:
                _needs_an_answer("Nothing was moved.", "--yes")
            if not yes and not click.confirm("Move it?", default=False):
                click.echo("Nothing was moved.")
                return
        done = migrate_0_5.run(root, command=command)
    except StoreError as e:
        _say.error(_said(e))
        raise SystemExit(1)
    except OSError as e:
        # A failure of the disk part way: every step done is done, and the rest is still to do
        _say.error(
            f"The move stopped: {_said(e)}. The store is as far as the move got, and nothing is lost: run "
            f"`{command}` again, and it goes on."
        )
        raise SystemExit(1)
    click.echo(f"The store at {the_store} has this version's layout: {_counted(done.pipelines, 'pipeline')}, {_counted(done.snapshots, 'snapshot')}.")
    first, moved_in, rest = counts(done, "became")
    # Where files are missing, the old folder is where to look before it goes: a sync's second copy of a snapshot's
    # folder (`<name> 2`) may hold what the first lacked, and the move reads no record of such a folder
    look_first = (
        f" {_counted(len(done.missing), 'file')} {'is' if len(done.missing) == 1 else 'are'} missing, and {'it' if len(done.missing) == 1 else 'one'} may be in that folder (in a second copy of its snapshot's "
        f"folder, as a sync names one: `<name> 2`): look there first."
        if done.missing else ""
    )
    if not done.counted:
        # The journal carried what the move came to, and is gone (removed by hand, as two messages say to, once the old
        # folder was aside): the snapshots are counted from the folders, and what went with the journal is left out,
        # not said as 0
        lines = first + moved_in[:1] + [
            f"  How many files the move renamed, copied and put aside went with its journal, which is gone. The old folder "
            f"is under {migrate_0_5.LEFT_ASIDE}/: it may be removed once the move has been checked.{look_first}"
        ]
    else:
        # What this move moved in, by what its journal carries: a run that goes on after store.json was written says
        # the same as the one that was cut short would have. And after a move that ended before this run and left no
        # journal, the snapshots, renames and copies are not this run's to say
        lines = first + (moved_in if done.moved_in or not (moved or ended) else []) + rest
    for line in lines:
        click.echo(line)
    if done.kept:
        click.echo(f"The old folder, with its records, is kept at {done.kept}: it may be removed once the move has been checked.{look_first}")
    click.echo(synced)
    if _answer:
        _answer.migrated(
            the_store, needed=False, moved=True, pipeline_count=done.pipelines, snapshot_count=done.snapshots, missing=done.missing,
            kept=done.kept and Path(root) / done.kept,
        )


@store.command("migrate", short_help="Move an older store to this version's layout")
@click.option("--dry-run", is_flag=True, help="Say what would be moved, and move nothing")
@click.option("--yes", "-y", is_flag=True, help="Do not ask")
def store_migrate(dry_run, yes):
    """Move a store to this version's layout: one that ChartBook 0.5 laid out, or one made by 0.2.

    A store of 0.5 (`pipelines/` at its top) is read as it is and not
    written. This moves it, once, on one machine: in each pipeline the
    newest snapshot its owner made becomes complete under `snapshots/`,
    the others it made become increments on it under `increments/`, and
    a snapshot a pin made becomes complete. Files change folder by rename,
    and a synced folder uploads nothing again for them. A file that two
    folders must each hold is copied, and uploaded again: that is much
    where older snapshots share files the newest does not have, so
    `--dry-run` says what the store will take, and a snapshot removed
    first (with `chartbook store gc` of ChartBook 0.5) is not copied. A
    file that is not where its record says is taken from where another
    snapshot of its pipeline keeps the same bytes; one that is missing is
    said first, by snapshot. What is not moved in goes aside under
    `_chartbook/left-by-0.5/`, never removed. Nothing else may use the
    store while it runs, and afterwards every machine that uses it needs
    this ChartBook. Cut short, it is run again and goes on.

    A store made by ChartBook 0.2 is moved to the layout of 0.5 by the
    first run of this command, and on to this version's by a second.

    A store in a bucket is not moved: it is not available in this
    version, and a command that meets one says so.

    Where the catalog names several stores, one is moved at a time, by
    its name: `--store NAME`. With none named, the command says which of
    them have something to move, with the command for each, and moves
    nothing.

    \b
    Examples:
        chartbook store migrate --dry-run
        chartbook store migrate
        chartbook store migrate --store team
    """
    from chartbook import migrate, migrate_0_5
    from chartbook.store import FolderStore, StoreError, default_store, migrate_command

    try:
        the_store = default_store()
    except (StoreError, ValueError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    if not isinstance(the_store, FolderStore):
        _say.error(f"The store at {the_store} is not a folder, and this command moves a store in a folder.")
        raise SystemExit(1)
    try:
        plan = migrate.plan(the_store.root)
        to_move_0_5 = not plan.needed and migrate_0_5.to_move(the_store.root)
    except (StoreError, OSError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    if to_move_0_5:
        # A store of 0.5, a move to this layout that was cut short, or a moved store with what 0.5 keeps at its top
        _move_from_0_5(the_store, dry_run, yes)
        return
    if not plan.needed:
        try:
            # Asked of the store itself: one with two layouts in it is neither, and says so
            earlier = the_store.earlier_layout()
        except (StoreError, OSError) as e:
            _say.error(_said(e))
            raise SystemExit(1)
        if earlier:
            # What this command moves is a store of 0.2. One of 0.3 to 0.5 is read as it is, and is not this version's
            _move_from_0_5(the_store, dry_run, yes)
        else:
            click.echo(f"Nothing to move: {_near(the_store)} has this version's layout already.")
            if _answer:
                _answer.migrated(the_store, needed=False, moved=False)
        return
    left = len(plan.records) - plan.done
    if plan.layout == "chartbook/store/v2" and not plan.unfinished:
        click.echo(f"The store at {the_store} says it has the layout of ChartBook 0.3, and holds 0.2's folders too.")
    elif not plan.unfinished:
        click.echo(f"The store at {the_store} has the layout of ChartBook 0.2.")
    if not plan.unfinished:
        click.echo(
            f"Would move {_counted(left, 'snapshot')} of {len(plan.records):,} into their pipelines' folders, from "
            f"{_counted(plan.objects, 'object')}, {_format_bytes(plan.size_bytes)}"
            + (f"; {plan.done:,} were moved by a migrate cut short" if plan.done else "")
            + "."
        )
    if plan.unowned:
        click.echo(f"{_counted(len(plan.unowned), 'object')} no snapshot names {'goes' if len(plan.unowned) == 1 else 'go'} to pipelines/+unowned/, until no lockfile names {'it' if len(plan.unowned) == 1 else 'them'}.")
    if plan.shared:
        click.echo(f"{_counted(plan.shared, 'object')} two pipelines' snapshots share {'is' if plan.shared == 1 else 'are'} copied for the second.")
    if plan.to_read:
        click.echo(f"{_format_bytes(plan.to_read)} of globs and documents is read once, to hash each file.")
    if plan.lost:
        click.echo(f"{_counted(plan.lost, 'asset')} the store had lost already, in 0.2, {'is named by its record still, as it was' if plan.lost == 1 else 'are named by their records still, as they were'}.")
    if plan.unfinished:
        click.echo(f"A migrate was cut short after it switched the store at {the_store}; what is left of the old layout is to go.")
    if dry_run:
        click.echo("Nothing was moved (--dry-run).")
        if _answer:
            _answer.migrated(the_store, needed=True, moved=False, snapshot_count=len(plan.records))
        return
    if not yes:
        _needs_an_answer("Nothing was moved. Every machine that uses this store must have ChartBook 0.3 first.", "--yes")
    if not yes and not click.confirm("Move it now? Every machine that uses this store must have ChartBook 0.3 first", default=False):
        click.echo("Nothing was moved.")
        return
    try:
        migrate.run(the_store.root, echo=click.echo)
    except (StoreError, OSError, ValueError) as e:
        _say.error(_said(e))
        click.echo("What was moved stays moved: run this again to go on.", err=True)
        raise SystemExit(1)
    click.echo(f"Moved. The store at {the_store} has the layout of ChartBook 0.3; `chartbook store verify` checks it.")
    click.echo(f"Run `{migrate_command(the_store)}` once more to move it on to this version's layout.")
    if _answer:
        _answer.migrated(the_store, needed=True, moved=True, snapshot_count=len(plan.records))


def _folder_store_or_exit():
    """This machine's store, if it is a folder; else the command stops, saying so."""
    from chartbook.store import FolderStore, StoreError, default_store

    try:
        the_store = default_store()
    except (StoreError, ValueError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    if not isinstance(the_store, FolderStore):
        _say.error(f"The store at {the_store} is not a folder: this works on a folder store.")
        raise SystemExit(1)
    return the_store


def _say_copied(done, verb: str) -> None:
    one_of = click.get_current_context().meta.get("chartbook.store")  # the store's name, where the catalog has several
    where = f" {'from' if verb == 'Exported' else 'into'} {_printable(one_of)}" if one_of else ""
    if done.copied or not done.there:
        click.echo(f"{_say.good(verb)} {_counted(len(done.copied), 'snapshot')}{where}, {_format_bytes(done.size_bytes)}.")
    if done.there:
        click.echo(f"{'Nothing new: ' if not done.copied else ''}{_counted(len(done.there), 'snapshot')} {'was' if len(done.there) == 1 else 'were'} there already.")
    for what, why in done.refused:
        click.echo(click.style("Refused: ", fg="red", bold=True) + _plain(f"{what}: {why}"), err=True)
    if done.refused:
        raise SystemExit(1)


@store.command("export", short_help="Write a pipeline's snapshots into a folder, to send to someone")
@click.argument("pipeline")
@click.option("--to", "to", required=True, type=_Path(file_okay=False), help="The folder to write the export into")
@click.option("--latest", is_flag=True, help="Only the newest snapshot, every file it needs in its own folder")
@click.option("--snapshot", "snapshots", multiple=True, metavar="COMMIT[@MADE_AT]", help="Only this snapshot (more than one may be given)")
def store_export(pipeline, to, latest, snapshots):
    """Write one pipeline's snapshots into a folder, to send to someone.

    The folder is laid out as a store is: TO/snapshots/PIPELINE/, a folder
    for each complete snapshot, with its record; and, for each snapshot
    the store keeps as an increment, a folder under TO/increments/PIPELINE/
    with the files that the complete one it builds on does not have. The
    last line says which folder to send; whoever receives it runs
    `chartbook store import` on it.

    Every snapshot its owner made is written, or with --latest the newest
    alone, or each --snapshot named. One written without the snapshot it
    builds on is written complete, so --latest is one complete snapshot,
    readable without ChartBook. Only what a snapshot's record names is
    written: its data, its documents and its index, never anything that
    runs. With several stores in the catalog, the one that holds the
    pipeline is used; --store NAME chooses when more than one does. The
    folder is one outside the store: the store itself, or a folder
    inside it, is refused.

    \b
    Examples:
        chartbook store export ftsfr/fed_yield_curve --to ~/Desktop/for-alice
        chartbook store export ftsfr/fed_yield_curve --latest --to ~/Desktop/for-alice
        chartbook store export ftsfr/fed_yield_curve --snapshot 4f2a91c --to ./out
    """
    from chartbook import sharing
    from chartbook.store import StoreError

    from chartbook.missing import _quoted

    the_store = _folder_store_or_exit()
    if latest and snapshots:
        _say.error("Give --latest or --snapshot, not both.")
        raise SystemExit(1)
    try:
        done = sharing.export(the_store, pipeline, to, "latest" if latest else list(snapshots) or None, echo=_echo_plain)
    except (StoreError, ValueError, OSError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    if _answer:
        _answer.copied(done, pipeline=pipeline, path=Path(to).expanduser().resolve())
    _say_copied(done, "Exported")
    sent = Path(to).expanduser().resolve()
    # A snapshot kept as an increment has files in two folders of the export, snapshots/ and increments/: the
    # whole of it is then what to send. With complete ones alone, snapshots/ is all there is
    where = sent if (sent / "increments").is_dir() else sent / "snapshots"
    click.echo(f"Send this folder: {_near(where)}")
    _say.to_type("To take it in, where it arrives:", f"chartbook store import {_quoted(where.name)}")


@store.command("import", short_help="Copy the snapshots of a folder into a store")
@click.argument("folder", type=_Path(exists=True, file_okay=False))
def store_import(folder):
    """Copy the snapshots a folder holds into this machine's store.

    FOLDER is what `chartbook store export` wrote, a store, or one
    pipeline's folder from a store (its snapshots' folders, each with
    _chartbook/snapshot.json). Every file is hashed as it is copied and
    checked against its record: a snapshot with a file that is not what its
    record says is refused, and said. Each snapshot is written as it came,
    complete or as an increment on a complete one that is whole here, a
    snapshot the store has already is left as it is, and
    nothing in the store is written over. A pipeline in this store then
    pins the snapshots by the pipeline's ID, with `chartbook lock inputs` and
    `chartbook lock inputs --update`.

    \b
    Examples:
        chartbook store import ~/Downloads/for-alice
        chartbook store import ~/Downloads/ftsfr+fed_yield_curve
    """
    from chartbook import sharing
    from chartbook.store import StoreError

    the_store = _folder_store_or_exit()
    try:
        done = sharing.import_snapshots(the_store, folder, echo=_echo_plain)
    except (StoreError, ValueError, OSError) as e:
        _say.error(_said(e))
        raise SystemExit(1)
    if _answer:
        _answer.copied(done, path=folder and Path(folder))
    _say_copied(done, "Imported")


@store.command("verify", short_help="Hash every file in your stores again, to find damage")
def store_verify():
    """Hash every object in the store again; exit nonzero if one has changed.

    An object's name is the hash of its content, so this finds whatever has
    changed since it was stored: a file the store hard-linked or symlinked
    to that has since been rewritten, a link whose file has gone, or
    anything edited in the store by hand. Every byte is read, so on a large
    store it takes a while.

    In a folder store each snapshot is checked for itself: every file its
    record names is read in the snapshot's own folder, and every one that
    is missing there or has other bytes is said with the snapshot's name,
    though another snapshot has the same bytes. A file that snapshots kept
    as increments keep in the complete snapshot they build on is said
    once, under the name it has there, with that snapshot's name and how
    many of them keep it there.

    Ahead of the lines for each file comes what they add up to: how many
    files of how many snapshots, and one line for each such snapshot,
    with its pipeline, its folder's name and how many files. A folder
    files are missing from that has no record is said to be that, not a
    snapshot: `chartbook store ls` names the snapshots that lack them.

    A record that cannot be read is named on a line of its own, with why:
    nothing of its snapshot is checked. So is a folder that holds files and
    has no record, or that a sync gave another name, with what to do.

    \b
    Examples:
        chartbook store verify
        CHARTBOOK_STORE=/shared/store chartbook store verify
    """
    from chartbook.store import StoreError, default_store

    try:
        the_store = default_store()
        total = len(list(the_store.hashes()))
        problems = the_store.verify()
    except (StoreError, ValueError, OSError) as e:
        _say.error(_said(e))
        raise SystemExit(1)

    if _answer:
        _answer.verified(the_store, total, problems)
    named = click.get_current_context().meta.get("chartbook.store")
    if problems and named:  # one of several stores: whose files these are
        click.echo(f"{_say.bold(named)}   {_near(the_store)}")
    # A count for each snapshot first: the lines for each file run to thousands where a store has lost many,
    # and what they add up to was only to be had by counting them
    for line in _wrong_by_snapshot(the_store, problems):
        click.echo(line)
    for problem in problems:
        _say.line(_plain(problem.format()))
    if problems:
        # A record that cannot be read is no object, and its snapshot's objects are not among those counted: said by itself
        unread = sum(1 for problem in problems if getattr(problem, "of_record", False))
        not_read = sum(1 for problem in problems if getattr(problem, "no_record", False) and not problem.of_snapshot)
        closing = []
        if unread + not_read < len(problems):
            # By object: one that two snapshots have each lost a file of is said twice above, and is one object
            wrong = len({
                problem.content_hash for problem in problems
                if not getattr(problem, "of_record", False) and (problem.of_snapshot or not getattr(problem, "no_record", False))
            })
            closing.append(f"{wrong} of {_counted(total, 'object')} in {the_store} {'is not what its name says' if wrong == 1 else 'are not what their names say'}.")
        if unread:
            closing.append(f"{_counted(unread, 'snapshot record')} in {the_store} cannot be read.")
        if not_read:
            closing.append(f"{_counted(not_read, 'folder')} of a snapshot in {the_store} {'is' if not_read == 1 else 'are'} not read.")
        click.echo("\n" + " ".join(closing), err=True)
        raise SystemExit(1)
    click.echo(f"{_near(the_store)}: {_say.good('OK')} ({_counted(total, 'object')})")


def _wrong_by_snapshot(the_store, problems) -> list:
    """For `store verify`: how many files are wrong in how many snapshots, and one line for each such snapshot, to print ahead of the lines for each file.

    The first line counts every line below that is of a file of a
    snapshot (:attr:`chartbook.store.StoreProblem.of_snapshot`), each
    under the snapshot in whose folder the file is, or is missing from
    (:attr:`~chartbook.store.StoreProblem.path`): for a file that
    increments keep in the complete snapshot they build on, that one. Such
    a folder may have no record now, as one cleared in a store of
    ChartBook 0.5, or a complete snapshot that has gone and that
    increments still name: its files are counted under its name all the
    same, its pipeline is the one whose folder it is in, and its line says
    that it is a folder with no record, as each of its files' lines does,
    and whose the files are: the snapshot whose record keeps them there,
    the newest where several do, with how many more
    (:attr:`~chartbook.store.StoreProblem.kept_by`). That is the snapshot
    ``store ls`` says lacks them, so the two commands' lines are joined.
    Each line has the pipeline, the folder's name and how many files, a
    pipeline's folders together, oldest first.
    What is wrong outside any snapshot (a record that cannot be read, an
    object no pipeline owns, a folder that is not read) has its own line
    below and none here; with nothing wrong in any snapshot there is
    nothing to say.
    """
    from chartbook.store import StoreError

    counts: dict = {}
    no_record: dict = {}  # each folder with no record, with the snapshots whose records keep its files there
    for problem in problems:
        if getattr(problem, "of_snapshot", False):
            counts[problem.path] = counts.get(problem.path, 0) + 1
            if getattr(problem, "no_record", False):
                no_record.setdefault(problem.path, set()).update(getattr(problem, "kept_by", ()))
    if not counts:
        return []
    # A pipeline's ID is in its records: a folder that has none is named by a record in a folder of its pipeline
    by_snapshot: dict = {}  # the pipeline of each snapshot that has a record, by its folder
    by_pipeline_folder: dict = {}  # and of each pipeline's folder, by its name (the same under snapshots/ and increments/)
    records = getattr(the_store, "records", None)
    try:
        for record in records() if callable(records) else ():
            if record.readable:
                by_snapshot[record.folder] = record.pipeline
                by_pipeline_folder.setdefault(record.folder.parent.name, record.pipeline)
    except (OSError, ValueError, StoreError):
        pass

    def pipeline(folder) -> str:
        return by_snapshot.get(folder) or by_pipeline_folder.get(folder.parent.name) or folder.parent.name

    number = sum(counts.values())
    lines = [
        f"{_counted(number, 'file')} of {_counted(len(counts), 'snapshot')} {'is' if number == 1 else 'are'} missing, or not as recorded. "
        f"By snapshot, and then each file:"
    ]

    def whose(folder) -> str:
        """For a folder with no record: the snapshot whose record keeps its files there, which `store ls` says lacks them; the newest of several (a snapshot's folder is named by when it was made), and how many more."""
        keepers = sorted(no_record[folder], reverse=True)
        if not keepers:
            return ""
        if len(keepers) == 1:
            return f"; the record of {keepers[0]} keeps them there"
        return f"; the records of {keepers[0]} and {len(keepers) - 1:,} more keep them there"

    for folder in sorted(counts, key=lambda folder: (pipeline(folder), folder.name)):
        named = f"{folder.name} (a folder with no record{whose(folder)})" if folder in no_record else folder.name
        lines.append(f"  {_printable(pipeline(folder))}  {named}  {_counted(counts[folder], 'file')}")
    return lines


def _when_it_goes(why: str) -> str:
    """When a snapshot that `store gc` keeps for *why* goes, in the words of the plan's own reasons: the way out for one that has lost a file for good."""
    if "builds on it" in why:
        return "once the increments that build on it have gone, each for its own reason (`chartbook store gc --dry-run --verbose` says which stay, and why)"
    if "was made from" in why:
        return "once the snapshot that was made from it goes, or with a `chartbook store gc` without `--keep-lineage`"
    if "newest that names its repository" in why:
        return "once a newer snapshot of its pipeline names its repository (one made in a clone that has its remote)"
    if "repository's address" in why or "address of a kept" in why:
        return "once the kept snapshots it ties to their repository have gone"
    if "may still be on its way" in why:
        return "once the snapshot of its pipeline that is not read yet has its record and its own name, or has been cleared as a leftover"
    if "that stays has" in why:
        return "once the snapshot that holds its pipeline back is whole again, or has gone"
    if why.startswith("a project uses"):
        return "once no project uses it: `chartbook lock inputs --update` in the one that does moves it to a newer snapshot"
    if "newest of its pipeline" in why:
        return "once a newer snapshot of its pipeline is made (`chartbook snapshot` in its folder) and nothing else keeps it"
    if "branch or tag" in why or "label points" in why:
        return "once a newer snapshot takes its place for that name, or with `chartbook store gc --aggressive`, which lets names keep nothing"
    if "keep = true" in why and "on the branch " in why:
        return "once that branch is deleted, or a snapshot is made on it without the mark `keep = true`"
    if "keep = true" in why:
        return (
            "once the mark `keep = true` is taken out of its pipeline's chartbook.toml, that is committed, and a "
            "snapshot is made since (`chartbook snapshot` in its folder)"
        )
    if "made in the last" in why or "days" in why:
        return "once it is older than that"
    return "once that is no longer so"


class _Days(click.FloatRange):
    """A number of days: a range that also refuses ``nan``, which no comparison with a bound catches, and which kept nothing for its age."""

    def convert(self, value, param, ctx):
        days = super().convert(value, param, ctx)
        if math.isnan(days) or math.isinf(days):
            # inf (or 1e400) was said as "the last inf days", and kept in the trash's record so
            self.fail(f"{value!r} is not a number of days.", param, ctx)
        return days + 0.0  # -0 is 0, said as 0


def _not_made_yet(entry) -> bool:
    """Whether a store of the catalog is one that the first snapshot into it will make: its folder is not there, or has no store in it.

    Asked of a store whose notes can be read (:func:`chartbook.multi_store.why_unread`).
    """
    from chartbook.store import FolderStore, holds_v1, holds_v2, marker_there

    if not isinstance(entry.store, FolderStore):
        return False
    root = entry.store.root
    return not marker_there(root) and not holds_v2(root) and not holds_v1(root)


def _this_person() -> str:
    """Who this user is, for a command that asks which stores are theirs."""
    import shutil

    from chartbook.config import get_person

    person = get_person()
    if not person and shutil.which("git") is None:
        click.echo("Git is not installed, so ChartBook cannot tell which stores are yours: it goes by the email git has for you.", err=True)
        raise SystemExit(1)
    if not person:
        click.echo(
            "Git does not know your email, so ChartBook cannot tell which stores are yours. Set it once:\n"
            '  git config --global user.email "you@example.com"',
            err=True,
        )
        raise SystemExit(1)
    return person


def _all_stores() -> tuple:
    """The stores of the catalog, and those that only their notes are asked of: the catalog's, where ``CHARTBOOK_STORE`` names one store.

    :returns: The two lists of :class:`chartbook.multi_store.NamedStore`. No
        store is asked anything yet: see :func:`_reach`.
    """
    import dataclasses

    from chartbook.config import get_store_setting
    from chartbook.multi_store import Stores

    try:
        configured = Stores.configured()
        configured.refuse_a_missing_catalog()
        if get_store_setting()[1] != "environment":
            return configured.entries, []
        listed = Stores.configured(ignore_env=True)
        listed.refuse_a_missing_catalog()
    except (ValueError, OSError) as error:
        raise click.ClickException(_said(error)) from None
    ours = {_place(entry) for entry in configured.entries}
    others = [entry for entry in listed.entries if _place(entry) not in ours]
    if listed.from_settings:
        # No catalog, or one that lists no store: the one the settings name, or the default, which a user of the variable alone never made
        if get_store_setting(ignore_env=True)[1] == "default":
            others = [entry for entry in others if entry.gone_from_here or not _not_made_yet(entry)]
        # Both would be called `default`
        others = [dataclasses.replace(entry, name=_said(entry.store)) for entry in others]
    taken = {entry.name for entry in configured.entries}
    others = [dataclasses.replace(entry, name=_said(entry.store)) if entry.name in taken else entry for entry in others]
    return configured.entries, others


def _place(entry):
    """Where a store is: its folder itself, where it is there, or its URL."""
    from chartbook.store import FolderStore

    if isinstance(entry.store, FolderStore):
        try:
            found = entry.store.root.stat()
            if found.st_ino:
                return found.st_dev, found.st_ino
        except OSError:
            pass
        return str(entry.store.root)
    return entry.url.rstrip("/")


def _reach(entries: list, notes_only: list) -> None:
    """Stop where the notes of one of these stores cannot be read: they may name what is in the others."""
    from chartbook.missing import _quoted
    from chartbook.store import StoreError

    try:
        unread = _unread(entries, notes_only)
    except (StoreError, OSError) as error:
        _say.error(_said(error))
        click.echo("Nothing was moved.", err=True)
        raise SystemExit(1) from None
    for entry, why in unread:
        others = len(entries + notes_only) > 1
        new = ", or make that folder if the store is new" if not entry.read_only and why.endswith("is not there") else ""
        _say.error(
            f"{entry.name} cannot be reached: {why.rstrip('.')}.\nNothing was moved{'. Its notes may name snapshots in your other stores' if others else ''}.\n"
            f"Connect it{new}, and type this again."
        )
        # One that only the settings name is in no catalog, and goes by its folder
        if others and (not notes_only or entry in notes_only) and entry.name != _said(entry.store):
            _say.to_type("Or take it out of your catalog:", f"chartbook store remove {_quoted(entry.name)}", err=True)
        raise SystemExit(1)


def _unread(entries: list, notes_only: list) -> list:
    """Each of these stores whose notes cannot be read now, with why (:func:`chartbook.multi_store.why_unread`)."""
    from chartbook.multi_store import why_unread

    # The one store there is, or the one CHARTBOOK_STORE names, may be yet to be made: its first snapshot makes it
    alone = len(entries) == 1
    asked = [(entry, why_unread(entry, alone=alone)) for entry in entries] + [(entry, why_unread(entry)) for entry in notes_only]
    return [(entry, why) for entry, why in asked if why]


def _reached(entries: list, notes: bool = True) -> list:
    """Those of these stores that can be read, with a line for each that cannot: for what one store's notes tell of no other.

    :param notes: Whether its notes have to be readable too. What puts back what a gc moved asks nothing of them.
    """
    from chartbook.multi_store import why_unread
    from chartbook.store import StoreError

    found = []
    for entry in entries:
        try:
            why = why_unread(entry, alone=len(entries) == 1)
            if why:
                click.echo(f"{entry.name} cannot be reached, so it is left as it is: {why.rstrip('.')}.", err=True)
                continue
            if not _not_made_yet(entry):
                entry.store.owner()
                if notes:
                    entry.store.roots()
        except (StoreError, OSError) as error:
            click.echo(f"{entry.name} is left as it is: {_said(error)}", err=True)
            continue
        found.append(entry)
    return found


def _stores_of(person: str, entries: list) -> tuple:
    """Which stores are this user's to change, and a row for each store that says whose it is.

    :raises StoreError: If a store cannot say.
    """
    from chartbook.config import same_person
    from chartbook.missing import _quoted
    from chartbook.store import SCHEMA, FolderStore, migrate_command

    mine, rows = [], []
    for entry in entries:
        if _not_made_yet(entry):
            rows.append((entry.name, "nothing in it yet", False))
            continue
        owner = entry.store.owner()
        if not owner and isinstance(entry.store, FolderStore) and entry.store.layout() == SCHEMA:
            said = f"laid out as ChartBook 0.5 did: skipped. To move it to this version: {migrate_command(entry.store)}"
        elif not isinstance(entry.store, FolderStore):
            said = "not a folder, so it has no trash: skipped"
        elif not owner:
            said = "no owner: skipped" + ("" if entry.read_only else f". To make it yours: chartbook store own {_quoted(entry.name)}")
        elif not same_person(owner, person):
            said = f"{_printable(owner)}'s: skipped"
        elif entry.read_only:
            said = "yours, and read-only in your catalog: skipped"
        else:
            said = "yours"
            mine.append(entry)
        rows.append((entry.name, said, entry in mine))
    return mine, rows


#: How many days a project goes unused before `store gc` says so
UNUSED_DAYS = 365


#: What `store gc` says it keeps snapshots for: each with how the plan's own reasons for it begin
_KEPT_FOR = (
    ("used by a project", ("a project uses",)),
    ("the newest of their pipeline", ("it is the newest of its pipeline",)),
    ("made in the last hour", ("it was made in the last hour",)),
    ("made in the last {days}", ("it was made in the last", "it is dated after now")),
    ("dated after today: check this computer's clock", ("it is dated more than",)),
    ("named by a branch, a tag or a label", ("it is the newest a branch or tag", "a label points")),
    ("marked `keep = true`", ("it holds a version of",)),
    ("left alone, as said below", ("a snapshot of its pipeline that stays", "a snapshot of its pipeline may still")),
    ("needed by a snapshot that stays", ("",)),
)


def _kept_for(why: str) -> int:
    """Which line of :data:`_KEPT_FOR` a plan's reason is counted in."""
    return next(at for at, (_, begins) in enumerate(_KEPT_FOR) if why.startswith(begins))


def _own_size(taken) -> int:
    """The bytes of the files in a snapshot's own folder, as its record says."""
    from chartbook.store import read_kept_record

    return read_kept_record(taken.path).own_bytes


class _StorePlan:
    """What `store gc` would do in one store, and how much of it each snapshot is."""

    def __init__(self, entry, plan):
        self.entry, self.plan = entry, plan
        self.kept = plan.snapshots_kept + plan.pinned_kept + plan.pinned_recent
        self.going = plan.snapshots_delete + plan.pinned_delete
        root = entry.store.root
        # What each folder that goes frees, as the plan counts it: each file once, in the folder it is in
        folders = {taken.path.parent.parent.relative_to(root).as_posix(): 0 for taken, _ in self.going}
        self.left_over = plan.freed_bytes
        for name, size in {**plan.file_sizes, **plan.copies, **dict(plan.unused)}.items():
            folder = "/".join(name.split("/")[:3])
            if folder in folders:
                folders[folder] += size
                self.left_over -= size
        self.sizes = {str(taken.path): folders[taken.path.parent.parent.relative_to(root).as_posix()] for taken, _ in self.going}


def _unused_projects(mine: list) -> dict:
    """Each project nobody has run for a year, by who and which, with the day it was last used: as this user's stores' notes say."""
    from datetime import date, timedelta

    last: dict = {}
    for entry in mine:
        for root in entry.store.roots():
            if not root.old:
                key = (root.person.casefold(), root.project)
                last[key] = max(last.get(key, ("", "")), (root.last_used, root.person))
    long_ago = (date.today() - timedelta(days=UNUSED_DAYS)).isoformat()  # noqa: DTZ011 - the day it is here, as a note says it (store.today)
    return {(person, project): day for (_, project), (day, person) in last.items() if day < long_ago}


def _say_unused(mine: list, entries: list, plans: list, how: dict) -> None:
    """Say which projects nobody has run for a year, where forgetting them would let a snapshot go, and how to."""
    from chartbook import lock
    from chartbook.missing import _quoted

    unused = _unused_projects(mine)
    if not unused:
        return
    theirs = {(person.casefold(), project) for person, project in unused}
    owned = {id(entry.store) for entry in mine}

    def forgotten(store, root) -> bool:
        return id(store) in owned and (root.person.casefold(), root.project) in theirs

    count = size = 0
    naming: set = set()
    for one in plans:
        # A pipeline that is left alone keeps its snapshots for that, whoever is forgotten
        kept = {str(taken.path) for taken, _ in one.kept if taken.pipeline not in {**one.plan.held_back, **one.plan.arriving}}
        without = lock.plan_gc(
            one.entry.store, others=[e.store for e in entries if e is not one.entry], looks=False, leaves_out=forgotten, **how,
        )
        for taken, _ in without.snapshots_delete + without.pinned_delete:
            if str(taken.path) in kept:
                count += 1
                size += _own_size(taken)
                naming |= {(root.person.casefold(), root.project) for root in one.plan.kept_by(taken)} & theirs
    if not count:
        return
    click.echo("")
    click.echo(f"Not used for a year, still kept: {_counted(count, 'snapshot')}, {_format_bytes(size)}")
    for (person, project), day in sorted(unused.items()):
        if (person.casefold(), project) in naming:
            click.echo(f"  {_printable(person)}   {_printable(project)}   last used {_printable(day)}")
            click.echo(f"  To let it go: chartbook store forget {_quoted(person)} {_quoted(project)}")


def _say_plans(plans: list, days: float, verbose: bool) -> None:
    """Say what `store gc` keeps in all of this user's stores, and what can go."""
    kept = [(one, taken, why) for one in plans for taken, why in one.kept]
    click.echo("")
    size = sum(_own_size(taken) for _, taken, _ in kept)
    click.echo(click.style("Kept:", fg="green", bold=True) + f" {_counted(len(kept), 'snapshot')}, {_format_bytes(size)}")
    counts: dict = {}
    for _, _, why in kept:
        counts[_kept_for(why)] = counts.get(_kept_for(why), 0) + 1
    width = max((len(str(count)) for count in counts.values()), default=0)
    for at, count in sorted(counts.items()):
        said = _KEPT_FOR[at][0].format(days="day" if days == 1 else f"{days:g} days")
        if count == 1:
            said = said.replace("their pipeline", "its pipeline")
        click.echo(f"  {count:>{width}}  {said}")

    def line_of(one, taken, size: int, why: str) -> tuple:
        last: dict = {}
        for root in one.plan.kept_by(taken) if why.startswith("a project uses") else ():
            who = (root.person or "an old note", root.project)
            last[who] = max(last.get(who, ""), root.last_used)
        users = sorted((*who, day) for who, day in last.items())
        if users:
            why = "used by " + "; ".join(
                _printable(f"{person}, {project}, last on {day}" if day else person) for person, project, day in users
            )
        return (one.entry.name, _printable(taken.pipeline), f"{taken.made_at[:10]} {taken.made_at[11:16]}", taken.commit[:7], _format_bytes(size), why)

    if verbose:
        for line in _table([line_of(one, taken, _own_size(taken), why) for one, taken, why in kept]):
            click.echo(line)
        for one in plans:
            by_asset: dict = {}
            gone = {(version.pipeline, version.name) for version in one.plan.kept_versions if version.gone}
            for version in one.plan.kept_versions:
                by_asset.setdefault((version.pipeline, version.name), {})[version.content_hash] = version.size_bytes
            for (pipeline, name), versions in sorted(by_asset.items()):
                click.echo(
                    f"  `keep = true` keeps {_counted(len(versions), 'version')} of {_printable(pipeline)}:{_printable(name)} "
                    f"in {one.entry.name}, {_format_bytes(sum(versions.values()))}"
                    + (
                        ". It was renamed or taken out of chartbook.toml since; to let them go, put its entry back without `keep`, "
                        "make a snapshot (`chartbook snapshot --as-is`: nothing builds it any more), and take it out again" if (pipeline, name) in gone else ""
                    )
                )

    for one in plans:
        reasons = {taken.path: why for taken, why in one.kept}
        for pipeline, (record, file, count) in sorted(one.plan.held_back.items()):
            made = f"Its snapshot of {record.parent.parent.name[:10]}"
            more = f" and {count - 1} more" if count > 1 else ""
            wrong = f"{made} is not as it was: {_printable(file)}{more}" if pipeline in one.plan.not_intact else f"{made} lacks {_printable(file)}{more}"
            click.echo("")
            click.echo(click.style("Left alone:", bold=True) + f" {_printable(pipeline)} in {one.entry.name}. {wrong.rstrip('.')}.")
            click.echo("  If a sync is still running, wait for it. `chartbook store verify` lists every missing file.")
            if verbose:
                click.echo(f"  If it is lost for good, that snapshot goes {_when_it_goes(reasons.get(record, ''))}.")
        for pipeline, waiting in sorted(one.plan.arriving.items()):
            click.echo("")
            click.echo(click.style("Left alone:", bold=True) + f" {_printable(pipeline)} in {one.entry.name}. A folder of it {waiting.why}:")
            click.echo(f"  {_near(waiting.folder)}")
            if waiting.made_now:
                click.echo("  Wait for that to finish. If it was stopped, `gc` clears it a day after its last change.")
            else:
                click.echo("  If a sync is still running, wait for it. `chartbook store verify` says more.")

    going = [(one, taken, why) for one in plans for taken, why in one.going]
    left_over = sum(one.left_over for one in plans)
    click.echo("")
    if not going and not left_over:
        click.echo("Nothing can go.")
        return
    freed = _format_bytes(sum(one.plan.freed_bytes for one in plans))
    what = f"{_counted(len(going), 'snapshot')}, {freed}" if going else f"{freed} of leftover files"
    click.echo(click.style("Can go:", fg="yellow", bold=True) + f" {what}")
    if verbose and going:
        for line in _table([line_of(one, taken, one.sizes[str(taken.path)], why) for one, taken, why in going]):
            click.echo(line)
        rows = []
    else:
        by_pipeline: dict = {}
        for one, taken, _ in going:
            counted = by_pipeline.setdefault((one.entry.name, taken.pipeline), [0, 0])
            counted[0] += 1
            counted[1] += one.sizes[str(taken.path)]
        rows = [(name, _printable(pipeline), _counted(count, "snapshot"), _format_bytes(size)) for (name, pipeline), (count, size) in by_pipeline.items()]
    rows += [(one.entry.name, "leftover files", "", _format_bytes(one.left_over)) for one in plans if one.left_over]
    for line in _table(rows):
        click.echo(line)
    if going:
        one_goes = len(going) == 1
        replaced = all(_NOT_THE_NEWEST in why for _, _, why in going)
        click.echo(
            f"No project uses {'this' if one_goes else 'these'}"
            + (f", and {'its pipeline' if one_goes else 'each pipeline'} keeps a newer one." if replaced else ".")
        )


@store.command("gc", short_help="Move what nothing needs any more to the trash, for 30 days")
@click.option("--dry-run", is_flag=True, help="Show the screen, and move nothing (with --undo: say what would be put back)")
@click.option("--yes", "-y", is_flag=True, help="Do not ask")
@click.option("--verbose", "-v", is_flag=True, help="Also list each snapshot: who uses it, or why it can go")
@click.option("--undo", is_flag=True, help="Put back what the last gc moved to the trash; a second --undo puts back the one before")
@click.option(
    "--keep-days",
    type=_Days(min=0),
    default=None,
    metavar="DAYS",
    help="Keep every snapshot made in the last DAYS days (default: 7)",
)
@click.option(
    "--keep-lineage",
    is_flag=True,
    help="Also keep every snapshot a kept snapshot was made from, as far up as it goes, so `chartbook lineage` finds them all",
)
@click.option(
    "--aggressive",
    is_flag=True,
    help="Let names keep nothing: no snapshot is kept for a git tag or branch, or for a model label",
)
def store_gc(dry_run, yes, verbose, undo, keep_days, keep_lineage, aggressive):
    """Move the snapshots nothing needs any more to the trash, for 30 days.

    It looks at every store in your catalog, shows one screen, and asks one
    question. Only the stores you own are changed: a store belongs to
    whoever made it, and `chartbook store own NAME` makes it yours.

    A snapshot is kept if a project uses it, if it is the newest of its
    pipeline, if it was made in the last 7 days (--keep-days), if a git
    branch, tag or a model label names it, if it holds a version of an
    asset marked `keep = true`, or if a snapshot that stays needs it. Who
    uses what is known from the notes that `chartbook run`, `chartbook lock
    inputs` and reads leave in the store: who, which project, and when
    last. The notes in every store count, for the snapshots in every store.
    `chartbook store forget` takes a person's notes out.

    What goes is moved to each store's trash, _chartbook/trash/, and stays
    there for 30 days: `chartbook store gc --undo` puts it all back, in
    every store it came from. The first gc after 30 days removes it for
    good.

    A snapshot dated after today is kept too: a clock is wrong, and it may
    be this computer's.

    While a snapshot that stays lacks one of its files (a sync that has not
    finished, a file removed by hand), nothing of its pipeline is moved.

    \b
    Examples:
        chartbook store gc
        chartbook store gc --dry-run --verbose
        chartbook store gc --undo
        chartbook store gc --keep-days 0 --yes
    """
    import uuid

    from chartbook import lock
    from chartbook import snapshot as snapshots
    from chartbook.store import StoreError, prune_summaries

    if undo:
        given = [name for name, on in (
            ("--keep-days", keep_days is not None), ("--keep-lineage", keep_lineage), ("--aggressive", aggressive), ("--verbose", verbose),
        ) if on]
        if given:
            raise click.UsageError(f"--undo puts back the last gc, and takes --dry-run alone, not {', '.join(given)}.")
    person = _this_person()
    entries, notes_only = _all_stores()
    if undo:
        reached = _reached(entries, notes=False)
        _undo_gc(person, reached, dry_run, passed_over=len(reached) < len(entries))
        return
    _reach(entries, notes_only)
    days = keep_days if keep_days is not None else snapshots.KEEP_DAYS
    how = {"keep_days": days, "keep_lineage": keep_lineage, "aggressive": aggressive}
    # What the trash's record says ran: the command as typed
    command = " ".join(
        ["chartbook store gc"]
        + (["--yes"] if yes else [])
        + ([f"--keep-days {keep_days:g}"] if keep_days is not None else [])
        + [flag for flag, on in (("--keep-lineage", keep_lineage), ("--aggressive", aggressive)) if on]
    )
    try:
        mine, rows = _stores_of(person, entries)
        rows += [(entry.name, "only its notes are read, as CHARTBOOK_STORE names one store: skipped", False) for entry in notes_only]
        there = [entry for entry in entries + notes_only if not _not_made_yet(entry)]
        plans = []
        for at in mine:
            if not dry_run:
                # The cache's summaries of this store's records that are gone from it (another machine's gc, say)
                prune_summaries(at.store.root)
            others = [entry.store for entry in there if entry is not at]  # their notes count too
            plans.append(_StorePlan(at, lock.plan_gc(at.store, others=others, hashed=True, **how)))
    except (StoreError, lock.LockError, ValueError, OSError) as error:
        said = _said(error)
        if snapshots.IN_ANOTHERS_FOLDER in said:
            # A pipeline's folder under a second name of a sync's stops this for every pipeline: `store verify` has what to do
            _say.error(_say.then(f"{said.rstrip('.')}.\nNothing was moved. If a sync gave that folder its name, this says where its contents belong:", "chartbook store verify"))
        else:
            _say.error(said)
            click.echo("Nothing was moved.", err=True)
        raise SystemExit(1)

    def found(**did) -> None:
        if _answer:
            _answer.cleared(rows, entries + notes_only, plans, _own_size, **{
                "dry_run": dry_run, "keep_days": days, "emptied_bytes": 0, "moved": False, "moved_count": 0, "moved_bytes": 0, "kept_after_all": [], **did,
            })

    click.echo("Stores")
    for line, (_, _, yours) in zip(_table([row[:2] for row in rows]), rows):
        click.echo(line if yours else click.style(line, dim=True))
    if not mine:
        click.echo("\nNone of these stores is yours, so there is nothing to do.")
        if any(said.endswith("'s: skipped") for _, said, _ in rows):
            click.echo(f"You are {_printable(person)}. If one is yours under another email: chartbook store own NAME")
        found()
        return
    _say_plans(plans, days, verbose)
    _say_unused(mine, there, plans, how)
    emptied = _empty_trash(mine, dry_run=True)
    going = sum(len(one.going) for one in plans)
    anything = going or any(one.left_over for one in plans)
    if emptied and (anything or dry_run):
        click.echo(f"\nIn the trash for over {snapshots.TRASH_DAYS} days: {_format_bytes(emptied)}. {'A real gc removes it' if dry_run else 'This gc removes it'} for good.")
    if dry_run:
        if anything:
            click.echo("\nDry run: nothing was moved.")
        found(emptied_bytes=emptied)
        return
    if not anything:
        _say_emptied(_empty_trash(mine, dry_run=False))
        found(emptied_bytes=emptied)
        return
    what = "the leftover files" if not going else "this snapshot" if going == 1 else f"these {going} snapshots"
    click.echo("")
    if not yes:
        _needs_an_answer("Nothing was moved.", "--yes")
    if not yes and not click.confirm(f"Move {what} to the trash for {snapshots.TRASH_DAYS} days?", default=False):
        click.echo("Nothing was moved.")
        return
    _reach(entries, notes_only)  # again: a drive may have gone while the question waited
    _say_emptied(_empty_trash(mine, dry_run=False))
    found(emptied_bytes=emptied)  # before anything moves: what is kept is asked of the folders as they are
    _carry_out(plans, command, uuid.uuid4().hex)


def _carry_out(plans: list, command: str, gc: str) -> None:
    """Move what the plans say can go to each store's trash, and say what moved; exit 1 where something could not be."""
    from chartbook import lock
    from chartbook.store import StoreError

    count = size = 0
    failed = moved = False
    after_all = []
    for one in plans:
        if not one.going and not one.left_over:
            continue
        run = None
        try:
            with one.entry.store.trashing(command, gc) as run:
                done = lock.carry_out_gc(one.plan, one.entry.store)
            count += done.snapshots + done.pinned
            size += done.freed_bytes
            for taken, why in done.kept_after_all:
                click.echo(f"Kept after all: {_printable(taken.pipeline)} at {taken.commit[:7]} in {one.entry.name}: {why}")
                after_all.append({"pipeline": taken.pipeline, "commit": taken.commit, "made_at": taken.made_at, "store": one.entry.name, "message": why})
        except lock.GcError as error:
            # Everything else went: each thing that stayed, and what to do
            failed = True
            count += error.removed_snapshots + error.pinned
            size += error.size_bytes
            _say.error(f"{_counted(len(error.failures), 'thing')} in {one.entry.name} could not be moved:")
            for _, why in error.failures:
                click.echo(f"  {_printable(_said(why))}", err=True)  # the store's words name the thing and say what to do
        except (StoreError, lock.LockError, ValueError, OSError) as error:
            failed = True
            if run is not None and run.moved:
                size += run.size_bytes
            _say.error(f"gc stopped in {one.entry.name}: {_said(error)}")
        moved = moved or bool(run is not None and run.moved)
    taken_up = _taken_up_meanwhile(plans) if moved else []
    if taken_up:
        stuck = []
        for one in plans:
            try:
                found = one.entry.store.next_undo()
                if found is not None and found[1].gc == gc:
                    one.entry.store.undo_trash()
            except (StoreError, OSError) as error:
                stuck.append((one.entry.name, _said(error)))
        began = f"A project began to use {_printable(taken_up[0].pipeline)} at {taken_up[0].commit[:7]} while this ran"
        if not stuck:
            click.echo(f"{began}, so everything is put back. Run `chartbook store gc` again.", err=True)
            if _answer:
                _answer.fail(f"{began}, so everything is put back.", "Run `chartbook store gc` again.")
            raise SystemExit(1)
        click.echo(f"{began}, and what was moved could not all be put back:", err=True)
        for name, why in stuck:
            click.echo(f"  {name}: {why}", err=True)
        _say.to_type("To put the rest back:", "chartbook store gc --undo", err=True)
        if _answer:
            _answer.fail(f"{began}, and what was moved could not all be put back.", *(f"{name}: {why}" for name, why in stuck), "To put the rest back: chartbook store gc --undo")
        raise SystemExit(1)
    if moved:
        what = f"{_counted(count, 'snapshot')}, {_format_bytes(size)}" if count else f"{_format_bytes(size)} of leftover files"
        _say.to_type(f"{_say.good('Moved')} {what}. To put {'it' if count == 1 else 'them'} back:", "chartbook store gc --undo")
    else:
        click.echo("Nothing was moved.")
    if failed:
        raise SystemExit(1)
    if _answer:
        _answer.give(moved=moved, moved_count=count, moved_bytes=size, kept_after_all=after_all)


def _taken_up_meanwhile(plans: list) -> list:
    """The snapshots a gc has moved that a note written since the plans were made needs: written after each plan was made again, and before they were moved."""
    from chartbook.store import StoreError

    before = {root for one in plans for _, root in one.plan.notes}

    def also_named(roots) -> tuple:
        # What a note names beside its snapshots: commits, and the versions a label points at
        return (
            {commit for root in roots for commit in root.commits},
            {item[-1] for root in roots for item in root.labelled or ()}
            | {content_hash for root in roots if root.keeps_newest() for content_hash in root.hashes},
        )

    since = []
    for store in {id(store): store for one in plans for store in (one.entry.store, *one.plan.others)}.values():
        with contextlib.suppress(StoreError, OSError):
            since += [root for root in store.roots() if root not in before]
    moments = {item[-2:] for root in since for item in root.snapshots or ()}
    # What a note named already, the plans were made with
    commits, hashes = (now - then for now, then in zip(also_named(since), also_named(before)))
    # A labelled version, or a commit's display files, that a snapshot which stays holds too is not gone
    for taken in [taken for one in plans for taken, _ in one.kept] if commits or hashes else ():
        commits.discard((taken.pipeline, taken.commit))
        hashes -= taken.hashes()
    return [
        taken for one in plans for taken, _ in one.going
        if not Path(taken.path).is_file()
        and ((taken.commit, taken.made_at) in moments or (taken.pipeline, taken.commit) in commits or taken.hashes() & hashes)
    ]


def _empty_trash(mine: list, dry_run: bool) -> int:
    """Remove for good what has been in these stores' trash past its days, and give its size; with *dry_run*, its size alone."""
    from chartbook.snapshot import TRASH_DAYS

    total = 0
    for entry in mine:
        try:
            total += sum(size for _, _, size in entry.store.empty_trash(dry_run=dry_run))
        except OSError as error:
            _say.warning(
                f"the trash of {entry.name} could not be emptied of what is older than {TRASH_DAYS} days: "
                f"{error.strerror or error}. The next `chartbook store gc` tries again."
            )
    return total


def _say_emptied(size: int) -> None:
    from chartbook.snapshot import TRASH_DAYS

    if size:
        click.echo(f"Removed for good what was in the trash for over {TRASH_DAYS} days: {_format_bytes(size)}.")


def _undo_gc(person: str, entries: list, dry_run: bool, passed_over: bool = False) -> None:
    """Put back the last gc, in each of this user's stores it moved something from (`chartbook store gc --undo`).

    :param passed_over: Whether a store could not be read, and was said to be left as it is: that nothing was
        put back is then a failure, since it may be there.
    """
    from chartbook.config import same_person
    from chartbook.missing import _quoted
    from chartbook.store import FolderStore, StoreError, TrashTakenError, _trash_when

    try:
        mine, _ = _stores_of(person, entries)
        last = [(entry, *found) for entry in mine for found in [entry.store.next_undo()] if found is not None]
        # One that has changed hands since is not this user's to put back, and is said
        theirs = [entry for entry in entries if entry not in mine and isinstance(entry.store, FolderStore) and not _not_made_yet(entry)]
    except (StoreError, OSError) as error:
        _say.error(_said(error))
        raise SystemExit(1)
    in_theirs = False
    for entry in theirs if not last else ():
        with contextlib.suppress(StoreError, OSError):
            if entry.store.trash_runs():
                in_theirs, owner = True, entry.store.owner()
                click.echo(f"{entry.name} has something in its trash, and " + (
                    "is read-only in your catalog. To put it back, take `read_only` out of its entry there first."
                    if entry.read_only and (not owner or same_person(owner, person))
                    else f"is {_printable(owner)}'s: only its owner puts it back." if owner
                    else f"no owner. To put it back: chartbook store own {_quoted(entry.name)}, then chartbook store gc --undo"
                ))
    if _answer and not passed_over:  # what is put back is said over this, below
        _answer.give(dry_run=dry_run, store_names=[], ran_at=None, snapshot_count=0, size_bytes=0, earlier_count=0)
    if in_theirs:
        click.echo("Nothing was put back.")
        raise SystemExit(1 if passed_over else 0)
    if not mine:
        click.echo("Nothing to put back: none of these stores is yours." if not passed_over else "Nothing was put back.")
        raise SystemExit(1 if passed_over else 0)
    if not last:
        click.echo("Nothing to put back: the trash is empty." if not passed_over else "Nothing to put back in the others: their trash is empty.")
        raise SystemExit(1 if passed_over else 0)
    # This machine's own runs first, then the newest: the order each store puts its runs back in
    first, _, run = max(last, key=lambda found: (found[1], found[2].ran_at))
    of_it = [entry for entry, _, other in last if entry is first or (run.gc and other.gc == run.gc)]
    snapshots = size = before = 0
    failed = False
    done, lacking = [], []
    for entry in of_it:
        try:
            put = entry.store.undo_trash(dry_run=dry_run)
        except (StoreError, OSError) as error:
            failed = True
            _say.error(_said(error))
            if not isinstance(error, TrashTakenError):
                click.echo("What was put back before this stays put back: `chartbook store gc --undo` again goes on.", err=True)
            continue
        if put is None:
            continue
        done.append(entry.name)
        lacking += [(entry, pipeline) for pipeline in put.lacking]
        snapshots += put.snapshots
        size += put.size_bytes
        before += put.before
    if done:
        what = _counted(snapshots, "snapshot") if snapshots else f"{_format_bytes(size)} of files"
        click.echo(f"{'Would put back' if dry_run else 'Put back'} the gc of {_trash_when(run.ran_at)}: {what}, in {' and '.join(done)}.")
        if before:
            _say.to_type("There is an earlier gc in the trash too. To put that one back:", "chartbook store gc --undo")
    for entry, pipeline in lacking:
        failed = True
        _say.error(
            f"{entry.name} {'would lack' if dry_run else 'lacks'} some files of {_printable(pipeline)}: they are in a snapshot that is not in "
            f"{entry.name} now. If it was moved to another store, `chartbook store move {_quoted(pipeline)} --to {_quoted(entry.name)}` brings it back."
        )
    for entry in theirs if run.gc else ():
        with contextlib.suppress(StoreError, OSError):
            if any(other.gc == run.gc for other in entry.store.trash_runs()):
                click.echo(f"What it moved from {entry.name} stays in the trash there: the store is not yours now.")
    if failed:
        raise SystemExit(1)
    if _answer:
        from datetime import datetime, timezone

        _answer.give(
            dry_run=dry_run, store_names=done, ran_at=datetime.fromtimestamp(run.ran_at, timezone.utc) if done else None, snapshot_count=snapshots,
            size_bytes=size, earlier_count=before,
        )


def _plans_by_notes(person: str, entries: list) -> list:
    """What `store gc` would keep in each of this user's stores, by the records alone: for :func:`_what_notes_keep`. Empty where that cannot be told."""
    from chartbook import lock
    from chartbook.store import StoreError

    try:
        mine, _ = _stores_of(person, entries)
        there = [entry for entry in entries if not _not_made_yet(entry)]
        return [lock.plan_gc(at.store, others=[entry.store for entry in there if entry is not at], looks=False) for at in mine]
    except (StoreError, lock.LockError, ValueError, OSError):
        return []


def _what_notes_keep(plans: list, roots: list) -> str:
    """How much of all of this user's stores these notes keep: ``keeps 2 snapshots, 1.1 GB``."""
    if not plans:
        return ""
    held = [
        taken for plan in plans for taken, why in plan.snapshots_kept + plan.pinned_kept
        if why.startswith("a project uses") and any(root in roots for root in plan.kept_by(taken))
    ]
    return f"keeps {_counted(len(held), 'snapshot')}, {_format_bytes(sum(_own_size(taken) for taken in held))}"


@store.command("own", short_help="Make a store yours")
@click.argument("name", required=False)
def store_own(name):
    """Make a store yours: NAME, as your catalog names it.

    Every store has one owner, who is whoever made it. Only the owner's
    `chartbook store gc` or `store move` takes anything out of it. It is a label, not a
    lock: it does not change who can read or write the store.

    Notes from before stores had owners name a file and a computer, not a
    person. This turns yours into new ones, once, and shows the ones it
    cannot turn.

    \b
    Examples:
        chartbook store own course
    """
    from chartbook.config import same_person
    from chartbook.multi_store import Stores, why_not_looked_at, why_unread
    from chartbook.store import FolderStore, StoreError

    person = _this_person()
    try:
        configured = Stores.configured()
        configured.refuse_a_missing_catalog()
        if name is None and len(configured.entries) > 1:
            raise click.UsageError(f"Say which store: {', '.join(entry.name for entry in configured.entries)}.")
        entry = configured.named(name) if name is not None else configured.entries[0]
    except (ValueError, OSError) as error:
        raise click.ClickException(_said(error)) from None
    if entry.read_only:
        raise click.ClickException(f"{entry.name} is read-only in your catalog.")
    if entry.gone_from_here and not why_not_looked_at(entry.store):
        raise click.ClickException(f"{entry.name} cannot be reached: {_said(entry.store)} is not there.")
    try:
        why = why_unread(entry, alone=True)
    except (StoreError, OSError) as error:
        raise click.ClickException(_said(error)) from None
    if why:
        raise click.ClickException(f"{entry.name} cannot be reached: {why.rstrip('.')}.")
    if _not_made_yet(entry):
        raise click.ClickException(f"There is nothing in {entry.name} yet. The first `chartbook snapshot` into it makes it, and it is then yours.")
    try:
        before = entry.store.owner()
        if same_person(before, person):
            click.echo(f"{entry.name} is yours already ({_printable(before)}).")
        else:
            entry.store.set_owner(person)
            click.echo(f"{entry.name} is yours now ({_printable(person)}). It {f'was {_printable(before)}' + chr(39) + 's' if before else 'had no owner'}.")
        if _answer:
            _answer.give(
                store=entry.name, url=str(entry.store), owner=entry.store.owner(), changed=not same_person(before, person), converted_count=0, old_notes=[],
            )
        if isinstance(entry.store, FolderStore):
            _convert_old_notes(entry, person)
    except (StoreError, ValueError, OSError) as error:
        raise click.ClickException(_said(error)) from None


def _convert_old_notes(entry, person: str) -> None:
    """Turn a store's notes from before notes named their person into new ones, where their project is on this computer; show the others, and ask whether to remove them."""
    import dataclasses
    from datetime import date

    from chartbook import lock
    from chartbook.store import root_name, this_machine
    from chartbook.transfer import _one_note

    the_store = entry.store
    here = this_machine(create=False)
    old = [root for root in the_store.roots() if root.old]
    unread, gone, left, changed = [], [], [], {}
    for root in old:
        # This computer's: one that names no computer is this one's only in this user's own store. A path on a
        # network share is not opened, which would make this computer connect to whatever a note names
        path = Path(root.lockfile)
        ours = (
            (root.machine == here or (not root.machine and the_store.is_users_own()))
            and path.name == lock.LOCK_FILE and not root.lockfile.startswith(("\\\\", "//"))
        )
        if not ours or not path.parent.is_dir():
            left.append(root)
            continue
        try:
            locked = lock.read_lock(path)
        except (lock.LockError, OSError, ValueError):
            locked = None
        if locked is None or not locked.root:
            (unread if path.exists() else gone).append(root)
            continue
        # What the project uses now, beside all that the old note kept
        pins = lock.pins_for_note(path, locked)
        snapshots = set(root.snapshots or ()) | pins.snapshots
        keep_newest = root.keeps_newest()
        used = date.fromtimestamp((the_store.roots_path() / root.note).stat().st_mtime)  # noqa: DTZ012 - the day it was here, as a note says it
        new = dataclasses.replace(
            root, person=person, project=locked.root, last_used=used.isoformat(), note=root_name(root.lockfile, here),
            hashes=tuple(set(root.hashes) | pins.hashes), snapshots=None if keep_newest and not snapshots else tuple(snapshots),
            labelled=tuple(set(root.labelled or ()) | pins.labelled), commits=tuple(set(root.commits) | pins.commits),
            keep_newest=keep_newest and bool(snapshots), lockfile="", machine="", host="",
        )
        # Several of one project are one: a sync service's copy, the note of before notes named a computer, and the
        # new one a run has written since
        already = changed[new.note][0] if new.note in changed else the_store.note_named(new.note)
        if already is not None and not already.old:
            new = _one_note(new, already)
        changed[new.note] = (new, [*changed.get(new.note, (None, []))[1], root.note])
    for new, were in changed.values():
        the_store.put_root(new)
        for name in were:
            if name != new.note:
                the_store.remove_note(name)
    plans = _plans_by_notes(person, _reached(_all_stores()[0])) if unread or gone or left else []
    converted = sum(len(were) for _, were in changed.values())
    if _answer:
        old_notes = [(root, status) for some, status in ((unread, "unreadable"), (gone, "gone"), (left, "elsewhere")) for root in some]
        _answer.give(converted_count=converted, old_notes=[{"lockfile": root.lockfile, "host": root.host or None, "status": status} for root, status in old_notes])
    if converted:
        click.echo(f"{_counted(converted, 'old note')} now {'names' if converted == 1 else 'name'} you and your project.")
    if unread:
        one = len(unread) == 1
        click.echo(f"{_counted(len(unread), 'old note')} {'was' if one else 'were'} left as {'it is' if one else 'they are'}, as the lockfile there cannot be read:")
        for line in _table([(_printable(root.lockfile), _what_notes_keep(plans, [root])) for root in unread]):
            click.echo(line)
        click.echo(f"{'It still keeps its' if one else 'They still keep their'} snapshots. Run `chartbook run` in {'the' if one else 'each'} project, which says what is wrong with it, and then this again.")
    _offer_to_remove(
        the_store, gone, plans, ("as there is no chartbook.lock in its folder now (another branch, perhaps)", "as there is no chartbook.lock in their folders now (another branch, perhaps)"),
        "If one is still in use, answer no, run its project once on the branch you use, and then this again.",
    )
    _offer_to_remove(
        the_store, left, plans, ("as its project is not on this computer", "as their projects are not on this computer"),
        "If one is still in use, answer no and run its project once on that computer.",
    )


def _offer_to_remove(the_store, left: list, plans: list, why: tuple[str, str], in_use: str) -> None:
    """Show the old notes that could not be changed, with what each keeps, and ask whether to remove them."""
    if not left:
        return
    one = len(left) == 1
    click.echo(f"{_counted(len(left), 'old note')} could not be changed, {why[0] if one else why[1]}:")
    for line in _table([
        (_printable(root.lockfile), f"on {_printable(root.host)}" if root.host else "", _what_notes_keep(plans, [root])) for root in left
    ]):
        click.echo(line)
    click.echo(in_use)
    if _answer:
        return  # they stay, as with a no: the answer lists them
    try:
        yes = _can_ask() and click.confirm(f"Remove {'this note' if one else f'these {len(left)} notes'}? No snapshot is moved now.", default=False)
    except click.Abort:
        if _stdin_is_a_terminal():
            raise  # Ctrl-C
        click.echo("")  # the end of the input
        yes = False
    if not yes:
        click.echo(f"{'It stays' if one else 'They stay'}, and still {'keeps its' if one else 'keep their'} snapshots.")
        return
    for root in left:
        the_store.remove_note(root.note)
    click.echo("Removed. `chartbook store gc` shows what can go.")


@store.command("forget", short_help="Take a person's notes out of your stores, when they have left")
@click.argument("email")
@click.argument("project", required=False)
@click.option("--yes", "-y", is_flag=True, help="Do not ask")
def store_forget(email, project, yes):
    """Take a person's notes out of your stores, when they have moved on.

    EMAIL is the person's, as their notes have it.

    A note keeps the snapshots that a person's project uses. Without it,
    `chartbook store gc` can move them, if nothing else needs them. With
    PROJECT, only that project's notes go. If the person uses the store
    again, a new note is written.

    \b
    Examples:
        chartbook store forget sam@example.edu
        chartbook store forget sam@example.edu course/hw1
    """
    from chartbook.config import same_person
    from chartbook.store import StoreError

    person = _this_person()
    try:
        there = _reached(_all_stores()[0])
        mine, _ = _stores_of(person, there)
        noted = [(entry, root) for entry in mine for root in entry.store.roots() if not root.old]
        found: dict = {}
        for entry, root in noted:
            if same_person(root.person, email) and project in (None, root.project):
                found.setdefault((entry.name, root.project), (entry, []))[1].append(root)
        if not found:
            of = f"{email} in {project}" if project else email
            people = sorted({root.person for _, root in noted}, key=str.casefold)
            _say.error(f"No note of {of} in your stores.")
            if people:
                click.echo(f"Your stores have notes of: {', '.join(_printable(one) for one in people)}", err=True)
            raise SystemExit(1)
        plans = _plans_by_notes(person, there)
        for line in _table([
            (name, _printable(roots[0].person), _printable(of), f"last used {_printable(max(root.last_used for root in roots))}", _what_notes_keep(plans, roots))
            for (name, of), (entry, roots) in sorted(found.items())
        ], indent=0):
            click.echo(line)
        one = len(found) == 1
        if not yes:
            _needs_an_answer("Nothing was forgotten.", "--yes")
        if not yes and not click.confirm(f"Forget {'this note' if one else f'these {len(found)} notes'}? No snapshot is moved now.", default=False):
            click.echo("Nothing was forgotten.")
            return
        stuck = []
        for (name, of), (entry, roots) in sorted(found.items()):
            try:
                for root in roots:
                    entry.store.remove_note(root.note)
            except (StoreError, OSError) as error:
                stuck.append((name, of, _said(error)))
    except (StoreError, ValueError, OSError) as error:
        raise click.ClickException(_said(error)) from None
    if _answer:
        _answer.give(
            forgotten=[
                {"store": name, "person": roots[0].person, "project": of, "last_used": max(root.last_used for root in roots) or None}
                for (name, of), (_, roots) in sorted(found.items())
            ],
            not_forgotten=[{"store": name, "project": of, "message": why} for name, of, why in stuck],
        )
    if stuck:
        click.echo(f"{_counted(len(found) - len(stuck), 'note')} forgotten. {'This one' if len(stuck) == 1 else 'These'} could not be:", err=True)
        for name, of, why in stuck:
            click.echo(f"  {name}, {_printable(of)}: {why}", err=True)
        raise SystemExit(1)
    click.echo("Forgotten. `chartbook store gc` shows what can go.")


@main.command()
@click.option(
    "--git",
    "use_git",
    is_flag=True,
    default=False,
    help="Run git init in the new project and make an initial commit",
)
@click.option(
    "--github",
    "use_github",
    is_flag=True,
    default=False,
    help="Also create a GitHub repository for it with gh and push the commit "
    "(implies --git)",
)
@click.option(
    "--public/--private",
    "public",
    default=None,
    help="Visibility of the repository --github creates (default: private)",
)
@click.option("--name", help="The project's name: nothing is asked then, and every other question has its own answer")
def init(use_git, use_github, public, name):
    """Initialize a new chartbook project from the cookiecutter template.

    The template is the one that came with this ChartBook (the `template/`
    folder of ChartBook's repository, which the package carries), so the
    two always match, and rendering it needs no network. When the commit
    the template is at is known, the new project's `.cruft.json` names the
    template on GitHub and that commit, so `cruft update` there brings in
    later changes to it; when it is not, there is no `.cruft.json`, and the
    command prints the `cruft link` that makes one. cruft is a tool of its
    own: `uv tool install cruft` or `pip install cruft`.

    With --git, the new project is also made a git repository with one
    commit. With --github, a GitHub repository is then created for it under
    the account `gh` is logged in as, and the commit is pushed. Both are off
    by default.

    --github needs the GitHub CLI installed and logged in (`gh auth login`).
    That is checked first, so if it is missing nothing is created.

    \b
    Examples:
        chartbook init
        chartbook init --git
        chartbook init --github
        chartbook init --github --public
    """
    try:
        import cookiecutter  # noqa: F401
    except ImportError:
        from chartbook._installs import install_line

        _say.error("cookiecutter is not installed.")
        click.echo("", err=True)
        click.echo(
            "cookiecutter ships with chartbook, so this usually means a broken or"
            " partial installation. Reinstall with:", err=True
        )
        click.echo(f"    {install_line(again=True)}", err=True)
        raise SystemExit(1)

    from chartbook import scaffold

    if public is not None and not use_github:
        raise click.UsageError("--public/--private only applies with --github.")
    if name is not None and not name.strip():
        raise click.UsageError("--name takes the project's name, and it is empty.")
    if _answer and name is None:
        _answer.code = "question"
        raise click.ClickException("`chartbook init` asks for the project's name, and with --json nothing is asked.\nGive it with --name.")
    use_git = use_git or use_github
    if name is None:
        _needs_an_answer("This asks what the project is called, and a few things more. Nothing was made.", "--name", "NAME")
    cwd = Path.cwd()

    def fail(error) -> NoReturn:
        _say.error(_said(error))
        raise SystemExit(1)

    if use_git:
        # Before the template is rendered, so a missing tool or login
        # leaves nothing behind
        try:
            scaffold.preflight(cwd, use_github=use_github)
        except scaffold.ScaffoldError as e:
            fail(e)
        outer_repo = scaffold.enclosing_repository(cwd)
        if outer_repo:
            click.echo(
                f"Note: {cwd} is inside the git repository {outer_repo}; the "
                f"new project will be its own repository nested in it.",
                err=True,
            )

    # The template that came with this ChartBook, rendered here: no network
    from cookiecutter.exceptions import CookiecutterException

    try:
        rendered = scaffold.render(cwd) if name is None else scaffold.render(cwd, no_input=True, answers={"project_name": name})
    except KeyboardInterrupt:
        raise SystemExit(130)
    except scaffold.ScaffoldError as e:
        # A source checkout git cannot read, or a project folder there already
        fail(e)
    except OSError as e:  # a disk with no room, a folder that takes nothing: cookiecutter's own words leave out why
        why = getattr(e.__cause__, "strerror", None)
        fail(f"{_said(e)}{f': {why}' if why else ''}")
    except CookiecutterException as e:
        from cookiecutter.exceptions import FailedHookException

        if not (isinstance(e, FailedHookException) and "exit status" in str(e)):
            # A hook that ran and refused has said why above: cookiecutter's "Hook script failed
            # (exit status: 1)" says nothing more. One that could not run said nothing: its error is said
            _say.error(str(e))
        # The template's own message is above; its advice is said again
        # last, where it is seen. The name made from the project's name may
        # be refused too ("2024 Rates")
        click.echo(
            "If the folder name was refused, run `chartbook init` again and, at the second "
            "question, press Enter, or type a name of lowercase letters, digits and `_`.",
            err=True,
        )
        raise SystemExit(1)
    project_dir = rendered.project_dir
    # You made it: a build of it runs as your own, as `chartbook trust` would say
    trusted = _trust_new_project(project_dir)
    if trusted:
        click.echo("The folder is trusted, as you made it: `chartbook run` does not ask.")

    def made(git: bool, repository=None) -> None:
        if _answer:
            from chartbook.identity import derive_pipeline_id

            _answer.give(
                path=project_dir, pipeline=derive_pipeline_id(_project_table(project_dir), project_dir), trusted=trusted, git=git, repository=repository,
                template_commit=rendered.commit,
            )

    if rendered.commit is None:
        # A .cruft.json naming no commit is one cruft takes for up to date, and never updates
        click.echo(
            f"Note: this ChartBook cannot name the commit of {scaffold.TEMPLATE_REPOSITORY} its "
            f"template is at ({rendered.why}), so {project_dir.name} has no {scaffold.CRUFT_MARKER}, "
            f"and cruft cannot update it yet. Once you know the commit, run this in "
            f"{project_dir.name}, with the commit in place of <commit>; it gives cruft the answers "
            f"you gave here (cruft is a tool of its own: `uv tool install cruft` or `pip install cruft`):\n"
            f"    {rendered.link_command()}",
            err=True,
        )
    elif rendered.pushed is False:
        _say.note(
            f"the template's commit {_say.short(rendered.commit)} may not be on GitHub yet, where `cruft update` looks for it. "
            f"This ChartBook runs from a checkout that has not pushed it."
        )

    if not use_git:
        made(git=False)
        return

    created = None
    try:
        scaffold.git_init_and_commit(project_dir)
        click.echo(f"Initialized a git repository in {project_dir} with one commit.")
        if use_github:
            created = scaffold.github_create_and_push(project_dir, public=bool(public))
            visibility = "public" if public else "private"
            click.echo(f"Created a {visibility} GitHub repository and pushed:")
            click.echo(f"  {created}")
    except scaffold.ScaffoldError as e:
        fail(e)

    if use_github:
        # With the remote in place, the pipeline's scope comes from it
        from chartbook.identity import clear_git_remote_cache, derive_pipeline_id, get_git_remote_url, repository_key

        clear_git_remote_cache()
        click.echo(f"Pipeline ID: {derive_pipeline_id(_project_table(project_dir), project_dir)}")
        # ...and so does the trust record's note of it, and of its repository
        _trust_new_project(project_dir, repository=repository_key(get_git_remote_url(project_dir)) or None)
    made(git=True, repository=created)


def _project_table(project_dir) -> dict:
    """The raw ``[project]`` table of a folder's chartbook.toml; ``{}`` with none."""
    from chartbook import tomlfile

    manifest_path = project_dir / "chartbook.toml"
    if not manifest_path.is_file():
        return {}
    return tomlfile.read(manifest_path).get("project", {})


def _trust_new_project(project_dir, repository=None) -> bool:
    """Record a project `chartbook init` just made as trusted to run; say so if that cannot be done.

    :returns: Whether the record was written.
    """
    from chartbook.identity import derive_pipeline_id

    return _record_trust_or_say(
        project_dir, "run", id=derive_pipeline_id(_project_table(project_dir), project_dir), repository=repository
    )


def _record_trust_or_say(folder, level, id=None, repository=None) -> bool:
    """Record a folder the user made or added as trusted, or say in one line why that could not be done and go on.

    For `init`: the command's own work
    is done, and a record that cannot be written (no home folder) is not a
    reason to undo it.

    :returns: Whether the record was written.
    """
    from chartbook.config import record_trust

    try:
        record_trust(folder, level, id=id, repository=repository)
    except (OSError, RuntimeError, ValueError) as error:
        click.echo(
            f"Note: {folder} could not be recorded as trusted ({_said(error)}), so a build of it runs "
            f"as one from a store does until `chartbook trust` in that folder records it.",
            err=True,
        )
        return False
    return True


def _trust_to_render_if_untrusted(folder, pipeline_id) -> bool:
    """Record a folder `catalog add` is adding as trusted to render, unless it is trusted already.

    A folder already trusted, to render or to run, keeps its level: a
    record at `render` would take `run` away from a project the user made.

    :returns: Whether a record was written.
    """
    from chartbook.config import recorded_trust
    from chartbook.identity import get_git_remote_url, repository_key

    try:
        # The record alone: CHARTBOOK_TRUST=all or CI would say "run" today
        # and leave the folder untrusted when they are gone
        if recorded_trust(folder) is not None:
            return False
    except ValueError as error:
        _say.note(f"{_said(error)} The folder's trust was left as it is.")
        return False
    return _record_trust_or_say(folder, "render", id=pipeline_id, repository=repository_key(get_git_remote_url(folder)) or None)


@main.command(short_help="Trust a folder, so that its code may run")
@click.argument("path", type=_Path(), required=False)
@click.option(
    "--render",
    "render_only",
    is_flag=True,
    default=False,
    help="Trust it to render only: queries run and the files its manifest names are read, and its build script is not run",
)
@click.option(
    "--repository",
    is_flag=True,
    default=False,
    help="Trust the folder's origin repository instead of the folder: every clone of it, wherever it is",
)
@click.option("--list", "list_", is_flag=True, default=False, help="Show what is trusted, and how")
@click.option(
    "--forget",
    is_flag=True,
    default=False,
    help="No longer trust the folder (or, with --repository, its repository)",
)
def trust(path, render_only, repository, list_, forget):
    """Trust a pipeline's folder, so that a build of it runs as your own.

    A build of a folder you have not trusted runs as a build of files from
    a store does: `chartbook docs build` renders its site with no query
    run and no template or file from outside the folder, and `chartbook run`
    refuses to run its build script, which is code. A
    project `chartbook init` made is trusted as it is made. One you cloned
    is trusted when you say so, here.

    With no PATH, this folder. A folder's trust covers the folders inside
    it, so `chartbook trust ~/GitRepositories/ftsfr` trusts every pipeline
    under it. It covers the same folders in every git worktree of its
    repository too, so agents that each work in a worktree do not stop
    here; trust of a worktree covers that worktree alone. --repository trusts the folder's origin repository instead:
    every clone of it, wherever it is. A catalog's folder is trusted the
    same way (its logo, favicon and pages go into its site); the snapshots it
    renders need none, and are rendered as files from a store.

    Two levels. `run`, the default, lets the build script run. --render
    lets queries run and the files the manifest names be read, wherever
    they are, and no more. The record is ~/.chartbook/trust.toml, yours;
    --list shows it, and --forget takes a folder (or, with --repository,
    a repository) out of it. Under CI (the environment variable) the
    checkout is trusted to run without a record, and CHARTBOOK_TRUST=all
    trusts every folder.

    \b
    Examples:
        chartbook trust
        chartbook trust --render
        chartbook trust ../rates
        chartbook trust --repository
        chartbook trust --list
        chartbook trust --forget
    """
    import os

    from chartbook import config
    from chartbook.identity import derive_pipeline_id, get_git_remote_url, repository_key
    from chartbook.manifest import _read_manifest_file, resolve_project_type

    if list_ and (path or render_only or repository or forget):
        raise click.UsageError("--list shows what is trusted; it takes no PATH and no other option.")
    if forget and render_only:
        raise click.UsageError("--forget takes a PATH, and --repository; a level means nothing to it.")

    def fail(message) -> NoReturn:
        _say.error(_said(message))
        raise SystemExit(1)

    level = "render" if render_only else "run"
    verb = {"render": "Trusted to render", "run": "Trusted to run"}

    if list_:
        try:
            entries = config.read_trust()
        except ValueError as error:
            fail(error)
        mode = os.environ.get(config.TRUST_ENV_VAR, "").strip()
        if mode == "all":
            click.echo(f"{config.TRUST_ENV_VAR}=all: every folder is trusted to run, whatever the record says.")
        elif config.in_ci():
            click.echo(f"CI is set: {config._ci_checkout()} and the folders inside it are trusted to run.")
        pipelines = [entry for entry in entries if entry["kind"] == "pipeline"]
        repositories = [entry for entry in entries if entry["kind"] == "repository"]
        if _answer:
            _answer.trusted(config.get_trust_path(), mode == "all", config._ci_checkout() if config.in_ci() else None, pipelines, repositories)
        if not pipelines and not repositories:
            click.echo("No folder is trusted yet.")
            _say.to_type("To trust one, in the pipeline's folder:", "chartbook trust")
            return
        if pipelines:
            click.echo("Trusted, each with the folders inside it and its git worktrees:")
            lines = _table([(_near(one["path"]), one["level"], one["id"] or one["repository"] or "", (one["since"] or "")[:10]) for one in pipelines])
            for one, line in zip(pipelines, lines):
                click.echo(line)
                _say_worktrees("trusted with it", config.worktrees_trusted_with(one["path"]))
        if repositories:
            click.echo("Trusted repositories, every clone of each:")
            for line in _table([(_printable(one["url"]), one["level"], (one["since"] or "")[:10]) for one in repositories]):
                click.echo(line)
        return

    folder = resolve_project_dir(path)
    # A folder that is gone can still be forgotten; trusting one needs it to be there
    if not folder.is_dir() and not (forget and not repository):
        fail(f"{folder} is not a folder.")
    manifest_path = folder / "chartbook.toml"

    if forget:
        # Trusted only as worktrees of this folder until now
        followed = _worktrees_trusted_with(folder) if not repository else []
        try:
            if repository:
                remote = repository_key(get_git_remote_url(folder))
                if not remote:
                    fail(f"{folder} has no origin remote, so there is no repository to forget.")
                removed = config.forget_trust(url=remote)
                named = remote
            else:
                removed = config.forget_trust(path=folder)
                named_path = _as_named(path)
                if not removed and os.path.realpath(named_path) == str(folder):
                    # an entry whose folder has since become a link, forgotten by the path it lists
                    removed = config.forget_trust(path=named_path)
                named = str(folder)
        except (ValueError, OSError) as error:
            fail(error)
        if removed:
            click.echo(f"No longer trusted: {named if repository else _near(named)}")
            still = [one for one in followed if _trusted_to(one) is not None]
            followed = [one for one in followed if one not in still]
            _say_worktrees("nor", followed)
            _say_worktrees("trusted still, by an entry of its own or of a folder above", still)
        else:
            click.echo(f"{named if repository else _near(named)} has no entry of its own in {_near(config.get_trust_path())}: nothing to take out.")
        if _answer:
            _answer.give(path=folder, repository=named if repository else None, removed_count=removed, level=_trusted_to(folder), worktrees=followed if removed else [])
        _say_what_still_trusts(folder, None)
        return

    if repository:
        remote = repository_key(get_git_remote_url(folder))
        if not remote:
            fail(
                f"{folder} has no origin remote, so there is no repository to trust. "
                f"`chartbook trust` trusts the folder itself."
            )
        try:
            config.record_repository_trust(remote, level)
        except (ValueError, OSError) as error:
            fail(error)
        click.echo(f"{verb[level]}: {remote}, every clone of it")
        if _answer:
            _answer.give(path=folder, id=None, repository=remote, level=level, worktrees=[])
        return


    pipeline_id = None
    try:
        raw = _read_manifest_file(folder) if manifest_path.is_file() else None
        if raw is not None and resolve_project_type(raw, source=str(manifest_path)) == "pipeline":
            pipeline_id = derive_pipeline_id(raw.get("project") or {}, folder)
    except (ValueError, OSError):
        raw = None  # a manifest that cannot be read is the build's to say; the folder is still trusted
    remote = repository_key(get_git_remote_url(folder)) or None
    try:
        config.record_trust(folder, level, id=pipeline_id, repository=remote)
    except (ValueError, OSError) as error:
        fail(error)
    click.echo(f"{verb[level]}: {_near(folder)}" + (f" ({pipeline_id})" if pipeline_id else ""))
    follow = _worktrees_trusted_with(folder)
    _say_worktrees("and", follow)
    if _answer:
        _answer.give(path=folder, id=pipeline_id, repository=remote, level=level, worktrees=follow)
    _say_what_still_trusts(folder, level)
    if not manifest_path.is_file():
        click.echo("It has no chartbook.toml, so this trusts every pipeline in the folders inside it.")


def _worktrees_trusted_with(folder: Path) -> list:
    """The git worktrees that are trusted because *folder* is (:func:`chartbook.config.worktrees_trusted_with`); none where the record cannot be read, which its writer says."""
    from chartbook import config

    with contextlib.suppress(ValueError, OSError), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return config.worktrees_trusted_with(folder)
    return []


def _say_worktrees(how: str, worktrees: list) -> None:
    """One line below a folder's, of its git worktrees."""
    if worktrees:
        click.echo(f"    {how}: {_counted(len(worktrees), 'git worktree')} ({_say.a_few(_near(one) for one in worktrees)})")


def _trusted_to(folder: Path) -> "str | None":
    """What a folder is trusted to do now, by its own entry or by another; None for nothing."""
    from chartbook import config

    with contextlib.suppress(ValueError, OSError), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return config.trust_of(folder)
    return None


def _say_what_still_trusts(folder: Path, meant) -> None:
    """After `chartbook trust --forget` or `--render`: say so if something else still trusts *folder* further than *meant*.

    A parent folder's entry, the folder's repository, ``CI`` or ``CHARTBOOK_TRUST=all`` can
    trust it to run whatever its own entry says, and "No longer trusted" would mislead.
    """
    import os
    import warnings as _warnings

    from chartbook import config

    rank = {None: 0, "render": 1, "run": 2}
    try:
        with _warnings.catch_warnings():
            _warnings.simplefilter("ignore")
            now = config.trust_of(folder)
            entries = config.trusted_by(folder)
    except (ValueError, OSError):
        return
    if rank[now] <= rank[meant]:
        return
    if os.environ.get(config.TRUST_ENV_VAR, "").strip() == "all":
        by = [f"{config.TRUST_ENV_VAR}=all"]
    elif config.in_ci() and config._covers(config._ci_checkout(), folder.resolve()):
        by = ["CI (the environment variable), which trusts the checkout"]
    else:
        by = []
        for entry, main in entries:
            if rank[entry["level"]] <= rank[meant]:
                continue
            if entry["kind"] == "repository":
                by.append(f"the entry for the repository {entry['url']}")
            else:
                by.append(f"the entry for {entry['path']}" + (", of which it is a git worktree" if main is not None else ""))
    if not by:
        return
    click.echo(
        f"It is still trusted to {now}, by {', and '.join(by)}"
        + ("; `chartbook trust --forget` with that folder (or --repository) takes it out." if not by[0].startswith(("CI", config.TRUST_ENV_VAR)) else "."),
        err=True,
    )


@main.command(short_help="Say which catalog is yours")
@click.option("--catalog", "catalog_path", type=_Path(), help="The catalog.toml, or its folder: set without a question")
def config(catalog_path):
    """Configure the default catalog path for data loading.

    Sets the path to a catalog's `catalog.toml` in
    `~/.chartbook/settings.toml` so that `data.load()` can find
    pipelines without an explicit `catalog_path` argument.
    """
    from chartbook.config import (
        set_default_catalog_path,
    )

    current = _default_catalog_path()
    if current is not None and catalog_path is None:
        click.echo(f"Your catalog: {_near(current)}")
    elif current is None and catalog_path is None:
        click.echo("No catalog is named yet.")

    if catalog_path is None and current is not None and _answer is None and not _can_ask():
        return _say.to_type("To name another:", "chartbook config --catalog path/to/catalog.toml")
    if catalog_path is None:
        _needs_an_answer("This asks for your catalog.toml, or its folder.", "--catalog", "path/to/catalog.toml")
    raw_path = catalog_path if catalog_path is not None else click.prompt(
        "Another catalog.toml, or its folder" if current is not None else "Your catalog.toml, or its folder",
        type=str,
    )
    catalog_path = Path(raw_path.strip()).expanduser()

    try:
        set_default_catalog_path(catalog_path)
    except (OSError, ValueError) as exc:
        _say.error(f"{exc}")
        raise SystemExit(1)

    resolved = _default_catalog_path()
    click.echo(f"Your catalog is {_near(resolved)} now.")
    if _answer:
        _answer.give(catalog=resolved, catalog_before=current)
    _say.to_type("To see what is in it:", "chartbook ls")


@main.group(cls=_Install, short_help="Install the skill and notes for coding agents")
def install():
    """Install bundled resources: user-level by default, or, for `install claude-skill`, into the current directory with --project."""


@install.command("claude-skill", short_help="Install the Claude Code skill of this ChartBook")
@click.option(
    "-f",
    "--force",
    is_flag=True,
    default=False,
    help="Overwrite skill files changed by hand without prompting",
)
@click.option(
    "--project",
    is_flag=True,
    default=False,
    help="Install into ./.claude/skills/ in the current directory (commit it "
    "to share the skill with everyone working in the repo) instead of the "
    "user-level skills directory",
)
def install_claude_skill(force, project):
    """Install the Claude Code skill that comes with this ChartBook.

    By default the skill is installed user-level, into
    ~/.claude/skills/chartbook/, or $CLAUDE_CONFIG_DIR/skills/chartbook/ when
    that variable is set, so it is available in every Claude Code session.
    With --project it is installed into ./.claude/skills/chartbook/ in the
    current directory instead.

    The skill's SKILL.md names the ChartBook version it was written for. A
    copy for an older version is replaced, and the command says which
    version it replaced. A copy for a newer version, or for this version
    with files changed by hand, is replaced when you say so, or with
    --force. When the files already match, nothing is copied. Files of
    older layouts are removed, so the copy mirrors the bundled skill.

    Any other command, run at a terminal, says in one line when your copy or
    the project's is for an older ChartBook, and `chartbook run --check` warns.

    \b
    Examples:
        chartbook install claude-skill
        chartbook install claude-skill --project
    """

    from chartbook import claude_skill

    skill_files = claude_skill.bundled_files()
    if not skill_files:
        _say.error("No bundled skill files found in package.")
        raise SystemExit(1)

    target_dir = Path.cwd() / ".claude" / "skills" / claude_skill.SKILL_NAME if project else claude_skill.user_dir()
    expected_names = {p.name for p in skill_files}

    def _visible_files():
        return [p for p in target_dir.iterdir() if p.is_file() and not p.name.startswith(".")]

    old_stamp = target_dir / claude_skill.OLD_STAMP
    shown = _near(target_dir)

    def found(changed: bool) -> None:
        if _answer:
            _answer.give(path=target_dir, paths=[target_dir / name for name in sorted(expected_names)], changed=changed, version=__version__, version_before=before)

    try:
        existed = target_dir.is_dir() and (any(_visible_files()) or old_stamp.is_file())
        before = claude_skill._shown_version(target_dir) if existed else None
        standing = claude_skill.relation(target_dir) if existed else None

        # Nothing to do: the installed files are the bundled ones. Hidden files
        # (.DS_Store, ...) do not count; an old stamp beside them goes
        if target_dir.is_dir():
            current = _visible_files()
            if {p.name for p in current} == expected_names and all(
                (target_dir / p.name).read_bytes() == p.read_bytes() for p in skill_files
            ):
                old_stamp.unlink(missing_ok=True)
                click.echo(f"The skill in {shown} is up to date (ChartBook {__version__})")
                found(changed=False)
                return
    except OSError as e:
        _say.error(f"the skill could not be installed: {_said(e)}")
        raise SystemExit(1)

    # A copy for an older version is an upgrade, and replaced; one for a
    # newer version, for this version but changed by hand, or naming none,
    # is asked about
    if existed and not force and (standing != "older" or before is None):
        if standing == "newer":
            click.echo(f"The skill in {shown} is for ChartBook {before}, newer than this one, {__version__}.")
        elif standing == "current":
            click.echo(f"The skill in {shown} is this version's, with files changed since it was installed.")
        else:
            click.echo(f"Skill files already exist in {shown}, naming no ChartBook version.")
        _needs_an_answer("They were left as they are.", "--force")
        _let_ctrl_c_end_a_read()  # found by review: Ctrl-C at this question did nothing until Enter
        if not click.confirm(f"Replace them with ChartBook {__version__}'s?"):
            raise SystemExit(0)

    try:
        from chartbook.replacing import write_whole

        target_dir.mkdir(parents=True, exist_ok=True)

        # Drop files from older skill layouts (e.g. REFERENCE.md) so the
        # installed copy exactly mirrors the bundled skill
        gone = []
        for existing in _visible_files():
            if existing.name not in expected_names:
                existing.unlink()
                gone.append(existing.name)
        old_stamp.unlink(missing_ok=True)

        for src_file in skill_files:
            write_whole(target_dir / src_file.name, src_file.read_bytes())
    except OSError as e:
        _say.error(f"the skill could not be installed: {_said(e)}")
        raise SystemExit(1)

    if existed and before and standing != "current":
        click.echo(f"Updated the skill in {shown} from ChartBook {before} to {__version__}")
    else:
        click.echo(f"Installed the skill in {shown} (ChartBook {__version__})")
    if gone:
        click.echo(f"Removed what this version's skill does not have: {', '.join(gone)}")
    found(changed=True)



@install.command("agents", short_help="Set a project up for coding agents: the skill and AGENTS.md")
@click.option(
    "-f",
    "--force",
    is_flag=True,
    default=False,
    help="Replace skill files, and a ChartBook section of AGENTS.md, that were changed by hand or are a newer ChartBook's, without asking",
)
@click.pass_context
def install_agents(ctx, force):
    """Set a project up for coding agents: the Claude Code skill, and a ChartBook section in AGENTS.md.

    Two halves. The first installs the Claude Code skill for you, as
    `chartbook install claude-skill` does. The second, in a pipeline's
    folder (or below one), writes a ChartBook section into that project's
    AGENTS.md, which other coding agents read: what the project is, the
    few commands that matter, and where the whole reference is.

    The section stands between two marker lines. Run again after an
    upgrade, the command replaces what is between them with this
    version's and leaves the rest of the file alone, so notes of your own
    go outside those lines. A section somebody has written in is replaced
    only when you say so, or with --force, and a newer ChartBook's is
    left as it is. Commit AGENTS.md: it is for everyone who works in the
    repository.

    Anywhere else it installs the skill and says the AGENTS.md half is
    for a project.

    \b
    Examples:
        chartbook install agents
    """
    import os

    from chartbook import agents, tomlfile
    from chartbook.check import shown_file

    def stop(said: str) -> NoReturn:
        _say.error(said)
        raise SystemExit(1)

    from chartbook import claude_skill

    failed = False
    skill = None

    def done(path=None, **found) -> None:
        if _answer and not failed:
            _answer.give(skill=skill, agents=None if path is None else {"path": path, "version": __version__, **found})

    yours = claude_skill.user_dir()
    try:
        newer = claude_skill.version_of(yours) if claude_skill.relation(yours) == "newer" else None
    except OSError:
        newer = None  # a copy that cannot be read: the skill's own half says so
    if newer and not force:
        # As for the section below: two environments on two versions do not take turns, and neither fails for it
        click.echo(
            f"The skill in {claude_skill.shown(yours)} is for ChartBook {newer}, newer than this one, {__version__}. "
            "Left as it is (--force installs this version's)."
        )
        skill = {"path": yours, "paths": None, "changed": False, "version": newer, "version_before": newer}
    else:
        try:
            ctx.invoke(install_claude_skill, force=force, project=False)
            skill = _answer.taken() if _answer else None
        except SystemExit as stopped:  # declined at its question, or no skill in the package: the other half is still done
            failed = bool(stopped.code)
        except click.Abort:
            if _can_ask():
                raise  # a person at the question, with Ctrl-C: the command ends, and nothing more is written
            # Its question, where nobody could answer it
            click.echo("", err=True)
            click.echo("The skill was left as it is: `chartbook install claude-skill` installs it, and asks.", err=True)
            failed = True
        except (OSError, RuntimeError) as e:  # a folder that cannot be written; no input to ask of
            _say.error(f"the skill could not be installed: {_explain_os_error(e)}")
            failed = True

    project = agents.project_folder()
    if project is None:
        click.echo(
            "No chartbook.toml here, or above in this repository: the AGENTS.md half is for a project. Run "
            "`chartbook install agents` in a pipeline's folder to write it."
        )
        done()
        raise SystemExit(1 if failed else 0)
    try:
        tomlfile.read(project / "chartbook.toml")
    except tomlfile.NotUtf8Error as e:
        stop(f"{_said(e)} No AGENTS.md was written beside it.")
    except (OSError, ValueError) as e:
        stop(f"{shown_file(project / 'chartbook.toml', relative_to=Path.cwd())} cannot be read as a manifest ({_said(e)}), so no AGENTS.md was written beside it.")
    file = project / agents.FILE
    shown = shown_file(file, relative_to=Path.cwd())
    # A link is written through only to a file of the project that is there: never to one outside it, or to nothing
    to = ""
    if file.is_symlink():
        real = Path(os.path.realpath(file))
        if real.is_dir():
            stop(f"{shown} is a link to {real}, which is a folder. Nothing was written.")
        if not real.is_file():
            stop(f"{shown} is a link to {real}, which is not there. Nothing was written.")
        if project.resolve() not in real.parents:
            stop(f"{shown} is a link to {real}, outside this project. Nothing was written to it.")
        to = f" (a link to {shown_file(real, relative_to=project.resolve())})"
    try:
        existed = file.exists()
        was = file.read_bytes() if existed else None
        found = agents.read(was.decode("utf-8") if existed else "")
    except agents.Unclosed as e:
        stop(f"{shown}: {e}. Nothing was written to it: close the fence, and run this again.")
    except agents.Malformed as e:
        stop(f"{shown}: {e}. Nothing was written to it: put its marker lines right, or take them out, and run this again.")
    except (OSError, ValueError) as e:
        stop(f"{shown} cannot be read as text: {_explain_os_error(e)}")

    standing = agents.standing(found)
    if standing == "current":
        click.echo(f"{shown}: its ChartBook section is up to date (ChartBook {__version__}).")
        done(file, changed=False, version_before=found.version)
        raise SystemExit(1 if failed else 0)
    if standing == "newer" and not force:
        # As for the skill: two environments on two versions do not take turns at one committed file
        click.echo(
            f"{shown}: its ChartBook section is for ChartBook {found.version}, newer than this one, {__version__}. "
            "Left as it is (--force writes this version's)."
        )
        done(file, changed=False, version=found.version, version_before=found.version)
        raise SystemExit(1 if failed else 0)
    if standing == "by hand" and not force:
        # Which lines, and how many would go: a yes is given knowing what it is to
        where = f"lines {found.first} to {found.last}"
        between = found.last - found.first - 1
        said = (
            f"The ChartBook section of {shown} ({where}) was changed since ChartBook {found.version} wrote it."
            if found.hashed and claude_skill._parsed(found.version) is not None
            else f"The ChartBook section of {shown} ({where}) is not one that `chartbook install agents` wrote."
        )
        if not _can_ask():
            stop(
                f"{said} Notes of your own go outside its two marker lines. `chartbook install agents --force` replaces what "
                "is between them, and skill files changed by hand too."
            )
        click.echo(f"{said} Notes of your own go outside its two marker lines.", err=True)
        try:
            agreed = _confirm(f"Replace what is between them ({between} line{'' if between == 1 else 's'})?", default=False)
        except click.Abort:  # Ctrl-C, or the end of input
            click.echo("", err=True)
            agreed = False
        if not agreed:
            click.echo(f"{shown} was left as it is.")
            raise SystemExit(1 if failed else 0)
    try:
        agents.write(file, agents.written(found), was=was)
    except agents.NotWritten as e:
        stop(f"{shown} was not written: {e}.")
    except OSError as e:
        stop(f"{shown} could not be written, and is as it was: {_explain_os_error(e)}")
    done(file, changed=True, version_before=found.version or None)
    if not existed:
        click.echo(f"Wrote {shown}: a ChartBook section, for the agents that read that file (ChartBook {__version__}).")
    elif standing == "none":
        click.echo(f"Added a ChartBook section to {shown}{to} (ChartBook {__version__}). The rest of the file is as it was.")
    elif found.version and found.version != __version__ and standing in ("older", "newer"):
        click.echo(
            f"Updated the ChartBook section of {shown}{to} from ChartBook {found.version} to {__version__}. "
            "The rest of the file is as it was."
        )
    else:
        click.echo(f"Wrote the ChartBook section of {shown}{to} again (ChartBook {__version__}). The rest of the file is as it was.")
    if failed:
        raise SystemExit(1)


@catalog.command("migrate", short_help="Make a catalog.toml of an old folder catalog, and keep a backup")
@click.option("--catalog", "catalog_path", type=_Path(), help="The folder of the old catalog, where it is not this one or your default")
def catalog_migrate(catalog_path):
    """Replace a folder catalog with catalog.toml, keeping an exact backup."""
    from chartbook.catalog_config import migrate
    from chartbook.store import StoreError
    try:
        target, missing = migrate(catalog_path)
    except (OSError, ValueError, StoreError) as error:
        raise click.ClickException(str(error)) from None
    click.echo(f"Migrated to {target}")
    from chartbook.config import get_store_setting, get_global_settings_path, get_system_settings_path
    try:
        _, origin = get_store_setting()
    except ValueError:
        origin = None
    if origin in ("user", "system"):
        settings_path = get_global_settings_path() if origin == "user" else get_system_settings_path()
        click.echo(
            f"The catalog now defines [stores]. Remove the obsolete [store] table from "
            f"{settings_path} if it is no longer needed as a fallback for other catalogs; "
            "it is ignored by this catalog and otherwise warns on each command."
        )
    from chartbook.missing import _quoted

    for pipeline, folder in missing:
        click.echo(f"{pipeline} has no snapshot. Run: chartbook snapshot --project-dir {_quoted(folder)}")
    if _answer:
        _answer.give(catalog=target, without_snapshot=[{"pipeline": pipeline, "path": folder} for pipeline, folder in missing])


@ls.command("stores", short_help="List the stores, in the catalog's order")
@click.pass_context
def ls_stores(ctx):
    """List the stores, in the order the catalog has them."""
    from chartbook.catalog_config import mark_said
    from chartbook.multi_store import Stores
    catalog_arg = ctx.obj.get("catalog")
    if _nothing_yet(catalog_arg):
        _say_nothing_yet()
        return
    if catalog_arg is None:
        _catalog_or_make_one()
        resolved = None
    else:
        resolved = _resolve_catalog_toml_path(catalog_arg)
        if not resolved.is_file():
            raise click.ClickException(f"Catalog file not found: {resolved}")
    stores = Stores.configured(resolved)
    try:
        stores.refuse_a_missing_catalog()
    except ValueError as error:
        raise click.ClickException(str(error)) from None
    if _answer:
        _answer.stores(stores, resolved or _default_catalog_path())
        return
    goes = stores.goes()

    def takes(entry) -> str:
        if entry.name in goes.closed:
            return "you cannot write to it"
        if not goes.asks() and not goes.stopped_by:
            return "new snapshots go here" if len(stores.entries) > 1 else ""
        named = [_printable(pipeline) for pipeline in entry.pipelines]
        return f"{_say.a_few(named, 3)} {'goes' if len(named) == 1 else 'go'} here" if named else "you can write to it"

    states = ["read-only" if entry.read_only else "" if entry.gone_from_here else takes(entry) for entry in stores.entries]
    states = [", ".join(filter(None, [state, _gone_said(entry) if entry.gone_from_here else ""])) for entry, state in zip(stores.entries, states)]
    for line in _table([(entry.name, _near(entry.store), state) for entry, state in zip(stores.entries, states)], indent=0):
        click.echo(line)
    if goes.asks():
        _say.line(goes.next_one())
    elif goes.stopped_by and stores.catalog:
        _say.line(mark_said(goes.stopped_by, stores.catalog))


@ls.command("versions", short_help="List every snapshot, newest first, with its store")
@click.pass_context
def ls_versions(ctx):
    """List every snapshot, newest first, with its store."""
    from chartbook.multi_store import Stores
    from chartbook.snapshot import readable_snapshots, unread_said
    catalog_arg = ctx.obj.get("catalog")
    if _nothing_yet(catalog_arg):
        _say_nothing_yet()
        return
    if catalog_arg is None:
        _catalog_or_make_one()
        resolved = None
    else:
        resolved = _resolve_catalog_toml_path(catalog_arg)
        if not resolved.is_file():
            raise click.ClickException(f"Catalog file not found: {resolved}")
    stores = Stores.configured(resolved)
    try:
        stores.refuse_a_missing_catalog()
    except ValueError as error:
        raise click.ClickException(str(error)) from None
    with stores.reading():
        found, unreadable = readable_snapshots(stores)  # a store that is not read is said by the group (_Ls)
        if _answer:
            _answer.versions(stores, resolved or _default_catalog_path(), reversed(found))
        else:
            several = len(stores.entries) > 1  # else the store is the only one there is, and is not said on every line
            if not found:
                click.echo("No snapshots in what could be read of your stores." if _not_all_read(stores, unreadable) else "No snapshots yet.")
            rows = _table(
                [(_printable(t.pipeline), _short_hash(t.commit), _when(t.made_at), *([stores.name_of(t.path)] if several else [])) for t in reversed(found)],
                indent=0,
            )
            said = set()  # a project that doit builds has the same words at each of its snapshots, which made the list twice as long
            for taken, line in zip(reversed(found), rows):
                under = _let_through_lines(taken, "    ")
                again = bool(under) and (taken.pipeline, *under) in said
                click.echo(f"{line}  (--as-is, as above)" if again else line)
                for one in () if again else under:
                    click.echo(one)
                said.add((taken.pipeline, *under))
    if len(unreadable) == 1:
        _say.warning(unreadable[0][1])
    elif unreadable:
        lines, advice = unread_said(unreadable)
        shown = "\n".join(f"  {line}" for line in _say.first(lines))
        _say.warning(f"{_counted(len(unreadable), 'snapshot record')} cannot be read, and are not listed:\n{shown}" + (f"\n{advice}" if advice else ""))


def _echo_valued(data, facts) -> None:
    """The head of `claims show` and `tables show`: what it is, and its facts, a line each where it has them."""
    click.echo(_say.bold(str(data.ref)) + (f"   {data.name}" if data.name else ""))
    facts = [
        ("About", data.meta.get("description")), *facts, ("Made from", ", ".join(data.meta.get("depends_on") or [])),
        ("Hash", _short_hash(data.content_hash)),
    ]
    for line in _table([(what, said) for what, said in facts if said]):
        click.echo(line)


def _cell_said(value, exact: bool = True) -> str:
    """A value for a script (*exact*, every digit it is stored with) or for a person: an empty cell of a CSV is empty, as in the file."""
    from chartbook import units

    return "" if value is None else str(value) if exact else units.as_stored(value)


def _echo_values(data, most: int = 25) -> None:
    """The values of a claim or a table, or its rows, the first *most* of them."""
    if data.items:
        click.echo("")
        _echo_claim_items(data.items)
    elif data.table is not None:
        click.echo("")
        keys = data.table.keys()
        rows = [[_cell_said(data.table.rows_by_key[key].get(column), exact=False) for column in data.table.columns] for key in keys[:most]]
        for line in _table([data.table.columns, *rows]):
            click.echo(line)
        if len(keys) > most:
            click.echo(f"  and {_counted(len(keys) - most, 'more row')}")


@main.group("claims", short_help="Read, write and check the claims of a project")
def claims_group():
    """Inspect, read, write, and verify declared claims."""


@claims_group.command("show", short_help="Show a claim: its words, its values and its facts")
@click.argument("ref")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def claims_show(ref, project_dir):
    """Display a claim's body, metadata, values/table, depends_on, and hashes.

    REF is the claim: `claim/NAME`, or `PIPELINE:claim/NAME` for one of a
    dependency.
    """
    from chartbook import claims as claims_mod

    base = _project_named(project_dir)
    try:
        data = claims_mod.load(ref, project_dir=base)
    except Exception as error:  # noqa: BLE001
        raise click.ClickException(_said(error)) from None

    payload = {
        **data.meta,
        "values": data.values_for_index(),
        "table": data.table.to_index_dict() if data.table is not None else None,
    }
    if _answer:
        _answer.valued("claim", payload, _pipeline_id_here(base))
        return
    _echo_valued(data, [("Format", data.data_format)])
    click.echo("")
    click.echo(data.body)
    _echo_values(data)


@claims_group.command("get", short_help="Print one value of a claim")
@click.argument("ref")
@click.option("--as", "as_unit", default=None, help="Convert value to this unit (e.g. bps, pct, USD:B)")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def claims_get(ref, as_unit, project_dir):
    """Print a single #part value from a claim (script-friendly for shell/R/Stata).

    REF is the claim and the key of the value: `claim/NAME#KEY`.
    """
    from chartbook import claims as claims_mod

    base = _project_named(project_dir, say=False)
    try:
        cv = claims_mod.get(ref, project_dir=base)
        assert isinstance(cv, claims_mod.ClaimValue)
        if as_unit is not None:
            converted = cv.as_unit(as_unit)
            if _answer:
                _answer.one_value("claim", ref, _pipeline_id_here(base), {**cv.to_dict(), "value": converted, "unit": as_unit}, cv)
            else:
                # The bare number, for a script: the unit is the one --as named
                click.echo(str(converted))
            return
    except Exception as error:  # noqa: BLE001
        raise click.ClickException(_said(error)) from None

    if _answer:
        _answer.one_value("claim", ref, _pipeline_id_here(base), cv.to_dict(), cv)
    else:
        click.echo(_cell_said(cv.value))


def _parse_cli_set_value(raw: str):
    """Parse a CLI ``--set k=v`` value as JSON/number/bool or fallback to plain string."""

    from chartbook.claims import number_in

    text = raw.strip()
    try:
        return jsonfile.loads(text)
    except ValueError:
        number = number_in(text)  # .5, which is no JSON: as text it had no unit, bounds or sign to check
        return text if number is None else number


def _payload_in(file):
    """What the JSON file of ``--from-json`` holds. :raises ValueError: That names the file, where it is no JSON."""
    try:
        payload = jsonfile.loads(Path(file).read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"{file} is not JSON: {error}") from None
    try:
        jsonfile.in_words(payload)
    except RecursionError:  # not too deep for the reader, and so for all that comes after it
        raise ValueError(f"{file} holds lists or tables nested too deep to be read") from None
    if payload is None:  # taken for no file given, it was a write of nothing that ended well
        raise ValueError(f"{file} holds null, and no values")
    return payload


def _items_before(load, name: str, base: Path) -> dict:
    """What a claim's or table's data file holds now, for ``write --set`` to change: nothing when there is no file yet.

    A file that is there and cannot be read is refused with what is wrong
    with it, so that --set never writes over data it could not read.
    """
    try:
        return dict(load(name, project_dir=base).items)
    except FileNotFoundError:
        return {}  # no data written yet


def _data_file_of(kind: str, name: str, base: Path):
    """The data file ``claims write`` or ``tables write`` writes for *name*, to tell afterwards whether it was left as it was; None if it cannot be told."""
    from chartbook.refs import parse_asset_ref
    from chartbook.resolve import resolve

    try:
        location = resolve(parse_asset_ref(name, kind=kind), kind=kind, start_dirs=[base])
    except Exception:  # noqa: BLE001 - the write says what is wrong
        return None
    found = getattr(location, "data_path", None) if kind == "table" else getattr(location, "path", None)
    return Path(found) if found else None


def _set_into(payload: dict, sets) -> dict:
    """*payload* with each ``KEY=VALUE`` of ``--set``: a plain value set on a typed one keeps its unit and statistics."""
    import dataclasses as _dataclasses

    from chartbook.claims import ClaimValue

    for item in sets:
        if "=" not in item:
            raise ValueError(f"--set expects KEY=VALUE, got {item!r}.")
        k, v = item.split("=", 1)
        key, given = k.strip(), _parse_cli_set_value(v)
        if "." in key and key not in payload:
            # Never a key "ols.r2" made where a value in the group ols was meant

            from chartbook.missing import _quoted

            group, _, inner = key.partition(".")
            whole = f"{group}=" + jsonfile.dumps({inner: _parse_cli_set_value(v)}, default=str)
            raise ValueError(
                f"--set {key}=...: --set takes a top-level key, and {key!r} is none; a '.' is not a path into a "
                f"group. To set {inner!r} in the group {group!r}, write the whole group as JSON, "
                f"--set {_quoted(whole)} (its other values are then gone), or use --from-json."
            )
        before = payload.get(key)
        if isinstance(before, ClaimValue) and not isinstance(given, (dict, list)):
            payload[key] = _dataclasses.replace(before, value=given)
        else:
            payload[key] = given
    return payload


@claims_group.command("write", short_help="Write a claim's values to its data file")
@click.argument("name")
@click.option("--set", "sets", multiple=True, metavar="KEY=VALUE", help="Set a key=value entry (repeatable; VALUE may be JSON or plain text)")
@click.option("--from-json", "from_json", type=_Path(exists=True, dir_okay=False), default=None, help="Read payload from a JSON file (a dict of the values)")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def claims_write(name, sets, from_json, project_dir):
    """Atomically write canonical TOML data to a claim's declared data_path.

    NAME is the claim's, as chartbook.toml has it.
    """

    from chartbook import claims as claims_mod
    from chartbook.lock import _one_at_a_time

    if not sets and from_json is None:
        raise click.UsageError("Provide --from-json PATH or at least one --set KEY=VALUE.")
    if sets and from_json is not None:
        raise click.UsageError("Use either --from-json or --set, not both.")

    base = _project_named(project_dir)
    try:
        if from_json is not None:
            payload = _payload_in(from_json)
        else:
            # --set changes the keys it names and keeps the rest of the file: a plain value set on
            # an entry that has a unit or statistics keeps them (`--set peak=5.02` keeps unit "pct")
            payload = None
        data_file = _data_file_of("claim", name, base)
        with _one_at_a_time(data_file or base):  # two at once would each keep only what it set
            if payload is None:
                payload = _set_into(_items_before(claims_mod.load, name, base), sets)
            before = _stat_or_none(data_file)
            written_path = claims_mod.write(name, payload, project_dir=base)
    except Exception as error:  # noqa: BLE001
        raise click.ClickException(_said(error)) from None
    click.echo(_wrote_or_unchanged(written_path, before))
    if _answer:
        _answer.wrote("claim", name, _pipeline_id_here(base), written_path, changed=not _as_it_was(written_path, before))


def _typed_again(**instead: str) -> str:
    """The command that is running, as it was typed, but for the options in *instead*: the line to type in its place."""
    from chartbook.missing import _quoted

    context = click.get_current_context()
    words = ["chartbook", *context.command_path.split()[1:]]
    for param in context.command.params:
        name = str(param.name)
        if name == "json" or name not in instead and context.get_parameter_source(name) is not click.core.ParameterSource.COMMANDLINE:
            continue
        value = instead.get(name, context.params.get(name))
        if isinstance(param, click.Argument):
            words += [_quoted(one) for one in (value if isinstance(value, tuple) else (value,))]
        elif getattr(param, "is_flag", False):
            words.append(param.opts[0])
        else:
            for one in value if isinstance(value, tuple) else (value,):
                words += [param.opts[0], _quoted(one)]
    return " ".join(words)


def _catalog_address_said(error, pdf: bool = True) -> str:
    """What is wrong with a ``--catalog-url`` (:class:`chartbook.export_tex.CatalogAddressError`), and what to type.

    One that lacks its ``https://`` is given whole. For a folder, the lines
    that serve the catalog's site on this computer, so that the links can be
    tried: the folder that was given where a site is in it, else that of
    the catalog this machine uses, and the line that builds it where it has
    no site yet.
    """
    from chartbook._surroundings import python_to_type
    from chartbook.config import get_global_catalog_path
    from chartbook.missing import _quoted

    said = str(error) if pdf else str(error).replace(": a PDF cannot open a folder on this computer.", ".")
    if error.whole:
        return _say.then(f"{said}\nTo link to it:", _typed_again(catalog_url=error.whole))
    if " begins with " not in said:
        return said
    given = Path(error.folder).absolute() if error.folder else None
    if given is not None and given.name == "index.html":
        given = given.parent
    if given is not None and (given / "index.html").is_file():
        site, build = given, []
    else:
        site = (_default_catalog_path() or get_global_catalog_path()).absolute().parent / "docs"
        build = [] if jsonfile.is_file(site / "index.html") else ["chartbook catalog build"]
    return "\n".join((
        said,
        _say.then(
            f"To try the links before the catalog is on the web, {'build its site and ' if build else ''}serve its folder from here:",
            *build, f"{python_to_type()} -m http.server -b 127.0.0.1 -d {_quoted(site)}",
        ),
        _say.then("Then, in another terminal:", _typed_again(catalog_url="http://127.0.0.1:8000")),
    ))


@main.group("export", short_help="Write values and exhibits for another tool to read")
def export_group():
    """Write a pipeline's values and exhibits in a form another tool reads."""


@export_group.command("tex", short_help="Write the values, tables and charts of a paper as LaTeX macros")
@click.argument("output", type=_Path(dir_okay=False))
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
@click.option(
    "--relative-to", type=_Path(file_okay=False), default=None,
    help="The folder the paper is compiled from (default: the first tex_files file's, else OUTPUT's)",
)
@click.option(
    "--catalog-url", default=None,
    help="Base URL of your ChartBook catalog for clickable LaTeX links (toggle with \\cbLinkstrue / \\cbLinksfalse)",
)
@click.option(
    "--underline-links", is_flag=True,
    help="Underline each number linked to the catalog, so that a reader of the PDF sees what to click (toggle with \\cbUnderlinetrue / \\cbUnderlinefalse)",
)
def export_tex_cmd(output, project_dir, relative_to, catalog_url, underline_links):
    """Write OUTPUT, a .tex file of \\cbval, \\cbtable, \\cbchart and \\cbfigure macros a paper \\inputs.

    \b
    \\cbval{claim/fit}{r2}     a claim's or a table's value, expandable (works in \\num{...})
    \\cbvallink{claim/fit}{r2} the same value wrapped in a catalog hyperlink when --catalog-url is set
    \\cbtable{returns}        a table: \\input of its .tex, or \\includegraphics of its .pdf/.png
    \\cbchart[width=\\linewidth]{yields}   a chart's .pdf/.png (or its preview_path)
    \\cbfigure{yields}       a chart as a whole figure: caption, label, picture, note and sources
    """
    from chartbook.export_tex import CatalogAddressError, export_tex

    try:
        report = export_tex(_enclosing_project(project_dir), output, relative_to=relative_to, catalog_url=catalog_url, underline_links=underline_links)
    except CatalogAddressError as err:
        raise click.ClickException(_catalog_address_said(err)) from None
    except (ValueError, OSError) as err:
        raise click.ClickException(str(err)) from None
    for warning in report.warnings:
        _say.warning(f"{warning}")
    if getattr(report, "unchanged", False):
        click.echo(f"{_file_said(report.output)} is unchanged: {_counted(report.values, 'value')}, {_counted(report.exhibits, 'exhibit')}")
    else:
        click.echo(f"Wrote {_file_said(report.output)}: {_counted(report.values, 'value')}, {_counted(report.exhibits, 'exhibit')}")
    if _answer:
        _answer.give(
            path=report.output, changed=not getattr(report, "unchanged", False), relative_to=report.relative_to,
            value_count=report.values, exhibit_count=report.exhibits,
        )


@main.group("charts", short_help="Draw the charts written as text, and read points")
def charts_group():
    """Draw the charts that chartbook.toml writes as text, with `data` and `y`, and read a point of one."""


@charts_group.command("draw", short_help="Draw the charts written in chartbook.toml")
@click.argument("names", nargs=-1, metavar="[NAME]...")
@click.option("--style", default=None, metavar="STYLE", help='Their look, for this once: "outlook", "bright", colours such as "#1f3a5f,#b5542b", or a .toml file')
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def charts_draw(names, style, project_dir):
    """Draw each chart written with `data` and `y`, or only each NAME, as a page and as a PDF for a paper.

    `chartbook run` does it after the build, and `chartbook docs build` and `chartbook export tex` do it before they write.

    Their colours and letters are those of `chart_style` under `[project]`. To try others, name them with --style: colours alone leave the letters as they are.
    A site's colours are its project's, or else those of the settings; in a catalog, every chart has the catalog's.
    """
    from chartbook import chartstyle, shown, textcharts
    from chartbook.manifest import load_manifest

    base = _project_named(project_dir)
    try:
        manifest = load_manifest(base)
        known = textcharts.names_in(manifest)
        wanted = [name.removeprefix("chart/") for name in names]
        for name in wanted:
            if name not in known:
                scripted = name in (manifest.get("charts") or {})
                raise ValueError(
                    f"chart/{name} is drawn by a script: it has no `data` and `y` in chartbook.toml." if scripted
                    else f"chartbook.toml writes no chart {name!r}. " + (f"Those it does: {', '.join(known)}." if known else "It writes none as text, with `data` and `y`.")
                )
        look = chartstyle.read_style(style, Path.cwd(), over=chartstyle.of_project(manifest, base)) if style is not None else None
        drawn = textcharts.draw(base, list(dict.fromkeys(wanted)) or None, manifest=manifest, style=look)
        as_claims_show = list(shown.draw_again_for_a_paper([one.name for one in drawn], manifest, base, look))
    except Exception as error:  # noqa: BLE001
        for one in () if _answer or not isinstance(error, textcharts.TextChartError) else error.drawn:
            click.echo(f"{'Drew' if one.written else 'Unchanged:'} chart/{one.name}: {_file_said(one.html)}, {_file_said(one.pdf)}")
        raise click.ClickException(_said(error)) from None
    for one in drawn:
        for said in one.to_know:
            _say.warning(f"chart/{one.name}: {said}")
    if _answer:
        from chartbook._answer_results import asset_id

        _answer.give(charts=[
            {"id": asset_id(one.name, _pipeline_id_here(base) or "", "chart"), "paths": [one.html, one.pdf], "changed": bool(one.written)} for one in drawn
        ])
        return
    if not drawn:
        click.echo("No chart in chartbook.toml is written as text, with `data` and `y`.")
    for one in drawn:
        click.echo(f"{'Drew' if one.written else 'Unchanged:'} chart/{one.name}: {_file_said(one.html)}, {_file_said(one.pdf)}")
    for name, path in as_claims_show:
        click.echo(f"Drew it for the paper as {name} shows it: {_file_said(path)}")
    if look and drawn and look != chartstyle.of_project(manifest, base):
        click.echo("This look is not the project's own. To keep it, write it as `chart_style` under [project]. To go back: chartbook charts draw")


@charts_group.command("get", short_help="Print one point of a chart")
@click.argument("ref")
@click.option("--as", "as_unit", default=None, help="Convert value to this unit (e.g. bps, pct, USD:B)")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def charts_get(ref, as_unit, project_dir):
    """Print the point of a chart that REF names, such as chart/x#line/2026-12-31."""
    from chartbook import charts as charts_mod

    base = _project_named(project_dir, say=False)
    try:
        cv = charts_mod.get(ref, project_dir=base)
        changed = charts_mod.not_as_drawn(ref, base)
        said = {**cv.to_dict(), **({"value": cv.as_unit(as_unit), "unit": as_unit} if as_unit is not None else {})}
    except Exception as error:  # noqa: BLE001
        raise click.ClickException(_said(error)) from None
    if changed:
        _say.warning(f"{ref.partition('#')[0]}: {changed}")
    if _answer:
        _answer.one_value("chart", ref, _pipeline_id_here(base), said, cv)
    else:
        click.echo(str(said["value"]) if as_unit is not None else _cell_said(cv.value))


@main.group("tables", short_help="Read and write the values of tables")
def tables_group():
    """Inspect, read and write the structured data of declared tables."""


def _echo_claim_items(items, indent: str = "  ") -> None:
    from chartbook import claims as claims_mod
    from chartbook import units as units_mod
    from chartbook.assets import precision_said

    for k in sorted(items):
        item = items[k]
        if isinstance(item, claims_mod.ClaimGroup):
            click.echo(f"{indent}[{k}]")
            _echo_claim_items(item, indent + "  ")
        elif isinstance(item, claims_mod.ClaimValue):
            u = f" {item.unit}" if item.unit else ""
            click.echo(f"{indent}{k} = {units_mod.as_stored(item.value)}{u}{precision_said(vars(item))}")
        else:
            u = f" [{item.unit}]" if item.unit else ""
            click.echo(f"{indent}{k}{u} = {units_mod.as_stored(item.values)}")


@tables_group.command("show", short_help="Show a table's files, hashes and values")
@click.argument("ref")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def tables_show(ref, project_dir):
    """Display a table's files (display, data, or both), hashes, and its values or rows.

    REF is the table: `table/NAME`, or `PIPELINE:table/NAME` for one of a
    dependency.
    """
    from chartbook import tables as tables_mod

    base = _project_named(project_dir)
    try:
        data = tables_mod.load(ref, project_dir=base)
    except Exception as error:  # noqa: BLE001
        raise click.ClickException(_said(error)) from None
    payload = {
        **data.meta,
        "display_path": str(data.display_path) if data.display_path else None,
        "values": data.values_for_index(),
        "table": data.table.to_index_dict() if data.table is not None else None,
    }
    if _answer:
        _answer.valued("table", payload, _pipeline_id_here(base))
        return
    _echo_valued(data, [("Display", data.display_path and _near(data.display_path)), ("Data", data.meta.get("data_path") and _near(data.meta["data_path"]))])
    _echo_values(data)


@tables_group.command("get", short_help="Print one cell or value of a table")
@click.argument("ref")
@click.option("--as", "as_unit", default=None, help="Convert value to this unit (e.g. bps, pct, USD:B)")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def tables_get(ref, as_unit, project_dir):
    """Print one cell or value of a table, by table/x#row/column or table/x#group/value.

    REF is the table, with the cell or value after a `#`.
    """
    from chartbook import claims as claims_mod
    from chartbook import tables as tables_mod

    base = _project_named(project_dir, say=False)
    try:
        cv = tables_mod.get(ref, project_dir=base)
        if not isinstance(cv, claims_mod.ClaimValue):
            raise ValueError(f"{ref!r} is not one value. Name a cell (#row/column) or a value (#group/value).")
        if as_unit is not None:
            converted = cv.as_unit(as_unit)
            if _answer:
                _answer.one_value("table", ref, _pipeline_id_here(base), {**cv.to_dict(), "value": converted, "unit": as_unit}, cv)
            else:
                # The bare number, for a script: the unit is the one --as named
                click.echo(str(converted))
            return
    except Exception as error:  # noqa: BLE001
        raise click.ClickException(_said(error)) from None
    if _answer:
        _answer.one_value("table", ref, _pipeline_id_here(base), cv.to_dict(), cv)
    else:
        click.echo(_cell_said(cv.value))


@tables_group.command("write", short_help="Write a table's values to its data file")
@click.argument("name")
@click.option("--set", "sets", multiple=True, metavar="KEY=VALUE", help="Set a key=value entry of a .toml table (repeatable)")
@click.option("--from-json", "from_json", type=_Path(exists=True, dir_okay=False), default=None, help="Read payload from a JSON file (a mapping for .toml tables, a list of row dicts for a keyed .csv)")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def tables_write(name, sets, from_json, project_dir):
    """Atomically write a table's structured data to its declared .toml or .csv.

    NAME is the table's, as chartbook.toml has it.
    """

    from chartbook import tables as tables_mod
    from chartbook.lock import _one_at_a_time

    if not sets and from_json is None:
        raise click.UsageError("Provide --from-json PATH or at least one --set KEY=VALUE.")
    if sets and from_json is not None:
        raise click.UsageError("Use either --from-json or --set, not both.")
    base = _project_named(project_dir)
    try:
        if from_json is not None:
            payload = _payload_in(from_json)
        else:
            # As claims write: the rest of the file is kept, and a value's unit and statistics with it
            payload = None
        data_file = _data_file_of("table", name, base)
        with _one_at_a_time(data_file or base):
            if payload is None:
                payload = _set_into(_items_before(tables_mod.load, name, base), sets)
            before = _stat_or_none(data_file)
            written_path = tables_mod.write(name, payload, project_dir=base)
    except Exception as error:  # noqa: BLE001
        raise click.ClickException(_said(error)) from None
    click.echo(_wrote_or_unchanged(written_path, before))
    if _answer:
        _answer.wrote("table", name, _pipeline_id_here(base), written_path, changed=not _as_it_was(written_path, before))


@claims_group.command("check-tex", short_help="Check a paper's \\cbcheck numbers against the claims")
@click.argument("paths", nargs=-1, type=_Path(exists=True, dir_okay=False))
@click.option("--appendix", "appendices", multiple=True, type=_Path(dir_okay=False), help="Write an auto-numbered fact-checker appendix (.tex, .md, or .xlsx); may be repeated")
@click.option("--catalog-url", default=None, help="Base URL of your ChartBook catalog for clickable links in .xlsx appendices")
@click.option("--no-follow-inputs", is_flag=True, default=False, help="Check only the files given, and none they read in (\\input, \\include, \\subfile, \\import, \\subimport, \\InputIfFileExists)")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def claims_check_tex(paths, appendices, catalog_url, no_follow_inputs, project_dir):
    """Check \\cbcheck{val}{ref} citations in LaTeX files against declared claims and tables.

    PATHS are the LaTeX files; those of `tex_files` in chartbook.toml by
    default.

    The names that \\cbval, \\cbtable and \\cbchart use are checked too.
    """
    from chartbook import claims as claims_mod
    from chartbook.check import shown_file, tex_problem
    from chartbook.manifest import load_manifest

    if catalog_url is not None:  # of every kind of appendix, and before anything is read or written
        from chartbook.export_tex import CatalogAddressError, _validate_catalog_url

        try:
            _validate_catalog_url(catalog_url)
        except CatalogAddressError as err:
            raise click.ClickException(_catalog_address_said(err, pdf=False)) from None
    base = _project_named(project_dir)
    tex_files: list[Path] = [Path(p).resolve() for p in paths]
    for given, path in zip(paths, tex_files):
        kind = claims_mod.not_latex_source(path)
        if kind is not None:  # a Word file, a PDF: by its name, and one that is no text by how it begins is said where it is read
            raise click.ClickException(
                f"{given} is {kind}, and check-tex reads LaTeX source (.tex): no number in it was checked.\n"
                "A number that is not in LaTeX goes in a note, as [4.26%](cb:claim/NAME#KEY). To check the notes:\n"
                "  chartbook run --check"
            )
    if not tex_files:
        try:
            manifest = load_manifest(base_dir=base)
            patterns = (manifest.get("project") or {}).get("tex_files") or []
            if not patterns:
                raise click.UsageError("Provide one or more .tex paths, or declare [project] tex_files in chartbook.toml.")
            # And the .tex display files of its own tables, as `chartbook run --check` reads them: the same
            # citations whether or not the paper's export, through which it inputs them, is written yet
            tex_files = claims_mod.tex_scan_paths(manifest, base)
        except click.ClickException:
            raise
        except click.UsageError:
            raise
        except Exception as error:  # noqa: BLE001
            raise click.ClickException(_said(error)) from None

    tex_notes: list = []
    from chartbook.manifest import RequiresChartbookError
    from chartbook.resolve import reads_only

    try:
        macro_manifest = load_manifest(base_dir=base)
    except RequiresChartbookError as error:  # said once, and not of each number in the paper
        raise click.ClickException(_said(error)) from None
    except Exception as error:  # noqa: BLE001
        if (base / "chartbook.toml").is_file():  # nor is a manifest that cannot be read
            raise click.ClickException(_said(error)) from None
        macro_manifest = None  # .tex paths given outside a pipeline: \cbtable and \cbchart name nothing to check
    from chartbook.refs import declared_in

    with reads_only(), declared_in(base):  # a check pins nothing and puts nothing in the store
        files_read: list = []
        macros_seen: list = []
        results = claims_mod.check_tex_files(tex_files, base, follow_inputs=not no_follow_inputs, notes=tex_notes, read=files_read)
        # \cbval, \cbtable and \cbchart that name nothing: only pdflatex would say so
        old_values: list = []
        macro_problems = claims_mod.check_tex_macros(
            tex_files, base, macro_manifest, follow_inputs=not no_follow_inputs, stale=old_values, seen=macros_seen
        ) if macro_manifest is not None else []
        macro_problems += old_values
    # An \input not read (an export not written yet) fails nothing: said, its citations unchecked
    writing = {Path(a).resolve() for a in appendices}  # an appendix this very check writes, below, is no file to note
    builds = bool(macro_manifest and (macro_manifest.get("scripts") or {}).get("build"))
    # The files that a build has not written yet are one note, with the line that builds; --json has each
    for said, each in claims_mod.notes_said([note for note in tex_notes if note.target not in writing], base, builds=builds):
        if _answer:
            _answer.warn(each)
        else:
            _say.note(said)
    from chartbook.replacing import write_whole

    for appendix_path in appendices:
        out = Path(appendix_path)
        suffix = out.suffix.lower()
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            if suffix == ".xlsx":
                from chartbook.factcheck_xlsx import write_factcheck_xlsx

                write_factcheck_xlsx(out, results, base_dir=base, tex_files=tex_files, catalog_url=catalog_url, macro_problems=macro_problems)
            else:
                # A .tex appendix is \input into the paper, so it is LaTeX; any other file gets Markdown
                render = claims_mod.render_tex_appendix_latex if suffix == ".tex" else claims_mod.render_tex_appendix
                write_whole(out, render(results, base_dir=base).encode("utf-8"))
        except ValueError as error:
            raise click.ClickException(_said(error)) from None
        except OSError as error:
            raise click.ClickException(f"{appendix_path} cannot be written: {_said(error)}") from None

    failures = [r for r in results if not r.ok]
    # A file that holds nothing to check is no pass. Typed here to be checked, it fails; the paper that
    # chartbook.toml names may have no citation yet, and that is said and no failure
    nothing = None
    refused = False
    if not results and not macro_problems:
        names = ", ".join(shown_file(one, Path.cwd()) for one in tex_files)
        holds = "holds" if len(tex_files) == 1 else "hold"
        if macros_seen:
            others = "its 1 other macro was" if len(macros_seen) == 1 else f"its {len(macros_seen)} other macros were"
            nothing = f"{names} {holds} no \\cbcheck citation; {others} checked ({', '.join(sorted({one.split('{')[0].split('[')[0].strip() for one in macros_seen}))})."
        else:
            nothing = f"{names} {holds} no \\cbcheck citation: nothing was checked."
            refused = bool(paths)
    if _answer:
        _answer.citations(results, macro_problems, appendices, files_read, nothing, refused)
    else:
        for r in results:
            try:
                rel = r.hit.file.relative_to(base).as_posix()
            except ValueError:
                rel = str(r.hit.file)
            cited = f"{rel}:{r.hit.line}: \\cbcheck{{{r.hit.written}}}{{{r.hit.raw_ref}}}"
            said = tex_problem(r).format(base)  # as `chartbook run --check` and `chartbook audit` say it
            if not r.ok:
                click.echo(f"FAIL {said}")
            # What is worth saying of a citation that holds is a warning, and no failure
            for said in r.warnings:
                _say.warning(f"{cited}: {said}")
        for m in macro_problems:
            try:
                rel = m.file.relative_to(base).as_posix()
            except ValueError:
                rel = str(m.file)
            click.echo(f"FAIL {rel}:{m.line}: {m.written}: {m.message}")
        if macro_problems:
            click.echo(f"\n{_counted(len(macro_problems), 'other macro')} of the paper {'is' if len(macro_problems) == 1 else 'are'} wrong.", err=True)
        if nothing is not None:
            click.echo(nothing, err=refused)
        elif not results:
            pass  # no citation, and macros that are wrong: said above
        elif not failures:
            unchecked = sum(1 for r in results if r.unchecked)
            whys = sorted({r.unchecked_why or "not pinned yet" for r in results if r.unchecked})
            # No "OK" over a paper whose other macros are wrong: the citations hold, and the check fails
            click.echo(
                ("" if macro_problems else f"{_say.good('OK')}: ") + f"{_counted(len(results) - unchecked, chr(92) + 'cbcheck citation')} verified"
                + (f", {unchecked} not checked ({'; '.join(whys)})." if unchecked else ".")
            )
        else:
            unread = [r for r in failures if not r.hit.written and not r.hit.raw_ref]  # a file, and no citation
            missing = [r for r in unread if not r.hit.not_latex]
            if missing:
                click.echo(f"\n{_counted(len(missing), 'file')} that the paper reads in {'is' if len(missing) == 1 else 'are'} not there.", err=True)
            if len(failures) > len(unread):
                click.echo(
                    f"\n{len(failures) - len(unread)} of {_counted(len(results) - len(unread), chr(92) + 'cbcheck citation')} failed.", err=True
                )
    if failures or macro_problems or refused:
        raise SystemExit(1)


@claims_group.command("unlinked", short_help="List the numbers typed without a link beside a cited value")
@click.argument("paths", nargs=-1, type=_Path(exists=True, dir_okay=False))
@click.option("--all", "every", is_flag=True, default=False, help="List every number typed without a link, beside a cited value or not")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def claims_unlinked(paths, every, project_dir):
    """List the numbers that are typed and not linked, and sit beside a cited value.

    A number is checked only where it is linked. One typed again without
    its link, in a title or a caption, goes stale unseen. This reads what
    `chartbook run --check` reads: the claims' text, the notes and pages,
    and the LaTeX files with what they read in; or only PATHS. It lists
    each number that a citation in its file writes too, also with the other
    sign ("fell by 12.2%" and -12.2%), or that has its unit and is within 5%
    of its value. It is a report, and fails nothing.
    """
    from chartbook import units, unlinked
    from chartbook.check import Problem, shown_file
    from chartbook.manifest import load_manifest

    base = _enclosing_project(project_dir)
    try:
        report = unlinked.find(load_manifest(base_dir=base), base, only=[Path(one) for one in paths], every=every)
    except Exception as error:  # noqa: BLE001
        raise click.ClickException(_said(error)) from None
    here = Path.cwd()
    for one in report.unread:
        _say.warning(f"{shown_file(one, here)} cannot be read, so its numbers are not listed.")
    if report.no_value:
        from chartbook.run import in_its_folder

        _say.warning(
            f"{_counted(report.no_value, 'citation')} {'has' if report.no_value == 1 else 'have'} no stored value, so no number is set beside "
            f"{'it' if report.no_value == 1 else 'them'}.\n" + "".join(f"  {why}\n" for why in _say.first(report.why_no_value, 3))
            + f"To see each:\n  chartbook run --check{in_its_folder(base)}"
        )
    if _answer:
        _answer.unlinked(report)
        return
    for one in report.numbers:
        said = " ".join(one.typed.split())  # its unit may be on the next line
        alike = [] if one.beside is None else [(one.beside, one.matches), *one.also]
        for number, (cited, matches) in enumerate(alike[:3]):
            stored = f"{units.as_stored(cited.stored_value)} {cited.stored_unit or ''}".strip()
            said += f"{'; ' if number else ': '}{'matches' if matches else 'differs from'} {cited.ref.removeprefix(report.own + ':')}, now {stored}"
            if cited.line is not None:
                linked = "" if cited.file == one.file else f" of {shown_file(cited.file, here)}"
                scale = f" with ?scale={cited.query['scale']}" if cited.query and "scale" in cited.query else ""
                sign = f" as {' '.join(cited.written.split())}, with the other sign" if one.other_sign else ""
                said += f" (linked on line {cited.line}{linked}{scale}{sign})"
        if alike[3:]:
            said += f"; and {len(alike) - 3} more written the same"
        click.echo(Problem(one.file, one.table, one.field, said, line=one.line, text_line=one.text_line).format(here))
    beside = [one for one in report.numbers if one.beside is not None]
    read = f"({_counted(len(report.files), 'file')} read, {_counted(report.cited, 'cited number')})"
    if not report.numbers:
        click.echo(f"No number {'is typed without a link' if every else 'typed without a link sits beside a cited value'} {read}.")
        return
    click.echo("")
    differ = sum(1 for one in beside if not one.matches)
    said = f"{len(beside)} beside a cited value" if every else "beside a cited value"
    click.echo(f"{_counted(len(report.numbers), 'number')} typed without a link{', ' if every else ' '}{said}: {differ or 'none'} {'differ' if differ > 1 else 'differs'} from it {read}.")
    if beside:
        click.echo("Where one is meant to be the cited value, link it as the citation is linked: the check then names it when it goes stale.")


def _audit_command(*arguments):
    """The body of ``chartbook audit`` and ``chartbook claims audit``, read as a check reads: nothing pinned, nothing put in the store."""
    from chartbook.refs import declared_in
    from chartbook.resolve import reads_only

    # A name with no kind is said with the kinds the pipeline declares it as
    with reads_only(), declared_in(_enclosing_project(arguments[-1], say=False)):
        _audit_command_body(*arguments)


def _others_in_the_catalog() -> tuple:
    """For `audit --impact`: every pipeline of this computer's catalog, by the index of its newest snapshot.

    What the catalog's site draws its lineage from, read as `chartbook ls`
    reads it. Nothing is made: where there is no catalog yet, or it or a
    store cannot be read, the answer is of the project alone, and says so.

    :returns: The catalog's path, or None and why it was not read; and a
        :class:`chartbook.audit.Elsewhere` for each pipeline, which says
        why where its newest snapshot has no index that can be read.
    """
    from chartbook import audit as audit_mod
    from chartbook import snapshot
    from chartbook.manifest import load_manifest
    from chartbook.store import StoreError

    try:
        path = _default_catalog_path()
    except click.ClickException as error:
        # The settings that name it are faulty, or a folder is in its place: not "none yet"
        return None, f"the catalog cannot be read ({_say.paths_near(error.message).rstrip('.')})", []
    if path is None:
        return None, "there is no catalog on this computer yet", []
    found = []
    try:
        manifest = load_manifest(base_dir=path.parent)
        if manifest["project"]["type"] != "catalog":
            return None, f"{_near(path)} is no catalog", []
        store, newest = _newest_stored(manifest)
        since: dict = {}
        for taken in (manifest.get("_snapshots") or ([],))[0]:
            since[taken.pipeline] = min(taken.made_at, since.get(taken.pipeline, taken.made_at))
        with store.reading() if store is not None else contextlib.nullcontext():
            for pipeline_id, taken in sorted(newest.items()):
                if taken is None:
                    continue
                records, why = _index_once(taken, store)
                made_in = (taken.first_commit, taken.subdirectory) if taken.first_commit else ()
                name = store.name_of(taken.path) if hasattr(store, "name_of") else None
                if why == snapshot.INDEX_NOT_READ:
                    why += f" in store {name or _said(store)}"  # as `chartbook ls` says it: which store to look at
                found.append(audit_mod.Elsewhere(pipeline_id, taken.commit, taken.made_at, name, () if why else records, why or "", made_in, since.get(pipeline_id, "")))
    except (StoreError, ValueError, OSError) as error:
        return None, f"the catalog {_near(path)} cannot be read ({_said(error)})", []
    return path, "", found


def _impact_from_anywhere(ref: str, elsewhere, command: str) -> str:
    """What ends the error of `audit --impact KIND/NAME` typed outside a project: the line to type with a full ID, which the catalog answers.

    The pipelines whose newest snapshot has an asset of that kind and name
    are named, three at most; else the line is written with ``PIPELINE``.
    """
    from chartbook.missing import _quoted
    from chartbook.refs import parse_asset_ref

    local = ref if "/" in ref and ":" not in ref else "KIND/NAME"
    found = []
    for other in elsewhere:
        for record in other.records:
            if not isinstance(record, dict) or record.get("pipeline") != other.pipeline or record.get("publish") is False:
                continue
            try:
                shown = parse_asset_ref(record["id"]).explicit_str()
            except (KeyError, TypeError, ValueError):
                continue
            if shown == f"{other.pipeline}:{local}":
                found.append(shown)
    lines = [f"  {command} {_quoted(one)}" for one in sorted(found)[:3]] or [f"  {command} PIPELINE:{local}"]
    return "\n".join(["\nOf an asset named with its pipeline, the catalog answers from any folder:", *lines])


def _audit_command_body(
    every_kind,
    ref,
    impact_ref,
    run_verifiers,
    auditor_names,
    auditor_opts,
    policy_path,
    allow_untracked,
    project_dir,
):
    """The body of ``chartbook audit`` (any kind) and ``chartbook claims audit`` (claims)."""
    from chartbook import audit as audit_mod
    from chartbook import config
    from chartbook.manifest import load_manifest

    base = _enclosing_project(project_dir)

    if impact_ref is not None:
        from chartbook.refs import parse_asset_ref

        command = "chartbook audit --impact" if every_kind else "chartbook claims audit --impact"
        # Outside any project the catalog answers alone, for an asset named with its pipeline: its owner on another computer asks this
        outside = project_dir is None and _in_no_project()
        try:
            full = outside and not parse_asset_ref(impact_ref).is_local
        except ValueError:
            full = False
        catalog, not_read, elsewhere = _others_in_the_catalog()
        if full and catalog is None:
            raise click.ClickException(f"No chartbook.toml in this folder, and the catalog's pipelines cannot be looked at: {not_read}.")
        try:
            imp = audit_mod.impact_analysis(None if full else base, impact_ref, command=command, elsewhere=elsewhere)
        except Exception as error:  # noqa: BLE001
            raise click.ClickException(_said(error) + (_impact_from_anywhere(impact_ref, elsewhere, command) if outside and not full else "")) from None
        imp.catalog, imp.catalog_not_read = str(catalog) if catalog is not None else None, not_read
        if full:
            imp.no_project = "there is no chartbook.toml in this folder"
        if _answer:
            _answer.warn([
                *([f"No project was looked at: {imp.no_project}."] if full else ()),
                *([f"Other pipelines were not looked at: {not_read}."] if catalog is None else imp.not_looked_at),
            ])
            _answer.impact(imp.to_dict(), base)
        else:
            click.echo(audit_mod.format_impact_report(imp))
        return

    # Parse --auditor-opt entries
    parsed_opts: dict[str, dict[str, str]] = {}
    for raw_opt in auditor_opts:
        if "=" not in raw_opt:
            raise click.UsageError(f"--auditor-opt expects [AUDITOR.]KEY=VALUE, got {raw_opt!r}.")
        lhs, val = raw_opt.split("=", 1)
        if "." in lhs:
            aname, key = lhs.split(".", 1)
            parsed_opts.setdefault(aname.strip(), {})[key.strip()] = val
        elif len(auditor_names) == 1:
            parsed_opts.setdefault(auditor_names[0], {})[lhs.strip()] = val
        else:
            raise click.UsageError(
                f"--auditor-opt {raw_opt!r} must be prefixed with AUDITOR.KEY=VALUE when multiple or zero --auditor flags are passed."
            )
    not_run = [name for name in parsed_opts if name not in {*auditor_names, *config.configured_auditors()[0]}]
    if not_run:
        raise click.UsageError(f"--auditor-opt is for {not_run[0]!r}, an auditor that is not run. To run it: --auditor {not_run[0]}")

    try:
        manifest = load_manifest(base_dir=base)
        active_policy, _ = _resolve_active_policy(manifest, base, policy_path)
    except Exception as error:  # noqa: BLE001
        raise click.ClickException(_said(error)) from None

    # Interactive trust check for --run-verifiers matching `chartbook run` (scans all 8 merged asset kinds!)
    if run_verifiers and not config.untrusted_source() and config.trust_of(base) != "run":
        if _can_ask():
            from chartbook.refs import KIND_TABLES

            cmds = []
            for section in KIND_TABLES.values():
                for aname, entry in sorted((manifest.get(section) or {}).items()):
                    if not isinstance(entry, dict):
                        continue
                    for vspec in (entry.get("verified_by") or ()):
                        if isinstance(vspec, dict):
                            t, lbl = audit_mod.verifier_label(vspec)
                            cmds.append(f"  [{t}] {lbl} ({section}.{aname})")
            if cmds:
                click.echo(f"{base} is not yet trusted to run code. Verifiers to execute:", err=True)
                for line in cmds:
                    click.echo(line, err=True)
                if _confirm("Trust this folder to run verifiers and code (level = run)?", default=False):
                    config.record_trust(base, "run", id=manifest["project"].get("id"))

    try:
        report = (audit_mod.audit_assets if every_kind else audit_mod.audit_claims)(
            base,
            target=ref,
            policy=active_policy,
            run_verifiers=run_verifiers,
            auditors=list(auditor_names),
            auditor_options=parsed_opts,
            allow_untracked=allow_untracked,
        )
    except audit_mod.VerifierTrustError as error:
        _say.error(_said(error))
        raise SystemExit(1)
    except Exception as error:  # noqa: BLE001
        raise click.ClickException(_said(error)) from None

    report.versions_apart = audit_mod.versions_apart(report, base)
    if _answer:
        _answer.audited(report.to_dict(), lambda keys: _to_move_forward(keys, base))
    else:
        click.echo(audit_mod.format_audit_report(report, _in_its_folder(base), _say.columns()))

    # What it prints as FAILED fails: a check, a pin, a locked output or a policy's rule. An asset nobody has
    # reviewed fails nothing, unless a policy asks for its review
    if not report.ok:
        raise SystemExit(1)


def _audit_fails_by_itself(context, _option, typed):
    """``--check``, which the audit took before 0.9.0, is refused with what to type: the audit exits 1 by itself now."""
    if typed:
        raise click.UsageError(
            f"`{context.command_path}` exits 1 by itself where it fails, since 0.9.0: type it without --check.", context
        )


@claims_group.command("audit", short_help="Check where claims come from, or what one feeds")
@click.argument("ref", required=False, default=None)
@click.option(
    "--impact",
    "impact_ref",
    default=None,
    metavar="ASSET_REF",
    help="List what depends on ASSET_REF, directly or through another asset (depends_on, cb: links, \\cbcheck): here, and in the catalog's other pipelines",
)
@click.option(
    "--run-verifiers",
    is_flag=True,
    default=False,
    help="Execute local verified_by test/proof hooks (requires trust level 'run')",
)
@click.option(
    "--auditor",
    "auditor_names",
    multiple=True,
    metavar="NAME",
    help="Run an installed chartbook.auditors plugin by name (repeatable)",
)
@click.option(
    "--auditor-opt",
    "auditor_opts",
    multiple=True,
    metavar="AUDITOR.KEY=VALUE",
    help="Pass KEY=VALUE option to an auditor plugin (use AUDITOR.KEY=VALUE or KEY=VALUE)",
)
@click.option("--policy", "policy_path", type=_Path(exists=True, dir_okay=False), default=None, help="Override [policy] from a TOML file")
@click.option("--check", is_flag=True, hidden=True, expose_value=False, callback=_audit_fails_by_itself)
@click.option("--allow-untracked", is_flag=True, default=False, help="Allow git-untracked claim and table data files (and included manifests) while drafting")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline or catalog")
def claims_audit(
    ref,
    impact_ref,
    run_verifiers,
    auditor_names,
    auditor_opts,
    policy_path,
    allow_untracked,
    project_dir,
):
    """Check where claims come from, or list what depends on one asset.

    REF is the claim; every claim by default.

    `chartbook audit` does the same for tables too, and for any asset that
    you name. --impact lists what depends on an asset, here and in the
    catalog's other pipelines.

    Exits 1 where a check, a pin, a locked output or a rule of the policy fails.
    """
    _audit_command(False, ref, impact_ref, run_verifiers, auditor_names, auditor_opts, policy_path, allow_untracked, project_dir)


@main.command("audit", short_help="Check where claims and tables come from")
@click.argument("ref", required=False, default=None, metavar="[KIND/NAME]")
@click.option(
    "--impact",
    "impact_ref",
    default=None,
    metavar="ASSET_REF",
    help="List what depends on ASSET_REF, directly or through another asset (depends_on, cb: links, \\cbcheck): here, and in the catalog's other pipelines",
)
@click.option(
    "--run-verifiers",
    is_flag=True,
    default=False,
    help="Execute local verified_by test/proof hooks (requires trust level 'run')",
)
@click.option(
    "--auditor",
    "auditor_names",
    multiple=True,
    metavar="NAME",
    help="Run an installed chartbook.auditors plugin by name (repeatable)",
)
@click.option(
    "--auditor-opt",
    "auditor_opts",
    multiple=True,
    metavar="AUDITOR.KEY=VALUE",
    help="Pass KEY=VALUE option to an auditor plugin (use AUDITOR.KEY=VALUE or KEY=VALUE)",
)
@click.option("--policy", "policy_path", type=_Path(exists=True, dir_okay=False), default=None, help="Override [policy] from a TOML file")
@click.option("--check", is_flag=True, hidden=True, expose_value=False, callback=_audit_fails_by_itself)
@click.option("--allow-untracked", is_flag=True, default=False, help="Allow git-untracked claim and table data files (and included manifests) while drafting")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline or catalog")
def audit_cmd(
    ref,
    impact_ref,
    run_verifiers,
    auditor_names,
    auditor_opts,
    policy_path,
    allow_untracked,
    project_dir,
):
    """Audit one asset's pedigree (claim/x, table/y, dataframe/z, ...), or every claim and table.

    Checks reviews, licenses, verifiers, \\cbcheck citations and policies across
    what the asset rests on; --impact lists what rests on it instead: this
    project's assets and its paper's citations, and then the assets of the
    other pipelines in your catalog, by the newest snapshot of each. What a
    pipeline changed since its snapshot, and what its paper cites, is not
    known from here. Outside any project, --impact PIPELINE:KIND/NAME
    answers from the catalog alone.

    Exits 1 where a check, a pin, a locked output or a rule of the policy
    fails, which the first line of the report says. An asset that nobody
    has reviewed fails nothing, unless a policy asks for its review.
    """
    _audit_command(True, ref, impact_ref, run_verifiers, auditor_names, auditor_opts, policy_path, allow_untracked, project_dir)


@main.group("review", short_help="Record reviews, and list what is left to review")
def review_group():
    """Record who reviewed an asset and what they found, and list what is left to review.

    How the reviews of each asset stand is in `chartbook audit`.
    """


@review_group.command("add", short_help="Record a review of an asset, or go through all that is left to review")
@click.argument("asset_ref", required=False)
@click.option(
    "--scope",
    default=None,
    metavar="[method|text]",
    help="What was reviewed. 'method': how it is made, so the review stands when the data is refreshed. 'text': what is written, "
    "the numbers typed in it too, so it is out of date once a word or a number of it changes. Asked for of a claim, which has both",
)
@click.option(
    "--file",
    "file_path",
    type=_Path(dir_okay=False),
    default=None,
    help="Review TOML file to append to (default: ./reviews/<asset>.toml)",
)
@click.option(
    "--set",
    "set_strings",
    multiple=True,
    metavar="KEY=VALUE",
    help="Add a free-form string field (repeatable)",
)
@click.option(
    "--set-toml",
    "set_toml",
    multiple=True,
    metavar="KEY=TOML_LITERAL",
    help="Add a free-form TOML-typed field, e.g. score=95 or tags=[\"ivv\"] (repeatable)",
)
@click.option(
    "--verdict",
    default=None,
    metavar="WORD",
    help="What the reviewer found: approved, rejected, or a word of your own. Every review has one; asked for with no ASSET_REF",
)
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def review_add(asset_ref, scope, file_path, set_strings, set_toml, verdict, project_dir):
    """Record a review of ASSET_REF: who looked at it, and what they found.

    With no ASSET_REF, at a terminal, it goes through what is left to review (`chartbook review ls`): it shows
    each, and asks you to approve, reject or skip it. Each answer is written at once, so you can quit at any time.
    --scope method or text goes through those alone. What a rule asks of a role, a lead's approval or a
    sign-off, is shown to who has it: --set role=NAME.

    ASSET_REF names an asset, or one of the pipeline's dependencies: a review of the whole dependency at the
    commit chartbook.lock pins, which vouches for every asset of it.

    A claim takes two kinds of review, of its method and of its text, so --scope says which. Any other asset
    takes one: a note and a file are text; a dataframe, a table, a chart, a model and a notebook have a method.

    A review says who it is by and what they found. --verdict is required. The reviewer is the name git has
    for you (`git config user.name`), unless --set reviewer=NAME names another. What is typed at a terminal is
    marked reviewer_type = "human"; what a script or an agent records is marked "ai", and it names itself,
    never the person that git names.

    \b
    Examples:
        chartbook review add
        chartbook review add table/fit --verdict approved
        chartbook review add claim/peak --scope text --verdict rejected --set note="May is a preliminary figure"
        chartbook review add acme/rates --verdict approved --set reviewer=agent --set reviewer_type=ai
    """
    from chartbook import config
    from chartbook import reviews as reviews_mod
    from chartbook import tomlfile
    from chartbook.missing import _quoted

    typed_folder, typed_file = project_dir, file_path
    base = _enclosing_project(project_dir)
    if file_path is not None and not Path(file_path).is_absolute():
        # Named from the current folder, as every other file a command is given
        file_path = str(Path.cwd() / file_path)
    extra: dict = {}
    for raw in set_strings:
        if "=" not in raw:
            raise click.UsageError(f"--set expects KEY=VALUE, got {raw!r}.")
        k, v = raw.split("=", 1)
        extra[k.strip()] = v
    for raw in set_toml:
        if "=" not in raw:
            raise click.UsageError(f"--set-toml expects KEY=TOML_LITERAL, got {raw!r}.")
        k, v = raw.split("=", 1)
        key = k.strip()
        try:
            parsed = tomlfile.loads(f"v = {v}\n")
        except Exception as err:  # noqa: BLE001
            raise click.UsageError(f"--set-toml {raw!r}: invalid TOML literal: {err}") from None
        extra[key] = parsed["v"]

    def to_type(*more: str, scope=scope, but: str = "") -> str:
        """The command as it was typed, with *more* and without the field *but*: one line that can be pasted."""
        words = ["chartbook", "review", "add", *([asset_ref] if asset_ref else [])]
        words += ["--scope", scope] if scope else []
        words += ["--file", str(typed_file)] if typed_file else []
        words += [word for raw in set_strings if not but or raw.partition("=")[0].strip() != but for word in ("--set", raw)]
        words += [word for raw in set_toml for word in ("--set-toml", raw)]
        words += ["--project-dir", str(typed_folder)] if typed_folder else []
        return "  " + " ".join(_quoted(word) for word in [*words, *more])

    def refused(error: Exception) -> click.ClickException:
        """What *error* says; of a claim with no --scope, the line as it was typed, once with each."""
        if not isinstance(error, reviews_mod.WhichScope):
            return click.ClickException(_said(error))
        found = [*([] if "verdict" in extra and verdict is None else ["--verdict", verdict or "approved"]), *who]
        return click.ClickException("\n".join([reviews_mod.which_scope(asset_ref), *(to_type(*found, scope=word) for word in error.words)]))

    def asked_for(what: str) -> click.ClickException:
        """What the review lacks, unless its asset is no asset, its --scope is not said or its date is no date: that is said first, since the line to type has them again."""
        try:
            if asset_ref:
                reviews_mod.check_target(base, asset_ref, scope, extra.get("reviewed_at"))
        except Exception as error:  # noqa: BLE001
            return refused(error)
        return click.ClickException(what)

    a_person = _can_ask()
    named = isinstance(extra.get("reviewer"), str) and extra["reviewer"].strip()
    gits = config.get_person_name(base) if not (named and a_person) else None
    name = None if named else gits
    # What a line to type has too where nobody says who reviews: every refusal below prints a line that is accepted
    who = [] if named or (name and a_person) else ["--set", "reviewer=NAME", *([] if a_person or "reviewer_type" in extra else ["--set", "reviewer_type=ai"])]
    todo = None
    if asset_ref is None:
        if verdict is not None or "verdict" in extra:
            raise click.UsageError("A verdict is of one asset. Name it, or leave out the verdict to be asked for each: `chartbook review add`.")
        if scope not in (None, *reviews_mod.WORDS):
            raise click.UsageError(f"--scope is `method` or `text`, not {scope!r}.")
        todo = _left_to_review(base, scope, ask=a_person and _answer is None)
    elif verdict is not None:
        if "verdict" in extra and extra["verdict"] != verdict:
            raise click.UsageError(f"--verdict {verdict} and --set verdict={extra['verdict']} say two things: give one.")
        extra["verdict"] = verdict
    if asset_ref is not None and not (isinstance(extra.get("verdict"), str) and extra["verdict"].strip()):
        raise asked_for(
            "A review says what its reviewer found, and this one has no verdict. Give one:\n"
            + to_type("--verdict", "approved", *who)
            + "\n`--verdict rejected`, or a word of your own, says otherwise."
        )
    if not str(extra.get("reviewer_type") or "").strip():
        extra.pop("reviewer_type", None)  # a word that is empty says nothing, and a review with none is read as a person's
    if not a_person and str(extra.get("reviewer_type")).strip().casefold() == "human":
        raise asked_for("A person's review is typed at a terminal, and nobody is at one here. Say who reviews: `--set reviewer_type=ai`.")
    is_gits = named and gits and " ".join(named.split()).casefold() == " ".join(gits.split()).casefold()
    if is_gits or (named and not a_person and reviews_mod.a_person_reviews_as(base, named)):
        given = ["--verdict", extra["verdict"]] if verdict is not None else []
        ai = [] if "reviewer_type" in extra else ["--set", "reviewer_type=ai"]
        whose = "is who git says works here" if is_gits else "is a person who reviews here"
        raise asked_for(
            f"{named} {whose}, and a person's review is typed at a terminal. Name who reviews:\n"
            + to_type(*given, "--set", "reviewer=NAME", *ai, but="reviewer")
        )
    if who:
        why = "Git's name here is a person's, and nobody is at a terminal." if name else "A review says who it is by, and git has no name for you here (`git config user.name`)."
        raise asked_for(f"{why} Name the reviewer:\n" + to_type(*(["--verdict", extra["verdict"]] if verdict is not None else []), *who))
    if not named:
        extra["reviewer"] = name
    extra.setdefault("reviewer_type", "human" if a_person else "ai")  # what is typed by hand is a person's
    first = [key for key in ("reviewer", "reviewer_type", "role", "verdict") if key in extra]
    extra = {**{key: extra[key] for key in first}, **{key: value for key, value in extra.items() if key not in first}}
    if todo is not None:
        _review_one_by_one(base, *todo, extra, file_path, _in_its_folder(base))
        return

    try:
        entry = reviews_mod.add_review(
            base,
            asset_ref,
            scope=scope,
            file_path=file_path,
            extra_fields=extra,
        )
    except Exception as error:  # noqa: BLE001
        raise refused(error) from None

    if not getattr(entry, "already", False):
        for said in reviews_mod.misspelled(extra):
            _say.warning(f"{said[:1].upper()}{said[1:]}" if said.startswith("'") else said)
    # The file as this folder sees it: relative to it when inside it, and quoted where it has a space
    where = _file_said(base / entry.source_path) if not Path(entry.source_path).is_absolute() else _file_said(entry.source_path)
    if getattr(entry, "already", False):
        click.echo(
            f"This review of {entry.asset} is in {where} already. Nothing was written."
        )
    elif entry.scope == reviews_mod.PIPELINE_SCOPE:
        click.echo(
            f"Added a review of all of {entry.asset}, at commit {_short_hash(entry.target_hash.partition('@')[0])}: {where}"
        )
    else:
        if scope is not None and scope != entry.scope:
            click.echo(f"`--scope {scope}` is `--scope {entry.scope}` since ChartBook {reviews_mod.SINCE}.", err=True)
        of = {"file": "", "method": "the method of ", "text": "the text of "}[reviews_mod.called(entry.scope, reviews_mod.kind_in(entry.asset))]
        click.echo(f"Added a review of {of}{entry.asset}: {where}")
        role = None if "role" in extra else _role_still_asked(base, entry)
        if role is not None:
            _say.to_type(f"A rule asks for this review as {role}, and yours names no role. If that is you:", to_type(
                *(["--verdict", extra["verdict"]] if verdict is not None else []), "--set", f"role={role}", scope=entry.scope,
            ).strip())
    if entry.raised is not None:
        click.echo(reviews_mod.raised_said(entry.raised, "chartbook.toml"))
    if _answer:
        _answer.give(
            id=entry.asset, review=entry.id, scope=entry.scope, target_hash=entry.target_hash,
            path=base / entry.source_path, changed=not getattr(entry, "already", False),
            requires_chartbook=entry.raised.now if entry.raised is not None and entry.raised.written else None,
        )


def _role_still_asked(base, entry):
    """The role that a rule of the policy asks a review like *entry* of, and that no review has yet; None where no rule does."""
    from chartbook import reviews as reviews_mod
    from chartbook import to_review
    from chartbook.check import active_policy
    from chartbook.manifest import load_manifest

    try:
        rules = (active_policy(load_manifest(base))[0] or {}).get("reviews") or ()
    except (OSError, ValueError):  # the review is written; the audit says what is wrong with this computer's catalog
        return None
    kind = reviews_mod.kind_in(entry.asset)
    if not reviews_mod.approves(entry.fields.get("verdict")) or not any(
        to_review.role_asked(rule) and rule["scope"] == entry.scope and kind in (rule.get("kinds") or ()) for rule in rules
    ):
        return None
    todo = to_review.of_a_project(base)[3]
    return next((item.role for item in todo if (item.asset, item.scope) == (entry.asset, entry.scope) and item.role), None)


def _left_to_review(base, scope, ask: bool) -> tuple:
    """What ``chartbook review add`` with no asset goes through: the pipeline, how each asset stands, and the reviews to give; of *scope* alone where that is named.

    Where nobody can be asked (*ask*), the list is said and nothing is recorded: a review is one person's answer about one thing.
    """
    from chartbook import audit as audit_mod
    from chartbook import to_review

    try:
        root, assets, problems, todo = to_review.of_a_project(base)
    except (FileNotFoundError, ValueError, OSError) as error:
        raise click.ClickException(_said(error)) from None
    todo = [item for item in todo if scope in (None, item.scope)]
    if ask:
        return root, assets, todo
    if _answer:
        _answer.nobody_to_ask(root, todo)
    else:
        click.echo(audit_mod.format_reviews(root, assets, todo, problems, wide=_say.columns(), how=False, who=to_review.NAME_YOURSELF))
    raise click.ClickException("Nobody is at a terminal to ask. A review is recorded one at a time:\n  chartbook review add ASSET --scope SCOPE --verdict VERDICT")


def _review_one_by_one(base, root, assets, todo, extra, file_path, there: str) -> None:
    """Show each review that the person at the terminal can give, and ask for its verdict; each answer is written before the next is asked for.

    Those that a rule asks of a role are theirs only where they say that they
    have it (``--set role=lead``): nobody signs a document by pressing `a`
    once more.
    """
    from chartbook import reviews as reviews_mod
    from chartbook import to_review

    open_ones = [item for item in todo if item.is_for(extra)]
    mine = [item for item in open_ones if item.role == extra.get("role")] or [item for item in open_ones if item.role is None]
    left = to_review.waiting_said([item for item in todo if item not in mine], root, there, extra)
    if not mine:
        if not todo and not any(of.holds for of in assets):
            left = [line for line, _ in to_review.to_begin(root, assets, there)]
        click.echo("\n".join(left or ["Nothing to review."]))
        return
    summaries = {of.asset_id: of for of in assets}
    answers, entries, stopped = [], [], None
    there_were = [name for name in ("chartbook.toml", "chartbook.lock") if (base / name).is_file()]
    for at, item in enumerate(mine, start=1):
        if at > 1:
            click.echo("")
        try:
            answer, entry = _review_this(base, root, summaries, item, f"[{at} of {len(mine)}]", extra, file_path, there_were)
        except click.ClickException as error:  # a file of the project went meanwhile: what is recorded already is said first
            stopped = error
            break
        if answer == "q":
            break
        answers.append(answer)
        entries += [entry] if entry is not None else []
    if stopped is not None and not entries:
        raise stopped
    click.echo("")
    counts = [f"{answers.count(key)} {what}" for key, what in (("a", "approved"), ("r", "rejected"), ("s", "skipped")) if key in answers]
    click.echo(f"{', '.join(counts) or 'Nothing recorded'}.")
    for raised in [entry.raised for entry in entries if entry.raised is not None][:1]:
        click.echo(reviews_mod.raised_said(raised, "chartbook.toml"))
    if entries:
        click.echo(f"Commit {_say.a_few(dict.fromkeys(_file_said(base / entry.source_path) for entry in entries), 10)}.")
    if stopped is not None:
        raise stopped
    for line in left:
        click.echo(line)


def _why_unread(base, there_were) -> str | None:
    """Why the project cannot be read now: a file of *there_were* is gone, or one is not what it should be; None where it can."""
    from chartbook import lock
    from chartbook.manifest import load_manifest

    gone = next((name for name in there_were if not (base / name).is_file()), None)
    if gone is not None:
        return f"{gone} is gone."
    try:
        load_manifest(base)
        lock.read_lock(base)
    except Exception as error:  # noqa: BLE001 - half written, say
        return _said(error)
    return None


def _review_this(base, root, summaries, item, which, extra, file_path, there_were) -> tuple:
    """Show one thing to review, ask, and write the review: the answer (:func:`_verdict_typed`), and what was written; None where nothing was.

    :raises click.ClickException: The project cannot be read any more, or the review not written: a person may take an hour to answer.
    """
    from chartbook import reviews as reviews_mod
    from chartbook import to_review
    from chartbook.audit import _here

    ref = _here(item.asset, root)
    fields = {**extra, **({"role": item.role} if item.role and "role" not in extra else {})}
    while True:
        try:
            seen, _, what = reviews_mod.what_is_reviewed(base, ref, item.scope)
        except Exception as error:  # noqa: BLE001
            unread = _why_unread(base, there_were)
            if unread is not None:
                raise click.ClickException(f"Stopped before {ref}: {unread}") from None
            click.echo(f"{which} {ref}: {_said(error)}")
            return "s", None
        click.echo(f"{which} {ref}: {item.scope}{f', as {item.role}' if item.role else ''}")
        click.echo("\n".join(f"  {_say.printable(line)}" for line in to_review.shown(item, root, what, summaries, base)))
        answer = _verdict_typed()
        why = _line_typed("Why, in one line?") if answer == "r" else ""
        if why is None:  # stopped at the question: nothing is said yet
            return "q", None
        if answer not in "ar":
            return answer, None
        verdict = {"verdict": "approved" if answer == "a" else "rejected", **({"notes": why} if why else {})}
        try:
            return answer, reviews_mod.add_review(base, ref, scope=item.scope, file_path=file_path, extra_fields={**fields, **verdict}, seen=seen)
        except reviews_mod.ChangedSince as error:
            click.echo(f"{error} Here it is as it is now.")
        except reviews_mod.NotAsStored as error:  # the data moved meanwhile
            click.echo(f"{error.short} Not recorded: its number is typed again first.")
            return "s", None
        except Exception as error:  # noqa: BLE001
            raise click.ClickException(f"Your review of {ref} is not recorded: {_why_unread(base, there_were) or _said(error)}") from None


def _line_typed(prompt: str):
    """A line typed at the terminal; None where the input ended, or Ctrl-C was typed."""
    try:
        return _read_answer(prompt).strip()
    except (KeyboardInterrupt, EOFError, click.Abort):
        click.echo("", err=True)
        return None


def _verdict_typed() -> str:
    """``a``, ``r``, ``s`` or ``q``, asked for until one is typed: Enter alone is no answer."""
    while True:
        said = _line_typed("Approve, reject, skip or quit? [a/r/s/q]")
        if said is None:
            return "q"
        if said.casefold() in ("a", "approve", "r", "reject", "s", "skip", "q", "quit"):
            return said[0].casefold()


@review_group.command("ls", short_help="List what is left to review")
@click.option("--project-dir", type=_Path(), default=None, help="Path to the pipeline")
def review_ls(project_dir):
    """List what is left to review: what changed since it was reviewed, and what a rule of the policy asks for.

    First the typed numbers that are not the stored ones; then the methods, how each
    thing is made; the texts of the claims; the notes and files to sign; and last what
    a reviewer did not approve. A review that is out of date (marked !) says what
    changed. What nobody reviewed and no rule asks for is not listed.

    \b
    To go through the list, one key for each:
        chartbook review add
    """
    from chartbook import audit as audit_mod
    from chartbook import to_review

    base = _enclosing_project(project_dir)
    try:
        root, assets, problems, todo = to_review.of_a_project(base)
    except (FileNotFoundError, ValueError, OSError) as error:
        raise click.ClickException(_said(error)) from None
    if _answer:
        _answer.reviews(root, assets, problems, todo)
        return
    click.echo(audit_mod.format_reviews(root, assets, todo, problems, _in_its_folder(base), _say.columns(), who=() if _can_ask() else to_review.NAME_YOURSELF))


@main.command("link", short_help="Read a dependency's working folder in place of its pin")
@click.argument("pipeline")
@click.argument("folder", type=_Path(exists=True, file_okay=False))
@click.option("--project-dir", type=_Path(), help="Path to the pipeline that reads it")
def link_command(pipeline, folder, project_dir):
    """Read a dependency's working files until chartbook.links.toml is removed.

    PIPELINE is the dependency's ID, and FOLDER its working folder on this
    computer.
    """
    from chartbook.links import add
    try:
        path = add(_enclosing_project(project_dir), pipeline, folder)
    except (ValueError, OSError) as error:
        raise click.ClickException(_said(error)) from None
    click.echo(f"{pipeline} is read from {_near(folder)} now, and not as chartbook.lock pins it.")
    click.echo(f"To end that, delete {_near(path)}.")
    if _answer:
        _answer.give(pipeline=pipeline, path=path, folder=Path(folder))


@store.command("add", short_help="Add a store to your catalog")
@click.argument("name")
@click.argument("url")
@click.option("--pipelines", multiple=True, help="A pipeline, by its ID, whose snapshots go to this store; may be repeated")
@click.option("--read-only", is_flag=True, help="Only read from it: no snapshot of yours goes into it")
@click.option("--catalog", "catalog_path", type=_Path(), help="Another catalog.toml than this machine's own")
def store_add(name, url, pipelines, read_only, catalog_path):
    """Add a store to the catalog; keep comments and list what it holds.

    NAME is what you call the store: a short word.

    URL is the store's folder (or a file:// URL). A relative folder is
    read from the folder the command is typed in, and written to the
    catalog absolute; one that begins with ~ is written as typed. A store
    whose folder you may not write to is marked read-only by itself.
    """
    import os

    from chartbook.catalog_config import edit_store, made_by_itself
    from chartbook.multi_store import may_write
    from chartbook.store import StoreError, store_for_url
    from chartbook.snapshot import readable_snapshots
    made_catalog = may_not = False
    try:
        from chartbook.config import get_default_catalog_path, get_global_catalog_path, _absolute_if_folder, store_kind
        catalog_file = Path(catalog_path) if catalog_path else (get_default_catalog_path() or get_global_catalog_path())
        if catalog_file.is_dir():
            catalog_file /= "catalog.toml"
        typed = url.strip()
        if store_kind(typed) == "folder" and not typed.lower().startswith("file://") and not typed.startswith("~") and not Path(typed).is_absolute():
            # A relative folder typed here is the working directory's, as any path typed at a command is, and
            # is written absolute: in catalog.toml a relative folder is read against the catalog's own folder
            url = os.path.abspath(typed)
        candidate = store_for_url(_absolute_if_folder(url, catalog_file))
        from chartbook.store import _LEFT_BY_A_DESKTOP, FolderStore, marker_there
        if isinstance(candidate, FolderStore) and looking.exists(candidate.root) and not looking.is_dir(candidate.root):
            raise ValueError(f"{candidate.root} is a file, not a folder: a store is a folder")
        if isinstance(candidate, FolderStore) and not looking.is_dir(candidate.root) and not read_only and made_by_itself(candidate.root):
            pass  # this machine's own, which the first snapshot makes as it does in a catalog that ChartBook made
        elif isinstance(candidate, FolderStore) and not looking.is_dir(candidate.root):
            raise ValueError(
                f"There is no folder {candidate}. Make it first. Where it is a shared one, its drive may not be mounted, "
                "or its sync not done."
            )
        if isinstance(candidate, FolderStore) and looking.is_dir(candidate.root) and not marker_there(candidate.root) and any(
            not found.name.startswith(".") and found.name.lower() not in _LEFT_BY_A_DESKTOP for found in candidate.root.iterdir()
        ):
            from chartbook.multi_store import NamedStore, why_unread
            from chartbook.store import holds_v1
            if holds_v1(candidate.root):
                raise ValueError(f"{candidate} uses the old layout; run `chartbook store migrate` first")
            raise ValueError(why_unread(NamedStore(name, url, candidate), alone=True) or f"{candidate} is not a store (no store.json)")
        found, errors = readable_snapshots(candidate)
        if errors:
            raise ValueError(f"Store has unreadable records: {errors[0][1]}")
        import re

        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name in (".", ".."):
            # As the catalog reads a name: refused before a catalog is made for it
            raise ValueError(f"Invalid store name {name!r}: a store's name is letters, digits, '.', '_' and '-'")
        if catalog_path is None and not made_catalog:
            # The machine's own store is listed first, before the one added; made only once the store is known good. Whoever adds a store wants a catalog, and is not asked
            _catalog_or_make_one(ask=False)
            made_catalog = True
        spec = {"url": url}
        if pipelines:
            spec["pipelines"] = list(pipelines)
        elif not read_only and marker_there(getattr(candidate, "root", "")) and not may_write(candidate):
            # A folder shared to look at: marked, or the first snapshot sent there would fail after all its work
            read_only = may_not = True
        if read_only:
            spec["read_only"] = True
        said: list = []
        path = edit_store(name, spec, catalog_path, said=said)
        goes = _where_snapshots_go(path)
        if isinstance(candidate, FolderStore):
            from chartbook.multi_store import forget_seen

            forget_seen(candidate.root)  # a folder that is added empty, or not made yet, is a store to be made, whatever was there before
    except (ValueError, StoreError, OSError) as error:
        raise click.ClickException(str(error)) from None
    held = sorted({t.pipeline for t in found})
    marked = (", read-only: you cannot write to its folder" if may_not else ", read-only") if read_only else f" to {_near(path)}"
    click.echo(f"Added {name}{marked}." + (f" It has {_counted(len(held), 'pipeline')}:" if held else ""))
    for line in _say.first(f"  {_printable(pipeline)}" for pipeline in held):
        click.echo(line)
    empty = [] if found or not isinstance(candidate, FolderStore) or made_by_itself(candidate.root) else [_no_snapshots_said([name])]
    said = [*([] if goes and read_only else said), *empty, *goes]
    for line in said:
        _say.line(line)
    alone = os.environ.get("CHARTBOOK_STORE", "").strip()
    try:
        in_use = bool(alone) and str(store_for_url(alone)) == str(candidate)
    except (ValueError, StoreError, OSError):
        in_use = False
    if alone and not in_use:
        click.echo("CHARTBOOK_STORE is set, so commands here use that store alone, and not the catalog's: unset it to use this one.", err=True)
    if _answer:
        _answer.warn(said)
        _answer.give(
            store=name, url=str(candidate), read_only=read_only, catalog=path, routed=list(pipelines), pipeline_ids=held,
            in_use=not alone or in_use,
        )


def _where_snapshots_go(catalog) -> list:
    """Where your snapshots go, by a catalog as it is now, a sentence to a line (:class:`chartbook.catalog_config.Goes`); empty where no store of it takes one, which the next snapshot says."""
    from chartbook import tomlfile
    from chartbook.catalog_config import Goes, mark_said

    tables = tomlfile.read(catalog).get("stores") or {}
    goes = Goes.by_tables(tables, catalog)
    if not goes.writable:
        return []
    if goes.stopped_by:
        return [f"You cannot write to {goes.stopped_by}, where your snapshots would go.", *mark_said(goes.stopped_by, catalog).split("\n")]
    if not goes.asks():
        only = goes.writable[0]
        return [f"Your snapshots go to {only}, at {_near(_url_here(tables[only]['url']))}."]
    *others, last = goes.writable
    set_already = [f"{_printable(pipeline)} {'to' if number else 'goes to'} {' and '.join(names)}" for number, (pipeline, names) in enumerate(goes.named())]
    return [
        f"You can write to {', '.join(others)} and {last}.",
        *([f"Chosen already: {_say.a_few(set_already, 3)}."] if set_already else []),
        goes.next_one(),
    ]


def _url_here(url) -> str:
    """A store's URL as a catalog has it, where it may be one for each platform, and from the home folder: as a person here reads it."""
    import os

    here = str(url.get("windows" if sys.platform == "win32" else "unix", "")) if isinstance(url, dict) else url
    return os.path.expanduser(here)


@store.command("remove", short_help="Take a store out of your catalog; its files stay")
@click.argument("name")
@click.option("--catalog", "catalog_path", type=_Path(), help="Another catalog.toml than this machine's own")
def store_remove(name, catalog_path):
    """Remove a store from the catalog; its files are untouched.

    NAME is the store's, as `chartbook ls stores` shows it.
    """
    from chartbook import tomlfile
    from chartbook.catalog_config import edit_store
    from chartbook.missing import _quoted
    from chartbook.multi_store import Stores

    said: list = []
    try:
        path = edit_store(name, catalog=catalog_path, said=said)
        left = list(tomlfile.read(path).get("stores") or {})
        goes = _where_snapshots_go(path)
    except (ValueError, OSError) as error:
        raise click.ClickException(str(error)) from None
    click.echo(f"Removed {name}; its files are untouched.")
    if said and len(goes) == 1:  # one that could be written, and one is left; while there are several, each project is asked as before
        _say.line(goes[0])
    if left and said and not goes:
        _say.warning(f"Every store in {_near(path)} is read-only now, so your snapshots need a store of your own.")
        offered = Stores.configured(path, ignore_env=True).own_to_open()
        if offered is not None:
            _say.to_type("To open a store:", f"chartbook store add {_quoted(offered.name)} {offered.typed()}" + (f" --catalog {_quoted(path)}" if catalog_path else ""), err=True)
    if _answer:
        _answer.give(store=name, catalog=path, store_names=left)


def _entries_holding(entries, pipeline):
    """The reachable stores among *entries* holding a snapshot its owner made of *pipeline*, and the stores that could not be read, as (name, error).

    Both empty when no pipeline is named. A record a pin made from a clone
    does not count: `store export` writes what the owner made, as
    :func:`chartbook.sharing.export` does.
    """
    from chartbook.store import StoreUnreachableError

    from chartbook.multi_store import why_not_looked_at

    if not pipeline:
        return [], []
    found, unreadable = [], []
    for entry in entries:
        the_store = entry.store
        if getattr(the_store, "records", None) is None:
            continue
        if entry.gone_from_here:  # the default store with its folder missing too, which is "reachable": its newest is not to be passed over
            closed = why_not_looked_at(the_store)
            unreadable.append((entry.name, StoreUnreachableError(f"cannot be reached: {the_store}" + (f" ({closed})" if closed else ""))))
            continue
        try:
            if getattr(the_store, "records_in", None) is not None and hasattr(the_store, "pipeline_path"):
                records = the_store.records_in(the_store.pipeline_path(pipeline))  # one pipeline's folder, not every record
            else:
                records = the_store.records()
            if any(r.readable and r.made_by == "snapshot" and r.pipeline == pipeline for r in records):
                found.append(entry)
        except Exception as error:  # noqa: BLE001 - said below when no store holds the pipeline; the command says the whole of it when the store is chosen
            unreadable.append((entry.name, error))
    return found, unreadable


def _say_which_stores_to_move(entries) -> bool:
    """For `chartbook store migrate` with no store named, in a catalog of several: say which stores have something to move, with the command for each; whether none has.

    A store is moved one at a time, by its name. A store has something
    to move where `chartbook store migrate --store NAME` would find it so:
    one that ChartBook 0.5 or 0.2 laid out, one whose move was cut short,
    a moved one with what 0.5 keeps at its top; and one of two layouts at
    once, which that command says more of.
    """
    from chartbook import migrate, migrate_0_5
    from chartbook.multi_store import why_not_looked_at
    from chartbook.store import FolderStore, StoreError, migrate_command

    to_move, passed = [], []
    for entry in entries:
        the_store = entry.store
        if not isinstance(the_store, FolderStore):
            continue  # a store that is no folder is not moved by this command
        if entry.gone_from_here:
            closed = why_not_looked_at(the_store)
            passed.append(f"  {entry.name}  {the_store}: " + (
                f"it cannot be opened ({closed})" if closed else "its folder is not there (not made yet, or a synced folder that is not mounted)"
            ))
            continue
        try:
            wanted = migrate.plan(the_store.root).needed or migrate_0_5.to_move(the_store.root) or the_store.earlier_layout()
        except (StoreError, OSError):
            wanted = True  # neither layout, whole, or away since: its own command says which, and what to do
        if wanted and entry.read_only:
            # Its own command would only say that it is read-only here
            to_move.append(f"  {entry.name}  {the_store}\n      read-only in this catalog: it is moved from a machine whose catalog may write it")
        elif wanted:
            to_move.append(f"  {entry.name}  {the_store}\n      {migrate_command(the_store)}")
    names = ", ".join(entry.name for entry in entries)
    if not to_move:
        if _answer:
            _answer.migrated(None, needed=False, moved=False)
        none = "none of those that could be looked at" if passed else "none of them"
        click.echo(f"The catalog names {len(entries)} stores ({names}), and {none} has anything to move: each that is there has the layout of this version already.")
        for line in passed:
            click.echo(line)
        return True
    _say.error(
        f"The catalog names {len(entries)} stores ({names}), and a store is moved one at a time, by its name. "
        f"{len(to_move)} of them {'has' if len(to_move) == 1 else 'have'} something to move, "
        f"{'with its command' if len(to_move) == 1 else 'each with its command'} (add --dry-run to see what it would do):"
    )
    for line in to_move + passed:
        click.echo(line, err=True)
    return False


def _store_selection(command, all_stores=False):
    """Keep maintenance local to each store and its own retention notes."""
    original = command.callback
    import functools
    @functools.wraps(original)
    def selected(*args, store_name=None, **kwargs):
        from chartbook.multi_store import Stores, selected_store
        try:
            configured = Stores.configured()
            configured.refuse_a_missing_catalog()
            chosen = configured.named(store_name) if store_name else None
        except (ValueError, OSError) as error:
            raise click.ClickException(str(error)) from None
        scoped = store_name is not None
        if store_name:
            entries = [chosen]
        elif all_stores:
            entries = configured.entries
        elif len(configured.entries) > 1:
            # A command about one pipeline (export) works in the store that holds it
            pipeline = kwargs.get("pipeline")
            holding, unreadable = _entries_holding(configured.entries, pipeline)
            if len(holding) == 1 and unreadable:
                # One that is away may hold its newest: what is there would be sent as the whole, or as the latest
                raise click.ClickException(
                    f"{pipeline} has snapshots in store {holding[0].name}, and may have others in "
                    + "; ".join(f"{name}, which could not be read: {_said(error)}" for name, error in unreadable)
                    + f". Try again once it can be, or take what {holding[0].name} has with --store {holding[0].name}."
                )
            elif len(holding) == 1:
                entries = holding
            elif len(holding) > 1:
                names = ", ".join(entry.name for entry in holding)
                raise click.ClickException(f"{pipeline} has snapshots in stores {names}. Say which with --store NAME.")
            elif pipeline:
                looked = ", ".join(entry.name for entry in configured.entries)
                said = f"No store holds a snapshot of {pipeline} (looked in {looked}"
                for name, error in unreadable:
                    said += f"; {name} could not be read: {_said(error)}"
                raise click.ClickException(said + ").")
            elif command.name == "migrate":
                # Which of them there is something to move in, with the command for each: a store is moved one at a time
                moved_none = _say_which_stores_to_move(configured.entries)
                if moved_none:
                    return
                raise SystemExit(1)
            else:
                raise click.ClickException(f"Say which store, with --store: {', '.join(entry.name for entry in configured.entries)}.")
        else:
            entries = configured.entries
        failures, away, checked = [], [], []  # checked: what `store verify` found in each, for the answer in JSON
        for entry in entries:
            if all_stores and not scoped and entry.reachable:
                from chartbook.store import StoreError, StoreUnreachableError
                try:
                    entry.store.all_snapshot_files()
                except (StoreUnreachableError, OSError) as error:
                    click.echo(f"Skipping store {entry.name}: cannot be reached ({error})", err=True)
                    away.append(entry.name)
                    if _answer:
                        checked.append(_answer.verified_store(entry, skipped=_said(error)))
                    continue
                except StoreError:
                    pass  # a store that is away was said above: the command reports a layout or integrity error below
            if command.name not in ("verify", "info", "export") and entry.read_only:
                if all_stores and not scoped:
                    click.echo(f"Skipping store {entry.name}: read-only", err=True)
                    continue
                raise click.ClickException(f"Store {entry.name!r} is read-only")
            if entry.gone_from_here:
                # Unreachable, or the catalog's default store with its folder missing where this machine has seen a
                # store (a drive that is not mounted): it holds nothing that can be read, and is never taken for an
                # empty store
                from chartbook.multi_store import away_said, why_not_looked_at

                if all_stores and not scoped:
                    why = why_not_looked_at(entry.store) or (f"{entry.store} is not there" if entry.reachable else "")
                    click.echo(f"Skipping store {entry.name}: cannot be reached" + (f" ({why})" if why else ""), err=True)
                    away.append(entry.name)
                    if _answer:
                        checked.append(_answer.verified_store(entry, skipped=away_said(entry)))
                    continue
                raise click.ClickException(away_said(entry))
            if len(configured.entries) > 1 and command.name in ("ls", "migrate"):  # the others say which store in what they print
                click.echo(f"{_say.bold(entry.name)}   {_near(entry.store)}")
            token = selected_store.set(entry.store)
            click.get_current_context().meta["chartbook.store"] = entry.name if len(configured.entries) > 1 else ""
            try:
                original(*args, **kwargs)
            except click.ClickException as error:
                if not all_stores or scoped or len(configured.entries) == 1:
                    raise
                failures.append(entry.name)
                click.echo(f"Store {entry.name}: {error.format_message()}", err=True)
            except SystemExit as exit_:
                if not exit_.code or not all_stores or (scoped or len(configured.entries) == 1) and not (_answer and _answer.result):
                    raise
                failures.append(entry.name)
            finally:
                selected_store.reset(token)
                if _answer and _answer.result is not None and not all_stores:
                    _answer.give(store=entry.name)
            if _answer and all_stores:
                checked.append(_answer.verified_store(entry))
        if _answer and all_stores:
            _answer.give(passed=all(one["passed"] for one in checked), stores=checked)
            raise SystemExit(0 if _answer.result["passed"] else 1)
        if failures:
            raise click.ClickException("Maintenance failed in stores: " + ", ".join(failures))
        if away and command.name == "verify":
            raise click.ClickException("Not checked, since it cannot be reached: " + ", ".join(away))
    command.callback = selected
    command.params.append(click.Option(["--store", "store_name"], help="Select a named catalog store"))


for _command_name in ("verify", "migrate", "export", "import"):
    _store_selection(store.commands[_command_name], all_stores=_command_name == "verify")


# Retired commands retain actionable errors, without executing their old behavior.
main.commands.pop("build", None)
catalog.commands.pop("add", None)


def _others_who_read(stores, pipeline: str, to: str) -> dict:
    """Whose projects, but this user's own, the notes say read a pipeline in each store but the one it is moved to, by the store's name: ``lee@example.edu, course/hw2``."""
    from chartbook.config import is_this_user
    from chartbook.store import StoreError

    found: dict = {}
    for entry in stores.entries:
        if entry.name == to:
            continue
        with contextlib.suppress(StoreError, OSError, ValueError):  # what cannot be read, the move itself says
            for root in entry.store.roots():
                if root.person and any(item[0] == pipeline for item in root.snapshots or ()) and not is_this_user(root.person):
                    found.setdefault(entry.name, set()).add((root.person, root.project))
    return found


@store.command("move", short_help="Move a pipeline's snapshots to another store")
@click.argument("pipeline")
@click.option("--to", required=True, help="The store to move to, by its name in the catalog")
@click.option("--keep", is_flag=True, help="Copy, and leave the snapshots where they are too")
@click.option("--dry-run", is_flag=True, help="Say what would move, and move nothing")
@click.option("--no-route", is_flag=True, help="Leave where the catalog sends the pipeline's next snapshots as it is")
def store_move(pipeline, to, keep, dry_run, no_route):
    """Copy and verify a pipeline in the destination before removing its sources.

    PIPELINE is the pipeline's ID.

    The pipeline's next snapshots go to the new store too, with --keep as
    well, unless --no-route is given.

    Snapshots are taken out of a store by its owner, or by anyone where it
    has none (`chartbook store own`). What a store holds that is somebody
    else's, or that you only read, is left there, and said. With --keep it
    is copied where no store of yours has the pipeline.
    """
    from chartbook.multi_store import Stores
    from chartbook.transfer import move, sends_to
    from chartbook.store import StoreError
    try:
        stores = Stores.configured()
        sent_to = sends_to(stores, pipeline) if stores.entries else []
        reading = {} if keep else _others_who_read(stores, pipeline, to)
        count, size, left = move(pipeline, stores, to, keep=keep, dry_run=dry_run, route=not no_route)
    except (ValueError, StoreError, OSError) as error:
        raise click.ClickException(str(error)) from None
    stay = {one.store for one in left}
    readers = sorted(set().union(*(who for name, who in reading.items() if name not in stay)))
    if readers and count and not keep:
        click.echo(f"Used by {'; '.join(f'{_printable(person)}, {_printable(project)}' for person, project in readers)}. {'They need' if len(readers) > 1 else 'That project needs'} {to} in the catalog too, or --keep leaves a copy where it is.", err=True)
    rerouted = bool(not no_route and stores.catalog and sent_to != [to])
    if _answer:
        _answer.give(
            pipeline=pipeline, store=to, dry_run=dry_run, moved=bool(count) and not dry_run and not keep, copied=bool(count) and not dry_run,
            snapshot_count=count, size_bytes=size, rerouted=rerouted, used_by=[{"person": person, "project": project} for person, project in readers] if count else [],
            left_in=[{"store": one.store, "snapshot_count": one.snapshot_count} for one in left],
        )
    stays = "Not copied from" if keep else "Would be left in" if dry_run else "Left in"
    left_said = [f"{stays} {one.store}, {_printable(one.whose)}: {_counted(one.snapshot_count, 'snapshot')} of {pipeline}." for one in left]
    if count == 0:
        click.echo(
            (f"Your snapshots of {pipeline} are in {to} already: nothing to move." if left else f"Every snapshot of {pipeline} is in {to} already: nothing to move.")
            + (f" The catalog {'would send' if dry_run else 'now sends'} its next snapshots there." if rerouted else "")
        )
        for line in left_said:
            click.echo(line)
        return
    click.echo(f"{'Would move' if dry_run else 'Copied' if keep else 'Moved'} {_counted(count, 'snapshot')}, {_format_bytes(size)}, to {to}.")
    for line in left_said:
        click.echo(line)
    if not keep and not dry_run:
        _say.note("the paths that `chartbook path` gave before are gone: ask it again.")


if __name__ == "__main__":
    main()
