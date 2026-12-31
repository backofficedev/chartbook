"""
Cross-module integration tests.

These tests exercise the complete workflow from manifest reading through
documentation generation, verifying that the full pipeline works correctly.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import pytest

from chartbook.build_docs import generate_docs
from chartbook.manifest import get_pipeline_ids, get_pipeline_manifest, load_manifest
from tests.fixtures import remove_tree
from tests.snapshot_lines import INCREMENT, said_made


class TestManifestToGeneratorPipelineWorkflow:
    """End-to-end tests for pipeline documentation workflow.

    Uses fixture-generated projects to test the complete workflow.
    """

    def test_full_pipeline_workflow(self, pipeline_project, monkeypatch):
        """Test complete workflow: read manifest -> generate docs."""
        output_dir = pipeline_project / "docs_integration_test"

        # Change to project directory (required for template resolution)
        monkeypatch.chdir(pipeline_project)

        # Step 1: Read and verify manifest
        manifest = load_manifest(Path("."))
        assert manifest["project"]["type"] == "pipeline"
        assert "dataframes" in manifest
        assert "charts" in manifest

        # Verify chart-dataframe lineage (depends_on; no precomputed linked_charts in 0.7.0)
        for chart in manifest["charts"].values():
            assert all(ref.name in manifest["dataframes"] for ref in chart["_depends_on"] if ref.kind == "dataframe")

        # Verify pipeline ID list works
        pipeline_ids = get_pipeline_ids(manifest)
        assert len(pipeline_ids) == 1

        # Verify get_pipeline_manifest works
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_ids[0])
        assert "dataframes" in pipeline_manifest

        # Step 2: Generate documentation
        generate_docs(
            output_dir=output_dir,
            project_dir=Path("."),
            keep_build_dirs=False,
        )

        # Step 3: Verify output structure
        assert output_dir.exists()
        assert (output_dir / "index.html").exists()
        assert (output_dir / ".nojekyll").exists()

        # Verify HTML has content
        html_content = (output_dir / "index.html").read_text(encoding="utf-8")
        assert len(html_content) > 0


class TestManifestToGeneratorCatalogWorkflow:
    """End-to-end tests for catalog documentation workflow.

    Note: These tests verify manifest reading for catalog type works correctly.
    Full generation tests would require a complete catalog example.
    """

    def test_catalog_manifest_reading(self, catalog_project):
        """Test that catalog manifest is read and processed correctly."""
        manifest = load_manifest(catalog_project)
        assert manifest["project"]["type"] == "catalog"

        pipeline_ids = get_pipeline_ids(manifest)
        assert len(pipeline_ids) == 2
        assert "pipeline_a" in pipeline_ids
        assert "pipeline_b" in pipeline_ids

        assert manifest["pipelines"] == {}
        assert set(get_pipeline_ids(manifest)) == set(manifest["store_pipelines"])

    def test_catalog_platform_paths_resolution(self, catalog_project_platform_paths):
        """Test catalog with platform-specific path dictionaries."""
        manifest = load_manifest(catalog_project_platform_paths)
        assert manifest["project"]["type"] == "catalog"

        # Both pipelines should be accessible
        pipeline_ids = get_pipeline_ids(manifest)
        assert "pipeline_x" in pipeline_ids
        assert "pipeline_y" in pipeline_ids

        assert manifest["pipelines"] == {}


class TestWorkflowErrorHandling:
    """Tests for error handling across the workflow."""

    def test_workflow_fails_gracefully_for_missing_chartbook(
        self, invalid_project_missing_file, tmp_path
    ):
        """Test that missing chartbook.toml is caught early in workflow."""
        output_dir = tmp_path / "output"
        docs_dir = tmp_path / "_docs"
        docs_src_dir = tmp_path / "_docs_src"

        with pytest.raises((FileNotFoundError, ValueError)):
            generate_docs(
                output_dir=output_dir,
                project_dir=invalid_project_missing_file,
                _docs_dir=docs_dir,
                temp_docs_src_dir=docs_src_dir,
            )

    def test_workflow_fails_for_invalid_config_type(
        self, invalid_project_invalid_type, tmp_path
    ):
        """Test that invalid config type is caught."""
        output_dir = tmp_path / "output"
        docs_dir = tmp_path / "_docs"
        docs_src_dir = tmp_path / "_docs_src"

        with pytest.raises(ValueError):
            generate_docs(
                output_dir=output_dir,
                project_dir=invalid_project_invalid_type,
                _docs_dir=docs_dir,
                temp_docs_src_dir=docs_src_dir,
            )


class TestMultiPipelineWorkflow:
    """Self-contained multi-pipeline integration tests in tmp_path.

    Exercises `--as-is` snapshots, `chartbook run` + `chartbook snapshot`,
    cross-pipeline `chartbook.lock` pinning, `mode = "results"` LaTeX papers,
    and catalog documentation builds without relying on external examples.
    """

    @staticmethod
    def _env(tmp_path: Path, store_dir: Path | None = None) -> dict[str, str]:
        env = os.environ.copy()
        src_path = Path(__file__).parent.parent / "src"
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{src_path}{os.pathsep}{existing}" if existing else str(src_path)
        env["HOME"] = str(tmp_path / "home")
        (tmp_path / "home").mkdir(parents=True, exist_ok=True)
        if store_dir is not None:
            env["CHARTBOOK_STORE"] = str(store_dir)
        # Strip pdflatex/latexmk so paper tests never depend on TeX being installed
        def has_tex(folder: str) -> bool:
            return any((Path(folder) / n).exists() or (Path(folder) / f"{n}.exe").exists() for n in ("pdflatex", "latexmk"))
        env["PATH"] = os.pathsep.join(f for f in env.get("PATH", "").split(os.pathsep) if f and not has_tex(f))
        return env

    @staticmethod
    def _init_git(folder: Path, remote_url: str) -> None:
        from tests.test_model_versions import _git

        _git(folder, "init", "--quiet", "-b", "main")
        _git(folder, "remote", "add", "origin", remote_url)
        _git(folder, "add", "-A")
        _git(folder, "commit", "--quiet", "-m", "Initial commit")

    @staticmethod
    def _run_cli(cwd: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "chartbook.cli", *args],  # the copy under test, not one that PATH has
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
            encoding="utf-8",
            errors="replace",
        )

    def _make_curve_pipeline(self, root: Path) -> Path:
        d = root / "us-treasury-curve"
        (d / "src").mkdir(parents=True)
        (d / "claims").mkdir()
        (d / ".gitignore").write_text("/_data/\n/_output/\n/docs/\nchartbook.lock\n", encoding="utf-8")
        (d / "README.md").write_text("# US Treasury Yield Curve\n\nZero-coupon yields.\n", encoding="utf-8")
        (d / "chartbook.toml").write_text(
            """[project]
name = "US Treasury Yield Curve"
description = "Zero-coupon US Treasury yield curve."

[scripts]
build = "python src/build.py"

[dataframes.fed_yield_curve]
name = "Fed Yield Curve"
description = "Zero-coupon Treasury yield curve."
path = "./_data/fed_yield_curve.parquet"
date_col = "Date"

[charts.yield_curve_current]
name = "Current Yield Curve"
description = "Most recent curve."
depends_on = ["dataframe/fed_yield_curve"]
path = "./_output/yield_curve_current.html"

[claims.curve_at_end]
name = "The yield curve at the end of the sample"
body = "On [2025-12-31](#as_of), the 10-year yield was [4.26%](#ten_year)."
depends_on = ["dataframe/fed_yield_curve"]
data_path = "./claims/curve_at_end.toml"
""",
            encoding="utf-8",
        )
        (d / "src" / "build.py").write_text(
            """from pathlib import Path
import pandas as pd
from chartbook import assets, claims, data

p = data.path("fed_yield_curve")
p.parent.mkdir(parents=True, exist_ok=True)
df = pd.DataFrame({
    "Date": pd.date_range("2025-01-01", periods=30, freq="B"),
    "SVENY10": [4.10 + 0.005 * i for i in range(30)],
    "SVENY02": [3.40 + 0.002 * i for i in range(30)],
})
df.to_parquet(p, index=False)

c = assets.path("chart/yield_curve_current")
c.parent.mkdir(parents=True, exist_ok=True)
c.write_text("<html><body>curve</body></html>\\n", encoding="utf-8")

claims.write("curve_at_end", {
    "as_of": "2025-12-31",
    "ten_year": claims.val(4.2568, unit="pct"),
    "two_year": claims.val(3.47, unit="pct"),
})
""",
            encoding="utf-8",
        )
        # Pre-populate committed claim so first commit is complete
        (d / "claims" / "curve_at_end.toml").write_text(
            'as_of = "2025-12-31"\n\n[ten_year]\nvalue = 4.2568\nunit = "pct"\n\n[two_year]\nvalue = 3.47\nunit = "pct"\n',
            encoding="utf-8",
        )
        self._init_git(d, "https://github.com/acme/us-treasury-curve")
        return d

    def _make_forecast_pipeline(self, root: Path) -> Path:
        d = root / "treasury-rate-forecasts"
        (d / "src").mkdir(parents=True)
        (d / "tables").mkdir()
        (d / "claims").mkdir()
        (d / ".gitignore").write_text("/_models/\n/_output/\n/docs/\nchartbook.lock\n", encoding="utf-8")
        (d / "README.md").write_text("# Treasury Rate Forecasts\n\nAR(1) forecast.\n", encoding="utf-8")
        (d / "chartbook.toml").write_text(
            """[project]
name = "Treasury Rate Forecasts"
description = "AR(1) forecasting for the 10-year US Treasury yield."

[scripts]
build = "python src/build.py"

[dependencies]
"acme/us_treasury_curve" = {}

[models.rate_forecast]
name = "10-Year Rate AR(1)"
description = "Predicts tomorrow's 10-year yield."
path = "./_models/rate_forecast.json"
depends_on = ["us_treasury_curve:dataframe/fed_yield_curve"]

[tables.forecast_eval]
name = "AR(1) forecasts by horizon"
description = "Out-of-sample errors."
path = "./_output/forecast_eval.tex"
data_path = "./tables/forecast_eval.toml"
depends_on = ["us_treasury_curve:dataframe/fed_yield_curve"]
""",
            encoding="utf-8",
        )
        (d / "src" / "build.py").write_text(
            r"""import json
from chartbook import data, models, tables

df = data.load("us_treasury_curve:fed_yield_curve", format="pandas")
m = models.path("rate_forecast")
m.parent.mkdir(parents=True, exist_ok=True)
m.write_text(json.dumps({"n_rows": len(df)}) + "\n", encoding="utf-8")

tables.write("forecast_eval", {"h1": {"rmse": tables.val(5.47, unit="bps")}})
tex = tables.path("forecast_eval")
tex.parent.mkdir(parents=True, exist_ok=True)
tex.write_text("1d & \\cbcheck{5.47}{table/forecast_eval\\#h1/rmse} \\\\\n", encoding="utf-8")
""",
            encoding="utf-8",
        )
        (d / "tables" / "forecast_eval.toml").write_text(
            "[h1.rmse]\nvalue = 5.47\nunit = \"bps\"\n",
            encoding="utf-8",
        )
        self._init_git(d, "https://github.com/acme/treasury-rate-forecasts")
        return d

    def _make_paper_pipeline(self, root: Path, curve_dir: Path, forecast_dir: Path) -> Path:
        d = root / "us-rates-outlook"
        (d / "src").mkdir(parents=True)
        (d / "paper").mkdir()
        (d / "claims").mkdir()
        (d / ".gitignore").write_text("/_output/\n/docs/\n/paper/chartbook-values.tex\n/paper/fact-check.tex\nchartbook.lock\n", encoding="utf-8")
        (d / "README.md").write_text("# US Rates Outlook\n\nVerified LaTeX note.\n", encoding="utf-8")
        (d / "chartbook.toml").write_text(
            f"""[project]
name = "US Rates Outlook"
description = "Institutional US Treasury rates outlook."
tex_files = ["paper/main.tex"]

[scripts]
build = "python src/build.py"

[dependencies]
"acme/us_treasury_curve" = {{ path = "{curve_dir.as_posix()}", mode = "results" }}
"acme/treasury_rate_forecasts" = {{ path = "{forecast_dir.as_posix()}", mode = "results" }}

[claims.headline]
name = "Headline yield"
body = "The 10-year yield was [4.26%](#ten_year) and 1-day RMSE was [5.47 bps](#rmse_1d)."
depends_on = ["us_treasury_curve:claim/curve_at_end", "treasury_rate_forecasts:table/forecast_eval"]
data_path = "./claims/headline.toml"

[[policy.reviews]]
kinds = ["claim"]
scope = "definition"
min_count = 1
match = {{ reviewer_type = "human" }}
label = "A person approved how the claim is defined"
""",
            encoding="utf-8",
        )
        (d / "paper" / "main.tex").write_text(
            r"""\documentclass{article}
\input{chartbook-values.tex}
\begin{document}
The 10-year yield was \cbcheck{4.26\%}{us_treasury_curve:claim/curve_at_end\#ten_year}
and 1-day RMSE was \cbcheck{5.47}{treasury_rate_forecasts:table/forecast_eval\#h1/rmse}.
\end{document}
""",
            encoding="utf-8",
        )
        (d / "src" / "build.py").write_text(
            """from chartbook import claims, tables

ten_y = claims.get("us_treasury_curve:claim/curve_at_end#ten_year").value
rmse = tables.get("treasury_rate_forecasts:table/forecast_eval#h1/rmse").value
claims.write("headline", {"ten_year": claims.val(round(ten_y, 2), unit="pct"), "rmse_1d": claims.val(rmse, unit="bps")})
""",
            encoding="utf-8",
        )
        (d / "claims" / "headline.toml").write_text(
            '[ten_year]\nvalue = 4.26\nunit = "pct"\n\n[rmse_1d]\nvalue = 5.47\nunit = "bps"\n',
            encoding="utf-8",
        )
        self._init_git(d, "https://github.com/acme/us-rates-outlook")
        return d

    def test_as_is_pipeline_and_snapshot(self, tmp_path):
        """A standalone pipeline built directly and snapshotted with `--as-is`."""
        store = tmp_path / "store"
        env = self._env(tmp_path, store)
        d = tmp_path / "us-macro-indicators"
        (d / "src").mkdir(parents=True)
        (d / ".gitignore").write_text("/_data/\n/_output/\n/docs/\n", encoding="utf-8")
        (d / "README.md").write_text("# US Macro Indicators\n", encoding="utf-8")
        (d / "chartbook.toml").write_text(
            """[project]
name = "US Macro Indicators"
description = "Core US macroeconomic series."

[dataframes.fred]
name = "FRED"
description = "Macro series."
path = "./_data/fred.parquet"
date_col = "DATE"

[charts.gdp_chart]
name = "GDP"
description = "US GDP."
depends_on = ["dataframe/fred"]
path = "./_output/gdp.html"
""",
            encoding="utf-8",
        )
        (d / "src" / "build.py").write_text(
            """import pandas as pd
from chartbook import assets, data
p = data.path("fred")
p.parent.mkdir(parents=True, exist_ok=True)
pd.DataFrame({"DATE": pd.date_range("2024-01-01", periods=4, freq="QS"), "GDP": [28000.0, 28300.0, 28600.0, 28900.0]}).to_parquet(p, index=False)
c = assets.path("chart/gdp_chart")
c.parent.mkdir(parents=True, exist_ok=True)
c.write_text("<html><body>gdp</body></html>\\n", encoding="utf-8")
""",
            encoding="utf-8",
        )
        self._init_git(d, "https://github.com/acme/us-macro-indicators")

        assert subprocess.run([sys.executable, "src/build.py"], cwd=d, env=env, check=True).returncode == 0
        assert self._run_cli(d, env, "docs", "build", "-f").returncode == 0
        assert (d / "docs" / "index.html").is_file()
        snap = self._run_cli(d, env, "snapshot", "--as-is")
        assert snap.returncode == 0, snap.stdout + snap.stderr

    def test_cross_pipeline_pin_and_catalog(self, tmp_path):
        """End-to-end: upstream run+snapshot -> downstream pin+run+update -> results-mode paper -> catalog."""
        store = tmp_path / "store"
        env = self._env(tmp_path, store)
        curve = self._make_curve_pipeline(tmp_path)
        forecast = self._make_forecast_pipeline(tmp_path)
        paper = self._make_paper_pipeline(tmp_path, curve, forecast)

        for folder in (curve, forecast, paper):
            assert self._run_cli(folder, env, "trust", ".").returncode == 0

        # 1. Build & snapshot upstream curve
        res = self._run_cli(curve, env, "run")
        assert res.returncode == 0, res.stdout + res.stderr
        from tests.test_model_versions import _git
        if _git(curve, "status", "--porcelain"):
            _git(curve, "add", "-A")
            _git(curve, "commit", "--quiet", "-m", "Commit built claim")
        assert self._run_cli(curve, env, "snapshot").returncode == 0
        upstream = curve / "_data" / "fed_yield_curve.parquet"
        original_bytes = upstream.read_bytes()

        # 2. Run downstream forecast: pins upstream snapshot, does not rebuild upstream
        res = self._run_cli(forecast, env, "run")
        assert res.returncode == 0, res.stdout + res.stderr
        assert "acme/us_treasury_curve: build" not in res.stdout
        assert (forecast / "_models" / "rate_forecast.json").is_file()

        pinned_path = Path(self._run_cli(forecast, env, "path", "us_treasury_curve:dataframe/fed_yield_curve").stdout.strip())
        assert pinned_path.read_bytes() == original_bytes
        assert curve not in pinned_path.parents

        # Editing upstream in place does not move the downstream pin until snapshot + lock inputs --update
        pd.read_parquet(upstream).iloc[:10].to_parquet(upstream)
        assert self._run_cli(forecast, env, "lock", "inputs").returncode == 0
        assert Path(self._run_cli(forecast, env, "path", "us_treasury_curve:dataframe/fed_yield_curve").stdout.strip()) == pinned_path

        assert self._run_cli(curve, env, "lock", "outputs", "--update", "--as-is").returncode == 0
        if _git(curve, "status", "--porcelain"):
            _git(curve, "add", "-A")
            _git(curve, "commit", "--quiet", "-m", "Update output lock")
        snap = self._run_cli(curve, env, "snapshot", "--as-is")
        assert snap.returncode == 0, snap.stdout + snap.stderr
        assert said_made(snap.stdout, INCREMENT)
        assert "changed upstream" in self._run_cli(forecast, env, "lock", "inputs").stdout
        assert self._run_cli(forecast, env, "lock", "inputs", "--update").returncode == 0
        moved = Path(self._run_cli(forecast, env, "path", "us_treasury_curve:dataframe/fed_yield_curve").stdout.strip())
        assert moved != pinned_path and len(pd.read_parquet(moved)) == 10
        if _git(forecast, "status", "--porcelain"):
            _git(forecast, "add", "-A")
            _git(forecast, "commit", "--quiet", "-m", "Commit forecast table")
        assert self._run_cli(forecast, env, "snapshot", "--as-is").returncode == 0

        # 3. Results-mode paper: reads committed claims & tables from git, checks TeX & reviews
        res = self._run_cli(paper, env, "run")
        assert res.returncode == 0, res.stdout + res.stderr
        assert self._run_cli(paper, env, "export", "tex", "paper/chartbook-values.tex").returncode == 0
        assert self._run_cli(paper, env, "claims", "check-tex").returncode == 0

        # Catch a mistyped number in TeX
        tex = paper / "paper" / "main.tex"
        orig_tex = tex.read_text(encoding="utf-8")
        tex.write_text(orig_tex.replace("4.26", "4.99", 1), encoding="utf-8")
        assert self._run_cli(paper, env, "claims", "check-tex").returncode == 1
        tex.write_text(orig_tex, encoding="utf-8")

        # Add required human definition reviews and verify the audit passes
        assert self._run_cli(paper, env, "review", "add", "us_treasury_curve:claim/curve_at_end", "--scope", "definition", "--set", "reviewer=alice", "--set", "reviewer_type=human", "--set", "verdict=approved").returncode == 0
        assert self._run_cli(paper, env, "review", "add", "claim/headline", "--scope", "definition", "--set", "reviewer=alice", "--set", "reviewer_type=human", "--set", "verdict=approved").returncode == 0
        from tests.test_model_versions import _git
        _git(paper, "add", "-A")
        _git(paper, "commit", "--quiet", "-m", "Add reviews")
        assert self._run_cli(paper, env, "audit").returncode == 0
        assert self._run_cli(paper, env, "snapshot", "--as-is").returncode == 0

        # 4. Build catalog over the store and verify repo_url + pinned_inputs
        cat = tmp_path / "catalog"
        cat.mkdir()
        (cat / "catalog.toml").write_text(
            f"""[project]
type = "catalog"
name = "Test Catalog"

[stores.local]
url = "{store.as_posix()}"
""",
            encoding="utf-8",
        )
        assert self._run_cli(cat, env, "docs", "build", "-f").returncode == 0
        assert (cat / "docs" / "index.html").is_file()
        built = json.loads((cat / "docs" / "index.json").read_text(encoding="utf-8"))
        (model,) = [r for r in built["records"] if r["id"] == "acme/treasury_rate_forecasts:model/rate_forecast"]
        (input_id,) = model["inputs"]
        (dataframe,) = [r for r in built["records"] if r.get("id") == input_id]
        assert model["pinned_inputs"] == {input_id: dataframe["content_hash"]}
        pipelines = {r["id"]: r for r in built["records"] if r["kind"] == "Pipeline"}
        assert pipelines["acme/us_treasury_curve"]["repo_url"] == "https://github.com/acme/us-treasury-curve"
        assert pipelines["acme/us_rates_outlook"]["repo_url"] == "https://github.com/acme/us-rates-outlook"
