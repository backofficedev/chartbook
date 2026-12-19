"""CLI latency, import-hygiene, and disk/scaling regression tests.

Agent-facing read-only commands (`ls`, `search`, `get-docs`, `ls versions`,
`ls stores`, `--help`, `--version`) must stay low-latency even when a catalog
grows to dozens of pipelines and hundreds of snapshots, or lives in a synced
folder where every filesystem call has high latency.

Three layers guard against regressions without CI flakiness:
1. Import hygiene: heavy data/plotting/site packages (`polars`, `pyarrow`,
   `duckdb`, `pandas`, `matplotlib`, `plotly`, `openpyxl`, `jinja2`,
   `cookiecutter`, `boto3`, `sphinx`) must not be imported by `chartbook.cli`
   or by read-only catalog/listing commands.
2. Deterministic disk & scaling budgets: counts `open()` / `os.open()` /
   `os.listdir()` / `subprocess.run()` on a multi-pipeline catalog so
   quadratic rescans, duplicate `snapshot.json` / `index.json` reads, or
   accidental `git` subprocesses fail deterministically on every runner.
3. End-to-end wall-clock ceilings (best of 3 subprocess runs) to catch
   catastrophic startup or runtime slowdowns.
"""

from __future__ import annotations

import builtins
import json
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import snapshot as snap_mod
from chartbook.cli import main
from chartbook.store import FolderStore, _parsed_records, _read_records

HEAVY_MODULES = (
    "polars",
    "pyarrow",
    "duckdb",
    "pandas",
    "matplotlib",
    "plotly",
    "openpyxl",
    "jinja2",
    "cookiecutter",
    "boto3",
    "sphinx",
)

N_PIPELINES = 10
N_SNAPSHOTS_PER_PIPELINE = 5
TOTAL_SNAPSHOTS = N_PIPELINES * N_SNAPSHOTS_PER_PIPELINE


def _build_catalog(root: Path, n_pipelines: int = N_PIPELINES, n_snaps: int = N_SNAPSHOTS_PER_PIPELINE) -> tuple[Path, Path]:
    """Build a realistic store-backed catalog with *n_pipelines* x *n_snaps* snapshots."""
    store_dir = root / "store"
    cat_dir = root / "catalog"
    cat_dir.mkdir(parents=True)
    store = FolderStore(store_dir)
    (cat_dir / "catalog.toml").write_text(
        tomli_w.dumps(
            {
                "project": {"type": "catalog", "id": "speed_cat", "name": "Speed Catalog"},
                "stores": {"local": {"url": str(store_dir)}},
            }
        ),
        encoding="utf-8",
        newline="\n",
    )
    for p in range(n_pipelines):
        pid = f"acme/pipe_{p:02d}"
        for s in range(n_snaps):
            commit = f"{p:02x}{s:02x}" + "a" * 36
            made_at = f"2026-01-{1 + s:02d}T12:00:00Z"
            docs_dir = root / f"_src_{p}_{s}"
            docs_dir.mkdir(parents=True, exist_ok=True)
            (docs_dir / "README.md").write_text(
                f"# Pipeline {p}\n\nOverview of {pid} (rev {s}).\n",
                encoding="utf-8",
                newline="\n",
            )
            (docs_dir / "chartbook.toml").write_text(
                tomli_w.dumps(
                    {
                        "project": {"id": pid, "name": f"Pipeline {p}", "readme": "README.md"},
                        "dataframes": {
                            "df1": {"path": "./_data/df1.parquet", "docs": f"Dataframe 1 of {pid}."},
                        },
                        "charts": {
                            "ch1": {"path": "./_output/ch1.html", "docs": f"Chart 1 of {pid}."},
                        },
                    }
                ),
                encoding="utf-8",
                newline="\n",
            )
            idx_file = docs_dir / "index.json"
            idx_file.write_text(
                json.dumps(
                    {
                        "schema": "chartbook/index/v1",
                        "records": [
                            {"kind": "Pipeline", "id": pid, "name": f"Pipeline {p}", "description": f"Desc {p}"},
                            {
                                "kind": "Dataframe",
                                "id": f"{pid}:df1",
                                "name": "DF 1",
                                "description": f"DF desc {p}",
                                "row_count": 100,
                            },
                            {"kind": "Chart", "id": f"{pid}:ch1", "name": "Chart 1", "description": f"Chart desc {p}"},
                        ],
                    }
                ),
                encoding="utf-8",
                newline="\n",
            )
            pending = store.begin(pid, commit, made_at)
            idx_put = pending.put(idx_file, "_chartbook/index.json")
            docs_put = pending.put_listed(
                [("README.md", docs_dir / "README.md"), ("chartbook.toml", docs_dir / "chartbook.toml")],
                "_chartbook/docs",
                single=False,
            )
            doc = {
                "schema": snap_mod.SCHEMA,
                "root": pid,
                "made_at": made_at,
                "repository": f"https://example.com/{pid}",
                "code": {"commit": commit},
                "records": [],
                "index": {
                    "content_hash": idx_put.content_hash,
                    "size_bytes": idx_put.size_bytes,
                    "stored": idx_put.stored,
                },
                "documents": {
                    "content_hash": docs_put.content_hash,
                    "size_bytes": docs_put.size_bytes,
                    "files": ["README.md", "chartbook.toml"],
                    "stored": docs_put.stored,
                },
            }
            pending.write(doc)
    return cat_dir / "catalog.toml", store_dir


@pytest.fixture(scope="module")
def speed_catalog(tmp_path_factory) -> tuple[Path, Path]:
    """One shared synthetic catalog for all speed tests in this module."""
    return _build_catalog(tmp_path_factory.mktemp("cli_speed"))


def _clear_caches() -> None:
    """Reset in-process record/snapshot caches so each invocation simulates a cold CLI process."""
    _read_records.clear()
    _parsed_records.clear()
    snap_mod._read_snapshots.clear()


def _count_cli_io(store_dir: Path, args: list[str]) -> tuple[int, str, Counter]:
    """Run a CLI command in-process while counting store opens, listdirs, and subprocesses."""
    _clear_caches()
    store_prefix = os.path.normcase(os.path.abspath(store_dir))
    counts: Counter = Counter()

    real_open = builtins.open
    real_os_open = os.open
    real_listdir = os.listdir
    real_subproc_run = subprocess.run

    def _in_store(path_obj) -> bool:
        try:
            norm = os.path.normcase(os.path.abspath(os.fspath(path_obj)))
        except (TypeError, ValueError, OSError):
            return False
        return norm == store_prefix or norm.startswith(store_prefix + os.sep)

    def wrap_open(file, *a, **kw):
        if _in_store(file):
            name = os.path.basename(os.fspath(file))
            if name == "snapshot.json":
                counts["open_snapshot"] += 1
            elif name == "index.json":
                counts["open_index"] += 1
            else:
                counts["open_other"] += 1
        return real_open(file, *a, **kw)

    def wrap_os_open(path, *a, **kw):
        if _in_store(path):
            name = os.path.basename(os.fspath(path))
            if name == "snapshot.json":
                counts["open_snapshot"] += 1
            elif name == "index.json":
                counts["open_index"] += 1
            else:
                counts["open_other"] += 1
        return real_os_open(path, *a, **kw)

    def wrap_listdir(path="."):
        if _in_store(path):
            counts["listdir"] += 1
        return real_listdir(path)

    def wrap_subproc_run(*a, **kw):
        counts["subprocess"] += 1
        return real_subproc_run(*a, **kw)

    saved_store_env = os.environ.pop("CHARTBOOK_STORE", None)
    builtins.open = wrap_open
    os.open = wrap_os_open
    os.listdir = wrap_listdir
    subprocess.run = wrap_subproc_run
    try:
        result = CliRunner().invoke(main, args)
    finally:
        builtins.open = real_open
        os.open = real_os_open
        os.listdir = real_listdir
        subprocess.run = real_subproc_run
        if saved_store_env is not None:
            os.environ["CHARTBOOK_STORE"] = saved_store_env
    return result.exit_code, result.output, counts


def _cli_env(tmp_dir: Path) -> dict[str, str]:
    """Isolated environment so user home settings / cache do not interfere."""
    env = dict(os.environ)
    env.pop("CHARTBOOK_STORE", None)
    env["CHARTBOOK_CONFIG_DIR"] = str(tmp_dir / "cfg")
    env["CHARTBOOK_CACHE"] = str(tmp_dir / "cache")
    return env


class TestCliImportHygiene:
    """Heavy dependencies must stay out of CLI startup and read-only commands."""

    @pytest.mark.parametrize(
        "args",
        [
            [],
            ["--version"],
            ["--help"],
            ["ls", "--catalog", "{CAT}"],
            ["ls", "--catalog", "{CAT}", "--json"],
            ["ls", "--catalog", "{CAT}", "pipelines"],
            ["ls", "--catalog", "{CAT}", "versions"],
            ["ls", "--catalog", "{CAT}", "stores"],
            ["search", "Chart", "--catalog", "{CAT}"],
            ["get-docs", "acme/pipe_00", "--catalog", "{CAT}"],
            ["get-docs", "acme/pipe_00:dataframe/df1", "--catalog", "{CAT}"],
            ["get-docs", "acme/pipe_00:chart/ch1", "--catalog", "{CAT}"],
        ],
    )
    def test_no_heavy_imports(self, speed_catalog, tmp_path, args):
        cat_path, _ = speed_catalog
        resolved_args = [a.replace("{CAT}", str(cat_path)) for a in args]
        probe = (
            "import json, sys\n"
            "from chartbook.cli import main\n"
            f"args = {resolved_args!r}\n"
            "if args:\n"
            "    try:\n"
            "        main.main(args=args, standalone_mode=False)\n"
            "    except SystemExit as e:\n"
            "        assert e.code in (None, 0), f'exit {e.code}'\n"
            f"loaded = [m for m in {list(HEAVY_MODULES)!r} if m in sys.modules]\n"
            "print('__HEAVY__=' + json.dumps(loaded))\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", probe],
            capture_output=True,
            text=True,
            env=_cli_env(tmp_path),
            check=True,
        )
        marker = [line for line in proc.stdout.splitlines() if line.startswith("__HEAVY__=")]
        assert marker, f"Missing probe output; stderr={proc.stderr!r}"
        loaded = json.loads(marker[-1].split("=", 1)[1])
        assert loaded == [], f"CLI {resolved_args} eagerly imported heavy modules: {loaded}"


class TestCliDiskAndScalingBudgets:
    """Read-only catalog commands must stay linear (or O(1) for get-docs) in disk I/O."""

    @pytest.mark.parametrize(
        "args_template",
        [
            ["ls", "--catalog", "{CAT}"],
            ["ls", "--catalog", "{CAT}", "--json"],
            ["search", "DF", "--catalog", "{CAT}"],
        ],
    )
    def test_catalog_listing_reads_each_snapshot_and_index_once(self, speed_catalog, args_template):
        cat_path, store_dir = speed_catalog
        args = [a.replace("{CAT}", str(cat_path)) for a in args_template]
        rc, output, counts = _count_cli_io(store_dir, args)
        assert rc == 0, output
        assert counts["open_snapshot"] <= TOTAL_SNAPSHOTS, (
            f"Expected at most 1 open per snapshot.json ({TOTAL_SNAPSHOTS}), got {counts}"
        )
        assert counts["open_index"] <= N_PIPELINES, (
            f"Expected at most 1 open per pipeline index.json ({N_PIPELINES}), got {counts}"
        )
        assert counts["listdir"] <= 5 * N_PIPELINES + 5, (
            f"Expected O(P) listdirs, got {counts}"
        )
        assert counts["subprocess"] == 0, f"Unexpected subprocess call(s): {counts}"

    def test_ls_versions_is_linear_not_quadratic(self, speed_catalog):
        cat_path, store_dir = speed_catalog
        rc, output, counts = _count_cli_io(store_dir, ["ls", "--catalog", str(cat_path), "versions"])
        assert rc == 0, output
        assert len(output.splitlines()) == TOTAL_SNAPSHOTS
        assert counts["open_snapshot"] <= TOTAL_SNAPSHOTS, counts
        assert counts["listdir"] <= 3 * N_PIPELINES + 5, counts
        assert counts["subprocess"] == 0, counts

    @pytest.mark.parametrize(
        ("args_template", "expected_snippet", "max_index_opens"),
        [
            (["get-docs", "acme/pipe_00", "--catalog", "{CAT}"], "Overview of acme/pipe_00", 0),
            (["get-docs", "pipe_00", "--catalog", "{CAT}"], "Overview of acme/pipe_00", 0),
            (["get-docs", "acme/pipe_00", "--path", "--catalog", "{CAT}"], "README.md", 0),
            (["get-docs", "acme/pipe_00:dataframe/df1", "--catalog", "{CAT}"], "Dataframe 1 of acme/pipe_00", 1),
            (["get-docs", "acme/pipe_00:chart/ch1", "--catalog", "{CAT}"], "Chart 1 of acme/pipe_00", 0),
        ],
    )
    def test_get_docs_only_reads_target_pipeline(self, speed_catalog, args_template, expected_snippet, max_index_opens):
        cat_path, store_dir = speed_catalog
        args = [a.replace("{CAT}", str(cat_path)) for a in args_template]
        rc, output, counts = _count_cli_io(store_dir, args)
        assert rc == 0, output
        assert expected_snippet in output
        assert counts["open_snapshot"] <= N_SNAPSHOTS_PER_PIPELINE, (
            f"get-docs should only read the target pipeline's {N_SNAPSHOTS_PER_PIPELINE} snapshots, not all {TOTAL_SNAPSHOTS}: {counts}"
        )
        assert counts["open_index"] <= max_index_opens, counts
        assert counts["listdir"] <= 10, f"get-docs listdir should be O(1) in pipeline count: {counts}"
        assert counts["subprocess"] == 0, counts


class TestCliWallClockBudgets:
    """Generous end-to-end wall-clock ceilings (best of 3) to catch catastrophic regressions."""

    @pytest.mark.parametrize(
        "args_template",
        [
            ["--version"],
            ["--help"],
            ["ls", "--catalog", "{CAT}"],
            ["ls", "--catalog", "{CAT}", "--json"],
            ["ls", "--catalog", "{CAT}", "pipelines"],
            ["ls", "--catalog", "{CAT}", "versions"],
            ["ls", "--catalog", "{CAT}", "stores"],
            ["search", "Chart", "--catalog", "{CAT}"],
            ["get-docs", "acme/pipe_00", "--catalog", "{CAT}"],
            ["get-docs", "acme/pipe_00:dataframe/df1", "--catalog", "{CAT}"],
            ["get-docs", "acme/pipe_00:chart/ch1", "--catalog", "{CAT}"],
        ],
    )
    def test_cli_command_is_fast(self, speed_catalog, tmp_path, args_template):
        cat_path, _ = speed_catalog
        args = [a.replace("{CAT}", str(cat_path)) for a in args_template]
        env = _cli_env(tmp_path)
        ceiling = 2.5 if sys.platform == "win32" else 1.0
        best = float("inf")
        for _ in range(3):
            t0 = time.perf_counter()
            proc = subprocess.run(
                [sys.executable, "-c", "from chartbook.cli import main; main()", *args],
                capture_output=True,
                text=True,
                env=env,
            )
            dt = time.perf_counter() - t0
            assert proc.returncode == 0, proc.stderr
            if dt < best:
                best = dt
        assert best < ceiling, f"chartbook {' '.join(args)} took {best:.3f}s (budget < {ceiling:.1f}s)"
