"""A build replaces what a build wrote in a site, and leaves what a person put there."""

import re

import pytest
from click.testing import CliRunner

from chartbook import incremental
from chartbook.cli import main

THEIRS = ("notes.md", "robots.txt", "paper/paper.pdf", "assets/mine.css", "_static/mine.css", "cb/mine.html")


def _project(folder, name="acme/x"):
    folder.mkdir()
    (folder / "chartbook.toml").write_text(
        f'[project]\nid = "{name}"\nname = "X"\n\n[dataframes.a]\npath = "a.csv"\n\n'
        '[dataframes.old]\npath = "old.csv"\n', encoding="utf-8", newline="\n",
    )
    (folder / "README.md").write_text("# X\n", encoding="utf-8", newline="\n")
    for file in ("a.csv", "old.csv"):
        (folder / file).write_text("i,v\n1,2\n", encoding="utf-8", newline="\n")
    return folder


def _build(folder, *words, input=None):
    return CliRunner().invoke(main, ["docs", "build", "--project-dir", str(folder), *words], input=input)


def _files(site):
    return {p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()} - set(THEIRS)


@pytest.mark.parametrize("writer", ["react", "sphinx", "mkdocs"])
@pytest.mark.parametrize("words", [(), ("--incremental",)])
def test_a_file_a_person_put_in_the_site_stays(tmp_path, writer, words, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", writer)
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", {"react": "mono", "sphinx": "classic", "mkdocs": "material"}[writer])
    if writer == "mkdocs":
        pytest.importorskip("mkdocs")
        if words:
            pytest.skip("an incremental build is Sphinx's or React's")
    folder = _project(tmp_path / "x")
    site = folder / "docs"
    first = _build(folder, str(site), *words)
    assert first.exit_code == 0, first.output
    assert incremental.files_of_a_person(site) == []  # every file of the build is on its list
    for name in THEIRS:
        (site / name).parent.mkdir(parents=True, exist_ok=True)
        (site / name).write_text("mine", encoding="utf-8")
    made = _files(site)
    manifest = folder / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").split("[dataframes.old]")[0], encoding="utf-8", newline="\n")
    for _ in range(2):
        again = _build(folder, str(site), *words)
        assert again.exit_code == 0 and "Replace it?" not in again.output, again.output
        assert "Kept in" in again.output and "not written by ChartBook" in again.output
        assert all((site / name).read_text(encoding="utf-8") == "mine" for name in THEIRS)
    # Nothing of an earlier build is left because it was taken for a person's
    assert not any(re.search(r"\bold\b", name) for name in _files(site)), _files(site) - made
    assert sorted(p.as_posix() for p in incremental.files_of_a_person(site)) == sorted(THEIRS)


def test_a_site_of_another_project_is_asked_about(tmp_path):
    one, two = _project(tmp_path / "one", "acme/one"), _project(tmp_path / "two", "acme/two")
    site = one / "docs"
    assert _build(one, str(site)).exit_code == 0
    before = (site / incremental.SITE_LIST).read_bytes()
    nobody = _build(two, str(site))
    assert nobody.exit_code == 1, nobody.output
    assert "the site of another project, acme/one" in nobody.output and "Add -f to replace it" in nobody.output
    assert _build(two, str(site), input="n\n").exit_code == 0 and (site / incremental.SITE_LIST).read_bytes() == before
    assert _build(two, str(site), "-f").exit_code == 0
    assert incremental.read_site_list(site)[0] == "acme/two"


def test_a_site_with_no_list_is_asked_about_once(tmp_path):
    """As 0.8.0 left one: whose files are whose is not known."""
    folder = _project(tmp_path / "x")
    site = folder / "docs"
    assert _build(folder, str(site)).exit_code == 0
    (site / incremental.SITE_LIST).rename(tmp_path / "elsewhere")
    asked = _build(folder, str(site), input="n\n")
    assert asked.exit_code == 0 and re.search(r"an earlier version of ChartBook built", asked.output), asked.output
    assert _build(folder, str(site), input="y\n").exit_code == 0
    assert _build(folder, str(site)).exit_code == 0


def test_a_file_whose_place_a_page_takes_is_said(tmp_path):
    folder = _project(tmp_path / "x")
    site = folder / "docs"
    assert _build(folder, str(site)).exit_code == 0
    listed = (site / incremental.SITE_LIST).read_text(encoding="utf-8")
    (site / incremental.SITE_LIST).write_text(listed.replace("\nindex.html\n", "\n"), encoding="utf-8", newline="\n")
    again = _build(folder, str(site))
    assert again.exit_code == 0 and "replaced in" in again.output and "index.html" in again.output, again.output
