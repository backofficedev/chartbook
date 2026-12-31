"""Regression tests for the twentieth pre-release 0.6.0 audit: links, and the git cache's checkouts."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import built, links, snapshot
from chartbook.cli import main
from chartbook.missing import _quoted
from tests.test_lock_by_kind import _git
from tests.test_run_builds_and_snapshot_is_typed import (  # noqa: F401 - fixtures among them
    DEMO,
    _committed,
    _folder,
    _run,
    _snapshot,
    _snapshots,
    _write,
    store,
    work,
)

#: A build that copies the one table of the pipeline it depends on, as a reference to it resolves
READS = "from chartbook import data\nopen('out.csv', 'w', newline='\\n').write(open(data.path('{ref}:out')).read())\n"
IGNORED = "/out.csv\n/build.log\n/chartbook.links.toml\n"


def _upstream(work: Path, store, rows: str = "1,2") -> Path:
    """Another pipeline, ``acme/up``, in a repository of its own, with one snapshot of ``a,b`` and one row."""
    directory = _committed(_folder(work / "up", {**DEMO, "project": {"id": "acme/up"}}))
    (directory / "out.csv").write_text(f"a,b\n{rows}\n", encoding="utf-8", newline="\n")
    if store is not None:
        snapshot.make(directory, store=store)
    return directory


def _consumer(work: Path, entry: dict, key: str = "acme/up") -> Path:
    """A pipeline whose build copies ``out`` of the one it depends on; everything committed."""
    directory = _folder(
        work / "demo",
        {**DEMO, "scripts": {"build": f"{sys.executable} build.py"}, "dependencies": {key: entry}},
        ignored=IGNORED,
    )
    (directory / "build.py").write_text(READS.format(ref=key), encoding="utf-8", newline="\n")
    return _committed(directory)


def _note(directory: Path) -> dict:
    return json.loads(built.note_path(directory).read_text(encoding="utf-8"))


def _link(*arguments: str):
    return CliRunner().invoke(main, ["link", *arguments])


class TestAudit20ABuildThatReadALinkIsNoSnapshots:
    """A run with ``chartbook.links.toml`` in place reads working files; what it leaves is labelled with no pin."""

    def test_a_linked_build_is_refused_after_the_links_file_is_gone_until_it_is_run_again(self, work, store, monkeypatch):
        upstream = _upstream(work, store)
        demo = _consumer(work, {})
        monkeypatch.chdir(demo)
        assert _run().exit_code == 0
        _committed(demo)  # with its lockfile
        assert "links" not in _note(demo)

        # The other pipeline's working file, never committed and never snapshotted, read by a link
        (upstream / "out.csv").write_text("a,b\n777,777\n", encoding="utf-8", newline="\n")
        assert _link("acme/up", str(upstream)).exit_code == 0
        result = _run()
        assert result.exit_code == 0, result.output
        assert (demo / "out.csv").read_text(encoding="utf-8") == "a,b\n777,777\n"
        assert _note(demo)["links"] == ["acme/up"]

        # The links file is one git ignores, so no source file says it was there
        (demo / links.NAME).unlink()
        assert CliRunner().invoke(main, ["lock", "inputs", "--update"]).exit_code == 0
        result = _snapshot()
        assert result.exit_code == 1, result.output
        assert "read working files in place of pins, by chartbook.links.toml (acme/up)" in result.output
        assert "`chartbook lock inputs --update`" in result.output and "`chartbook run`" in result.output
        assert "--as-is" not in result.output
        assert not [taken for taken in _snapshots(store) if taken.pipeline == "acme/demo"]

        # Built again without the link, it reads its pin, and is a snapshot's
        assert _run().exit_code == 0
        assert (demo / "out.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"
        assert "links" not in _note(demo)
        result = _snapshot()
        assert result.exit_code == 0, result.output
        assert [taken.pipeline for taken in _snapshots(store)].count("acme/demo") == 1

    def test_a_frozen_run_reads_its_pins_and_its_build_is_a_snapshots(self, work, store, monkeypatch):
        upstream = _upstream(work, store)
        demo = _consumer(work, {})
        monkeypatch.chdir(demo)
        assert _run().exit_code == 0
        _committed(demo)
        (upstream / "out.csv").write_text("a,b\n777,777\n", encoding="utf-8", newline="\n")
        assert _link("acme/up", str(upstream)).exit_code == 0
        result = _run("--frozen")
        assert result.exit_code == 0, result.output
        assert (demo / "out.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"
        assert "links" not in _note(demo)
        (demo / links.NAME).unlink()
        assert _snapshot().exit_code == 0

    def test_the_refusals_while_the_file_is_there_say_to_build_again(self, work, store, monkeypatch):
        _upstream(work, store)
        demo = _consumer(work, {})
        monkeypatch.chdir(demo)
        (demo / links.NAME).write_text("", encoding="utf-8")
        with pytest.raises(snapshot.SnapshotError, match="build again with `chartbook run`, then snapshot"):
            snapshot.make(demo, store)
        result = _run("--snapshot")
        assert result.exit_code == 1
        assert "then `chartbook run --snapshot` again, which builds without the link" in result.output

    def test_a_note_that_says_links_is_refused_whatever_else_is_as_it_was(self, work, store, monkeypatch):
        _upstream(work, store)
        demo = _consumer(work, {})
        building = built.began(demo, "acme/demo", links=("acme/up",))
        (demo / "out.csv").write_text("a,b\n", encoding="utf-8", newline="\n")
        note = built.finished(building)
        with pytest.raises(built.NotHeld) as refusal:
            built.held(demo, note)
        assert refusal.value.why == "links" and refusal.value.detail == "acme/up"
        assert not built.would_hold(demo, "acme/demo")


class TestAudit20TheLinkCommandAReadPrintsCanBePasted:
    """A read of a dependency with no snapshot names ``chartbook link``; the command takes the folder's own ID, not the key."""

    def _said(self, demo: Path, ref: str) -> str:
        from chartbook.errors import AssetNotPinnedError
        from chartbook.resolve import resolve

        with pytest.raises(AssetNotPinnedError) as refused:
            resolve(ref, start_dirs=[demo])
        return str(refused.value)

    def test_a_dependency_under_a_short_key_is_named_by_its_own_id_and_the_command_works(self, work, monkeypatch):
        import re
        import shlex

        upstream = _upstream(work, None)  # no snapshot of it
        demo = _consumer(work, {"path": "../up"}, key="up")
        monkeypatch.chdir(demo)
        said = self._said(demo, "up:out")
        assert f"`chartbook link acme/up {_quoted(upstream)}`" in said
        typed = shlex.split(re.search(r"`chartbook (link [^`]*)`", said).group(1))
        result = CliRunner().invoke(main, typed)
        assert result.exit_code == 0, result.output
        assert links.read(demo) == {"acme/up": upstream}
        with pytest.warns(links.LinkedDependencyWarning):
            from chartbook.resolve import resolve

            assert resolve("up:out", start_dirs=[demo]).path == upstream / "out.csv"

    def test_read_from_another_folder_the_command_names_the_pipeline_that_reads(self, work, monkeypatch):
        import shlex

        upstream = _upstream(work, None)
        demo = _consumer(work, {"path": "../up"}, key="up")
        monkeypatch.chdir(work)
        said = self._said(demo, "up:out")
        assert f"`chartbook link acme/up {_quoted(upstream)} --project-dir {_quoted(demo)}`" in said

    def test_a_folder_with_no_manifest_is_said_to_hold_no_pipeline(self, work, monkeypatch):
        _upstream(work, None)
        demo = _consumer(work, {})
        (work / "empty").mkdir()
        monkeypatch.chdir(demo)
        result = _link("acme/up", str(work / "empty"))
        assert result.exit_code == 1
        assert "No chartbook.toml in " in result.output and "None" not in result.output
        # And the pipeline that is to read it is one too
        result = _link("acme/up", str(work / "up"), "--project-dir", str(work / "empty"))
        assert result.exit_code == 1 and "No chartbook.toml in " in result.output and "--project-dir" in result.output
        assert not (work / "empty" / links.NAME).exists()

    def test_a_pipeline_this_one_does_not_depend_on_is_not_linked_nor_is_itself(self, work, monkeypatch):
        upstream = _upstream(work, None)
        demo = _consumer(work, {})
        other = _committed(_folder(work / "other", {**DEMO, "project": {"id": "acme/other"}}))
        monkeypatch.chdir(demo)
        result = _link("acme/other", str(other))
        assert result.exit_code == 1
        assert "acme/other is not declared in [dependencies]" in result.output and "\n  chartbook add acme/other\n" in result.output
        result = _link("acme/demo", str(demo))
        assert result.exit_code == 1 and "acme/demo is this pipeline itself" in result.output
        assert not (demo / links.NAME).exists()
        # One it depends on, under whatever key, is linked
        assert _link("acme/up", str(upstream)).exit_code == 0


class TestAudit20ARunHonorsALinkForADependencyWithNoSnapshot:
    """``chartbook run`` reads a linked dependency from its working folder, so nothing of it has to be in the store."""

    @pytest.mark.parametrize("entry, key", [({}, "acme/up"), ({"path": "../up"}, "up"), ({"id": "acme/up"}, "rates")])
    def test_it_builds_and_says_what_it_read_and_its_build_is_no_snapshots(self, work, store, monkeypatch, entry, key):
        upstream = _upstream(work, None, rows="5,6")  # built, and never snapshotted
        demo = _consumer(work, entry, key=key)
        monkeypatch.chdir(demo)
        assert _link("acme/up", str(upstream)).exit_code == 0
        result = _run()
        assert result.exit_code == 0, result.output
        assert (demo / "out.csv").read_text(encoding="utf-8") == "a,b\n5,6\n"
        assert f"Note: the build reads {key} from its working folder (chartbook.links.toml), not as pinned.\n" in result.output
        assert "not used here" not in result.output and "cannot be built yet" not in result.output
        # Its last lines do not name a command that would be refused
        assert "is not a build to snapshot" in result.output
        assert "commit, then `chartbook snapshot`" not in result.output
        assert _note(demo)["links"] == ["acme/up"]
        _committed(demo)
        (demo / links.NAME).unlink()
        refused = _snapshot()
        assert refused.exit_code == 1 and "read working files in place of pins" in refused.output
        assert _snapshots(store) == []

    def test_a_frozen_run_and_ci_read_no_link_and_refuse_as_before(self, work, store, monkeypatch):
        upstream = _upstream(work, None)
        demo = _consumer(work, {})
        monkeypatch.chdir(demo)
        assert _link("acme/up", str(upstream)).exit_code == 0
        frozen = _run("--frozen")
        assert frozen.exit_code == 1 and "cannot be built from its lockfile alone (--frozen)" in frozen.output
        monkeypatch.setenv("CI", "true")
        in_ci = _run()
        assert in_ci.exit_code == 1 and "acme/demo cannot be built yet" in in_ci.output
        assert not (demo / "out.csv").exists()

    def test_a_dependency_that_is_not_linked_still_stops_the_run(self, work, store, monkeypatch):
        upstream = _upstream(work, None)
        _committed(_folder(work / "other", {**DEMO, "project": {"id": "acme/other"}}))
        demo = _consumer(work, {})
        _write(demo, {
            **DEMO, "scripts": {"build": f"{sys.executable} build.py"},
            "dependencies": {"acme/up": {}, "other": {"path": "../other"}},
        })
        _committed(demo)
        monkeypatch.chdir(demo)
        assert _link("acme/up", str(upstream)).exit_code == 0
        result = _run()
        assert result.exit_code == 1, result.output
        assert "acme/demo cannot be built yet: 1 pipeline it reads is not in the store" in result.output
        assert "1. acme/other" in result.output and "acme/up    " not in result.output
        assert not (demo / "out.csv").exists()

    def test_a_pin_by_itself_goes_by_the_store_and_says_the_link_is_not_used(self, work, store, monkeypatch):
        upstream = _upstream(work, None)
        demo = _consumer(work, {})
        monkeypatch.chdir(demo)
        assert _link("acme/up", str(upstream)).exit_code == 0
        result = CliRunner().invoke(main, ["lock", "inputs"])
        assert result.exit_code == 1
        assert "Note: 1 link in chartbook.links.toml, not used here.\n" in result.output and "acme/demo cannot be pinned yet" in result.output


class TestAudit20AGitDependencysCheckoutHasItsCommitsBytesOnEveryMachine:
    """The cache's git changes no line ending for the machine it runs on: a pin of a committed text file is one hash everywhere."""

    @staticmethod
    def _with_git_settings(monkeypatch, **settings: str) -> None:
        """This user's git configuration, as git reads it from the environment, after the two settings every test has."""
        monkeypatch.setenv("GIT_CONFIG_COUNT", str(2 + len(settings)))
        for number, (key, value) in enumerate(settings.items(), 2):
            monkeypatch.setenv(f"GIT_CONFIG_KEY_{number}", key.replace("_", "."))
            monkeypatch.setenv(f"GIT_CONFIG_VALUE_{number}", value)

    @staticmethod
    def _repository(work: Path) -> Path:
        """A pipeline's repository that commits its table, with ``\\n`` line endings."""
        directory = _folder(work / "src", {"project": {"id": "acme/src"}, "dataframes": {"out": {"path": "./out.csv", "docs": "d"}}}, ignored="")
        (directory / "out.csv").write_bytes(b"a,b\n1,2\n")
        return _committed(directory)

    def test_autocrlf_and_a_users_attributes_change_nothing_and_the_repositorys_own_are_done(self, work, monkeypatch):
        from chartbook.gitcache import GitCache

        source = self._repository(work)
        (source / ".gitattributes").write_bytes(b"*.txt text eol=crlf\n")
        (source / "notes.txt").write_bytes(b"one\ntwo\n")
        _committed(source)
        theirs = work / "their-attributes"
        theirs.write_bytes(b"*.csv text eol=crlf\n")
        # As Git for Windows sets it, and a file of attributes of this user's own for every repository
        self._with_git_settings(monkeypatch, core_autocrlf="true", core_eol="crlf", core_attributesFile=str(theirs))
        checkout = GitCache(work / "git").get(str(source))
        assert (checkout.path / "out.csv").read_bytes() == b"a,b\n1,2\n"
        # What the repository's own .gitattributes asks for is the same on every machine, and is done
        assert (checkout.path / "notes.txt").read_bytes() == b"one\r\ntwo\r\n"

    def test_a_lockfile_pinned_elsewhere_is_met_from_the_repository_where_autocrlf_is_on(self, work, monkeypatch):
        from chartbook import config, lock
        from chartbook.gitcache import GitCache
        from chartbook.store import FolderStore

        self._repository(work)
        demo = _committed(_folder(work / "demo", {"project": {"id": "acme/demo"}, "dependencies": {"g": {"git": "../src"}}}))
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store-a"))
        first = lock.pin(demo, FolderStore(work / "store-a"), GitCache(work / "git-a"))
        assert not first.problems
        pinned = (demo / lock.LOCK_FILE).read_bytes()

        # Another machine: its own store and git cache, and Git for Windows' setting
        self._with_git_settings(monkeypatch, core_autocrlf="true")
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store-b"))
        second = lock.pin(demo, FolderStore(work / "store-b"), GitCache(work / "git-b"))
        assert [(event.status, event.asset) for event in second.problems] == []
        assert second.count("restored") == 1 and second.count("lost") == 0
        assert (demo / lock.LOCK_FILE).read_bytes() == pinned
        assert not lock.verify(demo, FolderStore(work / "store-b")).problems


class TestAudit20ALinkNoReadFollowsMarksNoBuild:
    """``chartbook link`` wrote a line for any pipeline before 0.6.0: one for a pipeline this one does not depend on is read by nothing."""

    def test_a_build_beside_a_link_to_no_dependency_read_its_pins_and_is_a_snapshots(self, work, store, monkeypatch):
        _upstream(work, store)
        other = _committed(_folder(work / "other", {**DEMO, "project": {"id": "acme/other"}}))
        demo = _consumer(work, {})
        monkeypatch.chdir(demo)
        (demo / links.NAME).write_text(f'"acme/other" = "{other.as_posix()}"\n', encoding="utf-8", newline="\n")
        result = _run()
        assert result.exit_code == 0, result.output
        assert (demo / "out.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"
        assert "links" not in _note(demo)
        # Nothing is said of a link that changes nothing
        assert "link" not in result.output
        assert "read working files" not in result.output and "not a build to snapshot" not in result.output
        assert "Commit, then put it in your catalog, where other projects can read it too:\n  chartbook snapshot\n" in result.output
        (demo / links.NAME).unlink()
        _committed(demo)
        made = _snapshot()
        assert made.exit_code == 0, made.output


class TestAudit20ARunAndAReadFindADependencysLinkTheSameWay:
    """One rule says which link a dependency follows (``links.link_of``): a run cannot pass over a pin for a link its build's read then refuses."""

    def _refused(self, demo: Path, ref: str) -> str:
        from chartbook.resolve import resolve

        with pytest.raises(ValueError) as refused:
            resolve(ref, start_dirs=[demo])
        return str(refused.value)

    def test_a_line_under_the_key_of_a_folder_of_another_id_stops_the_run_before_its_build(self, work, store, monkeypatch):
        upstream = _upstream(work, None, rows="5,6")
        demo = _consumer(work, {"path": "../up"}, key="up")
        monkeypatch.chdir(demo)
        (demo / links.NAME).write_text('up = "../up"\n', encoding="utf-8", newline="\n")  # written by hand, under the key
        with pytest.raises(ValueError, match="gives the ID acme/up, not up"):
            links.followed(demo)
        result = _run()
        assert result.exit_code == 1, result.output
        assert (
            f"Error: acme/demo: chartbook.links.toml: up is linked to {upstream}, and that folder's chartbook.toml "
            f"gives the ID acme/up, not up."
        ) in result.output
        assert "It was not built" in result.output and "Traceback" not in result.output
        assert not (demo / "out.csv").exists() and not built.note_path(demo).exists()
        # And a read says the same
        assert "gives the ID acme/up, not up" in self._refused(demo, "up:out")

    def test_a_link_whose_folder_is_gone_stops_the_run_before_its_build(self, work, store, monkeypatch):
        from tests.fixtures import remove_tree

        upstream = _upstream(work, None)
        demo = _consumer(work, {})
        monkeypatch.chdir(demo)
        assert _link("acme/up", str(upstream)).exit_code == 0
        remove_tree(upstream)  # git's objects are read-only
        result = _run()
        assert result.exit_code == 1, result.output
        assert "which holds no pipeline: there is no chartbook.toml there" in result.output and "Traceback" not in result.output
        assert not (demo / "out.csv").exists()
        assert "which holds no pipeline" in self._refused(demo, "acme/up:out")

    def test_a_line_under_the_short_name_is_another_pipelines_and_no_read_of_this_one_follows_it(self, work, store, monkeypatch):
        """``up:out`` is ``acme/up`` here. A line under ``up`` is of the pipeline whose ID is ``up``, and its files were read for it."""
        from chartbook.resolve import resolve

        _upstream(work, store)
        another = _folder(work / "another", {**DEMO, "project": {"id": "up"}})
        (another / "out.csv").write_text("a,b\n777,777\n", encoding="utf-8", newline="\n")
        _committed(another)
        demo = _consumer(work, {})
        monkeypatch.chdir(demo)
        assert CliRunner().invoke(main, ["lock", "inputs"]).exit_code == 0
        (demo / links.NAME).write_text(f'up = "{another.as_posix()}"\n', encoding="utf-8", newline="\n")
        assert links.followed(demo) == {}
        location = resolve("up:out", start_dirs=[demo])
        assert another not in location.path.parents
        assert location.path.read_text(encoding="utf-8") == "a,b\n1,2\n"


#: The same build, as a tool that makes only what is out of date runs it (doit, make): with its target there, and its
#: one script no newer, it has nothing to do
READS_WHAT_IS_OUT_OF_DATE = (
    "import os\nfrom chartbook import data\n"
    "if os.path.exists('out.csv') and os.path.getmtime('out.csv') >= os.path.getmtime('build.py'):\n"
    "    print('out.csv is up to date')\n"
    "else:\n"
    "    open('out.csv', 'w', newline='\\n').write(open(data.path('{ref}:out')).read())\n"
)


class TestAudit20WhatALinkedBuildMadeIsNoSnapshotsUntilItIsMadeAgain:
    """A run after a linked one, with the links file deleted, may find nothing to do: its note is not a clean one over the linked build's files."""

    def _linked_then_what_the_refusal_says(self, work, store, monkeypatch) -> Path:
        """A build by a link, then the file deleted, the pins updated: as the refusal says, short of the build."""
        upstream = _upstream(work, store)
        demo = _consumer(work, {})
        (demo / "build.py").write_text(READS_WHAT_IS_OUT_OF_DATE.format(ref="acme/up"), encoding="utf-8", newline="\n")
        _committed(demo)
        monkeypatch.chdir(demo)
        (upstream / "out.csv").write_text("a,b\n777,777\n", encoding="utf-8", newline="\n")
        assert _link("acme/up", str(upstream)).exit_code == 0
        assert _run().exit_code == 0
        assert (demo / "out.csv").read_text(encoding="utf-8") == "a,b\n777,777\n"
        assert _note(demo)["linked_outputs"] == {"out.csv": ["acme/up"]}
        _committed(demo)
        (demo / links.NAME).unlink()
        assert CliRunner().invoke(main, ["lock", "inputs", "--update"]).exit_code == 0
        return demo

    def test_a_run_that_finds_nothing_to_do_leaves_the_mark_and_the_refusal_says_to_delete_the_file(self, work, store, monkeypatch):
        demo = self._linked_then_what_the_refusal_says(work, store, monkeypatch)
        first = _snapshot()
        assert first.exit_code == 1 and "first delete what this build made" in first.output and "out.csv" in first.output
        result = _run()  # "build again": the tool finds out.csv up to date
        assert result.exit_code == 0, result.output
        assert (demo / "out.csv").read_text(encoding="utf-8") == "a,b\n777,777\n"
        note = _note(demo)
        assert "links" not in note and note["linked_outputs"] == {"out.csv": ["acme/up"]}
        # The run's last lines do not name a command that would be refused
        assert "Not a build to snapshot: these were made by a build that read working files in place of pins" in result.output
        assert "makes again what is not. Then commit, and put it in your catalog, where other projects can read it too:\n  chartbook snapshot\n" in result.output
        _committed(demo)
        refused = _snapshot()
        assert refused.exit_code == 1, refused.output
        assert (
            "acme/demo: these were made by a build that read working files in place of pins, by chartbook.links.toml "
            "(acme/up), and no build since has made them again: out.csv."
        ) in refused.output
        assert "Delete them, and build again: `chartbook run`." in refused.output and "--as-is" not in refused.output
        assert not [taken for taken in _snapshots(store) if taken.pipeline == "acme/demo"]

        # Deleted, it is made again from the pin, and is a snapshot's
        (demo / "out.csv").unlink()
        assert _run().exit_code == 0
        assert (demo / "out.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"
        assert "linked_outputs" not in _note(demo)
        made = _snapshot()
        assert made.exit_code == 0, made.output

    @pytest.mark.parametrize("how", ["by hand, the link still in place", "touched"])
    def test_a_file_that_changed_before_the_next_build_began_stays_marked(self, work, store, monkeypatch, how):
        """Found by a review of the fix: a change between two runs (the build tool run by hand while the link was
        still in place, or a touch) was taken for "made again", and the snapshot was made of the linked data."""
        import os
        import subprocess
        import sys
        import time

        demo = self._linked_then_what_the_refusal_says(work, store, monkeypatch)
        out = demo / "out.csv"
        time.sleep(1.1)  # the change is in a later second than the linked build
        if how.startswith("by hand"):
            # Undone, the pins update and links file removal of the helper: the tool run by hand with the link in place
            assert _link("acme/up", str(work / "up")).exit_code == 0
            (work / "up" / "out.csv").write_text("a,b\n888,888\n", encoding="utf-8", newline="\n")
            out.unlink()
            subprocess.run([sys.executable, "build.py"], cwd=demo, check=True, capture_output=True)
            assert out.read_text(encoding="utf-8") == "a,b\n888,888\n"
            (demo / links.NAME).unlink()
        else:
            os.utime(out, None)
        time.sleep(1.1)  # the next build begins in a later second than the change
        assert _run().exit_code == 0  # the tool finds out.csv up to date
        assert _note(demo)["linked_outputs"] == {"out.csv": ["acme/up"]}
        _committed(demo)
        refused = _snapshot()
        assert refused.exit_code == 1, refused.output
        assert "no build since has made them again: out.csv" in refused.output
        assert not [taken for taken in _snapshots(store) if taken.pipeline == "acme/demo"]

    def test_the_run_that_is_to_end_with_a_snapshot_makes_none_of_it(self, work, store, monkeypatch):
        demo = self._linked_then_what_the_refusal_says(work, store, monkeypatch)
        result = _run("--snapshot")
        assert result.exit_code == 1, result.output
        assert (
            "Error: acme/demo: these were made by a build that read working files in place of pins, by "
            "chartbook.links.toml (acme/up), and no build since has made them again: out.csv, so no snapshot was made. "
            "Delete them, and "
        ) in " ".join(result.output.split())
        assert not [taken for taken in _snapshots(store) if taken.pipeline == "acme/demo"]
        assert (demo / "out.csv").read_text(encoding="utf-8") == "a,b\n777,777\n"

    @staticmethod
    def _two_tables(work: Path) -> Path:
        demo = _folder(work / "two", {
            "project": {"id": "acme/two"}, "scripts": {"build": "true"},
            "dataframes": {"a": {"path": "./a.csv", "docs": "d"}, "b": {"path": "./b.csv", "docs": "d"}},
        }, ignored="/a.csv\n/b.csv\n")
        return _committed(demo)

    @staticmethod
    def _an_hour_ago(*files: Path) -> None:
        """As a file left by a build before this second: what was written in the second a build begins in may be that build's."""
        import os
        import time

        for file in files:
            os.utime(file, (time.time() - 3600, time.time() - 3600))

    def test_only_what_the_linked_build_made_is_marked_and_making_it_again_clears_it(self, work, store):
        demo = self._two_tables(work)
        (demo / "a.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
        (demo / "b.csv").write_text("b\n1\n", encoding="utf-8", newline="\n")
        self._an_hour_ago(demo / "a.csv", demo / "b.csv")
        built.finished(built.began(demo, "acme/two"))

        building = built.began(demo, "acme/two", links=("acme/up",))
        (demo / "a.csv").write_text("a\n777\n", encoding="utf-8", newline="\n")  # the link fed this one alone
        note = built.finished(building)
        assert note["linked_outputs"] == {"a.csv": ["acme/up"]}
        with pytest.raises(built.NotHeld) as refusal:
            built.held(demo, note)
        assert (refusal.value.why, refusal.value.outputs, refusal.value.detail) == ("links", ("a.csv",), "acme/up")

        # A build with no link and nothing to do: a.csv is the linked build's still
        note = built.finished(built.began(demo, "acme/two"))
        assert "links" not in note and note["linked_outputs"] == {"a.csv": ["acme/up"]}
        with pytest.raises(built.NotHeld) as refusal:
            built.held(demo, note)
        assert (refusal.value.why, refusal.value.outputs) == ("linked", ("a.csv",))
        assert not built.would_hold(demo, "acme/two")

        # And one that makes it again
        building = built.began(demo, "acme/two")
        (demo / "a.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
        note = built.finished(building)
        assert "linked_outputs" not in note
        built.held(demo, note)

    def test_a_linked_build_that_did_not_end_marks_what_is_there(self, work, store):
        demo = self._two_tables(work)
        built.began(demo, "acme/two", links=("acme/up",))  # its script wrote a.csv and b.csv, and then failed
        (demo / "a.csv").write_text("a\n777\n", encoding="utf-8", newline="\n")
        (demo / "b.csv").write_text("b\n1\n", encoding="utf-8", newline="\n")
        self._an_hour_ago(demo / "a.csv", demo / "b.csv")
        building = built.began(demo, "acme/two")
        assert _note(demo)["linked_outputs"] == {"a.csv": ["acme/up"], "b.csv": ["acme/up"]}  # kept, should this one fail too
        (demo / "b.csv").write_text("b\n2\n", encoding="utf-8", newline="\n")  # it makes this one again
        note = built.finished(building)
        assert note["linked_outputs"] == {"a.csv": ["acme/up"]}
