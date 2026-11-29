"""Regression tests for the twentieth pre-release 0.6.0 audit: links, and the git cache's checkouts."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import built, links, snapshot
from chartbook.cli import main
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
        assert CliRunner().invoke(main, ["pin", "--update"]).exit_code == 0
        result = _snapshot()
        assert result.exit_code == 1, result.output
        assert "read working files in place of pins, by chartbook.links.toml (acme/up)" in result.output
        assert "`chartbook pin --update`" in result.output and "`chartbook run`" in result.output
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
        assert f"`chartbook link acme/up {shlex.quote(str(upstream))}`" in said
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
        assert f"`chartbook link acme/up {shlex.quote(str(upstream))} --project-dir {shlex.quote(str(demo))}`" in said

    def test_a_folder_with_no_manifest_is_said_to_hold_no_pipeline(self, work, monkeypatch):
        _upstream(work, None)
        demo = _consumer(work, {})
        (work / "empty").mkdir()
        monkeypatch.chdir(demo)
        result = _link("acme/up", str(work / "empty"))
        assert result.exit_code == 1
        assert "holds no pipeline: there is no chartbook.toml in it" in result.output and "None" not in result.output
        # And the pipeline that is to read it is one too
        result = _link("acme/up", str(work / "up"), "--project-dir", str(work / "empty"))
        assert result.exit_code == 1 and "holds no pipeline" in result.output and "--project-dir" in result.output
        assert not (work / "empty" / links.NAME).exists()

    def test_a_pipeline_this_one_does_not_depend_on_is_not_linked_nor_is_itself(self, work, monkeypatch):
        upstream = _upstream(work, None)
        demo = _consumer(work, {})
        other = _committed(_folder(work / "other", {**DEMO, "project": {"id": "acme/other"}}))
        monkeypatch.chdir(demo)
        result = _link("acme/other", str(other))
        assert result.exit_code == 1
        assert "acme/other is not a pipeline this one depends on" in result.output and "`chartbook add acme/other`" in result.output
        result = _link("acme/demo", str(demo))
        assert result.exit_code == 1 and "acme/demo is this pipeline itself" in result.output
        assert not (demo / links.NAME).exists()
        # One it depends on, under whatever key, is linked
        assert _link("acme/up", str(upstream)).exit_code == 0
