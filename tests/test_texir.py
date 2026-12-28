"""The ``.tex`` table IR (``chartbook.texir``): real econ outputs read, the bounds held, a stored IR checked."""

import json
import time

import pytest

from chartbook import texir
from chartbook.texir import TexTableError
from tests.fixtures import answer

ESTTAB = r"""
{
\def\sym#1{\ifmmode^{#1}\else\(^{#1}\)\fi}
\begin{tabular}{l*{2}{c}}
\hline\hline
                    &\multicolumn{1}{c}{(1)}&\multicolumn{1}{c}{(2)}\\
\hline
mpg                 &     -238.9\sym{***}&     -49.51         \\
                    &    (53.08)         &    (86.16)         \\
\hline
\(N\)               &         74         &         74         \\
\hline\hline
\multicolumn{3}{l}{\footnotesize Standard errors in parentheses}\\
\end{tabular}
}
"""

PANDAS = r"""\begin{table}
\caption{Summary of returns}
\label{tab:x}
\begin{tabular}{lrr}
\toprule
 & mean & std \\
\midrule
AAPL & 0.0123 & 0.0450 \\
MSFT\_X & \cbcheck{0.0098}{claim/returns\#msft} & 0.0391 \\
\bottomrule
\end{tabular}
\end{table}
"""

STARGAZER = r"""
\begin{table}[!htbp] \centering
  \caption{Results}
\begin{tabular}{@{\extracolsep{5pt}}lc}
\\[-1.8ex]\hline
\hline \\[-1.8ex]
 & \multicolumn{1}{c}{\textit{Dependent variable:}} \\
\cline{2-2}
\\[-1.8ex] & y \\
\hline \\[-1.8ex]
 x & 0.421$^{***}$ \\
  & (0.083) \\
\hline \\[-1.8ex]
R$^{2}$ & 0.12 \\
\hline
\end{tabular}
\end{table}
"""

THREEPART = r"""
\begin{threeparttable}
\caption{Main}
\begin{tabular}{l S[table-format=1.3] c}
\toprule
\multirow{2}{*}{Var} & \multicolumn{2}{c}{Model} \\ \cmidrule(lr){2-3}
 & {(1)} & \makecell{Long\\head} \\
\midrule
alpha & {-}0.421\tnote{a} & .5 \\
\bottomrule
\end{tabular}
\begin{tablenotes}
\item[a] Clustered by firm. $p<0.1$
\item Second note \input{secret}
\end{tablenotes}
\end{threeparttable}
"""

LONGTABLE = r"""
\begin{longtable}{lr}
\caption{Long one}\\
\toprule
A & B \\
\midrule
\endfirsthead
A & B (cont.) \\
\midrule
\endhead
\midrule
\multicolumn{2}{r}{continued} \\
\endfoot
\bottomrule
\endlastfoot
x & 1 \\
y & 2 \\
\end{longtable}
"""


def _text(cell):
    return texir.plain_text(cell["runs"])


def _grid(ir):
    return [[_text(c) for c in row["cells"]] for row in ir["rows"]]


def test_esttab_reads_with_its_stars_as_superscripts():
    ir = texir.parse(ESTTAB)
    assert ir["columns"] == ["l", "c", "c"]
    assert [row["section"] for row in ir["rows"]][:2] == ["head", "body"]
    mpg = ir["rows"][1]["cells"][1]
    assert mpg["runs"] == [{"t": "text", "v": "-238.9"}, {"t": "sup", "v": "***"}]
    assert ir["rows"][3]["cells"][0]["runs"] == [{"t": "math", "v": "N"}]
    note = ir["rows"][4]["cells"][0]
    assert note["colspan"] == 3 and note["align"] == "l" and _text(note) == "Standard errors in parentheses"
    assert texir.well_formed(ir)


def test_pandas_to_latex_with_a_cbcheck_and_booktabs():
    ir = texir.parse(PANDAS)
    assert ir["caption"] == [{"t": "text", "v": "Summary of returns"}]
    assert [row["section"] for row in ir["rows"]] == ["head", "body", "body"]
    assert [row.get("rule") for row in ir["rows"]] == ["top", "mid", None]
    assert ir["bottom_rule"] is True
    checked = ir["rows"][2]["cells"][1]
    assert _text(checked) == "0.0098" and checked["check"] == "claim/returns#msft"
    assert _text(ir["rows"][2]["cells"][0]) == "MSFT_X"


def test_stargazer_spacing_rows_are_dropped_and_their_rules_kept():
    ir = texir.parse(STARGAZER)
    assert _grid(ir) == [["", "Dependent variable:"], ["", "y"], ["x", "0.421***"], ["", "(0.083)"], ["R$^{2}$", "0.12"]]
    assert ir["rows"][0]["rule"] == "line" and ir["rows"][2]["rule"] == "line"
    assert [row["section"] for row in ir["rows"]][:3] == ["head", "head", "body"]
    assert ir["rows"][2]["cells"][1]["runs"][-1] == {"t": "sup", "v": "***"}


def test_threeparttable_multirow_makecell_siunitx_and_notes():
    ir = texir.parse(THREEPART)
    head = ir["rows"][0]["cells"]
    assert head[0]["rowspan"] == 2 and head[1]["colspan"] == 2
    # The empty cell under the \multirow is taken out, so the row is not pushed right
    assert [_text(c) for c in ir["rows"][1]["cells"]] == ["(1)", "Long\nhead"]
    alpha = ir["rows"][2]["cells"]
    assert alpha[1]["runs"] == [{"t": "text", "v": "-0.421"}, {"t": "sup", "v": "a"}]
    assert _text(alpha[2]) == ".5"
    assert ir["notes"][0][0] == {"t": "sup", "v": "a"}
    # \input is never followed: its argument is dropped
    assert texir.plain_text(ir["notes"][1]) == "Second note"


MULTIROW_DOWN = r"""\begin{tabular}{llr}
\multirow{2}{*}{Size} & small & 1 \\
 & big & 2 \\
x & y & 3 \\
\end{tabular}"""

MULTIROW_UP = r"""\begin{tabular}{llr}
 & small & 1 \\
\multirow{-2}{*}{Size} & big & 2 \\
x & y & 3 \\
\end{tabular}"""


@pytest.mark.parametrize("source", [MULTIROW_DOWN, MULTIROW_UP], ids=["down", "up"])
def test_a_multirow_covers_the_cells_under_it(source):
    ir = texir.parse(source)
    assert texir.well_formed(ir)
    first, second, third = (row["cells"] for row in ir["rows"])
    assert first[0]["rowspan"] == 2 and _text(first[0]) == "Size"
    # The covered cell is gone, and the cells after it keep their columns' alignment
    assert [(_text(c), c.get("align")) for c in second] == [("big", "l"), ("2", "r")]
    assert len(third) == 3 and "align" not in third[2]
    html = texir.to_html(ir)
    assert '<td rowspan="2" style="text-align:left">Size</td>' in html
    assert '<tr><td style="text-align:left">big</td><td style="text-align:right">2</td></tr>' in html


def test_a_multirow_in_a_middle_column_and_one_over_text():
    ir = texir.parse("\\begin{tabular}{lcr}\na & \\multirow{2}{*}{M} & 1 \\\\\nb & & 2 \\\\\n\\end{tabular}")
    assert [_text(c) for c in ir["rows"][1]["cells"]] == ["b", "2"]
    assert ir["rows"][1]["cells"][1]["align"] == "r"
    # A covered cell that holds text is kept: the span stops above it
    ir = texir.parse("\\begin{tabular}{ll}\n\\multirow{2}{*}{M} & 1 \\\\\nkept & 2 \\\\\n\\end{tabular}")
    assert "rowspan" not in ir["rows"][0]["cells"][0] and _grid(ir) == [["M", "1"], ["kept", "2"]]
    # One written from the bottom with no room above it stays where it is
    ir = texir.parse("\\begin{tabular}{ll}\n\\multirow{-3}{*}{M} & 1 \\\\\n\\end{tabular}")
    assert texir.well_formed(ir) and "rowspan" not in ir["rows"][0]["cells"][0]


def test_a_multirow_stops_at_the_head_and_the_foot():
    """A page clips a rowspan at its <thead>, <tbody> and <tfoot>: no cell of the next section is taken out, so none moves left."""
    across_head = (
        "\\begin{tabular}{ll}\n\\toprule\n\\multirow{2}{*}{V} & h \\\\\n\\midrule\n & 1 \\\\\nx & 2 \\\\\n\\bottomrule\n\\end{tabular}"
    )
    ir = texir.parse(across_head)
    assert texir.well_formed(ir)
    assert [row["section"] for row in ir["rows"]] == ["head", "body", "body"]
    assert "rowspan" not in ir["rows"][0]["cells"][0]
    assert len(ir["rows"][1]["cells"]) == 2 and _grid(ir)[1] == ["", "1"]
    up_across_head = (
        "\\begin{tabular}{ll}\n\\toprule\n & h \\\\\n\\midrule\n\\multirow{-2}{*}{V} & 1 \\\\\n\\bottomrule\n\\end{tabular}"
    )
    ir = texir.parse(up_across_head)
    assert texir.well_formed(ir) and _grid(ir) == [["", "h"], ["V", "1"]]
    assert all("rowspan" not in cell for row in ir["rows"] for cell in row["cells"])
    across_foot = (
        "\\begin{longtable}{ll}\n\\toprule\na & b \\\\\n\\midrule\n\\endhead\n & f \\\\\n\\endfoot\n"
        "\\multirow{2}{*}{V} & 1 \\\\\n\\end{longtable}"
    )
    ir = texir.parse(across_foot)
    assert texir.well_formed(ir)
    assert [row["section"] for row in ir["rows"]] == ["head", "body", "foot"]
    assert "rowspan" not in ir["rows"][1]["cells"][0]
    assert len(ir["rows"][2]["cells"]) == 2
    # Within one section a span still covers the cells under it
    within = "\\begin{tabular}{ll}\n\\toprule\na & b \\\\\n\\midrule\n\\multirow{2}{*}{V} & 1 \\\\\n & 2 \\\\\n\\end{tabular}"
    ir = texir.parse(within)
    assert ir["rows"][1]["cells"][0]["rowspan"] == 2 and len(ir["rows"][2]["cells"]) == 1


@pytest.mark.parametrize(
    "spec, columns",
    [("lC{2cm}", ["l", "l"]), ("L{3cm}r", ["l", "r"]), ("lY{a}{b}c", ["l", "l", "c"]), ("p{2cm}S[table-format=1.2]", ["l", "c"])],
)
def test_a_new_column_types_arguments_are_no_columns(spec, columns):
    assert texir._columns(spec) == columns


def test_longtable_keeps_one_head_and_the_last_foot():
    ir = texir.parse(LONGTABLE)
    assert ir["caption"] == [{"t": "text", "v": "Long one"}]
    assert _grid(ir) == [["A", "B"], ["x", "1"], ["y", "2"]]
    assert ir["rows"][0]["section"] == "head" and ir["rows"][1]["rule"] == "mid"
    assert ir["bottom_rule"] is True


def test_comments_and_escapes():
    ir = texir.parse(r"""\begin{tabular}{ll}
a\% & 50\% % a comment & not a cell
\\
\$5 & x\&y \\
\end{tabular}""")
    assert _grid(ir) == [["a%", "50%"], ["$5", "x&y"]]


def test_tabularx_and_tabular_star_arguments_are_skipped():
    for begin in (r"\begin{tabularx}{\textwidth}{lX}", r"\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lc}"):
        env = begin.split("{")[1].split("}")[0]
        ir = texir.parse(begin + "\na & b \\\\\n\\end{" + env + "}")
        assert _grid(ir) == [["a", "b"]]


@pytest.mark.parametrize(
    "source, message",
    [
        ("no table here", "no tabular"),
        (r"\begin{tabular}{" + "c" * 51 + "}a\\\\\\end{tabular}", "more than 50 columns"),
        (r"\begin{tabular}{*{51}{c}}a\\\end{tabular}", "repeats more than 50"),
        (r"\begin{tabular}{c}\multicolumn{51}{c}{x}\\\end{tabular}", "spans more than 50"),
        (r"\begin{tabular}{c}\multirow{99}{*}{x}\\\end{tabular}", "spans more than 50"),
        (r"\begin{tabular}{c}" + "{" * 40 + "x" + "}" * 40 + r"\\\end{tabular}", "deeper than 32"),
        (r"\begin{tabular}{c}" + "x\\\\\n" * 501 + r"\end{tabular}", "more than 500 rows"),
        (r"\begin{tabular}{c}" + "x&" * 60 + r"\\\end{tabular}", "more than 50 cells"),
        (r"\begin{tabular}{c} x", "has no \\end"),
    ],
)
def test_bounds_are_refused(source, message):
    with pytest.raises(TexTableError, match=message.replace("\\", "\\\\")):
        texir.parse(source)


def test_a_file_over_512_kb_is_refused(tmp_path):
    path = tmp_path / "big.tex"
    path.write_bytes(b"%" * (texir.MAX_BYTES + 1))
    with pytest.raises(TexTableError, match="larger than 512 KB"):
        texir.read(path)


def test_time_is_linear_in_the_text():
    # Long cells full of what each loop has to look at: a quadratic reader takes minutes on this
    cell = ("x\\,y {z} $a$ ^{b} \\textbf{c} " * 200)
    source = "\\begin{tabular}{cc}\n" + (cell + " & " + cell + "\\\\\n") * 40 + "\\end{tabular}"
    assert len(source) < texir.MAX_BYTES
    started = time.perf_counter()
    ir = texir.parse(source)
    assert time.perf_counter() - started < 5
    assert len(ir["rows"]) == 40 and len(ir["rows"][0]["cells"][0]["runs"]) <= texir.MAX_RUNS


def test_well_formed_refuses_what_parse_never_makes():
    good = texir.parse(PANDAS)
    assert texir.well_formed(good)
    bad = [
        {**good, "script": "x"},
        {**good, "columns": ["j"]},
        {**good, "rows": [{"section": "body", "cells": [{"runs": [{"t": "html", "v": "<b>"}]}]}]},
        {**good, "rows": [{"section": "body", "cells": [{"runs": [], "colspan": 99}]}]},
        {**good, "rows": [{"section": "body", "cells": [{"runs": [], "onclick": "x"}]}]},
        {**good, "rows": [{"section": "aside", "cells": []}]},
        {**good, "rows": [{"section": "body", "cells": [{"runs": [{"t": "text", "v": "x" * 5000}]}]}]},
        {**good, "caption": "plain"},
        {**good, "bottom_rule": "yes"},
        {**good, "rows": [{"section": "body", "cells": []}] * 501},
    ]
    for value in bad:
        assert not texir.well_formed(value)


# --- in a pipeline: the index, the check and the citations -------------------

from pathlib import Path  # noqa: E402

from chartbook import check, claims, index  # noqa: E402
from chartbook.manifest import load_manifest  # noqa: E402

PAPER = """\
[project]
id = "acme/paper"

[claims.fit]
body = "The fit."
data_path = "./claims/fit.toml"

[tables.t2]
path = "./_output/t2.tex"
data_path = "./tables/t2.toml"
"""

T2_TEX = r"""\begin{table}
\caption{OLS}
\begin{tabular}{lc}
\toprule
 & (1) \\
\midrule
beta & \cbcheck{.42\sym{***}}{table/t2\#ols/beta} \\
 & \cbcheck{(0.08)}{table/t2\#ols/beta/se} \\
R2 & \cbcheck{0.31}{claim/fit\#r2} \\
\bottomrule
\end{tabular}
\end{table}
"""


def _pipeline(folder: Path, tex: str = T2_TEX) -> Path:
    for sub in ("tables", "claims", "_output"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    (folder / "chartbook.toml").write_text(PAPER, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# paper\n", encoding="utf-8", newline="\n")
    (folder / "tables" / "t2.toml").write_text("[ols]\nbeta = { value = 0.42, se = 0.08, p_value = 0.001 }\n", encoding="utf-8", newline="\n")
    (folder / "claims" / "fit.toml").write_text("r2 = 0.3\n", encoding="utf-8", newline="\n")
    (folder / "_output" / "t2.tex").write_text(tex, encoding="utf-8", newline="\n")
    return folder


def _records(folder: Path) -> dict:
    return {r["id"]: r for r in index.build_index(load_manifest(folder))["records"]}


class TestInAPipeline:
    def test_the_index_records_the_ir_with_a_tip_for_each_check(self, tmp_path):
        record = _records(_pipeline(tmp_path / "paper"))["acme/paper:table/t2"]
        ir = record["tex"]
        assert texir.well_formed(ir) and ir["caption"] == [{"t": "text", "v": "OLS"}]
        beta, se, r2 = (row["cells"][1] for row in ir["rows"][1:])
        assert beta["check"] == "table/t2#ols/beta" and beta["tip"].endswith("(checked)")
        assert se["tip"].endswith("(checked)")
        assert r2["check"] == "claim/fit#r2" and "(checked)" not in r2["tip"] and "0.3" in r2["tip"]

    def test_a_tex_file_past_the_bounds_gets_no_ir(self, tmp_path):
        folder = _pipeline(tmp_path / "paper", r"\begin{tabular}{c}" + "{" * 40 + r"x\end{tabular}")
        assert "tex" not in _records(folder)["acme/paper:table/t2"]

    def test_check_reads_the_tables_tex_after_the_papers(self, tmp_path):
        folder = _pipeline(tmp_path / "paper")
        (folder / "paper.tex").write_text(r"\cbcheck{0.3}{claim/fit\#r2} \input{_output/t2}" + "\n", encoding="utf-8")
        raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
        (folder / "chartbook.toml").write_text(raw.replace('id = "acme/paper"', 'id = "acme/paper"\ntex_files = ["paper.tex"]'), encoding="utf-8")
        paths = claims.tex_scan_paths(load_manifest(folder), folder)
        assert [p.name for p in paths] == ["paper.tex", "t2.tex"]
        results = claims.check_tex_files(paths, folder)
        # Read once, in the paper's order: the table's three citations after the paper's own
        assert [r.hit.raw_ref for r in results] == ["claim/fit#r2", "table/t2#ols/beta", "table/t2#ols/beta/se", "claim/fit#r2"]
        problems = [p for p in check.check_claims(load_manifest(folder), folder, allow_untracked=True) if p.table == "tex"]
        assert len(problems) == 1 and "0.31" in problems[0].message

    def test_stars_past_ten_percent_warn_in_the_check_and_in_check_tex(self, tmp_path):
        from click.testing import CliRunner

        from chartbook.cli import main

        folder = _pipeline(tmp_path / "paper")
        (folder / "tables" / "t2.toml").write_text("[ols]\nbeta = { value = 0.42, se = 0.08, p_value = 0.5 }\n", encoding="utf-8", newline="\n")
        with pytest.warns(UserWarning, match="p-value is 0.5"):
            problems = [p for p in check.check_claims(load_manifest(folder), folder, allow_untracked=True) if p.table == "tex"]
        assert len(problems) == 1 and "0.31" in problems[0].message  # a warning is no problem
        (folder / "paper.tex").write_text(r"\cbcheck{.42\sym{***}}{table/t2\#ols/beta}" + "\n", encoding="utf-8", newline="\n")
        said = CliRunner().invoke(main, ["claims", "check-tex", str(folder / "paper.tex"), "--project-dir", str(folder)])
        assert said.exit_code == 0, said.output
        assert "warning:" in said.output and "p-value is 0.5" in said.output
        as_json = CliRunner().invoke(main, ["claims", "check-tex", str(folder / "paper.tex"), "--json", "--project-dir", str(folder)])
        assert "p-value is 0.5" in answer(as_json)["citations"][0]["warnings"][0]

    def test_a_table_citing_itself_is_not_its_own_link(self, tmp_path):
        records = _records(_pipeline(tmp_path / "paper"))
        t2 = records["acme/paper:table/t2"]
        assert t2.get("links_out") == ["acme/paper:claim/fit#r2"]
        assert "acme/paper:table/t2" in records["acme/paper:claim/fit"].get("cited_by", [])


class TestCbcheckNumbers:
    def _check(self, tmp_path, written, ref="table/t2\\#ols/beta", values="beta = { value = 0.42, se = 0.08, p_value = 0.001 }"):
        folder = _pipeline(tmp_path / "paper", r"\begin{tabular}{c} x \\ \end{tabular}")
        (folder / "tables" / "t2.toml").write_text(f"[ols]\n{values}\n", encoding="utf-8", newline="\n")
        (folder / "paper.tex").write_text(f"\\cbcheck{{{written}}}{{{ref}}}\n", encoding="utf-8")
        (result,) = claims.check_tex_files([folder / "paper.tex"], folder)
        return result

    @pytest.mark.parametrize(
        "written",
        [
            ".42", "0.42\\sym{***}", "0.42$^{***}$", "0.42**", "{0.42}", "\\num[round-precision=2]{0.42}", "0.42\\tnote{a}", ".42\\dagger",
            # A wrapper's closing brace is the number's, not an empty group before the stars
            "\\mathbf{0.42}^{***}", "$\\mathbf{0.42}^{***}$", "\\textit{0.42}^{*}", "0.42{}^{***}",
        ],
    )
    def test_what_a_regression_table_writes_matches(self, tmp_path, written):
        result = self._check(tmp_path, written)
        assert result.ok, result.message

    def test_a_negative_with_siunitx_braces(self, tmp_path):
        assert self._check(tmp_path, "{-}.42", values="beta = { value = -0.42 }").ok

    def test_a_standard_error_in_parentheses(self, tmp_path):
        assert self._check(tmp_path, "(.08)", ref="table/t2\\#ols/beta/se").ok
        assert self._check(tmp_path, "{(0.08)}", ref="table/t2\\#ols/beta/se").ok

    def test_parentheses_elsewhere_are_still_refused(self, tmp_path):
        result = self._check(tmp_path, "(0.42)")
        assert not result.ok and "Accounting parentheses" in result.message

    def test_a_power_is_never_taken_for_stars(self, tmp_path):
        assert not self._check(tmp_path, "0.42^{-3}").ok

    def test_stars_on_a_value_past_ten_percent_warn(self, tmp_path):
        result = self._check(tmp_path, "0.42^{*}", values="beta = { value = 0.42, p_value = 0.23 }")
        assert result.ok and "p-value is 0.23" in result.warnings[0]
        assert self._check(tmp_path, "0.42", values="beta = { value = 0.42, p_value = 0.23 }").warnings == ()

    def test_an_xparse_definition_is_not_a_citation(self, tmp_path):
        folder = _pipeline(tmp_path / "paper")
        (folder / "paper.tex").write_text(
            "\\NewDocumentCommand{\\cbcheck}{m m}{#1}\n\\DeclareRobustCommand{\\cb}[2]{\\cbcheck{#1}{#2}}\n", encoding="utf-8"
        )
        assert claims.scan_tex_cbchecks([folder / "paper.tex"]) == []


class TestAuditOfAnyKind:
    def test_a_table_is_audited_with_its_tex_citations(self, tmp_path):
        from chartbook import audit

        folder = _pipeline(tmp_path / "paper")
        report = audit.audit_assets(folder, target="table/t2", allow_auto_auditors=False)
        (one,) = report.claims
        assert one.claim_id == "acme/paper:table/t2" and one.tex_checks_total == 2 and not one.tex_errors

    def test_every_claim_and_table_without_a_target(self, tmp_path):
        from chartbook import audit

        folder = _pipeline(tmp_path / "paper")
        report = audit.audit_assets(folder, allow_auto_auditors=False)
        by_id = {r.claim_id: r for r in report.claims}
        assert set(by_id) == {"acme/paper:claim/fit", "acme/paper:table/t2"}
        # The table's cell cites 0.31 of a claim that holds 0.3
        assert by_id["acme/paper:claim/fit"].tex_errors
        # claims audit stays of claims
        assert [r.claim_id for r in audit.audit_claims(folder, allow_auto_auditors=False).claims] == ["acme/paper:claim/fit"]

    def test_a_target_names_its_kind(self, tmp_path):
        from chartbook import audit

        folder = _pipeline(tmp_path / "paper")
        with pytest.raises(ValueError):
            audit.audit_assets(folder, target="t2", allow_auto_auditors=False)

    def test_the_command_and_impact_through_a_tex_table(self, tmp_path, monkeypatch):
        import json

        from click.testing import CliRunner

        from chartbook.cli import main

        folder = _pipeline(tmp_path / "paper")
        monkeypatch.chdir(folder)
        result = CliRunner().invoke(main, ["audit", "table/t2", "--json"])
        assert result.exit_code == 0, result.output
        assert [c["id"] for c in answer(result)["assets"]] == ["acme/paper:table/t2"]
        impact = CliRunner().invoke(main, ["audit", "--impact", "claim/fit", "--json"])
        assert impact.exit_code == 0, impact.output
        (cited,) = answer(impact)["citations"]
        assert Path(cited["file"]).samefile(folder / "_output" / "t2.tex") and cited["id"] == "acme/paper:claim/fit"


class TestWhatTheSecurityReviewFound:
    """Found by the security review of 0.7.0 (2026-12-11)."""

    def test_math_that_makes_a_link_or_a_style_is_text(self):
        ir = texir.parse(r"\begin{tabular}{cc} $\href{javascript:alert(1)}{x}$ & $\style{position:fixed}{y}$ \\ $\beta$ & x \\ \end{tabular}")
        first, second = ir["rows"][0]["cells"]
        assert first["runs"][0]["t"] == "text" and second["runs"][0]["t"] == "text"
        assert ir["rows"][1]["cells"][0]["runs"] == [{"t": "math", "v": r"\beta"}]
        assert "mathjax_ignore" in texir.to_html(ir) and "\\(\\href" not in texir.to_html(ir)

    def test_a_stored_ir_with_such_math_is_refused(self):
        for tex in (r"\href{javascript:x}{y}", r"\cssId{a}{b}", r"\htmlClass{a}{b}", r"\def\x{y}", r"\unicode{x41}"):
            ir = {"columns": ["c"], "rows": [{"section": "body", "cells": [{"runs": [{"t": "math", "v": tex}]}]}]}
            assert not texir.well_formed(ir), tex

    @pytest.mark.parametrize("unit", ["\\\\[", "\\multirow[", "\\(", "$"])
    def test_the_time_stays_linear(self, unit):
        import time

        text = "\\begin{tabular}{c}{" + unit * (100_000 // len(unit)) + "\\end{tabular}"
        start = time.perf_counter()
        try:
            texir.parse(text)
        except texir.TexTableError:
            pass
        assert time.perf_counter() - start < 5

    def test_reading_stars_takes_no_time(self):
        import time

        from chartbook.units import strip_tex_decorations

        start = time.perf_counter()
        for n in (50, 150, 199, 5000):
            strip_tex_decorations("1^" + " " * n + "x")
            strip_tex_decorations("1$^{" + "* " * (n // 2))
        assert time.perf_counter() - start < 1


class TestNoLineEndsInPageHtml:
    """Round 3 review, 2026-12-12: the HTML is set into a page's Markdown, where a blank line in a value ended it."""

    BREAKOUT = "u\n\n```{raw} html\n:file: ../../x.html\n```\n\nv"

    def _ir(self, **cell):
        return {"columns": ["l"], "rows": [{"section": "body", "cells": [{"runs": [{"t": "text", "v": "x"}], **cell}]}]}

    def test_a_stored_ir_with_a_line_end_outside_a_text_run_is_refused(self):
        assert not texir.well_formed(self._ir(runs=[{"t": "math", "v": self.BREAKOUT}]))
        assert not texir.well_formed(self._ir(runs=[{"t": "sup", "v": "*\n*"}]))
        assert not texir.well_formed(self._ir(tip=self.BREAKOUT))
        assert not texir.well_formed(self._ir(check="claim/x\n#r2"))
        assert not texir.well_formed(self._ir(runs=[{"t": "text", "v": "a\rb"}]))
        assert not texir.well_formed(self._ir(runs=[{"t": "text", "v": "a\x00b"}]))
        assert not texir.well_formed(self._ir(runs=[{"t": "text", "v": "a\u2028b"}]))
        # a text run's line break is its own: drawn as <br>
        ok = self._ir(runs=[{"t": "text", "v": "a\n\nb"}])
        assert texir.well_formed(ok)
        out = texir.to_html(ok)
        assert "\n" not in out and "a<br><br>b" in out

    def test_parse_writes_no_line_end_in_math_or_a_ref(self):
        ir = texir.parse("\\begin{tabular}{l}\n$a\n\n+ b$ & \\cbcheck{1}{claim/x\n\\#r2} \\\\\n\\end{tabular}\n")
        assert texir.well_formed(ir)
        cells = ir["rows"][0]["cells"]
        assert cells[0]["runs"] == [{"t": "math", "v": "a + b"}]
        assert "\n" not in cells[1]["check"]
        assert "\n" not in texir.to_html(ir)

    def test_the_html_has_no_line_end_whatever_it_is_given(self):
        for text in ("a\n\nb", "a\r\n\r\nb"):
            out = texir._runs_html([{"t": "math", "v": text}, {"t": "sup", "v": text}, {"t": "text", "v": text}])
            assert "\n" not in out and "\r" not in out


def test_a_long_written_check_in_a_tables_tex_builds_quickly(tmp_path):
    """Round 3 review, 2026-12-12: ``\\cbcheck{(111...}`` is read on every build (index._tex_facts); it took minutes."""
    tex = "\\begin{tabular}{lc}\nR2 & \\cbcheck{(" + "1" * 500_000 + "}{claim/fit\\#r2} \\\\\n\\end{tabular}\n"  # within MAX_BYTES
    folder = _pipeline(tmp_path / "paper", tex)
    started = time.monotonic()
    record = _records(folder)["acme/paper:table/t2"]
    assert time.monotonic() - started < 8  # a slow CI runner needs room; quadratic took tens of seconds
    assert texir.well_formed(record["tex"])
    assert "more than the 256 a number may be" in record["tex"]["rows"][0]["cells"][1]["tip"]
