"""Tests for toggleable LaTeX catalog hyperlinks and Excel IV&V fact-checking workbooks."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.export_tex import catalog_asset_url, export_tex


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _make_paper(tmp_path: Path) -> Path:
    root = tmp_path / "paper_proj"
    _write(
        root / "chartbook.toml",
        """\
[project]
id = "acme/paper"
tex_files = ["paper/main.tex"]

[claims.peak]
name = "Peak yield"
body = "Yield peaked at [4.98%](#val)."
data_path = "./claims/peak.toml"

[tables.summary]
name = "Summary"
path = "./_output/summary.tex"
data_path = "./tables/summary.csv"
key_col = "model"

[charts.curve]
name = "Curve"
path = "./_output/curve.html"
preview_path = "./_output/curve.png"
""",
    )
    _write(root / "claims" / "peak.toml", 'val = { value = 4.981, unit = "pct" }\n')
    _write(root / "tables" / "summary.csv", "model,rmse\nar1,5.47\n")
    _write(root / "_output" / "summary.tex", "\\begin{tabular}{lr}ar1 & \\cbcheck{5.47}{table/summary\\#ar1/rmse}\\\\\\end{tabular}\n")
    (root / "_output" / "curve.png").write_bytes(b"PNG")
    _write(root / "_output" / "curve.html", "<html></html>\n")
    _write(
        root / "paper" / "main.tex",
        r"""\documentclass{article}
% comment line 1
% comment line 2
\input{chartbook-values.tex}
\begin{document}
Peak was \cbcheck{4.98\%}{claim/peak\#val}, also \cbvallink{claim/peak}{val} and \cbval{table/summary}{ar1/rmse}.
\cbtable{summary}
\cbchart{curve}
\end{document}
""",
    )
    return root


def test_catalog_asset_url_formats_and_validates():
    assert (
        catalog_asset_url("https://catalog.example.org/", "backofficedev/yield_curve:claim/curve_at_end#ten_year")
        == "https://catalog.example.org/#/p/backofficedev--yield_curve/claim/curve_at_end?part=ten_year"
    )
    assert (
        catalog_asset_url("http://localhost:8000", "acme/rates:dataframe/fed")
        == "http://localhost:8000/#/p/acme--rates/data/fed"
    )
    assert (
        catalog_asset_url("http://localhost:8000", "acme/rates:fed", default_kind="dataframe")
        == "http://localhost:8000/#/p/acme--rates/data/fed"
    )
    assert (
        catalog_asset_url(
            "https://cat.example",
            "fin:claim/reserves#now",
            deps={"fin": {"id": "fin", "pinned_from": "backofficedev/financial_system"}},
        )
        == "https://cat.example/#/p/backofficedev--financial_system/claim/reserves?part=now"
    )
    for bad in ("javascript:alert(1)", "ftp://example.org", "https://bad.org/ space", ""):
        with pytest.raises(ValueError, match="A catalog's address|The catalog's address"):
            catalog_asset_url(bad, "acme/rates:claim/peak")


def test_export_tex_with_and_without_catalog_url(tmp_path):
    root = _make_paper(tmp_path)
    plain = export_tex(root, root / "paper" / "chartbook-values.tex")
    plain_text = plain.output.read_text(encoding="utf-8")
    assert r"\cbLinksfalse" in plain_text
    assert r"\cbvallink" in plain_text
    assert r"\expandafter\def\csname cb@url@" not in plain_text

    linked = export_tex(root, root / "paper" / "chartbook-values.tex", catalog_url="https://catalog.example.org/")
    linked_text = linked.output.read_text(encoding="utf-8")
    assert r"\cbLinkstrue" in linked_text
    assert r"\cbchecklink" in linked_text
    assert r"\AtBeginDocument{\providecommand\cbcheck[2]{\cbchecklink{#1}{#2}}}" in linked_text
    assert r"https://catalog.example.org/\#/p/acme--paper/claim/peak?part=val" in linked_text


def test_claims_check_tex_writes_multiple_appendices_and_xlsx(tmp_path, monkeypatch):
    root = _make_paper(tmp_path)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(
        main,
        [
            "claims",
            "check-tex",
            "--appendix",
            "paper/fact-check.tex",
            "--appendix",
            "paper/fact-check.xlsx",
            "--catalog-url",
            "https://catalog.example.org/",
        ],
    )
    assert result.exit_code == 0, result.output
    assert (root / "paper" / "fact-check.tex").is_file()
    xlsx_path = root / "paper" / "fact-check.xlsx"
    assert xlsx_path.is_file()

    wb = openpyxl.load_workbook(xlsx_path)
    assert wb.sheetnames == ["Document Citations", "Assets & Lineage"]

    ws = wb["Document Citations"]
    headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
    assert headers == [
        "#",
        "Citation Type",
        "Location",
        "Written in Document",
        "Asset Reference",
        "Stored Value",
        "Unit",
        "Check Status",
        "Content Hash",
        "Reviews",
        "Catalog Link",
        "IV&V Reviewer",
        "IV&V Verdict",
        "Legal Reviewer",
        "Legal Verdict",
        "Notes",
    ]
    types = [ws.cell(row=r, column=2).value for r in range(2, ws.max_row + 1)]
    assert r"\cbcheck" in types
    assert r"\cbvallink" in types
    assert r"\cbval" in types
    assert r"\cbtable" in types
    assert r"\cbchart" in types
    # Line numbers are preserved despite % comments
    locations = {ws.cell(row=r, column=2).value: ws.cell(row=r, column=3).value for r in range(2, ws.max_row + 1)}
    assert locations[r"\cbvallink"] == "paper/main.tex:6"

    link_cell = ws.cell(row=2, column=11)
    assert link_cell.value == "Open in Catalog"
    assert link_cell.hyperlink is not None
    assert link_cell.hyperlink.target.startswith("https://catalog.example.org/#/p/acme--paper/")

    ws_assets = wb["Assets & Lineage"]
    asset_ids = [ws_assets.cell(row=r, column=1).value for r in range(2, ws_assets.max_row + 1)]
    assert "acme/paper:claim/peak" in asset_ids
    assert "acme/paper:table/summary" in asset_ids


def test_factcheck_xlsx_guards_formula_injection(tmp_path):
    from chartbook.claims import TexCheckHit, TexCheckResult
    from chartbook.factcheck_xlsx import write_factcheck_xlsx

    root = _make_paper(tmp_path)
    hit = TexCheckHit(file=root / "paper" / "main.tex", line=4, written="=CMD|'/C calc'!A0", raw_ref="claim/peak#val")
    res = TexCheckResult(index=1, hit=hit, ok=False, message="bad", resolved_ref="claim/peak#val", stored_value="+1+1", stored_unit="=pct")
    out = write_factcheck_xlsx(root / "paper" / "fc.xlsx", [res], base_dir=root)
    wb = openpyxl.load_workbook(out)
    ws = wb["Document Citations"]
    assert ws.cell(row=2, column=4).value == "'=CMD|'/C calc'!A0"
    assert ws.cell(row=2, column=6).value == "'+1+1"
    assert ws.cell(row=2, column=7).value == "'=pct"


def test_appendix_marks_unchecked_citations_and_collapses_newlines(tmp_path):
    from chartbook.claims import (
        TexCheckHit,
        TexCheckResult,
        render_tex_appendix,
        render_tex_appendix_latex,
    )
    from chartbook.factcheck_xlsx import write_factcheck_xlsx

    root = _make_paper(tmp_path)
    hit = TexCheckHit(
        file=root / "paper" / "main.tex",
        line=4,
        written="0.42\n(0.05)",
        raw_ref="acme/other:claim/peak#val",
    )
    res = TexCheckResult(
        index=1,
        hit=hit,
        ok=True,
        unchecked=True,
        unchecked_why="dependency acme/other is not pinned",
        message="not checked",
        resolved_ref="acme/other:claim/peak#val",
        stored_value=None,
    )

    md = render_tex_appendix([res], base_dir=root)
    assert "| 1 | UNCHECKED |" in md
    assert "| `0.42 (0.05)` |" in md
    assert "0.42\n(0.05)" not in md
    assert "| 1 | OK |" not in md

    tex = render_tex_appendix_latex([res], base_dir=root)
    assert r"\item[1.] UNCHECKED:" in tex
    assert "dependency acme/other is not pinned" in tex
    assert r"\item[1.] OK:" not in tex

    xlsx = write_factcheck_xlsx(root / "paper" / "unchecked.xlsx", [res], base_dir=root)
    wb = openpyxl.load_workbook(xlsx)
    ws = wb["Document Citations"]
    assert ws.cell(row=2, column=8).value == "UNCHECKED"
    assert "not pinned" in (ws.cell(row=2, column=16).value or "")


def test_factcheck_xlsx_strips_double_backslash_comments_and_reads_dotted_inputs(tmp_path, monkeypatch):
    root = _make_paper(tmp_path)
    sections = root / "paper" / "sections"
    sections.mkdir(parents=True, exist_ok=True)
    (sections / "results_v1.2.tex").write_text(
        r"Table \cbtable{summary} and \cbval{claim/peak}{val}." + "\n",
        encoding="utf-8",
    )
    (root / "paper" / "main.tex").write_text(
        "\n".join(
            [
                r"\documentclass{article}",
                r"\begin{document}",
                r"Line break before comment \\% \cbval{claim/commented_out}{val}",
                r"Literal percent 50\% and \cbcheck{4.98}{claim/peak#val}.",
                r"\input{sections/results_v1.2}",
                r"\end{document}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(root)
    result = CliRunner().invoke(
        main,
        ["claims", "check-tex", "--appendix", "paper/fact-check.xlsx"],
    )
    assert result.exit_code == 0, result.output
    wb = openpyxl.load_workbook(root / "paper" / "fact-check.xlsx")
    ws = wb["Document Citations"]
    refs = [ws.cell(row=r, column=5).value for r in range(2, ws.max_row + 1)]
    assert not any("commented_out" in str(r) for r in refs), refs
    assert any("table/summary" in str(r) for r in refs), refs
    assert any("claim/peak#val" in str(ref) and ws.cell(row=r, column=2).value == r"\cbval" for r, ref in enumerate(refs, start=2)), refs


def test_in_another_format_reads_included_manifest(tmp_path):
    from chartbook import snapshot
    from chartbook.manifest import read_merged_manifest

    project = tmp_path / "proj"
    (project / "manifests").mkdir(parents=True)
    (project / "chartbook.toml").write_text(
        '[project]\nid = "acme/inc"\nincludes = ["manifests/data.toml"]\n',
        encoding="utf-8",
    )
    (project / "manifests" / "data.toml").write_text(
        '[dataframes.df]\npath = "_data/df.csv"\nkeep = true\n',
        encoding="utf-8",
    )
    holder = snapshot.Snapshot(
        pipeline="acme/inc",
        commit="a" * 40,
        subdirectory="",
        made_at="2026-01-01T00:00:00Z",
        assets={"df": {"kind": "Dataframe", "location": {"kind": "file", "path": "_data/df.parquet"}}},
    )
    assert read_merged_manifest(project)[0]["dataframes"]["df"]["path"] == "_data/df.csv"
    assert snapshot.in_another_format(project, "df", holder) is True
