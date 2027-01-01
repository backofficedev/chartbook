"""The twelve problems the independent review of PR #320 (0.7.0: claims, units, reviews) found.

Each test is named for what it holds, and its docstring says which finding it is.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import polars as pl
import pytest
import tomli
import tomli_w

from chartbook import audit, check, claims, crosslinks, index, lock, reviews, run, snapshot, to_review, units
from chartbook.manifest import load_manifest
from tests import old_reviews
from tests.test_reviews_and_audit import isolated_env  # noqa: F401 - a fixture


def _git(directory: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *args],
        cwd=directory, capture_output=True, text=True, check=True, encoding="utf-8",
    ).stdout.strip()


def _init_git(directory: Path) -> str:
    _git(directory, "init", "--quiet", "-b", "main")
    _git(directory, "add", "-A")
    _git(directory, "commit", "--quiet", "-m", "init")
    return _git(directory, "rev-parse", "HEAD")


def _write_toml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomli_w.dumps(data), encoding="utf-8", newline="\n")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _pipeline(base: Path, table: dict) -> Path:
    _write(base / "README.md", "# P\n")
    _write_toml(base / "chartbook.toml", table)
    return base


def _records(base: Path) -> dict:
    return {r["id"]: r for r in index.build_index(load_manifest(base))["records"]}


# 1 ---------------------------------------------------------------------------


def test_dollar_amounts_around_a_link_are_not_math():
    """1: ``$5 ... [$9.9B](#a)`` is two dollar amounts; read as math, it hid the link from the check."""
    found = crosslinks.extract_links("Revenue rose from $5 billion to [$9.9B](cb:claim/rev#a) in 2024.\n")
    assert [link.raw_href for link in found] == ["cb:claim/rev#a"]
    # Math is still math
    assert crosslinks.extract_links("Let $x = [a](cb:claim/fake)$ hold.\n") == []


# 2 ---------------------------------------------------------------------------


def test_a_value_that_is_no_number_fails_its_bounds_and_does_not_crash():
    """2: ``value = "n/a"`` with ``bounds = "probability"`` raised from the check."""
    said = units.check_bounds("n/a", units.parse_unit("decimal"), bounds="probability")
    assert said is not None and "not a finite number" in said


def test_a_csv_nan_in_a_bounded_column_with_no_unit_fails():
    """2: a CSV ``nan`` in a bounded column with no unit is text, and fails the bound."""
    table = claims.parse_csv_payload("key,p\na,0.5\nb,nan\n", "key", bounds_map={"p": "probability"})
    (said,) = table.check_bounds()
    assert said.startswith("b/p:")


def test_a_post_build_check_that_cannot_run_fails_the_run(tmp_path, monkeypatch):
    """2: `chartbook run` passed over any exception from its post-build checks, so a check that crashed vouched."""
    base = _pipeline(
        tmp_path / "p",
        {
            "project": {"id": "acme/p"},
            "dataframes": {"d": {"path": "./_data/d.csv", "docs": "d"}},
            "scripts": {"build": "echo made >> _data/d.csv"},
        },
    )
    (base / "_data").mkdir()
    _init_git(base)

    def _crash(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(check, "check_claims", _crash)
    report = run.run(base, echo=lambda line: None)
    assert report.exit_code == 1
    assert report.reason == "post-build check could not run: boom"


# 3 and 12 --------------------------------------------------------------------


def _paper(root: Path) -> Path:
    _pipeline(
        root,
        {
            "project": {"id": "acme/paper"},
            "claims": {"n": {"name": "N", "body": "N is [600](#n).", "data": {"n": {"value": 600}}}},
        },
    )
    return root


def test_an_input_is_read_against_the_main_files_folder(tmp_path):
    """3: LaTeX reads ``\\input`` against the folder the main file is in; the project root was tried first."""
    root = _paper(tmp_path / "proj")
    # A file of the same name at the root is not the one LaTeX reads
    _write(root / "sec1.tex", r"\cbcheck{999}{claim/n#n}")
    _write(root / "paper" / "sec1.tex", "\\cbcheck{600}{claim/n#n}\n\\input{parts/two}\n")
    # Inside an \input file, a path is still the main file's folder's (paper/parts/two.tex)
    _write(root / "paper" / "parts" / "two.tex", r"\cbcheck{600}{claim/n#n}")
    main = _write(root / "paper" / "main.tex", "\\begin{document}\n\\input{sec1}\n\\end{document}\n")
    results = claims.check_tex_files([main], root)
    assert [(r.hit.file.name, r.ok) for r in results] == [("sec1.tex", True), ("two.tex", True)]
    assert results[0].hit.file.parent.name == "paper"


def test_an_input_that_names_no_file_is_a_note_and_says_where(tmp_path):
    """3, round 3 and round 4: an ``\\input`` of a file git ignores and the build has not written (an export
    a fresh clone lacks) fails nothing; any other project file not there (a typo) is a failure.

    The note is said with its line and the command that writes it, and its citations are unchecked.
    """
    root = _paper(tmp_path / "proj")
    main = _write(root / "paper" / "main.tex", "\\begin{document}\n\n\\input{sections/gone}\n\\end{document}\n")
    _write(root / ".gitignore", "paper/sections/gone.tex\n")
    _init_git(root)
    notes: list = []
    assert claims.check_tex_files([main], root, notes=notes) == []
    (note,) = notes
    assert note.line == 3
    assert note.message.startswith("\\input{sections/gone} names paper/sections/gone.tex, which git ignores and the build has not written yet")
    assert "`chartbook export tex paper/sections/gone.tex`" in note.message
    # And `chartbook run --check` warns of it, with no problem
    _write_toml(root / "chartbook.toml", {**tomli.loads((root / "chartbook.toml").read_text(encoding="utf-8")), "project": {"id": "acme/paper", "tex_files": ["./paper/main.tex"]}})
    with pytest.warns(UserWarning, match="has not written yet"):
        problems = check.check_claims(load_manifest(root), root, allow_untracked=True)
    assert not [p for p in problems if "gone" in p.message]


def test_an_input_tex_finds_itself_or_outside_the_project_is_not_a_fault(tmp_path):
    """3, after review: TeX finds ``glyphtounicode`` on its own path; a file outside the project is never read."""
    root = _paper(tmp_path / "proj")
    _write(tmp_path / "shared" / "macros.tex", r"\cbcheck{1}{claim/n#n}")
    main = _write(
        root / "paper" / "main.tex",
        "\\input{glyphtounicode}\n\\input{../../shared/macros}\n\\cbcheck{600}{claim/n#n}\n",
    )
    assert [r.ok for r in claims.check_tex_files([main], root)] == [True]


def test_a_cbcheck_with_one_argument_fails(tmp_path):
    """12: ``\\cbcheck{5}`` with its reference left out was skipped."""
    root = _paper(tmp_path / "proj")
    main = _write(root / "paper" / "main.tex", "One: \\cbcheck{600} and \\cbcheck{600}{claim/n#n}.\n")
    results = claims.check_tex_files([main], root)
    assert [r.ok for r in results] == [False, True]
    assert "takes two" in results[0].message


# 4 and 5 --------------------------------------------------------------------


_SIGN_OFF = {
    "label": "Method signed off",
    "kinds": ["claim"],
    "scope": "definition",
    "min_count": 1,
    "match": {"reviewer_type": "human", "verdict": "approved"},
}
_APPROVED = {"reviewer": "lead", "reviewer_type": "human", "verdict": "approved"}


def _rates(root: Path) -> Path:
    rates = _pipeline(
        root / "rates",
        {
            "project": {"id": "acme/rates", "name": "Rates"},
            "claims": {"peak": {"name": "Peak", "body": "Rates peaked at [5.0%](#peak).", "data_path": "./claims/peak.toml"}},
        },
    )
    _write_toml(rates / "claims" / "peak.toml", {"peak": {"value": 5.0, "unit": "pct"}})
    return rates


def _report(root: Path, dependency: dict) -> Path:
    return _pipeline(
        root / "report",
        {
            "project": {"id": "acme/report", "name": "Report"},
            "dependencies": {"rates": dependency},
            "policy": {"reviews": [_SIGN_OFF]},
        },
    )


def _violations(report: Path, store) -> list[str]:
    return [v.message for v in audit.audit_claims(report, store=store).policy_violations]


def test_a_review_of_a_whole_dependency_is_of_its_snapshot(isolated_env):
    """4: a dependency pinned from a snapshot: a new snapshot of the same commit (built again) is another version."""
    root, store = isolated_env["root"], isolated_env["store"]
    rates = _rates(root)
    raw = tomli.loads((rates / "chartbook.toml").read_text(encoding="utf-8"))
    raw["dataframes"] = {"curve": {"path": "./_data/curve.parquet", "docs": "Built, and not committed."}}
    _write_toml(rates / "chartbook.toml", raw)
    _write(rates / ".gitignore", "_data/\n")
    (rates / "_data").mkdir()
    pl.DataFrame({"y": [1.0]}).write_parquet(rates / "_data" / "curve.parquet")
    _init_git(rates)
    first = snapshot.make(rates, store=store, made_at="2026-01-01T00:00:00.000000Z").snapshot
    report = _report(root, {"id": "acme/rates"})
    assert not lock.pin(report, store=store).problems

    entry = reviews.add_review(report, "rates", extra_fields=_APPROVED)
    written = tomli.loads((report / "reviews" / "rates.toml").read_text(encoding="utf-8"))["review"][0]
    assert written["snapshot"] == reviews.pinned_snapshots(report)["rates"]
    assert entry.target_hash.endswith("@" + written["snapshot"])
    assert _violations(report, store) == []

    # The same commit, snapshotted again with other data, and the pin moved to it
    pl.DataFrame({"y": [2.0]}).write_parquet(rates / "_data" / "curve.parquet")
    second = snapshot.make(rates, store=store, made_at="2026-02-01T00:00:00.000000Z").snapshot
    assert second.commit == first.commit and second.path != first.path
    assert not lock.update(report, store=store).problems
    assert reviews.pinned_snapshots(report)["rates"] != written["snapshot"]
    assert len(_violations(report, store)) == 1


def test_a_review_of_a_whole_dependency_written_without_its_snapshot_is_stale_and_says_why(isolated_env):
    """4, round 4: a review with no ``snapshot`` key vouches for no snapshot, so it is stale while the pin is one.

    Before round 4 it held on its commit alone, and a new snapshot of the same commit (data built
    again) left it current. The audit says why, with the line that records it again.
    """
    root, store = isolated_env["root"], isolated_env["store"]
    rates = _rates(root)
    commit = _init_git(rates)
    snapshot.make(rates, store=store)
    report = _report(root, {"id": "acme/rates"})
    assert not lock.pin(report, store=store).problems
    _write_toml(report / "reviews" / "rates.toml", {"review": [{"pipeline": "rates", "commit": commit, **_APPROVED}]})
    assert len(_violations(report, store)) == 1
    (entry,) = reviews.load_reviews(load_manifest(report), report)
    assert not entry.current and entry.status == "stale"
    assert "names no snapshot" in entry.why and "`chartbook review add rates`" in entry.why
    root_id, summaries, _, violations = audit.reviews_of(report)
    listed = audit.format_reviews(root_id, summaries, to_review.to_review(summaries, violations))
    assert "rates:claim/peak   the review of the whole dependency by" in listed and "names no snapshot" in listed


@pytest.mark.parametrize("named", ["rates:claim/peak", "acme/rates:claim/peak"])
def test_a_dependency_whose_key_is_not_its_id_can_be_reviewed(isolated_env, named):
    """5: ``rates = { id = "acme/rates" }``: a review of its claim, by either name, meets the policy."""
    root, store = isolated_env["root"], isolated_env["store"]
    rates = _rates(root)
    _init_git(rates)
    snapshot.make(rates, store=store)
    report = _report(root, {"id": "acme/rates"})
    assert not lock.pin(report, store=store).problems
    assert len(_violations(report, store)) == 1

    entry = reviews.add_review(report, named, scope="method", extra_fields=_APPROVED)
    assert entry.asset == "rates:claim/peak"
    assert entry.current
    assert _violations(report, store) == []


def test_canonical_asset_id_names_a_dependency_by_its_key():
    """5: as chartbook.lock and the index name it."""
    deps = {"fred": {"id": "finm/fred_public"}}
    for ref in ("fred:claim/yields", "finm/fred_public:claim/yields"):
        assert reviews.canonical_asset_id(ref, "acme/report", deps) == "fred:claim/yields"


# 6 ---------------------------------------------------------------------------


def _alpha(base: Path, extra_project: dict | None = None) -> Path:
    base = _pipeline(
        base,
        {
            "project": {"id": "acme/alpha", **(extra_project or {})},
            "dataframes": {
                "rates": {
                    "path": "./_data/rates.parquet",
                    "docs": "Monthly spreads.",
                    "series": {"spread": {"unit": "bps"}},
                }
            },
            "claims": {"n": {"name": "N", "body": "N is [3](#n).", "data": {"n": {"value": 3, "unit": "count"}}}},
        },
    )
    (base / "_data").mkdir(exist_ok=True)
    pl.DataFrame({"date": ["2024-01-31"], "spread": [12.5]}).write_parquet(base / "_data" / "rates.parquet")
    return base


def test_review_add_writes_where_project_reviews_says(tmp_path):
    """6: with ``[project] reviews``, `review add` wrote to ./reviews/, which is then not read."""
    base = _alpha(tmp_path / "alpha", {"reviews": ["./audit/*.toml"]})
    entry = reviews.add_review(base, "claim/n", scope="method", extra_fields=_APPROVED)
    assert (base / "audit" / "n.toml").is_file()
    assert not (base / "reviews").exists()
    assert [e.id for e in reviews.load_reviews(load_manifest(base), base)] == [entry.id]


def test_review_add_writes_to_the_one_file_project_reviews_names(tmp_path):
    base = _alpha(tmp_path / "alpha", {"reviews": ["./REVIEWS.toml"]})
    reviews.add_review(base, "claim/n", scope="method", extra_fields=_APPROVED)
    reviews.add_review(base, "dataframe/rates", scope="method", extra_fields=_APPROVED)
    assert len(tomli.loads((base / "REVIEWS.toml").read_text(encoding="utf-8"))["review"]) == 2


def test_review_add_refuses_a_file_reviews_are_not_read_from(tmp_path):
    base = _alpha(tmp_path / "alpha", {"reviews": ["./audit/*.toml"]})
    with pytest.raises(ValueError, match="is not a file this pipeline's reviews are read from"):
        reviews.add_review(base, "claim/n", scope="method", file_path=base / "reviews" / "x.toml")
    assert not (base / "reviews").exists()


def test_review_add_refuses_patterns_it_cannot_write_to(tmp_path):
    base = _alpha(tmp_path / "alpha", {"reviews": ["./*/reviews.toml"]})
    with pytest.raises(ValueError, match="Pass --file"):
        reviews.add_review(base, "claim/n", scope="method")


# 7 ---------------------------------------------------------------------------


def test_a_value_review_goes_stale_when_the_definition_changes(tmp_path):
    """7: a value review of a dataframe stayed fresh when its unit changed and its bytes did not."""
    base = _alpha(tmp_path / "alpha")
    entry = old_reviews.add(base, "dataframe/rates")
    (held,) = reviews.load_reviews(load_manifest(base), base)
    assert entry["spec_hash"].startswith("sha256:") and held.spec_hash == entry["spec_hash"]
    assert _records(base)[held.id]["status"] == "fresh"

    raw = tomli.loads((base / "chartbook.toml").read_text(encoding="utf-8"))
    raw["dataframes"]["rates"]["series"]["spread"]["unit"] = "pct"
    _write_toml(base / "chartbook.toml", raw)
    record = _records(base)[held.id]
    assert (record["current"], record["status"]) == (False, "stale")


def test_a_value_review_without_a_definition_hash_is_of_the_data_alone(tmp_path):
    """7: a value review written before ``definition_hash`` keeps its meaning."""
    base = _alpha(tmp_path / "alpha")
    old_reviews.add(base, "dataframe/rates")
    file = base / "reviews" / "rates.toml"
    file.write_text(
        "\n".join(line for line in file.read_text(encoding="utf-8").splitlines() if not line.startswith("spec_hash")) + "\n",
        encoding="utf-8",
    )
    raw = tomli.loads((base / "chartbook.toml").read_text(encoding="utf-8"))
    raw["dataframes"]["rates"]["series"]["spread"]["unit"] = "pct"
    _write_toml(base / "chartbook.toml", raw)
    (record,) = [r for r in _records(base).values() if r.get("kind") == "Review"]
    assert record["status"] == "fresh" and "spec_hash" not in record


def test_definition_hash_goes_on_a_value_review_only(tmp_path):
    base = _alpha(tmp_path / "alpha")
    reviews.add_review(base, "dataframe/rates", scope="method", extra_fields=_APPROVED)
    file = base / "reviews" / "rates.toml"
    file.write_text(file.read_text(encoding="utf-8") + 'spec_hash = "sha256:' + "0" * 64 + '"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="'spec_hash' goes on a value review only"):
        reviews.load_reviews(load_manifest(base), base)


def test_a_0_6_review_file_with_definition_hash_still_reads(tmp_path):
    """0.6 wrote ``definition_hash``; 0.7 reads it as ``spec_hash``."""
    base = _alpha(tmp_path / "alpha")
    old_reviews.add(base, "dataframe/rates")
    file = base / "reviews" / "rates.toml"
    file.write_text(file.read_text(encoding="utf-8").replace("spec_hash", "definition_hash"), encoding="utf-8")
    (entry,) = reviews.load_reviews(load_manifest(base), base)
    assert entry.spec_hash
    (record,) = [r for r in _records(base).values() if r.get("kind") == "Review"]
    assert record["status"] == "fresh" and record["spec_hash"] == entry.spec_hash


# 8 ---------------------------------------------------------------------------


def test_series_bounds_are_checked_on_a_glob_path(tmp_path):
    """8: a dataframe whose path is a glob had its series bounds never checked."""
    base = _pipeline(
        tmp_path / "p",
        {
            "project": {"id": "acme/p"},
            "dataframes": {
                "parts": {
                    "path": "./_data/part-*.parquet",
                    "docs": "d",
                    "series": {"p": {"unit": "decimal", "bounds": "probability"}},
                }
            },
        },
    )
    (base / "_data").mkdir()
    pl.DataFrame({"p": [0.2, 0.4]}).write_parquet(base / "_data" / "part-1.parquet")
    pl.DataFrame({"p": [0.3]}).write_parquet(base / "_data" / "part-2.parquet")
    assert check.check_series_bounds(load_manifest(base), base) == []

    pl.DataFrame({"p": [1.7]}).write_parquet(base / "_data" / "part-2.parquet")
    (problem,) = check.check_series_bounds(load_manifest(base), base)
    assert "probability" in problem.message


def test_series_bounds_on_a_glob_that_matches_nothing_say_nothing(tmp_path):
    base = _pipeline(
        tmp_path / "p",
        {
            "project": {"id": "acme/p"},
            "dataframes": {"parts": {"path": "./_data/part-*.parquet", "docs": "d", "series": {"p": {"bounds": "nonnegative"}}}},
        },
    )
    assert check.check_series_bounds(load_manifest(base), base) == []


# 9 ---------------------------------------------------------------------------


def test_require_units_covers_a_csv_tables_columns(tmp_path):
    """9: ``[policy.units] require_units`` passed over a keyed CSV's columns (a [tables.*] asset in 0.7.0)."""
    base = _pipeline(
        tmp_path / "p",
        {
            "project": {"id": "acme/p"},
            "tables": {
                "t": {
                    "name": "Table",
                    "path": "./claims/t.csv",
                    "key_col": "row",
                    "units": {"alpha": "pct/mo"},
                }
            },
            "policy": {"units": {"require_units": True}},
        },
    )
    _write(base / "claims" / "t.csv", "row,alpha,r2,label\nS1,-0.3,0.41,small\n")
    found = [(v.asset, v.message) for v in audit.audit_claims(base).policy_violations]
    assert [asset for asset, _ in found] == ["acme/p:table/t#r2"], found
    assert "numeric column 'r2'" in found[0][1] and "policy.units.require_units" in found[0][1]


# 10 --------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["GBP/USD", "USD/bbl", "USD:M/tonne"])
def test_a_unit_over_something_other_than_a_period_is_a_label(text):
    """10: free-text units like ``GBP/USD`` loaded before 0.7.0 and were refused by it."""
    spec = units.parse_unit(text)
    assert spec.custom and spec.display == text and spec.period is None


def test_a_unit_over_a_period_is_still_a_rate():
    spec = units.parse_unit("pct/mo")
    assert not spec.custom and spec.period == "mo"
    assert units.parse_unit("USD/yr").period == "yr"


# 11 --------------------------------------------------------------------------


def test_the_verifier_refusal_names_a_command_that_exists(isolated_env):
    """11: it said `chartbook trust --level run`, and trust has no --level."""
    base = _pipeline(isolated_env["root"] / "p", {"project": {"id": "acme/p"}})
    with pytest.raises(audit.VerifierTrustError) as refused:
        audit.run_verifier({"tool": "command", "run": "true"}, base)
    assert "`chartbook trust` in this folder" in str(refused.value)
    assert "--level" not in str(refused.value)


# After the review of these fixes ---------------------------------------------


def _catalog(root: Path, store) -> dict:
    _write_toml(
        root / "catalog" / "catalog.toml",
        {"project": {"id": "acme/cat", "name": "Cat", "type": "catalog"}, "stores": {"local": {"url": str(store.root)}}},
    )
    return {r["id"]: r for r in index.build_index(load_manifest(root / "catalog"))["records"]}


def test_a_catalog_keeps_a_value_reviews_definition(isolated_env):
    """7 in a catalog: the catalog looked at each review again without its definition_hash, and called it fresh."""
    root, store = isolated_env["root"], isolated_env["store"]
    base = _alpha(root / "alpha")
    _write(base / ".gitignore", "_data/\n")
    _init_git(base)
    old_reviews.add(base, "dataframe/rates")
    (entry,) = reviews.load_reviews(load_manifest(base), base)
    raw = tomli.loads((base / "chartbook.toml").read_text(encoding="utf-8"))
    raw["dataframes"]["rates"]["series"]["spread"]["unit"] = "pct"
    _write_toml(base / "chartbook.toml", raw)
    _git(base, "add", "-A")
    _git(base, "commit", "--quiet", "-m", "A review, then a new unit")
    snapshot.make(base, store=store)
    record = _catalog(root, store)[entry.id]
    assert record["spec_hash"] == entry.spec_hash
    assert (record["current"], record["status"]) == (False, "stale")


def test_a_catalog_names_a_reviewed_dependency_asset_by_its_id(isolated_env):
    """5 in a catalog: a review names a dependency's asset by its key; the catalog's page is by its ID."""
    root, store = isolated_env["root"], isolated_env["store"]
    rates = _rates(root)
    _init_git(rates)
    snapshot.make(rates, store=store)
    report = _report(root, {"id": "acme/rates"})
    raw = tomli.loads((report / "chartbook.toml").read_text(encoding="utf-8"))
    raw["claims"] = {"own": {"name": "Own", "body": "It is [1](#n).", "data": {"n": {"value": 1, "unit": "count"}}}}
    _write_toml(report / "chartbook.toml", raw)
    _write(report / ".gitignore", "chartbook.lock\n")
    assert not lock.pin(report, store=store).problems
    entry = reviews.add_review(report, "rates:claim/peak", scope="method", extra_fields=_APPROVED)
    _init_git(report)
    snapshot.make(report, store=store)
    record = _catalog(root, store)[entry.id]
    assert record["asset"] == "acme/rates:claim/peak"
    assert record["current"] is True


@pytest.mark.parametrize("text", ["pct/mnth", "USD/annum", "bps/m", "bps/yeer"])
def test_a_mistyped_period_is_a_label_said_with_a_warning(text):
    """10, after review: a label, as the docs say, but a period mistyped is said, since nothing converts it."""
    with pytest.warns(UserWarning, match="is not a time period ChartBook knows"):
        assert units.parse_unit(text).custom


@pytest.mark.parametrize("text", ["GBP/USD", "USD/bbl", "USD/share", "EUR/JPY"])
def test_a_label_over_something_else_is_said_nothing_of(text, recwarn):
    units.parse_unit(text)
    assert not [w for w in recwarn if "time period" in str(w.message)]


def test_review_add_writes_under_a_pattern_with_a_glob_folder(tmp_path):
    """6, after review: ``reviews/**/*.toml`` reads ``reviews/<asset>.toml``, so `review add` writes there."""
    base = _alpha(tmp_path / "alpha", {"reviews": ["./reviews/**/*.toml"]})
    entry = reviews.add_review(base, "claim/n", scope="method", extra_fields=_APPROVED)
    assert (base / "reviews" / "n.toml").is_file()
    assert [e.id for e in reviews.load_reviews(load_manifest(base), base)] == [entry.id]
