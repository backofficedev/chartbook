"""Which of a person's reviews is their last word: no approval may stand where it was a rejection, whatever the times say or leave out."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from chartbook import audit, reviews

A, B = "./reviews/a.toml", "./reviews/b.toml"


def _said(*written):
    """Records of one person's reviews of one claim, in the order of their files: ``(verdict, reviewed_at or None, file)``."""
    return [
        {"kind": "Review", "id": f"r{i}", "asset": "acme/w:claim/n", "scope": "value", "current": True, "source_path": file,
         "fields": {"reviewer": "maya", "verdict": verdict, **({"reviewed_at": at} if at else {})}}
        for i, (verdict, at, file) in enumerate(written)
    ]


def _last(revs) -> str:
    """The last word, which the site's page, an audit's line and a policy all have to agree on."""
    top = reviews.newest_first(revs)[0]["fields"]["verdict"]
    (named,) = audit._by_reviewer(revs)
    assert named["fields"]["verdict"] == top
    assert {r["fields"]["verdict"] for r in audit._without_withdrawn(revs)} == {top}
    return top


YES, NO = "approved", "rejected"


@pytest.mark.parametrize("written", [
    # below an approval, with no time, or one that cannot be read
    [(YES, "2026-12-01T10:00:00Z", A), (NO, None, A)],
    [(YES, "2026-12-01T10:00:00Z", A), (NO, "last Tuesday", A)],
    # the day alone, where it is the next day already in UTC: an evening in America
    [(YES, "2026-12-02T01:00:00Z", A), (NO, "2026-12-01", A)],
    # a time with no zone: 19:30 in Chicago is after 01:00Z
    [(YES, "2026-12-02T01:00:00Z", A), (NO, "2026-12-01T19:30:00", A)],
    # approved at 19:30 in Tokyo, which is 10:30Z, and taken back ten minutes later
    [(YES, "2026-12-01T19:30:00", A), (NO, "2026-12-01T10:40:00Z", A)],
    # one second, and other zones
    [(YES, "2026-12-01T10:00:00Z", A), (NO, "2026-12-01T10:00:00Z", A)],
    [(YES, "2026-12-01T11:00:00+05:00", A), (NO, "2026-12-01T06:30:00Z", A)],
    [(NO, "2026-12-01T06:30:00Z", A), (YES, "2026-12-01T11:00:00+05:00", A)],
    # in two files nothing says which was first: a doubt is no approval
    [(YES, "2026-12-01T10:00:00Z", A), (NO, None, B)],
    [(NO, None, A), (YES, "2026-12-01T10:00:00Z", B)],
    [(NO, "2026-12-01", A), (YES, "2026-12-01T10:00:00Z", B)],
    [(NO, "2026-12-01T10:00:00Z", A), (YES, "2026-12-01T10:00:00Z", B)],
    [(YES, None, A), (NO, "2026-12-01T10:00:00Z", B)],
    [(NO, "2026-12-01T10:00:00Z", A), (YES, None, B)],
    # a merge put the older approval last
    [(NO, "2026-12-03T10:00:00Z", A), (YES, "2026-12-01T10:00:00Z", A)],
])
def test_a_rejection_is_the_last_word(written):
    assert _last(_said(*written)) == NO


@pytest.mark.parametrize("written", [
    [(NO, "2026-12-01T10:00:00Z", A), (YES, None, A)],
    [(NO, None, A), (YES, None, A)],
    [(NO, None, A), (YES, "2026-12-01T10:00:00Z", A)],
    [(NO, "2026-12-01", A), (YES, "2026-12-01", A)],
    [(NO, "2026-12-01", A), (YES, "2026-12-01T10:00:00", A)],
    [(NO, "2026-12-01T10:00:00Z", A), (YES, "2026-12-01T10:00:00Z", A)],
    [(NO, "2026-12-02T01:00:00Z", A), (YES, "2026-12-01", A)],
    [(NO, "2026-12-01", A), (YES, "2026-12-03T10:00:00Z", B)],
    [(NO, "2026-12-01T10:00:00.2Z", A), (YES, "2026-12-01T10:00:00.31Z", B)],
    [(NO, "2026-12-01T10:00:00Z", B), (YES, "2026-12-01T10:00:01Z", A)],
])
def test_an_approval_after_a_rejection_stands(written):
    assert _last(_said(*written)) == YES


def test_a_time_with_no_zone_is_not_said_to_be_utc():
    import datetime as dt

    assert reviews.normalize_review_value(dt.datetime(2026, 12, 1, 19, 30)) == "2026-12-01T19:30:00"
    assert reviews.normalize_review_value(dt.datetime(2026, 12, 1, 19, 30, tzinfo=dt.timezone(dt.timedelta(hours=-6)))) == "2026-12-02T01:30:00Z"


def test_python_and_the_site_know_an_approval_by_the_same_words():
    words = (Path(__file__).parents[1] / "web" / "src" / "snapshotWords.ts").read_text(encoding="utf-8")
    assert f"const APPROVES = /{reviews._APPROVES}/;" in words
    assert all(map(reviews.approves, ["Approved", "signed-off", "LGTM", "approved with thanks"]))
    assert not any(map(reviews.approves, ["rejected", "not approved", "approved with changes", "approved_with_comments", "", None, 3]))


def test_an_approval_given_again_after_a_merge_put_the_old_one_last_is_written(tmp_path):
    (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/w"\n[claims.n]\nbody = "[1](#n)"\ndata = { n = 1 }\n', encoding="utf-8")
    said = {"reviewer": "maya", "verdict": YES}
    reviews.add_review(tmp_path, "claim/n", scope="text", extra_fields={**said, "verdict": NO, "reviewed_at": "2026-12-03T10:00:00Z"})
    reviews.add_review(tmp_path, "claim/n", scope="text", extra_fields={**said, "reviewed_at": "2026-12-01T10:00:00Z"})
    assert not reviews.add_review(tmp_path, "claim/n", scope="text", extra_fields=said).already
    assert reviews.add_review(tmp_path, "claim/n", scope="text", extra_fields=said).already
    assert len(re.findall(r"\[\[review]]", (tmp_path / "reviews" / "n.toml").read_text(encoding="utf-8"))) == 3
