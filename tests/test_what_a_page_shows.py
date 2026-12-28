"""What the pages of a site show of files that people do write: found by opening pages in a browser (2026-12-27).

``tests/test_sites_in_a_browser.py`` opens them; these read what the writers wrote, and need no browser.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

PICTURE = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c49444154789c63f8cfc00000030101"
    "00c9fe92ef0000000049454e44ae426082"
)


def _chartbook(folder, line, writer="react"):
    from chartbook.cli import main

    with pytest.MonkeyPatch.context() as here:
        here.chdir(folder)
        here.setenv("CHARTBOOK_SITE_WRITER", writer)
        here.delenv("CHARTBOOK_SITE_THEME", raising=False)
        result = CliRunner().invoke(main, line.split())
    assert result.exit_code == 0, f"chartbook {line}: {result.output}"
    return result.output


def _project(folder, manifest, files):
    """A committed pipeline of *files*, by their paths, with *manifest* after its ``[project]``."""
    for name, content in {"README.md": "# P\n", **files}.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/shown"\n[scripts]\nbuild = "echo built"\n' + manifest, encoding="utf-8")
    (folder / ".gitignore").write_text("docs/\n_docs*/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    subprocess.run(["git", "add", "-A"], cwd=folder, check=True)
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "-qm", "first"], cwd=folder, check=True)
    return folder


def _records(site):
    said = (site / "site.js").read_text(encoding="utf-8")
    return {record["id"]: record for record in json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))["records"]}


def _catalog(folder, writer="react"):
    _chartbook(folder, "run --snapshot", writer)
    _chartbook(folder, "catalog build", writer)
    return Path.home() / ".chartbook" / "docs"


def test_a_catalog_shows_a_table_that_is_a_display_file(tmp_path):
    """Its page said that nothing was recorded to show, though the snapshot has the file."""
    folder = _project(tmp_path, "\n".join(
        f'[tables.{name}]\npath = "./{file}"' + ('\npreview_path = "./a.png"' if name == "data" else "")
        for name, file in {"picture": "a.png", "page": "b.html", "text": "c.md", "paper": "d.pdf", "data": "e.csv"}.items()
    ).replace('"./e.csv"', '"./e.csv"\nkey_cols = ["k"]') + "\n", {
        "a.png": PICTURE, "b.html": "<table><tr><td>1</td></tr></table>", "d.pdf": b"%PDF-1.4\n", "e.csv": "k,v\na,1\n",
        "c.md": "| a | b |\n|---|--:|\n| 1 | <b onclick=x()>2</b> |\n",
    })
    site = _catalog(folder)
    records = _records(site)
    shown = {name: records[f"acme/shown:table/{name}"] for name in ("picture", "page", "text", "paper", "data")}
    assert {name: shown[name].get("file_kind") for name in ("picture", "page", "text", "paper")} == {"picture": "image", "page": "html", "text": "md", "paper": "pdf"}
    for name in ("picture", "page", "paper"):
        assert (site / shown[name]["file"]).is_file(), name
    assert (site / shown["picture"]["file"]).read_bytes() == PICTURE
    assert "Content-Security-Policy" in (site / shown["page"]["file"]).read_text(encoding="utf-8")
    assert "| a | b |" in shown["text"]["md_text"] and "<b onclick" not in shown["text"]["md_text"]
    assert shown["data"]["preview_kind"] == "image" and (site / shown["data"]["preview_file"]).is_file()


@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_a_catalog_of_another_writer_shows_it_too(tmp_path, writer):
    folder = _project(tmp_path, '[tables.picture]\npath = "./a.png"\n[tables.data]\npath = "./e.csv"\nkey_cols = ["k"]\npreview_path = "./a.png"\n', {"a.png": PICTURE, "e.csv": "k,v\na,1\n"})
    site = _catalog(folder, writer)
    for name in ("picture", "data"):
        page = next(site.glob(f"cb/tables/acme--shown/{name}*/index.html"), site / f"cb/tables/acme--shown/{name}.html")
        named = re.findall(r'<img[^>]* src="([^"]*versions/[^"]*)"', page.read_text(encoding="utf-8"))
        assert named and all((page.parent / one).resolve().read_bytes() == PICTURE for one in named), name
