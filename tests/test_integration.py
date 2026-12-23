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
import time
from pathlib import Path

import pandas as pd
import pytest

from chartbook.build_docs import generate_docs
from chartbook.manifest import get_pipeline_ids, get_pipeline_manifest, load_manifest
from tests.fixtures import remove_tree
from tests.snapshot_lines import INCREMENT, said_made

# Path to mock data fixtures for example projects
MOCK_DATA_DIR = Path(__file__).parent / "fixtures" / "mock_fred_data"


@pytest.fixture(autouse=True)
def _examples_lockfiles_kept():
    """Put back each example's lockfile as it was before the test.

    A test of an example removes its lockfile to start unpinned, and again
    after, since it pins a scratch store. One its developer had, pinning the
    store they use, is theirs: it was removed by a full run of the tests.
    """
    examples = Path(__file__).resolve().parent.parent / "examples"
    before = {path: path.read_bytes() for path in examples.glob("*/chartbook.lock")}
    yield
    for path in examples.glob("*/chartbook.lock"):
        if path not in before:
            path.unlink()
    for path, content in before.items():
        path.write_bytes(content)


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


class TestExampleProjects:
    """Integration tests that run the actual example projects.

    These tests execute the full doit pipeline for each example to verify
    the complete workflow works end-to-end.

    Note: These tests use pre-generated mock data files to avoid network
    dependencies on external APIs (FRED, OFR, Federal Reserve). The mock
    data is copied to the example _data directories before running doit.
    """

    @pytest.fixture(autouse=True)
    def _isolated_example_repository(self, tmp_path, monkeypatch):
        """Exercise edited examples without committing or cleaning the developer's checkout."""
        source = Path(__file__).resolve().parents[1]
        work = tmp_path / "example_repository"
        work.mkdir()
        # What git tracks, and what it does not ignore: a new example file is under test before it is staged
        names = subprocess.check_output(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", "examples"], cwd=source, text=True
        ).splitlines()
        for name in names:
            original = source / name
            if not original.is_file():
                continue
            target = work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, target)
        # New example files (including a renamed catalog.toml) are part of
        # the working source under test, even before they are staged.
        for original in (source / "examples").rglob("catalog.toml"):
            target = work / original.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, target)
        shutil.copy2(source / ".gitignore", work / ".gitignore")
        from tests.test_model_versions import _git
        _git(work, "init", "--quiet", "-b", "main")
        _git(work, "remote", "add", "origin", "https://github.com/backofficedev/chartbook")
        _git(work, "add", "-A")
        _git(work, "commit", "--quiet", "-m", "Examples under test")
        monkeypatch.chdir(work)

    @staticmethod
    def _clean_example_dirs(example_path: Path):
        """Remove _data, _output, docs, and build directories from an example."""
        for dir_name in ["_data", "_output", "docs", "_docs", "_docs_src"]:
            dir_path = example_path / dir_name
            if dir_path.exists():
                remove_tree(dir_path)
        # Also remove doit database for clean state
        doit_db = example_path / ".doit-db.sqlite"
        if doit_db.exists():
            doit_db.unlink()
        # ...and a lockfile, which pins whatever data an earlier build had
        lockfile = example_path / "chartbook.lock"
        if lockfile.exists():
            lockfile.unlink()

    @staticmethod
    def _touch_newer_than(target: Path, source: Path):
        """Set target's mtime to be 1 second newer than source.

        This ensures doit considers the target up-to-date and won't re-run
        the task that produces it.
        """
        src_mtime = source.stat().st_mtime
        new_mtime = src_mtime + 1
        os.utime(target, (new_mtime, new_mtime))

    @staticmethod
    def _get_env_with_pythonpath():
        """Get environment with PYTHONPATH set to use local src."""
        env = os.environ.copy()
        src_path = Path(__file__).parent.parent / "src"
        existing_pythonpath = env.get("PYTHONPATH", "")
        if existing_pythonpath:
            env["PYTHONPATH"] = f"{src_path}:{existing_pythonpath}"
        else:
            env["PYTHONPATH"] = str(src_path)
        return env

    @staticmethod
    def _setup_mock_data_fred_charts(example_path: Path):
        """Copy mock FRED data to fred_charts example _data directory.

        This pre-populates the data directory so doit skips the pull:fred task,
        avoiding network calls to the FRED API during tests.
        """
        data_dir = example_path / "_data"
        data_dir.mkdir(parents=True, exist_ok=True)

        # Copy mock FRED data
        mock_fred = MOCK_DATA_DIR / "fred_charts_mock.parquet"
        target_fred = data_dir / "fred.parquet"
        shutil.copy2(mock_fred, target_fred)

        # Also create CSV version (some scripts expect it)
        df = pd.read_parquet(mock_fred)
        csv_file = data_dir / "fred.csv"
        df.to_csv(csv_file)

        # Set mtime of target files to be newer than source files
        # This ensures doit considers the pull:fred task up-to-date
        source_file = example_path / "src" / "pull_fred.py"
        TestExampleProjects._touch_newer_than(target_fred, source_file)
        TestExampleProjects._touch_newer_than(csv_file, source_file)

    @staticmethod
    def _setup_mock_data_yield_curve(example_path: Path):
        """Copy mock data to yield_curve example _data directory.

        This pre-populates the data directory so doit skips the pull tasks,
        avoiding network calls to FRED, OFR, and Federal Reserve APIs during tests.
        """
        data_dir = example_path / "_data"
        data_dir.mkdir(parents=True, exist_ok=True)

        # Copy mock FRED data (yield_curve uses the larger series set)
        mock_fred = MOCK_DATA_DIR / "yield_curve_mock.parquet"
        target_fred = data_dir / "fred.parquet"
        shutil.copy2(mock_fred, target_fred)

        # Also create CSV version
        df_fred = pd.read_parquet(mock_fred)
        csv_fred = data_dir / "fred.csv"
        df_fred.to_csv(csv_fred)

        # Copy mock OFR data
        mock_ofr = MOCK_DATA_DIR / "ofr_mock.parquet"
        target_ofr = data_dir / "ofr_public_repo_data.parquet"
        shutil.copy2(mock_ofr, target_ofr)

        # Copy mock Fed yield curve data
        mock_yc = MOCK_DATA_DIR / "fed_yield_curve_mock.parquet"
        target_yc = data_dir / "fed_yield_curve.parquet"
        shutil.copy2(mock_yc, target_yc)

        # Set mtime of target files to be newer than their respective source files
        # This ensures doit considers the pull tasks up-to-date
        src_dir = example_path / "src"
        TestExampleProjects._touch_newer_than(target_fred, src_dir / "pull_fred.py")
        TestExampleProjects._touch_newer_than(csv_fred, src_dir / "pull_fred.py")
        TestExampleProjects._touch_newer_than(target_ofr, src_dir / "pull_ofr_api_data.py")
        TestExampleProjects._touch_newer_than(target_yc, src_dir / "load_fed_yield_curve.py")

    def test_fred_charts_example(self):
        """Test that fred_charts example runs successfully with doit -a."""
        example_path = Path("examples/fred_charts").resolve()

        # Clean up before running
        self._clean_example_dirs(example_path)

        # Setup mock data to avoid network calls
        self._setup_mock_data_fred_charts(example_path)

        # Run doit -a with PYTHONPATH set to use local chartbook
        result = subprocess.run(
            ["doit", "-a"],
            cwd=example_path,
            capture_output=True,
            text=True,
            timeout=600,
            env=self._get_env_with_pythonpath(), encoding="utf-8", errors="replace"
        )

        assert result.returncode == 0, f"doit failed: {result.stderr}\n{result.stdout}"

        # Verify outputs exist
        assert (example_path / "_data" / "fred.parquet").exists()
        assert (example_path / "_output" / "01_gdp_chart.html").exists()
        assert (example_path / "docs" / "index.html").exists()
        # ablog writes no feed without a blog_baseurl, so the chart listing links to none
        charts_page = example_path / "docs" / "cb" / "charts" / "index.html"
        assert charts_page.is_file() and "atom.xml" not in charts_page.read_text(encoding="utf-8")

    def test_yield_curve_example(self):
        """Test that yield_curve example runs successfully with doit -a."""
        example_path = Path("examples/yield_curve").resolve()

        # Clean up before running
        self._clean_example_dirs(example_path)

        # Setup mock data to avoid network calls
        self._setup_mock_data_yield_curve(example_path)

        # Run doit -a with PYTHONPATH set to use local chartbook
        result = subprocess.run(
            ["doit", "-a"],
            cwd=example_path,
            capture_output=True,
            text=True,
            timeout=600,
            env=self._get_env_with_pythonpath(), encoding="utf-8", errors="replace"
        )

        assert result.returncode == 0, f"doit failed: {result.stderr}\n{result.stdout}"

        # Verify outputs exist
        assert (example_path / "_data" / "fed_yield_curve.parquet").exists()
        assert (example_path / "_output" / "yield_curve_current.html").exists()
        assert (example_path / "docs" / "index.html").exists()

    @staticmethod
    def _snapshot(pipeline_path: Path, env: dict, as_is: bool = False):
        """Declare a pipeline's build ready, as its owner would.

        :param as_is: For files that `doit` built by hand, or that were
            written by hand: `chartbook snapshot` holds what is on disk
            against the last `chartbook run`, and these are no run's.

        A snapshot needs everything in the pipeline's folder to be committed.
        The example was committed as it is in the checkout, in this test's
        own repository; what is left uncommitted is what its build rewrote
        there: the claims and tables it keeps in git, made anew from the mock
        data. Their owner would look at the diff and commit, and so this does.
        """
        TestExampleProjects._commit_what_the_build_rewrote(pipeline_path)
        result = subprocess.run(
            ["chartbook", "snapshot", *(["--as-is"] if as_is else [])],
            cwd=pipeline_path,
            capture_output=True,
            text=True,
            timeout=300,
            env=env, encoding="utf-8", errors="replace"
        )
        assert result.returncode == 0, (
            f"chartbook snapshot failed in {pipeline_path.name}. If you have edited "
            f"that example, commit it first.\n{result.stderr}\n{result.stdout}"
        )
        return result

    @staticmethod
    def _commit_what_the_build_rewrote(pipeline_path: Path):
        """Commit what a build changed of the files git keeps in a pipeline's folder (its claims and tables)."""
        from tests.test_model_versions import _git

        if _git(pipeline_path, "status", "--porcelain", "--", "."):
            _git(pipeline_path, "add", "-A", "--", ".")
            _git(pipeline_path, "commit", "--quiet", "-m", f"{pipeline_path.name}: results rebuilt on the mock data")

    def _build_rate_forecast(self, store_dir: Path):
        """Build the rate_forecast example on yield_curve's mock data.

        A snapshot of yield_curve is made in *store_dir*, a scratch store,
        and rate_forecast pins that, so that a test never writes to the
        store of whoever runs it. The lockfile it leaves is removed again:
        it names objects in a store that is about to be deleted.
        """
        yield_curve_path = Path("examples/yield_curve").resolve()
        example_path = Path("examples/rate_forecast").resolve()
        env = {**self._get_env_with_pythonpath(), "CHARTBOOK_STORE": str(store_dir)}

        if not (yield_curve_path / "_data" / "fed_yield_curve.parquet").exists():
            self._clean_example_dirs(yield_curve_path)
            self._setup_mock_data_yield_curve(yield_curve_path)
            result = subprocess.run(
                ["doit", "-a"],
                cwd=yield_curve_path,
                capture_output=True,
                text=True,
                timeout=600,
                env=env, encoding="utf-8", errors="replace"
            )
            assert result.returncode == 0, f"yield_curve doit failed: {result.stderr}"
        self._snapshot(yield_curve_path, env, as_is=True)

        self._clean_example_dirs(example_path)
        result = subprocess.run(
            ["doit", "-a"],
            cwd=example_path,
            capture_output=True,
            text=True,
            timeout=600,
            env=env, encoding="utf-8", errors="replace"
        )
        assert result.returncode == 0, f"doit failed: {result.stderr}\n{result.stdout}"
        return example_path, env

    def test_rate_forecast_example(self, tmp_path):
        """A model in one pipeline, trained on another's data, through a pin.

        This is the "Done when" of step 3 in docs_src/design/overview.md: it
        builds with no catalog configured, its model's index record names
        the exact bytes it was trained on, and editing the upstream's data
        does not change what it reads until `chartbook lock inputs --update`.

        And of the snapshot model of step 4: what it pins is the build
        yield_curve's owner declared ready. A rebuild of yield_curve is not
        seen at all until its owner makes a snapshot of it.
        """
        yield_curve_path = Path("examples/yield_curve").resolve()
        upstream = yield_curve_path / "_data" / "fed_yield_curve.parquet"
        example_path, env = self._build_rate_forecast(tmp_path / "store")
        lockfile = example_path / "chartbook.lock"
        original = upstream.read_bytes() if upstream.exists() else None
        try:
            assert (example_path / "_models" / "rate_forecast.json").exists()
            assert (example_path / "docs" / "index.html").exists()

            # The model's record names the bytes of the dataframe it read
            built = json.loads((example_path / "docs" / "index.json").read_text(encoding="utf-8"))
            (model,) = [r for r in built["records"] if r["kind"] == "Model"]
            input_id = "backofficedev/yield_curve:fed_yield_curve"
            assert model["inputs"] == [input_id]
            pinned_at = model["pinned_inputs"][input_id]
            assert pinned_at == "sha256:" + hashlib.sha256(original).hexdigest()

            def run(*command):
                return subprocess.run(
                    command, cwd=example_path, capture_output=True, text=True, env=env, encoding="utf-8", errors="replace"
                )

            # ...and what it reads is the pinned copy, not the upstream's file
            pinned_path = Path(run("chartbook", "path", "yield_curve:dataframe/fed_yield_curve").stdout.strip())
            assert pinned_path.read_bytes() == original
            assert yield_curve_path not in pinned_path.parents

            # The upstream rewrites its file in place, as pandas does
            smaller = pd.read_parquet(upstream).iloc[:500]
            smaller.to_parquet(upstream)
            assert upstream.read_bytes() != original

            again = run("chartbook", "path", "yield_curve:dataframe/fed_yield_curve").stdout.strip()
            assert Path(again) == pinned_path
            assert pinned_path.read_bytes() == original

            # Nothing here is told: the folder is not read, and its owner
            # has not declared the new data ready. Not even an update moves.
            pin = run("chartbook", "lock", "inputs")
            assert "changed upstream" not in pin.stdout, pin.stdout + pin.stderr
            assert "chartbook.lock is unchanged." in run("chartbook", "lock", "inputs", "--update").stdout

            # Its owner makes a snapshot. Now this pipeline is told, and stays put.
            # One table of it was rewritten and the rest is as it was: kept as an increment
            assert said_made(self._snapshot(yield_curve_path, env, as_is=True).stdout, INCREMENT)
            pin = run("chartbook", "lock", "inputs")
            assert "changed upstream" in pin.stdout, pin.stdout + pin.stderr
            assert Path(run("chartbook", "path", "yield_curve:dataframe/fed_yield_curve").stdout.strip()) == pinned_path

            # Until `chartbook lock inputs --update`
            update = run("chartbook", "lock", "inputs", "--update")
            assert update.returncode == 0, update.stdout + update.stderr
            moved = Path(run("chartbook", "path", "yield_curve:dataframe/fed_yield_curve").stdout.strip())
            assert moved != pinned_path
            assert len(pd.read_parquet(moved)) == 500
        finally:
            if original is not None:
                upstream.write_bytes(original)
                self._touch_newer_than(
                    upstream, yield_curve_path / "src" / "load_fed_yield_curve.py"
                )
            if lockfile.exists():
                lockfile.unlink()

    def test_chartbook_run_pins_and_builds_the_example(self, tmp_path):
        """`chartbook run` in rate_forecast pins yield_curve's snapshot, and builds.

        From nothing pinned: step 4 in docs_src/design/overview.md. It does
        not build yield_curve, which is a folder this pipeline depends on
        and its owner's to build and to declare ready; here the test is its
        owner. Each example's `build` script is `doit`.
        """
        yield_curve_path = Path("examples/yield_curve").resolve()
        example_path = Path("examples/rate_forecast").resolve()
        env = {**self._get_env_with_pythonpath(), "CHARTBOOK_STORE": str(tmp_path / "store")}
        if not (yield_curve_path / "_data" / "fed_yield_curve.parquet").exists():
            self._clean_example_dirs(yield_curve_path)
            self._setup_mock_data_yield_curve(yield_curve_path)
        built = subprocess.run(
            ["chartbook", "run"],
            cwd=yield_curve_path,
            capture_output=True,
            text=True,
            timeout=900,
            env=env, encoding="utf-8", errors="replace"
        )
        assert built.returncode == 0, f"run failed: {built.stderr}\n{built.stdout}"
        # A run builds, and ends by naming the command that makes a snapshot: it makes none itself
        said = built.stdout.rstrip().splitlines()
        # What the build printed last may end in a colour's reset, before the run's own line
        assert said[-3].endswith("Ran build in 1 pipeline(s).") and said[-2].endswith(": built.")
        assert said[-1] == "  For other pipelines and the catalog: commit, then `chartbook snapshot`."
        assert not (tmp_path / "store").exists()
        self._snapshot(yield_curve_path, env)

        self._clean_example_dirs(example_path)
        lockfile = example_path / "chartbook.lock"
        try:
            result = subprocess.run(
                ["chartbook", "run"],
                cwd=example_path,
                capture_output=True,
                text=True,
                timeout=900,
                env=env, encoding="utf-8", errors="replace"
            )
            assert result.returncode == 0, f"run failed: {result.stderr}\n{result.stdout}"

            # The pin, then this pipeline. Nothing is run in yield_curve.
            said = result.stdout
            pinning = "backofficedev/rate_forecast: pinning what it depends on"
            itself = "backofficedev/rate_forecast: build\n"
            assert pinning in said and itself in said, said
            assert said.index(pinning) < said.index(itself)
            assert "backofficedev/yield_curve: build" not in said
            # It ends as every run does: built, and what makes a snapshot of it. It makes none
            last = said.rstrip().splitlines()[-3:]
            assert last[0].endswith("Ran build in 1 pipeline(s).")
            assert last[1:] == [
                "backofficedev/rate_forecast: built.",
                "  For other pipelines and the catalog: commit, then `chartbook snapshot`.",
            ]

            assert (yield_curve_path / "docs" / "index.html").exists()
            assert lockfile.exists()
            assert (example_path / "_models" / "rate_forecast.json").exists()
            assert (example_path / "docs" / "index.html").exists()

            # Both name their build script, and the index lists it
            built = json.loads((example_path / "docs" / "index.json").read_text(encoding="utf-8"))
            (pipeline,) = [r for r in built["records"] if r["kind"] == "Pipeline"]
            assert pipeline["scripts"] == {"build": "doit"}
        finally:
            if lockfile.exists():
                lockfile.unlink()

    @staticmethod
    def _env_with_no_tex(env: dict) -> dict:
        """*env* with no folder on PATH that holds pdflatex or latexmk: ChartBook needs no TeX."""
        def has_tex(folder: str) -> bool:
            return any((Path(folder) / name).exists() or (Path(folder) / f"{name}.exe").exists() for name in ("pdflatex", "latexmk"))

        return {**env, "PATH": os.pathsep.join(f for f in env.get("PATH", "").split(os.pathsep) if f and not has_tex(f))}

    def _build_rates_paper(self, store_dir: Path):
        """Build the rates_paper example with `chartbook run`, with no TeX on PATH.

        It cites yield_curve and rate_forecast with `mode = "results"`: their
        committed claims and tables, read from git at the commit it pins. So
        nothing of theirs is built, and it needs no store of theirs: the one
        given is empty, and is where the run keeps what it read.
        """
        example_path = Path("examples/rates_paper").resolve()
        env = self._env_with_no_tex({**self._get_env_with_pythonpath(), "CHARTBOOK_STORE": str(store_dir)})
        self._clean_example_dirs(example_path)
        result = subprocess.run(
            ["chartbook", "run"], cwd=example_path, capture_output=True, text=True, timeout=900,
            env=env, encoding="utf-8", errors="replace",
        )
        assert result.returncode == 0, f"run failed: {result.stderr}\n{result.stdout}"
        return example_path, env, result

    def test_rates_paper_example(self, tmp_path):
        """A LaTeX paper that cites claims and tables of two other pipelines, and checks every number in it.

        The 0.7.0 example: `chartbook export tex` writes the values the paper
        inputs, `chartbook claims check-tex` checks each \\cbcheck in it, a
        review rule asks for a person's review of every claim it cites, and
        the PDF is compiled only where TeX is installed. Here it is not.
        """
        example_path, env, result = self._build_rates_paper(tmp_path / "store")
        lockfile = example_path / "chartbook.lock"
        try:
            said = result.stdout
            assert "paper/main.pdf: skipped, no pdflatex or latexmk on PATH" in said, said
            assert "OK: 50 \\cbcheck citation(s) verified." in said, said
            assert "backofficedev/yield_curve: build" not in said and "backofficedev/rate_forecast: build" not in said
            export = (example_path / "paper" / "chartbook-values.tex").read_text(encoding="utf-8")
            assert r"\detokenize{yield_curve:claim/curve_at_end}@\detokenize{ten_year}\endcsname{4.2568}" in export
            assert (example_path / "paper" / "fact-check.tex").is_file()
            assert not (example_path / "paper" / "main.pdf").exists()
            assert (example_path / "docs" / "index.html").exists()
            # The results it keeps in git are what the build made again: the same bytes as committed
            from tests.test_model_versions import _git
            assert _git(example_path, "status", "--porcelain", "--", ".") == ""

            def run(*command):
                return subprocess.run(
                    ["chartbook", *command], cwd=example_path, capture_output=True, text=True, env=env,
                    encoding="utf-8", errors="replace",
                )

            for command in (["run", "--check"], ["audit", "--check"], ["claims", "check-tex"], ["lock", "inputs", "--check"]):
                done = run(*command)
                assert done.returncode == 0, f"chartbook {' '.join(command)}: {done.stdout}\n{done.stderr}"

            # A number typed wrong in the paper is caught, with its line
            paper = example_path / "paper" / "main.tex"
            raw = paper.read_bytes()
            text = raw.decode("utf-8")
            paper.write_text(text.replace(r"\cbcheck{3.47\%}", r"\cbcheck{3.57\%}", 1), encoding="utf-8", newline="\n")
            try:
                wrong = run("claims", "check-tex")
                assert wrong.returncode == 1
                assert "3.57" in wrong.stdout + wrong.stderr
            finally:
                paper.write_bytes(raw)

            # Its snapshot, for the catalog
            self._snapshot(example_path, env)
        finally:
            if lockfile.exists():
                lockfile.unlink()

    def test_catalog_example(self, tmp_path):
        """Test that catalog example builds successfully.

        The catalog references the fred_charts, yield_curve, rate_forecast and
        rates_paper pipelines, so we need to run those first to generate the
        required files.
        """
        catalog_path = Path("examples/catalog").resolve()
        fred_charts_path = Path("examples/fred_charts").resolve()
        yield_curve_path = Path("examples/yield_curve").resolve()
        rate_forecast_path = Path("examples/rate_forecast").resolve()

        # Clean up catalog before running
        self._clean_example_dirs(catalog_path)

        # The paper first: it cites the results the others keep in git, as committed. The builds below
        # rewrite those on the mock data, and commit them before each snapshot
        rates_paper_path, _, _ = self._build_rates_paper(tmp_path / "store")

        # Run doit -a on fred_charts first (if not already run by previous test)
        if not (fred_charts_path / "_data" / "fred.parquet").exists():
            self._clean_example_dirs(fred_charts_path)
            self._setup_mock_data_fred_charts(fred_charts_path)
            result = subprocess.run(
                ["doit", "-a"],
                cwd=fred_charts_path,
                capture_output=True,
                text=True,
                timeout=600,
                env=self._get_env_with_pythonpath(), encoding="utf-8", errors="replace"
            )
            assert result.returncode == 0, f"fred_charts doit failed: {result.stderr}"

        # Run doit -a on yield_curve (if not already run by previous test)
        if not (yield_curve_path / "_data" / "fed_yield_curve.parquet").exists():
            self._clean_example_dirs(yield_curve_path)
            self._setup_mock_data_yield_curve(yield_curve_path)
            result = subprocess.run(
                ["doit", "-a"],
                cwd=yield_curve_path,
                capture_output=True,
                text=True,
                timeout=600,
                env=self._get_env_with_pythonpath(), encoding="utf-8", errors="replace"
            )
            assert result.returncode == 0, f"yield_curve doit failed: {result.stderr}"

        # rate_forecast reads yield_curve's data, so it is built after it
        self._build_rate_forecast(tmp_path / "store")
        lockfile = rate_forecast_path / "chartbook.lock"
        try:
            snapshot_env = self._get_env_with_pythonpath()
            snapshot_env["CHARTBOOK_STORE"] = str(tmp_path / "store")
            self._snapshot(fred_charts_path, snapshot_env, as_is=True)
            self._snapshot(rate_forecast_path, snapshot_env, as_is=True)
            self._snapshot(rates_paper_path, snapshot_env)

            # Now render the catalog's site
            result = subprocess.run(
                ["chartbook", "docs", "build", "-f"],
                cwd=catalog_path,
                capture_output=True,
                text=True,
                timeout=300,
                env=snapshot_env, encoding="utf-8", errors="replace"
            )

            assert result.returncode == 0, f"chartbook docs build failed: {result.stderr}"

            # Verify outputs exist
            assert (catalog_path / "docs" / "index.html").exists()
            charts_page = catalog_path / "docs" / "cb" / "charts" / "index.html"
            assert charts_page.is_file() and "atom.xml" not in charts_page.read_text(encoding="utf-8")

            # In the catalog's index, the model's input is the ID of the
            # dataframe's own record, with the bytes it is pinned at
            built = json.loads((catalog_path / "docs" / "index.json").read_text(encoding="utf-8"))
            (model,) = [
                r for r in built["records"] if r["id"].endswith(":model/rate_forecast")
            ]
            (input_id,) = model["inputs"]
            (dataframe,) = [r for r in built["records"] if r.get("id") == input_id]
            assert model["pinned_inputs"] == {input_id: dataframe["content_hash"]}

            # The paper is in the catalog, with its table and claims
            ids = {r["id"] for r in built["records"]}
            assert {"backofficedev/rates_paper:table/rmse_by_horizon", "backofficedev/rates_paper:claim/forecast_band"} <= ids
        finally:
            for lock in (lockfile, rates_paper_path / "chartbook.lock"):
                if lock.exists():
                    lock.unlink()
