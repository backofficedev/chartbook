"""A snapshot is of what a run built.

``docs_src/design/one-command.md``, "A snapshot is of what a run built".
A build that succeeds leaves a note of what it ran on and what it left
(``chartbook.built``), and ``chartbook snapshot`` holds what is committed,
and what is on disk, against it. Each test is something a person types.
"""

import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import built, lock
from chartbook.cli import main
from tests.test_lock_by_kind import _git
from tests.test_run_builds_and_snapshot_is_typed import (  # noqa: F401 - fixtures among them
    BUILD,
    DEMO,
    IGNORED,
    _committed,
    _folder,
    _ran,
    _run,
    _snapshot,
    _snapshots,
    _write,
    demo,
    store,
    work,
)

BY_HAND = ["If you built its files from this commit another way:", "  chartbook snapshot --as-is"]
AGAIN = ["To build again what your build finds out of date:", "  chartbook run"]
NO_MATTER = ["If that change does not bear on what was built (a README, say):", "  chartbook snapshot --as-is"]
BUILD_IT = ["To build it, which takes a moment where nothing is left to do:", "  chartbook run", *BY_HAND]


def _note(directory: Path) -> dict:
    return json.loads(built.note_path(directory).read_text(encoding="utf-8"))


def _change(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


class TestTheUsualWay:
    def test_run_commit_snapshot_is_made_and_nothing_more_is_said(self, demo, store):
        """Work that is not committed, a run, a commit of that same work, a snapshot: the commit is of what the build ran on."""
        _change(demo / "load.py", "x = 1\n")
        _write(demo, {**DEMO, "project": {"id": "acme/demo", "description": "As it is being worked on"}})
        assert _run().exit_code == 0
        note = _note(demo)
        _committed(demo)  # after the build, as the run's last line says
        result = _snapshot()
        assert result.exit_code == 0, result.output
        assert _note(demo) == note and "differ" not in result.output and "Error" not in result.output
        (taken,) = _snapshots(store)
        assert taken.built_by_run

    def test_committed_before_the_build_it_is_made(self, demo, store):
        assert _run().exit_code == 0
        result = _snapshot()
        assert result.exit_code == 0, result.output
        assert not [line for line in result.output.splitlines() if line.startswith("Error") or "differ" in line]
        # Held against the build, so its record says that ChartBook ran it
        (taken,) = _snapshots(store)
        assert taken.built_by_run

    def test_what_a_run_wrote_and_was_committed_after_is_the_same_source(self, demo, store, work):
        """The lockfile a run writes before it builds is hashed as the run left it, and committing it changes nothing."""
        from tests.test_run_builds_and_snapshot_is_typed import _depends_on_upstream, _snapshot_of

        upstream = _committed(_folder(work / "up", {**DEMO, "project": {"id": "acme/up"}}))
        _snapshot_of(upstream, store)
        _depends_on_upstream(demo)
        assert "Wrote chartbook.lock." in _run().output
        _committed(demo)
        result = _snapshot()
        assert result.exit_code == 0, result.output

    def test_the_note_is_kept_with_chartbooks_own_things(self, demo, store, work):
        assert _run().exit_code == 0
        assert built.note_path(demo).parent == work / "cache" / "built"
        note = _note(demo)
        assert note["schema"] == "chartbook/built/v1" and note["state"] == "built" and note["pipeline"] == "acme/demo"
        assert sorted(note["source"]) == [".gitignore", "chartbook.toml"] and sorted(note["outputs"]) == ["out.csv"]
        # Plain hashes, and nothing of git's: a SHA-256 of the file's bytes
        import hashlib

        assert note["source"]["chartbook.toml"]["hash"] == hashlib.sha256((demo / "chartbook.toml").read_bytes()).hexdigest()
        # Nothing of it is in the project, or in .git
        assert _git(demo, "status", "--porcelain", "--ignored") .split() == ["!!", "build.log", "!!", "out.csv"]
        assert not any("chartbook" in name for name in os.listdir(demo / ".git"))

    def test_run_with_snapshot_is_the_two_in_one(self, demo, store):
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 0, result.output
        assert _note(demo)["state"] == "built"
        # And the same files, typed again, are no new snapshot: the note of that run is the one they are held against
        assert "No new snapshot" in _snapshot().output


class TestWhatDiffers:
    def test_the_code_was_changed_after_the_build(self, demo, store):
        assert _run().exit_code == 0
        _change(demo / "load.py", "x = 1\n")
        _write(demo, {**DEMO, "project": {"id": "acme/demo", "lock_outputs": False, "description": "Fixed"}})
        _committed(demo)
        result = _snapshot()
        assert result.exit_code == 1 and _snapshots(store) == []
        assert result.output.splitlines() == [
            "Error: acme/demo: these differ from what it was built from: chartbook.toml, load.py (new).",
            *AGAIN,
            *NO_MATTER,
        ]
        # Built again, as it says, it is made: the build that has nothing to do leaves a new note
        assert _run().exit_code == 0 and _snapshot().exit_code == 0

    def test_a_file_was_changed_after_the_build(self, demo, store):
        assert _run().exit_code == 0
        _change(demo / "out.csv", "a,b\n1,2\n3,4\n")
        result = _snapshot()
        assert result.exit_code == 1 and _snapshots(store) == []
        assert result.output.splitlines() == [
            "Error: acme/demo: these are not as its build left them: out.csv.",
            *AGAIN,
        ]

    def test_both_are_said_what_it_was_built_from_first(self, demo, store):
        assert _run().exit_code == 0
        _change(demo / "out.csv", "a,b\n1,2\n3,4\n")
        _change(demo / ".gitignore", IGNORED + "/other\n")  # which no build reads
        _change(demo / "load.py", "x = 1\n")
        _committed(demo)
        assert _snapshot().output.splitlines() == [
            "Error: acme/demo: these differ from what it was built from: load.py (new).",
            "And these are not as its build left them: out.csv.",
            *AGAIN,
        ]

    def test_a_file_that_is_gone_and_one_that_is_new_are_said_so(self, work, store, monkeypatch):
        table = {**DEMO, "dataframes": {name: {"path": f"./{name}.csv", "docs": "d"} for name in ("one", "two")}}
        table["scripts"] = {"build": "echo a > one.csv && echo a > two.csv"}
        directory = _committed(_folder(work / "p", table, "/*.csv\n"))
        _change(directory / "old.py", "x = 1\n")
        _committed(directory)
        monkeypatch.chdir(directory)
        assert _run().exit_code == 0
        (directory / "old.py").unlink()
        _change(directory / "new.py", "x = 2\n")
        # One thing it declared is declared no more, and another is: what the build left is asked of the manifest as it is now
        table["dataframes"] = {name: {"path": f"./{name}.csv", "docs": "d"} for name in ("one", "three")}
        _change(directory / "three.csv", "a\n")
        _write(directory, table)
        _committed(directory)
        assert _snapshot().output.splitlines()[:2] == [
            "Error: acme/demo: these differ from what it was built from: chartbook.toml, new.py (new), old.py (gone).",
            "And these are not as its build left them: three.csv (new), two.csv (gone).",
        ]

    def test_more_than_ten_are_ten_and_how_many_more(self, demo, store):
        assert _run().exit_code == 0
        for number in range(12):
            _change(demo / f"f{number:02}.py", "x\n")
        _committed(demo)
        first = _snapshot().output.splitlines()[0]
        assert first == (
            "Error: acme/demo: these differ from what it was built from: "
            + ", ".join(f"f{number:02}.py (new)" for number in range(10)) + ", and 2 more."
        )

    def test_a_word_in_the_readme_is_a_change_too(self, demo, store):
        """The cost the design names first: any change after the build is refused. A build that has nothing to do is a moment."""
        _change(demo / "README.md", "# Demo\n")
        _committed(demo)
        assert _run().exit_code == 0
        _change(demo / "README.md", "# Demo, with its typo fixed\n")
        _committed(demo)
        assert "these differ from what it was built from: README.md." in _snapshot().output
        assert _run().exit_code == 0 and _snapshot().exit_code == 0

    def test_what_chartbook_writes_for_agents_is_no_change(self, demo, store):
        """`chartbook install agents`, typed after the build as a guide has it, stopped the snapshot for its own AGENTS.md."""
        assert _run().exit_code == 0
        for words in (["install", "agents"], ["install", "claude-skill", "--project"]):
            result = CliRunner().invoke(main, words)
            assert result.exit_code == 0, result.output
        assert (demo / "AGENTS.md").is_file() and (demo / ".claude/skills/chartbook/SKILL.md").is_file()
        _committed(demo)
        assert _snapshot().exit_code == 0

    def test_a_file_saved_in_the_second_it_was_hashed_at_the_same_size(self, demo, store):
        """Found by the review of the design: such a file keeps its size and its time, and git's own rule for it is to hash it again."""
        _change(demo / "params.py", "RATE = 1\n")
        _committed(demo)
        assert _run().exit_code == 0
        note = _note(demo)
        before = os.stat(demo / "params.py")
        _change(demo / "params.py", "RATE = 2\n")
        os.utime(demo / "params.py", ns=(before.st_atime_ns, before.st_mtime_ns))
        after = os.stat(demo / "params.py")
        assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)
        # Hashed in the very second it was last changed: what the note has of its size and time is not to be trusted
        note["hashed_at"] = int(before.st_mtime)
        built.note_path(demo).write_text(json.dumps(note), encoding="utf-8")
        _committed(demo)
        assert "these differ from what it was built from: params.py." in _snapshot().output
        # Changed well before it was hashed, with its size and time kept: its status time is new (a write, cp -p,
        # rsync -a, unzip), and git's index takes that too, so it is hashed again (the overnight pass, 2026-12-05)
        note["hashed_at"] = int(before.st_mtime) + 5
        built.note_path(demo).write_text(json.dumps(note), encoding="utf-8")
        assert "these differ from what it was built from: params.py." in _snapshot().output
        assert _run().exit_code == 0 and _snapshot().exit_code == 0
        # Its size alone is enough to hash it again, whatever its time says
        _change(demo / "params.py", "RATE = 20\n")
        os.utime(demo / "params.py", ns=(before.st_atime_ns, before.st_mtime_ns))
        _committed(demo)
        assert "these differ from what it was built from: params.py." in _snapshot().output

    def test_a_built_file_that_git_tracks_is_settled_by_its_bytes(self, work, store, monkeypatch):
        """Found by the review of the design: `git stash`, a rebase, a checkout and back write such a file again, with the same bytes and another time."""
        directory = _committed(_folder(work / "p", DEMO, "/build.log\n"))  # out.csv is kept in git
        monkeypatch.chdir(directory)
        assert _run().exit_code == 0
        _committed(directory)
        assert _run().exit_code == 0  # built from what is committed, its own output among it
        assert "hash" in _note(directory)["outputs"]["out.csv"]
        old = os.stat(directory / "out.csv")
        os.utime(directory / "out.csv", ns=(old.st_atime_ns, old.st_mtime_ns + 90 * 10**9))
        assert _snapshot().exit_code == 0
        # One that git does not track has its size and its time, and no more: touched, it is not the build's
        ignored = _committed(_folder(work / "q", {**DEMO, "project": {"id": "acme/q", "lock_outputs": False}}))
        monkeypatch.chdir(ignored)
        assert _run().exit_code == 0 and "hash" not in _note(ignored)["outputs"]["out.csv"]
        old = os.stat(ignored / "out.csv")
        os.utime(ignored / "out.csv", ns=(old.st_atime_ns, old.st_mtime_ns + 90 * 10**9))
        assert "these are not as its build left them: out.csv." in _snapshot().output

    def test_a_tracked_file_rewritten_in_the_same_second_at_the_same_size_is_refused(self, work, store, monkeypatch):
        """The note stores the hash, and a rewrite in that second keeps the size and the time."""
        directory = _committed(_folder(work / "p", DEMO, "/build.log\n"))
        monkeypatch.chdir(directory)
        assert _run().exit_code == 0
        _committed(directory)
        assert _run().exit_code == 0  # out.csv is tracked now, so the note keeps its hash
        assert "hash" in _note(directory)["outputs"]["out.csv"]
        before = os.stat(directory / "out.csv")
        original = (directory / "out.csv").read_bytes()
        replacement = (b"z" if original[:1] != b"z" else b"y") * len(original)
        (directory / "out.csv").write_bytes(replacement)
        os.utime(directory / "out.csv", ns=(before.st_atime_ns, before.st_mtime_ns))
        after = os.stat(directory / "out.csv")
        assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)
        _committed(directory)
        assert "these are not as its build left them: out.csv." in _snapshot().output

    def test_a_time_is_held_in_whole_seconds(self, demo, store):
        assert _run().exit_code == 0
        old = os.stat(demo / "out.csv")
        os.utime(demo / "out.csv", ns=(old.st_atime_ns, (old.st_mtime_ns // 10**9) * 10**9 + 1))
        assert _snapshot().exit_code == 0


class TestNoBuildToHoldItAgainst:
    def test_files_that_no_run_built_are_refused(self, demo, store):
        _change(demo / "out.csv", "a,b\n")
        result = _snapshot()
        assert result.exit_code == 1 and _snapshots(store) == []
        assert result.output.splitlines() == [
            "Error: acme/demo has not been built by `chartbook run` here since it was put in git.",
            *BUILD_IT,
        ]

    def test_a_build_that_failed_is_said_to_be_that(self, work, store, monkeypatch):
        table = {**DEMO, "scripts": {"build": "echo a,b > out.csv && exit 3"}}
        directory = _committed(_folder(work / "p", table))
        monkeypatch.chdir(directory)
        assert _run().exit_code == 3
        note = _note(directory)
        assert note["state"] == "building" and "outputs" not in note
        said = _snapshot().output.splitlines()
        began = f"{note['began_at'][:10]} {note['began_at'][11:16]} UTC"
        assert said == [
            f"Error: acme/demo: its last build here failed, was stopped, or is still running (it began {began}).",
            "To build again:",
            "  chartbook run",
        ]

    def test_a_build_that_ended_without_writing_what_it_declares_is_one_that_failed(self, work, store, monkeypatch):
        table = {**DEMO, "dataframes": {name: {"path": f"./{name}.csv", "docs": "d"} for name in ("one", "two")}}
        table["scripts"] = {"build": "echo a > one.csv"}
        directory = _committed(_folder(work / "p", table, "/*.csv\n"))
        monkeypatch.chdir(directory)
        assert _run().exit_code == 1 and _note(directory)["state"] == "building"
        assert "its last build here failed, was stopped, or is still running" in _snapshot().output

    def test_a_run_that_stops_before_its_script_leaves_the_note_as_it_was(self, demo, store):
        """Found by the review of the design: "gone when a build starts" was a removal, also where nothing was started."""
        assert _run().exit_code == 0
        note = _note(demo)
        assert _run("no-such-script").exit_code != 0
        assert _note(demo) == note and _snapshot().exit_code == 0

    def test_another_script_leaves_the_note_alone(self, demo, store):
        assert _run().exit_code == 0
        note = _note(demo)
        assert _run("test").exit_code == 0 and _note(demo) == note

    def test_a_note_of_another_pipeline_or_another_machine_is_no_note_of_this_one(self, demo, store, monkeypatch):
        """Found by the review of the design: a path is not enough where a container puts every project at one, or one home serves several machines."""
        assert _run().exit_code == 0
        note = _note(demo)
        built.note_path(demo).write_text(json.dumps({**note, "pipeline": "acme/other"}), encoding="utf-8")
        assert _snapshot().output.splitlines() == [
            "Error: acme/demo has not been built by `chartbook run` here: the note of a build of this folder is of acme/other.",
            *BUILD_IT,
        ]
        built.note_path(demo).write_text(json.dumps({**note, "machine": "another"}), encoding="utf-8")
        assert _snapshot().output.splitlines()[0] == (
            "Error: acme/demo has not been built by `chartbook run` here: the note of a build of this folder is left by another machine."
        )

    def test_a_note_that_another_run_has_replaced_is_not_written_over(self, demo, store):
        """Two runs of one folder: the first to end finds that the note is no longer its own."""
        began = built.began(demo, "acme/demo")
        later = built.began(demo, "acme/demo")
        _change(demo / "out.csv", "a,b\n")
        built.finished(began)
        assert not began.kept and _note(demo)["state"] == "building" and _note(demo)["token"] == later.token
        built.finished(later)
        assert later.kept and _note(demo)["state"] == "built"


class TestWhatTheReviewOfTheCodeFound:
    def test_scripts_that_cannot_be_read_do_not_let_a_snapshot_through(self, work, store, monkeypatch):
        """The check stepped aside for a manifest it could not read, and the snapshot was then made, of files no run had built, with no `--as-is`."""
        table = {**DEMO, "scripts": {"my build": "echo a,b > out.csv"}}
        directory = _folder(work / "p", table)
        _change(directory / "out.csv", "a,b\n")
        _committed(directory)
        monkeypatch.chdir(directory)
        assert _run().exit_code != 0
        result = _snapshot()
        assert result.exit_code == 1 and _snapshots(store) == []
        said = result.output.splitlines()
        assert said[0].startswith("Error: acme/demo: whether a run built its files cannot be told: ") and "my build" in said[0]
        assert said[-4:] == ["Put that right, then:", "  chartbook run", *BY_HAND]
        assert _snapshot("--as-is").exit_code == 0

    def test_a_note_whose_folder_is_only_away_is_kept_and_so_is_another_machines(self, demo, store, work, monkeypatch):
        """A drive that is unplugged, a share that is not connected: the folder is away, and its files are as the build left them."""
        parent = work / "drive"
        other = _committed(_folder(parent / "other", {**DEMO, "project": {"id": "acme/other", "lock_outputs": False}}))
        monkeypatch.chdir(other)
        assert _run().exit_code == 0
        kept = built.note_path(other)
        theirs = kept.with_name("0" * 32 + ".json")
        # Another machine's, of a folder that is not on this one, in a folder that is: not this machine's to forget
        theirs.write_text(json.dumps({**_note(other), "machine": "node-2", "folder": str(work / "node-2-proj")}), encoding="utf-8")
        monkeypatch.chdir(demo)
        parent.rename(work / "unplugged")
        assert _run().exit_code == 0
        assert kept.exists() and theirs.exists()
        (work / "unplugged").rename(parent)
        monkeypatch.chdir(other)
        assert _snapshot().exit_code == 0

    def test_a_run_refused_as_its_script_is_started_leaves_the_note_as_it_was(self, demo, store, monkeypatch):
        """On Windows a share with no drive letter is refused there: nothing was built, and the words after it were "its last build here failed"."""
        from chartbook import run

        def refuse(*arguments, **options):
            raise run.RunError("the script was not run")

        assert _run().exit_code == 0
        note = _note(demo)
        with monkeypatch.context() as patched:
            patched.setattr(run, "execute", refuse)
            assert _run().exit_code != 0
        assert _note(demo) == note and _snapshot().exit_code == 0
        # And where there was none before, there is none after
        built.note_path(demo).unlink()
        with monkeypatch.context() as patched:
            patched.setattr(run, "execute", refuse)
            assert _run().exit_code != 0
        assert not built.note_path(demo).exists()

    def test_one_folder_built_under_two_spellings_has_one_note(self, demo, store, work):
        other = work / "DEMO"
        if not other.is_dir():
            pytest.skip("this disk tells letter cases apart")
        assert _run().exit_code == 0
        assert _run("--project-dir", str(other)).exit_code == 0
        assert len(list(built.folder().glob("*.json"))) == 1
        assert _snapshot().exit_code == 0

    def test_a_file_outside_the_folder_is_the_snapshots_to_speak_of(self, work, store, monkeypatch):
        """It was said to be "not committed", which it was; `--as-is` then failed for the true reason."""
        table = {key: value for key, value in DEMO.items() if key != "scripts"}
        table["dataframes"] = {"out": {"path": "../shared/x.csv", "docs": "d"}}
        (work / "mono" / "shared").mkdir(parents=True)
        _change(work / "mono" / "shared" / "x.csv", "a,b\n")
        directory = _folder(work / "mono" / "p", table)
        _committed(work / "mono")
        monkeypatch.chdir(directory)
        result = _snapshot()
        assert "declares files that are not committed" not in result.output
        assert result.output == _snapshot("--as-is").output

    def test_a_note_that_does_not_say_whose_it_is_is_no_note(self, demo, store):
        assert _run().exit_code == 0
        note = _note(demo)
        for key in ("pipeline", "machine", "state", "folder", "token"):
            built.note_path(demo).write_text(json.dumps({k: v for k, v in note.items() if k != key}), encoding="utf-8")
            assert built.read(demo) is None, key
            said = " ".join(_snapshot().output.split())
            assert "acme/demo: whether `chartbook run` built it here cannot be told: the note that a run leaves, " in said
            assert f"{built.note_path(demo).name}, cannot be read as one, and the next run writes it anew." in said
        built.note_path(demo).write_text("{ half a no", encoding="utf-8")
        assert built.read(demo) is None
        built.note_path(demo).write_text(json.dumps({**note, "schema": "chartbook/built/v0"}), encoding="utf-8")
        assert built.read(demo) is None
        built.note_path(demo).write_text(json.dumps(note), encoding="utf-8")
        assert built.read(demo) == note

    @pytest.mark.parametrize("made", ["a folder", "cut short", "a link to itself"])
    def test_something_else_where_the_note_belongs_is_named_and_is_no_folder_never_built(self, demo, store, made):
        """A snapshot said "has not been built by `chartbook run` here" of a folder that a run had built, with its note damaged and not named."""
        from tests.fixtures import symlinks_work

        assert _run().exit_code == 0
        note = built.note_path(demo)
        if made == "cut short":
            note.write_bytes(note.read_bytes()[: note.stat().st_size // 2])
        else:
            note.unlink()
            if made == "a folder":
                note.mkdir()
            elif not symlinks_work():
                pytest.skip("this user may not make a symlink here (Windows without Developer Mode)")
            else:
                note.symlink_to(note.name)
        result = _snapshot()
        said = " ".join(result.output.split())
        assert result.exit_code == 1 and _snapshots(store) == []
        assert "has not been built" not in said and f"cannot be told: the note that a run leaves, {note}, " in said, result.output
        assert {"a folder": "is a folder, and a file belongs there.", "cut short": "cannot be read as one", "a link to itself": "is a link that leads to no file."}[made] in said
        assert result.output.splitlines()[-4:] == BUILD_IT
        if made == "cut short":  # the next run writes it anew, and says nothing of it
            assert _run().exit_code == 0 and _snapshot().exit_code == 0

    def test_the_list_says_as_is_only_of_a_folder_as_it_stands(self, work, store):
        """The choice was made at the commit the folder was on, for a line that checks another out first."""
        from chartbook import missing

        table = {key: value for key, value in DEMO.items() if key != "scripts"}
        directory = _committed(_folder(work / "mid", {**table, "project": {"id": "acme/mid"}}))
        _change(directory / "out.csv", "a,b\n")  # declared, and not committed

        def command(**how) -> str:
            line = missing.Wanted("acme/mid", folder=directory, top=directory, builds=False, **how)
            listing = missing.Listing("acme/report", work / "report", stores=[str(work / "mine")], wanted=[line])
            return missing.said(listing, here=work / "report")[-5].strip()

        typed = missing._quoted(directory)
        assert command(commit=None) == f"chartbook snapshot --as-is --project-dir {typed}"
        assert command(commit="c" * 40, on_commit=True) == f"chartbook snapshot --as-is --project-dir {typed}"
        assert command(commit="c" * 40, on_commit=False) == f"chartbook snapshot --project-dir {typed}"


class TestWhatIsSourceAndWhatIsBuilt:
    def test_a_built_file_that_git_tracks_is_what_the_build_left_and_not_what_it_ran_on(self, work, store, monkeypatch):
        """A build that writes another table each time, kept in git: the table it found when it began is not what it is held against."""
        table = {**DEMO, "scripts": {"build": "echo row >> out.csv"}}
        directory = _committed(_folder(work / "p", table, "/build.log\n"))
        monkeypatch.chdir(directory)
        for _ in range(2):
            assert _run().exit_code == 0
            _committed(directory)
        note = _note(directory)
        assert "out.csv" not in note["source"] and "out.csv" in note["outputs"]
        result = _snapshot()
        assert result.exit_code == 0, result.output

    def test_a_lockfile_that_git_ignores_is_what_the_build_ran_on_all_the_same(self, demo, store):
        """A project that keeps its lockfile out of git: it still says what the build read."""
        _change(demo / ".gitignore", IGNORED + "/chartbook.lock\n")
        _committed(demo)
        assert _run().exit_code == 0
        read = {"id": "acme/rates", "location": {"kind": "store", "commit": "a" * 40, "made_at": "2026-01-01T00:00:00.000000Z"}}
        lock.write_lock(lock.Lock(root="acme/demo", dependencies=[read]), demo / "chartbook.lock")
        assert "chartbook.lock" in built.source_files(demo)
        assert _snapshot().output.splitlines()[0] == "Error: acme/demo: these differ from what it was built from: chartbook.lock (new)."

    def test_a_file_that_was_source_and_is_ignored_now_is_not_held_against_it(self, demo, store):
        """What is source is asked when the snapshot is made. Such a file is still there, and is not called gone."""
        _change(demo / "scratch.txt", "notes to self\n")
        assert _run().exit_code == 0 and "scratch.txt" in _note(demo)["source"]
        with open(demo / ".git" / "info" / "exclude", "a", encoding="utf-8", newline="\n") as ignored:
            ignored.write("/scratch.txt\n")
        result = _snapshot()
        assert result.exit_code == 0, result.output
        # One that is gone is
        (demo / ".git" / "info" / "exclude").write_text("", encoding="utf-8")
        (demo / "scratch.txt").unlink()
        assert "these differ from what it was built from: scratch.txt (gone)." in _snapshot().output

    def test_a_file_that_git_ignores_is_no_source(self, demo, store):
        _change(demo / "build.log", "whatever the build logs\n")
        assert _run().exit_code == 0
        assert sorted(_note(demo)["source"]) == [".gitignore", "chartbook.toml"]
        _change(demo / "build.log", "and more\n")
        assert _snapshot().exit_code == 0


class TestTakingTheFilesAsTheyAre:
    def test_as_is_makes_it_and_its_record_does_not_say_chartbook_ran_the_build(self, demo, store):
        _change(demo / "out.csv", "a,b\n")
        result = _snapshot("--as-is")
        assert result.exit_code == 0, result.output
        (taken,) = _snapshots(store)
        assert not taken.built_by_run

    def test_the_way_past_is_typed_with_what_else_was_typed(self, demo, store, work, monkeypatch):
        from chartbook import missing

        _change(demo / "out.csv", "a,b\n")
        monkeypatch.chdir(work)
        here = f" --project-dir {missing._quoted(demo)}"
        # A store the machine has, by its name: one it has not is said first, before the folder is held against its build
        said = _snapshot("--project-dir", str(demo), "--deep", "--complete", "--store", "default").output.splitlines()
        assert said[2] == f"  chartbook run{here}"
        assert said[4] == f"  chartbook snapshot --as-is --deep --store default --complete{here}"

    def test_the_folder_is_in_the_command_of_a_refusal(self, demo, store, work, monkeypatch):
        from chartbook import missing

        assert _run().exit_code == 0
        _change(demo / "out.csv", "a,b\n1,2\n3,4\n")
        monkeypatch.chdir(work)
        here = f" --project-dir {missing._quoted(demo)}"
        assert _snapshot("--project-dir", str(demo)).output.splitlines()[2] == f"  chartbook run{here}"

    def test_the_option_is_in_the_help(self):
        from click.testing import CliRunner

        from chartbook.cli import main

        said = " ".join(CliRunner().invoke(main, ["snapshot", "--help"], prog_name="chartbook").output.split())
        assert "--as-is Take what is on disk as it is, without holding it against the last build `chartbook run` made here" in said


class TestAPipelineThatNothingBuilds:
    """It has no `build` script, and commits what it declares: its commit is the whole of it, and it is not asked."""

    def test_what_it_declares_is_committed_and_it_is_not_asked(self, work, store, monkeypatch):
        table = {key: value for key, value in DEMO.items() if key != "scripts"}
        directory = _folder(work / "p", table, "/build.log\n")
        _change(directory / "out.csv", "a,b\n")
        _committed(directory)
        monkeypatch.chdir(directory)
        result = _snapshot()
        assert result.exit_code == 0, result.output
        (taken,) = _snapshots(store)
        assert not taken.built_by_run and not built.note_path(directory).exists()

    def test_what_it_declares_and_does_not_commit_is_said(self, work, store, monkeypatch):
        """Found by the review of the design: it was told to `chartbook run`, which says it has no such script."""
        table = {key: value for key, value in DEMO.items() if key != "scripts"}
        directory = _committed(_folder(work / "p", table))
        _change(directory / "out.csv", "a,b\n")
        monkeypatch.chdir(directory)
        result = _snapshot()
        assert result.exit_code == 1 and result.output.splitlines() == [
            "Error: acme/demo has no `build` script, and declares files that are not committed: out.csv.",
            "Commit them. Or, to take what is on disk as it is:",
            "  chartbook snapshot --as-is",
        ]
        assert _snapshot("--as-is").exit_code == 0


class TestTheNotesThemselves:
    def test_a_note_whose_folder_is_gone_is_removed_when_another_is_written(self, demo, store, work, monkeypatch):
        import shutil

        other = _committed(_folder(work / "other", {**DEMO, "project": {"id": "acme/other"}}))
        monkeypatch.chdir(other)
        assert _run().exit_code == 0
        gone = built.note_path(other)
        assert gone.exists()
        monkeypatch.chdir(demo)  # first: Windows removes no folder that a process stands in (found by running this there)
        shutil.rmtree(other, onerror=lambda function, path, _: (os.chmod(path, 0o700), function(path)))
        assert _run().exit_code == 0
        assert not gone.exists() and built.note_path(demo).exists()

    def test_a_note_whose_folder_is_there_is_kept(self, demo, store, work, monkeypatch):
        other = _committed(_folder(work / "other", {**DEMO, "project": {"id": "acme/other"}}))
        monkeypatch.chdir(other)
        assert _run().exit_code == 0
        monkeypatch.chdir(demo)
        assert _run().exit_code == 0
        assert built.note_path(other).exists() and built.note_path(demo).exists()

    def test_a_script_never_started_does_not_take_anothers_note_back(self, demo, store):
        first = built.began(demo, "acme/demo")
        second = built.began(demo, "acme/demo")
        built.never_started(first)
        assert _note(demo)["token"] == second.token and _note(demo)["state"] == "building"
        # And the second's own is put back to what it found: the first's "a build began"
        built.never_started(second)
        assert _note(demo)["token"] == first.token and _note(demo)["state"] == "building"

    def test_a_cache_that_cannot_be_written_is_said_and_the_build_is_made(self, demo, store, monkeypatch):
        def refuse(path, note):
            raise PermissionError(13, "Permission denied", str(path))

        monkeypatch.setattr(built, "_write", refuse)
        result = _run()
        assert result.exit_code == 0 and _ran(demo) == 1
        # Said in the last lines, in place of the command, which would refuse this build (found by a bug hunt:
        # the run said so, and then named `chartbook snapshot` all the same)
        # Said as the run went, and the last lines name no command, which would refuse this build (found by a bug
        # hunt: the run said so, and then named `chartbook snapshot` all the same)
        assert result.output.count("the note of this build could not be kept") == 1
        assert result.output.splitlines()[-1] == "Built acme/demo."
        # And the run that makes its own snapshot holds it against what it has in hand
        strict = _run("--snapshot", "--no-gc-reminder")
        assert strict.exit_code == 0, strict.output

    def test_a_build_another_run_overtook_names_no_snapshot(self, demo, store, monkeypatch):
        """Found by a bug hunt, two runs of one folder at once: the slower said its note could not be kept, then `commit, then chartbook snapshot`."""
        finished = built.finished

        def another_run_began(building):
            built.began(building.directory, "acme/demo")  # as a second `chartbook run` started meanwhile does
            return finished(building)

        monkeypatch.setattr(built, "finished", another_run_began)
        result = _run()
        assert result.exit_code == 0 and _ran(demo) == 1
        assert result.output.count("the note of this build could not be kept") == 1
        assert result.output.splitlines()[-1] == "Built acme/demo."
        assert "then `chartbook snapshot`" not in result.output

    def test_under_frozen_a_note_not_kept_is_still_said(self, demo, store, monkeypatch):
        """--frozen prints no closing lines: the note that could not be kept is said as the run goes all the same."""
        finished = built.finished

        def another_run_began(building):
            built.began(building.directory, "acme/demo")
            return finished(building)

        monkeypatch.setattr(built, "finished", another_run_began)
        result = _run("--frozen", "--force")
        assert result.output.count("the note of this build could not be kept") == 1, result.output

    def test_a_run_that_makes_its_own_snapshot_holds_it_against_its_own_build(self, demo, store, monkeypatch):
        """A file that changes between the end of the build and the snapshot is not the build's."""
        finished = built.finished

        def and_then_a_file_changes(building):
            note = finished(building)
            _change(building.directory / "out.csv", "a,b\nwritten,since\n")
            return note

        monkeypatch.setattr(built, "finished", and_then_a_file_changes)
        result = _run("--snapshot", "--no-gc-reminder")
        assert result.exit_code == 1 and _snapshots(store) == []
        assert "these are not as its build left them: out.csv, so no snapshot was made" in result.output

    def test_the_same_folder_by_another_name_has_the_same_note(self, demo, store, work):
        other = work / "DEMO"
        if not other.is_dir():
            pytest.skip("this disk tells letter cases apart")
        assert _run().exit_code == 0
        assert built.read(other) == _note(demo)

    def test_a_folder_in_no_repository_has_no_note_and_its_build_runs(self, work, store, monkeypatch):
        directory = _folder(work / "loose")
        monkeypatch.chdir(directory)
        result = _run()
        assert result.exit_code == 0 and _ran(directory) == 1
        assert not built.note_path(directory).exists() and "could not be kept" not in result.output

    def test_in_a_repository_git_does_not_trust_the_run_says_why_it_kept_no_note(self, demo, store, monkeypatch):
        """Found on Windows, on a share: the run built, left no note and said nothing; the snapshot typed next was the first to say."""
        from chartbook.missing import _quoted
        from tests.test_not_in_your_store import DUBIOUS, NOT_TRUSTED, _git_refuses

        at = demo.as_posix()
        _git_refuses(monkeypatch, DUBIOUS.format(at=at), under=demo)
        result = _run()
        assert result.exit_code == 0 and _ran(demo) == 1, result.output
        assert not built.note_path(demo).exists()
        # Said last, in place of the command that makes a snapshot: that one would be refused, for git's
        # trust and then for the note (found by the review: the line was said, and then the command was)
        assert result.output.splitlines()[-2:] == [
            "Built acme/demo.",
            "No note of this build was kept: " + NOT_TRUSTED.format(folder=demo, at=at, typed=_quoted(at)) + ".",
        ], result.output
        assert "chartbook snapshot" not in result.output

    def test_it_is_not_said_where_no_snapshot_comes_next(self, demo, store, monkeypatch):
        """Under ``--frozen``, which is for CI and for a store one may only read, a run's last lines name no snapshot, and no note for one."""
        from tests.test_not_in_your_store import DUBIOUS, _git_refuses

        _git_refuses(monkeypatch, DUBIOUS.format(at=demo.as_posix()), under=demo)
        result = _run("--frozen")
        assert result.exit_code == 0, result.output
        assert "note" not in result.output and "chartbook snapshot" not in result.output

    def test_where_git_fails_some_other_way_the_run_says_nothing_of_a_note(self, demo, store, monkeypatch):
        """In no repository there is no snapshot to hold against a note; and git that could not be run is said by what needs git."""
        from chartbook import snapshot
        from tests.test_not_in_your_store import _git_refuses

        for words in ("fatal: not a git repository (or any of the parent directories): .git", f"{snapshot._GIT_NOT_RUN}: no git"):
            with monkeypatch.context() as patched:
                _git_refuses(patched, words, under=demo)
                result = _run()
            assert result.exit_code == 0, result.output
            assert "note" not in result.output, result.output

    def test_what_a_build_writes_is_listed_with_its_files(self, demo):
        from chartbook import run

        assert run.what_a_build_writes(demo) == [("out", "./out.csv", [])]
        _change(demo / "out.csv", "a,b\n")
        assert run.what_a_build_writes(demo) == [("out", "./out.csv", [demo / "out.csv"])]
        assert run.unwritten(demo) == [] and list(built.built_files(demo)) == ["out.csv"]
