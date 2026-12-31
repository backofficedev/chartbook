"""A review of a definition stands when the data is refreshed, and goes out of date when the definition changes.

A claim cites its numbers as links (``[4.26%](#ten_year)``) and ``chartbook
run --check`` holds each to its stored value, so every refresh that moves a
number has the author type it again. That text is no part of the definition
a ``scope = "definition"`` review vouches for: before 0.9.0 it was, and every
such review went out of date at every refresh.
"""

from __future__ import annotations

import dataclasses
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import audit, check, config, crosslinks, hashing, index, lock, reviewed, reviews, units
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
    assert wrong.exit_code != 0 and "[4.26%](#ten_year): the text says" in wrong.output, wrong.output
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
    typed = hashing.definition_hashes(kind, entry, folder)[1]
    assert typed != _spec(folder, kind, name)
    (record,) = [r for r in index.build_index(manifest)["records"] if r["id"] == f"ann/rates:{asset}"]
    _write(folder / "reviews" / f"{name}.toml", {"review": [
        {"asset": asset, "target_hash": typed, "scope": "definition", **PERSON, **said, "reviewed_at": "2026-12-14T05:34:17Z"},
        {"asset": asset, "target_hash": record["content_hash"], "scope": "value", "spec_hash": typed, **PERSON, **said, "reviewed_at": "2026-12-14T05:34:17Z"},
    ]})
    _commit(folder, "Reviews, recorded with 0.8")


def _answer(folder: Path, *args: str) -> dict:
    said = CliRunner().invoke(main, [*args, "--json", "--project-dir", str(folder)]).stdout
    return json.loads(said[said.index('{\n  "schema"'):])["result"]


def _reviews_in_the_index(folder: Path) -> list[dict]:
    return [r for r in index.build_index(load_manifest(folder))["records"] if r["kind"] == "Review"]


#: What no command says of a review whose definition has not changed: that it is old, or that somebody should type it again
NOTHING_TO_DO = ("out of date", "recorded before", "0.9.0", "review add")


def test_a_review_recorded_before_0_9_of_an_unchanged_definition_counts_everywhere(tmp_path):
    """It approved these very words, and the numbers in them too: nobody is asked for it again, and its file is left as it is."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper, notes="Read against the source; it's right.", score=95)
    held = (paper / "reviews" / "curve_slope.toml").read_bytes()
    assert _standing(paper) == {"definition": True, "value": True}

    checked = _check(paper)  # the rule asks for a current review of the definition by a person
    assert checked.exit_code == 0, checked.output
    report = audit.audit_claims(paper)
    assert report.policy_violations == []
    listed = CliRunner().invoke(main, ["review", "ls", "--project-dir", str(paper)], catch_exceptions=False).output
    for said in (checked.output, audit.format_audit_report(report), listed):
        assert not [words for words in NOTHING_TO_DO if words in said], said
    for said in (audit.format_audit_report(report), listed):
        assert "  ✓ claim/curve_slope " in said and "numbers reviewed by ann (approved); definition reviewed by ann (approved)" in said

    # and for a program: current, with no reason, and no version to have been recorded before
    for found in (_answer(paper, "audit")["assets"][0]["own_reviews"], _answer(paper, "review", "ls")["assets"][0]):
        assert found["stale_definition"] == found["stale_value"] == []
        for review in (*found["current_definition"], *found["current_value"]):
            assert (review["current"], review["why"], review["hashed_before"]) == (True, None, None)
    records = _reviews_in_the_index(paper)
    assert [(r["current"], r["status"]) for r in records] == [(True, "fresh")] * 2
    assert not any(key in r for r in records for key in ("why", "hashed_before"))
    # Each names the definition as its file does: the words and the numbers its author saw
    typed = hashing.definition_hashes("claim", load_manifest(paper)["claims"]["curve_slope"], paper)[1]
    assert {r["target_hash"] if r["scope"] == "definition" else r["spec_hash"] for r in records} == {typed} != {_spec(paper)}
    assert (paper / "reviews" / "curve_slope.toml").read_bytes() == held


def test_an_old_review_keeps_its_id(tmp_path):
    """The ID is of what the file says, the hash it names too: links to a review, and a catalog's list of them, go by it."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    written = tomli.loads((paper / "reviews" / "curve_slope.toml").read_text(encoding="utf-8"))["review"]
    ids = [
        reviews.deterministic_review_id(
            pipeline_id="ann/rates", source_path="reviews/curve_slope.toml", asset_id="ann/rates:claim/curve_slope",
            target_hash=one["target_hash"], scope=one["scope"], fields={**PERSON, "reviewed_at": one["reviewed_at"]}, seq=0,
        )
        for one in written
    ]
    assert [r["id"] for r in _reviews_in_the_index(paper)] == ids
    # And it keeps it when it goes out of date
    _edit(paper, _body(lambda body: body.replace("positive slope", "steep slope")))
    assert [r["id"] for r in _reviews_in_the_index(paper)] == ids


def test_an_old_review_is_out_of_date_once_the_words_change(tmp_path):
    """No review counts for a definition other than the one it approved: the reason is the change, and nothing says to type it again as it is."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    _edit(paper, _body(lambda body: body.replace("positive slope", "steep slope")))
    assert _standing(paper) == {"definition": False, "value": False}
    checked = _check(paper)
    assert checked.exit_code != 0 and "requires >= 1 current definition review matching reviewer_type='human', found 0." in checked.output
    said = audit.format_audit_report(audit.audit_claims(paper))
    assert "the review of its definition is out of date: it changed since" in said
    assert "recorded before" not in said + checked.output and "--set reviewer=ann" not in said + checked.output
    assert not any("hashed_before" in r for r in _reviews_in_the_index(paper))
    # The words back as they were, it holds again
    _edit(paper, _body(lambda body: body.replace("steep slope", "positive slope")))
    assert _standing(paper) == {"definition": True, "value": True}


def test_an_old_review_with_no_verdict_is_current_and_approves_nothing(tmp_path):
    """That it holds says nothing of what it found: a rule counts approvals, of an old review as of any."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    path = paper / "reviews" / "curve_slope.toml"
    (of_the_definition, _) = tomli.loads(path.read_text(encoding="utf-8"))["review"]
    _write(path, {"review": [{key: value for key, value in of_the_definition.items() if key != "verdict"}]})
    assert _standing(paper) == {"definition": True, "value": False}
    said = _check(paper)
    assert said.exit_code != 0 and "found 0. Not counted: ann (no verdict)." in said.output, said.output


@pytest.mark.parametrize("by_0_8", [False, True], ids=["a review of now", "another of 0.8"])
def test_a_later_review_of_another_verdict_supersedes_an_old_one(tmp_path, by_0_8):
    """The last word of a reviewer is what counts: an old approval that holds does not come before a rejection since."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    assert _check(paper).exit_code == 0
    path = paper / "reviews" / "curve_slope.toml"
    if by_0_8:
        old = tomli.loads(path.read_text(encoding="utf-8"))["review"]
        _write(path, {"review": [*old, {**old[0], "verdict": "rejected", "reviewed_at": "2026-12-20T00:00:00Z"}]})
    else:
        reviews.add_review(paper, "claim/curve_slope", scope="definition", extra_fields={**PERSON, "verdict": "rejected"})
        assert len(tomli.loads(path.read_text(encoding="utf-8"))["review"]) == 3  # written beside the old ones, which stay
    refused = _check(paper)
    assert refused.exit_code != 0 and "found 0. Not counted: ann (rejected)." in refused.output, refused.output
    said = audit.format_audit_report(audit.audit_claims(paper))
    assert "definition reviewed by ann (rejected)" in said and "  ✓ " not in said


def test_of_two_old_reviews_the_one_of_this_text_counts(tmp_path):
    """A project reviewed twice before 0.9.0, of two texts: the later review is of what is there, and the first of what is gone."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    path = paper / "reviews" / "curve_slope.toml"
    later = tomli.loads(path.read_text(encoding="utf-8"))["review"]
    gone = "sha256:" + "e" * 64  # the definition as it was at the first review
    first = [{**review, "reviewed_at": "2026-12-01T00:00:00Z", **{key: gone for key in ("target_hash", "spec_hash") if review.get(key) == later[0]["target_hash"]}} for review in later]
    _write(path, {"review": [*first, *later]})
    _commit(paper, "An earlier review")

    assert [r["current"] for r in _reviews_in_the_index(paper)] == [False, False, True, True]
    assert _standing(paper) == {"definition": True, "value": True} and _check(paper).exit_code == 0
    assert "out of date" not in audit.format_audit_report(audit.audit_claims(paper))
    _write(path, {"review": first})  # that one alone counts for nothing
    assert _standing(paper) == {"definition": False, "value": False}


def test_after_a_refresh_an_old_review_is_out_of_date_like_any_other(tmp_path):
    """Its numbers were typed again since: nothing says it is of the definition there is now."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    _refresh(paper)
    report = audit.format_audit_report(audit.audit_claims(paper))
    assert "0.9.0" not in report and "the review of its definition is out of date: it changed since" in report


def test_an_old_review_of_a_chart_or_a_table_counts_too(tmp_path):
    """The definition of any kind holds a write-up, which may cite a checked number; no record of a chart keeps the text itself."""
    paper = _with_a_write_up(tmp_path / "paper")
    _reviewed(paper)
    for asset in ("chart/curve", "table/errors"):
        _recorded_before_0_9(paper, asset)
        assert _standing(paper, f"ann/rates:{asset}") == {"definition": True, "value": True}
    said = _check(paper)
    assert said.exit_code == 0, said.output
    _edit(paper, lambda raw: raw["charts"]["curve"].update(docs=raw["charts"]["curve"]["docs"].replace("the ten-year yield", "the yield")))
    assert _standing(paper, "ann/rates:chart/curve") == {"definition": False, "value": False}


def test_no_index_that_is_written_has_the_hash_of_a_definition_as_typed(tmp_path):
    """It is there while an index is made and its reviews are judged, and is no part of what an index says of an asset."""
    paper = _with_a_write_up(tmp_path / "paper")
    made = index.build_index(load_manifest(paper))
    assert {r["id"] for r in made["records"] if reviewed.OTHER_HASH in r} == {f"ann/rates:{name}" for name in ("claim/curve_slope", "chart/curve", "table/errors")}
    for written in (index.published(made), index.published_view(made), index._published_by_copy(made)):
        assert reviewed.OTHER_HASH not in json.dumps(written, default=str)


def test_two_indexes_that_differ_in_why_a_review_is_out_of_date_say_nothing_of_it(tmp_path):
    """`index diff` listed such a review with nothing after its ID: each ChartBook says why in its own words, and the review is as out of date as it was."""
    import copy

    from chartbook import indexdiff

    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    now = index.build_index(load_manifest(paper))
    before, other = copy.deepcopy(now), copy.deepcopy(now)
    for made, why in ((before, "it was recorded before"), (other, "its scores changed since")):
        for record in (r for r in made["records"] if r["kind"] == "Review"):
            record.update(current=False, status="stale", why=why, **({"hashed_before": "0.9.0"} if made is before else {}))
    assert indexdiff.diff(before, other).empty
    # One that 0.9.0 called out of date is said to hold, and no more
    for record in (r for r in before["records"] if r["kind"] == "Review"):
        record.update(current=False, status="stale", why=BY_0_9_0, hashed_before="0.9.0")
    assert [c.words for c in indexdiff.diff(before, now).changed if c.kind == "Review"] == [["review is current"]] * 2


# The index of a snapshot that an earlier ChartBook made ------------------------------------------------

#: What 0.9.0 and 0.9.1 wrote in the index of such a review
BY_0_9_0 = (
    "it was recorded before ChartBook 0.9.0, which leaves the checked numbers out of a definition's hash. Nothing it reviewed has changed: "
    "record it again, `chartbook review add claim/curve_slope --scope definition --verdict approved`."
)
MADE_BY = ["0.8", "0.9.0", "now"]


def _snapshot_made_by(version: str, folder: Path, monkeypatch) -> None:
    """A snapshot whose index is as that version made it: 0.8 hashed a definition as typed, and 0.9.0 and 0.9.1 called an old review of it out of date."""
    from chartbook import snapshot

    with monkeypatch.context() as as_it_was:
        if version != "now":  # none of them looked at what else a page shows
            as_it_was.setattr(reviewed, "shown_since", lambda *given, **named: ("fresh", None))
            as_it_was.setattr("chartbook.index._note_what_is_shown", lambda *given: None)
        if version == "0.8":
            as_it_was.setattr(hashing, "definition_reviewed", lambda definition, claim=False: definition)
            built = snapshot._built_with
            as_it_was.setattr(snapshot, "_built_with", lambda *given, **named: {**built(*given, **named), "chartbook": "0.8.0"})
        elif version == "0.9.0":
            read = reviews._ReviewReader.entries

            def entries(self, *args):
                return [
                    dataclasses.replace(one, why=BY_0_9_0, hashed_before="0.9.0") if one.status == "stale" else one for one in read(self, *args)
                ]

            as_it_was.setattr(reviewed, "names_of_definition", lambda record: (record["spec_hash"],) if record.get("spec_hash") else ())
            as_it_was.setattr(reviews._ReviewReader, "entries", entries)
        done = CliRunner().invoke(main, ["snapshot", "--as-is", "--no-gc-reminder", "--project-dir", str(folder)], catch_exceptions=False)
        assert done.exit_code == 0, done.output


@pytest.fixture
def scratch_store(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    return tmp_path / "store"


def _stored_reviews(store: Path) -> list[dict]:
    """The reviews in the index of the newest snapshot, as the store has them."""
    from chartbook import snapshot
    from chartbook.store import default_store

    taken = snapshot.readable_snapshots(default_store())[0][-1]
    return [r for r in snapshot.stored_index(taken, default_store())[0] if r["kind"] == "Review"]


def _catalog(folder: Path, store: Path) -> Path:
    folder.mkdir(exist_ok=True)
    (folder / "catalog.toml").write_text(f'[project]\nname = "C"\n[stores]\nmine = {json.dumps(str(store))}\n', encoding="utf-8", newline="\n")
    return folder


def _in_the_catalog(catalog: Path, asset: str, pipeline: str = "ann/rates") -> list[tuple]:
    records = index.build_index(load_manifest(catalog))["records"]
    return [(r["scope"], r["current"], r.get("why"), r.get("hashed_before")) for r in records if r["kind"] == "Review" and r["asset"] == asset and r["pipeline"] == pipeline]


HOLDS = [("definition", True, None, None), ("value", True, None, None)]


@pytest.mark.parametrize("made_by", MADE_BY)
def test_a_catalog_counts_an_old_review_whichever_version_made_the_snapshot(tmp_path, monkeypatch, scratch_store, made_by):
    paper = _with_a_write_up(tmp_path / "paper")
    for asset in ("claim/curve_slope", "chart/curve", "table/errors"):
        _recorded_before_0_9(paper, asset)
    _snapshot_made_by(made_by, paper, monkeypatch)
    stored = _stored_reviews(scratch_store)
    assert len(stored) == 6 and {r["current"] for r in stored} == {made_by != "0.9.0"}
    # 0.9.0's reason is in the file, and is withdrawn where the file is read
    assert any(BY_0_9_0[:80] in path.read_text(encoding="utf-8") for path in scratch_store.rglob("index.json")) == (made_by == "0.9.0")
    assert not any(key in r for r in stored for key in ("why", "hashed_before"))

    catalog = _catalog(tmp_path / "catalog", scratch_store)
    for asset in ("claim/curve_slope", "chart/curve", "table/errors"):
        assert _in_the_catalog(catalog, f"ann/rates:{asset}") == HOLDS
        page = CliRunner().invoke(main, ["get-docs", f"ann/rates:{asset}", "--catalog", str(catalog / "catalog.toml")], catch_exceptions=False).output
        assert page.count("- ann: approved, 2026-12-14") == 2 and "out of date" not in page and "0.9.0" not in page, page

    # The next snapshot, of other words, is not the one that was approved
    _edit(paper, _body(lambda body: body.replace("positive slope", "steep slope")))
    _commit(paper, "Other words")
    _snapshot_made_by("now", paper, monkeypatch)
    assert [(scope, current) for scope, current, _, _ in _in_the_catalog(catalog, "ann/rates:claim/curve_slope")] == [("definition", False), ("value", False)]
    assert _in_the_catalog(catalog, "ann/rates:chart/curve") == HOLDS


def test_a_stale_review_of_0_9_0s_index_is_not_said_to_be_of_what_is_there(tmp_path):
    """0.9.0 said that nothing it reviewed has changed: true of the definition in its own index, and of no later one."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    typed = hashing.definition_hashes("claim", load_manifest(paper)["claims"]["curve_slope"], paper)[1]
    review = {"scope": "definition", "target_hash": typed, "current": False, "status": "stale", "why": BY_0_9_0, "hashed_before": "0.9.0"}
    from chartbook import snapshot

    review = snapshot._without_a_reason_withdrawn({"kind": "Review", **review})  # as a stored index is read
    then = {"kind": "Claim", "spec_hash": _spec(paper)}
    assert reviews.judged_again(review, {**then, "files": [{"path": "definition.json", "content_hash": typed}]})["current"]
    # Of a record that does not say how the definition was typed, 0.9.0's word is not enough
    now = reviews.judged_again(review, then)
    assert (now["current"], now["why"], now["hashed_before"]) == (False, "its definition changed since", None)
    assert reviews.why_in_short(review) is None


@pytest.mark.parametrize("made_by", ["0.8", "0.9.0"])
def test_the_page_of_a_snapshot_made_by_an_earlier_version_says_of_its_reviews_what_the_catalog_says(tmp_path, made_by):
    """A catalog called a claim reviewed, from the snapshot's record, and the snapshot's own page called the review
    out of date, from a definition hashed again. In a finished snapshot nobody can record it again."""
    from chartbook.identity import VERSION_FILE

    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    typed = hashing.definition_hashes("claim", load_manifest(paper)["claims"]["curve_slope"], paper)[1]
    kept = index.build_index(load_manifest(paper))["records"]
    for record in kept:
        if record["id"] == "ann/rates:claim/curve_slope" and made_by == "0.8":
            record["spec_hash"] = typed  # as the snapshot made with 0.8 has it
        elif record["kind"] == "Review" and made_by == "0.9.0":
            record.update(current=False, status="stale", why=BY_0_9_0, hashed_before="0.9.0")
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
        assert hashing.hash_asset_spec(kind, entry) == hashing.definition_hashes(kind, entry)[1]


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


@pytest.mark.parametrize("named", ["claim/curve_slope", "ann/rates:claim/curve_slope"])
def test_a_git_pin_of_a_claim_reviewed_before_0_9_adopts_the_review(tmp_path, named):
    """Whichever way the owner's file names the claim: alone, or with the pipeline's own ID, which is not its name here."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    path = paper / "reviews" / "curve_slope.toml"
    _write(path, {"review": [{**one, "asset": named} for one in tomli.loads(path.read_text(encoding="utf-8"))["review"]]})
    if _git(paper, "status", "--porcelain"):
        _commit(paper, "The claim, by its whole name")
    report = _report_on(tmp_path / "report", paper)
    assert not lock.pin(report).problems
    assert _findings(report) == []
    # Other words upstream: the pin reads the review of the claim as it was until it moves, and none after
    _edit(paper, _body(lambda body: body.replace("positive slope", "steep slope")))
    _commit(paper, "Other words")
    assert _findings(report) == []
    assert not lock.update(report).problems
    (said,) = _findings(report)
    assert "found 0" in said and "recorded before" not in said
    # and what to type to review it here, last and on a line of its own
    assert said.splitlines()[-2].endswith("To review it here:"), said
    assert said.splitlines()[-1].strip().startswith("chartbook review add rates:claim/curve_slope --scope definition --verdict approved"), said


@pytest.mark.parametrize("made_by", MADE_BY)
def test_a_pinned_snapshot_gives_its_old_reviews_whichever_version_made_it(tmp_path, monkeypatch, scratch_store, made_by):
    """A pin of a model does not hold its definition: the snapshot has it, in its chartbook.toml, and that tells what the review is of."""
    paper = _with_a_write_up(tmp_path / "paper")
    (paper / "net.bin").write_bytes(b"weights")
    _edit(paper, lambda raw: raw.update(models={"net": {"name": "Net", "path": "./net.bin", "docs": "Fitted to a slope of [79 bps](cb:claim/curve_slope#slope)."}}))
    _recorded_before_0_9(paper)
    _recorded_before_0_9(paper, "model/net")
    _recorded_before_0_9(paper, "table/errors")
    _snapshot_made_by(made_by, paper, monkeypatch)
    report = _report_on(tmp_path / "report", paper)
    _edit(report, lambda raw: raw.update(dependencies={"rates": {"id": "ann/rates"}}))
    _edit(report, lambda raw: raw["policy"]["reviews"][0].update(kinds=["claim", "model", "table"]))
    _commit(report, "The report")
    assert not lock.pin(report).problems
    assert _findings(report) == []
    adopted, unread = reviews.adopted_reviews(report, lock.read_lock(report).assets)
    assert not unread and len(adopted) == 6 and {r.hashed_before for r in adopted} == {None}
    assert [r.id for r in adopted] == [r["id"] for r in _stored_reviews(scratch_store)]
    # Whichever version wrote the pin's hash: the definition it holds is the same file
    pinned = lock.read_lock(report).assets
    anew = {**pinned, "rates:claim/curve_slope": {**pinned["rates:claim/curve_slope"], "spec_hash": _spec(paper)}}
    assert all(r.current for r in reviews.adopted_reviews(report, anew)[0] if r.asset == "rates:claim/curve_slope")
    assert [(r.asset, r.status, r.why) for r in adopted if r.scope == "definition" and not r.current] == []

    # The pin moves to other words: the owner's review is of the ones before
    _edit(paper, _body(lambda body: body.replace("positive slope", "steep slope")))
    _commit(paper, "Other words")
    _snapshot_made_by("now", paper, monkeypatch)
    assert not lock.update(report).problems
    (said,) = _findings(report)
    assert "found 0" in said and "recorded before" not in said


@pytest.mark.parametrize("pinned_by", ["0.8", "now"])
def test_a_review_kept_here_of_a_dependencys_claim_counts_when_the_pin_moves_to_the_same_words(tmp_path, monkeypatch, scratch_store, pinned_by):
    """Recorded here with 0.8 of a snapshot of 0.8. The owner's next snapshot, made since, has the same claim under another hash."""
    paper = _project(tmp_path / "paper")
    _snapshot_made_by("0.8", paper, monkeypatch)
    report = _report_on(tmp_path / "report", paper)
    _edit(report, lambda raw: raw.update(dependencies={"rates": {"id": "ann/rates"}}, files={"note": {"name": "Note", "path": "./README.md"}}))
    typed = hashing.definition_hashes("claim", load_manifest(paper)["claims"]["curve_slope"], paper)[1]
    _write(report / "reviews" / "curve_slope.toml", {"review": [
        {"asset": "rates:claim/curve_slope", "target_hash": typed, "scope": "definition", **PERSON, "reviewed_at": "2026-12-14T05:34:17Z"},
    ]})
    _commit(report, "The report")
    assert not lock.pin(report).problems
    assert _findings(report) == []
    _commit(report, "Its pin")
    _snapshot_made_by(pinned_by, report, monkeypatch)

    (paper / "README.md").write_text("# Rates, again\n", encoding="utf-8", newline="\n")
    _commit(paper, "The same claim")
    _snapshot_made_by("now", paper, monkeypatch)
    # A catalog, which has the report's snapshot from before and the claim's from after
    catalog = _catalog(tmp_path / "catalog", scratch_store)
    assert _in_the_catalog(catalog, "ann/rates:claim/curve_slope", "ann/report") == HOLDS[:1]
    assert not lock.update(report).problems
    assert lock.read_lock(report).assets["rates:claim/curve_slope"]["spec_hash"] == _spec(paper) != typed
    assert _findings(report) == []

    _edit(paper, _body(lambda body: body.replace("positive slope", "steep slope")))
    _commit(paper, "Other words")
    _snapshot_made_by("now", paper, monkeypatch)
    assert _in_the_catalog(catalog, "ann/rates:claim/curve_slope", "ann/report") == [("definition", False, "its definition changed since", None)]
    assert not lock.update(report).problems
    assert len(_findings(report)) == 1


def _reviews_of_the_dependency(report: Path, typed: str, content: str) -> None:
    """What 0.8 wrote in the report's own files of a claim of its dependency."""
    said = {"asset": "rates:claim/curve_slope", **PERSON, "reviewed_at": "2026-12-14T05:34:17Z"}
    _write(report / "reviews" / "curve_slope.toml", {"review": [
        {"target_hash": typed, "scope": "definition", **said}, {"target_hash": content, "scope": "value", "spec_hash": typed, **said},
    ]})


@pytest.mark.parametrize("made_by", MADE_BY)
def test_in_a_catalog_an_old_review_of_a_dependency_is_not_of_a_number_typed_since(tmp_path, monkeypatch, scratch_store, made_by):
    """Its author saw 4.26%. It counted for the text that says 4.37%, where the report's snapshot was made since: its record named the
    words alone. The owner's own old review of the same text was out of date beside it."""
    paper = _project(tmp_path / "paper")
    _recorded_before_0_9(paper)
    _snapshot_made_by(made_by, paper, monkeypatch)
    report = _report_on(tmp_path / "report", paper)
    _edit(report, lambda raw: raw.update(dependencies={"rates": {"id": "ann/rates"}}, files={"note": {"name": "Note", "path": "./README.md"}}))
    _commit(report, "The report")
    assert not lock.pin(report).problems
    pinned = lock.read_lock(report).assets["rates:claim/curve_slope"]
    typed = hashing.definition_hashes("claim", load_manifest(paper)["claims"]["curve_slope"], paper)[1]
    _reviews_of_the_dependency(report, typed, pinned["content_hash"])
    _commit(report, "Its pin, and its reviews")
    _snapshot_made_by(made_by, report, monkeypatch)
    # What is stored is what the file says, whoever stores it
    assert {r["target_hash"] if r["scope"] == "definition" else r["spec_hash"] for r in _stored_reviews(scratch_store) if r["pipeline"] == "ann/report"} == {typed}
    catalog = _catalog(tmp_path / "catalog", scratch_store)
    for reviewer in ("ann/rates", "ann/report"):
        assert _in_the_catalog(catalog, "ann/rates:claim/curve_slope", reviewer) == HOLDS

    _refresh(paper)
    _commit(paper, "Refreshed")
    _snapshot_made_by("now", paper, monkeypatch)
    for reviewer in ("ann/rates", "ann/report"):
        assert [(scope, current) for scope, current, _, _ in _in_the_catalog(catalog, "ann/rates:claim/curve_slope", reviewer)] == [("definition", False), ("value", False)]
    # and so it is in the report itself, once its pin moves
    assert not lock.update(report).problems
    assert len(_findings(report)) == 1


@pytest.mark.parametrize("recorded", ["with 0.8", "now"])
def test_in_a_catalog_a_review_counts_beside_a_snapshot_that_0_8_made(tmp_path, monkeypatch, scratch_store, recorded):
    """The report pins the claim from git, which gives it the hash of now, and the only snapshot of the claim has 0.8's: the definition is the same one."""
    paper = _project(tmp_path / "paper")
    _snapshot_made_by("0.8", paper, monkeypatch)
    report = _report_on(tmp_path / "report", paper)
    _edit(report, lambda raw: raw.update(files={"note": {"name": "Note", "path": "./README.md"}}))
    assert not lock.pin(report).problems
    pinned = lock.read_lock(report).assets["rates:claim/curve_slope"]
    typed = hashing.definition_hashes("claim", load_manifest(paper)["claims"]["curve_slope"], paper)[1]
    assert pinned["spec_hash"] == _spec(paper) != typed
    if recorded == "now":
        for scope in ("definition", "value"):
            reviews.add_review(report, "rates:claim/curve_slope", scope=scope, extra_fields=PERSON)
    else:
        _reviews_of_the_dependency(report, typed, pinned["content_hash"])
    _commit(report, "The report")
    _snapshot_made_by("now", report, monkeypatch)
    catalog = _catalog(tmp_path / "catalog", scratch_store)
    assert _in_the_catalog(catalog, "ann/rates:claim/curve_slope", "ann/report") == HOLDS
