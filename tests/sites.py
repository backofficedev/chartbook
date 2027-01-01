"""What the tests of whole sites share: a pipeline with an asset of every kind, whose text fields say what a test gives.

The fields are taken from the manifest's own lists (``PROJECT_DEFAULTS``, ``_ASSET_KEYS``), so that a field added to
those is given the text too, with nobody having to remember it. A field that takes no text is in :data:`NOT_TEXT`
with why: one that is new and refuses the text stops the tests until it is there.
"""

import base64
import csv
import io
import json
import re
import subprocess
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import manifest

PICTURE = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAGklEQVR4nGNk+M9AEmAiTfmohlENQ0kDAwMAUQABHxRkZ6sAAAAASUVORK5CYII="
)
WRITERS = ("react", "sphinx", "mkdocs")
SECTIONS = {
    "charts": "chart", "dataframes": "dataframe", "tables": "table", "claims": "claim", "models": "model", "files": "files asset",
    "notebooks": "notebook", "notes": "note",
}

#: The fields that take no text of any kind, and why
NOT_TEXT = {
    **dict.fromkeys(("path", "preview_path", "excel_path", "data_path", "body_path", "metrics_path", "table_path", "docs_path", "code"), "names a file"),
    **dict.fromkeys(("docs", "body"), "is Markdown, which a page renders"),
    **dict.fromkeys(("depends_on", "trained_on", "derived_from", "dataframe", "aliases", "table", "query", "source"), "names something that must be there"),
    **dict.fromkeys(("publish", "keep", "lock", "lock_output", "lead", "order", "tier", "contact_required", "pre_approved"), "is yes or no, or a number"),
    **dict.fromkeys(("format", "read_options", "units", "unit", "bounds", "values", "data", "series", "verified_by", "key_col", "key_cols", "date_col", "order_by", "x", "y", "y2", "type", "shown_by"), "has a grammar of its own, which refuses what is not in it"),
    **dict.fromkeys(("as_of", "license_expiration", "start_date", "end_date"), "is a date"),
}
PROJECT_NOT_TEXT = {
    **dict.fromkeys(("type", "id", "requires_chartbook"), "has a grammar of its own, which refuses what is not in it"),
    **dict.fromkeys(("repo_url", "site_url"), "is an address"),
    **dict.fromkeys(("readme", "logo", "favicon", "site_dir", "scratch", "includes", "reviews", "tex_files"), "names files"),
    "build": "is a command",
    "chart_style": "is colours, or the name of a look",
    **dict.fromkeys(("enable_data_download", "show_reviews", "lock_outputs"), "is yes or no"),
}


def text_fields(section: str) -> list:
    """The fields of an asset of *section* that take a text, or a list of them."""
    return [key for key in manifest._ASSET_KEYS if key not in NOT_TEXT and (key != "collection" or section in ("notes", "notebooks"))]


def chartbook(folder: Path, line: str, writer: str) -> str:
    """Run a command of ChartBook's in *folder*, its sites written by *writer*; what it said."""
    from chartbook.cli import main

    with pytest.MonkeyPatch.context() as here:
        here.chdir(folder)
        here.setenv("CHARTBOOK_SITE_WRITER", writer)
        here.delenv("CHARTBOOK_SITE_THEME", raising=False)
        result = CliRunner().invoke(main, line.split())
    if result.exception is not None and not isinstance(result.exception, SystemExit):
        raise result.exception
    assert result.exit_code == 0, f"chartbook {line}: {result.output}"
    return result.output


def commit(folder: Path, said: str = "Work") -> None:
    if not (folder / ".git").exists():
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=folder, check=True)
    subprocess.run(["git", "add", "-A"], cwd=folder, check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "--allow-empty", "-qm", said], cwd=folder, check=True, capture_output=True)


def put(folder: Path, name: str, content) -> Path:
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


def notebook(*cells) -> str:
    """A notebook of Markdown cells, and of (code, output as HTML) ones."""
    made = [
        {"cell_type": "markdown", "metadata": {}, "source": cell} if isinstance(cell, str) else
        {"cell_type": "code", "metadata": {}, "execution_count": 1, "source": cell[0], "outputs": [{"output_type": "display_data", "metadata": {}, "data": cell[1]}]}
        for cell in cells
    ]
    return json.dumps({"nbformat": 4, "nbformat_minor": 4, "metadata": {}, "cells": made})


def pipeline(folder: Path, texts: dict, project=None) -> dict:
    """A pipeline with one asset of each kind for each of *texts*, by a name for it: every field that takes a text says ``texts[name](field)``,
    and one of ``[project]`` says ``project(field)``.

    :returns: The manifest, as written to ``chartbook.toml``.
    """
    import polars as pl

    folder.mkdir(parents=True, exist_ok=True)
    put(folder, "README.md", "# A pipeline\n\nWhat it is.\n")
    put(folder, "write_up.md", "# A write-up\n\nWords.\n")
    put(folder, ".gitignore", "docs/\n_docs*/\n")
    put(folder, "chart.html", "<html><body><p>a chart</p></body></html>")
    put(folder, "model.bin", b"model")
    put(folder, "files/a.txt", "a")
    raw: dict = {"project": {"id": "acme/texts", "name": "Texts"}, "scripts": {"build": "echo built"}}
    for section in SECTIONS:
        raw[section] = {}
    lists = {key for keys in manifest._ENTITY_LIST_KEYS.values() for key in keys} | {"access_types"}
    for name, said in texts.items():
        frame = f"{name}.parquet"
        pl.DataFrame({"date": ["2020-01-01"], "x": [1.5], said("column"): ["a"]}).write_parquet(folder / frame)
        put(folder, f"{name}.ipynb", notebook("# A notebook\n\nWords."))
        put(folder, f"{name}.md", "# A note\n\nWords.\n")
        own = {
            "charts": {"path": "chart.html", "depends_on": [f"dataframe/{name}"], "docs_path": "write_up.md"},
            "dataframes": {"path": frame, "docs_path": "write_up.md", "series": {"x": {
                key: said(f"series {key}") for key in ("name", "description", "frequency", "source")}}},
            "tables": {"path": "table.csv", "key_col": "key", "docs_path": "write_up.md"},
            "claims": {"body": "It was [5.02](#peak).", "data_path": "values.toml", "docs_path": "write_up.md"},
            "models": {"path": "model.bin", "docs_path": "write_up.md"},
            "files": {"path": "files", "docs_path": "write_up.md"},
            "notebooks": {"path": f"{name}.ipynb"},
            "notes": {"path": f"{name}.md"},
        }
        for section, fields in own.items():
            # and one of its own, which its page shows too
            raw[section][f"{name}_n" if section == "notes" else name] = {
                **{key: [said(key)] if key in lists else said(key) for key in text_fields(section)}, "of_its_own": said("of_its_own"), **fields}
    for key, value in manifest.PROJECT_DEFAULTS.items():
        if project is not None and key not in PROJECT_NOT_TEXT:
            raw["project"][key] = [project(key)] if isinstance(value, list) else project(key)
    put(folder, "chartbook.toml", tomli_w.dumps(raw))
    # What a reviewer says, in any words and fields; and a claim's and a table's data, which hold text too
    said_of = [{
        "asset": f"{kind}/{name}", "scope": "value", "target_hash": f"sha256:{'a' * 64}", "reviewed_at": f"2026-01-02T03:{minute:02}:05Z",
        **{field: said(f"review {field}") for field in ("reviewer", "reviewer_type", "role", "verdict", "comment", "of_its_own")},
    } for minute, (name, said, kind) in enumerate((*text, kind) for text in texts.items() for kind in ("claim", "dataframe", "chart", "model", "table"))]
    put(folder, "reviews/all.toml", tomli_w.dumps({"review": said_of}))
    put(folder, "values.toml", tomli_w.dumps({"peak": 5.02, **{f"text_{number}": said("a claims value") for number, said in enumerate(texts.values())}}))
    rows = io.StringIO()
    csv.writer(rows, lineterminator="\n").writerows([["key", *(f"c{number}" for number in range(len(texts)))], ["a", *(said("cell") for said in texts.values())]])
    put(folder, "table.csv", rows.getvalue())
    commit(folder)
    return raw


def one_of_each(folder: Path) -> None:
    """A pipeline with an asset of each kind, and a file of each kind that a page can be made of."""
    import polars as pl

    put(folder, "README.md", "# A pipeline\n\nWords, first. ![](pictures/readme.png)\n")
    put(folder, "words/write_up.md", "Words of the write-up, first. ![](../pictures/write_up.png)\n")
    put(folder, "words/column.md", "Words of a column, first. ![](../pictures/column.png)\n")
    put(folder, "words/note.md", "# A note\n\nWords, first, of cb:chart/one. ![](../pictures/note.png)\n")
    put(folder, "model.ipynb", notebook("# A notebook\n\nWords, first. ![](pictures/notebook.png)", ("1 + 1", {"text/html": "<b>first</b>"})))
    put(folder, "site_pages/data.md", "# A page\n\nWords, first. ![](pictures/page.png)\n")
    for name in ("pictures/readme.png", "pictures/write_up.png", "pictures/column.png", "pictures/note.png", "pictures/notebook.png", "pictures/in_a_chart.png", "site_pages/pictures/page.png", "logo.png", "preview.png"):
        put(folder, name, PICTURE)
    put(folder, "one.html", '<html><head><script src="beside.js"></script><link rel="stylesheet" href="beside.css"></head><body><p>first</p><img src="pictures/in_a_chart.png"></body></html>')
    put(folder, "beside.css", "/* first */ p { color: red }\n")
    put(folder, "beside.js", "var said = 'first';\n")
    put(folder, "model.bin", b"first")
    put(folder, "scores.json", '{"rmse": 0.1}')
    put(folder, "files/a.txt", "first")
    put(folder, "table.csv", "key,value\na,1\n")
    put(folder, "table.tex", "\\begin{tabular}{l}first\\end{tabular}\n")
    put(folder, "values.toml", "peak = 5.02\n")
    put(folder, ".gitignore", "docs/\n_docs*/\n")
    pl.DataFrame({"date": ["2020-01-01"], "x": [1.5]}).write_parquet(folder / "one.parquet")
    raw = {
        "project": {"id": "acme/again", "name": "Again", "description": "First", "site_dir": "site_pages", "logo": "logo.png"}, "scripts": {"build": "echo built"},
        "charts": {"one": {"name": "One", "path": "one.html", "preview_path": "preview.png", "depends_on": ["dataframe/one"], "docs_path": "words/write_up.md", "tags": ["A"]}},
        "dataframes": {"one": {"name": "One", "path": "one.parquet", "docs_path": "words/write_up.md", "tags": ["A"], "sources": ["CRSP"], "series": {"x": {"name": "X", "docs_path": "words/column.md"}}}},
        "tables": {"one": {"name": "One", "path": "table.tex", "data_path": "table.csv", "key_col": "key"}},
        "claims": {"one": {"name": "One", "body": "It was [5.02](#peak).", "data_path": "values.toml", "depends_on": ["dataframe/one"]}},
        "models": {"one": {"name": "One", "path": "model.bin", "metrics_path": "scores.json", "depends_on": ["dataframe/one"]}},
        "files": {"one": {"name": "One", "path": "files"}},
        "notebooks": {"one": {"name": "One", "path": "model.ipynb"}},
        "notes": {"one_n": {"path": "words/note.md"}},
    }
    assert set(raw) - {"project", "scripts"} == set(SECTIONS)
    put(folder, "chartbook.toml", tomli_w.dumps(raw))
    commit(folder)


def everything_in(content: bytes) -> bytes:
    """A file, and every file that it holds as base64, and what these hold."""
    held = []
    for data in re.findall(rb"(?<![\w+/=])[\w+/]{8,}={0,2}(?![\w+/=])", content):
        data = data.replace(b"_", b"").rstrip(b"=")
        held.append(base64.b64decode(data[:len(data) - (len(data) % 4 == 1)] + b"=" * (-len(data) % 4 % 3)))
    return b"\n".join([content, *held, *(everything_in(one) for one in held if b"base64" in one)])
