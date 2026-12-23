"""MkDocs writer bugs found by the third overnight pass (2026-12-05), each by trying it.

- Material sets a nav title in every page as HTML, unescaped: a chart named ``Spread <!-- draft`` commented out
  the rest of every page.
- A chart page's "Sources:" line was not escaped (the Sphinx one is).
- The front page's links to a site page or notebook were not URL-encoded: ``q#a.md`` and ``pct%20x.ipynb`` broke.
- A site page named README.md, which MkDocs takes for its folder's index.md and leaves out, was linked from every page.
- attr_list's braces in a page's first heading were part of its title in the nav.
- ``[site] accent_color`` was said as in use, and used nowhere.
"""

import tomli_w
import yaml
from click.testing import CliRunner

from chartbook import tomlfile
from chartbook.cli import main
from chartbook.writers.mkdocs import _first_heading, _plain_titles
from tests.fixtures import use_site


def _edit(project, change):
    path = project / "chartbook.toml"
    table = tomlfile.read(path)
    change(table)
    path.write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")


def test_nav_titles_are_text():
    nav = [{"Home": "index.md"}, {"Charts": [{"Spread <!-- draft": "cb/x.md"}, {"<b>x</b> & y": "cb/y.md"}]}]
    assert _plain_titles(nav) == [
        {"Home": "index.md"},
        {"Charts": [{"Spread ‹!-- draft": "cb/x.md"}, {"‹b›x‹/b› & y": "cb/y.md"}]},
    ]


def test_a_headings_attributes_are_not_its_title(tmp_path):
    page = tmp_path / "p.md"
    page.write_text("# Sample Page {#intro .lead}\n\nText.\n", encoding="utf-8")
    assert _first_heading(page) == "Sample Page"
    page.write_text("# Method {: #m }\n", encoding="utf-8")
    assert _first_heading(page) == "Method"
    page.write_text("# Sets {a, b}\n", encoding="utf-8")
    assert _first_heading(page) == "Sets"  # as attr_list reads it: its attributes, gone from the heading
    page.write_text("# Empty {}\n", encoding="utf-8")
    assert _first_heading(page) == "Empty {}"


def test_a_mkdocs_site_of_odd_names_and_pages(pipeline_project, monkeypatch):
    use_site(writer="mkdocs")
    monkeypatch.setenv("CHARTBOOK_SITE_ACCENT_COLOR", "#ff0000")
    site = pipeline_project / "site"
    (site / "guide").mkdir(parents=True)
    (site / "q#a.md").write_text("# Odd\n\nText.\n", encoding="utf-8")
    (site / "README.md").write_text("# Read me\n", encoding="utf-8")
    (site / "guide" / "index.md").write_text("# Guide\n", encoding="utf-8")
    (site / "guide" / "README.md").write_text("# Guide readme\n", encoding="utf-8")
    # a page of its own to MkDocs (in a folder of its own: macOS and Windows take readme.md for README.md)
    (site / "other").mkdir()
    (site / "other" / "index.md").write_text("# Other\n", encoding="utf-8")
    (site / "other" / "readme.md").write_text("# Lower readme\n", encoding="utf-8")

    def change(table):
        table["project"]["site_dir"] = "./site/"
        chart = next(iter(table["charts"]))
        table["charts"][chart]["name"] = "Spread </title><!-- draft"
        frame = next(iter(table["dataframes"]))
        table["dataframes"][frame]["sources"] = ["Vendor <!-- legacy"]
    _edit(pipeline_project, change)
    monkeypatch.chdir(pipeline_project)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f", "--keep-build-dirs"])
    assert result.exit_code == 0, result.output
    front = (pipeline_project / "docs" / "index.html").read_text(encoding="utf-8")
    assert "<!-- draft" not in front and "Spread ‹/title›‹!-- draft" in front
    assert "</footer>" in front  # the rest of the page is there
    chart_pages = [p.read_text(encoding="utf-8") for p in (pipeline_project / "docs" / "cb" / "charts").glob("*.html")]
    assert any("Vendor &lt;!-- legacy" in page for page in chart_pages)
    # found by the review: an escaped title was decoded again in <title>, and ended it
    assert not any("</title><!--" in page for page in chart_pages)
    assert not any("Vendor <!-- legacy" in page for page in chart_pages)
    assert "q%23a" in front
    configuration = yaml.safe_load((pipeline_project / "_docs" / "mkdocs.yml").read_text(encoding="utf-8"))
    assert "README" not in yaml.safe_dump(configuration["nav"])
    assert "other/readme.md" in yaml.safe_dump(configuration["nav"])
    assert "_static/chartbook-accent.css" in configuration["extra_css"]
    assert "#ff0000" in (pipeline_project / "docs" / "_static" / "chartbook-accent.css").read_text(encoding="utf-8")
