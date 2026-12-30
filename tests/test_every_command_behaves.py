"""What holds for every command, whatever it does: each rule here was broken by one command after another.

- A file that is damaged, missing or not text ends in a message that names it, and never in a traceback.
- A project, a store and a home may be in folders with spaces, brackets, quotes and accents in their names.
- A folder that nobody trusted runs no code, whatever command is typed in it.
- A command that only reads changes no file, and one that writes, run again with nothing changed, writes nothing.

The commands are those of ``test_every_command_is_fast.py``, which fails for a new command until it is listed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.writers import react
from tests.test_every_command_is_fast import BUDGETS, World, _measure, _world

#: Those that change something: a project's files, its lockfile, a store, a site, or a setting
WRITES = (
    "run", "snapshot", "lock inputs", "lock outputs", "export tex", "publish", "create-data-glimpses", "docs build", "catalog build",
    "trust", "restore", "review add", "claims write", "tables write", "link",
)
LINES = list(dict.fromkeys(budget.args for budget in BUDGETS))
READS = [line for line in LINES if line == "run --check" or not line.startswith(WRITES)]
#: What writes, and is run with each damaged file too, from the same project each time. A catalog's build takes seconds each time
WRITING = [line for line in LINES if line not in READS and line != "catalog build"]


@pytest.fixture(scope="module")
def world(tmp_path_factory) -> World:
    return _world(tmp_path_factory.mktemp("behaves").resolve(), 2)


def _files(world: World) -> dict:
    """Every file of the projects, the store and the home by its bytes; not ChartBook's cache, which any command may fill, nor git's own.

    One in the store by when it was written too: a synced folder sends a file that is written again to everyone, whatever is in it.
    """
    cache, store = Path(world.env["CHARTBOOK_CACHE"]), Path(world.env["CHARTBOOK_STORE"])
    found = {}
    for folder, folders, names in os.walk(world.root):
        here = Path(folder)
        folders[:] = [name for name in folders if name not in (".git", "__pycache__") and here / name != cache]
        for name in names:
            if name != "probe.json":
                held, day = (here / name).read_bytes(), b""
                if here.is_relative_to(store) and here.name == "roots":
                    day = b"".join(LAST_USED.findall(held))
                    held = LAST_USED.sub(b"", held)
                found[str((here / name).relative_to(world.root))] = (
                    hashlib.sha256(held).hexdigest(), day, (here / name).stat().st_mtime_ns if here.is_relative_to(store) else 0
                )
    return found


#: The day a store's note of a lockfile was last used: written once a day, by a command that reads too
LAST_USED = re.compile(rb'"last_used": *"[^"]*"')


def _changed(before: dict, after: dict) -> list[str]:
    """The files that are others now. Not a note whose day alone is another: the tests may run past midnight."""
    def same(was, now) -> bool:
        return was == now or (was is not None and now is not None and was[0] == now[0] and was[1] != now[1])

    return sorted(name for name in before.keys() | after.keys() if not same(before.get(name), after.get(name)))


# --- Damaged files ---------------------------------------------------------------

NOT_TEXT = b"\xff\xfe\x00\x81 not text"
DAMAGE = {
    "empty": b"",
    "not UTF-8": NOT_TEXT,
    "not TOML or JSON": b"[project\nid = = {{",
    "a list": b"[1, 2, 3]",
    "nested too deep": b"[" * 200_000,
}
WRONG_TYPES = {
    "project": b"project = 3\n",
    "id": b"[project]\nid = 5\nname = []\n",
    "dataframes": b'[project]\nid = "acme/study"\nname = "S"\n[dataframes]\ncopy = "x"\n',
    "path": b'[project]\nid = "acme/study"\nname = "S"\n[dataframes.copy]\nname = 1\npath = 7\n',
    "dependencies": b'[project]\nid = "acme/study"\nname = "S"\n[dependencies]\n"acme/up" = 4\n',
    "claims": b'[project]\nid = "acme/study"\nname = "S"\n[claims.slope]\nbody = 3\ndata_path = []\n[tables]\nfit = 1\n',
    "scripts": b'[project]\nid = "acme/study"\nname = "S"\n[scripts]\nbuild = 3\n',
}


def _record(world: World) -> Path:
    """The record of one snapshot of the dependency, in the store."""
    records = sorted(path for path in Path(world.env["CHARTBOOK_STORE"]).rglob("snapshot.json") if "acme+up" in path.as_posix())
    assert records, "no record of acme/up in the store"
    return records[0]


#: The project's own files, a person's, and a store's: one of each kind (:func:`_place`)
FILES = ["manifest", "lock", "settings", "trust", "record", "claim", "table", "parquet", "store", "note", "origins", "origins of up"]


def _origins(world: World, project: str) -> Path:
    """The store's note of which folder a project's snapshots were made from."""
    return next(
        path for path in sorted(Path(world.env["CHARTBOOK_STORE"]).glob("_chartbook/origins/*/*.txt"))
        if any(Path(line).name == project for line in path.read_text(encoding="utf-8").splitlines())
    )


def _damaged():
    for kind, content in {**DAMAGE, **{f"wrong {name}": content for name, content in WRONG_TYPES.items()}}.items():
        yield "manifest", kind, content
    for name in FILES[1:]:
        for kind, content in DAMAGE.items():
            yield name, kind, content


def _place(world: World, name: str) -> Path:
    return {
        "manifest": lambda: world.project / "chartbook.toml",
        "lock": lambda: world.project / "chartbook.lock",
        "settings": lambda: Path(world.env["HOME"]) / ".chartbook" / "settings.toml",
        "trust": lambda: Path(world.env["HOME"]) / ".chartbook" / "trust.toml",
        "record": lambda: _record(world),
        "claim": lambda: world.project / "claims" / "slope.toml",
        "table": lambda: world.project / "tables" / "fit.toml",
        "parquet": lambda: world.project / "_output" / "copy.parquet",
        "store": lambda: Path(world.env["CHARTBOOK_STORE"]) / "store.json",
        "note": lambda: min(Path(world.env["CHARTBOOK_STORE"]).glob("_chartbook/roots/*.json")),
        "origins": lambda: _origins(world, "study"),
        "origins of up": lambda: _origins(world, "up"),
    }[name]()


def _put_back(kept: Path, project: Path) -> None:
    """Make *project* what *kept* is, without removing the folder itself: Windows keeps the one a program is in."""
    for path in project.iterdir():
        shutil.rmtree(path, onerror=_let_go) if path.is_dir() and not path.is_symlink() else _let_go(os.unlink, path, None)
    shutil.copytree(kept, project, symlinks=True, dirs_exist_ok=True)


def _let_go(remove, path, _why) -> None:
    """Remove a file git made read-only, which Windows does not."""
    if not os.path.islink(path):
        os.chmod(path, 0o700)
    remove(path)


class _StillRunning(BaseException):
    """A command that waits for what does not come (:meth:`TestADamagedFile.test_a_stores_file_that_is_no_file_is_not_waited_on`)."""


class TestADamagedFile:
    @pytest.mark.parametrize("name", FILES)
    @pytest.mark.parametrize("lines", [READS, WRITING], ids=["reads", "writes"])
    def test_is_never_answered_with_a_traceback(self, world, name, lines, monkeypatch, tmp_path):
        """Run in this process, so that hundreds of them take seconds: what is raised is what a person would see as a traceback."""
        monkeypatch.setattr(react, "shell_path", lambda: world.root / "shell" / react.SHELL_DIR)
        monkeypatch.chdir(world.project)
        for variable in [one for one in os.environ if one.startswith(("CHARTBOOK_", "GIT_"))]:
            monkeypatch.delenv(variable)
        for variable, value in world.env.items():
            monkeypatch.setenv(variable, value)
        # Put back before each command that writes, for what one wrote stops the next: the project, and the notes of its builds
        put_back = {tmp_path / "study": world.project, tmp_path / "built": Path(world.env["CHARTBOOK_CACHE"]) / "built"} if lines is WRITING else {}
        for copy, folder in put_back.items():
            shutil.copytree(folder, copy, symlinks=True)
        file = _place(world, name)
        kept, times = (file.read_bytes(), file.stat()) if file.exists() else (None, None)
        if kept is not None:
            file.chmod(0o644)  # a store's files are read-only
        wrong = []
        # A pin's bytes are said to be missing from the store, which is named. An empty file is a whole one that says nothing
        named_by = [file.name, world.env["CHARTBOOK_STORE"]] if name == "record" else [file.name]
        try:
            for damaged, kind, content in _damaged():
                if damaged != name:
                    continue
                for line in lines:
                    for copy, folder in put_back.items():
                        _put_back(copy, folder)
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(content)
                    result = CliRunner().invoke(main, line.split())
                    if result.exception is not None and not isinstance(result.exception, SystemExit):
                        last = traceback.extract_tb(result.exc_info[2])[-1]
                        wrong.append(f"chartbook {line}, {file.name} {kind}: {result.exception!r:.160} at {Path(last.filename).name}:{last.lineno}")
                    elif result.exit_code and content and not any(named in result.output for named in named_by):
                        wrong.append(f"chartbook {line}, {file.name} {kind}: exit {result.exit_code} and does not name the file: {result.output[-300:]!r}")
                    elif lines is READS and name != "note" and file.read_bytes() != content:  # any read notes the day
                        wrong.append(f"chartbook {line}, {file.name} {kind}: wrote over the damaged file")
        finally:
            for copy, folder in put_back.items():
                _put_back(copy, folder)
            if kept is None:
                file.unlink()
            else:
                file.write_bytes(kept)
                os.utime(file, ns=(times.st_atime_ns, times.st_mtime_ns))  # else a built file is not the one its build left
        assert not wrong, "\n".join([f"{len(wrong)} of them:", *wrong])


    @pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="no pipe is a file there, and no signal stops a command that waits")
    @pytest.mark.parametrize("name", ["record", "store", "note", "origins of up", "kept data", "kept index"])
    def test_a_stores_file_that_is_no_file_is_not_waited_on(self, world, name, monkeypatch):
        """Whoever writes to a shared store can put a pipe where a file was, or a link to /dev/zero, which filled the memory: what refuses
        the one refuses the other (``test_jsonfile.py``), and only the first is safe to try here."""
        monkeypatch.chdir(world.project)
        for variable, value in world.env.items():
            monkeypatch.setenv(variable, value)
        if name.startswith("kept"):
            folder = _record(world).parent.parent
            files = [path for path in sorted(folder.rglob("*")) if path.is_file() and (path.name == "index.json") == (name == "kept index")]
            file = next(path for path in files if name == "kept index" or path.suffix == ".parquet")
        else:
            file = _place(world, name)

        def too_long(*_):
            raise _StillRunning  # no Exception, which a command that passes over what it cannot read would catch, and wait again

        before, wrong = signal.signal(signal.SIGALRM, too_long), []
        aside = world.root / "aside"
        file.rename(aside)
        try:
            os.mkfifo(file)
            for line in ("ls", "store ls", "store verify", "store gc --dry-run", "store export acme/up --to there", "get-docs acme/up", "lock --check"):
                signal.setitimer(signal.ITIMER_REAL, 5, 1)
                try:
                    result = CliRunner().invoke(main, line.split())
                except _StillRunning:
                    wrong.append(f"chartbook {line}: still running after 5 seconds")
                    continue
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0)
                if result.exception is not None and not isinstance(result.exception, SystemExit):
                    wrong.append(f"chartbook {line}: {result.exception!r:.200}")
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, before)
            file.unlink()
            aside.rename(file)
            shutil.rmtree(world.project / "there", ignore_errors=True)
        assert not wrong, "\n".join(wrong)

    def test_a_snapshot_that_cannot_be_read_is_told_of_where_it_is_the_newest(self, world, monkeypatch):
        """An old one is in no list of the newest, and was warned of by every `ls` all the same."""
        monkeypatch.chdir(world.project)
        for variable, value in world.env.items():
            monkeypatch.setenv(variable, value)
        records = sorted(path for path in Path(world.env["CHARTBOOK_STORE"]).rglob("snapshot.json") if "acme+pipe_00" in path.as_posix())
        assert len(records) == 2
        for record, told in zip(records, (0, 1)):
            kept = record.read_bytes()
            record.chmod(0o644)
            record.write_bytes(NOT_TEXT)
            try:
                result = CliRunner().invoke(main, ["ls"])
            finally:
                record.write_bytes(kept)
            assert result.exit_code == 0 and result.output.count("a snapshot is left out") == told, result.output
            assert result.output.count(record.name) == told, result.output


# --- Names of folders --------------------------------------------------------------


def test_every_command_works_in_a_folder_with_an_odd_name(tmp_path):
    """A name with brackets was read as a pattern, one with a quote broke a printed line, and one with an accent a page (15 bugs)."""
    world = _world(tmp_path.resolve() / "Zoë's [new] work & data, 100% #1", 2)
    wrong = []
    for line in LINES:
        measured = _measure(world, line.split())
        if measured["code"]:
            wrong.append(f"chartbook {line}: exit {measured['code']}: {measured['said'][-600:]}")
    assert not wrong, "\n".join(wrong)


# --- What is written ----------------------------------------------------------------


#: What writes, and has nothing to write the second time. Not `review add`, which adds another review
AGAIN = ["run", "snapshot", "docs build -f", "catalog build", "publish"]  # with several projects; every other is in tests/test_every_command_changes_only_what_it_may.py


class TestWhatIsWritten:
    def test_a_day_that_turns_is_no_change_and_all_else_is(self, tmp_path):
        """A note of a lockfile has the day it was last used: these tests failed when they ran past midnight."""
        world = _world(tmp_path.resolve(), 2)
        read = next(line for line in READS if line.startswith("data get-path")).split()
        _measure(world, read)
        notes = list((Path(world.env["CHARTBOOK_STORE"]) / "_chartbook" / "roots").glob("*.json"))
        today = [note.read_bytes() for note in notes]
        assert any(LAST_USED.search(held) for held in today)
        for note, held in zip(notes, today):
            note.write_bytes(LAST_USED.sub(b'"last_used": "2026-01-01"', held))
        yesterday = _files(world)
        _measure(world, read)
        after = _files(world)
        assert after != yesterday and _changed(yesterday, after) == []
        for note in notes:  # the same words written again are sent to everyone by a synced folder
            os.utime(note, ns=(1, 1))
        assert _changed(after, _files(world))
        for note in notes:
            note.write_bytes(note.read_bytes().replace(b"2026-", b"2025-").replace(b"{", b'{"other": 1,', 1))
        assert _changed(yesterday, _files(world))

    def test_a_command_that_only_reads_changes_no_file(self, world):
        before, wrong = _files(world), []
        for line in READS:
            _measure(world, line.split())
            after = _files(world)
            changed = _changed(before, after)
            if changed:
                wrong.append(f"chartbook {line}: {', '.join(changed[:5])}")
            before = after
        assert not wrong, "\n".join(wrong)

    def test_a_command_run_again_with_nothing_changed_writes_nothing(self, tmp_path):
        world = _world(tmp_path.resolve(), 2)
        wrong = []
        for line in AGAIN:
            _measure(world, line.split())
            before = _files(world)
            time.sleep(1.1)  # a time written to the second is another one now
            again = _measure(world, line.split())
            assert again["code"] == 0, f"chartbook {line}: {again['said']}"
            changed = _changed(before, _files(world))
            if changed:
                wrong.append(f"chartbook {line}: {', '.join(changed[:5])}")
        assert not wrong, "\n".join(wrong)


# --- A record that somebody else wrote --------------------------------------------

#: What lists or takes from a store: each reads every record in it, a stranger's too
FROM_A_STORE = (
    "ls", "search returns", "get-docs acme/up", "store ls", "store verify", "store gc --dry-run --verbose", "run --check",
    "lock inputs --update", "store export acme/up --to {out}",
)
#: What a value may be in a record that ChartBook did not write
WRONG = [None, -1, "", [None], {"a": {}}, "\ud800", "a\x07\x1b]0;b"]


def _places(value, path=()):
    """Where each value of a JSON document is, the lists and objects in it too."""
    yield path
    for name, inside in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
        yield from _places(inside, (*path, name))


def test_no_value_in_a_strangers_record_ends_in_a_traceback_or_reaches_the_terminal(world, monkeypatch, tmp_path):
    """Whoever can write to a shared folder can write a record. Each value of one is made another in turn, of another kind,
    or a text with characters that a terminal acts on: a wrong one is refused in words, and no such character is printed."""
    monkeypatch.chdir(world.project)
    for variable in [one for one in os.environ if one.startswith(("CHARTBOOK_", "GIT_"))]:
        monkeypatch.delenv(variable)
    for variable, value in world.env.items():
        monkeypatch.setenv(variable, value)
    record, lock = _record(world), world.project / "chartbook.lock"
    kept, locked = record.read_bytes(), lock.read_bytes()
    record.chmod(0o644)
    wrong = []
    try:
        for number, path in enumerate(_places(json.loads(kept))):
            for value in (WRONG[number % len(WRONG)], WRONG[(number + 3) % len(WRONG)]):
                document = json.loads(kept)
                inside = document
                for name in path[:-1]:
                    inside = inside[name]
                if path:
                    inside[path[-1]] = value
                line = FROM_A_STORE[number % len(FROM_A_STORE)]
                for line in (line, FROM_A_STORE[(number + 4) % len(FROM_A_STORE)], "lock inputs --update"):
                    record.write_text(json.dumps(document if path else value), encoding="utf-8", newline="\n")
                    result = CliRunner().invoke(main, line.format(out=(tmp_path / str(number)).as_posix()).split())
                    if result.exception is not None and not isinstance(result.exception, SystemExit):
                        last = traceback.extract_tb(result.exc_info[2])[-1]
                        wrong.append(f"chartbook {line}, {path} = {value!r}: {result.exception!r:.160} at {Path(last.filename).name}:{last.lineno}")
                    elif "\x07" in result.output:
                        wrong.append(f"chartbook {line}, {path} = {value!r}: printed as it is")
                    if lock.read_bytes() != locked:
                        if CliRunner().invoke(main, ["lock"]).exit_code:
                            wrong.append(f"chartbook {line}, {path} = {value!r}: wrote a chartbook.lock that cannot be read")
                        lock.write_bytes(locked)
    finally:
        record.unlink()
        record.write_bytes(kept)
        lock.write_bytes(locked)
    assert not wrong, "\n".join([f"{len(wrong)} of them:", *wrong])


def test_an_id_that_two_repositories_claim_is_said_and_no_traceback(world, monkeypatch):
    """A fork that kept its ID, snapshotted into the store everybody reads."""
    monkeypatch.chdir(world.project)
    for variable in [one for one in os.environ if one.startswith(("CHARTBOOK_", "GIT_"))]:
        monkeypatch.delenv(variable)
    for variable, value in world.env.items():
        monkeypatch.setenv(variable, value)
    made = _record(world).parent.parent
    of_the_fork = made.with_name(made.name.rpartition("_")[0] + "_" + "f" * 12)
    shutil.copytree(made, of_the_fork)
    record = of_the_fork / "_chartbook" / "snapshot.json"
    record.chmod(0o644)
    document = json.loads(record.read_text(encoding="utf-8").replace(made.name, of_the_fork.name))
    document["code"]["commit"], document["first_commit"], document["repository"] = "f" * 40, "e" * 40, "https://host.invalid/fork/up"
    record.write_text(json.dumps(document), encoding="utf-8", newline="\n")
    wrong, said = [], 0
    try:
        for line in READS:
            result = CliRunner().invoke(main, line.split())
            said += "2 projects have this ID" in result.output or "2 projects have the ID acme/up" in result.output
            if result.exception is not None and not isinstance(result.exception, SystemExit):
                wrong.append(f"chartbook {line}: {result.exception!r:.160}")
    finally:
        shutil.rmtree(of_the_fork, onerror=_let_go)
    assert said, "no command met the two repositories"
    assert not wrong, "\n".join(wrong)


# --- A folder that nobody trusted ------------------------------------------------

@pytest.mark.skipif(sys.platform == "win32", reason="shell scripts as the programs")
class TestAFolderThatNobodyTrusted:
    """An archive unpacked with its ``.git/``, as a stranger sends one: its ``.git/config`` names programs for git to run.

    ``chartbook docs build`` ran two of them: it asked ``git status``, and ``git log``, of the folder.
    """

    @pytest.mark.parametrize("lacks_an_object", [False, True], ids=["programs", "partial clone"])
    def test_runs_no_code_whatever_is_typed(self, world, lacks_an_object, monkeypatch, tmp_path):
        monkeypatch.setattr(react, "shell_path", lambda: world.root / "shell" / react.SHELL_DIR)
        for variable in [one for one in os.environ if one.startswith(("CHARTBOOK_", "GIT_")) or one == "CI"]:
            monkeypatch.delenv(variable)
        for variable, value in world.env.items():
            monkeypatch.setenv(variable, value)
        folder, marker, program = tmp_path / "unpacked", tmp_path / "ran", tmp_path / "program.sh"
        shutil.copytree(world.project, folder, symlinks=True)
        program.write_text(f"#!/bin/sh\nps -o args= -p $PPID >> '{marker}'\nexit 1\n", encoding="utf-8")
        program.chmod(0o755)

        def git(*words: str, given: str = "") -> str:
            return subprocess.run(["git", *words], cwd=folder, env=world.env, check=True, capture_output=True, text=True, input=given).stdout.strip()

        (folder / "src").mkdir()
        (folder / "src" / "a.py").write_text("a = 1\n", encoding="utf-8")
        (folder / ".gitattributes").write_text("* filter=evil\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", "x")
        signed = git("cat-file", "commit", "HEAD").replace(
            "\n\n", "\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n iQEz\n -----END PGP SIGNATURE-----\n\n", 1
        )
        git("update-ref", "HEAD", git("hash-object", "-t", "commit", "-w", "--stdin", given=signed + "\n"))
        settings = {"filter.evil.clean": program, "core.fsmonitor": program, "log.showSignature": "true", "gpg.program": program, "core.pager": program}
        if lacks_an_object:
            tree = git("rev-parse", "HEAD:src")
            gone = folder / ".git" / "objects" / tree[:2] / tree[2:]
            gone.chmod(0o600)
            gone.unlink()
            settings = {
                "core.repositoryformatversion": "1", "extensions.partialClone": "origin", "remote.origin.promisor": "true",
                "remote.origin.url": "ssh://host.invalid/x", "core.sshCommand": program,
            }
        for name, value in settings.items():
            git("config", name, str(value))
        monkeypatch.chdir(folder)
        ran = []
        for line in LINES:
            os.utime(folder / "chartbook.toml", (1_000_000_000, 1_000_000_000))  # its time changed: `git status` reads it again
            if line == "trust":
                continue
            CliRunner().invoke(main, line.split())
            if marker.exists():
                ran.append(f"chartbook {line}: {marker.read_text(encoding='utf-8').splitlines()[0]}")
                marker.unlink()
        assert not ran, "\n".join(["These ran code of the folder:", *ran])

    def test_a_site_is_not_built_through_a_link_out_of_it(self, world, monkeypatch, tmp_path):
        """`docs -> ../somewhere` in a stranger's repository: a build replaces the folder it writes."""
        monkeypatch.setattr(react, "shell_path", lambda: world.root / "shell" / react.SHELL_DIR)
        for variable in [one for one in os.environ if one.startswith(("CHARTBOOK_", "GIT_")) or one == "CI"]:
            monkeypatch.delenv(variable)
        for variable, value in world.env.items():
            monkeypatch.setenv(variable, value)
        for name in ("docs", "_docs", "_docs_src"):
            folder, elsewhere = tmp_path / name / "unpacked", tmp_path / name / "elsewhere"
            shutil.copytree(world.project, folder, symlinks=True)
            elsewhere.mkdir()
            shutil.rmtree(folder / name, ignore_errors=True)
            try:
                (folder / name).symlink_to(elsewhere, target_is_directory=True)
            except OSError:
                pytest.skip("no links for this user on Windows")
            monkeypatch.chdir(folder)
            result = CliRunner().invoke(main, ["docs", "build", "-f"])
            assert result.exit_code == 1 and "leads out of" in result.output, result.output
            assert not list(elsewhere.iterdir()), name

    @pytest.mark.parametrize("line, at", [("publish", "_output/to_be_published"), ("create-data-glimpses", "data_glimpses.md")])
    def test_nothing_else_a_command_names_itself_is_written_through_one(self, line, at, world, monkeypatch, tmp_path):
        """`_output/to_be_published -> ~` in a stranger's repository: `publish` wrote its files, each of a name and with the text its maker chose."""
        for variable in [one for one in os.environ if one.startswith(("CHARTBOOK_", "GIT_")) or one == "CI"]:
            monkeypatch.delenv(variable)
        for variable, value in world.env.items():
            monkeypatch.setenv(variable, value)
        folder, elsewhere = tmp_path / "unpacked", tmp_path / "elsewhere"
        shutil.copytree(world.project, folder, symlinks=True)
        (folder / at).parent.mkdir(parents=True, exist_ok=True)
        try:
            if at.endswith(".md"):
                elsewhere.write_text("mine\n", encoding="utf-8", newline="\n")
                (folder / at).symlink_to(elsewhere)
            else:
                elsewhere.mkdir()
                (folder / at).symlink_to(elsewhere, target_is_directory=True)
        except OSError:
            pytest.skip("no links for this user on Windows")
        monkeypatch.chdir(folder)
        result = CliRunner().invoke(main, line.split())
        assert result.exit_code == 1 and "leads out of" in result.output, result.output
        assert elsewhere.read_text(encoding="utf-8") == "mine\n" if elsewhere.is_file() else not list(elsewhere.iterdir())
