"""Tests for ChartBook Slice 2: first-class Claims ([claims.*]).

Covers:
- Minimal prose claims, numeric slugs, body_path, and multi-file [project] claims globs
- TOML scalars, dates, typed estimates, positional & labeled vectors, inline tip warnings
- Keyed CSV tables (Fama-French Table 6 fixture), units, bounds, to_dataframe(), guardrail warnings
- Strict #part data-only addressing (collision with metadata keys, malformed part rejection)
- chartbook.claims Python API (write/load/get/path/meta, unit conversion, atomic write)
- DAG cycle detection and built.py / what_a_build_writes() build-writable classification
- Git-tracked invariant and --allow-untracked escape hatch
- Inline prose #key and cb:claim/...#key value/unit/rounding verification
- LaTeX \\cbcheck{val}{ref} balanced-brace scanner, comments/verbatim/preamble, and --appendix
- CLI commands: ls claims, claims show, claims get, claims write, claims check-tex
- Index JSON Schema validation (Claim.json), hashing.stage_claim_bundle(), React & Sphinx writers
"""

from __future__ import annotations

import json
import subprocess
import warnings
from pathlib import Path

import jsonschema
import pytest
from click.testing import CliRunner

from chartbook import assets, claims, hashing, index, manifest, resolve, run, tables
from chartbook.manifest import load_manifest
from chartbook.check import check_claims, run_checks
from chartbook.cli import main
from chartbook.resolve import UnsupportedReferenceError
from chartbook.writers.react import ReactWriter
from chartbook.writers.sphinx import SphinxWriter
from tests.fixtures import answer


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )


def _init_git_repo(root: Path) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test User")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


# ---------------------------------------------------------------------------
# 1. Manifest loading, prose claims, numeric slugs, multi-file globs & DAG
# ---------------------------------------------------------------------------


class TestClaimsManifest:
    def test_minimal_prose_claim_and_numeric_slug(self, tmp_path):
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/research"
name = "Research"

[claims.headline]
body = "Treasury yields fell across all maturities in 2024."

[claims.0042]
name = "Claim 0042"
body = "Numeric slugs are valid claim identifiers."
""",
        )
        m = manifest.load_manifest(tmp_path)
        assert set(m["claims"]) == {"headline", "0042"}
        assert m["claims"]["headline"]["body"].startswith("Treasury yields")
        assert m["claims"]["0042"]["name"] == "Claim 0042"

    def test_body_path_and_mutual_exclusion(self, tmp_path):
        _write(tmp_path / "claims" / "headline.md", "Inflation cooled to 2.5%.\n")
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/research"

[claims.headline]
body_path = "./claims/headline.md"
""",
        )
        m = manifest.load_manifest(tmp_path)
        assert m["claims"]["headline"]["body_path"] == "./claims/headline.md"

        # Mutually exclusive body + body_path -> error
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/research"

[claims.headline]
body = "Inline"
body_path = "./claims/headline.md"
""",
        )
        with pytest.raises(ValueError, match="body.*body_path|both"):
            manifest.load_manifest(tmp_path)

    def test_multifile_claims_glob_and_cache_invalidation(self, tmp_path):
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/research"
includes = ["./claims/*.toml"]

[claims.local_one]
body = "Declared in chartbook.toml."
""",
        )
        _write(
            tmp_path / "claims" / "part_a.toml",
            """
[claims.from_a]
name = "From A"
body = "First external claim."
data = { alpha = 1.25 }
""",
        )
        _write(
            tmp_path / "claims" / "part_b.toml",
            """
[claims.from_b]
name = "From B"
body = "Second external claim."
""",
        )
        m = manifest.load_manifest(tmp_path)
        assert set(m["claims"]) == {"local_one", "from_a", "from_b"}
        assert claims.get("claim/from_a#alpha", project_dir=tmp_path).value == 1.25

        # Edit included file -> resolve cache must pick up new value immediately
        _write(
            tmp_path / "claims" / "part_a.toml",
            """
[claims.from_a]
name = "From A"
body = "First external claim."
data = { alpha = 2.5 }
""",
        )
        assert claims.get("claim/from_a#alpha", project_dir=tmp_path).value == 2.5

    def test_multifile_duplicate_id_and_disallowed_sections(self, tmp_path):
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/research"
includes = ["./claims/*.toml"]

[claims.dup]
body = "First copy."
""",
        )
        _write(
            tmp_path / "claims" / "dup.toml",
            """
[claims.dup]
body = "Duplicate copy."
""",
        )
        with pytest.raises(ValueError, match="dup"):
            manifest.load_manifest(tmp_path)

        # Disallowed [project] section inside included claims file
        (tmp_path / "claims" / "dup.toml").unlink()
        _write(
            tmp_path / "claims" / "bad.toml",
            """
[project]
name = "Sneaky"

[claims.ok]
body = "Okay."
""",
        )
        with pytest.raises(ValueError, match="only.*claims|claims"):
            manifest.load_manifest(tmp_path)

    def test_inline_values_tip_warning_over_15_keys(self, tmp_path):
        keys = "\n".join(f"k{i} = {i}" for i in range(16))
        _write(
            tmp_path / "chartbook.toml",
            f"""
[project]
id = "acme/research"

[claims.big_inline]
body = "Many inline keys."
[claims.big_inline.data]
{keys}
""",
        )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            m = manifest.load_manifest(tmp_path)
        assert "big_inline" in m["claims"]
        assert any("data_path" in str(w.message) for w in caught)

    def test_claim_depends_on_cycle_rejected(self, tmp_path):
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/research"

[claims.a]
body = "Claim A"
depends_on = ["claim/b"]

[claims.b]
body = "Claim B"
depends_on = ["claim/a"]
""",
        )
        with pytest.raises(ValueError, match="[Cc]ycl"):
            manifest.load_manifest(tmp_path)


# ---------------------------------------------------------------------------
# 2. TOML & CSV payloads, strict #part addressing, Python API round-trips
# ---------------------------------------------------------------------------


class TestClaimsDataAndPythonAPI:
    def test_toml_write_load_get_and_unit_conversion(self, tmp_path):
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/finm"

[claims.slope]
name = "Yield Curve Slope"
body = "The estimated intercept is [-0.34%](#intercept) ([-34 bps](#intercept))."
data_path = "./claims/_data/slope.toml"
""",
        )
        written_path = claims.write(
            "claim/slope",
            {
                "intercept": claims.val(-0.0034, unit="ratio", se=0.0012, ci=(-0.0058, -0.0010), p_value=0.004, n=600, bounds="correlation"),
                "betas": claims.vec({"mkt": 1.05, "smb": -0.12}, unit="1"),
                "quantiles": claims.vec([10.0, 20.0, 30.0], unit="bp"),
                "sample_start": "1963-07-01",
                "converged": True,
            },
            project_dir=tmp_path,
        )
        assert written_path == (tmp_path / "claims" / "_data" / "slope.toml").resolve()
        assert written_path.is_file()
        assert claims.path("claim/slope", project_dir=tmp_path) == written_path

        loaded = claims.load("claim/slope", project_dir=tmp_path)
        assert isinstance(loaded, claims.ClaimData)
        v = loaded["intercept"]
        assert isinstance(v, claims.ClaimValue)
        assert v.value == pytest.approx(-0.0034)
        assert v.unit == "decimal"
        assert v.se == pytest.approx(0.0012)
        assert v.ci == (-0.0058, -0.0010)
        assert v.p_value == pytest.approx(0.004)
        assert v.n == 600
        assert v.as_unit("percent") == pytest.approx(-0.34)
        assert v.as_unit("bp") == pytest.approx(-34.0)

        # Sub-part addressing
        assert claims.get("claim/slope#intercept", as_unit="percent", project_dir=tmp_path) == pytest.approx(-0.34)
        assert claims.get("claim/slope#intercept/se", as_unit="bp", project_dir=tmp_path) == pytest.approx(12.0)
        assert claims.get("claim/slope#betas/mkt", project_dir=tmp_path).value == pytest.approx(1.05)
        assert claims.get("claim/slope#quantiles/1", as_unit="percent", project_dir=tmp_path) == pytest.approx(0.20)
        assert claims.get("claim/slope#converged", project_dir=tmp_path).value is True

        # Metadata helper
        meta = claims.meta("claim/slope", project_dir=tmp_path)
        assert meta["name"] == "Yield Curve Slope"

    def test_strict_part_data_only_collision_and_validation(self, tmp_path):
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/research"

[claims.collision]
name = "Metadata Name"
description = "Metadata Description"
body = "Metadata Body"
[claims.collision.data]
name = "data_name_value"
body = 42
description = "data_description_value"
""",
        )
        # Strict data-only addressing: #name, #body, #description return DATA, never metadata!
        assert claims.get("claim/collision#name", project_dir=tmp_path).value == "data_name_value"
        assert claims.get("claim/collision#body", project_dir=tmp_path).value == 42
        assert claims.get("claim/collision#description", project_dir=tmp_path).value == "data_description_value"

        # Malformed #part syntax rejected
        for bad in ("/name", "name/", "a//b", "a/../b", ".", "", "bad space"):
            with pytest.raises(ValueError):
                claims.validate_part(bad)

        # assets.path refuses #part and prose/inline claims
        with pytest.raises(UnsupportedReferenceError):
            assets.path("claim/collision#name", project_dir=tmp_path)
        with pytest.raises(TypeError, match="claims.load"):
            assets.path("claim/collision", project_dir=tmp_path)
        with pytest.raises(ValueError, match="data_path"):
            claims.write("claim/collision", {"x": 1}, project_dir=tmp_path)

    def test_keyed_csv_table_fama_french_fixture(self, tmp_path):
        # A keyed CSV is a [tables.*] asset in 0.7.0; a claim cites its cells
        _write(
            tmp_path / "tables" / "ff_table6.csv",
            "portfolio,alpha,t_stat,r2\n"
            "small_low,-0.34,-2.85,0.91\n"
            "big_high,0.12,1.10,0.88\n",
        )
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/paperlib"

[tables.ff_table6]
name = "Fama-French Table 6"
path = "./tables/ff_table6.csv"
key_col = "portfolio"
units = { alpha = "percent/month", r2 = "ratio" }
bounds = { r2 = "probability" }
""",
        )
        loaded = tables.load("table/ff_table6", project_dir=tmp_path)
        assert isinstance(loaded.table, tables.TableFrame)
        cell = loaded["small_low/alpha"]
        assert isinstance(cell, claims.ClaimValue)
        assert cell.value == pytest.approx(-0.34)
        assert cell.unit == "pct/mo"
        assert cell.as_unit("bp/month") == pytest.approx(-34.0)

        assert tables.get("table/ff_table6#small_low/alpha", as_unit="bp/month", project_dir=tmp_path) == pytest.approx(-34.0)
        assert tables.get("table/ff_table6#big_high/t_stat", project_dir=tmp_path).value == pytest.approx(1.10)

        df = loaded.to_dataframe()
        assert df.height == 2
        assert list(df.columns) == ["portfolio", "alpha", "t_stat", "r2"]

        assert tables.path("table/ff_table6", project_dir=tmp_path) == (tmp_path / "tables" / "ff_table6.csv").resolve()

    def test_a_claim_refuses_table_path(self, tmp_path):
        _write(tmp_path / "claims" / "t.csv", "k,v\nr,1\n")
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/paperlib"

[claims.old]
body = "Old."
table_path = "./claims/t.csv"
key_col = "k"
""",
        )
        with pytest.raises(ValueError, match=r"\[tables\.old\]"):
            load_manifest(tmp_path)

    def test_csv_guardrail_warning_over_5000_cells(self, tmp_path):
        rows = ["k,v"] + [f"r{i},{i}" for i in range(2600)]
        _write(tmp_path / "tables" / "big.csv", "\n".join(rows) + "\n")
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/paperlib"

[tables.big_table]
path = "./tables/big.csv"
key_col = "k"
""",
        )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            tbl = tables.load("table/big_table", project_dir=tmp_path)
        assert len(tbl) == 2600
        assert any("5,000" in str(w.message) or "dataframe" in str(w.message).lower() for w in caught)

    def test_what_a_build_writes_includes_claim_outputs(self, tmp_path):
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/finm"

[claims.c1]
body = "Built claim."
data_path = "./claims/_data/c1.toml"

[tables.c2]
path = "./claims/_data/c2.csv"
key_col = "k"
""",
        )
        writable = run.what_a_build_writes(tmp_path)
        declared_paths = {p for _asset, p, _files in writable}
        assert "./claims/_data/c1.toml" in declared_paths
        assert "./claims/_data/c2.csv" in declared_paths


# ---------------------------------------------------------------------------
# 3. Git-tracked invariant, prose #key verification, bounds, and LaTeX checks
# ---------------------------------------------------------------------------


class TestClaimsChecksAndLatex:
    def test_git_tracked_invariant_and_allow_untracked(self, tmp_path):
        _init_git_repo(tmp_path)
        _write(tmp_path / ".gitignore", "claims/_data/\n")
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/finm"

[claims.slope]
body = "Intercept is [-0.34%](#intercept)."
data_path = "./claims/_data/slope.toml"
""",
        )
        claims.write("claim/slope", {"intercept": claims.val(-0.0034, unit="ratio")}, project_dir=tmp_path)
        _git(tmp_path, "add", ".gitignore", "chartbook.toml")
        _git(tmp_path, "commit", "-q", "-m", "initial")

        # Ignored / untracked claim data fails check_claims
        m = manifest.load_manifest(tmp_path)
        issues = check_claims(m, tmp_path, allow_untracked=False)
        assert any("git" in i.message.lower() or "tracked" in i.message.lower() for i in issues), issues

        # --allow-untracked suppresses the git-tracked error
        issues_allowed = check_claims(m, tmp_path, allow_untracked=True)
        assert issues_allowed == [], issues_allowed

        # Once git-tracked (remove gitignore + git add), passes strictly
        _write(tmp_path / ".gitignore", "")
        _git(tmp_path, "add", ".gitignore", "claims/_data/slope.toml")
        issues_tracked = check_claims(m, tmp_path, allow_untracked=False)
        assert issues_tracked == [], issues_tracked

    def test_inline_prose_number_unit_drift_and_bounds(self, tmp_path):
        _write(
            tmp_path / "claims" / "_data" / "slope.toml",
            """
[intercept]
value = -0.0034
unit = "ratio"

[r2]
value = 1.25
unit = "ratio"
bounds = "probability"
""",
        )
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/finm"

[claims.slope]
body = "Good: [-0.34%](#intercept), [-34 bps](#intercept), [the intercept](#intercept). Bad drift: [-0.50%](#intercept). Mixed: [-0.34% per year](#intercept)."
data_path = "./claims/_data/slope.toml"
""",
        )
        m = manifest.load_manifest(tmp_path)
        issues = check_claims(m, tmp_path, allow_untracked=True)
        msgs = [i.message for i in issues]
        assert any("probability" in i.message and "1.25" in i.message for i in issues), issues
        assert any("-0.50%" in msg for msg in msgs), msgs
        assert any("-0.34% per year" in msg for msg in msgs), msgs
        # Passing links must NOT appear in errors
        assert not any("-0.34%)" in msg for msg in msgs)
        assert not any("-34 bps" in msg for msg in msgs)
        assert not any("the intercept" in msg for msg in msgs)

    def test_cross_asset_prose_claim_part_verified(self, tmp_path):
        _write(
            tmp_path / "docs_src" / "note.md",
            "See [the wrong number 9.99%](cb:claim/slope#intercept).\n",
        )
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/finm"

[claims.slope]
body = "Intercept is [-0.34%](#intercept)."
[claims.slope.data.intercept]
value = -0.0034
unit = "ratio"

[notes.summary]
path = "./docs_src/note.md"
""",
        )
        m = manifest.load_manifest(tmp_path)
        issues = check_claims(m, tmp_path, allow_untracked=True)
        assert any("9.99%" in i.message for i in issues), issues

    def test_latex_cbcheck_scanner_and_appendix(self, tmp_path):
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/paperlib"
tex_files = ["./paper/main.tex"]

[claims.ff_table6]
name = "FF Table 6"
body = "Small-low alpha is [-0.34%](#alpha)."
[claims.ff_table6.data.alpha]
value = -0.0034
unit = "ratio"
[claims.ff_table6.data.n]
value = 600
""",
        )
        _write(
            tmp_path / "paper" / "sec1.tex",
            r"""
\section{Results}
The monthly alpha is \cbcheck{\mathbf{-0.34\%}}{claim/ff_table6#alpha} across
\cbcheck{600}{claim/ff_table6#n} observations.
% Commented out drift must be ignored: \cbcheck{99.9\%}{claim/ff_table6#alpha}
\begin{verbatim}
\cbcheck{99.9\%}{claim/nonexistent#x}
\end{verbatim}
Inline verb ignored: \verb|\cbcheck{88\%}{claim/missing#x}|.
""",
        )
        _write(
            tmp_path / "paper" / "main.tex",
            r"""
\documentclass{article}
\newcommand{\cbcheck}[2]{#1}
\begin{document}
\input{sec1}
Also in bps: \cbcheck{$-34~\text{bps}$}{claim/ff_table6#alpha}.
\end{document}
""",
        )
        # All valid -> passes both check_tex_files and check_claims
        m = manifest.load_manifest(tmp_path)
        tex_results = claims.check_tex_files([tmp_path / "paper" / "main.tex"], tmp_path)
        assert len(tex_results) == 3
        assert all(r.ok for r in tex_results), tex_results
        assert check_claims(m, tmp_path, allow_untracked=True) == []

        # Appendix in document order lists sec1 entries before main.tex trailing entry
        app = claims.render_tex_appendix(tex_results, base_dir=tmp_path)
        assert "claim/ff_table6#alpha" in app
        assert "claim/ff_table6#n" in app
        assert app.index("600") < app.index("-34")

        # Introduce drift -> fails!
        _write(
            tmp_path / "paper" / "bad.tex",
            r"Stale number: \cbcheck{-0.99\%}{claim/ff_table6#alpha}.",
        )
        bad_results = claims.check_tex_files([tmp_path / "paper" / "bad.tex"], tmp_path)
        assert len(bad_results) == 1
        assert not bad_results[0].ok
        assert "-0.99" in bad_results[0].message


# ---------------------------------------------------------------------------
# 4. CLI commands
# ---------------------------------------------------------------------------


class TestClaimsCLI:
    def test_cli_claims_workflow(self, tmp_path, monkeypatch):
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/finm"
name = "FINM"

[claims.slope]
name = "Slope Claim"
body = "Intercept is [-0.34%](#intercept)."
data_path = "./claims/_data/slope.toml"
""",
        )
        _write(
            tmp_path / "paper.tex",
            r"Value: \cbcheck{-34 bps}{claim/slope#intercept}.",
        )
        monkeypatch.chdir(tmp_path)
        runner = CliRunner()

        # write via --set (JSON typed value + plain int)
        res = runner.invoke(
            main,
            ["claims", "write", "claim/slope", "--set", 'intercept={"value": -0.0034, "unit": "ratio"}', "--set", "n=100"],
        )
        assert res.exit_code == 0, res.output
        assert (tmp_path / "claims" / "_data" / "slope.toml").is_file()

        # ls claims (text + json)
        res_ls = runner.invoke(main, ["ls", "claims"])
        assert res_ls.exit_code == 0, res_ls.output
        assert "claim/slope" in res_ls.output

        res_ls_json = runner.invoke(main, ["ls", "claims", "--json"])
        assert res_ls_json.exit_code == 0, res_ls_json.output
        payload = answer(res_ls_json)["claims"]
        assert len(payload) == 1 and payload[0]["id"].endswith(":claim/slope")

        # claims show
        res_show = runner.invoke(main, ["claims", "show", "claim/slope", "--json"])
        assert res_show.exit_code == 0, res_show.output
        shown = answer(res_show)
        assert shown["name"] == "Slope Claim"
        assert shown["values"]["intercept"]["value"] == pytest.approx(-0.0034)

        # claims get with unit conversion
        res_get = runner.invoke(main, ["claims", "get", "claim/slope#intercept", "--as", "bp"])
        assert res_get.exit_code == 0, res_get.output
        assert float(res_get.output.strip()) == pytest.approx(-34.0)

        # claims check-tex + --appendix
        app_file = tmp_path / "appendix.tex"
        res_tex = runner.invoke(main, ["claims", "check-tex", "paper.tex", "--appendix", str(app_file)])
        assert res_tex.exit_code == 0, res_tex.output
        appendix_tex = app_file.read_text(encoding="utf-8")
        # A .tex appendix is LaTeX a paper can \input: specials escaped, no Markdown table
        assert r"\texttt{claim/slope\#intercept}" in appendix_tex
        assert r"\begin{description}" in appendix_tex and "|---|" not in appendix_tex

        # Any other file name gets the Markdown table
        app_md = tmp_path / "appendix.md"
        res_md = runner.invoke(main, ["claims", "check-tex", "paper.tex", "--appendix", str(app_md)])
        assert res_md.exit_code == 0, res_md.output
        assert "| 1 | OK |" in app_md.read_text(encoding="utf-8")
        assert "claim/slope#intercept" in app_md.read_text(encoding="utf-8")

        # chartbook path claim/slope
        res_path = runner.invoke(main, ["path", "claim/slope"])
        assert res_path.exit_code == 0, res_path.output
        assert res_path.output.strip().endswith("slope.toml")

        # write via --from-json
        payload_file = tmp_path / "in.json"
        payload_file.write_text(json.dumps({"intercept": {"value": -0.005, "unit": "ratio"}}), encoding="utf-8")
        res_json_write = runner.invoke(main, ["claims", "write", "claim/slope", "--from-json", str(payload_file)])
        assert res_json_write.exit_code == 0, res_json_write.output
        assert claims.get("claim/slope#intercept", as_unit="percent", project_dir=tmp_path) == pytest.approx(-0.5)

        # A script that had nothing to write left `null`: said to be unchanged, and ended 0
        payload_file.write_text("null", encoding="utf-8")
        nothing = runner.invoke(main, ["claims", "write", "claim/slope", "--from-json", str(payload_file)])
        assert nothing.exit_code == 1 and "in.json holds null, and no values" in nothing.output


# ---------------------------------------------------------------------------
# 5. Index schema, hashing bundle parity, React & Sphinx writers
# ---------------------------------------------------------------------------


class TestClaimsIndexHashingAndWriters:
    def test_index_schema_and_hashing_bundle_parity(self, tmp_path):
        # 0.7.0: a keyed CSV is a [tables.*] asset; a claim's structured data is TOML
        _write(
            tmp_path / "claims" / "_data" / "ff.toml",
            '[small_low.alpha]\nvalue = -0.34\nunit = "percent/month"\n',
        )
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/paperlib"
name = "PaperLib"

[claims.prose_only]
name = "Prose"
body = "A qualitative methodological assumption."

[claims.ff_table]
name = "FF Table"
body = "Alpha is [-0.34%](#small_low/alpha)."
data_path = "./claims/_data/ff.toml"
depends_on = ["claim/prose_only"]
[[claims.ff_table.verified_by]]
tool = "pytest"
target = "tests/test_ff.py::test_alpha"
""",
        )
        m = manifest.load_manifest(tmp_path)
        idx = index.build_index(m)
        claim_recs = [r for r in idx["records"] if r["kind"] == "Claim"]
        assert len(claim_recs) == 2

        # Validate every Claim record against Claim.json schema
        schema_path = Path(index.__file__).parent / "schemas" / "chartbook" / "v1" / "Claim.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        for rec in claim_recs:
            jsonschema.validate(instance=rec, schema=schema)
            assert rec["spec_hash"].startswith("sha256:")
            assert rec["content_hash"].startswith("sha256:")

        # Stage bundle and verify hash_directory matches hash_claim() content_hash
        ff_entry = m["claims"]["ff_table"]
        spec_h, content_h = hashing.hash_claim(ff_entry, tmp_path)
        staged = tmp_path / "staged_bundle"
        staged_spec, staged_content = hashing.stage_claim_bundle(ff_entry, tmp_path, staged)
        assert staged_spec == spec_h
        assert staged_content == content_h
        assert hashing.hash_directory(staged) == content_h

    def test_react_and_sphinx_writers_render_claims(self, tmp_path, monkeypatch):
        from tests.test_writer_react import stand_in_shell

        stand_in_shell(tmp_path, monkeypatch)  # the React shell, as CI builds none for these
        # 0.7.0: a keyed CSV is a [tables.*] asset; a claim's structured data is TOML
        _write(
            tmp_path / "claims" / "_data" / "ff.toml",
            '[alpha]\nvalue = -0.34\nunit = "percent/month"\n',
        )
        _write(
            tmp_path / "chartbook.toml",
            """
[project]
id = "acme/paperlib"
name = "PaperLib"

[claims.headline]
name = "Headline Claim"
body = "See [FF alpha -0.34%](cb:claim/ff_table#alpha)."
tags = ["empirical"]

[claims.ff_table]
name = "FF Table"
body = "Alpha is [-0.34%](#alpha)."
data_path = "./claims/_data/ff.toml"
""",
        )
        m = manifest.load_manifest(tmp_path)
        idx = index.build_index(m)

        # ReactWriter writes site.js with both Claim records, tooltips, and dict units preserved
        out_react = tmp_path / "site_react"
        ReactWriter(idx, theme="pipeline").write(out_react)
        site_js = (out_react / "site.js").read_text(encoding="utf-8")
        assert site_js.startswith("window.__CHARTBOOK__=")
        site_data = json.loads(site_js[len("window.__CHARTBOOK__=") :].rstrip(";\n"))
        claims_out = {r["id"]: r for r in site_data["records"] if r["kind"] == "Claim"}
        assert len(claims_out) == 2

        ff_view = claims_out["acme/paperlib:claim/ff_table"]
        # A keyed CSV's rows ([tables.*]) are not a claim's any more: no table on the claim view
        assert "table" not in ff_view or not ff_view["table"]
        assert "acme/paperlib:claim/headline" in (ff_view.get("cited_by") or [])

        head_view = claims_out["acme/paperlib:claim/headline"]
        cb_map = head_view.get("body_cb_links") or {}
        assert "cb:claim/ff_table#alpha" in cb_map
        cb_entry = cb_map["cb:claim/ff_table#alpha"]
        assert cb_entry["to"] == "/p/$pipe/claim/$name"
        assert cb_entry["part"] == "alpha"
        assert "-0.34" in cb_entry.get("tooltip", "")
        assert "pct/mo" in cb_entry.get("tooltip", "")

        # SphinxWriter renders claim_page() cleanly
        sw = SphinxWriter(idx, theme="pipeline")
        md = sw.claim_page("acme/paperlib:claim/ff_table")
        assert "FF Table" in md
        assert "-0.34" in md
        assert "Cited By" in md or "Cited by" in md


def test_as_unit_gives_a_float_that_prints_as_a_number():
    # units.convert is exact (a Fraction); `chartbook claims get --as bps` printed 249071/500
    converted = claims.ClaimValue(value=4.98142, unit="pct").as_unit("bps")
    assert isinstance(converted, float)
    assert str(converted) == "498.142"
