"""The list of a paper's citations (``claims check-tex --appendix``) says of each asset what ``chartbook audit`` says of it.

The workbook had "—" for what an asset was made from where it was met first under another one, so the order of the
claims decided, and it had no fingerprint and no data for a chart. The paper here cites one asset of every kind a paper
can, its own and another project's, and everything in the list is held against the audit of that one asset.
"""

from __future__ import annotations

import datetime

import openpyxl
import polars as pl
import pytest

from chartbook.audit import audit_assets
from tests.fixtures import kept_out_of_home
from tests.test_claims_lock import _git
from tests.three_pipelines import _text, cli, snapshot

DATES = [datetime.date(2026, month, 1) for month in range(1, 7)]
CURVE = """
[project]
id = "acme/curve"
name = "Curve"

[dataframes.yields]
path = "./_data/yields.parquet"
date_col = "date"
series.ten = { name = "10-year", unit = "pct" }

[charts.curve]
name = "The curve"
data = "dataframe/yields"
y = ["ten"]

[claims.level]
name = "The level"
body = "The 10-year yield is [4.5%](#ten_year)."
depends_on = ["dataframe/yields"]
data.ten_year = { value = 4.5, unit = "pct" }

[tables.errors]
name = "Forecast errors"
path = "tables/errors.toml"
depends_on = ["claim/level"]
"""
# `a_sum` is the first of the claims, and rests on all the others
PAPER = """
[project]
id = "acme/paper"
name = "Paper"
tex_files = ["paper/main.tex"]

[dependencies]
"acme/curve" = {}

[dataframes.panel]
path = "./_data/panel.parquet"
date_col = "date"
depends_on = ["acme/curve:dataframe/yields"]
license_expiration = "2020-01-01"
series.ten = { name = "10-year", unit = "pct" }

[charts.written]
name = "Written in TOML"
data = "dataframe/panel"
y = ["ten"]

[charts.scripted]
name = "Drawn by a script"
path = "./_output/scripted.html"
preview_path = "./_output/scripted.png"
depends_on = ["dataframe/panel"]

[charts.alone]
name = "Made from nothing that is said"
path = "./_output/alone.html"
preview_path = "./_output/alone.png"

[tables.fits]
name = "Fits"
path = "./_output/fits.tex"
data_path = "./tables/fits.csv"
key_col = "model"
depends_on = ["claim/level_here"]

[claims.a_sum]
name = "A sum"
body = "All of it is [9](#all)."
depends_on = ["claim/level_here", "table/fits"]
data.all = { value = 9, unit = "pct" }

[claims.level_here]
name = "The level here"
body = "It is [4.5%](#ten_year)."
depends_on = ["dataframe/panel", "acme/curve:claim/level"]
data.ten_year = { value = 4.5, unit = "pct" }

[claims.shows]
name = "What a chart shows"
body = "It ends at [4.5%](cb:chart/written#ten/2026-06-01)."
shown_by = ["chart/written"]
"""
TEX = r"""
\input{chartbook-values.tex}
Of its own: \cbcheck{9\%}{claim/a_sum\#all}, \cbcheck{5.47}{table/fits\#ar1/rmse}, \cbcheck{4.5\%}{chart/written\#ten/2026-06-01},
\cbval{claim/level_here}{ten_year}, \cbval{chart/written}{ten/2026-06-01}.
Of another's: \cbcheck{4.5\%}{acme/curve:claim/level\#ten_year}, \cbcheck{23.7}{acme/curve:table/errors\#h20/rmse}, \cbcheck{4.5\%}{acme/curve:chart/curve\#ten/2026-06-01}.
\cbtable{fits}
\cbfigure{written}
\cbchart{scripted}
\cbchart{alone}
"""
#: What the paper names, as the audit names it
CITED = ["claim/a_sum", "claim/level_here", "table/fits", "chart/written", "chart/scripted", "chart/alone"]
OF_ANOTHER = ["claim/level", "table/errors", "chart/curve"]


def _sheet(book, title):
    head, *rows = book[title].iter_rows(values_only=True)
    return [dict(zip(head, row)) for row in rows]


@pytest.fixture(scope="module")
def listed(tmp_path_factory):
    """The paper's folder, the two sheets of its workbook, and its list in Markdown and in LaTeX."""
    root = tmp_path_factory.mktemp("listed").resolve()
    with kept_out_of_home(root / "home"):
        curve, paper = root / "curve", root / "paper"
        for folder, manifest, name in ((curve, CURVE, "yields"), (paper, PAPER, "panel")):
            _text(folder / "chartbook.toml", manifest)
            _text(folder / "README.md", f"# {folder.name}\n")
            (folder / "_data").mkdir()
            pl.DataFrame({"date": DATES, "ten": [4 + 0.1 * i for i in range(6)]}).write_parquet(folder / f"_data/{name}.parquet")
            _git(folder, "init", "--quiet", "-b", "main")
        _text(curve / "tables/errors.toml", "[h20]\nrmse = 23.7\n")
        _text(paper / "tables/fits.csv", "model,rmse\nar1,5.47\n")
        _text(paper / "_output/fits.tex", "\\begin{tabular}{lr}ar1 & 5.47\\\\\\end{tabular}\n")
        for name in ("scripted", "alone"):
            _text(paper / f"_output/{name}.html", f"<html>{name}</html>\n")
            (paper / f"_output/{name}.png").write_bytes(b"PNG")
        _text(paper / "paper/main.tex", TEX)

        def run(*args, folder=paper):
            ran = cli(*args, folder=folder)
            assert ran.exit_code == 0, ran.output
            return ran.stdout

        run("charts", "draw", folder=curve)
        snapshot(curve)
        run("lock", "inputs")
        run("charts", "draw")
        run("export", "tex", "paper/chartbook-values.tex")
        for asset in ("chart/written", "claim/level_here"):
            run("review", "add", asset, "--scope", "method", "--verdict", "approved", "--set", "reviewer=ann")
        run("claims", "check-tex", "--appendix", "list.xlsx", "--appendix", "list.md", "--appendix", "list.tex")
        book = openpyxl.load_workbook(paper / "list.xlsx")

        assets = {row["Asset ID"]: row for row in _sheet(book, "Assets & Lineage")}
        audits = {}
        for name in set(assets) - {"acme/curve:chart/curve"}:  # the command names no chart of another project; its row is below
            ref = name if "/" in name.rpartition(":")[2] else name.replace(":", ":dataframe/")
            (audits[name],) = audit_assets(paper, target=ref).to_dict()["assets"]  # as `chartbook audit REF`
        yield {
            "citations": _sheet(book, "Document Citations"), "assets": assets, "audits": audits,
            "md": (paper / "list.md").read_text(encoding="utf-8"), "tex": (paper / "list.tex").read_text(encoding="utf-8"),
        }


def test_each_asset_of_the_workbook_is_as_its_own_audit_has_it(listed):
    for name in [*(f"acme/paper:{one}" for one in [*CITED, "claim/shows", "panel"]), *(f"acme/curve:{one}" for one in [*OF_ANOTHER, "yields"])]:
        assert name in listed["assets"], name
    for name, said in listed["audits"].items():
        row = listed["assets"][name]
        kind = name.rpartition(":")[2].partition("/")[0]
        assert row["Upstream Cone"] == (", ".join(one["asset_id"] for one in said["cone_assets"]) or "—"), name
        assert row["Content Hash"] == (said["content_hash"] or "")[:19] and row["Content Hash"], name
        assert row["Definition Hash"] or kind not in ("claim", "table"), name
        issues = len(said["license_issues"])
        assert row["Licenses"] == (f"{issues} issue{'s' * (issues > 1)}" if issues else "OK"), name
        assert bool(said["own_reviews"]["current_method"]) == ("ann" in row["Reviews"]), (name, row["Reviews"])


def test_what_was_made_from_something_says_from_what(listed):
    """The words of the test above, said once as they are: with an audit that is wrong in the same way, both would agree."""
    cone = {name.partition(":")[2]: row["Upstream Cone"] for name, row in listed["assets"].items()}
    assert cone["chart/alone"] == cone["yields"] == "—"
    assert cone["chart/scripted"] == cone["chart/written"] == "acme/paper:panel, acme/curve:yields"
    assert cone["chart/curve"] == cone["claim/level"] == "acme/curve:yields" and cone["table/errors"] == "acme/curve:claim/level, acme/curve:yields"
    assert set(cone["claim/level_here"].split(", ")) == {"acme/paper:panel", "acme/curve:claim/level", "acme/curve:yields"}
    assert listed["assets"]["acme/paper:claim/level_here"]["Licenses"] == listed["assets"]["acme/paper:chart/written"]["Licenses"] == "1 issue"


def test_each_citation_has_the_fingerprint_of_what_it_names(listed):
    rows = listed["citations"]
    assert len(rows) == 12 and {row["Check Status"] for row in rows} == {"OK", "VALUE", "EXHIBIT"}
    for row in rows:
        of = listed["assets"][row["Asset Reference"].partition("#")[0]]
        assert row["Content Hash"] == of["Content Hash"] and row["Content Hash"], row["Asset Reference"]
        assert (row["Reviews"] or "") == (of["Reviews"] or ""), row["Asset Reference"]
    lines = [line for line in listed["md"].splitlines() if "| OK |" in line]
    checked = [row["Content Hash"] for row in rows if row["Citation Type"] == "\\cbcheck"]
    assert [line.split("|")[-2].strip(" `") for line in lines] == checked and len(checked) == 6
    assert all(one in listed["tex"] for one in checked)
