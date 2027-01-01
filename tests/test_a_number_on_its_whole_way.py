"""A number from the file it is stored in to every text that cites it, and through a refresh.

What one step takes, the next has to read: a claim whose values were in a ``.json`` file was right in every command of
its own project, and could not be read by the project that cited it. No test of one command finds that. So here one
project stores a number in each way that there is (:data:`STORED`), and another cites each of them in each place where
text may stand (:data:`PLACES`), once for each way to declare the dependency (:data:`DECLARED`). Then the numbers are
refreshed. At each step every citation is held to what is stored: none is passed over, and none fails that is right. That
is asked of each command that reads the numbers: the check, the audit, a snapshot, the build of a site, the catalog's
pages, and the question of what rests on a number.

A new way to store a number, to cite it or to depend on its pipeline goes into one of the three.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import config
from chartbook.cli import main
from chartbook.index import build_index
from chartbook.manifest import load_manifest
from tests.test_claims_lock import _commit, _git

RATES = """\
[project]
id = "acme/rates"
name = "Rates"
includes = ["./more/*.toml"]
[claims.toml]
body = "Words."
data_path = "./values/in toml, été.toml"
[claims.json]
body = "Words."
data_path = "./values/v.json"
[claims.inline]
body = "Words."
data = { v = { value = VALUE, unit = "pct" } }
[claims.body_file]
body_path = "./values/body.md"
data_path = "./values/body.toml"
[claims.several]
body = "Words."
data_path = "./values/several.toml"
[tables.csv]
path = "./values/one key.csv"
key_col = "k"
units = { x = "pct" }
[tables.keys]
path = "./values/two.csv"
key_cols = ["k", "j"]
units = { x = "pct" }
[tables.toml]
path = "./values/table.toml"
[tables.shown]
path = "./values/shown.tex"
data_path = "./values/shown.toml"
[tables.in_place]
path = "./values/shown.tex"
[tables.in_place.data]
v = { value = CELL, unit = "pct" }
"""
ONE = 'v = { value = VALUE, unit = "pct" }\n'
FILES = {
    "README.md": "# Rates\n",
    "more/claims.toml": '[claims.included]\nbody = "Words."\ndata = { v = { value = VALUE, unit = "pct" } }\n',
    "values/in toml, été.toml": ONE,
    "values/v.json": '{"v": {"value": VALUE, "unit": "pct"}}',
    "values/body.md": "Words, in a file.\n",
    "values/body.toml": ONE,
    "values/several.toml": 'bare = VALUE\nday = "2026-12-DAY"\nbps = { value = BASIS, unit = "bps" }\nirf = { values = [0.0, VALUE], unit = "pct" }\n'
                           'fit = { value = 1.5, se = VALUE, unit = "pct" }\n[ols]\nbeta = VALUE\n',
    "values/one key.csv": "k,x\na,CELL\nb,1.0\n",
    "values/two.csv": "k,j,x\na,1,CELL\na,2,1.0\n",
    "values/table.toml": ONE.replace("VALUE", "CELL"),
    "values/shown.toml": ONE.replace("VALUE", "CELL"),
    "values/shown.tex": "\\begin{tabular}{l}x\\end{tabular}\n",
}
#: Each way to store a number: where it is, and how a text writes it. A table has another number than the claim of its
#: name, so that one read for the other is seen
STORED = {
    **{f"{one}#v": "VALUE%" for one in ("claim/toml", "claim/json", "claim/inline", "claim/body_file", "claim/included")},
    **{f"{one}#v": "CELL%" for one in ("table/toml", "table/shown", "table/in_place")},
    "claim/several#bare": "VALUE", "claim/several#day": "December DAY, 2026", "claim/several#bps": "BASIS bps",
    "claim/several#irf/1": "VALUE%", "claim/several#fit/se": "VALUE%", "claim/several#ols/beta": "VALUE",
    "table/csv#a/x": "CELL%", "table/keys#a/1/x": "CELL%",
}
BEFORE, AFTER = {"VALUE": "4.26", "BASIS": "426", "DAY": "17", "CELL": "6.52"}, {"VALUE": "4.31", "BASIS": "431", "DAY": "18", "CELL": "6.87"}

OUTLOOK = """\
[project]
id = "acme/outlook"
name = "Outlook"
tex_files = ["paper/main.tex"]
includes = ["./described.toml"]
[dependencies]
DECLARED
[notes.outlook]
path = "./notes/the outlook, été.md"
[notes.drawn]
path = "./notes/drawn.ipynb"
[notebooks.work]
path = "./work.ipynb"
[claims.own]
body_path = "./own.md"
[charts.curve]
path = "./curve.html"
docs_path = "./curve.md"
depends_on = []
[files.kept]
path = "./curve.html"
docs = '''
INLINE
'''
"""
DESCRIBED = """\
[files.described]
path = "./curve.html"
description = '''
INLINE
'''
"""
#: Each place where text may stand, by its file; the last two are the write-up and the description of a manifest
PLACES = (
    "README.md", "notes/the outlook, été.md", "notes/drawn.ipynb", "work.ipynb", "own.md", "curve.md", "docs_src/site/page.md",
    "docs_src/site/html.md", "paper/part.tex", "chartbook.toml", "described.toml",
)
DECLARED = {
    "by its folder": '"acme/rates" = { path = "../rates" }',
    "by its ID": '"acme/rates" = {}',
    "by a key of its own": 'r = { id = "acme/rates" }',
    "its results alone": '"acme/rates" = { path = "../rates", mode = "results" }',
}


def _put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _filled(text: str, values: dict) -> str:
    for word, value in values.items():
        text = text.replace(word, value)
    return text


def _rates(folder: Path, values: dict) -> None:
    for name, text in {"chartbook.toml": RATES, **FILES}.items():
        _put(folder / name, _filled(text, values))
    _commit(folder, f"With {values['VALUE']}")


def _outlook(folder: Path, declared: str, values: dict) -> None:
    """The project that cites each number in each place, a line each, as *values* has them."""
    name = declared.partition(" ")[0].strip('"')
    links = [f"It is [{_filled(written, values)}](cb:{name}:{ref}) now." for ref, written in STORED.items()]
    anchors = [f'It is <a href="cb:{name}:{ref}">{_filled(written, values)}</a> now.' for ref, written in STORED.items()]
    checks = [f"It is \\cbcheck{{{_filled(written, values)}}}{{{name}:{ref}}} now.".replace("%", "\\%").replace("#", "\\#") for ref, written in STORED.items()]
    cells = [{"cell_type": "markdown", "metadata": {}, "source": [f"{line}\n"]} for line in links]
    for place in PLACES:
        text = "\n\n".join(anchors if place.endswith("html.md") else links)
        if place.endswith(".ipynb"):
            text = json.dumps({"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 5})
        elif place.endswith(".tex"):
            text = "\n\n".join(checks)
        elif place == "chartbook.toml":
            text = OUTLOOK.replace("DECLARED", declared).replace("INLINE", text)
        elif place == "described.toml":
            text = DESCRIBED.replace("INLINE", text)
        _put(folder / place, text if place.endswith((".ipynb", ".toml", ".tex")) or place == "own.md" else f"# Text\n\n{text}\n")
    _put(folder / "paper" / "main.tex", "\\documentclass{article}\n\\begin{document}\n\\input{part}\n\\end{document}\n")
    _put(folder / "curve.html", "<p>x</p>\n")
    _put(folder / ".gitignore", "/docs/\n")
    _commit(folder, f"As it is with {values['VALUE']}")


def _typed(folder: Path, *words: str):
    return CliRunner().invoke(main, [*words, "--project-dir", str(folder)])


def _wrong(folder: Path) -> tuple:
    """Whether the check passes, and each citation that it calls wrong: its place, and what it cites."""
    ran = _typed(folder, "run", "--check", "--json")
    problems = json.loads(ran.stdout)["result"]["problems"]
    said = [(Path(one["file"]).resolve().relative_to(folder.resolve()).as_posix(), str(one["ref"]).rpartition(":")[2], one["fault"]) for one in problems]
    return ran.exit_code, sorted(said), ran.output


WRONG = "cited in "  # what a snapshot and a site's build say, after how many
EVERY = sorted((place, ref) for place in PLACES for ref in STORED)


@pytest.mark.parametrize("how", list(DECLARED))
def test_each_number_is_held_to_what_is_stored_in_each_text(how, tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "react")
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "mono")
    _put(Path.home() / ".chartbook" / "catalog.toml", f'[project]\nname = "All"\n[stores.default]\nurl = {json.dumps(str(tmp_path / "store"))}\n')
    rates, outlook, declared = tmp_path / "rates", tmp_path / "outlook", DECLARED[how]
    for folder in (rates, outlook):
        folder.mkdir()
        _git(folder, "init", "-q", "-b", "main")
    _rates(rates, BEFORE)
    checked = _typed(rates, "run", "--check")
    assert checked.exit_code == 0, checked.output
    made = _typed(rates, "snapshot")
    assert made.exit_code == 0, made.output

    # Nothing is pinned: nothing is compared, and that is said
    _outlook(outlook, declared, BEFORE)
    assert "Until then, no number that the text cites from it is checked." in " ".join(_typed(outlook, "run", "--check").output.split())

    # Pinned, and right in each place
    pinned = _typed(outlook, "lock", "inputs")
    assert pinned.exit_code == 0, pinned.output
    code, wrong, output = _wrong(outlook)
    assert (code, wrong) == (0, []), output
    _holds(outlook)

    # Refreshed, and the pin moved: each citation is wrong, and each is named once
    _rates(rates, AFTER)
    assert _typed(rates, "snapshot").exit_code == 0
    code, wrong, output = _wrong(outlook)
    assert (code, wrong) == (0, []), output  # the pin has not moved, and the text is right by it
    moved = _typed(outlook, "lock", "inputs", "--update")
    assert moved.exit_code == 0, moved.output
    code, wrong, output = _wrong(outlook)
    assert code == 1 and [one[:2] for one in wrong] == EVERY, _difference([one[:2] for one in wrong])
    assert {fault for *_, fault in wrong} <= {"value", "date"}, wrong
    _commit(outlook, "The pin moved")
    on_the_site = len(EVERY) - len(STORED)  # a site has no page of the paper
    assert f"Warning: {len(EVERY)} numbers {WRONG}" in _typed(outlook, "snapshot").output
    assert f"Warning: {on_the_site} numbers {WRONG}" in _typed(outlook, "docs", "build").output
    audited = _typed(outlook, "audit", "--json")
    numbers = json.loads(audited.stdout)["result"]["numbers"]
    assert audited.exit_code == 1 and len(numbers) == len(EVERY)
    assert _typed(outlook, "audit").output.startswith("Audit of acme/outlook: FAILED")

    # Written anew, and right again
    _outlook(outlook, declared, AFTER)
    code, wrong, output = _wrong(outlook)
    assert (code, wrong) == (0, []), output
    _holds(outlook)

    # In the catalog: the page of each has the new number, and each is known to be cited by the other project
    for said in (_typed(outlook, "snapshot"), _typed(outlook, "docs", "build")):
        assert said.exit_code == 0 and WRONG not in said.output, said.output
    built = CliRunner().invoke(main, ["catalog", "build"])
    assert built.exit_code == 0 and WRONG not in built.output, built.output
    pages = _pages(Path.home() / ".chartbook" / "docs")
    for asset in sorted({ref.partition("#")[0] for ref in STORED}):
        word = "CELL" if asset.startswith("table/") else "VALUE"
        new, old = ({field for field, shown in pages[f"acme/rates:{asset}"].items() if values[word] in shown} for values in (AFTER, BEFORE))
        assert new - {"snapshots"} and old <= {"snapshots"}, (asset, new, old)  # the old number is in the list of snapshots alone
        reached = _typed(rates, "audit", "--impact", asset)
        assert reached.exit_code == 0 and "acme/outlook" in reached.output, (asset, reached.output)


def _pages(site: Path) -> dict:
    """What a catalog's site has of each asset: its fields, each as JSON."""
    data = json.loads((site / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))
    return {record["id"]: {field: json.dumps(value) for field, value in record.items()} for record in data["records"]}


def _holds(outlook: Path) -> None:
    audited = _typed(outlook, "audit")
    assert audited.exit_code == 0 and "Audit of acme/outlook: OK" in audited.output, audited.output


def _difference(found: list) -> str:
    missing, more = sorted(set(EVERY) - set(found)), sorted(set(found) - set(EVERY))
    return f"passed over: {missing[:20]} ({len(missing)}); not known: {more[:10]}; said twice: {len(found) - len(set(found))}"
