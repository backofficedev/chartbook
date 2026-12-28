"""Between a number and what is said of it: how a site writes it, and whether a review still stands for it."""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import audit, claims, index, reviews
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.units import check_prose_match
from chartbook.writers.react import _typed
from chartbook.writers.values import fmt_num, part_title, value_row
from tests.test_claims_lock import _commit, _git, _write_toml


def _project(folder: Path, **sections) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    _write_toml(folder / "chartbook.toml", {"project": {"id": "acme/rates"}, **sections})
    (folder / "README.md").write_text("# Rates\n", encoding="utf-8")
    return folder


def _write_reviews(folder: Path, *entries: str) -> None:
    built = index.build_index(load_manifest(folder))
    record = next(r for r in built["records"] if r["id"] == "acme/rates:claim/n")
    (folder / "reviews").mkdir(exist_ok=True)
    text = "".join(f'[[review]]\nasset = "claim/n"\ntarget_hash = "{record["content_hash"]}"\nreviewer = "maya"\n{e}\n' for e in entries)
    (folder / "reviews" / "n.toml").write_text(text, encoding="utf-8")


RULE = {"reviews": [{"kinds": ["claim"], "scope": "value", "match": {"verdict": "approved"}}]}
CLAIM = {"n": {"body": "N is [600](#n).", "data": {"n": 600}}}


# How a number is written -----------------------------------------------------------------------


def test_a_year_or_a_code_is_no_amount_on_any_site():
    assert [fmt_num(2012), fmt_num(60601), fmt_num(2012.0), fmt_num(1234567, True)] == ["2012", "60601", "2012", "1,234,567"]
    row = value_row("sales", {"value": 1234567, "unit": "USD", "n": 5400, "se": 45000})
    assert row["value"] == "1,234,567" and row["details"] == ["SE 45,000", "n = 5,400"]
    table = {"key_cols": ["k"], "columns": ["k", "year", "gdp"], "units": {"gdp": "USD"}, "rows": [{"k": "a", "year": 2012, "gdp": 27000}]}
    assert part_title({"table": table}, "a/year") == "a/year = 2012"
    assert part_title({"table": table}, "a/gdp") == "a/gdp = 27,000 USD"
    assert part_title({"values": {"year": 2012, "n": {"value": 1500, "unit": "count", "se": 1200}}}, "n/se") == "n/se = se 1,200 count"


@pytest.mark.parametrize("big", [2**53 + 1, 12345678901234567890, -(2**60 + 1)])
def test_a_whole_number_a_browser_cannot_hold_reaches_the_page_with_all_its_digits(big):
    """JavaScript read 12345678901234567890 as 12345678901234567000, and the claim's page showed that."""
    view = _typed({
        "kind": "Claim", "values": {"n": big, "v": {"values": [big, 1]}, "g": {"e": {"value": big, "unit": "count"}}},
        "table": {"rows": [{"k": "a", "id": big}]}, "metrics": {"seed": big, "rmse": 0.5, "n": 3},
    })
    assert view["values"] == {"n": str(big), "v": {"values": [str(big), 1]}, "g": {"e": {"value": str(big), "unit": "count"}}}
    assert view["table"]["rows"] == [{"k": "a", "id": str(big)}]
    assert view["metrics"] == {"seed": str(big), "rmse": 0.5, "n": 3}


# A link's scale --------------------------------------------------------------------------------


def test_scale_counts_for_a_value_whose_unit_is_a_label():
    """`?scale=100` was taken, and not used: 0.42 passed for 42 there, and 42 did not."""
    asked = {"stored_unit": "share of firms", "query": {"scale": "100"}}
    assert check_prose_match(0.42, "42", **asked).ok
    assert not check_prose_match(0.42, "0.42", **asked).ok
    assert not check_prose_match(0.42, "42", stored_unit="decimal", query={"scale": "100"}).ok  # that is ?as=pct


def test_a_fraction_is_refused_in_words_that_help():
    said = check_prose_match(0.5, "1/2").message
    assert "0.5" in said and "Unit string" not in said


# Whose word a review is ------------------------------------------------------------------------


@pytest.mark.parametrize("later", ['verdict = "rejected"', 'verdict = "rejected"\nreviewed_at = 2026-12-01'])
def test_a_rejection_written_by_hand_below_an_approval_takes_it_back(tmp_path, later):
    """With no time of its own, or the day alone, it was read as the older of the two, and the policy passed."""
    folder = _project(tmp_path / "rates", claims=CLAIM, policy=RULE)
    _write_reviews(folder, 'verdict = "approved"\nreviewed_at = 2026-12-01T10:00:00Z')
    assert audit.audit_claims(folder).ok
    _write_reviews(folder, 'verdict = "approved"\nreviewed_at = 2026-12-01T10:00:00Z', later)
    report = audit.audit_claims(folder)
    assert not report.ok and "found 0" in report.policy_violations[0].message
    assert "maya (rejected)" in audit.format_audit_report(report)


def test_the_order_reviews_were_said_in():
    def review(at=None, file="./reviews/a.toml"):
        return {"source_path": file, "fields": {} if at is None else {"reviewed_at": at}}

    # by the moment, whatever its zone; one with no time, or none that can be read, after the one above it
    said = [review("2026-12-01T10:00:00Z"), review("2026-12-01T11:00:00+05:00"), review(), review("soon"), review("2026-12-01T06:30:00Z", "./reviews/b.toml")]
    assert reviews.newest_first(said) == [said[0], said[4], said[3], said[2], said[1]]
    # a day alone is after what is above it of that day, and before the next day
    said = [review("2026-12-01T10:00:00Z"), review("2026-12-01"), review("2026-12-02T00:00:01Z")]
    assert reviews.newest_first(said) == [said[2], said[1], said[0]]


def test_an_audit_says_which_review_is_out_of_date_and_what_changed(tmp_path):
    """A definition's review whose text had changed was said to be none: `not reviewed`."""
    folder = _project(tmp_path / "rates", claims=CLAIM)
    reviews.add_review(folder, "claim/n", scope="definition", extra_fields={"reviewer": "maya", "verdict": "approved"})
    changed = {"n": {**CLAIM["n"], "body": "N was [600](#n)."}}
    _project(folder, claims=changed)
    said = audit.format_audit_report(audit.audit_claims(folder))
    assert "the review of its definition is out of date: it changed since" in said and "not reviewed" not in said


def test_the_audit_counts_the_papers_citations_of_a_dependency_too(tmp_path):
    up = _project(tmp_path / "up", claims=CLAIM)
    _git(up, "init", "--quiet", "-b", "main")
    _commit(up, "init")
    down = tmp_path / "down"
    down.mkdir()
    _write_toml(down / "chartbook.toml", {
        "project": {"id": "acme/paper", "tex_files": ["./main.tex"]},
        "dependencies": {"acme/rates": {"git": up.as_uri(), "mode": "results"}},
        "claims": {"m": {"body": "M is [1](#m).", "data": {"m": 1}}},
    })
    (down / "main.tex").write_text(r"\cbcheck{600}{acme/rates:claim/n\#n} \cbcheck{1}{claim/m\#m}", encoding="utf-8")
    pinned = CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(down)])
    assert pinned.exit_code == 0, pinned.output
    said = audit.format_audit_report(audit.audit_claims(down))
    assert "2 \\cbcheck citations" in said


def test_a_claim_drawn_in_a_note_has_the_values_its_page_has(tmp_path):
    """Sphinx and MkDocs wrote them another way in a note: 1.5e300 by 301 digits, no standard error, a vector as JSON."""
    from chartbook.writers.sphinx import SphinxWriter

    data = {
        "huge": 1.5e300, "year": 2012, "gdp": {"value": -1250000000.0, "unit": "USD"},
        "beta": {"value": 0.42, "se": 0.08, "unit": "decimal"}, "lab": {"values": {"a": 1.0, "b": -2e-9}, "unit": "bps"},
    }
    folder = _project(tmp_path / "rates", claims={"n": {"body": "Words.", "data": data}})
    built = index.build_index(load_manifest(folder))
    record = next(r for r in built["records"] if r["id"] == "acme/rates:claim/n")
    drawn = SphinxWriter(built, theme="pipeline").drawn_html(record, "cb")
    for said in ("<td>1.5e+300</td>", "<td>2012</td>", "-1,250,000,000 USD", "0.42 decimal · SE 0.08", "a: 1, b: -2.000e-9 bps"):
        assert said in drawn, (said, drawn)


# A paper's citations ---------------------------------------------------------------------------


@pytest.mark.parametrize("own", [
    r"\newcommand{\chk}[2]{\cbcheck{#1}{claim/n\##2}}", r"\newcommand\chk[2]{\cbcheck {#1}{claim/n\##2}}",
    r"\def\chk#1#2{\cbcheck{#1}{claim/n\##2}}", r"\NewDocumentCommand{\chk}{m m}{\cbcheck{#1}{claim/n\##2}}", r"\let\chk\cbcheck", r"\let\chk=\cbcheck",
])
def test_a_macro_of_the_papers_own_round_cbcheck_is_said_to_be_unchecked(tmp_path, own):
    """Its numbers were passed by without a word, and the check said OK."""
    folder = _project(tmp_path / "rates", claims=CLAIM)
    paper = folder / "main.tex"
    paper.write_text(own + "\n" + r"\chk{999}{n} \cbcheck{600}{claim/n\#n}", encoding="utf-8")
    result = CliRunner().invoke(main, ["claims", "check-tex", str(paper), "--project-dir", str(folder)])
    assert result.exit_code == 0 and "\\chk" in result.output and "no number given to it is checked" in " ".join(result.output.split())


def test_cbchecks_own_definitions_are_no_macro_round_it(tmp_path):
    folder = _project(tmp_path / "rates", claims={"n": {"body": "Words.", "data": {"n": {"value": 600, "unit": "bps"}}}})
    exported = CliRunner().invoke(main, ["export", "tex", str(folder / "values.tex"), "--project-dir", str(folder)])
    assert exported.exit_code == 0, exported.output
    paper = folder / "main.tex"
    paper.write_text("\\input{values.tex}\n\\providecommand{\\cbcheck}[2]{#1}\n\\renewcommand\\cbcheck[2]{#1}\n\\cbcheck{6}{claim/n\\#n?as=pct\\&tol=1}", encoding="utf-8")
    notes: list = []
    (result,) = claims.check_tex_files([paper], folder, notes=notes)
    assert notes == [] and result.ok, result.message  # and \\& in a reference is &, as \\# is #
