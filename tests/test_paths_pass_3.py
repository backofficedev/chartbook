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
from chartbook.identity import _sanitize_component, previous_derived_pipeline_id
from chartbook.store import FolderStore

NFC = unicodedata.normalize("NFC", "café")
NFD = unicodedata.normalize("NFD", "café")


@pytest.mark.parametrize("name, derived", [("café", "cafe"), ("Zürich", "zurich"), ("Crème brûlée", "creme_brulee")])
def test_a_derived_id_is_one_in_both_forms(name, derived):
    assert _sanitize_component(unicodedata.normalize("NFC", name)) == derived
    assert _sanitize_component(unicodedata.normalize("NFD", name)) == derived


@pytest.mark.parametrize("committed, typed", [(NFC, NFD), (NFD, NFC)])
def test_the_subdirectory_is_spelled_as_the_tree_spells_it(tmp_path, committed, typed):
    repo = tmp_path / "repo"
    folder = repo / "data" / committed
    folder.mkdir(parents=True)
    (folder / "f.txt").write_text("x", encoding="utf-8")
    git = ["git", "-C", str(repo), "-c", "core.precomposeunicode=false"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"], check=True)
    assert snapshot._as_git_names_it(repo, f"data/{typed}") == f"data/{committed}"
    assert snapshot._as_git_names_it(repo, "plain") == "plain"
    assert snapshot._as_git_names_it(repo, "") == ""
    assert snapshot._as_git_names_it(repo, f"nowhere/{typed}") == f"nowhere/{typed}"
    # A folder not committed yet below one that is: the tree's spelling as far as it goes
    assert snapshot._as_git_names_it(repo, f"data/{typed}/new") == f"data/{committed}/new"


@pytest.mark.parametrize("name, derived", [("straße", "strasse"), ("øre", "ore"), ("Łódź", "lodz"), ("ﬁnance", "finance")])
def test_latin_letters_unicode_does_not_decompose(name, derived):
    assert _sanitize_component(name) == derived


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


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need a privilege on Windows")
def test_publish_stages_both_a_link_and_its_target_when_both_are_declared(tmp_path):
    proj = tmp_path / "pipe"
    (proj / "_data" / "v2").mkdir(parents=True)
    (proj / "_data" / "v2" / "rates.parquet").write_bytes(b"PAR1")
    (proj / "_data" / "latest.parquet").symlink_to(proj / "_data" / "v2" / "rates.parquet")
    (proj / "README.md").write_text("# Pipe\n", encoding="utf-8")
    (proj / "chartbook.toml").write_text(
        '[project]\nid = "p"\ntitle = "P"\n'
        '[dataframes.v2]\npath = "./_data/v2/rates.parquet"\ndocs = "V"\n'
        '[dataframes.latest]\npath = "./_data/latest.parquet"\ndocs = "L"\n',
        encoding="utf-8",
    )
    out = tmp_path / "out"
    plan = publish.get_pipeline_publishing_plan(manifest_mod.load_manifest(proj), out)
    staged = {dest.relative_to(out).as_posix() for dest in plan.values()}
    assert {"_data/v2/rates.parquet", "_data/latest.parquet"} <= {path.split("/", 1)[-1] if path.startswith("p/") else path for path in staged}, staged


def test_publish_places_a_file_declared_through_a_link_to_the_folder(tmp_path):
    real = tmp_path / "real" / "pipe"
    (real / "_data").mkdir(parents=True)
    (real / "_data" / "r.csv").write_text("a\n1\n", encoding="utf-8")
    (real / "README.md").write_text("# Pipe\n", encoding="utf-8")
    if os.name == "nt":
        pytest.skip("symbolic links need a privilege on Windows")
    (tmp_path / "link").symlink_to(tmp_path / "real", target_is_directory=True)
    declared = (tmp_path / "link" / "pipe" / "_data" / "r.csv").as_posix()
    (real / "chartbook.toml").write_text(
        f'[project]\nid = "p"\ntitle = "P"\n[dataframes.r]\npath = "{declared}"\ndocs = "R"\n', encoding="utf-8"
    )
    out = tmp_path / "out"
    plan = publish.get_pipeline_publishing_plan(manifest_mod.load_manifest(real), out)
    staged = {dest.relative_to(out).as_posix() for dest in plan.values()}
    assert any(path.endswith("_data/r.csv") and "_external" not in path for path in staged), staged


def test_previous_derived_pipeline_id_only_when_accented_name_changed(tmp_path):
    cafe = tmp_path / "café"
    cafe.mkdir()
    assert previous_derived_pipeline_id({}, cafe) == "caf"
    assert previous_derived_pipeline_id({"id": "caf"}, cafe) is None

    strasse = tmp_path / "straße"
    strasse.mkdir()
    assert previous_derived_pipeline_id({}, strasse) == "stra_e"

    plain = tmp_path / "plain_name"
    plain.mkdir()
    assert previous_derived_pipeline_id({}, plain) is None


def _init_pipeline_repo(folder, *, explicit_id="", value="1"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "README.md").write_text("# Pipe\n", encoding="utf-8")
    (folder / "_data").mkdir(exist_ok=True)
    (folder / "_data" / "r.csv").write_text(f"a\n{value}\n", encoding="utf-8")
    id_line = f'id = "{explicit_id}"\n' if explicit_id else ""
    (folder / "chartbook.toml").write_text(
        f'[project]\n{id_line}title = "Cafe"\n'
        '[dataframes.r]\npath = "./_data/r.csv"\ndocs = "R"\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    subprocess.run(["git", "-C", str(folder), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
        check=True,
    )


def test_snapshot_warns_when_derived_id_changed_and_store_has_old_id(tmp_path):
    store = FolderStore(tmp_path / "store")
    cafe = tmp_path / "café"
    # First snapshot made under the pre-0.7.0 derived ID ("caf")
    _init_pipeline_repo(cafe, explicit_id="caf", value="1")
    snapshot.make(cafe, store=store)

    # Remove explicit id so 0.7.0 derives "cafe" instead of "caf"
    (cafe / "chartbook.toml").write_text(
        '[project]\ntitle = "Cafe"\n[dataframes.r]\npath = "./_data/r.csv"\ndocs = "R"\n',
        encoding="utf-8",
    )
    (cafe / "_data" / "r.csv").write_text("a\n2\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(cafe), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(cafe), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "drop id"],
        check=True,
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        report = snapshot.make(cafe, store=store)
    assert report.snapshot.pipeline == "cafe"
    messages = [str(w.message) for w in caught]
    assert any('id = "caf"' in m and "caf" in m and "cafe" in m for m in messages), messages

    # Once a snapshot exists under the new ID, a later snapshot does not warn again
    (cafe / "_data" / "r.csv").write_text("a\n3\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(cafe), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(cafe), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "next"],
        check=True,
    )
    with warnings.catch_warnings(record=True) as caught_again:
        warnings.simplefilter("always")
        snapshot.make(cafe, store=store)
    assert not any("derived ID changed" in str(w.message) for w in caught_again)


def test_snapshot_does_not_warn_for_unrelated_repo_with_old_id(tmp_path):
    store = FolderStore(tmp_path / "store")
    other = tmp_path / "caf"
    _init_pipeline_repo(other, value="1")
    snapshot.make(other, store=store)

    cafe = tmp_path / "café"
    _init_pipeline_repo(cafe, value="2")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        snapshot.make(cafe, store=store)
    assert not any("derived ID changed" in str(w.message) for w in caught)
