"""Tests for Slice 3: claim locking, ``mode = "results"`` dependencies, claims-only
snapshots, provenance stamps, and zero-data-read claim catalog diffs.
"""

from __future__ import annotations

import json
import os
import subprocess
import warnings
from pathlib import Path

import jsonschema
import pytest
import tomli_w

from chartbook import check, claims, data, hubs, index, indexdiff, lineage, lock, run, snapshot, tables
from chartbook.errors import AssetNotPinnedError
from chartbook.gitcache import GitCache, GitError
from chartbook.manifest import load_manifest
from chartbook.resolve import resolve
from chartbook.store import FolderStore


def _git(directory: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *arguments],
        cwd=directory,
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout.strip()


def _commit(repository: Path, message: str) -> str:
    _git(repository, "add", "-A")
    _git(repository, "commit", "--quiet", "-m", message)
    return _git(repository, "rev-parse", "HEAD")


def _write_toml(path: Path, table: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")


def _statuses(report, dependency=None) -> dict:
    return {
        event.asset.split(":", 1)[1]: event.status
        for event in report.events
        if event.asset and dependency in (None, event.dependency)
    }


def _whole(report, dependency=None) -> list:
    return [
        (event.status, event.detail)
        for event in report.events
        if event.asset is None and dependency in (None, event.dependency)
    ]


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def store(work, monkeypatch):
    s = FolderStore(work / "store")
    monkeypatch.setenv("CHARTBOOK_STORE", str(s.root))
    return s


@pytest.fixture
def cache(work, monkeypatch):
    c = GitCache(work / "git-cache")
    monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(c.root))
    return c


@pytest.fixture
def finm_upstream(work):
    """FINM-style upstream repo: gitignored WRDS Parquet + committed multi-file claims."""
    repo = work / "finm_wrds"
    repo.mkdir()
    (repo / ".gitignore").write_text("/_data/\n", encoding="utf-8", newline="\n")
    (repo / "_data").mkdir()
    # Restricted WRDS data: built locally, gitignored, never committed or placed in shared store
    (repo / "_data" / "wrds_crsp.parquet").write_bytes(b"restricted-wrds-bytes-never-committed")

    _write_toml(
        repo / "chartbook.toml",
        {
            "project": {
                "id": "finm/wrds",
                "title": "FINM WRDS Upstream",
                "includes": ["./claims/*.toml"],
            },
            "dataframes": {
                "wrds_crsp": {
                    "path": "./_data/wrds_crsp.parquet",
                    "docs": "Restricted WRDS CRSP panel.",
                }
            },
            # 0.7.0: a keyed CSV is a first-class [tables.*] asset, no longer a claim
            "tables": {
                "ff_table6": {
                    "name": "Fama-French Table 6",
                    "path": "./claims/data/ff6.csv",
                    "key_col": "portfolio",
                    "units": {"alpha": "pct/mo", "t_alpha": "stat"},
                    "depends_on": ["dataframe/wrds_crsp"],
                }
            },
            "claims": {
                "inline_note": {
                    "name": "Inline Methodology Note",
                    "body": "Sample covers [240 months](#n_months) of monthly returns.",
                    "data": {"n_months": {"value": 240, "unit": "month"}},
                }
            },
        },
    )

    # Multi-file claims (TOML payload; the keyed CSV is the [tables.ff_table6] asset)
    _write_toml(
        repo / "claims" / "spreads.toml",
        {
            "claims": {
                "credit_spreads": {
                    "name": "Credit Spreads Change",
                    "body": "IG OAS widened [21.2 bps](#ig_chg) while HY OAS narrowed [7.9 bps](#hy_chg).",
                    "data_path": "./claims/data/spreads.toml",
                    "depends_on": ["dataframe/wrds_crsp"],
                },
            }
        },
    )

    _write_toml(
        repo / "claims" / "data" / "spreads.toml",
        {
            "ig_chg": {"value": 21.2, "unit": "bps"},
            "hy_chg": {"value": -7.9, "unit": "bps"},
        },
    )
    (repo / "claims" / "data" / "ff6.csv").write_text(
        "portfolio,alpha,t_alpha\nS1B1,0.42,2.81\nS5B5,-0.11,-1.05\n",
        encoding="utf-8",
        newline="\n",
    )

    _git(repo, "init", "--quiet", "-b", "main")
    _commit(repo, "Initial FINM WRDS claims")
    _git(repo, "tag", "v1")
    return repo


def _lock_schema() -> dict:
    schema_path = Path(lock.__file__).resolve().parent / "schemas" / "chartbook" / "lock" / "v4.json"
    return json.loads(schema_path.read_text(encoding="utf-8"))


class TestModeClaimsGit:
    """Zero-build, zero-checkout ``mode = "results"`` git dependencies."""

    def test_finm_zero_build_zero_checkout_end_to_end(self, work, finm_upstream, store, cache):
        downstream = work / "report"
        _write_toml(
            downstream / "chartbook.toml",
            {
                "project": {"id": "finm/report", "title": "Midterm Report"},
                "dependencies": {
                    "finm/wrds": {"git": "../finm_wrds", "mode": "results"},
                },
            },
        )
        (downstream / "paper.tex").write_text(
            (
                r"\documentclass{article}\begin{document}"
                r"IG OAS widened \cbcheck{21.2 bps}{finm/wrds:claim/credit_spreads#ig_chg} "
                r"and small-value alpha was \cbcheck{42 bps/mo}{finm/wrds:table/ff_table6#S1B1/alpha}."
                r"\end{document}"
            ),
            encoding="utf-8",
            newline="\n",
        )

        # 1. Pin claims directly from bare git object database (ZERO checkout!)
        report = lock.pin(downstream, store, git_cache=cache)
        statuses = _statuses(report, "finm/wrds")
        # 0.7.0 (spec §5): results mode pins claims and structured tables
        assert statuses == {
            "claim/credit_spreads": "pinned",
            "table/ff_table6": "pinned",
            "claim/inline_note": "pinned",
        }
        assert not (cache.root / "checkouts").exists(), "mode='results' must never create a git working-tree checkout"

        # 2. Lockfile validates against v2 schema and records ONLY Claim assets
        raw_lock = json.loads((downstream / lock.LOCK_FILE).read_text(encoding="utf-8"))
        jsonschema.validate(raw_lock, _lock_schema())
        locked = lock.read_lock(downstream)
        dep_entry = next(d for d in locked.dependencies if d["id"] == "finm/wrds")
        assert dep_entry["mode"] == "results"
        assert all(a["kind"] in ("Claim", "Table") for a in locked.assets.values())
        assert all("wrds_crsp" not in aid for aid in locked.assets)

        # 3. Store holds canonical _chartbook/claims/<name>/ bundles and verifies cleanly
        assert store.verify() == []
        for asset in locked.assets.values():
            kept = store.files(asset["content_hash"], "finm/wrds")
            inside = {f.relative: f.location for f in kept.files}
            assert "definition.json" in inside and inside["definition.json"].is_file()

        # 4. lock.verify (pin --check) succeeds with zero problems
        verified = lock.verify(downstream, store)
        assert verified.problems == [], [p.message for p in verified.problems]
        assert verified.pins == 3

        # and `run --check` does not ask for a fetch that would never come
        with warnings.catch_warnings(record=True) as said:
            warnings.simplefilter("always")
            check.check_dependencies(load_manifest(downstream), downstream)
        assert not [one for one in said if "fetched here" in str(one.message)]

        # 5. run.plan skips mode="results" dependencies completely (zero upstream build)
        steps = run.plan(downstream, git_cache=cache)
        assert [step.id for step in steps] == ["finm/report"]
        assert not (cache.root / "checkouts").exists()

        # 6. Python API loads, converts units, reads keyed CSV, and surfaces provenance
        spread_data = claims.load("finm/wrds:claim/credit_spreads", project_dir=downstream)
        assert spread_data["ig_chg"].value == pytest.approx(21.2)
        assert spread_data["ig_chg"].unit == "bps"
        as_pct = claims.get("finm/wrds:claim/credit_spreads#ig_chg", as_unit="pct", project_dir=downstream)
        assert float(as_pct) == pytest.approx(0.212)

        ff_alpha = tables.get("finm/wrds:table/ff_table6#S1B1/alpha", as_unit="bps/mo", project_dir=downstream)
        assert float(ff_alpha) == pytest.approx(42.0)

        meta = claims.meta("finm/wrds:claim/credit_spreads", project_dir=downstream)
        # 0.7.0: provenance_path is gone; lineage is depends_on
        assert any("wrds_crsp" in str(dep) for dep in meta["depends_on"])

        # 7. LaTeX \cbcheck checks pass directly against pinned upstream claims
        tex_results = claims.check_tex_files([downstream / "paper.tex"], downstream)
        assert len(tex_results) == 2
        assert all(r.ok for r in tex_results), [r.message for r in tex_results if not r.ok]

        # 8. Requesting a non-claim asset from a mode="results" dependency fails loudly & clearly
        with pytest.raises(AssetNotPinnedError) as exc_info:
            resolve("finm/wrds:wrds_crsp", start_dirs=[downstream])
        assert exc_info.value.reason == "results_only"
        assert 'mode = "results"' in str(exc_info.value)
        assert "chartbook lock inputs --update" in str(exc_info.value)

        with pytest.raises(AssetNotPinnedError) as exc_info2:
            data.load("finm/wrds:wrds_crsp", project_dir=downstream)
        assert exc_info2.value.reason == "results_only"

    def test_update_and_gc_claims_bundle(self, work, finm_upstream, store, cache, monkeypatch):
        downstream = work / "report"
        _write_toml(
            downstream / "chartbook.toml",
            {
                "project": {"id": "finm/report"},
                "dependencies": {"finm/wrds": {"git": "../finm_wrds", "mode": "results"}},
            },
        )
        lock.pin(downstream, store, git_cache=cache)
        v1_hash = lock.read_lock(downstream).assets["finm/wrds:claim/credit_spreads"]["content_hash"]

        # Update upstream claim values and commit
        _write_toml(
            finm_upstream / "claims" / "data" / "spreads.toml",
            {"ig_chg": {"value": 24.5, "unit": "bps"}, "hy_chg": {"value": -5.0, "unit": "bps"}},
        )
        _commit(finm_upstream, "Refresh spreads")

        # Plain pin keeps v1
        again = lock.pin(downstream, store, git_cache=cache)
        assert _statuses(again, "finm/wrds")["claim/credit_spreads"] == "kept"
        assert lock.read_lock(downstream).assets["finm/wrds:claim/credit_spreads"]["content_hash"] == v1_hash

        # pin --update moves to v2 without creating a checkout
        updated = lock.update(downstream, store=store, git_cache=cache)
        assert _statuses(updated, "finm/wrds")["claim/credit_spreads"] == "moved"
        v2_hash = lock.read_lock(downstream).assets["finm/wrds:claim/credit_spreads"]["content_hash"]
        assert v2_hash != v1_hash
        assert not (cache.root / "checkouts").exists()
        assert claims.get("finm/wrds:claim/credit_spreads#ig_chg", project_dir=downstream).value == pytest.approx(24.5)

        # GC sweeps v1 bundle safely once aged
        monkeypatch.setattr(FolderStore, "age_of", lambda self, h, now=None: lock.RECENT_SECONDS * 2)
        plan = lock.plan_gc(store)
        to_delete = {h for h, _ in plan.delete}
        assert v1_hash in to_delete
        assert v2_hash not in to_delete
        lock.run_gc(plan, store)
        assert not store.has(v1_hash)
        assert store.has(v2_hash)
        assert store.verify() == []

    def test_tagged_rev_git_mode_claims(self, work, finm_upstream, store, cache):
        # Commit v2 on main while downstream pins rev = "v1"
        _write_toml(
            finm_upstream / "claims" / "data" / "spreads.toml",
            {"ig_chg": {"value": 99.0, "unit": "bps"}, "hy_chg": {"value": -1.0, "unit": "bps"}},
        )
        _commit(finm_upstream, "v2 on main")

        downstream = work / "consumer"
        _write_toml(
            downstream / "chartbook.toml",
            {
                "project": {"id": "consumer"},
                "dependencies": {
                    "finm/wrds": {
                        "git": "../finm_wrds",
                        "rev": "v1",
                        "mode": "results",
                    }
                },
            },
        )
        report = lock.pin(downstream, store, git_cache=cache)
        assert _statuses(report, "finm/wrds")["claim/credit_spreads"] == "pinned"
        assert not (cache.root / "checkouts").exists()
        assert claims.get("finm/wrds:claim/credit_spreads#ig_chg", project_dir=downstream).value == pytest.approx(21.2)


class TestModeClaimsGitSecurity:
    """Bare-git blob reads must reject symlinks (120000) and submodules (160000)."""

    def test_rejects_symlink_claim_file_and_symlink_dir(self, work, store, cache):
        repo = work / "symlink_repo"
        (repo / "claims").mkdir(parents=True)
        (repo / "secret.toml").write_text('x = { value = 1, unit = "count" }\n', encoding="utf-8")
        os.symlink("../secret.toml", repo / "claims" / "leak.toml")
        _write_toml(
            repo / "chartbook.toml",
            {
                "project": {"id": "evil/sym"},
                "claims": {
                    "bad": {
                        "body": "Val [1](#x).",
                        "data_path": "./claims/leak.toml",
                    }
                },
            },
        )
        _git(repo, "init", "--quiet", "-b", "main")
        commit = _commit(repo, "Add symlinked claim data")

        # Direct gitcache check
        cache.resolve_bare(str(repo), commit, fetch=True)
        with pytest.raises(GitError, match="symlink"):
            cache.read_blobs(str(repo), commit, ["claims/leak.toml"])

        # End-to-end lock.pin refuses cleanly and creates zero checkout
        downstream = work / "consumer"
        _write_toml(
            downstream / "chartbook.toml",
            {
                "project": {"id": "consumer"},
                "dependencies": {"evil/sym": {"git": "../symlink_repo", "mode": "results"}},
            },
        )
        report = lock.pin(downstream, store, git_cache=cache)
        whole = _whole(report, "evil/sym")
        assert any(status == "unfetched" and "symlink" in detail for status, detail in whole), whole
        assert not (cache.root / "checkouts").exists()

    def test_rejects_symlink_parent_directory(self, work, cache):
        repo = work / "symlink_dir_repo"
        (repo / "real_dir").mkdir(parents=True)
        (repo / "real_dir" / "a.toml").write_text("v = 1\n", encoding="utf-8")
        os.symlink("real_dir", repo / "claims")
        _git(repo, "init", "--quiet", "-b", "main")
        commit = _commit(repo, "Symlink dir")

        cache.resolve_bare(str(repo), commit, fetch=True)
        with pytest.raises(GitError, match="symlink"):
            cache.read_blobs(str(repo), commit, ["claims/a.toml"])

    def test_rejects_gitlink_submodule(self, work, cache):
        # Create a child repo and add it as a gitlink (mode 160000) directly in the git index
        child = work / "child_repo"
        child.mkdir()
        (child / "f.toml").write_text("x = 1\n", encoding="utf-8")
        _git(child, "init", "--quiet", "-b", "main")
        child_commit = _commit(child, "child")

        parent = work / "parent_repo"
        parent.mkdir()
        _write_toml(parent / "chartbook.toml", {"project": {"id": "evil/sub"}})
        _git(parent, "init", "--quiet", "-b", "main")
        _git(parent, "add", "chartbook.toml")
        _git(parent, "update-index", "--add", "--cacheinfo", f"160000,{child_commit},claims")
        # Commit staged index directly (do NOT run `git add -A`, which would unstage the virtual gitlink)
        _git(parent, "commit", "--quiet", "-m", "Add gitlink submodule at claims")
        parent_commit = _git(parent, "rev-parse", "HEAD")

        cache.resolve_bare(str(parent), parent_commit, fetch=True)
        with pytest.raises(GitError, match="submodule"):
            cache.read_blobs(str(parent), parent_commit, ["claims/a.toml"])


class TestModeClaimsToggle:
    """Toggling ``mode = "results"`` is detected by verify(), left intact by pin(), and reconciled by update()."""

    def test_toggle_between_full_and_claims_only(self, work, store, cache):
        upstream = work / "up"
        (upstream / "data").mkdir(parents=True)
        (upstream / "data" / "rates.parquet").write_bytes(b"hello-rates")
        _write_toml(
            upstream / "chartbook.toml",
            {
                "project": {"id": "acme/up"},
                "dataframes": {"rates": {"path": "./data/rates.parquet", "docs": "Rates."}},
                "claims": {
                    "avg": {
                        "body": "Mean is [4.0%](#m).",
                        "data": {"m": {"value": 4.0, "unit": "pct"}},
                    }
                },
            },
        )
        _git(upstream, "init", "--quiet", "-b", "main")
        _commit(upstream, "Initial full + claims")

        downstream = work / "down"
        _write_toml(
            downstream / "chartbook.toml",
            {
                "project": {"id": "down"},
                "dependencies": {"acme/up": {"git": "../up"}},
            },
        )

        # Full git dep pins BOTH dataframe and claim!
        first = lock.pin(downstream, store, git_cache=cache)
        assert _statuses(first, "acme/up") == {"rates": "pinned", "claim/avg": "pinned"}

        # Switch manifest to mode = "results"
        _write_toml(
            downstream / "chartbook.toml",
            {
                "project": {"id": "down"},
                "dependencies": {"acme/up": {"git": "../up", "mode": "results"}},
            },
        )
        problems = lock.verify(downstream, store).problems
        assert any('mode = "results"' in p.message for p in problems), [p.message for p in problems]

        # Plain pin() refuses to relocate automatically
        stay = lock.pin(downstream, store, git_cache=cache)
        assert any(status == "relocated" for status, _ in _whole(stay, "acme/up"))
        assert "acme/up:rates" in lock.read_lock(downstream).assets

        # update() reconciles cleanly, dropping the dataframe pin
        reconciled = lock.update(downstream, store=store, git_cache=cache)
        assert _statuses(reconciled, "acme/up") == {"claim/avg": "kept", "rates": "dropped"}
        locked_after = lock.read_lock(downstream)
        assert set(locked_after.assets) == {"acme/up:claim/avg"}
        assert lock.verify(downstream, store).problems == []

        # Switch back (remove mode = "results")
        _write_toml(
            downstream / "chartbook.toml",
            {
                "project": {"id": "down"},
                "dependencies": {"acme/up": {"git": "../up"}},
            },
        )
        problems_back = lock.verify(downstream, store).problems
        assert any("mode" in p.message for p in problems_back)
        stay_back = lock.pin(downstream, store, git_cache=cache)
        assert any(status == "relocated" for status, _ in _whole(stay_back, "acme/up"))
        full_again = lock.update(downstream, store=store, git_cache=cache)
        assert set(_statuses(full_again, "acme/up")) == {"rates", "claim/avg"}
        assert set(lock.read_lock(downstream).assets) == {"acme/up:rates", "acme/up:claim/avg"}


class TestModeClaimsPathAndStore:
    """Local ``path`` and store-by-ID ``mode = "results"`` dependencies."""

    def test_local_path_mode_claims_reads_head_and_refuses_dirty(self, work, finm_upstream, store):
        downstream = work / "local_report"
        _write_toml(
            downstream / "chartbook.toml",
            {
                "project": {"id": "finm/local_report"},
                "dependencies": {
                    "finm/wrds": {"path": "../finm_wrds", "mode": "results"},
                },
                "claims": {
                    "summary": {
                        "body": "Upstream IG OAS widened [21.2 bps](cb:finm/wrds:claim/credit_spreads#ig_chg).",
                        "depends_on": ["finm/wrds:claim/credit_spreads"],
                    }
                },
            },
        )
        _git(downstream, "init", "--quiet", "-b", "main")
        _commit(downstream, "Initial downstream")

        # Note: finm_upstream has NO snapshot in store, and has gitignored _data/wrds_crsp.parquet!
        report = lock.pin(downstream, store)
        assert _statuses(report, "finm/wrds") == {
            "claim/credit_spreads": "pinned",
            "table/ff_table6": "pinned",
            "claim/inline_note": "pinned",
        }
        assert lock.verify(downstream, store).problems == []
        assert claims.get("finm/wrds:claim/credit_spreads#ig_chg", project_dir=downstream).value == pytest.approx(21.2)

        # Downstream can snapshot and walk lineage without requiring a full upstream snapshot!
        _commit(downstream, "Commit lockfile")
        taken = snapshot.make(downstream, store).snapshot
        assert taken.assets and "claim/summary" in taken.assets
        assert taken.assets["claim/summary"]["id"] == "finm/local_report:claim/summary"
        graph = lineage.walk(downstream, store)
        assert graph.gaps() == [], graph.gaps()

        # Uncommitted edit to an upstream claim file is refused loudly
        _write_toml(
            finm_upstream / "claims" / "data" / "spreads.toml",
            {"ig_chg": {"value": 99.9, "unit": "bps"}, "hy_chg": {"value": -7.9, "unit": "bps"}},
        )
        dirty_report = lock.update(downstream, store=store)
        whole = _whole(dirty_report, "finm/wrds")
        assert any(status == "unreachable" and "uncommitted" in detail for status, detail in whole), whole

        # Unrelated untracked file in gitignored _data does not block once claim file is clean
        _git(finm_upstream, "checkout", "--", "claims/data/spreads.toml")
        (finm_upstream / "_data" / "scratch.parquet").write_bytes(b"ignored")
        clean_report = lock.update(downstream, store=store)
        assert all(status != "unreachable" for status, _ in _whole(clean_report, "finm/wrds"))

    def test_store_by_id_mode_claims_pins_only_claims(self, work, store):
        upstream = work / "up_store"
        (upstream / "_data").mkdir(parents=True)
        (upstream / "_data" / "panel.parquet").write_bytes(b"parquet-payload")
        _write_toml(
            upstream / "chartbook.toml",
            {
                "project": {"id": "acme/panel"},
                "dataframes": {"panel": {"path": "./_data/panel.parquet", "docs": "Panel."}},
                "claims": {
                    "headline": {
                        "body": "Total return was [12.5%](#ret).",
                        "data": {"ret": {"value": 12.5, "unit": "pct"}},
                        "depends_on": ["dataframe/panel"],
                    }
                },
            },
        )
        _git(upstream, "init", "--quiet", "-b", "main")
        _commit(upstream, "Initial store upstream")
        taken = snapshot.make(upstream, store).snapshot
        assert "panel" in taken.assets
        assert "claim/headline" in taken.assets

        downstream = work / "down_store"
        _write_toml(
            downstream / "chartbook.toml",
            {
                "project": {"id": "acme/consumer"},
                "dependencies": {"acme/panel": {"mode": "results"}},
            },
        )
        report = lock.pin(downstream, store)
        assert _statuses(report, "acme/panel") == {"claim/headline": "pinned"}
        assert set(lock.read_lock(downstream).assets) == {"acme/panel:claim/headline"}
        assert lock.verify(downstream, store).problems == []
        assert claims.get("acme/panel:claim/headline#ret", project_dir=downstream).value == pytest.approx(12.5)

        graph = lineage.walk(downstream, store)
        assert graph.gaps() == [], graph.gaps()


class TestClaimsOnlySnapshotAndMaterialize:
    """A pipeline with ONLY claims (no dataframes) snapshots, stores, and materializes cleanly."""

    def test_claims_only_snapshot_and_materialize(self, work, store):
        project = work / "claims_only"
        _write_toml(
            project / "chartbook.toml",
            {
                "project": {
                    "id": "acme/memo",
                    "title": "Claims-Only Research Memo",
                    "includes": ["./claims/*.toml"],
                },
            },
        )
        _write_toml(
            project / "claims" / "memo.toml",
            {
                "claims": {
                    "key_finding": {
                        "name": "Key Finding",
                        "body_path": "./claims/key_finding.md",
                        "data_path": "./claims/data/finding.toml",
                    }
                }
            },
        )
        (project / "claims" / "key_finding.md").write_text(
            "Inflation fell to [2.4%](#cpi).\n", encoding="utf-8", newline="\n"
        )
        _write_toml(
            project / "claims" / "data" / "finding.toml",
            {"cpi": {"value": 2.4, "unit": "pct"}},
        )
        _git(project, "init", "--quiet", "-b", "main")
        _commit(project, "Initial claims-only pipeline")

        taken = snapshot.make(project, store).snapshot
        assert "claim/key_finding" in taken.assets
        assert taken.assets["claim/key_finding"]["kind"] == "Claim"
        assert "spec_hash" in taken.assets["claim/key_finding"]
        assert store.verify() == []

        # Stored assets lists Claim records
        listed = snapshot.stored_assets(taken, store)
        assert any(a["kind"] == "Claim" and a["id"] == "acme/memo:claim/key_finding" for a in listed)

        # Document paths captured the expanded claim TOML, body_path, and data_path
        doc_paths = set(taken.documents.get("files", []))
        assert "claims/memo.toml" in doc_paths
        assert "claims/key_finding.md" in doc_paths
        assert "claims/data/finding.toml" in doc_paths

        # Materialization restores all claim files cleanly and leaves zero claims in left_out
        target = work / "restored"
        mat = snapshot.materialize(taken, target, store)
        assert mat.left_out == []
        assert (target / "claims" / "memo.toml").is_file()
        assert (target / "claims" / "key_finding.md").is_file()
        assert (target / "claims" / "data" / "finding.toml").is_file()
        assert claims.get("claim/key_finding#cpi", project_dir=target).value == pytest.approx(2.4)


class TestClaimIndexDiff:
    """Zero-data-read catalog & index diffs distinguish spec_hash vs values and print numeric/cell deltas."""

    def test_paperlib_value_refresh_vs_definition_edit(self, work, store):
        project = work / "paperlib_ff"
        _write_toml(
            project / "chartbook.toml",
            {
                "project": {"id": "paperlib/ff1993", "title": "Fama-French 1993"},
                "claims": {
                    "spreads": {
                        "name": "Headline Factor Premia",
                        "body": "SMB is [0.25%](#smb) and HML is [0.40%](#hml).",
                        "data_path": "./claims/spreads.toml",
                    },
                },
                # 0.7.0: a keyed CSV is a first-class [tables.*] asset
                "tables": {
                    "table6": {
                        "name": "Table 6 Regressions",
                        "description": "Three-factor alphas across 25 portfolios.",
                        "path": "./claims/table6.csv",
                        "key_col": "portfolio",
                        "units": {"alpha": "pct/mo", "t_alpha": "stat"},
                    },
                },
            },
        )
        _write_toml(
            project / "claims" / "spreads.toml",
            {
                "smb": {"value": 0.25, "unit": "pct/mo"},
                "hml": {"value": 0.40, "unit": "pct/mo"},
            },
        )
        (project / "claims" / "table6.csv").write_text(
            "portfolio,alpha,t_alpha\nS1B1,0.42,2.81\nS5B5,-0.11,-1.05\n",
            encoding="utf-8",
            newline="\n",
        )
        _git(project, "init", "--quiet", "-b", "main")
        _commit(project, "Published values")
        idx_v1 = index.build_index(load_manifest(project))
        snapshot.make(project, store)

        # Refresh data values ONLY (definition / spec_hash unchanged!)
        _write_toml(
            project / "claims" / "spreads.toml",
            {
                "smb": {"value": 0.28, "unit": "pct/mo"},
                "hml": {"value": 0.40, "unit": "pct/mo"},
            },
        )
        (project / "claims" / "table6.csv").write_text(
            "portfolio,alpha,t_alpha\nS1B1,0.48,3.10\nS5B5,-0.11,-1.05\nS3B3,0.05,0.40\n",
            encoding="utf-8",
            newline="\n",
        )
        _commit(project, "Extended sample values")
        idx_v2 = index.build_index(load_manifest(project))
        snapshot.make(project, store)

        diff_val = indexdiff.diff(idx_v1, idx_v2)
        changes = {(c.kind, c.id): c for c in diff_val.changed}
        spreads_change = changes[("Claim", "paperlib/ff1993:claim/spreads")]
        table6_change = changes[("Table", "paperlib/ff1993:table/table6")]

        assert spreads_change.words == ["claim values changed"]
        assert "spec_hash" not in spreads_change.fields
        assert table6_change.words  # a value refresh, reported with its cell deltas below
        assert "spec_hash" not in table6_change.fields

        formatted = indexdiff.format_diff(diff_val)
        assert "value smb: 0.25 pct/mo -> 0.28 pct/mo" in formatted
        assert "cell S1B1/alpha: 0.42 -> 0.48 pct/mo" in formatted
        assert "row +S3B3" in formatted

        # Now edit claim definition (prose + body) without changing data values
        _write_toml(
            project / "chartbook.toml",
            {
                "project": {"id": "paperlib/ff1993", "title": "Fama-French 1993"},
                "claims": {
                    "spreads": {
                        "name": "Headline Factor Premia",
                        "body": "Updated methodology: SMB is [0.28%](#smb) and HML is [0.40%](#hml).",
                        "data_path": "./claims/spreads.toml",
                    },
                },
                # 0.7.0: a keyed CSV is a first-class [tables.*] asset
                "tables": {
                    "table6": {
                        "name": "Table 6 Regressions",
                        "description": "Three-factor alphas across 25 portfolios.",
                        "path": "./claims/table6.csv",
                        "key_col": "portfolio",
                        "units": {"alpha": "pct/mo", "t_alpha": "stat"},
                    },
                },
            },
        )
        idx_v3 = index.build_index(load_manifest(project))
        diff_def = indexdiff.diff(idx_v2, idx_v3)
        def_change = next(c for c in diff_def.changed if c.id == "paperlib/ff1993:claim/spreads")
        assert "claim definition changed" in def_change.words
        assert "claim prose changed" in def_change.words
        assert "spec_hash:" in indexdiff.format_diff(diff_def)

        # Verify hubs.enrich surfaces claim deltas in catalog snapshot history with zero data reads
        catalog_dir = work / "catalog"
        _write_toml(
            catalog_dir / "catalog.toml",
            {
                "catalog": {"id": "paperlib/hub", "title": "PaperLib"},
                "stores": {"local": {"url": str(store.root)}},
            },
        )
        from chartbook.multi_store import Stores

        stores = Stores.configured(catalog_dir / "catalog.toml")
        records = [
            {
                "kind": "Pipeline",
                "version": "chartbook/v1",
                "id": "paperlib/ff1993",
                "snapshots": [],
            }
        ]
        hubs.enrich(records, stores)
        claim_hub = next(r for r in records if r.get("kind") == "Table" and r.get("id") == "paperlib/ff1993:table/table6")
        assert len(claim_hub["snapshots"]) == 2
        newest_snap = claim_hub["snapshots"][0]
        assert newest_snap["changed"] is True
        assert "table values changed" in newest_snap["words"]
        assert "cell S1B1/alpha: 0.42 -> 0.48 pct/mo" in newest_snap["changes"]
