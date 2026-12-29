"""Round 4 review of 0.7.0 (claims, tables, audit, reviews, units): a regression test for each fix.

Specs: ``docs_src/design/tables-and-unified-grammar-0.7.0.md``, ``units-and-types.md``,
``reviews-and-audit.md``. Each test names its finding (A1 to A20).
"""

from __future__ import annotations

import datetime as dt
import re
import subprocess
import threading
import warnings
from pathlib import Path

import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import audit, check, claims, identity, index, reviews, units
from chartbook.cli import main
from chartbook.diagnostics import get_active_policy
from chartbook.manifest import load_manifest
from chartbook.missing import _quoted
from tests.test_tables import TestTheDisplayOfAPinnedCommit as _DisplayTests
from tests.test_tables import shown, store, work  # noqa: F401 - fixtures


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


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _pipeline(folder: Path, **sections) -> Path:
    project = {"id": "acme/rates", "name": "Rates", **sections.pop("project", {})}
    _write(folder / "chartbook.toml", tomli_w.dumps({"project": project, **sections}))
    _write(folder / "README.md", "# Rates\n")
    return folder


_FIT = {"fit": {"path": "./tables/fit.csv", "key_col": "model"}}


def _fit_csv(folder: Path, beta: str = "0.42") -> None:
    _write(folder / "tables" / "fit.csv", f"model,beta\nols,{beta}\n")


# A1 --------------------------------------------------------------------------------------------


def test_a1_a_cbcheck_of_no_declared_claim_fails_the_audit(tmp_path):
    folder = _pipeline(
        tmp_path / "rates",
        project={"tex_files": ["./paper/main.tex"]},
        claims={"n": {"body": "N is [600](#n).", "data": {"n": 600}}},
    )
    _write(folder / "paper" / "main.tex", "N \\cbcheck{600}{claim/n#n}, typo \\cbcheck{600}{claim/nn#n}, bad \\cbcheck{1}{n#n}.\n")
    report = audit.audit_claims(folder)
    assert not report.ok
    (claim,) = report.claims
    assert claim.tex_checks_total == 1 and claim.ok  # only the citation that names it is counted for it
    assert any("claim/nn#n" in said for said in report.problems)
    assert any("\\cbcheck{1}{n#n}" in said for said in report.problems)
    text = audit.format_audit_report(report)
    assert "2 problems" in text and "(1 claim, 1 \\cbcheck citation)" in text
    for command in (["claims", "audit"], ["audit"]):
        result = CliRunner().invoke(main, [*command, "--project-dir", str(folder)])
        assert result.exit_code == 1, result.output
        assert "claim/nn#n" in result.output


def test_a1_a_refused_tex_files_pattern_fails_the_audit(tmp_path):
    folder = _pipeline(
        tmp_path / "rates",
        project={"tex_files": ["./paper/gone.tex"]},
        claims={"n": {"body": "N is [600](#n).", "data": {"n": 600}}},
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report = audit.audit_claims(folder)
    assert not report.ok
    assert any(said.startswith("tex_files: ") and "gone.tex" in said for said in report.problems)


# A2 --------------------------------------------------------------------------------------------


def test_a2_a_numbered_link_to_a_table_cell_is_value_checked(tmp_path):
    folder = _pipeline(tmp_path / "rates", tables=_FIT)
    _fit_csv(folder)
    _write(folder / "README.md", "# Rates\n\nBeta is [0.99](cb:table/fit#ols/beta), or [0.42](cb:table/fit#ols/beta).\n")
    problems = [p.message for p in check.check_claims(load_manifest(folder), folder, allow_untracked=True)]
    assert len([m for m in problems if "[0.99](cb:table/fit#ols/beta)" in m and "mismatch" in m]) == 1
    assert not [m for m in problems if "[0.42]" in m]


def test_a2_tol_on_a_link_to_a_whole_table_names_tables_too(tmp_path):
    folder = _pipeline(tmp_path / "rates", tables=_FIT)
    _fit_csv(folder)
    _write(folder / "README.md", "# Rates\n\nSee [the fit](cb:table/fit?tol=0.1).\n")
    problems = [p.message for p in check.check_claims(load_manifest(folder), folder, allow_untracked=True)]
    (said,) = [m for m in problems if "?tol" in m]
    assert "a claim's or a table's value" in said and "cb:table/<name>#<row>/<column>" in said


# A3, A6 ----------------------------------------------------------------------------------------


def test_a3_auditing_one_table_keeps_its_require_units_findings(tmp_path):
    folder = _pipeline(tmp_path / "rates", tables=_FIT, policy={"units": {"require_units": ["tables"]}})
    _fit_csv(folder)
    report = audit.audit_assets(folder, target="table/fit")
    found = [v for v in report.policy_violations if v.rule == "policy.units"]
    assert [v.asset for v in found] == ["acme/rates:table/fit#beta"]
    assert found[0].message == "numeric column 'beta' of the table has no declared unit (policy.units.require_units)."


def test_a6_require_units_reads_every_row_not_the_index_preview(tmp_path):
    folder = _pipeline(tmp_path / "rates", tables=_FIT, policy={"units": {"require_units": ["tables"]}})
    rows = "".join(f"r{i},{'' if i < 550 else 0.5}\n" for i in range(600))
    _write(folder / "tables" / "fit.csv", "model,beta\n" + rows)
    record = {r["id"]: r for r in index.build_index(load_manifest(folder))["records"]}["acme/rates:table/fit"]
    assert len(record["table"]["rows"]) == 500 and record["table"]["numeric_columns"] == ["beta"]
    found = audit.evaluate_review_policies([record], get_active_policy(load_manifest(folder)))
    assert [v.asset for v in found] == ["acme/rates:table/fit#beta"]


# A4 --------------------------------------------------------------------------------------------


def test_a4_review_adds_at_once_lose_nothing_and_each_returns_its_own(tmp_path):
    folder = _pipeline(tmp_path / "rates", claims={"n": {"body": "N is [600](#n).", "data": {"n": 600}}})
    results: dict[str, reviews.ReviewEntry] = {}
    errors: list[BaseException] = []

    def add(who: str) -> None:
        try:
            results[who] = reviews.add_review(folder, "claim/n", scope="definition", extra_fields={"reviewer": who})
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=add, args=(f"r{i}",)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    written = tomli.loads((folder / "reviews" / "n.toml").read_text(encoding="utf-8"))["review"]
    assert sorted(r["reviewer"] for r in written) == sorted(f"r{i}" for i in range(8))
    assert all(entry.fields["reviewer"] == who for who, entry in results.items())


def test_a4_escapes_strips_windows_extended_prefix(monkeypatch):
    from pathlib import PureWindowsPath

    from chartbook import hashing

    monkeypatch.setattr(hashing, "Path", PureWindowsPath)
    monkeypatch.setattr(
        hashing.os.path,
        "realpath",
        lambda p: r"\\?\C:\Users\runner\rates\reviews\n.toml" if "n.toml" in str(p) else r"C:\Users\runner\rates",
    )
    monkeypatch.setattr(hashing, "find_files", lambda _text: None)
    assert hashing.escapes(r"C:\Users\runner\rates\reviews\n.toml", r"C:\Users\runner\rates") is None


# A5 --------------------------------------------------------------------------------------------


def test_a5_a_toml_date_in_a_rule_matches_and_true_is_not_one(tmp_path):
    folder = _pipeline(
        tmp_path / "rates",
        policy={"reviews": [{"kinds": ["claim"], "scope": "definition", "match": {"on": dt.date(2026, 12, 8), "signed": 1}}]},
    )
    rule = get_active_policy(load_manifest(folder))["reviews"][0]
    assert rule["match"]["on"] == "2026-12-08"
    review = {"current": True, "scope": "definition", "fields": {"on": "2026-12-08", "signed": 1, "verdict": "approved"}}
    assert reviews.match_review_rule(review, rule)
    assert not reviews.match_review_rule({**review, "fields": {**review["fields"], "signed": True}}, rule)
    assert not reviews.match_review_rule(review, {"scope": "definition", "match": {"signed": True}})
    assert not reviews.match_review_rule(review, {"scope": "definition", "match": {"signed": [True, 2]}})
    assert reviews.match_review_rule(review, {"scope": "definition", "match": {"on": dt.date(2026, 12, 8)}})


# A7, A8, A9 ------------------------------------------------------------------------------------


@pytest.mark.parametrize("written", ["10\\textsuperscript{3}", "10\\sym{3}", "10\\sym{a1}", "10\\sym{abcd}"])
def test_a7_a_superscript_that_is_no_mark_is_not_a_plain_number(written):
    assert units.strip_tex_decorations(written) == (written, False)
    assert not units.check_prose_match(10, written, latex=True).ok


@pytest.mark.parametrize("written", ["10\\textsuperscript{***}", "10\\sym{**}", "10\\sym{\\dagger}", "10\\textsuperscript{a}", "10\\tnote{b}"])
def test_a7_stars_daggers_and_note_marks_are_still_taken_off(written):
    stripped = units.strip_tex_decorations(written)[0]
    assert stripped == "10"
    assert units.check_prose_match(10, stripped, latex=True).ok


def test_a7_the_decoration_scan_stays_fast_on_a_long_unclosed_brace():
    import time

    started = time.perf_counter()
    for _ in range(200):
        units.strip_tex_decorations("1\\sym{" + " " * 190)
    assert time.perf_counter() - started < 8.0  # roomy for a slow CI runner: the quadratic versions took tens of seconds


def test_a8_a_thousands_group_after_a_leading_zero_is_refused():
    result = units.check_prose_match(500, "0,500")
    assert not result.ok and "never 0" in result.message and "0.500" in result.message
    assert not units.check_prose_match(0.5, "0,500").ok
    assert units.check_prose_match(14200, "14,200").ok
    assert units.check_prose_match(1234567, "1,234,567").ok


def test_a9_a_zero_never_gains_a_minus_and_may_drop_one():
    wrong_minus = units.check_prose_match(0.03, "-0.0")
    assert not wrong_minus.ok and "write '0.0'" in wrong_minus.message and "positive" in wrong_minus.message
    # -0.0% is what no outlook prints: a negative value that rounds to zero is written either way
    assert units.check_prose_match(-0.04, "0.0").ok
    assert units.check_prose_match(-0.04, "-0.0").ok
    assert units.check_prose_match(0.03, "0.0").ok
    assert units.check_prose_match(0, "-0.0").ok and units.check_prose_match(0.0, "0").ok
    assert units.check_prose_match(-0.3, "0").ok and units.check_prose_match(-0.3, "-0").ok and not units.check_prose_match(0.3, "-0").ok
    assert not units.check_prose_match(-0.6, "0").ok and not units.check_prose_match(-0.3, "0.3").ok  # no zero: the sign is kept
    # An explicit tolerance is the writer's own: no sign rule
    assert units.check_prose_match(-0.04, "0.0", query={"tol": "0.05"}).ok


# A10 -------------------------------------------------------------------------------------------


def _claim_record() -> dict:
    return {"kind": "Claim", "id": "acme/rates:claim/n", "ref": {"kind": "claim", "name": "n"}}


def _review(rid: str, who: str) -> dict:
    return {"kind": "Review", "id": rid, "asset": "acme/rates:claim/n", "scope": "value", "current": True, "fields": {"reviewer": who, "verdict": "approved"}}


def test_a10_min_count_counts_reviewers_not_reviews():
    policy = {"reviews": [{"kinds": ["claim"], "scope": "value", "min_count": 2, "match": {}}]}
    same = audit.evaluate_review_policies([_claim_record(), _review("a", "jeremy"), _review("b", " Jeremy ")], policy)
    assert len(same) == 1 and "found 1 (2 reviews, by 1 reviewer;" in same[0].message
    two = audit.evaluate_review_policies([_claim_record(), _review("a", "jeremy"), _review("b", "ana")], policy)
    assert two == []


# A12 -------------------------------------------------------------------------------------------


def test_a12_a_stale_whole_dependency_review_is_listed_with_why():
    stale = {"scope": reviews.PIPELINE_SCOPE, "current": False, "status": "stale", "fields": {"reviewer": "desk", "verdict": "approved"},
             "why": "refreshed since review: chartbook.lock pins snapshot B of the commit, the review is of snapshot A."}
    summary = audit._summarize_reviews("acme/rates:claim/peak", {"kind": "Claim"}, {"acme/rates": [stale]})
    assert summary.open_hole and summary.stale_pipeline == [stale]
    report = audit.AuditReport(root="acme/report", claims=[audit.ClaimAuditReport(
        claim_id="acme/report:claim/x", name="x", spec_hash=None, content_hash=None, inline_ok=True,
        cone_assets=[summary],
    )])
    text = audit.format_audit_report(report)
    # the claim names what upstream has it, and why is said once below, of the dependency
    assert "! upstream, with a review out of date: acme/rates:claim/peak" in text
    assert "\n  acme/rates: the review of the whole dependency by desk (approved) is out of date: refreshed since review" in text


# A13, A20 --------------------------------------------------------------------------------------


def test_a13_a_misspelled_input_fails_everywhere_and_an_ignored_export_is_a_note(tmp_path):
    folder = _pipeline(
        tmp_path / "rates",
        project={"tex_files": ["./my paper/main.tex"]},
        claims={"n": {"body": "N is [600](#n).", "data": {"n": 600}}},
    )
    main_tex = _write(folder / "my paper" / "main.tex", "\\input{chartbook-values.tex}\n\\input{sections/intor}\nN \\cbcheck{600}{claim/n#n}.\n")
    _write(folder / ".gitignore", "chartbook-values.tex\n")
    _init_git(folder)
    notes: list = []
    results = claims.check_tex_files([main_tex], folder, notes=notes)
    (failed,) = [r for r in results if not r.ok]
    assert failed.hit.line == 2 and "sections/intor.tex, which is not in the project" in failed.message
    assert "Correct the path if it is misspelled" in failed.message and "export tex my paper" not in failed.message
    (note,) = notes
    # A20: the printed command quotes its path
    assert f"`chartbook export tex {_quoted('my paper/chartbook-values.tex')}`" in note.message
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report = audit.audit_claims(folder)
    assert not report.ok and any("sections/intor" in said for said in report.problems)
    assert any("git ignores and the build has not written yet" in said for said in report.warnings)
    problems = check.check_claims(load_manifest(folder), folder, allow_untracked=True, tex_warnings=False)
    assert any("sections/intor" in p.message for p in problems)


# A14 -------------------------------------------------------------------------------------------


def test_a14_two_cells_citing_one_ref_each_get_their_own_tip(tmp_path):
    folder = _pipeline(
        tmp_path / "rates",
        claims={"n": {"body": "N is [600](#n).", "data": {"n": 600}}},
        tables={"t2": {"path": "./tables/t2.tex"}},
    )
    _write(
        folder / "tables" / "t2.tex",
        "\\begin{tabular}{lr}\n\\toprule\nA & \\cbcheck{999}{claim/n\\#n} \\\\\nB & \\cbcheck{600}{claim/n\\#n} \\\\\n\\bottomrule\n\\end{tabular}\n",
    )
    record = {r["id"]: r for r in index.build_index(load_manifest(folder))["records"]}["acme/rates:table/t2"]
    tips = [cell["tip"] for row in record["tex"]["rows"] for cell in row["cells"] if "check" in cell]
    assert len(tips) == 2
    assert "(checked)" not in tips[0] and "mismatch" in tips[0].lower()
    assert tips[1].endswith("(checked)")


# A15 -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name, said", [("aux", "Windows keeps for a device (AUX)"), ("con.x", "(CON)"), ("NUL", "(NUL)"),
                                        ("lpt1.csv", "(LPT1)"), ("t.", "ends with a dot")])
def test_a15_a_name_windows_cannot_hold_is_refused(tmp_path, name, said):
    folder = _pipeline(tmp_path / "rates", tables={name: {"path": "./tables/fit.csv", "key_col": "model"}})
    with pytest.raises(ValueError, match="Rename it") as error:
        load_manifest(folder)
    assert said in str(error.value) and f"[tables.{name}]" in str(error.value)


def test_a15_names_that_only_begin_like_a_device_are_fine(tmp_path):
    folder = _pipeline(tmp_path / "rates", tables={n: {"path": f"./tables/{n}.csv", "key_col": "model"} for n in ("auxiliary", "con_x", "nul2", "a.b")})
    assert set(load_manifest(folder)["tables"]) == {"auxiliary", "con_x", "nul2", "a.b"}


# A16 -------------------------------------------------------------------------------------------


def test_a16_git_status_is_asked_twice_a_pipeline_and_paths_are_literal(tmp_path, monkeypatch):
    folder = _pipeline(
        tmp_path / "rates",
        claims={f"c{i}": {"body": "x", "data_path": f"./claims/c{i}.toml"} for i in range(20)},
    )
    for i in range(20):
        _write(folder / "claims" / f"c{i}.toml", f"v = {i}\n")
    _write(folder / "t1.csv", "a\n")
    _write(folder / "t[1].csv", "a\n")
    _init_git(folder)
    _git(folder, "rm", "--cached", "--quiet", "--", ":(literal)t[1].csv")
    status = identity.GitFileStatus(folder)
    assert status.status(folder / "t1.csv") == "tracked"
    assert status.status(folder / "t[1].csv") == "untracked"

    asked: list = []
    real_run = subprocess.run

    def counting(args, *rest, **kwargs):
        if isinstance(args, list) and ("ls-files" in args or "check-ignore" in args):
            asked.append(args)
        return real_run(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "run", counting)
    problems = check.check_claims(load_manifest(folder), folder)
    assert not [p for p in problems if "tracked" in p.message]
    assert len(asked) <= 2


# A17 -------------------------------------------------------------------------------------------


def test_a17_each_cbcheck_is_parsed_once_not_once_a_claim(tmp_path, monkeypatch):
    count = 30
    folder = _pipeline(
        tmp_path / "rates",
        project={"tex_files": ["./paper/main.tex"]},
        claims={f"c{i}": {"body": "x", "data": {"v": i}} for i in range(count)},
    )
    _write(folder / "paper" / "main.tex", "".join(f"\\cbcheck{{{i}}}{{claim/c{i}#v}}\n" for i in range(count)))
    calls = []
    real = audit.parse_asset_ref

    def counting(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(audit, "parse_asset_ref", counting)
    report = audit.audit_claims(folder)
    assert report.ok and all(c.tex_checks_total == 1 for c in report.claims)
    assert len(calls) < count * 3


# A18 -------------------------------------------------------------------------------------------


def test_a18_the_index_record_of_a_wide_table_is_capped_in_columns():
    columns = ["k", *(f"c{j}" for j in range(120))]
    rows = {f"r{i}": {"k": f"r{i}", **{f"c{j}": (None if j == 119 and i else j) for j in range(120)}} for i in range(10)}
    table = claims.ClaimTable(key_col="k", columns=columns, rows_by_key=rows)
    out = table.to_index_dict()
    assert out["columns"][0] == "k" and len(out["columns"]) == 50 and out["column_count"] == 121
    assert out["columns_truncated"] is True
    assert all(set(row) == set(out["columns"]) for row in out["rows"])
    assert "c119" in out["numeric_columns"] and "k" not in out["numeric_columns"]


# A19 -------------------------------------------------------------------------------------------


def test_a19_a_csv_not_in_utf8_is_said_with_how_to_save_it(tmp_path):
    folder = _pipeline(tmp_path / "rates", tables={"cp": {"path": "./tables/cp.csv", "key_col": "model"}})
    (folder / "tables").mkdir()
    (folder / "tables" / "cp.csv").write_bytes("model,beta\ncaf\u00e9,0.4\n".encode("cp1252"))
    problems = [p for p in check.check_claims(load_manifest(folder), folder, allow_untracked=True) if p.table == "tables.cp"]
    (problem,) = problems
    assert "is not UTF-8" in problem.message and "CSV UTF-8" in problem.message and "codec" not in problem.message
    with pytest.warns(UserWarning, match=r"\[tables\.cp\]: its data is left out of the index: .*not UTF-8"):
        index.build_index(load_manifest(folder))


# A lost table display: `lock inputs --check` fails where the lockfile names it, and warns where it does not -----


@pytest.mark.parametrize("before", [False, True], ids=["named", "a lockfile of 0.8.0"])
def test_pin_check_says_a_pinned_display_no_snapshot_holds(work, shown, store, monkeypatch, before):
    from chartbook import lock, snapshot as snapshot_mod
    from chartbook.store import FolderStore
    from tests.test_tables import MADE_AT, _drop_pin_snapshots, _lose_the_display, _reader, _without_displays

    snapshot_mod.make(shown, store=store, made_at=MADE_AT[0], ask=False)
    reader = _reader(work, '{ git = "../shown", mode = "results" }', of="acme/shown")
    lock.pin(reader, store)
    if before:
        _without_displays(reader)
    _drop_pin_snapshots(FolderStore(store.root))
    _DisplayTests()._later(shown, store)
    monkeypatch.setattr(lock, "_keep_a_display_of_each_pinned_commit", lambda *args: None)
    lock.run_gc(lock.plan_gc(FolderStore(store.root), recent_seconds=0, keep_days=0), FolderStore(store.root))
    if not before:
        _lose_the_display(store)
    monkeypatch.undo()
    monkeypatch.setenv("CHARTBOOK_STORE", str(store.root))
    result = CliRunner().invoke(main, ["lock", "inputs", "--check", "--project-dir", str(reader)])
    assert result.exit_code == (0 if before else 1), result.output
    assert ("warning: " in result.output) == before and "display file ./paper/t.tex" in result.output


# Round 5: regressions the round 4 fixes made -----------------------------------------------------

#: What table makers write after a number (esttab, stargazer, modelsummary, kableExtra, threeparttable)
_REAL_DECORATIONS = [
    r"0.12\sym{***}", r"0.12\sym{**}", r"0.12\sym{*}", r"0.12\sym{+}", r"0.12\sym{}", r"-0.421\sym{***}",
    r"0.12$^{***}$", r"0.12$^{*}$", r"0.12$^{\dagger}$", r"0.12^{***}",
    r"0.12\textsuperscript{a}", r"0.12\textsuperscript{b,c}", r"0.12\textsuperscript{ab}", r"0.12\textsuperscript{A}",
    r"0.12\textsuperscript{\textdagger}", r"0.12\textsuperscript{\textdaggerdbl}", r"0.12\textsuperscript{*}",
    r"0.12\sym{\textdagger}", r"0.12\sym{\dag}", r"0.12\sym{\ddag}", r"0.12\sym{\dagger}", r"0.12\sym{\ddagger}",
    r"0.12\textsuperscript{\S}", r"0.12\textsuperscript{\P}", r"0.12\textsuperscript{\#}", r"0.12\textsuperscript{§}",
    r"0.12\textsuperscript{¶}", r"0.12\textsuperscript{†‡}", r"0.12\tnote{a}", r"0.12\sym{***}\tnote{a}",
    r"0.12***", r"0.12**", r"0.12†", r"0.12\dagger",
]


@pytest.mark.parametrize("written", _REAL_DECORATIONS)
def test_r5_1_the_marks_tables_write_are_taken_off(written):
    assert units.strip_tex_decorations(written)[0] in ("0.12", "-0.421")
    value = -0.421 if written.startswith("-") else 0.12
    assert units.check_prose_match(value, units.strip_tex_decorations(written)[0], latex=True).ok


def test_r5_1_the_marks_round_3_took_off_still_come_off():
    # Every decoration above was taken off before round 4 too (its regex took any \sym{...} whole)
    old = re.compile(
        r"(?:\\(?:sym|tnote|textsuperscript)\s*\{[^{}]*\}"
        r"|\$?\s*(?:\{\})?\^\s*\{?\s*(?:(?:\*|\\ast|\\star|\\dagger|\\ddagger|†|‡)\s*)+\}?\$?"
        r"|\\(?:ast|star|dagger|ddagger)(?![A-Za-z])|\*|†|‡|\$\s*\$|\{\s*\})\s*$"
    )
    for written in _REAL_DECORATIONS:
        assert old.search(written), written


@pytest.mark.parametrize(
    "written", ["10\\textsuperscript{3}", "10\\textsuperscript{a1}", "10\\textsuperscript{1,2}", "10\\sym{x+1}", "10\\textsuperscript{abcd}"]
)
def test_r5_1_digits_or_more_than_marks_in_a_superscript_still_stay(written):
    assert units.strip_tex_decorations(written) == (written, False)


def test_r5_1_a_bare_plus_after_a_number_is_modelsummarys_mark():
    assert units.strip_tex_decorations("0.12+") == ("0.12", False)
    assert units.strip_tex_decorations("0.12\\sym{+}") == ("0.12", False)
    assert units.strip_tex_decorations("0.12\\sym{**}")[1]


def test_r5_1_the_scan_stays_fast_on_long_runs_of_marks():
    import time

    started = time.perf_counter()
    for filler in ("*", "\\dag", " ,", "a,", "+", "$^"):
        for _ in range(100):
            units.strip_tex_decorations("1\\sym{" + filler * (190 // len(filler)))
            units.strip_tex_decorations("1\\textsuperscript{" + filler * (190 // len(filler)) + "}")
            units.strip_tex_decorations("1$^{" + filler * (190 // len(filler)))
    assert time.perf_counter() - started < 8.0  # roomy for a slow CI runner: the quadratic versions took tens of seconds


def _gone_input(root: Path) -> Path:
    _pipeline(root, project={"tex_files": ["./paper/main.tex"]}, claims={"n": {"body": "N is [600](#n).", "data": {"n": 600}}})
    return _write(root / "paper" / "main.tex", "\\begin{document}\n\\input{sections/values}\n\\end{document}\n")


def test_r5_2_a_missing_input_in_a_project_with_no_git_is_a_note(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    root = tmp_path / "proj"
    main_tex = _gone_input(root)
    notes: list = []
    assert claims.check_tex_files([main_tex], root, notes=notes) == []
    (note,) = notes
    assert "paper/sections/values.tex, which is not there yet" in note.message
    assert "git" not in note.message
    assert "`chartbook export tex paper/sections/values.tex`" in note.message


def test_r5_2_in_git_an_ignored_input_is_a_note_and_a_typo_fails(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    main_tex = _gone_input(root)
    _write(root / "paper" / "other.tex", "\\input{sections/intor}\n")
    _write(root / ".gitignore", "paper/sections/values.tex\n")
    _init_git(root)
    asked: list = []
    real = identity.git_ignores
    monkeypatch.setattr(identity, "git_ignores", lambda repo, path: asked.append(path) or real(repo, path))
    notes: list = []
    assert claims.check_tex_files([main_tex], root, notes=notes) == []
    assert "which git ignores" in notes[0].message
    # The path git is asked of is the one written, from the project, never resolved (a mapped drive may resolve to UNC)
    assert [Path(p).as_posix() for p in asked] == ["paper/sections/values.tex"]
    results = claims.check_tex_files([root / "paper" / "other.tex"], root, notes=[])
    assert [r.ok for r in results] == [False] and "git-ignore it" in results[0].message


def test_r5_3_a_link_to_a_table_row_is_a_place_not_a_value(tmp_path):
    folder = _pipeline(tmp_path / "rates", tables=_FIT)
    _fit_csv(folder)
    _write(
        folder / "README.md",
        "# Rates\n\nSee [the OLS row](cb:table/fit#ols), [no row](cb:table/fit#iv), and [0.42](cb:table/fit#ols).\n",
    )
    problems = [p.message for p in check.check_claims(load_manifest(folder), folder, allow_untracked=True)]
    assert not [m for m in problems if "[the OLS row]" in m]
    (gone,) = [m for m in problems if "[no row]" in m]
    assert "no row 'iv'" in gone and "ols" in gone
    (numbered,) = [m for m in problems if "[0.42]" in m]
    assert "names a row" in numbered and "cb:table/fit#ols/beta" in numbered
    assert not [m for m in check.check_crosslinks(load_manifest(folder), folder) if "the OLS row" in m.message]


def test_r5_3_a_part_of_a_display_only_table_says_so_plainly(tmp_path):
    folder = _pipeline(tmp_path / "rates", tables={"shown": {"path": "./tables/shown.tex"}})
    _write(folder / "tables" / "shown.tex", "\\begin{tabular}{ll}a & b\\\\\\end{tabular}\n")
    _write(folder / "README.md", "# Rates\n\nSee [beta](cb:table/shown#ols/beta).\n")
    problems = [p.message for p in check.check_claims(load_manifest(folder), folder, allow_untracked=True)]
    (said,) = [m for m in problems if "[beta]" in m]
    assert "table/shown is a display file alone; it has no rows or cells to address: link cb:table/shown" in said
    assert "TypeError" not in said and "tables.path" not in said


@pytest.mark.parametrize(
    ("value", "written", "unit", "latex", "wanted"),
    [
        (0.00001, "-0.00%", "%", False, "'0.00%'"),
        (0.001, "-$0.00", None, False, "'$0.00'"),
        (0.001, "-0.0 pp", None, False, "'0.0 pp'"),
        (0.000001, "$-0.00$\\%", "%", True, "'$0.00$\\%'"),
        (0.001, "-0.00", None, False, "'0.00'"),
    ],
)
def test_r5_6_the_signed_zero_suggestion_keeps_the_unit_written(value, written, unit, latex, wanted):
    result = units.check_prose_match(value, written, stored_unit=unit, latex=latex)
    assert not result.ok and "Sign mismatch" in result.message
    assert f"write {wanted}, which keeps its sign" in result.message


def test_r5_4_a_tracked_file_whose_name_was_found_in_nfd_is_tracked(tmp_path):
    import unicodedata

    root = tmp_path / "repo"
    nfd = unicodedata.normalize("NFD", "résumé.md")
    _write(root / "p" / nfd, "x\n")
    _init_git(root)
    status = identity.GitFileStatus(root / "p")
    assert status.status(root / "p" / nfd) == "tracked"
    assert status.status(root / "p" / unicodedata.normalize("NFC", "résumé.md")) == "tracked"
    assert status.status(root / "p" / "other.md") == "untracked"


def test_r5_5_files_of_an_ignored_pipeline_folder_are_ignored(tmp_path):
    root = tmp_path / "repo"
    _write(root / "README.md", "x\n")
    _write(root / ".gitignore", "pipe/\n")
    _write(root / "pipe" / "a.md", "x\n")
    _init_git(root)
    status = identity.GitFileStatus(root / "pipe")
    assert status.status(root / "pipe" / "a.md") == "ignored"


def test_r5_5_where_git_ignores_case_an_ignored_folder_in_another_case_is_ignored(tmp_path):
    root = tmp_path / "repo"
    _write(root / "README.md", "x\n")
    _write(root / ".gitignore", "ig/\n")
    _write(root / "kept" / "t.md", "x\n")
    _init_git(root)
    _git(root, "config", "core.ignorecase", "true")
    # made after the first commit: where the disk tells case apart, git would have taken IG/ in by ig/ not matching
    _write(root / "IG" / "x.md", "x\n")
    status = identity.GitFileStatus(root)
    assert status.status(root / "ig" / "x.md") == "ignored"
    assert status.status(root / "KEPT" / "T.md") == "tracked"
    assert status.status(root / "new.md") == "untracked"


def test_r5_7_a_md_tables_remote_picture_is_said_by_its_words_in_a_site_from_a_store(tmp_path, monkeypatch):
    from chartbook import config
    from chartbook.writers.sphinx import _markdown_table_html

    table = _write(
        tmp_path / "t.md",
        "| a | b |\n|---|---|\n| ![tracker](https://evil.example/p.png) | [![logo](//evil.example/l.png)](https://x.example) |\n"
        "| ![sneaky](http:evil.example/q.png) | ![local](pics/ok.png) |\n",
    )
    record = {"location": {"kind": "file", "resolved_path": str(table)}}
    monkeypatch.delenv(config.UNTRUSTED_ENV_VAR, raising=False)
    trusted = _markdown_table_html(record)
    assert '<img src="https://evil.example/p.png"' in trusted
    monkeypatch.setenv(config.UNTRUSTED_ENV_VAR, "1")
    untrusted_html = _markdown_table_html(record)
    assert "evil.example/p.png" not in untrusted_html and "evil.example/l.png" not in untrusted_html and "evil.example/q.png" not in untrusted_html
    assert "<em>(picture: tracker)</em>" in untrusted_html and "<em>(picture: logo)</em>" in untrusted_html and "(picture: sneaky)" in untrusted_html
    assert '<img src="pics/ok.png" alt="local"' in untrusted_html


# --- Review of the round-4 fixes (r6) ---


def test_r6_a_row_link_whose_label_names_the_row_with_a_digit_passes(tmp_path):
    folder = _pipeline(tmp_path / "rates", tables=_FIT)
    _fit_csv(folder)
    _write(
        folder / "README.md",
        "# Rates\n\n[Model 2](cb:table/fit#ols), [2SLS](cb:table/fit#ols), [column (3)](cb:table/fit#ols), "
        "and [2019-01-31](cb:table/fit#ols).\n",
    )
    problems = [p.message for p in check.check_claims(load_manifest(folder), folder, allow_untracked=True)]
    assert not [m for m in problems if "[Model 2]" in m or "[2SLS]" in m or "[column (3)]" in m]
    # a label that is a value alone still means to be checked, so it is told to name a cell
    assert [m for m in problems if "[2019-01-31]" in m and "names a row" in m]


@pytest.mark.parametrize("written", ["0.12\\S", "0.12\\P", "0.12§", "0.12¶", "0.12\\#", "0.12\\S{}", "0.12\\textsection"])
def test_r6_a_bare_note_mark_after_a_value_is_taken_off(written):
    assert units.strip_tex_decorations(written) == ("0.12", False)


@pytest.mark.parametrize(
    ("label", "latex", "wanted"),
    [
        ("about 0.0", False, "about -0.0"),
        ("USD 0.00", False, "USD -0.00"),
        ("(0.00)", False, "(-0.00)"),
        ("$0.00", False, "-$0.00"),
        ("~0.0", False, "~-0.0"),
        ("$0.00$\\%", True, "$-0.00$\\%"),
        ("\\$0.00", True, "-\\$0.00"),
    ],
)
def test_r6_the_minus_of_a_suggested_zero_goes_before_the_number(label, latex, wanted):
    assert units._zero_with_sign(label, negative=True, latex=latex) == wanted


def test_r6_a_file_under_an_ignored_folder_two_levels_up_is_ignored(tmp_path):
    (tmp_path / ".gitignore").write_text("ign/\n", encoding="utf-8", newline="\n")
    folder = tmp_path / "ign" / "p"
    folder.mkdir(parents=True)
    (folder / "a.txt").write_text("x\n", encoding="utf-8", newline="\n")
    _init_git(tmp_path)
    assert identity.GitFileStatus(folder).status(folder / "a.txt") == "ignored"
