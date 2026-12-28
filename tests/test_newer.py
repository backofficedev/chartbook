"""The tool says now and then that there is a later ChartBook (``chartbook._newer``): once a day, to a person, in two lines.

Above all, where it does not: a notice in a log, in the output of a build or
in what a program reads is worse than none, and so is a command that waits
for a network. No test here asks PyPI: the index is a small server of this
file's own, or a list that is written out.
"""

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import chartbook_cli
import pytest

import chartbook
from chartbook import _installs, _launcher, _newer, _surroundings, config, resolve
from chartbook import run as runner
from chartbook.__about__ import __version__
from tests.small_client import HEAVY, make_environment

WINDOWS = sys.platform == "win32"
LATER = "99.1.0"
#: The functions themselves, which some tests answer for
IS_A_RELEASE, AT_A_TERMINAL = _newer._is_a_release, _newer.at_a_terminal


def _files(*versions, name="chartbook_cli", **more):
    return [{"filename": f"{name}-{version}-py3-none-any.whl", "requires-python": ">=3.10", "yanked": False, **more} for version in versions]


class Index:
    """An index at an address of this computer, that notes what it is asked and can take its time."""

    def __init__(self):
        self.files, self.asked, self.go_on, self.body = _files(LATER), [], threading.Event(), None
        self.go_on.set()
        index = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                index.asked.append((self.path, dict(self.headers)))
                index.go_on.wait(30)
                said = json.dumps({"files": index.files}).encode() if index.body is None else index.body
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(said)))
                    self.end_headers()
                    self.wfile.write(said)
                except OSError:
                    pass  # whoever asked has gone

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.address = f"http://127.0.0.1:{self.server.server_port}/simple/chartbook-cli/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def index():
    one = Index()
    yield one
    one.go_on.set()
    one.server.shutdown()
    one.server.server_close()


def _until(true, seconds=20):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it did not happen in time"
        time.sleep(0.02)


@pytest.fixture
def person(monkeypatch, tmp_path, index):
    """Somebody at a terminal, with a release of the tool, who said nothing about notices; no process is started."""
    for name in (*_newer.OFF_ENV_VARS, *_newer._IN_A_BUILD, _newer._IN_A_NOTEBOOK, "CI", "NO_COLOR", "TERM", _newer.FOR_A_CLIENT_ENV_VAR):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(_newer.INDEX_ENV_VAR, index.address)
    monkeypatch.setenv("CHARTBOOK_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(_newer, "at_a_terminal", lambda: True)
    monkeypatch.setattr(_newer, "_is_a_release", lambda: True)
    monkeypatch.setattr(_newer, "_said_enough", False)
    started = []
    monkeypatch.setattr(_newer, "_start_asking", started.append)
    return started


def _note(newest=LATER):
    folder = Path(_newer._folder())
    folder.mkdir(parents=True, exist_ok=True)
    note = folder / f"{_newer._of_this_python('newest')}.json"
    note.write_text(json.dumps({"newest": newest}), encoding="utf-8", newline="\n")
    return note


SAID = f"ChartBook {LATER} is available (you have {__version__})\nUpgrade: pip install -U chartbook-cli\n"


class TestWhatIsSaid:

    def test_it_is_two_lines_at_the_end_and_the_command_is_alone_on_its_own(self, person, capsys):
        _note()
        _newer.at_the_end(["ls"])
        said = capsys.readouterr()
        assert (said.out, said.err) == ("", f"\n{SAID}")
        assert all(len(line) <= 80 for line in SAID.splitlines()) and "!" not in SAID

    @pytest.mark.parametrize("newest", ["0.0.1", __version__])
    def test_nothing_of_one_that_is_not_later(self, person, capsys, newest):
        _note(newest)
        _newer.at_the_end(["ls"])
        assert capsys.readouterr().err == ""

    @pytest.mark.parametrize("receipt, wanted, line", [
        ("uv-receipt.toml", 'name = "chartbook-cli"', "uv tool upgrade chartbook-cli"),
        ("uv-receipt.toml", 'name = "chartbook-cli", specifier = "==0.9.0"', "uv tool install --upgrade chartbook-cli"),
        ("uv-receipt.toml", 'name = "chartbook-cli", specifier = ">=0.9.0"', "uv tool upgrade chartbook-cli"),
        ("pipx_metadata.json", "chartbook-cli", "pipx upgrade chartbook-cli"),
        ("pipx_metadata.json", "chartbook-cli==0.9.0", "pipx install --force chartbook-cli"),
    ])
    def test_the_line_is_for_whatever_installed_it(self, person, monkeypatch, tmp_path, capsys, receipt, wanted, line):
        """Where a version was named, `uv tool upgrade` keeps to it, says "Nothing to upgrade", and the notice would never end."""
        text = f"[tool]\nrequirements = [{{ {wanted} }}]\n" if receipt.endswith(".toml") else json.dumps({"main_package": {"package_or_url": wanted}})
        (tmp_path / receipt).write_text(text, encoding="utf-8", newline="\n")
        monkeypatch.setattr(sys, "prefix", str(tmp_path))
        _note()
        _newer.at_the_end(["ls"])
        assert capsys.readouterr().err.splitlines()[-1] == f"Upgrade: {line}"

    def test_in_a_uv_project_it_names_the_version(self, person, monkeypatch, tmp_path, capsys):
        """Where `uv add chartbook-cli` would leave the one that is there."""
        monkeypatch.setattr(_installs, "uv_project", lambda *_: str(tmp_path))
        monkeypatch.chdir(tmp_path)
        _note()
        _newer.at_the_end(["ls"])
        assert capsys.readouterr().err.splitlines()[-1] == f'Upgrade: uv add "chartbook-cli>={LATER}"'

    def test_the_colour_is_for_a_terminal_that_wants_it(self, person, monkeypatch, capsys):
        import click

        asked = []
        monkeypatch.setattr(click, "echo", lambda text, err, color: asked.append(color))
        for name, value in (("NO_COLOR", "1"), ("TERM", "dumb"), ("TERM", "xterm")):
            monkeypatch.setenv(name, value)
            _note()
            _newer.at_the_end(["--version"])
            monkeypatch.delenv(name)
        assert asked == [False, False, None]  # None: click looks at the terminal

    def test_the_version_says_it_every_time_and_has_nothing_asked(self, person, capsys):
        _note()
        for _ in range(2):
            _newer.at_the_end(["--version"])
            assert capsys.readouterr().err == SAID
        assert person == []


class TestWhereItIsSilent:
    """And then nothing is asked either."""

    @pytest.fixture(autouse=True)
    def there_is_a_later_one(self, person):
        _note()

    def _is_silent(self, person, capsys, *arguments):
        _newer.at_the_end(list(arguments or ["ls"]))
        said = capsys.readouterr()
        return (said.out, said.err, person) == ("", "", [])

    def test_here_it_is_not(self, person, capsys):
        """What each of the others is told from."""
        assert not self._is_silent(person, capsys)

    @pytest.mark.parametrize("name", [*_newer.OFF_ENV_VARS, *_newer._IN_A_BUILD, _newer._IN_A_NOTEBOOK, "CI", "_CHARTBOOK_COMPLETE"])
    def test_by_a_variable(self, person, capsys, monkeypatch, name):
        """Set to anything: `CHARTBOOK_NO_UPDATE_CHECK=0` is somebody who does not want it, and wrote what they could."""
        monkeypatch.setenv(name, "0" if name in _newer.OFF_ENV_VARS else "1")
        assert self._is_silent(person, capsys)
        assert self._is_silent(person, capsys, "--version")

    @pytest.mark.parametrize("value", ["", "false", "0"])
    def test_ci_that_says_no_is_none(self, person, capsys, monkeypatch, value):
        monkeypatch.setenv("CI", value)
        assert config.in_ci() is False and not self._is_silent(person, capsys)

    @pytest.mark.parametrize("arguments", [["ls", "--json"], ["--json", "ls"]])
    def test_where_a_program_reads(self, person, capsys, arguments):
        assert self._is_silent(person, capsys, *arguments)

    @pytest.mark.parametrize("closed", ["stdout", "stderr"])
    def test_with_no_terminal(self, person, capsys, monkeypatch, closed):
        class Terminal:
            def __init__(self, there):
                self.isatty = lambda: there

        monkeypatch.setattr(_newer, "at_a_terminal", AT_A_TERMINAL)
        with monkeypatch.context() as two:
            two.setattr(sys, "stdout", Terminal(True))
            two.setattr(sys, "stderr", Terminal(True))
            assert _newer.at_a_terminal()
            two.setattr(sys, closed, Terminal(False))
            assert not _newer.at_a_terminal()
            two.setattr(sys, closed, None)  # as pythonw has it
            assert not _newer.at_a_terminal()
        assert self._is_silent(person, capsys)  # pytest's own

    def test_where_another_line_that_nobody_asked_for_was_said(self, person, capsys):
        """One is enough. It is said by the next command, and what is newest is asked as ever."""
        _newer.not_now()
        _newer.at_the_end(["snapshot"])
        assert capsys.readouterr().err == "" and len(person) == 1
        _newer._said_enough = False
        _newer.at_the_end(["ls"])
        assert LATER in capsys.readouterr().err

    def test_one_that_is_worked_on_is_no_release(self, person, capsys, monkeypatch, tmp_path):
        """Installed from a folder, or not installed; uvx has the newest already."""
        monkeypatch.setattr(_newer, "_is_a_release", IS_A_RELEASE)
        monkeypatch.setattr(chartbook_cli.__spec__, "origin", str(tmp_path / "chartbook_cli" / "__init__.py"))
        monkeypatch.setitem(sys.modules, "chartbook_cli", chartbook_cli)
        assert self._is_silent(person, capsys)  # an editable one has no files of an installer's beside it
        noted = tmp_path / f"chartbook_cli-{__version__}.dist-info"
        noted.mkdir()
        monkeypatch.setattr(_surroundings, "_made_for_the_command", lambda: False)
        assert _newer._is_a_release()
        (noted / "direct_url.json").write_text("{}", encoding="utf-8", newline="\n")
        assert self._is_silent(person, capsys)
        (noted / "direct_url.json").unlink()
        monkeypatch.setattr(_surroundings, "_made_for_the_command", lambda: True)
        assert self._is_silent(person, capsys)  # uvx

    def test_the_names_are_the_ones_a_build_sets(self):
        assert set(_newer._IN_A_BUILD) == {runner.RUN_DIR_ENV_VAR, resolve.BATCH_ENV_VAR, config.UNTRUSTED_ENV_VAR}


class TestOnceInADay:

    def test_it_is_said_and_asked_once(self, person, capsys, monkeypatch):
        now = [1_800_000_000.0]
        monkeypatch.setattr(_newer.time, "time", lambda: now[0])
        told = []
        for hours in (0, 1, 12, 23.9, 24.1, 25, 47):
            now[0] = 1_800_000_000.0 + hours * 3600
            _note()
            _newer.at_the_end(["ls"])
            told.append((LATER in capsys.readouterr().err, len(person)))
        assert told == [(True, 1), (False, 1), (False, 1), (False, 1), (True, 2), (False, 2), (False, 2)]

    def test_of_many_commands_at_once_one_does_it(self, tmp_path):
        folder, together, first = str(tmp_path / "notes"), threading.Barrier(12), []

        def command():
            together.wait()
            first.append(_newer._is_the_first(folder, "asked"))

        commands = [threading.Thread(target=command) for _ in range(12)]
        [one.start() for one in commands]
        [one.join() for one in commands]
        assert sorted(first) == [False] * 11 + [True]

    def test_a_time_that_is_still_to_come_does_not_hold_it_for_years(self, tmp_path):
        now = time.time()
        assert _newer._is_the_first(str(tmp_path), "asked", now + 900 * _newer.DAY)
        assert _newer._is_the_first(str(tmp_path), "asked", now)
        assert not _newer._is_the_first(str(tmp_path), "asked", now - 60)  # a server's clock, a minute behind
        assert len(os.listdir(tmp_path)) == 1  # and the notes do not pile up


class TestANoteThatIsNoGood:

    @pytest.mark.parametrize("held", [
        b"", b"{", b"[]", b"\xff\xfe\x00", b'{"newest": 3}', b'{"newest": null}', b'{"newest": "99.1.0\\u001b[2J"}', b'{"newest": "99; rm x"}',
        b'{"newest": "' + b"9" * 5000 + b'"}', b"[" * 900,
    ])
    def test_it_says_nothing_and_the_next_is_asked_for(self, person, capsys, held):
        _note().write_bytes(held)
        _newer.at_the_end(["ls"])
        said = capsys.readouterr()
        assert (said.out, said.err, len(person)) == ("", "", 1)

    def test_a_folder_that_cannot_be_written_has_it_neither_said_nor_asked(self, person, capsys, monkeypatch):
        """It could not be noted that it was, and every command would do it again."""
        _note()

        def refuses(*_, **__):
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr(_newer.os, "open", refuses)
        for _ in range(2):
            _newer.at_the_end(["ls"])
        assert (capsys.readouterr().err, person) == ("", [])

    def test_a_file_where_the_folder_was_to_be(self, person, capsys, tmp_path):
        (tmp_path / "cache").write_text("", encoding="utf-8")
        _newer.at_the_end(["ls"])
        assert (capsys.readouterr().err, person) == ("", [])


class TestWhichIsTheNewest:

    @pytest.mark.parametrize("files, newest", [
        (_files("0.9.0", "0.10.0", "0.9.9"), "0.10.0"),  # by number, and not by letter
        (_files("0.9.0", "1.0.0rc1", "1.0.0.dev3"), "0.9.0"),
        (_files("0.9.0") + _files("0.9.1", yanked="broken"), "0.9.0"),
        (_files("0.9.0") + _files("0.9.1", **{"requires-python": ">=3.13"}), "0.9.0"),
        (_files("0.9.0") + [{"filename": "chartbook_cli-0.9.2.tar.gz"}], "0.9.2"),
        (_files("0.9.0") + [{"filename": "of no form.whl"}, {}, None], "0.9.0"),
        (_files("0.9.0", "0.9.0.post1"), "0.9.0.post1"),
        (_files("1.0a1"), None),
        ([], None),
    ])
    def test_it_is_a_final_one_that_this_python_can_have(self, files, newest):
        assert _newer.newest_of({"files": files}, "3.12.4") == newest


def _asks(index, folder, *, answer=_newer.ANSWER_WITHIN, live=_newer.LIVE_FOR, address=""):
    """Run what asks as ChartBook does, with other limits, and wait for it."""
    program = (
        "import runpy, sys; had = runpy.run_path(sys.argv[1]); had['_ask'].__globals__.update(ANSWER_WITHIN=float(sys.argv[2]), LIVE_FOR=float(sys.argv[3]));"
        "had['_ask'](*sys.argv[4:])"
    )
    begun = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-c", program, _newer.__file__, str(answer), str(live), address or index.address, str(folder / "note.json"), "1.2.3"],
        capture_output=True, text=True, timeout=60,
    )
    return done, time.monotonic() - begun


class TestTheProcessThatAsks:

    def test_it_notes_the_newest_and_tells_the_index_its_version_and_no_more(self, index, tmp_path):
        done, _ = _asks(index, tmp_path)
        assert done.returncode == 0, done.stderr
        assert json.loads((tmp_path / "note.json").read_text(encoding="utf-8")) == {"newest": LATER}
        assert os.listdir(tmp_path) == ["note.json"]
        ((path, headers),) = index.asked
        assert path == "/simple/chartbook-cli/"
        assert {name.lower(): value for name, value in headers.items()} == {
            "accept-encoding": "identity", "connection": "close", "host": index.address.split("/")[2],
            "user-agent": "chartbook/1.2.3", "accept": "application/vnd.pypi.simple.v1+json",
        }

    @pytest.mark.parametrize("body", [b"", b"<html>Sign in to the network</html>", b"[]", b"{}"])
    def test_an_answer_that_is_none_leaves_the_note_as_it_was(self, index, tmp_path, body):
        (tmp_path / "note.json").write_text("before", encoding="utf-8")
        index.body = body
        assert _asks(index, tmp_path)[0].returncode != 0
        assert (tmp_path / "note.json").read_text(encoding="utf-8") == "before" and os.listdir(tmp_path) == ["note.json"]

    @pytest.mark.parametrize("limits", [{"answer": 1}, {"live": 1}])
    def test_it_gives_up_on_an_index_that_does_not_answer(self, index, tmp_path, limits):
        """By either limit: the second is for what the first does not count, as the name of a host that nobody answers for."""
        index.go_on.clear()
        done, took = _asks(index, tmp_path, **{"answer": 60, "live": 60, **limits})
        assert done.returncode == 1 and took < 25 and os.listdir(tmp_path) == []
        assert _newer.ANSWER_WITHIN <= 5 and _newer.LIVE_FOR <= 10

    def test_nobody_waits_for_it(self, index, tmp_path):
        """A command whose output is taken ends when the command does, though the index has not answered yet."""
        index.go_on.clear()
        program = "from chartbook import _newer; import sys; _newer._start_asking(sys.argv[1]); print('done')"
        done = subprocess.run(
            [sys.executable, "-W", "error", "-c", program, str(tmp_path)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60,
            env={**os.environ, _newer.INDEX_ENV_VAR: index.address},
        )
        assert (done.returncode, done.stdout, done.stderr) == (0, "done\n", "")
        note = tmp_path / f"{_newer._of_this_python('newest')}.json"
        assert not note.exists()  # the index is still holding its answer: it was not waited for
        index.go_on.set()
        _until(note.exists)
        assert json.loads(note.read_text(encoding="utf-8")) == {"newest": LATER}

    @pytest.mark.parametrize("platform", ["win32", "linux"])
    def test_it_has_nothing_of_the_terminals_and_no_window(self, monkeypatch, tmp_path, platform):
        started = []

        class Started:
            def __init__(self, command, **how):
                started.append((command, how))

        monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
        monkeypatch.setattr(subprocess, "Popen", Started)
        monkeypatch.setattr(_newer.sys, "platform", platform)
        _newer._start_asking(str(tmp_path))
        ((command, how),) = started
        assert command[:3] == [sys.executable, "-I", os.path.abspath(_newer.__file__)]
        assert (how.pop("stdin"), how.pop("stdout"), how.pop("stderr")) == (subprocess.DEVNULL,) * 3
        assert how.pop("cwd") == str(tmp_path)  # and not the project's, which could then not be removed on Windows
        assert how == ({"creationflags": 0x08000000} if platform == "win32" else {"start_new_session": True})


@pytest.fixture(scope="module")
def tool(tmp_path_factory):
    """The Python of an environment that has the tool as a release is installed, and all that the tool needs."""
    python = make_environment(tmp_path_factory.mktemp("tool") / "env", without=())
    (packages,) = (path.parent for path in python.parent.parent.rglob("borrowed.pth"))
    shutil.copytree(Path(chartbook_cli.__file__).parent, packages / "chartbook_cli", ignore=shutil.ignore_patterns("__pycache__"))
    noted = packages / f"chartbook_cli-{__version__}.dist-info"
    noted.mkdir()
    (noted / "METADATA").write_text(f"Metadata-Version: 2.1\nName: chartbook-cli\nVersion: {__version__}\n", encoding="utf-8", newline="\n")
    return python


def _environment(index, tmp_path):
    left = {name: value for name, value in os.environ.items() if name not in (*_newer.OFF_ENV_VARS, *_newer._IN_A_BUILD, _newer._IN_A_NOTEBOOK, "CI", "NO_COLOR")}
    return {**left, "TERM": "xterm", _newer.INDEX_ENV_VAR: index.address, "CHARTBOOK_CACHE": str(tmp_path / "cache"), "COLUMNS": "100"}


@pytest.mark.skipif(WINDOWS, reason="a pseudo-terminal; tests/installed/check.py goes the whole way on Windows")
class TestTheWholeWay:

    def _at_a_terminal(self, python, environment, *arguments):
        """What a command wrote to a terminal, and its exit code."""
        import pty

        ours, theirs = pty.openpty()
        process = subprocess.Popen([str(python), "-m", "chartbook._launcher", *arguments], stdin=theirs, stdout=theirs, stderr=theirs, env=environment)
        os.close(theirs)
        said = b""
        while True:
            try:
                piece = os.read(ours, 65536)
            except OSError:  # Linux: the other end is closed
                break
            if not piece:
                break
            said += piece
        os.close(ours)
        return process.wait(60), said.decode().replace("\r\n", "\n")

    def test_one_command_asks_the_next_says_it_and_the_one_after_is_silent(self, tool, index, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        environment = _environment(index, tmp_path)
        index.go_on.clear()
        code, first = self._at_a_terminal(tool, environment, "store", "info")
        assert code == 0 and "is available" not in first
        assert not list((tmp_path / "cache").rglob("newest*"))  # it ended before the index answered
        index.go_on.set()
        _until(lambda: list((tmp_path / "cache").rglob("newest*.json")))
        assert self._at_a_terminal(tool, environment, "no-such-command")[1].count("is available") == 0  # its error is what is to be read
        taken = subprocess.run([str(tool), "-m", "chartbook._launcher", "store", "info"], capture_output=True, text=True, env=environment, timeout=60)
        assert (taken.returncode, taken.stderr) == (0, "") and "is available" not in taken.stdout
        code, second = self._at_a_terminal(tool, environment, "store", "info")
        assert code == 0 and second.startswith(first)  # what was asked for, whole, and then
        two = second[len(first):]
        assert re.sub(r"\x1b\[[0-9;]*m", "", two).startswith(f"\nChartBook {LATER} is available (you have {__version__})\nUpgrade: ") and "\x1b[36m" in two
        assert self._at_a_terminal(tool, environment, "store", "info") == (0, first)
        assert len(index.asked) == 1

    def test_a_client_that_hands_over_shows_the_tools(self, tool, index, tmp_path, monkeypatch):
        """`uv run chartbook --version`, in a project."""
        monkeypatch.chdir(tmp_path)
        command = tool.parent / "chartbook"
        command.write_text(f'#!{tool}\nimport sys\nfrom chartbook._launcher import main\nsys.exit(main())\n', encoding="utf-8", newline="\n")
        command.chmod(0o755)
        monkeypatch.setenv("CHARTBOOK_CACHE", str(tmp_path / "cache"))
        _note()
        client = make_environment(tmp_path / "client")
        environment = {**_environment(index, tmp_path), _launcher.TOOL_ENV_VAR: str(command)}
        code, said = self._at_a_terminal(client, environment, "--version")
        lines = re.sub(r"\x1b\[[0-9;]*m", "", said).splitlines()
        assert code == 0 and lines[0].startswith(f"chartbook {__version__} (client") and lines[1].startswith(f"chartbook-cli {__version__} (tool")
        assert lines[-2] == f"ChartBook {LATER} is available (you have {__version__})" and lines[-1].startswith("Upgrade: ")
        assert index.asked == []


class TestNobodyElseAsks:

    def test_no_test_can_reach_pypi(self):
        """By tests/fixtures.py, for every test and for what one starts: nothing is asked, and what is asked goes nowhere."""
        assert os.environ["CHARTBOOK_NO_UPDATE_CHECK"] and os.environ[_newer.INDEX_ENV_VAR].startswith("http://127.0.0.1:9/")

    def test_a_script_that_reads_data_never_does(self, tmp_path):
        """Nor does it load what would."""
        python = make_environment(tmp_path / "client", without=HEAVY)
        program = (
            "import chartbook, sys\nfrom chartbook import assets, claims, data, models\n"
            "print([name for name in sys.modules if name in ('chartbook._newer', 'urllib.request', 'http.client')])"
        )
        done = subprocess.run([str(python), "-c", program], capture_output=True, text=True, cwd=tmp_path, timeout=60)
        assert (done.returncode, done.stdout) == (0, "[]\n"), done.stderr

    def test_one_place_has_it_asked_and_only_after_the_tools_own_command(self):
        """A client hands every command over before it: what `_run_here` runs is the tool, which is in that environment."""
        package = Path(chartbook.__file__).parent
        calls = []
        for path in package.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "_newer" not in text or path.name == "_newer.py":
                continue
            for function in ast.walk(ast.parse(text)):
                if isinstance(function, ast.FunctionDef):
                    calls += [
                        (path.name, function.name, node.attr) for node in ast.walk(function)
                        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "_newer"
                    ]
        assert sorted(set(calls)) == [
            ("_launcher.py", "_run_here", "at_the_end"),
            ("_launcher.py", "_say_versions", "FOR_A_CLIENT_ENV_VAR"),
            ("_launcher.py", "_say_versions", "at_a_terminal"),
            ("cli.py", "_remind_of_gc", "not_now"),
            ("cli.py", "chartbook_itself", "not_now"),
            ("cli.py", "upgrade_command", "not_now"),
        ]

    def test_it_loads_with_the_standard_library_alone(self):
        """It is on the way of every command, and is the program that asks."""
        loaded = [
            name.split(".")[0] for node in ast.parse(Path(_newer.__file__).read_text(encoding="utf-8")).body if isinstance(node, (ast.Import, ast.ImportFrom))
            for name in ([one.name for one in node.names] if isinstance(node, ast.Import) else [node.module])
        ]
        assert sorted(loaded) == ["__future__", "os", "sys", "time", "typing"]
