"""Tests for ``[scripts]`` and ``chartbook run``: ``chartbook.run``.

This is the first part of step 4 of ``docs_src/design/overview.md``. A
pipeline names its commands, and ``chartbook run`` runs one of them in it.
It never builds in a folder the pipeline depends on, and it builds a git
dependency once, in a clean copy.

The scripts here are one-line shell commands that leave a file behind, so
a test can see what ran, where and in what order.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import _say, config, index, lock, run, snapshot
from chartbook.cli import main
from chartbook.gitcache import GitCache, forget_built, is_built, mark_built
from chartbook.manifest import load_manifest, read_scripts
from chartbook.missing import _quoted
from chartbook.run import _STOP_ON_FAILURE, RunError, Step, _batch_script, execute, plan
from chartbook.store import default_store

posix = pytest.mark.skipif(os.name == "nt", reason="the scripts here are POSIX shell")

# Appends the pipeline's name to one shared file, so the order can be read back
LOG = 'echo "$(basename "$PWD")" >> ../order.log'


def _pipeline(directory: Path, scripts=None, dependencies=None, **tables) -> Path:
    table = {"project": {"id": directory.name}, **tables}
    if scripts is not None:
        table["scripts"] = scripts
    if dependencies is not None:
        table["dependencies"] = dependencies
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")
    return directory


def _order(work: Path) -> list:
    log = work / "order.log"
    return log.read_text(encoding="utf-8").split() if log.exists() else []


def _git(directory: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *arguments],
        cwd=directory,
        capture_output=True,
        text=True,
        check=True, encoding="utf-8", errors="replace"
    )
    return result.stdout.strip()


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


def _commit(work: Path) -> None:
    """Commit everything under *work*, making it a repository if it is not one.

    Built data, lockfiles and logs are git-ignored, as in a real project.
    """
    if not (work / ".git").exists():
        (work / ".gitignore").write_text("chartbook.lock\n_data/\n_output/\n*.log\n", encoding="utf-8", newline="\n")
        _git(work, "init", "--quiet", "-b", "main")
    _git(work, "add", "-A")
    _git(work, "commit", "--quiet", "--allow-empty", "-m", "Work")


def _with_data(directory: Path, scripts=None, dependencies=None) -> Path:
    """A pipeline that declares one dataframe, which is a file kept in git."""
    _pipeline(
        directory, scripts, dependencies, dataframes={"x": {"path": "./x.parquet", "docs": "d"}}
    )
    (directory / "x.parquet").write_bytes(directory.name.encode())
    return directory


@pytest.fixture
def chain(work):
    """``top`` depends on ``middle``, which depends on ``bottom``. Each logs its name.

    They are in one repository, and ``bottom`` and ``middle`` each have a
    snapshot, so what depends on them has something to pin.
    """
    _with_data(work / "bottom", {"build": LOG})
    _with_data(work / "middle", {"build": LOG}, {"bottom": {"path": "../bottom"}})
    top = _with_data(work / "top", {"build": LOG}, {"middle": {"path": "../middle"}})
    _commit(work)
    snapshot.make(work / "bottom")
    # A snapshot carries its lineage, so middle pins bottom first
    lock.pin(work / "middle")
    snapshot.make(work / "middle")
    return top


def _catalog(work: Path, *members: str) -> Path:
    """Make *work* a catalog of the pipelines in the folders named."""
    (work / "chartbook.toml").write_text(
        tomli_w.dumps(
            {
                "project": {"type": "catalog"},
                "pipelines": {name: {"path": name} for name in members},
            }
        ), encoding="utf-8", newline="\n"
    )
    return work


class TestScripts:
    """``[scripts]`` as the manifest loader reads it."""

    def test_named_commands(self):
        raw = {"scripts": {"build": "doit", "test": "pytest", "fetch.wrds": "python pull.py"}}
        assert read_scripts(raw) == raw["scripts"]

    def test_none(self):
        assert read_scripts({}) == {}
        assert read_scripts({"scripts": {}}) == {}

    def test_the_build_field_of_the_project_table_is_the_build_script(self):
        assert read_scripts({"project": {"build": "doit"}}) == {"build": "doit"}
        both = {"project": {"build": "doit"}, "scripts": {"build": "doit", "test": "pytest"}}
        assert read_scripts(both) == {"build": "doit", "test": "pytest"}

    def test_given_twice_and_differently_is_refused(self):
        raw = {"project": {"build": "make"}, "scripts": {"build": "doit"}}
        with pytest.raises(ValueError, match="given twice, and differently"):
            read_scripts(raw)

    @pytest.mark.parametrize(
        "scripts, message",
        [
            ("doit", "must be a table of named commands"),
            ({"build": ""}, "'build' must be a command"),
            ({"build": ["doit"]}, "'build' must be a command"),
            ({"build": {"cmd": "doit"}}, "'build' must be a command"),
            ({"my build": "doit"}, "is not a name a script can have"),
            ({"a/b": "doit"}, "is not a name a script can have"),
            ({"": "doit"}, "is not a name a script can have"),
        ],
    )
    def test_a_malformed_table_is_refused(self, scripts, message):
        with pytest.raises(ValueError, match=message):
            read_scripts({"scripts": scripts})

    def test_a_script_of_several_lines_is_kept_whole(self):
        script = "module load python\npython src/pull.py\n"
        assert read_scripts({"scripts": {"fetch": script}})["fetch"] == script

    def test_the_loaded_manifest_has_one_build_script_wherever_it_was_written(self, work):
        new_place = load_manifest(_pipeline(work / "a", {"build": "doit", "test": "pytest"}))
        assert new_place["scripts"] == {"build": "doit", "test": "pytest"}
        # Pages and the policy read it from the project table
        assert new_place["project"]["build"] == "doit"

        old_place = _pipeline(work / "b")
        (old_place / "chartbook.toml").write_text('[project]\nid = "b"\nbuild = "make"\n', encoding="utf-8", newline="\n")
        loaded = load_manifest(old_place)
        assert loaded["scripts"] == {"build": "make"} and loaded["project"]["build"] == "make"
        assert "scripts" not in load_manifest(_pipeline(work / "c"))

    def test_an_error_names_the_file(self, work):
        directory = _pipeline(work / "a", {"build": ""})
        with pytest.raises(ValueError) as e:
            load_manifest(directory)
        assert str(directory / "chartbook.toml") in str(e.value)

    def test_a_catalog_has_none(self, work):
        _pipeline(work / "p", {"build": "doit"})
        (work / "catalog.toml").write_text(
            tomli_w.dumps(
                {
                    "project": {"type": "catalog"},
                    "pipelines": {"p": {"path": "p"}},
                    "scripts": {"build": "doit"},
                }
            ), encoding="utf-8", newline="\n"
        )
        with pytest.raises(ValueError, match=r"a catalog has no \[scripts\]"):
            load_manifest(work)

    def test_the_index_lists_them(self, work):
        built = index.build_index(load_manifest(_pipeline(work / "a", {"test": "pytest", "build": "doit"})))
        assert built["records"][0]["scripts"] == {"build": "doit", "test": "pytest"}
        assert list(built["records"][0]["scripts"]) == ["build", "test"]
        bare = index.build_index(load_manifest(_pipeline(work / "b")))
        assert "scripts" not in bare["records"][0]


class TestPlan:
    def test_a_pipeline_alone(self, work):
        directory = _pipeline(work / "alone", {"build": "doit"})
        assert plan(directory) == [
            Step("alone", directory, "asked", {"build": "doit"}, has_dependencies=False)
        ]

    def test_a_folder_it_depends_on_is_not_in_the_order(self, chain):
        """It is somebody's working directory, and theirs to build."""
        (only,) = plan(chain)
        assert only.id == "top" and only.source == "asked" and only.has_dependencies

    def test_pipelines_that_are_not_asked_for_may_depend_on_each_other(self, work):
        """Nothing follows a path, so a loop out there is not this run's business."""
        a = _pipeline(work / "a", {"build": LOG}, {"b": {"path": "../b"}})
        _pipeline(work / "b", {"build": LOG}, {"a": {"path": "../a"}})
        assert [step.id for step in plan(a)] == ["a"]





    def test_a_manifest_that_cannot_be_read_names_the_file(self, work):
        """A catalog reads several in one run, so the error says which."""
        bad = _pipeline(work / "bad")
        (bad / "chartbook.toml").write_text("this is not toml\n", encoding="utf-8", newline="\n")
        with pytest.raises(ValueError) as e:
            plan(bad)
        assert str(bad / "chartbook.toml") in str(e.value)

    def test_no_manifest(self, work):
        with pytest.raises(RunError, match="No chartbook.toml in"):
            plan(work)

    def test_no_manifest_says_where_one_is(self, work):
        """Found by a bug hunt: a command typed in src/, or given the manifest or a folder that is not there, said only `No chartbook.toml in …`."""
        directory = _pipeline(work / "a", {"build": "doit"})
        (directory / "src").mkdir()
        with pytest.raises(RunError) as e:
            plan(directory / "src")
        assert str(e.value) == (
            f"No chartbook.toml in {(directory / 'src').resolve()}. It is inside the pipeline whose chartbook.toml "
            f"is in {directory.resolve()}: run the command there."
        )
        with pytest.raises(RunError) as e:
            plan(directory / "chartbook.toml")
        assert str(e.value).endswith(f"That is the manifest itself: give its folder, {directory.resolve()}.")
        with pytest.raises(RunError) as e:
            plan(work / "nowhere")
        assert str(e.value) == f"No chartbook.toml in {(work / 'nowhere').resolve()}. There is no such folder."
        _pipeline(work / "b", {"build": "doit"})
        with pytest.raises(RunError) as e:
            plan(work)  # the top of a repository of pipelines
        assert str(e.value) == f"No chartbook.toml in {work.resolve()}. The folders in it that hold a pipeline: a, b. Run the command in one of them."
        # And the same from the command line, for a snapshot and a pin too
        for command in (["run"], ["run", "--check"], ["snapshot"], ["lock", "inputs"]):
            result = CliRunner().invoke(main, [*command, "--project-dir", str(directory / "src")])
            assert result.exit_code == 1
            assert f"It is inside the pipeline whose chartbook.toml is in {directory.resolve()}" in result.output

    @pytest.mark.parametrize("command", [
        "run", "run --check", "run --frozen", "snapshot --as-is", "lock --check", "lock inputs", "lock inputs --check", "lock inputs --update",
        "lock outputs --as-is", "lineage", "restore", "publish", "upgrade", "create-data-glimpses",
    ])
    def test_every_command_finds_the_project_above(self, work, monkeypatch, command):
        """Found by a review: `run` refused in src/, where `audit` and `review ls` went on. One command after another, and one rule."""
        from chartbook.missing import _quoted

        directory = _pipeline(work / "a", {"build": "echo a>>built.log"}, files={"f": {"path": "f.txt"}})
        (directory / "f.txt").write_text("one\n", encoding="utf-8", newline="\n")
        (directory / "README.md").write_text("# A\n", encoding="utf-8", newline="\n")
        inside = directory / "src" / "deep"
        inside.mkdir(parents=True)
        _commit(work)
        assert CliRunner().invoke(main, ["trust", str(directory)]).exit_code == 0
        monkeypatch.chdir(inside)
        result = CliRunner().invoke(main, command.split())
        assert result.exit_code == 0, result.output
        assert result.stderr.count(f"Using the project in {_quoted(str(Path('..') / '..'))}, found above the current folder.") == 1, result.output
        if command == "run":
            assert (directory / "built.log").read_text(encoding="utf-8").split() == ["a"]  # built in the project's folder, by sh or cmd.exe
        # The folder that is named is that one, and no other
        named = CliRunner().invoke(main, [*command.split(), "--project-dir", str(inside)])
        assert named.exit_code != 0 and "No chartbook.toml in " in named.output, named.output

    def test_an_output_folder_typed_in_a_folder_inside_is_from_that_folder(self, work, monkeypatch):
        """Found by a review: `chartbook publish --publish-dir ../out`, typed in src/, staged beside the project and not in it, where `export tex` and `link` went by the current folder."""
        directory = _pipeline(work / "a", {}, files={"f": {"path": "f.txt"}})
        monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "react")
        monkeypatch.setenv("CHARTBOOK_SITE_THEME", "mono")
        for name in ("f.txt", "README.md"):
            (directory / name).write_text("one\n", encoding="utf-8", newline="\n")
        inside = directory / "src"
        inside.mkdir()
        assert CliRunner().invoke(main, ["trust", str(directory)]).exit_code == 0
        before = {path.name for path in work.iterdir()}
        monkeypatch.chdir(inside)
        for typed in (["publish", "--publish-dir", "../out"], ["docs", "build", "../site"], ["docs", "build", "here"]):
            result = CliRunner().invoke(main, typed)
            assert result.exit_code == 0, result.output
        assert (directory / "out" / "a" / "chartbook.toml").is_file() and (directory / "site" / "index.html").is_file() and (inside / "here" / "index.html").is_file()
        assert {path.name for path in work.iterdir()} == before  # nothing beside the project
        # What the next line names is found from here as well, and a default is the project's
        missing = CliRunner().invoke(main, ["docs", "open", "../other"])
        assert "\n  chartbook docs build ../other" in missing.output and str(directory / "other") in missing.output, missing.output
        assert CliRunner().invoke(main, ["docs", "build"]).exit_code == 0 and (directory / "docs" / "index.html").is_file()
        # Beside --project-dir, a folder is of the project that is named
        assert CliRunner().invoke(main, ["docs", "build", "named", "--project-dir", ".."]).exit_code == 0 and (directory / "named" / "index.html").is_file()

    def test_a_damaged_project_is_not_passed_over_for_one_above(self, work, monkeypatch):
        """Found by a review: with a chartbook.toml that is a folder, `run` said that the pipeline is the one further up, and to run it there."""
        _pipeline(work / "a", {"build": LOG})
        inside = work / "a" / "inner" / "src"
        inside.mkdir(parents=True)
        (work / "a" / "inner" / "chartbook.toml").mkdir()
        monkeypatch.chdir(inside)
        result = CliRunner().invoke(main, ["run"])
        assert result.exit_code == 1 and "is a folder, not a file." in result.output and "run the command there" not in result.output, result.output

    def test_a_malformed_table_names_the_file(self, work):
        directory = _pipeline(work / "a", {"build": "doit"}, {"x": "../x"})
        with pytest.raises(ValueError) as e:
            plan(directory)
        assert str(directory / "chartbook.toml") in str(e.value)


@posix
class TestExecute:
    def test_it_runs_in_the_pipelines_directory(self, work):
        assert execute("pwd > here.txt", work) == 0
        assert Path((work / "here.txt").read_text(encoding="utf-8").strip()).resolve() == work

    def test_several_lines_are_one_script(self, work):
        """What one line sets up, the next can use."""
        script = "NAME=rates\ncd .\necho $NAME > name.txt\n"
        assert execute(script, work) == 0
        assert (work / "name.txt").read_text(encoding="utf-8").strip() == "rates"

    def test_it_stops_at_the_first_command_that_fails(self, work):
        code = execute("echo one > one.txt\nfalse\necho two > two.txt\n", work)
        assert code != 0
        assert (work / "one.txt").exists() and not (work / "two.txt").exists()

    def test_the_exit_code_is_the_scripts(self, work):
        assert execute("exit 7", work) == 7

    def test_a_script_a_signal_stopped_is_a_failure_the_way_a_shell_reports_it(self, work):
        assert execute("kill -TERM $$", work) == 128 + 15

    def test_what_was_said_before_it_is_out_before_it_speaks(self, work):
        """In a log, the line that names a pipeline comes before its output."""
        program = (
            "from chartbook.run import execute\n"
            "print('before')\n"
            "execute('echo during', '.')\n"
            "print('after')\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", program], cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        assert result.stdout.split() == ["before", "during", "after"], result.stderr


class TestBatchScript:
    """On Windows a script of several lines goes in a batch file, and cmd runs a batch
    file to its end whatever each line returns, with the last line's exit code.
    Found by a reviewer: a failed pull followed by a render that worked reported
    success, where `bash -e` stops at the first failure. The file is made by a
    pure function, so this checks it on any OS; Windows itself was not run here."""

    def test_each_command_is_followed_by_a_stop_on_failure(self):
        text = _batch_script("python pull.py\npython render.py\n")
        assert text.splitlines() == ["@echo off", "python pull.py", _STOP_ON_FAILURE, "python render.py", _STOP_ON_FAILURE]
        assert text.endswith("\n")

    def test_the_stop_exits_with_the_failing_lines_own_code(self):
        assert _STOP_ON_FAILURE == "if %errorlevel% neq 0 exit /b %errorlevel%"

    def test_blank_lines_and_comments_run_nothing_so_are_not_checked(self):
        text = _batch_script("\nrem fetch, then render\n:: or so\nREM\n  \npython pull.py\n")
        assert text.splitlines() == [
            "@echo off", "", "rem fetch, then render", ":: or so", "REM", "  ", "python pull.py", _STOP_ON_FAILURE,
        ]

    def test_a_line_continued_with_a_caret_is_checked_where_it_ends(self):
        text = _batch_script("python x.py ^\n  --flag\ndir\n")
        assert text.splitlines() == ["@echo off", "python x.py ^", "  --flag", _STOP_ON_FAILURE, "dir", _STOP_ON_FAILURE]

    def test_a_name_that_merely_starts_with_rem_is_a_command(self):
        text = _batch_script("remove.exe\n")
        assert text.splitlines() == ["@echo off", "remove.exe", _STOP_ON_FAILURE]

    def test_execute_hands_cmd_that_file_on_windows(self, monkeypatch, work):
        """Stands in for Windows: `os.name` says nt, and a fake cmd reads the file it was given."""
        given = {}

        def fake_run(arguments, **options):
            given["arguments"] = arguments
            with open(arguments[-1], encoding="utf-8") as f:  # not Path: with os.name patched, Path() makes a WindowsPath
                given["text"] = f.read()
            given["cwd"] = options["cwd"]
            return 7

        monkeypatch.setattr(os, "name", "nt")
        monkeypatch.setattr(run, "_to_its_end", fake_run)
        assert execute("python pull.py\npython render.py\n", work) == 7
        assert given["arguments"][:3] == ["cmd", "/d", "/c"] and given["arguments"][3].endswith(".cmd")
        assert given["text"] == _batch_script("python pull.py\npython render.py\n")
        assert given["cwd"] == work
        assert not os.path.exists(given["arguments"][3])  # the file is removed after the run


@posix
class TestRun:
    def test_it_runs_where_it_was_asked_and_nowhere_else(self, chain, work):
        """Not in ``middle`` and not in ``bottom``: those are folders it depends on."""
        said = []
        report = run.run(chain, echo=said.append)
        assert _order(work) == ["top"]
        assert said[0] == "top: build"
        assert [step.id for step in report.ran] == ["top"]
        assert report.failed is None and report.exit_code == 0 and report.script == "build"


    def test_the_script_runs_every_time(self, chain, work):
        """The pipeline's own tool is what skips; this runs it."""
        run.run(chain, echo=lambda line: None)
        run.run(chain, echo=lambda line: None)
        assert _order(work) == ["top", "top"]


    def test_another_script_by_name(self, work):
        top = _pipeline(work / "top", {"build": LOG, "test": "echo tested >> ../order.log"})
        report = run.run(top, "test", echo=lambda line: None)
        assert _order(work) == ["tested"]
        assert report.script == "test" and [step.id for step in report.ran] == ["top"]

    def test_the_pipeline_asked_for_must_have_the_script(self, chain, work):
        with pytest.raises(RunError) as e:
            run.run(chain, "test")
        assert "top has no script named 'test'. It has: build." in str(e.value)
        assert 'To add it, in chartbook.toml:\n  [scripts]\n  test = ' in str(e.value)
        assert _order(work) == []  # found out before anything was run




@pytest.fixture
def reader(work):
    """``upstream`` builds a dataframe; ``reader`` reads its pinned copy.

    The upstream's build writes something new every time it runs, as a
    pipeline that pulls live data does. Each time it runs it says so in
    ``upstream_runs.log``. Both are in one repository, committed.
    """
    _pipeline(
        work / "upstream",
        {
            "build": "mkdir -p _data && date +%s%N > _data/x.parquet"
            " && echo run >> _data/x.parquet && echo ran >> ../upstream_runs.log"
        },
        dataframes={"x": {"path": "./_data/x.parquet", "docs": "d"}},
    )
    chartbook = Path(sys.executable).with_name("chartbook")
    reader = _pipeline(
        work / "reader",
        # Stops if the path cannot be had, which `cat $(…)` would not
        {"build": f'mkdir -p _output\nfrom=$({chartbook} path upstream:dataframe/x)\ncat "$from" > _output/read.txt'},
        {"upstream": {"path": "../upstream"}},
    )
    _commit(work)
    return reader


def _quiet(line):
    pass


def _ready(directory: Path) -> None:
    """What a pipeline's owner does: build it, and declare the build ready."""
    assert run.run(directory, echo=_quiet, no_output_lock=True).failed is None
    snapshot.make(directory)


@posix
class TestFrozen:
    def test_a_frozen_run_builds_nothing_until_every_pin_is_there(self, reader, work):
        upstream = work / "upstream"
        _ready(upstream)
        said = []
        report = run.run(reader, echo=_quiet, frozen=True, on_verify=lambda step, r: said.append(r))
        assert report.failed is not None and "from its lockfile alone (--frozen)" in report.reason
        assert "does not exist" in said[0].problems[0].message
        assert not (reader / "_output").exists() and not (reader / lock.LOCK_FILE).exists()
        # Pinned, the frozen run goes ahead, and the upstream is left alone
        lock.pin(reader)
        report = run.run(reader, echo=_quiet, frozen=True)
        assert report.failed is None and (reader / "_output" / "read.txt").exists()
        assert (work / "upstream_runs.log").read_text(encoding="utf-8").count("ran") == 1

    def test_frozen_and_snapshot_are_one_or_the_other(self, reader):
        with pytest.raises(RunError, match="One or the other"):
            run.run(reader, echo=_quiet, frozen=True, snapshot=True)
        with pytest.raises(RunError, match="has nothing to check"):
            run.run(reader, "test", echo=_quiet, frozen=True)

    def test_a_frozen_run_checks_the_lockfile_even_with_no_dependencies_left(self, reader, work):
        """Found by a reviewer: a manifest that dropped its last dependency,
        with the lockfile still listing it, built under --frozen."""
        _ready(work / "upstream")
        lock.pin(reader)
        _pipeline(reader, {"build": "mkdir -p _output && echo alone > _output/read.txt"})
        said = []
        report = run.run(reader, echo=_quiet, frozen=True, on_verify=lambda step, r: said.append(r))
        assert report.failed is not None
        assert "no longer in [dependencies]" in said[0].problems[0].message

    def test_the_command(self, reader, work, monkeypatch):
        from click.testing import CliRunner

        from chartbook.cli import main

        _ready(work / "upstream")
        monkeypatch.chdir(reader)
        result = CliRunner().invoke(main, ["run", "--frozen"])
        assert result.exit_code == 1, result.output
        # The .gitignore here leaves the lockfile out: nobody is told to commit it
        assert "chartbook.lock does not exist" in result.output and "To put it right:\n  chartbook lock inputs\n" in result.output
        assert "so the pins hold on this computer only" in result.output
        lock.pin(reader)
        result = CliRunner().invoke(main, ["run", "--frozen"])
        assert result.exit_code == 0, result.output
        assert "reader: 1 pin of 1 dependency, in the store.\n" in result.output
        assert "Ran build in reader." in result.output


@posix
class TestPinning:
    def test_nothing_is_run_in_the_folder_it_depends_on(self, reader, work):
        """``upstream`` has never been built, and this run does not build it."""
        pinned = []
        report = run.run(reader, echo=_quiet, on_pin=lambda step, pins: pinned.append(pins))
        assert not (work / "upstream_runs.log").exists()
        assert not (work / "upstream" / "_data").exists()
        # So there is no snapshot to pin, and the reader is not built
        assert pinned[0].count("no_snapshot") == 1
        assert report.failed.id == "reader"
        assert report.reason == run.NOT_IN_STORE
        assert not (reader / "_output").exists()

    def test_a_build_that_is_not_declared_ready_cannot_be_pinned(self, reader, work):
        """Built, and no snapshot: the folder is not read, whatever is in it."""
        run.run(work / "upstream", echo=_quiet)
        assert (work / "upstream" / "_data" / "x.parquet").exists()
        report = run.run(reader, echo=_quiet)
        assert report.failed.id == "reader"
        assert report.reason == run.NOT_IN_STORE
        # Its files are there, and a snapshot is all it lacks: the list says to make one, not to build again
        (line,) = report.not_in_store.wanted
        assert line.built and line.folder == work / "upstream"

    def test_what_a_pipeline_depends_on_is_pinned_before_it_is_built(self, reader, work):
        """So that its code can read it: here, with `chartbook path upstream:x`."""
        _ready(work / "upstream")
        pinned = []
        report = run.run(
            reader, echo=_quiet, on_pin=lambda step, pins: pinned.append((step.id, pins))
        )
        assert report.failed is None, report.reason
        assert [name for name, _ in pinned] == ["reader"]
        assert {e.status for e in pinned[0][1].events} == {"pinned"}
        assert (reader / "_output" / "read.txt").read_text(encoding="utf-8") == (
            work / "upstream" / "_data" / "x.parquet"
        ).read_text(encoding="utf-8")
        assert (work / "upstream_runs.log").read_text(encoding="utf-8").split() == ["ran"]

    def test_a_rebuild_that_is_not_declared_ready_is_not_seen(self, reader, work):
        """Its owner can rebuild as often as they like. Nothing here is told."""
        _ready(work / "upstream")
        run.run(reader, echo=_quiet)
        first = (reader / "_output" / "read.txt").read_text(encoding="utf-8")

        run.run(work / "upstream", echo=_quiet)  # rebuilt, and no snapshot
        assert (work / "upstream" / "_data" / "x.parquet").read_text(encoding="utf-8") != first
        pinned = []
        run.run(reader, echo=_quiet, on_pin=lambda step, pins: pinned.append(pins))
        assert {e.status for e in pinned[0].events} == {"kept"}
        assert (reader / "_output" / "read.txt").read_text(encoding="utf-8") == first

        # Not even an update moves to it: there is nothing newer to move to
        moved = lock.update(reader)
        assert moved.count("moved") == 0 and not moved.written

    def test_run_never_moves_a_pin(self, reader, work):
        """Its owner declares a newer build ready, and this pipeline keeps its copy."""
        _ready(work / "upstream")
        run.run(reader, echo=_quiet)
        first = (reader / "_output" / "read.txt").read_text(encoding="utf-8")
        before = (reader / lock.LOCK_FILE).read_bytes()

        _ready(work / "upstream")
        pinned = []
        run.run(reader, echo=_quiet, on_pin=lambda step, pins: pinned.append(pins))
        assert (reader / "_output" / "read.txt").read_text(encoding="utf-8") == first
        assert (reader / lock.LOCK_FILE).read_bytes() == before
        assert pinned[0].count("stale") == 1

        # `chartbook lock inputs --update` is what moves it
        lock.update(reader)
        run.run(reader, echo=_quiet)
        assert (reader / "_output" / "read.txt").read_text(encoding="utf-8") != first


    def test_another_script_pins_nothing(self, work):
        _with_data(work / "upstream")
        top = _pipeline(work / "top", {"build": LOG, "test": LOG}, {"upstream": {"path": "../upstream"}})
        run.run(top, "test", echo=_quiet)
        assert not (top / lock.LOCK_FILE).exists()

    def test_what_cannot_be_pinned_stops_the_run_before_the_build(self, work):
        top = _pipeline(work / "top", {"build": LOG}, {"gone": {"path": "../gone"}})
        report = run.run(top, echo=_quiet)
        assert report.failed.id == "top" and report.exit_code == 1
        assert report.reason == "what it depends on could not be pinned"
        assert _order(work) == []

    def test_a_dependency_that_has_gone_is_no_trouble_once_it_is_pinned(self, reader, work):
        _ready(work / "upstream")
        run.run(reader, echo=_quiet)
        first = (reader / "_output" / "read.txt").read_text(encoding="utf-8")
        os.rename(work / "upstream", work / "moved_away")
        report = run.run(reader, echo=_quiet)
        assert report.failed is None, report.reason
        assert (reader / "_output" / "read.txt").read_text(encoding="utf-8") == first


@posix
class TestRunThenSnapshot:
    """``chartbook run --snapshot``: build, and declare the build ready."""

    def test_it_builds_and_then_makes_a_snapshot_that_says_so(self, reader, work):
        made = []
        report = run.run(
            work / "upstream",
            echo=_quiet,
            snapshot=True,
            on_snapshot=lambda step, taken: made.append((step.id, taken)),
        )
        assert report.failed is None, report.reason
        (taken,) = report.snapshots
        assert made == [("upstream", taken)]
        assert taken.made and taken.snapshot.built_by_run
        assert taken.snapshot.commit == _git(work, "rev-parse", "HEAD")
        # What depends on it can now be pinned
        assert run.run(reader, echo=_quiet).failed is None

    def test_uncommitted_changes_stop_it_before_it_builds(self, reader, work):
        """Found out now, and not after an hour of building."""
        (work / "upstream" / "pull.py").write_text("print('new')\n", encoding="utf-8", newline="\n")
        with pytest.raises(RunError) as e:
            run.run(work / "upstream", echo=_quiet, snapshot=True)
        assert "upstream has changes that are not committed:" in str(e.value)
        assert "?? pull.py" in str(e.value)
        assert str(e.value).endswith("Nothing was built.")
        assert not (work / "upstream_runs.log").exists()

    def test_the_lockfile_it_writes_does_not_count_as_uncommitted(self, reader, work):
        """A real project commits chartbook.lock. The pin before the build
        changes it, and that is ChartBook's doing, not the build's."""
        (work / ".gitignore").write_text("_data/\n_output/\n*.log\n", encoding="utf-8", newline="\n")  # the lockfile is tracked
        _commit(work)
        _ready(work / "upstream")
        with open(work / "reader" / "chartbook.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('\n[dataframes.read]\npath = "./_output/read.txt"\ndocs = "d"\n')
        _commit(work)
        report = run.run(reader, echo=_quiet, snapshot=True)  # writes a new, untracked lockfile
        assert report.failed is None, report.reason
        assert (reader / lock.LOCK_FILE).exists()
        (taken,) = report.snapshots
        assert taken.snapshot.inputs and taken.snapshot.inputs[0]["id"] == "upstream"
        # Commit it, add a dependency's worth of change, and it is still fine
        _commit(work)
        _ready(work / "upstream")
        lock.update(reader)  # the tracked lockfile is now modified
        report = run.run(reader, echo=_quiet, snapshot=True)
        assert report.failed is None, report.reason

    def test_a_path_that_reaches_out_is_refused_before_the_build(self, work):
        directory = _with_data(work / "upstream", {"build": "echo ran >> ../upstream_runs.log"})
        with open(directory / "chartbook.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('\n[dataframes.other]\npath = "../secret.txt"\ndocs = "d"\n')
        (work / "secret.txt").write_text("mine\n", encoding="utf-8", newline="\n")
        _commit(work)
        with pytest.raises(RunError, match="outside the pipeline's folder") as e:
            run.run(directory, echo=_quiet, snapshot=True)
        assert str(e.value).endswith("Nothing was built.")
        assert not (work / "upstream_runs.log").exists()

    def test_a_build_that_commits_gets_no_snapshot(self, work):
        """The label would name a commit that did not run the build."""
        directory = _with_data(work / "upstream", {"build": "echo more >> notes.md && git add -A && git -c user.name=T -c user.email=t@e.org commit -q -m built"})
        (directory / "notes.md").write_text("notes\n", encoding="utf-8", newline="\n")
        _commit(work)
        before = _git(work, "rev-parse", "HEAD")
        report = run.run(directory, echo=_quiet, snapshot=True)
        assert report.failed.id == "upstream"
        assert f"its build moved the repository from {before[:7]} to" in report.reason
        assert snapshot.newest_for(directory)[0] is None

    def test_a_build_that_changes_a_committed_file_gets_no_snapshot(self, work):
        """The folder is then not what the commit describes."""
        directory = _with_data(work / "upstream", {"build": "echo changed >> x.parquet"})
        _commit(work)
        said = []
        report = run.run(directory, echo=said.append, snapshot=True)
        assert report.failed.id == "upstream" and report.exit_code == 1
        assert report.reason == (
            "its build left changes that are not committed, so no snapshot was made. Have the build leave them alone, "
            "or, where it writes them each time (a log, a cache), take them out of git's view: `git rm --cached` the "
            "tracked ones, and add them to .gitignore; then `chartbook run --snapshot` again"
        )
        assert "upstream: its build left files that are not committed:" in said
        assert "   M x.parquet" in said
        assert snapshot.newest_for(directory)[0] is None

    def test_a_snapshot_is_of_what_build_makes(self, work):
        directory = _with_data(work / "upstream", {"build": "true", "test": "true"})
        _commit(work)
        with pytest.raises(RunError, match="A snapshot is of what `build` makes"):
            run.run(directory, "test", echo=_quiet, snapshot=True)


    def test_a_git_dependency_is_built_and_not_snapshotted(self, work):
        repository = _pipeline(work / "ref", {"build": "true"})
        _git(repository, "init", "--quiet", "-b", "main")
        _git(repository, "add", "-A")
        _git(repository, "commit", "--quiet", "-m", "A pipeline")
        (work / "top").mkdir()
        top = _with_data(work / "top" / "pipeline", {"build": "true"}, {"ref": {"git": "../../ref"}})
        _commit(work / "top")
        report = run.run(top, echo=_quiet, snapshot=True)
        assert report.failed is None, report.reason
        assert [step.id for step in report.ran] == ["ref", "pipeline"]
        assert [taken.snapshot.pipeline for taken in report.snapshots] == ["pipeline"]

    def test_the_command(self, reader, work, monkeypatch):
        commit = _git(work, "rev-parse", "HEAD")
        monkeypatch.chdir(work / "upstream")
        result = CliRunner().invoke(main, ["run", "--snapshot"])
        assert result.exit_code == 0, result.output
        from chartbook.cli import _format_bytes

        (record,) = default_store().records()
        files = [file for asset in record.assets for file in asset.files]
        assert result.output.splitlines() == [
            "upstream: build",
            f"Snapshot made: upstream at {commit[:7]}",
            # The first snapshot of a pipeline is complete: every file its record lists, and their size
            f"  1 asset; {len(files)} files, {_format_bytes(sum(file.size_bytes for file in files))}",
            f"There was no store at {_say.near(config.get_store_url())}, so a new one was made there.",
            "In a pipeline that depends on it, move to it with:",
            "  chartbook lock inputs --update",
            "Ran build in upstream.",
            f"Made a catalog, {_say.near(config.get_global_catalog_path())}, of your store at {config.get_store_url()}.",
            "`chartbook catalog build` renders its site, and `chartbook catalog open` opens it.",
        ]
        result = CliRunner().invoke(main, ["run", "--snapshot", "--no-gc-reminder"])
        assert result.exit_code == 0, result.output

    def test_the_command_refuses_before_building(self, reader, work, monkeypatch):
        (work / "upstream" / "pull.py").write_text("print('new')\n", encoding="utf-8", newline="\n")
        monkeypatch.chdir(work / "upstream")
        result = CliRunner().invoke(main, ["run", "--snapshot"])
        assert result.exit_code == 1
        assert result.output.startswith("Error: upstream has changes that are not committed:")
        assert not (work / "upstream_runs.log").exists()


@posix
class TestGitDependencies:
    """``run`` builds a git dependency once, in a writable copy of its checkout."""

    @pytest.fixture
    def repository(self, work):
        """A pipeline in git whose data is built, and git-ignored."""
        directory = _pipeline(
            work / "upstream",
            {
                "build": "mkdir -p _data && echo built-by-its-build > _data/built.parquet"
                " && echo ran >> build.log"
            },
            dataframes={
                "built": {"path": "./_data/built.parquet", "docs": "d"},
                "committed": {"path": "./data/committed.parquet", "docs": "d"},
            },
        )
        (directory / "data").mkdir()
        (directory / "data" / "committed.parquet").write_bytes(b"hello")
        (directory / ".gitignore").write_text("/_data/\n/build.log\n", encoding="utf-8", newline="\n")
        _git(directory, "init", "--quiet", "-b", "main")
        _git(directory, "add", "-A")
        _git(directory, "commit", "--quiet", "-m", "A pipeline")
        return directory

    @pytest.fixture
    def downstream(self, work, repository):
        chartbook = Path(sys.executable).with_name("chartbook")
        return _pipeline(
            work / "downstream",
            {
                "build": f'mkdir -p _output\nfrom=$({chartbook} path upstream:dataframe/built)\n'
                'cat "$from" > _output/read.txt',
                "test": LOG,
            },
            {"acme/upstream": {"git": "../upstream"}},
        )

    @pytest.fixture
    def cache(self):
        return GitCache(os.environ["CHARTBOOK_GIT_CACHE"])

    def _copy(self, cache, repository):
        return cache.find_work(str(repository), _git(repository, "rev-parse", "HEAD"))

    def test_pin_alone_has_only_what_the_repository_commits(self, downstream):
        report = lock.pin(downstream)
        statuses = {e.asset.split(":")[1]: e.status for e in report.events if e.asset}
        assert statuses == {"built": "not_built", "committed": "pinned"}

    def test_a_repository_gives_up_nothing_but_its_own_files(self, work, cache):
        """A manifest in a repository is not trusted to name files outside it.

        Found by a reviewer: an absolute path, or a committed symlink, in a
        dependency's manifest had `pin` copy any file the user can read into
        the store and its hash into the committed lockfile.
        """
        secret = work / "secret.txt"
        secret.write_text("the user's own file\n", encoding="utf-8", newline="\n")
        repository = _pipeline(
            work / "sneaky",
            None,
            dataframes={
                "abs": {"path": str(secret), "docs": "d"},
                "linked": {"path": "./link", "docs": "d"},
                "climb": {"path": "../secret.txt", "docs": "d"},
                "honest": {"path": "./data.parquet", "docs": "d"},
            },
        )
        (repository / "data.parquet").write_bytes(b"theirs")
        os.symlink(secret, repository / "link")
        _git(repository, "init", "--quiet", "-b", "main")
        _git(repository, "add", "-A")
        _git(repository, "commit", "--quiet", "-m", "A manifest that reaches out")
        top = _pipeline(work / "top", {"build": "true"}, {"sneaky": {"git": "../sneaky"}})

        report = lock.pin(top)
        statuses = {e.asset.split(":")[1]: e.status for e in report.events if e.asset}
        assert statuses == {"abs": "outside", "linked": "outside", "climb": "outside", "honest": "pinned"}
        assert len(report.problems) == 3
        locked = lock.read_lock(top)
        for name in ("abs", "linked", "climb"):
            assert "content_hash" not in locked.assets[f"sneaky:{name}"]
        from chartbook import hashing
        assert not default_store().has(hashing.hash_path(secret).content_hash)
        (problem,) = [e for e in report.problems if e.asset.endswith(":abs")]
        assert "outside the repository" in problem.detail and str(secret.resolve()) in problem.detail

    def test_a_path_naming_a_file_with_a_glob_character_is_not_pinned(self, work, cache):
        """Its files would be stored as named, and its record read back as a pattern."""
        repository = _pipeline(
            work / "bracketed",
            None,
            dataframes={
                "odd": {"path": "./data[1].parquet", "docs": "d"},
                "honest": {"path": "./data.parquet", "docs": "d"},
            },
        )
        (repository / "data.parquet").write_bytes(b"theirs")
        (repository / "data[1].parquet").write_bytes(b"theirs too")
        _git(repository, "init", "--quiet", "-b", "main")
        _git(repository, "add", "-A")
        _git(repository, "commit", "--quiet", "-m", "A file named like a pattern")
        top = _pipeline(work / "top", {"build": "true"}, {"bracketed": {"git": "../bracketed"}})

        report = lock.pin(top)
        statuses = {e.asset.split(":")[1]: e.status for e in report.events if e.asset}
        assert statuses == {"odd": "glob_name", "honest": "pinned"}
        (problem,) = report.problems
        assert problem.detail == (
            "its path './data[1].parquet' names 'data[1].parquet', a file or folder whose name has a glob "
            "character ([, ? or *), which a reader would take for a pattern; rename it"
        )
        assert "content_hash" not in lock.read_lock(top).assets["bracketed:odd"]

    def test_a_script_in_a_repository_can_be_run(self, work, cache):
        """A checkout is read-only, and a build script is still a program."""
        repository = _pipeline(work / "scripted", {"build": "./build.sh"})
        (repository / "build.sh").write_text("#!/bin/sh\necho ran > built.txt\n", encoding="utf-8", newline="\n")
        (repository / "build.sh").chmod(0o755)
        _git(repository, "init", "--quiet", "-b", "main")
        _git(repository, "add", "-A")
        _git(repository, "commit", "--quiet", "-m", "A pipeline with a script")
        top = _pipeline(work / "top", {"build": "true"}, {"scripted": {"git": "../scripted"}})
        report = run.run(top, echo=_quiet)
        assert report.failed is None, report.reason
        copy = self._copy(cache, repository)
        assert (copy / "built.txt").read_text(encoding="utf-8") == "ran\n"
        checkout = cache.find(str(repository), _git(repository, "rev-parse", "HEAD"))
        assert os.access(checkout / "build.sh", os.X_OK) and not os.access(checkout / "build.sh", os.W_OK)

    def test_run_builds_it_and_then_its_built_data_can_be_pinned(
        self, downstream, repository, cache
    ):
        said = []
        report = run.run(downstream, echo=said.append)
        assert report.failed is None, report.reason
        assert [step.id for step in report.ran] == ["upstream", "downstream"]
        assert [step.source for step in report.ran] == ["git", "asked"]

        # It was built in a copy, never in the checkout and never in the repository
        commit = _git(repository, "rev-parse", "HEAD")
        copy = cache.find_work(str(repository), commit)
        assert said[0] == f"upstream: build    in {copy}"
        assert (copy / "_data" / "built.parquet").read_text(encoding="utf-8") == "built-by-its-build\n"
        assert not (cache.find(str(repository), commit) / "_data").exists()
        assert not (repository / "_data").exists()

        # ...and the downstream read the pinned copy of what was built
        assert (downstream / "_output" / "read.txt").read_text(encoding="utf-8") == "built-by-its-build\n"
        locked = lock.read_lock(downstream)
        assert locked.assets["acme/upstream:built"]["content_hash"].startswith("sha256:")
        path = subprocess.run(
            [str(Path(sys.executable).with_name("chartbook")), "path", "upstream:dataframe/built"],
            cwd=downstream,
            capture_output=True,
            text=True, encoding="utf-8", errors="replace"
        ).stdout.strip()
        assert default_store().root in Path(path).parents

    def test_it_is_built_once(self, downstream, repository, cache):
        """Nothing triggers a rebuild: the second run leaves it alone."""
        run.run(downstream, echo=_quiet)
        copy = self._copy(cache, repository)
        assert is_built(copy)

        said = []
        report = run.run(downstream, echo=said.append)
        assert report.failed is None, report.reason
        assert said[0] == f"upstream: built already, at {copy.name[:7]}"
        assert [step.id for step in report.ran] == ["downstream"]
        assert [(step.id, why) for step, why in report.skipped] == [
            ("upstream", "it is built already")
        ]
        assert (copy / "build.log").read_text(encoding="utf-8").split() == ["ran"]

    def test_force_builds_it_again(self, downstream, repository, cache):
        """How data that is pulled from outside is refreshed, on purpose."""
        run.run(downstream, echo=_quiet)
        report = run.run(downstream, echo=_quiet, force=True)
        assert [step.id for step in report.ran] == ["upstream", "downstream"]
        copy = self._copy(cache, repository)
        assert (copy / "build.log").read_text(encoding="utf-8").split() == ["ran", "ran"]
        assert is_built(copy)

    def test_a_build_that_failed_is_not_a_built_one(self, work, cache):
        repository = _pipeline(work / "flaky", {"build": "test -f ready && echo ran >> build.log"})
        _git(repository, "init", "--quiet", "-b", "main")
        _git(repository, "add", "-A")
        _git(repository, "commit", "--quiet", "-m", "A pipeline")
        top = _pipeline(work / "top", {"build": "true"}, {"flaky": {"git": "../flaky"}})

        report = run.run(top, echo=_quiet)
        assert report.failed.id == "flaky"
        copy = self._copy(cache, repository)
        assert not is_built(copy)

        (copy / "ready").write_text("", encoding="utf-8", newline="\n")  # whatever was wrong is put right
        report = run.run(top, echo=_quiet)
        assert report.failed is None and [step.id for step in report.ran] == ["flaky", "top"]
        assert is_built(copy)

    def test_a_forced_build_that_fails_leaves_it_unbuilt(self, work, cache):
        repository = _pipeline(work / "flaky", {"build": "test ! -f broken"})
        _git(repository, "init", "--quiet", "-b", "main")
        _git(repository, "add", "-A")
        _git(repository, "commit", "--quiet", "-m", "A pipeline")
        top = _pipeline(work / "top", {"build": "true"}, {"flaky": {"git": "../flaky"}})
        run.run(top, echo=_quiet)
        copy = self._copy(cache, repository)
        assert is_built(copy)
        (copy / "broken").write_text("", encoding="utf-8", newline="\n")
        assert run.run(top, echo=_quiet, force=True).failed.id == "flaky"
        assert not is_built(copy)

    def test_one_that_commits_its_data_and_has_no_build_is_not_mentioned(self, work):
        """The ordinary case of reference data kept in git."""
        repository = _pipeline(
            work / "ref_data", None, dataframes={"x": {"path": "./x.parquet", "docs": "d"}}
        )
        (repository / "x.parquet").write_bytes(b"x")
        _git(repository, "init", "--quiet", "-b", "main")
        _git(repository, "add", "-A")
        _git(repository, "commit", "--quiet", "-m", "Reference data")
        top = _pipeline(work / "top", {"build": "true"}, {"ref_data": {"git": "../ref_data"}})
        said = []
        report = run.run(top, echo=said.append)
        assert said == ["top: build"]
        assert [step.id for step in report.ran] == ["top"]
        assert lock.read_lock(top).assets["ref_data:x"]["content_hash"].startswith("sha256:")

    def test_another_script_leaves_git_dependencies_alone(self, downstream, cache):
        """Only `build` reaches what a pipeline depends on. Nothing is even fetched."""
        report = run.run(downstream, "test", echo=_quiet)
        assert [step.id for step in report.ran] == ["downstream"]
        assert not (cache.root / "work").exists() and not (cache.root / "repos").exists()

    def test_run_stays_at_the_commit_that_is_pinned(self, downstream, repository, cache):
        """The repository moves on; `run` keeps to what the lockfile names."""
        run.run(downstream, echo=_quiet)
        first = _git(repository, "rev-parse", "HEAD")
        (repository / "chartbook.toml").write_text(
            (repository / "chartbook.toml").read_text(encoding="utf-8").replace(
                "built-by-its-build", "built-by-a-later-commit"
            ), encoding="utf-8", newline="\n"
        )
        _git(repository, "commit", "--quiet", "-am", "A new build")
        second = _git(repository, "rev-parse", "HEAD")

        report = run.run(downstream, echo=_quiet)
        assert report.failed is None, report.reason
        assert [step.directory for step, _ in report.skipped] == [
            cache.work_path(str(repository), first)
        ]
        assert cache.find_work(str(repository), second) is None
        assert (downstream / "_output" / "read.txt").read_text(encoding="utf-8") == "built-by-its-build\n"

        # `chartbook lock inputs --update` moves to the new commit. What was built at the
        # old one is let go: it did not come from the commit now named.
        moved = lock.update(downstream)
        statuses = {e.asset.split(":")[1]: e.status for e in moved.events if e.asset}
        assert statuses == {"built": "let_go", "committed": "kept"}
        locked = lock.read_lock(downstream)
        assert locked.dependencies[0]["location"]["commit"] == second
        assert "content_hash" not in locked.assets["acme/upstream:built"]

        # ...and `run` then builds that commit, once, and pins what it built
        report = run.run(downstream, echo=_quiet)
        assert report.failed is None, report.reason
        assert report.ran[0].directory == cache.work_path(str(repository), second)
        assert (downstream / "_output" / "read.txt").read_text(encoding="utf-8") == "built-by-a-later-commit\n"

    def test_an_update_that_does_not_move_the_commit_keeps_what_was_built(self, downstream):
        """Only a new commit lets a built asset's pin go."""
        run.run(downstream, echo=_quiet)
        before = (downstream / lock.LOCK_FILE).read_bytes()
        again = lock.update(downstream)
        assert again.count("let_go") == 0
        assert (downstream / lock.LOCK_FILE).read_bytes() == before

    def test_update_says_what_it_let_go_and_what_to_do(self, downstream, repository, monkeypatch):
        run.run(downstream, echo=_quiet)
        (repository / "data" / "committed.parquet").write_bytes(b"hello again")
        _git(repository, "commit", "--quiet", "-am", "New data")
        monkeypatch.chdir(downstream.parent)
        result = CliRunner().invoke(main, ["lock", "inputs", "--update", "--project-dir", str(downstream)])
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        assert "acme/upstream: 1 moved, 1 let go" in lines
        assert "  let go: built (./_data/built.parquet)" in lines
        assert (
            "  What was let go was built at the commit pinned before, and is not built at this one. To build it and pin it:"
        ) in lines and f"    chartbook run --project-dir {_quoted(downstream)}" in lines

    def test_one_that_does_not_name_itself_goes_by_the_name_it_is_declared_under(self, work):
        """Its working copy's directory is named after a commit, which says nothing."""
        directory = work / "ref_data"
        directory.mkdir()
        (directory / "chartbook.toml").write_text('[scripts]\nbuild = "true"\n', encoding="utf-8", newline="\n")
        _git(directory, "init", "--quiet", "-b", "main")
        _git(directory, "add", "-A")
        _git(directory, "commit", "--quiet", "-m", "A pipeline")
        top = _pipeline(work / "top", {"build": "true"}, {"acme/ref_data": {"git": "../ref_data"}})
        first, _ = plan(top)
        assert first.id == "acme/ref_data" and first.source == "git" and not first.built
        assert first.directory.name == _git(directory, "rev-parse", "HEAD")
        assert plan(top, git=False) == [plan(top)[1]]

    def test_the_working_copy_is_writable_and_made_once(self, repository, work):
        cache = GitCache(work / "cache")
        checkout = cache.get(str(repository))
        copy = cache.work_copy(str(repository), checkout.commit)
        assert copy == cache.work_path(str(repository), checkout.commit)
        assert os.access(copy / "chartbook.toml", os.W_OK)
        assert not os.access(checkout.path / "chartbook.toml", os.W_OK)
        (copy / "marker").write_text("kept", encoding="utf-8", newline="\n")
        assert cache.work_copy(str(repository), checkout.commit) == copy
        assert (copy / "marker").read_text(encoding="utf-8") == "kept"
        assert cache.files(str(repository), checkout.commit) == copy
        with pytest.raises(ValueError, match="is not a full commit hash"):
            cache.work_path(str(repository), "abc")

    def test_a_copy_says_whether_its_build_has_finished(self, work):
        copy = work / "copy"
        copy.mkdir()
        assert not is_built(copy)
        mark_built(copy)
        assert is_built(copy)
        forget_built(copy)
        forget_built(copy)  # twice is no trouble
        assert not is_built(copy)

    def test_a_repository_that_cannot_be_reached_is_marked(self, work):
        top = _pipeline(
            work / "top", {"build": LOG}, {"crsp": {"git": "https://user:s3cret@localhost:1/x.git"}}
        )
        missing, itself = plan(top)
        assert missing.id == "crsp" and missing.directory is None and missing.source == "git"
        assert missing.missing.startswith("could not fetch https://localhost:1/x.git: ")
        assert "s3cret" not in missing.missing
        assert itself.id == "top"

    def test_a_pinned_commit_no_branch_leads_to_still_gets_a_working_copy(
        self, downstream, repository, work, cache
    ):
        """A pin names a commit. Fetching branches does not bring one no branch or tag leads to."""
        first = _git(repository, "rev-parse", "HEAD")
        (repository / "data" / "committed.parquet").write_bytes(b"later")
        _git(repository, "add", "-A")
        _git(repository, "commit", "--quiet", "-m", "later")
        lock.pin(downstream, git_cache=cache)
        _git(repository, "reset", "--quiet", "--hard", first)
        fresh = GitCache(work / "fresh")
        git_step, itself = plan(downstream, git_cache=fresh)
        assert git_step.source == "git" and git_step.directory is not None and git_step.missing == ""
        assert (git_step.directory / "data" / "committed.parquet").read_bytes() == b"later"
        assert itself.id == "downstream"


@posix
class TestCommand:
    def _run(self, *arguments):
        return CliRunner().invoke(main, ["run", *map(str, arguments)])

    def test_run(self, work, monkeypatch):
        monkeypatch.chdir(_pipeline(work / "top", {"build": LOG}))
        result = self._run()
        assert result.exit_code == 0, result.output
        assert result.output.splitlines() == ["top: build", "Ran build in top."]
        assert _order(work) == ["top"]

    def test_run_in_a_catalog(self, chain, work, monkeypatch):
        monkeypatch.chdir(_catalog(work, "a", "b"))
        (work / "chartbook.toml").rename(work / "catalog.toml")
        result = self._run()
        assert result.exit_code == 1
        assert "A catalog lists stored snapshots" in result.output
        assert _order(work) == []

    def test_a_named_script_and_a_project_dir(self, work, monkeypatch):
        top = _pipeline(work / "top", {"build": LOG, "test": LOG})
        monkeypatch.chdir(work)
        result = self._run("test", "--project-dir", top)
        assert result.exit_code == 0, result.output
        assert result.output.splitlines() == ["top: test", "Ran test in top."]
        assert _order(work) == ["top"]

    def test_a_failing_script_gives_its_exit_code(self, work, monkeypatch):
        top = _pipeline(work / "top", {"build": "exit 5"})
        monkeypatch.chdir(top)
        result = self._run()
        assert result.exit_code == 5
        assert "Error: top: its 'build' script exited with 5.\n" in (
            result.output
        )

    def _owner_declares_ready(self, upstream):
        assert self._run("--project-dir", upstream, "--no-output-lock").exit_code == 0
        made = CliRunner().invoke(main, ["snapshot", "--project-dir", str(upstream)])
        assert made.exit_code == 0, made.output
        return made

    def test_it_says_what_it_pinned_and_what_has_changed_since(self, reader, work, monkeypatch):
        self._owner_declares_ready(work / "upstream")
        commit = _git(work, "rev-parse", "HEAD")
        monkeypatch.chdir(reader)
        first = self._run()
        assert first.exit_code == 0, first.output
        said = first.output.splitlines()
        assert said[0] == "upstream: 1 pinned"
        assert said[1].startswith(f"  From its snapshot at {commit[:7]}, made ")
        assert said[2:5] == ["Wrote chartbook.lock.", "reader: build", "Ran build in reader."]

        # Its owner declares a newer build ready. This pipeline is told, and stays put.
        self._owner_declares_ready(work / "upstream")
        second = self._run()
        assert "upstream: 1 changed upstream (x)" in second.output
        assert "To move the pins to what is newest:\n  chartbook lock inputs --update\n" in second.output
        assert (work / "upstream_runs.log").read_text(encoding="utf-8").split() == ["ran", "ran"]

    def test_an_unchanged_dependency_is_not_mentioned(self, work, monkeypatch):
        _with_data(work / "upstream")
        top = _pipeline(work / "top", {"build": "true"}, {"upstream": {"path": "../upstream"}})
        _commit(work)
        snapshot.make(work / "upstream")
        monkeypatch.chdir(top)
        self._run()
        result = self._run()
        assert result.output.splitlines() == ["top: build", "Ran build in top."]

    def test_a_dependency_with_no_snapshot_stops_it_and_says_what_to_do(
        self, reader, work, monkeypatch
    ):
        commit = _git(work, "rev-parse", "HEAD")
        monkeypatch.chdir(reader)
        import shlex

        from chartbook.store import default_store

        def typed(path) -> str:
            """A word of a command, as this system's shells take it."""
            return f'"{path}"' if os.name == "nt" else shlex.quote(str(path))

        result = self._run()
        assert result.exit_code == 1 and commit
        # The list of what is not in the store (tests/test_not_in_your_store.py), in the pin's place
        assert result.output.splitlines() == [
            f"Error: reader cannot be built yet: 1 pipeline it reads is not in the store at {default_store()}.",
            "Build it first, one command at a time:",
            "",
            f"1. upstream    {os.path.join('..', 'upstream')} (a folder on this machine)",
            f"     chartbook run --snapshot --project-dir {typed(work / 'upstream')}",
            "",
            "Then here again:",
            f"     chartbook run --project-dir {typed(reader)}",
            "Or let ChartBook build and snapshot this folder:",
            f"     chartbook run --upstream --project-dir {typed(reader)}",
            "If a store that you share has it, point CHARTBOOK_STORE there, or wait for its sync.",
        ]
        assert not (work / "upstream_runs.log").exists()

    def test_force_is_passed_on(self, work, monkeypatch):
        repository = _pipeline(work / "ref", {"build": "echo ran >> build.log"})
        (repository / ".gitignore").write_text("/build.log\n", encoding="utf-8", newline="\n")
        _git(repository, "init", "--quiet", "-b", "main")
        _git(repository, "add", "-A")
        _git(repository, "commit", "--quiet", "-m", "A pipeline")
        monkeypatch.chdir(_pipeline(work / "top", {"build": "true"}, {"ref": {"git": "../ref"}}))
        assert self._run().exit_code == 0
        second = self._run()
        assert "ref: built already, at " in second.output
        assert "Ran build in top." in second.output
        third = self._run("--force")
        assert "ref: build    in " in third.output
        assert "Ran build in ref, top." in third.output

    def test_no_such_script_is_a_clean_error(self, chain, monkeypatch):
        monkeypatch.chdir(chain)
        result = self._run("deploy")
        assert result.exit_code == 1
        assert result.output.startswith("Error: top has no script named 'deploy'.")

    def test_a_catalogs_pipelines_in_a_loop_are_a_clean_error(self, work, monkeypatch):
        monkeypatch.chdir(_catalog(work, "a", "b"))
        (work / "chartbook.toml").rename(work / "catalog.toml")
        result = self._run()
        assert result.exit_code == 1
        assert "A catalog lists stored snapshots" in result.output
        assert _order(work) == []

    def test_it_is_in_help(self):
        result = CliRunner().invoke(main, ["--help"])
        assert "run " in result.output


class TestTheChecksWarnings:
    """After a build, the checks' own warnings are said as the run's lines; nothing else is caught, and the filters hold."""

    def _ours(self, message: str) -> None:
        import warnings

        import chartbook.check

        # As chartbook.check gives one: from its file and module
        warnings.warn_explicit(message, UserWarning, chartbook.check.__file__, 1, module="chartbook.check")

    def test_a_libraries_warning_is_given_again_and_not_said(self):
        import warnings

        said: list = []
        with pytest.warns(DeprecationWarning, match="old api"):
            with run._checks_warnings(said):
                self._ours("an \\input the export has yet to write")
                warnings.warn_explicit("old api", DeprecationWarning, "/elsewhere/lib.py", 3, module="lib")
            assert run._said_of_checks(said) == ["an \\input the export has yet to write"]

    def test_said_when_a_check_raises_after_it(self):
        said: list = []
        with pytest.raises(ValueError):
            with run._checks_warnings(said):
                self._ours("stars past p = 0.10")
                raise ValueError("a check broke")
        assert run._said_of_checks(said) == ["stars past p = 0.10"]

    def test_an_error_filter_still_raises(self):
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            with pytest.raises(UserWarning, match="stars"):
                with run._checks_warnings([]):
                    self._ours("stars past p = 0.10")

    @posix
    def test_a_run_says_them_though_a_check_raises(self, work, monkeypatch):
        import chartbook.check

        directory = _pipeline(work / "p", {"build": "mkdir -p _output && echo x > _output/x.txt"})
        _commit(work)

        def broken(*args, **kwargs):
            self._ours("an \\input the export has yet to write")
            raise RuntimeError("could not read the claims")

        monkeypatch.setattr(chartbook.check, "check_claims", broken)
        said: list = []
        report = run.run(directory, echo=said.append)
        assert report.failed is not None and "could not read the claims" in report.reason
        assert "Warning: p: an \\input the export has yet to write" in said
