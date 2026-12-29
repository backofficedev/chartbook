"""A document declared under ``[files]``, the paper as a PDF, is on its page of a site to be opened.

Its page named the file and its size and gave no way to read it. A site
built from a folder copies the document beside its pages; a catalog offers
the copy in its newest snapshot's own site, which is laid out with the
snapshot's documents and without its data. What is data stays where it was:
a folder of files, a file of any other kind.
"""

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import snapshot as snapshots
from chartbook.cli import main
from tests.fixtures import use_site

MANIFEST = """\
[project]
id = "acme/outlook"
name = "Outlook"
[scripts]
build = "echo built"
[files.paper]
name = "The outlook as published"
path = "./paper/outlook.pdf"
[files.sheet]
path = "./paper/backup.docx"
[files.raw]
path = "./filings"
[files.log]
path = "./paper/run.txt"
"""


def _run(folder: Path, line: str):
    with pytest.MonkeyPatch.context() as here:
        here.chdir(folder)
        ran = CliRunner().invoke(main, line.split())
    assert ran.exit_code == 0, f"chartbook {line}: {ran.output}"
    return ran


def _commit(folder: Path, said: str) -> None:
    subprocess.run(["git", "add", "-A"], cwd=folder, check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "-qm", said], cwd=folder, check=True, capture_output=True)


def _pages(site: Path) -> dict:
    said = (site / "site.js").read_text(encoding="utf-8")
    return {record["id"]: record for record in json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))["records"]}


def _seen(site: Path, built) -> str:
    """What a failure shows of a catalog's site that offers no document: what the build said, each snapshot's site, and the copies there are."""
    pages = _pages(site)
    versions = [{k: one.get(k) for k in ("name", "rendered", "present", "site", "writer")} for one in pages.get("acme/outlook", {}).get("snapshots") or []]
    copies = sorted(file.relative_to(site).as_posix() for file in site.rglob("*") if file.is_file() and "files" in file.parts)
    placeholders = [file.read_text(encoding="utf-8", errors="replace")[:600] for file in site.glob("versions/*/*/index.html") if file.stat().st_size < 4000]
    return f"catalog build said: {built.output!r}\nsnapshots: {versions}\ncopies: {copies}\nplaceholders: {placeholders}"


@pytest.fixture
def outlook(tmp_path) -> Path:
    use_site(writer="react")
    folder = tmp_path / "outlook"
    for name, content in {
        "chartbook.toml": MANIFEST.encode(), "README.md": b"# Outlook\n", ".gitignore": b"docs/\n_docs*/\n",
        "paper/outlook.pdf": b"%PDF-1.4 the paper", "paper/backup.docx": b"PK\x03\x04 a document", "paper/run.txt": b"a log\n",
        "filings/a.pdf": b"%PDF-1.4 a filing", "filings/b.txt": b"two\n",
    }.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    _commit(folder, "first")
    return folder


def test_a_site_copies_a_document_for_its_page_and_no_data(outlook, tmp_path):
    site = tmp_path / "site"
    _run(outlook, f"docs build -f {site}")
    pages = _pages(site)
    paper = pages["acme/outlook:file/paper"]["document"]
    assert paper == {"href": "_static/acme--outlook/files/paper.pdf", "name": "outlook.pdf", "size_bytes": 18}
    assert (site / paper["href"]).read_bytes() == b"%PDF-1.4 the paper"
    assert pages["acme/outlook:file/sheet"]["document"]["name"] == "backup.docx"
    # A folder of files, though a PDF is among them, and a file that is no document: listed, and not copied
    assert "document" not in pages["acme/outlook:file/raw"] and "document" not in pages["acme/outlook:file/log"]
    assert sorted(file.name for file in (site / "_static" / "acme--outlook" / "files").iterdir()) == ["paper.pdf", "sheet.docx"]
    # A second build keeps the copy: it is one of the site's files
    _run(outlook, f"docs build -f {site}")
    assert (site / paper["href"]).is_file()


def test_a_catalog_offers_the_copy_of_its_newest_snapshot(outlook, shell_in_other_processes):
    _run(outlook, "run --snapshot")
    built = _run(outlook, "catalog build")
    site = Path.home() / ".chartbook" / "docs"
    assert "document" in _pages(site)["acme/outlook:file/paper"], _seen(site, built)
    first = _pages(site)["acme/outlook:file/paper"]["document"]
    assert first["href"].startswith("versions/acme--outlook/") and first["href"].endswith("/_static/acme--outlook/files/paper.pdf")
    assert (site / first["href"]).read_bytes() == b"%PDF-1.4 the paper"
    assert "document" not in _pages(site)["acme/outlook:file/raw"]
    assert not list(site.rglob("a.pdf")), "a folder of files is data: none of it is in a catalog's site"
    # The paper goes out again: the page offers the newest snapshot's
    (outlook / "paper" / "outlook.pdf").write_bytes(b"%PDF-1.4 the paper, revised")
    _commit(outlook, "revised")
    _run(outlook, "run --snapshot")
    _run(outlook, "catalog build")
    second = _pages(site)["acme/outlook:file/paper"]["document"]
    assert second["href"] != first["href"] and (site / second["href"]).read_bytes() == b"%PDF-1.4 the paper, revised"


def test_a_snapshot_laid_out_without_its_data_has_its_documents(outlook, tmp_path):
    """A version rendered for a catalog is laid out with no data: a files asset was data whatever it was, the paper too."""
    _run(outlook, "run --snapshot")
    store = snapshots.default_store()
    (taken,) = [one for one in snapshots.all_snapshots(store) if one.pipeline == "acme/outlook"]
    laid = snapshots.materialize(taken, tmp_path / "laid", store, data=False, published_only=True)
    assert (tmp_path / "laid" / "paper" / "outlook.pdf").read_bytes() == b"%PDF-1.4 the paper"
    assert (tmp_path / "laid" / "paper" / "backup.docx").is_file()
    assert not (tmp_path / "laid" / "filings").exists() and not (tmp_path / "laid" / "paper" / "run.txt").exists()
    assert sorted(laid.from_index) == ["acme/outlook:file/log", "acme/outlook:file/raw"]


def test_a_document_that_the_store_does_not_have_is_shown_from_the_index(outlook, tmp_path, shell_in_other_processes):
    """The data need not be in the store for a version's pages to be built, and a document that is not there stops nothing."""
    _run(outlook, "run --snapshot")
    store = snapshots.default_store()
    (taken,) = [one for one in snapshots.all_snapshots(store) if one.pipeline == "acme/outlook"]
    held = [file for file in Path(str(store)).rglob("outlook.pdf") if file.is_file()]
    assert held, "the store keeps the paper"
    for file in held:
        file.chmod(0o600)  # a store's file is read-only, and Windows removes none that is
        file.unlink()
    laid = snapshots.materialize(taken, tmp_path / "laid", store, data=False, published_only=True)
    assert not (tmp_path / "laid" / "paper" / "outlook.pdf").exists() and "acme/outlook:file/paper" in laid.from_index
    built = _run(outlook, "catalog build")
    pages = _pages(Path.home() / ".chartbook" / "docs")
    assert "document" not in pages["acme/outlook:file/paper"]
    assert "document" in pages["acme/outlook:file/sheet"], _seen(Path.home() / ".chartbook" / "docs", built)


@pytest.mark.parametrize(
    ("record", "is_one"),
    [
        ({"path": "./paper/outlook.pdf"}, True),
        ({"path": "paper/Outlook.PDF"}, True),
        ({"path": "./paper/outlook.pdf", "files": [{"path": "outlook.pdf", "size_bytes": 5}]}, True),
        ({"path": "./filings"}, False),
        ({"path": "./papers/*.pdf"}, False),
        ({"path": "./data/rows.csv"}, False),
        ({"path": "./data/workbook.xlsx"}, False),
        ({"path": "./page.html"}, False),
        ({"path": "./paper/outlook.pdf", "size_bytes": snapshots.MAX_DOCUMENT_BYTES + 1}, False),
        ({"path": "./outlook.pdf", "files": [{"path": "a", "size_bytes": 1}, {"path": "b", "size_bytes": 1}]}, False),
        ({"path": "./paper/outlook.pdf", "kind": "Dataframe"}, False),
    ],
    ids=["a PDF", "an ending in capitals", "as a site's record lists it", "a folder", "a glob", "a data file", "a spreadsheet", "a page that runs scripts", "too large", "a folder named as a file", "not a files asset"],
)
def test_what_a_document_is(record, is_one):
    said = {"kind": record.get("kind", "File"), "size_bytes": record.get("size_bytes", 5), "location": {"kind": "file", "path": record["path"]}}
    if "files" in record:
        said["files"] = record["files"]
    assert snapshots.is_document(said) is is_one


def test_a_path_that_climbs_and_stays_inside_the_project_is_the_file_it_names(outlook, shell_in_other_processes):
    """``paper/../paper/outlook.pdf``: a run and a snapshot took it, and the catalog could not build that snapshot's site."""
    manifest = MANIFEST.replace('"./paper/', '"./filings/../paper/') + (
        '[notes.n]\npath = "filings/../n.md"\npublish = false\n[charts.c]\npath = "filings/../c.html"\n[dataframes.d]\npath = "filings/../d.csv"\ndocs_path = "filings/../paper/../d.md"\n'
    )
    (outlook / "chartbook.toml").write_text(manifest.replace('name = "Outlook"', 'name = "Outlook"\ntex_files = ["filings/../p.tex"]'), encoding="utf-8", newline="\n")
    for name, text in {"n.md": "# A draft of mine\n", "c.html": "<p>c</p>\n", "d.csv": "a\n1\n", "d.md": "Of d.\n", "p.tex": "x\n"}.items():
        (outlook / name).write_text(text, encoding="utf-8", newline="\n")
    _commit(outlook, "climbs")
    _run(outlook, "run --snapshot")
    store = snapshots.default_store()
    (taken,) = [one for one in snapshots.all_snapshots(store) if one.pipeline == "acme/outlook"]
    built = _run(outlook, "catalog build")
    site = Path.home() / ".chartbook" / "docs"
    assert "could not be" not in built.output, built.output
    pages = _pages(site)
    assert "document" in pages["acme/outlook:file/paper"], _seen(site, built)
    assert {"acme/outlook:chart/c", "acme/outlook:d"} <= set(pages)
    # What is not published was found by the path as it is written, so a note's text was laid out for a published site
    snapshots.materialize(taken, outlook.parent / "laid", store, data=False, published_only=True)
    assert (outlook.parent / "laid" / "d.md").is_file() and not (outlook.parent / "laid" / "n.md").exists()


@pytest.mark.parametrize("second", ["./paper/outlook.pdf", "paper/outlook.pdf", "filings/../paper/outlook.pdf"])
def test_a_file_declared_twice_is_not_published_where_one_says_publish_false(outlook, second, shell_in_other_processes):
    """``publish = false`` wins: the file was copied into the catalog, and staged by ``chartbook publish``, by its other entry."""
    twice = MANIFEST.replace('path = "./paper/outlook.pdf"', 'path = "./paper/outlook.pdf"\npublish = false') + f'[files.again]\npath = "{second}"\n'
    (outlook / "chartbook.toml").write_text(twice, encoding="utf-8", newline="\n")
    _commit(outlook, "twice")
    said = "[files.again] and [files.paper] declare one file, paper/outlook.pdf, with a different publish: it is not published"
    checked = _run(outlook, "run --check").output
    assert " ".join(checked.split()).count(said) == 1, checked
    assert said in json.dumps(json.loads(_run(outlook, "run --check --json").stdout)["warnings"])
    _run(outlook, "run --snapshot")
    _run(outlook, "catalog build")
    site = Path.home() / ".chartbook" / "docs"
    assert not list(site.rglob("*.pdf")) and "acme/outlook:file/again" not in _pages(site) and "document" in _pages(site)["acme/outlook:file/sheet"]
    _run(outlook, "publish --publish-dir ../staged")
    assert not list((outlook.parent / "staged").rglob("outlook.pdf")) and list((outlook.parent / "staged").rglob("backup.docx"))
    # Two entries that say the same are no matter, and both are published
    (outlook / "chartbook.toml").write_text(twice.replace("publish = false\n", ""), encoding="utf-8", newline="\n")
    assert "declare one file" not in _run(outlook, "run --check").output
