"""What a command prints with ``--json``: one JSON document, whatever happens.

Loaded only where ``--json`` was typed. :func:`run` runs the command with
standard output turned to standard error, both for this process and for
whatever it starts, so that a line a script, a library or ChartBook itself
prints there is still seen and never stands in the document. The command
says what it found by :meth:`Answer.give`; what it did not say, the
document says for it: an error, a wrong option, a question nobody was asked.

What each command gives is made in :mod:`chartbook._answer_results`; its keys are written down in
:mod:`chartbook._answer_shapes`, and tests hold every document to them.
"""

from __future__ import annotations

import contextlib
import errno
import json
import math
import os
import re
import sys
from datetime import date, datetime
from pathlib import PurePath
from typing import Callable, Iterator, Optional

import click

from chartbook import _say
from chartbook.__about__ import __version__
from chartbook._answer_results import Results

#: The form of the document, in its ``schema``. It changes only where a reader of the old one would break
SCHEMA = "chartbook/cli/v1"

FLAG = "--json"

#: The options that answer a command's question, as a refusal to ask it names them
_ANSWERS_A_QUESTION = ("--yes", "--force", "--force-write", "--update", "--catalog")

#: The ``code`` of an error, by the exceptions behind it. Every code, with what it says, is in chartbook._answer_shapes.CODES
_CODES = {
    "question": ("_AskedError",),
    "not_trusted": ("NotTrustedError", "RepositoryNotTrusted", "VerifierTrustError"),
    "store_unavailable": ("StoreNotAvailableError", "StoreUnreachableError"),
    "not_found": (
        "AssetNotDeclaredError", "DependencyNotDeclaredError", "ManifestNotFoundError", "NoScriptError", "PipelineNotFoundError",
        "ProjectRootNotFoundError", "TargetNotFoundError", "VersionNotFoundError",
    ),
}


def asked(arguments: list) -> bool:
    """Whether ``--json`` was typed: anywhere before a ``--``, so that a line click cannot read is answered in JSON too."""
    return FLAG in (arguments[:arguments.index("--")] if "--" in arguments else arguments)


# --- What the document says ----------------------------------------------------


def plain(value):
    """A value as strict JSON has it: a path whole, a time with its zone, no NaN or infinity."""
    if value is None or type(value) in (bool, int, str):
        return value
    if isinstance(value, float):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(key): plain(one) for key, one in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(one) for one in value]
    if isinstance(value, (set, frozenset)):
        return [plain(one) for one in sorted(value, key=str)]
    if isinstance(value, PurePath):
        return os.path.abspath(value)
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.astimezone()).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, int):  # an enumeration's
        return int(value)
    single = getattr(value, "item", None)  # numpy's own numbers
    return plain(single()) if callable(single) and getattr(value, "ndim", None) == 0 else str(value)


def document(
    command: Optional[str], *, result: Optional[dict] = None, error: Optional[tuple] = None, code: Optional[str] = None, ok: bool = False, warnings=(),
    beside: Optional[dict] = None,
) -> dict:
    """The envelope: a ``result``, or an ``error`` with what to do about it, never both; *beside* is what the error has as data."""
    said = {"schema": SCHEMA, "command": command, "chartbook": __version__, "ok": ok}
    if error is None:
        said["result"] = plain(result if result is not None else {})
    else:
        said["error"] = {"code": code or "failed", "message": error[0], "hint": error[1] or None, **plain(beside or {})}
    said["warnings"] = list(warnings)
    return said


def write(said: dict, stream) -> None:
    """Write a document to a stream, in UTF-8 whatever the system's own is, and no more than it.

    A file name's bytes that are no text are shown as ``?``: a reader of strict JSON takes no other.
    """
    data = (json.dumps(said, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8", "replace")
    binary = getattr(stream, "buffer", None)
    if binary is None:
        stream.write(data.decode("utf-8"))
    else:
        binary.write(data)
    stream.flush()


def deliver(said: dict, stream) -> bool:
    """Write a document to standard output; whether it could be.

    What could not be written stays with the stream, which would try again
    as the process ends, by when standard output may be somewhere else:
    it goes nowhere instead. Of a reader that stopped reading (``| head``)
    nothing is said, as no command does.
    """
    try:
        write(said, stream)
    except OSError as error:
        with contextlib.suppress(OSError, ValueError):
            nothing = os.open(os.devnull, os.O_WRONLY)
            os.dup2(nothing, stream.fileno())
            os.close(nothing)
            stream.flush()
        # Windows says of a pipe that was closed that the argument is not valid
        if isinstance(error, BrokenPipeError) or (os.name == "nt" and error.errno == errno.EINVAL):
            return True
        click.echo(f"Error: The answer could not be written to standard output: {error.strerror or error}.", err=True)
        return False
    return True


def command_of(main: click.Group, arguments: list) -> Optional[str]:
    """The command a line names, as ``ls dataframes``; None where it names none."""
    command, words, skip = main, [], False
    for word in arguments:
        if skip:
            skip = False
        elif word == "--" or not isinstance(command, click.Group):
            break
        elif word.startswith("-"):
            taken = next((one for one in command.params if isinstance(one, click.Option) and word in one.opts), None)
            skip = taken is not None and not taken.is_flag and not taken.count
        elif word in command.commands:
            command = command.commands[word]
            words.append(word)
        else:
            break
    return " ".join(words) or None


# --- What a command says while it runs -----------------------------------------


class Answer(Results):
    """What a command found, and what it said on standard error while it did.

    A command's errors and warnings are read from what it prints, in the
    form every one of them has (``Error: …``, ``Warning: …``): a new one is
    in the document with nothing more to write, and says there what a person
    is told.
    """

    def __init__(self) -> None:
        self.result: Optional[dict] = None
        self._said: list[str] = []
        self._open = False
        self._before = 0
        self._warned: list[str] = []
        self._failure: Optional[tuple] = None
        #: What an error has beside its message and hint, as data (:data:`chartbook._answer_shapes.ERRORS`)
        self.beside: dict = {}
        #: What kind of error stopped the command, where the command knows it and no exception says so
        self.code: Optional[str] = None

    def give(self, **found) -> None:
        """Say what the command found, by the keys of its ``result``. A second call adds to the first."""
        self.result = {**(self.result or {}), **found}
        self._before = len(self._said)

    def add(self, **found) -> None:
        """Put one more in a list that was given before, as a command that goes through several stores does."""
        for key, one in found.items():
            self.result[key].append(one)

    def fail(self, *lines: str) -> None:
        """Say what stopped the command, where it is told in several lines and none begins with ``Error:``. No error said later takes its place."""
        self._failure = _parted("\n".join(lines))

    def warn(self, said) -> None:
        """Warnings the command has and does not print one by one."""
        self._warned.extend(said)

    def taken(self) -> Optional[dict]:
        """What was given so far, taken back: what a command ran inside another found, which is a part of the other's answer."""
        found, self.result = self.result, None
        return found

    def heard(self, text: str) -> None:
        """Take in what was written to standard error; what one write leaves without a line end, the next goes on with."""
        text = click.unstyle(text)
        if self._open and self._said:
            self._said[-1] += text
        elif text.strip():
            self._said.append(text)
        else:
            return
        self._open = not text.endswith("\n")

    def _of(self, word: str) -> list:
        """What was said after a word, or one of several (``warning|note``), with where each stands."""
        said = re.compile(rf"\s*(?:{word}):\s*(.*)", re.IGNORECASE | re.DOTALL)
        return [(at, found.group(1).strip()) for at, text in enumerate(self._said) if (found := said.match(text))]

    def warnings(self, printed: str = "") -> list:
        """The warnings and notes said, those among what a person reads on standard output (*printed*) included: ``run`` says there that an output differs."""
        there = re.findall(r"^(\S+: )?(?:warning|note): +(.+)$", click.unstyle(printed), re.IGNORECASE | re.MULTILINE)
        return list(dict.fromkeys([*(text for _, text in self._of("warning|note")), *(whose + text.strip() for whose, text in there), *self._warned]))

    def error(self) -> Optional[tuple]:
        """What stopped the command, and what to do about it: the last error said, and what was said after it.

        None where the command has given its answer and said no error since:
        a check that found something is an answer.
        """
        if self._failure is not None:
            return self._failure
        errors = [(at, text) for at, text in self._of("error") if self.result is None or at >= self._before]
        if errors:
            at, text = errors[-1]
            return _parted("\n".join([text, *(later.strip("\n") for later in self._said[at + 1:])]))
        if self.result is not None:
            return None
        return _parted(self._said[-1]) if self._said else ("The command stopped, and did not say why.", None)

    def errors_before(self) -> list:
        """The errors said before the last, as one for each store: they are listed with the warnings."""
        said = [text for at, text in self._of("error") if self.result is None or at >= self._before]
        return said if self._failure is not None else said[:-1]


def refuse(said: str, arguments: list) -> None:
    """Write the document of a command that was not run at all, as the launcher stops one (:mod:`chartbook._launcher`)."""
    if asked(arguments) and sys.stdout is not None:
        from chartbook.cli import main

        deliver(document(command_of(main, arguments), error=_parted(said), code="no_tool"), sys.stdout)


def _parted(text: str) -> tuple:
    """A message as its first line, and the rest of it: what is wrong, and what to do."""
    first, _, rest = text.strip().partition("\n")
    return first.strip(), "\n".join(line.rstrip() for line in rest.strip().splitlines()) or None


class _Aside:
    """Standard error, as a command with ``--json`` has it, and in the place of standard output too.

    It is no terminal, whatever is behind it: there is no colour, no
    progress line, and nobody to ask.
    """

    def __init__(self, stream, heard: Callable[[str], None] = lambda text: None) -> None:
        self._stream, self._heard = stream, heard
        self.text = ""

    def write(self, text: str) -> int:
        self.text += text
        self._heard(text)
        try:
            self._stream.write(text)
        except (OSError, ValueError):
            pass  # closed: the document is still written
        return len(text)

    def writelines(self, lines) -> None:
        for line in lines:
            self.write(line)

    def flush(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            self._stream.flush()

    def isatty(self) -> bool:
        return False

    def __getattr__(self, name: str):
        return getattr(self._stream, name)


# --- Running it ----------------------------------------------------------------


@contextlib.contextmanager
def _output_turned_aside(for_good: bool) -> Iterator[Callable[[], None]]:
    """Point the file standard output is at standard error, for the programs a command starts and for libraries that write to it themselves.

    What is given back puts it where it was, to write the document.

    :param for_good: Whether this process ends with the command: then it is
        turned aside again after the document, since a library may print
        what it held back as the process ends.
    """
    try:
        kept = os.dup(1)
    except OSError:  # started with none
        yield lambda: None
        return

    def aside() -> None:
        try:
            os.dup2(2, 1)
        except OSError:  # started with no standard error
            nowhere = os.open(os.devnull, os.O_WRONLY)
            os.dup2(nowhere, 1)
            os.close(nowhere)

    aside()
    try:
        yield lambda: os.dup2(kept, 1)
    finally:
        if for_good:
            aside()
        else:
            os.dup2(kept, 1)
        os.close(kept)


class _AskedError(click.ClickException):
    """A question that was not asked."""


def _refuse_to_ask(text="", *args, **kwargs):
    """In the place of click's questions: nobody is asked, and the option that answers is named."""
    question = click.unstyle(str(text)).strip()
    context = click.get_current_context(silent=True)
    options = [name for one in (context.command.params if context else ()) for name in getattr(one, "opts", ())]
    option = next((name for name in _ANSWERS_A_QUESTION if name in options), None)
    raise _AskedError(
        f"The command asks a question here, and with {FLAG} nothing is asked.\n"
        + (f"{option} answers it. " if option else f"Run it without {FLAG} to be asked. ")
        + f"The question: {question}"
    )


@contextlib.contextmanager
def _nobody_is_asked() -> Iterator[None]:
    """No question while the command runs, one that a library or a program it starts asks included: they read the end of the input.

    What is not a terminal stays as it is: a script may read what was
    given to the command.
    """
    confirm, prompt, stdin, nothing, kept = click.confirm, click.prompt, sys.stdin, None, None
    try:
        terminal = stdin is not None and stdin.isatty()
    except (AttributeError, OSError, ValueError):
        terminal = False
    click.confirm = click.prompt = _refuse_to_ask
    if terminal:
        nothing = sys.stdin = open(os.devnull, encoding="utf-8")  # noqa: SIM115 - closed below
    with contextlib.suppress(OSError):  # started with none
        if os.isatty(0):  # which a program that is started has as its own
            kept = os.dup(0)
            empty = os.open(os.devnull, os.O_RDONLY)
            os.dup2(empty, 0)
            os.close(empty)
    try:
        yield
    finally:
        click.confirm, click.prompt, sys.stdin = confirm, prompt, stdin
        if nothing is not None:
            nothing.close()
        if kept is not None:
            os.dup2(kept, 0)
            os.close(kept)


def _kind(error: Optional[BaseException]) -> Optional[str]:
    """The code of what stopped the command: of the exception, or of what it was raised about."""
    met: list = []
    if type(error).__name__ == "_Refused":  # the same error, said another way: what it was raised about is as near behind it as before
        error = error.__context__
    while error is not None and error not in met:
        names = {one.__name__ for one in type(error).__mro__}
        found = next((code for code, of in _CODES.items() if names.intersection(of)), None)
        if found is not None:
            return found
        # A name that was looked up, as the libraries' own errors say it: only right behind the command's error, not somewhere below it
        if len(met) < 2 and "LookupError" in names and "StoreError" not in names:
            return "not_found"
        if isinstance(error, FileNotFoundError) and "chartbook.toml" in str(error):
            return "not_found"
        met.append(error)
        error = error.__cause__ or error.__context__
    return None


def _ended(call: Callable, said: Answer) -> tuple:
    """Run the command, and tell how it ended: its exit code, its error where the command itself did not say one, and what kind of error it is."""
    try:
        code = call()
        return (code if type(code) is int else 0), None, None
    except click.UsageError as error:
        error.show()
        message, rest = _parted(error.format_message())
        help_ = f"{error.ctx.command_path} --help" if error.ctx is not None else "chartbook --help"
        return error.exit_code, (message, "\n".join(filter(None, [rest, f"`{help_}` says what it takes."]))), "usage"
    except click.ClickException as error:
        error.show()
        return error.exit_code, _parted(error.format_message()), "question" if isinstance(error, _AskedError) else _kind(error)
    except click.Abort as stop:
        click.echo("Aborted!", err=True)
        if isinstance(stop.__cause__, EOFError):
            return 1, ("The command asks for something, and with --json nothing is asked.", None), "question"
        return 1, ("It was stopped before it ended.", None), "interrupted"
    except SystemExit as stop:
        if stop.code is None or isinstance(stop.code, int):
            return int(stop.code or 0), None, _kind(stop)
        click.echo(str(stop.code), err=True)
        return 1, _parted(re.sub(r"^Error:\s*", "", str(stop.code))), _kind(stop)
    except KeyboardInterrupt:
        return 130, ("It was stopped before it ended.", None), "interrupted"
    except Exception as error:  # noqa: BLE001 - whatever happens is said in the document
        import traceback

        traceback.print_exc()
        return 1, (f"{type(error).__name__}: {error}".strip(), "This is a fault in ChartBook. Where it happened is on standard error."), "internal"


def run(main: click.Group, call: Callable, arguments: list, begin: Callable[[Optional[Answer]], None], own_process: bool) -> int:
    """Run a command and write its document; the exit code, which is the one it has without ``--json``.

    :param call: Runs it, as click does where it is not to exit by itself.
    :param begin: Is given the :class:`Answer` the command is to give its
        result to, and None once it has ended.
    :param own_process: Whether this process is the command's, and ends with it.
    """
    said = Answer()
    os.environ.pop(_say.WARNED_ENV_VAR, None)  # the document has each warning, whatever a command that started this one said
    output, errors = sys.stdout, sys.stderr
    with open(os.devnull, "w", encoding="utf-8", newline="\n") as nowhere:
        for stream in (output, errors):
            with contextlib.suppress(AttributeError, OSError, ValueError):
                stream.flush()
        behind = errors if errors is not None else nowhere
        printed = _Aside(behind)
        with _output_turned_aside(own_process) as put_back, _nobody_is_asked():
            sys.stdout, sys.stderr = printed, _Aside(behind, said.heard)
            begin(said)
            try:
                code, error, kind = _ended(call, said)
            finally:
                begin(None)
                for stream in (sys.stdout, sys.stderr):
                    stream.flush()
                sys.stdout, sys.stderr = output, errors
            result = said.result
            if code == 0:
                error = None
                if result is None and {"--help", "--version"} & set(arguments):
                    result = {"help": printed.text.strip()} if "--help" in arguments else {"version": __version__}
            elif error is None:
                error = said.error()
            before = said.errors_before() if error is not None else []
            whole = document(
                command_of(main, arguments), result=result, error=error, code=said.code or kind, ok=code == 0,
                warnings=[*said.warnings(printed.text), *before], beside=said.beside,
            )
            put_back()
            if output is not None and not deliver(whole, output):
                code = code or 1
        if own_process:
            sys.stdout = _Aside(behind if behind is not nowhere else open(os.devnull, "w", encoding="utf-8", newline="\n"))  # noqa: SIM115 - to the end
    return code
