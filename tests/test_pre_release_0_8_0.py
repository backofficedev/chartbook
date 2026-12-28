"""What the last review before 0.8.0 found, by hand, in the catalog, `chartbook publish` and the MkDocs site."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import config, conf_validation, index, publish, snapshot
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.writers.mkdocs import MkDocsWriter
from chartbook.writers.sphinx import SphinxWriter

MANIFEST = """[project]
id = "acme/x"
name = "X"
description = "It."

[charts.pic]
path = "./_output/pic.html"

[notes.open]
path = "./docs_src/open.md"

[notes.priv]
path = "./docs_src/priv.md"
publish = false

[charts.hidden]
path = "./_output/hidden.html"
docs_path = "./docs_src/hidden.md"
publish = false

[claims.peak]
name = "The peak"
body = "It peaked."
data_path = "./claims/peak.toml"

[tables.t]
name = "A table"
path = "./tables/t.csv"
key_col = "k"

[notebooks.nb]
path = "./_output/nb.ipynb"
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def project(tmp_path, monkeypatch):
    folder = tmp_path / "x"
    _write(folder / "chartbook.toml", MANIFEST)
    _write(folder / "README.md", "# X\n")
    for name in ("open", "priv", "hidden"):
        _write(folder / "docs_src" / f"{name}.md", f"# {name}\n\nText.\n")
    for name in ("pic", "hidden"):
        _write(folder / "_output" / f"{name}.html", "<html><body>c</body></html>")
    _write(folder / "claims" / "peak.toml", "v = 1\n")
    _write(folder / "tables" / "t.csv", "k,v\na,1\n")
    cell = {"cell_type": "markdown", "metadata": {}, "source": "# N\n\nsee [c](cb:chart/pic)", "id": "a"}
    _write(folder / "_output" / "nb.ipynb", json.dumps({"cells": [cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}))
    for words in (["init", "-q"], ["add", "-A"], ["-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "x"]):
        subprocess.run(["git", *words], cwd=folder, check=True)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    return folder


def test_a_private_note_does_not_stop_a_versions_site(project, tmp_path, monkeypatch):
    """`Missing source files referenced in chartbook.toml: its docs_src/priv.md is not there`, and the whole
    pipeline had no site in any catalog: what is private is left out of a version's folder, and was asked for."""
    snapshot.make(project)
    laid = tmp_path / "laid"
    snapshot.materialize(snapshot.history(project)[-1], laid, published_only=True)
    assert not (laid / "docs_src" / "priv.md").exists() and not (laid / "docs_src" / "hidden.md").exists()
    manifest = load_manifest(base_dir=laid)
    assert {found.file_type for found in conf_validation.validate_source_files(manifest, laid)} >= {"note", "chart_docs"}
    monkeypatch.setenv(config.PUBLISHED_ONLY_ENV_VAR, "1")
    assert conf_validation.validate_source_files(manifest, laid) == []


@pytest.mark.parametrize("gone, said", [("_output/nb.ipynb", "[notebooks.nb]"), ("docs_src/open.md", "[notes.open]")])
def test_publish_refuses_what_is_not_there_of_any_kind(project, tmp_path, gone, said):
    (project / gone).unlink()
    assert publish.unbuilt_outputs(load_manifest(base_dir=project)) == [said]
    result = CliRunner().invoke(main, ["publish", "--project-dir", str(project), "--publish-dir", str(tmp_path / "out")])
    assert result.exit_code != 0 and said in result.output


def test_catalog_disable_says_which_pipeline_was_meant(project, tmp_path, monkeypatch):
    snapshot.make(project)
    monkeypatch.delenv("CHARTBOOK_STORE")
    catalog = tmp_path / "catalog.toml"
    _write(catalog, f'[catalog]\ntitle = "C"\n\n[stores.one]\nurl = "{(tmp_path / "store").as_posix()}"\n')
    before = catalog.read_text(encoding="utf-8")

    def say(*words):
        return CliRunner().invoke(main, ["catalog", *words, "--catalog", str(catalog)])

    for name in ("x", "Acme/x"):
        wrong = say("disable", name)
        assert wrong.exit_code == 1 and "chartbook catalog disable acme/x" in wrong.output, wrong.output
    assert catalog.read_text(encoding="utf-8") == before
    unknown = say("disable", "acme/other")
    assert unknown.exit_code == 0 and "hides nothing now" in unknown.output
    right = say("disable", "acme/x")
    assert right.exit_code == 0 and "hides nothing" not in right.output
    assert "acme/x is in the catalog now" in say("enable", "acme/x").output
    assert "acme/x is in the catalog already." in say("enable", "acme/x").output


def test_a_mkdocs_site_lists_tables_and_claims_and_links_from_a_notebook(project):
    writer = MkDocsWriter(index.build_index(load_manifest(base_dir=project)), theme="pipeline")
    nav = {heading: pages for entry in writer.config("X")["nav"] for heading, pages in entry.items()}
    assert [list(one) for one in nav["Tables"]] == [["A table"]] and [list(one) for one in nav["Claims"]] == [["The peak"]]
    front = writer.pipeline_page("acme/x")
    assert "## Tables" in front and "## Claims" in front
    cell = writer.rewrite_cb("see [c](cb:chart/pic)", "cb/notebooks/acme--x/nb.ipynb", "acme/x")
    assert ".html" in cell and ".md" not in cell
    assert ".md" in writer.rewrite_cb("see [c](cb:chart/pic)", "index.md", "acme/x")


@pytest.mark.parametrize("writer_class", [SphinxWriter, MkDocsWriter])
def test_a_chart_with_no_name_is_titled_by_its_key(project, writer_class):
    built = index.build_index(load_manifest(base_dir=project))
    chart = next(r for r in built["records"] if r["id"] == "acme/x:chart/pic")
    assert "# Chart: pic" in writer_class(built, theme="pipeline").page(chart)


@pytest.mark.parametrize("name, pattern", [("claims/a.toml", "claims/**/*.toml"), ("a.toml", "**/*.toml"), ("claims/b/c/a.toml", "./claims/**/a.toml")])
def test_what_an_included_file_keeps_private_is_known_by_the_manifests_own_patterns(tmp_path, name, pattern):
    """`**` stands for no folder too: the claims of `claims/a.toml` were taken for public ones."""
    (tmp_path / "chartbook.toml").write_text(f'[project]\nid = "acme/a"\nincludes = ["{pattern}"]\n', encoding="utf-8", newline="\n")
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / name).write_text('[claims.secret]\nbody_path = "secret.md"\npublish = false\n', encoding="utf-8", newline="\n")
    names, documents = snapshot._unpublished_in_documents({one: tmp_path / one for one in ("chartbook.toml", name, "secret.md")})
    assert "claim/secret" in names and documents == {"secret.md"}


@pytest.mark.parametrize("name", ["chartbook.toml", "claims.toml"])
def test_a_snapshot_whose_private_entries_cannot_be_told_is_not_laid_out_for_a_site(tmp_path, name):
    """A file that says what is private and cannot be read was taken to say that nothing is."""
    manifest = tmp_path / "chartbook.toml"
    manifest.write_text('[project]\nid = "acme/a"\nincludes = ["claims.toml"]\n', encoding="utf-8", newline="\n")
    (tmp_path / "claims.toml").write_text('[claims.secret]\nbody_path = "secret.md"\npublish = false\n', encoding="utf-8", newline="\n")
    kept = {one: tmp_path / one for one in ("chartbook.toml", "claims.toml", "secret.md")}
    names, documents = snapshot._unpublished_in_documents(kept)
    assert "claim/secret" in names and documents == {"secret.md"}
    kept[name].write_text("[claims.secret\n", encoding="utf-8", newline="\n")
    with pytest.raises(snapshot.SnapshotError, match=f"{name} cannot be read, so what it does not publish is not known"):
        snapshot._unpublished_in_documents(kept)
