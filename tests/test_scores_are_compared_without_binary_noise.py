"""A model's scores are compared without the binary noise they were computed with.

``0.1 + 0.2`` is ``0.30000000000000004``. A model approved with ``rmse =
0.3`` and scored again by a sum added up in another order had its review
out of date, "its scores changed since", and a comparison of two snapshots
said "scores changed". A score with a fraction is compared, and hashed, at
12 significant digits. No digit of a whole number is dropped, and a text
is the text it is.
"""

from __future__ import annotations

import json
import subprocess

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, indexdiff, reviews
from chartbook.cli import main
from chartbook.index import build_index
from chartbook.manifest import load_manifest

NOISE = 0.1 + 0.2
assert repr(NOISE) == "0.30000000000000004"


@pytest.mark.parametrize(("one", "other"), [
    (0.3, NOISE), (3.0, 2.9999999999999996), (3, 2.9999999999999996), (1e-20, 1.0000000000000002e-20), (-0.3, -NOISE),
    (99999999999.99999, 100000000000), (0.5, 0.50), (5120, 5120.0), ([0.3, 1], [NOISE, 1.0]), ({"by_fold": {"a": 0.3}}, {"by_fold": {"a": NOISE}}),
    (1 / 3, 0.333333333333), (float("nan"), "NaN"),
])
def test_binary_noise_is_no_other_score(one, other):
    assert reviews._score_said(one) == reviews._score_said(other)
    assert reviews.scores_hash({"rmse": one}) == reviews.scores_hash({"rmse": other})
    assert reviews.same_scores({"rmse": one}, {"rmse": other})
    assert not reviews._scores_changed({"rmse": one}, {"rmse": other})


@pytest.mark.parametrize(("one", "other"), [
    (0.3, 0.30000000001), (0.123456789012, 0.123456789013), (1234567890123456, 1234567890123457), (1234567890123456.0, 1234567890123458.0),
    (9007199254740993, 9007199254740992), (123456789012.5, 123456789012.25), (0.3, "0.3"), ("0.30000000000000004", "0.3"), (1, True), (0.3, -0.3),
    (1e-20, 1.1e-20), (5120, 5121), ([0.3], [0.31]),
])
def test_a_real_digit_is_never_dropped(one, other):
    assert reviews._score_said(one) != reviews._score_said(other)
    assert reviews.scores_hash({"rmse": one}) != reviews.scores_hash({"rmse": other})
    assert not reviews.same_scores({"rmse": one}, {"rmse": other})
    if not isinstance(one, str) and not isinstance(other, str):  # a number a catalog holds as text is said as the number it is
        assert reviews._scores_changed({"rmse": one}, {"rmse": other})


def test_a_whole_number_is_said_with_every_digit():
    assert reviews._score_said(1234567890123456) == reviews._score_said(1234567890123456.0) == "1234567890123456"
    assert reviews._score_said(12345678901234567890) == "12345678901234567890"
    assert reviews._score_said(123456789012.5) == "123456789012.5"  # its whole part has 12 digits: none of them is rounded away


@pytest.fixture
def model(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    folder = tmp_path.resolve() / "up"
    folder.mkdir()
    (folder / "chartbook.toml").write_text(tomli_w.dumps({
        "project": {"id": "acme/up", "name": "Up", "lock_outputs": False},
        "models": {"net": {"name": "Net", "path": "./net.bin", "metrics_path": "./net.json", "docs": "d"}},
        "policy": {"reviews": [{"label": "The model is approved", "kinds": ["model"], "scope": "value"}]},
    }), encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# Up\n", encoding="utf-8")
    (folder / "net.bin").write_bytes(b"weights")
    _score(folder, {"rmse": 0.3, "n": 5120})
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "work"]):
        subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *args], cwd=folder, check=True, capture_output=True)
    return folder


def _score(folder, scores):
    (folder / "net.json").write_text(json.dumps(scores), encoding="utf-8", newline="\n")


def _run(folder, *arguments, code=0):
    result = CliRunner().invoke(main, [*arguments, "--project-dir", str(folder)])
    assert result.exit_code == code, result.output
    return result.output


def _review(folder) -> dict:
    (review,) = [r for r in build_index(load_manifest(folder))["records"] if r["kind"] == "Review"]
    return review


def test_a_model_scored_again_with_binary_noise_keeps_its_review(model):
    _run(model, "review", "add", "model/net", "--verdict", "approved", "--set", "reviewer=ann")
    hashed = _review(model)["scores_hash"]
    _score(model, {"rmse": NOISE, "n": 5120.0})
    review = _review(model)
    assert review["current"] and "why" not in review and review["scores_hash"] == hashed == reviews.scores_hash({"rmse": NOISE, "n": 5120})
    assert "  ✓ model/net" in _run(model, "review", "ls")
    assert "✓ model/net" in _run(model, "audit", "model/net") and "scores changed" not in _run(model, "audit")
    (listed,) = json.loads(_run(model, "review", "ls", "--json"))["result"]["assets"]
    assert listed["value_review"] == "current"
    # A score that did change, in its tenth digit, is said as before
    _score(model, {"rmse": 0.3000000001, "n": 5120})
    review = _review(model)
    assert not review["current"] and review["why"] == "its scores changed since: rmse was 0.3 and is 0.3000000001"
    assert "out of date" in _run(model, "review", "ls")
    assert "The model is approved" in _run(model, "audit", code=1)


def test_a_review_recorded_of_noisy_scores_holds_for_the_plain_ones(model):
    _score(model, {"rmse": NOISE})
    _run(model, "review", "add", "model/net", "--verdict", "approved", "--set", "reviewer=ann")
    assert _review(model)["scores"] == {"rmse": NOISE}  # the file keeps the score as it was, with every digit
    _score(model, {"rmse": 0.3})
    assert _review(model)["current"]


def test_two_indexes_whose_scores_differ_in_noise_alone_are_not_said_to_differ():
    def index(scores):
        return {"records": [{"kind": "Model", "id": "acme/up:model/net", "content_hash": "sha256:" + "a" * 64, "metrics": scores}]}

    assert indexdiff.diff(index({"rmse": 0.3}), index({"rmse": NOISE})).empty
    (changed,) = indexdiff.diff(index({"rmse": 0.3}), index({"rmse": 0.31})).changed
    assert changed.words == ["scores changed"]
