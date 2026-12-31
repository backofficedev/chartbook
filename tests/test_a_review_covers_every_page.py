"""Whatever a page shows of an asset is covered by a review of it, or is said not to be: one table of kinds and things, and every surface.

Four rounds of review each found one more thing that a page showed and a
review was not of. :data:`CHANGES` has them all, by the kind of asset. What
is left out on purpose is in :data:`LEFT_OUT`, and in
``docs_src/design/reviews-and-audit.md``.
"""

from __future__ import annotations

import json
import shlex
import subprocess
from functools import partial
from pathlib import Path

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import audit, config, reviewed, reviews, shown, snapshot, tomlfile
from chartbook.cli import main
from chartbook.index import build_index
from chartbook.manifest import load_manifest
from tests.test_a_review_covers_what_is_shown import UP, _as_recorded_before, _commit, _declare, _depends, _pinned_again, _review, _run, _write

PNG = b"\x89PNG\r\n\x1a\n\x00\x01"
CITES = "It is [1.95%](cb:claim/other#rate) elsewhere."


def _all_kinds() -> dict:
    """One asset of each kind, each with a write-up that cites a number, draws a chart and a table, and has a picture."""
    docs = f"{CITES}\n\n![The curve](cb:chart/drawn)\n\n![The fit](cb:table/drawn)\n\n![A photo](figures/photo.png)\n"
    return {
        "project": {"id": UP, "name": "Rates", "description": "Rates.", "readme": "README.md", "lock_outputs": False},
        "claims": {
            "peak": {"name": "Yields rose", "description": "In a year.", "body": f"It ended at [4.26%](#ten_year). {CITES}", "docs": docs,
                     "data": {"ten_year": {"value": 4.26, "unit": "pct"}}},
            "bare": {"name": "They rose", "body": "They rose.", "docs_path": "./docs/write_up.md"},
            "body": {"name": "As drawn", "body": "See it.\n\n![The curve](cb:chart/drawn)\n"},
            "other": {"name": "Other", "body": "It is [1.95%](#rate).", "data": {"rate": {"value": 1.95, "unit": "pct"}}},
        },
        "tables": {
            "fit": {"name": "The fit", "description": "By model.", "path": "./tables/fit.tex", "data_path": "./tables/fit.csv", "preview_path": "./tables/fit.png",
                    "key_col": "model", "units": {"rmse": "bps"}, "docs": docs},
            "display": {"name": "Printed", "path": "./tables/display.tex", "preview_path": "./tables/display.png", "docs": docs},
            "drawn": {"name": "Drawn", "path": "./tables/drawn.csv", "key_col": "model"},
        },
        "charts": {
            "curve": {"name": "The curve", "description": "By month.", "path": "./charts/curve.html", "preview_path": "./charts/curve.png", "docs": docs},
            "drawn": {"name": "Drawn", "path": "./charts/drawn.html"},
        },
        "dataframes": {"yields": {"name": "Yields", "path": "./_data/yields.parquet", "date_col": "date", "docs": docs, "series": {"ten_year": {"unit": "pct"}}}},
        "models": {"ols": {"name": "OLS", "path": "./models/ols.bin", "metrics_path": "./models/ols.json", "docs": docs}},
        "notes": {"memo": {"name": "Memo", "path": "./notes/memo.md"}, "book": {"name": "Book", "path": "./notes/book.ipynb"}},
        "notebooks": {"work": {"name": "Work", "path": "./notes/work.ipynb"}},
        "files": {"raw": {"name": "Raw", "path": "./files/raw.txt", "docs": docs}},
    }


def _notebook(text: str) -> str:
    return json.dumps({"cells": [{"cell_type": "markdown", "metadata": {}, "source": [text]}], "metadata": {}, "nbformat": 4, "nbformat_minor": 5})


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    folder = tmp_path / "up"
    manifest = _all_kinds()
    _declare(folder, manifest)
    in_notes = f"{CITES}\n\n![The curve](cb:chart/drawn)\n\n![A photo](../figures/photo.png)\n"
    for name, text in {
        "README.md": "# Rates\n", "tables/fit.tex": "ar1 & 4.26\n", "tables/fit.csv": "model,rmse\nar1,4.26\n", "tables/display.tex": "ar1 & 4.26\n",
        "tables/drawn.csv": "model,rmse\nar1,4.26\n", "charts/curve.html": "<p>4.26</p>", "charts/drawn.html": "<p>4.26</p>",
        "models/ols.json": '{"rmse": 0.21}', "models/ols.bin": "ols", "files/raw.txt": "raw", "docs/write_up.md": in_notes,
        "notes/memo.md": f"# Memo\n\n{in_notes}", "notes/book.ipynb": _notebook(in_notes), "notes/work.ipynb": _notebook(in_notes),
    }.items():
        _write(folder / name, text)
    for name in ("tables/fit.png", "tables/display.png", "charts/curve.png", "figures/photo.png"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(PNG)
    (folder / "_data").mkdir()
    pl.DataFrame({"date": ["2025-12-31"], "ten_year": [4.26]}).with_columns(pl.col("date").str.to_date()).write_parquet(folder / "_data" / "yields.parquet")
    _commit(folder, new=True)
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=folder, check=True)
    return folder


def _file(name: str, now=b"9.99"):
    """Another file in its place."""
    return lambda folder: (folder / name).write_bytes(now)


def _words(name: str, was: str, now: str):
    return lambda folder: _write(folder / name, (folder / name).read_text(encoding="utf-8").replace(was, now))


def _entry(ref: str, key: str, was: str = "", now: str = ""):
    """An entry of ``chartbook.toml`` with other words for a field, or another value."""
    def change(folder: Path) -> None:
        manifest = tomlfile.read(folder / "chartbook.toml")
        kind, _, name = ref.partition("/")
        entry = manifest[f"{kind}s"][name]
        entry[key] = json.loads(json.dumps(entry[key]).replace(was, now))
        _declare(folder, manifest)
    return change


def _add(folder: Path, ref: str, **more) -> None:
    manifest = tomlfile.read(folder / "chartbook.toml")
    kind, _, name = ref.partition("/")
    manifest[f"{kind}s"][name].update(more)
    _declare(folder, manifest)


CITED, CURVE, FIT, PHOTO = "docs number", "docs chart", "docs table", "docs picture"


def _of_its_docs(ref: str) -> dict:
    return {
        (ref, CITED): _entry(ref, "docs", "1.95%", "9.99%"), (ref, CURVE): _file("charts/drawn.html"), (ref, FIT): _file("tables/drawn.csv", b"model,rmse\nar1,9.99\n"),
        (ref, PHOTO): _file("figures/photo.png"), (ref, "docs"): _entry(ref, "docs", "elsewhere", "here"),
    }


def _of_its_text(ref: str, file: str) -> dict:
    return {(ref, "text number"): _words(file, "1.95%", "9.99%"), (ref, "text chart"): _file("charts/drawn.html"), (ref, "text picture"): _file("figures/photo.png"), (ref, "text"): _words(file, "elsewhere", "here")}


def _titled(ref: str, *keys: str) -> dict:
    return {(ref, key): partial(_add, ref=ref, **{key: "Other words"}) for key in keys}


def _another_unit(folder: Path) -> None:
    manifest = tomlfile.read(folder / "chartbook.toml")
    manifest["dataframes"]["yields"]["series"]["ten_year"]["unit"] = "bps"
    _declare(folder, manifest)


def _more_rows(folder: Path) -> None:
    pl.DataFrame({"date": ["2025-12-31"], "ten_year": [9.99]}).with_columns(pl.col("date").str.to_date()).write_parquet(folder / "_data" / "yields.parquet")


#: Every thing that a page or the catalog puts before a reader and that can change, by the asset it is of, and what changes it
CHANGES = {
    ("claim/peak", "value"): _entry("claim/peak", "data", "4.26", "9.99"),
    ("claim/peak", "unit"): _entry("claim/peak", "data", "pct", "bps"),
    ("claim/peak", "body"): _entry("claim/peak", "body", "ended", "began"),
    ("claim/peak", "body number"): _entry("claim/peak", "body", "1.95%", "9.99%"),
    **_titled("claim/peak", "name", "description"), **_of_its_docs("claim/peak"),
    **_titled("claim/bare", "name"), **_of_its_text("claim/bare", "docs/write_up.md"),
    ("claim/body", "body chart"): _file("charts/drawn.html"),
    ("table/fit", "data"): _file("tables/fit.csv", b"model,rmse\nar1,9.99\n"),
    ("table/fit", "printed"): _file("tables/fit.tex"),
    ("table/fit", "preview"): _file("tables/fit.png"),
    ("table/fit", "units"): _entry("table/fit", "units", "bps", "pct"),
    **_titled("table/fit", "name", "description"), **_of_its_docs("table/fit"),
    ("table/display", "file"): _file("tables/display.tex"),
    ("table/display", "preview"): _file("tables/display.png"),
    **_titled("table/display", "name"), **_of_its_docs("table/display"),
    ("chart/curve", "file"): _file("charts/curve.html"),
    ("chart/curve", "preview"): _file("charts/curve.png"),
    **_titled("chart/curve", "name", "description"), **_of_its_docs("chart/curve"),
    ("dataframe/yields", "data"): _more_rows,
    ("dataframe/yields", "unit"): _another_unit,
    **_titled("dataframe/yields", "name"), **_of_its_docs("dataframe/yields"),
    ("model/ols", "file"): _file("models/ols.bin"),
    ("model/ols", "scores"): _file("models/ols.json", b'{"rmse": 0.99}'),
    **_titled("model/ols", "name"), **_of_its_docs("model/ols"),
    **_titled("note/memo", "name"), **_of_its_text("note/memo", "notes/memo.md"),
    **_titled("note/book", "name"), **_of_its_text("note/book", "notes/book.ipynb"),
    **_titled("notebook/work", "name"), **_of_its_text("notebook/work", "notes/work.ipynb"),
    ("file/raw", "file"): _file("files/raw.txt"),
    **_titled("file/raw", "name"), **_of_its_docs("file/raw"),
}

#: What a page shows and a review is not of, on purpose: what else changes a page is a mistake
LEFT_OUT = {
    "tags": lambda folder: _add(folder, "table/fit", tags=["Rates"]),
    "the license": lambda folder: _add(folder, "claim/peak", license="CC-BY-4.0"),
    "where a file lies": lambda folder: ((folder / "tables/fit.tex").rename(folder / "tables/moved.tex"), _add(folder, "table/fit", path="./tables/moved.tex")),
}


def _id(asset: str) -> str:
    return f"{UP}:{asset.removeprefix('dataframe/')}"


def _stands(folder: Path, asset: str) -> str:
    """How the page of *asset* says it stands, in the site of a project or in a catalog: ``reviewed`` is the plain, green word."""
    records = build_index(load_manifest(folder))["records"]
    (record,) = [r for r in records if r["id"] == _id(asset) and r["kind"] != "Review"]
    return audit.reviews_on_a_page(record, [r for r in records if r["kind"] == "Review" and r["asset"] == _id(asset)])["state"]


def _catalog(tmp_path: Path) -> Path:
    _write(tmp_path / "catalog" / "catalog.toml", '[project]\nname = "C"\n[stores]\nmine = ' + json.dumps(str(tmp_path / "store")) + "\n")
    return tmp_path / "catalog"


def _snapshot(folder: Path) -> None:
    _commit(folder)
    _run(folder, "snapshot", "--as-is", "--no-gc-reminder")


def _line_of(folder: Path, asset: str) -> str:
    (line,) = [one for one in _run(folder, "review", "ls").splitlines() if f" {asset} " in f"{one} ".replace(f"{UP}:", "")]
    return line


@pytest.mark.parametrize(("asset", "what"), CHANGES, ids=[f"{asset}-{what}" for asset, what in CHANGES])
def test_no_surface_says_reviewed_over_what_nobody_reviewed(project, tmp_path, asset, what):
    """The audit's list, the project's site, the catalog and `get-docs`, once each thing a page shows is another."""
    catalog = _catalog(tmp_path)
    _review(project, asset)
    assert _stands(project, asset) == "reviewed"
    _snapshot(project)
    assert _stands(catalog, asset) == "reviewed"

    CHANGES[asset, what](project)
    assert _stands(project, asset) == "out_of_date"
    assert "out of date" in _line_of(project, asset)
    _snapshot(project)
    assert _stands(catalog, asset) == "out_of_date"
    page = CliRunner().invoke(main, ["get-docs", f"{UP}:{asset}", "--catalog", str(catalog / "catalog.toml")], catch_exceptions=False).output
    (said,) = [line for line in page.splitlines() if line.startswith("- ann: approved")]
    assert "; out of date: " in said and "are the same" not in said, said


@pytest.mark.parametrize(("asset", "what"), CHANGES, ids=[f"{asset}-{what}" for asset, what in CHANGES])
def test_a_review_of_the_method_never_says_reviewed_over_a_number(project, tmp_path, asset, what):
    """It is of the words and not of what they show: the page says "Method reviewed", before the change and after, or that it is out of date."""
    _review(project, asset, "definition")
    CHANGES[asset, what](project)
    assert _stands(project, asset) in ("method_reviewed", "out_of_date")
    _snapshot(project)
    assert _stands(_catalog(tmp_path), asset) in ("method_reviewed", "out_of_date")


@pytest.mark.parametrize("what", LEFT_OUT)
def test_what_a_review_is_not_of_leaves_it_as_it_is(project, what):
    for asset in ("claim/peak", "table/fit"):
        _review(project, asset)
    LEFT_OUT[what](project)
    assert [_stands(project, asset) for asset in ("claim/peak", "table/fit")] == ["reviewed"] * 2


@pytest.mark.parametrize("how", ["by its ID", "by a path", "by git"])
@pytest.mark.parametrize("what", [CITED, CURVE, FIT, PHOTO])
@pytest.mark.parametrize("adopts", [True, False], ids=["its owner's", "one's own"])
def test_what_a_dependencys_page_shows_is_covered_too(project, tmp_path, how, what, adopts):
    down = _of_the_claim(_depends(tmp_path, project, how, adopts))
    if adopts:
        _review(project, "claim/peak")
    _pinned_again(down, project)
    if not adopts:
        _review(down, f"{UP}:claim/peak")
    assert _said_there(down)["current_value"] == [None]
    CHANGES["claim/peak", what](project)
    _pinned_again(down, project)
    said = _said_there(down)
    assert not said["current_value"] and len(said["stale_value"]) == 1, said


def _of_the_claim(folder: Path) -> Path:
    manifest = tomlfile.read(folder / "chartbook.toml")
    manifest["claims"]["end"]["depends_on"] = [f"{UP}:claim/peak"]
    _declare(folder, manifest)
    return folder


def _said_there(folder: Path, asset: str = f"{UP}:claim/peak", code: int = 0) -> dict:
    (claim,) = json.loads(_run(folder, "audit", "--json", code=code))["result"]["assets"]
    (found,) = [one for one in claim["cone"] if one["id"] == asset]
    return {key: [review["why"] for review in found[key]] for key in ("current_value", "stale_value", "unbuilt")}


# Reviews recorded before 0.9.2 ------------------------------------------------------------------------


def test_an_older_review_counts_unless_its_page_shows_more(project):
    """A claim or a note of its own numbers and words alone goes on counting. One that draws a chart was given for a picture nobody kept."""
    manifest = tomlfile.read(project / "chartbook.toml")
    manifest["claims"]["peak"].pop("docs")  # it cites two numbers, both in what its hash is of
    manifest["dataframes"]["yields"].pop("docs")
    _declare(project, manifest)
    _write(project / "notes/memo.md", "# Memo\n\nWords and [a link](cb:chart/drawn).\n")
    assets = ("claim/peak", "claim/other", "dataframe/yields", "note/memo", "table/drawn", "chart/drawn", "claim/body", "claim/bare", "chart/curve", "file/raw")
    for asset in assets:
        _review(project, asset)
    _as_recorded_before(project)
    stands = {asset: _stands(project, asset) for asset in assets}
    assert stands == {asset: "reviewed" if asset in assets[:6] else "out_of_date" for asset in assets}


def _typed(said: str) -> list[list[str]]:
    lines = [line.strip().strip("`") for line in said.splitlines() if line.strip().startswith("chartbook review add ")]
    return [shlex.split(line)[1:] for line in lines]


def test_every_line_that_records_a_review_again_is_accepted(project):
    """One had `--set printed_hash=...`, which ChartBook writes itself and refuses."""
    assets = ("claim/body", "claim/bare", "table/fit", "chart/curve", "model/ols", "file/raw", "note/book")
    for asset in assets:
        _run(project, "review", "add", asset, "--verdict", "approved", "--set", "reviewer=ann", "--set", "note=I read it: 'all' of it", "--set-toml", "hours=2")
    _as_recorded_before(project)
    typed = _typed(_run(project, "audit"))
    assert len(typed) == len(assets), typed
    for line in typed:
        ran = CliRunner().invoke(main, line, catch_exceptions=False)
        assert ran.exit_code == 0, ran.output
    assert all(_stands(project, asset) == "reviewed" for asset in assets)


@pytest.mark.parametrize("adopts", [True, False], ids=["its owner's", "one's own"])
def test_what_an_older_chartbook_took_for_the_reviewers_own_fields_is_not(project, tmp_path, monkeypatch, adopts):
    """0.9.1 snapshots a project whose reviews 0.9.2 recorded: its index has `reviewed_shown` among the fields that a person gave."""
    really = build_index

    def as_0_9_1(manifest, *given, **named):
        index = really(manifest, *given, **named)
        for record in index["records"]:
            record.pop("shown", None)
            if record["kind"] == "Review":
                ours = {key: record.pop(key) for key in (reviewed.SHOWN, reviewed.TITLE) if key in record}
                record["fields"].update(ours)
        index["generator"]["version"] = "0.9.1"
        return index

    _review(project, "table/fit")
    _review(project, "claim/peak")
    monkeypatch.setattr("chartbook.index.build_index", as_0_9_1)
    _snapshot(project)
    monkeypatch.undo()
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    catalog = _catalog(tmp_path)
    records = build_index(load_manifest(catalog))["records"]
    assert not [key for r in records if r["kind"] == "Review" for key in r["fields"] if key in reviews.RESERVED_REVIEW_KEYS]
    assert [_stands(catalog, asset) for asset in ("table/fit", "claim/peak")] == ["reviewed"] * 2
    down = _depends(tmp_path, project, "by its ID", adopts)
    _run(down, "lock", "inputs")
    if not adopts:
        _review(down, f"{UP}:table/fit")
    said = _said_there(down, f"{UP}:table/fit")
    assert said == {"current_value": [None], "stale_value": [], "unbuilt": []}


# The same answer on every computer --------------------------------------------------------------------


@pytest.mark.parametrize("asset", ["claim/peak", "table/fit", "dataframe/yields", "model/ols"])
def test_a_first_audit_on_a_fresh_machine_says_what_a_second_does(project, tmp_path, monkeypatch, asset):
    """One's own reviews were judged before the audit had fetched the repository, for the reviews that it adopts: the policy failed once, and passed the second time."""
    named = f"{UP}:{asset}"
    down = _depends(tmp_path, project, "by git", True)
    manifest = tomlfile.read(down / "chartbook.toml")
    manifest["claims"]["end"]["depends_on"] = [named]
    _declare(down, manifest)
    _pinned_again(down, project)
    _review(down, named)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "another"))
    monkeypatch.setenv(config.GIT_CACHE_ENV_VAR, str(tmp_path / "another-git"))
    first, second = (CliRunner().invoke(main, ["audit", "--project-dir", str(down)], catch_exceptions=False) for _ in range(2))
    assert (first.exit_code, first.output) == (second.exit_code, second.output)
    assert _said_there(down, f"{UP}:{asset}", code=1)["current_value"] == [None]  # the pins themselves are in no store here


def test_a_host_that_is_away_is_asked_for_once_by_one_command(project, tmp_path, monkeypatch):
    """The audit asked for one's own reviews and again for those it adopts: twice as long to wait with no network."""
    down = _of_the_claim(_depends(tmp_path, project, "by git", True))
    _pinned_again(down, project)
    for asset in ("claim/peak", "table/fit"):
        _review(down, f"{UP}:{asset}")
    asked = []

    def away(*given, **named):
        asked.append(1)
        raise OSError("no such host")

    monkeypatch.setattr("chartbook.gitcache.GitCache.fetch_commit", away)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "another"))
    monkeypatch.setenv(config.GIT_CACHE_ENV_VAR, str(tmp_path / "another-git"))
    said = _said_there(down, code=1)
    assert len(asked) == 1 and len(said["unbuilt"]) == 1, said


def test_a_review_that_cannot_be_checked_here_names_what_brings_it(project, tmp_path, monkeypatch):
    """It said to review the claim again, which is refused where its version is not here."""
    down = _of_the_claim(_depends(tmp_path, project, "by its ID", False))
    manifest = tomlfile.read(down / "chartbook.toml")
    manifest["policy"] = {"reviews": [{"kinds": ["claim"], "scope": "value"}]}
    _declare(down, manifest)
    _pinned_again(down, project)
    _review(down, f"{UP}:claim/peak")
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "another"))
    said = _run(down, "audit", code=1)
    (line,) = [one for one in said.splitlines() if f"{UP}:claim/peak" in one and "requires" in one]
    assert "cannot be checked" in line and "`chartbook lock inputs` brings it" in line, said
    assert f"chartbook review add {UP}:claim/peak" not in said
    refused = _run(down, "review", "add", f"{UP}:claim/peak", "--verdict", "approved", "--set", "reviewer=wei", code=1)
    assert "chartbook lock inputs" in refused, refused
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    assert _said_there(down, code=1)["current_value"] == [None]


# What each file is ------------------------------------------------------------------------------------


def test_a_printed_table_alone_is_the_same_with_the_line_ends_of_windows(project):
    """It is its own data: its hash is of its bytes, and its review said that its numbers had changed."""
    _review(project, "table/display")
    (project / "tables/display.tex").write_bytes(b"ar1 & 4.26\r\n")
    assert _stands(project, "table/display") == "reviewed"
    (project / "tables/display.tex").write_bytes(b"ar1 & 9.99\r\n")
    assert _stands(project, "table/display") == "out_of_date"


def test_a_picture_is_another_where_its_bytes_are(project):
    """The bytes \\r\\n in a picture are no line end, and one without the \\r is another file."""
    _review(project, "chart/curve")
    (project / "charts/curve.png").write_bytes(PNG.replace(b"\r\n", b"\n"))
    assert _stands(project, "chart/curve") == "out_of_date"


@pytest.mark.parametrize(("asset", "why"), [
    ("table/fit", "its numbers changed since: the cited rate was 1.95% and is 9.99%"),
    ("chart/curve", "its text changed since: the cited rate was 1.95% and is 9.99%"),
])
def test_a_cited_number_that_changed_is_named(project, asset, why):
    """Of a table, it said that its numbers are the same."""
    _review(project, asset)
    CHANGES[asset, CITED](project)
    (review,) = [r for r in build_index(load_manifest(project))["records"] if r["kind"] == "Review"]
    assert review["why"] == why


def test_a_review_of_what_the_pinned_version_has_no_copy_of_says_so(project, tmp_path):
    down = _depends(tmp_path, project, "by git", False)
    _write(project / ".gitignore", "/tables/fit.tex\n/tables/fit.png\n")
    subprocess.run(["git", "rm", "-q", "--cached", "tables/fit.tex", "tables/fit.png"], cwd=project, check=True)
    _commit(project)
    _run(down, "lock", "inputs")
    said = _review(down, f"{UP}:table/fit")
    assert "It does not cover its printed table and preview: the version that chartbook.lock pins has no copy of them.\n" in said, said
    said = _run(down, "review", "add", f"{UP}:table/fit", "--verdict", "approved", "--set", "reviewer=wei", "--json")
    ran = json.loads(said[said.index("{\n"):])["result"]
    assert ran["not_covered"] == ["printed table", "preview"] and "printed" not in ran["shown"]


def test_a_dependencys_scores_that_git_does_not_have_cannot_be_checked(project, tmp_path):
    """A model pinned at a commit has no scores in the lockfile: its owner's review was said to be of scores that are gone."""
    down = _depends(tmp_path, project, "by git", True)
    manifest = tomlfile.read(down / "chartbook.toml")
    manifest["claims"]["end"]["depends_on"] = [f"{UP}:model/ols"]
    _declare(down, manifest)
    _review(project, "model/ols")
    _commit(project)
    _run(down, "lock", "inputs")
    assert _said_there(down, f"{UP}:model/ols")["current_value"] == [None]
    subprocess.run(["git", "rm", "-q", "--cached", "models/ols.json"], cwd=project, check=True)
    _write(project / ".gitignore", "/models/ols.json\n")
    _commit(project)
    _run(down, "lock", "inputs", "--update")
    (why,) = _said_there(down, f"{UP}:model/ols")["unbuilt"]
    assert why.startswith("it cannot be checked: its scores in the version that chartbook.lock pins"), why


def test_a_pinned_version_whose_manifest_cannot_be_read_is_not_said_to_be_elsewhere(project, tmp_path):
    """It is here, and `chartbook lock inputs` brings nothing: its owner has to mend it."""
    down = _of_the_claim(_depends(tmp_path, project, "by its ID", False))
    _pinned_again(down, project)
    _review(down, f"{UP}:claim/peak")
    _add(project, "table/drawn", data={"rows": [{"model": "ar1"}]})  # no table's data
    _pinned_again(down, project)
    assert _said_there(down)["unbuilt"] == ["it cannot be checked: the chartbook.toml of the version that chartbook.lock pins cannot be read"]
    said = _run(down, "review", "add", f"{UP}:claim/peak", "--verdict", "approved", "--set", "reviewer=wei", code=1)
    assert "cannot be read" in said and "chartbook lock inputs --update" in said, said


def test_a_chart_that_the_lockfile_does_not_pin_says_what_works(project, tmp_path):
    """It said to run `chartbook lock inputs`, which pins no chart of a dependency read from the store."""
    down = _depends(tmp_path, project, "by its ID", False)
    _snapshot(project)
    _run(down, "lock", "inputs")
    for asset in ("chart/curve", "table/display"):
        said = _run(down, "review", "add", f"{UP}:{asset}", "--verdict", "approved", "--set", "reviewer=ann", code=1)
        assert "in its own project" in said and "chartbook lock inputs" not in said, said


def test_a_page_that_shows_more_than_a_review_lists_keeps_one_hash(project):
    """Of a hundred cited numbers a review keeps one hash, and is out of date with any of them."""
    many = "\n\n".join(f"It is [1.95%](cb:claim/other#rate{i}) in {i}." for i in range(100))
    _add(project, "chart/curve", docs=many)
    _review(project, "chart/curve")
    (entry,) = tomlfile.read(project / "reviews" / "curve.toml")["review"]
    assert list(entry[reviewed.SHOWN]) == [shown.ALL]
    assert _stands(project, "chart/curve") == "reviewed"
    _add(project, "chart/curve", docs=many.replace("[1.95%](cb:claim/other#rate7)", "[9.99%](cb:claim/other#rate7)"))
    assert _stands(project, "chart/curve") == "out_of_date"
