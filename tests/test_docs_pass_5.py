"""Found by the fifth docs pass (2026-12-05): a pipeline with no README snapshotted with no word,
and its version then had no site in any catalog and no `get-docs` page."""

from chartbook import snapshot

def test_a_pipeline_without_a_readme_is_said(tmp_path):
    (tmp_path / "chartbook.toml").write_text('[project]\nid = "p"\nname = "P"\n', encoding="utf-8")
    said = snapshot.readme_missing(tmp_path)
    assert said and "README.md" in said and "no site in a catalog" in said
    (tmp_path / "README.md").write_text("# P\n", encoding="utf-8")
    assert snapshot.readme_missing(tmp_path) is None

def test_the_readme_the_manifest_names_is_the_one_looked_for(tmp_path):
    (tmp_path / "chartbook.toml").write_text('[project]\nid = "p"\nname = "P"\nreadme = "docs/intro.md"\n', encoding="utf-8")
    (tmp_path / "README.md").write_text("# P\n", encoding="utf-8")
    assert "docs/intro.md" in snapshot.readme_missing(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "intro.md").write_text("# P\n", encoding="utf-8")
    assert snapshot.readme_missing(tmp_path) is None


def test_a_readme_git_ignores_is_not_kept_and_is_said(tmp_path):
    """Review: the snapshot keeps only what git tracks; a README in .gitignore was not kept, and not said."""
    from tests.test_model_versions import _git

    (tmp_path / "chartbook.toml").write_text('[project]\nid = "p"\nname = "P"\n', encoding="utf-8")
    (tmp_path / "README.md").write_text("# P\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("README.md\n", encoding="utf-8")
    _git(tmp_path, "init", "--quiet", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--quiet", "-m", "i")
    assert "README.md" in snapshot.readme_missing(tmp_path)
