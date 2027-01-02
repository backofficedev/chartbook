"""What the documentation's pages and its example files must hold to, that a build of the site passes over."""

import importlib.util
import json
import re
import subprocess
import zlib
from pathlib import Path

import pytest

from chartbook import identity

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


def test_a_diagram_is_shown_in_a_drawing_for_each_screen():
    """Four images: for a wide screen and a phone, each light and dark. A wide one alone cannot be read on a phone."""
    image = re.compile(r"\{image\} \S*/diagrams/(\S+?)(-tall)?-(light|dark)\.svg\n:alt: .*\n:class: only-(light|dark) cb-(wide|tall)\n")
    shown = {}
    for page in SOURCES:
        text = page.read_text(encoding="utf-8")
        found = image.findall(text)
        assert len(found) == len(re.findall(r"\{image\} \S*/diagrams/", text)), page
        for name, tall, mode, only, shape in found:
            assert (only, shape) == (mode, "tall" if tall else "wide"), (page, name)
            shown.setdefault((page.name, name), []).append((mode, shape))
    assert shown
    every = [(mode, shape) for mode in ("dark", "light") for shape in ("tall", "wide")]
    assert {which: sorted(drawings) for which, drawings in shown.items()} == dict.fromkeys(shown, every)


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
    assert links and all(link.startswith(f"{DEMO.ADDRESS}/#/p/") for link in links)


@pytest.mark.parametrize("local", [True, False])
def test_the_demo_script_gives_each_clone_its_github_address(tmp_path, local):
    """A project cloned from this computer has the ID and the links it has when it is cloned from GitHub."""
    here, root, typed = tmp_path / "projects", tmp_path / "root", []
    root.mkdir()
    name = DEMO.PROJECTS[2]
    github = f"https://github.com/backofficedev/{name}.git"

    def run(*command, cwd=root):
        typed.append(command)
        if local:  # from GitHub the commands are looked at, and not run
            subprocess.run(command, cwd=cwd, check=True)

    if local:
        subprocess.run(["git", "init", "--quiet", str(here / name)], check=True)
        (here / name / "chartbook.toml").write_text("[project]\n", encoding="utf-8", newline="\n")
        who = ["-c", "user.name=Lee", "-c", "user.email=lee@example.invalid"]
        subprocess.run(["git", "add", "-A"], cwd=here / name, check=True)
        subprocess.run(["git", *who, "commit", "--quiet", "-m", "Not pushed"], cwd=here / name, check=True)
    DEMO.clone(name, here if local else None, root, run)
    assert typed[0][3] == (str(here.resolve() / name) if local else github)
    assert typed[1] == ("git", "remote", "set-url", "origin", github)
    if local:
        assert (root / name / "chartbook.toml").is_file()
        assert identity.remote_to_web_url(identity.get_git_remote_url(root / name)) == github.removesuffix(".git")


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


def test_the_pictures_that_sphinx_puts_on_a_page_of_its_own_are_there():
    """The site's theme has none of Sphinx's own, and the index of modules asked for one that was not there (404)."""
    sphinx = pytest.importorskip("sphinx")
    templates = (Path(sphinx.__file__).parent / "themes/basic").glob("*.html")
    named = {name for page in templates for name in re.findall(r"_static/([\w.-]+\.(?:png|gif|svg))", page.read_text(encoding="utf-8"))}
    assert "minus.png" in named
    assert not {name for name in named if not (ROOT / "docs_src/_static" / name).is_file()}
