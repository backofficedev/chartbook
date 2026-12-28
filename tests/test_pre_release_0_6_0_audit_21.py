"""Regression tests for the catalog and site findings of the nineteenth pre-release 0.6.0 audit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import config, incremental
from chartbook.build_docs import generate_docs
from chartbook.cli import main
from tests.fixtures import create_pipeline_project


def _catalog_beside(folder: Path, store: Path) -> Path:
    """A catalog.toml in *folder* over an empty store, named as this user's catalog."""
    folder.mkdir(parents=True, exist_ok=True)
    store.mkdir(parents=True, exist_ok=True)
    path = folder / "catalog.toml"
    path.write_text(
        f'[project]\ntype = "catalog"\nname = "Team"\n\n[stores.team]\nurl = "{store.as_posix()}"\n',
        encoding="utf-8", newline="\n",
    )
    config.set_default_catalog_path(path)
    return path


class TestAudit21ABuildRemovesNoFileOfSomeoneElses:
    """A build replaces the site and empties its two working folders: only where they are ChartBook's own."""

    def test_catalog_build_refuses_a_hand_written_docs_folder(self, tmp_path):
        team = tmp_path / "team"
        _catalog_beside(team, tmp_path / "store")
        (team / "docs" / "img").mkdir(parents=True)
        (team / "docs" / "handbook.md").write_text("# Ours\n", encoding="utf-8", newline="\n")
        (team / "docs" / "img" / "logo.svg").write_text("<svg/>", encoding="utf-8", newline="\n")

        for arguments in (["catalog", "build"], ["catalog", "build", "-f"], ["catalog", "build", "--clean"]):
            result = CliRunner().invoke(main, arguments)
            assert result.exit_code == 1, result.output
            assert "holds files that ChartBook did not write (handbook.md, img)" in result.output
            assert "is not a ChartBook site" in result.output
            # The command has no option that names another folder: none is named
            assert "--docs-build-dir" not in result.output and "catalog.toml in a folder of its own" in result.output
        assert (team / "docs" / "handbook.md").read_text(encoding="utf-8") == "# Ours\n"
        assert (team / "docs" / "img" / "logo.svg").is_file()
        assert not (team / "_docs").exists() and not (team / "_docs_src").exists()

    def test_catalog_build_refuses_working_folders_that_hold_someone_elses_files(self, tmp_path):
        team = tmp_path / "team"
        _catalog_beside(team, tmp_path / "store")
        for folder, is_not in (("_docs_src", "the copy of the theme"), ("_docs", "is not a ChartBook build directory")):
            (team / folder / "drafts").mkdir(parents=True)
            (team / folder / "drafts" / "notes.md").write_text("mine\n", encoding="utf-8", newline="\n")
            result = CliRunner().invoke(main, ["catalog", "build"])
            assert result.exit_code == 1, result.output
            assert is_not in result.output and "--docs-build-dir" not in result.output and "--temp-docs-src-dir" not in result.output
            assert (team / folder / "drafts" / "notes.md").read_text(encoding="utf-8") == "mine\n"
            assert not (team / "docs").exists()

    def test_docs_build_refuses_each_folder_and_names_the_option_that_moves_it(self, tmp_path, monkeypatch):
        project = create_pipeline_project(tmp_path / "pipeline")
        monkeypatch.chdir(project)
        for folder, advice in (
            ("docs", "chartbook docs build SOME_OTHER_FOLDER"),
            ("_docs", "--docs-build-dir"),
            ("_docs_src", "--temp-docs-src-dir"),
        ):
            (project / folder).mkdir()
            (project / folder / "mine.txt").write_text("mine\n", encoding="utf-8", newline="\n")
            # With -f too: it replaces a site without asking, and never a folder that is not one
            for arguments in (["docs", "build"], ["docs", "build", "-f"], ["docs", "build", "-f", "--incremental"]):
                result = CliRunner().invoke(main, arguments)
                assert result.exit_code == 1, result.output
                assert f"{folder} holds files that ChartBook did not write (mine.txt)" in result.output.replace("\n", "")
                assert advice in result.output and "Nothing was changed" in result.output
                assert "Do you want to overwrite it" not in result.output
            assert (project / folder / "mine.txt").read_text(encoding="utf-8") == "mine\n"
            (project / folder / "mine.txt").unlink()
            (project / folder).rmdir()

    def test_generate_docs_refuses_before_it_reads_the_project(self, tmp_path, monkeypatch):
        project = create_pipeline_project(tmp_path / "pipeline")
        (project / "docs").mkdir()
        (project / "docs" / "thesis.tex").write_text("years of work", encoding="utf-8", newline="\n")
        from chartbook import build_docs

        monkeypatch.setattr(build_docs, "load_manifest", lambda *a, **k: (_ for _ in ()).throw(AssertionError("the project was read first")))
        for should_remove_existing in (True, False):
            with pytest.raises(ValueError, match="holds files that ChartBook did not write"):
                generate_docs(
                    output_dir=project / "docs", project_dir=project, _docs_dir=project / "_docs",
                    temp_docs_src_dir=project / "_docs_src", should_remove_existing=should_remove_existing,
                )
        assert (project / "docs" / "thesis.tex").read_text(encoding="utf-8") == "years of work"

    @pytest.mark.parametrize(
        "files",
        [
            # The file a build leaves from now on
            [incremental.OWN_FILE],
            # What a site of 0.5, or of 0.6.0 as it was, has: the index beside it
            ["index.json"],
            # And one whose build stopped before the index was written, with either site tool
            ["index.html", ".nojekyll", "cb/charts.html"],
        ],
    )
    def test_a_site_an_earlier_chartbook_built_is_known_as_chartbooks(self, tmp_path, files):
        site = tmp_path / "docs"
        for name in files:
            (site / name).parent.mkdir(parents=True, exist_ok=True)
            (site / name).write_text('{"schema": "chartbook/index/v1", "records": []}' if name == "index.json" else "", encoding="utf-8")
        (site / "a_page_of_a_snapshot_that_is_gone.html").write_text("old", encoding="utf-8")
        assert incremental.looks_like_site(site)
        incremental.refuse_files_not_chartbooks(site, tmp_path / "_docs", tmp_path / "_docs_src")

    @pytest.mark.parametrize(
        "files",
        [["index.html"], ["index.html", ".nojekyll"], ["index.json"], ["cb/notes.md", "index.html"], ["conf.py", "index.md"]],
    )
    def test_a_folder_of_someone_elses_is_no_site(self, tmp_path, files):
        site = tmp_path / "docs"
        for name in files:
            (site / name).parent.mkdir(parents=True, exist_ok=True)
            (site / name).write_text('{"records": []}' if name == "index.json" else "", encoding="utf-8")
        assert not incremental.looks_like_site(site)
        with pytest.raises(ValueError, match="is not a ChartBook site"):
            incremental.refuse_files_not_chartbooks(site, None, None)

    def test_what_a_system_leaves_in_a_folder_makes_it_nobodys(self, tmp_path):
        for name in (".DS_Store", "Thumbs.db", "desktop.ini"):
            (tmp_path / "docs").mkdir(exist_ok=True)
            (tmp_path / "docs" / name).write_text("", encoding="utf-8")
        incremental.refuse_files_not_chartbooks(tmp_path / "docs", tmp_path / "absent", None)

    def test_a_build_marks_its_folders_and_the_next_one_replaces_them(self, tmp_path, monkeypatch):
        project = create_pipeline_project(tmp_path / "pipeline")
        monkeypatch.chdir(project)
        first = CliRunner().invoke(main, ["docs", "build", "--keep-build-dirs"])
        assert first.exit_code == 0, first.output
        for folder in ("docs", "_docs", "_docs_src"):
            assert (project / folder / incremental.OWN_FILE).is_file(), folder
        # Nothing of the mark is a page or a file of the theme's
        assert not (project / "docs" / "_static" / incremental.OWN_FILE).exists()
        assert sorted(p.name for p in (project / "docs").rglob(incremental.OWN_FILE)) == [incremental.OWN_FILE]
        (project / "docs" / "a_page_that_is_gone.html").write_text("old", encoding="utf-8")
        with (project / "docs" / incremental.SITE_LIST).open("a", encoding="utf-8") as listed:
            listed.write("a_page_that_is_gone.html\n")  # as the build that wrote it did
        second = CliRunner().invoke(main, ["docs", "build", "-f"])
        assert second.exit_code == 0, second.output
        assert not (project / "docs" / "a_page_that_is_gone.html").exists()
        assert (project / "docs" / "index.html").is_file() and (project / "docs" / incremental.OWN_FILE).is_file()
        # The working folders are gone again, the mark with them
        assert not (project / "_docs").exists() and not (project / "_docs_src").exists()

    @pytest.mark.parametrize("arguments", [["docs", "build"], ["docs", "build", "--incremental"]])
    def test_a_build_stopped_while_it_filled_the_site_is_followed_by_one_that_knows_the_folder(self, tmp_path, monkeypatch, arguments):
        from chartbook import build_docs, utils

        project = create_pipeline_project(tmp_path / "pipeline")
        monkeypatch.chdir(project)
        real_copyfile = build_docs.shutil.copyfile
        copied = []

        def stops_after_a_few(source, destination, *a, **k):
            if (project / "docs") in Path(destination).parents:
                copied.append(destination)
                if len(copied) > 3:
                    raise KeyboardInterrupt
            return real_copyfile(source, destination, *a, **k)

        monkeypatch.setattr(build_docs.shutil, "copyfile", stops_after_a_few)
        monkeypatch.setattr(utils, "copy_file", stops_after_a_few)
        stopped = CliRunner().invoke(main, arguments)
        assert stopped.exit_code != 0 and (project / "docs").is_dir() and not (project / "docs" / "index.json").exists()
        monkeypatch.undo()
        monkeypatch.chdir(project)
        again = CliRunner().invoke(main, [*arguments, "-f"])
        assert again.exit_code == 0, again.output
        assert (project / "docs" / "index.html").is_file()

    def test_an_incremental_build_keeps_its_marks(self, tmp_path, monkeypatch):
        project = create_pipeline_project(tmp_path / "pipeline")
        monkeypatch.chdir(project)
        for _ in range(2):
            result = CliRunner().invoke(main, ["docs", "build", "-f", "--incremental"])
            assert result.exit_code == 0, result.output
            assert (project / "docs" / incremental.OWN_FILE).is_file() and (project / "_docs" / incremental.OWN_FILE).is_file()
        assert "0 source file(s) changed" in result.output

    def test_the_help_says_what_force_does(self):
        for arguments in (["docs", "build", "--help"], ["catalog", "build", "--help"]):
            shown = " ".join(CliRunner().invoke(main, arguments, terminal_width=200).output.split())
            assert "by deleting it first" not in shown and "without prompting" not in shown
        shown = " ".join(CliRunner().invoke(main, ["docs", "build", "--help"], terminal_width=200).output.split())
        assert "anything but a ChartBook site is refused" in shown


def _solo(tmp_path: Path) -> Path:
    """A pipeline with a bare ID that is its folder's name, as one with no remote and no `id` has, and a dodo.py of its own."""
    project = create_pipeline_project(tmp_path / "solo", pipeline_id="solo")
    (project / "dodo.py").write_text("# my real dodo\n", encoding="utf-8", newline="\n")
    return project


class TestAudit21PublishNeverStagesOverTheProject:
    def test_a_publish_dir_that_names_the_project_itself_is_refused(self, tmp_path, monkeypatch):
        project = _solo(tmp_path)
        manifest = (project / "chartbook.toml").read_bytes()
        monkeypatch.chdir(project)
        # FOLDER/<pipeline id> is the project's own folder, written three ways
        for folder in ("..", str(tmp_path), "../solo/.."):
            result = CliRunner().invoke(main, ["publish", "--publish-dir", folder])
            assert result.exit_code == 1, result.output
            said = " ".join(result.output.split())
            assert "is the project's own folder" in said and "Nothing was changed" in said
            assert "stages into FOLDER/<pipeline id>" in said
        assert (project / "dodo.py").read_text(encoding="utf-8") == "# my real dodo\n"
        assert (project / "chartbook.toml").read_bytes() == manifest

    def test_a_publish_dir_that_holds_the_project_is_refused(self, tmp_path):
        from chartbook.publish import publish_pipeline

        project = create_pipeline_project(tmp_path / "work" / "solo", pipeline_id="solo")
        with pytest.raises(ValueError, match="holds the project's folder"):
            publish_pipeline(publish_dir=tmp_path / "work", base_dir=project)
        assert not (tmp_path / "work" / "dodo.py").exists() and not (tmp_path / "work" / "chartbook.toml").exists()

    def test_a_folder_of_the_project_that_no_publish_staged_into_is_refused(self, tmp_path, monkeypatch):
        project = create_pipeline_project(tmp_path / "pipeline", pipeline_id="src")
        (project / "src" / "dodo.py").write_text("# tasks of my own\n", encoding="utf-8", newline="\n")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["publish", "--publish-dir", "."])  # ./src, the project's code
        assert result.exit_code == 1, result.output
        assert "is a folder of the project that no publish staged into (dodo.py, dummy.py)" in " ".join(result.output.split())
        assert (project / "src" / "dodo.py").read_text(encoding="utf-8") == "# tasks of my own\n"
        assert not (project / "src" / "chartbook.toml").exists()

    def test_the_default_and_a_new_folder_in_the_project_are_staged_into_again_and_again(self, tmp_path, monkeypatch):
        project = _solo(tmp_path)
        monkeypatch.chdir(project)
        for arguments in (["publish"], ["publish"], ["publish", "--publish-dir", "staged"], ["publish", "--publish-dir", "staged"]):
            result = CliRunner().invoke(main, arguments)
            assert result.exit_code == 0, result.output
        for staged in (project / "_output" / "to_be_published", project / "staged" / "solo"):
            assert (staged / "dodo.py").read_text(encoding="utf-8").startswith("## Contents censored.")
            assert (staged / "chartbook.toml").is_file() and (staged / "README.md").is_file()
        assert (project / "dodo.py").read_text(encoding="utf-8") == "# my real dodo\n"

    def test_a_folder_outside_the_project_is_staged_into_whatever_it_holds(self, tmp_path):
        from chartbook.publish import publish_pipeline

        project = _solo(tmp_path)
        public = tmp_path / "public"
        public.mkdir()
        (public / "LICENSE").write_text("MIT\n", encoding="utf-8", newline="\n")
        publish_pipeline(publish_dir=public, base_dir=project)
        assert (public / "LICENSE").is_file() and (public / "chartbook.toml").is_file()


def _a_newest_snapshot_with_no_index(tmp_path, monkeypatch, keep=lambda name: True):
    """A pipeline with a snapshot, and a newer one with no index whose own record lists the assets *keep* takes; the catalog over them."""
    import dataclasses

    from chartbook import snapshot
    from chartbook.store import FolderStore
    from tests.test_several_stores import configure, pipeline

    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    first = snapshot.make(folder, store, made_at="2026-01-01T00:00:00Z").snapshot
    later = dataclasses.replace(
        first, made_at="2026-01-02T00:00:00Z", index=None, path=None,
        assets={name: record for name, record in first.assets.items() if keep(name)},
    )
    snapshot._write(later, store)
    return configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}}), first, later


class TestAudit21ANewestSnapshotWithNoIndexHoldsWhatItHolds:
    """`chartbook snapshot` makes a snapshot without an index where a site's build would refuse the manifest."""

    def test_the_index_says_which_snapshot_has_no_index_and_never_that_its_assets_are_gone(self, tmp_path, monkeypatch):
        from chartbook import index, snapshot
        from chartbook.manifest import load_manifest

        path, first, later = _a_newest_snapshot_with_no_index(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        own = next(r for r in built["records"] if r["kind"] == "Pipeline")
        assert own["snapshots"][0]["no_index"] == snapshot.INDEX_NOT_RECORDED and "no_index" not in own["snapshots"][1]
        # Its assets, from the snapshot's own record
        assert {"acme/upstream:dataframe_0", "acme/upstream:chart/chart_0_0"} <= set(own["assets"])
        for kind in ("Dataframe", "Chart"):
            record = next(r for r in built["records"] if r["kind"] == kind)
            assert record["current"] is True
            newest, before = record["snapshots"]
            assert newest["present"] is True and newest["no_index"] == snapshot.INDEX_NOT_RECORDED
            assert newest["content_hash"] == before["content_hash"] and "changed" not in newest
            assert record["shown_from"] == {"commit": first.commit, "made_at": first.made_at}

    @pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
    def test_the_pages_say_the_index_is_missing(self, tmp_path, monkeypatch, writer):
        import html

        from chartbook import index
        from chartbook.manifest import load_manifest
        from chartbook.writers.mkdocs import MkDocsWriter
        from chartbook.writers.sphinx import SphinxWriter

        path, first, later = _a_newest_snapshot_with_no_index(tmp_path, monkeypatch)
        built = index.build_index(load_manifest(path.parent))
        made = (MkDocsWriter if writer == "mkdocs" else SphinxWriter)(built, theme="catalog")
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        page = html.unescape(made.page(record))
        assert "is not in its pipeline’s newest snapshot" not in page and "not in the snapshot" not in page
        assert "holds this dataframe, and that snapshot’s index was not recorded when the snapshot was made" in page
        assert "The page shows it as the newest snapshot whose index describes it records it" in page
        history = [line for line in page.split("## History", 1)[1].splitlines() if line.startswith("- ")]
        assert len(history) == 2 and "its snapshot’s index was not recorded when the snapshot was made" in history[0]
        assert "the first snapshot with it" in history[1]
        own = next(r for r in built["records"] if r["kind"] == "Pipeline")
        pipeline_page = html.unescape(made.pipeline_page(own["id"]))
        assert "That snapshot’s index was not recorded when the snapshot was made" in pipeline_page
        assert "What its newest snapshot holds" in pipeline_page and "acme/upstream:dataframe_0" in pipeline_page
        # And the lists of the catalog have it: it is in the newest snapshot
        assert "acme--upstream/dataframe_0" in made.catalog_page("cb/dataframes.md")
        assert "its index was not recorded when the snapshot was made" in html.unescape(made.catalog_page("cb/versions.md"))

    def test_an_asset_the_newest_snapshots_own_record_does_not_list_is_gone(self, tmp_path, monkeypatch):
        import html

        from chartbook import index
        from chartbook.manifest import load_manifest
        from chartbook.writers.sphinx import SphinxWriter

        path, first, later = _a_newest_snapshot_with_no_index(tmp_path, monkeypatch, keep=lambda name: not name.startswith("chart/"))
        built = index.build_index(load_manifest(path.parent))
        chart = next(r for r in built["records"] if r["kind"] == "Chart")
        assert chart["current"] is False and chart["snapshots"][0]["present"] is False and "no_index" not in chart["snapshots"][0]
        page = html.unescape(SphinxWriter(built, theme="catalog").page(chart))
        assert "**This chart is not in its pipeline’s newest snapshot.**" in page and "not in the snapshot" in page
        assert next(r for r in built["records"] if r["kind"] == "Dataframe")["current"] is True

    def test_an_index_that_cannot_be_read_is_said_to_be_that(self, tmp_path, monkeypatch):
        import os
        import stat

        from chartbook import index, snapshot
        from chartbook.manifest import load_manifest
        from chartbook.store import FolderStore
        from tests.test_model_versions import _git
        from tests.test_several_stores import configure, pipeline

        folder = pipeline(tmp_path)
        store = FolderStore(tmp_path / "store")
        snapshot.make(folder, store, made_at="2026-01-01T00:00:00Z")
        # A commit that changes the README, so that the second index is a file of its own in the store
        (folder / "README.md").write_text("# Upstream\n\nSaid differently.\n", encoding="utf-8", newline="\n")
        _git(folder, "commit", "--quiet", "-am", "Another README")
        second = snapshot.make(folder, store, made_at="2026-01-02T00:00:00Z", complete=True).snapshot
        assert snapshot.stored_index(second, store)[1] == ""
        # As in a synced folder that has delivered the record and not yet the whole index
        held = store.files(second.index["content_hash"], second.pipeline, name="index.json", snapshot=(second.commit, second.made_at)).one.location
        os.chmod(held, stat.S_IWRITE | stat.S_IREAD)
        held.write_text(held.read_text(encoding="utf-8")[:200], encoding="utf-8")
        assert snapshot.stored_index(second, store) == ([], snapshot.INDEX_NOT_READ)
        path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
        built = index.build_index(load_manifest(path.parent))
        record = next(r for r in built["records"] if r["kind"] == "Dataframe")
        assert record["current"] is True and record["snapshots"][0]["no_index"] == snapshot.INDEX_NOT_READ

    def test_ls_lists_its_assets_and_says_so(self, tmp_path, monkeypatch):
        _a_newest_snapshot_with_no_index(tmp_path, monkeypatch)
        result = CliRunner().invoke(main, ["ls"])
        assert result.exit_code == 0, result.output
        assert "[dataframe] acme/upstream:dataframe/dataframe_0" in result.output and "[chart] acme/upstream:chart/chart_0_0" in result.output
        note = " ".join(result.output.split())
        assert "Note: the index of the newest snapshot of acme/upstream" in note
        assert "was not recorded when the snapshot was made, so its assets are listed by ID" in note
        try:
            apart = CliRunner(mix_stderr=False)
        except TypeError:  # click 8.2 and later keep stderr apart always
            apart = CliRunner()
        listed = apart.invoke(main, ["ls", "--json"])
        assert listed.exit_code == 0, listed.output
        assert {"acme/upstream:dataframe/dataframe_0", "acme/upstream:chart/chart_0_0"} <= {r["id"] for r in json.loads(listed.stdout)}
        assert "Note: the index of the newest snapshot" in listed.stderr


class TestAudit21PublishStagesNoPathOfThePublishersMachine:
    def test_the_staged_manifest_has_no_site_address_on_this_disk(self, tmp_path):
        import tomli

        from chartbook.manifest import load_manifest
        from chartbook.publish import publish_pipeline

        project = create_pipeline_project(tmp_path / "pipeline")
        # What the loader fills in where the manifest gives no site: the folder's own docs/, as a file address
        assert load_manifest(project)["project"]["site_url"].startswith("file:")
        publish_pipeline(publish_dir=tmp_path / "out", base_dir=project)
        staged = (tmp_path / "out" / "chartbook.toml").read_text(encoding="utf-8")
        assert "file:" not in staged and tmp_path.name not in staged
        assert tomli.loads(staged)["project"]["site_url"] == ""

    def test_a_site_address_the_manifest_gives_is_staged(self, tmp_path):
        import tomli
        import tomli_w

        from chartbook.publish import publish_pipeline

        project = create_pipeline_project(tmp_path / "pipeline")
        manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
        manifest["project"]["site_url"] = "https://acme.example/rates"
        (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        publish_pipeline(publish_dir=tmp_path / "out", base_dir=project)
        assert tomli.loads((tmp_path / "out" / "chartbook.toml").read_text(encoding="utf-8"))["project"]["site_url"] == "https://acme.example/rates"


class TestAudit21ANoteIsNotNamedAsOneOfTheSitesOwnPages:
    """A note's page is cb/<its name>.md, and so is the site's own list of charts: the note was silently left out."""

    @pytest.mark.parametrize("name", ["charts", "Charts"])
    def test_the_manifest_refuses_it_and_names_what_is_taken(self, tmp_path, name):
        import tomli
        import tomli_w

        from chartbook.manifest import load_manifest

        project = create_pipeline_project(tmp_path / "pipeline")
        (project / "docs_src" / "about.md").write_text("# About our charts\n", encoding="utf-8", newline="\n")
        manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
        manifest["notes"] = {name: {"path": "docs_src/about.md"}}
        (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        with pytest.raises(ValueError) as refused:
            load_manifest(project)
        said = str(refused.value)
        assert f"[notes.{name}]" in said and "cb/charts.md is a page the site writes itself" in said
        assert "[notes.about_charts]" in said and "The names taken are: charts, tables." in said
        result = CliRunner().invoke(main, ["docs", "build", "--project-dir", str(project)])
        assert result.exit_code != 0 and "cb/charts.md is a page the site writes itself" in " ".join(result.output.split())

    @pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
    def test_the_names_taken_are_the_pages_either_writer_writes_under_cb(self, tmp_path, monkeypatch, writer):
        import tomli
        import tomli_w

        from chartbook.writers import PIPELINE_SITE_PAGES, mkdocs, note_names_taken

        if writer == "mkdocs" and not mkdocs.is_installed():
            pytest.skip("MkDocs is not installed")
        project = create_pipeline_project(tmp_path / "pipeline", include_notes=True)
        manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
        from tests.fixtures import use_site

        use_site(writer=writer)
        # Notes of the names a catalog's pages have, which a pipeline's site does not: each is in the site
        for name in ("models", "dataframes", "versions"):
            (project / "docs_src" / f"{name}.md").write_text(f"# A note\n\nNOTE-ABOUT-{name.upper()}\n", encoding="utf-8", newline="\n")
            manifest["notes"][name] = {"path": f"docs_src/{name}.md"}
        (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "--keep-build-dirs"])
        assert result.exit_code == 0, result.output
        pages = project / "_docs" / ("pages" if writer == "mkdocs" else "") / "cb"
        written = {page.name for page in pages.glob("*.md")}
        notes = {f"{name}.md" for name in manifest["notes"]}
        assert notes <= written
        # What is directly under cb/ and is no note is the site's own, and is what a note cannot be named
        assert {f"cb/{name}" for name in written - notes} == set(PIPELINE_SITE_PAGES)
        assert note_names_taken() == ("charts", "tables")
        for name in ("models", "dataframes", "versions"):
            assert f"NOTE-ABOUT-{name.upper()}" in (project / "docs" / "cb" / f"{name}.html").read_text(encoding="utf-8")


class TestAudit21TheSitesNameMaintainerAndCopyright:
    """They are written into the site's configuration, so the build checks them: letters of any script are letters."""

    @pytest.mark.parametrize(
        "title, author, copyright",
        [
            ("Rates", "Jiří Novák", "2026"),
            ("Rates", "Łukasz Kowalski", "2026"),
            ("Ставки и 金利", "José Müller", "2026"),
            ("Rates", "Jeremy", "© 2026 Acme"),
            ("Jose\u0301 rates", "O'Brien & Sons", "٢٠٢٦"),  # an accent written apart, and digits of another script
        ],
    )
    def test_letters_of_any_script_and_the_copyright_sign_are_taken(self, title, author, copyright):
        from chartbook.conf_validation import SiteConfig

        made = SiteConfig(title=title, author=author, copyright=copyright, sphinx_theme="sphinx_book_theme")
        assert (made.title, made.author, made.copyright) == (title, author, copyright)

    @pytest.mark.parametrize(
        "value, first",
        [
            ('Rates "x"', '"'), ("Rates; import os", ";"), ("Rates (daily)", "("), ("Rates [x]", "["), ("{{ 7*7 }}", "{"),
            ("a\\b", "\\"), ("<b>Rates</b>", "<"), ("Rates `x`", "`"), ("Rates\u202e", "\u202e"), ("Rates\x00", "\x00"),
            ("Rates\u200b", "\u200b"), ("Rates ＂x＂", "＂"), ("Rates 50%", "%"), ("Jiří (Novák)", "("),
        ],
    )
    def test_what_ends_a_string_or_begins_markup_is_still_refused_and_named(self, value, first):
        from chartbook.conf_validation import SiteConfig
        from chartbook.errors import ValidationError

        for field in ("title", "author", "copyright"):
            given = {"title": "Rates", "author": "A", "copyright": "2026", field: value}
            with pytest.raises(ValidationError, match="invalid characters") as refused:
                SiteConfig(sphinx_theme="sphinx_book_theme", **given)
            hint = refused.value.hint
            assert f"The first character that is not is {first!r}" in hint
            # Its examples of accented letters have their accents
            assert "é, ñ, ü" in hint and "e, n, u" not in hint and "©" in hint

    def test_a_site_of_such_names_is_built(self, tmp_path, monkeypatch):
        import tomli
        import tomli_w

        project = create_pipeline_project(tmp_path / "pipeline", pipeline_name="Łódź 金利 rates")
        manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
        manifest["project"].update(maintainer="Jiří Novák", copyright="© 2026 Jiří Novák")
        (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build"])
        assert result.exit_code == 0, result.output
        page = (project / "docs" / "index.html").read_text(encoding="utf-8")
        assert "Łódź 金利 rates" in page and "Jiří Novák" in page

    def test_catalog_init_checks_its_title_with_the_builds_rule(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "sphinx")
        refused = CliRunner().invoke(main, ["catalog", "init", "--title", "Rates (team)"])
        assert refused.exit_code == 2, refused.output
        said = " ".join(refused.output.split())
        assert "'--title'" in said and "Field contains invalid characters: 'Rates (team)'" in said and "is '('" in said
        assert not config.get_global_catalog_path().exists()
        made = CliRunner().invoke(main, ["catalog", "init", "--title", "Zürich & Łódź: rates"])
        assert made.exit_code == 0, made.output
        assert 'name = "Zürich & Łódź: rates"' in config.get_global_catalog_path().read_text(encoding="utf-8")

    def test_a_catalogs_name_is_refused_before_any_versions_site_is_built_and_its_file_is_named(self, tmp_path, monkeypatch):
        from chartbook import versions

        team = tmp_path / "team"
        path = _catalog_beside(team, tmp_path / "store")
        path.write_text(path.read_text(encoding="utf-8").replace('name = "Team"', 'name = "Rates (team)"'), encoding="utf-8", newline="\n")
        monkeypatch.setattr(versions, "render_listed", lambda *a, **k: (_ for _ in ()).throw(AssertionError("the versions were built first")))
        monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "sphinx")
        result = CliRunner().invoke(main, ["catalog", "build"])
        assert result.exit_code == 1, result.output
        said = " ".join(result.output.split())
        assert "Field contains invalid characters" in said and "Field: project.name" in said
        assert f"File: {path}" in said and "chartbook.toml" not in said


class TestAudit21WhyAVersionsSiteCouldNotBeBuilt:
    OUTPUT = (
        "Warning: something earlier\n"
        "Error: Field contains invalid characters\n"
        "  File: {file}\n"
        "  Field: project.name\n"
        "  Value: 'Evil <b>name</b>'\n"
        "\n"
        "Hint: Letters of any script are allowed. Remove quotes, semicolons, parentheses, or other special characters.\n"
    )

    def test_it_is_the_error_with_its_field_and_file_and_not_the_hint(self, tmp_path):
        from chartbook import versions

        said = versions._what_the_build_said(self.OUTPUT.format(file=tmp_path / "chartbook.toml"), tmp_path)
        assert said == "Field contains invalid characters: field project.name, value 'Evil <b>name</b>', in its chartbook.toml"
        assert "Hint" not in said and str(tmp_path) not in said

    def test_a_missing_file_is_named(self, tmp_path):
        from chartbook import versions

        output = (
            "Error: Missing source files referenced in chartbook.toml\n\n"
            "The following files were not found:\n"
            f"  - Readme: {tmp_path / 'README.md'}\n"
            "    Referenced by: readmes.. in pipeline news\n"
            f"  - Chart: {tmp_path / '_output' / 'c.html'}\n"
            "    Referenced by: charts.c in pipeline news\n"
        )
        said = versions._what_the_build_said(output, tmp_path)
        assert said == "Missing source files referenced in chartbook.toml: its README.md is not there (and 1 more)"

    def test_an_error_of_one_line_and_no_error_at_all(self, tmp_path):
        from chartbook import versions

        assert versions._what_the_build_said("Error: dataframe 'extra' must have either docs_path or docs.\n", tmp_path) == (
            "dataframe 'extra' must have either docs_path or docs"
        )
        assert versions._what_the_build_said("Traceback\n  somewhere\nKeyError: 'x'\n", tmp_path) == "KeyError: 'x'"
        assert versions._what_the_build_said("", tmp_path) == "the build failed"

    def test_the_page_says_it_once(self, tmp_path):
        from types import SimpleNamespace

        from chartbook import versions

        taken = SimpleNamespace(pipeline="acme/evil", commit="d441acb" + "0" * 33, made_at="2026-11-29T03:45:48.000000Z")
        versions._placeholder(tmp_path / "site", taken, "its site could not be built: Field contains invalid characters: field project.name")
        page = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
        assert page.count("its site could not be built") == 1
        assert "and its site could not be built: Field contains invalid characters: field project.name." in page
        # Another reason is said after the page's own words, as before
        versions._placeholder(tmp_path / "other", taken, "it is not all in the store yet: one object")
        assert "its site could not be built: it is not all in the store yet: one object." in (tmp_path / "other" / "index.html").read_text(encoding="utf-8")


def _two_repositories_with_no_remote(tmp_path, monkeypatch):
    """A pipeline with no remote, snapshotted; its first commit amended; snapshotted again. The catalog over the store.

    :returns: The catalog's file, the folder, and the two snapshots, the earlier first.
    """
    from chartbook import snapshot
    from chartbook.store import FolderStore
    from tests.test_model_versions import _git
    from tests.test_several_stores import configure, pipeline

    folder = pipeline(tmp_path)
    store = FolderStore(tmp_path / "store")
    before = snapshot.make(folder, store, made_at="2026-01-01T00:00:00Z").snapshot
    _git(folder, "commit", "--quiet", "--amend", "-m", "The first commit, said better")
    after = snapshot.make(folder, store, made_at="2026-01-02T00:00:00Z").snapshot
    assert before.first_commit != after.first_commit and not before.repository and not after.repository
    return configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}}), folder, before, after


class TestAudit21TwoRepositoriesWithNoRemoteUnderOneId:
    """An amended first commit makes a pipeline with no remote another repository: the way out is its first commit."""

    def test_the_catalog_stops_and_prints_the_line_that_says_which(self, tmp_path, monkeypatch):
        path, folder, before, after = _two_repositories_with_no_remote(tmp_path, monkeypatch)
        result = CliRunner().invoke(main, ["ls"])
        assert result.exit_code == 1, result.output
        assert "Several repositories claim 'acme/upstream'; say which one the catalog shows, in catalog.toml." in result.output
        assert '[pipelines."acme/upstream"]' in result.output
        for taken in (before, after):
            assert f'first_commit = "{taken.first_commit}"    # a repository with no remote: 1 snapshot of {taken.commit[:7]}' in result.output
        assert 'repository = "URL"' not in result.output and "chartbook catalog disable acme/upstream" in result.output

    def test_the_line_is_accepted_and_the_catalog_shows_that_repository(self, tmp_path, monkeypatch):
        from chartbook import index, versions
        from chartbook.manifest import load_manifest

        path, folder, before, after = _two_repositories_with_no_remote(tmp_path, monkeypatch)
        text = path.read_text(encoding="utf-8")
        for chosen, other in ((after, before), (before, after)):
            path.write_text(text + f'\n[pipelines."acme/upstream"]\nfirst_commit = "{chosen.first_commit}"\n', encoding="utf-8", newline="\n")
            listed = CliRunner().invoke(main, ["ls"])
            assert listed.exit_code == 0, listed.output
            assert "[dataframe] acme/upstream:dataframe/dataframe_0" in listed.output
            built = index.build_index(load_manifest(path.parent))
            own = next(r for r in built["records"] if r["kind"] == "Pipeline")
            assert [entry["commit"] for entry in own["snapshots"]] == [chosen.commit]
            assert versions.behind(path).unknown == ""

    def test_the_catalogs_table_refuses_what_is_no_first_commit(self, tmp_path, monkeypatch):
        from chartbook.manifest import load_manifest

        path, folder, before, after = _two_repositories_with_no_remote(tmp_path, monkeypatch)
        text = path.read_text(encoding="utf-8")
        for lines, said in (
            (f'first_commit = "{after.first_commit[:7]}"', "first_commit must be a commit in full"),
            (f'first_commit = "{after.first_commit}"\nrepository = "https://example.org/acme/upstream"', "both repository and first_commit"),
            ('repository = "URL"', 'named by its first commit: first_commit = "<the commit, in full>"'),
        ):
            path.write_text(text + f'\n[pipelines."acme/upstream"]\n{lines}\n', encoding="utf-8", newline="\n")
            with pytest.raises(ValueError, match=said):
                load_manifest(path.parent)

    def test_a_dependency_is_pinned_from_the_repository_its_first_commit_names(self, tmp_path, monkeypatch):
        import tomli_w

        from chartbook import lock

        path, folder, before, after = _two_repositories_with_no_remote(tmp_path, monkeypatch)
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
        reader = create_pipeline_project(tmp_path / "reader", pipeline_id="acme/reader")

        def declare(entry: dict) -> None:
            import tomli

            manifest = tomli.loads((reader / "chartbook.toml").read_text(encoding="utf-8"))
            manifest["dependencies"] = {"acme/upstream": entry}
            (reader / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")

        declare({})
        (event,) = [e for e in lock.pin(reader).events if e.status == "no_snapshot"]
        assert "2 repositories claim the ID acme/upstream" in event.detail
        for taken in (before, after):
            assert f'first_commit = "{taken.first_commit}" (a repository with no remote: 1 snapshot of {taken.commit[:7]}' in event.detail
        assert 'repository = "..."' not in event.detail
        # The line as printed, for each in turn: the second moves the pin, since the manifest says which
        for chosen in (before, after):
            declare({"first_commit": chosen.first_commit})
            report = lock.update(reader)
            assert not [e for e in report.events if e.status == "no_snapshot"], [e.detail for e in report.events]
            (entry,) = lock.read_lock(reader / lock.LOCK_FILE).dependencies
            assert entry["location"]["commit"] == chosen.commit and entry["location"]["first_commit"] == chosen.first_commit

    @pytest.mark.parametrize(
        "entry, said",
        [
            ({"first_commit": "8eab94c"}, "is not a commit in full"),
            ({"first_commit": "8eab94c3ff00d92a2fe288f1dcd95eb371dfab2d", "repository": "https://example.org/a/b"}, "both 'repository' and 'first_commit'"),
            ({"first_commit": "8eab94c3ff00d92a2fe288f1dcd95eb371dfab2d", "path": "../rates"}, "has 'first_commit' beside a 'path'"),
        ],
    )
    def test_a_dependencys_first_commit_is_checked(self, tmp_path, entry, said):
        from chartbook.manifest import validate_dependencies

        with pytest.raises(ValueError, match=said):
            validate_dependencies({"acme/rates": entry}, tmp_path)

    def test_the_snapshot_that_begins_it_says_so_with_the_line_to_write(self, tmp_path, monkeypatch):
        from tests.test_model_versions import _git
        from tests.test_several_stores import pipeline

        folder = pipeline(tmp_path)
        monkeypatch.chdir(folder)
        first = CliRunner().invoke(main, ["snapshot", "--as-is", "--no-gc-reminder"])
        assert first.exit_code == 0, first.output
        assert "repositories now" not in first.output
        _git(folder, "commit", "--quiet", "--amend", "-m", "The first commit, said better")
        amended = _git(folder, "rev-parse", "HEAD")
        second = CliRunner().invoke(main, ["snapshot", "--as-is", "--no-gc-reminder"])
        assert second.exit_code == 0, second.output
        said = " ".join(second.output.split())
        assert "Note: the store holds snapshots of acme/upstream from 2 repositories now: this one, and a repository with no remote: 1 snapshot of" in said
        assert "`chartbook ls` and `chartbook catalog build` stop on this ID" in said
        assert f'[pipelines."acme/upstream"] first_commit = "{amended}"' in said
        # Written as printed, the catalog says which: the listing works, and the next snapshot says nothing of it
        catalog = config.get_default_catalog_path() or config.get_global_catalog_path()
        catalog.write_text(
            catalog.read_text(encoding="utf-8") + f'\n[pipelines."acme/upstream"]\nfirst_commit = "{amended}"\n', encoding="utf-8", newline="\n"
        )
        assert CliRunner().invoke(main, ["ls"]).exit_code == 0
        _git(folder, "commit", "--quiet", "--allow-empty", "-m", "Another commit")
        third = CliRunner().invoke(main, ["snapshot", "--as-is", "--no-gc-reminder"])
        assert third.exit_code == 0 and "repositories now" not in third.output, third.output


    def test_the_other_remedy_works_when_it_is_followed(self, tmp_path, monkeypatch):
        """An ID of its own is for the next snapshot: this one keeps the old, and the catalog stopped on it still."""
        import re

        from tests.test_model_versions import _git
        from tests.test_several_stores import pipeline

        for name in ("first", "second"):
            folder = pipeline(tmp_path / name)
            _git(folder, "commit", "--quiet", "--amend", "-m", name)  # two commits, also within one second
            monkeypatch.chdir(folder)
            made = CliRunner().invoke(main, ["snapshot", "--as-is", "--no-gc-reminder"])
            assert made.exit_code == 0, made.output
        lines = made.output.partition("If it is another pipeline")[2]
        printed = re.search(r"^ +(\[pipelines\..*\])\n +(first_commit = .*)$", lines, re.M)
        catalog = config.get_default_catalog_path() or config.get_global_catalog_path()
        catalog.write_text(catalog.read_text(encoding="utf-8") + f"\n{printed[1]}\n{printed[2]}\n", encoding="utf-8", newline="\n")
        listed = CliRunner().invoke(main, ["ls"])
        assert listed.exit_code == 0 and "acme/upstream" in listed.output, listed.output


class TestAudit21TwoPipelinesWhoseIdsDifferOnlyInCase:
    def test_pruning_compares_names_as_a_disk_that_ignores_case_does(self, tmp_path):
        from chartbook import versions

        # As on macOS and Windows: one folder, under the name made first, holds the versions of both
        root = tmp_path / "versions"
        for name in ("a409829-20261129T035127Z", "8b569d8-20261129T035127Z", "0000000-20200101T000000Z"):
            (root / "Acme--Rates" / name).mkdir(parents=True)
            (root / "Acme--Rates" / name / "index.html").write_text("", encoding="utf-8")
        (root / "gone--pipeline" / "1111111-20200101T000000Z").mkdir(parents=True)
        versions._prune(root, {"Acme--Rates": {"a409829-20261129T035127Z"}, "acme--rates": {"8b569d8-20261129T035127Z"}})
        assert sorted(p.name for p in (root / "Acme--Rates").iterdir()) == ["8b569d8-20261129T035127Z", "a409829-20261129T035127Z"]
        assert not (root / "gone--pipeline").exists()

    def test_a_catalogs_build_says_that_the_two_share_their_pages(self, tmp_path, monkeypatch, capsys):
        from chartbook import build_docs

        monkeypatch.setattr("chartbook.versions.render_listed", lambda *a, **k: {})
        built = {"records": [{"kind": "Pipeline", "id": "acme/rates"}, {"kind": "Pipeline", "id": "Acme/Rates"}, {"kind": "Pipeline", "id": "acme/other"}]}
        build_docs._render_versions({"project": {"type": "catalog"}}, built)
        said = " ".join(capsys.readouterr().err.split())
        assert "warning: Acme/Rates and acme/rates differ only in letter case." in said and "acme/other" not in said
        assert "chartbook catalog disable Acme/Rates" in said


class TestAudit21SmallThingsOnAPage:
    def test_a_table_of_no_columns_has_a_glimpse(self, tmp_path):
        import polars as pl

        from chartbook.utils import get_dataframe_glimpse, glimpse_text

        assert glimpse_text(pl.DataFrame()) == "Rows: 0\nColumns: 0\n"
        pl.DataFrame().write_parquet(tmp_path / "nocols.parquet")
        said = get_dataframe_glimpse(tmp_path / "nocols.parquet")
        assert said.startswith("Rows: 0\nColumns: 0") and "Error reading file" not in said and "max()" not in said

    @pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
    def test_a_pipe_in_a_tag_a_source_or_a_provider_does_not_end_its_cell(self, tmp_path, writer):
        import tomli
        import tomli_w

        from chartbook import index
        from chartbook.manifest import load_manifest
        from chartbook.writers import writer_class

        project = create_pipeline_project(tmp_path / "pipeline")
        manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
        manifest["project"]["contributors"] = ["A | B"]
        manifest["dataframes"]["dataframe_0"].update(sources=["CRSP | WRDS"], providers=["P|Q"], tags=["a|b"])
        manifest["charts"]["chart_0_0"]["tags"] = ["x|y"]
        (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        built = index.build_index(load_manifest(project))
        made = writer_class(writer)(built, theme="pipeline")
        page = made.page(next(r for r in built["records"] if r["kind"] == "Dataframe"))
        rows = {line.split("|")[1].strip(): line for line in page.splitlines() if line.startswith("| ")}
        assert "CRSP \\| WRDS" in rows["Sources"] and "P\\|Q" in rows["Providers"] and "\\|" in rows["Tags"]
        assert "A \\| B" in rows["Contributors"]
        chart = made.page(next(r for r in built["records"] if r["kind"] == "Chart"))
        assert any(line.startswith("| Tags") and "\\|" in line for line in chart.splitlines())
        # The chart listing's front matter is no table: its tags are as written
        assert "\\|" not in chart.split("---")[1]

    def test_the_cell_filter_leaves_a_pipe_written_that_way_already(self):
        from chartbook.writers.sphinx import _in_a_table_cell

        assert _in_a_table_cell("CRSP | WRDS") == "CRSP \\| WRDS" and _in_a_table_cell("a\\|b") == "a\\|b" and _in_a_table_cell("plain") == "plain"

    def test_a_mkdocs_build_with_a_notebook_leaves_no_cache_in_the_project(self, tmp_path, monkeypatch):
        import tomli
        import tomli_w

        from chartbook.writers import mkdocs

        if not mkdocs.is_installed():
            pytest.skip("MkDocs is not installed")
        project = create_pipeline_project(tmp_path / "pipeline")
        notebook = {
            "cells": [{"cell_type": "markdown", "metadata": {}, "source": ["# A notebook\n"]}],
            "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
            "nbformat": 4, "nbformat_minor": 5,
        }
        (project / "_output" / "nb.ipynb").write_text(json.dumps(notebook), encoding="utf-8", newline="\n")
        manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
        from tests.fixtures import use_site

        use_site(writer="mkdocs")
        manifest["notebooks"] = {"nb": {"name": "NB", "description": "A notebook", "path": "_output/nb.ipynb"}}
        (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        for run_from in (project, elsewhere):
            monkeypatch.chdir(run_from)
            result = CliRunner().invoke(main, ["docs", "build", "-f", "--project-dir", str(project)])
            assert result.exit_code == 0, result.output
            # mkdocs-jupyter keeps a .cache/ where MkDocs is run: that is the build directory, which goes with the build
            assert not (run_from / ".cache").exists()
        assert (project / "docs" / "cb" / "notebooks").is_dir()


def _lay(folder: Path, names) -> Path:
    """A folder with these names in it: one ending in ``/`` is a folder, ``index.json`` reads as ChartBook's index."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names.split() if isinstance(names, str) else names:
        target = folder / name.rstrip("/")
        if name.endswith("/"):
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('{"schema": "chartbook/index/v1", "records": []}' if target.name == "index.json" else "x", encoding="utf-8")
    return folder


#: Listings of real folders, by the kind of folder and the row of `incremental.EVIDENCE` each is known by. Those
#: marked (the owner's) are the top-level names of folders on the maintainer's disk on 2026-11-28, by a read-only
#: scan; (0.6.0) is what the released 0.6.0 leaves; (stopped) is what a build of it killed at that moment left.
KNOWN = [
    # --- a site
    ("site", 0, ".chartbook-built index.html a_page_of_mine.html cb/charts.html"),
    # (0.6.0) a MkDocs site, finished
    ("site", 1, ".nojekyll 404.html _static/ assets/ cb/charts.html index.html index.json llms.txt search/ sitemap.xml sitemap.xml.gz"),
    # (the owner's) ftsfr_repos/cip/docs, built by 0.0.11 or earlier: no cb/, no index.json. 21 of his folders are of this shape
    ("site", 2, ".buildinfo .nojekyll _downloads/ _sources/ _sphinx_design_static/ _static/ charts.html charts/ dataframes/ genindex.html "
                "index.html notebooks/ objects.inv search.html searchindex.js"),
    # (the owner's) finm33200/hw2/docs, 0.0.12 to 0.1: cb/, and no index.json yet
    ("site", 2, ".buildinfo .nojekyll _images/ _sources/ _sphinx_design_static/ _static/ cb/ genindex.html index.html objects.inv "
                "search.html searchindex.js"),
    # (the owner's) final_projects_2026w/p08_jiang_et_al_2024/docs: not even .nojekyll
    ("site", 2, ".buildinfo _images/ _sources/ _sphinx_design_static/ _static/ charts/ dataframes/ genindex.html index.html objects.inv "
                "search.html searchindex.js"),
    # (the owner's) finm33200/gdelt_news_analysis/docs: with the pipeline's own pages at its top
    ("site", 2, ".buildinfo .nojekyll _images/ _sources/ _sphinx_design_static/ _static/ cb/ genindex.html index.html objects.inv "
                "project_overview.html project_overview/ search.html searchindex.js"),
    # (stopped) a first build's copy into docs/, killed part-way, once a page of ChartBook's had arrived
    ("site", 2, ".buildinfo _downloads/ _sources/ _static/ cb/ genindex.html index.html"),
    # (stopped) a MkDocs site's copy, killed before index.json
    ("site", 3, "404.html assets/ cb/ index.html search/search_index.json sitemap.xml sitemap.xml.gz llms.txt"),
    # (stopped) the removal of a site with pages of its own, part-way
    ("site", 4, "_images/ cb/charts.html cb/dataframes/ project_overview.html"),
    # (stopped) the top of a Sphinx site before .buildinfo arrived, or after it went
    ("site", 5, "_static/custom.css genindex.html llms.txt search.html searchindex.js"),
    ("site", 6, "_static/ cb/"),
    # --- a build directory
    ("build", 0, ".chartbook-built conf.py index.md my_page.md"),
    # (0.6.0) an incremental build's tree
    ("build", 1, ".chartbook-build-state.json .gitignore _build/ _static/ _templates/ assets/ cb/ conf.py index.md"),
    # (0.6.0) a tree kept with --keep-build-dirs, Sphinx and MkDocs
    ("build", 2, ".chartbook-hash-cache.json _build/ _static/ _templates/ assets/ cb/ conf.py index.json index.md"),
    ("build", 2, ".chartbook-hash-cache.json _build/ index.json mkdocs.yml pages/"),
    # A kept tree of 0.0.11 or earlier, by its theme of then: charts/ and dataframes/ at its top, no cache
    ("build", 3, "_build/ _static/custom.css _templates/chart_entry_top.md _templates/pipeline_manifest.md charts.md charts/ conf.py "
                 "dataframes/ index.md notebooks/"),
    # (stopped) the cleanup of 0.6.0, part-way: conf.py, index.md and cb/ gone already
    ("build", 3, "_build/html/index.html _static/custom.css _templates/dataframe_manifest.md _templates/layout.html"),
    # (stopped) killed before conf.py was rendered
    ("build", 4, "_static/chartbook-freshness.js _static/custom.css assets/logo.png conf.py.j2 index.md"),
    ("build", 5, "cb/charts.md cb/dataframes/ index.md"),
    # (stopped) a MkDocs tree before mkdocs.yml: with pages, and with none yet
    ("build", 6, "pages/cb/charts.md pages/index.md"),
    ("build", 7, "pages/"),
    ("build", 7, "_build/html/index.html _static/custom.css _static/logo.png _static/test_pipeline/chart.html assets/favicon.ico"),
    # --- the copy of the theme
    ("theme", 0, ".chartbook-built index.md"),
    # (0.6.0) the Sphinx theme's copy, and one of 0.0.x, which had fewer templates
    ("theme", 1, "_static/chartbook-freshness.js _static/custom.css _templates/chart_entry_top.md assets/ charts.md conf.py.j2 index.md"),
    ("theme", 1, "_static/custom.css charts.md conf.py.j2 index.md"),
    # (0.6.0) the MkDocs theme's copy
    ("theme", 2, "_static/chartbook-freshness.js _static/custom.css _templates/chart_entry_top.md _templates/freshness.md assets/ charts.md index.md"),
    ("theme", 3, "_static/chartbook-freshness.js index.md"),
    ("theme", 4, "_static/custom.css _static/logo.png assets/favicon.ico"),
]

#: Folders of a person's own, which no row may take: each has what a hand-made folder, or a person's own
#: Sphinx or MkDocs project, has.
SOMEONE_ELSES = [
    # A hand-written Sphinx source folder: what `--docs-build-dir handbook` and `--temp-docs-src-dir handbook` emptied
    ("build", "conf.py index.md _templates/layout.html guide/intro.md"),
    ("theme", "conf.py index.md _templates/layout.html guide/intro.md"),
    ("build", "conf.py index.md"),
    ("theme", "_templates/layout.html index.md"),
    ("build", "conf.py index.rst _static/custom.css _templates/layout.html"),
    ("theme", "conf.py index.rst _static/custom.css _templates/layout.html"),
    ("build", "mkdocs.yml"),
    ("build", "mkdocs.yml docs/index.md"),
    ("build", "index.md"),
    ("theme", "index.md charts.md"),
    # (the owner's) final_projects_2025/p07_corp_bond_ret/_docs: a Sphinx tree that project's own dodo.py makes, "without chartbook"
    ("build", "README.md _build/ apidocs/ conf.py index.md notebooks/"),
    # (the owner's) final_projects_2025/p08_cds_returns/docs: four pages put there by hand
    ("site", "Final_Project.html index.html latex_report.html sum_stats.html"),
    ("site", "index.html"),
    ("site", "index.html _static/style.css"),
    ("site", "README.md"),
    ("site", "cb/notes.md index.html"),
    ("site", "charts/a.png dataframes/ notebooks/x.ipynb"),
    ("site", "conf.py index.md _templates/layout.html"),
]


class TestAudit21WhichFoldersAreChartBooksOwn:
    """Rule 1: no folder a released ChartBook wrote is refused. Rule 2: no person's folder is taken on what their own project also has."""

    @pytest.mark.parametrize("kind, row, names", KNOWN, ids=[f"{kind}-{row}-{number}" for number, (kind, row, _) in enumerate(KNOWN)])
    def test_a_folder_a_build_wrote_is_known_by_its_row(self, tmp_path, kind, row, names):
        folder = _lay(tmp_path / "folder", names)
        assert incremental.known_as(kind, folder) == incremental.EVIDENCE[kind][row][0]
        incremental.refuse_files_not_chartbooks(*(folder if kind == k else None for k in ("site", "build", "theme")))

    def test_every_row_has_a_listing(self):
        for kind, rows in incremental.EVIDENCE.items():
            assert {row for k, row, _ in KNOWN if k == kind} == set(range(len(rows))), kind

    @pytest.mark.parametrize("kind, names", SOMEONE_ELSES, ids=[f"{kind}-{number}" for number, (kind, _) in enumerate(SOMEONE_ELSES)])
    def test_a_persons_own_folder_is_taken_by_no_row(self, tmp_path, kind, names):
        folder = _lay(tmp_path / "folder", names)
        assert incremental.known_as(kind, folder) == ""
        with pytest.raises(ValueError, match="holds files that ChartBook did not write"):
            incremental.refuse_files_not_chartbooks(*(folder if kind == k else None for k in ("site", "build", "theme")))

    def test_this_repositorys_own_docs_src_is_no_build_tree_and_no_theme_copy(self):
        ours = Path(__file__).parent.parent / "docs_src"
        assert (ours / "conf.py").is_file() and (ours / "index.md").is_file() and (ours / "_templates").is_dir()
        assert not incremental.looks_like_build_tree(ours) and not incremental.looks_like_theme_copy(ours)

    @pytest.mark.parametrize("option", ["--docs-build-dir", "--temp-docs-src-dir"])
    def test_a_hand_written_sphinx_folder_named_as_a_working_folder_is_refused_and_left(self, tmp_path, monkeypatch, option):
        project = create_pipeline_project(tmp_path / "pipeline")
        _lay(project / "handbook", "conf.py index.md _templates/layout.html guide/intro.md")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "-f", option, "handbook"])
        assert result.exit_code == 1, result.output
        said = " ".join(result.output.split())
        assert "holds files that ChartBook did not write (_templates, conf.py, guide and 1 more)" in said
        # A folder with a page of its own in it is no leftover of a build: the message does not say to delete it
        assert "delete the folder" not in said
        assert sorted(p.relative_to(project / "handbook").as_posix() for p in (project / "handbook").rglob("*") if p.is_file()) == [
            "_templates/layout.html", "conf.py", "guide/intro.md", "index.md",
        ]

    def test_a_leftover_of_no_known_shape_is_said_to_be_safe_to_delete_if_nothing_in_it_is_ones_own(self, tmp_path):
        for kind, names in (("site", "index.html _static/style.css"), ("build", "conf.py index.md"), ("theme", "index.md charts.md")):
            folder = _lay(tmp_path / kind, names)
            with pytest.raises(ValueError) as refused:
                incremental.refuse_files_not_chartbooks(*(folder if kind == k else None for k in ("site", "build", "theme")))
            assert (
                "If a build that was stopped left this folder, and nothing in it is yours, delete what is in it and build "
                "again (keep .git and CNAME, if they are there)."
            ) in str(refused.value)
        with pytest.raises(ValueError) as refused:
            incremental.refuse_files_not_chartbooks(_lay(tmp_path / "mine", "handbook.md img/logo.svg"), None, None)
        assert "delete what is in it" not in str(refused.value)

    @pytest.mark.parametrize("names", [
        # sphinx-build -b html handbook docs, for GitHub Pages: a site of one's own
        ".buildinfo .doctrees/ .nojekyll _sources/ _static/ genindex.html index.html objects.inv search.html searchindex.js",
        # the same in a fresh clone of a repository that ignores .buildinfo
        ".nojekyll _sources/ _static/ genindex.html index.html objects.inv search.html searchindex.js",
        # mkdocs build with site_dir: docs
        "404.html assets/ index.html search/search_index.json sitemap.xml sitemap.xml.gz",
        # what an earlier ChartBook's first copy, stopped before a page of its own arrived, looks like: the same as one's own
        ".buildinfo _downloads/ _sources/ _static/ genindex.html index.html",
    ])
    def test_a_site_of_ones_own_tool_is_not_taken_for_chartbooks(self, tmp_path, names):
        """Found by a review of the fix: what Sphinx or MkDocs write in every site was enough, and `chartbook docs build -f`
        replaced a person's own Sphinx site kept in docs/ for GitHub Pages. A site is ChartBook's where something only
        ChartBook writes is beside it."""
        folder = _lay(tmp_path / "docs", names)
        assert incremental.known_as("site", folder) == ""
        with pytest.raises(ValueError, match="holds files that ChartBook did not write"):
            incremental.refuse_files_not_chartbooks(folder, None, None)

    def test_a_copy_into_a_site_that_keeps_git_stopped_part_way_is_known_by_the_next_build(self, tmp_path, monkeypatch):
        """Found by a review of the fix: with .git or CNAME kept at the top of docs/, the folder was emptied and the new site
        copied in with its mark among the rest; stopped early, the next build refused the folder. It is marked first."""
        from chartbook import build_docs

        project = create_pipeline_project(tmp_path / "pipeline")
        monkeypatch.chdir(project)
        assert CliRunner().invoke(main, ["docs", "build", "-f"]).exit_code == 0
        (project / "docs" / "CNAME").write_text("example.org\n", encoding="utf-8", newline="\n")
        real = build_docs.copy_tree

        def stopped(source, target, *args, **kwargs):
            if Path(target) == project / "docs":
                raise KeyboardInterrupt
            return real(source, target, *args, **kwargs)

        monkeypatch.setattr(build_docs, "copy_tree", stopped)
        CliRunner().invoke(main, ["docs", "build", "-f"])
        monkeypatch.setattr(build_docs, "copy_tree", real)
        assert (project / "docs" / "CNAME").is_file()
        result = CliRunner().invoke(main, ["docs", "build", "-f"])
        assert result.exit_code == 0, result.output
        assert (project / "docs" / "CNAME").read_text(encoding="utf-8") == "example.org\n"

    def test_a_site_of_0_0_11_is_built_over(self, tmp_path, monkeypatch):
        project = create_pipeline_project(tmp_path / "pipeline")
        _lay(project / "docs", KNOWN[2][2] + " charts/old_chart.html dataframes/old.html")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "-f"])
        assert result.exit_code == 0, result.output
        assert (project / "docs" / "cb").is_dir() and not (project / "docs" / "charts.html").exists()
        assert not (project / "docs" / "dataframes" / "old.html").exists()


class TestAudit21WhatAPersonKeepsAtTheTopOfASiteStays:
    KEPT = {".gitkeep": "", ".gitignore": "*.tmp\n", ".gitattributes": "* text=auto\n", "CNAME": "example.org\n", ".git/HEAD": "ref: refs/heads/gh-pages\n"}

    def _keep(self, docs: Path) -> None:
        for name, text in self.KEPT.items():
            (docs / name).parent.mkdir(parents=True, exist_ok=True)
            (docs / name).write_text(text, encoding="utf-8", newline="\n")

    def _still_there(self, docs: Path) -> None:
        for name, text in self.KEPT.items():
            assert (docs / name).read_text(encoding="utf-8") == text, name

    @pytest.mark.parametrize("name", [".gitkeep", ".gitignore", ".gitattributes", "CNAME", ".nojekyll", ".git"])
    def test_a_placeholder_alone_is_no_reason_to_refuse_a_fresh_clone(self, tmp_path, name):
        docs = tmp_path / "docs"
        docs.mkdir()
        (docs / name).write_text("gitdir: ../.git/worktrees/docs\n" if name == ".git" else "", encoding="utf-8")
        incremental.refuse_files_not_chartbooks(docs, None, None)

    def test_a_readme_alone_is_still_someones(self, tmp_path):
        docs = tmp_path / "docs"
        docs.mkdir()
        (docs / "README.md").write_text("the built site goes here\n", encoding="utf-8")
        (docs / ".gitkeep").write_text("", encoding="utf-8")
        with pytest.raises(ValueError, match=r"did not write \(README.md\)"):
            incremental.refuse_files_not_chartbooks(docs, None, None)

    @pytest.mark.parametrize("arguments", [["docs", "build", "-f"], ["docs", "build", "-f", "--incremental"]])
    def test_every_build_leaves_them_there(self, tmp_path, monkeypatch, arguments):
        project = create_pipeline_project(tmp_path / "pipeline")
        docs = project / "docs"
        self._keep(docs)
        monkeypatch.chdir(project)
        for _ in range(2):  # into a folder of placeholders, and then over the site that is there
            result = CliRunner().invoke(main, arguments)
            assert result.exit_code == 0, result.output
            assert (docs / "index.html").is_file()
            self._still_there(docs)
        # And a page that is gone goes, as before
        (docs / "a_page_that_is_gone.html").write_text("old", encoding="utf-8")
        with (docs / incremental.SITE_LIST).open("a", encoding="utf-8") as listed:
            listed.write("a_page_that_is_gone.html\n")  # as the build that wrote it did
        assert CliRunner().invoke(main, arguments).exit_code == 0
        assert not (docs / "a_page_that_is_gone.html").exists()
        self._still_there(docs)

    def test_a_placeholder_in_a_working_folder_is_no_reason_and_stays(self, tmp_path, monkeypatch):
        project = create_pipeline_project(tmp_path / "pipeline")
        for folder in ("_docs", "_docs_src"):
            (project / folder).mkdir()
            (project / folder / ".gitkeep").write_text("", encoding="utf-8")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build"])
        assert result.exit_code == 0, result.output
        for folder in ("_docs", "_docs_src"):
            assert sorted(p.name for p in (project / folder).iterdir()) == [".gitkeep"]


class TestAudit21ARemovalStoppedPartWayLeavesAFolderThatIsStillKnown:
    def _tree(self, folder: Path) -> Path:
        _lay(folder, "_build/html/index.html _static/custom.css _templates/x.md cb/charts.md conf.py index.md my_page.md")
        incremental.mark_own(folder)
        return folder

    def test_the_mark_is_removed_last(self, tmp_path, monkeypatch):
        import shutil

        tree = self._tree(tmp_path / "_docs")
        real, calls = shutil.rmtree, []

        def stopped_at_the_second_folder(path, *a, **k):
            calls.append(path)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real(path, *a, **k)

        monkeypatch.setattr(incremental.shutil, "rmtree", stopped_at_the_second_folder)
        with pytest.raises(KeyboardInterrupt):
            incremental.remove_own(tree)
        monkeypatch.undo()
        assert (tree / incremental.OWN_FILE).is_file() and len(list(tree.iterdir())) > 1
        incremental.refuse_files_not_chartbooks(None, tree, None)
        incremental.remove_own(tree)
        assert not tree.exists()

    def test_a_tree_of_an_earlier_version_is_marked_before_it_is_emptied(self, tmp_path, monkeypatch):
        tree = _lay(tmp_path / "_docs", ".chartbook-hash-cache.json conf.py index.md my_page.md cb/charts.md")
        monkeypatch.setattr(incremental.os, "unlink", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            incremental.remove_own(tree)
        monkeypatch.undo()
        assert (tree / incremental.OWN_FILE).is_file()

    def test_ctrl_c_in_the_cleanup_at_the_end_of_a_build_does_not_stop_the_next_build(self, tmp_path, monkeypatch):
        import shutil

        project = create_pipeline_project(tmp_path / "pipeline")
        monkeypatch.chdir(project)
        real = shutil.rmtree
        seen = []

        def ctrl_c_in_the_cleanup(path, *a, **k):
            # The cleanup's first folder goes; at its second, Ctrl-C
            if Path(path).parent == project / "_docs":
                seen.append(path)
                if len(seen) == 2:
                    raise KeyboardInterrupt
            return real(path, *a, **k)

        monkeypatch.setattr(shutil, "rmtree", ctrl_c_in_the_cleanup)
        stopped = CliRunner().invoke(main, ["docs", "build"])
        monkeypatch.undo()
        monkeypatch.chdir(project)
        assert stopped.exit_code != 0 and (project / "_docs").is_dir() and len(seen) == 2
        again = CliRunner().invoke(main, ["docs", "build", "-f"])
        assert again.exit_code == 0, again.output
        assert not (project / "_docs").exists()

    def test_what_is_kept_stays_and_the_folder_with_it(self, tmp_path):
        tree = self._tree(tmp_path / "_docs")
        (tree / ".gitkeep").write_text("", encoding="utf-8")
        incremental.remove_own(tree, keep=incremental.KEPT_IN_A_TREE)
        assert [p.name for p in tree.iterdir()] == [".gitkeep"]
        incremental.refuse_files_not_chartbooks(None, tree, None)


class TestAudit21PublishKeepsAFileAddressTheOwnerWrote:
    def test_a_site_on_a_file_server_is_staged_as_written(self, tmp_path):
        import tomli
        import tomli_w

        from chartbook.publish import publish_pipeline

        project = create_pipeline_project(tmp_path / "pipeline")
        manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
        manifest["project"]["site_url"] = "file://fileserver/share/sites/solo/"
        (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        publish_pipeline(publish_dir=tmp_path / "out", base_dir=project)
        staged = tomli.loads((tmp_path / "out" / "chartbook.toml").read_text(encoding="utf-8"))
        assert staged["project"]["site_url"] == "file://fileserver/share/sites/solo/"

    def test_the_loaders_own_fill_is_still_taken_out(self, tmp_path):
        import tomli

        from chartbook.publish import publish_pipeline

        project = create_pipeline_project(tmp_path / "pipeline")
        publish_pipeline(publish_dir=tmp_path / "out", base_dir=project)
        assert tomli.loads((tmp_path / "out" / "chartbook.toml").read_text(encoding="utf-8"))["project"]["site_url"] == ""


class TestAudit21ASnapshotOfARepositoryTheCatalogDoesNotName:
    """The catalog names a first commit; the first commit is amended again: that snapshot was made in silence, and nothing showed it."""

    def test_it_is_said_with_the_new_line_and_the_line_brings_it_back(self, tmp_path, monkeypatch):
        from tests.test_model_versions import _git
        from tests.test_several_stores import pipeline

        folder = pipeline(tmp_path)
        monkeypatch.chdir(folder)
        runner = CliRunner()
        assert runner.invoke(main, ["snapshot", "--as-is", "--no-gc-reminder"]).exit_code == 0
        _git(folder, "commit", "--quiet", "--amend", "-m", "The first commit, said better")
        first = _git(folder, "rev-parse", "HEAD")
        assert runner.invoke(main, ["snapshot", "--as-is", "--no-gc-reminder"]).exit_code == 0
        catalog = config.get_default_catalog_path() or config.get_global_catalog_path()
        text = catalog.read_text(encoding="utf-8")
        catalog.write_text(text + f'\n[pipelines."acme/upstream"]\nfirst_commit = "{first}"\n', encoding="utf-8", newline="\n")
        # Named by the catalog, a snapshot of that repository says nothing of repositories
        _git(folder, "commit", "--quiet", "--allow-empty", "-m", "Another commit")
        quiet = runner.invoke(main, ["snapshot", "--as-is", "--no-gc-reminder"])
        assert quiet.exit_code == 0 and "repositor" not in quiet.output, quiet.output

        # Amended a second time: another repository, which the catalog's line does not name
        _git(folder, "reset", "--quiet", "--soft", "HEAD~1")
        _git(folder, "commit", "--quiet", "--amend", "-m", "The first commit, said better still")
        second = _git(folder, "rev-parse", "HEAD")
        assert second != first
        loud = runner.invoke(main, ["snapshot", "--as-is", "--no-gc-reminder"])
        assert loud.exit_code == 0, loud.output
        said = " ".join(loud.output.split())
        assert f'says that acme/upstream is the repository named by first_commit = "{first}", and this snapshot was made in another' in said
        assert "nothing shows it or takes it" in said and "stays on them at `chartbook lock inputs --update`" in said
        assert f'change the line under [pipelines."acme/upstream"] in {catalog} to: first_commit = "{second}"' in said
        assert "[dependencies] entry of each pipeline that reads it by its ID" in said

        from chartbook import index
        from chartbook.manifest import load_manifest

        def shown() -> list:
            built = index.build_index(load_manifest(catalog.parent))
            return [entry["commit"] for entry in next(r for r in built["records"] if r["kind"] == "Pipeline")["snapshots"]]

        assert second not in shown()
        catalog.write_text(text + f'\n[pipelines."acme/upstream"]\nfirst_commit = "{second}"\n', encoding="utf-8", newline="\n")
        assert shown() == [second]
        again = runner.invoke(main, ["snapshot", "--as-is", "--no-gc-reminder"])
        assert again.exit_code == 0 and "repositor" not in again.output, again.output


class TestAudit21TheSnapshotsNoteAsksTheStoreNothing:
    """A store may be a synced folder, where a pass over every record after each snapshot was hundreds of slow questions (found by CI)."""

    def test_no_pass_over_the_stores_records_is_made_to_say_it(self, tmp_path, monkeypatch):
        from chartbook import snapshot
        from tests.test_model_versions import _git
        from tests.test_several_stores import pipeline

        folder = pipeline(tmp_path)
        monkeypatch.chdir(folder)
        assert CliRunner().invoke(main, ["snapshot", "--as-is", "--no-gc-reminder"]).exit_code == 0
        _git(folder, "commit", "--quiet", "--amend", "-m", "The first commit, said better")
        monkeypatch.setattr(snapshot, "readable_snapshots", lambda *a, **k: (_ for _ in ()).throw(AssertionError("every record of the store was read")))
        result = CliRunner().invoke(main, ["snapshot", "--as-is", "--no-gc-reminder"])
        assert result.exit_code == 0, (result.output, result.exception)
        assert "from 2 repositories now" in " ".join(result.output.split())

    def test_the_report_says_the_repositories_from_the_records_the_making_listed(self, tmp_path, monkeypatch):
        from chartbook import snapshot
        from chartbook.store import FolderStore
        from tests.test_model_versions import _git
        from tests.test_several_stores import pipeline

        folder = pipeline(tmp_path)
        store = FolderStore(tmp_path / "store")
        first = snapshot.make(folder, store, made_at="2026-01-01T00:00:00Z")
        assert [one["first_commit"] for one in first.repositories] == [first.snapshot.first_commit]
        _git(folder, "commit", "--quiet", "--amend", "-m", "The first commit, said better")
        # Told from the records the making listed to decide how the snapshot is kept, each read once
        handed = []
        real = snapshot.repositories_under
        monkeypatch.setattr(snapshot, "repositories_under", lambda taken, store, records=None: handed.append(records) or real(taken, store, records))
        second = snapshot.make(folder, store, made_at="2026-01-02T00:00:00Z")
        assert [[record.commit for record in records] for records in handed] == [[first.snapshot.commit]]
        assert {one["first_commit"] for one in second.repositories} == {first.snapshot.first_commit, second.snapshot.first_commit}
        assert all(one["line"] == f'first_commit = "{one["first_commit"]}"' for one in second.repositories)
        # And a record keeps what names its repository from the one reading of it
        (record,) = [r for r in store.records() if r.commit == first.snapshot.commit]
        assert record.first_commit == first.snapshot.first_commit and record.repository == ""


def _a_version_laid_out(folder: Path, edit) -> Path:
    """A pipeline's folder as a version laid out from a snapshot is: no repository, and the file that says which version it is."""
    import tomli
    import tomli_w

    from chartbook.identity import VERSION_FILE

    project = create_pipeline_project(folder)
    manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
    edit(project, manifest)
    (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    (project / VERSION_FILE).write_text(json.dumps({"pipeline": "test_pipeline", "commit": "a" * 40}), encoding="utf-8")
    return project


def _with_a_note_named_charts(project: Path, manifest: dict) -> None:
    (project / "docs_src" / "about.md").write_text("# About our charts\n", encoding="utf-8", newline="\n")
    manifest["notes"] = {"charts": {"path": "docs_src/about.md"}, "methods": {"path": "docs_src/about.md"}}


class TestAudit21AStoredVersionIsBuiltAsItWas:
    """A new refusal of a name is for a manifest someone can change: a snapshot in a store was made before it, and keeps its site."""

    def test_a_note_named_charts_is_left_out_and_said(self, tmp_path):
        from chartbook.manifest import load_manifest

        project = _a_version_laid_out(tmp_path / "version", _with_a_note_named_charts)
        with pytest.warns(UserWarning, match=r"In this version, as its snapshot holds it: the note \[notes.charts\] is left out of the site"):
            manifest = load_manifest(project)
        assert list(manifest["notes"]) == ["methods"]

    def test_two_names_that_differ_only_in_case_are_built_as_they_were_and_said(self, tmp_path):
        import shutil

        from chartbook.manifest import load_manifest

        def with_two(project: Path, manifest: dict) -> None:
            manifest["dataframes"]["Dataframe_0"] = dict(manifest["dataframes"]["dataframe_0"], path="_data/upper.parquet")
            shutil.copyfile(next((project / "_data").rglob("*.parquet")), project / "_data" / "upper.parquet")

        project = _a_version_laid_out(tmp_path / "version", with_two)
        with pytest.warns(UserWarning, match="In this version, as its snapshot holds it: .*differ only in the case of their letters"):
            manifest = load_manifest(project)
        assert {"dataframe_0", "Dataframe_0"} <= set(manifest["dataframes"])

    def test_a_folder_someone_works_in_is_still_refused_for_both(self, tmp_path):
        from chartbook.identity import VERSION_FILE
        from chartbook.manifest import load_manifest

        project = _a_version_laid_out(tmp_path / "working", _with_a_note_named_charts)
        (project / VERSION_FILE).unlink()
        with pytest.raises(ValueError, match="cb/charts.md is a page the site writes itself"):
            load_manifest(project)

    def test_a_catalog_builds_the_site_of_such_a_snapshot_and_repeats_the_line(self, tmp_path, monkeypatch):
        import tomli
        import tomli_w

        from chartbook import snapshot, writers
        from chartbook.store import FolderStore
        from tests.test_model_versions import _git
        from tests.test_several_stores import configure, pipeline

        folder = pipeline(tmp_path)
        manifest = tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))
        _with_a_note_named_charts(folder, manifest)
        (folder / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        _git(folder, "add", "-A")
        _git(folder, "commit", "--quiet", "-m", "A note named charts")
        store = FolderStore(tmp_path / "store")
        # Made as a ChartBook before the refusal made it: in this process the name is not taken
        with monkeypatch.context() as before:
            before.setattr(writers, "note_names_taken", lambda: ())
            taken = snapshot.make(folder, store, made_at="2026-01-01T00:00:00Z").snapshot
        path = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
        monkeypatch.chdir(path.parent)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        said = " ".join(result.output.split())
        assert f"warning: acme/upstream at {taken.commit[:7]}: In this version, as its snapshot holds it: the note [notes.charts] is left out of the site" in said
        assert "could not be built" not in said
        (version,) = (path.parent / "docs" / "versions" / "acme--upstream").iterdir()
        front = (version / "index.html").read_text(encoding="utf-8")
        assert "could not be built" not in front and (version / "cb" / "charts.html").is_file() and (version / "cb" / "methods.html").is_file()
