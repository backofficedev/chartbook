"""A review of a definition stands when the data is refreshed, and goes out of date when the definition changes.

A claim cites its numbers as links (``[4.26%](#ten_year)``) and ``chartbook
run --check`` holds each to its stored value, so every refresh that moves a
number has the author type it again. That text is no part of the definition
a ``scope = "definition"`` review vouches for: before 0.9.0 it was, and every
such review went out of date at every refresh.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import audit, check, crosslinks, hashing, index, lock, reviews, units
from chartbook.cli import main
from chartbook.manifest import load_manifest

REPO = Path(__file__).resolve().parent.parent
BODY = (
    "On [December 31, 2025](#as_of), the 10-year yield was [4.26%](#ten_year) versus [3.47%](#two_year) "
    "at the 2-year point, a [79 bps](#slope) positive slope."
)
BODY_REFRESHED = (
    "On [March 31, 2026](#as_of), the 10-year yield was [4.37%](#ten_year) versus [3.76%](#two_year) "
    "at the 2-year point, a [61 bps](#slope) positive slope."
)
DATA = {"as_of": "2025-12-31", "ten_year": {"value": 4.26, "unit": "pct"}, "two_year": {"value": 3.47, "unit": "pct"}, "slope": {"value": 79.0, "unit": "bps"}}
DATA_REFRESHED = {"as_of": "2026-03-31", "ten_year": {"value": 4.37, "unit": "pct"}, "two_year": {"value": 3.76, "unit": "pct"}, "slope": {"value": 61.0, "unit": "bps"}}
PERSON = {"reviewer": "ann", "reviewer_type": "human", "verdict": "approved"}
RULE = {"label": "A person approved how the claim is defined", "kinds": ["claim"], "scope": "definition", "min_count": 1, "match": {"reviewer_type": "human"}}


def _git(folder: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *args],
        cwd=folder, capture_output=True, text=True, check=True, encoding="utf-8", errors="replace",
    )
    return done.stdout.strip()


def _commit(folder: Path, message: str) -> str:
    if not (folder / ".git").exists():
        _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", message)
    return _git(folder, "rev-parse", "HEAD")


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomli_w.dumps(data), encoding="utf-8", newline="\n")


def _edit(folder: Path, change) -> None:
    """Change the project's ``chartbook.toml`` as a person would, by what *change* does to what it holds."""
    raw = tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))
    change(raw)
    _write(folder / "chartbook.toml", raw)


def _project(folder: Path, body: str = BODY, data: dict = DATA, **claim) -> Path:
    """A paper project with one claim that cites its numbers, and a rule that a person approved its definition."""
    _write(folder / "claims" / "curve_slope.toml", data)
    (folder / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
    _write(folder / "chartbook.toml", {
        "project": {"id": "ann/rates", "name": "Rates", "description": "A small paper project.", "readme": "README.md"},
        "claims": {"curve_slope": {"name": "Yield curve level and slope", "body": body, "data_path": "./claims/curve_slope.toml", **claim}},
        "policy": {"reviews": [RULE]},
    })
    _commit(folder, "The paper")
    return folder


def _reviewed(folder: Path, asset: str = "claim/curve_slope") -> None:
    for scope in ("definition", "value"):
        reviews.add_review(folder, asset, scope=scope, extra_fields=PERSON)
    _commit(folder, "Reviews")


def _refresh(folder: Path) -> None:
    """The data moves, and the author types each number again, as the check asks."""
    _write(folder / "claims" / "curve_slope.toml", DATA_REFRESHED)
    wrong = _check(folder)
    assert wrong.exit_code != 0 and "[4.26%](#ten_year): Value mismatch" in wrong.output, wrong.output
    _edit(folder, lambda raw: raw["claims"]["curve_slope"].update(body=BODY_REFRESHED))


def _check(folder: Path):
    return CliRunner().invoke(main, ["run", "--check", "--project-dir", str(folder)], catch_exceptions=False)


def _standing(folder: Path, asset: str = "ann/rates:claim/curve_slope") -> dict:
    """Whether each scope has a current review of *asset*, as the index, the audit and a policy read it."""
    records = index.build_index(load_manifest(folder))["records"]
    of = [r for r in records if r["kind"] == "Review" and r["asset"] == asset]
    return {scope: any(r["current"] for r in of if r["scope"] == scope) for scope in ("definition", "value")}


def _spec(folder: Path, kind: str = "claim", name: str = "curve_slope") -> str:
    (record,) = [r for r in index.build_index(load_manifest(folder))["records"] if r["id"] == f"ann/rates:{kind}/{name}"]
    return record["spec_hash"]


# The bug ------------------------------------------------------------------------------------------


def test_a_refresh_leaves_the_review_of_a_definition_standing_and_the_rule_met(tmp_path):
    """The data moves, the numbers are typed again, and not one word changes: the definition is as it was reviewed."""
    paper = _project(tmp_path / "paper")
    _reviewed(paper)
    assert _standing(paper) == {"definition": True, "value": True}
    assert _check(paper).exit_code == 0

    _refresh(paper)

    after = _check(paper)
    assert after.exit_code == 0, after.output  # the rule asks for a current review of the definition, and has one
    # The numbers are new: the review of them is out of date, and the one of the definition is not
    assert _standing(paper) == {"definition": True, "value": False}
    report = audit.audit_claims(paper)
    assert report.policy_violations == []
    said = audit.format_audit_report(report)
    assert "definition reviewed by ann (approved); the review of its numbers is out of date: they changed since" in said


def test_the_guide_says_so_and_it_is_so(tmp_path):
    """The sentence of the guide, lived through: were it reworded or untrue, this fails."""
    guide = (REPO / "docs_src" / "guide" / "audit-a-result.md").read_text(encoding="utf-8")
    assert "it survives routine data refreshes" in " ".join(guide.split())
    assert "goes stale if either the data or the definition changes" in " ".join(guide.split())
    paper = _project(tmp_path / "paper")
    _reviewed(paper)
    for _ in range(2):  # routine: one refresh after another
        _refresh(paper)
        assert _standing(paper)["definition"] is True
        _edit(paper, lambda raw: raw["claims"]["curve_slope"].update(body=BODY))
        _write(paper / "claims" / "curve_slope.toml", DATA)
    assert _standing(paper) == {"definition": True, "value": True}  # the very data and words that were reviewed


# What still makes a review of a definition out of date ----------------------------------------------


def _body(change):
    return lambda raw: raw["claims"]["curve_slope"].update(body=change(raw["claims"]["curve_slope"]["body"]))


@pytest.mark.parametrize("what, change", [
    ("a word outside the links", _body(lambda body: body.replace("positive slope", "steep slope"))),
    ("the key a number comes from", _body(lambda body: body.replace("[3.47%](#two_year)", "[3.47%](#ten_year)"))),
    ("a number that is no longer a link", _body(lambda body: body.replace("[79 bps](#slope)", "79 bps"))),
    ("a link added", _body(lambda body: body + " See [2025-12-31](#as_of).")),
    ("how a link is checked", _body(lambda body: body.replace("(#slope)", "(#slope?tol=5)"))),
    ("the words of a link that are no number", _body(lambda body: body.replace("positive slope", "[positive slope](#slope)"))),
    ("where a number is read from", _body(lambda body: body.replace("(#ten_year)", "(cb:claim/curve_slope#ten_year)"))),
    ("what it is made from", lambda raw: raw["claims"]["curve_slope"].update(depends_on=["dataframe/yields"])),
    ("its write-up", lambda raw: raw["claims"]["curve_slope"].update(docs="Read from the constant maturity series.")),
    ("its tests", lambda raw: raw["claims"]["curve_slope"].update(verified_by=[{"tool": "pytest", "target": "tests/test_curve.py::test_slope"}])),
])
def test_a_changed_definition_makes_its_review_out_of_date(tmp_path, what, change):
    paper = _project(tmp_path / "paper", depends_on=["dataframe/rates"], docs="Read from the par yield curve.")
    _edit(paper, lambda raw: raw.update(dataframes={
        name: {"name": name, "path": f"./_data/{name}.parquet", "description": "Yields."} for name in ("rates", "yields")
    }))
    _reviewed(paper)
    assert _standing(paper)["definition"] is True
    before = _spec(paper)
    _edit(paper, change)
    assert _spec(paper) != before, what
    assert _standing(paper)["definition"] is False, what


def test_the_same_number_rounded_otherwise_is_the_same_definition(tmp_path):
    """``4.26%`` typed as ``4.3%``: the stored value did not move, and the check holds either to it."""
    paper = _project(tmp_path / "paper")
    _reviewed(paper)
    _edit(paper, _body(lambda body: body.replace("[4.26%](#ten_year)", "[4.3%](#ten_year)")))
    assert _check(paper).exit_code == 0
    # A review of the numbers is of the claim as it reads, each number as typed: it is asked for again
    assert _standing(paper) == {"definition": True, "value": False}


# What is left out is what the check holds to the data, and nothing else ---------------------------------

#: A link's text, and whether the check holds it to the stored value
TEXTS = [
    ("4.26%", True), ("December 31, 2025", True), ("2025-12-31", True), ("Q4 2025", True), ("79 bps", True), ("$1.2B", True),
    ("~4.3%", True), ("**4.26%**", True), ("`4.26`", True), ("AR(1)", True), ("17275R10", True), ("(0.14%)", True),
    ("the slope", False), ("about half", False), ("R²", False), ("Model two", False),
]


@pytest.mark.parametrize("text, held", TEXTS)
def test_a_text_is_left_out_exactly_where_the_check_would_refuse_another_value(text, held):
    """No text that the hash leaves out can say a wrong thing unnoticed: the check refuses it against any value it is not."""
    (link,) = crosslinks.extract_links(f"It was [{text}](#key).", owner_claim="c")
    assert crosslinks.label_is_checked(link) is held
    assert crosslinks.without_checked_text(f"It was [{text}](#key).", owner_claim="c") == ("It was [](#key)." if held else f"It was [{text}](#key).")
    shown = crosslinks.text_shown(link.label)
    passes_whatever_is_stored = all(units.check_prose_match(stored, shown).ok for stored in (987654.321, "zzz 9", "1999-01-01"))
    assert passes_whatever_is_stored is not held


LINKS = [
    # written, and whether its text is held to a stored value
    ("[4.26%](#ten_year)", True),
    ("[4.26%](cb:claim/curve_slope#ten_year)", True),
    ("[4.26%](<cb:claim/curve_slope#ten_year>)", True),
    ("[4.26%](cb:claim/curve_slope#ten_year?as=pct)", True),
    ("[4.26%](cb:table/errors#ar1/rmse)", True),
    ("[4.26%](cb:rates:claim/curve#ten_year)", True),
    ("[4.26%][ty]\n\n[ty]: #ten_year", True),
    ("[4.26%][]\n\n[4.26%]: #ten_year", True),
    ("[4.26%]\n\n[4.26%]: #ten_year", True),
    ("[4.26%](cb:claim/curve_slope)", False),  # the whole claim: no one value
    ("[4.26%](cb:chart/curve)", False),
    ("[4.26%](cb:dataframe/yields#ten_year)", False),  # a column, which holds many
    ("[4.26%](https://example.org/#ten_year)", False),
    ("<cb:claim/curve_slope#k10>", False),  # its address is its text
    ("`[4.26%](#ten_year)`", False),  # code
    ("[4.26%](#ten_year?zz=1)", False),  # no link the check reads: it says so
    ("4.26%", False),
]


@pytest.mark.parametrize("written, held", LINKS)
def test_each_way_of_writing_a_link_is_read_as_the_check_reads_it(written, held):
    """The one reader of links decides: retyping the number changes the definition unless the check holds it to the data."""
    retyped = written.replace("4.26%", "4.37%").replace("#k10", "#k11")
    hashes = {hashing.hash_claim({"body": f"The yield was {text} then."})[0] for text in (written, retyped)}
    assert retyped != written and (len(hashes) == 1) is held
    checked = [link for link in crosslinks.extract_links(f"The yield was {written} then.", owner_claim="curve_slope") if crosslinks.label_is_checked(link)]
    assert bool(checked) is held
    # and the bundle a pin shows holds the body as typed, so its content hash sees every character
    assert len({hashing.hash_claim({"body": f"The yield was {text} then."})[1].content_hash for text in (written, retyped)}) == 2


def test_a_link_in_the_text_of_a_chart_is_a_link_to_a_claim_only_where_it_says_so():
    """``#key`` is a claim's own value in that claim's text; in a chart's write-up it is a place on the page."""
    def spec(kind: str, docs: str) -> str:
        return hashing.hash_asset_spec(kind, {"name": "x", "docs": docs})

    assert spec("chart", "At [4.26%](cb:claim/c#k).") == spec("chart", "At [4.37%](cb:claim/c#k).")
    assert spec("chart", "At [4.26%](#k).") != spec("chart", "At [4.37%](#k).")
    assert spec("claim", "At [4.26%](#k).") == spec("claim", "At [4.37%](#k).")
    assert spec("chart", "At [4.26%](cb:claim/c#k).") != spec("chart", "Near [4.26%](cb:claim/c#k).")


def test_the_check_and_the_hash_read_links_with_one_function():
    """Nothing in the check decides for itself what a link to a value is: were it to, the two could part."""
    source = (REPO / "src" / "chartbook" / "check.py").read_text(encoding="utf-8")
    start = source.index("def _check_prose_claim_values(")
    reader = source[start:source.index("\n    for pipeline_id, pipeline_dir in pipeline_dirs.items():", start)]
    assert "crosslinks.names_a_value(link)" in reader and "crosslinks.is_its_own_label(link)" in reader
    assert "units_mod.check_prose_match(" in reader
    assert not re.search(r'ref\.kind (not )?in|ref\.part is|label\.strip\(\) ==', reader)


# Every kind whose definition holds text that cites numbers --------------------------------------------


def _with_a_write_up(folder: Path) -> Path:
    """A table and a chart whose write-ups cite the claim's numbers, and are checked as its body is."""
    paper = _project(folder)
    (paper / "tables").mkdir()
    (paper / "tables" / "errors.csv").write_text("model,rmse\nar1,5.47\n", encoding="utf-8", newline="\n")
    (paper / "docs").mkdir()
    (paper / "docs" / "errors.md").write_text("The slope was [79 bps](cb:claim/curve_slope#slope).\n", encoding="utf-8", newline="\n")
    (paper / "_output").mkdir()
    (paper / "_output" / "curve.html").write_text("<p>curve</p>\n", encoding="utf-8", newline="\n")

    def more(raw):
        raw["tables"] = {"errors": {"name": "Errors", "path": "./tables/errors.csv", "key_cols": ["model"], "docs_path": "./docs/errors.md"}}
        raw["charts"] = {"curve": {
            "name": "The curve", "path": "./_output/curve.html", "description": "The yield curve.",
            "docs": "On [December 31, 2025](cb:claim/curve_slope#as_of) the ten-year yield was [4.26%](cb:claim/curve_slope#ten_year).",
        }}
        raw["policy"]["reviews"][0]["kinds"] = ["claim", "table", "chart"]

    _edit(paper, more)
    _commit(paper, "A table and a chart")
    return paper


def test_a_write_up_that_cites_numbers_is_the_same_definition_after_a_refresh(tmp_path):
    paper = _with_a_write_up(tmp_path / "paper")
    for asset in ("claim/curve_slope", "table/errors", "chart/curve"):
        _reviewed(paper, asset)
    assert _check(paper).exit_code == 0
    before = {kind: _spec(paper, kind, name) for kind, name in (("table", "errors"), ("chart", "curve"))}

    _write(paper / "claims" / "curve_slope.toml", DATA_REFRESHED)
    wrong = _check(paper).output
    assert "errors.md" in wrong and "[charts.curve] docs" in wrong  # each write-up is held to the data
    _edit(paper, lambda raw: raw["claims"]["curve_slope"].update(body=BODY_REFRESHED))
    _edit(paper, lambda raw: raw["charts"]["curve"].update(docs=raw["charts"]["curve"]["docs"].replace("December 31, 2025", "March 31, 2026").replace("4.26%", "4.37%")))
    (paper / "docs" / "errors.md").write_text("The slope was [61 bps](cb:claim/curve_slope#slope).\n", encoding="utf-8", newline="\n")

    after = _check(paper)
    assert after.exit_code == 0, after.output
    assert before == {kind: _spec(paper, kind, name) for kind, name in (("table", "errors"), ("chart", "curve"))}
    for asset in ("table/errors", "chart/curve"):
        assert _standing(paper, f"ann/rates:{asset}")["definition"] is True
    # and a word of a write-up is its definition still
    (paper / "docs" / "errors.md").write_text("The slope came to [61 bps](cb:claim/curve_slope#slope).\n", encoding="utf-8", newline="\n")
    assert _standing(paper, "ann/rates:table/errors")["definition"] is False


def test_a_table_is_another_definition_when_its_units_or_its_keys_change(tmp_path):
    paper = _with_a_write_up(tmp_path / "paper")
    _reviewed(paper, "table/errors")
    for change in (
        lambda table: table.update(units={"rmse": "bps"}),
        lambda table: table.update(bounds={"rmse": {"min": 0}}),
        lambda table: table.update(depends_on=["claim/curve_slope"]),
    ):
        before = _spec(paper, "table", "errors")
        _edit(paper, lambda raw: change(raw["tables"]["errors"]))  # noqa: B023 - called in this turn of the loop
        assert _spec(paper, "table", "errors") != before
        assert _standing(paper, "ann/rates:table/errors")["definition"] is False


def test_what_changed_between_two_builds_names_the_words_only_where_words_changed(tmp_path):
    """``chartbook index diff`` after a refresh: the values changed; the prose, typed again number by number, did not."""
    from chartbook import indexdiff

    paper = _project(tmp_path / "paper")
    first = index.build_index(load_manifest(paper))
    _refresh(paper)
    second = index.build_index(load_manifest(paper))
    (change,) = [c for c in indexdiff.diff(first, second).changed if c.id == "ann/rates:claim/curve_slope"]
    assert change.words == ["claim values changed"] and "spec_hash" not in change.fields
    _edit(paper, _body(lambda body: body.replace("positive slope", "steep slope")))
    (change,) = [c for c in indexdiff.diff(second, index.build_index(load_manifest(paper))).changed if c.id == "ann/rates:claim/curve_slope"]
    assert change.words == ["claim definition changed", "claim prose changed"]


def test_a_claim_that_an_earlier_chartbook_hashed_otherwise_has_not_changed(tmp_path):
    """The first snapshot after an upgrade to 0.9.0 said `claim definition changed` of every claim that cites a number, and nothing of them had."""
    import copy

    from chartbook import indexdiff

    paper = _project(tmp_path / "paper")
    now = index.build_index(load_manifest(paper))
    before = copy.deepcopy(now)
    hashed_otherwise = [r for r in before["records"] if r["kind"] in ("Claim", "Table") and r.get("spec_hash")]
    assert hashed_otherwise
    for record in hashed_otherwise:
        record["spec_hash"] = "sha256:" + "0" * 64  # as the ChartBook before 0.9.0 worked it out: of the same files
    assert not [c for c in indexdiff.diff(before, now).changed if c.kind in ("Claim", "Table")]
    # One whose files differ too is a change, and is said
    hashed_otherwise[0]["content_hash"] = "sha256:" + "1" * 64
    (change,) = [c for c in indexdiff.diff(before, now).changed if c.kind in ("Claim", "Table")]
    assert f"{change.kind.lower()} definition changed" in change.words


def test_a_link_inside_a_link_is_cut_once():
    text = "Was [the [4.26%](#ten_year) yield][4.3%] then.\n\n[4.3%]: #ten_year\n"
    assert crosslinks.without_checked_text(text, owner_claim="c") == crosslinks.without_checked_text(text.replace("4.26%", "4.37%"), owner_claim="c")
    assert "Was [" in crosslinks.without_checked_text(text, owner_claim="c") and "then." in crosslinks.without_checked_text(text, owner_claim="c")


def test_what_a_pin_shows_is_the_text_as_typed(tmp_path):
    """Only the hash leaves the numbers out: ``definition.json``, which a pin and ``claims show`` read, holds them."""
    paper = _project(tmp_path / "paper")
    bundle = dict(hashing.claim_bundle_files(load_manifest(paper)["claims"]["curve_slope"], paper))
    assert json.loads(bundle["definition.json"])["body"] == BODY
    spec_hash, content = hashing.stage_claim_bundle(load_manifest(paper)["claims"]["curve_slope"], paper, tmp_path / "staged")
    assert content.content_hash == hashing.hash_directory(tmp_path / "staged").content_hash
    assert spec_hash == hashing.spec_hash_of_definition((tmp_path / "staged" / "definition.json").read_bytes(), claim=True)
    assert spec_hash == hashing.hash_asset_spec("claim", load_manifest(paper)["claims"]["curve_slope"], paper) == _spec(paper)
    # A definition that cites no checked number is hashed as the file it is, as every version has
    plain = hashing.claim_definition_bytes({"body": "The slope is the 10-year yield less the 2-year yield."})
    assert hashing.spec_hash_of_definition(plain, claim=True) == hashing.format_hash(__import__("hashlib").sha256(plain).hexdigest())


# Reviews recorded before 0.9.0 ----------------------------------------------------------------------


def _recorded_before_0_9(folder: Path, asset: str = "claim/curve_slope", **said) -> None:
    """The reviews ChartBook 0.8 wrote: of the hash of the definition with its numbers as typed."""
    kind, _, name = asset.partition("/")
    manifest = load_manifest(folder)
    entry = manifest[f"{kind}s"][name]
    typed = hashing.spec_hash_as_typed(kind, entry, folder)
    assert typed != _spec(folder, kind, name)
    (record,) = [r for r in index.build_index(manifest)["records"] if r["id"] == f"ann/rates:{asset}"]
    _write(folder / "reviews" / f"{name}.toml", {"review": [
        {"asset": asset, "target_hash": typed, "scope": "definition", **PERSON, **said, "reviewed_at": "2026-12-14T05:34:17Z"},
        {"asset": asset, "target_hash": record["content_hash"], "scope": "value", "spec_hash": typed, **PERSON, **said, "reviewed_at": "2026-12-14T05:34:17Z"},
    ]})
    _commit(folder, "Reviews, recorded with 0.8")


def _typed(printed: str) -> list[str]:
    """The lines a report prints that record a review again: each on a line of its own, and none inside a sentence."""
    assert "record it again, `" not in printed and "`chartbook review add" not in printed
    return sorted({re.sub(r" --project-dir .*$", "", words) for words in re.findall(r"^  chartbook (review add .+)$", printed, re.M)})


#: Said once of all the reviews recorded before 0.9.0, above the lines that record them again
ONE_BEFORE = "1 review was recorded before 0.9.0, which leaves the checked numbers out of a definition's hash.\nNothing it reviewed has changed. To record it again:\n"
TWO_BEFORE = "2 reviews were recorded before 0.9.0, which leaves the checked numbers out of a definition's hash.\nNothing they reviewed has changed. To record them again:\n"


def test_a_review_recorded_before_0_9_is_out_of_date_and_says_what_to_type(tmp_path):
    paper = _project(tmp_path / "paper")
    more = {"notes": "Read against the source; it's right.", "score": 95, "tags": ["method", "units"], "blind": True}
    _recorded_before_0_9(paper, **more)
    assert _standing(paper) == {"definition": False, "value": False}  # no review is read under two hashes

    said = _check(paper)
    assert said.exit_code != 0
    # The problem names the review in a few words; why, once, and the line to paste are below the problems
    asks = "requires >= 1 current definition review matching reviewer_type='human', found 0."
    assert f"{asks} The review by ann (approved) was recorded before 0.9.0: see below.\n{ONE_BEFORE}  chartbook review add claim/curve_slope --scope definition" in said.output
    (rule,) = _typed(said.output)
    report = audit.format_audit_report(audit.audit_claims(paper))
    assert "changed since" not in report  # nothing did
    # a line to type for the review of its numbers, and one for the review of its definition, under why, said once
    typed = _typed(report)
    assert report.count(TWO_BEFORE) == 1 and report.count("recorded before") == 1
    assert len(typed) == 2 and sum("--scope definition" in words for words in typed) == 1 and rule in typed
    # what the policy asks is met once they are recorded again: counted, and not said again in full
    assert "\n1 finding of the policy, which those reviews meet once they are recorded again:\n  ✗ " in report
    assert report.endswith(": requires >= 1 current definition review matching reviewer_type='human' (1 claim)") and "found 0" not in report
    # each with the verdict the review gave, as `chartbook review add` asks for it
    assert all(" --verdict approved " in words and "verdict=" not in words for words in typed)
    # `chartbook review ls` says the same lines, and each review says in a field why it is out of date
    listed = CliRunner().invoke(main, ["review", "ls", "--project-dir", str(paper)], catch_exceptions=False).output
    assert _typed(listed) == typed and listed.count(TWO_BEFORE) == 1
    answer = json.loads(CliRunner().invoke(main, ["audit", "--json", "--project-dir", str(paper)]).stdout)["result"]["assets"][0]["own_reviews"]
    assert [r["hashed_before"] for r in (*answer["stale_definition"], *answer["stale_value"])] == ["0.9.0", "0.9.0"]
    records = [r for r in index.build_index(load_manifest(paper))["records"] if r["kind"] == "Review"]
    assert [r.get("hashed_before") for r in records] == ["0.9.0", "0.9.0"]

    # Typed as printed, each line records the review again, and the rule is met
    import shlex

    for words in typed:
        done = CliRunner().invoke(main, [*shlex.split(words), "--project-dir", str(paper)], catch_exceptions=False)
        assert done.exit_code == 0, done.output
    assert _standing(paper) == {"definition": True, "value": True}
    assert _check(paper).exit_code == 0
    # with everything the reviewer had said, whatever its type: but for a quote on Windows, which the line says
    again = tomli.loads((paper / "reviews" / "curve_slope.toml").read_text(encoding="utf-8"))["review"][2:]
    by_hand = {"tags"} if os.name == "nt" else set()
    assert ("Its tags cannot be typed in every shell" in report) is bool(by_hand)
    assert [{key: review.get(key) for key in (*PERSON, *more)} for review in again] == [{**PERSON, **{k: None if k in by_hand else v for k, v in more.items()}}] * 2


def test_an_old_review_that_gave_no_verdict_is_said_to_need_one(tmp_path):
    """`chartbook review add` asks for a verdict: the line makes none up, and says that one is to be added."""
    import shlex

    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    path = paper / "reviews" / "curve_slope.toml"
    _write(path, {"review": [{key: value for key, value in review.items() if key != "verdict"} for review in tomli.loads(path.read_text(encoding="utf-8"))["review"]]})

    report = audit.format_audit_report(audit.audit_claims(paper))
    typed = _typed(report)
    assert len(typed) == 2 and not any("verdict" in words for words in typed)
    # said once, under the two lines that lack it
    assert report.count("It gave no verdict, and a review now says what was found: add `--verdict` and the word for it") == 1
    for words in typed:
        refused = CliRunner().invoke(main, [*shlex.split(words), "--project-dir", str(paper)])
        assert refused.exit_code != 0 and "this one has no verdict" in refused.output
        done = CliRunner().invoke(main, [*shlex.split(words), "--verdict", "approved", "--project-dir", str(paper)])
        assert done.exit_code == 0, done.output
    assert _standing(paper) == {"definition": True, "value": True}
    # a review that was never from before 0.9.0 says nothing of it
    assert not any("hashed_before" in r for r in index.build_index(load_manifest(paper))["records"] if r["kind"] == "Review" and r["current"])


def test_a_field_no_shell_of_windows_takes_is_left_to_be_copied(monkeypatch):
    import functools

    from chartbook import missing

    monkeypatch.setattr(missing, "_quoted", functools.partial(missing._quoted, windows=True))
    record = {"content_hash": "sha256:" + "c" * 64, "spec_hash": "sha256:" + "d" * 64, "files": [{"path": "definition.json", "content_hash": "sha256:" + "a" * 64}]}
    said = reviews.hashed_before_0_9("definition", "sha256:" + "a" * 64, None, record, "claim/peak", "acme/rates", fields={"reviewer": "Ann Lee", "tags": ["a"], "score": 9})
    assert '`chartbook review add claim/peak --scope definition --set "reviewer=Ann Lee" --set-toml "score=9"`' in said
    assert "It gave no verdict" in said
    again = reviews.hashed_before_0_9("definition", "sha256:" + "a" * 64, None, record, "claim/peak", "acme/rates", fields={"verdict": "needs work", "reviewer": "Ann"})
    assert '`chartbook review add claim/peak --scope definition --verdict "needs work" --set "reviewer=Ann"`' in again and "It gave no verdict" not in again
    assert missing.NOT_TEXT not in said and said.endswith("Its tags cannot be typed in every shell: copy from the review above it in the file.")


def test_an_older_review_of_another_text_hides_no_line_to_type(tmp_path):
    """A project reviewed twice before 0.9.0, of two texts: the later review is of what is there, and its line is shown."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    path = paper / "reviews" / "curve_slope.toml"
    later = tomli.loads(path.read_text(encoding="utf-8"))["review"]
    gone = "sha256:" + "e" * 64  # the definition as it was at the first review
    first = [{**review, "reviewed_at": "2026-12-01T00:00:00Z", **{key: gone for key in ("target_hash", "spec_hash") if review.get(key) == later[0]["target_hash"]}} for review in later]
    _write(path, {"review": [*first, *later]})
    _commit(paper, "An earlier review")

    report = audit.format_audit_report(audit.audit_claims(paper))
    assert "changed since" not in report
    typed = _typed(report)
    assert len(typed) == 2 and sum("--scope definition" in words for words in typed) == 1


def test_after_a_refresh_an_old_review_is_out_of_date_like_any_other(tmp_path):
    """Its numbers were typed again since: nothing says it is of the definition there is now."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    _refresh(paper)
    report = audit.format_audit_report(audit.audit_claims(paper))
    assert "0.9.0" not in report and "the review of its definition is out of date: it changed since" in report


def test_a_chart_reviewed_before_0_9_says_so_too(tmp_path):
    paper = _with_a_write_up(tmp_path / "paper")
    _reviewed(paper)
    _recorded_before_0_9(paper, "chart/curve")
    said = _check(paper).output
    assert "ann/rates:chart/curve: " in said and "The review by ann (approved) was recorded before 0.9.0: see below.\n" in said
    assert f"\n{ONE_BEFORE}  chartbook review add chart/curve --scope definition" in said
    assert len(_typed(said)) == 1


def test_the_page_of_a_snapshot_made_before_0_9_says_of_its_reviews_what_the_catalog_says(tmp_path):
    """A catalog called a claim reviewed, from the snapshot's record, and the snapshot's own page called the review
    out of date, from a definition hashed again. In a finished snapshot nobody can record it again."""
    from chartbook.identity import VERSION_FILE

    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    typed = hashing.spec_hash_as_typed("claim", load_manifest(paper)["claims"]["curve_slope"], paper)
    kept = index.build_index(load_manifest(paper))["records"]
    for record in kept:
        if record["id"] == "ann/rates:claim/curve_slope":
            record["spec_hash"] = typed  # as the snapshot made with 0.8 has it
    assert _standing(paper) == {"definition": False, "value": False}  # a project says so, and what to type
    laid_out = tmp_path / "laid-out"
    shutil.copytree(paper, laid_out, ignore=shutil.ignore_patterns(".git"))
    (laid_out / VERSION_FILE).write_text(json.dumps({"pipeline": "ann/rates"}), encoding="utf-8")
    (laid_out / "_chartbook").mkdir()
    (laid_out / "_chartbook" / "index.json").write_text(json.dumps({"records": kept}), encoding="utf-8")
    assert _standing(laid_out) == {"definition": True, "value": True}
    # A review of other numbers was out of date in the snapshot, and is still
    held = laid_out / "reviews" / "curve_slope.toml"
    old = tomli.loads(held.read_text(encoding="utf-8"))["review"]
    _write(held, {"review": [{**one, "target_hash": "sha256:" + "0" * 64} for one in old]})
    assert _standing(laid_out) == {"definition": False, "value": False}


def test_a_claim_with_no_number_keeps_its_hash_and_its_reviews():
    """Upgrading changes the hash of a definition only where it cites a checked number."""
    for kind, entry in (
        ("claim", {"body": "The slope is the 10-year yield less the 2-year yield, see [the curve](cb:chart/curve)."}),
        ("chart", {"name": "c", "docs": "Yields by maturity, from [the claim](cb:claim/curve_slope#slope)."}),
        ("dataframe", {"name": "d", "description": "Yields, 4.26% at the end of 2025."}),
    ):
        assert hashing.hash_asset_spec(kind, entry) == hashing.spec_hash_as_typed(kind, entry)


# A pipeline that pins the claim -----------------------------------------------------------------------


def _report_on(folder: Path, upstream: Path) -> Path:
    (folder).mkdir()
    (folder / "README.md").write_text("# Report\n", encoding="utf-8", newline="\n")
    _write(folder / "chartbook.toml", {
        "project": {"id": "ann/report", "name": "Report", "readme": "README.md"},
        "dependencies": {"rates": {"git": str(upstream), "mode": "results"}},
        "policy": {"reviews": [RULE], "dependencies": {"reviews": "adopt"}},
    })
    return folder


def _findings(report: Path) -> list[str]:
    return [problem.message for problem in check.check_reviews_and_verifiers(load_manifest(report), report)]


def test_a_pin_of_the_claim_adopts_its_review_across_a_refresh(tmp_path):
    """The owner's review of the definition is read at each pinned commit: it holds for the refreshed claim too."""
    paper = _project(tmp_path / "paper")
    _reviewed(paper)
    report = _report_on(tmp_path / "report", paper)
    assert not lock.pin(report).problems
    assert _findings(report) == []
    first = lock.read_lock(report).assets["rates:claim/curve_slope"]

    _refresh(paper)
    _commit(paper, "Refreshed")
    assert not lock.update(report).problems
    moved = lock.read_lock(report).assets["rates:claim/curve_slope"]
    assert moved["content_hash"] != first["content_hash"] and moved["spec_hash"] == first["spec_hash"]
    assert _findings(report) == []
    # The pin shows the claim as its owner typed it
    shown = CliRunner().invoke(main, ["claims", "show", "rates:claim/curve_slope", "--project-dir", str(report)], catch_exceptions=False)
    assert "the 10-year yield was [4.37%](#ten_year)" in shown.output


def test_a_pin_of_a_claim_reviewed_before_0_9_names_its_owner(tmp_path):
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    report = _report_on(tmp_path / "report", paper)
    assert not lock.pin(report).problems
    (said,) = _findings(report)
    assert "recorded before ChartBook 0.9.0" in said
    assert "its owner, rates, records it again (`chartbook review add claim/curve_slope --scope definition --verdict approved" in said
    # and what to type to review it here, last and on a line of its own
    assert said.splitlines()[-2].endswith("To review it here:"), said
    assert said.splitlines()[-1].strip().startswith("chartbook review add rates:claim/curve_slope --scope definition --verdict approved"), said
