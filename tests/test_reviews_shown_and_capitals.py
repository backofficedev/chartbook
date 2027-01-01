"""Whether a site shows reviews is a setting, and what a person writes in capitals stays so.

``[site] show_reviews`` is the user's or the organization's, for every site they build; ``[project]
show_reviews`` is one pipeline's or one catalog's own. Reviews are shown unless one of them says no,
and then they are in no page and not in the site's ``index.json``. A tag is as it is written.
"""

import json
import subprocess
import sys
from pathlib import Path

import polars as pl
import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import config, hashing, snapshot, units
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.reviews import shown_on_sites
from chartbook.search import search_records, tags_in_other_capitals
from chartbook.writers.react_nav import _humane
from tests.fixtures import create_catalog_project, publish_catalog
from tests.test_writer_react import stand_in_shell

ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def _alone(monkeypatch, tmp_path):
    monkeypatch.delenv(config.SITE_ENV_VARS["show_reviews"], raising=False)


def _settings(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"[site]\n{line}\n", encoding="utf-8", newline="\n")


def _git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *args], cwd=folder, check=True, capture_output=True)


def _project(folder: Path, project_line: str = "", tags: str = '["GDP", "short term funding"]') -> Path:
    (folder / "_data").mkdir(parents=True)
    pl.DataFrame({"date": ["2025-01-01", "2025-01-02"], "value": [1.0, 2.0]}).write_parquet(folder / "_data" / "rates.parquet")
    (folder / "README.md").write_text("# Rates\n", encoding="utf-8")
    (folder / ".gitignore").write_text("docs/\n_docs*/\n_output/\n", encoding="utf-8", newline="\n")
    (folder / "test_it.py").write_text("def test_it():\n    assert True\n", encoding="utf-8")
    (folder / "chartbook.toml").write_text(
        f"""[project]
id = "acme/rates"
name = "Rates"
{project_line}

[dataframes.rates]
path = "./_data/rates.parquet"
date_col = "date"
tags = {tags}

[claims.peak]
body = "The peak is [2.0](#value)."
data = {{ value = 2.0 }}
depends_on = ["dataframe/rates"]

[claims.tested]
body = "It holds."
verified_by = [{{ tool = "pytest", target = "test_it.py::test_it" }}]
""",
        encoding="utf-8", newline="\n",
    )
    return folder


def _review(folder: Path, asset: str, by: str) -> None:
    result = CliRunner().invoke(main, ["review", "add", asset, "--scope", "method", "--verdict", "approved", "--set", f"reviewer={by}", "--project-dir", str(folder)])
    assert result.exit_code == 0, result.output


def _said_in(site: Path, *words: str) -> list:
    """Which of *words* any text file of a site has."""
    texts = [p.read_text(encoding="utf-8", errors="replace") for p in site.rglob("*") if p.suffix in (".js", ".json", ".html", ".md", ".txt")]
    return [word for word in words if any(word in text for text in texts)]


def _shell_data(site: Path) -> dict:
    """What a React site hands its shell (site.js)."""
    text = (site / "site.js").read_text(encoding="utf-8")
    return json.loads(text[text.index("=") + 1:].rstrip().rstrip(";"))


def _build(folder: Path, monkeypatch, *more: str) -> Path:
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f", *more])
    assert result.exit_code == 0, result.output
    return folder / "docs"


# --- the setting --------------------------------------------------------------


def test_reviews_are_shown_unless_something_says_no(tmp_path, monkeypatch):
    user, system = config.get_global_settings_path(), Path(config.get_system_settings_path())
    assert config.get_site_show_reviews() is True
    _settings(system, "show_reviews = false")
    assert config.get_site_show_reviews() is False
    _settings(user, "show_reviews = true")
    assert config.get_site_show_reviews() is True
    monkeypatch.setenv("CHARTBOOK_SITE_SHOW_REVIEWS", "false")
    assert config.get_site_show_reviews() is False
    assert "no reviews (CHARTBOOK_SITE_SHOW_REVIEWS)" in config.describe_site_look()
    monkeypatch.setenv("CHARTBOOK_SITE_SHOW_REVIEWS", "")
    assert config.get_site_show_reviews() is True  # set empty: the default
    # Either says no: neither can turn on what the other turned off
    assert shown_on_sites({"project": {"show_reviews": False}}) is False
    monkeypatch.setenv("CHARTBOOK_SITE_SHOW_REVIEWS", "no")
    assert shown_on_sites({"project": {"show_reviews": True}}) is False


def test_a_value_that_is_neither_is_refused_by_name(tmp_path, monkeypatch):
    _settings(config.get_global_settings_path(), 'show_reviews = "no"')
    with pytest.raises(ValueError, match=r"\[site\] show_reviews must be true or false, with no quotes"):
        config.get_site_show_reviews()
    folder = _project(tmp_path / "rates")
    checked = CliRunner().invoke(main, ["run", "--check", "--project-dir", str(folder)])
    assert "[site] show_reviews: must be true or false" in checked.output, checked.output
    monkeypatch.setenv("CHARTBOOK_SITE_SHOW_REVIEWS", "perhaps")
    with pytest.raises(ValueError, match="CHARTBOOK_SITE_SHOW_REVIEWS=perhaps is not true or false"):
        config.get_site_show_reviews()
    # The organization's fault stops no one's build
    monkeypatch.delenv("CHARTBOOK_SITE_SHOW_REVIEWS")
    config.get_global_settings_path().unlink()
    _settings(Path(config.get_system_settings_path()), 'show_reviews = "no"')
    with pytest.warns(UserWarning, match="It is ignored"):
        assert config.get_site_show_reviews() is True


def test_the_settings_table_put_in_a_project_says_where_the_line_goes(tmp_path, monkeypatch):
    folder = _project(tmp_path / "rates")
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(text + "\n[site]\nshow_reviews = false\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 1 and "For this project alone, write show_reviews under [project]" in " ".join(result.output.split())


# --- the sites ----------------------------------------------------------------


@pytest.mark.parametrize("by", ["project", "settings"])
def test_a_pipelines_site_shows_its_reviews_or_holds_none(tmp_path, monkeypatch, by):
    stand_in_shell(tmp_path, monkeypatch)
    folder = _project(tmp_path / "rates")
    _review(folder, "claim/peak", "Maya Example")
    site = _build(folder, monkeypatch)
    assert _said_in(site, "Maya Example") and '"kind": "Review"' in (site / "index.json").read_text(encoding="utf-8")
    if by == "project":
        text = (folder / "chartbook.toml").read_text(encoding="utf-8")
        (folder / "chartbook.toml").write_text(text.replace('name = "Rates"\n', 'name = "Rates"\nshow_reviews = false\n', 1), encoding="utf-8", newline="\n")
    else:
        _settings(config.get_global_settings_path(), "show_reviews = false")
    site = _build(folder, monkeypatch, "--incremental")
    assert _said_in(site, "Maya Example", "acme/rates:review/") == []
    # The file in git is as it was, and the audit reads it
    assert "Maya Example" in (folder / "reviews" / "peak.toml").read_text(encoding="utf-8")
    assert "reviewed by Maya Example" in CliRunner().invoke(main, ["audit", "claim/peak", "--project-dir", str(folder)]).output


def test_a_catalog_shows_the_reviews_of_the_pipelines_that_do_not_say_no(tmp_path, monkeypatch):
    """As the newest snapshot of each says: an older one, made when reviews were shown, has a site too."""
    stand_in_shell(tmp_path, monkeypatch)
    root = create_catalog_project(tmp_path.resolve() / "cat")
    (root / ".gitignore").write_text("docs/\n_docs*/\n", encoding="utf-8", newline="\n")
    folders = {name: root / "pipelines" / name for name in ("pipeline_a", "pipeline_b")}
    for name, folder in folders.items():
        _review(folder, "dataframe/dataframe_0", f"Reviewer of {name}")
    _git(root, "init", "--quiet", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "--quiet", "-m", "One")
    for folder in folders.values():
        snapshot.make(folder)
    publish_catalog(root)
    site = _build(root, monkeypatch, "--all-versions")
    assert _said_in(site, "Reviewer of pipeline_a", "Reviewer of pipeline_b") == ["Reviewer of pipeline_a", "Reviewer of pipeline_b"]

    toml = folders["pipeline_a"] / "chartbook.toml"
    manifest = tomli.loads(toml.read_text(encoding="utf-8"))
    manifest["project"]["show_reviews"] = False
    toml.write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    _git(root, "add", "-A")
    _git(root, "commit", "--quiet", "-m", "Two")
    snapshot.make(folders["pipeline_a"])
    site = _build(root, monkeypatch, "--all-versions")
    assert _said_in(site, "Reviewer of pipeline_a", "Reviewer of pipeline_b") == ["Reviewer of pipeline_b"]

    # The catalog's own no, in its catalog.toml, is of every pipeline and every version in it
    catalog = root / "catalog.toml"
    manifest = tomli.loads(catalog.read_text(encoding="utf-8"))
    manifest.setdefault("project", {})["show_reviews"] = False
    catalog.write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    assert _said_in(_build(root, monkeypatch, "--all-versions"), "Reviewer of pipeline_a", "Reviewer of pipeline_b") == []


@pytest.mark.parametrize("by", ["project", "settings"])
def test_a_react_site_is_told_whether_it_shows_reviews(tmp_path, monkeypatch, by):
    """Its pages say "Not reviewed" of an asset with no review: not where the reviews are left out, which is not to have none."""
    stand_in_shell(tmp_path, monkeypatch)
    monkeypatch.setenv(config.SITE_ENV_VARS["writer"], "react")
    monkeypatch.delenv(config.SITE_ENV_VARS["theme"], raising=False)
    folder = _project(tmp_path / "rates")
    _review(folder, "claim/peak", "Maya Example")
    said = _shell_data(_build(folder, monkeypatch))
    assert said["reviews_shown"] is True
    assert [review["fields"]["reviewer"] for r in said["records"] if r["id"] == "acme/rates:claim/peak" for review in r["reviews"]] == ["Maya Example"]
    if by == "project":
        text = (folder / "chartbook.toml").read_text(encoding="utf-8")
        (folder / "chartbook.toml").write_text(text.replace('name = "Rates"\n', 'name = "Rates"\nshow_reviews = false\n', 1), encoding="utf-8", newline="\n")
    else:
        _settings(config.get_global_settings_path(), "show_reviews = false")
    said = _shell_data(_build(folder, monkeypatch))
    assert said["reviews_shown"] is False
    assert not any(r.get("reviews") for r in said["records"])


def test_a_react_catalog_is_told_which_pipeline_shows_no_reviews(tmp_path, monkeypatch):
    stand_in_shell(tmp_path, monkeypatch)
    monkeypatch.setenv(config.SITE_ENV_VARS["writer"], "react")
    monkeypatch.delenv(config.SITE_ENV_VARS["theme"], raising=False)
    root = create_catalog_project(tmp_path.resolve() / "cat")
    (root / ".gitignore").write_text("docs/\n_docs*/\n", encoding="utf-8", newline="\n")
    folders = {name: root / "pipelines" / name for name in ("pipeline_a", "pipeline_b")}
    toml = folders["pipeline_a"] / "chartbook.toml"
    manifest = tomli.loads(toml.read_text(encoding="utf-8"))
    manifest["project"]["show_reviews"] = False
    toml.write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    for name, folder in folders.items():
        _review(folder, "dataframe/dataframe_0", f"Reviewer of {name}")
    _git(root, "init", "--quiet", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "--quiet", "-m", "One")
    for folder in folders.values():
        snapshot.make(folder)
    publish_catalog(root)
    said = _shell_data(_build(root, monkeypatch))
    # The catalog shows reviews, and says of which pipeline it shows none: there, nothing is said of an asset's reviews
    assert said["reviews_shown"] is True
    assert {r["id"].split("/")[-1]: r.get("show_reviews") for r in said["records"] if r["kind"] == "Pipeline"} == {"pipeline_a": False, "pipeline_b": None}
    reviewed = {r["id"].split("/")[-1].split(":")[0] for r in said["records"] if r.get("reviews")}
    assert reviewed == {"pipeline_b"}
    # The catalog's own no is of every pipeline in it
    catalog = root / "catalog.toml"
    manifest = tomli.loads(catalog.read_text(encoding="utf-8"))
    manifest.setdefault("project", {})["show_reviews"] = False
    catalog.write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    assert _shell_data(_build(root, monkeypatch))["reviews_shown"] is False


def test_what_publish_stages_shows_its_reviews(tmp_path, monkeypatch):
    """The loader's empty ``reviews = []`` was written out, and read as "there are none"."""
    stand_in_shell(tmp_path, monkeypatch)
    folder = _project(tmp_path / "rates")
    _review(folder, "claim/peak", "Maya Example")
    _review(folder, "claim/tested", "Sam Example")
    result = CliRunner().invoke(main, ["publish", "--project-dir", str(folder), "--publish-dir", str(tmp_path / "out")])
    assert result.exit_code == 0, result.output
    assert "The reviews of claim/tested are not staged" in result.output
    staged = tmp_path / "out" / "acme/rates"
    assert not (staged / "reviews" / "tested.toml").exists()
    records = json.loads((_build(staged, monkeypatch) / "index.json").read_text(encoding="utf-8"))["records"]
    assert [(r["asset"], r["current"], r["fields"]["reviewer"]) for r in records if r["kind"] == "Review"] == [("acme/rates:claim/peak", True, "Maya Example")]
    # Where they are not to be shown, they are not handed on
    _settings(config.get_global_settings_path(), "show_reviews = false")
    result = CliRunner().invoke(main, ["publish", "--project-dir", str(folder), "--publish-dir", str(tmp_path / "out")])
    assert result.exit_code == 0 and not (staged / "reviews").exists(), result.output


# --- capitals -----------------------------------------------------------------


def test_a_tag_is_as_it_is_written(tmp_path):
    folder = _project(tmp_path / "rates")
    entry = load_manifest(folder)["dataframes"]["rates"]
    assert entry["tags"] == ["GDP", "short term funding"]
    # Its capitals are no part of how the asset is made: a review of it holds
    other = _project(tmp_path / "other", tags='["Gdp", "Short Term Funding"]')
    assert hashing.hash_asset_spec("dataframe", entry, folder) == hashing.hash_asset_spec("dataframe", load_manifest(other)["dataframes"]["rates"], other)


def test_the_check_says_two_tags_that_differ_only_in_capitals(tmp_path):
    folder = _project(tmp_path / "rates", tags='["GDP", "Gdp"]')
    said = CliRunner().invoke(main, ["run", "--check", "--project-dir", str(folder)]).output
    assert "the tags 'GDP' (dataframe/rates) and 'Gdp' (dataframe/rates) differ only in their capitals" in said, said
    fine = _project(tmp_path / "fine")
    assert "differ only in" not in CliRunner().invoke(main, ["run", "--check", "--project-dir", str(fine)]).output


def test_a_search_by_tag_tells_capitals_apart_and_says_so(tmp_path):
    records = [{"kind": "Chart", "id": "a:chart/x", "name": "X", "tags": ["GDP"]}, {"kind": "Chart", "id": "a:chart/y", "name": "Y", "tags": ["Gdp"]}]
    assert [r["id"] for r in search_records(records, tags=["GDP"])["items"]] == ["a:chart/x"]
    assert tags_in_other_capitals(records, ["gdp", "Gdp", "none"]) == {"gdp": ["GDP", "Gdp"], "Gdp": ["GDP"]}
    folder = _project(tmp_path / "rates")
    said = CliRunner().invoke(main, ["search", "--tag", "gdp", "--project-dir", str(folder)]).output
    assert "No asset has the tag 'gdp'. There is 'GDP'" in said
    # The words of a search are read in any capitals, as before
    assert "acme/rates:dataframe/rates" in CliRunner().invoke(main, ["search", "gdp", "--project-dir", str(folder)]).output


def test_units_that_differ_in_capitals_are_not_one_unit():
    assert units.convert(5, "MW", "MW") == 5
    with pytest.raises(units.UnitError, match="differ in their capitals"):
        units.convert(5, "MW", "mW")
    assert units.convert(1, "MWh", "kWh") == 1000 and units.convert(1, "mwh", "kWh") == 1000
    assert units.parse_unit("mWh").custom  # a milliwatt-hour is not a megawatt-hour


def test_a_folders_name_keeps_its_capitals():
    assert _humane("GDP_notes/US-data") == "GDP notes / US data"
    assert _humane("notes") == "Notes"


def test_a_sphinx_sites_tag_pages_take_one_spelling_of_a_tag():
    """ABlog names a tag's page in small letters: the charts of `GDP` and of `Gdp` would each write category/gdp.html."""
    from chartbook.writers.sphinx import SphinxWriter

    def chart(name, *tags):
        return {"kind": "Chart", "id": f"a/b:chart/{name}", "pipeline": "a/b", "ref": {"kind": "chart", "name": name}, "tags": list(tags), "inputs": []}

    writer = SphinxWriter({"records": [chart("x", "GDP"), chart("y", "GDP", "Rates"), chart("z", "Gdp")]})
    assert writer._tag_pages(["Gdp", "Rates"]) == ["GDP", "Rates"]
    assert writer._tag_pages(["GDP", "Gdp"]) == ["GDP"]
    assert 'category: "GDP"' in writer._chart_hub_front_matter(chart("z", "Gdp"))


def test_a_search_names_the_other_spelling_beside_what_it_found():
    from chartbook.search import tags_in_other_capitals

    records = [{"tags": ["GDP"]}, {"tags": ["Gdp"]}]
    assert tags_in_other_capitals(records, ["GDP"]) == {"GDP": ["Gdp"]}
    assert tags_in_other_capitals(records, ["GDP", "Gdp"]) == {}
