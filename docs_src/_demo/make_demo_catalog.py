"""The demo catalog on the web, and the example PDF whose numbers link into it.

Run from the repository root: ``uv run python docs_src/_demo/make_demo_catalog.py``. It does what the
tutorial says (docs_src/tutorials/explore-a-catalog.md), with the ChartBook of this checkout: it clones
the four public projects, builds and snapshots them, and builds the catalog. It writes

- ``_build/demo-catalog/``, the catalog's site, which a release puts at
  https://backofficedev.github.io/demo-catalog/ (docs_src/contributing.md, "Building a release");
- ``docs_src/_static/examples/us-rates-outlook.pdf``, the paper, with a link into that catalog on each number;
- ``docs_src/_static/screenshots/report-pdf-spread-*.png``, the picture of two of its pages on the docs' home page;
- ``docs_src/_static/screenshots/tutorial-proofread.png``, the top of a page of it, in the tutorial and the guides.

``--projects-in FOLDER`` clones them from a folder that holds the four, as they are committed there, for a release
whose projects are not pushed yet. Each clone's ``origin`` is its GitHub address all the same, which gives a
pipeline its ID and the catalog its links, and what the paper cites of the others is read from that folder too.

It publishes nothing. Before it writes either, it looks through both for what must not be public: this
computer's folders and name, and email addresses. It stops where it finds one, or where a link of the
PDF has no page in the catalog.

It needs git, uv, the network, ``xelatex``, ``pdftoppm`` (of Poppler), and the app that draws a site (``cd web && npm ci && npm run
build``). Nothing under ``~/.chartbook`` is read or written: the home folder is a temporary one.
"""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from urllib.parse import unquote

from PIL import Image

from chartbook.writers import react

ADDRESS = "https://backofficedev.github.io/demo-catalog"
#: In the order the tutorial builds them, each after what it reads
PROJECTS = ("us-treasury-curve", "treasury-rate-forecasts", "us-rates-outlook", "us-macro-indicators")
#: The paper's title, as LaTeX, for the PDF's own record of it
TITLE = r"U.S. Treasury Yields \& Rate Forecast"
#: What the repository that serves the catalog says of itself
README = f"""# ChartBook demo catalog

The catalog that [ChartBook's tutorial](https://backofficedev.github.io/chartbook/tutorials/explore-a-catalog.html) makes: {ADDRESS}/

Every file here is generated. To change one, see "The docs and the demo catalog" in
[ChartBook's contributing page](https://backofficedev.github.io/chartbook/contributing.html).
"""
SITE = Path("_build/demo-catalog")
PDF = Path("docs_src/_static/examples/us-rates-outlook.pdf")
#: The picture of the paper on the docs' home page, by the look of the site it is for: the colors around the pages and of their edge
SPREAD = {
    "light": ((243, 244, 246), (203, 213, 225)),
    "dark": ((15, 23, 42), (51, 65, 85)),
}
#: The cover, and the page of the chart that ChartBook draws, with linked numbers above it
SPREAD_PAGES = (1, 6)
#: The page of the tutorial's picture, with linked numbers in its text and in its table, and the part of it that is shown, at 170 dots per inch
PROOFREAD_PAGE, PROOFREAD_PART = 5, (60, 170, 1385, 1270)
#: Files of the shell and of Plotly, minified: no words of ours, and much that looks like an address
_LIBRARIES = {"vendor", "assets"}
_EMAIL = re.compile(rb"[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:com|org|net|edu|gov|io|dev|local)\b")
_LINK = re.compile(rb"/URI\s*\((.*?)(?<!\\)\)", re.S)


def clone(name: str, projects_in: Path | None, root: Path, typed) -> None:
    """The project *name* in *root*, from GitHub or from *projects_in*, with its GitHub address as ``origin``."""
    address = f"https://github.com/backofficedev/{name}.git"
    typed("git", "clone", "--quiet", str(projects_in.resolve() / name) if projects_in else address, name)
    typed("git", "remote", "set-url", "origin", address, cwd=root / name)


def build(root: Path, projects_in: Path | None = None) -> tuple[Path, Path]:
    """The tutorial's catalog and paper, made in *root*: the site's folder and the PDF."""
    home, temporary = root / "home", root / "tmp"
    home.mkdir()
    temporary.mkdir()
    env = {name: value for name, value in os.environ.items() if not name.startswith("CHARTBOOK_") and name != "VIRTUAL_ENV"}
    env.update(HOME=str(home), USERPROFILE=str(home), CHARTBOOK_CATALOG_URL=ADDRESS, CHARTBOOK_NO_UPDATE_CHECK="1", TZ="UTC")
    # Every temporary folder of a build is under *root* too, so that `check` finds the name of any that was written down
    env.update(dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(temporary)))
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    # The build of each project has an environment of its own: it uses this checkout's ChartBook too
    env["PYTHONPATH"] = str(Path(react.__file__).parents[2])
    chartbook = str(Path(sys.executable).with_name("chartbook.exe" if os.name == "nt" else "chartbook"))

    def typed(*command, cwd=root):
        subprocess.run(command, cwd=cwd, env=env, check=True)

    if projects_in:
        # The paper's lockfile names the commits of the projects it cites: those of the folder, where GitHub has older ones
        for name in PROJECTS:
            typed("git", "config", "--global", f"url.{(projects_in.resolve() / name).as_posix()}.insteadOf", f"https://github.com/backofficedev/{name}")
    typed(chartbook, "catalog", "init", "--title", "ChartBook Demo Catalog")
    for name in PROJECTS:
        clone(name, projects_in, root, typed)
        for command in (("trust", "."), ("run",), ("snapshot",)):
            typed(chartbook, *command, cwd=root / name)
    typed(chartbook, "catalog", "build")
    # The paper gives its PDF no title, and a browser's tab then shows the file's name. One more pass, after the
    # snapshots, gives it one: the project's own files stay as they are
    paper = root / "us-rates-outlook" / "paper"
    titled = rf"\AtBeginDocument{{\hypersetup{{pdftitle={{{TITLE}}}}}}}\input{{main.tex}}"
    typed("xelatex", "-interaction=batchmode", "-halt-on-error", "-jobname=main-proofread", titled, cwd=paper)
    return home / ".chartbook" / "docs", paper / "main-proofread.pdf"


def page_of(pdf: Path, page: int, dots: int, scratch: Path) -> Image.Image:
    """One page of *pdf* as a picture, at *dots* per inch."""
    subprocess.run(["pdftoppm", "-r", str(dots), "-f", str(page), "-l", str(page), "-singlefile", "-png", str(pdf), str(scratch / f"page-{page}")], check=True)
    with Image.open(scratch / f"page-{page}.png") as image:
        return image.convert("RGB")


def pictures(pdf: Path, scratch: Path, to: Path) -> None:
    """The tutorial's picture, and two pages side by side for the docs' home page: one file for each look of the site."""
    page_of(pdf, PROOFREAD_PAGE, 170, scratch).crop(PROOFREAD_PART).save(to / "tutorial-proofread.png", optimize=True)
    pages = []
    for page in SPREAD_PAGES:
        image = page_of(pdf, page, 150, scratch)
        pages.append(image.resize((round(image.width * 838 / image.height), 838), Image.Resampling.LANCZOS))
    width = pages[0].width + 4
    for look, (around, edge) in SPREAD.items():
        spread = Image.new("RGB", (2 * width + 80, 896), around)
        for at, page in enumerate(pages):
            left = 28 + at * (width + 24)
            spread.paste(edge, (left, 27, left + width, 27 + 842))
            spread.paste(page, (left + 2, 29))
        spread.save(to / f"report-pdf-spread-{look}.png", optimize=True)


def pdf_text(pdf: Path) -> bytes:
    """A PDF's bytes with each compressed part written out, so that a search finds what is in it."""
    raw = pdf.read_bytes()
    parts = [raw]
    for stream in re.finditer(rb"stream\r?\n", raw):
        try:
            parts.append(zlib.decompressobj().decompress(raw[stream.end():]))
        except zlib.error:  # a picture, or a part that is not compressed: it is in *raw*
            continue
    return b"\n".join(parts)


def not_public(root: Path) -> list[bytes]:
    """What of this computer must be in neither: its folders, its name, and the address git signs with."""
    email = subprocess.run(["git", "config", "user.email"], capture_output=True, text=True, encoding="utf-8").stdout.strip()
    folders = {str(place) for path in (root, Path.home()) for place in (path, path.resolve())}
    return [word.encode() for word in (*folders, *(folder.replace("\\", "/") for folder in folders), platform.node(), email) if word]


def found_in(name: str, content: bytes, words: list[bytes], emails: bool = True) -> list[str]:
    said = [f"{name}: {word.decode()}" for word in words if word in content]
    if emails:
        said += [f"{name}: {address.decode()}" for address in sorted(set(_EMAIL.findall(content)))]
    return said


def check(site: Path, pdf: Path, words: list[bytes]) -> list[str]:
    """What is wrong with the two: something private in one, or a link of the PDF that leads nowhere."""
    problems = []
    for file in sorted(path for path in site.rglob("*") if path.is_file()):
        relative = file.relative_to(site)
        ours = not _LIBRARIES & set(relative.parts)
        problems += found_in(relative.as_posix(), file.read_bytes(), words, emails=ours)
    text = pdf_text(pdf)
    problems += found_in(pdf.name, text, words)
    links = [link.decode().replace("\\", "") for link in _LINK.findall(text)]
    inside = [link for link in links if link.startswith(ADDRESS + "/")]
    if not inside:
        problems.append(f"{pdf.name}: no number links into {ADDRESS}")
    index = json.loads((site / "index.json").read_text(encoding="utf-8"))
    pages = {record["id"] for record in index["records"]}
    for link in sorted(set(inside)):
        _, _, route = unquote(link).partition("#/p/")
        pipeline, _, asset = route.partition("?")[0].partition("/")
        if f"{pipeline.replace('--', '/')}:{asset}" not in pages:
            problems.append(f"{pdf.name}: no page in the catalog for {link}")
    print(f"{len(links)} links in {pdf.name}, {len(set(inside))} different ones into the catalog")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--site", type=Path, default=SITE, help=f"Where the catalog's site goes (default: {SITE.as_posix()})")
    parser.add_argument("--pdf", type=Path, default=PDF, help=f"Where the PDF goes (default: {PDF.as_posix()})")
    parser.add_argument("--projects-in", type=Path, metavar="FOLDER", help="Clone the four projects from this folder, not from GitHub")
    arguments = parser.parse_args()
    if not react.is_installed():
        sys.exit("The app that draws a site is not built. In web/: npm ci, then npm run build.")
    for needed in ("xelatex", "pdftoppm"):
        if not shutil.which(needed):
            sys.exit(f"The PDF and its picture need {needed}, and there is none on PATH.")
    with tempfile.TemporaryDirectory(prefix="cbdemo-") as scratch:
        root = Path(scratch)
        site, pdf = build(root, arguments.projects_in)
        problems = check(site, pdf, not_public(root))
        if problems:
            sys.exit("\n".join(["Nothing was written. To put right first:", *problems]))
        shutil.rmtree(arguments.site, ignore_errors=True)
        shutil.copytree(site, arguments.site)
        (arguments.site / ".nojekyll").touch()  # GitHub Pages then serves every file as it is
        (arguments.site / "README.md").write_text(README, encoding="utf-8", newline="\n")
        arguments.pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pdf, arguments.pdf)
        pictures(pdf, root, Path("docs_src/_static/screenshots"))
    size = sum(file.stat().st_size for file in arguments.site.rglob("*") if file.is_file())
    print(f"Wrote {arguments.site.as_posix()} ({size / 1e6:.0f} MB) and {arguments.pdf.as_posix()} ({arguments.pdf.stat().st_size / 1e3:.0f} KB)")


if __name__ == "__main__":
    main()
