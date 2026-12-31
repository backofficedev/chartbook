"""What the documentation's pages and its example files must hold to, that a build of the site passes over."""

import importlib.util
import json
import re
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
#: The pages with admonitions of MyST, and what an agent or a new project reads
SOURCES = sorted(
    path for folder in ("docs_src", "template", "src/chartbook/skills") for path in (ROOT / folder).rglob("*.md")
    if "apidocs" not in path.parts
)
#: The admonitions whose title is always their own name, and that take what follows it as their text
_NO_TITLE = re.compile(r"^\s*(?::{3,}|`{3,})\{(?:note|tip|hint|warning|caution|danger|error|attention|important|seealso)\}[ \t]+\S.*$", re.M)


def _titles_that_are_none(text: str) -> list[str]:
    return [match[0].strip() for match in _NO_TITLE.finditer(text)]


def test_an_admonitions_title_is_shown_as_one():
    """`:::{note} Coming from an older ChartBook?` was shown as "Note", and its title ran into the first sentence."""
    wrong = [f"{path.relative_to(ROOT).as_posix()}: {line}" for path in SOURCES for line in _titles_that_are_none(path.read_text(encoding="utf-8"))]
    assert not wrong, "Write :::{admonition} Title, and under it :class: note.\n" + "\n".join(wrong)


@pytest.mark.parametrize("text, found", [
    (":::{note} A title\ntext\n:::\n", [":::{note} A title"]),
    ("```{warning} A title\ntext\n```\n", ["```{warning} A title"]),
    ("::::{tip} A title\n", ["::::{tip} A title"]),
    (":::{note}\ntext\n:::\n", []),
    (":::{admonition} A title\n:class: note\n\ntext\n:::\n", []),
])
def test_the_rule_finds_such_a_title(text, found):
    assert _titles_that_are_none(text) == found


# --- The demo catalog and the example PDF (docs_src/_demo/make_demo_catalog.py) ---------------------


def _demo():
    spec = importlib.util.spec_from_file_location("make_demo_catalog", ROOT / "docs_src" / "_demo" / "make_demo_catalog.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


DEMO = _demo()


def test_the_example_pdf_is_fit_to_be_public():
    text = DEMO.pdf_text(ROOT / DEMO.PDF)
    assert DEMO.found_in("the PDF", text, [b"/Users/", b"/home/", b"C:\\Users", b"/private/"]) == []
    links = [link.decode() for link in DEMO._LINK.findall(text)]
    assert links and all(link.startswith(DEMO.ADDRESS + "/#/p/") for link in links)


def _a_pdf(path: Path, *links: str) -> Path:
    """The least that a PDF has of what is looked at: links as they are, and text that is compressed."""
    annotations = b"".join(b"<</S/URI/URI(" + link.encode() + b")>>\n" for link in links)
    path.write_bytes(b"%PDF-1.5\n" + annotations + b"stream\n" + zlib.compress(b"made in /secret/folder") + b"\nendstream\n")
    return path


def test_the_demo_script_stops_on_what_is_not_public(tmp_path):
    site = tmp_path / "site"
    (site / "vendor").mkdir(parents=True)
    (site / "index.json").write_text(json.dumps({"records": [{"id": "me/rates:claim/slope"}]}), encoding="utf-8", newline="\n")
    (site / "site.js").write_text("by lee@example.com", encoding="utf-8", newline="\n")
    (site / "vendor" / "lib.js").write_text("a@b.com, and /secret/folder", encoding="utf-8", newline="\n")
    pdf = _a_pdf(tmp_path / "paper.pdf", f"{DEMO.ADDRESS}/#/p/me--rates/claim/slope?part=x", f"{DEMO.ADDRESS}/#/p/me--rates/claim/gone")
    assert DEMO.check(site, pdf, [b"/secret/folder"]) == [
        "site.js: lee@example.com",
        "vendor/lib.js: /secret/folder",
        "paper.pdf: /secret/folder",
        f"paper.pdf: no page in the catalog for {DEMO.ADDRESS}/#/p/me--rates/claim/gone",
    ]
