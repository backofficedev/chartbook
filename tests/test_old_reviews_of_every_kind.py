"""A review recorded before 0.9.0 counts while the definition it is of is unchanged, of every kind of asset.

Before 0.9.0 a definition's hash held the checked numbers in its text, and
since 0.9.0 it does not. The hashes here are the ones that ChartBook 0.8.0
wrote in its reviews of this project, so the test does not ask the code it
tests how a definition was hashed. Such a review is of the words and the
numbers its author saw: another word, or another number, and it is out of date.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

import chartbook
from chartbook import config, hashing, index, reviewed, reviews, snapshot
from chartbook.cli import main
from chartbook.identity import VERSION_FILE
from chartbook.manifest import load_manifest
from chartbook.store import default_store

SAID = "The rate is [4.26%](cb:claim/curve#ten_year) here.\n"
NOTEBOOK = {"cells": [{"cell_type": "markdown", "id": "a", "metadata": {}, "source": ["# Rates\n"]}], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
#: The files of the project that hold words, by their path
FILES = {
    "chartbook.toml": tomli_w.dumps({
        "project": {"id": "ann/rates", "name": "Rates", "description": "Every kind of asset.", "readme": "README.md", "site_dir": "./site", "includes": ["./more/*.toml"]},
        "dataframes": {"yields": {"name": "Yields", "path": "./_data/yields.parquet", "date_col": "date", "docs_path": "./docs/said.md"}},
        "charts": {"curve": {"name": "The curve", "path": "./_output/curve.html", "depends_on": ["dataframe/yields"], "docs": SAID}},
        "models": {"net": {"name": "Net", "path": "./_output/net.txt", "depends_on": ["dataframe/yields"], "docs": SAID}},
        "files": {"paper": {"name": "Paper", "path": "./_output/paper.txt", "docs_path": "./docs/said.md"}},
        "notes": {"method": {"path": "./docs/method.md"}},
        "notebooks": {"look": {"name": "A look", "path": "./docs/look.ipynb", "description": SAID}},
        "claims": {"curve": {"name": "Curve", "body": "The rate is [4.26%](#ten_year) here.", "data_path": "./claims/curve.toml", "docs_path": "./docs/said.md"}},
        "tables": {
            "csv": {"name": "A table of a CSV file", "path": "./claims/fit.csv", "key_col": "term", "docs": SAID},
            "shown": {"name": "A table that is only shown", "path": "./_output/fit.tex", "docs": SAID},
            "both": {"name": "A table shown, with its data", "path": "./_output/fit.tex", "data_path": "./claims/curve.toml", "docs_path": "./docs/said.md"},
        },
    }),
    # What the loader fills in or puts in order before a definition is hashed: a file included, a column's name, a heading, a tag
    "more/more.toml": tomli_w.dumps({
        "dataframes": {"documented": {
            "name": "Documented", "path": "./_data/yields.parquet", "date_col": "date", "docs": SAID, "tags": ["short term", "GDP"],
            "sources": ["FRED"], "license": "CC BY 4.0", "frequency": "Daily",
            "series": {"ten_year": {"name": "The 10-year", "description": "At the end of the day.", "unit": "pct", "bounds": "nonnegative"}},
        }},
        "claims": {"text": {
            "name": "Its text in a file", "body_path": "./claims/text.md", "data_path": "./claims/curve.toml", "docs_path": "./more/../docs/said.md",
            "depends_on": ["dataframe/documented"],
        }},
        "notebooks": {"titled": {"path": "./docs/titled.ipynb", "description": SAID, "tags": ["repo"]}},
        "notes": {"named": {"name": "A note with a name", "path": "./docs/named.md", "tags": ["method"]}},
    }),
    "README.md": "# Rates\n",
    "site/about.md": "# About\n",
    "docs/said.md": SAID,
    "docs/method.md": f"# The method\n\n{SAID}",
    "docs/named.md": SAID,
    "docs/look.ipynb": json.dumps(NOTEBOOK),
    "docs/titled.ipynb": json.dumps(NOTEBOOK),
    "claims/text.md": "The rate is [4.26%](#ten_year) here.\n",
    "claims/curve.toml": '[ten_year]\nvalue = 4.26\nunit = "pct"\n',
    "claims/fit.csv": "term,coef\nx,0.42\n",
    "_output/curve.html": "<p>curve</p>\n",
    "_output/net.txt": "weights\n",
    "_output/paper.txt": "paper\n",
    "_output/fit.tex": "\\begin{tabular}{ll}\nx & 0.42 \\\\\n\\end{tabular}\n",
}
#: What `chartbook review add ASSET --scope definition` of ChartBook 0.8.0 wrote as each `target_hash`, in this very project
BY_0_8_0 = {
    "chart/curve": "sha256:a0237989745cbd3c7905e7035b19a3d4c0a7fa7a2c6583ecdfa8a6085c8166df",
    "claim/curve": "sha256:018091095b5c3e7737b4281d95138e198f7aa40840fe18b25d18dc6b465ba5c7",
    "claim/text": "sha256:c17546e8eda1b84eac34569eed52e6ecec382de1a48cb2904aba972b2216d2f1",
    "dataframe/documented": "sha256:2365a8afa8dcb0fe80db52848a79ca1e074fcaac53eda80bb1a715c271430e6a",
    "dataframe/yields": "sha256:72c371710af51175da2bb23ebe451dd93da3ae88692c7beb842f7f793116e077",
    "file/paper": "sha256:260d622d1a0ce9d23290afa7cafa714553da0b3f1e864c9cb0ecbb77e3e864b0",
    "model/net": "sha256:8c654df696a4ada2e3a0b7af4556a044abb3940157d30b58b038ebf7ce023754",
    "note/method": "sha256:c6c7906be556c6299f3453cea8dd6ad60eedbe7855f979c23cc6fc3e15a76b11",
    "note/named": "sha256:81caba2c25cdeb420f945ac6238006ed98c25921e450ec5a806c67a5c8ee0b29",
    "notebook/look": "sha256:7daf671eff0e58cd20d62cc4ddfd7b2bf025d7318aae128760b341670d1a9137",
    "notebook/titled": "sha256:0b8c0dd88baa3ffff79213da4dbb89b41f913887aefdc12848e9082a42da7704",
    "table/both": "sha256:5745423756f26cecd00fb19cb3dbe2f2372cb35417065fb5349ab0b572f6f89c",
    "table/csv": "sha256:ea1f48bb9568f4490a5e5c0c13d925c81d590c07523c0a277f08093f08b1b42d",
    "table/shown": "sha256:65057131fb17986231ba5a2c8c5eb0decc5fbcbbadec6903b66197a5ef16ef34",
}
#: A notebook is its own write-up, and its text is no part of its definition: no number in that is checked, and its hash is made as before
NOT_CHECKED = ("notebook/look", "notebook/titled")


def _git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.com", *args], cwd=folder, check=True, capture_output=True)


def _write(folder: Path, name: str, text: str) -> None:
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8", newline="\n")


def _project(folder: Path) -> Path:
    for name, text in FILES.items():
        _write(folder, name, text)
    (folder / "_data").mkdir()
    pl.DataFrame({"date": ["2025-12-31"], "ten_year": [4.26]}).with_columns(pl.col("date").str.to_date()).write_parquet(folder / "_data" / "yields.parquet")
    _git(folder, "init", "-q")
    _git(folder, "add", "-A")
    _git(folder, "commit", "-qm", "The project")
    return folder


def _reviewed_with_0_8_0(folder: Path) -> Path:
    """Two reviews of each asset, of its definition and of its value, as 0.8.0 wrote them: a value review names the definition it saw too."""
    values = {r["id"]: r.get("content_hash") for r in index.build_index(load_manifest(folder))["records"] if "id" in r}
    said = {"verdict": "approved", "reviewer": "ann", "reviewed_at": "2026-12-14T05:34:17Z"}
    written = []
    for asset, typed in BY_0_8_0.items():
        written.append({"asset": asset, "target_hash": typed, "scope": "definition", **said})
        written.append({"asset": asset, "target_hash": values[_id(asset)], "scope": "value", "spec_hash": typed, **said})
    _write(folder, "reviews/all.toml", tomli_w.dumps({"review": written}))
    _git(folder, "add", "-A")
    _git(folder, "commit", "-qm", "Reviews")
    return folder


def _id(asset: str) -> str:
    return f"ann/rates:{asset.removeprefix('dataframe/')}"


def _scope(asset: str) -> str:
    """What a review of now is of: how the asset is made, or a file as it stands."""
    return "text" if asset.startswith(("note/", "file/")) else "method"


def _counts(folder: Path) -> dict:
    """Whether the review of each asset counts, by the asset and the scope, as the index of *folder* says: a project's, or a catalog's."""
    return {(r["asset"], r["scope"]): r["current"] for r in index.build_index(load_manifest(folder))["records"] if r["kind"] == "Review"}


def _all(current: bool) -> dict:
    return {(_id(asset), scope): current for asset in BY_0_8_0 for scope in ("definition", "value")}


def _snapshot(folder: Path) -> None:
    done = CliRunner().invoke(main, ["snapshot", "--as-is", "--no-gc-reminder", "--project-dir", str(folder)], catch_exceptions=False)
    assert done.exit_code == 0, done.output


@pytest.fixture
def catalog(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    _write(tmp_path / "catalog", "catalog.toml", f'[project]\nname = "C"\n[stores]\nmine = {json.dumps(str(tmp_path / "store"))}\n')
    return tmp_path / "catalog"


def _with(folder: Path, old: str, new: str) -> None:
    """Every text of the project with *new* for *old*."""
    for name in ("chartbook.toml", "more/more.toml", "docs/said.md", "docs/method.md", "docs/named.md", "claims/text.md"):
        text = (folder / name).read_text(encoding="utf-8")
        assert old in text, name
        _write(folder, name, text.replace(old, new))
    _git(folder, "commit", "-qam", "Other text")


CHANGES = {"a word": ("The rate is", "The yield is"), "a number": ("4.26%", "4.31%"), "the number a link names": ("#ten_year", "#two_year")}


def test_every_kind_that_can_be_reviewed_is_here():
    from chartbook.refs import KINDS as every

    assert {asset.partition("/")[0] for asset in BY_0_8_0} == set(every)


@pytest.mark.parametrize("change", CHANGES)
def test_an_old_review_counts_until_what_its_author_saw_changes(tmp_path, change):
    folder = _reviewed_with_0_8_0(_project(tmp_path / "rates"))
    assert _counts(folder) == _all(True)
    _with(folder, *CHANGES[change])
    assert _counts(folder) == _all(False)
    _with(folder, *reversed(CHANGES[change]))
    assert _counts(folder) == _all(True)


def _laid_out(into: Path) -> Path:
    """The one snapshot in the store, laid out as a catalog lays it out to build that version's site."""
    store = default_store()
    (taken,) = snapshot.readable_snapshots(store)[0]
    return snapshot.materialize(taken, into, store, data=False).folder


@pytest.mark.parametrize("made_by", ["0.9.0", "now"])
def test_a_catalog_says_the_same_of_a_snapshot(tmp_path, monkeypatch, catalog, made_by):
    """0.9.0 and 0.9.1 wrote each old review as out of date, and of a dataframe or a note not even why: the snapshot's own files say which definition it is of."""
    folder = _reviewed_with_0_8_0(_project(tmp_path / "rates"))
    with monkeypatch.context() as as_it_was:
        if made_by == "0.9.0":
            as_it_was.setattr(reviewed, "names_of_definition", lambda record: tuple(filter(None, [record.get("spec_hash")])))
            assert _counts(folder) == {key: key[0] in map(_id, NOT_CHECKED) for key in _all(False)}
        _snapshot(folder)
    assert _counts(catalog) == _all(True)
    for asset in BY_0_8_0:
        page = CliRunner().invoke(main, ["get-docs", _id(asset), "--catalog", str(catalog / "catalog.toml")], catch_exceptions=False).output
        assert page.count("- ann: approved, 2026-12-14") == 2 and "out of date" not in page, page

    # and the site of that very version, which a catalog builds from the store alone
    assert _counts(_laid_out(tmp_path / "laid-out")) == _all(True)

    _with(folder, *CHANGES["a number"])
    _snapshot(folder)
    assert _counts(catalog) == _all(False)


def test_a_review_of_now_counts_beside_a_snapshot_that_0_8_0_made(tmp_path, monkeypatch, catalog):
    """The catalog said that it holds, and the site of that very version that the dataframe's definition changed: its index has the hash 0.8.0 gave."""
    folder = _project(tmp_path / "rates")
    # Not of a claim: the hash of its method is one that 0.8.0 did not write, and `requires_chartbook` stops it where a review names one
    assets = [asset for asset in BY_0_8_0 if not asset.startswith("claim/")]
    for asset in assets:
        reviews.add_review(folder, asset, scope=_scope(asset), extra_fields={"verdict": "approved", "reviewer": "ann"})
    _git(folder, "add", "-A")
    _git(folder, "commit", "-qm", "Reviews")
    with monkeypatch.context() as as_it_was:
        as_it_was.setattr(hashing, "definition_reviewed", lambda definition, claim=False: definition)
        as_it_was.setattr(chartbook, "__version__", "0.8.0")
        _snapshot(folder)
    for read in (catalog, _laid_out(tmp_path / "laid-out")):
        assert _counts(read) == {(_id(asset), _scope(asset)): True for asset in assets}


def test_a_review_of_now_stands_through_a_number_and_not_through_a_word(tmp_path):
    """Of any kind, and it keeps the definition it is of, so that what changed since can be said."""
    folder = _project(tmp_path / "rates")
    assets = [asset for asset in BY_0_8_0 if asset not in NOT_CHECKED and _scope(asset) == "method"]
    for asset in assets:
        added = reviews.add_review(folder, asset, scope=_scope(asset), extra_fields={"verdict": "approved", "reviewer": "ann"})
        assert "[](" in json.dumps(added.kept[reviewed.DEFINITION]), asset
    _with(folder, *CHANGES["a number"])
    assert set(_counts(folder).values()) == {True}
    _with(folder, *CHANGES["a word"])
    records = [r for r in index.build_index(load_manifest(folder))["records"] if r["kind"] == "Review"]
    assert len(records) == len(assets) and not any(r["current"] for r in records)
    assert all("“rate" in r["why"] and "yield" in r["why"] for r in records), [r["why"] for r in records]


def test_a_definition_is_hashed_alike_in_a_project_and_from_its_snapshot(tmp_path, catalog):
    """Of every kind and form, whichever of the two hashes the snapshot's index has: 0.8.0 wrote the one, and 0.9.0 the other."""
    folder = _project(tmp_path / "rates")
    _snapshot(folder)
    store = default_store()
    (taken,) = snapshot.readable_snapshots(store)[0]
    here = {r["id"]: r for r in index.build_index(load_manifest(folder))["records"] if r.get("id") in map(_id, BY_0_8_0)}
    stored = {r["id"]: r for r in snapshot.stored_index(taken, store)[0] if r.get("id") in here}
    assert len(stored) == len(here) == len(BY_0_8_0)
    both = {_id(asset): (here[_id(asset)]["spec_hash"], typed) for asset, typed in BY_0_8_0.items()}
    assert {asset: r.get(reviewed.OTHER_HASH, r["spec_hash"]) for asset, r in here.items()} == {asset: typed for asset, (_, typed) in both.items()}
    for which in (0, 1):
        assert snapshot.rehashed_definitions(taken, store, {asset: {**r, "spec_hash": both[asset][which]} for asset, r in stored.items()}) == both
    # Where chartbook.toml gives neither hash that the index has, nothing is said of which definition a review is of
    neither = {asset: {**r, "spec_hash": "sha256:" + "f" * 64} for asset, r in stored.items() if r["kind"] not in ("Claim", "Table")}
    assert len(neither) > 8 and snapshot.rehashed_definitions(taken, store, neither) == {}


# What is read of a snapshot to say so -------------------------------------------------------------------------------


def test_only_what_an_asset_needs_is_laid_out_and_no_file_past_the_limit(tmp_path, monkeypatch, catalog):
    _snapshot(_project(tmp_path / "rates"))
    store = default_store()
    (taken,) = snapshot.readable_snapshots(store)[0]
    records = {r["id"]: r for r in snapshot.stored_index(taken, store)[0] if "id" in r}
    documents = snapshot.document_files(taken, store)

    def laid(name: str, *assets: str) -> tuple:
        """The assets found, and the files laid out for them, in a folder that stays to be looked at."""
        folder = tmp_path / name
        folder.mkdir()
        found = snapshot._declared_definitions(taken, store, {_id(asset): records[_id(asset)] for asset in assets}, documents, folder)
        return set(found), {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()} - {VERSION_FILE}

    manifests = {"chartbook.toml", "more/more.toml"}
    assert laid("a", "chart/curve") == ({_id("chart/curve")}, manifests)
    assert laid("b", "dataframe/yields") == ({_id("dataframe/yields")}, manifests | {"docs/said.md"})
    assert laid("c", "note/method") == ({_id("note/method")}, manifests | {"docs/method.md"})
    monkeypatch.setattr(snapshot, "STORED_INDEX_LIMIT", len(FILES["more/more.toml"].encode()) - 1)
    assert laid("d", "chart/curve") == (set(), set())
    monkeypatch.setattr(snapshot, "STORED_INDEX_LIMIT", 10**6)
    held = documents["docs/said.md"]
    os.chmod(held, 0o644)
    with open(held, "ab") as more:
        more.truncate(10**6 + 1)
    assert laid("e", "dataframe/yields")[1] == manifests
    asked = {_id(asset): records[_id(asset)] for asset in ("chart/curve", "dataframe/yields")}
    assert set(snapshot.rehashed_definitions(taken, store, asked, {str(taken.path): documents})) == {_id("chart/curve")}


def test_get_docs_asks_where_the_documents_are_once_and_reads_few_of_them(tmp_path, monkeypatch, catalog):
    """A store may be a synced folder: a page asked it for each of 1,500 documents twice, and read every TOML file among them."""
    from chartbook.multi_store import Stores

    folder = _project(tmp_path / "rates")
    for number in range(30):
        _write(folder, f"claims/more/{number}.toml", f"[v]\nvalue = {number}\n")
    _git(folder, "add", "-A")
    _git(folder, "commit", "-qm", "More files")
    _snapshot(_reviewed_with_0_8_0(folder))
    (taken,) = snapshot.readable_snapshots(default_store())[0]
    asked, read = [], []
    files, reading = Stores.files, snapshot._read_regular_file
    monkeypatch.setattr(Stores, "files", lambda self, content_hash, *a, **k: asked.append(content_hash) or files(self, content_hash, *a, **k))
    monkeypatch.setattr(snapshot, "_read_regular_file", lambda path, limit: read.append(Path(path).name) or reading(path, limit))
    page = CliRunner().invoke(main, ["get-docs", _id("dataframe/yields"), "--catalog", str(catalog / "catalog.toml")], catch_exceptions=False).output
    assert page.count("- ann: approved, 2026-12-14") == 2 and "out of date" not in page, page
    assert asked.count(taken.documents["content_hash"]) == 1
    assert sorted(read) == sorted([snapshot.INDEX_FILE.split("/")[-1], *2 * ["chartbook.toml", "more.toml", "said.md"]])


def test_nothing_is_laid_out_for_a_review_of_now_that_is_out_of_date(tmp_path, monkeypatch, catalog):
    """It keeps the definition it is of, and names the hash that every index since 0.9.0 has: another there is another definition."""
    folder = _project(tmp_path / "rates")
    for asset in BY_0_8_0:
        reviews.add_review(folder, asset, scope=_scope(asset), extra_fields={"verdict": "approved", "reviewer": "ann"})
    _with(folder, *CHANGES["a word"])
    _git(folder, "add", "-A")
    _git(folder, "commit", "-qm", "Reviews")
    _snapshot(folder)
    monkeypatch.setattr(snapshot, "rehashed_definitions", lambda taken, store, records, kept=None: pytest.fail(f"worked out again: {sorted(records)}"))
    counted = _counts(catalog)
    assert len(counted) == len(BY_0_8_0) and {asset for (asset, _), current in counted.items() if not current} >= {_id(a) for a in BY_0_8_0 if a not in (*NOT_CHECKED, "file/paper")}


#: Reads the definitions of a manifest that names files outside its folder, and prints what was opened, listed or started
WATCHED = """
import json, os, sys, types
from pathlib import Path
from chartbook import snapshot

top, cases = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
seen, on = [], False
WATCH = ("open", "os.listdir", "os.scandir", "glob.glob", "subprocess.Popen", "os.system", "socket.connect", "socket.getaddrinfo", "sqlite3.connect")


def hook(event, args):
    if on and event in WATCH and not isinstance(args[0], int):
        seen.append((event, os.fsdecode(args[0]) if isinstance(args[0], (str, bytes, os.PathLike)) else str(args[0])))


sys.addaudithook(hook)
said = {}
for turn in ("warm", "watched"):  # the first imports what the second would open
    for number, (name, text) in enumerate(cases.items()):
        held, folder = top / f"{turn}-{number}-held", top / f"{turn}-{number}"
        held.mkdir(), folder.mkdir()
        documents = {"chartbook.toml": held / "chartbook.toml", "note": held / "note"}
        documents["chartbook.toml"].write_text(text, encoding="utf-8", newline="\\n")
        documents["note"].write_text("# A note\\n", encoding="utf-8", newline="\\n")
        one = types.SimpleNamespace(one=types.SimpleNamespace(location=documents["note"]))
        store = types.SimpleNamespace(files=lambda *a, **k: one)
        taken = types.SimpleNamespace(pipeline="ann/x", commit="a" * 40, made_at="2026-12-31T00:00:00Z")
        records = {
            "ann/x:chart/c": {"kind": "Chart"},
            "ann/x:note/n": {"kind": "Note", "content_hash": "sha256:1", "location": {"path": "./n.md"}},
            "ann/x:notebook/n": {"kind": "Notebook", "content_hash": "sha256:1", "location": {"path": "catalog.toml"}},
            # With these two the folder looks like a git repository, whose config would be the store's too
            "ann/x:note/head": {"kind": "Note", "content_hash": "sha256:1", "location": {"path": "HEAD"}},
            "ann/x:note/object": {"kind": "Note", "content_hash": "sha256:1", "location": {"path": "objects/a"}},
        }
        seen.clear()
        on = turn == "watched"
        found = snapshot._declared_definitions(taken, store, records, documents, folder)
        on = False
        inside = [os.path.realpath(held), os.path.realpath(folder)]
        said[name] = sorted(found), [s for s in seen if s[0] not in WATCH[:4] or not os.path.realpath(s[1]).startswith(tuple(inside))]
print(json.dumps(said))
"""


def test_nothing_outside_its_folder_is_opened_whatever_a_stored_manifest_names(tmp_path):
    """A snapshot is somebody else's: its manifest is read here as the build of its version reads it, in a process of its own."""
    outside = tmp_path / "outside"
    _write(outside, "secret.md", "# Secret\n")
    _write(outside, "secret.ipynb", json.dumps(NOTEBOOK))
    _write(outside, "secret.toml", '[claims.leak]\nname = "L"\nbody = "x"\n')
    _write(outside, "store/store.json", "{}")
    chart = {"charts": {"c": {"name": "C", "path": "./c.html"}}}
    cases = {"inside": {**chart, "notes": {"n": {"path": "./n.md"}}}}
    for how, there in {
        "absolute": outside.as_posix(),
        "climbing": "../" * 3 + "outside",
        "far": "../" * 30 + outside.as_posix().split(":")[-1].lstrip("/"),
        "a share": "\\\\server\\share",
        "a share in slashes": "//server/share",
    }.items():
        at = there + ("\\" if "\\" in there else "/")
        for where, tables in {
            "note": {"notes": {"n": {"path": f"{at}secret.md"}}},
            "notebook": {"notebooks": {"n": {"path": f"{at}secret.ipynb"}}},
            "claim": {"claims": {"k": {"name": "K", "body_path": f"{at}secret.md", "data": {"v": 1}}}},
            "claim's data": {"claims": {"k": {"name": "K", "body": "x", "data_path": f"{at}secret.toml"}}},
            "write-up": {"charts": {"c": {**chart["charts"]["c"], "docs_path": f"{at}secret.md"}}},
            "include": {"project": {"includes": [f"{at}*.toml"]}},
            "one include": {"project": {"includes": [f"{at}secret.toml"]}},
            "reviews": {"project": {"reviews": [f"{at}*.toml"]}},
            "site": {"project": {"readme": f"{at}secret.md", "logo": f"{at}secret.md", "favicon": f"{at}secret.md", "site_dir": there}},
            "dataframe": {"dataframes": {"d": {"name": "D", "path": f"{at}*.parquet"}}},
            "source": {
                "sources": {"s": {"type": "duckdb", "path": f"{at}a.duckdb"}}, "dataframes": {"d": {"name": "D", "source": "s", "table": "t"}},
            },
            "dependency": {"dependencies": {"up": {"path": there}}},
            "store": {"stores": {"s": f"{at}store"}},
            "a catalog's store": {"project": {"type": "catalog"}, "stores": {"s": f"{at}store"}},
        }.items():
            cases[f"{where}, {how}"] = {**chart, **tables, "project": {"id": "ann/x", "name": "X", **tables.get("project", {})}}
    cases["inside"]["project"] = {"id": "ann/x", "name": "X"}
    _write(tmp_path, "cases.json", json.dumps({name: tomli_w.dumps(case) for name, case in cases.items()}))
    _write(tmp_path, "watched.py", WATCHED)
    (tmp_path / "top").mkdir()
    done = subprocess.run(
        [sys.executable, str(tmp_path / "watched.py"), str(tmp_path / "top"), str(tmp_path / "cases.json")],
        capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
    )
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout)
    assert said["inside"] == [["ann/x:chart/c", "ann/x:note/n"], []]
    assert len(said) == len(cases) and {name: opened for name, (_, opened) in said.items() if opened} == {}
    assert all(not found for name, (found, _) in said.items() if name.startswith(("note", "claim", "write-up", "include", "one include"))), said


def test_a_stored_version_is_read_as_one_by_this_thread_alone_and_until_it_is_read(monkeypatch):
    for name in (config.UNTRUSTED_ENV_VAR, config.STORED_VERSION_ENV_VAR):
        monkeypatch.delenv(name, raising=False)

    def now() -> tuple:
        return config.untrusted_source(), config.stored_version_build()

    elsewhere: list = []
    with pytest.raises(ValueError), config.reading_a_stored_version():
        assert now() == (True, True)
        other = threading.Thread(target=lambda: elsewhere.append(now()))
        other.start()
        other.join()
        raise ValueError
    assert now() == (False, False) and elsewhere == [(False, False)]
