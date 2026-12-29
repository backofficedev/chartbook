"""`chartbook publish`: a pipeline's publishable files, staged into a directory, from wherever it is run."""

import json
import re
from pathlib import Path

import tomli
import tomli_w
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.publish import publish_pipeline
from tests.fixtures import create_pipeline_project

NOTEBOOK = json.dumps({"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5})


def _project_with_notebooks(root: Path) -> Path:
    """A pipeline with two notebooks, one publishable, one not."""
    project = create_pipeline_project(root / "proj", pipeline_id="rates")
    (project / "notebooks").mkdir()
    for name in ("explore", "scratch"):
        (project / "notebooks" / f"{name}.ipynb").write_text(NOTEBOOK, encoding="utf-8", newline="\n")
    manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
    manifest["notebooks"] = {
        "explore": {"path": "notebooks/explore.ipynb", "description": "Shown.", "publish": True},
        "scratch": {"path": "notebooks/scratch.ipynb", "description": "Kept back.", "publish": False},
    }
    (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    return project


def _is_the_revised_manifest(published: Path, project: Path) -> None:
    """The published chartbook.toml is the manifest as revised for publishing, not the copy."""
    assert published.read_bytes() != (project / "chartbook.toml").read_bytes()
    revised = tomli.loads(published.read_text(encoding="utf-8"))
    assert revised["project"]["name"] == "Test Pipeline"
    assert list(revised["notebooks"]) == ["explore"]
    assert "base_dir" not in revised and "pipeline_base_dir" not in revised
    assert not any(key.startswith("_") for key in revised["dataframes"]["dataframe_0"])


class TestPublishFromAnotherDirectory:
    def test_publish_pipeline_revises_the_manifest_it_copied(self, tmp_path, monkeypatch):
        """Found by a reviewer: the manifest was revised from the working directory, not the
        project, so `chartbook publish --project-dir X` run from a folder with no chartbook.toml
        raised FileNotFoundError after the README, manifest and dodo.py were already staged."""
        project = _project_with_notebooks(tmp_path)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)
        publish_dir = tmp_path / "out"

        publish_pipeline(publish_dir=publish_dir, base_dir=project)

        assert not (elsewhere / "chartbook.toml").exists()
        assert (publish_dir / "README.md").is_file()
        assert not (publish_dir / "dodo.py").exists()  # the project has none to stand in for
        assert (publish_dir / "notebooks" / "explore.ipynb").is_file()
        assert not (publish_dir / "notebooks" / "scratch.ipynb").exists()
        _is_the_revised_manifest(publish_dir / "chartbook.toml", project)
        # Published again after its site was built in it: the site goes, and the domain it is hosted at stays
        (publish_dir / "docs").mkdir()
        for name in ("CNAME", "index.html"):
            (publish_dir / "docs" / name).write_text(name, encoding="utf-8")
        publish_pipeline(publish_dir=publish_dir, base_dir=project)
        assert [entry.name for entry in (publish_dir / "docs").iterdir()] == ["CNAME"]

    def test_what_is_staged_keeps_its_times_and_dead_links_are_said(self, tmp_path):
        """Found by a tester: every dataset of a published site was "updated just now"."""
        import os

        project = _project_with_notebooks(tmp_path)
        (project / "src").mkdir(exist_ok=True)
        (project / "src" / "fit.py").write_text("", encoding="utf-8")
        (project / "README.md").write_text("[the script](src/fit.py) [the book](notebooks/explore.ipynb) [none](nope.py) <https://example.org>\n", encoding="utf-8")
        data = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))["dataframes"]["dataframe_0"]["path"]
        os.utime(project / data, (1_709_290_800, 1_709_290_800))
        out = tmp_path / "staged"
        result = CliRunner().invoke(main, ["publish", "--project-dir", str(project), "--publish-dir", str(out)])
        assert result.exit_code == 0, result.output
        assert int((out / "rates" / data).stat().st_mtime) == 1_709_290_800
        assert "1 link in what is staged names a file that is not, and will not work there:\n  README.md: src/fit.py" in result.output, result.output
        assert re.search(r"\n  1 notebook +explore\n", result.output)

    def test_a_review_of_what_is_not_published_is_not_staged_however_it_names_it(self, tmp_path):
        project = _project_with_notebooks(tmp_path)
        manifest = tomli.loads((project / "chartbook.toml").read_text(encoding="utf-8"))
        manifest["project"]["reviews"] = ["./reviews/shown.toml", "reviews/hidden.toml"]
        (project / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        (project / "reviews").mkdir()
        own = manifest["project"].get("id") or "rates"
        for file, assets in (("shown", ["dataframe/dataframe_0", f"{own}:notebook/scratch"]), ("hidden", ["notebook/scratch", f"{own}:notebook/scratch"])):
            (project / "reviews" / f"{file}.toml").write_text("".join(f'[[review]]\nasset = "{asset}"\n\n' for asset in assets), encoding="utf-8")
        out = tmp_path / "staged"
        publish_pipeline(publish_dir=out, base_dir=project)
        assert [one["asset"] for one in tomli.loads((out / "reviews" / "shown.toml").read_text(encoding="utf-8"))["review"]] == ["dataframe/dataframe_0"]
        # The other file has nothing left in it, and a manifest that named it would be refused
        assert not (out / "reviews" / "hidden.toml").exists()
        assert tomli.loads((out / "chartbook.toml").read_text(encoding="utf-8"))["project"]["reviews"] == ["./reviews/shown.toml"]

    def test_the_command_takes_its_project_dir_from_anywhere(self, tmp_path, monkeypatch):
        project = _project_with_notebooks(tmp_path)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)
        publish_dir = tmp_path / "staged"

        result = CliRunner().invoke(main, ["publish", "--project-dir", str(project), "--publish-dir", str(publish_dir)])

        assert result.exit_code == 0, result.output
        staged = publish_dir / "rates"  # under the pipeline's ID
        assert (staged / "README.md").is_file()
        _is_the_revised_manifest(staged / "chartbook.toml", project)

    def test_the_module_has_no_default_taken_from_the_working_directory(self):
        """A default read at import time was the working directory of whatever imported the
        module; a publish says where its project and its destination are, every time."""
        import inspect

        from chartbook import publish

        assert not hasattr(publish, "BASE_DIR") and not hasattr(publish, "PUBLISH_DIR")
        for function in (publish.revise_published_chartbook_toml, publish.get_pipeline_publishing_plan, publish.create_dodo_file_with_mod_date):
            for name in ("base_dir", "publish_dir"):
                parameter = inspect.signature(function).parameters.get(name)
                assert parameter is None or parameter.default is inspect.Parameter.empty, (function.__name__, name)


def test_a_file_of_a_published_folder_with_an_entry_that_says_publish_false_is_not_staged(tmp_path, monkeypatch):
    """Found by a review: a file declared with ``publish = false`` was staged by the folder, or the glob, of another entry."""
    from click.testing import CliRunner

    from chartbook.cli import main

    entries = {
        "whole": "out/d", "secret": "out/d/secret.txt", "sheets": "out/*.csv", "hidden": "out/hidden.csv", "drafts": "out/drafts", "one": "out/drafts/one/a.txt",
        "some": "out/drafts/some", "scratch": "out/**/*.tmp",
    }
    manifest = "[project]\nid = 'acme/kept'\n" + "".join(
        f"[files.{name}]\npath = '{path}'\n" + ("publish = false\n" if name in ("secret", "hidden", "drafts", "scratch") else "") for name, path in entries.items()
    )
    files = ["out/d/secret.txt", "out/d/open.txt", "out/a.csv", "out/hidden.csv", "out/drafts/b.txt", "out/drafts/one/a.txt", "out/drafts/some/c.txt", "out/drafts/some/c.tmp", "out/d/c.tmp"]
    for name in ("README.md", *files):
        (tmp_path / "p" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "p" / name).write_text("x\n", encoding="utf-8", newline="\n")
    (tmp_path / "p" / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
    monkeypatch.chdir(tmp_path / "p")
    result = CliRunner().invoke(main, ["publish", "--publish-dir", "../staged"])
    assert result.exit_code == 0, result.output
    staged = tmp_path / "staged" / "acme" / "kept"
    # What is private inside a published folder stays; what is declared inside a private folder is published, as it says
    assert [one for one in files if (staged / one).exists()] == ["out/d/open.txt", "out/a.csv", "out/drafts/one/a.txt", "out/drafts/some/c.txt"]
