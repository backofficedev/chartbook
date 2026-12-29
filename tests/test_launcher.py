"""The `chartbook` command finds the tool that runs it (``chartbook._launcher``).

Where a tool may be, and which one is taken, is worked out from strings, so
Windows' places are tested everywhere. What it does with one is tested with
two real environments: a project's, that has only the client, and this one,
which has the tool.
"""

import importlib.util
import json
import ntpath
import os
import posixpath
import signal
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

import chartbook
from chartbook import _launcher
from chartbook.__about__ import __version__
from chartbook._answer_shapes import wrong_with
from tests.small_client import make_environment

WINDOWS = sys.platform == "win32"
#: This environment's own command, which is the tool's
TOOL = Path(sysconfig.get_path("scripts")) / ("chartbook.exe" if WINDOWS else "chartbook")
needs_the_command = pytest.mark.skipif(not TOOL.is_file(), reason="chartbook is not installed in this environment, as a command")
on_mac_and_linux = pytest.mark.skipif(WINDOWS, reason="os.execv, and signals sent to a group of processes")

NO_TOOL = """\
The chartbook command is now a package of its own.
Install it once, for every project:

    uv tool install chartbook-cli
"""


class TestWhereAToolMayBe:

    def test_on_linux(self):
        assert _launcher.tool_places({}, "/home/ana", "linux") == [
            "/home/ana/.local/share/uv/tools/chartbook-cli",
            "/home/ana/.local/pipx/venvs/chartbook-cli",
            "/home/ana/.local/share/pipx/venvs/chartbook-cli",
            "/home/ana/.chartbook/tool",
        ]

    def test_on_a_mac(self):
        assert _launcher.tool_places({}, "/Users/ana", "darwin") == [
            "/Users/ana/Library/Application Support/uv/tools/chartbook-cli",
            "/Users/ana/.local/share/uv/tools/chartbook-cli",
            "/Users/ana/.local/pipx/venvs/chartbook-cli",
            "/Users/ana/Library/Application Support/pipx/venvs/chartbook-cli",
            "/Users/ana/.chartbook/tool",
        ]

    def test_on_windows(self):
        """uv says `%APPDATA%\\uv\\data\\tools` of itself (`uv help tool dir`), and has used `%APPDATA%\\uv\\tools`."""
        home = "C:\\Users\\Ana Maria"
        environ = {"APPDATA": home + "\\AppData\\Roaming", "LOCALAPPDATA": home + "\\AppData\\Local"}
        found = _launcher.tool_places(environ, home, "win32")
        assert found == [
            home + "\\AppData\\Roaming\\uv\\data\\tools\\chartbook-cli",
            home + "\\AppData\\Roaming\\uv\\tools\\chartbook-cli",
            home + "\\.local\\pipx\\venvs\\chartbook-cli",
            home + "\\pipx\\venvs\\chartbook-cli",
            home + "\\AppData\\Local\\pipx\\pipx\\venvs\\chartbook-cli",
            home + "\\AppData\\Local\\pipx\\venvs\\chartbook-cli",
            home + "\\.chartbook\\tool",
        ]
        assert _launcher.tool_places({}, home, "win32") == found
        assert _launcher.command_in(found[0], "win32") == found[0] + "\\Scripts\\chartbook.exe"

    def test_a_variable_moves_uvs_or_pipxs_and_only_that_folder_is_looked_in(self):
        moved = {"UV_TOOL_DIR": "/opt/uv tools", "PIPX_HOME": "~/px", "XDG_DATA_HOME": "/data"}
        assert _launcher.tool_places(moved, "/home/ana", "linux") == [
            "/opt/uv tools/chartbook-cli", "/home/ana/px/venvs/chartbook-cli", "/home/ana/.chartbook/tool",
        ]
        assert _launcher.tool_places({"UV_TOOL_DIR": "D:\\tools", "PIPX_HOME": "D:\\px"}, "C:\\Users\\ana", "win32") == [
            "D:\\tools\\chartbook-cli", "D:\\px\\venvs\\chartbook-cli", "C:\\Users\\ana\\.chartbook\\tool",
        ]

    def test_the_xdg_data_folder_is_kept_to_when_it_is_a_full_path(self):
        assert _launcher.tool_places({"XDG_DATA_HOME": "/data"}, "/home/ana", "linux")[0] == "/data/uv/tools/chartbook-cli"
        assert _launcher.tool_places({"XDG_DATA_HOME": "data"}, "/home/ana", "linux")[0] == "/home/ana/.local/share/uv/tools/chartbook-cli"

    @pytest.mark.parametrize("platform, home", [("linux", "/home/ana"), ("darwin", "/Users/ana"), ("win32", "C:\\Users\\ana")])
    def test_the_first_that_has_the_command_is_taken(self, platform, home):
        places = _launcher.tool_places({}, home, platform)
        commands = [_launcher.command_in(place, platform) for place in places]
        for first in range(len(commands)):
            there = set(commands[first:])
            assert _launcher.find_tool({}, home, platform, is_file=there.__contains__) == commands[first]
        assert _launcher.find_tool({}, home, platform, is_file=lambda _: False) is None
        paths = ntpath if platform == "win32" else posixpath
        assert all(paths.isabs(command) for command in commands)

    def test_this_environment_is_passed_over(self, tmp_path, monkeypatch):
        """Asked for only where this one has no tool: a broken install that found itself would start itself for ever."""
        here = tmp_path / "tools" / "chartbook-cli"
        command = Path(_launcher.command_in(str(here)))
        command.parent.mkdir(parents=True)
        command.write_bytes(b"")
        environ = {"UV_TOOL_DIR": str(tmp_path / "tools"), "PIPX_HOME": str(tmp_path / "none")}
        assert _launcher.find_tool(environ, str(tmp_path)) == str(command)
        monkeypatch.setattr(sys, "prefix", str(here))
        assert _launcher.find_tool(environ, str(tmp_path)) is None


def _command(environment: Path) -> Path:
    """An empty file where an environment's command is."""
    command = Path(_launcher.command_in(str(environment)))
    command.parent.mkdir(parents=True, exist_ok=True)
    command.write_bytes(b"")
    command.chmod(0o755)
    return command


class TestWhichOneIsTaken:

    @pytest.fixture
    def places(self, tmp_path, monkeypatch):
        """This environment, a tool named by the variable, and one that uv installed."""
        monkeypatch.setattr(sys, "prefix", str(tmp_path / "here"))
        (tmp_path / "here").mkdir()
        found = {"here": _command(tmp_path / "here"), "named": _command(tmp_path / "named"), "uv": _command(tmp_path / "tools" / "chartbook-cli")}
        self.environ = {"UV_TOOL_DIR": str(tmp_path / "tools"), "PIPX_HOME": str(tmp_path / "none")}
        return found

    def _which(self, monkeypatch, here_has_it: bool, **variables):
        monkeypatch.setattr(_launcher, "has_tool", lambda: here_has_it)
        self.environ.update(variables)
        return _launcher.which_tool(self.environ)

    def test_this_environments_own_comes_first(self, places, monkeypatch):
        """Also in a build another ChartBook runs, which sets the variable: a project's own has its extras and its version."""
        assert self._which(monkeypatch, True) is None
        for named in (str(places["named"]), str(places["here"]), str(places["named"]) + "-gone", "  "):
            assert self._which(monkeypatch, True, CHARTBOOK_TOOL=named) is None

    def test_then_the_named_one(self, places, monkeypatch):
        assert self._which(monkeypatch, False, CHARTBOOK_TOOL=str(places["named"])) == str(places["named"])

    def test_then_one_installed_elsewhere(self, places, monkeypatch):
        assert self._which(monkeypatch, False) == str(places["uv"])

    def test_and_then_none(self, places, monkeypatch, tmp_path):
        places["uv"].unlink()
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
        with pytest.raises(_launcher.NoToolError):
            self._which(monkeypatch, False)

    def test_a_named_file_that_is_gone_stops_and_nothing_else_is_looked_for(self, places, monkeypatch):
        gone = str(places["named"]) + "-gone"
        with pytest.raises(_launcher.NotTheToolError) as raised:
            self._which(monkeypatch, False, CHARTBOOK_TOOL=gone)
        assert str(raised.value).startswith(f"CHARTBOOK_TOOL names {gone}, and there is no such file.\n")

    def test_one_that_names_a_client_stops_and_nothing_else_is_looked_for(self, places, monkeypatch):
        with pytest.raises(_launcher.NotTheToolError, match="has no ChartBook tool, only the client"):
            self._which(monkeypatch, False, CHARTBOOK_TOOL=str(places["here"]))

    def test_a_client_started_as_the_tool_stops(self, places, monkeypatch):
        named = str(places["named"])
        assert self._which(monkeypatch, True, CHARTBOOK_HANDED_OVER=f"1 {named}", CHARTBOOK_TOOL=named) is None
        assert "CHARTBOOK_HANDED_OVER" not in self.environ  # nor does any command it starts take itself for handed over to
        here = f"1 {places['here']}"
        with pytest.raises(_launcher.NotTheToolError, match="has no ChartBook tool, only the client"):
            self._which(monkeypatch, False, CHARTBOOK_HANDED_OVER=here, CHARTBOOK_TOOL=str(places["here"]))
        del self.environ["CHARTBOOK_TOOL"]
        with pytest.raises(_launcher.NotTheToolError, match="is not whole"):
            self._which(monkeypatch, False, CHARTBOOK_HANDED_OVER=here)

    def test_one_a_tool_of_0_8_left_in_its_build_does_not_stop_a_client(self, places, monkeypatch):
        """0.8 has no launcher to take the variable out, so the scripts of its builds still have it."""
        named = str(places["named"])
        assert self._which(monkeypatch, False, CHARTBOOK_HANDED_OVER=f"1 {named}", CHARTBOOK_TOOL=named) == named
        with pytest.raises(_launcher.NotTheToolError, match="leads back to this environment"):
            self._which(monkeypatch, False, CHARTBOOK_HANDED_OVER=f"{_launcher.MOST_STEPS} {named}")

    @on_mac_and_linux
    def test_a_link_to_a_command_is_that_commands_environment(self, places, monkeypatch, tmp_path):
        """uv and pipx put a link in ~/.local/bin, which is what a person finds with `which chartbook`."""
        (tmp_path / "bin").mkdir()
        (tmp_path / "bin" / "chartbook").symlink_to(places["here"])
        assert self._which(monkeypatch, True, CHARTBOOK_TOOL=str(tmp_path / "bin" / "chartbook")) is None

    def _on_the_path(self, folder: Path, with_the_tool: bool) -> Path:
        """An environment with a `chartbook` command, and with the tool's package or only the client's."""
        command = _command(folder)
        packages = folder / "Lib" / "site-packages" if WINDOWS else folder / "lib" / "python3.12" / "site-packages"
        (packages / f"{'chartbook_cli' if with_the_tool else 'chartbook'}-0.9.0.dist-info").mkdir(parents=True)
        return command

    def test_then_one_on_the_path_that_has_the_tool(self, places, monkeypatch, tmp_path):
        """`pip install chartbook-cli` in conda's base: `uv run` in a project puts the project's own client before it."""
        places["uv"].unlink()
        monkeypatch.setattr(_launcher.os.path, "expanduser", lambda path: path.replace("~", str(tmp_path / "home")))
        client, tool = self._on_the_path(tmp_path / "another client", False), self._on_the_path(tmp_path / "conda [base]", True)
        folders = [str(places["here"].parent), "relative/bin", "", str(client.parent), str(tmp_path / "gone"), str(tool.parent)]
        assert self._which(monkeypatch, False, PATH=os.pathsep.join(folders)) == str(tool)
        with pytest.raises(_launcher.NoToolError):
            self._which(monkeypatch, False, PATH=os.pathsep.join(folders[:-1]))

    def test_then_condas_base_which_an_active_environment_takes_off_the_path(self, places, monkeypatch, tmp_path):
        places["uv"].unlink()
        monkeypatch.setattr(_launcher.os.path, "expanduser", lambda path: path.replace("~", str(tmp_path / "home")))
        tool = self._on_the_path(tmp_path / "base", True)
        conda = tool.with_name("conda.exe" if WINDOWS else "conda")
        assert self._which(monkeypatch, False, PATH="", CONDA_EXE=str(conda)) == str(tool)
        with pytest.raises(_launcher.NoToolError):
            self._which(monkeypatch, False, PATH="", CONDA_EXE="conda")

    @on_mac_and_linux
    def test_one_whose_python_is_gone_is_passed_over(self, places, monkeypatch, tmp_path):
        """Found by review: the first on PATH that looked like a tool was the one, and a whole one after it was not tried."""
        places["uv"].unlink()
        monkeypatch.setattr(_launcher.os.path, "expanduser", lambda path: path.replace("~", str(tmp_path / "home")))
        broken, whole = self._on_the_path(tmp_path / "broken", True), self._on_the_path(tmp_path / "whole", True)
        broken.write_text(f"#!{tmp_path}/broken/bin/python3.12\n", encoding="utf-8", newline="\n")
        whole.write_text(f"#!{sys.executable}\n", encoding="utf-8", newline="\n")
        (tmp_path / "whole" / "lib" / "python3.12").rename(tmp_path / "whole" / "lib" / f"python3.{sys.version_info[1]}")
        path = os.pathsep.join([str(broken.parent), str(whole.parent)])
        assert self._which(monkeypatch, False, PATH=path) == str(whole)

    @on_mac_and_linux
    def test_so_is_one_in_a_folder_with_a_space_and_one_that_may_not_be_run(self, places, monkeypatch, tmp_path):
        """pip cannot write a path with a space in a command's first line, and writes a line of the shell's for it."""
        places["uv"].unlink()
        monkeypatch.setattr(_launcher.os.path, "expanduser", lambda path: path.replace("~", str(tmp_path / "home")))
        gone, barred, whole = (self._on_the_path(tmp_path / name, True) for name in ("my tools", "barred", "whole"))
        gone.write_text(f"#!/bin/sh\n'''exec' \"{gone.parent}/python3.12\" \"$0\" \"$@\"\n' '''\n", encoding="utf-8", newline="\n")
        barred.chmod(0o644)
        path = os.pathsep.join(str(one.parent) for one in (gone, barred, whole))
        assert self._which(monkeypatch, False, PATH=path) == str(whole)
        (gone.parent / "python3.12").write_text("", encoding="utf-8")
        assert self._which(monkeypatch, False, PATH=path) == str(gone)

    def test_on_windows_one_whose_python_was_uninstalled_is_known_by_its_environment(self, tmp_path):
        (tmp_path / "pyvenv.cfg").write_text(f"home = {tmp_path / 'Python312'}\nversion = 3.12.1\n", encoding="utf-8")
        assert _launcher._its_python_is_gone(str(tmp_path), "win32")
        # Its uninstaller leaves what pip put there
        (tmp_path / "Python312" / "Lib").mkdir(parents=True)
        (tmp_path / "Python312" / "pythonservice.exe").write_text("", encoding="utf-8")
        assert _launcher._its_python_is_gone(str(tmp_path), "win32")
        for name in ("python.exe", "python3.13t.exe", "pypy3.exe"):
            there = tmp_path / "Python312" / name
            there.write_text("", encoding="utf-8")
            assert not _launcher._its_python_is_gone(str(tmp_path), "win32"), name
            there.unlink()

    def test_one_in_a_folder_nobody_may_look_in_is_not_gone(self, tmp_path, monkeypatch):
        """As the folder of a Python of the Microsoft Store is."""
        (tmp_path / "pyvenv.cfg").write_text(f"home = {tmp_path / 'WindowsApps'}\n", encoding="utf-8")

        def barred(folder):
            raise PermissionError(13, "Access is denied", folder)

        monkeypatch.setattr(_launcher.os, "listdir", barred)
        assert not _launcher._its_python_is_gone(str(tmp_path), "win32")

    def test_what_pip_puts_in_a_macs_own_folder_for_a_user_is_found(self, tmp_path):
        (tmp_path / "lib" / "python" / "site-packages" / "chartbook_cli-0.9.0.dist-info").mkdir(parents=True)
        assert _launcher._has_the_tools_package(str(tmp_path), "/Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12")

    @on_mac_and_linux
    def test_of_two_pythons_in_one_folder_the_commands_own_is_looked_at(self, places, monkeypatch, tmp_path):
        """Homebrew's, or /usr/local's: the tool in one is nothing to the client in the other, whose command is the one there."""
        places["uv"].unlink()
        monkeypatch.setattr(_launcher.os.path, "expanduser", lambda path: path.replace("~", str(tmp_path / "home")))
        command = self._on_the_path(tmp_path / "local", True)  # the tool's package is Python 3.12's
        for minor in (11, 12):
            (command.parent / f"python3.{minor}").write_text("", encoding="utf-8")
        command.write_text(f"#!{command.parent}/python3.11\n", encoding="utf-8", newline="\n")
        with pytest.raises(_launcher.NoToolError):
            self._which(monkeypatch, False, PATH=str(command.parent))
        command.write_text(f"#!{command.parent}/python3.12\n", encoding="utf-8", newline="\n")
        assert self._which(monkeypatch, False, PATH=str(command.parent)) == str(command)

    def test_how_to_mend_one_is_a_line_for_whoever_installed_it(self, tmp_path):
        from chartbook._installs import lines_to_mend

        command = self._on_the_path(tmp_path / "base", True)
        base = str(command.parent.parent)
        assert lines_to_mend(base) == ["uv tool install --reinstall chartbook-cli", "pipx reinstall chartbook-cli"]  # not known
        command.with_name("python.exe" if WINDOWS else "python").write_text("", encoding="utf-8", newline="\n")
        assert lines_to_mend(base) == ["pip install --force-reinstall chartbook-cli"]

    def test_one_that_uv_installed_comes_before_the_paths(self, places, monkeypatch, tmp_path):
        tool = self._on_the_path(tmp_path / "base", True)
        assert self._which(monkeypatch, False, PATH=str(tool.parent)) == str(places["uv"])

    @on_mac_and_linux
    @pytest.mark.parametrize("quote", ['"', "'"])
    def test_the_python_of_a_command_in_a_folder_with_a_space(self, tmp_path, quote):
        """pip and pipx write it in double quotes, uv in single ones."""
        command = tmp_path / "chartbook"
        command.write_text(f"#!/bin/sh\n'''exec' {quote}/a path/bin/python3{quote} \"$0\" \"$@\"\n' '''\n", encoding="utf-8", newline="\n")
        assert _launcher._python_of(str(command)) == "/a path/bin/python3"

    def test_the_tests_own_environment_has_the_tool_by_its_files(self):
        from importlib.metadata import distribution

        packages = Path(distribution("chartbook-cli").locate_file(""))
        # Not sys.prefix: `uv run --with` lays an environment of its own over the one that has it
        assert _launcher._has_the_tools_package(str(packages.parents[1 if sys.platform == "win32" else 2]))

    @on_mac_and_linux
    def test_two_environments_that_share_a_python_are_two(self, tmp_path, monkeypatch):
        """Each one's python is a link to the same file: told by that, a client would take the tool for itself."""
        ours, theirs = make_environment(tmp_path / "ours"), make_environment(tmp_path / "theirs")
        assert os.path.realpath(ours) == os.path.realpath(theirs)
        monkeypatch.setattr(sys, "prefix", str(tmp_path / "ours"))
        assert _launcher._is_here(str(_command(tmp_path / "ours")))
        assert not _launcher._is_here(str(_command(tmp_path / "theirs")))


def test_this_environment_has_the_tool_and_finding_out_imports_nothing_of_it():
    probe = (
        "import json, sys\n"
        "from chartbook import _launcher\n"
        "before = set(sys.modules)\n"
        "has = _launcher.has_tool()\n"
        "print(json.dumps([has, sorted({name.partition('.')[0] for name in sys.modules} - sys.stdlib_module_names)]))\n"
    )
    env = {**os.environ, "PYTHONPATH": str(Path(chartbook.__file__).parent.parent)}
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, encoding="utf-8", check=True, env=env)
    has, loaded = json.loads(done.stdout)
    assert has is True
    # Whatever libraries a project has of its own, it is a client until chartbook-cli is installed in it
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(importlib.util, "find_spec", lambda name: None if name == "chartbook_cli" else True)
        assert not _launcher.has_tool()
    assert not {"click", "tomlkit", "polars", "duckdb", "jinja2", "pyarrow", "numpy"} & set(loaded), loaded


#: Arguments a shell, or Windows' one line of them, could split or join
AWKWARD = ["a b", 'say "hi"', "it's", "", "back\\slash\\", 'end\\"', "%PATH%", "$HOME", "é", "--x=1 2", "a&b|c>d", "*"]


class TestHandingOver:

    ECHO = "import json, os, sys; print(json.dumps([sys.argv[1:], os.environ.get('CHARTBOOK_HANDED_OVER'), os.getpid()])); sys.exit(7)"

    @pytest.mark.parametrize("platform", ["win32"] if WINDOWS else ["win32", "linux"])
    def test_arguments_and_the_exit_code_are_passed_on(self, platform):
        """By both ways of starting it: Windows' runs on any system."""
        start = (
            "import sys\nfrom chartbook import _launcher\n"
            f"sys.exit(_launcher.hand_over(sys.executable, ['-X', 'utf8', '-c', {self.ECHO!r}, *{AWKWARD!r}], {platform!r}))\n"
        )
        started = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-c", start], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8"
        )
        out, err = started.communicate()
        assert started.returncode == 7, err
        arguments, handed_over, process = json.loads(out)
        assert arguments == AWKWARD and handed_over == f"1 {sys.executable}"
        assert WINDOWS or (process == started.pid) is (platform == "linux")  # in the place of this process, or beside it

    def test_windows_exit_codes_past_31_bits_keep_their_bits(self, monkeypatch):
        """A process stopped by Ctrl-C ends with 0xC000013A there, which sys.exit takes only as a signed number."""
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0xC000013A))
        code = _launcher._start_and_wait(["x"], {})
        assert code < 0 and code & 0xFFFFFFFF == 0xC000013A

    def test_on_windows_one_whose_python_is_gone_is_not_started(self, tmp_path):
        """It does start there, and all that was said is `No Python at ...`, with no answer for `--json`."""
        command = Path(_launcher.command_in(str(tmp_path)))
        command.parent.mkdir()
        command.write_text("", encoding="utf-8", newline="\n")
        (tmp_path / "uv-receipt.toml").write_text('[tool]\nrequirements = [{ name = "chartbook-cli" }]\n', encoding="utf-8", newline="\n")
        (tmp_path / "pyvenv.cfg").write_text(f"home = {tmp_path / 'gone'}\n", encoding="utf-8", newline="\n")
        with pytest.raises(_launcher.NotTheToolError) as raised:
            _launcher.hand_over(str(command), [], "win32")
        assert str(raised.value) == (
            f"The ChartBook tool at {command} cannot start: the Python it was installed with is gone.\n"
            "Install it again:\n\n    uv tool install --reinstall chartbook-cli"
        )

    def test_and_an_environment_of_the_persons_own_is_to_be_made_again(self, tmp_path, monkeypatch):
        """Nothing can be installed in it: `uv pip install --python` found no Python there."""
        command = Path(_launcher.command_in(str(tmp_path)))
        command.parent.mkdir()
        command.write_text("", encoding="utf-8", newline="\n")
        (tmp_path / "pyvenv.cfg").write_text(f"home = {tmp_path / 'gone'}\n", encoding="utf-8", newline="\n")
        with pytest.raises(_launcher.NotTheToolError) as raised:
            _launcher.hand_over(str(command), [], "win32")
        said = str(raised.value).splitlines()
        assert said[1] == "Make the environment again, with a Python that is there, and then install the tool in it:"
        assert said[-1].endswith("install chartbook-cli") and "reinstall" not in said[-1]

    def test_one_that_does_not_start_is_said(self, tmp_path, monkeypatch):
        """uv's tool whose Python has been removed: the command is there, and what runs it is not."""
        command = tmp_path / "chartbook"
        command.write_text("#!/nowhere/python\n", encoding="utf-8", newline="\n")
        command.chmod(0o755)
        for platform in ["win32"] if WINDOWS else ["win32", "linux"]:
            with pytest.raises(_launcher.NotTheToolError) as raised:
                _launcher.hand_over(str(command), [], platform)
            assert str(raised.value).startswith(f"The ChartBook tool at {command} could not be started (")
            assert "    uv tool install --reinstall chartbook-cli" in str(raised.value)

    @on_mac_and_linux
    @pytest.mark.parametrize("platform", ["win32", "linux"])
    def test_ctrl_c_is_the_tools_to_answer(self, platform):
        """Pressed at a terminal, it reaches both processes: the tool finishes what it is doing and gives its own exit code."""
        # os.write, and not print: the signal may come before the first print has returned, and one inside another is refused
        tool = (
            "import os, signal, sys, time\n"
            "def stop(*_):\n    time.sleep(0.6); os.write(1, b'put away\\n'); sys.exit(9)\n"
            "signal.signal(signal.SIGINT, stop)\nos.write(1, b'ready\\n')\ntime.sleep(60)\n"
        )
        start = f"import sys\nfrom chartbook import _launcher\nsys.exit(_launcher.hand_over(sys.executable, ['-c', {tool!r}], {platform!r}))\n"
        started = subprocess.Popen(
            [sys.executable, "-c", start], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", start_new_session=True
        )
        try:
            assert started.stdout.readline() == "ready\n"
            os.killpg(started.pid, signal.SIGINT)
            out, err = started.communicate(timeout=30)
        finally:
            if started.poll() is None:
                os.killpg(started.pid, signal.SIGKILL)
        # Longer to put things away than the quarter of a second Python's own subprocess.run gives a child
        assert (out, err, started.returncode) == ("put away\n", "", 9)


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """The Python of a project that has only the client."""
    return make_environment(tmp_path_factory.mktemp("a project") / ".venv")


def _run(python: Path, *arguments, installers=("uv",), **variables):
    """`chartbook` in an environment, which a module run stands for: no command of the project's own is installed."""
    env = {name: value for name, value in os.environ.items() if name not in ("UV_TOOL_DIR", "PIPX_HOME", "XDG_DATA_HOME", "APPDATA", "LOCALAPPDATA", "CONDA_EXE")}
    # The tests run in an environment that has the tool, and whoever runs them may have another
    env["PATH"] = os.pathsep.join(
        folder for folder in env.get("PATH", "").split(os.pathsep)
        if folder and not any((Path(folder) / (name + (".exe" if WINDOWS else ""))).exists() for name in ("chartbook", "uv", "pipx", "pip"))
    )
    for name in ("UV", "CHARTBOOK_RUN_DIR"):
        env.pop(name, None)
    # And this computer may have uv or not: here it has what the test says, each no more than a file
    theirs = python.parent.parent.with_name(f"{python.parent.parent.name} and {' '.join(installers)}")
    theirs.mkdir(exist_ok=True)
    for name in installers:
        (theirs / (f"{name}.exe" if WINDOWS else name)).write_text("", encoding="utf-8", newline="\n")
        (theirs / (f"{name}.exe" if WINDOWS else name)).chmod(0o755)
    env["PATH"] = os.pathsep.join((str(theirs), env["PATH"]))
    return subprocess.run(
        [str(python), "-m", "chartbook._launcher", *arguments],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env={**env, **variables}, timeout=60,
    )


class TestAProjectWithOnlyTheClient:

    def test_with_no_tool_a_command_says_what_to_install(self, client):
        for arguments in (["run"], ["ls"], ["run", "--help"]):
            done = _run(client, *arguments)
            assert (done.returncode, done.stdout, done.stderr) == (1, "", NO_TOOL), arguments

    def test_with_json_what_stops_it_is_the_document(self, client, tmp_path):
        """A script that asked for JSON reads why there is none of what it asked for, and is not left with nothing to parse."""
        gone = str(tmp_path / "gone" / "chartbook")
        for arguments, variables, command, message in (
            (["ls", "versions", "--json"], {}, "ls versions", "The chartbook command is now a package of its own."),
            (["run", "--json"], {"CHARTBOOK_TOOL": gone}, "run", f"CHARTBOOK_TOOL names {gone}, and there is no such file."),
            (["no-such-command", "--json"], {}, None, "The chartbook command is now a package of its own."),
        ):
            done = _run(client, *arguments, **variables)
            said = json.loads(done.stdout)
            assert not wrong_with(said), wrong_with(said)
            assert (done.returncode, said["ok"], said["command"], said["error"]["message"]) == (1, False, command, message)
            assert message in done.stderr
            assert "uv tool install chartbook-cli" in said["error"]["hint"] or "unset it" in said["error"]["hint"]

    def test_with_neither_uv_nor_pipx_it_is_pip(self, tmp_path):
        """Someone with conda alone was sent to two installers they do not have (0.9.0's review)."""
        said = _run(make_environment(tmp_path / "conda"), "run", installers=()).stderr
        first, how = said.replace("Install it in this environment:", "Install it once, for every project:").rsplit("    ", 1)
        assert first == NO_TOOL.rsplit("    ", 1)[0] and how.endswith("pip install chartbook-cli\n")

    def test_with_no_tool_the_version_is_the_clients(self, client):
        done = _run(client, "--version")
        assert (done.returncode, done.stderr) == (0, f"\n{NO_TOOL}")
        assert done.stdout.splitlines() == [
            f"chartbook {__version__} (client, in this environment)",
            "chartbook-cli (tool) is not on this computer",
        ]

    def test_where_the_tool_is_from_before_0_9_the_version_says_how_to_replace_it(self, client, tmp_path):
        """`uv tool install chartbook-cli` alone is refused there: the old one has the same command."""
        old = tmp_path / "tools" / "chartbook"
        command = Path(_launcher.command_in(str(old), sys.platform))
        command.parent.mkdir(parents=True)
        command.write_text("", encoding="utf-8", newline="\n")
        command.chmod(0o755)
        (old / "uv-receipt.toml").write_text('[tool]\nrequirements = [{ name = "chartbook" }]\n', encoding="utf-8", newline="\n")
        done = _run(client, "--version", UV_TOOL_DIR=str(old.parent))
        assert done.stderr.endswith("\n\n    uv tool uninstall chartbook\n    uv tool install chartbook-cli\n")

    def test_with_no_tool_help_is_shown_and_then_what_to_install(self, client):
        done = _run(client, "--help")
        assert done.returncode == 0
        assert "chartbook snapshot" in done.stdout
        assert "uv tool install chartbook-cli" in done.stderr

    @needs_the_command
    def test_it_hands_over_to_the_named_tool(self, client):
        done = _run(client, "--version", CHARTBOOK_TOOL=str(TOOL))
        assert done.returncode == 0, done.stderr
        first, second = done.stdout.splitlines()
        assert first == f"chartbook {__version__} (client, in this environment)"
        assert second.startswith(f"chartbook-cli {__version__} (tool, ")
        helped = _run(client, "lock", "--help", CHARTBOOK_TOOL=str(TOOL))
        assert helped.returncode == 0 and "Usage: chartbook" in helped.stdout and helped.stderr == ""
        # The exit code is the tool's own: click's for a command there is none of
        assert _run(client, "no-such-command", CHARTBOOK_TOOL=str(TOOL)).returncode == 2

    @needs_the_command
    @on_mac_and_linux
    def test_it_finds_the_one_uv_installed(self, client, tmp_path):
        command = tmp_path / "tools" / "chartbook-cli" / "bin" / "chartbook"
        command.parent.mkdir(parents=True)
        command.symlink_to(TOOL)
        done = _run(client, "lock", "--help", UV_TOOL_DIR=str(tmp_path / "tools"))
        assert done.returncode == 0 and "Usage: chartbook" in done.stdout

    def test_a_stale_name_stops(self, client, tmp_path):
        gone = str(tmp_path / "gone" / "chartbook")
        done = _run(client, "run", CHARTBOOK_TOOL=gone)
        assert done.returncode == 1 and done.stdout == ""
        assert done.stderr.startswith(f"CHARTBOOK_TOOL names {gone}, and there is no such file.\n")

    @on_mac_and_linux
    def test_a_name_that_is_another_client_stops_after_one_step(self, client, tmp_path):
        """Two clients, each told that the other is the tool."""
        other = make_environment(tmp_path / "other")
        command = other.parent / "chartbook"
        command.write_text(
            f'#!/bin/sh\necho started >> "{tmp_path / "count"}"\nexec "{other}" -m chartbook._launcher "$@"\n', encoding="utf-8", newline="\n"
        )
        command.chmod(0o755)
        for arguments in (["run"], ["--version"]):
            (tmp_path / "count").unlink(missing_ok=True)
            done = _run(client, *arguments, CHARTBOOK_TOOL=str(command))
            assert done.returncode == 1
            assert f"CHARTBOOK_TOOL names {command}, and its environment, {tmp_path / 'other'}, has no ChartBook tool, only the client." in done.stderr
            assert (tmp_path / "count").read_text(encoding="utf-8") == "started\n"

    @on_mac_and_linux
    def test_a_name_that_leads_back_here_stops(self, client, tmp_path):
        """A script of one's own, in a folder of no environment, that starts this very client."""
        command = tmp_path / "bin" / "chartbook"
        command.parent.mkdir()
        command.write_text(
            f'#!/bin/sh\necho started >> "{tmp_path / "count"}"\nexec "{client}" -m chartbook._launcher "$@"\n', encoding="utf-8", newline="\n"
        )
        command.chmod(0o755)
        for arguments in (["run"], ["--version"]):
            (tmp_path / "count").unlink(missing_ok=True)
            done = _run(client, *arguments, CHARTBOOK_TOOL=str(command))
            assert done.returncode == 1 and "leads back to this environment" in done.stderr
            assert (tmp_path / "count").read_text(encoding="utf-8").count("started") == _launcher.MOST_STEPS

    @on_mac_and_linux
    def test_help_with_no_standard_output_and_a_shells_completion(self, client):
        closed = subprocess.run(["/bin/sh", "-c", f'"{client}" -m chartbook._launcher --help >&-'], stderr=subprocess.PIPE, text=True, encoding="utf-8")
        assert "Traceback" not in closed.stderr
        asked = _run(client, _CHARTBOOK_COMPLETE="bash_complete", COMP_WORDS="chartbook sna", COMP_CWORD="1")
        assert "snapshot" in asked.stdout and asked.stderr == ""
        # Empty, click takes it for nothing asked, and would run the command here
        assert _run(client, "run", _CHARTBOOK_COMPLETE="").stderr == NO_TOOL


@needs_the_command
class TestOnePackageInOneEnvironment:

    def test_the_version_is_said_as_it_was(self):
        done = subprocess.run([str(TOOL), "--version"], capture_output=True, text=True, encoding="utf-8")
        assert (done.returncode, done.stdout) == (0, f"chartbook, version {__version__}\n")

    def test_it_is_called_chartbook_whatever_file_it_is_started_by(self):
        """Windows gives a command found by its PATHEXT as `chartbook.EXE`, and help and errors said that."""
        start = "import sys; sys.argv[:] = ['C:/x/chartbook.EXE', *sys.argv[1:]]; from chartbook._launcher import main; sys.exit(main())"
        for arguments, said in ((["--version"], f"chartbook, version {__version__}\n"), (["ls", "--help"], "Usage: chartbook ls ")):
            done = subprocess.run([sys.executable, "-c", start, *arguments], capture_output=True, text=True, encoding="utf-8")
            assert done.stdout.startswith(said)

    def test_the_variable_a_build_sets_for_its_own_commands_brings_them_here(self):
        done = subprocess.run(
            [str(TOOL), "lock", "--help"], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "CHARTBOOK_TOOL": str(TOOL)}
        )
        assert done.returncode == 0 and "Usage: chartbook" in done.stdout


def test_the_tool_does_not_look_in_the_projects_pythonpath(tmp_path, monkeypatch):
    """Packages of another Python there stopped the tool, and a project's own click.py was taken for click."""
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(tmp_path), str(Path(chartbook.__file__).parent.parent)]))
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    before = list(sys.path)
    _launcher._leave_the_projects_path()
    assert sys.path == before  # an environment that is not the command's own is the project's, perhaps
    monkeypatch.setattr("chartbook._surroundings._made_for_the_command", lambda: True)
    _launcher._leave_the_projects_path()
    assert sys.path == before[1:] and os.environ["PYTHONPATH"].startswith(str(tmp_path))
