"""Whether a review still holds is said in many places, and they have to say the same.

`chartbook audit` in text and in JSON, `chartbook review ls`, a `[[policy.reviews]]` rule under
`chartbook run --check` and `chartbook audit`, `index.json`, the page of the
site with the badge beside its title, and the fact-check workbook. One asset of every kind is reviewed,
changed one way at a time, and changed back: each place says the review of
its method lapsed, or its text's, or neither, and all of them agree. The same
for the reviews of data that ChartBook 0.9.1 recorded, which are still read.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import openpyxl
import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import assets, audit, config, hashing, index, missing, reviews, tomlfile
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.refs import KIND_TABLES
from chartbook.reviewed import KEPT_KEYS
from tests import old_reviews
from tests.fixtures import use_site

PIPELINE = "acme/paper"
#: One asset of every kind. The claim rests on the first five; nothing rests on the rest
ASSETS = ["claim/headline", "table/fit", "dataframe/rates", "chart/curve", "model/ar1", "note/method", "notebook/work", "file/filing"]
IN_THE_CONE = ASSETS[:5]
READ = ("claim/headline", "note/method", "file/filing")  # what has a text to read
MADE = [ref for ref in ASSETS if ref not in READ[1:]]  # what has a method

MANIFEST = """\
[project]
id = "acme/paper"
name = "Paper"
tex_files = ["paper/main.tex"]

[dataframes.rates]
name = "Rates"
path = "./_data/rates.parquet"
date_col = "date"
docs = "Monthly rates."

[dataframes.rates.series.spread]
unit = "bps"

[charts.curve]
name = "Curve"
path = "./_output/curve.html"
docs = "The curve."
depends_on = ["dataframe/rates"]

[models.ar1]
name = "AR(1)"
path = "./_output/ar1.bin"
metrics_path = "./_output/ar1.json"
docs = "An AR(1)."
depends_on = ["dataframe/rates"]

[tables.fit]
name = "Fit"
path = "./tables/fit.csv"
key_cols = ["model"]
units = { rmse = "bps" }
depends_on = ["model/ar1"]

[claims.headline]
name = "Headline"
body = "The spread is [14.0 bps](#spread)."
data_path = "./claims/headline.toml"
depends_on = ["dataframe/rates", "chart/curve", "table/fit"]

[notes.method]
name = "Method"
path = "./notes/method.md"

[notebooks.work]
name = "Work"
path = "./_output/work.ipynb"

[files.filing]
name = "Filing"
path = "./_data/filing.txt"
docs = "A filing."
"""

POLICY = """\
[[policy.reviews]]
kinds = ["claim", "table", "dataframe", "chart", "model", "notebook"]
scope = "method"
label = "method"

[[policy.reviews]]
kinds = ["claim", "note", "file"]
scope = "text"
label = "text"
"""
#: A rule for what of it the reviews of 0.9.1 can meet: none asks for a review of data now
OLD_POLICY = """\
[[policy.reviews]]
kinds = ["claim"]
scope = "definition"
label = "method"

[[policy.reviews]]
kinds = ["claim", "note", "file"]
label = "text"
"""


#: The model's scores, which a review of its numbers is of as well as its file
SCORES = '{"rmse": 23.8, "n": 120}\n'


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _rates(path: Path, last: float = 14.0) -> None:
    pl.DataFrame({"date": ["2024-01-31", "2024-02-29"], "spread": [12.5, last]}).write_parquet(path)


def _git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *args], cwd=folder, check=True, capture_output=True)


def _run(folder: Path, *args: str):
    return CliRunner().invoke(main, [*args, "--project-dir", str(folder)])


def _result(ran) -> dict:
    """The ``result`` of a command run with ``--json``, whatever it exited with."""
    said = ran.stdout
    return json.loads(said[max(said.find('{\n  "schema"'), 0):])["result"]


@pytest.fixture(scope="module")
def reviewed(tmp_path_factory) -> Path:
    """A pipeline with one asset of every kind, each reviewed in each of the ways it can be."""
    assert sorted(KIND_TABLES) == sorted(ref.split("/")[0] for ref in ASSETS), "a kind of asset this test does not walk"
    folder = tmp_path_factory.mktemp("reviewed") / "paper"
    _write(folder / "chartbook.toml", MANIFEST)
    _write(folder / "README.md", "# Paper\n")
    _write(folder / ".gitignore", "_data/\n_output/\n")
    (folder / "_data").mkdir()
    (folder / "_output").mkdir()
    _rates(folder / "_data" / "rates.parquet")
    _write(folder / "_output" / "curve.html", "<div>curve v1</div>\n")
    (folder / "_output" / "ar1.bin").write_bytes(b"weights v1")
    _write(folder / "_output" / "ar1.json", SCORES)
    _write(folder / "_output" / "work.ipynb", json.dumps({"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}))
    _write(folder / "_data" / "filing.txt", "a line\n")
    _write(folder / "tables" / "fit.csv", "model,rmse\nar1,23.8\n")
    _write(folder / "claims" / "headline.toml", 'spread = { value = 14.0, unit = "bps" }\n')
    _write(folder / "notes" / "method.md", "# Method\n\nBy hand.\n")
    _write(folder / "paper" / "main.tex", "The spread is \\cbcheck{14.0}{claim/headline\\#spread}, and the error \\cbcheck{23.8}{table/fit\\#ar1/rmse}.\n")
    _write(folder / "policy.toml", POLICY)
    _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "first")
    for ref in ASSETS:
        for scope in [*(["method"] if ref in MADE else []), *(["text"] if ref in READ else [])]:
            ran = _run(folder, "review", "add", ref, "--scope", scope, "--set", "reviewer=maya", "--set", "verdict=approved")
            assert ran.exit_code == 0, ran.output
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "reviewed")
    return folder


@pytest.fixture
def paper(reviewed, tmp_path) -> Path:
    use_site(writer="react")  # the site whose pages show reviews
    return Path(shutil.copytree(reviewed, tmp_path / "paper"))


@pytest.fixture
def old_paper(paper) -> Path:
    """The same, with the reviews ChartBook 0.9.1 recorded: of every asset's numbers or file, and of how the claim is defined."""
    shutil.rmtree(paper / "reviews")
    for ref in ASSETS:
        old_reviews.add(paper, ref, reviewer="maya")
    old_reviews.add(paper, "claim/headline", "definition", reviewer="maya")
    _write(paper / "policy.toml", OLD_POLICY)
    return paper


def _state(current, stale) -> str:
    return "current" if current else "out of date" if stale else "none"


def _of_words(said: str) -> tuple[str, str]:
    """What a line of the audit, or a cell of the workbook, says of an asset's reviews: its method's, and its text's (or its file's, or its numbers')."""
    for other in ("file", "numbers"):
        said = said.replace(f"{other} reviewed by", "text reviewed by").replace(f"the review of its {other}", "the review of its text")
    return tuple(_state(f"{word} reviewed by" in said, f"the review of its {word} is out of date" in said) for word in ("method", "text"))


def _of_lists(found: dict) -> tuple[str, str]:
    return _state(found["current_method"], found["stale_method"]), _state(found["current_text"] + found["current_numbers"], found["stale_text"] + found["stale_numbers"])


def _of_records(revs: list) -> tuple[str, str]:
    method = [r for r in revs if r["scope"].startswith(("method", "definition"))]  # a page says the kind in words: `method`
    other = [r for r in revs if r not in method]
    return _state(any(r["current"] for r in method), method), _state(any(r["current"] for r in other), other)


def _same(asset_id: str, ref: str) -> bool:
    """Whether an ID that some place printed names *ref*: a dataframe's is written with its kind and without."""
    kind, name = ref.split("/")
    return asset_id in (f"{PIPELINE}:{ref}", *([f"{PIPELINE}:{name}"] if kind == "dataframe" else []))


def _line_of(text: str, ref: str) -> str:
    """The line of an audit that is about *ref*: its own, or the one under a claim that rests on it."""
    return next((line for line in text.splitlines() if line.split()[1:2] in ([ref], [f"{ref}:"])), "")


#: The states of ``(its method, its text)`` of each asset where all it has hold, as 0.9.2 and as 0.9.1 recorded them
FRESH = {ref: (_state(ref in MADE, []), _state(ref in READ, [])) for ref in ASSETS}
OLD = {ref: (_state(ref == "claim/headline", []), "current") for ref in ASSETS}
#: What says only which reviews are out of date
SAYS_WHAT_IS_WRONG = ("review ls", "audit, of a policy")


def places(folder: Path, tmp_path: Path, fresh: dict = FRESH) -> dict[str, dict[str, tuple[str, str]]]:
    """Each place that says how reviews stand, with what it says of each asset: ``(its method, its text)``, the second being its data where 0.9.1 recorded it."""
    said: dict[str, dict[str, tuple[str, str]]] = {}

    # `chartbook audit`: of all, and of each alone
    whole = _result(_run(folder, "audit", "--json"))
    text = _run(folder, "audit").output
    in_whole = {one["id"]: one for item in whole["assets"] for one in (item["own_reviews"], *item["cone"]) if one}
    lapsed = {one["id"]: one for one in whole["reviews_out_of_date"]}
    assert not set(in_whole) & set(lapsed), "listed twice"
    said["audit --json"], said["audit"], said["audit ASSET --json"], said["audit ASSET"] = {}, {}, {}, {}
    for ref in ASSETS:
        alone = _result(_run(folder, "audit", ref, "--json"))["assets"][0]["own_reviews"]
        said["audit ASSET --json"][ref] = _of_lists(alone)
        said["audit ASSET"][ref] = _of_words(_line_of(_run(folder, "audit", ref).output, ref))
        listed = next((one for aid, one in {**in_whole, **lapsed}.items() if _same(aid, ref)), None)
        if listed is not None:
            said["audit --json"][ref] = _of_lists(listed)
            if _line_of(text, ref):  # under a claim, only what is wrong with what it rests on has a line
                said["audit"][ref] = _of_words(_line_of(text, ref))
            else:
                assert said["audit --json"][ref] == fresh[ref], f"{ref}: a lapsed review the audit's text does not say"
        else:
            # What no claim rests on is listed only when a review of it lapsed
            assert said["audit ASSET --json"][ref] == fresh[ref], f"{ref}: a lapsed review the whole audit does not say"

    # `chartbook review ls`: each asset for a program, and for a person what is left to review. Data is reviewed by its method now
    listed = _result(_run(folder, "review", "ls", "--json"))["assets"]
    said["review ls --json"] = {ref: (one["method_review"] or "none", one["text_review"] or one["numbers_review"] or "none") for ref in ASSETS for one in listed if _same(one["id"], ref)}
    assert len(said["review ls --json"]) == len(ASSETS)
    left, group = set(), ""
    for line in _run(folder, "review", "ls").output.splitlines():
        group = line.partition(",")[0] if not line.startswith(" ") else group
        left |= {(ref, "method" if group == "Method" and fresh[ref][0] != "none" else "text") for ref in ASSETS if line.split()[1:2] == [ref]}
    said["review ls"] = {ref: tuple("out of date" if (ref, word) in left else "" for word in ("method", "text")) for ref in ASSETS}

    # A policy that asks for both reviews of every kind: `run --check` says each rule that is not met once, the audit of each asset
    policy = str(folder / "policy.toml")
    found = {"audit, of a policy": [(one["id"], one["rule"]) for one in _result(_run(folder, "audit", "--policy", policy, "--json"))["violations"]]}
    checked = _result(_run(folder, "run", "--check", "--policy", policy, "--json"))["problems"]
    assert sorted(one["message"].partition(" need")[2].split()[-2] for one in checked if " need" in one["message"]) == sorted({rule for _, rule in found["audit, of a policy"]})
    for place, problems in found.items():
        said[place] = {
            ref: (
                "out of date" if any(_same(aid, ref) and rule == "method" for aid, rule in problems) else "",
                "out of date" if any(_same(aid, ref) and rule == "text" for aid, rule in problems) else "",
            )
            for ref in (READ if fresh is OLD else ASSETS)
        }

    # index.json, and the site's page of each asset
    site = tmp_path / f"site{len(list(tmp_path.glob('site*')))}"
    ran = _run(folder, "docs", "build", "-f", str(site))
    assert ran.exit_code == 0, ran.output
    records = json.loads((site / "index.json").read_text(encoding="utf-8"))["records"]
    pages = json.loads((site / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]
    said["index.json"] = {ref: _of_records([r for r in records if r["kind"] == "Review" and _same(r["asset"], ref)]) for ref in ASSETS}
    said["its page"] = {ref: _of_records([r for page in pages if _same(page.get("id", ""), ref) for r in page.get("reviews") or []]) for ref in ASSETS}
    # The badge beside its title and on its row of a list: its tooltip is the audit's words, and its state the mark the audit
    # begins the asset's line with, unless a check of it fails
    badges = {ref: page["review"] for ref in ASSETS for page in pages if _same(page.get("id", ""), ref)}
    said["its page's badge"] = {ref: _of_words(badge["title"]) for ref, badge in badges.items()}
    assert len(badges) == len(ASSETS), "a page with no word of its reviews"
    marks = {ref: _line_of(_run(folder, "audit", ref).output, ref).split()[0] for ref in ASSETS}
    assert {ref: audit.STANDINGS[badge["state"]] for ref, badge in badges.items() if marks[ref] != "✗"} == {ref: mark for ref, mark in marks.items() if mark != "✗"}

    # The workbook: the claim, the table and what they rest on
    book = tmp_path / "fact-check.xlsx"
    _run(folder, "claims", "check-tex", "--appendix", str(book))
    sheet = openpyxl.load_workbook(book)["Assets & Lineage"]
    head = [cell.value for cell in sheet[1]]
    rows = [dict(zip(head, row)) for row in sheet.iter_rows(min_row=2, values_only=True)]
    said["the workbook"] = {ref: _of_words(row["Reviews"]) for ref in ASSETS for row in rows if _same(row["Asset ID"], ref)}
    assert {"claim/headline", "table/fit", "model/ar1"} <= set(said["the workbook"]) <= set(IN_THE_CONE)
    return said


def _agree(said: dict, expected: dict[str, tuple[str, str]]) -> None:
    wrong = [
        f"{place} says the reviews of {ref} are {got} (its method, its text), not {expected[ref]}"
        for place, of in said.items() for ref, got in of.items()
        if got != (tuple(one if one == "out of date" else "" for one in expected[ref]) if place in SAYS_WHAT_IS_WRONG else expected[ref])
    ]
    assert not wrong, "\n".join(wrong)


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    _write(path, text.replace(old, new))


def _made_otherwise(folder: Path) -> None:
    """What the table is changes in chartbook.toml: the review of its method is of another."""
    _replace(folder / "chartbook.toml", 'key_cols = ["model"]', 'key_cols = ["model"]\ndocs = "By hand."')


#: What a line says of it
MADE_OTHERWISE = "the review of its method is out of date: it changed since: its write-up is new"


def _lapsed(fresh: dict, ref: str, which: tuple) -> dict[str, tuple[str, str]]:
    """How the reviews of each asset stand when those of *ref* that *which* names are out of date."""
    return {**fresh, ref: tuple("out of date" if lapsed else was for lapsed, was in zip(which, fresh[ref]))}


#: Of a method and a text, or the data
NEITHER, METHOD, TEXT, BOTH = (False, False), (True, False), (False, True), (True, True)


def _refreshed(folder: Path) -> None:
    """The data moves, and the number is typed again where the text and the paper cite it: no word changes."""
    _replace(folder / "claims/headline.toml", "14.0", "14.5")
    _replace(folder / "chartbook.toml", "[14.0 bps](#spread)", "[14.5 bps](#spread)")
    _replace(folder / "paper/main.tex", "\\cbcheck{14.0}", "\\cbcheck{14.5}")


def _keeping_nothing(path: Path, *besides: str) -> None:
    """A review file as it was before ChartBook 0.9.0 kept what a review was given for beside its hash."""
    entries = tomlfile.read(path)["review"]
    _write(path, tomli_w.dumps({"review": [{key: one for key, one in entry.items() if key not in (*KEPT_KEYS, *besides)} for entry in entries]}))


def _recorded_by_0_8(folder: Path) -> None:
    """The claim's reviews as ChartBook 0.8 wrote them: of the hash of its definition with its number as typed."""
    entry = load_manifest(folder)["claims"]["headline"]
    now, typed = hashing.hash_asset_spec("claim", entry, folder), hashing.definition_hashes("claim", entry, folder)[1]
    assert typed and typed != now
    _replace(folder / "reviews/headline.toml", now, typed)
    _keeping_nothing(folder / "reviews/headline.toml")


def _recorded_by_0_8_of_other_words(folder: Path) -> None:
    _recorded_by_0_8(folder)
    _replace(folder / "chartbook.toml", "The spread is", "The spread was")


def _recorded_with_no_scores(folder: Path) -> None:
    """The model's reviews as ChartBook 0.8 wrote them: of its file, with no record of the scores it had."""
    path = folder / "reviews/ar1.toml"
    (entry,) = tomlfile.read(path)["review"]
    assert {"scores_hash", "scores"} <= set(entry)
    _keeping_nothing(path, "scores_hash", "scores")


#: Each way an asset can change: ``(the asset, what changes, how, what lapses)``
CHANGES = [
    # New numbers by the reviewed method are reviewed already; a number that is typed is a part of the text
    ("claim/headline", "a value", lambda f: _replace(f / "claims/headline.toml", "14.0", "14.04"), NEITHER),
    ("claim/headline", "its data, and the number typed again", _refreshed, TEXT),
    ("claim/headline", "the words of its text", lambda f: _replace(f / "chartbook.toml", "The spread is", "The spread was"), TEXT),
    ("claim/headline", "the same number, rounded otherwise", lambda f: _replace(f / "chartbook.toml", "[14.0 bps]", "[14 bps]"), TEXT),
    ("claim/headline", "what it is made from", lambda f: _replace(f / "chartbook.toml", '"chart/curve", "table/fit"]', '"table/fit"]'), METHOD),
    ("table/fit", "a cell", lambda f: _replace(f / "tables/fit.csv", "23.8", "23.9"), NEITHER),
    ("table/fit", "a column's unit", lambda f: _replace(f / "chartbook.toml", 'rmse = "bps"', 'rmse = "pct"'), METHOD),
    ("dataframe/rates", "a row", lambda f: _rates(f / "_data/rates.parquet", 14.5), NEITHER),
    ("dataframe/rates", "its write-up", lambda f: _replace(f / "chartbook.toml", "Monthly rates.", "Weekly rates."), METHOD),
    ("chart/curve", "the picture, on the same data", lambda f: _write(f / "_output/curve.html", "<div>curve v2</div>\n"), NEITHER),
    ("model/ar1", "its scores, the file being the same", lambda f: _write(f / "_output/ar1.json", '{"rmse": 24.1, "n": 120}\n'), NEITHER),
    ("note/method", "its text", lambda f: _replace(f / "notes/method.md", "By hand.", "By machine."), TEXT),
    ("file/filing", "its file", lambda f: _write(f / "_data/filing.txt", "another line\n"), TEXT),
]
#: And what ended a review that ChartBook 0.9.1 recorded: it is read by the rule it was given under
OLD_CHANGES = [
    ("claim/headline", "a value", lambda f: _replace(f / "claims/headline.toml", "14.0", "14.04"), TEXT),
    ("claim/headline", "the words of its text", lambda f: _replace(f / "chartbook.toml", "The spread is", "The spread was"), BOTH),
    ("claim/headline", "its data, and the number typed again", _refreshed, TEXT),
    # Its reviews, not the claim: 0.8 hashed the checked number too, and the claim is the one they approved
    ("claim/headline", "its reviews are those 0.8 recorded", _recorded_by_0_8, NEITHER),
    ("claim/headline", "its reviews are those 0.8 recorded, and the words of its text changed", _recorded_by_0_8_of_other_words, BOTH),
    ("table/fit", "a cell", lambda f: _replace(f / "tables/fit.csv", "23.8", "23.9"), TEXT),
    ("dataframe/rates", "a row", lambda f: _rates(f / "_data/rates.parquet", 14.5), TEXT),
    ("dataframe/rates", "its write-up", lambda f: _replace(f / "chartbook.toml", "Monthly rates.", "Weekly rates."), TEXT),
    ("chart/curve", "the picture, on the same data", lambda f: _write(f / "_output/curve.html", "<div>curve v2</div>\n"), TEXT),
    # A model's scores are numbers a review of it approved, in a file of their own: its file is the one reviewed
    ("model/ar1", "its scores, the file being the same", lambda f: _write(f / "_output/ar1.json", '{"rmse": 24.1, "n": 120}\n'), TEXT),
    # Its reviews, not the model: one recorded before 0.9.0 kept a model's scores says nothing of them
    ("model/ar1", "its reviews are those 0.8 recorded, of no scores", _recorded_with_no_scores, TEXT),
    ("note/method", "its text", lambda f: _replace(f / "notes/method.md", "By hand.", "By machine."), TEXT),
    ("notebook/work", "its file", lambda f: _replace(f / "_output/work.ipynb", '"nbformat_minor": 5', '"nbformat_minor": 4'), TEXT),
]


def _named(changes: list) -> dict:
    return {"argvalues": changes, "ids": [f"{ref}: {what}" for ref, what, _, _ in changes]}


def _changed_and_undone(folder: Path, tmp_path: Path, fresh: dict, ref: str, change, lapsed: tuple) -> None:
    before = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file() and ".git" not in path.parts}
    change(folder)
    _agree(places(folder, tmp_path, fresh), _lapsed(fresh, ref, lapsed))
    # Back to exactly what was reviewed: the review holds again, everywhere
    for path, held in before.items():
        if path.read_bytes() != held:
            path.write_bytes(held)
    _agree(places(folder, tmp_path, fresh), fresh)


@pytest.mark.parametrize(("ref", "what", "change", "lapsed"), **_named(CHANGES))
def test_every_place_says_the_same_of_a_review_after_a_change_and_after_it_is_undone(paper, tmp_path, ref, what, change, lapsed):
    _changed_and_undone(paper, tmp_path, FRESH, ref, change, lapsed)


@pytest.mark.parametrize(("ref", "what", "change", "lapsed"), **_named(OLD_CHANGES))
def test_every_place_says_the_same_of_a_review_that_0_9_1_recorded(old_paper, tmp_path, ref, what, change, lapsed):
    _changed_and_undone(old_paper, tmp_path, OLD, ref, change, lapsed)


def _from_elsewhere(folder: Path, tmp_path: Path, monkeypatch) -> dict[str, dict[str, tuple[str, str]]]:
    """What is said of the same reviews outside the project: by a catalog of its snapshot, and in a project that takes them for its own, which reads it in each way there is."""
    round_ = tmp_path / f"elsewhere{len(list(tmp_path.glob('elsewhere*')))}"
    _git(folder, "add", "-A", "-f", ".", ":!.chartbook")
    _git(folder, "commit", "--quiet", "--allow-empty", "-m", "Changed")
    monkeypatch.setenv(config.STORE_ENV_VAR, str(round_ / "store"))
    ran = _run(folder, "snapshot", "--as-is")
    assert ran.exit_code == 0, ran.output
    _write(round_ / "catalog" / "catalog.toml", tomli_w.dumps({"project": {"name": "C"}, "stores": {"mine": str(round_ / "store")}}))
    records = index.build_index(load_manifest(round_ / "catalog"))["records"]
    said = {"a catalog": {ref: _of_records([r for r in records if r["kind"] == "Review" and _same(r["asset"], ref)]) for ref in ASSETS}}
    for way, declared in {"store": {}, "path": {"path": folder.as_posix()}, "git": {"git": folder.as_uri()}}.items():
        reader = round_ / way
        _write(reader / "chartbook.toml", tomli_w.dumps({
            "project": {"id": f"acme/{way}", "name": way}, "dependencies": {PIPELINE: declared}, "policy": {"dependencies": {"reviews": "adopt"}},
            "claims": {"k": {"name": "K", "body": "Words.", "depends_on": [f"{PIPELINE}:{ref}" for ref in IN_THE_CONE]}},
        }))
        _git(reader, "init", "--quiet", "-b", "main")
        ran = _run(reader, "lock", "inputs")
        assert ran.exit_code == 0, ran.output
        cone = _result(_run(reader, "audit", "claim/k", "--json"))["assets"][0]["cone"]
        said[f"a project that reads it by {way}"] = {ref: _of_lists(one) for ref in IN_THE_CONE for one in cone if _same(one["id"], ref)}
        assert set(said[f"a project that reads it by {way}"]) == set(IN_THE_CONE)
    return said


def _at_once(changes: list) -> list[dict]:
    """*changes* in as few rounds as there are changes of one asset: in each round, one of every asset that has one left."""
    left: dict[str, list] = {}
    for change in changes:
        left.setdefault(change[0], []).append(change)
    return [{ref: of[number] for ref, of in left.items() if number < len(of)} for number in range(max(map(len, left.values())))]


@pytest.mark.parametrize("recorded", ["now", "by 0.9.1"])
def test_whoever_reads_it_from_elsewhere_is_told_the_same(request, tmp_path, monkeypatch, recorded):
    folder = request.getfixturevalue("paper" if recorded == "now" else "old_paper")
    fresh, changes = (FRESH, CHANGES) if recorded == "now" else (OLD, OLD_CHANGES)
    for number, changed in enumerate([{}, *_at_once(changes)]):
        copy = Path(shutil.copytree(folder, tmp_path / f"round{number}" / "paper"))
        expected = dict(fresh)
        for ref, (_, _, change, lapsed) in changed.items():
            change(copy)
            expected[ref] = _lapsed(fresh, ref, lapsed)[ref]
        _agree(_from_elsewhere(copy, tmp_path, monkeypatch), expected)


def test_a_review_of_0_8_is_known_by_the_number_in_a_write_up(old_paper, tmp_path, monkeypatch):
    """0.8 hashed a definition with its numbers as typed: a pin has the hash without them, and neither names the other. One of other words is another's still."""
    at = "at [14.0 bps](cb:claim/headline#spread)"
    _replace(old_paper / "chartbook.toml", "Monthly rates.", f"Monthly rates, {at}.")
    _replace(old_paper / "chartbook.toml", 'docs = "An AR(1)."', 'docs_path = "./notes/ar1.md"')
    _write(old_paper / "notes/ar1.md", f"An AR(1), {at}.\n")
    manifest = load_manifest(old_paper)
    expected = dict(OLD)
    for ref in ("dataframe/rates", "model/ar1"):
        kind, name = ref.split("/")
        now, typed = hashing.definition_hashes(kind, manifest[KIND_TABLES[kind]][name], old_paper)
        assert now != typed
        file = old_paper / f"reviews/{name}.toml"
        file.unlink()
        old_reviews.add(old_paper, ref, reviewer="maya")
        old_reviews.add(old_paper, ref, "definition", reviewer="maya")
        _replace(file, now, typed)
        _keeping_nothing(file, "scores_hash", "scores")
        expected[ref] = ("current", "out of date" if kind == "model" else "current")
    _agree(_from_elsewhere(old_paper, tmp_path, monkeypatch), expected)
    _replace(old_paper / "chartbook.toml", "Monthly rates,", "Weekly rates,")
    _replace(old_paper / "notes/ar1.md", "An AR(1),", "An AR(2),")
    _agree(_from_elsewhere(old_paper, tmp_path, monkeypatch), {**expected, **dict.fromkeys(("dataframe/rates", "model/ar1"), ("out of date", "out of date"))})


def test_scores_written_another_way_leave_every_place_as_it_was(old_paper, tmp_path):
    _write(old_paper / "_output/ar1.json", '{\n  "n": 120.0,\n  "rmse": 2.38e1\n}\n')
    _agree(places(old_paper, tmp_path, OLD), OLD)


def _reasons(folder: Path, tmp_path: Path) -> dict[str, str]:
    """What each place says of the review of the model's numbers, where it says why that is out of date."""
    site = tmp_path / "why"
    assert _run(folder, "docs", "build", "-f", str(site)).exit_code == 0
    records = json.loads((site / "index.json").read_text(encoding="utf-8"))["records"]
    pages = json.loads((site / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]
    book = tmp_path / "why.xlsx"
    _run(folder, "claims", "check-tex", "--appendix", str(book))
    rows = list(openpyxl.load_workbook(book)["Assets & Lineage"].iter_rows(values_only=True))
    return {
        "audit": _run(folder, "audit").output,
        "audit ASSET": _run(folder, "audit", "model/ar1").output,
        "audit ASSET --json": _result(_run(folder, "audit", "model/ar1", "--json"))["assets"][0]["own_reviews"]["stale_numbers"][0]["why"],
        "review ls": _run(folder, "review", "ls").output,
        "review ls --json": next(one for one in _result(_run(folder, "review", "ls", "--json"))["assets"] if _same(one["id"], "model/ar1"))["stale_numbers"][0]["why"],
        "index.json": next(r["why"] for r in records if r["kind"] == "Review" and _same(r["asset"], "model/ar1") and r["scope"] == "value"),
        "its page": next(r["why"] for page in pages if _same(page.get("id", ""), "model/ar1") for r in page["reviews"] if r["scope"] == "numbers"),
        "the workbook": next(dict(zip(rows[0], row))["Reviews"] for row in rows[1:] if _same(row[0], "model/ar1")),
    }


@pytest.mark.parametrize(("change", "why"), [
    # The model's file was the one reviewed, so `they changed since` named nothing a reader could find: each place says the score
    (lambda f: _write(f / "_output/ar1.json", '{"rmse": 24.1, "n": 120}\n'), "its scores changed since: rmse was 23.8 and is 24.1"),
    (_recorded_with_no_scores, "it was recorded before ChartBook 0.9.0, which keeps a model's scores with a review of it, and it has none"),
], ids=["another score", "no record of the scores"])
def test_every_place_says_why_an_old_review_of_a_model_is_out_of_date(old_paper, tmp_path, change, why):
    change(old_paper)
    said = _reasons(old_paper, tmp_path)
    assert not [place for place, text in said.items() if why.replace(" since", "") not in text.replace(" since", "")], said


def test_the_workbook_names_each_reviewer_once_with_their_last_verdict(paper, tmp_path):
    """It said `val: maya, bob, bob` of numbers bob had approved and then rejected: a rejection read as a second approval."""
    for who, verdict in (("bob", "approved"), ("bob", "rejected"), ("Maya", "approved")):
        assert _run(paper, "review", "add", "claim/headline", "--scope", "text", "--set", f"reviewer={who}", "--set", f"verdict={verdict}").exit_code == 0
    line = _line_of(_run(paper, "audit").output, "claim/headline")
    assert "bob (ai, rejected)" in line and "bob (ai, approved)" not in line
    book = tmp_path / "fact-check.xlsx"
    _run(paper, "claims", "check-tex", "--appendix", str(book))
    for sheet, key in (("Assets & Lineage", "Asset ID"), ("Document Citations", "Asset Reference")):
        rows = list(openpyxl.load_workbook(book)[sheet].iter_rows(values_only=True))
        said = next(dict(zip(rows[0], row))["Reviews"] for row in rows[1:] if str(dict(zip(rows[0], row))[key]).startswith(f"{PIPELINE}:claim/headline"))
        assert said and said in line, sheet


def test_the_workbook_says_a_review_that_is_out_of_date(paper, tmp_path):
    """A review that had lapsed was left out, so the cell read as if there had been none."""
    _made_otherwise(paper)
    book = tmp_path / "fact-check.xlsx"
    _run(paper, "claims", "check-tex", "--appendix", str(book))
    rows = list(openpyxl.load_workbook(book)["Assets & Lineage"].iter_rows(values_only=True))
    (said,) = [dict(zip(rows[0], row))["Reviews"] for row in rows[1:] if row[0] == f"{PIPELINE}:table/fit"]
    assert said == MADE_OTHERWISE


CONFLICT = '<<<<<<< HEAD\n[[review]]\nasset = "claim/headline"\n=======\n>>>>>>> theirs\n'


@pytest.mark.parametrize("said_at", ["2026-12-31", "2026-12-31T10:00:00Z"])
@pytest.mark.parametrize("before", [0, 11])
def test_the_site_knows_the_last_of_two_reviews_of_one_moment(paper, tmp_path, said_at, before):
    """The site read the reviews newest first, and took the earlier of two of one day for the later: `Reviewed: method` of what the audit says is rejected."""
    shutil.rmtree(paper / "reviews")
    for verdict in [*["approved"] * before, "approved", "rejected"]:
        ran = _run(paper, "review", "add", "table/fit", "--scope", "method", "--verdict", verdict, "--set", "reviewer=maya", "--set", f"reviewed_at={said_at}", "--set", f"notes={verdict}{before}")
        assert ran.exit_code == 0, ran.output
    # As a person who reads the same table every day leaves it: one more review each time, and the last a rejection
    (written,) = (paper / "reviews").rglob("*.toml")
    first, last = written.read_text(encoding="utf-8").split("[[review]]")[1:]
    _write(written, "[[review]]" + "[[review]]".join([first] * (before + 1) + [last]))

    assert "rejected" in _line_of(_run(paper, "audit", "table/fit").output, "table/fit")
    site = tmp_path / "site"
    assert _run(paper, "docs", "build", "-f", str(site)).exit_code == 0
    pages = json.loads((site / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]
    (page,) = [page for page in pages if _same(page.get("id", ""), "table/fit")]
    assert page["review"]["state"] == "not_approved", page["review"]
    assert [one["fields"]["verdict"] for one in page["reviews"] if one["in_force"]] == ["rejected"]
    assert page["reviews"][0]["fields"]["verdict"] == "rejected"  # the newest first


@pytest.mark.parametrize("where", ["the project", "the catalog", "both, and the project's holds"])
def test_the_list_asks_the_rules_that_the_audit_asks(paper, where):
    """`review ls` read the project's own rules alone: with a rule in the catalog it said "Nothing to review", and the audit failed."""
    from chartbook.config import get_default_catalog_path

    shutil.rmtree(paper / "reviews")
    catalog = Path.home() / ".chartbook" / "catalog.toml"
    assert not catalog.exists()
    _write(catalog, "[catalog]\ntitle = \"Team\"\n\n" + (POLICY if where == "the catalog" else '[[policy.reviews]]\nkinds = ["note"]\nlabel = "notes"\nscope = "text"\n' if "both" in where else ""))
    if where != "the catalog":
        _write(paper / "chartbook.toml", MANIFEST + "\n" + POLICY)
    assert get_default_catalog_path() == catalog

    lacking = {(one["id"], next(scope for scope in ("method", "text") if f"{scope} review" in one["message"])) for one in _result(_run(paper, "audit", "--json"))["violations"]}
    listed = {(one["id"], one["scope"]) for one in _result(_run(paper, "review", "ls", "--json"))["todo"]}
    assert listed == lacking and len(lacking) >= len(MADE)
    assert "Nothing to review" not in _run(paper, "review", "ls").output
    checked = _run(paper, "run", "--check")
    print(checked.output)
    assert "review" in checked.output and _run(paper, "audit").exit_code == checked.exit_code == 1


def test_an_audit_fails_where_a_review_file_cannot_be_read(paper):
    """After a merge left its marks in one file, every asset was `not reviewed` and the audit passed."""
    with open(paper / "reviews" / "fit.toml", "a", encoding="utf-8", newline="\n") as file:
        file.write(CONFLICT)
    ran = _run(paper, "audit")
    assert ran.exit_code == 1, ran.output
    assert "not reviewed" not in ran.output and "reviewed by" not in ran.output
    assert f"{Path('reviews', 'fit.toml')}: could not parse review TOML: Git's conflict marks are in it" in ran.output  # the path as this system writes it
    assert f"No review of {PIPELINE} is counted until it can be read." in ran.output
    assert "reviews skipped in index" not in ran.output  # said once, as the problem it is
    # Of one asset as well: its own reviews, in another file, are not counted either
    alone = _run(paper, "audit", "claim/headline")
    assert alone.exit_code == 1 and "No review of" in alone.output, alone.output
    found = _result(_run(paper, "audit", "--json"))
    assert not found["passed"] and all(one["own_reviews"] is None for one in found["assets"])
    check = _run(paper, "run", "--check")
    assert check.exit_code == 1 and check.output.count("could not parse") == 1, check.output
    assert "reviews/fit.toml: could not parse review TOML: Git's conflict marks are in it" in check.output.replace("\\", "/")


def test_an_audit_says_a_review_of_an_asset_that_is_not_declared(paper):
    """A note renamed after its review: `chartbook run --check` said the review counts for nothing, the audit said nothing."""
    _replace(paper / "chartbook.toml", "[notes.method]", "[notes.methods]")
    said = f"asset 'note/method' is not an asset {PIPELINE} declares, so this review counts for nothing."
    ran = _run(paper, "audit")
    assert ran.exit_code == 1 and ran.output.count(f"reviews/method.toml: {said}") == 1, ran.output
    assert said in _run(paper, "run", "--check").output
    # The audit of one claim is of that claim and what it rests on
    assert _run(paper, "audit", "claim/headline").exit_code == 0


def test_an_audit_of_all_says_a_lapsed_review_of_what_no_claim_rests_on(paper):
    """A file's sign-off lapsed and `chartbook audit` printed OK and no word of it: it lists claims and tables."""
    _write(paper / "_data/filing.txt", "another line\n")
    ran = _run(paper, "audit")
    assert "1 other asset has a review that is out of date:" in ran.output, ran.output
    assert "  ! file/filing   the review of its file is out of date: it changed since" in ran.output
    (lapsed,) = _result(_run(paper, "audit", "--json"))["reviews_out_of_date"]
    assert lapsed["id"] == f"{PIPELINE}:file/filing" and len(lapsed["stale_text"]) == 1
    # A sign-off that lapsed is reported, and fails nothing without a policy that asks for it
    assert ran.exit_code == 0


def test_the_audit_and_the_index_read_the_same_reviews(paper):
    built = index.build_index(load_manifest(paper))
    in_index = {r["id"] for r in built["records"] if r["kind"] == "Review"}
    report = audit.audit_assets(paper)
    in_audit = {
        r["id"] for c in report.claims for of in (c.own_reviews, *c.cone_assets) if of
        for r in (*sum(of.current.values(), []), *sum(of.stale.values(), []))
    }
    assert in_audit <= in_index and len(in_index) == len(MADE) + len(READ)


# The mark at the start of a line ----------------------------------------------------------------------


def _row(text: str, ref: str) -> str:
    return next(line for line in text.splitlines() if line.split()[1:2] == [ref])


def test_the_mark_of_a_line_is_a_tick_only_where_the_reviews_hold(paper):
    """`✓ table/fit   the review of its numbers is out of date` under `OK`: a tick and a bare OK beside a review that no longer held.

    And `✓ table/x   not reviewed` read as an approval. The tick is for checks
    that pass and reviews that hold; the headline counts the reviews that do not.
    """
    ran = _run(paper, "audit")
    assert ran.exit_code == 0 and f"Audit of {PIPELINE}: OK (1 claim, 1 table, " in ran.output, ran.output
    assert _row(ran.output, "table/fit") == "  ✓ table/fit        numbers match; method reviewed by maya (ai, approved)"
    # New numbers by the method that was reviewed leave the mark, and another method does not
    _replace(paper / "tables/fit.csv", "23.8", "23.9")
    _replace(paper / "paper/main.tex", "23.8", "23.9")
    assert _row(_run(paper, "audit").output, "table/fit").startswith("  ✓ ")
    _made_otherwise(paper)
    ran = _run(paper, "audit")
    assert f"Audit of {PIPELINE}: OK, 1 review out of date (1 claim, 1 table, " in ran.output, ran.output
    assert _row(ran.output, "table/fit") == f"  ! table/fit        numbers match; {MADE_OTHERWISE}"
    assert ran.exit_code == 0  # whether a review out of date fails is for a policy to say
    assert _run(paper, "audit", "--policy", str(paper / "policy.toml")).exit_code == 1
    # Nobody reviewed it
    (paper / "reviews" / "fit.toml").unlink()
    ran = _run(paper, "audit")
    assert _row(ran.output, "table/fit") == "  · table/fit        numbers match; not reviewed"
    assert f"Audit of {PIPELINE}: OK (1 claim, " in ran.output and ran.exit_code == 0
    # Its one reviewer rejected it
    assert _run(paper, "review", "add", "table/fit", "--verdict", "rejected", "--set", "reviewer=bob").exit_code == 0
    assert _row(_run(paper, "audit").output, "table/fit") == "  ! table/fit        numbers match; method reviewed by bob (ai, rejected)"
    # A check that fails
    _replace(paper / "paper/main.tex", "23.9", "99.9")
    ran = _run(paper, "audit")
    assert ran.exit_code == 1 and _row(ran.output, "table/fit").startswith("  ✗ table/fit ") and ": FAILED (" in ran.output


def test_a_review_counted_out_of_date_is_counted_once(paper):
    """The headline's count is of reviews: the dataframe's, under the claim that rests on it and nowhere else."""
    _replace(paper / "chartbook.toml", "Monthly rates.", "Weekly rates.")
    ran = _run(paper, "audit")
    assert f"Audit of {PIPELINE}: OK, 1 review out of date (" in ran.output, ran.output
    # Each line that rests on it names it, and how its reviews stand is said once, below them
    assert ran.output.count("      ! upstream, with a review out of date: dataframe/rates\n") == 2
    below = "1 other asset has a review that is out of date:\n  ! dataframe/rates   the review of its method is out of date: it changed since: its write-up said “Monthly” and says “Weekly”\n"
    assert ran.output.endswith(f"{below}To see what is to review:\n  chartbook review ls --project-dir {missing._quoted(paper)}\n") and ran.output.count("changed since") == 1


#: A line of an audit with the names taken out: its mark, and its words
_NAMES = [(r"by [\w-]+ \([\w, ]+\)(, [\w-]+ \([\w, ]+\))*", "by WHO"), (r"^  (\S) \S+ +", r"\1 "), (r"^Audit of \S+: ", ""), (r" \(\d.*\)$", ""), (r"\d+ reviews?", "N reviews"), (r"changed since: .*", "changed since: WHAT"), (r"it says “.*", "it says WHAT")]


def _shape(line: str) -> str:
    import re

    for old, new in _NAMES:
        line = re.sub(old, new, line)
    return line


def test_the_guide_shows_lines_the_audit_prints(paper):
    """The guide said the audit "flags any `value` review as `STALE`", a word it never printed, above a tick beside `not reviewed`."""
    import re

    printed = set()
    steps = [
        lambda: None,
        lambda: _replace(paper / "tables/fit.csv", "23.8", "23.9") or _replace(paper / "paper/main.tex", "23.8", "23.9"),
        lambda: (paper / "reviews" / "fit.toml").unlink(),
        lambda: (paper / "reviews" / "headline.toml").unlink(),
        lambda: _run(paper, "review", "add", "claim/headline", "--scope", "method", "--verdict", "approved", "--set", "reviewer=maya"),
        lambda: _run(paper, "review", "add", "claim/headline", "--scope", "method", "--verdict", "approved", "--set", "reviewer=ana"),
        lambda: _replace(paper / "paper/main.tex", "14.0", "99.9"),  # a wrong number in the paper: FAILED, and the claim's line says how many
        lambda: _replace(paper / "paper/main.tex", "99.9", "14.0") or [
            _run(paper, "review", "add", "claim/headline", "--scope", "text", "--verdict", "approved", "--set", f"reviewer={who}") for who in ("ben", "lee")
        ],
        lambda: _replace(paper / "claims/headline.toml", "14.0", "88.8"),  # new data: the claim and the paper both type the old number
    ]
    for step in steps:
        step()
        printed |= {_shape(line) for line in _run(paper, "audit").output.splitlines()}
    page = (Path(__file__).parent.parent / "docs_src" / "guide" / "audit-a-result.md").read_text(encoding="utf-8")
    assert "STALE" not in page and "exits 0 whatever it finds" not in page
    shown = [
        line for block in re.findall(r"```console\n(.*?)```", page, flags=re.S) if block.startswith("$ chartbook audit\n")
        for line in block.splitlines() if re.match(r"  \S (claim|table)/|Audit of ", line)
    ]
    assert len(shown) >= 4, "the guide shows an audit"
    assert not [line for line in shown if _shape(line) not in printed], printed


# Who a review is by, and what they found -----------------------------------------------------------------


def _reviews_of(folder: Path, name: str) -> list:
    import tomli

    path = folder / "reviews" / f"{name}.toml"
    return tomli.loads(path.read_text(encoding="utf-8"))["review"] if path.is_file() else []


@pytest.fixture
def named_by_git(tmp_path, monkeypatch) -> str:
    """Git has a name for the user: Ann Example."""
    settings = tmp_path / "git-with-a-name"
    settings.write_text("[user]\n\tname = Ann Example\n\temail = ann@example.invalid\n", encoding="utf-8", newline="\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
    return "Ann Example"


def test_a_review_with_no_verdict_is_refused_with_the_line_to_type(paper, named_by_git, monkeypatch):
    """`chartbook review add claim/x --scope method` wrote a review by nobody that found nothing, and the audit said `method reviewed by reviewer`."""
    import shlex

    (paper / "reviews" / "headline.toml").unlink()
    monkeypatch.chdir(paper)
    ran = CliRunner().invoke(main, ["review", "add", "claim/headline", "--scope", "method", "--set", "note=two words"])
    assert ran.exit_code == 1 and "this one has no verdict" in ran.output, ran.output
    assert not _reviews_of(paper, "headline"), "nothing is written"
    (line,) = [one.strip() for one in ran.output.splitlines() if one.startswith("  chartbook ")]
    assert "--verdict approved" in line and "--scope method" in line
    again = CliRunner().invoke(main, shlex.split(line.replace("=NAME", "=checker"))[1:])
    assert again.exit_code == 0, again.output
    (review,) = _reviews_of(paper, "headline")
    assert (review["reviewer"], review["verdict"], review["note"], review["scope"]) == ("checker", "approved", "two words", "method")
    # A command that a script runs is not said to be a person's: only one typed at a terminal is
    assert review["reviewer_type"] == "ai"
    assert "method reviewed by checker (ai, approved)" in _run(paper, "audit").output


def test_a_review_typed_at_a_terminal_in_gits_name_is_a_persons(paper, named_by_git, monkeypatch):
    from chartbook import cli

    monkeypatch.setattr(cli, "_can_ask", lambda: True)
    assert _run(paper, "review", "add", "table/fit", "--verdict", "approved").exit_code == 0
    assert _run(paper, "review", "add", "chart/curve", "--verdict", "approved", "--set", "reviewer=desk").exit_code == 0
    mine, named = _reviews_of(paper, "fit")[-1], _reviews_of(paper, "curve")[-1]
    assert (mine["reviewer"], mine["reviewer_type"]) == (named_by_git, "human")
    assert (named["reviewer"], named["reviewer_type"]) == ("desk", "human"), "whoever types at a terminal is a person"


def test_a_review_by_nobody_is_refused_where_git_has_no_name(paper):
    ran = _run(paper, "review", "add", "table/fit", "--verdict", "rejected")
    assert ran.exit_code == 1 and "git has no name for you" in ran.output, ran.output
    (line,) = [one.strip() for one in ran.output.splitlines() if one.startswith("  chartbook ")]
    assert line.startswith("chartbook review add table/fit ") and f"--verdict rejected --set {missing._quoted('reviewer=NAME')}" in line  # each word as this system's shell takes it
    assert len(_reviews_of(paper, "fit")) == 1, "nothing is written"


def test_two_verdicts_on_one_line_are_refused(paper):
    ran = _run(paper, "review", "add", "table/fit", "--verdict", "approved", "--set", "verdict=rejected", "--set", "reviewer=bob")
    assert ran.exit_code == 2 and "say two things" in ran.output, ran.output
    assert _run(paper, "review", "add", "table/fit", "--verdict", "approved", "--set", "verdict=approved", "--set", "reviewer=bob").exit_code == 0


ONE_RULE = '[[policy.reviews]]\nkinds = ["table"]\nscope = "method"\nlabel = "how it is made"\n'


def _by_hand(paper: Path, *fields: str) -> None:
    """The table's one review, as a file written by hand holds it: with *fields* and nothing else of the reviewer's."""
    path = paper / "reviews" / "fit.toml"
    (review,) = [one for one in _reviews_of(paper, "fit")]
    kept = "".join(f'{key} = "{review[key]}"\n' for key in ("asset", "target_hash", "scope"))
    _write(path, "[[review]]\n" + kept + "".join(f"{one}\n" for one in fields))


@pytest.mark.parametrize(
    ("fields", "said", "not_counted"),
    [
        ((), "method reviewed by someone unnamed (no verdict)", "someone unnamed (no verdict)"),
        (('reviewer = "bob"',), "method reviewed by bob (no verdict)", "bob (no verdict)"),
        (('reviewer = "bob"', 'verdict = "rejected"'), "method reviewed by bob (rejected)", "bob (rejected)"),
        (('reviewer = "bob"', 'verdict = "needs work"'), "method reviewed by bob (needs work)", "bob (needs work)"),
    ],
    ids=["nobody, nothing", "no verdict", "rejected", "a word of their own"],
)
def test_a_review_that_does_not_approve_is_never_said_as_an_approval(paper, tmp_path, fields, said, not_counted):
    """A review with no verdict, or a rejection, met a rule that asks for a review, and a review by nobody read `reviewed by reviewer`."""
    _by_hand(paper, *fields)
    _write(paper / "one-rule.toml", ONE_RULE)
    # The audit: its words, its mark, and the line under the claim that rests on the table
    ran = _run(paper, "audit")
    assert _row(ran.output, "table/fit") == f"  ! table/fit        numbers match; {said}", ran.output
    assert f"      ! table/fit: {said}" in ran.output and "by reviewer" not in ran.output
    # A rule that asks for a review asks for an approval, under both commands that hold a pipeline to a policy
    held = _run(paper, "audit", "--policy", str(paper / "one-rule.toml"))
    assert held.exit_code == 1 and "  ✗ how it is made: table/fit needs a method review" in held.output, held.output
    checked = _run(paper, "run", "--check", "--policy", str(paper / "one-rule.toml"))
    assert checked.exit_code == 1 and "[how it is made] table/fit needs a method review." in checked.output, checked.output
    (finding,) = _result(_run(paper, "audit", "--policy", str(paper / "one-rule.toml"), "--json"))["violations"]
    assert f"found 0. Not counted: {not_counted}." in finding["message"]
    # The workbook says what the audit says
    book = tmp_path / "fact-check.xlsx"
    _run(paper, "claims", "check-tex", "--appendix", str(book))
    rows = list(openpyxl.load_workbook(book)["Assets & Lineage"].iter_rows(values_only=True))
    (cell,) = [dict(zip(rows[0], row))["Reviews"] for row in rows[1:] if row[0] == f"{PIPELINE}:table/fit"]
    assert cell == said
    # In JSON the review is listed with what it says, and nothing that it does not
    (review,) = _result(_run(paper, "audit", "table/fit", "--json"))["assets"][0]["own_reviews"]["current_method"]
    wrote = dict(one.replace('"', "").split(" = ") for one in fields)
    assert {key: review["fields"].get(key) for key in ("reviewer", "verdict")} == {"reviewer": wrote.get("reviewer"), "verdict": wrote.get("verdict")}


def test_a_rule_that_names_a_verdict_counts_it(paper):
    """A rule counts approvals unless it says which verdicts it counts: then a word of the team's own is counted."""
    _by_hand(paper, 'reviewer = "bob"', 'verdict = "needs work"')
    _write(paper / "one-rule.toml", ONE_RULE + 'match = { verdict = ["approved", "needs work"] }\n')
    assert _run(paper, "audit", "--policy", str(paper / "one-rule.toml")).exit_code == 0
    _write(paper / "one-rule.toml", ONE_RULE + 'match = { verdict = "approved" }\n')
    held = _run(paper, "audit", "--policy", str(paper / "one-rule.toml"))
    assert held.exit_code == 1 and "Not counted" not in held.output, held.output


# The badge of a site's page ----------------------------------------------------------------------------


def _page(folder: Path, tmp_path: Path, ref: str) -> dict:
    """The data of the site's page of *ref*: what the badge beside its title and the list of its reviews are drawn from."""
    site = tmp_path / f"site{len(list(tmp_path.glob('site*')))}"
    ran = _run(folder, "docs", "build", "-f", str(site))
    assert ran.exit_code == 0, ran.output
    pages = json.loads((site / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]
    return next(page for page in pages if _same(page.get("id", ""), ref))


def test_the_badge_of_a_page_is_the_mark_of_the_audit(paper, tmp_path):
    """A claim's page said "Reviewed · current" in green above a review of its numbers that was out of date, which the audit marked `!`.

    The site had a rule of its own, the best of the reviews. There is one rule,
    the audit's, and the page's data says its word.
    """
    def both(ref: str) -> tuple[str, str]:
        of = _page(paper, tmp_path, ref)["review"]
        return _row(_run(paper, "audit").output, ref).split()[0], of["state"], of["words"]

    assert both("table/fit") == ("✓", "reviewed", "Reviewed: method (ai)")
    assert both("claim/headline") == ("✓", "reviewed", "Reviewed: method (ai), text (ai)")
    # Its method changes, and there is no review of this one
    _made_otherwise(paper)
    assert both("table/fit") == ("!", "out_of_date", "Out of date: method")
    # Of a claim whose sentence changes, the review of its method holds, and it is not "reviewed"
    _replace(paper / "chartbook.toml", "The spread is", "The spread was")
    assert both("claim/headline") == ("!", "out_of_date", "Out of date: text")
    of = _page(paper, tmp_path, "claim/headline")["review"]
    assert (of["in_force"], of["current"]) == (2, 1)
    # Nobody reviewed it
    (paper / "reviews" / "fit.toml").unlink()
    assert both("table/fit") == ("·", "none", "Not reviewed")
    # Its one reviewer rejected it
    assert _run(paper, "review", "add", "table/fit", "--verdict", "rejected", "--set", "reviewer=bob").exit_code == 0
    assert both("table/fit") == ("!", "not_approved", "Not approved: method")
    # And approves it after all: their later word takes the place of the earlier
    assert _run(paper, "review", "add", "table/fit", "--verdict", "approved", "--set", "reviewer=bob", "--set", "reviewed_at=2099-01-01T00:00:00Z").exit_code == 0
    assert both("table/fit") == ("✓", "reviewed", "Reviewed: method (ai)")


#: A policy in the project's own chartbook.toml: a person reads the words
A_PERSON_READS = '\n[[policy.reviews]]\nkinds = ["claim"]\nscope = "text"\nlabel = "A person read it"\nmatch = { reviewer_type = "human" }\n'
_PERSON, _AGENT = {"reviewer": "Ada Quill", "reviewer_type": "human"}, {"reviewer": "ada  quill", "reviewer_type": "ai"}
#: What was said of a claim's text, in order, with `changes` where its words changed; then how its badge stands, and the words of it
SAID_OF_A_TEXT = {
    "a person approved": ([(_PERSON, "approved")], "reviewed", "Reviewed: method (ai), text"),
    "an agent alone approved": ([(_AGENT, "approved")], "to_review", "Reviewed: method (ai); to review: text"),
    "nobody reviewed": ([], "to_review", "Reviewed: method (ai); to review: text"),
    "an agent in the name of who rejected": ([(_PERSON, "rejected"), (_AGENT, "approved")], "not_approved", "Not approved: text"),
    "a person in the name of an agent that rejected": ([(_AGENT, "rejected"), (_PERSON, "approved")], "not_approved", "Not approved: text"),
    "the person changed their mind": ([(_PERSON, "rejected"), (_AGENT, "approved"), (_PERSON, "approved")], "reviewed", "Reviewed: method (ai), text"),
    "an agent after the words changed": ([(_PERSON, "approved"), "changes", (_AGENT, "approved")], "out_of_date", "Out of date: text"),
    "a person after the words changed": ([(_PERSON, "approved"), "changes", (_PERSON, "approved")], "reviewed", "Reviewed: method (ai), text"),
    "another person after the words changed": ([(_PERSON, "approved"), "changes", ({**_PERSON, "reviewer": "Ben"}, "approved")], "reviewed", "Reviewed: method (ai), text"),
}


@pytest.mark.parametrize("case", SAID_OF_A_TEXT)
def test_a_badge_is_green_only_where_the_audit_and_the_list_ask_for_nothing(paper, tmp_path, case):
    """An agent's approval in a person's name took the place of their rejection, and a badge was green where the audit had a cross for the same claim."""
    said, state, words = SAID_OF_A_TEXT[case]
    with open(paper / "chartbook.toml", "a", encoding="utf-8", newline="\n") as file:
        file.write(A_PERSON_READS)
    method = [one for one in _reviews_of(paper, "headline") if one["scope"] == "method"]
    file, given = paper / "reviews" / "headline.toml", []
    for at, step in enumerate(said):
        if step == "changes":
            _replace(paper / "chartbook.toml", "The spread is", "The spread was")
            continue
        fields, verdict = step
        _write(file, tomli_w.dumps({"review": method}))
        assert _run(paper, "review", "add", "claim/headline", "--scope", "text", "--verdict", verdict, "--set", "reviewer=zoe").exit_code == 0
        given.append({**_reviews_of(paper, "headline")[-1], **fields, "reviewed_at": f"2099-01-0{at + 1}T00:00:00Z"})
    _write(file, tomli_w.dumps({"review": [*method, *given]}))
    use_site(writer="react")
    badge = _page(paper, tmp_path, "claim/headline")["review"]
    assert (badge["state"], badge["words"]) == (state, words)
    green = state == "reviewed"
    met = green or case == "a person in the name of an agent that rejected"  # whose word a rule for a person's does not ask
    audited = _run(paper, "audit")
    assert _row(audited.output, "claim/headline").startswith("  ✓ " if green else "  ! " if met else "  ✗ ") and (audited.exit_code == 0) == met, audited.output
    assert ("A person read it" in badge["title"]) != met
    assert [one["id"] for one in _result(_run(paper, "review", "ls", "--json"))["todo"]] == [f"{PIPELINE}:claim/headline"] * (not green)
    assert (_run(paper, "run", "--check").exit_code == 0) == met
    # Each reviewer once in each place, the program with what it is beside its name
    who = {(one["reviewer"], one["reviewer_type"]): one["verdict"] for one in given[said.index("changes") if "changes" in said else 0:]}
    for shown in (badge["title"], audited.output):
        for (name, kind), verdict in who.items():
            assert shown.count(f"{name} (ai, {verdict})" if kind == "ai" else f"{name} ({verdict})") == 1, shown


#: Who approved each kind of a claim (None: its review has no `reviewer_type`), and what its badge says
WHO_APPROVED = {
    "an agent both": (["ai"], ["ai"], "Reviewed: method (ai), text (ai)"),
    "a person the method, an agent the text": ([None], ["ai"], "Reviewed: method, text (ai)"),
    "a person and an agent": (["human"], ["ai", "Human"], "Reviewed: method, text"),
    "an agent and somebody with no type": (["human"], ["ai", None], "Reviewed: method, text"),
    "several that are no person": (["ai", "AI"], ["ai", "a script"], "Reviewed: method (ai), text (ai, a script)"),
    "a type with no character that shows": ([None], ["\u200b"], "Reviewed: method, text (no person)"),
}


@pytest.mark.parametrize("case", WHO_APPROVED)
def test_a_badge_says_where_no_person_approved(paper, tmp_path, case):
    """The green badge of a claim that only an agent had approved was that of one that a person had read."""
    method, text, words = WHO_APPROVED[case]
    given = []
    for scope, types in (("method", method), ("text", text)):
        (like,) = [one for one in _reviews_of(paper, "headline") if one["scope"] == scope]
        given += [{**{k: v for k, v in like.items() if k != "reviewer_type"}, "reviewer": f"r{at}", **({"reviewer_type": said} if said else {})} for at, said in enumerate(types)]
    _write(paper / "reviews" / "headline.toml", tomli_w.dumps({"review": given}))
    use_site(writer="react")
    badge = _page(paper, tmp_path, "claim/headline")["review"]
    assert (badge["state"], badge["words"], badge["lacks"]) == ("reviewed", words, [])


def _in_its_docs(folder: Path, ref: str) -> str:
    """What `chartbook get-docs` says of an asset's reviews, newest first."""
    records = index.build_index(load_manifest(folder))["records"]
    (record,) = [one for one in records if _same(one["id"], ref)]
    return "\n".join(assets._review_said(one, lambda said: str(said or "")) for one in reviews.newest_first([one for one in records if one["kind"] == "Review" and one["asset"] == record["id"]]))


@pytest.mark.parametrize("case", ["an agent alone approved", "an agent in the name of who rejected", "an agent after the words changed"])
def test_a_catalog_and_who_adopts_its_reviews_are_told_the_same(paper, tmp_path, monkeypatch, case):
    test_a_badge_is_green_only_where_the_audit_and_the_list_ask_for_nothing(paper, tmp_path, case)
    here = _page(paper, tmp_path, "claim/headline")["review"]
    assert _from_elsewhere(paper, tmp_path, monkeypatch)
    (round_,) = tmp_path.glob("elsewhere*")
    ran = _run(round_ / "catalog", "docs", "build")
    assert ran.exit_code == 0, ran.output
    site = json.loads((round_ / "catalog" / "docs" / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))
    (there,) = [one["review"] for one in site["records"] if _same(one.get("id", ""), "claim/headline")]
    assert (there["state"], there["words"], there["title"]) == (here["state"], here["words"], here["title"])
    own = _result(_run(paper, "audit", "claim/headline", "--json"))["assets"][0]["own_reviews"]
    for way in ("store", "path", "git"):
        cone = _result(_run(round_ / way, "audit", "claim/k", "--json"))["assets"][0]["cone"]
        (adopted,) = [one for one in cone if _same(one["id"], "claim/headline")]
        for which in ("current_text", "stale_text"):
            assert [(one["fields"]["reviewer"], one["fields"]["verdict"]) for one in adopted[which]] == [(one["fields"]["reviewer"], one["fields"]["verdict"]) for one in own[which]], way


@pytest.mark.parametrize("word", ["ai", "manual", "Person", "robot"])
def test_a_reviewer_type_that_is_not_human_is_beside_the_name_everywhere(paper, tmp_path, word):
    """`manual` was shown nowhere, so that `Max Frey (approved)` read as a person's, beside a rule that no person had met."""
    assert _run(paper, "review", "add", "table/fit", "--verdict", "rejected", "--set", "reviewer=Max Frey", "--set", f"reviewer_type={word}", "--set", "role=validation", "--set", "notes=Too few years.").exit_code == 0
    assert f"Max Frey (validation, {word}, rejected)" in _row(_run(paper, "audit").output, "table/fit")
    assert f"Max Frey ({word}) rejected it: “Too few years.”" in _run(paper, "review", "ls").output
    use_site(writer="react")
    assert word in _page(paper, tmp_path, "table/fit")["review"]["title"]
    assert _in_its_docs(paper, "table/fit").startswith(f"- Max Frey (validation, {word}): rejected, 20") and "(method): “Too few years.”" in _in_its_docs(paper, "table/fit")


def test_a_page_counts_the_reviews_in_force_and_lists_the_earlier_ones_apart(paper, tmp_path):
    """A claim's page said "2 of 4 current" of two reviewers' reviews and the two earlier ones of theirs that these replaced."""
    _replace(paper / "chartbook.toml", "The spread is", "The spread was")
    assert _run(paper, "review", "add", "claim/headline", "--scope", "text", "--verdict", "approved", "--set", "reviewer=maya", "--set", "reviewed_at=2099-01-01T00:00:00Z").exit_code == 0
    page = _page(paper, tmp_path, "claim/headline")
    # The method did not change, so its review is the one there was
    method = "method"
    assert sorted((r["scope"], r["current"], r["in_force"]) for r in page["reviews"]) == [(method, True, True), ("text", False, False), ("text", True, True)]
    assert (page["review"]["state"], page["review"]["in_force"], page["review"]["current"]) == ("reviewed", 2, 2)
    # Another reviewer's review of the text as it was is nobody's earlier review: it is in force, and out of date
    kept = _reviews_of(paper, "headline")
    _write(paper / "reviews" / "headline.toml", tomli_w.dumps({"review": [*kept, {**next(one for one in kept if one["scope"] == "text"), "reviewer": "wei"}]}))
    page = _page(paper, tmp_path, "claim/headline")
    assert sorted((r["fields"]["reviewer"], r["scope"], r["current"]) for r in page["reviews"] if r["in_force"]) == [
        ("maya", method, True), ("maya", "text", True), ("wei", "text", False),
    ]
    assert (page["review"]["state"], page["review"]["in_force"], page["review"]["current"]) == ("reviewed", 3, 2)


def test_a_pipeline_that_records_no_review_says_nothing_of_reviews_on_its_pages(paper, tmp_path):
    """Every claim, table, model, chart and dataframe of a project with no review of anything said "Not reviewed", which read as a reproach."""
    assert _page(paper, tmp_path, "chart/curve")["review"]["state"] == "reviewed"
    for file in (paper / "reviews").iterdir():
        if file.name != "curve.toml":
            file.unlink()
    # One review of anything, and every page says how it stands
    assert _page(paper, tmp_path, "table/fit")["review"]["state"] == "none"
    (paper / "reviews" / "curve.toml").unlink()
    for ref in ASSETS:
        page = _page(paper, tmp_path, ref)
        assert "review" not in page and "reviews" not in page, ref


# `chartbook review ls` ---------------------------------------------------------------------------------


def test_review_ls_says_what_needs_a_review(paper):
    """Nothing answered "what here still needs a review, or has one out of date?": the audit lists claims and tables, and what they rest on."""
    ran = _run(paper, "review", "ls")
    assert ran.exit_code == 0 and ran.output == "Nothing to review: 6 methods and 3 texts hold.\n", ran.output
    _made_otherwise(paper)
    (paper / "reviews" / "curve.toml").unlink()  # nobody reviewed it and no rule asks about it: it is not to do
    lines = _run(paper, "review", "ls").output.splitlines()
    assert lines[:4] == [
        f"{PIPELINE}: 1 to review", "Method, to review again: 1",
        "  ! table/fit   since maya (ai) approved: its method changed: its write-up is new", "Holding: 4 methods, 3 texts.",
    ]
    # A list changes nothing and fails nothing: the audit and a policy are what hold a pipeline to its reviews
    assert _run(paper, "review", "ls").exit_code == 0


def test_review_ls_stops_where_a_review_file_cannot_be_read(paper):
    with open(paper / "reviews" / "fit.toml", "a", encoding="utf-8", newline="\n") as file:
        file.write(CONFLICT)
    ran = _run(paper, "review", "ls")
    assert ran.exit_code == 1 and f"{Path('reviews', 'fit.toml')}: could not parse review TOML" in ran.output and "not reviewed" not in ran.output, ran.output


# What one asset rests on ---------------------------------------------------------------------------------


def test_an_audit_of_one_asset_draws_what_it_rests_on(paper):
    """`chartbook audit claim/headline` printed one line, and what the claim rests on was in `--json` alone."""
    lines = _run(paper, "audit", "claim/headline").output.splitlines()
    tree = lines[lines.index("claim/headline rests on:") + 1:][:6]
    assert [line.rsplit("   ", 1)[0].rstrip() for line in tree] == [
        "  ├── dataframe/rates",
        "  ├── chart/curve",
        "  │   └── dataframe/rates",
        "  └── table/fit",
        "      └── model/ar1",
        "          └── dataframe/rates",
    ]
    said = "✓ method reviewed by maya (ai, approved)"
    assert [line.rsplit("   ", 1)[1] for line in tree] == [said, said, "above", said, said, "above"]
    # How a review upstream stands is in the tree
    _replace(paper / "chartbook.toml", "An AR(1).", "An AR(2).")
    assert "      └── model/ar1             ! the review of its method is out of date" in _run(paper, "audit", "claim/headline").output
    # The audit of all has a line for each, and no tree
    assert "rests on:" not in _run(paper, "audit").output


def test_a_dependencys_asset_in_the_tree_has_the_commit_it_is_pinned_at():
    report = audit.ClaimAuditReport(
        claim_id="acme/here:claim/x", name="x", spec_hash=None, content_hash=None, inline_ok=True,
        cone_assets=[audit.AssetReviewSummary(asset_id="acme/up:claim/n", kind="Claim")],
        rests_on={"acme/here:claim/x": ["acme/up:claim/n"], "acme/up:claim/n": []}, pinned_at={"acme/up:claim/n": "0123456789abcdef"},
    )
    assert audit._chain_said(report, "acme/here") == ["claim/x rests on:", "  └── acme/up:claim/n at 0123456   · not reviewed"]


def test_lineage_of_one_asset_says_the_line_that_draws_it(paper):
    """`chartbook lineage claim/headline` said `Got unexpected extra argument`."""
    ran = _run(paper, "lineage", "claim/headline")
    assert ran.exit_code == 2 and "\n  chartbook audit claim/headline --project-dir " in ran.output, ran.output


def test_a_wrong_number_in_a_note_is_of_the_claim_it_cites(paper):
    """It was among "problems of no one claim or table", though the note cites one claim; the paper's sat under theirs."""
    with open(paper / "notes" / "method.md", "a", encoding="utf-8", newline="\n") as file:
        file.write("\nThe spread is [99 bps](cb:claim/headline#spread).\n")
    ran = _run(paper, "audit")
    assert ran.exit_code == 1 and "of no one claim or table" not in ran.output, ran.output
    lines = ran.output.splitlines()
    # The claim's line says how many, and each is in the one list of wrong numbers below the lines, as one in the paper is
    (claim,) = [line for line in lines if line.startswith("  ✗ claim/headline")]
    assert "   1 value written is not the stored one; " in claim
    at = lines.index("1 value written in the text is not the stored one:")
    assert lines[at + 1].startswith("  ✗ notes/method.md:5: [99 bps](cb:claim/headline#spread): the text says") and ran.output.count("the text says") == 1
    # It is that claim's: the table's audit passes, and the claim's own does not, and says it under the claim
    assert _run(paper, "audit", "table/fit").exit_code == 0
    own = _run(paper, "audit", "claim/headline")
    assert own.exit_code == 1 and "\n      ✗ notes/method.md:5: [99 bps](cb:claim/headline#spread): the text says" in own.output


# What a policy finds ------------------------------------------------------------------------------------


def test_a_policys_finding_marks_its_line_and_says_its_rule_once(paper):
    """Under `FAILED` every line kept its tick, and `run --check` printed `[numbers] …: numbers: requires`."""
    (paper / "reviews" / "fit.toml").unlink()
    _write(paper / "one-rule.toml", ONE_RULE)
    ran = _run(paper, "audit", "--policy", str(paper / "one-rule.toml"))
    lines = ran.output.splitlines()
    at = lines.index("  ✗ table/fit        numbers match; not reviewed")
    assert lines[at + 1] == "      ✗ the policy asks more of it: see below" and ran.exit_code == 1
    assert "  ✗ how it is made: table/fit needs a method review" in lines
    assert lines[1].startswith("  ✓ claim/headline "), "a line the policy has nothing against keeps its mark"
    checked = _run(paper, "run", "--check", "--policy", str(paper / "one-rule.toml")).output
    assert checked.count("how it is made") == 1 and "[how it is made] table/fit needs a method review." in checked


@pytest.mark.parametrize(("scope", "typed"), [("text", " --scope text"), ("method", " --scope method")])
def test_a_finding_about_a_dependencys_asset_says_how_to_review_it_here(scope, typed):
    """A rule covers the claims a dependency pins, and nothing said that `chartbook review add acme/up:claim/n` reviews one here."""
    records = [{"kind": "Claim", "id": "acme/up:claim/n", "ref": {"kind": "claim", "name": "n"}}, {"kind": "Claim", "id": "acme/here:claim/x", "ref": {"kind": "claim", "name": "x"}}]
    policy = {"reviews": [{"kinds": ["claim"], "scope": scope, "min_count": 1, "match": {}}]}
    theirs, ours = audit.evaluate_review_policies(records, policy, root="acme/here", there=" --project-dir there")
    assert theirs.message.endswith(f" To review it here:\n  chartbook review add acme/up:claim/n{typed} --verdict approved --project-dir there")
    assert "chartbook review add" not in ours.message


# Small words --------------------------------------------------------------------------------------------


def test_run_check_counts_the_notes(paper):
    ran = _run(paper, "run", "--check")
    assert ran.exit_code == 0 and "1 notebook, 1 note, 1 model, " in ran.output, ran.output


def _typed_at_a_program(folder: Path, *args: str) -> None:
    ran = _run(folder, "review", "add", *args)
    assert ran.exit_code == 0, ran.output


def test_one_name_is_one_reviewer_of_the_two_that_a_rule_asks_for(paper):
    """What 0.9.1 recorded of a program does not say so, and the same program's review of today was counted beside it: `min_count = 2` held with one."""
    shutil.rmtree(paper / "reviews")
    _write(paper / "chartbook.toml", MANIFEST + '\n[[policy.reviews]]\nkinds = ["claim"]\nscope = "text"\nlabel = "two read it"\nmin_count = 2\n')
    old_reviews.add(paper, "claim/headline", reviewer="codex")
    _typed_at_a_program(paper, "claim/headline", "--scope", "text", "--verdict", "approved", "--set", "reviewer=codex", "--set", "reviewer_type=ai")
    (lacking,) = _result(_run(paper, "audit", "--json"))["violations"]
    assert "found 1" in lacking["message"]
    _typed_at_a_program(paper, "claim/headline", "--scope", "text", "--verdict", "approved", "--set", "reviewer=maya", "--set", "reviewer_type=ai")
    assert _result(_run(paper, "audit", "--json"))["violations"] == []


def test_a_program_that_takes_back_what_0_9_1_wrote_for_it_is_told_how(paper):
    """Its rejection does not say that it was a program's, and its approval of today changed nothing: the list printed the same line for ever."""
    shutil.rmtree(paper / "reviews")
    old_reviews.add(paper, "table/fit", "definition", reviewer="codex", verdict="rejected")
    assert "codex rejected it" in _run(paper, "review", "ls").output
    _typed_at_a_program(paper, "table/fit", "--scope", "method", "--verdict", "approved", "--set", "reviewer=codex", "--set", "reviewer_type=ai")
    said = " ".join(_run(paper, "review", "ls").output.split())
    assert 'If it was, write reviewer_type = "ai" in it, in reviews/fit.toml' in said
    _replace(paper / "reviews" / "fit.toml", 'verdict = "rejected"', 'verdict = "rejected"\nreviewer_type = "ai"')
    assert "table/fit" not in _run(paper, "review", "ls").output and "rejected" not in _run(paper, "audit", "table/fit").output


def _badges(site: Path) -> dict[str, str]:
    pages = json.loads((site / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]
    return {ref: page["review"]["state"] for ref in ASSETS for page in pages if _same(page.get("id", ""), ref) and "review" in page}


@pytest.mark.parametrize("whose", ["the project's", "the catalog's"])
def test_no_badge_is_green_where_the_audit_says_a_rule_is_not_met(paper, tmp_path, monkeypatch, whose):
    """A catalog's own page of a claim was green of a snapshot that 0.9.1 made, whose index names no rule that is not met; and every page was of a rule in the catalog."""
    rule = '[[policy.reviews]]\nkinds = ["claim", "table"]\nlabel = "a person"\nscope = "method"\nmatch = { reviewer_type = "human" }\n'
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    catalog = Path.home() / ".chartbook" / "catalog.toml"
    _write(catalog, f'[project]\nname = "C"\n[stores]\nmine = {json.dumps(str(tmp_path / "store"))}\n' + (rule if whose == "the catalog's" else ""))
    if whose == "the project's":
        _write(paper / "chartbook.toml", MANIFEST + "\n" + rule)
    _git(paper, "add", "-A")
    _git(paper, "commit", "--quiet", "--allow-empty", "-m", "A rule")
    crosses = {(one["id"].rpartition(":")[2]) for one in _result(_run(paper, "audit", "--json"))["violations"]}
    assert crosses == {"claim/headline", "table/fit"}  # approved, and by no person

    assert _run(paper, "docs", "build", "-f", str(tmp_path / "site")).exit_code == 0
    with monkeypatch.context() as as_0_9_1:
        as_0_9_1.setattr(audit, "note_the_rules_not_met", lambda *args, **kwargs: None)
        ran = _run(paper, "snapshot", "--as-is")
        assert ran.exit_code == 0, ran.output
    ran = CliRunner().invoke(main, ["catalog", "build", "-f"])
    assert ran.exit_code == 0, ran.output
    for site in (tmp_path / "site", catalog.parent / "docs"):
        found = _badges(site)
        assert {ref for ref, state in found.items() if state == "to_review"} == crosses, (site, found)
        assert found["dataframe/rates"] == "reviewed"


def test_a_site_says_that_it_could_not_read_the_rules_of_the_catalog(paper):
    """The audit stopped at the broken file, and the site was green with no word of it."""
    _write(Path.home() / ".chartbook" / "catalog.toml", "[project\n")
    with pytest.warns(UserWarning, match="do not follow the rules of this computer's catalog"):
        index.build_site_index(load_manifest(paper))


def test_a_rejection_of_what_a_pin_does_not_say_is_still_said(paper, tmp_path, monkeypatch):
    """With the store away and a lockfile of 0.9.1, which has no hash of a method, `review ls` said that nothing was reviewed."""
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    assert _run(paper, "snapshot", "--as-is").exit_code == 0
    reader = tmp_path / "reader"
    _write(reader / "chartbook.toml", tomli_w.dumps({
        "project": {"id": "acme/reader", "name": "R"}, "dependencies": {PIPELINE: {}},
        "claims": {"k": {"name": "K", "body": "Words.", "depends_on": [f"{PIPELINE}:table/fit"]}},
    }))
    _git(reader, "init", "--quiet", "-b", "main")
    assert _run(reader, "lock", "inputs").exit_code == 0
    _typed_at_a_program(reader, f"{PIPELINE}:table/fit", "--scope", "method", "--verdict", "rejected", "--set", "reviewer=maya")
    assert "maya" in _run(reader, "review", "ls").output
    pins = (reader / "chartbook.lock").read_text(encoding="utf-8")
    _write(reader / "chartbook.lock", "".join(line for line in pins.splitlines(keepends=True) if "method_hash" not in line))
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "nothing"))
    for command in ("review", "ls"), ("audit",):
        said = _run(reader, *command).output
        assert "maya" in said and "rejected" in said and "nothing is reviewed" not in said, said
