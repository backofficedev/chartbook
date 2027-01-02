"""Tests for Slice 4: canonical ``spec_hash``, append-only free-form ``[[review]]``
logs, trust-gated ``verified_by`` hooks, Layer 1 deterministic pedigree auditing,
declarative policies, ``chartbook.auditors`` plugin seam, and the FINM / PaperLib
end-to-end release-gate benchmarks (React default writer + Sphinx writer).
"""

from __future__ import annotations

import datetime as dt
import importlib.metadata
import json
import os
import re
import subprocess
import sys
import warnings
from pathlib import Path

import jsonschema
import polars as pl
import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import (
    audit,
    check,
    claims,
    config,
    diagnostics,
    hashing,
    hubs,
    index,
    indexdiff,
    lock,
    reviews,
    snapshot,
)
from chartbook.cli import main as cli_main
from chartbook.gitcache import GitCache
from chartbook.manifest import load_manifest
from chartbook.store import FolderStore
from chartbook.writers.react import ReactWriter
from chartbook.writers.sphinx import SphinxWriter
from tests import old_reviews
from tests.fixtures import answer
from tests.test_writer_react import stand_in_shell


# ---------------------------------------------------------------------------
# Helpers & Fixtures
# ---------------------------------------------------------------------------


def _git(directory: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *args],
        cwd=directory,
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.stdout.strip()


def _init_git(directory: Path, message: str = "init") -> str:
    _git(directory, "init", "--quiet", "-b", "main")
    _git(directory, "add", "-A")
    _git(directory, "commit", "--quiet", "-m", message)
    return _git(directory, "rev-parse", "HEAD")


def _commit(directory: Path, message: str) -> str:
    _git(directory, "add", "-A")
    _git(directory, "commit", "--quiet", "-m", message)
    return _git(directory, "rev-parse", "HEAD")


def _write_toml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomli_w.dumps(data), encoding="utf-8", newline="\n")


def _validate_index(built: dict) -> None:
    envelope = json.loads(index.schema_path("index").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(envelope).validate(built)
    for rec in built["records"]:
        schema = json.loads(index.schema_path(rec["kind"]).read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema).validate(rec)


def _extract_react_site_data(site_js_path: Path) -> dict:
    raw = site_js_path.read_text(encoding="utf-8").strip()
    prefix = "window.__CHARTBOOK__="
    assert raw.startswith(prefix)
    payload = raw[len(prefix) :].rstrip(";")
    return json.loads(payload)


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    """Isolate store, git cache, config/trust, and clear auditor cache for each test."""
    root = tmp_path.resolve()
    store = FolderStore(root / "store")
    gcache = GitCache(root / "git-cache")
    cfg_dir = root / "config"
    cfg_dir.mkdir()
    monkeypatch.setenv("CHARTBOOK_STORE", str(store.root))
    monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(gcache.root))
    monkeypatch.setattr(config, "get_global_config_dir", lambda: cfg_dir)
    monkeypatch.delenv("CHARTBOOK_TRUST", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CHARTBOOK_UNTRUSTED_SOURCE", raising=False)
    audit.clear_auditor_cache()
    yield {"root": root, "store": store, "git_cache": gcache, "config_dir": cfg_dir}
    audit.clear_auditor_cache()


def _make_rich_pipeline(base: Path, *, pipe_id: str = "acme/alpha") -> Path:
    """Create a pipeline exercising all 7 asset kinds (dataframe, chart, model, notebook, note, file, claim)."""
    base.mkdir(parents=True, exist_ok=True)
    (base / "README.md").write_text("# Alpha Pipeline\n", encoding="utf-8", newline="\n")
    (base / "_data").mkdir(exist_ok=True)
    (base / "_output").mkdir(exist_ok=True)
    (base / "docs_src").mkdir(exist_ok=True)
    (base / "claims").mkdir(exist_ok=True)

    pl.DataFrame({"date": ["2024-01-31", "2024-02-29"], "spread": [12.5, 14.0]}).write_parquet(
        base / "_data" / "rates.parquet"
    )
    (base / "_output" / "spread_chart.html").write_text("<div>chart v1</div>\n", encoding="utf-8", newline="\n")
    (base / "_output" / "ar1.bin").write_bytes(b"model-weights-v1")
    (base / "_output" / "analysis.ipynb").write_text(
        json.dumps({"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}),
        encoding="utf-8",
        newline="\n",
    )
    (base / "docs_src" / "methodology.md").write_text(
        "# Methodology\n\nSee [headline](cb:claim/headline).\n", encoding="utf-8", newline="\n"
    )
    (base / "_data" / "notes.txt").write_text("raw filing line 1\n", encoding="utf-8", newline="\n")

    _write_toml(
        base / "claims" / "headline.toml",
        {
            "spread_bps": {"value": 14.0, "unit": "bps", "se": 1.2, "n": 240},
        },
    )
    _write_toml(
        base / "chartbook.toml",
        {
            "project": {
                "id": pipe_id,
                "name": "Alpha Pipeline",
                "description": "Tests all 7 asset kinds.",
                "maintainer": "Research Team",
            },
            "dataframes": {
                "rates": {
                    "name": "Rates Panel",
                    "path": "./_data/rates.parquet",
                    "date_col": "date",
                    "docs": "Monthly spread panel.",
                    "series": {
                        "spread": {"unit": "bps", "description": "Monthly credit spread"},
                    },
                }
            },
            "charts": {
                "spread_chart": {
                    "name": "Spread Chart",
                    "path": "./_output/spread_chart.html",
                    "depends_on": ["dataframe/rates"],
                    "docs": "Time-series spread chart.",
                }
            },
            "models": {
                "ar1": {
                    "name": "AR(1) Forecaster",
                    "path": "./_output/ar1.bin",
                    "depends_on": ["dataframe/rates"],
                    "docs": "Simple autoregressive model.",
                }
            },
            "notebooks": {
                "analysis": {
                    "name": "Analysis Notebook",
                    "path": "./_output/analysis.ipynb",
                }
            },
            "notes": {
                "methodology": {
                    "name": "Methodology Note",
                    "path": "./docs_src/methodology.md",
                }
            },
            "files": {
                "filings": {
                    "name": "Raw Filings",
                    "path": "./_data/notes.txt",
                    "docs": "Supplemental text filings.",
                }
            },
            "claims": {
                "headline": {
                    "name": "Headline Spread",
                    "description": "Latest monthly credit spread.",
                    "body": "The spread is [14.0 bps](#spread_bps) from [rates](cb:dataframe/rates).",
                    "data_path": "./claims/headline.toml",
                    "depends_on": ["dataframe/rates"],
                }
            },
        },
    )
    return base


# ---------------------------------------------------------------------------
# 1. Canonical spec_hash across all 7 asset kinds
# ---------------------------------------------------------------------------


class TestSpecHash:
    def test_all_seven_asset_kinds_emit_spec_hash_and_validate_schemas(self, isolated_env):
        proj = _make_rich_pipeline(isolated_env["root"] / "alpha")
        built = index.build_index(load_manifest(proj))
        _validate_index(built)

        by_kind = {}
        for rec in built["records"]:
            by_kind.setdefault(rec["kind"], []).append(rec)

        for kind in ("Dataframe", "Chart", "Model", "Notebook", "Note", "File", "Claim"):
            assert kind in by_kind, f"missing {kind} record"
            for rec in by_kind[kind]:
                assert isinstance(rec.get("spec_hash"), str), f"{kind} missing spec_hash"
                assert rec["spec_hash"].startswith("sha256:")

    def test_data_refresh_moves_content_hash_not_spec_hash(self, isolated_env):
        proj = _make_rich_pipeline(isolated_env["root"] / "alpha")
        idx1 = index.build_index(load_manifest(proj))
        recs1 = {r["id"]: r for r in idx1["records"] if "id" in r}

        # Refresh data on dataframe, chart, model, and claim values (without touching manifest/prose)
        pl.DataFrame({"date": ["2024-01-31", "2024-03-31"], "spread": [12.5, 18.0]}).write_parquet(
            proj / "_data" / "rates.parquet"
        )
        (proj / "_output" / "spread_chart.html").write_text("<div>chart v2</div>\n", encoding="utf-8", newline="\n")
        (proj / "_output" / "ar1.bin").write_bytes(b"model-weights-v2")
        _write_toml(proj / "claims" / "headline.toml", {"spread_bps": {"value": 18.0, "unit": "bps", "se": 1.1, "n": 241}})

        idx2 = index.build_index(load_manifest(proj))
        recs2 = {r["id"]: r for r in idx2["records"] if "id" in r}

        for aid in (
            "acme/alpha:rates",
            "acme/alpha:chart/spread_chart",
            "acme/alpha:model/ar1",
            "acme/alpha:claim/headline",
        ):
            assert recs1[aid]["content_hash"] != recs2[aid]["content_hash"], f"{aid} content_hash should change"
            assert recs1[aid]["spec_hash"] == recs2[aid]["spec_hash"], f"{aid} spec_hash must survive data refresh"

    def test_spec_edit_moves_spec_hash_while_formatting_does_not(self, isolated_env):
        proj = _make_rich_pipeline(isolated_env["root"] / "alpha")
        idx1 = index.build_index(load_manifest(proj))
        recs1 = {r["id"]: r for r in idx1["records"] if "id" in r}

        # Add comments and extra blank lines to chartbook.toml: spec_hash MUST stay identical
        raw_toml = (proj / "chartbook.toml").read_text(encoding="utf-8")
        (proj / "chartbook.toml").write_text("# harmless comment\n\n" + raw_toml + "\n# trailing\n", encoding="utf-8")
        idx_ws = index.build_index(load_manifest(proj))
        recs_ws = {r["id"]: r for r in idx_ws["records"] if "id" in r}
        assert recs1["acme/alpha:rates"]["spec_hash"] == recs_ws["acme/alpha:rates"]["spec_hash"]
        assert recs1["acme/alpha:claim/headline"]["spec_hash"] == recs_ws["acme/alpha:claim/headline"]["spec_hash"]

        # Now change dataframe series unit and claim body: spec_hash MUST change
        updated = raw_toml.replace('unit = "bps"', 'unit = "pct"').replace(
            "Monthly spread panel.", "Updated monthly spread panel."
        )
        (proj / "chartbook.toml").write_text(updated, encoding="utf-8")
        idx2 = index.build_index(load_manifest(proj))
        recs2 = {r["id"]: r for r in idx2["records"] if "id" in r}
        assert recs1["acme/alpha:rates"]["spec_hash"] != recs2["acme/alpha:rates"]["spec_hash"]


# ---------------------------------------------------------------------------
# 2. Append-only, hash-bound, free-form [[review]] logs
# ---------------------------------------------------------------------------


class TestReviews:
    def test_method_and_text_freshness_and_deterministic_ids(self, isolated_env):
        proj = _make_rich_pipeline(isolated_env["root"] / "alpha")
        _init_git(proj)

        # Add method + text reviews across multiple asset kinds (claim, chart, dataframe, model)
        r_def = reviews.add_review(
            proj,
            "claim/headline",
            scope="method",
            extra_fields={"reviewer": "alice", "reviewer_type": "human", "role": "ivv", "verdict": "approved"},
        )
        r_val = reviews.add_review(
            proj,
            "claim/headline",
            scope="text",
            extra_fields={"reviewer": "bob", "reviewer_type": "human", "role": "legal", "verdict": "approved"},
        )
        r_ai = reviews.add_review(
            proj,
            "claim/headline",
            scope="text",
            extra_fields={"reviewer": "claude-sonnet", "reviewer_type": "ai", "verdict": "checked", "score": 98},
        )
        r_chart = reviews.add_review(
            proj,
            "chart/spread_chart",
            scope="method",
            extra_fields={"reviewer": "alice", "reviewer_type": "human", "verdict": "approved"},
        )
        r_df = reviews.add_review(
            proj,
            "dataframe/rates",
            scope="method",
            extra_fields={"reviewer": "carol", "reviewer_type": "human", "verdict": "approved"},
        )

        # Single-colon deterministic IDs matching Review.json schema
        for r in (r_def, r_val, r_ai, r_chart, r_df):
            assert re.fullmatch(r"^[^:]+:review/[0-9a-f]{16}$", r.id)
            assert r.id.count(":") == 1

        built1 = index.build_index(load_manifest(proj))
        _validate_index(built1)
        rev_recs1 = {r["id"]: r for r in built1["records"] if r["kind"] == "Review"}
        assert len(rev_recs1) == 5
        assert all(r["current"] is True and r["status"] == "fresh" for r in rev_recs1.values())
        assert rev_recs1[r_ai.id]["fields"]["score"] == 98
        assert rev_recs1[r_def.id]["fields"]["reviewed_at"].endswith("Z")

        # Refresh claim data and dataframe data, and type the new number in the text:
        # reviews of the method stay fresh; those of the text become historical (stale); IDs do NOT churn!
        _write_toml(proj / "claims" / "headline.toml", {"spread_bps": {"value": 15.5, "unit": "bps", "se": 1.1, "n": 241}})
        text = (proj / "chartbook.toml").read_text(encoding="utf-8")
        assert "[14.0 bps]" in text
        (proj / "chartbook.toml").write_text(text.replace("[14.0 bps]", "[15.5 bps]"), encoding="utf-8", newline="\n")
        pl.DataFrame({"date": ["2024-01-31", "2024-03-31"], "spread": [12.5, 15.5]}).write_parquet(
            proj / "_data" / "rates.parquet"
        )
        built2 = index.build_index(load_manifest(proj))
        _validate_index(built2)
        rev_recs2 = {r["id"]: r for r in built2["records"] if r["kind"] == "Review"}

        assert set(rev_recs2) == set(rev_recs1)  # Zero ID churn
        assert rev_recs2[r_def.id]["current"] is True and rev_recs2[r_def.id]["status"] == "fresh"
        assert rev_recs2[r_chart.id]["current"] is True and rev_recs2[r_chart.id]["status"] == "fresh"
        assert rev_recs2[r_val.id]["current"] is False and rev_recs2[r_val.id]["status"] == "stale"
        assert rev_recs2[r_ai.id]["current"] is False and rev_recs2[r_ai.id]["status"] == "stale"
        assert rev_recs2[r_df.id]["current"] is True and rev_recs2[r_df.id]["status"] == "fresh"

        # Index diff recognizes review freshness transitions cleanly
        diff = indexdiff.diff(built1, built2)
        val_change = next(c for c in diff.changed if c.kind == "Review" and c.id == r_val.id)
        assert "review became historical" in val_change.words

    def test_an_old_review_of_data_that_is_not_built_is_never_silently_fresh(self, isolated_env):
        proj = _make_rich_pipeline(isolated_env["root"] / "alpha")
        # A review of the data of rates, as 0.9.1 recorded it; then the built parquet file is deleted
        old_reviews.add(proj, "dataframe/rates", reviewer="alice")
        (proj / "_data" / "rates.parquet").unlink()

        built = index.build_index(load_manifest(proj))
        _validate_index(built)
        (rev_rec,) = [r for r in built["records"] if r["kind"] == "Review"]
        assert rev_rec["current"] is False
        assert rev_rec["status"] == "unbuilt"

    def test_duplicate_review_entries_disambiguated_by_seq_and_comment_preservation(self, isolated_env):
        proj = _make_rich_pipeline(isolated_env["root"] / "alpha")
        rev_file = proj / "reviews" / "custom.toml"
        rev_file.parent.mkdir(parents=True, exist_ok=True)
        rev_file.write_text("# Preserve this header comment!\n", encoding="utf-8", newline="\n")

        # Append two identical entries with the exact same reviewed_at timestamp via CLI / API
        e1 = reviews.add_review(
            proj,
            "claim/headline",
            scope="method",
            file_path=rev_file,
            extra_fields={"reviewer": "alice", "reviewed_at": "2026-05-01T12:00:00Z"},
        )
        e2 = reviews.add_review(
            proj,
            "claim/headline",
            scope="method",
            file_path=rev_file,
            extra_fields={"reviewer": "alice", "reviewed_at": "2026-05-01T12:00:00Z"},
        )
        # The same review again by the same reviewer is not written twice (round 6, C16): one person's word counts once
        assert e2.already and e1.id == e2.id
        assert rev_file.read_text(encoding="utf-8").count("[[review]]") == 1
        assert "# Preserve this header comment!" in rev_file.read_text(encoding="utf-8")

        # Two identical entries written by hand are still told apart by their seq
        text = rev_file.read_text(encoding="utf-8")
        rev_file.write_text(text + "\n" + text[text.index("[[review]]"):], encoding="utf-8", newline="\n")
        loaded = reviews.load_reviews(load_manifest(proj), proj)
        assert len(loaded) == 2 and loaded[0].id == e1.id and loaded[0].id != loaded[1].id

    def test_cli_review_add_and_reserved_key_rejection(self, isolated_env):
        proj = _make_rich_pipeline(isolated_env["root"] / "alpha")
        runner = CliRunner()

        res = runner.invoke(
            cli_main,
            [
                "review",
                "add",
                "claim/headline",
                "--scope",
                "text",
                "--set",
                "reviewer=alice",
                "--set",
                "verdict=approved",
                "--set-toml",
                'tags=["ivv", "q4"]',
                "--set-toml",
                "confidence_tier=1",
                "--project-dir",
                str(proj),
            ],
        )
        assert res.exit_code == 0, res.output
        assert "Added a review of the text of acme/alpha:claim/headline: " in res.output

        loaded = reviews.load_reviews(load_manifest(proj), proj)
        assert len(loaded) == 1
        assert loaded[0].fields["tags"] == ["ivv", "q4"]
        assert loaded[0].fields["confidence_tier"] == 1

        # Reserved keys in --set must be refused
        bad = runner.invoke(
            cli_main,
            [
                "review",
                "add",
                "claim/headline",
                "--verdict",
                "approved",
                "--set",
                "reviewer=alice",
                "--set",
                "target_hash=sha256:00000000",
                "--project-dir",
                str(proj),
            ],
        )
        assert bad.exit_code != 0
        assert "reserved" in bad.output.lower()

    def test_custom_reviews_glob_and_malformed_table_hint(self, isolated_env):
        proj = _make_rich_pipeline(isolated_env["root"] / "alpha")
        raw = (proj / "chartbook.toml").read_text(encoding="utf-8")
        (proj / "chartbook.toml").write_text(
            raw.replace('maintainer = "Research Team"', 'maintainer = "Research Team"\nreviews = ["./audit/*.toml"]'),
            encoding="utf-8",
        )
        bad_file = proj / "audit" / "wrong.toml"
        bad_file.parent.mkdir(parents=True, exist_ok=True)
        bad_file.write_text('[[reviews]]\nasset = "claim/headline"\ntarget_hash = "sha256:deadbeef"\n', encoding="utf-8")

        with pytest.raises(ValueError, match=r"Use \[\[review\]\], not \[\[reviews\]\]"):
            reviews.load_reviews(load_manifest(proj), proj)

    def test_review_snapshot_transport_catalog_propagation_and_sanitized_rendering(self, isolated_env, monkeypatch):
        stand_in_shell(isolated_env["root"], monkeypatch)  # the React shell, as CI builds none for these
        proj = _make_rich_pipeline(isolated_env["root"] / "alpha")
        store = isolated_env["store"]
        _init_git(proj, "v1")

        # Snapshot 1 without reviews
        rep1 = snapshot.make(proj, store=store)
        assert rep1.snapshot is not None
        claim_hash_before = rep1.snapshot.assets["claim/headline"]["content_hash"]

        # Add a review containing adversarial HTML/script in a free-form note field
        reviews.add_review(
            proj,
            "claim/headline",
            scope="value",
            extra_fields={
                "reviewer": "alice\x00<script>alert(1)</script>",
                "verdict": "approved",
                "notes": "Verified <img src=x onerror=alert(2)> spread.",
            },
        )
        _commit(proj, "add review")

        # Snapshot 2 MUST be created (documents changed) while claim content_hash stays untouched
        rep2 = snapshot.make(proj, store=store)
        assert rep2.snapshot is not None
        assert rep2.snapshot.commit != rep1.snapshot.commit
        claim_hash_after = rep2.snapshot.assets["claim/headline"]["content_hash"]
        assert claim_hash_after == claim_hash_before
        doc_files = (rep2.snapshot.documents or {}).get("files") or []
        assert any(doc.startswith("reviews/") for doc in doc_files)

        # Catalog build via index.build_index() enriches hubs and propagates sanitized Review records
        cat_dir = isolated_env["root"] / "catalog"
        cat_dir.mkdir()
        _write_toml(
            cat_dir / "catalog.toml",
            {
                "project": {"id": "acme/cat", "name": "Acme Catalog", "type": "catalog"},
                "stores": {"local": {"url": str(store.root)}},
            },
        )
        cat_manifest = load_manifest(cat_dir)
        cat_idx = index.build_index(cat_manifest)
        cat_reviews = [r for r in cat_idx["records"] if r["kind"] == "Review"]
        assert len(cat_reviews) == 1
        assert cat_reviews[0]["asset"] == "acme/alpha:claim/headline"
        assert cat_reviews[0]["current"] is True

        # Sphinx writer renders sanitized Reviews section (no raw <script> or control chars)
        sphinx_w = SphinxWriter(cat_idx, docs_src_dir=cat_dir / "_docs_src", theme="catalog")
        hub_md = sphinx_w.page(next(r for r in cat_idx["records"] if r["id"] == "acme/alpha:claim/headline"))
        assert "## Reviews" in hub_md
        assert "<script>" not in hub_md
        assert "\x00" not in hub_md

        # React writer embeds sanitized reviews in site.js
        out_dir = isolated_env["root"] / "react_site"
        react_w = ReactWriter(cat_idx, docs_src_dir=cat_dir / "_docs_src", theme="catalog")
        react_w.write(out_dir)
        site_data = _extract_react_site_data(out_dir / "site.js")
        claim_view = next(a for a in site_data["records"] if a["id"] == "acme/alpha:claim/headline")
        assert len(claim_view["reviews"]) == 1
        assert claim_view["reviews"][0]["current"] is True


# ---------------------------------------------------------------------------
# 3. Declarative Policies & [auditors] placement rules
# ---------------------------------------------------------------------------


class TestPolicies:
    def test_policy_reviews_rejects_ai_only_and_passes_human_clearance(self, isolated_env):
        proj = _make_rich_pipeline(isolated_env["root"] / "alpha")
        raw = (proj / "chartbook.toml").read_text(encoding="utf-8")
        policy_toml = """
[policy.required]
claims = ["name", "body", "depends_on"]

[policy.units]
require_units = true

[[policy.reviews]]
label = "Human IV&V method sign-off"
kinds = ["claim", "chart"]
scope = "method"
min_count = 1
match = { reviewer_type = "human", role = "ivv", verdict = "approved" }

[[policy.reviews]]
label = "Human legal text sign-off"
kinds = ["claim"]
scope = "text"
min_count = 1
match = { reviewer_type = "human", role = "legal", verdict = "approved" }
"""
        (proj / "chartbook.toml").write_text(raw + "\n" + policy_toml, encoding="utf-8")
        _init_git(proj)

        # AI-only review MUST NOT satisfy human review rules
        reviews.add_review(
            proj,
            "claim/headline",
            scope="text",
            extra_fields={"reviewer": "llm-agent", "reviewer_type": "ai", "role": "legal", "verdict": "approved"},
        )
        rep_fail = audit.audit_claims(proj)
        assert not rep_fail.ok
        assert len(rep_fail.policy_violations) == 3  # claim method, chart method, claim text
        assert all(v.severity == "error" for v in rep_fail.policy_violations)

        # Add required human reviews
        reviews.add_review(
            proj,
            "claim/headline",
            scope="method",
            extra_fields={"reviewer": "alice", "reviewer_type": "human", "role": "ivv", "verdict": "approved"},
        )
        reviews.add_review(
            proj,
            "chart/spread_chart",
            scope="method",
            extra_fields={"reviewer": "alice", "reviewer_type": "human", "role": "ivv", "verdict": "approved"},
        )
        reviews.add_review(
            proj,
            "claim/headline",
            scope="text",
            extra_fields={"reviewer": "bob", "reviewer_type": "human", "role": "legal", "verdict": "approved"},
        )
        rep_pass = audit.audit_claims(proj)
        assert rep_pass.ok, rep_pass.to_dict()
        assert rep_pass.policy_violations == []

        # Diagnostics includes Claim rows when [policy.required] claims is set
        manifest = load_manifest(proj)
        diag_rows = diagnostics.build_diagnostics(manifest)
        claim_diag = [r for r in diag_rows if r.object_type == "claim"]
        assert len(claim_diag) == 1
        assert claim_diag[0].metadata_complete is True

    def test_policy_units_is_an_error_in_the_audit_and_the_check(self, isolated_env):
        """A rule a policy writes is a requirement: the audit is not ok, and `chartbook run --check` fails."""
        from chartbook.check import check_reviews_and_verifiers

        proj = isolated_env["root"] / "unit_proj"
        proj.mkdir()
        (proj / "README.md").write_text("# Unit Test\n", encoding="utf-8")
        _write_toml(
            proj / "chartbook.toml",
            {
                "project": {"id": "acme/units", "name": "Units"},
                "claims": {
                    "bare": {
                        "name": "Bare Number",
                        "body": "Count is [42](#n).",
                        "data": {"n": {"value": 42}},  # no unit!
                    }
                },
                "policy": {"units": {"require_units": True}},
            },
        )
        report = audit.audit_claims(proj)
        assert not report.ok
        (violation,) = report.policy_violations
        assert violation.severity == "error"
        (problem,) = check_reviews_and_verifiers(load_manifest(proj), proj)
        assert "no declared unit" in problem.message

    def test_auditors_forbidden_in_project_and_catalog_manifests(self, isolated_env):
        proj = isolated_env["root"] / "bad_auditors"
        proj.mkdir()
        _write_toml(
            proj / "chartbook.toml",
            {
                "project": {"id": "acme/bad"},
                "auditors": {"enabled": ["some_plugin"]},
            },
        )
        with pytest.raises(ValueError, match="settings.toml"):
            load_manifest(proj)

        cat = isolated_env["root"] / "bad_cat"
        cat.mkdir()
        _write_toml(
            cat / "catalog.toml",
            {
                "project": {"id": "acme/bad_cat", "type": "catalog"},
                "stores": {"local": {"url": str(isolated_env["store"].root)}},
                "auditors": {"enabled": ["some_plugin"]},
            },
        )
        with pytest.raises(ValueError, match="settings.toml"):
            load_manifest(cat)


# ---------------------------------------------------------------------------
# 4. Automated verified_by hooks & trust gate
# ---------------------------------------------------------------------------


class TestVerifiersAndTrust:
    def _make_verifier_project(self, base: Path, *, passing: bool = True) -> Path:
        base.mkdir(parents=True, exist_ok=True)
        (base / "README.md").write_text("# Verifier Proj\n", encoding="utf-8")
        (base / "tests").mkdir()
        (base / "tests" / "test_claim_math.py").write_text(
            f"def test_identity():\n    assert 2 + 2 == {4 if passing else 5}\n",
            encoding="utf-8",
            newline="\n",
        )
        _write_toml(
            base / "chartbook.toml",
            {
                "project": {"id": "acme/verif", "name": "Verifier Proj"},
                "claims": {
                    "math_id": {
                        "name": "Arithmetic Identity",
                        "body": "Two plus two equals [4](#val).",
                        "data": {"val": {"value": 4, "unit": "count"}},
                        "verified_by": [
                            {"tool": "pytest", "target": "tests/test_claim_math.py::test_identity", "note": "Unit check"},
                            {"tool": "command", "run": "exit 0", "note": "CLI smoke"},
                        ],
                    }
                },
            },
        )
        _init_git(base)
        return base

    @pytest.mark.parametrize("edited", ["the test", "what it imports"])
    def test_an_edit_within_the_second_is_seen(self, isolated_env, monkeypatch, edited):
        """Found by a run of the suite, and by its review: bytecode of the same size and second, left by a run by hand, was taken for current, and a failing test passed."""
        monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
        monkeypatch.delenv("PYTHONPYCACHEPREFIX", raising=False)
        proj = self._make_verifier_project(isolated_env["root"] / "verif", passing=True)
        config.record_trust(proj, "run", id="acme/verif")
        test, helper = proj / "tests" / "test_claim_math.py", proj / "tests" / "claim_helper.py"

        def write(in_test: int, in_helper: int) -> None:
            helper.write_text(f"V = {in_helper}\n", encoding="utf-8", newline="\n")
            test.write_text(
                f"import claim_helper\n\n\ndef test_identity():\n    assert claim_helper.V == {in_test}\n",
                encoding="utf-8", newline="\n",
            )
            for file in (test, helper):
                os.utime(file, (1_700_000_000, 1_700_000_000))

        write(4, 4)
        by_hand = [sys.executable, "-m", "pytest", "-q", "tests/test_claim_math.py"]
        assert subprocess.run(by_hand, cwd=proj, capture_output=True).returncode == 0
        assert audit.audit_claims(proj, run_verifiers=True).ok
        write(*((5, 4) if edited == "the test" else (4, 5)))
        assert not audit.audit_claims(proj, run_verifiers=True).ok

    def test_static_check_never_executes_and_run_verifiers_enforces_trust_gate(self, isolated_env, monkeypatch):
        proj = self._make_verifier_project(isolated_env["root"] / "verif", passing=True)

        # Untrusted folder: static check passes without running code
        rep_static = audit.audit_claims(proj, run_verifiers=False)
        assert rep_static.ok
        assert [v.status for v in rep_static.claims[0].verifiers] == ["static_ok", "static_ok"]

        # Untrusted folder: --run-verifiers REFUSES
        with pytest.raises(audit.VerifierTrustError, match="not 'run'"):
            audit.audit_claims(proj, run_verifiers=True)

        # Trust level 'render' ONLY: --run-verifiers STILL REFUSES
        config.record_trust(proj, "render", id="acme/verif")
        with pytest.raises(audit.VerifierTrustError, match="'render'"):
            audit.audit_claims(proj, run_verifiers=True)

        # Trust level 'run' + untrusted_source() env var: STILL REFUSES
        config.record_trust(proj, "run", id="acme/verif")
        monkeypatch.setenv("CHARTBOOK_UNTRUSTED_SOURCE", "1")
        with pytest.raises(audit.VerifierTrustError, match="untrusted-source"):
            audit.audit_claims(proj, run_verifiers=True)
        monkeypatch.delenv("CHARTBOOK_UNTRUSTED_SOURCE")

        # Trust level 'run' without untrusted_source: EXECUTES and PASSES
        rep_run = audit.audit_claims(proj, run_verifiers=True)
        assert rep_run.ok
        assert [v.status for v in rep_run.claims[0].verifiers] == ["passed", "passed"]

        # Failing test -> report.ok is False and the command exits 1
        (proj / "tests" / "test_claim_math.py").write_text(
            "def test_identity():\n    assert 2 + 2 == 5\n", encoding="utf-8", newline="\n"
        )
        runner = CliRunner()
        res = runner.invoke(
            cli_main,
            ["claims", "audit", "--run-verifiers", "--project-dir", str(proj)],
        )
        assert res.exit_code == 1
        assert "failed" in res.output

    def test_lean_verifier_uses_stdin_without_mutating_file_and_detects_sorryax(self, isolated_env, monkeypatch):
        proj = isolated_env["root"] / "lean_proj"
        proj.mkdir()
        (proj / "README.md").write_text("# Lean Proj\n", encoding="utf-8")
        lean_file = proj / "Proofs" / "Bound.lean"
        lean_file.parent.mkdir(parents=True)
        original_lean = "theorem spread_pos : True := trivial\n"
        lean_file.write_text(original_lean, encoding="utf-8", newline="\n")

        _write_toml(
            proj / "chartbook.toml",
            {
                "project": {"id": "acme/lean", "name": "Lean Proj"},
                "claims": {
                    "thm": {
                        "name": "Spread Positivity",
                        "body": "Proved formally in Lean.",
                        "verified_by": [
                            {"tool": "lean", "file": "Proofs/Bound.lean", "theorem": "spread_pos"},
                        ],
                    }
                },
            },
        )
        config.record_trust(proj, "run", id="acme/lean")

        calls = []
        real_run = subprocess.run

        def _fake_run(cmd, **kwargs):
            if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "lake":
                calls.append((cmd, kwargs.get("input")))
                if "--stdin" in cmd:
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout="'spread_pos' depends on axioms: [propext]\n", stderr=""
                    )
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            return real_run(cmd, **kwargs)

        monkeypatch.setattr(audit.subprocess, "run", _fake_run)
        rep = audit.audit_claims(proj, run_verifiers=True)
        assert rep.ok
        assert rep.claims[0].verifiers[0].status == "passed"
        assert lean_file.read_text(encoding="utf-8") == original_lean  # never mutated!
        assert calls[0][0] == ["lake", "env", "lean", "Proofs/Bound.lean"]
        assert calls[1][0] == ["lake", "env", "lean", "--stdin"]
        assert calls[1][1] == "import Proofs.Bound\n#print axioms spread_pos\n"

        # Now simulate sorryAx in #print axioms output -> MUST fail!
        def _fake_sorry(cmd, **kwargs):
            if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "lake":
                if "--stdin" in cmd:
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout="'spread_pos' depends on axioms: [sorryAx]\n", stderr=""
                    )
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            return real_run(cmd, **kwargs)

        monkeypatch.setattr(audit.subprocess, "run", _fake_sorry)
        rep_sorry = audit.audit_claims(proj, run_verifiers=True)
        assert not rep_sorry.ok
        assert "sorryAx" in rep_sorry.claims[0].verifiers[0].message

        # Invalid theorem identifier rejected at manifest load time
        _write_toml(
            proj / "chartbook.toml",
            {
                "project": {"id": "acme/lean"},
                "claims": {
                    "thm": {
                        "body": "Bad theorem.",
                        "verified_by": [{"tool": "lean", "file": "Proofs/Bound.lean", "theorem": "foo; #eval evil"}],
                    }
                },
            },
        )
        with pytest.raises(ValueError, match="valid 'theorem' identifier"):
            load_manifest(proj)


# ---------------------------------------------------------------------------
# 5. Layer 1 Deterministic Pedigree Audit (LCA, Impact, Cycles, Licenses)
# ---------------------------------------------------------------------------


class TestLayer1PedigreeAudit:
    def test_minimal_lca_shared_sources_diamond_and_chain(self, isolated_env):
        proj = isolated_env["root"] / "dag"
        proj.mkdir()
        (proj / "README.md").write_text("# DAG\n", encoding="utf-8")
        (proj / "_data").mkdir()
        pl.DataFrame({"x": [1]}).write_parquet(proj / "_data" / "e_raw.parquet")
        pl.DataFrame({"x": [2]}).write_parquet(proj / "_data" / "d_mid.parquet")

        _write_toml(
            proj / "chartbook.toml",
            {
                "project": {"id": "acme/dag", "name": "DAG"},
                "dataframes": {
                    "e_raw": {"path": "./_data/e_raw.parquet", "docs": "Raw E."},
                    "d_mid": {"path": "./_data/d_mid.parquet", "depends_on": ["dataframe/e_raw"], "docs": "Mid D."},
                },
                "claims": {
                    "a": {"body": "Claim A.", "depends_on": ["dataframe/d_mid"]},
                    "b": {"body": "Claim B.", "depends_on": ["dataframe/d_mid"]},
                    "f": {"body": "Claim F.", "depends_on": ["dataframe/e_raw"]},
                    # Diamond C -> A, B -> D -> E: only D is shared (E is subsumed by D)
                    "c_diamond": {"body": "Combines A and B.", "depends_on": ["claim/a", "claim/b"]},
                    # Extended diamond C2 -> A, B, F: BOTH D (shared by A,B) AND E (shared by A,B,F) reported!
                    "c_extended": {"body": "Combines A, B, F.", "depends_on": ["claim/a", "claim/b", "claim/f"]},
                    # Pure linear chain C3 -> A -> D -> E: NO shared sources!
                    "c_chain": {"body": "Chain over A.", "depends_on": ["claim/a"]},
                },
            },
        )
        _init_git(proj)

        rep_diamond = audit.audit_claims(proj, target="claim/c_diamond").claims[0]
        assert [(s.source_id, s.shared_by) for s in rep_diamond.shared_sources] == [
            ("acme/dag:d_mid", ["acme/dag:claim/a", "acme/dag:claim/b"]),
        ]

        rep_ext = audit.audit_claims(proj, target="claim/c_extended").claims[0]
        assert {(s.source_id, tuple(s.shared_by)) for s in rep_ext.shared_sources} == {
            ("acme/dag:d_mid", ("acme/dag:claim/a", "acme/dag:claim/b")),
            ("acme/dag:e_raw", ("acme/dag:claim/a", "acme/dag:claim/b", "acme/dag:claim/f")),
        }

        rep_chain = audit.audit_claims(proj, target="claim/c_chain").claims[0]
        assert rep_chain.shared_sources == []

        # Under all of them, one note, which is no failure, with the line that says which sources they are
        said = CliRunner().invoke(cli_main, ["audit", "--project-dir", str(proj)]).output.splitlines()
        at = said.index("Note: claim/c_extended rests on things that share a source, so those do not confirm each other. To see which:")
        assert said[at + 1].startswith("  chartbook audit claim/c_extended")
        one = CliRunner().invoke(cli_main, ["audit", "claim/c_extended", "--project-dir", str(proj)]).output
        assert "- not independent: claim/a and claim/b both rest on " in one and "do not confirm each other" not in one

    def test_reverse_impact_with_cyclic_cb_links_and_tex_hits(self, isolated_env):
        proj = isolated_env["root"] / "impact"
        proj.mkdir()
        (proj / "README.md").write_text("# Impact\n", encoding="utf-8")
        (proj / "_data").mkdir()
        (proj / "_output").mkdir()
        (proj / "docs_src").mkdir()
        pl.DataFrame({"x": [1.0]}).write_parquet(proj / "_data" / "base_df.parquet")
        (proj / "_output" / "c1.html").write_text("<div>c1</div>\n", encoding="utf-8")
        # Cyclic cb: links between note_a and note_b!
        (proj / "docs_src" / "note_a.md").write_text(
            "Discusses [headline](cb:claim/headline) and [Note B](cb:note/note_b).\n", encoding="utf-8"
        )
        (proj / "docs_src" / "note_b.md").write_text(
            "Links back to [Note A](cb:note/note_a).\n", encoding="utf-8"
        )
        (proj / "paper.tex").write_text(
            r"We find \cbcheck{4.2\%}{claim/headline#rate} across the sample." + "\n", encoding="utf-8"
        )

        _write_toml(
            proj / "chartbook.toml",
            {
                "project": {"id": "acme/impact", "name": "Impact", "tex_files": ["./paper.tex"]},
                "dataframes": {"base_df": {"path": "./_data/base_df.parquet", "docs": "Base data."}},
                "charts": {"c1": {"path": "./_output/c1.html", "depends_on": ["dataframe/base_df"], "docs": "Chart 1."}},
                "notes": {
                    "note_a": {"path": "./docs_src/note_a.md"},
                    "note_b": {"path": "./docs_src/note_b.md"},
                },
                "claims": {
                    "headline": {
                        "body": "Rate is [4.2%](#rate).",
                        "data": {"rate": {"value": 4.2, "unit": "pct"}},
                        "depends_on": ["dataframe/base_df"],
                    },
                    "summary": {
                        "body": "Built from [headline](cb:claim/headline).",
                        "depends_on": ["claim/headline"],
                    },
                },
            },
        )
        _init_git(proj)

        imp = audit.impact_analysis(proj, "dataframe/base_df")
        impacted_ids = {item["id"] for item in imp.impacted_assets}
        assert "acme/impact:chart/c1" in impacted_ids
        assert "acme/impact:claim/headline" in impacted_ids
        assert "acme/impact:claim/summary" in impacted_ids
        assert "acme/impact:note/note_a" in impacted_ids
        assert "acme/impact:note/note_b" in impacted_ids
        assert imp.depth_capped is False
        assert len(imp.impacted_tex) == 1
        assert imp.impacted_tex[0]["file"] == "paper.tex"
        assert imp.impacted_tex[0]["claim"] == "acme/impact:claim/headline"

        # CLI --impact --json works cleanly
        runner = CliRunner()
        res = runner.invoke(
            cli_main,
            ["claims", "audit", "--impact", "dataframe/base_df", "--json", "--project-dir", str(proj)],
        )
        assert res.exit_code == 0, res.output
        parsed = answer(res)
        assert parsed["id"] == "acme/impact:dataframe/base_df"
        assert "acme/impact:claim/headline" in [one["id"] for one in parsed["assets"]]


    def test_expired_license_detected_in_local_dataframe_and_upstream_provenance(self, isolated_env):
        """0.7.0: provenance_path is gone; an upstream's license is read through depends_on (spec §7)."""
        upstream = isolated_env["root"] / "vendor_ext"
        upstream.mkdir()
        (upstream / "README.md").write_text("# Vendor\n", encoding="utf-8")
        (upstream / "_data").mkdir()
        pl.DataFrame({"x": [1]}).write_parquet(upstream / "_data" / "panel.parquet")
        _write_toml(
            upstream / "chartbook.toml",
            {
                "project": {"id": "vendor/ext", "name": "Vendor"},
                "dataframes": {
                    "panel": {
                        "path": "./_data/panel.parquet",
                        "docs": "Upstream panel.",
                        "license_expiration": "2020-01-01",
                    }
                },
            },
        )
        _init_git(upstream)

        proj = isolated_env["root"] / "lic"
        proj.mkdir()
        (proj / "README.md").write_text("# License\n", encoding="utf-8")
        (proj / "_data").mkdir()
        pl.DataFrame({"x": [1]}).write_parquet(proj / "_data" / "vendor.parquet")
        _write_toml(
            proj / "chartbook.toml",
            {
                "project": {"id": "acme/lic", "name": "Lic"},
                "dependencies": {"vendor/ext": {"path": "../vendor_ext"}},
                "dataframes": {
                    "vendor": {
                        "path": "./_data/vendor.parquet",
                        "docs": "Vendor panel.",
                        "license_expiration": "2021-06-30",
                    }
                },
                "claims": {
                    "c1": {
                        "body": "Uses expired local + upstream inputs.",
                        "depends_on": ["dataframe/vendor", "vendor/ext:dataframe/panel"],
                    }
                },
            },
        )
        _init_git(proj)

        rep = audit.audit_claims(proj, today=dt.date(2026, 6, 1))
        assert not rep.ok
        issues = rep.claims[0].license_issues
        assert len(issues) == 2
        assert all(li.expired for li in issues)
        assert {li.asset_id for li in issues} == {"acme/lic:vendor", "vendor/ext:panel"}


# ---------------------------------------------------------------------------
# 6. Opt-in chartbook.auditors plugin seam
# ---------------------------------------------------------------------------


class _MockAuditor:
    name = "mock_auditor"
    description = "Mock third-party auditor plugin for tests."

    def audit(self, index_doc, project_root, *, target=None, options=None, trusted=False):
        # Attempt to mutate the index passed to us — caller must be isolated via deepcopy!
        index_doc["records"].clear()
        opts = options or {}
        threshold = int(opts.get("threshold", "0"))
        ok = threshold <= 10
        return audit.AuditorResult(
            auditor=self.name,
            ok=ok,
            summary=f"Checked with threshold={threshold}, trusted={trusted}",
            findings=[
                audit.AuditorFinding(
                    code="MOCK_THRESHOLD",
                    severity="info" if ok else "error",
                    asset=target,
                    message=f"threshold={threshold}",
                    details={"trusted": trusted, "root": str(project_root)},
                )
            ],
            data={"threshold": threshold, "trusted": trusted},
        )


class _FakeEntryPoint:
    def __init__(self, name: str, factory):
        self.name = name
        self._factory = factory

    def load(self):
        return self._factory


class TestAuditorPluginSeam:
    def test_entry_point_discovery_isolation_cli_and_settings_trust_gate(self, isolated_env, monkeypatch):
        proj = _make_rich_pipeline(isolated_env["root"] / "plug")
        _init_git(proj)

        real_eps = importlib.metadata.entry_points

        def _patched_eps(**kwargs):
            if kwargs.get("group") == audit.AUDITOR_ENTRY_POINT_GROUP:
                return [_FakeEntryPoint("mock_auditor", _MockAuditor)]
            return real_eps(**kwargs)

        monkeypatch.setattr(importlib.metadata, "entry_points", _patched_eps)
        audit.clear_auditor_cache()

        assert audit.list_auditors() == ["mock_auditor"]
        assert isinstance(audit.load_auditor("mock_auditor"), audit.ClaimAuditor)

        with pytest.raises(ValueError, match="mock_auditor"):
            audit.load_auditor("does_not_exist")

        # Explicit CLI invocation with --auditor and --auditor-opt
        runner = CliRunner()
        res = runner.invoke(
            cli_main,
            [
                "claims",
                "audit",
                "claim/headline",
                "--auditor",
                "mock_auditor",
                "--auditor-opt",
                "mock_auditor.threshold=5",
                "--json",
                "--project-dir",
                str(proj),
            ],
        )
        assert res.exit_code == 0, res.output
        payload = answer(res)
        assert payload["passed"] is True
        assert len(payload["auditors"]) == 1
        assert payload["auditors"][0]["data"] == {"threshold": 5, "trusted": False}

        # Failing threshold exits 1
        res_fail = runner.invoke(
            cli_main,
            [
                "claims",
                "audit",
                "--auditor",
                "mock_auditor",
                "--auditor-opt",
                "threshold=99",
                "--project-dir",
                str(proj),
            ],
        )
        assert res_fail.exit_code == 1

        # Configure [auditors] enabled in settings.toml:
        # On UNTRUSTED folder -> auto-enabled plugin is SKIPPED with a warning
        settings_path = isolated_env["config_dir"] / "settings.toml"
        _write_toml(
            settings_path,
            {
                "auditors": {
                    "enabled": ["mock_auditor"],
                    "options": {"mock_auditor": {"threshold": "7"}},
                }
            },
        )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            rep_untrusted = audit.audit_claims(proj)
        assert rep_untrusted.plugin_results == []
        assert any("Skipping auto-enabled" in w for w in rep_untrusted.warnings)
        assert any("Skipping auto-enabled" in str(w.message) for w in caught)

        # Once folder is trusted -> auto-enabled plugin runs automatically
        config.record_trust(proj, "run", id="acme/alpha")
        rep_trusted = audit.audit_claims(proj)
        assert len(rep_trusted.plugin_results) == 1
        assert rep_trusted.plugin_results[0].data == {"threshold": 7, "trusted": True}


# ---------------------------------------------------------------------------
# 7. Release-Gate Benchmarks (Section 4 of docs_src/design/plan-0.7.0.md)
# ---------------------------------------------------------------------------


class TestReleaseGateBenchmarks:
    def test_benchmark_1_finm_multi_repo_report_react_and_sphinx(self, isolated_env, monkeypatch):
        """FINM multi-repo report benchmark:
        - Upstream A (`finm/fred_public`): snapshotted public pipeline
        - Upstream B (`finm/wrds_restricted`): gitignored Parquet + committed claims (lineage by depends_on),
          depended on via `mode = "results"` git dep with ZERO checkout & ZERO build
        - Downstream (`finm/quarterly_report`): combines claims, generates a LaTeX `tabular` file via
          a Python script calling `claims.load()`, verifies `report.tex` with `\\cbcheck` + `--appendix`,
          records human + AI append-only reviews, passes `claims audit`, renders cleanly in
          BOTH React (default) and Sphinx, and detects stale prose + preserves definition clearance
          across a data refresh.
        """
        stand_in_shell(isolated_env["root"], monkeypatch)  # the React shell, as CI builds none for these
        root = isolated_env["root"]
        store = isolated_env["store"]
        gcache = isolated_env["git_cache"]

        # --- Upstream A: Public FRED-like pipeline (snapshotted into store) ---
        fred = root / "fred_public"
        fred.mkdir()
        (fred / "README.md").write_text("# FRED Public\n", encoding="utf-8")
        (fred / "_data").mkdir()
        (fred / "claims").mkdir()
        pl.DataFrame({"date": ["2025-12-31"], "dgs10": [4.25]}).write_parquet(fred / "_data" / "treasury.parquet")
        _write_toml(fred / "claims" / "yields.toml", {"ten_year": {"value": 4.25, "unit": "pct"}})
        _write_toml(
            fred / "chartbook.toml",
            {
                "project": {"id": "finm/fred_public", "name": "FRED Public", "maintainer": "FINM"},
                "dataframes": {
                    "treasury": {
                        "path": "./_data/treasury.parquet",
                        "date_col": "date",
                        "docs": "10Y Treasury yields.",
                        "series": {"dgs10": {"unit": "pct"}},
                    }
                },
                "claims": {
                    "yields": {
                        "name": "10Y Treasury Benchmark",
                        "body": "The 10-year Treasury yield is [4.25%](#ten_year).",
                        "data_path": "./claims/yields.toml",
                        "depends_on": ["dataframe/treasury"],
                    }
                },
            },
        )
        _init_git(fred, "fred v1")
        snapshot.make(fred, store=store)

        # --- Upstream B: Restricted WRDS-like repo (gitignored Parquet, NO snapshot, mode="results") ---
        wrds = root / "wrds_restricted"
        wrds.mkdir()
        (wrds / ".gitignore").write_text("/_data/\n", encoding="utf-8")
        (wrds / "README.md").write_text("# WRDS Restricted\n", encoding="utf-8")
        (wrds / "_data").mkdir()
        (wrds / "_data" / "crsp_restricted.parquet").write_bytes(b"proprietary-wrds-bytes-never-committed")
        (wrds / "claims").mkdir()
        _write_toml(
            wrds / "claims" / "factor_alpha.toml",
            {"hml_alpha": {"value": 36.0, "unit": "bps", "se": 9.5, "n": 360}},
        )
        _write_toml(
            wrds / "claims" / "factors.toml",
            {
                "claims": {
                    "factor_alpha": {
                        "name": "WRDS HML Alpha",
                        "body": "HML alpha is [36.0 bps](#hml_alpha) ([0.36%](#hml_alpha)).",
                        "data_path": "./claims/factor_alpha.toml",
                        "depends_on": ["dataframe/crsp_restricted"],
                        "verified_by": [
                            {"tool": "command", "run": "exit 99", "note": "Remote hook"}
                        ],
                    }
                }
            },
        )
        _write_toml(
            wrds / "chartbook.toml",
            {
                "project": {"id": "finm/wrds_restricted", "name": "WRDS Restricted", "includes": ["./claims/factors.toml"]},
                "scripts": {"build": "exit 99"},  # MUST NEVER RUN under mode="results"!
                "dataframes": {
                    "crsp_restricted": {"path": "./_data/crsp_restricted.parquet", "docs": "Restricted CRSP."}
                },
            },
        )
        # WRDS's own lead signs off on the method, in WRDS's repository
        reviews.add_review(
            wrds,
            "claim/factor_alpha",
            scope="definition",
            extra_fields={"reviewer": "wrds-lead", "reviewer_type": "human", "verdict": "approved"},
        )
        _init_git(wrds, "wrds v1")

        # --- Downstream Report Repo ---
        report = root / "quarterly_report"
        report.mkdir()
        (report / "README.md").write_text("# Quarterly Report\n", encoding="utf-8")
        (report / "claims").mkdir()
        (report / "_output").mkdir()
        _write_toml(
            report / "claims" / "exec_data.toml",
            {"excess_spread": {"value": 36.0, "unit": "bps"}},
        )
        _write_toml(
            report / "claims" / "exec_claims.toml",
            {
                "claims": {
                    "executive_summary": {
                        "name": "Executive Summary Spread",
                        "body": (
                            "HML alpha is [36.0 bps](#excess_spread) vs 10Y benchmark "
                            "[4.25%](cb:fred:claim/yields#ten_year) and WRDS source "
                            "[0.36%](cb:wrds:claim/factor_alpha#hml_alpha)."
                        ),
                        "data_path": "./claims/exec_data.toml",
                        "depends_on": ["fred:claim/yields", "wrds:claim/factor_alpha"],
                    }
                }
            },
        )
        _write_toml(
            report / "chartbook.toml",
            {
                "project": {
                    "id": "finm/quarterly_report",
                    "name": "FINM Quarterly Report",
                    "maintainer": "FINM Desk",
                    "includes": ["./claims/exec_claims.toml"],
                    "tex_files": ["./report.tex"],
                },
                "dependencies": {
                    "fred": {"id": "finm/fred_public"},
                    "wrds": {"git": str(wrds), "mode": "results"},
                },
                "policy": {
                    # The rule covers the claims pinned from dependencies too; WRDS's own reviews count
                    "dependencies": {"reviews": "adopt"},
                    "reviews": [
                        {
                            "label": "IV&V sign-off",
                            "kinds": ["claim"],
                            "scope": "definition",
                            "min_count": 1,
                            "match": {"reviewer_type": "human", "verdict": "approved"},
                        }
                    ],
                },
            },
        )

        # Pin both dependencies: wrds pins via bare git with ZERO checkout & ZERO build!
        pin_rep = lock.pin(report, store=store)
        assert not pin_rep.problems, pin_rep.problems
        assert not (gcache.root / "work").exists()  # zero git worktree checkout!

        # FRED commits no reviews: the desk vouches for all of it, at the commit the lock pins
        fred_review = reviews.add_review(
            report, "fred", extra_fields={"reviewer": "finm-desk", "reviewer_type": "human", "verdict": "approved"}
        )
        assert fred_review.scope == "pipeline"

        # User Python script reads claims via claims.load() and generates LaTeX tabular fragment
        wrds_claim = claims.load("wrds:claim/factor_alpha", project_dir=report)
        fred_claim = claims.load("fred:claim/yields", project_dir=report)
        tabular_tex = (
            "\\begin{tabular}{lr}\n"
            "Metric & Value \\\\\n"
            f"10Y Yield & \\cbcheck{{{fred_claim['ten_year'].value:.2f}\\%}}{{fred:claim/yields#ten_year}} \\\\\n"
            f"HML Alpha & \\cbcheck{{{wrds_claim['hml_alpha'].as_unit('pct'):.2f}\\%}}{{wrds:claim/factor_alpha#hml_alpha}} \\\\\n"
            "\\end{tabular}\n"
        )
        (report / "_output" / "summary_tabular.tex").write_text(tabular_tex, encoding="utf-8", newline="\n")
        (report / "report.tex").write_text(
            "\\section{Results}\n"
            "Headline excess spread is \\cbcheck{36.0 bps}{claim/executive_summary#excess_spread}.\n"
            "\\input{_output/summary_tabular}\n",
            encoding="utf-8",
            newline="\n",
        )

        # Record human method + text reviews AND an AI review
        reviews.add_review(
            report,
            "claim/executive_summary",
            scope="method",
            extra_fields={"reviewer": "prof-bejarano", "reviewer_type": "human", "verdict": "approved"},
        )
        reviews.add_review(
            report,
            "claim/executive_summary",
            scope="text",
            extra_fields={"reviewer": "analyst-1", "reviewer_type": "human", "verdict": "approved"},
        )
        reviews.add_review(
            report,
            "claim/executive_summary",
            scope="text",
            extra_fields={"reviewer": "copilot-audit", "reviewer_type": "ai", "verdict": "checked"},
        )
        _init_git(report, "report v1")
        config.record_trust(report, "run", id="finm/quarterly_report")

        # 1. Verify \cbcheck and generate auto-numbered fact-checker appendix
        runner = CliRunner()
        app_path = report / "_output" / "appendix.tex"
        tex_res = runner.invoke(
            cli_main,
            ["claims", "check-tex", "--appendix", str(app_path), "--project-dir", str(report)],
        )
        assert tex_res.exit_code == 0, tex_res.output
        assert "3 \\cbcheck citations verified" in tex_res.output
        app_text = app_path.read_text(encoding="utf-8")
        assert r"executive\_summary" in app_text and r"factor\_alpha" in app_text

        # 2. Layer 1 audit passes (and remote WRDS verifier is NEVER executed — skipped!)
        audit_res = runner.invoke(
            cli_main,
            ["claims", "audit", "--json", "--project-dir", str(report)],
        )
        assert audit_res.exit_code == 0, audit_res.output
        audit_json = answer(audit_res)
        assert audit_json["passed"] is True
        assert audit_json["assets"][0]["tex_check_count"] == 1  # local claim hit in report.tex
        assert audit_json["assets"][0]["unprovenanced_ids"] == []  # lineage comes from depends_on + chartbook.lock

        # Auditing the remote WRDS claim with --run-verifiers skips remote verifier (exit 99 never runs!)
        remote_audit = audit.audit_claims(report, target="wrds:claim/factor_alpha", run_verifiers=True)
        assert remote_audit.claims[0].verifiers[0].status == "skipped"

        # 3. Build site with React default writer AND Sphinx writer
        rep_idx = index.build_index(load_manifest(report))
        _validate_index(rep_idx)

        react_out = root / "finm_react_site"
        ReactWriter(rep_idx, docs_src_dir=report / "_docs_src", theme="pipeline").write(react_out)
        site_data = _extract_react_site_data(react_out / "site.js")
        c_view = next(a for a in site_data["records"] if a["id"] == "finm/quarterly_report:claim/executive_summary")
        assert c_view["spec_hash"].startswith("sha256:")
        assert len(c_view["reviews"]) == 3
        assert "#excess_spread" in c_view["body_cb_links"]

        sphinx_w = SphinxWriter(rep_idx, docs_src_dir=report / "_docs_src", theme="pipeline")
        claim_md = sphinx_w.claim_page("finm/quarterly_report:claim/executive_summary")
        assert "## Values" in claim_md
        assert "## Reviews" in claim_md
        assert "| Checksum | `sha256:" in claim_md and "Fingerprint" not in claim_md

        # 4. Simulate data refresh on local executive_summary claim (36.0 -> 41.5 bps):
        # - LaTeX \cbcheck MUST now fail (stale prose caught!)
        # - The human review of the method stays FRESH (policy still passes!)
        # - The text says a number that is no longer the stored one, so nobody has reviewed it
        claims.write("executive_summary", {"excess_spread": {"value": 41.5, "unit": "bps"}}, project_dir=report)
        stale_tex = runner.invoke(cli_main, ["claims", "check-tex", "--project-dir", str(report)])
        assert stale_tex.exit_code == 1

        refreshed_audit = audit.audit_claims(report)
        assert not refreshed_audit.ok  # stale inline + stale tex caught!
        own_rev = refreshed_audit.claims[0].own_reviews
        assert own_rev is not None
        assert len(own_rev.current["method"]) == 1 and len(own_rev.current["text"]) == 0 and len(own_rev.stale["text"]) == 2
        assert refreshed_audit.policy_violations == []  # the rule about the method is still met


    def test_benchmark_2_paperlib_fama_french_table6_catalog_diff_and_sites(self, isolated_env, monkeypatch):
        """PaperLib Fama-French (1993) Table 6 benchmark:
        - Keyed CSV [tables.*] (`published`, `replicated`, `extended`) with per-column units
        - Cross-linked prose with `pct/mo` <-> `bps/mo` dimensional unit conversion
        - Two snapshots in a catalog demonstrating zero-data-read cell-level claim diff
        - Clean React default writer + Sphinx writer rendering
        """
        stand_in_shell(isolated_env["root"], monkeypatch)  # the React shell, as CI builds none for these
        root = isolated_env["root"]
        store = isolated_env["store"]
        proj = root / "ff1993"
        proj.mkdir()
        (proj / "README.md").write_text("# Fama-French (1993) Table 6 Replication\n", encoding="utf-8")
        (proj / "claims").mkdir()

        (proj / "claims" / "table6_published.csv").write_text(
            "portfolio,alpha,t_stat,r2\n"
            "S1B1,0.44,2.85,0.91\n"
            "S5B5,-0.12,-1.10,0.95\n",
            encoding="utf-8",
            newline="\n",
        )
        (proj / "claims" / "table6_replicated.csv").write_text(
            "portfolio,alpha,t_stat,r2\n"
            "S1B1,0.43,2.80,0.91\n"
            "S5B5,-0.11,-1.05,0.95\n",
            encoding="utf-8",
            newline="\n",
        )
        (proj / "claims" / "table6_extended.csv").write_text(
            "portfolio,alpha,t_stat,r2\n"
            "S1B1,0.38,2.40,0.90\n"
            "S5B5,-0.09,-0.92,0.94\n",
            encoding="utf-8",
            newline="\n",
        )

        ff_units = {"alpha": "pct/mo", "t_stat": "stat", "r2": "decimal"}

        def manifest(extended_name: str, extended_alpha: str) -> dict:
            # 0.7.0: keyed CSVs are first-class [tables.*] assets; prose citing them is a claim
            return {
                "project": {"id": "paperlib/ff1993", "name": "Fama-French 1993", "maintainer": "PaperLib"},
                "tables": {
                    "table6_published": {
                        "name": "Table 6 (Published 1963-1991)",
                        "path": "./claims/table6_published.csv",
                        "key_col": "portfolio",
                        "units": ff_units,
                    },
                    "table6_replicated": {
                        "name": "Table 6 (Replicated 1963-1991)",
                        "path": "./claims/table6_replicated.csv",
                        "key_col": "portfolio",
                        "units": ff_units,
                        "depends_on": ["table/table6_published"],
                    },
                    "table6_extended": {
                        "name": extended_name,
                        "path": "./claims/table6_extended.csv",
                        "key_col": "portfolio",
                        "units": ff_units,
                        "depends_on": ["table/table6_replicated"],
                    },
                },
                "claims": {
                    "replication": {
                        "name": "Replication of Table 6",
                        "body": (
                            "Replicated S1B1 alpha is [43 bps/mo](cb:table/table6_replicated#S1B1/alpha), within 1 bp of "
                            "published [44 bps/mo](cb:table/table6_published#S1B1/alpha) "
                            "([0.44 pct/mo](cb:table/table6_published#S1B1/alpha)); the extended sample gives "
                            f"[{extended_alpha} pct/mo](cb:table/table6_extended#S1B1/alpha)."
                        ),
                        "depends_on": ["table/table6_published", "table/table6_replicated", "table/table6_extended"],
                    }
                },
            }

        _write_toml(proj / "chartbook.toml", manifest("Table 6 (Extended 1963-2025)", "0.38"))
        _init_git(proj, "ff1993 v1")

        # Verify unit conversion via the audit (cross-linked prose is checked against the tables)
        assert audit.audit_claims(proj).ok

        # Snapshot 1
        snap1 = snapshot.make(proj, store=store)
        idx1 = index.build_index(load_manifest(proj))

        # Update extended sample (simulate 2026 refresh) and take Snapshot 2
        (proj / "claims" / "table6_extended.csv").write_text(
            "portfolio,alpha,t_stat,r2\n"
            "S1B1,0.35,2.21,0.90\n"
            "S5B5,-0.08,-0.85,0.94\n",
            encoding="utf-8",
            newline="\n",
        )
        _write_toml(proj / "chartbook.toml", manifest("Table 6 (Extended 1963-2026)", "0.35"))
        _commit(proj, "ff1993 v2")
        snap2 = snapshot.make(proj, store=store)
        assert snap2.snapshot.commit != snap1.snapshot.commit
        idx2 = index.build_index(load_manifest(proj))

        # Zero-data-read indexdiff shows exact cell deltas
        diff_text = indexdiff.format_diff(indexdiff.diff(idx1, idx2))
        assert "cell S1B1/alpha: 0.38 -> 0.35 pct/mo" in diff_text
        assert "cell S5B5/alpha: -0.09 -> -0.08 pct/mo" in diff_text

        # Catalog enrichment across both snapshots + React & Sphinx builds
        cat_dir = root / "paperlib_catalog"
        cat_dir.mkdir()
        _write_toml(
            cat_dir / "catalog.toml",
            {
                "project": {"id": "paperlib/catalog", "name": "PaperLib", "type": "catalog"},
                "stores": {"local": {"url": str(store.root)}},
            },
        )
        cat_manifest = load_manifest(cat_dir)
        cat_idx = index.build_index(cat_manifest)

        ext_hub = next(r for r in cat_idx["records"] if r["id"] == "paperlib/ff1993:table/table6_extended")
        assert len(ext_hub["snapshots"]) == 2
        assert ext_hub["snapshots"][0]["changed"] is True

        react_out = root / "paperlib_react_site"
        ReactWriter(cat_idx, docs_src_dir=cat_dir / "_docs_src", theme="catalog").write(react_out)
        site_data = _extract_react_site_data(react_out / "site.js")
        assert any(a["id"] == "paperlib/ff1993:table/table6_published" for a in site_data["records"])

        sphinx_w = SphinxWriter(cat_idx, docs_src_dir=cat_dir / "_docs_src", theme="catalog")
        hub_md = sphinx_w.page(ext_hub)
        assert "## Table" in hub_md
        assert "## History" in hub_md
        assert "S1B1" in hub_md

        # The thin chartbook.tables API (spec §3.6) reads a cell with unit conversion
        from chartbook import tables

        pub_alpha = tables.get("table/table6_published#S1B1/alpha", project_dir=proj)
        assert pytest.approx(pub_alpha.as_unit("bps/mo"), rel=1e-6) == 44.0


# ---------------------------------------------------------------------------
# Reviews of a dependency's assets: own, adopted, or of the whole dependency
# ---------------------------------------------------------------------------

_SIGN_OFF = {
    "label": "Method signed off",
    "kinds": ["claim"],
    "scope": "definition",
    "min_count": 1,
    "match": {"reviewer_type": "human", "verdict": "approved"},
}
_APPROVED = {"reviewer": "lead", "reviewer_type": "human", "verdict": "approved"}


def _upstream_with_a_claim(root: Path, body: str = "Rates peaked at [5.0%](#peak).") -> Path:
    rates = root / "rates"
    (rates / "claims").mkdir(parents=True)
    (rates / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
    _write_toml(rates / "claims" / "peak.toml", {"peak": {"value": 5.0, "unit": "pct"}})
    _write_toml(
        rates / "chartbook.toml",
        {
            "project": {"id": "acme/rates", "name": "Rates"},
            "claims": {"peak": {"name": "Peak", "body": body, "data_path": "./claims/peak.toml"}},
        },
    )
    return rates


def _report_on(root: Path, dependency: dict, policy: dict) -> Path:
    report = root / "report"
    report.mkdir()
    (report / "README.md").write_text("# Report\n", encoding="utf-8", newline="\n")
    _write_toml(
        report / "chartbook.toml",
        {
            "project": {"id": "acme/report", "name": "Report"},
            "dependencies": {"rates": dependency},
            "policy": {"reviews": [_SIGN_OFF], **policy},
        },
    )
    return report


def _violations(report: Path, store) -> list[str]:
    from chartbook.check import check_reviews_and_verifiers

    found = [v.message for v in audit.audit_claims(report, store=store).policy_violations]
    assert bool(found) == bool(check_reviews_and_verifiers(load_manifest(report), report))
    return found


class TestReviewsOfDependencies:
    def test_a_rule_covers_the_claims_a_dependency_pins(self, isolated_env):
        root, store = isolated_env["root"], isolated_env["store"]
        rates = _upstream_with_a_claim(root)
        _init_git(rates)
        report = _report_on(root, {"git": str(rates), "mode": "results"}, {})
        assert not lock.pin(report, store=store).problems
        (said,) = _violations(report, store)
        assert said.startswith("requires >= 1 current method review")

        # A review here of the pinned claim meets it
        reviews.add_review(report, "rates:claim/peak", scope="method", extra_fields=_APPROVED)
        assert _violations(report, store) == []

    def test_a_paper_cloned_with_its_lockfile_is_told_to_fetch_and_not_to_move_its_pins(self, isolated_env, monkeypatch):
        """The audit said that the dependency declares no such dataframe, and to type `lock inputs --update`: the pins would have moved."""
        from click.testing import CliRunner

        from chartbook.cli import main
        from chartbook.gitcache import default_git_cache
        from tests.fixtures import remove_tree

        root, store = isolated_env["root"], isolated_env["store"]
        rates = _upstream_with_a_claim(root)
        raw = tomli.loads((rates / "chartbook.toml").read_text(encoding="utf-8"))
        raw["dataframes"] = {"curve": {"path": "./_data/curve.parquet", "docs": "The curve."}}
        raw["claims"]["peak"]["depends_on"] = ["dataframe/curve"]
        _write_toml(rates / "chartbook.toml", raw)
        _init_git(rates)
        report = _report_on(root, {"git": str(rates), "mode": "results"}, {})
        raw = tomli.loads((report / "chartbook.toml").read_text(encoding="utf-8"))
        raw["claims"] = {"high": {"name": "High", "body": "Rates were high.", "depends_on": ["rates:claim/peak"]}}
        _write_toml(report / "chartbook.toml", raw)
        assert not lock.pin(report, store=store).problems
        pinned = (report / "chartbook.lock").read_bytes()
        remove_tree(default_git_cache().root)  # another computer

        monkeypatch.chdir(report)
        said = CliRunner().invoke(main, ["audit"]).output
        assert "is not on this computer yet." in said and "declares no dataframe" not in said and "--update" not in said, said
        assert "To fetch it, at the commit that is pinned:\n  chartbook lock inputs\n" in said, said
        fetched = CliRunner().invoke(main, ["lock", "inputs"])
        assert fetched.exit_code == 0 and (report / "chartbook.lock").read_bytes() == pinned, fetched.output
        assert "could not be read" not in CliRunner().invoke(main, ["audit"]).output

    def test_a_license_that_has_ended_fails_where_the_data_are_read_and_is_said_where_they_lie_behind(self, isolated_env):
        """The audit did not look at the license of a dataframe once chartbook.lock pinned it, and failed on one that only the dependency reads."""
        root, store = isolated_env["root"], isolated_env["store"]
        rates = _upstream_with_a_claim(root)
        raw = tomli.loads((rates / "chartbook.toml").read_text(encoding="utf-8"))
        (rates / "_data").mkdir()
        pl.DataFrame({"x": [1]}).write_parquet(rates / "_data/curve.parquet")
        raw["dataframes"] = {"curve": {"path": "./_data/curve.parquet", "docs": "The curve.", "license_expiration": "2020-01-01"}}
        raw["claims"]["peak"]["depends_on"] = ["dataframe/curve"]
        _write_toml(rates / "chartbook.toml", raw)
        _init_git(rates)
        snapshot.make(rates, store=store)
        for mode, on, ok in (({}, "rates:dataframe/curve", False), ({"mode": "results"}, "rates:claim/peak", True)):
            report = root / f"of_{len(mode)}"
            report.mkdir()
            (report / "README.md").write_text("# Report\n", encoding="utf-8")
            _write_toml(report / "chartbook.toml", {
                "project": {"id": "acme/report", "name": "Report"}, "dependencies": {"rates": {"path": "../rates", **mode}},
                "claims": {"high": {"name": "High", "body": "Rates were high.", "depends_on": [on]}},
            })
            _init_git(report)
            assert not lock.pin(report, store=store).problems
            audited = audit.audit_claims(report, store=store)
            said = audit.format_audit_report(audited)
            assert audited.ok is ok and f"{'!' if ok else '✗'} the license of rates:curve: license expired" in said, said

    def test_adopt_counts_the_reviews_a_dependency_commits_and_own_does_not(self, isolated_env):
        root, store = isolated_env["root"], isolated_env["store"]
        rates = _upstream_with_a_claim(root)
        reviews.add_review(rates, "claim/peak", scope="method", extra_fields=_APPROVED)
        _init_git(rates)
        report = _report_on(root, {"git": str(rates), "mode": "results"}, {})
        assert not lock.pin(report, store=store).problems
        assert len(_violations(report, store)) == 1  # "own" is the default

        raw = tomli.loads((report / "chartbook.toml").read_text(encoding="utf-8"))
        raw["policy"]["dependencies"] = {"reviews": "adopt"}
        _write_toml(report / "chartbook.toml", raw)
        assert _violations(report, store) == []

        # The method changes upstream with no new review: once the pin moves, the adopted review is stale
        raw_up = tomli.loads((rates / "chartbook.toml").read_text(encoding="utf-8"))
        raw_up["claims"]["peak"]["docs"] = "From the daily series."
        _write_toml(rates / "chartbook.toml", raw_up)
        _commit(rates, "Another method")
        assert _violations(report, store) == []  # still pinned at the reviewed commit
        assert not lock.update(report, store=store).problems
        assert len(_violations(report, store)) == 1

    def test_adopt_reads_a_path_dependency_at_its_pinned_commit(self, isolated_env):
        root, store = isolated_env["root"], isolated_env["store"]
        rates = _upstream_with_a_claim(root)
        reviews.add_review(rates, "claim/peak", scope="method", extra_fields=_APPROVED)
        _init_git(rates)
        report = _report_on(root, {"path": "../rates", "mode": "results"}, {"dependencies": {"reviews": "adopt"}})
        assert not lock.pin(report, store=store).problems
        assert _violations(report, store) == []

    def test_adopt_reads_the_reviews_a_pinned_snapshot_recorded(self, isolated_env):
        """A store dependency whose name here is not its ID: the snapshot's reviews are of the same assets."""
        root, store = isolated_env["root"], isolated_env["store"]
        rates = _upstream_with_a_claim(root)
        reviews.add_review(rates, "claim/peak", scope="method", extra_fields=_APPROVED)
        _init_git(rates)
        snapshot.make(rates, store=store)
        report = _report_on(root, {"id": "acme/rates"}, {"dependencies": {"reviews": "adopt"}})
        assert not lock.pin(report, store=store).problems
        assert _violations(report, store) == []

    def test_a_review_of_a_whole_dependency_holds_until_the_pin_moves(self, isolated_env):
        root, store = isolated_env["root"], isolated_env["store"]
        rates = _upstream_with_a_claim(root)
        first = _init_git(rates)
        report = _report_on(root, {"git": str(rates), "mode": "results"}, {})
        assert not lock.pin(report, store=store).problems

        with pytest.raises(ValueError, match="takes no --scope"):
            reviews.add_review(report, "rates", scope="value", extra_fields=_APPROVED)
        entry = reviews.add_review(report, "rates", extra_fields=_APPROVED)
        assert entry.scope == reviews.PIPELINE_SCOPE and entry.target_hash == f"commit:{first}"
        written = tomli.loads((report / "reviews" / "rates.toml").read_text(encoding="utf-8"))
        assert {k: written["review"][0][k] for k in ("pipeline", "commit")} == {"pipeline": "rates", "commit": first}
        assert _violations(report, store) == []

        _write_toml(rates / "claims" / "peak.toml", {"peak": {"value": 5.1, "unit": "pct"}})
        _commit(rates, "Refresh")
        assert not lock.update(report, store=store).problems
        assert len(_violations(report, store)) == 1  # of the old commit: stale

    def test_a_name_that_is_both_a_dependency_and_an_asset_is_refused(self, isolated_env):
        root, store = isolated_env["root"], isolated_env["store"]
        rates = _upstream_with_a_claim(root)
        _init_git(rates)
        report = _report_on(root, {"git": str(rates), "mode": "results"}, {})
        raw = tomli.loads((report / "chartbook.toml").read_text(encoding="utf-8"))
        raw["dataframes"] = {"rates": {"path": "./_data/rates.parquet", "docs": "A dataframe of the same name."}}
        _write_toml(report / "chartbook.toml", raw)
        assert not lock.pin(report, store=store).problems
        with pytest.raises(ValueError, match="names both a dependency and an asset"):
            reviews.add_review(report, "rates", extra_fields=_APPROVED)

    def test_a_dependency_with_no_pin_cannot_be_reviewed_whole(self, isolated_env):
        root = isolated_env["root"]
        rates = _upstream_with_a_claim(root)
        _init_git(rates)
        report = _report_on(root, {"git": str(rates), "mode": "results"}, {})
        with pytest.raises(ValueError, match="Run `chartbook lock inputs` first"):
            reviews.add_review(report, "rates", extra_fields=_APPROVED)

    def test_the_command_says_what_a_review_of_a_whole_dependency_covers(self, isolated_env):
        root, store = isolated_env["root"], isolated_env["store"]
        rates = _upstream_with_a_claim(root)
        first = _init_git(rates)
        report = _report_on(root, {"git": str(rates), "mode": "results"}, {})
        assert not lock.pin(report, store=store).problems
        result = CliRunner().invoke(
            cli_main,
            ["review", "add", "rates", "--set", "reviewer=lead", "--set", "verdict=approved", "--project-dir", str(report)],
        )
        assert result.exit_code == 0, result.output
        assert f"Added a review of all of rates, at commit {first[:7]}: " in result.output


class TestAuditOfTables:
    """A table's own data problems and the warnings of its \\cbcheck citations reach `chartbook audit`."""

    def test_a_tables_data_problems_and_star_warnings_are_said(self, isolated_env):
        from tests.test_texir import _pipeline

        folder = _pipeline(isolated_env["root"] / "paper")
        raw = (folder / "chartbook.toml").read_text(encoding="utf-8")
        raw += '\n[tables.returns]\npath = "./tables/returns.csv"\nkey_cols = ["k"]\n'
        (folder / "chartbook.toml").write_text(raw, encoding="utf-8", newline="\n")
        (folder / "tables" / "returns.csv").write_text("k,alpha\na,1\na,2\n", encoding="utf-8", newline="\n")
        (folder / "tables" / "t2.toml").write_text(
            "[ols]\nbeta = { value = 0.42, se = 0.08, p_value = 0.5 }\n", encoding="utf-8", newline="\n"
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            report = audit.audit_assets(folder, target="table/returns")
        (returns,) = report.claims
        assert not returns.ok and any("duplicate" in err.lower() for err in returns.inline_errors)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            whole = audit.audit_assets(folder)
        assert any("p-value is 0.5" in said for said in whole.warnings)
        assert "p-value is 0.5" in audit.format_audit_report(whole)

    def test_a_star_warning_is_said_once(self, isolated_env):
        """The report says it; the run of the claims checks inside the audit does not warn it as well."""
        from tests.test_texir import _pipeline

        folder = _pipeline(isolated_env["root"] / "paper")
        (folder / "tables" / "t2.toml").write_text(
            "[ols]\nbeta = { value = 0.42, se = 0.08, p_value = 0.5 }\n", encoding="utf-8", newline="\n"
        )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            report = audit.audit_assets(folder)
        assert sum("p-value is 0.5" in said for said in report.warnings) == 1
        assert not [w for w in caught if "p-value is 0.5" in str(w.message)]
        # `chartbook run --check` has no report: there it is still warned
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            check.check_claims(load_manifest(folder), folder)
        assert [w for w in caught if "p-value is 0.5" in str(w.message)]


@pytest.mark.parametrize("match, by_a_program", [
    ("", True),
    ('{ reviewer_type = "ai" }', True),
    ('{ reviewer_type = ["human", "ai"] }', True),
    ('{ reviewer_type = "bot", role = "referee" }', True),
    ('{ replicated = true, seed = 7, method = ["reran", "read"] }', True),
    ('{ verdict = ["approved", "fine"] }', True),
    ('{ reviewer_type = "human" }', False),
    ('{ reviewer_type = "human", role = "lead" }', False),
    ('{ reviewer = ["ann", "sam"] }', False),
    ('{ verdict = "replicated" }', False),
])
def test_a_line_that_review_ls_gives_a_program_meets_the_rule_or_there_is_none(tmp_path, match, by_a_program):
    """Where the rule asked for a person, the line said `reviewer_type=ai`: typed, it changed nothing, and was given again."""
    import shlex

    (tmp_path / "README.md").write_text("# P\n", encoding="utf-8")
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/p"\n[claims.a]\nname = "A"\nbody = "It rose."\n[[policy.reviews]]\nkinds = ["claim"]\nscope = "text"\n' + (f"match = {match}\n" if match else ""), encoding="utf-8",
    )

    def typed(*words):
        return CliRunner().invoke(cli_main, [*words, "--project-dir", str(tmp_path)])

    def left():
        return json.loads(typed("review", "ls", "--json").stdout)["result"]["todo"]

    (item,) = left()
    assert (item["to_type"] is not None) is by_a_program, item
    if not by_a_program:
        assert "the rule asks for" in item["why"] and "reviewer_type=ai" not in typed("review", "ls").output
        return
    done = typed(*shlex.split(item["to_type"])[1:])
    assert done.exit_code == 0, done.output
    assert left() == []
