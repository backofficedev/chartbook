"""What a reader of a paper's PDF can click, asked of the PDF as a viewer asks it.

A paper whose links were all in the file was shown to someone who saw none: each was a number in the colour that the
paper gives to words too. So a PDF is made here by LaTeX, and at the middle of each number PDFium, the engine of Chrome's
own viewer, is asked what a click there opens. The line that ``--underline-links`` draws is looked for in the picture of
the page. Adobe Acrobat runs on no runner; what it reads, the link's rectangle and address, is what is asked for here.

LaTeX and ``pypdfium2`` are not in the dev group: the test skips without them, and CI's ``latex`` job has both.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.export_tex import export_tex
from tests.test_export_tex import _paper

REQUIRED = os.environ.get("CHARTBOOK_LATEX_TESTS") == "required"
try:
    import pypdfium2
except ImportError:
    if REQUIRED:
        raise
    pypdfium2 = None

CATALOG = "https://catalog.example/#/p/acme--paper/"
#: Each number as the paper writes it, once in the document, and what a click on it opens
LINKED = {
    r"\cbcheck{0.311}{claim/fit\#r2?tol=0.01}": ("0.311", "claim/fit?part=r2"),
    r"\cbcheck{42.5}{claim/fit\#beta?scale=100\&tol=1}": ("42.5", "claim/fit?part=beta"),
    r"\cbcheck{1,200}{table/t2\#ols/n}": ("1,200", "table/t2?part=ols/n"),
    r"\cbvallink{claim/fit}{beta/se}": ("0.08", "claim/fit?part=beta/se"),
    r"$b = \cbcheck{0.42}{claim/fit\#beta}$": ("0.42", "claim/fit?part=beta"),
    r"\cbcheck{three tenths and a little of the whole variance, no more and no less than that}{claim/fit\#r2}": ("variance", "claim/fit?part=r2"),
}
DOCUMENT = r"""\documentclass{article}
\usepackage[T1]{fontenc}\usepackage[french]{babel}\usepackage{graphicx}\usepackage{xcolor}\usepackage[colorlinks,urlcolor=blue]{hyperref}
\input{values.tex}
\begin{document}
\tableofcontents
\section{Growth of \cbcheck{0.4}{claim/fit\#beta}}
BODY
Nothing is linked in 7.77.
\begin{figure}[h]\caption{Here it is \cbcheck{0.31}{claim/fit\#r2}}\end{figure}
\end{document}
"""


#: What a label may be made of, each with a word before it and after: a blank at its start or end, a formula, signs, a tie
LABELS = [
    "0.31", "-0.31", " 0.31", "0.31 ", r"\(\beta = 0.31\)", r"$\beta = 0.31$ here", r"\$1.2 billion", r"4.31~percent", r"4.31\,pct",
    r"\textbf{three tenths} of it", "three tenths of the whole",
]


def _made(folder: Path, engine: str, body: str = "", **options):
    """The PDF of a paper with *body*, by default a citation of each of :data:`LINKED`."""
    if shutil.which(engine) is None or pypdfium2 is None:
        assert not REQUIRED, f"{engine} is not installed"
        pytest.skip(f"{engine} or pypdfium2 is not installed")
    project = _paper(folder / "paper")
    main_tex = project / "paper" / "main.tex"
    main_tex.write_text(DOCUMENT.replace("BODY", body or "\n\n".join(f"It is {one} now." for one in LINKED)), encoding="utf-8", newline="\n")
    export_tex(project, project / "paper" / "values.tex", catalog_url="https://catalog.example", **options)
    for _ in range(2):  # the contents are of the run before
        run = subprocess.run([engine, "-interaction=nonstopmode", "-halt-on-error", "main.tex"], cwd=main_tex.parent, capture_output=True, timeout=180)
        log = main_tex.with_suffix(".log").read_text(encoding="utf-8", errors="replace")
        assert run.returncode == 0 and "Overfull" not in log, log[-3000:]
    return pypdfium2.PdfDocument(main_tex.with_suffix(".pdf"))


def _box(page, words: str) -> tuple:
    """Where *words* are on the page, the last time they are there: left, the line they stand on (a comma goes below it), right, top."""
    text = page.get_textpage()
    whole = text.get_text_range()
    at = whole.rindex(words)
    boxes = [text.get_charbox(index) for index in range(at, at + len(words))]
    return min(b[0] for b in boxes), max(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def _opened_by_a_click(document, page, words: str) -> str:
    raw = pypdfium2.raw
    left, bottom, right, top = _box(page, words)
    link = raw.FPDFLink_GetLinkAtPoint(page, (left + right) / 2, (bottom + top) / 2)
    if not link:
        return ""
    action = raw.FPDFLink_GetAction(link)
    size = raw.FPDFAction_GetURIPath(document, action, None, 0)
    address = ctypes.create_string_buffer(size)
    raw.FPDFAction_GetURIPath(document, action, address, size)
    return address.value.decode()


def _has_a_line_below(page, words: str) -> bool:
    """Whether a row of ink as wide as *words* is just below them, in the picture of the page."""
    scale = 6
    left, bottom, right, _top = _box(page, words)
    height = page.get_height()
    picture = page.render(scale=scale).to_numpy().min(axis=2)
    rows = picture[int((height - bottom - 0.2) * scale) : int((height - bottom + 3) * scale), int((left + 0.5) * scale) : int((right - 0.5) * scale)]
    return bool((rows < 200).all(axis=1).any())


@pytest.mark.parametrize("engine", ["pdflatex", "xelatex"])
@pytest.mark.parametrize("underlined", [True, False])
def test_a_click_on_a_linked_number_opens_it_in_the_catalog(tmp_path, engine, underlined):
    document = _made(tmp_path, engine, underline_links=underlined)
    page = document[0]
    for words, opened in [*LINKED.values(), ("0.31", "claim/fit?part=r2")]:
        assert _opened_by_a_click(document, page, words) == CATALOG + opened, words
        assert _has_a_line_below(page, words) is underlined, words
    assert _opened_by_a_click(document, page, "7.77") == "" and not _has_a_line_below(page, "7.77")


@pytest.mark.parametrize("engine", ["pdflatex", "xelatex"])
def test_the_lines_move_nothing_on_the_page(tmp_path, engine):
    """A caption or the text below a heading stood lower with the line than without, a blank at the start of a label was
    doubled, and a label with ``\\(...\\)`` stopped LaTeX."""
    body = "\n\n".join(rf"\subsection{{On \cbcheck{{{label}}}{{claim/fit\#r2}}}}" + f"\nIt is \\cbcheck{{{label}}}{{claim/fit\\#r2}} now." for label in LABELS)
    plain, lined = (
        [
            (text.get_text_range(index, 1), text.get_charbox(index))
            for page in _made(tmp_path / str(underlined), engine, body, underline_links=underlined)
            for text in [page.get_textpage()]
            for index in range(text.count_chars())
        ]
        for underlined in (False, True)
    )
    assert len(plain) > 300 and [char for char, _box in lined] == [char for char, _box in plain]
    moved = [(char, was, now) for (char, was), (_char, now) in zip(plain, lined) if char.strip() and max(abs(a - b) for a, b in zip(was, now)) > 0.6]
    assert not moved, moved[:3]


def test_lines_without_links_are_refused(tmp_path):
    project = _paper(tmp_path / "paper")
    said = CliRunner().invoke(main, ["export", "tex", str(tmp_path / "out.tex"), "--underline-links", "--project-dir", str(project)])
    assert said.exit_code == 1 and "--underline-links needs --catalog-url" in said.output, said.output
    assert not (tmp_path / "out.tex").exists()
