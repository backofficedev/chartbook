"""A build replaces what a build wrote in a site, and leaves what a person put there."""

import re
import shutil

import pytest
from click.testing import CliRunner

from chartbook import incremental
from chartbook.cli import main
from tests.test_writer_react import stand_in_shell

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
    stand_in_shell(tmp_path, monkeypatch)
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
        assert "Kept in" in again.output and "not on the list of what ChartBook wrote" in again.output
        assert all((site / name).read_text(encoding="utf-8") == "mine" for name in THEIRS)
    # Nothing of an earlier build is left because it was taken for a person's
    assert not any(re.search(r"\bold\b", name) for name in _files(site)), _files(site) - made
    assert sorted(p.as_posix() for p in incremental.files_of_a_person(site)) == sorted(THEIRS)


@pytest.mark.usefixtures("a_person_types")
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
    assert incremental.read_site_list(site)[0] == "acme/two | X"


@pytest.mark.usefixtures("a_person_types")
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
    (site / "index.html").write_text("mine", encoding="utf-8")
    again = _build(folder, str(site))
    assert again.exit_code == 0 and "index.html is now index.html.yours" in again.output, again.output
    assert "Kept in" not in again.output and (site / "index.html.yours").is_file()


def test_a_file_of_a_person_where_a_page_is_to_be_is_renamed(tmp_path, monkeypatch):
    """It was written over, and the build said it was kept; one named as a folder of the site stopped the build half-way."""
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "react")
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "mono")
    stand_in_shell(tmp_path, monkeypatch)
    folder = _project(tmp_path / "x")
    site = folder / "docs"
    assert _build(folder, str(site)).exit_code == 0
    listed = site / incremental.SITE_LIST
    # as if the writer before this one had no such page, and no such folder
    listed.write_text(
        "\n".join(line for line in listed.read_text(encoding="utf-8").splitlines() if line != "site.js" and not line.startswith("assets/")) + "\n",
        encoding="utf-8", newline="\n",
    )
    (site / "site.js").unlink()
    (site / "Site.js").write_text("mine", encoding="utf-8")
    shutil.rmtree(site / "assets")
    (site / "assets").write_text("mine too", encoding="utf-8")
    one_file_for_both = (site / "site.js").exists()  # macOS and Windows
    for _ in range(2):
        built = _build(folder, str(site))
        assert built.exit_code == 0, built.output
    assert (site / "assets.yours").read_text(encoding="utf-8") == "mine too" and (site / "assets").is_dir()
    assert (site / ("Site.js.yours" if one_file_for_both else "Site.js")).read_text(encoding="utf-8") == "mine"
    assert (site / "site.js").read_text(encoding="utf-8") != "mine"


def test_a_page_deeper_down_and_a_linked_folder_are_left_alone(tmp_path):
    site, elsewhere = tmp_path / "docs", tmp_path / "mydata"
    elsewhere.mkdir()
    (site / "notes").mkdir(parents=True)
    incremental.write_site_list(site, tmp_path, ["index.html"])
    (site / "notes" / "index.html").write_text("mine", encoding="utf-8")
    (site / "search.html").write_text('<script src="_static/chartbook-freshness.js">', encoding="utf-8")  # a build's, which its list lost
    (site / "data" / "notebooks").mkdir(parents=True)
    (site / "data" / "notebooks" / "n.js").write_text("a notebook", encoding="utf-8")  # only a build writes there
    try:
        (site / "vendor").symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    moved = incremental.set_aside(site, ["index.html", "notes/index.html", "search.html", "vendor/myst.js", "data/notebooks/n.js"])
    assert {(a.as_posix(), b.as_posix()) for a, b in moved} == {("notes/index.html", "notes/index.html.yours"), ("vendor", "vendor.yours")}
    assert (site / "vendor.yours").is_symlink() and not (site / "vendor").exists()


def test_pages_that_git_left_behind_are_said_to_be_perhaps_a_builds(tmp_path):
    folder = _project(tmp_path / "x")
    assert _build(folder, str(folder / "docs")).exit_code == 0
    (folder / "docs" / "cb").mkdir(exist_ok=True)
    (folder / "docs" / "cb" / "two.html").write_text("old", encoding="utf-8")
    assert "If an earlier build left" in _build(folder, str(folder / "docs")).output


@pytest.mark.parametrize("before, after, asked", [
    ("", "", False), ('name = "X"', 'id = "acme/x"\nname = "X"', False), ('id = "acme/x"\nname = "X"', 'id = "acme/y"\nname = "X"', True), ('id = "acme/x"\nname = "X"', 'name = "X"', False), ('name = "X"', 'name = "Another"', True),
    ('id = "acme/x"', 'id = "acme/y"', True),
])
def test_whose_site_it_is_does_not_hang_on_the_folders_name(tmp_path, before, after, asked):
    sites = []
    for name, said in (("one", before), ("two", after)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "chartbook.toml").write_text(f"[project]\n{said}\n", encoding="utf-8", newline="\n")
        sites.append(tmp_path / name)
    incremental.write_site_list(sites[0] / "docs", sites[0], ["index.html"])
    (sites[0] / "docs" / "index.html").write_text("a page", encoding="utf-8")
    assert bool(incremental.why_ask_before_replacing(sites[0] / "docs", sites[1])) is asked


def test_a_manifest_that_does_not_parse_is_said_before_anyone_is_asked(tmp_path):
    """It asked whether to replace the site of another project, and only a yes led to the comma that was missing."""
    folder = _project(tmp_path / "x")
    assert _build(folder, str(folder / "docs")).exit_code == 0
    page = (folder / "docs" / "index.html").read_bytes()
    manifest = folder / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + "\nbroken = [1\n", encoding="utf-8", newline="\n")
    result = _build(folder, str(folder / "docs"))
    assert result.exit_code == 1 and "is not valid TOML" in result.output and "another project" not in result.output
    assert (folder / "docs" / "index.html").read_bytes() == page
