"""``chartbook export tex``: values as expandable ``\\cbval``, exhibits by paths relative to the paper (spec §4.2)."""

import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.export_tex import export_tex, render_value

MANIFEST = """\
[project]
id = "acme/paper"
tex_files = ["paper/main.tex"]

[claims.fit]
body = "The fit."
data_path = "./claims/fit.toml"

[tables.t2]
path = "./_output/t2.tex"
data_path = "./tables/t2.toml"

[tables.page]
path = "./_output/page.html"

[charts.yields]
path = "./_output/yields.html"
preview_path = "./_output/yields.png"
"""

def _png() -> bytes:
    """A one-pixel PNG, each chunk with its CRC."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff")) + chunk(b"IEND", b"")


def _paper(folder: Path) -> Path:
    for sub in ("claims", "tables", "_output", "paper"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    (folder / "chartbook.toml").write_text(MANIFEST, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# paper\n", encoding="utf-8", newline="\n")
    (folder / "claims" / "fit.toml").write_text(
        'r2 = 0.31\nlabel = "Fama_French & #1 100%"\nbeta = { value = 0.42, se = 0.08, p_value = 0.001, ci = [0.26, 0.58] }\n',
        encoding="utf-8", newline="\n",
    )
    (folder / "tables" / "t2.toml").write_text("[ols]\nn = 1200\n", encoding="utf-8", newline="\n")
    (folder / "_output" / "t2.tex").write_text("\\begin{tabular}{lc}a & \\cbval{table/t2}{ols/n} \\\\\n\\end{tabular}\n", encoding="utf-8")
    (folder / "_output" / "page.html").write_text("<table></table>\n", encoding="utf-8")
    (folder / "_output" / "yields.html").write_text("<div></div>\n", encoding="utf-8")
    (folder / "_output" / "yields.png").write_bytes(_png())
    (folder / "paper" / "main.tex").write_text("\\cbval{claim/fit}{r2}\n", encoding="utf-8")
    return folder


@pytest.fixture
def paper(tmp_path):
    return _paper(tmp_path / "paper")


def test_render_value():
    assert render_value(0.42) == "0.42" and render_value(1200) == "1200" and render_value(True) == "true"
    assert render_value("a_b & #1 50%") == r"a\_b \& \#1 50\%"
    # The noise of binary arithmetic was printed in the paper; no real digit is dropped
    assert render_value(3.104 * 100) == "310.4" and render_value(4.241302906876201) == "4.241302906876201" and render_value(-0.0) == "-0.0"
    assert render_value([1, 2]) is None and render_value(None) is None


def test_every_value_and_exhibit_is_written(paper):
    report = export_tex(paper, paper / "paper" / "chartbook-values.tex")
    text = report.output.read_text(encoding="utf-8")
    assert report.relative_to == paper / "paper" and not report.warnings[1:]
    for asset, part, value in [
        ("claim/fit", "r2", "0.31"), ("claim/fit", "beta", "0.42"), ("claim/fit", "beta/se", "0.08"),
        ("claim/fit", "beta/ci/1", "0.58"), ("table/t2", "ols/n", "1200"),
        ("claim/fit", "label", r"Fama\_French \& \#1 100\%"),
    ]:
        assert "\\csname cb@val@\\detokenize{" + asset + "}@\\detokenize{" + part + "}\\endcsname{" + value + "}" in text
    assert r"\input{../_output/t2.tex}" in text
    assert r"\includegraphics[#1]{../_output/yields.png}" in text
    # An HTML table with no preview stops the paper where it is used, and is said now
    assert r"\PackageError{chartbook}{table/page:" in text
    assert any(w.startswith("table/page:") for w in report.warnings)
    assert report.values == 8 and report.exhibits == 2
    assert text.rstrip().endswith(r"\cbexportrestoreat")


def test_the_paths_are_relative_to_what_it_is_told(paper, tmp_path):
    report = export_tex(paper, tmp_path / "out" / "v.tex", relative_to=paper)
    assert r"\input{_output/t2.tex}" in report.output.read_text(encoding="utf-8")
    assert not any("relative to" in w for w in report.warnings)


def test_an_export_beside_another_folder_than_the_papers_says_so(paper, tmp_path):
    report = export_tex(paper, tmp_path / "elsewhere" / "v.tex")
    assert any("relative to" in w and "--relative-to" in w for w in report.warnings)


def test_the_command(paper, monkeypatch):
    monkeypatch.chdir(paper)
    result = CliRunner().invoke(main, ["export", "tex", "paper/values.tex"])
    assert result.exit_code == 0, result.output
    assert " values, 2 exhibits\n" in result.output
    assert (paper / "paper" / "values.tex").is_file()


DOCUMENT = r"""\documentclass{article}
\usepackage[T1]{fontenc}
\usepackage[french]{babel}
\usepackage{underscore}
\usepackage{graphicx}
\usepackage{siunitx}
\input{values.tex}
\begin{document}
\typeout{CB-R2=\cbval{claim/fit}{r2}}
\typeout{CB-SE=\cbval{claim/fit}{beta/se}}
\typeout{CB-N=\cbval{table/t2}{ols/n}}
R\textsuperscript{2} is \num{\cbval{claim/fit}{r2}}; \cbval{claim/fit}{label}.
\cbtable{t2}
\cbchart[width=1cm]{yields}
\end{document}
"""


@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex is not installed")
def test_a_paper_compiles_with_it(paper):
    # A .tex table that cites with \cbcheck: the export gives \cbcheck where the paper has none
    (paper / "_output" / "t2.tex").write_text(
        "\\begin{tabular}{lc}a & \\cbcheck{1200}{table/t2\\#ols/n} \\\\\n\\end{tabular}\n", encoding="utf-8", newline="\n"
    )
    export_tex(paper, paper / "paper" / "values.tex")
    (paper / "paper" / "main.tex").write_text(DOCUMENT, encoding="utf-8")
    run = subprocess.run(
        ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"],
        cwd=paper / "paper", capture_output=True, text=True, timeout=180,
    )
    log = (paper / "paper" / "main.log").read_text(encoding="utf-8", errors="replace")
    assert run.returncode == 0, log[-3000:]
    # \typeout expands fully: \cbval is expandable, under babel's active ':' and underscore's active '_'
    assert "CB-R2=0.31" in log and "CB-SE=0.08" in log and "CB-N=1200" in log


@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex is not installed")
def test_a_paper_may_define_cbcheck_after_it_inputs_the_export(paper):
    """The claims guide says to write \\newcommand{\\cbcheck}[2]{#1}: after the export's \\input, that must not clash."""
    (paper / "_output" / "t2.tex").write_text(
        "\\begin{tabular}{lc}a & \\cbcheck{1200}{table/t2\\#ols/n} \\\\\n\\end{tabular}\n", encoding="utf-8", newline="\n"
    )
    export_tex(paper, paper / "paper" / "values.tex")
    (paper / "paper" / "main.tex").write_text(
        "\\documentclass{article}\n\\usepackage{graphicx}\n\\input{values.tex}\n\\newcommand{\\cbcheck}[2]{[#1]}\n"
        "\\begin{document}\n\\cbtable{t2}\n\\end{document}\n", encoding="utf-8", newline="\n"
    )
    run = subprocess.run(
        ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"],
        cwd=paper / "paper", capture_output=True, text=True, timeout=180,
    )
    assert run.returncode == 0, (paper / "paper" / "main.log").read_text(encoding="utf-8", errors="replace")[-3000:]


@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex is not installed")
@pytest.mark.parametrize("catalog_url, before, after, warned", [
    ("https://catalog.example", "", "", True),
    ("https://catalog.example", "\\usepackage{hyperref}\n", "", False),
    ("https://catalog.example", "", "\\usepackage{hyperref}\n", False),  # after the \input is early enough
    ("https://catalog.example", "", "\\cbLinksfalse\n", False),
    (None, "", "", False),
])
def test_a_paper_that_cannot_link_says_so(paper, catalog_url, before, after, warned):
    """Without hyperref the PDF had no link in it, and nothing said why."""
    export_tex(paper, paper / "paper" / "values.tex", catalog_url=catalog_url)
    (paper / "paper" / "main.tex").write_text(
        "\\documentclass{article}\n" + before + "\\input{values.tex}\n" + after
        + "\\begin{document}\n\\cbcheck{0.31}{claim/fit\\#r2}\n\\end{document}\n", encoding="utf-8", newline="\n"
    )
    run = subprocess.run(
        ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"],
        cwd=paper / "paper", capture_output=True, text=True, timeout=180,
    )
    log = (paper / "paper" / "main.log").read_text(encoding="utf-8", errors="replace").replace("\n", "")  # its lines end anywhere
    assert run.returncode == 0, log[-3000:]
    assert ("No number is linked: add \\usepackage{hyperref} to the preamble" in log) is warned


@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex is not installed")
def test_an_unknown_name_stops_the_paper(paper):
    export_tex(paper, paper / "paper" / "values.tex")
    (paper / "paper" / "main.tex").write_text(
        "\\documentclass{article}\n\\input{values.tex}\n\\begin{document}\n\\cbval{claim/fit}{nope}\n\\end{document}\n", encoding="utf-8"
    )
    run = subprocess.run(
        ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"],
        cwd=paper / "paper", capture_output=True, text=True, timeout=180,
    )
    assert run.returncode != 0
    assert "No value nope of claim/fit in the export" in (paper / "paper" / "main.log").read_text(encoding="utf-8", errors="replace")


@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex is not installed")
@pytest.mark.parametrize("macro", ["cbfigure", "cbchart", "cbnotes"])
def test_a_figure_that_is_not_in_the_export_is_told_where_it_has_to_be_printed(paper, macro):
    """A claim's chart is exported where a paper of `tex_files` prints it: one of another paper was said to be missing, and no more."""
    export_tex(paper, paper / "paper" / "values.tex")
    (paper / "paper" / "main.tex").write_text(
        "\\documentclass{article}\n\\usepackage{graphicx}\n\\input{values.tex}\n\\begin{document}\n\\" + macro + "{claim/fit}\n\\end{document}\n", encoding="utf-8", newline="\n"
    )
    run = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"], cwd=paper / "paper", capture_output=True, text=True, timeout=180)
    log = " ".join((paper / "paper" / "main.log").read_text(encoding="utf-8", errors="replace").split())
    assert run.returncode != 0 and "No chart claim/fit in the export" in log
    assert "A claim's chart is in it where a paper of tex_files prints it" in log.replace("(chartbook) ", ""), log[-1500:]


def test_a_control_character_in_a_value_is_a_space():
    """Found by the security review: a lone carriage return ended TeX's line inside a \\def, and broke the paper."""
    assert render_value("a\rb\fc\x0bd") == "a b c d"


def test_comments_and_the_export_itself_are_no_citations(paper):
    """Its own header names \\cbval{claim/<name>}, and a citation commented out is none: neither is warned of."""
    raw = (paper / "chartbook.toml").read_text(encoding="utf-8").replace('"paper/main.tex"', '"paper/*.tex"')
    (paper / "chartbook.toml").write_text(raw, encoding="utf-8", newline="\n")
    (paper / "paper" / "main.tex").write_text(
        "\\cbval{claim/fit}{r2} 50\\% % \\cbval{claim/gone}{x}\n% \\cbcheck{1}{claim/old\\#x}\n", encoding="utf-8", newline="\n"
    )
    export_tex(paper, paper / "paper" / "values.tex")
    report = export_tex(paper, paper / "paper" / "values.tex")  # a second time, with the first in the glob
    assert not any("cited in the paper" in w for w in report.warnings), report.warnings


def test_a_data_only_table_has_no_cbtable_and_is_said_only_when_cited(paper):
    raw = (paper / "chartbook.toml").read_text(encoding="utf-8")
    raw += '\n[tables.returns]\npath = "./tables/returns.csv"\nkey_cols = ["k"]\n'
    (paper / "chartbook.toml").write_text(raw, encoding="utf-8", newline="\n")
    (paper / "tables" / "returns.csv").write_text("k,alpha\na,1\n", encoding="utf-8", newline="\n")
    report = export_tex(paper, paper / "paper" / "values.tex")
    text = report.output.read_text(encoding="utf-8")
    assert not any(w.startswith("table/returns") for w in report.warnings)
    assert "cb@table@\\detokenize{returns}" not in text and "\\detokenize{a/alpha}\\endcsname{1}" in text
    # A .tex table that cites with \cbcheck compiles from the export alone
    assert "\\providecommand\\cbcheck[2]{##1}" in text
    (paper / "paper" / "main.tex").write_text("\\cbtable{returns}\n", encoding="utf-8", newline="\n")
    report = export_tex(paper, paper / "paper" / "values.tex")
    (said,) = [w for w in report.warnings if w.startswith("table/returns")]
    assert "data alone" in said


def test_an_exhibit_on_another_drive_is_written_absolute_and_said(paper, tmp_path, monkeypatch):
    """On Windows os.path.relpath raises across drives (a paper on D:, the pipeline on C:): the export goes on."""
    from chartbook import export_tex as module

    def across_drives(path, start=None):
        raise ValueError("path is on mount 'C:', start on mount 'D:'")

    monkeypatch.setattr(module.os.path, "relpath", across_drives)
    report = export_tex(paper, tmp_path / "out" / "v.tex", relative_to=paper)
    wanted = (paper / "_output" / "t2.tex").resolve().as_posix()
    assert r"\input{" + wanted + "}" in report.output.read_text(encoding="utf-8")
    assert report.exhibits == 2
    assert any(w.startswith("table/t2: ") and "absolute path" in w and "another drive" in w for w in report.warnings)


def test_the_export_is_put_in_place_whole_by_a_temporary_file_of_its_own(paper, tmp_path, monkeypatch):
    from chartbook import export_tex as module

    out = tmp_path / "out" / "v.tex"
    out.parent.mkdir()
    (out.parent / "v.tex.tmp").write_text("another export's\n", encoding="utf-8", newline="\n")  # the old fixed name
    moved = []
    real = module.replace_when_let

    def recorded(source, target):
        moved.append((Path(source), Path(target)))
        real(source, target)

    monkeypatch.setattr(module, "replace_when_let", recorded)
    export_tex(paper, out, relative_to=paper)
    assert len(moved) == 1 and moved[0][1] == out and moved[0][0].parent == out.parent
    assert moved[0][0].name != "v.tex.tmp" and moved[0][0].name.endswith(".tmp")
    assert (out.parent / "v.tex.tmp").read_text(encoding="utf-8") == "another export's\n"
    assert sorted(path.name for path in out.parent.iterdir()) == ["v.tex", "v.tex.tmp"]

    def refused(source, target):
        raise PermissionError("held open")

    monkeypatch.setattr(module, "replace_when_let", refused)
    out.write_text("an older export\n", encoding="utf-8", newline="\n")  # an export that changes nothing writes nothing
    with pytest.raises(PermissionError):
        export_tex(paper, out, relative_to=paper)
    assert sorted(path.name for path in out.parent.iterdir()) == ["v.tex", "v.tex.tmp"]  # no temporary file left


def test_an_export_that_fails_leaves_none_of_the_folders_it_made(paper, tmp_path, monkeypatch):
    """`chartbook export tex no/such:thing/x` on Windows ended in an error, and left the folder `no`."""
    from chartbook import export_tex as module

    def refused(source, target):
        raise PermissionError("held open")

    monkeypatch.setattr(module, "replace_when_let", refused)
    (tmp_path / "there").mkdir()
    with pytest.raises(PermissionError):
        export_tex(paper, tmp_path / "there" / "new" / "newer" / "v.tex", relative_to=paper)
    assert list((tmp_path / "there").iterdir()) == []


def test_an_export_that_has_the_noise_of_a_stored_number_is_not_old(tmp_path, monkeypatch):
    """An export of ChartBook 0.8 has ``310.40000000000003``: the same value, and no reason to fail an audit."""
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/p"\nname = "P"\ntex_files = ["paper.tex"]\n\n[claims.credit]\nname = "Credit"\nbody = "Spreads."\n\n'
        '[claims.credit.data]\nhy = { value = 310.40000000000003, unit = "bps" }\n', encoding="utf-8",
    )
    (tmp_path / "paper.tex").write_text(
        "\\documentclass{article}\n\\input{chartbook-values.tex}\n\\begin{document}\n\\cbval{claim/credit}{hy} bps\n\\end{document}\n", encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    made = CliRunner().invoke(main, ["export", "tex", "chartbook-values.tex"])
    assert made.exit_code == 0, made.output
    export = tmp_path / "chartbook-values.tex"
    text = export.read_text(encoding="utf-8")
    assert "{310.4}" in text
    for written, code in (("{310.4}", 0), ("{310.40000000000003}", 0), ("{309.1}", 1)):
        export.write_text(text.replace("{310.4}", written), encoding="utf-8")
        result = CliRunner().invoke(main, ["audit"])
        assert result.exit_code == code, result.output
