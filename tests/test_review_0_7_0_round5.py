"""Round 5 review of 0.7.0: a regression test for each fix.

Each test names its finding (A1 to A10, U1 to U6).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import lock
from chartbook.cli import main
from chartbook.gitcache import GitCache
from chartbook.store import FolderStore
from tests.test_claims_lock import _commit, _git, _write_toml
from tests.test_claims_lock import finm_upstream  # noqa: F401 - fixture
from tests.fixtures import as_printed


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


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _files(folder: Path) -> list:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()) if folder.exists() else []


def _report(work: Path, dependency: dict, ig: str = "21.2") -> Path:
    """A pipeline whose README, paper and claim cite finm/wrds's results."""
    downstream = work / "report"
    _write_toml(
        downstream / "chartbook.toml",
        {
            "project": {"id": "finm/report", "name": "Report", "tex_files": ["./paper.tex"]},
            "dependencies": {"finm/wrds": dependency},
            "claims": {
                "summary": {
                    "body": f"IG OAS widened [{ig} bps](cb:finm/wrds:claim/credit_spreads#ig_chg).",
                    "depends_on": ["finm/wrds:claim/credit_spreads"],
                }
            },
        },
    )
    _write(downstream / "README.md", "# Report\n")
    _write(
        downstream / "paper.tex",
        "Alpha was \\cbcheck{0.42}{finm/wrds:table/ff_table6#S1B1/alpha}.\n",
    )
    _git(downstream, "init", "--quiet", "-b", "main")
    _commit(downstream, "Initial downstream")
    return downstream


def _cli(*args: str):
    return CliRunner().invoke(main, list(args), catch_exceptions=False)


# A1 --------------------------------------------------------------------------------------------


class TestA1AChecksWritesNothing:
    """`run --check`, `audit` and `claims check-tex` never pin a dependency with no pin, nor put anything in the store."""

    def test_no_lockfile_is_written_and_the_store_stays_empty(self, work, finm_upstream, store):
        downstream = _report(work, {"path": "../finm_wrds", "mode": "results"})
        for args in (
            ["run", "--check"],
            ["claims", "check-tex"],
            ["audit"],  # it fails for the lockfile it lacks: no write either way
        ):
            result = _cli(*args, "--project-dir", str(downstream))
            assert result.exit_code == (1 if args[0] == "audit" else 0), (args, result.output)
            assert not (downstream / lock.LOCK_FILE).exists(), args
            assert _files(store.root) == [], args
        said = _cli("run", "--check", "--project-dir", str(downstream)).output
        assert "not pinned yet" in said
        tex = _cli("claims", "check-tex", "--project-dir", str(downstream)).output
        assert "1 not checked (not pinned yet)" in tex and "a check pins nothing" in tex

    def test_a_read_outside_a_check_still_pins(self, work, finm_upstream, store):
        from chartbook import claims

        downstream = _report(work, {"path": "../finm_wrds", "mode": "results"})
        assert claims.get("finm/wrds:claim/credit_spreads#ig_chg", project_dir=downstream).value == pytest.approx(21.2)
        assert (downstream / lock.LOCK_FILE).exists()


# A2 --------------------------------------------------------------------------------------------


class TestA2AResultsPinIsCheckedWithNoStore:
    """With a committed lockfile and an empty store, a results pin is read from git at its commit, and nothing is written."""

    def test_a_path_results_pin(self, work, finm_upstream, store, monkeypatch):
        downstream = _report(work, {"path": "../finm_wrds", "mode": "results"})
        lock.pin(downstream, store)
        empty = work / "empty-store"
        monkeypatch.setenv("CHARTBOOK_STORE", str(empty))
        before = (downstream / lock.LOCK_FILE).read_bytes()
        for args in (["run", "--check"], ["claims", "check-tex"], ["audit"]):
            result = _cli(*args, "--project-dir", str(downstream))
            assert result.exit_code == 0, (args, result.output)
            assert "does not have it" not in result.output, (args, result.output.splitlines())
            assert "sync" not in result.output and "run --snapshot" not in result.output
        assert _files(empty) == [] and (downstream / lock.LOCK_FILE).read_bytes() == before
        # And it is checked: a wrong number in the claim body fails
        text = (downstream / "chartbook.toml").read_text(encoding="utf-8").replace("21.2 bps", "29.2 bps")
        _write(downstream / "chartbook.toml", text)
        result = _cli("run", "--check", "--project-dir", str(downstream))
        assert result.exit_code == 1 and "29.2" in result.output

    def test_a_path_results_pin_whose_commit_git_lacks_names_git_fetch(self, work, finm_upstream, store, monkeypatch):
        downstream = _report(work, {"path": "../finm_wrds", "mode": "results"})
        lock.pin(downstream, store)
        text = (downstream / lock.LOCK_FILE).read_text(encoding="utf-8")
        commit = _git(finm_upstream, "rev-parse", "HEAD")
        _write(downstream / lock.LOCK_FILE, text.replace(commit, "1" * 40))
        monkeypatch.setenv("CHARTBOOK_STORE", str(work / "empty-store"))
        result = _cli("run", "--check", "--project-dir", str(downstream))
        assert result.exit_code == 0  # not checked, with a warning: a check fetches nothing (round 6, C1)
        assert "does not have that commit" in result.output and "fetch` gets it" in result.output
        assert "sync" not in result.output and "run --snapshot" not in result.output

    def test_a_git_results_pin_reads_the_clone_and_fetches_nothing(self, work, finm_upstream, store, cache, monkeypatch):
        downstream = _report(work, {"git": "../finm_wrds", "mode": "results"})
        lock.pin(downstream, store, git_cache=cache)
        empty = work / "empty-store"
        monkeypatch.setenv("CHARTBOOK_STORE", str(empty))
        result = _cli("run", "--check", "--project-dir", str(downstream))
        assert result.exit_code == 0, result.output
        assert _files(empty) == []
        # A machine whose clone lacks the commit: a check fetches nothing, and says what does
        fresh = work / "fresh-cache"
        monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(fresh))
        result = _cli("run", "--check", "--project-dir", str(downstream))
        assert result.exit_code == 0  # not checked, with a warning (round 6, C1)
        assert "fetched here" in result.output and "chartbook lock inputs" in result.output
        assert "sync" not in result.output
        assert not any(fresh.rglob("objects")) if fresh.exists() else True


# A5 --------------------------------------------------------------------------------------------


def _paper(work: Path, tex: str = "", **sections) -> Path:
    """A pipeline with a claim `fit`, tables `t2` (display and data), `summary` (a keyed csv) and `fit` (a toml)."""
    folder = work / "paper"
    manifest = {
        "project": {"id": "acme/paper", "name": "Paper", **({"tex_files": ["./paper.tex"]} if tex else {})},
        "tables": {
            "t2": {"path": "./_output/t2.tex", "data_path": "./tables/t2.toml"},
            "summary": {"path": "./tables/summary.csv", "key_cols": ["sample", "horizon"]},
            "fit": {"path": "./tables/fit.toml"},
        },
        "claims": {"fitc": {"body": "R2 is [0.31](#r2).", "data": {"r2": 0.31}}},
        **sections,
    }
    _write_toml(folder / "chartbook.toml", manifest)
    _write(folder / "README.md", "# Paper\n")
    _write(folder / "_output" / "t2.tex", "\\begin{tabular}{lc} beta & 0.42 \\\\ \\end{tabular}\n")
    _write(folder / "tables" / "t2.toml", "[ols]\nbeta = 0.42\nn = 1200\n")
    _write(folder / "tables" / "summary.csv", "sample,horizon,mean\nfull,1,0.42\nfull,5,0.51\n")
    _write(folder / "tables" / "fit.toml", "[ols]\nr2 = 0.31\n")
    if tex:
        _write(folder / "paper.tex", tex)
    _git(folder, "init", "--quiet", "-b", "main")
    _commit(folder, "Initial paper")
    return folder


class TestA5ABareNameIsSaidWithTheKindItIsDeclaredAs:
    def test_a_claim_is_said_as_a_claim(self, work, store):
        folder = _paper(work, tex="R2 \\cbcheck{0.31}{fitc\\#r2}.\n")
        tex = _cli("claims", "check-tex", "--project-dir", str(folder)).output
        assert "write 'claim/fitc#r2'" in tex and "dataframe/fitc" not in tex
        audit = _cli("audit", "fitc", "--project-dir", str(folder)).output
        assert "write 'claim/fitc'" in audit and "dataframe/fitc" not in audit
        review = _cli("review", "add", "fitc", "--verdict", "approved", "--set", "reviewer=ann", "--project-dir", str(folder)).output
        assert "write 'claim/fitc'" in review

    def test_a_part_offers_only_a_claim_or_a_table(self, work, store):
        folder = _paper(work)
        said = _cli("path", "fit#ols/r2", "--project-dir", str(folder)).output
        assert "table/fit#ols/r2" in said and "dataframe/" not in said
        # Declared as both, both are offered
        both = _cli("path", "fit", "--project-dir", str(folder)).output
        assert "chartbook path table/fit" in both and "dataframe/" not in both

    def test_a_dependencys_chart_is_said_as_a_chart(self, work, store):
        from chartbook import snapshot

        up = work / "up"
        _write_toml(
            up / "chartbook.toml",
            {"project": {"id": "acme/up", "name": "Up"}, "charts": {"chart_0_0": {"path": "./_output/c.html", "docs": "A chart."}}},
        )
        _write(up / "README.md", "# Up\n")
        _write(up / "_output" / "c.html", "<html></html>\n")
        _git(up, "init", "--quiet", "-b", "main")
        _commit(up, "Up")
        snapshot.make(up, store, ask=False)
        down = work / "down"
        _write_toml(down / "chartbook.toml", {"project": {"id": "acme/down", "name": "Down"}, "dependencies": {"up": {"path": "../up"}}})
        _git(down, "init", "--quiet", "-b", "main")
        _commit(down, "Down")
        lock.pin(down, store)
        said = _cli("path", "up:chart_0_0", "--project-dir", str(down)).output
        assert "chartbook path up:chart/chart_0_0" in said and "dataframe/" not in said, said


# A6 --------------------------------------------------------------------------------------------


_BAD_TEX = (
    "Good \\cbval{claim/fitc}{r2} and \\num{\\cbval{table/t2}{ols/n}}.\n"
    "Bad \\cbval{table/t2}{ols/bta}, \\cbval{claim/fitc}{nope}. % \\cbval{claim/zz}{q} is a comment\n"
    "\\cbtable{t2}\n"
    "\\cbtable{summary}\n"
    "\\cbchart[width=1in]{nochart}\n"
)


class TestA6CbvalCbtableAndCbchartAreChecked:
    def test_run_check_check_tex_and_audit_fail_on_each(self, work, store):
        folder = _paper(work, tex=_BAD_TEX)
        for args in (["run", "--check"], ["claims", "check-tex"], ["audit"]):
            result = _cli(*args, "--project-dir", str(folder))
            assert result.exit_code == 1, (args, result.output)
            out = result.output
            assert "\\cbval{table/t2}{ols/bta}" in out and "No key 'bta'" in out, args
            assert "\\cbval{claim/fitc}{nope}" in out, args
            assert "table/summary has no display file" not in out  # said as below
            assert "table/summary: it has no display file (./tables/summary.csv is its data), so \\cbtable cannot draw it" in out, args
            assert "declares no chart named 'nochart'" in out, args
            assert "claim/zz" not in out and "\\cbtable{t2}:" not in out and "ols/n" not in out, args

    def test_a_good_paper_passes(self, work, store):
        folder = _paper(work, tex="Good \\cbval{claim/fitc}{r2}, \\cbval{table/summary}{full/1/mean}.\n\\cbtable{t2}\n")
        result = _cli("claims", "check-tex", "--project-dir", str(folder))
        assert result.exit_code == 0, result.output


# A7 --------------------------------------------------------------------------------------------


def test_a7_a_results_path_dependency_in_another_repository_is_told_to_name_its_repository(work, finm_upstream, store):
    _git(finm_upstream, "remote", "add", "origin", "https://example.org/finm/wrds.git")
    downstream = _report(work, {"path": "../finm_wrds", "mode": "results"})
    out = _cli("run", "--check", "--project-dir", str(downstream)).output
    assert '{ git = "https://example.org/finm/wrds.git", mode = "results" }' in out
    assert "read from the store on any machine" not in out


# A8 --------------------------------------------------------------------------------------------


def test_a8_a_bad_cell_link_names_its_link_and_has_no_stray_quotes(work, store):
    folder = _paper(work)
    _write(folder / "README.md", "# Paper\n\nMean [0.42](cb:table/summary#full/2/mean).\n")
    _commit(folder, "README")
    out = _cli("run", "--check", "--project-dir", str(folder)).output
    line = next(said for said in out.splitlines() if "full/2" in said)
    assert "[0.42](cb:table/summary#full/2/mean): " in line
    assert ': "' not in line and not line.rstrip().endswith('"'), line


# A9 --------------------------------------------------------------------------------------------


class TestA9Tables:
    def test_a_dotted_key_is_refused(self, work, store):
        folder = _paper(work)
        before = (folder / "tables" / "fit.toml").read_text(encoding="utf-8")
        result = _cli("tables", "write", "fit", "--set", "ols.r2=0.5", "--project-dir", str(folder))
        assert result.exit_code == 1
        assert "a '.' is not a path into a group" in result.output and "--from-json" in result.output
        assert (folder / "tables" / "fit.toml").read_text(encoding="utf-8") == before

    def test_the_cli_says_what_a_table_is_made_of_in_plain_words(self, work, store):
        folder = _paper(work)
        listed = _cli("ls", "tables", "--project-dir", str(folder)).output
        # The folder's own, as it is typed in the folder
        assert re.search(r"^table/summary +this folder$", listed, re.M) and "tier" not in listed, listed
        shown = _cli("tables", "show", "summary", "--project-dir", str(folder)).output
        assert re.search(r"^  Data +.*summary\.csv$", shown, re.M) and "Tier" not in shown

    def test_the_guides_show_a_row_by_its_key_cols_and_scale(self, work, store):
        ref = (Path(__file__).resolve().parents[1] / "docs_src" / "reference" / "claims-and-tables.md").read_text(encoding="utf-8")
        assert "table/summary#full/1/mean" in ref
        assert "?scale=" in ref
        folder = _paper(work)
        assert _cli("tables", "get", "table/summary#full/1/mean", "--project-dir", str(folder)).output.strip() == "0.42"


# A3, A4, U1, U3, U5 (docs) ---------------------------------------------------------------------


def _of_0_7_0() -> str:
    """The changelog's section for 0.7.0, the release these examples came with."""
    text = (Path(__file__).resolve().parents[1] / "docs_src" / "changelog.md").read_text(encoding="utf-8")
    return text.split("\n## [0.7.0]", 1)[1].split("\n## [", 1)[0]


def test_a4_u1_u3_u5_the_changelog_examples_are_ones_the_code_takes():
    from chartbook.refs import parse_asset_ref

    said = _of_0_7_0()
    assert "{peak_10y#peak}" not in said and "\\cbcheck{4.98\\%}{claim/peak_10y#peak}" in said
    assert "(cb:yields)" not in said and "definition_hash`, and goes stale" not in said
    assert "or a small keyed CSV" not in said
    assert "`spec_hash` (and, for a review of a whole dependency" in said
    assert "`definition_hash` is still read" not in said and "record each again" in said  # U3
    assert "Notebooks are published by default now" in said  # U1
    assert "[x](cb:table/<name>#<row>/<column>)" in said  # U5
    for ref in ("claim/peak_10y#peak", "dataframe/yields", "claim/peak_10y"):
        assert parse_asset_ref(ref, require_kind=True)


def test_a3_the_reviews_guide_says_where_review_add_writes():
    guide = (Path(__file__).resolve().parents[1] / "docs_src" / "reference" / "claims-and-tables.md").read_text(encoding="utf-8")
    assert "writes to `./reviews/<asset>.toml`, and refuses" not in guide
    assert "`./audit/<asset>.toml`" in guide


def test_a3_review_add_writes_in_the_folder_the_setting_names(work, store):
    folder = _paper(work)
    text = (folder / "chartbook.toml").read_text(encoding="utf-8").replace(
        '[project]\n', '[project]\nreviews = ["./audit/*.toml"]\n', 1
    )
    _write(folder / "chartbook.toml", text)
    result = _cli("review", "add", "claim/fitc", "--verdict", "approved", "--set", "reviewer=ann", "--project-dir", str(folder))
    assert result.exit_code == 0, result.output
    assert list((folder / "audit").glob("*.toml")) and not (folder / "reviews").exists()


# U1 --------------------------------------------------------------------------------------------


def test_u1_publish_calls_out_the_notebooks_it_stages(work, store):
    import json

    folder = _paper(work)
    nb = {"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    _write(folder / "notebooks" / "explore.ipynb", json.dumps(nb))
    text = (folder / "chartbook.toml").read_text(encoding="utf-8") + '\n[notebooks.explore]\npath = "./notebooks/explore.ipynb"\n'
    _write(folder / "chartbook.toml", text)
    _commit(folder, "notebook")
    result = _cli("publish", "--publish-dir", str(work / "out"), "--project-dir", str(folder))
    assert result.exit_code == 0, result.output
    assert re.search(r"^  1 notebook +explore$", result.output, re.M) and "publish = false" in result.output


# U3 --------------------------------------------------------------------------------------------


class TestU3ReviewsFromBefore070:
    def test_a_stale_review_that_says_definition_hash_says_why(self):
        from chartbook import reviews

        record = {"content_hash": "sha256:" + "c" * 64, "spec_hash": "sha256:" + "d" * 64}
        reader = reviews._ReviewReader("acme/rates", {}, {"acme/rates:claim/peak": record}, commits={})
        old = {"asset": "claim/peak", "target_hash": "sha256:" + "a" * 64, "scope": "value", "definition_hash": "sha256:" + "b" * 64}
        (entry,) = reader.entries({"review": [old]}, "r.toml", "reviews/r.toml", "reviews/r.toml")
        assert not entry.current and "recorded before ChartBook 0.7.0" in entry.why
        assert "`chartbook review add claim/peak`. It gave no verdict" in entry.why
        # The line is one that `chartbook review add` takes: with the verdict it asks for, and what the reviewer gave
        signed = {**old, "verdict": "approved", "reviewer": "ann"}
        (entry,) = reader.entries({"review": [signed]}, "r.toml", "reviews/r.toml", "reviews/r.toml")
        assert entry.why.endswith(as_printed("record it again, `chartbook review add claim/peak --verdict approved --set reviewer=ann`.")), entry.why
        assert reviews.recorded_before({"why": entry.why}).typed == as_printed("chartbook review add claim/peak --verdict approved --set reviewer=ann")
        new = {k: v for k, v in old.items() if k != "definition_hash"}
        (plain,) = reader.entries({"review": [new]}, "r.toml", "reviews/r.toml", "reviews/r.toml")
        assert not plain.current and plain.why == "it changed since"  # and nothing of an earlier ChartBook

    def test_pin_update_at_the_same_commit_says_rehashed_not_moved(self, work, finm_upstream, store):
        import json

        downstream = _report(work, {"path": "../finm_wrds", "mode": "results"})
        lock.pin(downstream, store)
        # As a lockfile of an earlier ChartBook: the same commit, its claim hashed another way
        lock_file = downstream / lock.LOCK_FILE
        data = json.loads(lock_file.read_text(encoding="utf-8"))
        for record in data["inputs"]["records"]:
            if record.get("id") == "finm/wrds:claim/credit_spreads":
                record["content_hash"] = "sha256:" + "e" * 64
        lock_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
        report = lock.update(downstream, store=store)
        statuses = {e.asset: e.status for e in report.events if e.asset}
        assert statuses["finm/wrds:claim/credit_spreads"] == "rehashed", statuses
        out = _cli("lock", "inputs", "--update", "--project-dir", str(downstream)).output
        assert "moved" not in out


# U4 --------------------------------------------------------------------------------------------


def test_u4_a_dependency_commit_from_before_070_has_its_claims_reviews_read(work):
    from chartbook import reviews

    up = work / "up"
    _write_toml(up / "chartbook.toml", {"project": {"id": "acme/up", "name": "Up"}, "claims": {"peak": {"body": "x", "data": {"v": 1}}}})
    _write(
        up / "claims" / "reviews" / "peak.toml",
        '[[review]]\nasset = "claim/peak"\ntarget_hash = "sha256:' + "a" * 64 + '"\nscope = "value"\nreviewer = "ana"\n',
    )
    _git(up, "init", "--quiet", "-b", "main")
    commit = _commit(up, "Up, before 0.7.0")
    down = work / "down"
    down.mkdir()
    found = reviews._reviews_of_a_dependency(
        down, "acme/up", {}, {"kind": "path", "path": "../up", "commit": commit}, {}, None, None
    )
    assert [r.fields.get("reviewer") for r in found] == ["ana"]


# U5 --------------------------------------------------------------------------------------------


def test_u5_the_table_path_refusal_says_to_rewrite_the_links(work):
    from chartbook.manifest import load_manifest

    folder = work / "p"
    _write_toml(
        folder / "chartbook.toml",
        {"project": {"id": "acme/p", "name": "P"}, "claims": {"ff": {"body": "a [1](#S1/alpha)", "table_path": "./t.csv", "key_col": "s"}}},
    )
    _write(folder / "t.csv", "s,alpha\nS1,1\n")
    with pytest.raises(ValueError) as said:
        load_manifest(folder)
    assert "[x](cb:table/ff#<row>/<column>)" in str(said.value)


# U6 --------------------------------------------------------------------------------------------


def test_u6_rows_are_said_to_have_begun_in_060():
    assert lock.ROWS_SINCE == "0.6.0" and lock.SINCE == "0.8.0"
    assert "from before ChartBook 0.6.0, which recorded no rows" in lock.without_rows_said(["acme/rates:x"])

    class Taken:
        assets = {"claim/x": {}}
        built_with = {"chartbook": "0.6.1"}

    assert not lock._from_before_rows(Taken())
    Taken.built_with = {"chartbook": "0.5.2"}
    assert lock._from_before_rows(Taken())


# A10 -------------------------------------------------------------------------------------------


def test_a10_a_name_longer_than_a_file_system_takes_is_refused(work):
    from chartbook.manifest import load_manifest

    folder = work / "p"
    _write_toml(
        folder / "chartbook.toml",
        {"project": {"id": "acme/p", "name": "P"}, "dataframes": {"d": {"path": "./d.parquet", "docs_path": "./docs/" + "a" * 300 + ".md"}}},
    )
    with pytest.raises(ValueError, match="at most 255"):
        load_manifest(folder)
    result = _cli("run", "--check", "--project-dir", str(folder))
    assert result.exit_code == 1 and "at most 255" in result.output and "Traceback" not in result.output
