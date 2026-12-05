"""Path bugs found by the third overnight pass (2026-12-05).

- A folder's derived ID depended on Unicode's form of its name: ``café``
  was ``cafe`` decomposed and ``caf`` composed, one folder, two IDs.
- A snapshot recorded a subdirectory in the disk's form where git's tree
  has the other, so a clone at the same commit was another snapshot.
- ``catalog migrate`` of a catalog in a folder with ``[ ]`` in its name
  found none of its members.
- ``publish`` staged a linked file under its link's target.
"""

import os
import subprocess
import unicodedata
import warnings

import pytest

from chartbook import manifest as manifest_mod
from chartbook import publish, snapshot
from chartbook.identity import _sanitize_component

NFC = unicodedata.normalize("NFC", "café")
NFD = unicodedata.normalize("NFD", "café")


@pytest.mark.parametrize("name, derived", [("café", "cafe"), ("Zürich", "zurich"), ("Crème brûlée", "creme_brulee")])
def test_a_derived_id_is_one_in_both_forms(name, derived):
    assert _sanitize_component(unicodedata.normalize("NFC", name)) == derived
    assert _sanitize_component(unicodedata.normalize("NFD", name)) == derived


def test_the_subdirectory_is_spelled_as_git_spells_it(tmp_path):
    repo = tmp_path / "repo"
    folder = repo / NFC
    folder.mkdir(parents=True)
    (folder / "f.txt").write_text("x", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"], check=True
    )
    prefix = subprocess.run(
        ["git", "-C", str(folder), "rev-parse", "--show-prefix"], capture_output=True, text=True, check=True
    ).stdout.strip().rstrip("/")
    other = NFD if prefix == NFC else NFC
    assert snapshot._as_git_names_it(folder, other) == prefix
    assert snapshot._as_git_names_it(folder, "plain") == "plain"
    assert snapshot._as_git_names_it(folder, "") == ""


def test_members_of_a_catalog_in_a_bracketed_folder_are_found(tmp_path):
    base = tmp_path / "Research [2026]"
    alpha = base / "pipes" / "alpha"
    alpha.mkdir(parents=True)
    (alpha / "chartbook.toml").write_text('[project]\nid = "acme/alpha"\nname = "Alpha"\n', encoding="utf-8")
    for members in (["pipes/alpha"], ["pipes/*"]):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            found = manifest_mod._discover_member_pipelines(members, [], {}, base, "catalog.toml")
        assert "acme/alpha" in found, members
    excluded = manifest_mod._expand_exclude_patterns(["pipes/*"], base)
    assert alpha.resolve() in excluded


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need a privilege on Windows")
def test_publish_stages_a_linked_file_where_the_manifest_says(tmp_path):
    elsewhere = tmp_path / "disk" / "_data"
    elsewhere.mkdir(parents=True)
    (elsewhere / "rates.parquet").write_bytes(b"PAR1")
    (elsewhere / "v2.parquet").write_bytes(b"PAR1")
    proj = tmp_path / "pipe"
    proj.mkdir()
    (proj / "_data").symlink_to(elsewhere, target_is_directory=True)
    (proj / "latest.parquet").symlink_to(elsewhere / "v2.parquet")
    (proj / "README.md").write_text("# Pipe\n", encoding="utf-8")
    (proj / "chartbook.toml").write_text(
        '[project]\nid = "p"\ntitle = "P"\n'
        '[dataframes.rates]\npath = "./_data/rates.parquet"\ndocs = "R"\n'
        '[dataframes.latest]\npath = "./latest.parquet"\ndocs = "L"\n',
        encoding="utf-8",
    )
    out = tmp_path / "out"
    plan = publish.get_pipeline_publishing_plan(manifest_mod.load_manifest(proj), out)
    staged = {dest.relative_to(out).as_posix() for dest in plan.values()}
    assert any(path.endswith("_data/rates.parquet") and "_external" not in path for path in staged), staged
    assert any(path.endswith("/latest.parquet") or path == "latest.parquet" for path in staged), staged
    assert not any("v2.parquet" in path for path in staged), staged
