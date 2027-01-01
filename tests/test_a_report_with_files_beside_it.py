"""An HTML report that keeps its styles, pictures and scripts in a folder beside it, as Quarto and R Markdown write one, is whole wherever ChartBook shows it.

A site has a copy of the one file that is declared, under another name and in a frame that loads nothing from the disk: its
pictures were broken and its styles gone, on every site and in what ``publish`` staged, and nothing said so.
"""

import re
import warnings
from pathlib import Path

import pytest

from tests import sites

pytestmark = pytest.mark.usefixtures("shell_in_other_processes")

REPORT = """<!DOCTYPE html>
<html><head>
<script src="report_files/libs/quarto.js"></script>
<link href="report_files/libs/bootstrap.min.css" rel="stylesheet" id="quarto-bootstrap">
<link rel="next" href="chapter-2.html">
<style>h1 { background: url('report_files/figure-html/back.png') }</style>
</head><body>
<!-- <img src="not/there.png"> -->
<h1 id="one">Résumé</h1>
<img src="report_files/figure-html/fig-1.png" class="img-fluid" width="672">
<img src='report_files/figure-html/fig%202.png' srcset="report_files/figure-html/fig-1.png 1x, report_files/figure-html/fig%202.png 2x">
<img src="https://example.com/x.png"><img src="data:image/gif;base64,R0lGODlhAQABAAAAACw="><a href="#one">up</a>
<script>document.title = '<img src="in/a/script.png">';</script>
</body></html>
"""
BESIDE = {
    "libs/quarto.js": b"var quarto = 1;",
    "libs/bootstrap.min.css": b'@import "more.css"; @font-face { src: url("./icons.woff?a1b2") } a { background: url(https://example.com/y.png) } /* styles */',
    "libs/more.css": b"@import url(more.css); b { background: url(../figure-html/more.png) } /* more css */",
    "libs/icons.woff": b"a font", "figure-html/fig-1.png": b"figure one", "figure-html/fig 2.png": b"figure two",
    "figure-html/back.png": b"the back", "figure-html/more.png": b"one more",
}


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "p"
    sites.put(folder, "out/report.html", REPORT)
    for name, content in BESIDE.items():
        sites.put(folder, f"out/report_files/{name}", content)
    sites.put(folder, "README.md", "# A pipeline\n")
    sites.put(folder, ".gitignore", "docs/\n_docs*/\n")
    sites.put(folder, "chartbook.toml", (
        '[project]\nid = "acme/report"\nname = "Report"\n[scripts]\nbuild = "echo built"\n'
        '[charts.report]\ndepends_on = []\nname = "Report"\npath = "out/report.html"\n[tables.report]\nname = "Report"\npath = "out/report.html"\n'
    ))
    sites.commit(folder)
    return folder


@pytest.mark.parametrize("writer", sites.WRITERS)
def test_every_copy_in_a_site_has_them(writer, project, tmp_path):
    site = tmp_path / "site"
    sites.chartbook(project, f"docs build -f {site}", writer)
    copies = [path for path in site.rglob("*.html") if "Résumé" in path.read_text(encoding="utf-8")]
    assert len(copies) >= 2
    for copy in copies:
        text = copy.read_text(encoding="utf-8")
        within = sites.everything_in(copy.read_bytes())
        scripts = b"".join(path.read_bytes() for path in copy.parent.rglob("*.js"))  # React keeps a script beside the charts that share it
        for name, content in BESIDE.items():
            assert content[-11:] in within + scripts, f"{copy.relative_to(site)} is without {name}"
        named = re.findall(r"""(?:src|href)\s*=\s*["'](?!data:|https:|#)([^"']+)""", re.sub(r"(?s)<!--.*?-->|<script>.*?</script>", "", text))
        assert [name for name in named if name != "chapter-2.html" and not (copy.parent / name).is_file()] == []
        assert 'src="in/a/script.png"' in text and 'src="not/there.png"' in text and "https://example.com/x.png" in text


def test_publish_stages_them_where_the_report_names_them(project, tmp_path):
    sites.chartbook(project, f"publish --publish-dir {tmp_path / 'staged'}", "react")
    report = next((tmp_path / "staged").rglob("report.html"))
    for name, content in BESIDE.items():
        assert (report.parent / "report_files" / name).read_bytes() == content


def _said(folder: Path) -> str:
    with warnings.catch_warnings(record=True) as said:
        warnings.simplefilter("always")
        printed = sites.chartbook(folder, "run --check", "react")
    return printed + "\n".join(str(one.message) for one in said)


def test_check_says_that_a_catalog_has_none_of_them_and_which_are_not_there(project):
    said = _said(project)
    assert "shows 7 files beside it" in said and "embed-resources: true" in said
    (project / "out/report_files/figure-html/fig-1.png").unlink()
    assert "shows report_files/figure-html/fig-1.png, which is not there" in _said(project)
    sites.put(project, "out/report.html", "<p>one file</p>")
    said = _said(project)
    assert "beside it" not in said and "is not there" not in said


def test_nothing_from_outside_the_project_goes_in(project, tmp_path):
    sites.put(tmp_path, "secret.png", b"a secret")
    sites.put(tmp_path, "secret.css", b"/* a secret */")
    sites.put(project, "out/report.html", f'<link rel="stylesheet" href="../../secret.css"><img src="../../secret.png"><img src="{tmp_path.as_posix()}/secret.png"><p>Résumé</p>')
    sites.chartbook(project, f"docs build -f {tmp_path / 'site'}", "mkdocs")
    assert not [path for path in (tmp_path / "site").rglob("*.html") if b"a secret" in sites.everything_in(path.read_bytes())]


def test_a_large_chart_and_a_table_that_name_no_file_are_told_so_at_once():
    """Each was read tag by tag in every build, a fifth of a second for four megabytes: a site of sixty of them took six times as long."""
    import time

    from chartbook.sitefiles import _FilesOfAPage, _may_name_a_file

    chart = b"<html><body><div></div><script>" + b'var x = ["src=", "a<b"];' * 160_000 + b"</script></body></html>"
    table = b"<style>td { background: #fff }</style><table>" + b'<tr><td class="x">1.23</td></tr><!-- src="x" -->\n' * 80_000 + b"</table>"
    began = time.process_time()
    assert not _may_name_a_file(chart) and not _may_name_a_file(table)
    _FilesOfAPage(Path("a.html"), None).with_files("<style>" + "/* " * 40_000 + "</style>")  # a comment that is never closed
    assert time.process_time() - began < 1
    for named in ('<IMG SRC="a.png">', "<script src=a.js></script><link rel=stylesheet href=a.css>", "<style>p { background: url(a.png) }</style>",
                  "<!-- x --><style>@import 'a.css';</style>", '<td background = "a.png">', "<!-- never closed <img src=a.png>", REPORT):
        assert _may_name_a_file(named.encode("utf-8")), named
