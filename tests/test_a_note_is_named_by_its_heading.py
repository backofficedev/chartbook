"""A note with no ``name`` goes by its first heading, as a notebook does, in every list: it was shown by its key."""

from __future__ import annotations

import json
import subprocess

import pytest
from click.testing import CliRunner

from chartbook import hashing, index
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.utils import name_of_page

MANIFEST = """\
[project]
id = "acme/notes"
name = "Notes"

[notes.outlook]
path = "notes/outlook.md"

[notes.named]
path = "notes/named.md"
name = "By its entry"

[notes.plain]
path = "notes/plain.md"

[notebooks.look]
path = "notes/look.ipynb"
"""


@pytest.fixture()
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    home = tmp_path / "p"
    (home / "notes").mkdir(parents=True)
    title = "# The **Outlook** for [rates](https://example.org) & `spreads` #\n"
    pages = {
        "chartbook.toml": MANIFEST,
        "README.md": "# Notes\n",
        "notes/outlook.md": f"---\ndate: 2026-01-01\n---\n\n```python\n# a comment\n```\n\n{title}\nText.\n",
        "notes/named.md": "# Another heading\n",
        "notes/plain.md": "No heading.\n\n## One of the second level\n",
        "notes/look.ipynb": json.dumps({"cells": [{"cell_type": "markdown", "metadata": {}, "source": [title]}], "metadata": {}, "nbformat": 4, "nbformat_minor": 4}),
    }
    for name, text in pages.items():
        (home / name).write_text(text, encoding="utf-8", newline="\n")
    monkeypatch.chdir(home)
    return home


WANTED = {"note/outlook": "The Outlook for rates & spreads", "note/named": "By its entry", "note/plain": None, "notebook/look": "The Outlook for rates & spreads"}


def test_a_note_and_a_notebook_take_their_name_from_the_same_heading(project):
    records = {one["id"].partition(":")[2]: one.get("name") for one in index.build_index(load_manifest(project))["records"] if ":" in one["id"]}
    assert records == WANTED


def test_each_list_says_it(project):
    for words in (["init", "--quiet"], ["add", "-A"], ["-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "--quiet", "-m", "N"]):
        subprocess.run(["git", *words], cwd=project, check=True, capture_output=True)
    assert CliRunner().invoke(main, ["snapshot"]).exit_code == 0

    listed = CliRunner().invoke(main, ["ls"]).output
    assert "The Outlook for rates & spreads" in listed.partition("note/outlook")[2].partition("\n")[0], listed
    notes = json.loads(CliRunner().invoke(main, ["ls", "notes", "--json"]).stdout)["result"]["notes"]
    assert {one["id"].partition(":")[2]: one["name"] for one in notes} == {name: said for name, said in WANTED.items() if name.startswith("note/")}
    found = json.loads(CliRunner().invoke(main, ["search", "outlook spreads", "--json"]).stdout)["result"]
    assert "The Outlook for rates & spreads" in json.dumps(found)


def test_a_review_of_a_note_does_not_lapse_for_it(project):
    """The heading is in the text that a review is of already: the hash is the one it was when no name was read."""
    entry = load_manifest(project)["notes"]["outlook"]
    unnamed = {key: value for key, value in entry.items() if key != "name"}
    assert "name" in entry and hashing.hash_asset_spec("note", entry, project) == hashing.hash_asset_spec("note", unnamed, project)
    typed = {key: value for key, value in entry.items() if not key.startswith("_")}
    assert hashing.hash_asset_spec("note", typed, project) != hashing.hash_asset_spec("note", unnamed, project)


def test_a_link_out_of_a_folder_nobody_trusts_is_not_read(project, monkeypatch, tmp_path):
    (tmp_path / "private.md").write_text("# Of another folder\n", encoding="utf-8", newline="\n")
    assert name_of_page(tmp_path / "private.md", project) == "Of another folder"
    monkeypatch.setattr("chartbook.config.untrusted_source", lambda: True)
    assert name_of_page(tmp_path / "private.md", project) is None
    assert name_of_page(project / "notes" / "named.md", project) == "Another heading"
