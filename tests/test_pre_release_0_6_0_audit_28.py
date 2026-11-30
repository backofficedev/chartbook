"""Regression tests for the twenty-eighth pre-release 0.6.0 audit: the project `chartbook init` renders, and `chartbook publish`."""

from __future__ import annotations

import re
import subprocess
import sys

import pytest

from chartbook import scaffold

WITH_CHARTBOOK = {
    "project_name": "Audit Project",
    "project_slug": "audit_project",
    "include_jupyter_notebooks": True,
    "include_chartbook": True,
}


def _render(tmp_path, **answers):
    return scaffold.render(tmp_path, no_input=True, answers={**WITH_CHARTBOOK, **answers}).project_dir


def _readme_test_command(project):
    """The command the README gives under "Unit Tests"."""
    readme = (project / "README.md").read_text(encoding="utf-8")
    section = readme[readme.index("#### Unit Tests"):]
    return re.search(r"```\n(.+?)\n```", section, re.S).group(1).strip()


class TestAudit28TheReadmesTestCommandPasses:
    """The README and the pixi task gave `pytest --doctest-modules`, which stops at collecting the
    example notebook's `.ipynb.py` and, past it, runs doctests that are not Python. They give the
    command `doit run_pytest` runs."""

    @pytest.mark.parametrize("manager", ["pip", "uv", "conda", "pixi"])
    def test_the_command_is_the_one_doit_runs(self, tmp_path, manager):
        project = _render(tmp_path, environment_manager=manager)
        command = _readme_test_command(project)
        if manager == "pixi":
            assert command == "pixi run test"
            assert re.search(r'^test = "pytest"$', (project / "pixi.toml").read_text(encoding="utf-8"), re.M)
        else:
            assert command == "pytest"
        assert '["pytest", f"--junitxml={test_output}"]' in (project / "dodo.py").read_text(encoding="utf-8")

    def test_the_command_collects_every_test_of_the_project(self, tmp_path):
        project = _render(tmp_path, environment_manager="pixi")
        task = re.search(r'^test = "(.+)"$', (project / "pixi.toml").read_text(encoding="utf-8"), re.M).group(1)
        argv = task.split()
        assert argv[0] == "pytest"
        result = subprocess.run(
            [sys.executable, "-m", *argv, "--collect-only", "-q", "-p", "no:cacheprovider"],
            cwd=project, capture_output=True, text=True, encoding="utf-8",
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "test_misc_tools.py" in result.stdout


class TestAudit28TheRTasksNeedNoUncommenting:
    """The README told a project with R to uncomment the RMarkdown task in dodo.py: it is there
    and active whenever R is chosen."""

    @pytest.mark.parametrize("manager", ["conda", "pixi"])
    def test_r_project(self, tmp_path, manager):
        project = _render(tmp_path, environment_manager=manager, include_r_scripts=True)
        readme = (project / "README.md").read_text(encoding="utf-8")
        dodo = (project / "dodo.py").read_text(encoding="utf-8")
        assert "uncomment" not in readme.lower()
        assert "uncomment" not in dodo.lower()
        assert re.search(r"^def task_knit_RMarkdown_files\(\):", dodo, re.M)
        assert "### Running R Code" in readme

    def test_no_r_project(self, tmp_path):
        project = _render(tmp_path, environment_manager="pip")
        assert "task_knit_RMarkdown_files" not in (project / "dodo.py").read_text(encoding="utf-8")
        assert "Running R Code" not in (project / "README.md").read_text(encoding="utf-8")


def _write(path, text="x\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _project_with_every_kind(tmp_path, dodo=True):
    """A pipeline whose manifest names a note, a model with scores and a write-up, a files asset with
    a write-up, a series' write-up and a logo, besides its dataframes and charts."""
    import tomli
    import tomli_w

    from tests.fixtures import create_pipeline_project

    project = create_pipeline_project(tmp_path / "proj", pipeline_id="every")
    if dodo:
        _write(project / "dodo.py", "# my real dodo\n")
    _write(project / "docs_src" / "notes" / "method.md", "# Method\n\nHow it is done.\n")
    _write(project / "models" / "m.bin", "model bytes\n")
    _write(project / "_output" / "m_metrics.json", '{"rmse": 0.5}\n')
    _write(project / "docs_src" / "models" / "m.md", "The model.\n")
    _write(project / "files" / "f" / "f1.txt", "one\n")
    _write(project / "docs_src" / "files" / "f.md", "The files.\n")
    _write(project / "docs_src" / "series" / "s.md", "A series.\n")
    (project / "assets").mkdir()
    (project / "assets" / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
    manifest["project"]["logo"] = "./assets/logo.png"
    dataframe = next(iter(manifest["dataframes"].values()))
    dataframe["series"] = {"s": {"name": "S", "docs_path": "./docs_src/series/s.md"}}
    manifest["notes"] = {"method": {"path": "./docs_src/notes/method.md"}}
    manifest["models"] = {"m": {
        "path": "./models/m.bin", "metrics_path": "./_output/m_metrics.json", "docs_path": "./docs_src/models/m.md",
    }}
    manifest["files"] = {"f": {"path": "./files/f/", "docs_path": "./docs_src/files/f.md"}}
    (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    return project


class TestAudit28AStagedFolderHoldsWhatItsManifestNames:
    """`chartbook publish` staged a chartbook.toml naming notes, models and files assets whose files it
    did not copy, so `chartbook run --check` and `chartbook docs build` failed in the staged folder."""

    def test_every_file_the_staged_manifest_names_is_staged(self, tmp_path):
        from chartbook.conf_validation import validate_source_files
        from chartbook.manifest import load_manifest
        from chartbook.publish import publish_pipeline

        project = _project_with_every_kind(tmp_path)
        staged = tmp_path / "staged"
        publish_pipeline(publish_dir=staged, base_dir=project)

        for name in (
            "docs_src/notes/method.md", "models/m.bin", "_output/m_metrics.json", "docs_src/models/m.md",
            "files/f/f1.txt", "docs_src/files/f.md", "docs_src/series/s.md", "assets/logo.png",
        ):
            assert (staged / name).is_file(), name
        assert validate_source_files(load_manifest(base_dir=staged), staged) == []

    def test_the_check_passes_in_the_staged_folder(self, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from chartbook.cli import main

        project = _project_with_every_kind(tmp_path)
        monkeypatch.chdir(project)
        assert CliRunner().invoke(main, ["publish"]).exit_code == 0
        staged = project / "_output" / "to_be_published"
        result = CliRunner().invoke(main, ["run", "--check", "--project-dir", str(staged)])
        assert result.exit_code == 0, result.output
        assert "problem" not in result.output

    def test_the_reference_says_so(self):
        from pathlib import Path

        page = (Path(__file__).parent.parent / "docs_src" / "reference" / "cli.md").read_text(encoding="utf-8")
        section = " ".join(page[page.index("## chartbook publish"):].split())
        assert "`chartbook run --check` and `chartbook docs build` work there" in section


def _set_notebook(project, publishable):
    import tomli
    import tomli_w

    (project / "notebooks").mkdir(exist_ok=True)
    _write(project / "notebooks" / "nb.ipynb", '{"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}')
    manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
    manifest["notebooks"] = {"nb": {"path": "notebooks/nb.ipynb", "docs": "A notebook.", "publishable": publishable}}
    (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")


class TestAudit28ASecondPublishEmptiesTheFolderTheFirstStaged:
    """A second publish into a folder an earlier one staged kept what was no longer publishable:
    a notebook turned `publishable = false` stayed."""

    def test_a_notebook_no_longer_publishable_is_gone(self, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from chartbook.cli import main

        project = _project_with_every_kind(tmp_path)
        _set_notebook(project, True)
        monkeypatch.chdir(project)
        staged = project / "_output" / "to_be_published"
        assert CliRunner().invoke(main, ["publish"]).exit_code == 0
        assert (staged / "notebooks" / "nb.ipynb").is_file()
        _write(staged / "left.txt", "left by hand\n")

        _set_notebook(project, False)
        result = CliRunner().invoke(main, ["publish"])
        assert result.exit_code == 0, result.output
        assert not (staged / "notebooks").exists()
        assert not (staged / "left.txt").exists()
        assert (staged / "chartbook.toml").is_file() and (staged / ".chartbook-publish").is_file()

    def test_a_folder_outside_the_project_a_publish_made_is_emptied_too(self, tmp_path):
        from chartbook.publish import publish_pipeline

        project = _project_with_every_kind(tmp_path)
        _set_notebook(project, True)
        out = tmp_path / "out"
        publish_pipeline(publish_dir=out, base_dir=project)
        assert (out / "notebooks" / "nb.ipynb").is_file()
        _set_notebook(project, False)
        publish_pipeline(publish_dir=out, base_dir=project)
        assert not (out / "notebooks").exists()

    def test_a_folder_no_publish_made_is_never_emptied(self, tmp_path):
        from chartbook.publish import publish_pipeline

        project = _project_with_every_kind(tmp_path)
        public = tmp_path / "public"
        _write(public / "LICENSE", "MIT\n")
        for _ in range(2):
            publish_pipeline(publish_dir=public, base_dir=project)
            assert (public / "LICENSE").read_text(encoding="utf-8") == "MIT\n"
        assert not (public / ".chartbook-publish").exists()

    def test_a_publish_cut_short_is_known_by_the_next(self, tmp_path, monkeypatch):
        from chartbook import publish

        project = _project_with_every_kind(tmp_path)
        staged = project / "_output" / "to_be_published"

        def stop(*args, **kwargs):
            raise OSError("cut short")

        monkeypatch.setattr(publish, "copy_publishable_pipeline_files", stop)
        with pytest.raises(OSError):
            publish.publish_pipeline(publish_dir=staged, base_dir=project)
        _write(staged / "half.txt")
        monkeypatch.undo()
        publish.publish_pipeline(publish_dir=staged, base_dir=project)
        assert not (staged / "half.txt").exists() and (staged / "chartbook.toml").is_file()

    def test_the_reference_and_the_help_say_so(self):
        from pathlib import Path

        from click.testing import CliRunner

        from chartbook.cli import main

        page = (Path(__file__).parent.parent / "docs_src" / "reference" / "cli.md").read_text(encoding="utf-8")
        assert "the next publish into that folder empties it first" in " ".join(page.split())
        shown = " ".join(CliRunner().invoke(main, ["publish", "--help"], terminal_width=200).output.split())
        assert "A folder an earlier publish staged into is emptied first." in shown


class TestAudit28TheStandInDodoNamesNoPathOfThePublishersDisk:
    """The stand-in dodo.py wrote the absolute path of the publisher's dodo.py, and was written
    where the project had none."""

    def test_it_names_the_project_s_dodo_py_as_the_project_does(self, tmp_path):
        from chartbook.publish import publish_pipeline

        project = _project_with_every_kind(tmp_path)
        staged = tmp_path / "staged"
        publish_pipeline(publish_dir=staged, base_dir=project)
        text = (staged / "dodo.py").read_text(encoding="utf-8")
        assert text.startswith("## Contents censored.")
        assert text.rstrip().endswith("See original file here: dodo.py")
        assert str(tmp_path) not in text and str(tmp_path.resolve()) not in text

    def test_none_is_written_where_the_project_has_none_and_the_folder_is_still_known(self, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from chartbook.cli import main

        project = _project_with_every_kind(tmp_path, dodo=False)
        _set_notebook(project, True)
        monkeypatch.chdir(project)
        staged = project / "_output" / "to_be_published"
        assert CliRunner().invoke(main, ["publish"]).exit_code == 0
        assert not (staged / "dodo.py").exists()
        _set_notebook(project, False)
        result = CliRunner().invoke(main, ["publish"])
        assert result.exit_code == 0, result.output
        assert not (staged / "notebooks").exists()

    def test_the_reference_says_so(self):
        from pathlib import Path

        page = (Path(__file__).parent.parent / "docs_src" / "reference" / "cli.md").read_text(encoding="utf-8")
        assert "where the project has a `dodo.py`, a `dodo.py` that stands in for it" in " ".join(page.split())


class TestAudit28ASecondPublishKeepsWhatShareTheFolder:
    """A second publish empties what the first staged, and keeps a .git kept at its top to share it."""

    def test_git_and_cname_stay(self, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from chartbook import publish
        from chartbook.cli import main
        from tests.fixtures import create_pipeline_project

        project = create_pipeline_project(tmp_path / "pipeline")
        monkeypatch.chdir(project)
        out = tmp_path / "out"
        assert CliRunner().invoke(main, ["publish", "--publish-dir", str(out)]).exit_code == 0
        staged = next(p.parent for p in out.rglob(publish.PUBLISH_MARK))
        (staged / ".git").mkdir()
        (staged / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (staged / "CNAME").write_text("example.org\n", encoding="utf-8")
        (staged / "left_over.txt").write_text("old\n", encoding="utf-8")
        assert CliRunner().invoke(main, ["publish", "--publish-dir", str(out)]).exit_code == 0
        assert (staged / ".git" / "HEAD").is_file() and (staged / "CNAME").is_file()
        assert not (staged / "left_over.txt").exists() and (staged / "chartbook.toml").is_file()
