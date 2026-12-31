"""Whether a review still holds is said in many places, and they have to say the same.

`chartbook audit` in text and in JSON, `chartbook review ls`, a `[[policy.reviews]]` rule under
`chartbook run --check` and `chartbook audit`, `index.json`, the page of the
site with the badge beside its title, and the fact-check workbook. One asset of every kind is reviewed,
changed one way at a time, and changed back: each place says the review of
its numbers lapsed, or its definition's, or neither, and all of them agree.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import openpyxl
import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import audit, hashing, index, missing
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.refs import KIND_TABLES
from tests.fixtures import as_printed, use_site

PIPELINE = "acme/paper"
#: One asset of every kind. The claim rests on the first five; nothing rests on the rest
ASSETS = ["claim/headline", "table/fit", "dataframe/rates", "chart/curve", "model/ar1", "note/method", "notebook/work", "file/filing"]
IN_THE_CONE = ASSETS[:5]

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
kinds = ["claim", "table", "dataframe", "chart", "model", "note", "notebook", "file"]
scope = "value"
label = "numbers"

[[policy.reviews]]
kinds = ["claim", "table", "dataframe", "chart", "model", "note", "notebook", "file"]
scope = "definition"
label = "definition"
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
    """A pipeline with one asset of every kind, each with a review of its numbers and one of its definition."""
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
        for scope in ("value", "definition"):
            ran = _run(folder, "review", "add", ref, "--scope", scope, "--set", "reviewer=maya", "--set", "verdict=approved")
            assert ran.exit_code == 0, ran.output
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "reviewed")
    return folder


@pytest.fixture
def paper(reviewed, tmp_path) -> Path:
    use_site(writer="react")  # the site whose pages show reviews
    return Path(shutil.copytree(reviewed, tmp_path / "paper"))


def _state(current, stale) -> str:
    return "current" if current else "out of date" if stale else "none"


def _of_words(said: str) -> tuple[str, str]:
    """What a line of the audit, or a cell of the workbook, says of an asset's reviews: its numbers' (or its file's), its definition's."""
    said = said.replace("file reviewed by", "numbers reviewed by").replace("the review of its file", "the review of its numbers")
    return (
        _state("numbers reviewed by" in said, "the review of its numbers is out of date" in said),
        _state("definition reviewed by" in said, "the review of its definition is out of date" in said),
    )


def _of_lists(found: dict) -> tuple[str, str]:
    return _state(found["current_value"], found["stale_value"]), _state(found["current_definition"], found["stale_definition"])


def _of_records(revs: list) -> tuple[str, str]:
    value, definition = ([r for r in revs if r["scope"] == scope] for scope in ("value", "definition"))
    return _state(any(r["current"] for r in value), value), _state(any(r["current"] for r in definition), definition)


def _same(asset_id: str, ref: str) -> bool:
    """Whether an ID that some place printed names *ref*: a dataframe's is written with its kind and without."""
    kind, name = ref.split("/")
    return asset_id in (f"{PIPELINE}:{ref}", *([f"{PIPELINE}:{name}"] if kind == "dataframe" else []))


def _line_of(text: str, ref: str) -> str:
    """The line of an audit that is about *ref*: its own, or the one under a claim that rests on it."""
    return next((line for line in text.splitlines() if line.split()[1:2] in ([ref], [f"{ref}:"])), "")


def places(folder: Path, tmp_path: Path) -> dict[str, dict[str, tuple[str, str]]]:
    """Each place that says how reviews stand, with what it says of each asset: ``(its numbers, its definition)``."""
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
                assert said["audit --json"][ref] == ("current", "current"), f"{ref}: a lapsed review the audit's text does not say"
        else:
            # What no claim rests on is listed only when a review of it lapsed
            assert said["audit ASSET --json"][ref] == ("current", "current"), f"{ref}: a lapsed review the whole audit does not say"

    # `chartbook review ls`, which lists every asset
    listed = _result(_run(folder, "review", "ls", "--json"))["assets"]
    lines = _run(folder, "review", "ls").output
    said["review ls --json"] = {ref: (one["value_review"], one["definition_review"]) for ref in ASSETS for one in listed if _same(one["id"], ref)}
    said["review ls"] = {ref: _of_words(_row(lines, ref)) for ref in ASSETS}
    assert len(said["review ls --json"]) == len(ASSETS)

    # A policy that asks for both reviews of every kind, under the two commands that hold a pipeline to one
    policy = str(folder / "policy.toml")
    found = {
        "run --check": [(one["field"], one["section"]) for one in _result(_run(folder, "run", "--check", "--policy", policy, "--json"))["problems"]],
        "audit, of a policy": [(one["id"], one["rule"]) for one in _result(_run(folder, "audit", "--policy", policy, "--json"))["violations"]],
    }
    for place, problems in found.items():
        said[place] = {
            ref: (
                "out of date" if any(_same(aid, ref) and rule == "numbers" for aid, rule in problems) else "current",
                "out of date" if any(_same(aid, ref) and rule == "definition" for aid, rule in problems) else "current",
            )
            for ref in ASSETS
        }

    # index.json, and the site's page of each asset
    site = tmp_path / f"site{len(list(tmp_path.glob('site*')))}"
    ran = _run(folder, "docs", "build", "-f", str(site))
    assert ran.exit_code == 0, ran.output
    records = json.loads((site / "index.json").read_text(encoding="utf-8"))["records"]
    pages = json.loads((site / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]
    said["index.json"] = {ref: _of_records([r for r in records if r["kind"] == "Review" and _same(r["asset"], ref)]) for ref in ASSETS}
    said["its page"] = {ref: _of_records([r for page in pages if _same(page.get("id", ""), ref) for r in page.get("reviews") or []]) for ref in ASSETS}
    # The badge beside its title and on its row of a list: the page's data says how its reviews stand, and the badge
    # says only that. Its one word is the mark `chartbook review ls` begins the asset's line with
    badges = {ref: page["review"] for ref in ASSETS for page in pages if _same(page.get("id", ""), ref)}
    said["its page's badge"] = {ref: (badge["value"], badge["definition"]) for ref, badge in badges.items()}
    assert len(badges) == len(ASSETS), "a page with no word of its reviews"
    marks = {ref: _row(lines, ref).split()[0] for ref in ASSETS}
    assert {ref: audit.STANDINGS[badge["state"]] for ref, badge in badges.items()} == marks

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
        f"{place} says the reviews of {ref} are {got} (its numbers, its definition), not {expected[ref]}"
        for place, of in said.items() for ref, got in of.items() if got != expected[ref]
    ]
    assert not wrong, "\n".join(wrong)


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    _write(path, text.replace(old, new))


NEITHER, NUMBERS, BOTH = ("current", "current"), ("out of date", "current"), ("out of date", "out of date")


def _refreshed(folder: Path) -> None:
    """The data moves, and the number is typed again where the text and the paper cite it: no word changes."""
    _replace(folder / "claims/headline.toml", "14.0", "14.5")
    _replace(folder / "chartbook.toml", "[14.0 bps](#spread)", "[14.5 bps](#spread)")
    _replace(folder / "paper/main.tex", "\\cbcheck{14.0}", "\\cbcheck{14.5}")


def _recorded_by_0_8(folder: Path) -> None:
    """The claim's reviews as ChartBook 0.8 wrote them: of the hash of its definition with its number as typed."""
    entry = load_manifest(folder)["claims"]["headline"]
    now, typed = hashing.hash_asset_spec("claim", entry, folder), hashing.definition_hashes("claim", entry, folder)[1]
    assert typed and typed != now
    _replace(folder / "reviews/headline.toml", now, typed)


def _recorded_by_0_8_of_other_words(folder: Path) -> None:
    _recorded_by_0_8(folder)
    _replace(folder / "chartbook.toml", "The spread is", "The spread was")


def _recorded_with_no_scores(folder: Path) -> None:
    """The model's reviews as ChartBook 0.8 wrote them: of its file, with no record of the scores it had."""
    path = folder / "reviews/ar1.toml"
    kept = [line for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith(("scores_hash =", "scores ="))]
    assert len(kept) == len(path.read_text(encoding="utf-8").splitlines()) - 2
    _write(path, "\n".join(kept) + "\n")


#: Each way an asset can change: ``(the asset, what changes, how, what lapses)``
CHANGES = [
    ("claim/headline", "a value", lambda f: _replace(f / "claims/headline.toml", "14.0", "14.04"), NUMBERS),
    ("claim/headline", "a value's unit", lambda f: _replace(f / "claims/headline.toml", '"bps"', '"bps/yr"'), NUMBERS),
    ("claim/headline", "the words of its text", lambda f: _replace(f / "chartbook.toml", "The spread is", "The spread was"), BOTH),
    # A review of a definition is of its words and its method: it stands when a checked number is typed again
    ("claim/headline", "its data, and the number typed again", _refreshed, NUMBERS),
    ("claim/headline", "the same number, rounded otherwise", lambda f: _replace(f / "chartbook.toml", "[14.0 bps]", "[14 bps]"), NUMBERS),
    # Its reviews, not the claim: 0.8 hashed the checked number too, and the claim is the one they approved
    ("claim/headline", "its reviews are those 0.8 recorded", _recorded_by_0_8, NEITHER),
    ("claim/headline", "its reviews are those 0.8 recorded, and the words of its text changed", _recorded_by_0_8_of_other_words, BOTH),
    ("claim/headline", "what it is made from", lambda f: _replace(f / "chartbook.toml", '"chart/curve", "table/fit"]', '"table/fit"]'), BOTH),
    ("table/fit", "a cell", lambda f: _replace(f / "tables/fit.csv", "23.8", "23.9"), NUMBERS),
    ("table/fit", "a column's unit", lambda f: _replace(f / "chartbook.toml", 'rmse = "bps"', 'rmse = "pct"'), BOTH),
    ("dataframe/rates", "a row", lambda f: _rates(f / "_data/rates.parquet", 14.5), NUMBERS),
    ("dataframe/rates", "its write-up", lambda f: _replace(f / "chartbook.toml", "Monthly rates.", "Weekly rates."), BOTH),
    ("chart/curve", "the picture, on the same data", lambda f: _write(f / "_output/curve.html", "<div>curve v2</div>\n"), NUMBERS),
    ("chart/curve", "its write-up", lambda f: _replace(f / "chartbook.toml", "The curve.", "A curve."), BOTH),
    ("model/ar1", "its file", lambda f: (f / "_output/ar1.bin").write_bytes(b"weights v2"), NUMBERS),
    # A model's scores are numbers a review of it approved, in a file of their own: its file is the one reviewed
    ("model/ar1", "its scores, the file being the same", lambda f: _write(f / "_output/ar1.json", '{"rmse": 24.1, "n": 120}\n'), NUMBERS),
    # Its reviews, not the model: one recorded before 0.9.0 kept a model's scores says nothing of them
    ("model/ar1", "its reviews are those 0.8 recorded, of no scores", _recorded_with_no_scores, NUMBERS),
    ("note/method", "its text", lambda f: _replace(f / "notes/method.md", "By hand.", "By machine."), BOTH),  # a note's text is what it is
    ("notebook/work", "its file", lambda f: _replace(f / "_output/work.ipynb", '"nbformat_minor": 5', '"nbformat_minor": 4'), NUMBERS),
    ("file/filing", "its file", lambda f: _write(f / "_data/filing.txt", "another line\n"), NUMBERS),
]


def test_every_place_says_a_fresh_review_is_current(paper, tmp_path):
    _agree(places(paper, tmp_path), {ref: ("current", "current") for ref in ASSETS})


@pytest.mark.parametrize(("ref", "what", "change", "lapsed"), CHANGES, ids=[f"{ref}: {what}" for ref, what, _, _ in CHANGES])
def test_every_place_says_the_same_of_a_review_after_a_change_and_after_it_is_undone(paper, tmp_path, ref, what, change, lapsed):
    before = {path: path.read_bytes() for path in paper.rglob("*") if path.is_file() and ".git" not in path.parts}
    change(paper)
    _agree(places(paper, tmp_path), {one: lapsed if one == ref else ("current", "current") for one in ASSETS})
    # Back to exactly what was reviewed: the review holds again, everywhere
    for path, held in before.items():
        if path.read_bytes() != held:
            path.write_bytes(held)
    _agree(places(paper, tmp_path), {one: ("current", "current") for one in ASSETS})


def test_scores_written_another_way_leave_every_place_as_it_was(paper, tmp_path):
    _write(paper / "_output/ar1.json", '{\n  "n": 120.0,\n  "rmse": 2.38e1\n}\n')
    _agree(places(paper, tmp_path), {ref: ("current", "current") for ref in ASSETS})


def _reasons(folder: Path, tmp_path: Path) -> dict[str, str]:
    """What each place says of the review of the model's numbers, where it says why that is out of date."""
    policy = str(folder / "policy.toml")
    site = tmp_path / "why"
    assert _run(folder, "docs", "build", "-f", str(site)).exit_code == 0
    records = json.loads((site / "index.json").read_text(encoding="utf-8"))["records"]
    pages = json.loads((site / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]
    book = tmp_path / "why.xlsx"
    _run(folder, "claims", "check-tex", "--appendix", str(book))
    rows = list(openpyxl.load_workbook(book)["Assets & Lineage"].iter_rows(values_only=True))
    (problem,) = [one for one in _result(_run(folder, "run", "--check", "--policy", policy, "--json"))["problems"] if _same(one["field"], "model/ar1")]
    (finding,) = [one for one in _result(_run(folder, "audit", "--policy", policy, "--json"))["violations"] if _same(one["id"], "model/ar1")]
    return {
        "audit": _run(folder, "audit").output,
        "audit ASSET": _run(folder, "audit", "model/ar1").output,
        "audit ASSET --json": _result(_run(folder, "audit", "model/ar1", "--json"))["assets"][0]["own_reviews"]["stale_value"][0]["why"],
        "review ls": _run(folder, "review", "ls").output,
        "review ls --json": next(one for one in _result(_run(folder, "review", "ls", "--json"))["assets"] if _same(one["id"], "model/ar1"))["stale_value"][0]["why"],
        "run --check": problem["message"],
        "audit, of a policy": finding["message"],
        "index.json": next(r["why"] for r in records if r["kind"] == "Review" and _same(r["asset"], "model/ar1") and r["scope"] == "value"),
        "its page": next(r["why"] for page in pages if _same(page.get("id", ""), "model/ar1") for r in page["reviews"] if r["scope"] == "value"),
        "the workbook": next(dict(zip(rows[0], row))["Reviews"] for row in rows[1:] if _same(row[0], "model/ar1")),
    }


def test_every_place_says_which_scores_of_a_model_changed(paper, tmp_path):
    """The model's file was the one reviewed, so `they changed since` named nothing a reader could find: each place says the score."""
    _write(paper / "_output/ar1.json", '{"rmse": 24.1, "n": 120}\n')
    why = "its scores changed since: rmse was 23.8 and is 24.1"
    said = _reasons(paper, tmp_path)
    assert not [place for place, text in said.items() if why not in text], said
    assert not [place for place, text in said.items() if "chartbook review add" in text], said  # these are other numbers: nothing to record again


def test_every_place_says_that_a_review_has_no_record_of_the_scores(paper, tmp_path):
    """A review of 0.8 went on counting for a model whatever its scores were. It is out of date, and who can record it again reads the line that does."""
    _recorded_with_no_scores(paper)
    why = "it was recorded before ChartBook 0.9.0, which keeps a model's scores with a review of it, and it has none"
    again = as_printed("if its scores are the ones reviewed, record it again, `chartbook review add model/ar1 --verdict approved --set reviewer=maya`.")
    said = _reasons(paper, tmp_path)
    # What a person reads says it once, below the lines of the assets, and the line to type on a line of its own
    read = ("audit", "audit ASSET", "review ls")
    below = (
        "\n1 review was recorded before 0.9.0, which keeps a model's scores with a review of it, and it has none.\n"
        "The model's file has not changed. If its scores are the ones reviewed, to record it again:\n"
        + as_printed("  chartbook review add model/ar1 --verdict approved --set reviewer=maya --project-dir ")
    )
    assert not [place for place in read if said[place].count(below) != 1 or "`" in said[place]], said
    assert not [place for place, text in said.items() if why not in text and place not in (*read, "the workbook")], said
    # The answers a program reads have the sentence whole, with the line in it; a reader of the site or of the workbook is not told to type
    typed = {place for place, text in said.items() if again in text}
    assert typed == {"audit ASSET --json", "review ls --json", "run --check", "audit, of a policy", "index.json"}, said
    assert said["the workbook"] == "definition reviewed by maya (approved); the review of its numbers is out of date"
    # Typed, it records the review again, and every place says it holds
    ran = _run(paper, "review", "add", "model/ar1", "--verdict", "approved", "--set", "reviewer=maya")
    assert ran.exit_code == 0, ran.output
    _agree(places(paper, tmp_path), {ref: ("current", "current") for ref in ASSETS})


def test_the_workbook_names_each_reviewer_once_with_their_last_verdict(paper, tmp_path):
    """It said `val: maya, bob, bob` of numbers bob had approved and then rejected: a rejection read as a second approval."""
    for who, verdict in (("bob", "approved"), ("bob", "rejected"), ("Maya", "approved")):
        assert _run(paper, "review", "add", "claim/headline", "--set", f"reviewer={who}", "--set", f"verdict={verdict}").exit_code == 0
    line = _line_of(_run(paper, "audit").output, "claim/headline")
    assert "bob (rejected)" in line and "bob (approved)" not in line
    book = tmp_path / "fact-check.xlsx"
    _run(paper, "claims", "check-tex", "--appendix", str(book))
    for sheet, key in (("Assets & Lineage", "Asset ID"), ("Document Citations", "Asset Reference")):
        rows = list(openpyxl.load_workbook(book)[sheet].iter_rows(values_only=True))
        said = next(dict(zip(rows[0], row))["Reviews"] for row in rows[1:] if str(dict(zip(rows[0], row))[key]).startswith(f"{PIPELINE}:claim/headline"))
        assert said and said in line, sheet


def test_the_workbook_says_a_review_that_is_out_of_date(paper, tmp_path):
    """A review that had lapsed was left out, so the cell read as if there had been none."""
    _replace(paper / "tables/fit.csv", "23.8", "23.9")
    _replace(paper / "paper/main.tex", "23.8", "23.9")
    book = tmp_path / "fact-check.xlsx"
    _run(paper, "claims", "check-tex", "--appendix", str(book))
    rows = list(openpyxl.load_workbook(book)["Assets & Lineage"].iter_rows(values_only=True))
    (said,) = [dict(zip(rows[0], row))["Reviews"] for row in rows[1:] if row[0] == f"{PIPELINE}:table/fit"]
    assert said == "definition reviewed by maya (approved); the review of its numbers is out of date: they changed since: ar1/rmse was 23.8 bps and is 23.9 bps"


CONFLICT = '<<<<<<< HEAD\n[[review]]\nasset = "claim/headline"\n=======\n>>>>>>> theirs\n'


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
    assert _run(paper, "run", "--check").exit_code == 1  # as it did


def test_an_audit_says_a_review_of_an_asset_that_is_not_declared(paper):
    """A note renamed after its review: `chartbook run --check` said the review counts for nothing, the audit said nothing."""
    _replace(paper / "chartbook.toml", "[notes.method]", "[notes.methods]")
    said = f"asset 'note/method' is not an asset {PIPELINE} declares, so this review counts for nothing."
    ran = _run(paper, "audit")
    assert ran.exit_code == 1 and ran.output.count(f"reviews/method.toml: {said}") == 2, ran.output  # of its numbers, of its definition
    assert said in _run(paper, "run", "--check").output
    # The audit of one claim is of that claim and what it rests on
    assert _run(paper, "audit", "claim/headline").exit_code == 0


def test_an_audit_of_all_says_a_lapsed_review_of_what_no_claim_rests_on(paper):
    """A file's sign-off lapsed and `chartbook audit` printed OK and no word of it: it lists claims and tables."""
    _write(paper / "_data/filing.txt", "another line\n")
    ran = _run(paper, "audit")
    assert "1 other asset has a review that is out of date:" in ran.output, ran.output
    assert "  ! file/filing   definition reviewed by maya (approved); the review of its file is out of date: it changed since" in ran.output
    (lapsed,) = _result(_run(paper, "audit", "--json"))["reviews_out_of_date"]
    assert lapsed["id"] == f"{PIPELINE}:file/filing" and len(lapsed["stale_value"]) == 1
    # A sign-off that lapsed is reported, and fails nothing without a policy that asks for it
    assert ran.exit_code == 0


def test_the_audit_and_the_index_read_the_same_reviews(paper):
    built = index.build_index(load_manifest(paper))
    in_index = {r["id"] for r in built["records"] if r["kind"] == "Review"}
    report = audit.audit_assets(paper)
    in_audit = {
        r["id"] for c in report.claims for of in (c.own_reviews, *c.cone_assets) if of
        for r in (*of.current_value, *of.current_definition, *of.stale_value, *of.stale_definition)
    }
    assert in_audit <= in_index and len(in_index) == 2 * len(ASSETS)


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
    assert _row(ran.output, "table/fit") == "  ✓ table/fit        numbers match; numbers reviewed by maya (approved); definition reviewed by maya (approved)"
    # A reviewed number changes
    _replace(paper / "tables/fit.csv", "23.8", "23.9")
    _replace(paper / "paper/main.tex", "23.8", "23.9")
    ran = _run(paper, "audit")
    assert f"Audit of {PIPELINE}: OK, 1 review out of date (1 claim, 1 table, " in ran.output, ran.output
    assert _row(ran.output, "table/fit") == (
        "  ! table/fit        numbers match; definition reviewed by maya (approved); the review of its numbers is out of date: they changed since: ar1/rmse was 23.8 bps and is 23.9 bps"
    )
    assert ran.exit_code == 0  # whether a review out of date fails is for a policy to say
    assert _run(paper, "audit", "--policy", str(paper / "policy.toml")).exit_code == 1
    # Nobody reviewed it
    (paper / "reviews" / "fit.toml").unlink()
    ran = _run(paper, "audit")
    assert _row(ran.output, "table/fit") == "  · table/fit        numbers match; not reviewed"
    assert f"Audit of {PIPELINE}: OK (1 claim, " in ran.output and ran.exit_code == 0
    # Its one reviewer rejected it
    assert _run(paper, "review", "add", "table/fit", "--verdict", "rejected", "--set", "reviewer=bob").exit_code == 0
    assert _row(_run(paper, "audit").output, "table/fit") == "  ! table/fit        numbers match; numbers reviewed by bob (rejected)"
    # A check that fails
    _replace(paper / "paper/main.tex", "23.9", "99.9")
    ran = _run(paper, "audit")
    assert ran.exit_code == 1 and _row(ran.output, "table/fit").startswith("  ✗ table/fit ") and ": FAILED (" in ran.output


def test_a_review_counted_out_of_date_is_counted_once(paper):
    """The headline's count is of reviews: the dataframe's, under the claim that rests on it and nowhere else."""
    _rates(paper / "_data" / "rates.parquet", last=15.0)
    ran = _run(paper, "audit")
    assert f"Audit of {PIPELINE}: OK, 1 review out of date (" in ran.output, ran.output
    # Each line that rests on it names it, and how its reviews stand is said once, below them
    assert ran.output.count("      ! upstream, with a review out of date: dataframe/rates\n") == 2
    below = "1 other asset has a review that is out of date:\n  ! dataframe/rates   definition reviewed by maya (approved); the review of its numbers is out of date: its data changed since: it had 2 rows through 2024-02-29, as it has now\n"
    assert ran.output.endswith(below) and ran.output.count("changed since") == 1


#: A line of an audit with the names taken out: its mark, and its words
_NAMES = [(r"by [\w-]+ \(\w+\)(, [\w-]+ \(\w+\))*", "by WHO"), (r"^  (\S) \S+ +", r"\1 "), (r"^Audit of \S+: ", ""), (r" \(\d.*\)$", ""), (r"\d+ reviews?", "N reviews"), (r"changed since: .*", "changed since: WHAT")]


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
        lambda: _run(paper, "review", "add", "claim/headline", "--scope", "definition", "--verdict", "approved", "--set", "reviewer=maya"),
        lambda: _run(paper, "review", "add", "claim/headline", "--scope", "definition", "--verdict", "approved", "--set", "reviewer=ana"),
        lambda: _replace(paper / "paper/main.tex", "14.0", "99.9"),  # a wrong number in the paper: FAILED, and the claim's line says how many
        lambda: _replace(paper / "paper/main.tex", "99.9", "14.0") or _run(paper, "review", "add", "claim/headline", "--verdict", "approved", "--set", "reviewer=lee"),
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
    """`chartbook review add claim/x --scope definition` wrote a review by nobody that found nothing, and the audit said `definition reviewed by reviewer`."""
    import shlex

    (paper / "reviews" / "headline.toml").unlink()
    monkeypatch.chdir(paper)
    ran = CliRunner().invoke(main, ["review", "add", "claim/headline", "--scope", "definition", "--set", "note=two words"])
    assert ran.exit_code == 1 and "this one has no verdict" in ran.output, ran.output
    assert not _reviews_of(paper, "headline"), "nothing is written"
    (line,) = [one.strip() for one in ran.output.splitlines() if one.startswith("  chartbook ")]
    assert line.endswith("--verdict approved") and "--scope definition" in line
    again = CliRunner().invoke(main, shlex.split(line)[1:])
    assert again.exit_code == 0, again.output
    (review,) = _reviews_of(paper, "headline")
    assert (review["reviewer"], review["verdict"], review["note"], review["scope"]) == (named_by_git, "approved", "two words", "definition")
    # A command that a script runs is not said to be a person's: only one typed at a terminal is
    assert "reviewer_type" not in review
    assert "definition reviewed by Ann Example (approved)" in _run(paper, "audit").output


def test_a_review_typed_at_a_terminal_in_gits_name_is_a_persons(paper, named_by_git, monkeypatch):
    from chartbook import cli

    monkeypatch.setattr(cli, "_can_ask", lambda: True)
    assert _run(paper, "review", "add", "table/fit", "--verdict", "approved").exit_code == 0
    assert _run(paper, "review", "add", "chart/curve", "--verdict", "approved", "--set", "reviewer=desk").exit_code == 0
    mine, named = _reviews_of(paper, "fit")[-1], _reviews_of(paper, "curve")[-1]
    assert (mine["reviewer"], mine["reviewer_type"]) == (named_by_git, "human")
    assert named["reviewer"] == "desk" and "reviewer_type" not in named, "a reviewer who is named says what they are"


def test_a_review_by_nobody_is_refused_where_git_has_no_name(paper):
    ran = _run(paper, "review", "add", "table/fit", "--verdict", "rejected")
    assert ran.exit_code == 1 and "git has no name for you" in ran.output, ran.output
    (line,) = [one.strip() for one in ran.output.splitlines() if one.startswith("  chartbook ")]
    assert line.startswith("chartbook review add table/fit ") and f"--verdict rejected --set {missing._quoted('reviewer=NAME')}" in line  # each word as this system's shell takes it
    assert len(_reviews_of(paper, "fit")) == 2, "nothing is written"


def test_two_verdicts_on_one_line_are_refused(paper):
    ran = _run(paper, "review", "add", "table/fit", "--verdict", "approved", "--set", "verdict=rejected", "--set", "reviewer=bob")
    assert ran.exit_code == 2 and "say two things" in ran.output, ran.output
    assert _run(paper, "review", "add", "table/fit", "--verdict", "approved", "--set", "verdict=approved", "--set", "reviewer=bob").exit_code == 0


ONE_RULE = '[[policy.reviews]]\nkinds = ["table"]\nscope = "value"\nlabel = "numbers"\n'


def _by_hand(paper: Path, *fields: str) -> None:
    """The table's one review of its numbers, as a file written by hand holds it: with *fields* and nothing else of the reviewer's."""
    path = paper / "reviews" / "fit.toml"
    (review,) = [one for one in _reviews_of(paper, "fit") if one["scope"] == "value"]
    kept = "".join(f'{key} = "{review[key]}"\n' for key in ("asset", "target_hash", "scope", "spec_hash"))
    _write(path, "[[review]]\n" + kept + "".join(f"{one}\n" for one in fields))


@pytest.mark.parametrize(
    ("fields", "said", "not_counted"),
    [
        ((), "numbers reviewed by someone unnamed (no verdict)", "someone unnamed (no verdict)"),
        (('reviewer = "bob"',), "numbers reviewed by bob (no verdict)", "bob (no verdict)"),
        (('reviewer = "bob"', 'verdict = "rejected"'), "numbers reviewed by bob (rejected)", "bob (rejected)"),
        (('reviewer = "bob"', 'verdict = "needs work"'), "numbers reviewed by bob (needs work)", "bob (needs work)"),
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
    assert held.exit_code == 1 and f"found 0. Not counted: {not_counted}. A rule counts approvals" in held.output, held.output
    checked = _run(paper, "run", "--check", "--policy", str(paper / "one-rule.toml"))
    assert checked.exit_code == 1 and f"Not counted: {not_counted}." in checked.output, checked.output
    # The workbook says what the audit says
    book = tmp_path / "fact-check.xlsx"
    _run(paper, "claims", "check-tex", "--appendix", str(book))
    rows = list(openpyxl.load_workbook(book)["Assets & Lineage"].iter_rows(values_only=True))
    (cell,) = [dict(zip(rows[0], row))["Reviews"] for row in rows[1:] if row[0] == f"{PIPELINE}:table/fit"]
    assert cell == said
    # In JSON the review is listed with what it says, and nothing that it does not
    (review,) = _result(_run(paper, "audit", "table/fit", "--json"))["assets"][0]["own_reviews"]["current_value"]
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
        return _row(_run(paper, "review", "ls").output, ref).split()[0], _page(paper, tmp_path, ref)["review"]["state"]

    assert both("table/fit") == ("✓", "reviewed")
    # A reviewed number changes: the review of the definition still holds, and the table is not "reviewed"
    _replace(paper / "tables/fit.csv", "23.8", "23.9")
    assert both("table/fit") == ("!", "out_of_date")
    page = _page(paper, tmp_path, "table/fit")
    assert (page["review"]["value"], page["review"]["definition"]) == ("out of date", "current")
    assert (page["review"]["in_force"], page["review"]["current"]) == (2, 1)
    # Nobody reviewed it
    (paper / "reviews" / "fit.toml").unlink()
    assert both("table/fit") == ("·", "none")
    # Its one reviewer rejected it
    assert _run(paper, "review", "add", "table/fit", "--verdict", "rejected", "--set", "reviewer=bob").exit_code == 0
    assert both("table/fit") == ("!", "not_approved")
    # And approves it after all: their later word takes the place of the earlier
    assert _run(paper, "review", "add", "table/fit", "--verdict", "approved", "--set", "reviewer=bob", "--set", "reviewed_at=2099-01-01T00:00:00Z").exit_code == 0
    assert both("table/fit") == ("✓", "reviewed")


def test_a_page_counts_the_reviews_in_force_and_lists_the_earlier_ones_apart(paper, tmp_path):
    """A claim's page said "2 of 4 current" of two reviewers' reviews and the two earlier ones of theirs that these replaced."""
    _replace(paper / "tables/fit.csv", "23.8", "23.9")
    assert _run(paper, "review", "add", "table/fit", "--verdict", "approved", "--set", "reviewer=maya", "--set", "reviewed_at=2099-01-01T00:00:00Z").exit_code == 0
    page = _page(paper, tmp_path, "table/fit")
    # The definition did not change, so its review is the one there was: a review said twice is recorded once
    assert sorted((r["scope"], r["current"], r["in_force"]) for r in page["reviews"]) == [
        ("definition", True, True), ("value", False, False), ("value", True, True),
    ]
    assert (page["review"]["state"], page["review"]["in_force"], page["review"]["current"]) == ("reviewed", 2, 2)
    # Another reviewer's review of the numbers as they were is nobody's earlier review: it is in force, and out of date
    _by_hand_too = (paper / "reviews" / "fit.toml").read_text(encoding="utf-8")
    first = _by_hand_too.split("[[review]]")[1]
    _write(paper / "reviews" / "fit.toml", _by_hand_too + "\n[[review]]" + first.replace('"maya"', '"wei"'))
    page = _page(paper, tmp_path, "table/fit")
    assert sorted((r["fields"]["reviewer"], r["scope"], r["current"]) for r in page["reviews"] if r["in_force"]) == [
        ("maya", "definition", True), ("maya", "value", True), ("wei", "value", False),
    ]
    assert (page["review"]["state"], page["review"]["in_force"], page["review"]["current"]) == ("reviewed", 3, 2)
    assert "numbers reviewed by maya (approved)" in _row(_run(paper, "review", "ls").output, "table/fit")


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


def test_review_ls_says_first_what_needs_a_review(paper):
    """Nothing answered "what here still needs a review, or has one out of date?": the audit lists claims and tables, and what they rest on."""
    ran = _run(paper, "review", "ls")
    assert ran.exit_code == 0 and ran.output.splitlines()[0] == f"Reviews of {PIPELINE}: 8 assets", ran.output
    assert all(line.startswith("  ✓ ") for line in ran.output.splitlines()[1:])
    _replace(paper / "tables/fit.csv", "23.8", "23.9")
    (paper / "reviews" / "curve.toml").unlink()
    lines = _run(paper, "review", "ls").output.splitlines()
    assert lines[:3] == [
        f"Reviews of {PIPELINE}: 8 assets, 1 with a review out of date, 1 not reviewed",
        "  ! table/fit         definition reviewed by maya (approved); the review of its numbers is out of date: they changed since: ar1/rmse was 23.8 bps and is 23.9 bps",
        "  · chart/curve       not reviewed",
    ]
    assert len(lines) == 9 and all(line.startswith("  ✓ ") for line in lines[3:])  # the lines say it all: nothing is counted again below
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
    said = "✓ numbers reviewed by maya (approved); definition reviewed by maya (approved)"
    of_a_file = said.replace("numbers", "file")  # a chart has no numbers of its own
    assert [line.rsplit("   ", 1)[1] for line in tree] == [said, of_a_file, "above", said, said, "above"]
    # How a review upstream stands is in the tree
    (paper / "_output" / "ar1.bin").write_bytes(b"weights v2")
    assert "      └── model/ar1             ! definition reviewed by maya (approved); the review of its numbers is out of date" in _run(paper, "audit", "claim/headline").output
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
    assert f"  ✗ {PIPELINE}:table/fit: numbers: requires >= 1 current value review, found 0." in lines
    assert lines[1].startswith("  ✓ claim/headline "), "a line the policy has nothing against keeps its mark"
    checked = _run(paper, "run", "--check", "--policy", str(paper / "one-rule.toml")).output
    assert f"[numbers] {PIPELINE}:table/fit: requires >= 1 current value review, found 0." in checked and "numbers: requires" not in checked


@pytest.mark.parametrize(("scope", "typed"), [("value", ""), ("definition", " --scope definition")])
def test_a_finding_about_a_dependencys_asset_says_how_to_review_it_here(scope, typed):
    """A rule covers the claims a dependency pins, and nothing said that `chartbook review add acme/up:claim/n` reviews one here."""
    records = [{"kind": "Claim", "id": "acme/up:claim/n", "ref": {"kind": "claim", "name": "n"}}, {"kind": "Claim", "id": "acme/here:claim/x", "ref": {"kind": "claim", "name": "x"}}]
    policy = {"reviews": [{"kinds": ["claim"], "scope": scope, "min_count": 1, "match": {}}]}
    theirs, ours = audit.evaluate_review_policies(records, policy, root="acme/here", there=" --project-dir there")
    assert theirs.message.endswith(f" To review it here:\n  chartbook review add acme/up:claim/n{typed} --verdict approved --project-dir there")
    assert "chartbook review add" not in ours.message


# Small words --------------------------------------------------------------------------------------------


def test_review_add_says_that_the_hex_is_a_hash(paper):
    """`Added a review of the numbers of …, at 1c79a5a` read as a git commit: it is the hash of the numbers."""
    import re

    ran = _run(paper, "review", "add", "table/fit", "--verdict", "approved", "--set", "reviewer=bob")
    assert re.search(rf"Added a review of the numbers of {PIPELINE}:table/fit, whose hash is [0-9a-f]{{7}}: ", ran.output), ran.output


def test_run_check_counts_the_notes(paper):
    ran = _run(paper, "run", "--check")
    assert ran.exit_code == 0 and "1 notebook, 1 note, 1 model, " in ran.output, ran.output
