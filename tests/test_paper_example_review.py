"""Review of PR #329 (the rates_paper example), 2026-12-12: a regression test for each fix outside the lockfile.

Each test names its finding by number.
"""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest

from chartbook import snapshot
from tests.test_claims_lock import _commit, _git, _write_toml


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


# 2 ---------------------------------------------------------------------------------------------


def _with_results(folder: Path) -> Path:
    _write_toml(
        folder / "chartbook.toml",
        {
            "project": {"id": "acme/paper"},
            "claims": {"c": {"body": "Up [1](#v).", "data_path": "./claims/c.toml"}},
            "tables": {"t": {"path": "./_output/t.tex", "data_path": "./tables/t.csv", "key_cols": ["k"]}},
        },
    )
    _write(folder / "claims" / "c.toml", "v = 1\n")
    _write(folder / "tables" / "t.csv", "k,v\na,1\n")
    _write(folder / "README.md", "# Paper\n")
    _git(folder, "init", "--quiet", "-b", "main")
    _commit(folder, "init")
    return folder


def test_2_a_snapshot_refused_for_results_the_build_rewrote_says_to_review_and_commit(tmp_path):
    folder = _with_results(tmp_path / "paper")
    _write(folder / "claims" / "c.toml", "v = 2\n")
    _write(folder / "tables" / "t.csv", "k,v\na,2\n")
    with pytest.raises(snapshot.SnapshotError) as refused:
        snapshot.require_committed(folder, "acme/paper")
    said = str(refused.value)
    assert "the build rewrote claims/c.toml, tables/t.csv" in said, said
    assert "Review the diff (`git diff`) and commit, then snapshot" in said, said


def test_2_other_changes_beside_them_are_listed_and_the_rewritten_named(tmp_path):
    folder = _with_results(tmp_path / "paper")
    _write(folder / "claims" / "c.toml", "v = 2\n")
    _write(folder / "README.md", "# Paper, changed\n")
    with pytest.raises(snapshot.SnapshotError) as refused:
        snapshot.require_committed(folder, "acme/paper")
    said = str(refused.value)
    assert "README.md" in said and "The build rewrote claims/c.toml: review the diff" in said, said


def test_2_a_pipeline_below_its_repositorys_top(tmp_path):
    repo = tmp_path / "repo"
    folder = repo / "examples" / "paper"
    _with_results(folder)
    # One repository at the top, not one in the pipeline's folder
    shutil.rmtree(
        folder / ".git",
        onerror=lambda function, path, _: (os.chmod(path, stat.S_IWRITE | stat.S_IREAD), function(path)),
    )
    _git(repo, "init", "--quiet", "-b", "main")
    _commit(repo, "init")
    _write(folder / "tables" / "t.csv", "k,v\na,3\n")
    with pytest.raises(snapshot.SnapshotError, match="the build rewrote tables/t.csv"):
        snapshot.require_committed(folder, "acme/paper")


# 8 ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("pipeline", ["rates_paper", "backofficedev/rates_paper"])
def test_8_impact_shows_a_pipeline_by_its_id(pipeline):
    from chartbook import audit

    report = audit.ImpactReport(
        source="backofficedev/rate_forecast:table/forecast_eval",
        impacted_assets=[
            {"id": pipeline, "kind": "Pipeline", "via": "depends_on", "depth": 1},
            {"id": f"{pipeline}:table/rmse_by_horizon", "kind": "Table", "via": "depends_on", "depth": 1},
        ],
    )
    shown = audit.format_impact_report(report)
    assert f"- Pipeline {pipeline} (via" in shown, shown
    assert "dataframe/" not in shown, shown
    assert f"- Table {pipeline}:table/rmse_by_horizon" in shown, shown


# 9 ---------------------------------------------------------------------------------------------


def _appendix_of(*written: str) -> str:
    from chartbook import claims

    results = [
        claims.TexCheckResult(
            index=n, hit=claims.TexCheckHit(file=Path("/p/paper/main.tex"), line=n, written=text, raw_ref="claim/c#v"),
            ok=True, message="", resolved_ref="claim/c#v", stored_value=4.26, stored_unit="pct",
        )
        for n, text in enumerate(written, 1)
    ]
    return claims.render_tex_appendix_latex(results, base_dir=Path("/p"))


def test_9_the_appendix_prints_a_citation_as_the_paper_does():
    appendix = _appendix_of(r"4.26\%", "December 31, 2025", r"1{,}000", r"5\,bps")
    assert r"\texttt{{4.26\%}}" in appendix, appendix
    assert r"\textbackslash{}" not in appendix, appendix
    assert r"\texttt{{December 31, 2025}}" in appendix and r"\texttt{{1{,}000}}" in appendix and r"\texttt{{5\,bps}}" in appendix


@pytest.mark.parametrize(
    "odd",
    ["4.26%", "{4.26", "4.26}", r"$\sqrt{20}$", r"\input{secret}", "a_b", "x # y", "a\\\\b", "50 \\", r"\def\x{1}"],
)
def test_9_text_that_is_not_safe_tex_is_printed_literally(odd):
    from chartbook import claims

    appendix = _appendix_of(odd)
    assert f"\\texttt{{{claims._latex_escaped(odd)}}}" in appendix, appendix


def test_9_a_citation_over_lines_is_on_one_line_in_the_appendix():
    """A blank line in it ended the appendix's paragraph inside \\texttt, and TeX stopped."""
    assert r"\texttt{{1 2}}" in _appendix_of("1\n\n2") and r"\texttt{50\%}" in _appendix_of("50%\n\n")


# 12 --------------------------------------------------------------------------------------------


def test_12_check_tex_reads_the_pipelines_own_table_files_whether_or_not_the_export_is_written(tmp_path, monkeypatch):
    """The paper inputs Table 1 through the export (`\\cbtable`), which git ignores: check-tex with no paths read
    12 citations of rates_paper before the build wrote it and 24 after. It reads the tables' .tex files too now."""
    import json

    from click.testing import CliRunner

    from chartbook.cli import main

    folder = tmp_path / "paper"
    _write_toml(
        folder / "chartbook.toml",
        {
            "project": {"id": "acme/paper", "tex_files": ["paper/main.tex"]},
            "claims": {"c": {"body": "Up [1](#v).", "data": {"v": 1}}},
            "tables": {"t": {"path": "./_output/t.tex", "data_path": "./tables/t.csv", "key_cols": ["k"]}},
        },
    )
    _write(folder / "tables" / "t.csv", "k,v\na,2\n")
    _write(folder / "README.md", "# Paper\n")
    _write(folder / ".gitignore", "/_output/\n/paper/values.tex\n")
    _write(folder / "paper" / "main.tex", "\\input{values.tex}\nUp \\cbcheck{1}{claim/c\\#v}.\n\\cbtable{t}\n")
    _git(folder, "init", "--quiet", "-b", "main")
    _commit(folder, "init")
    _write(folder / "_output" / "t.tex", "A \\cbcheck{2}{table/t\\#a/v}.\n")
    monkeypatch.chdir(folder)

    def cited() -> list:
        result = CliRunner().invoke(main, ["claims", "check-tex", "--json"])
        assert result.exit_code == 0, result.output
        return sorted(item["ref"] for item in json.loads(result.stdout) if item["kind"] == "cbcheck")

    before = cited()
    assert len(before) == 2, before
    # The export written: it inputs the table, read once
    _write(folder / "paper" / "values.tex", "\\input{../_output/t.tex}\n")
    assert cited() == before


# 13 --------------------------------------------------------------------------------------------


def test_13_the_ok_line_of_run_check_says_what_of_a_paper_it_checked(tmp_path, monkeypatch):
    from click.testing import CliRunner

    from chartbook import cli
    from chartbook.cli import main

    folder = tmp_path / "paper"
    _write_toml(
        folder / "chartbook.toml",
        {
            "project": {"id": "acme/paper", "name": "Paper", "tex_files": ["paper.tex"]},
            "claims": {"c": {"body": "Up [1](#v) and [2](#w).", "data": {"v": 1, "w": 2}}},
        },
    )
    _write(folder / "README.md", "# Paper\n")
    _write(folder / "paper.tex", "Up \\cbcheck{1}{claim/c\\#v} and \\cbcheck{2}{claim/c\\#w}.\n")
    _git(folder, "init", "--quiet", "-b", "main")
    _commit(folder, "init")
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(main, ["run", "--check"])
    assert result.exit_code == 0, result.output
    assert "1 claims, 2 \\cbcheck citations)" in result.stdout, result.stdout
    # And the review rules, where there are some
    manifest = {"project": {"tex_files": ["paper.tex"]}, "policy": {"reviews": [{"kinds": ["claim"]}]}}
    assert cli._papers_checked(manifest, folder) == ", 2 \\cbcheck citations, 1 review rule"
    assert cli._papers_checked({"project": {}}, folder) == ""


# 5 ---------------------------------------------------------------------------------------------


def test_5_the_appendix_a_check_writes_is_not_noted_and_the_note_names_what_writes_it(tmp_path, monkeypatch):
    """The first `chartbook run` of rates_paper noted `\\input{fact-check.tex}` with only `chartbook export tex` to
    write it, in the very step that writes it, the fact-checker's appendix."""
    from click.testing import CliRunner

    from chartbook.cli import main

    folder = tmp_path / "paper"
    _write_toml(
        folder / "chartbook.toml",
        {"project": {"id": "acme/paper", "tex_files": ["paper/main.tex"]}, "claims": {"c": {"body": "Up [1](#v).", "data": {"v": 1}}}},
    )
    _write(folder / "README.md", "# Paper\n")
    _write(folder / ".gitignore", "/paper/fact-check.tex\n")
    _write(folder / "paper" / "main.tex", "Up \\cbcheck{1}{claim/c\\#v}.\n\\IfFileExists{fact-check.tex}{\\input{fact-check.tex}}{}\n")
    _git(folder, "init", "--quiet", "-b", "main")
    _commit(folder, "init")
    monkeypatch.chdir(folder)

    alone = CliRunner().invoke(main, ["claims", "check-tex"])
    assert alone.exit_code == 0, alone.output
    assert "fact-check.tex" in alone.stderr and "chartbook claims check-tex --appendix paper/fact-check.tex" in alone.stderr, alone.stderr
    assert "chartbook export tex paper/fact-check.tex" in alone.stderr  # it may be either: both are said

    writing = CliRunner().invoke(main, ["claims", "check-tex", "--appendix", "paper/fact-check.tex"])
    assert writing.exit_code == 0, writing.output
    assert "note:" not in writing.stderr, writing.stderr
    assert (folder / "paper" / "fact-check.tex").is_file()


# 3, 4, 7 ---------------------------------------------------------------------------------------

PAPER_DIR = Path(__file__).parents[1] / "examples" / "rates_paper"


def _paper_dodo(monkeypatch, which=None):
    """rates_paper's dodo, loaded in its folder as doit loads it, with *which* standing for shutil.which."""
    import importlib.util

    monkeypatch.chdir(PAPER_DIR)
    if which is not None:
        monkeypatch.setattr(shutil, "which", which)
    spec = importlib.util.spec_from_file_location("rates_paper_dodo", PAPER_DIR / "dodo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_3_the_pdf_is_a_target_where_tex_is_installed_and_installing_it_runs_the_step(monkeypatch):
    from doit.tools import config_changed

    with_tex = _paper_dodo(monkeypatch, lambda name: f"/usr/bin/{name}" if name == "pdflatex" else None).task_paper_pdf()
    assert [str(t) for t in with_tex["targets"]] == [str(Path("paper/main.pdf")), str(Path("paper/main-proofread.pdf"))]
    without = _paper_dodo(monkeypatch, lambda name: None).task_paper_pdf()
    # No target without TeX, so a second doit runs nothing; the uptodate check changes when TeX comes
    assert without["targets"] == []
    (was,), (now,) = without["uptodate"], with_tex["uptodate"]
    assert isinstance(was, config_changed) and isinstance(now, config_changed)
    assert was.config != now.config


def test_4_the_site_is_built_again_when_its_write_up_or_the_paper_changes(monkeypatch):
    task = _paper_dodo(monkeypatch).task_compile_sphinx_docs()
    deps = {Path(d).as_posix().lstrip("./") for d in task["file_dep"]}
    assert {"docs_src/charts/rmse_by_horizon.md", "paper/main.tex"} <= deps, deps


@pytest.mark.parametrize("name", ["rates_paper", "rate_forecast"])
def test_7_the_pin_step_is_up_to_date_while_pin_check_passes(monkeypatch, name):
    """It ran `chartbook lock inputs` on every doit, and printed it twice on the first `chartbook run`, which pins first."""
    import importlib.util
    import subprocess
    from types import SimpleNamespace

    folder = PAPER_DIR.parent / name
    monkeypatch.chdir(folder)
    spec = importlib.util.spec_from_file_location(f"{name}_dodo", folder / "dodo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (check,) = module.task_pin()["uptodate"]
    asked = []
    monkeypatch.setattr(shutil, "which", lambda command: "/bin/chartbook" if command == "chartbook" else None)
    for code in (0, 1):
        monkeypatch.setattr(subprocess, "run", lambda args, **kw: asked.append(args) or SimpleNamespace(returncode=code))
        assert check(SimpleNamespace(), {}) is (code == 0)
    assert asked == [["/bin/chartbook", "lock", "inputs", "--check"]] * 2


def test_7_a_snapshot_is_not_made_again_for_another_pipelines_snapshot(monkeypatch, tmp_path):
    """After a build, the next doit ran snapshot_yield_curve and snapshot_fred_charts once more ("No new
    snapshot: same bytes"): their check was of the whole store, which rate_forecast's and rates_paper's
    snapshots, made later in the same run, had changed."""
    from types import SimpleNamespace

    from chartbook.store import FolderStore
    from tests.test_built_note import _examples

    examples = _examples()
    listed = [tmp_path / "snapshots" / "backofficedev+yield_curve" / "t1" / "_chartbook" / "snapshot.json"]
    monkeypatch.setattr(FolderStore, "all_snapshot_files", lambda self: list(listed))
    check = examples.its_snapshots(examples.YIELD_CURVE_DIR)
    task = SimpleNamespace(value_savers=[])
    check(task, {})
    saved = task.value_savers[0]()
    listed.append(tmp_path / "snapshots" / "backofficedev+rates_paper" / "t2" / "_chartbook" / "snapshot.json")
    assert check(SimpleNamespace(value_savers=[]), saved)
    listed.append(tmp_path / "increments" / "backofficedev+yield_curve" / "t3" / "_chartbook" / "snapshot.json")
    assert not check(SimpleNamespace(value_savers=[]), saved)


# Windows CI: committed results checked out in CRLF ---------------------------------------------


def test_a_claim_checked_out_in_crlf_and_written_again_is_unchanged_to_git(tmp_path, monkeypatch):
    """On windows-latest, rates_paper's committed claims came out of git in CRLF (core.autocrlf), its build
    wrote the same numbers in LF, and `git status` called them changed: the test and the snapshot stopped."""
    from chartbook import claims

    folder = tmp_path / "paper"
    _write_toml(folder / "chartbook.toml", {"project": {"id": "acme/paper"}, "claims": {"c": {"body": "Up [1](#v).", "data_path": "./claims/c.toml"}}})
    _write(folder / "README.md", "# Paper\n")
    _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "config", "core.autocrlf", "true")
    claims.write("c", {"v": 1, "w": claims.val(2.5, unit="bps")}, project_dir=folder)
    written = (folder / "claims" / "c.toml").read_bytes()
    assert b"\r\n" not in written
    _commit(folder, "init")
    # Checked out as Windows checks it out
    (folder / "claims" / "c.toml").unlink()
    _git(folder, "checkout", "--", "claims/c.toml")
    assert (folder / "claims" / "c.toml").read_bytes() == written.replace(b"\n", b"\r\n")
    assert _git(folder, "status", "--porcelain") == ""

    monkeypatch.setattr("chartbook.built.building_now", lambda target: True)  # as in a build: it writes the file again
    claims.write("c", {"v": 1, "w": claims.val(2.5, unit="bps")}, project_dir=folder)
    assert (folder / "claims" / "c.toml").read_bytes() == written.replace(b"\n", b"\r\n")
    assert _git(folder, "status", "--porcelain") == ""
    # New numbers keep the file's line endings too, and an LF file stays LF
    claims.write("c", {"v": 2}, project_dir=folder)
    assert (folder / "claims" / "c.toml").read_bytes() == b"v = 2\r\n"
    (folder / "claims" / "c.toml").write_bytes(b"v = 2\n")
    claims.write("c", {"v": 3}, project_dir=folder)
    assert (folder / "claims" / "c.toml").read_bytes() == b"v = 3\n"


def test_the_examples_committed_results_are_checked_out_with_lf():
    """The example's own CSV, written by its script with LF, needs a checkout in LF too: .gitattributes says so."""
    import subprocess

    root = Path(__file__).parents[1]
    paths = [
        "examples/rates_paper/tables/rmse_by_horizon.csv", "examples/rates_paper/claims/forecast_band.toml",
        "examples/rate_forecast/tables/forecast_eval.toml", "examples/yield_curve/claims/curve_at_end.toml",
    ]
    said = subprocess.run(["git", "check-attr", "eol", "--", *paths], cwd=root, capture_output=True, text=True, check=True).stdout
    assert said.count(": eol: lf") == len(paths), said
