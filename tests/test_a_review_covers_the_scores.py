"""A review of a model is of the scores it was given for; a review's line has the mark that fits; and a slip in a review's field is said.

A model scored again (newer test data, a mistake in the scoring mended) has
the same file, and an approval of its old scores went on counting for the
new ones.
"""

from __future__ import annotations

import json
import math

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import audit, check, config, factcheck_xlsx, reviews, tomlfile
from chartbook.cli import main
from chartbook.index import build_index
from chartbook.manifest import load_manifest
from tests.test_lock_by_kind import _git

FEW = {"rmse": 0.214, "mae": 0.171, "n": 5120}


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    return tmp_path.resolve()


@pytest.fixture
def model(work):
    folder = work / "up"
    folder.mkdir()
    _manifest(folder, {
        "project": {"id": "acme/up", "name": "Up", "lock_outputs": False},
        "models": {"net": {"name": "Net", "path": "./net.bin", "metrics_path": "./net.json", "docs": "d"}},
    })
    (folder / "README.md").write_text("# Up\n", encoding="utf-8")
    (folder / "net.bin").write_bytes(b"weights")
    _score(folder, FEW)
    _git(folder, "init", "-q", "-b", "main")
    _commit(folder)
    return folder


def _manifest(folder, table):
    (folder / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")


def _commit(folder):
    _git(folder, "add", "-A")
    _git(folder, "commit", "-q", "-m", "work")


def _score(folder, scores):
    text = scores if isinstance(scores, str) else json.dumps(scores)
    (folder / "net.json").write_text(text, encoding="utf-8", newline="\n")


def _run(folder, *arguments, code=0):
    result = CliRunner().invoke(main, [*arguments, "--project-dir", str(folder)])
    assert result.exit_code == code, result.output
    return result.output


def _add(folder, *said, asset="model/net"):
    return _run(folder, "review", "add", asset, *(part for one in said for part in ("--set", one)))


def _reviews(folder, asset="acme/up:model/net") -> list:
    return [r for r in build_index(load_manifest(folder))["records"] if r["kind"] == "Review" and r["asset"] == asset]


def _without_the_record(folder):
    """The review files as ChartBook 0.8.0 wrote them."""
    for file in (folder / "reviews").glob("*.toml"):
        held = tomlfile.read(file)["review"]
        file.write_text(tomli_w.dumps({"review": [{k: v for k, v in r.items() if k not in ("scores_hash", "scores")} for r in held]}), encoding="utf-8", newline="\n")


def test_a_model_scored_again_puts_its_review_out_of_date_and_says_which_scores(model):
    assert "the file and the scores of acme/up:model/net" in _add(model, "reviewer=ann", "verdict=approved")
    (entry,) = tomlfile.read(model / "reviews" / "net.toml")["review"]
    assert dict(entry["scores"]) == FEW and entry["scores_hash"] == reviews.scores_hash(FEW)
    assert "✓ model/net   numbers reviewed by ann (approved)\n" in _run(model, "audit", "model/net") + "\n"

    _score(model, {"rmse": 0.198, "mae": 0.171, "auc": 0.9})
    (now,) = _reviews(model)
    assert (now["current"], now["status"]) == (False, "stale")
    assert now["why"] == "its scores changed since: rmse was 0.214 and is 0.198; n is gone; auc is new (0.9)"
    said = _run(model, "audit", "model/net")
    assert "! model/net" in said and f"ann (approved) is out of date: {now['why']}" in said
    (held,) = json.loads(_run(model, "audit", "model/net", "--json"))["result"]["assets"][0]["own_reviews"]["stale_value"]
    assert held["why"] == now["why"] and held["scores"] == FEW and held["note"] is None


@pytest.mark.parametrize(("then", "now"), [
    ('{"a": 0.50, "n": 5120}', '{\n  "n": 5120.0,\n  "a": 5e-1}'),
    ('{"a": NaN, "b": Infinity}', '{"b": Infinity, "a": NaN}'),
    ('{"a": NaN}', '{"a": "NaN"}'),  # as a snapshot's record keeps it
    ('{"a": -0.0}', '{"a": 0}'),
    ('{"a": 12345678901234567890}', '{"a":12345678901234567890 }'),
    ("{}", "{}"),
])
def test_scores_written_another_way_change_nothing(model, then, now):
    _score(model, then)
    _add(model, "reviewer=ann", "verdict=approved")
    _score(model, now)
    assert [r["current"] for r in _reviews(model)] == [True]


@pytest.mark.parametrize(("then", "now", "said"), [
    ('{"a": true}', '{"a": 1}', "a was true and is 1"),
    ('{"a": 1}', '{"a": "1"}', "its scores changed since"),
    ('{"a": NaN}', '{"a": 0.2}', "a was NaN and is 0.2"),
    ('{"a": 0.21400000000000002}', '{"a": 0.214}', "a was 0.21400000000000002 and is 0.214"),
    ('{"a": "good"}', '{"a": "bad"}', "a was good and is bad"),
    ("{}", '{"a": 1}', "a is new (1)"),
    (json.dumps({"a": "x" * 50}), json.dumps({"a": "x" * 51}), "a is another"),
    ('{"a": 9007199254740993}', '{"a": 9007199254740992}', "a was 9007199254740993 and is 9007199254740992"),
])
def test_other_scores_are_said(model, then, now, said):
    _score(model, then)
    _add(model, "reviewer=ann", "verdict=approved")
    _score(model, now)
    (review,) = _reviews(model)
    assert not review["current"] and said in review["why"]


def test_scores_that_are_not_there_now_are_not_vouched_for(model):
    _add(model, "reviewer=ann", "verdict=approved")
    (model / "net.json").unlink()
    (review,) = _reviews(model)
    assert not review["current"] and review["why"] == "its scores are not there now"


def test_many_scores_are_kept_as_a_hash_and_the_review_file_stays_small(model):
    _score(model, {f"score_{i}": i / 7 for i in range(20_000)})
    _add(model, "reviewer=ann", "verdict=approved")
    assert (model / "reviews" / "net.toml").stat().st_size < 1000 and _reviews(model)[0]["current"]
    _score(model, {f"score_{i}": i / 7 for i in range(19_999)})
    assert _reviews(model)[0]["why"] == "its scores changed since"
    _score(model, '{"odd": "\\ud800", "line": "a\\nb\\"\\u0001"}')  # half of a character, which no TOML file holds
    _add(model, "reviewer=ann", "verdict=approved")
    assert _reviews(model)[-1]["current"] and "scores" not in _reviews(model)[-1]


def test_names_and_texts_of_any_kind_are_read_back(model):
    odd = {"a.b c": 1, "": 2, "é\n": 'x"y\\', "true": True, "x" * 90: "y" * 200}
    _score(model, odd)
    _add(model, "reviewer=ann", "verdict=approved")
    assert _reviews(model)[0]["scores"] == odd and _reviews(model)[0]["current"]


def test_a_review_of_0_8_0_stays_current_and_the_audit_says_what_it_lacks(model):
    _add(model, "reviewer=ann", "verdict=approved")
    _without_the_record(model)
    _score(model, {"rmse": 0.1})
    (review,) = _reviews(model)
    assert review["current"] and review["note"] == reviews.NO_SCORES_RECORDED
    assert "✓ model/net   numbers reviewed by ann (approved, no record of its scores)" in _run(model, "audit", "model/net")
    (model / "chartbook.toml").write_text((model / "chartbook.toml").read_text(encoding="utf-8").replace('metrics_path = "./net.json"\n', ""), encoding="utf-8")
    assert "note" not in _reviews(model)[0]  # a model with no scores lacks nothing


def test_an_older_word_does_not_come_back_when_the_scores_change(model):
    """Approved with no record of the scores, then rejected with one: scored again, the rejection is out of date, and the approval counted once more."""
    _add(model, "reviewer=ann", "verdict=approved", "reviewed_at=2026-12-01T10:00:00Z")
    _without_the_record(model)
    _add(model, "reviewer=Ann", "verdict=rejected", "reviewed_at=2026-12-02T10:00:00Z")
    assert [r["current"] for r in _reviews(model)] == [True, True]
    _score(model, {"rmse": 0.1})
    assert [r["current"] for r in _reviews(model)] == [False, False]
    rule = {"reviews": [{"kinds": ["model"], "match": {"verdict": "approved"}}]}
    (found,) = audit.evaluate_review_policies(build_index(load_manifest(model))["records"], rule)
    assert "found 0" in found.message


def test_the_policy_says_that_the_scores_are_others(model):
    raw = tomlfile.read(model / "chartbook.toml")
    raw["policy"] = {"reviews": [{"kinds": ["model"], "match": {"verdict": "approved"}}]}
    _manifest(model, raw)
    _add(model, "reviewer=ann", "verdict=approved")
    _run(model, "run", "--check")
    _score(model, {**FEW, "mae": 0.2})
    said = " ".join(_run(model, "run", "--check", code=1).split())
    assert "The review by ann (approved) is out of date: its scores changed since: mae was 0.171 and is 0.2." in said


def test_a_definition_review_and_one_of_another_kind_are_not_concerned(model):
    _run(model, "review", "add", "model/net", "--scope", "definition", "--set", "reviewer=ann")
    _score(model, {"rmse": 0.1})
    (review,) = _reviews(model)
    assert review["current"] and "scores_hash" not in review and "note" not in review


def test_scores_of_the_reviewers_own_are_a_field_as_before(model):
    file = model / "reviews" / "mine.toml"
    file.parent.mkdir()
    target = next(r for r in build_index(load_manifest(model))["records"] if r["kind"] == "Model")["content_hash"]
    file.write_text(f'[[review]]\nasset = "model/net"\ntarget_hash = "{target}"\nscores = {{ clarity = 4 }}\n', encoding="utf-8")
    (review,) = _reviews(model)
    assert review["fields"] == {"scores": {"clarity": 4}} and review["current"]
    result = CliRunner().invoke(main, ["review", "add", "model/net", "--set", "scores=4", "--project-dir", str(model)])
    assert result.exit_code == 1 and "records its scores there" in " ".join(result.output.split())


def test_in_a_dependency_and_in_a_catalog_the_scores_are_those_of_the_snapshot(model, work):
    """The scores the snapshot holds decide: in the lockfile's record of it, in a review adopted from it, and on a catalog's page."""
    _score(model, '{"rmse": NaN, "n": 12345678901234567890}')
    _add(model, "reviewer=ann", "verdict=approved")
    _commit(model)
    snapshot = ["snapshot", "--as-is", "--no-gc-reminder"]
    _run(model, *snapshot)
    down = work / "down"
    down.mkdir()
    _manifest(down, {
        "project": {"id": "acme/down", "name": "Down"}, "dependencies": {"up": {"id": "acme/up"}},
        "policy": {"dependencies": {"reviews": "adopt"}, "reviews": [{"kinds": ["model"], "min_count": 2, "match": {"verdict": "approved"}}]},
    })
    (down / "README.md").write_text("# Down\n", encoding="utf-8")
    _git(down, "init", "-q", "-b", "main")
    _run(down, "lock", "inputs")
    _add(down, "reviewer=bob", "verdict=approved", asset="up:model/net")

    def found():
        manifest = load_manifest(down)
        return [p.message for p in check.check_reviews_and_verifiers(manifest, down)]

    assert found() == []
    # Scored again upstream, with the file as it was and no new review: both are out of date once the pin moves
    _score(model, '{"rmse": 0.3, "n": 12345678901234567890}')
    _commit(model)
    _run(model, *snapshot)
    assert found() == []
    _run(down, "lock", "inputs", "--update")
    (said,) = found()
    assert "found 0" in said and "rmse was NaN and is 0.3" in said

    manifest = {"project": {"type": "catalog", "id": "c"}}
    catalog = work / "catalog"
    catalog.mkdir()
    (catalog / "catalog.toml").write_text(f'[project]\nname = "C"\n[stores]\nmine = {json.dumps(str(work / "store"))}\n', encoding="utf-8")
    manifest = load_manifest(catalog)
    (hub,) = [r for r in build_index(manifest)["records"] if r["kind"] == "Review" and r["asset"] == "acme/up:model/net"]
    assert not hub["current"] and hub["why"] == "its scores changed since: rmse was NaN and is 0.3"
    page = CliRunner().invoke(main, ["get-docs", "acme/up:model/net", "--catalog", str(catalog / "catalog.toml")])
    assert "- ann: approved, 20" in page.output and "out of date: its scores changed since: rmse was NaN and is 0.3" in page.output, page.output


def test_the_pages_say_why(model):
    from chartbook.writers.sphinx import SphinxWriter

    _add(model, "reviewer=ann", "verdict=approved")
    _score(model, {**FEW, "n": 5121})
    index = build_index(load_manifest(model))
    record = next(r for r in index["records"] if r["kind"] == "Model")
    section = SphinxWriter(index, theme="pipeline").reviews_section(record)
    assert "stale" in section and "its scores changed since" in section and "5121" in section


# --- The mark on a line, and a name beside a rejection -----------------------------


@pytest.mark.parametrize(("verdict", "mark"), [
    ("approved", "✓"), ("replicated", "✓"), ("looked at it", "✓"), ("changes_requested", "!"), ("rejected", "!"), ("Not approved", "!"), ("approved with changes", "!"),
])
def test_a_line_whose_last_word_is_no_approval_has_no_check_mark(model, verdict, mark):
    _add(model, "reviewer=ann", "verdict=approved", "reviewed_at=2026-12-01T10:00:00Z")
    _add(model, "reviewer=ann", f"verdict={verdict}", "reviewed_at=2026-12-02T10:00:00Z")
    said = _run(model, "audit", "model/net")
    assert f"  {mark} model/net " in said and f"ann ({verdict})" in said


def test_the_workbook_says_what_a_reviewer_concluded(model):
    _add(model, "reviewer=ann", "verdict=rejected")
    own = audit.audit_assets(model, target="model/net").to_dict()["assets"][0]["own_reviews"]
    assert factcheck_xlsx._format_reviews(own) == "val: ann (rejected)"
    _score(model, {"rmse": 9})
    own = audit.audit_assets(model, target="model/net").to_dict()["assets"][0]["own_reviews"]
    assert factcheck_xlsx._format_reviews(own) == "val: out of date, ann (rejected)"


# --- A field that nothing reads -----------------------------------------------------


@pytest.mark.parametrize(("fields", "said"), [
    ({"status": "approved"}, 'status = "approved" is not read as a verdict'), ({"decision": "Rejected"}, "Did you mean 'verdict'?"),
    ({"approved": True}, "approved = true is not read as a verdict"), ({"verdit": "approved"}, "'verdit' is not read by ChartBook. Did you mean 'verdict'?"),
    ({"verdict": "approved", "reviewd_at": "2026-12-01"}, "Did you mean 'reviewed_at'?"), ({"verdict": "approved", "reviewr": "ann"}, "Did you mean 'reviewer'?"),
])
def test_a_slip_in_a_review_is_said(model, fields, said):
    _add(model, "reviewer=ann", "verdict=approved")
    file = model / "reviews" / "net.toml"
    entry = {k: v for k, v in tomlfile.read(file)["review"][0].items() if k not in ("reviewer", "verdict", "reviewed_at")}
    file.write_text(tomli_w.dumps({"review": [{**entry, **fields}]}), encoding="utf-8", newline="\n")
    printed = " ".join(_run(model, "run", "--check").split())
    assert said in printed and printed.count("reviews/net.toml: review[0]") == 1


@pytest.mark.parametrize("fields", [
    {"verdict": "approved", "status": "approved"}, {"status": "draft"}, {"notes": "ok"}, {"methods": "passed"}, {"score": 95}, {"note": "x"},
    {"reviewer_name": "Ann"}, {"ticket": "A-1"}, {"reviewed_by": "ann", "verdict": "ok"}, {"comment": "approved"}, {"version": 2},
])
def test_a_field_of_the_reviewers_own_is_not_said(fields):
    assert reviews.misspelled(fields) == []


def test_review_add_says_a_slip_too_and_writes_the_review(model):
    said = " ".join(_add(model, "reviewer=ann", "status=approved").split())
    assert "Warning: status = \"approved\" is not read as a verdict" in said and "Added a review" in said


def test_a_policy_says_that_a_review_has_no_verdict(model):
    _add(model, "reviewer=ann")
    rule = {"reviews": [{"kinds": ["model"], "match": {"verdict": "approved"}}]}
    (found,) = audit.evaluate_review_policies(build_index(load_manifest(model))["records"], rule)
    assert "The review by ann has no `verdict`." in found.message


def test_the_hash_of_scores_is_one_on_every_computer():
    """It is written into a file that others read: another way of counting it would put every review out of date."""
    assert reviews.scores_hash({}) == reviews.scores_hash(None) == "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert reviews.scores_hash({"b": 0.1, "a": math.nan, "c": True, "d": 2.0, "é": "x"}) == "sha256:a6e1d09fb555dc22c999c0367a3ecb845a76873ad6d21e849a434d74ecb15b98"


def test_a_diff_of_two_indexes_does_not_call_the_words_a_declaration(model):
    from chartbook.indexdiff import diff

    _add(model, "reviewer=ann", "verdict=approved")
    before = build_index(load_manifest(model))
    _score(model, {"rmse": 9})
    (said,) = ["; ".join(one.words) for one in diff(before, build_index(load_manifest(model))).changed if one.kind == "Review"]
    assert said == "review became historical"


# --- What the audit says of a model whose reviews are several ------------------------


def test_a_review_of_the_whole_dependency_is_of_the_scores_in_its_snapshot(model, work):
    """Scored again upstream and reviewed whole since: the model's line has the check mark, as any other asset's has."""
    snapshot = ["snapshot", "--as-is", "--no-gc-reminder"]
    _run(model, *snapshot)
    down = work / "down"
    down.mkdir()
    _manifest(down, {"project": {"id": "acme/down", "name": "Down"}, "dependencies": {"up": {"id": "acme/up"}}})
    (down / "README.md").write_text("# Down\n", encoding="utf-8")
    _git(down, "init", "-q", "-b", "main")
    _run(down, "lock", "inputs")
    _add(down, "reviewer=bob", "verdict=approved", asset="up:model/net")
    _score(model, {**FEW, "rmse": 0.3})
    _commit(model)
    _run(model, *snapshot)
    _run(down, "lock", "inputs", "--update")
    assert "  ! up:model/net   the review by bob (approved) is out of date: its scores changed since: rmse was 0.214 and is 0.3\n" in _run(down, "audit", "up:model/net")
    _run(down, "review", "add", "up", "--set", "reviewer=desk", "--set", "verdict=approved")
    said = _run(down, "audit", "up:model/net")
    assert "  ✓ up:model/net   numbers reviewed by desk (approved); definition reviewed by desk (approved)\n" in said and "out of date" not in said


def test_the_audit_says_once_that_a_reviewers_word_is_out_of_date(model):
    """Approved with no record of the scores, then again with one, then scored again: one line, of the scores."""
    _add(model, "reviewer=ann", "verdict=approved", "reviewed_at=2026-12-01T10:00:00Z")
    _without_the_record(model)
    _add(model, "reviewer=ann", "verdict=approved", "reviewed_at=2026-12-02T10:00:00Z")
    _score(model, {**FEW, "rmse": 0.3})
    said = _run(model, "audit", "model/net")
    assert "  ! model/net   the review by ann (approved) is out of date: its scores changed since: rmse was 0.214 and is 0.3\n" in said
    assert said.count("out of date") == 1 and reviews.SCORES_REVIEWED_SINCE not in said, said
