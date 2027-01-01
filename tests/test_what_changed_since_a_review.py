"""A review that is out of date says what changed since, and what was what, in the same words wherever it is read.

A reader of a site was told only that a review was out of date: of a model the page named the score that moved, and of
a claim, a table, a dataset or a definition nothing. One project's assets are reviewed, changed and snapshotted here;
``chartbook audit``, its own site and the catalog have to give one reason, the one written out in this file.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pytest

from chartbook import reviewed
from tests import old_reviews
from tests.fixtures import use_site
from tests.test_claims_lock import _git
from tests.three_pipelines import _text, cli, snapshot

BOOK = """[project]
id = "acme/rates"
name = "Rates"
[dataframes.daily]
name = "Yields, Daily"
path = "daily.csv"
date_col = "day"
[dataframes.monthly]
name = "Yields, Monthly"
path = "monthly.csv"
[claims.now]
name = "The yield now"
body = "The 10-year yield is [{ten}%](#ten_year), {words} the 2-year."
data = {{ ten_year = {{ value = {ten}, unit = "pct" }}, days = {days} }}
depends_on = [{inputs}]
[tables.fit]
name = "The fit"
path = "fit.csv"
key_cols = ["sample", "horizon"]
units = {{ rmse = "bps" }}
"""

#: Each review that lapsed, by its asset and scope, and why: a claim's two of now, and two of data, as 0.9.1 recorded them
WHY = {
    ("claim/now", "text"): "it said “4.31%, above” and says “4.26%, below”",
    ("claim/now", "method"): "its method changed since: it is made from dataframe/monthly too",
    ("table/fit", "value"): "its numbers changed since: full/3/rmse was 23.8 bps and is 23.9 bps",
    ("dataframe/daily", "value"): "its data changed since: it had 2 rows through 2026-01-05 and has 3 rows through 2026-01-06",
}


def _written(folder: Path, *, later: bool) -> None:
    days = ["2026-01-02", "2026-01-05"] + (["2026-01-06"] if later else [])
    _text(folder / "chartbook.toml", BOOK.format(
        ten=4.26 if later else 4.31, words="below" if later else "above", days=len(days),
        inputs='"dataframe/daily", "dataframe/monthly"' if later else '"dataframe/daily"',
    ))
    _text(folder / "daily.csv", "day,rate\n" + "".join(f"{day},{4 + n / 10}\n" for n, day in enumerate(days)))
    _text(folder / "monthly.csv", "month,rate\n1,4.2\n")
    _text(folder / "fit.csv", f"sample,horizon,rmse\nfull,1,5.1\nfull,3,{23.9 if later else 23.8}\n")


@pytest.fixture
def lapsed(tmp_path):
    """The project, reviewed at its first snapshot, and changed at its second."""
    folder = tmp_path / "rates"
    _written(folder, later=False)
    _text(folder / "README.md", "# Rates\n")
    _text(folder / ".gitignore", "docs/\n_docs*/\n")
    _git(folder, "init", "--quiet", "-b", "main")
    for asset, scope in WHY:
        if scope == "value":
            old_reviews.add(folder, asset)
            continue
        done = cli("review", "add", asset, "--scope", scope, "--verdict", "approved", "--set", "reviewer=ann", folder=folder)
        assert done.exit_code == 0, done.output
    snapshot(folder, "First")
    _written(folder, later=True)
    return folder


def _reasons(records) -> dict:
    return {(r["asset"].partition(":")[2] if "/" in r["asset"].partition(":")[2] else f"dataframe/{r['asset'].partition(':')[2]}", r["scope"]): r.get("why") for r in records if r["kind"] == "Review"}


def _index(folder: Path) -> list:
    from chartbook.index import build_index
    from chartbook.manifest import load_manifest

    return build_index(load_manifest(folder))["records"]


def test_the_audit_and_the_projects_own_index_say_what_was_what(lapsed):
    assert _reasons(_index(lapsed)) == WHY
    said = cli("audit", folder=lapsed).output
    # On the line of a claim "its numbers" is said already: "the review of its numbers is out of date: they changed since: ..."
    for why in WHY.values():
        assert why.partition("changed since: ")[2] in said, said


@pytest.mark.parametrize("writer", ["react", "sphinx"])
def test_a_page_says_it_beside_the_review(lapsed, writer):
    from chartbook.writers.sphinx import SphinxWriter

    if writer == "sphinx":
        records = {r["id"]: r for r in _index(lapsed)}
        book = SphinxWriter({"records": list(records.values())}, theme="pipeline")
        pages = {asset: book.reviews_section(records[f"acme/rates:{asset.removeprefix('dataframe/')}"]) for asset, _ in WHY}
        for (asset, _), why in WHY.items():
            assert f": out of date ({why})" in html.unescape(pages[asset]), pages[asset]
        return
    use_site(writer="react")
    built = cli("docs", "build", folder=lapsed)
    assert built.exit_code == 0, built.output
    site = (lapsed / "docs" / "site.js").read_text(encoding="utf-8")
    shown = json.loads(site[site.index("{"):].rstrip().removesuffix(";"))
    found = {(r["id"].partition(":")[2], one["scope"]): one.get("why") for r in shown["records"] for one in r.get("reviews") or []}
    # A page says the scope in words: `numbers` of data, and that no code was named for a method
    found = {(asset, {"numbers": "value"}.get(scope, scope.partition(",")[0])): why for (asset, scope), why in found.items()}
    assert found == {(asset.removeprefix("dataframe/"), scope): why for (asset, scope), why in WHY.items()}


@pytest.mark.parametrize("kept", [True, False], ids=["the review keeps what it saw", "an older review, told from the store"])
def test_a_catalog_says_it_too(lapsed, kept):
    """A review by an older ChartBook keeps no numbers: the snapshot that has the version reviewed does."""
    if not kept:
        for file in (lapsed / "reviews").glob("*.toml"):
            file.write_text(re.sub(r"^reviewed_\w+ = .*\n", "", file.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8")
            assert "ten_year" not in file.read_text(encoding="utf-8")
    snapshot(lapsed, "Another day")
    read = cli("get-docs", "acme/rates:claim/now", folder=lapsed)
    # It reads the newest snapshot alone, so of an older review it knows no number to compare with
    assert "out of date" in read.output and (not kept or "it said “4.31%, above” and says “4.26%, below”" in read.output), read.output
    found = _reasons(_index(Path.home() / ".chartbook"))
    expected = dict(WHY)
    if not kept:
        # Neither what a method was nor what a text said is in a snapshot's index
        expected |= {("claim/now", "method"): "its method changed since", ("claim/now", "text"): "its text changed since"}
    assert found == expected


def test_a_review_that_holds_says_nothing_and_one_of_the_same_numbers_says_that(lapsed):
    _written(lapsed, later=False)
    assert set(_reasons(_index(lapsed)).values()) == {None}
    # the same numbers, written otherwise in the file
    _text(lapsed / "fit.csv", "sample,horizon,rmse\nfull,1,5.10\nfull,3,23.80\n")
    assert _reasons(_index(lapsed))[("table/fit", "value")] == "its files were written again since, and its numbers are the same"


def test_a_number_that_a_claims_text_cites_from_another_is_said_too(tmp_path):
    """It is in no value of the claim: "its numbers are the same" stood there, and the text said 1.95% where it had said 2.07%."""
    folder = tmp_path / "outlook"

    def written(cited: str, own: str = "2.06") -> None:
        _text(folder / "chartbook.toml", f'''[project]
id = "acme/outlook"
name = "Outlook"
[claims.curve]
body = "It is [{cited}%](#ten_year)."
data = {{ ten_year = {{ value = {cited}, unit = "pct" }} }}
[claims.ahead]
body = "We expect [{own}%](#mid). It stands at [{cited}%](cb:claim/curve#ten_year) today, [{cited}%](cb:claim/curve#ten_year)."
data = {{ mid = {{ value = 2.0609, unit = "pct" }} }}
''')

    written("2.07")
    assert cli("review", "add", "claim/ahead", "--scope", "text", "--verdict", "approved", "--set", "reviewer=ann", folder=folder).exit_code == 0
    assert _reasons(_index(folder)) == {("claim/ahead", "text"): None}
    written("1.95")
    assert _reasons(_index(folder))[("claim/ahead", "text")] == "it said “2.07%” and says “1.95%”"
    written("2.07", own="2.1")
    assert _reasons(_index(folder))[("claim/ahead", "text")] == "it said “2.06%” and says “2.1%”"


@pytest.mark.parametrize(("was", "now", "why"), [
    ("See [the slope](cb:claim/slope).", "See [the slope](cb:claim/other).", "its write-up has a link that leads elsewhere"),
    ("See [the slope](cb:claim/slope).", "See  **[the slope](cb:claim/slope)**.", "its write-up is laid out otherwise"),
])
def test_what_is_said_of_a_text_whose_words_are_the_same(was, now, why):
    assert reviewed._text_changed("its write-up", was, now) == [why]


ABOUT = 'description = "About it"\n'


@pytest.mark.parametrize(("kept", "about", "text", "why"), [
    (False, ABOUT, "By hand.", "its description is new (About it)"),
    (False, "", "By machine.", "its text changed"),
    (False, ABOUT, "By machine.", "its description is new (About it)"),  # that the text changed too is not known
    (True, ABOUT, "By hand.", "its description is new (About it)"),
    (True, "", "By machine.", "its text said “hand” and says “machine”"),
])
def test_a_notes_text_is_never_called_new_for_a_review_that_did_not_keep_it(tmp_path, kept, about, text, why):
    """0.9.0 and 0.9.1 kept no text of a note, and "its write-up is new" was said of one that nobody had touched."""
    folder = tmp_path / "rates"

    def written(about: str, text: str) -> None:
        _text(folder / "chartbook.toml", f'[project]\nid = "acme/rates"\nname = "Rates"\n[notes.method]\nname = "Method"\npath = "method.md"\n{about}')
        _text(folder / "method.md", f"# Method\n\n{text}\n")

    written("", "By hand.")
    _text(folder / "README.md", "# Rates\n")
    _git(folder, "init", "--quiet", "-b", "main")
    old_reviews.add(folder, "note/method", "definition")
    (review,) = (folder / "reviews").glob("*.toml")
    recorded = review.read_text(encoding="utf-8")
    its_text = 'docs = "# Method\\n\\nBy hand.\\n"\n'
    assert recorded.count(its_text) == 1, recorded
    if not kept:
        _text(review, recorded.replace(its_text, ""))
    assert _reasons(_index(folder)) == {("note/method", "definition"): None}
    written(about, text)
    snapshot(folder, "Later")
    whole = f"its definition changed since: {why}"
    assert _reasons(_index(folder)) == _reasons(_index(Path.home() / ".chartbook")) == {("note/method", "definition"): whole}
    # It is history: nobody is asked for it again, as no review of a note's definition can be made
    assert "since" not in cli("review", "ls", folder=folder).output
    for command in (["audit", "note/method"], ["get-docs", "acme/rates:note/method"]):
        said = " ".join(cli(*command, folder=folder).output.split())
        assert why in said and "write-up" not in said, said
