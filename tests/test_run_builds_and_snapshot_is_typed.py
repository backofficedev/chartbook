"""``chartbook run`` builds, and ``chartbook snapshot`` is typed (``docs_src/design/one-command.md``).

A run pins what the pipeline reads, runs its build and looks for what
``chartbook.toml`` declares: a build that did not write something declared
is a failed run, whatever its script exited with. It makes no snapshot, in
whatever state the folder is, and its last line names the command that
does. ``chartbook snapshot`` takes what the build left on disk, once
everything is committed. ``chartbook run --snapshot`` is the two in one
command, as it was.

For two days a run ended with a snapshot wherever everything was committed.
That was taken back on 2026-11-20, and the tests of it with it.
"""

import json
import os
import shlex
import sys
from pathlib import Path

import click
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, lock, missing, run, snapshot
from chartbook.cli import main
from chartbook.store import FolderStore
from tests.fixtures import name_no_snapshot
from tests.snapshot_lines import COMPLETE, INCREMENT, PIN_UPDATE, made_at, said_made, said_made_for_this_run
from tests.test_lock_by_kind import _git

#: A build that writes the one table the manifest declares, the same bytes every time, and says that it ran
BUILD = "echo a,b > out.csv && echo ran >> build.log"
DEMO = {
    "project": {"id": "acme/demo", "lock_outputs": False},
    "scripts": {"build": BUILD, "test": "echo tested >> build.log"},
    "dataframes": {"out": {"path": "./out.csv", "docs": "d"}},
}
IGNORED = "/out.csv\n/build.log\n"
#: The two lines a snapshot that is made ends with are matched, not compared: the first carries a count of files and a size.
#: Each test names the form it expects, complete for a pipeline's first snapshot (tests/snapshot_lines.py;
#: tests/test_snapshot_decides.py holds each form to the byte)

posix = pytest.mark.posix


def _closing(pipeline: str = "acme/demo", where: str = "", committed: bool = False) -> list:
    """The last three lines of a run that built and was not asked for a snapshot: to commit comes first, unless there is nothing to."""
    return [f"Built {pipeline}.", f"{'To' if committed else 'Commit, then'} put it in your catalog, where other projects can read it too:", f"  chartbook snapshot{where}"]


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def store(work, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "cache"))
    return FolderStore(work / "store")


def _write(directory: Path, table: dict) -> None:
    (directory / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")


def _folder(directory: Path, table: dict = None, ignored: str = IGNORED) -> Path:
    directory.mkdir(parents=True)
    _write(directory, table or DEMO)
    (directory / ".gitignore").write_text(ignored, encoding="utf-8", newline="\n")
    return directory


def _committed(directory: Path) -> Path:
    if not (directory / ".git").exists():
        _git(directory, "init", "--quiet", "-b", "main")
    _git(directory, "add", "-A")
    _git(directory, "commit", "--quiet", "--allow-empty", "-m", "Work")
    return directory


@pytest.fixture
def demo(work, store, monkeypatch):
    """A pipeline in a repository of its own, everything committed, a branch checked out. Commands are run in it."""
    directory = _committed(_folder(work / "demo"))
    monkeypatch.chdir(directory)
    return directory


@pytest.fixture
def upstream(work, store):
    """Another pipeline, in a repository of its own, committed and not yet built."""
    return _committed(_folder(work / "up", {**DEMO, "project": {"id": "acme/up"}}))


@pytest.fixture
def stores(demo, work, monkeypatch):
    """A catalog of two stores that can be written; the pipeline is sent to neither by name. Called, it writes the catalog again."""
    from chartbook import backends

    monkeypatch.delenv(config.STORE_ENV_VAR)
    home = work / "home"
    home.mkdir()
    monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
    monkeypatch.setattr(backends, "get_global_config_dir", lambda: home)
    for name in ("first", "second"):
        (work / name).mkdir()

    def catalog(**definitions):
        (home / "catalog.toml").write_text(
            tomli_w.dumps({"project": {"name": "Catalog"}, "stores": definitions}), encoding="utf-8", newline="\n"
        )

    catalog(first={"url": str(work / "first")}, second={"url": str(work / "second")})
    return catalog


def _stored(work: Path, name: str) -> list:
    """The pipelines with a snapshot in one of the catalog's two stores."""
    return [taken.pipeline for taken in snapshot.all_snapshots(FolderStore(work / name))]


def _built(directory: Path) -> Path:
    """The pipeline with what its build writes, for a snapshot that is made with no run before it."""
    (directory / "out.csv").write_text("a,b\n", encoding="utf-8", newline="\n")
    return directory


def _depends_on_upstream(demo: Path, **more) -> Path:
    _write(demo, {**DEMO, "dependencies": {"acme/up": {"path": "../up"}}, **more})
    return _committed(demo)


def _snapshot_of(upstream: Path, store) -> None:
    (upstream / "out.csv").write_text("a,b\n", encoding="utf-8", newline="\n")
    snapshot.make(upstream, store=store)


def _run(*arguments: str):
    return CliRunner().invoke(main, ["run", *arguments])


def _snapshot(*arguments: str):
    return CliRunner().invoke(main, ["snapshot", "--no-gc-reminder", *arguments])


def _snapshots(store) -> list:
    return snapshot.all_snapshots(store) if store.root.is_dir() else []


def _ran(directory: Path) -> int:
    log = directory / "build.log"
    return len(log.read_text(encoding="utf-8").split()) if log.exists() else 0


def _after_the_run(result, pipeline: str = "acme/demo") -> list:
    """What a run said once it was over: the lines from ``Built …`` on."""
    said = result.output.splitlines()
    return said[said.index(f"Built {pipeline}."):]


class TestARunMakesNoSnapshot:
    """It builds, and says in its last three lines what makes the build available to other pipelines and the catalog: to commit first, where git says that something is not."""

    def test_of_committed_work(self, demo, store):
        result = _run()
        assert result.exit_code == 0, result.output
        assert result.output.splitlines() == ["acme/demo: build", *_closing(committed=True)]
        assert "\n".join(_closing(committed=True)) in result.stdout and result.stderr == ""  # no failure, and not said as one
        assert all(len(line) <= 80 for line in _closing(committed=True))  # each fits a terminal of eighty
        assert _snapshots(store) == [] and _ran(demo) == 1
        # Nothing of what it built is put in a store, and no store or catalog is made for it
        assert not store.root.exists() and not config.get_global_catalog_path().exists()

    def test_it_waits_for_nobody(self, demo, store, monkeypatch):
        """Builds that end in a snapshot of one folder take turns. A plain run ends in none, and takes no turn."""
        waited = []
        real = run._alone_while_built

        def watched(step, echo, snapshotted):
            waited.append(bool(snapshotted))
            return real(step, echo, snapshotted)

        monkeypatch.setattr(run, "_alone_while_built", watched)
        assert _run().exit_code == 0 and waited == [False]
        assert _run("--snapshot", "--no-gc-reminder").exit_code == 0 and waited == [False, True]

    def test_however_often_it_is_run(self, demo, store):
        for _ in range(3):
            assert _after_the_run(_run()) == _closing(committed=True)
        assert _snapshots(store) == [] and _ran(demo) == 3

    def test_of_work_that_is_not_committed(self, demo, store):
        (demo / "notes.txt").write_text("to do\n", encoding="utf-8", newline="\n")
        _write(demo, {**DEMO, "project": {"id": "acme/demo", "lock_outputs": False, "name": "Demo"}})
        result = _run()
        assert result.exit_code == 0, result.output
        assert result.output.splitlines() == ["acme/demo: build", *_closing()]
        assert _snapshots(store) == []

    def test_once_it_is_committed_the_line_no_longer_says_to(self, demo, store):
        """It said "commit, then" to someone who had, whose `git commit` then answers that there is nothing to."""
        (demo / "notes.txt").write_text("to do\n", encoding="utf-8", newline="\n")
        assert "Commit, then put it in your catalog, where other projects can read it too:" in _run().output.splitlines()
        _committed(demo)
        assert "To put it in your catalog, where other projects can read it too:" in _run().output.splitlines()

    def test_where_git_does_not_say_it_says_to_commit(self, demo, store, monkeypatch):
        def refused(*arguments, **more):
            raise snapshot.SnapshotError("git could not be asked")

        monkeypatch.setattr(snapshot, "uncommitted", refused)
        assert _after_the_run(_run()) == _closing()

    def test_in_a_folder_in_no_repository(self, work, store, monkeypatch):
        monkeypatch.chdir(_folder(work / "loose"))
        result = _run()
        assert result.exit_code == 0, result.output
        assert _after_the_run(result) == [
            "Built acme/demo.",
            "Put this folder in git and commit. Then, to put it in your catalog, where other projects can read it too:",
            "  chartbook run",
            "  chartbook snapshot",
        ]

    def test_in_a_repository_with_no_commit_yet(self, work, store, monkeypatch):
        directory = _folder(work / "new")
        _git(directory, "init", "--quiet", "-b", "main")
        monkeypatch.chdir(directory)
        assert _after_the_run(_run()) == _closing()

    def test_at_a_commit_checked_out_by_its_hash(self, demo, store):
        _git(demo, "checkout", "--quiet", "--detach")
        result = _run()
        assert result.exit_code == 0, result.output
        assert _after_the_run(result) == _closing(committed=True) and _snapshots(store) == []

    def test_of_a_build_that_leaves_files_git_does_not_have(self, work, store, monkeypatch):
        directory = _folder(work / "leaves", {**DEMO, "scripts": {"build": BUILD + " && echo made > report.txt && echo more >> tracked.txt"}})
        (directory / "tracked.txt").write_text("kept in git\n", encoding="utf-8", newline="\n")
        monkeypatch.chdir(_committed(directory))
        result = _run()
        assert result.exit_code == 0, result.output
        # Its snapshot is refused until a build changes none of them
        assert _after_the_run(result) == [
            "Built acme/demo.", "Commit, then build once more and put it in your catalog, where other projects can read it too:", "  chartbook run", "  chartbook snapshot",
        ] and _snapshots(store) == []

    def test_with_pipelines_worked_on_together(self, demo, store):
        (demo / "chartbook.links.toml").write_text("", encoding="utf-8")
        (demo / ".gitignore").write_text(IGNORED + "/chartbook.links.toml\n", encoding="utf-8", newline="\n")
        _committed(demo)
        result = _run()
        assert result.exit_code == 0, result.output
        assert _after_the_run(result) == _closing(committed=True) and _snapshots(store) == []

    def test_it_asks_nothing_that_only_a_snapshot_asks(self, demo, store, monkeypatch):
        """The lines are not chosen by what the store holds, only by whether anything is left to commit: what else stands in a snapshot's way is the snapshot's to say."""
        def asked(*arguments, **more):
            raise AssertionError("a plain run asked what only a snapshot asks")

        for name in ("make", "require_committed", "check_within", "lineage_gaps"):
            monkeypatch.setattr(snapshot, name, asked)
        result = _run()
        assert result.exit_code == 0 and result.exception is None, result.output
        assert _after_the_run(result) == _closing(committed=True)

    def test_only_a_build_is_followed_by_the_line(self, demo, store):
        result = _run("test")
        assert result.exit_code == 0, result.output
        assert result.output.splitlines() == ["acme/demo: test", "Ran test in acme/demo."]
        assert _snapshots(store) == []

    def test_frozen_is_told_nothing_of_snapshots(self, demo, store):
        """For CI, and for a store one may only read: a snapshot is not what comes next there."""
        result = _run("--frozen")
        assert result.exit_code == 0, result.output
        assert _after_the_run(result) == ["Built acme/demo."] and "snapshot" not in result.output.lower()
        assert _snapshots(store) == [] and _ran(demo) == 1
        # The function says what was built all the same: it is the command that does not say it
        assert [step.id for step in run.run(demo, frozen=True, echo=lambda line: None).to_snapshot] == ["acme/demo"]

    def test_a_pipeline_named_from_another_folder_is_named_in_the_command(self, demo, store, work, monkeypatch):
        monkeypatch.chdir(work)
        result = _run("--project-dir", str(demo))
        assert result.exit_code == 0, result.output
        assert _after_the_run(result) == _closing(committed=True, where=f" --project-dir {missing._quoted(demo)}")

    def test_a_folder_whose_name_a_shell_would_split_is_quoted(self, work, store, monkeypatch):
        directory = _committed(_folder(work / "my demo"))
        monkeypatch.chdir(work)
        result = _run("--project-dir", str(directory))
        assert result.exit_code == 0, result.output
        # As this system's shell takes it: `'/work/my demo'`, and `"C:\work\my demo"` at a prompt of cmd.exe
        quoted = missing._quoted(directory)
        assert quoted != str(directory) and quoted[0] == quoted[-1] and quoted[0] in "'\""
        assert _after_the_run(result) == _closing(committed=True, where=f" --project-dir {quoted}")

    @posix
    def test_the_command_it_names_makes_the_snapshot(self, work, store, monkeypatch):
        """Typed as the line gives it, from the folder the run was typed in. (Split here as a POSIX shell splits it.)"""
        directory = _committed(_folder(work / "my demo"))
        monkeypatch.chdir(work)
        words = shlex.split(_after_the_run(_run("--project-dir", str(directory)))[-1])
        assert words[:2] == ["chartbook", "snapshot"]
        made = CliRunner().invoke(main, [*words[1:], "--no-gc-reminder"])
        assert made.exit_code == 0 and said_made(made.output, COMPLETE)
        assert [taken.pipeline for taken in _snapshots(store)] == ["acme/demo"]

    def test_the_function_reports_what_it_built_and_did_not_snapshot(self, demo, store):
        report = run.run(demo, echo=lambda line: None)
        assert report.failed is None and report.snapshots == [] and _snapshots(store) == []
        assert [step.id for step in report.to_snapshot] == ["acme/demo"]
        # Asked for a snapshot, it makes one and has none left to name
        report = run.run(demo, echo=lambda line: None, snapshot=True)
        assert len(report.snapshots) == 1 and report.to_snapshot == []
        # And another script is no build
        assert run.run(demo, "test", echo=lambda line: None).to_snapshot == []

    def test_a_git_dependency_the_run_builds_is_not_named(self, work, store, monkeypatch):
        """ChartBook's own copy of a repository is nobody's folder to snapshot from. What the run built of it is pinned, and the lines are of the pipeline asked for."""
        _committed(_folder(work / "ref", {**DEMO, "project": {"id": "acme/ref"}}))
        (work / "top").mkdir()
        top = _folder(work / "top" / "pipeline", {**DEMO, "dependencies": {"ref": {"git": "../../ref"}}})
        _committed(work / "top")
        monkeypatch.chdir(top)
        result = _run()
        assert result.exit_code == 0, result.output
        assert _after_the_run(result) == ["Built acme/demo.", "Ran build in acme/ref.", *_closing()[1:]]
        assert [taken.pipeline for taken in _snapshots(store)] == []

    def test_with_upstream_what_it_reads_is_snapshotted_and_it_is_not(self, demo, store, upstream):
        """--upstream builds and snapshots what this one depends on first, as it did, for this run to pin. The pipeline asked for is built."""
        _depends_on_upstream(demo)
        result = _run("--upstream")
        assert result.exit_code == 0, result.output
        assert said_made_for_this_run(result.output, COMPLETE) and PIN_UPDATE not in result.output  # the first of acme/up: complete
        assert result.output.splitlines()[-2:] == _closing()[1:]  # last of all, after what is said of the catalog
        assert [(taken.pipeline, taken.built_by_run) for taken in _snapshots(store)] == [("acme/up", True)]

    def test_pins_that_do_not_account_for_what_it_read_stop_a_snapshot_and_not_a_build(self, demo, store, upstream):
        """A gap in its lineage is a snapshot's to refuse. The run that is asked for one refuses before it builds."""
        _snapshot_of(upstream, store)
        _depends_on_upstream(demo)
        lock.pin(demo, store=store)
        name_no_snapshot(demo, "acme/up")  # as in a lockfile changed by hand
        _committed(demo)
        result = _run()
        assert result.exit_code == 0, result.output
        assert _after_the_run(result) == _closing(committed=True) and _ran(demo) == 1
        strict = _run("--snapshot", "--no-gc-reminder")
        assert strict.exit_code == 1 and _ran(demo) == 1
        assert [taken.pipeline for taken in _snapshots(store)] == ["acme/up"]


class TestAPipelineThatDeclaresNothing:
    """There is nothing of it for a snapshot to take, so it is told nothing of snapshots, whatever state its folder is in."""

    QUIET = ["acme/empty: build", "Ran build in acme/empty."]

    @pytest.fixture
    def empty(self, work, store, monkeypatch):
        directory = _folder(work / "empty", {"project": {"id": "acme/empty"}, "scripts": {"build": "echo ran >> build.log"}})
        monkeypatch.chdir(directory)
        return directory

    def test_in_no_repository(self, empty, store):
        assert _run().output.splitlines() == self.QUIET

    def test_committed(self, empty, store):
        _committed(empty)
        result = _run()
        assert result.exit_code == 0 and result.output.splitlines() == self.QUIET
        assert not store.root.exists()  # and no store is made for nothing
        assert run.run(empty, echo=lambda line: None).to_snapshot == []

    def test_with_work_that_is_not_committed(self, empty, store):
        _committed(empty)
        (empty / "notes.txt").write_text("to do\n", encoding="utf-8", newline="\n")
        assert _run().output.splitlines() == self.QUIET

    def test_one_whose_tables_are_all_in_a_source_fails_for_the_file_its_build_did_not_write(self, work, store, monkeypatch):
        """Found by review: once the check stopped failing for a DuckDB file that is not there, nothing did. It is what the build writes, and a run looks for it."""
        directory = _folder(work / "tables", {
            "project": {"id": "acme/tables"},
            "scripts": {"build": "echo ran >> build.log"},
            "sources": {"local": {"backend": "duckdb", "url": "duckdb:///_data/never.duckdb"}},
            "dataframes": {"curve": {"source": "local", "table": "curve", "docs": "d"}},
        })
        monkeypatch.chdir(_committed(directory))
        # The table has no file of its own; the file of its source is the build's to write
        assert run.unwritten(directory) == [("source local", "./_data/never.duckdb")]
        result = _run()
        assert result.exit_code == 1
        assert (
            "Error: acme/tables: its build did not write 1 thing chartbook.toml declares.\n"
            "  source local (./_data/never.duckdb)\n"
        ) in result.output
        assert "built." not in result.output and "chartbook snapshot" not in result.output and _snapshots(store) == []

    def test_which_sources_files_a_build_is_asked_for(self, work, store, monkeypatch):
        """A DuckDB file, wherever it is said to be; not a database in memory, not a warehouse, and not a source that does not read, which takes no other with it."""
        directory = _folder(work / "sources", {
            "project": {"id": "acme/sources"},
            "scripts": {"build": "echo ran >> build.log"},
            "sources": {
                "here": {"backend": "duckdb", "url": "duckdb:///_data/here.duckdb"},
                "elsewhere": {"backend": "duckdb", "url": f"duckdb:///{(work / 'elsewhere.duckdb').as_posix()}"},
                "memory": {"backend": "duckdb", "url": "duckdb:///:memory:"},
                "refused": {"backend": "duckdb", "url": "duckdb:///_data/x.duckdb?access_mode=read_only"},
            },
        })
        expected = [("source elsewhere", str(work / "elsewhere.duckdb")), ("source here", "./_data/here.duckdb")]
        assert run.unwritten(directory) == expected
        # Found by review: named by a relative folder, the file was looked for under the folder's name twice
        monkeypatch.chdir(work)
        assert run.unwritten("sources") == expected
        (directory / "_data").mkdir()
        (directory / "_data" / "here.duckdb").write_bytes(b"")
        (work / "elsewhere.duckdb").write_bytes(b"")
        assert run.unwritten("sources") == [] and run.unwritten(directory) == []

    def test_one_whose_tables_are_in_a_source_declares_something_a_snapshot_holds(self, work, store, monkeypatch):
        """Its source's file is there, and holds no such table. The run is told what makes a snapshot, and the snapshot says what is missing.

        Since 2026-11-28 in the words of a table that is there to be read and could not be
        (`snapshot.SourceNotRead`), where it had said that nothing was built and to run the build, which had
        just run: the maintainer's "Yes" to a snapshot stopping on a declared table or query it cannot read."""
        import duckdb

        directory = _folder(work / "tables", {
            "project": {"id": "acme/tables"},
            "scripts": {"build": "echo ran >> build.log"},
            "sources": {"local": {"backend": "duckdb", "url": "duckdb:///local.duckdb"}},
            "dataframes": {"curve": {"source": "local", "table": "curve", "docs": "d"}},
        }, ignored=IGNORED + "/local.duckdb\n")
        duckdb.connect(str(directory / "local.duckdb")).close()  # a database with no table in it
        monkeypatch.chdir(_committed(directory))
        assert run.unwritten(directory) == []
        result = _run()
        assert result.exit_code == 0, result.output
        assert _after_the_run(result, "acme/tables") == _closing("acme/tables", committed=True)
        typed = _snapshot()
        assert typed.exit_code == 1 and _snapshots(store) == []
        said = typed.output.splitlines()
        assert said[0] == (
            "Error: acme/tables cannot have a snapshot: a dataframe it declares is in a DuckDB file that is there, "
            "and could not be read from it."
        )
        # One line for the table, whatever the engine's own message runs to; then what it means, and what to do
        assert len(said) == 4
        assert said[1].startswith("  acme/tables:curve: table curve in source 'local': could not be read: ")
        assert said[2].endswith("Nothing was put in the store.")
        assert said[3].endswith("then build, commit, and snapshot again.")


class TestASnapshotIsTyped:
    """`chartbook snapshot` takes what the build left on disk, once everything is committed. It builds nothing."""

    def test_of_what_a_run_left_on_disk(self, demo, store):
        assert _run().exit_code == 0
        commit = _git(demo, "rev-parse", "HEAD")
        result = _snapshot()
        assert result.exit_code == 0, result.output
        assert result.output.splitlines()[0] == f"Snapshot made: acme/demo at {commit[:7]}"
        assert made_at(result.output.splitlines(), COMPLETE) == 0  # a pipeline's first: complete
        (taken,) = _snapshots(store)
        assert taken.commit == commit and taken.assets["out"]["content_hash"]
        # Nothing was built again, and its record says that ChartBook ran the build: the snapshot was held
        # against what the run built from and left (tests/test_built_note.py)
        assert _ran(demo) == 1 and taken.built_by_run

    def test_the_same_files_make_no_second_one(self, demo, store):
        assert _run().exit_code == 0 and _snapshot().exit_code == 0
        assert _run().exit_code == 0
        again = _snapshot()
        assert again.exit_code == 0, again.output
        assert again.output.splitlines()[0].startswith("No new snapshot: nothing has changed since the one made ")
        assert len(_snapshots(store)) == 1 and _ran(demo) == 2

    def test_not_of_work_that_is_not_committed(self, demo, store):
        assert _run().exit_code == 0
        (demo / "notes.txt").write_text("to do\n", encoding="utf-8", newline="\n")
        result = _snapshot()
        assert result.exit_code == 1
        assert result.output.splitlines() == [
            "Error: acme/demo has changes that are not committed:",
            "  ?? notes.txt",
            "A snapshot is labelled with the commit it was built from, so everything in the pipeline's folder must be committed first. "
            "A file the build writes and the manifest does not declare (a log, a cache) belongs in .gitignore.",
        ]
        assert _snapshots(store) == []

    def test_with_nothing_built_it_names_each_thing(self, demo, store):
        """A run that built says only that this command makes a snapshot, so what is not there to take is said here."""
        result = _snapshot()
        assert result.exit_code == 1
        assert result.output.splitlines() == [
            "Error: acme/demo has built nothing it declares, so there is nothing to take a snapshot of.",
            "Build it first:",
            "  chartbook run",
            "  not built: out (./out.csv)",
        ]

    def test_typed_from_another_folder_the_command_it_names_says_which_pipeline(self, demo, work, store, monkeypatch):
        """`chartbook run`, typed where the person stands, would build whatever is there: the hint carries the folder it was given."""
        monkeypatch.chdir(work)
        result = _snapshot("--project-dir", str(demo))
        assert result.exit_code == 1
        assert result.output.splitlines()[1:3] == ["Build it first:", f"  chartbook run --project-dir {missing._quoted(demo)}"]

    def test_the_lockfile_a_run_wrote_is_one_more_file_to_commit(self, demo, store, upstream):
        """A snapshot is labelled with a commit, and whoever builds that commit again reads what its lockfile pins."""
        _snapshot_of(upstream, store)
        _depends_on_upstream(demo)
        result = _run()
        assert result.exit_code == 0, result.output
        assert "Wrote chartbook.lock." in result.output and _after_the_run(result) == _closing()
        refused = _snapshot()
        assert refused.exit_code == 1
        assert refused.output.splitlines() == [
            "Error: acme/demo has changes that are not committed:",
            "  ?? chartbook.lock",
            "A snapshot is labelled with the commit it was built from, so everything in the pipeline's folder must be committed first.",
            "Only chartbook.lock is not committed. Commit it, then snapshot again.",
        ]
        assert refused.output.splitlines()[-1] in refused.stderr and "Only chartbook.lock" not in refused.stdout
        assert [taken.pipeline for taken in _snapshots(store)] == ["acme/up"]
        # With anything else beside it, that is not the advice
        (demo / "notes.txt").write_text("to do\n", encoding="utf-8", newline="\n")
        both = _snapshot()
        assert both.exit_code == 1 and "Only chartbook.lock" not in both.output
        (demo / "notes.txt").unlink()
        # At a commit somebody else pinned, a commit would be one nobody else has. Typed from another folder, the command it names says which pipeline
        _git(demo, "checkout", "--quiet", "--detach")
        os.chdir(demo.parent)
        try:
            elsewhere = _snapshot("--project-dir", str(demo))
        finally:
            os.chdir(demo)
            _git(demo, "checkout", "--quiet", "-")
        assert elsewhere.output.splitlines()[-2] == "Only chartbook.lock is not committed. This commit is on no branch, so leave it, and type:"
        assert elsewhere.output.splitlines()[-1] == f"  chartbook run --snapshot --project-dir {missing._quoted(demo)}"
        _committed(demo)
        made = _snapshot()
        assert made.exit_code == 0 and said_made(made.output, COMPLETE)
        (taken,) = [taken for taken in _snapshots(store) if taken.pipeline == "acme/demo"]
        assert [entry["id"] for entry in taken.inputs] == ["acme/up"] and _ran(demo) == 1

    def test_a_build_before_the_folder_was_in_git_is_not_denied(self, demo, store):
        """`acme/demo has not been built by chartbook run here`, a minute after it was: a build outside git leaves no note."""
        (demo / ".git").rename(demo.parent / "git-of-demo")
        assert _run().exit_code == 0
        (demo.parent / "git-of-demo").rename(demo / ".git")
        _committed(demo)
        refused = _snapshot()
        assert refused.exit_code == 1
        assert refused.output.splitlines()[0] == "Error: acme/demo has not been built by `chartbook run` here since it was put in git."

    def test_a_lockfile_that_was_removed_is_not_one_to_commit(self, demo, store, upstream):
        """Found by review: "commit it" committed the deletion, and the run it named pinned again from nothing."""
        _snapshot_of(upstream, store)
        _depends_on_upstream(demo)
        assert _run().exit_code == 0
        _committed(demo)
        (demo / "chartbook.lock").unlink()
        result = _snapshot()
        assert result.exit_code == 1 and "   D chartbook.lock" in result.output.splitlines()
        assert "Only chartbook.lock" not in result.output

    def test_a_file_of_that_name_in_a_folder_below_is_not_the_lockfile(self, demo, store):
        (demo / "sub").mkdir()
        (demo / "sub" / "chartbook.lock").write_text("x\n", encoding="utf-8", newline="\n")
        assert _run().exit_code == 0
        result = _snapshot()
        assert result.exit_code == 1 and "  ?? sub/chartbook.lock" in result.output.splitlines()
        assert "Only chartbook.lock" not in result.output

    def test_more_than_ten_things_not_built_are_ten_and_a_count(self, work, store, monkeypatch):
        directory = _folder(work / "many", {
            "project": {"id": "acme/many"},
            "dataframes": {f"t{number:02}": {"path": f"./_data/t{number:02}.csv", "docs": "d"} for number in range(12)},
        })
        monkeypatch.chdir(_committed(directory))
        said = _snapshot().output.splitlines()
        assert said[3:] == [*(f"  not built: t{number:02} (./_data/t{number:02}.csv)" for number in range(10)), "  and 2 more"]

    def test_a_folder_named_in_another_letter_case_is_taken_by_the_name_the_disk_has(self, demo, store, work, monkeypatch):
        """Found by review: a run named so handed over `chartbook snapshot --project-dir …/DEMO`, which answered in
        pathlib's words; for a while it was refused, in words. A folder is placed in its repository by the name the
        disk has for it (`snapshot.code_of`), so nothing is refused, and the snapshot is the one its real name makes."""
        other = work / "DEMO"
        if not other.is_dir():
            pytest.skip("this disk tells letter cases apart")
        assert _run().exit_code == 0
        monkeypatch.chdir(work)
        result = _snapshot("--project-dir", str(other))
        assert result.exit_code == 0 and said_made(result.output, COMPLETE), result.output
        (taken,) = _snapshots(store)
        assert taken.pipeline == "acme/demo" and taken.subdirectory == ""
        # Typed by its real name, it is that snapshot: no second one
        again = _snapshot("--project-dir", str(demo))
        assert again.exit_code == 0 and again.output.splitlines()[0].startswith("No new snapshot: "), again.output
        # The run that is asked for a snapshot is not refused either: it builds
        strict = _run("--snapshot", "--no-gc-reminder", "--project-dir", str(other))
        assert strict.exit_code == 0 and _ran(demo) == 2 and "named otherwise" not in strict.output, strict.output
        assert {taken.subdirectory for taken in _snapshots(store)} == {""}
        # And from inside the folder, however it was spelled, a run's last line names no folder
        monkeypatch.chdir(demo)
        assert _after_the_run(_run("--project-dir", str(other))) == _closing(committed=True)

    def test_a_folder_of_a_larger_repository_named_in_another_letter_case_is_recorded_under_the_disks_name(self, work, store, monkeypatch):
        """Found by review: such a snapshot recorded the spelling as the pipeline's place, and a pipeline that read the
        folder by its real name then pinned an older snapshot without a word; for a while it was refused. The record
        says where the disk has the folder, however it was spelled, so both spellings are one place."""
        mono = work / "mono"
        a = _folder(mono / "pipes" / "a")
        _committed(mono)
        other = mono / "PIPES" / "A"
        if not other.is_dir():
            pytest.skip("this disk tells letter cases apart")
        monkeypatch.chdir(work)
        assert _run("--project-dir", str(a)).exit_code == 0
        typed = _snapshot("--project-dir", str(other))
        assert typed.exit_code == 0 and said_made(typed.output, COMPLETE), typed.output
        (taken,) = _snapshots(store)
        assert taken.subdirectory == "pipes/a"
        # Named as the disk names it, it is that snapshot: no second one
        again = _snapshot("--project-dir", str(a))
        assert again.exit_code == 0 and again.output.splitlines()[0].startswith("No new snapshot: "), again.output
        # The run that is asked for a snapshot is not refused either: it builds
        strict = _run("--snapshot", "--no-gc-reminder", "--project-dir", str(other))
        assert strict.exit_code == 0 and _ran(a) == 2 and "named otherwise" not in strict.output, strict.output
        assert {taken.subdirectory for taken in _snapshots(store)} == {"pipes/a"}

    def test_a_folder_in_no_repository_is_said_as_it_was(self, work, store, monkeypatch):
        """What is wrong with a folder is said by the command, in its own words, and not by the look at how the folder is spelled."""
        directory = _folder(work / "loose")
        monkeypatch.chdir(directory)
        for result in (_snapshot(), _run("--snapshot", "--no-gc-reminder")):
            assert result.exit_code == 1 and "is not in a git repository" in result.output, result.output
            assert "Traceback" not in result.output and result.exception.__class__ is SystemExit

    def test_a_folder_in_another_of_unicodes_forms_is_no_mistake(self, work, store, monkeypatch):
        """Git and the system may write one name two ways. Whoever typed it made no mistake, and is not refused."""
        import unicodedata

        directory = _folder(work / "mono" / unicodedata.normalize("NFC", "d\u00e9p\u00f4t") / "pipe")
        _committed(work / "mono")
        monkeypatch.chdir(work)
        other = work / "mono" / unicodedata.normalize("NFD", "d\u00e9p\u00f4t") / "pipe"
        if not other.is_dir():
            pytest.skip("this disk tells the two forms apart")
        assert str(other) != str(directory)
        assert _run("--project-dir", str(directory)).exit_code == 0
        for spelled in (directory, other):
            result = _snapshot("--project-dir", str(spelled))
            assert "is named otherwise" not in result.output, result.output

    def test_a_lockfile_that_git_ignores_holds_nothing_up(self, demo, store, upstream):
        """A project that keeps its lockfile out of git has chosen that: the snapshot records what it was built from all the same."""
        _snapshot_of(upstream, store)
        (demo / ".gitignore").write_text(IGNORED + "/chartbook.lock\n", encoding="utf-8", newline="\n")
        _depends_on_upstream(demo)
        assert "Wrote chartbook.lock." in _run().output
        made = _snapshot()
        assert made.exit_code == 0 and said_made(made.output, COMPLETE)


class TestRunSnapshot:
    """`chartbook run --snapshot` is the build and the snapshot in one command, as it was."""

    def test_it_builds_and_ends_with_one(self, demo, store):
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 0, result.output
        commit = _git(demo, "rev-parse", "HEAD")
        # The build, what is in the store, the two lines that say a snapshot was made, and then that the build ran
        lines = result.output.splitlines()
        assert lines[:2] == ["acme/demo: build", f"Snapshot made: acme/demo at {commit[:7]}"]
        assert made_at(lines, COMPLETE) == 1 and lines[3].startswith("There was no store at") and "Ran build in acme/demo." in lines
        assert not any(line in result.output for line in _closing())  # it has its snapshot
        (taken,) = _snapshots(store)
        assert taken.commit == commit and taken.built_by_run and taken.assets["out"]["content_hash"]
        # And it makes the catalog that shows it, which a plain run has no reason to
        assert config.get_global_catalog_path().is_file()

    def test_it_refuses_before_it_builds_with_anything_uncommitted(self, demo, store):
        (demo / "notes.txt").write_text("to do\n", encoding="utf-8", newline="\n")
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 1 and "Nothing was built." in result.output
        assert _ran(demo) == 0 and _snapshots(store) == []

    def test_any_other_true_value_asks_for_one(self, demo, store):
        """A caller of the function that passes 1 for True gets its snapshot, or the refusal."""
        (demo / "notes.txt").write_text("to do\n", encoding="utf-8", newline="\n")
        with pytest.raises(run.RunError, match="not committed"):
            run.run(demo, echo=lambda line: None, snapshot=1)
        (demo / "notes.txt").unlink()
        assert len(run.run(demo, echo=lambda line: None, snapshot=1).snapshots) == 1

    def test_it_passes_over_the_lockfile_it_writes_as_it_did(self, demo, store, upstream):
        """--snapshot refuses before it builds, and cannot refuse for the lockfile its own pin is about to write."""
        _snapshot_of(upstream, store)
        _depends_on_upstream(demo)
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 0, result.output
        assert said_made(result.output, COMPLETE)
        assert _git(demo, "status", "--porcelain") == "?? chartbook.lock"

    def test_of_a_commit_checked_out_by_its_hash(self, demo, store):
        """What the list of what is not in a store says to type, in a clone at the commit a pin names."""
        _git(demo, "checkout", "--quiet", "--detach")
        asked = _run("--snapshot", "--no-gc-reminder")
        assert asked.exit_code == 0 and said_made(asked.output, COMPLETE) and len(_snapshots(store)) == 1

    def test_it_asks_nothing_at_a_terminal(self, stores, demo, work, monkeypatch):
        """A snapshot typed by hand may ask which store a new pipeline goes to. A run does not: it writes where the catalog sends the pipeline."""
        class Asked(Exception):
            pass

        class Terminal:
            def isatty(self):
                return True

        def prompt(*arguments, **more):
            raise Asked()

        monkeypatch.setattr(sys, "stdin", Terminal())
        monkeypatch.setattr(click, "prompt", prompt)
        with pytest.raises(Asked):  # the question is there to be asked, so the next lines show a run does not ask it
            snapshot.make(demo)
        assert len(run.run(demo, echo=lambda line: None, snapshot=True).snapshots) == 1
        assert _stored(work, "first") == ["acme/demo"] and _stored(work, "second") == []

    def test_a_plain_run_puts_nothing_in_either(self, stores, demo, work):
        result = _run()
        assert result.exit_code == 0 and _after_the_run(result) == _closing(committed=True)
        assert _stored(work, "first") == [] and _stored(work, "second") == []


class TestAFirstStoreThatIsOnlyRead:
    """A class's store listed ahead of one's own is passed over: a snapshot of a pipeline the catalog sends nowhere goes to the first store that may be written (#412). Where the class's store holds the pipeline too, the first one says so."""

    READ_ONLY = "Error: first is read-only, so no snapshot goes into it."
    NOTE = "Note: first is read-only, so your snapshots of acme/demo go to second."

    @pytest.fixture
    def class_first(self, stores, work):
        def listed(**more):
            stores(first={"url": str(work / "first"), "read_only": True}, second={"url": str(work / "second")}, **more)
            return work / "home" / "catalog.toml"

        return listed

    def test_the_snapshot_goes_to_the_first_that_may_be_written(self, class_first, demo, work):
        catalog = class_first(third={"url": str(work / "third")})
        before = catalog.read_bytes()
        assert _run().exit_code == 0
        result = _snapshot()
        assert result.exit_code == 0 and said_made(result.output, COMPLETE), result.output
        assert ", in store second\n" in result.output and "read-only" not in result.output, "the class never had it: nothing to explain"
        assert _stored(work, "first") == [] and _stored(work, "second") == ["acme/demo"] and _stored(work, "third") == []
        assert catalog.read_bytes() == before, "only an answer is written to the catalog"

    def test_a_project_the_class_shared_is_in_two_stores_which_is_said_once(self, class_first, demo, work):
        snapshot.make(_built(demo), FolderStore(work / "first"))
        class_first()
        assert self.NOTE in _snapshot("--as-is").output.splitlines()
        for change in ("same", "new"):
            if change == "new":
                _committed(demo)
            again = _snapshot("--as-is")
            assert again.exit_code == 0 and ", in store second" in again.output and "read-only" not in again.output, change
        assert _stored(work, "first") == ["acme/demo"] and _stored(work, "second") == ["acme/demo"] * 2

    def test_the_json_has_the_stores_passed_over_and_no_warning(self, class_first, demo, work):
        snapshot.make(_built(demo), FolderStore(work / "first"))
        class_first()
        for command in (["run", "--snapshot", "--no-gc-reminder", "--json"], ["snapshot", "--no-gc-reminder", "--json"]):
            told = CliRunner().invoke(main, command)
            assert told.exit_code == 0, told.output
            answer = json.loads(told.stdout)
            (made,) = answer["result"]["snapshots"] if command[0] == "run" else [answer["result"]]
            assert made["store_names"] == ["second"] and made["passed_over"] == ["first"] and answer["warnings"] == []

    def test_a_run_asked_for_a_snapshot_does_the_same(self, class_first, demo, work):
        class_first()
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 0 and said_made(result.output, COMPLETE), result.output
        assert _stored(work, "first") == [] and _stored(work, "second") == ["acme/demo"] and _ran(demo) == 1

    def test_so_does_an_upstream(self, class_first, demo, work, upstream):
        class_first()
        _depends_on_upstream(demo)
        result = _run("--upstream")
        assert result.exit_code == 0 and _ran(upstream) == 1 and _ran(demo) == 1, result.output
        assert _stored(work, "first") == [] and _stored(work, "second") == ["acme/up"]

    def test_the_store_that_chartbook_makes_by_itself_is_made_by_it(self, stores, demo, work):
        """Only the catalog's first line could name a store yet to be made: one's own, listed after the class's, was "unreachable"."""
        stores(first={"url": str(work / "first"), "read_only": True}, default={"url": str(work / "home" / "store")})
        assert _run().exit_code == 0
        result = _snapshot()
        assert result.exit_code == 0 and _stored(work / "home", "store") == ["acme/demo"], result.output

    @pytest.mark.filterwarnings("always:The store .* cannot be reached")
    def test_another_that_is_missing_is_away_on_a_computer_that_never_saw_it(self, class_first, demo, work, monkeypatch):
        """A catalog that is synced to a new computer: one's own store, on a drive not mounted there, was made anew, and the class's older version read as the newest."""
        snapshot.make(_built(demo), FolderStore(work / "first"))
        class_first()
        _committed(demo)
        assert _snapshot("--as-is").exit_code == 0
        monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "another cache"))
        (work / "second").rename(work / "unmounted")
        assert "The store second cannot be reached" in CliRunner().invoke(main, ["ls", "versions"]).output
        assert "new snapshots go here" not in CliRunner().invoke(main, ["ls", "stores"]).output
        result = _snapshot("--as-is")
        assert result.exit_code == 1 and not (work / "second").exists()
        assert result.output.splitlines()[-2:] == ["If it is a new store, make its folder first:", f"  {missing.make_folder_line(work / 'second')}"]
        (work / "second").mkdir()  # as that line does
        assert _snapshot("--as-is").exit_code == 0 and _stored(work, "second") == ["acme/demo"]

    def test_one_that_was_there_and_is_away_is_not_passed_over(self, class_first, demo, work):
        class_first(third={"url": str(work / "third")})
        assert _run("--snapshot", "--no-gc-reminder").exit_code == 0
        assert _snapshot().exit_code == 0  # the next command that reads the stores notes that this one was there
        (work / "second").rename(work / "unmounted")
        result = _snapshot("--as-is")
        assert result.exit_code == 1 and "The store second cannot be reached: " in result.output and not (work / "second").exists()
        assert _stored(work, "third") == []

    def test_where_the_catalog_sends_it_by_name_there_is_no_note(self, stores, demo, work):
        stores(first={"url": str(work / "first"), "read_only": True}, second={"url": str(work / "second"), "pipelines": ["acme/demo"]})
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 0 and "read-only" not in result.output and _stored(work, "second") == ["acme/demo"]

    def test_several_are_named_together(self, stores, demo, work):
        (work / "other").mkdir()
        for name in ("first", "other"):
            snapshot.make(_built(demo), FolderStore(work / name))
        stores(
            first={"url": str(work / "first"), "read_only": True}, other={"url": str(work / "other"), "read_only": True},
            second={"url": str(work / "second")},
        )
        assert "Note: first and other are read-only, so your snapshots of acme/demo go to second." in _run("--snapshot", "--no-gc-reminder").output.splitlines()

    @pytest.mark.parametrize("others", [{}, {"second": True}])
    def test_with_no_store_that_can_be_written_it_says_how_to_add_one(self, stores, demo, work, others):
        stores(
            first={"url": str(work / "first"), "read_only": True},
            **{name: {"url": str(work / name), "read_only": True} for name in others},
        )
        why = f"Error: {'Every store in your catalog' if others else 'first'} is read-only, so your snapshots need a store of your own."
        way = ["To open a store:", f"  chartbook store add default {missing._quoted(work / 'home' / 'store')}"]
        run = _run("--snapshot", "--no-gc-reminder")
        assert run.exit_code == 1 and _ran(demo) == 0
        assert run.output.splitlines() == [why, "Nothing was built.", *way]
        assert _run().exit_code == 0
        refused = _snapshot()
        assert refused.exit_code == 1 and refused.output.splitlines() == [why, *way]
        # The line works as it is, though the folder is not made yet, and so does the snapshot after it
        assert CliRunner().invoke(main, ["store", "add", "default", str(work / "home" / "store")]).exit_code == 0
        assert _snapshot().exit_code == 0 and _stored(work / "home", "store") == ["acme/demo"]
        assert all(_stored(work, name) == [] for name in ("first", *others))

    def test_a_store_it_is_sent_to_that_is_only_read_refuses_it(self, stores, demo, work):
        stores(first={"url": str(work / "first"), "read_only": True, "pipelines": ["acme/demo"]}, second={"url": str(work / "second")})
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 1 and _ran(demo) == 0
        way = f"Your catalog sends acme/demo there: take it out of `pipelines` under [stores.first] in {work / 'home' / 'catalog.toml'}."
        assert result.output.splitlines() == [self.READ_ONLY, "Nothing was built.", way]
        assert _run().exit_code == 0
        assert _snapshot().output.splitlines() == [self.READ_ONLY, way]

    def test_so_does_one_of_two_though_the_other_is_away(self, stores, demo, work):
        """The one that is away was met first, and left to the snapshot: the run built, and no snapshot could follow."""
        stores(
            first={"url": str(work / "first"), "pipelines": ["acme/demo"]},
            second={"url": str(work / "second"), "pipelines": ["acme/demo"]},
            third={"url": str(work / "third"), "read_only": True, "pipelines": ["acme/demo"]},
        )
        (work / "second").rmdir()
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 1 and _ran(demo) == 0 and "third is read-only, so no snapshot goes into it." in result.output
        assert _stored(work, "first") == []

    def test_a_store_that_is_away_is_left_to_the_snapshot_as_it_was(self, stores, demo, work):
        """Only a store that may only be read is found before the build: one that is away may be back by its end."""
        stores(first={"url": str(work / "first")}, second={"url": str(work / "second"), "pipelines": ["acme/demo"]})
        (work / "second").rmdir()
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 1 and "The store second cannot be reached" in result.output
        assert "cannot have a snapshot" not in result.output and _ran(demo) == 1

    def test_a_plain_run_says_nothing_of_it(self, class_first, demo):
        class_first()
        result = _run()
        assert result.exit_code == 0 and _after_the_run(result) == _closing(committed=True) and _ran(demo) == 1

    def test_a_store_named_by_hand_is_the_one_that_was_meant(self, class_first, demo, work):
        class_first()
        assert _run().exit_code == 0
        for named in (["first"], ["second", "first"]):
            refused = _snapshot(*(word for name in named for word in ("--store", name)))
            assert refused.exit_code == 1
            assert refused.output.splitlines() == [self.READ_ONLY, "Without --store, yours go to second:", "  chartbook snapshot"]
        assert _stored(work, "second") == []
        chosen = _snapshot("--store", "second")
        assert chosen.exit_code == 0 and "read-only" not in chosen.output

    def test_one_named_by_hand_where_there_is_no_other_says_how_to_open_one(self, stores, demo, work):
        stores(first={"url": str(work / "first"), "read_only": True})
        refused = _snapshot("--store", "first")
        assert refused.exit_code == 1
        assert refused.output.splitlines() == [self.READ_ONLY, "To open a store:", f"  chartbook store add default {missing._quoted(work / 'home' / 'store')}"]

    def test_a_person_is_asked_among_those_that_may_be_written(self, class_first, demo, work, monkeypatch):
        class_first(third={"url": str(work / "third")})
        (work / "third").mkdir()
        asked = []

        class Terminal:
            def isatty(self):
                return True

        def prompt(question, default=None, **more):
            asked.append((question, default))
            return "third"

        monkeypatch.setattr(sys, "stdin", Terminal())
        monkeypatch.setattr(click, "prompt", prompt)
        monkeypatch.setattr(config, "in_ci", lambda: False)
        monkeypatch.delenv("CHARTBOOK_BATCH", raising=False)
        run.run(demo, echo=lambda line: None)
        report = snapshot.make(demo)
        assert asked == [("Write snapshots of acme/demo to which stores? (second, third; comma-separated)", "second")]
        assert report.stores == ["third"] and report.passed_over == [], "one that was chosen was not gone past"
        assert _stored(work, "first") == [] and _stored(work, "second") == [] and _stored(work, "third") == ["acme/demo"]

    def test_the_files_of_a_git_dependency_go_there(self, class_first, demo, work, upstream):
        class_first()
        _write(upstream, {**DEMO, "project": {"id": "acme/up"}, "dataframes": {"kept": {"path": "./kept.csv", "docs": "d"}}})
        (upstream / "kept.csv").write_text("a,b\n", encoding="utf-8", newline="\n")
        _committed(upstream)
        _write(demo, {**DEMO, "dependencies": {"acme/up": {"git": "../up"}}})
        lock.pin(_committed(demo))
        (pinned,) = lock.read_lock(demo).assets_of("acme/up").values()
        assert FolderStore(work / "second").has(pinned["content_hash"]) and list((work / "first").iterdir()) == []


class TestNowhereToWrite:
    """Every store of the catalog is only read: a person is asked, in two lines, whether to open one of their own, and Enter is right (#412).

    A project that somebody shared is then in two stores, theirs to read
    and one's own to write, which is how it is meant to be.
    """

    WHY = "first is read-only, so your snapshots need a store of your own."

    @pytest.fixture
    def person(self, stores, demo, work, monkeypatch):
        """Somebody at a terminal, whose catalog lists the class's store alone. Called with what they type, it gives the list of what they are asked."""
        from chartbook import cli

        stores(first={"url": str(work / "first"), "read_only": True})
        monkeypatch.setenv("HOME", str(work))
        monkeypatch.setenv("USERPROFILE", str(work))
        monkeypatch.setattr(cli, "_can_ask", lambda: True)

        def types(*answers):
            asked, left = [], list(answers)

            def read(prompt):
                asked.append(prompt)
                assert left, f"asked once more than expected: {prompt}"
                answer = left.pop(0)
                if isinstance(answer, type):
                    raise answer
                return answer

            monkeypatch.setattr(cli, "_read_answer", read)
            return asked

        return types

    def question(self, begins: str = "Open one", at: str = "") -> str:
        return f"{begins} at {at or os.path.join('~', 'home', 'store')}? [Y/n, or another folder]:"

    def listed(self, work) -> dict:
        return config.tomlfile.read(work / "home" / "catalog.toml")["stores"]

    @pytest.mark.parametrize("answer", ["", "y", " Yes "])
    def test_enter_opens_one_before_the_build_and_the_run_goes_on(self, person, demo, work, answer):
        asked = person(answer)
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 0 and asked == [self.question()], result.output
        said = result.output.splitlines()
        assert said[:3] == [self.WHY, f"Opened your store, default, at {os.path.join('~', 'home', 'store')}.", "acme/demo: build"]
        assert "read-only" not in "\n".join(said[1:]), "said a moment ago"
        assert _stored(work / "home", "store") == ["acme/demo"] and _stored(work, "first") == [] and _ran(demo) == 1
        assert self.listed(work) == {"first": {"url": str(work / "first"), "read_only": True}, "default": {"url": str(work / "home" / "store")}}
        assert _snapshot().exit_code == 0 and len(asked) == 1, "never asked again"

    def test_a_snapshot_asks_the_same(self, person, demo, work):
        assert _run().exit_code == 0
        asked = person("")
        result = _snapshot()
        assert result.exit_code == 0 and asked == [self.question()] and ", in store default\n" in result.output, result.output
        assert _stored(work / "home", "store") == ["acme/demo"]

    @pytest.mark.parametrize("answer", ["n", "No", KeyboardInterrupt, EOFError, click.Abort])
    def test_a_no_leaves_everything_as_it_was(self, person, demo, work, answer):
        before = (work / "home" / "catalog.toml").read_bytes()
        for command, nothing in ((lambda: _run("--snapshot"), "Nothing was built."), (_snapshot, "No snapshot was made.")):
            person(answer)
            result = command()
            assert result.exit_code == 1 and [line for line in result.output.splitlines() if line] == [self.WHY, nothing]
        assert _ran(demo) == 0 and (work / "home" / "catalog.toml").read_bytes() == before and not (work / "home" / "store").exists()

    @pytest.mark.parametrize("typed", ["~/my own", "{work}/my own/", "'{work}/my own'", '"{work}/my own"', "'../my own'", "../my own"])
    def test_a_folder_typed_in_its_place_is_opened(self, person, demo, work, typed):
        person(typed.format(work=work.as_posix()))
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 0 and f"Opened your store, mine, at {os.path.join('~', 'my own')}." in result.output, result.output
        assert _stored(work, "my own") == ["acme/demo"] and not (work / "home" / "store").exists()
        assert list(self.listed(work)) == ["first", "mine"]

    @pytest.mark.parametrize("typed, windows, meant", [
        (r"'C:\my own'", True, r"C:\my own"), (r'"C:\my own"', True, r"C:\my own"), (r"'C:\Sam''s'", True, r"C:\Sam's"),
        (r"C:\Sam's", True, r"C:\Sam's"), (r"\\nas\share", True, r"\\nas\share"), ("'~/my own'", True, "~/my own"),
        ("'/my own'", False, "/my own"), ('"/my own"', False, "/my own"), (r"/my\ own", False, "/my own"), ("/Sam's", False, "/Sam's"),
    ])
    def test_a_folder_in_quotes_is_the_folder_on_each_system(self, typed, windows, meant):
        from chartbook.catalog_config import _folder_as_meant, _is_a_folder_typed

        assert _is_a_folder_typed(typed) and _folder_as_meant(f" {typed} ", windows) == meant
        assert not any(_is_a_folder_typed(word) for word in ("store", "'store'", "maybe"))

    def test_a_store_that_is_there_already_is_used(self, person, demo, work):
        _built(demo)
        snapshot.make(demo, FolderStore(work / "home" / "store"))
        asked = person("")
        result = _snapshot("--as-is")
        assert asked == [self.question("Use your store")]
        assert result.exit_code == 0 and f"Added your store, default, at {os.path.join('~', 'home', 'store')}." in result.output

    def test_the_store_of_the_settings_is_the_one_offered(self, person, demo, work):
        (work / "synced").mkdir()
        (work / "home" / "settings.toml").write_text(tomli_w.dumps({"store": {"url": str(work / "synced")}}), encoding="utf-8", newline="\n")
        asked = person("n", "n")
        assert _snapshot().exit_code == 1 and asked == [self.question(at=os.path.join("~", "synced"))]
        # On a drive that is not mounted, as far as can be told, it is not, and nothing is made in its place
        (work / "home" / "settings.toml").write_text(tomli_w.dumps({"store": {"url": str(work / "drive" / "synced")}}), encoding="utf-8", newline="\n")
        assert _snapshot().exit_code == 1 and asked[1:] == [self.question()] and not (work / "drive").exists()

    def test_what_can_be_no_store_is_said_in_a_line_and_asked_again(self, person, demo, work):
        (work / "full").mkdir()
        (work / "full" / "thesis.docx").write_text("x", encoding="utf-8", newline="\n")
        near = {name: os.path.join("~", name) for name in ("full", "nowhere", "demo")}
        wrong = {
            "store": "Type y, n or a folder, such as ~/my-store.",
            "~/first": "That is first, which is read-only.",
            "~/first/": "That is first, which is read-only.",
            "~/first/mine": "That is inside first, which is read-only.",
            "./store": f"That is inside a project, {near['demo']}. Choose a folder outside it.",
            "~/full": f"{near['full']} is not a store, and is not empty.",
            "~/full/thesis.docx": f"{os.path.join(near['full'], 'thesis.docx')} is a file, not a folder.",
            "~/nowhere/store": f"There is no folder {near['nowhere']}.",
            "s3://bucket/store": "A store of yours is a folder on this computer, or on a drive it has.",
        }
        before, catalog = sorted(work.rglob("*")), (work / "home" / "catalog.toml").read_bytes()
        asked = person(*wrong, "n")
        result = _snapshot()
        assert result.exit_code == 1 and asked == [self.question()] * (len(wrong) + 1)
        assert result.output.splitlines() == [self.WHY, *(f"  {said}" for said in wrong.values()), "No snapshot was made."]
        left = [path for path in sorted(work.rglob("*")) if "cache" not in path.relative_to(work).parts]
        assert left == [path for path in before if "cache" not in path.relative_to(work).parts]
        assert (work / "home" / "catalog.toml").read_bytes() == catalog

    def test_the_place_of_a_store_that_is_away_is_not_taken(self, person, demo, work):
        """A drive that is not mounted: a store made at its path would hide the one on it."""
        away = work / "drive"
        _built(demo)
        snapshot.make(demo, FolderStore(away))
        from chartbook.multi_store import _remember

        _remember(away)
        away.rename(work / "unmounted")
        person("~/drive", "n")
        result = _snapshot("--as-is")
        assert f"  The store that was at {os.path.join('~', 'drive')} cannot be reached. Its drive may not be mounted." in result.output.splitlines()
        assert not away.exists()

    @posix
    def test_a_link_into_the_class_is_the_class_and_one_that_leads_nowhere_is_none(self, person, demo, work):
        (work / "link").symlink_to(work / "first")
        (work / "dangling").symlink_to(work / "gone")
        person("~/link", "~/link/mine", "~/dangling", "n")
        assert _snapshot().output.splitlines()[1:-1] == [
            "  That is first, which is read-only.", "  That is inside first, which is read-only.", f"  {Path('~/dangling')} is a link to a folder that is not there.",
        ]
        assert list((work / "first").iterdir()) == []

    @posix
    @pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="the administrator may write anywhere")
    def test_a_folder_that_may_not_be_written_is_said(self, person, demo, work):
        (work / "theirs").mkdir(mode=0o555)
        person("~/theirs", "~/theirs/mine", "n")
        assert _snapshot().output.splitlines()[1:-1] == [
            f"  You cannot write to {Path('~/theirs')}.", f"  {Path('~/theirs/mine')} cannot be made: Permission denied.",
        ]

    def test_a_folder_it_made_is_taken_away_where_the_catalog_could_not_be_edited(self, person, demo, work, monkeypatch):
        from chartbook import catalog_config

        def full(*_, **__):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(catalog_config, "edit_store", full)
        person("", "~/mine", "n")
        result = _snapshot()
        assert result.exit_code == 1 and result.output.count("No space left on device") == 2
        assert not (work / "home" / "store").exists() and not (work / "mine").exists()

    @posix
    @pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="the administrator may write anywhere")
    def test_a_catalog_that_is_not_theirs_to_change_is_said_and_nothing_is_asked(self, person, demo, work):
        """An organization's: each answer met the same error, and the question came again."""
        theirs = work / "org" / "catalog.toml"
        theirs.parent.mkdir()
        theirs.write_bytes((work / "home" / "catalog.toml").read_bytes())
        (work / "home" / "settings.toml").write_text(tomli_w.dumps({"catalog": {"path": str(theirs)}}), encoding="utf-8", newline="\n")
        theirs.chmod(0o444)
        asked = person()
        way = (
            "You cannot change your catalog, ~/org/catalog.toml. Ask its owner to add a store for you. "
            "Or copy it to ~/home/catalog.toml, and name the copy as `path` under [catalog] in ~/home/settings.toml."
        )
        assert _snapshot().output.splitlines() == [f"Error: {self.WHY}", way]
        assert _run("--snapshot").output.splitlines() == [f"Error: {self.WHY}", "Nothing was built.", way]
        added = CliRunner().invoke(main, ["store", "add", "mine", str(work / "second")])
        assert added.exit_code == 1 and " ".join(added.output.split()) == f"Error: {way}"
        removed = CliRunner().invoke(main, ["store", "remove", "first"])
        assert removed.exit_code == 1 and "it is read-only for you" in removed.output and "Errno" not in removed.output
        # One's own is only to be made writable
        (work / "home" / "settings.toml").unlink()
        (work / "home" / "catalog.toml").chmod(0o444)
        assert _snapshot().output.splitlines()[1:] == [f"You cannot write to your catalog, {Path('~/home/catalog.toml')}. Make it and its folder writable, and try again."]
        assert asked == []

    def test_ones_own_store_listed_as_read_only_is_said(self, person, stores, demo, work):
        stores(first={"url": str(work / "first"), "read_only": True}, default={"url": str(work / "home" / "store"), "read_only": True})
        asked = person()
        assert _snapshot().output.splitlines() == [
            "Error: default, your own store, is read-only in your catalog.",
            f"To write to it again, take out `read_only = true` under [stores.default] in {os.path.join('~', 'home', 'catalog.toml')}.",
        ]
        assert asked == []

    def test_a_name_that_is_taken_is_not_given_twice(self, person, stores, demo, work):
        stores(**{name: {"url": str(work / name), "read_only": True} for name in ("default", "mine")})
        person("")
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 0 and "Every store in your catalog is read-only, so" in result.output, result.output
        assert list(self.listed(work)) == ["default", "mine", "mine-2"]

    def test_the_json_asks_nothing(self, person, demo, work):
        asked = person()
        told = CliRunner().invoke(main, ["snapshot", "--json"])
        error = json.loads(told.stdout)["error"]
        assert told.exit_code == 1 and asked == [] and error["message"] == self.WHY
        assert error["hint"].splitlines()[0] == "To open a store:" and "chartbook store add default ~/" in error["hint"].replace('"', "")

    def test_an_upstream_that_needs_one_asks_once(self, person, demo, work, upstream):
        _depends_on_upstream(demo)
        asked = person("")
        result = _run("--upstream", "--snapshot", "--no-gc-reminder")
        assert result.exit_code == 0 and len(asked) == 1, result.output
        assert sorted(_stored(work / "home", "store")) == ["acme/demo", "acme/up"]

    def test_work_that_is_not_committed_is_said_before_a_run_asks(self, person, demo, work):
        (demo / "notes.txt").write_text("x\n", encoding="utf-8", newline="\n")
        asked = person()
        assert _run("--snapshot").exit_code == 1 and asked == []

    def test_a_folder_not_trusted_yet_is_asked_about_first(self, person, demo, work, monkeypatch):
        """Two questions, each once, though the run begins again after the second."""
        monkeypatch.delenv(config.TRUST_ENV_VAR, raising=False)
        monkeypatch.setattr(config, "in_ci", lambda: False)
        asked = person("y", "")
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 0 and len(asked) == 2 and asked[0].startswith("Trust") and asked[1] == self.question(), (asked, result.output)

    def test_one_store_that_the_environment_names_is_written(self, person, demo, work, monkeypatch):
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "second"))
        asked = person()
        assert _run("--snapshot", "--no-gc-reminder").exit_code == 0 and asked == [] and _stored(work, "second") == ["acme/demo"]

    def test_a_plain_run_that_keeps_the_files_of_a_git_dependency_says_what_it_needs(self, person, demo, work):
        from chartbook.multi_store import Stores
        from chartbook.store import NoWritableStoreError

        with pytest.raises(NoWritableStoreError, match="^first is read-only. The files of a git dependency are kept in a store, so you need one of your own."):
            Stores.configured().for_writing("")
        # Stores put together in Python, of no catalog, say it too
        with pytest.raises(NoWritableStoreError, match="^first is read-only, so your snapshots need a store of your own"):
            Stores(Stores.configured().entries).for_writing("acme/demo")

    def test_where_the_lockfile_can_be_built_from_it_says_how(self, person, stores, demo, work, upstream):
        """The pins are in the class's store, and a newer upstream has no store to go to."""
        _write(upstream, {**DEMO, "project": {"id": "acme/up"}, "dataframes": {"kept": {"path": "./kept.csv", "docs": "d"}}})
        (upstream / "kept.csv").write_text("a,b\n", encoding="utf-8", newline="\n")
        _committed(upstream)
        _write(demo, {**DEMO, "dependencies": {"acme/up": {"git": "../up"}}})
        _committed(demo)
        need = ["Error: first is read-only.", "The files of a git dependency are kept in a store, so you need one of your own.", "To open a store:"]
        frozen = ["Or build with the versions that chartbook.lock has:", "  chartbook run --frozen"]
        for command in (["lock", "inputs"], ["run"]):
            said = CliRunner().invoke(main, command).output.splitlines()
            assert [line for line in said if line in need] == need and frozen[1] not in said, "nothing is pinned to build from"
        stores(first={"url": str(work / "first")})
        assert CliRunner().invoke(main, ["lock", "inputs"]).exit_code == 0
        stores(first={"url": str(work / "first"), "read_only": True})
        (upstream / "kept.csv").write_text("a,b\n1,2\n", encoding="utf-8", newline="\n")
        _committed(upstream)
        said = CliRunner().invoke(main, ["lock", "inputs", "--update"]).output.splitlines()
        assert [line for line in said if line in need] == need and said[-2:] == frozen, said
        assert _run("--frozen").exit_code == 0

    def test_a_catalog_that_others_read_is_named_and_gets_no_folder_of_one_person(self, person, demo, work, monkeypatch):
        """One person's Enter wrote their home folder into the organization's catalog, and the next person's snapshot went there."""
        own = work / ".chartbook"
        own.mkdir()
        monkeypatch.setattr(config, "get_global_config_dir", lambda: own)
        shared = work / "org" / "catalog.toml"
        shared.parent.mkdir()
        shared.write_bytes((work / "home" / "catalog.toml").read_bytes())
        (own / "settings.toml").write_text(tomli_w.dumps({"catalog": {"path": str(shared)}}), encoding="utf-8", newline="\n")
        asked = person("")
        result = _run("--snapshot", "--no-gc-reminder")
        at = f"{Path('~/.chartbook/store')}"
        assert result.exit_code == 0 and asked == [self.question(at=at)], result.output
        assert result.output.splitlines()[:3] == [
            self.WHY, f"It will be added to {Path('~/org/catalog.toml')}.", f"Opened your store, default, at {at}.",
        ]
        assert config.tomlfile.read(shared)["stores"]["default"] == {"url": "~/.chartbook/store"}
        assert _stored(own, "store") == ["acme/demo"]

    def test_a_store_that_is_somebody_elses_is_never_offered_nor_called_ones_own(self, person, demo, work, monkeypatch):
        monkeypatch.setattr(config, "get_person", lambda: "student@example.com")
        theirs = FolderStore(work / "prof")
        snapshot.make(_built(demo), theirs)
        theirs.set_owner("prof@example.com")
        (work / "home" / "settings.toml").write_text(tomli_w.dumps({"store": {"url": str(theirs.root)}}), encoding="utf-8", newline="\n")
        asked = person("~/prof")
        result = _snapshot("--as-is")
        assert result.exit_code == 0 and asked == [self.question()], result.output
        assert f"Added prof@example.com's store, shared, at {Path('~/prof')}." in result.output.splitlines()
        assert "your store" not in result.output.lower() and list(self.listed(work)) == ["first", "shared"]

    @pytest.mark.parametrize("answer", ["", "~/another"])
    def test_a_store_opened_in_another_window_meanwhile_is_used(self, person, demo, work, monkeypatch, answer):
        """The question came again to every answer: "There is a store named 'default' already."."""
        from chartbook import catalog_config, cli

        (work / "another").mkdir()
        (work / "another" / "notes.txt").write_text("x", encoding="utf-8", newline="\n")
        asked = person(answer)
        read = cli._read_answer

        def meanwhile(prompt):
            catalog_config.edit_store("default", {"url": str(work / "home" / "store")})
            return read(prompt)

        monkeypatch.setattr(cli, "_read_answer", meanwhile)
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 0 and len(asked) == 1, result.output
        assert result.output.splitlines()[1] == f"Your catalog has a store to write to now: default, at {Path('~/home/store')}."
        assert _stored(work / "home", "store") == ["acme/demo"] and list(self.listed(work)) == ["first", "default"]

    def test_a_folder_that_turns_out_not_to_be_written_is_not_listed(self, person, demo, work, monkeypatch):
        """On a network share the system may say that it can be: it is tried before the catalog names it."""
        before = (work / "home" / "catalog.toml").read_bytes()

        def refused(self):
            raise PermissionError(13, "Permission denied", str(self.root))

        monkeypatch.setattr(FolderStore, "check_writable", refused)
        person("~/mine", "n")
        result = _snapshot()
        assert result.exit_code == 1 and "Permission denied" in result.output
        assert (work / "home" / "catalog.toml").read_bytes() == before and not (work / "mine").exists()

    def test_ones_own_store_that_was_lost_is_started_again_by_enter(self, person, demo, work):
        from chartbook.multi_store import _remember

        own = work / "home" / "store"
        snapshot.make(_built(demo), FolderStore(own))
        _remember(own)
        own.rename(work / "lost")
        person("")
        result = _snapshot("--as-is")
        assert result.exit_code == 0 and _stored(work / "home", "store") == ["acme/demo"], result.output

    def test_where_the_class_has_the_project_the_answer_is_not_explained_again(self, person, demo, work):
        snapshot.make(_built(demo), FolderStore(work / "first"))
        person("")
        result = _snapshot("--as-is")
        assert result.exit_code == 0 and result.output.count("read-only") == 1 and "Note:" not in result.output, result.output

    def test_one_that_was_opened_before_a_refusal_is_there_for_the_next(self, person, demo, work):
        """Asked first, though nothing is built: the refusal says what to do, and what it says works, with no question."""
        asked = person("")
        refused = _snapshot()
        assert refused.exit_code == 1 and "Opened your store, default" in refused.output
        assert "  chartbook run" in refused.output.splitlines()
        assert _run().exit_code == 0 and _snapshot().exit_code == 0 and len(asked) == 1
        assert _stored(work / "home", "store") == ["acme/demo"]


class TestAKeptOutputAndAReadOnlyStoreThatIsAway:
    """Which store takes new snapshots says nothing of which may hold an old one: a coauthor's, listed first, whose drive is not mounted, may have the costly output (#412's review)."""

    @pytest.fixture
    def kept(self, demo):
        _write(demo, {**DEMO, "dataframes": {"out": {"path": "./out.csv", "docs": "d", "keep": True}}})
        return _committed(demo)

    def test_it_is_not_made_again(self, stores, kept, work):
        stores(first={"url": str(work / "first"), "read_only": True}, second={"url": str(work / "second")})
        (work / "first").rmdir()  # never seen by this machine
        for told in (_run(), CliRunner().invoke(main, ["restore"])):
            assert told.exit_code == 1 and f"No store is at `{work / 'first'}`" in told.output, told.output
            # Nobody here makes a store that is only read
            assert "mkdir" not in told.output and "  chartbook store remove first" in told.output.splitlines()
        assert _ran(kept) == 0

    @posix
    @pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="the administrator may read anywhere")
    def test_nor_is_it_where_the_folder_may_not_be_opened(self, stores, kept, work):
        shared = work / "shared"
        (shared / "first").mkdir(parents=True)
        stores(first={"url": str(shared / "first"), "read_only": True}, second={"url": str(work / "second")})
        shared.chmod(0o000)
        try:
            told = _run()
        finally:
            shared.chmod(0o755)
        assert told.exit_code == 1 and _ran(kept) == 0 and "'first'" in told.output and "Permission denied" in told.output, told.output

    def test_an_older_version_is_not_put_back_for_the_newest(self, stores, kept, work, monkeypatch):
        stores(first={"url": str(work / "first")}, second={"url": str(work / "second")})
        for name, content in (("first", "old\n"), ("second", "new\n")):
            (kept / "out.csv").write_text(content, encoding="utf-8", newline="\n")
            _git(kept, "commit", "--quiet", "--allow-empty", "-m", name)
            snapshot.make(kept, store_names=[name])
        (kept / "out.csv").unlink()
        monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "another cache"))  # a computer that has not seen the second
        (work / "second").rename(work / "unmounted")
        stores(first={"url": str(work / "first"), "read_only": True}, second={"url": str(work / "second"), "pipelines": ["acme/demo"]})
        told = CliRunner().invoke(main, ["restore"])
        assert told.exit_code == 1 and "which version is the newest cannot be told" in told.output, told.output
        assert not (kept / "out.csv").exists()


class TestWhatWasDeclared:
    """A build that did not write something chartbook.toml declares is a failed run, whatever its script exited with."""

    def forgetful(self, directory: Path, **more) -> Path:
        _write(directory, {
            **DEMO,
            "dataframes": {**DEMO["dataframes"], "forgotten": {"path": "./_data/forgotten.csv", "docs": "d"}, **more},
        })
        return _committed(directory)

    def test_one_thing(self, demo, store):
        self.forgetful(demo)
        result = _run()
        assert result.exit_code == 1
        assert result.output.splitlines() == [
            "acme/demo: build",
            "Error: acme/demo: its build did not write 1 thing chartbook.toml declares.",
            "  forgotten (./_data/forgotten.csv)",
        ]
        # And nothing is said of a snapshot of a build that went wrong
        assert _snapshots(store) == [] and _ran(demo) == 1

    @posix
    def test_a_build_that_removes_the_manifest_fails(self, demo, store):
        """A script that exits 0 and deletes chartbook.toml used to be a run that exited 0, and the missing file was unsaid."""
        _write(demo, {
            **DEMO,
            "scripts": {"build": "rm chartbook.toml"},
            "dataframes": {**DEMO["dataframes"], "forgotten": {"path": "./_data/forgotten.csv", "docs": "d"}},
        })
        _committed(demo)
        result = _run()
        assert result.exit_code == 1
        assert result.output.splitlines() == [
            "acme/demo: build",
            "Error: acme/demo: its build left no chartbook.toml, so what it was to write cannot be checked.",
        ]
        assert _snapshots(store) == []

    @posix
    def test_a_build_that_breaks_the_manifest_fails(self, demo, store):
        _write(demo, {
            **DEMO,
            "scripts": {"build": "printf '%s\\n' 'this is [ not toml' > chartbook.toml"},
            "dataframes": {**DEMO["dataframes"], "forgotten": {"path": "./_data/forgotten.csv", "docs": "d"}},
        })
        _committed(demo)
        result = _run()
        assert result.exit_code == 1
        assert "its build left chartbook.toml unreadable, so what it was to write cannot be checked" in result.output
        assert "forgotten" not in result.output
        assert _snapshots(store) == []

    def test_several(self, demo, store):
        self.forgetful(demo, also={"path": "./_data/also.csv", "docs": "d"})
        result = _run()
        assert result.exit_code == 1
        assert (
            "its build did not write 2 things chartbook.toml declares.\n  also (./_data/also.csv)\n  forgotten (./_data/forgotten.csv)"
        ) in result.output

    def test_the_function_says_the_same(self, demo, store):
        self.forgetful(demo)
        report = run.run(demo, echo=lambda line: None)
        assert report.failed is not None and report.exit_code == 1 and report.to_snapshot == []
        assert report.reason == "its build did not write 1 thing chartbook.toml declares\n  forgotten (./_data/forgotten.csv)"
        assert run.unwritten(demo) == [("forgotten", "./_data/forgotten.csv")]

    def test_a_manifest_a_docs_build_would_refuse_is_asked_all_the_same(self, demo, store):
        """Found by review: an entry with no docs made the look fail in silence, and a snapshot was made with the output missing."""
        _write(demo, {**DEMO, "dataframes": {"out": {"path": "./out.csv"}, "forgotten": {"path": "./forgotten.csv"}}})
        _committed(demo)
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 1 and "its build did not write 1 thing" in result.output
        assert run.unwritten(demo) == [("forgotten", "./forgotten.csv")]
        assert _snapshots(store) == []

    @pytest.mark.parametrize("sections, said", [
        ({"dataframes": [{"name": "out", "path": "./out.csv"}]}, "[dataframes] must be a table of tables, one per dataframe, e.g. [dataframes.<name>] with a path = \"...\" under it; it is an array."),
        ({"dataframes": DEMO["dataframes"], "models": "none"}, "[models] must be a table of tables, one per model, e.g. [models.<name>] with a path = \"...\" under it; it is a string."),
    ])
    def test_a_section_that_is_not_a_table_is_said_and_is_no_traceback(self, work, store, monkeypatch, sections, said):
        """Found by review: `[[dataframes]]` was a traceback, before the build in a run and in `chartbook snapshot`. A run says it before it builds, and the snapshot too."""
        directory = _folder(work / "arrays", {"project": {"id": "acme/arrays"}, "scripts": {"build": BUILD}, **sections})
        monkeypatch.chdir(_committed(directory))
        why = f"acme/arrays cannot have a snapshot: chartbook.toml: {said}\n`chartbook run --check` says more."
        result = _run()
        # The checks after the build cannot run on it, and no snapshot can be made of it: the run fails before the
        # build, which may take an hour, so `chartbook run && chartbook snapshot` stops here
        assert result.exit_code == 1 and isinstance(result.exception, SystemExit), result.output
        wrong = f"Error: acme/arrays: chartbook.toml: {said}"
        assert result.output == f"{wrong}\nNothing was built.\n"
        by_hand = CliRunner().invoke(main, ["snapshot", "--as-is"])
        assert by_hand.exit_code == 1 and isinstance(by_hand.exception, SystemExit)
        assert by_hand.output == f"Error: {why}\n"
        strict = _run("--snapshot", "--no-gc-reminder")
        assert strict.exit_code == 1 and isinstance(strict.exception, SystemExit)
        assert strict.output.startswith(wrong) and "acme/arrays: build" not in strict.output, strict.output
        assert _snapshots(store) == []

    @posix
    def test_a_folder_with_nothing_in_it_is_not_written(self, work, store, monkeypatch):
        """Asked as a snapshot asks it: a folder is there when it holds a file."""
        directory = _folder(work / "parts", {
            "project": {"id": "acme/parts"}, "scripts": {"build": "mkdir -p _data/parts"},
            "dataframes": {"parts": {"path": "./_data/parts", "docs": "d"}},
        }, ignored="/_data/\n")
        monkeypatch.chdir(_committed(directory))
        result = _run()
        assert result.exit_code == 1
        assert "Error: acme/parts: its build did not write 1 thing chartbook.toml declares.\n  parts (./_data/parts)\n" in result.output

    def test_a_pattern_that_matches_nothing_is_not_written(self, demo):
        _write(demo, {**DEMO, "files": {"logs": {"path": "./_data/*.log", "docs": "d"}}})
        assert run.unwritten(demo) == [("out", "./out.csv"), ("file/logs", "./_data/*.log")]
        (demo / "out.csv").write_text("a,b\n", encoding="utf-8", newline="\n")
        (demo / "_data").mkdir()
        (demo / "_data" / "one.log").write_text("x\n", encoding="utf-8", newline="\n")
        assert run.unwritten(demo) == []

    def test_another_script_is_not_asked_for_what_the_build_writes(self, demo, store):
        self.forgetful(demo)
        (demo / "out.csv").unlink(missing_ok=True)
        assert _run("test").exit_code == 0

    def test_every_kind_a_build_writes_is_looked_for(self, work, store, monkeypatch):
        table = {
            "project": {"id": "acme/kinds"},
            "scripts": {"build": "echo ran >> build.log"},
            "sources": {"local": {"backend": "duckdb", "url": "duckdb:///_data/never.duckdb"}},
            "dataframes": {
                "table": {"path": "./_data/t.csv", "docs": "d"},
                # A table in a source has no file of its own: not asked of a build
                "in_source": {"source": "local", "table": "t", "docs": "d"},
            },
            "charts": {"curve": {"path": "./_output/curve.html", "depends_on": ["dataframe/table"], "docs": "d"}},
            "notebooks": {"analysis": {"path": "./_output/analysis.html", "name": "Analysis"}},
            "models": {"ar1": {"path": "./_models/ar1.joblib", "metrics_path": "./_models/ar1.json"}},
            "files": {"raw": {"path": "./_data/raw.txt", "docs": "d"}},
            # A page of prose is kept in git, and no build writes it: not asked of one, there or not
            "notes": {"method": {"path": "./docs_src/method.md"}},
        }
        directory = _folder(work / "kinds", table)
        monkeypatch.chdir(_committed(directory))
        assert not (directory / "docs_src").exists()
        assert run.unwritten(directory) == [
            ("table", "./_data/t.csv"), ("chart/curve", "./_output/curve.html"), ("notebook/analysis", "./_output/analysis.html"),
            ("model/ar1", "./_models/ar1.joblib"), ("file/raw", "./_data/raw.txt"), ("model/ar1's scores", "./_models/ar1.json"),
            ("source local", "./_data/never.duckdb"),
        ]
        result = _run()
        assert result.exit_code == 1 and "its build did not write 7 things chartbook.toml declares" in result.output

    @pytest.mark.parametrize("flags", [[], ["--snapshot", "--no-gc-reminder"], ["--frozen"], ["--remake"]])
    def test_every_form_of_a_build_fails_for_it(self, demo, store, flags):
        self.forgetful(demo)
        result = _run(*flags)
        assert result.exit_code == 1, result.output
        assert "its build did not write 1 thing chartbook.toml declares.\n  forgotten (./_data/forgotten.csv)" in result.output
        assert "acme/demo: built." not in result.output and _snapshots(store) == [] and _ran(demo) == 1

    def test_an_upstream_that_forgot_an_output_stops_the_run(self, demo, store, work):
        _committed(_folder(work / "up", {
            **DEMO, "project": {"id": "acme/up"},
            "dataframes": {**DEMO["dataframes"], "forgotten": {"path": "./forgotten.csv", "docs": "d"}},
        }))
        _depends_on_upstream(demo)
        result = _run("--upstream")
        assert result.exit_code == 1
        assert (
            "Error: acme/up: its build did not write 1 thing chartbook.toml declares.\n"
            "  forgotten (./forgotten.csv)\nNothing after it was run.\n"
        ) in result.output
        assert _snapshots(store) == [] and _ran(demo) == 0


class TestNothingSaysARunMakesASnapshot:
    """The day a run ended with one left its words in some forty files. Each is read, with its lines joined, for the phrases that said so."""

    SAID_SO = [
        r"ends with a snapshot whenever", r"makes? a snapshot when everything", r"makes? its snapshot when",
        r"not snapshotted:", r"[Ss]eldom needed \(`chartbook run`", r"[Ss]eldom type this(: `chartbook run`| command)", r"THE command",
        r"one command of a working day", r"takes the snapshot (when|once)", r"strict form of `chartbook run`",
        r"[Tt]he five commands", r"Five commands cover", r"WHEN_COMMITTED", r"not_snapshotted",
        r"`chartbook run` again\b(?! (after|once))", r"a build of committed work ends with",
        r"built at a commit \(`chartbook run`\)",
    ]

    def test_in_no_file_a_person_or_an_assistant_learns_from(self):
        import re

        from tests.test_removed_commands import ROOT, _taught

        found = []
        for path in _taught():
            try:
                joined = " ".join(path.read_text(encoding="utf-8").split())
            except UnicodeDecodeError:
                continue
            found += [f"{path.relative_to(ROOT).as_posix()}: {phrase}" for phrase in self.SAID_SO if re.search(phrase, joined)]
        assert found == []

    @pytest.mark.parametrize("arguments", [["--help"], ["run", "--help"], ["snapshot", "--help"], ["lock", "inputs", "--help"]])
    def test_in_no_help(self, arguments):
        import re

        said = " ".join(CliRunner().invoke(main, arguments, prog_name="chartbook").output.split())
        assert [phrase for phrase in self.SAID_SO if re.search(phrase, said)] == []
        if arguments[0] in ("run", "snapshot"):
            assert "no snapshot" in said  # each says it of a run, in so many words

    def test_the_section_for_agents_says_who_asks_for_one(self):
        from chartbook import agents

        said = " ".join(agents.section().split())
        assert "`chartbook snapshot`, once everything is committed. A run does not do it." in said
        assert "do it when the person asks for it" in said

