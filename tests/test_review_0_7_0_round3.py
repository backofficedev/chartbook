"""Round 3 review of 0.7.0 (tables and the unified grammar): a regression test for each code fix.

Spec: ``docs_src/design/tables-and-unified-grammar-0.7.0.md``.
"""

import json
from pathlib import Path

import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import audit, check, claims, lock, reviews, snapshot
from chartbook.cli import main
from chartbook.manifest import load_manifest
from tests.test_reviews_and_audit import (  # noqa: F401 - the fixture
    _APPROVED,
    _commit,
    _init_git,
    _upstream_with_a_claim,
    isolated_env,
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _toml(path: Path, data: dict) -> Path:
    return _write(path, tomli_w.dumps(data))


def _pipeline(folder: Path, **sections) -> Path:
    manifest = {"project": {"id": "acme/rates", "name": "Rates"}, **sections}
    _toml(folder / "chartbook.toml", manifest)
    _write(folder / "README.md", "# Rates\n")
    return folder


# 2. A cross-kind command names the kind, and the refusal gives the line to write ---------------


def test_chartbook_path_of_a_bare_name_gives_the_line_to_write(tmp_path):
    folder = _pipeline(
        tmp_path / "rates",
        dataframes={"yields": {"path": "./_data/yields.parquet", "docs": "d"}},
        charts={"curve": {"path": "./_output/curve.html", "docs": "d"}},
    )
    result = CliRunner().invoke(main, ["path", "yields", "--project-dir", str(folder)])
    assert result.exit_code == 1
    assert "must include an explicit asset kind" in result.output
    assert "Write: chartbook path dataframe/yields" in result.output
    # A chart is named as a chart, and --files is kept in the line
    chart = CliRunner().invoke(main, ["path", "curve", "--files", "--project-dir", str(folder)])
    assert "Write: chartbook path chart/curve --files" in chart.output
    # The named form, and --kind, work
    named = CliRunner().invoke(main, ["path", "dataframe/yields", "--project-dir", str(folder)])
    assert named.exit_code == 0 and named.output.strip().endswith("yields.parquet")
    by_kind = CliRunner().invoke(main, ["path", "yields", "--kind", "dataframe", "--project-dir", str(folder)])
    assert by_kind.exit_code == 0


def test_chartbook_restore_of_a_bare_name_is_refused_as_path_refuses_it(tmp_path):
    folder = _pipeline(tmp_path / "rates", dataframes={"yields": {"path": "./_data/yields.parquet", "docs": "d"}})
    result = CliRunner().invoke(main, ["restore", "yields", "--project-dir", str(folder)])
    assert result.exit_code == 1
    assert "Write: chartbook restore dataframe/yields" in result.output


# 3. An \input of a file not made yet is a note, an \input outside the project too -------------


def test_check_tex_notes_an_export_not_written_yet_and_passes(tmp_path):
    folder = _pipeline(tmp_path / "paper", claims={"n": {"body": "N is [600](#n).", "data": {"n": 600}}})
    _write(
        folder / "paper" / "main.tex",
        "\\input{chartbook-values.tex}\n\\input{../../shared/macros.tex}\nN \\cbcheck{600}{claim/n#n}.\n",
    )
    _write(tmp_path / "shared" / "macros.tex", "\\cbcheck{1}{claim/n#n}\n")
    # The export is git-ignored, as the build writes it (round 4: a project file git does not ignore is a typo, failed)
    _write(folder / ".gitignore", "chartbook-values.tex\n")
    _init_git(folder)
    result = CliRunner().invoke(main, ["claims", "check-tex", str(folder / "paper" / "main.tex"), "--project-dir", str(folder)])
    assert result.exit_code == 0, result.output
    assert "OK: 1 \\cbcheck citation verified." in result.output
    assert "chartbook export tex paper/chartbook-values.tex" in result.output
    assert "outside the project, which is never read" in result.output


# 4. The publish-embed error gives only real fixes; publish in [project] is said ---------------


def test_an_unpublished_embed_in_the_readme_suggests_no_unreal_key(tmp_path):
    folder = _pipeline(tmp_path / "rates", charts={"curve": {"path": "./_output/curve.html", "docs": "d", "publish": False}})
    _write(folder / "README.md", "# Rates\n\n![The curve](cb:chart/curve)\n")
    found = [p.message for p in check.check_crosslinks(load_manifest(folder), folder) if "unpublished" in p.message]
    assert found and "[project] publish" not in found[0] and "mark [" not in found[0]
    assert "Set publish = true on [charts.curve]" in found[0]


def test_publish_in_project_is_warned_with_where_it_goes(tmp_path):
    folder = _pipeline(tmp_path / "rates")
    raw = tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))
    raw["project"]["publish"] = False
    _toml(folder / "chartbook.toml", raw)
    with pytest.warns(UserWarning, match=r"unknown key 'publish' in \[project\] is ignored\. publish = false is set on an asset"):
        load_manifest(folder)


# 5. An included file that holds data is said to be a data file ----------------------------------


def test_an_included_data_file_is_said_to_be_one(tmp_path):
    folder = _pipeline(tmp_path / "rates", tables={"fit": {"path": "./tables/fit.toml"}})
    raw = tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))
    raw["project"]["includes"] = ["./tables/*.toml"]
    _toml(folder / "chartbook.toml", raw)
    _toml(folder / "tables" / "fit.toml", {"ols": {"beta": {"value": 0.42}}, "r2": 0.31})
    with pytest.raises(ValueError) as error:
        load_manifest(folder)
    said = str(error.value)
    assert "looks like a data file" in said and "Narrow [project] includes ('./tables/*.toml')" in said
    assert 'includes = ["./manifests/*.toml"]' in said


# 6. The audit fails on an upstream asset that does not exist; 7. reviews by a path dependency's ID


def _report_on_path(root: Path, claims_section: dict) -> Path:
    report = root / "report"
    _write(report / "README.md", "# Report\n")
    _toml(
        report / "chartbook.toml",
        {"project": {"id": "acme/report", "name": "Report"}, "dependencies": {"rates": {"path": "../rates"}}, "claims": claims_section},
    )
    return report


def test_audit_check_fails_on_an_upstream_asset_that_does_not_exist(isolated_env):
    root, store = isolated_env["root"], isolated_env["store"]
    rates = _upstream_with_a_claim(root)
    _init_git(rates)
    snapshot.make(rates, store=store)
    report = _report_on_path(
        root, {"cited": {"body": "Peak [5](#v).", "data": {"v": 5}, "depends_on": ["rates:claim/peak", "rates:dataframe/nope"]}}
    )
    _init_git(report)
    assert not lock.pin(report, store=store).problems
    found = audit.audit_assets(report, store=store, allow_untracked=True)
    (cited,) = [c for c in found.claims if c.claim_id.endswith("claim/cited")]
    assert not cited.ok and not found.ok
    (said,) = cited.unresolved_upstream
    assert said.startswith("rates:dataframe/nope (in the depends_on of acme/report:claim/cited): rates declares no dataframe 'nope'")
    shown = audit.format_audit_report(found)
    assert "✗ rates:dataframe/nope" in shown and "✓ rates:dataframe/nope" not in shown
    assert "- upstream, not reviewed: rates:claim/peak" in shown  # found, and unreviewed: no error


def test_a_path_dependency_is_reviewed_by_its_id(isolated_env):
    root, store = isolated_env["root"], isolated_env["store"]
    rates = _upstream_with_a_claim(root)
    first = _init_git(rates)
    snapshot.make(rates, store=store)
    report = _report_on_path(root, {})
    _init_git(report)
    assert not lock.pin(report, store=store).problems

    entry = reviews.add_review(report, "acme/rates:claim/peak", scope="definition", extra_fields=_APPROVED)
    assert entry.asset == "rates:claim/peak" and entry.current
    whole = reviews.add_review(report, "acme/rates", extra_fields=_APPROVED)
    assert whole.scope == reviews.PIPELINE_SCOPE and whole.target_hash.startswith(f"commit:{first}")
    # Both read back, by the name the lockfile gives the dependency
    read = reviews.load_reviews(load_manifest(report), report)
    assert {r.asset for r in read} == {"rates:claim/peak", "rates"}


# 8. The impact report says depends_on, names its command, and suggests a reference that works


def test_impact_says_depends_on_and_suggests_a_kinded_reference(tmp_path):
    folder = _pipeline(
        tmp_path / "rates",
        dataframes={"yields": {"path": "./_data/yields.parquet", "docs": "d"}},
        claims={"peak": {"body": "x [5](#v)", "data": {"v": 5}, "depends_on": ["dataframe/yields"]}},
    )
    found = audit.impact_analysis(folder, "dataframe/yields")
    assert [(a["id"], a["via"]) for a in found.impacted_assets] == [("acme/rates:claim/peak", "depends_on")]
    # Asked of the project alone, it says so: a catalog is read by the command, not by this function
    assert audit.format_impact_report(found).splitlines() == [
        "1 asset depends on acme/rates:dataframe/yields:", "  acme/rates:claim/peak", "Other pipelines were not looked at: no catalog was read.",
    ]

    typo = CliRunner().invoke(main, ["audit", "--impact", "dataframe/yeilds", "--project-dir", str(folder)])
    assert typo.exit_code != 0
    assert "chartbook audit --impact: 'dataframe/yeilds'" in typo.output
    assert "did you mean 'dataframe/yields'?" in typo.output
    bare = CliRunner().invoke(main, ["audit", "--impact", "yields", "--project-dir", str(folder)])
    assert bare.exit_code != 0 and "explicit asset kind" in bare.output


# 9. A vector inside a group is addressed by its whole path -----------------------------------


def test_a_vector_in_a_group_names_its_whole_path():
    items = claims.parse_toml_payload({"ols": {"coefs": {"values": [1, 2]}}}, where="x")
    data = claims.ClaimData(ref="claim/fit", name="fit", body="", data_format="toml", items=items)
    with pytest.raises(KeyError) as error:
        data.get_part("ols/coefs")
    assert "Key 'ols/coefs'" in str(error.value) and "'#ols/coefs/0'" in str(error.value)


# 10. `chartbook ls` lists tables and claims; 11. run --check counts tables ----------------------


def test_ls_tree_lists_tables_and_claims_and_run_check_counts_tables(tmp_path, monkeypatch):
    folder = _pipeline(
        tmp_path / "rates",
        tables={"t2": {"path": "./_output/t2.tex", "name": "Table 2"}},
        claims={"peak": {"name": "Peak", "body": "x [5](#v)", "data": {"v": 5}}},
    )
    monkeypatch.chdir(folder)
    tree = CliRunner().invoke(main, ["ls", "--catalog", str(folder / "chartbook.toml")])
    assert tree.exit_code == 0, tree.output
    assert "  table/t2     Table 2\n" in tree.output
    assert "  claim/peak   Peak\n" in tree.output
    checked = CliRunner().invoke(main, ["run", "--check", "--allow-untracked"])
    assert "OK (1 table, 1 claim; " in checked.output, checked.output


def test_help_texts_say_0_7_0():
    pin_help = CliRunner().invoke(main, ["lock", "inputs", "--help"]).output
    pin_help = " ".join(CliRunner().invoke(main, ["lock", "inputs", "--help"]).output.split())
    assert "claims" in pin_help and "tables with data" in pin_help
    audit_help = CliRunner().invoke(main, ["audit", "--help"]).output
    assert "strict policy" not in audit_help and "claim and table data files" in audit_help


# 12. get-docs of a claim with a body and no docs shows its statement and values ---------------


def test_get_docs_of_a_claim_shows_its_statement_and_values(tmp_path):
    from tests.fixtures import create_catalog_project, publish_catalog

    root = create_catalog_project(tmp_path / "catalog_claims", pipeline_ids=["pipeline_c"])
    folder = root / "pipelines" / "pipeline_c"
    with open(folder / "chartbook.toml", "a", encoding="utf-8", newline="\n") as manifest:
        manifest.write('\n[claims.peak]\nname = "Peak"\nbody = "Yields peaked at [4.98%](#peak)."\n'
                       '\n[claims.peak.data]\npeak = { value = 4.98, unit = "pct" }\n')
    catalog = publish_catalog(root)
    result = CliRunner().invoke(main, ["get-docs", "pipeline_c:claim/peak", "--catalog", str(catalog)])
    assert result.exit_code == 0, result.output
    assert "# Peak" in result.output
    assert "Yields peaked at [4.98%](#peak)." in result.output
    assert "- peak = 4.98 pct" in result.output


# 14. A \cbtable's citations are read where the paper uses it, not where the export defines it ---


def test_cbtable_citations_follow_the_papers_order(tmp_path):
    folder = _pipeline(tmp_path / "paper")
    _write(folder / "_output" / "t3.tex", "\\cbcheck{3}{claim/n#t}\n")
    _write(
        folder / "paper" / "values.tex",
        "\\expandafter\\def\\csname cb@table@\\detokenize{t3}\\endcsname#1{\\input{../_output/t3.tex}}\n",
    )
    main_tex = _write(
        folder / "paper" / "main.tex",
        "\\input{values.tex}\nFirst \\cbcheck{1}{claim/n#a}.\n\\cbtable{t3}\nLast \\cbcheck{2}{claim/n#b}.\n",
    )
    hits = claims.scan_tex_cbchecks([main_tex], root_dir=folder)
    assert [h.raw_ref for h in hits] == ["claim/n#a", "claim/n#t", "claim/n#b"]


# 15. Reviews left in claims/reviews/ are said ------------------------------------------------


def test_reviews_left_in_claims_reviews_are_warned_of(tmp_path):
    folder = _pipeline(tmp_path / "rates", claims={"peak": {"body": "x [5](#v)", "data": {"v": 5}}})
    _write(folder / "claims" / "reviews" / "peak.toml", '[[review]]\nasset = "claim/peak"\n')
    said = reviews.unread_old_reviews(load_manifest(folder), folder)
    assert said.startswith("claims/reviews/peak.toml: a review file in claims/reviews/, which this pipeline does not read")
    assert said.endswith("Make the folder reviews/ if there is none, and move it there.")
    with pytest.warns(UserWarning, match="does not read"):
        check.check_reviews_and_verifiers(load_manifest(folder), folder)
    # Read from there on purpose: nothing to say
    raw = tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))
    raw["project"]["reviews"] = ["./claims/reviews/*.toml"]
    _toml(folder / "chartbook.toml", raw)
    assert reviews.unread_old_reviews(load_manifest(folder), folder) is None


# 16. Every old lineage key is said at once, with the line to write ------------------------------


def test_old_lineage_keys_are_said_together_with_the_line_to_write(tmp_path):
    folder = _pipeline(
        tmp_path / "rates",
        dataframes={
            "a": {"path": "./_data/a.parquet", "docs": "d"},
            "b": {"path": "./_data/b.parquet", "docs": "d"},
            "merged": {"path": "./_data/m.parquet", "docs": "d", "inputs": ["a", "b"]},
        },
        models={"m": {"path": "./_models/m.bin", "trained_on": ["merged"], "depends_on": ["dataframe/a"]}},
    )
    with pytest.raises(ValueError) as error:
        load_manifest(folder)
    said = str(error.value)
    assert said.startswith("2 keys from before ChartBook 0.7.0:")
    assert 'write: depends_on = ["dataframe/a", "dataframe/b"]' in said
    assert 'write: depends_on = ["dataframe/a", "dataframe/merged"]' in said


# Coordinator's items: a results dependency's pin warning; a write-up git does not track ---------


def test_an_unpinned_results_dependency_is_said_to_pin_from_its_commit(isolated_env):
    root = isolated_env["root"]
    rates = _upstream_with_a_claim(root)
    _init_git(rates)
    report = root / "report"
    _write(report / "README.md", "# Report\n")
    _toml(report / "chartbook.toml", {"project": {"id": "acme/report"}, "dependencies": {"rates": {"path": "../rates", "mode": "results"}}})
    with pytest.warns(UserWarning) as caught:
        check.check_dependencies(load_manifest(report), report)
    said = [str(w.message) for w in caught if "not pinned yet" in str(w.message)]
    assert said and 'pins its claims and tables with data from its last commit (mode = "results")' in said[0]


def test_a_claims_and_a_tables_write_up_git_does_not_track_is_a_problem(tmp_path):
    from tests.test_reviews_and_audit import _git

    folder = _pipeline(
        tmp_path / "rates",
        claims={"peak": {"body": "x [5](#v)", "data": {"v": 5}, "docs_path": "./docs_src/peak.md"}},
        tables={"t2": {"path": "./tables/t2.csv", "key_col": "k", "docs_path": "./docs_src/t2.md"}},
    )
    _write(folder / "tables" / "t2.csv", "k,v\na,1\n")
    _write(folder / ".gitignore", "docs_src/t2.md\n")
    _init_git(folder)
    _write(folder / "docs_src" / "peak.md", "Peak.\n")
    _write(folder / "docs_src" / "t2.md", "T2.\n")
    found = {(p.table, p.field): p.message for p in check.check_claims(load_manifest(folder), folder)}
    assert "is not tracked by git" in found[("claims.peak", "docs_path")]
    assert "gitignored" in found[("tables.t2", "docs_path")]
    assert not [p for p in check.check_claims(load_manifest(folder), folder, allow_untracked=True) if p.field == "docs_path"]
    _git(folder, "add", "docs_src/peak.md")
    _commit(folder, "Write-up")
    assert ("claims.peak", "docs_path") not in {(p.table, p.field) for p in check.check_claims(load_manifest(folder), folder)}
