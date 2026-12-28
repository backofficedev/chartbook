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
import dataclasses
import hashlib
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

from chartbook import hashing
from chartbook import snapshot as snap_mod
from chartbook import store as store_mod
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

#: A catalog shaped like a real one that was slow (6.6 s for `ls`, 2026-12-19): a few pipelines whose every
#: snapshot holds an asset of tens of thousands of files, so that each record is megabytes of JSON
LARGE_CATALOG_PIPELINES = 6
LARGE_CATALOG_SNAPSHOTS = 3
LARGE_PIPELINES = 2
LARGE_FILES = 25_000

#: Wall-clock ceilings, best of 3 subprocess runs, Python's own start included. About 0.1 s on a laptop
#: (2026-12-19): these leave a slow CI runner 3x to 5x, and fail any return of a per-file or per-record cost
STARTUP_CEILING = 0.8 if sys.platform == "win32" else 0.25
COMMAND_CEILING = 1.2 if sys.platform == "win32" else 0.45


def _large_part(pid: str, n_files: int, seed: str) -> dict:
    """An asset record whose ``stored`` lists *n_files* files under a glob, as a cache of LLM replies does (124,127 files in one real record).

    The files are not written: a listing never reads them, and a test that
    did would be one that fails here. The asset's hash is the one its listing
    makes, so the store follows the record as it follows a real one.
    """
    at = "_data/cache"
    entries = [
        hashing.FileEntry(f"part_{i // 1000:03d}/{seed}_{i:06d}.json", 100 + i % 7, "sha256:" + hashlib.sha256(f"{seed}{i}".encode()).hexdigest())
        for i in range(n_files)
    ]
    entries.sort(key=lambda e: e.path)
    return {
        "kind": "File",
        "version": "chartbook/v1",
        "id": f"{pid}:file/llm_cache",
        "ref": {"scope": pid.split("/")[0], "pipeline": pid.split("/")[1], "kind": "file", "name": "llm_cache"},
        "pipeline": pid,
        "location": {"kind": "file", "path": f"{at}/**/*"},
        "content_hash": hashing.hash_listing(entries).content_hash,
        "size_bytes": sum(e.size_bytes for e in entries),
        "stored": {
            "at": at,
            "files": [{"path": f"{at}/{e.path}", "content_hash": e.content_hash, "size_bytes": e.size_bytes} for e in entries],
        },
    }


def _build_catalog(
    root: Path,
    n_pipelines: int = N_PIPELINES,
    n_snaps: int = N_SNAPSHOTS_PER_PIPELINE,
    large_files: int = 0,
    large_pipelines: int = 0,
) -> tuple[Path, Path]:
    """Build a realistic store-backed catalog with *n_pipelines* x *n_snaps* snapshots.

    With *large_files*, each snapshot of the first *large_pipelines*
    pipelines also holds an asset of that many files: its record is
    megabytes of JSON, as a real store's largest are (44 MB, 124k files).
    """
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
                        **(
                            {"files": {"llm_cache": {"path": "./_data/cache/**/*", "docs": f"LLM replies cached by {pid}."}}}
                            if p < large_pipelines and large_files else {}
                        ),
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
                "records": [_large_part(pid, large_files, f"{p}_{s}")] if p < large_pipelines and large_files else [],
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
    opening: list = []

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

    def _large(path_obj) -> bool:
        try:
            return os.stat(path_obj).st_size > store_mod._PARSED_RECORD_MAX_BYTES
        except (OSError, TypeError, ValueError):
            return False

    def wrap_open(file, *a, **kw):
        if _in_store(file):
            name = os.path.basename(os.fspath(file))
            if name == "snapshot.json":
                counts["open_snapshot"] += 1
                if _large(file):
                    counts["open_large_snapshot"] += 1
            elif name == "index.json":
                counts["open_index"] += 1
            else:
                counts["open_other"] += 1
        opening.append(file)  # one open, though it is given an opener, which calls os.open
        try:
            return real_open(file, *a, **kw)
        finally:
            opening.pop()

    def wrap_os_open(path, *a, **kw):
        if not opening and _in_store(path):
            name = os.path.basename(os.fspath(path))
            if name == "snapshot.json":
                counts["open_snapshot"] += 1
                if _large(path):
                    counts["open_large_snapshot"] += 1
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


@pytest.fixture(scope="module")
def large_catalog(tmp_path_factory) -> tuple[Path, Path]:
    """A catalog whose first pipelines' records each list :data:`LARGE_FILES` files: megabytes of JSON per record."""
    return _build_catalog(
        tmp_path_factory.mktemp("cli_speed_large"), n_pipelines=LARGE_CATALOG_PIPELINES, n_snaps=LARGE_CATALOG_SNAPSHOTS,
        large_files=LARGE_FILES, large_pipelines=LARGE_PIPELINES,
    )


def _cli_env(tmp_dir: Path) -> dict[str, str]:
    """Isolated environment so user home settings / cache do not interfere."""
    env = dict(os.environ)
    env.pop("CHARTBOOK_STORE", None)
    home = tmp_dir / "home"
    home.mkdir(exist_ok=True)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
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
        ceiling = STARTUP_CEILING if args[0].startswith("--") else COMMAND_CEILING
        _assert_fast(args, _cli_env(tmp_path), ceiling)

    @pytest.mark.parametrize(
        "args_template",
        [
            ["ls", "--catalog", "{CAT}"],
            ["ls", "--catalog", "{CAT}", "--json"],
            ["ls", "--catalog", "{CAT}", "versions"],
            ["search", "Chart", "--catalog", "{CAT}"],
            ["get-docs", "acme/pipe_00", "--catalog", "{CAT}"],
            ["get-docs", "acme/pipe_00:dataframe/df1", "--catalog", "{CAT}"],
            ["get-docs", "acme/pipe_00:file/llm_cache", "--catalog", "{CAT}"],
        ],
    )
    def test_command_is_fast_on_large_records(self, large_catalog, tmp_path, args_template):
        """As fast with records of tens of thousands of files as with small ones: a listing reads none of those files' entries."""
        cat_path, _ = large_catalog
        args = [a.replace("{CAT}", str(cat_path)) for a in args_template]
        _assert_fast(args, _cli_env(tmp_path), COMMAND_CEILING)


def _assert_fast(args: list[str], env: dict, ceiling: float) -> None:
    """Best of 3 runs of a command in a process of its own under *ceiling* seconds; the first also fills the cache."""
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
        best = min(best, dt)
    assert best < ceiling, f"chartbook {' '.join(args)} took {best:.3f}s (budget < {ceiling:.2f}s)"


#: What reads a catalog and says what is in it: none of these needs to know where any one file of an asset is kept
LISTING_COMMANDS = [
    ["ls", "--catalog", "{CAT}"],
    ["ls", "--catalog", "{CAT}", "--json"],
    ["ls", "--catalog", "{CAT}", "pipelines"],
    ["ls", "--catalog", "{CAT}", "versions"],
    ["search", "llm", "--catalog", "{CAT}"],
    ["get-docs", "acme/pipe_00", "--catalog", "{CAT}"],
    ["get-docs", "acme/pipe_00:dataframe/df1", "--catalog", "{CAT}"],
    ["get-docs", "acme/pipe_00:chart/ch1", "--catalog", "{CAT}"],
    ["get-docs", "acme/pipe_00:file/llm_cache", "--catalog", "{CAT}"],
]


class TestLargeRecords:
    """A record listing tens of thousands of files costs a listing nothing it does not ask for.

    Found on a real catalog on 2026-12-19: `chartbook ls` took 6.6 s, of
    which 6 s went to turning every file entry of every record (650,000 of
    them, one record 44 MB) into paths, for a listing that showed none.
    These counts are deterministic, so they hold on every runner.
    """

    @pytest.mark.parametrize("args_template", LISTING_COMMANDS)
    def test_listing_decodes_no_large_file_list(self, large_catalog, monkeypatch, args_template):
        cat_path, store_dir = large_catalog
        args = [a.replace("{CAT}", str(cat_path)) for a in args_template]
        decoded: list[int] = []
        real_kept_files, real_mentioned = store_mod._kept_files, store_mod._mentioned

        def counting_kept_files(stored, *a, **kw):
            decoded.append(len(stored.get("files") or []) if isinstance(stored, dict) else 0)
            return real_kept_files(stored, *a, **kw)

        def counting_mentioned(stored, *a, **kw):
            decoded.append(len(stored.get("files") or []) if isinstance(stored, dict) else 0)
            return real_mentioned(stored, *a, **kw)

        monkeypatch.setattr(store_mod, "_kept_files", counting_kept_files)
        monkeypatch.setattr(store_mod, "_mentioned", counting_mentioned)
        rc, output, counts = _count_cli_io(store_dir, args)
        assert rc == 0, output
        large = [n for n in decoded if n > store_mod._HELD_PART_FILES]
        assert not large, f"chartbook {' '.join(args)} read where each of {large} files is kept, and shows none of them"
        # At most the index and the documents of each record that holds them (one pipeline's snapshots share an index)
        assert len(decoded) <= 2 * LARGE_CATALOG_PIPELINES * LARGE_CATALOG_SNAPSHOTS, f"read {len(decoded)} parts' files: {decoded}"

    @pytest.mark.parametrize("args_template", LISTING_COMMANDS)
    def test_listing_reads_no_large_record_twice(self, large_catalog, args_template):
        """Cold, each large record is opened once; once its summary is in the cache, a listing opens none."""
        cat_path, store_dir = large_catalog
        args = [a.replace("{CAT}", str(cat_path)) for a in args_template]
        rc, output, cold = _count_cli_io(store_dir, args)
        assert rc == 0, output
        assert cold["open_large_snapshot"] <= LARGE_PIPELINES * LARGE_CATALOG_SNAPSHOTS, cold
        rc, output, warm = _count_cli_io(store_dir, args)
        assert rc == 0, output
        assert warm["open_large_snapshot"] == 0, f"chartbook {' '.join(args)} parsed a large record again: {warm}"

    def test_warm_listing_is_as_cheap_as_a_small_catalog(self, large_catalog):
        """In one process, a warm `ls` of the large catalog takes under 50 ms: what it reads is the same whatever the records list."""
        cat_path, store_dir = large_catalog
        args = ["ls", "--catalog", str(cat_path)]
        _count_cli_io(store_dir, args)  # fills the cache of summaries
        best = float("inf")
        for _ in range(5):
            _clear_caches()
            t0 = time.perf_counter()
            result = CliRunner().invoke(main, args)
            best = min(best, time.perf_counter() - t0)
            assert result.exit_code == 0, result.output
        ceiling = 0.15 if sys.platform == "win32" else 0.05
        assert best < ceiling, f"a warm `ls` of the large catalog took {best:.3f}s in-process (budget < {ceiling:.2f}s)"

    def test_a_read_still_finds_every_file(self, large_catalog):
        """What a listing leaves unread is read when asked: every file of the large asset, from a summarized record."""
        cat_path, store_dir = large_catalog
        _clear_caches()
        store = FolderStore(store_dir)
        newest = max(store.records_in(store.pipelines_path() / "acme+pipe_00"), key=lambda r: r.made_at)
        held = [asset for asset in newest.assets if len(asset.files) == LARGE_FILES]
        assert len(held) == 1
        _clear_caches()
        again = store_mod.read_kept_record(newest.path)
        assert again.assets_of(held[0].content_hash) == tuple(
            dataclasses.replace(asset, record=again) for asset in held
        )
        taken = snap_mod.read(newest.path)
        assert len(taken.stored["records"]["file/llm_cache"]["files"]) == LARGE_FILES
        assert taken == snap_mod._read(newest.path)



def _summary_lines(file: Path) -> tuple[dict, dict]:
    """A summary's two lines: what the store keeps of the record, then what a snapshot read holds."""
    head, rest = file.read_text(encoding="utf-8").splitlines()
    return json.loads(head), json.loads(rest)


def _write_summary_lines(file: Path, head: object, rest: object) -> None:
    file.write_text(json.dumps(head) + "\n" + json.dumps(rest) + "\n", encoding="utf-8", newline="\n")


class TestRecordSummaries:
    """A record's summary in the cache is this version's alone, and one that cannot be read is no summary."""

    def _large_record(self, large_catalog):
        _, store_dir = large_catalog
        store = FolderStore(store_dir)
        _clear_caches()
        return max(store.records_in(store.pipelines_path() / "acme+pipe_00"), key=lambda r: r.made_at).path

    def test_another_versions_summary_is_not_read(self, large_catalog):
        path = self._large_record(large_catalog)
        stamp = store_mod._record_stamp(path)
        assert store_mod.record_summary(path, stamp) is not None  # made by the reading above
        file = store_mod._summary_file(path)
        head, rest = _summary_lines(file)
        for change in ({"chartbook": "99.0.0"}, {"schema": "chartbook/snapshot/v99"}, {"version": 1}):
            _write_summary_lines(file, {**head, **change}, rest)
            assert store_mod.record_summary(path, stamp) is None, change
            assert store_mod.record_summary(path, stamp, snapshot=True) is None, change

    def test_a_broken_summary_is_read_past(self, large_catalog):
        path = self._large_record(large_catalog)
        file = store_mod._summary_file(path)
        head, rest = _summary_lines(file)
        del head["kept"]["named"]
        _write_summary_lines(file, head, rest)
        _clear_caches()
        kept = store_mod.read_kept_record(path)
        assert kept.readable and kept.named and len(kept.assets) == 3

    def test_a_listing_reads_the_first_line_alone(self, large_catalog):
        """What the store keeps is on the first line: a listing never parses the second, which lists each asset's files."""
        path = self._large_record(large_catalog)
        file = store_mod._summary_file(path)
        head, _ = _summary_lines(file)
        file.write_text(json.dumps(head) + "\n{not json\n", encoding="utf-8", newline="\n")
        _clear_caches()
        kept = store_mod.read_kept_record(path)
        assert kept.readable and kept.named
        assert store_mod.record_summary(path, store_mod._record_stamp(path)) is not None
        # A snapshot read cannot use it, and reads the record itself
        assert store_mod.record_summary(path, store_mod._record_stamp(path), snapshot=True) is None
        assert snap_mod.read(path) == snap_mod._read(path)

    def test_a_snapshot_writes_its_summary(self, tmp_path):
        """A large record's summary is made as it is written: the first listing after a snapshot parses no large record."""
        cat_path, store_dir = _build_catalog(tmp_path, n_pipelines=1, n_snaps=1, large_files=3_000, large_pipelines=1)
        # Found without reading it: a read would make the summary itself
        (record,) = [
            path for path in Path(store_dir).glob("snapshots/*/*/_chartbook/snapshot.json")
            if os.path.getsize(path) > store_mod._PARSED_RECORD_MAX_BYTES
        ]
        assert store_mod._summary_file(record).is_file()
        assert store_mod.record_summary(record, store_mod._record_stamp(record), snapshot=True) is not None
        rc, output, counts = _count_cli_io(store_dir, ["ls", "--catalog", str(cat_path)])
        assert rc == 0, output
        assert counts["open_large_snapshot"] == 0, counts


class TestPruneSummaries:
    """The cache keeps no summary of a record gone from a store that is there, and keeps those of a store that is not."""

    def _summarized(self, tmp_path):
        cat_path, store_dir = _build_catalog(tmp_path, n_pipelines=1, n_snaps=2, large_files=3_000, large_pipelines=1)
        records = sorted(FolderStore(store_dir).all_snapshot_files())
        assert len(records) == 2
        files = [store_mod._summary_file(record) for record in records]
        assert all(file.is_file() for file in files)
        return store_dir, records, files

    def test_a_record_gone_from_its_store_loses_its_summary(self, tmp_path):
        _, records, files = self._summarized(tmp_path)
        os.remove(records[0])  # as another machine's gc removes it from a synced store
        assert store_mod.prune_summaries() == 1
        assert not files[0].exists() and files[1].is_file()

    def test_a_store_that_is_not_there_keeps_its_summaries(self, tmp_path):
        """A drive not mounted or a sync paused takes every record with it: they may come back, and their summaries stay."""
        store_dir, _, files = self._summarized(tmp_path)
        store_dir.rename(store_dir.with_name("unmounted"))
        assert store_mod.prune_summaries() == 0
        assert all(file.is_file() for file in files)

    def test_what_this_version_never_reads_goes(self, tmp_path):
        _, _, files = self._summarized(tmp_path)
        head, rest = _summary_lines(files[0])
        _write_summary_lines(files[0], {**head, "chartbook": "0.0.1"}, rest)
        partial = files[1].with_name("abc.0123.part")
        partial.write_text("{", encoding="utf-8")
        old = time.time() - 2 * 3600
        os.utime(partial, (old, old))
        fresh = files[1].with_name("def.4567.part")
        fresh.write_text("{", encoding="utf-8")  # a writer may be writing it now
        broken = files[1].with_name("0" * 40 + ".json")
        broken.write_text("not json\n", encoding="utf-8")
        assert store_mod.prune_summaries() == 3
        assert not files[0].exists() and not partial.exists() and not broken.exists()
        assert files[1].is_file() and fresh.is_file()

    def test_writing_a_summary_prunes_once_a_day(self, tmp_path, monkeypatch):
        store_dir, records, files = self._summarized(tmp_path)  # writing these pruned, and left the note
        note = files[0].parent / store_mod._PRUNED_NOTE
        assert note.is_file()
        calls = []
        monkeypatch.setattr(store_mod, "prune_summaries", lambda root=None: calls.append(root) or 0)
        document = json.loads(records[0].read_text(encoding="utf-8"))
        store_mod.summarize_record(records[0], store_mod._record_stamp(records[0]), document)
        assert calls == []  # pruned less than a day ago
        old = time.time() - store_mod._PRUNE_EVERY_SECONDS - 60
        os.utime(note, (old, old))
        store_mod.summarize_record(records[0], store_mod._record_stamp(records[0]), document)
        assert calls == [records[0].parents[4]]  # the store just read, and no other

    def test_store_gc_prunes(self, tmp_path, monkeypatch):
        _, records, files = self._summarized(tmp_path)
        os.remove(records[0])
        monkeypatch.setenv("CHARTBOOK_STORE", str(records[1].parents[4]))
        result = CliRunner().invoke(main, ["store", "gc", "--yes"])
        assert not files[0].exists(), result.output
        assert files[1].is_file()

    def test_store_gc_dry_run_prunes_nothing(self, tmp_path, monkeypatch):
        _, records, files = self._summarized(tmp_path)
        os.remove(records[0])
        monkeypatch.setenv("CHARTBOOK_STORE", str(records[1].parents[4]))
        result = CliRunner().invoke(main, ["store", "gc", "--dry-run"])
        assert result.exit_code == 0, result.output
        assert files[0].is_file()

    def test_another_stores_records_are_not_looked_for(self, tmp_path, monkeypatch):
        """Pruning for one store asks nothing of another's records: that one may be a share that has dropped, where each look waits."""
        here = tmp_path / "here"
        there = tmp_path / "there"
        _, records, files = self._summarized(here)
        _, other_records, other_files = self._summarized(there)
        os.remove(records[0])
        os.remove(other_records[0])
        asked = []
        real = store_mod._record_gone
        monkeypatch.setattr(store_mod, "_record_gone", lambda record: asked.append(record) or real(record))
        assert store_mod.prune_summaries(records[1].parents[4]) == 1
        assert not files[0].exists() and other_files[0].is_file()
        assert all(str(record).startswith(str(records[1].parents[4])) for record in asked), asked


def test_the_skill_check_names_the_runs_variable():
    """The CLI names `chartbook run`'s variable itself, so that every command does not import the runner for it."""
    from chartbook import cli, run

    assert cli._RUN_DIR_ENV_VAR == run.RUN_DIR_ENV_VAR


class TestSnapshotPathWork:
    """A snapshot asks the path library nothing for each file: the cost of a file is its few questions of the disk.

    Found on a real pipeline on 2026-12-20: a snapshot of 18,000 files that
    changed nothing took 9.5 s, most of it ``Path.relative_to`` (which makes
    a path for each parent of a path to look for the folder among them) and
    ``os.path.realpath`` (which asks the disk about each part of a path),
    each a few times for every file. These counts are deterministic.
    """

    SIZES = (40, 160)

    def _count_second_snapshot(self, tmp_path: Path, files: int) -> Counter:
        import pathlib

        from chartbook import snapshot
        from tests.test_snapshot_asks_the_disk_little import _git, _pipeline

        store_dir = tmp_path / f"store_{files}"
        project = _pipeline(tmp_path / f"project_{files}", files)
        assert snapshot.make(project, store=FolderStore(store_dir)).made
        _git(project, "commit", "--quiet", "--allow-empty", "-m", "Again")
        _clear_caches()
        counts: Counter = Counter()
        real_relative_to, real_realpath = pathlib.PurePath.relative_to, os.path.realpath

        def relative_to(self, *a, **kw):
            counts["relative_to"] += 1
            return real_relative_to(self, *a, **kw)

        data = os.path.join(os.path.realpath(project), "_data")

        def realpath(path, *a, **kw):
            # Of the table's files: what else of the command asks (its settings, the store) is no part of it
            if os.fspath(path).startswith(data) or os.fspath(path).startswith(str(project / "_data")):
                counts["realpath"] += 1
            return real_realpath(path, *a, **kw)

        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("CHARTBOOK_STORE", str(store_dir))
            patch.setattr(pathlib.PurePath, "relative_to", relative_to)
            patch.setattr(os.path, "realpath", realpath)
            result = CliRunner().invoke(main, ["snapshot", "--as-is", "--project-dir", str(project)])
        assert result.exit_code == 0, result.output
        assert "Snapshot made, kept as an increment: " in result.output, result.output
        return counts

    def test_a_file_more_asks_nothing_more_of_the_path_library(self, tmp_path):
        small, large = (self._count_second_snapshot(tmp_path, files) for files in self.SIZES)
        more = self.SIZES[1] - self.SIZES[0]
        # On Windows each file is asked its real path (hashing.real_path): a real path there also says each name's case
        for what in ("relative_to",) if os.name == "nt" else ("relative_to", "realpath"):
            # Before, 14 more calls of relative_to for every file (617, then 2,297)
            # (a folder of files more is one realpath more: these days are in folders by month)
            assert large[what] - small[what] <= more * 0.1, f"{what}: {small[what]} then {large[what]}"


class TestTheGcLineByFolders:
    """The line `chartbook catalog build` and `chartbook snapshot` end with reads where no file is kept.

    Found on a real catalog on 2026-12-20: a catalog build that changed
    nothing took 23 s, 20 of them the line that says what `store gc` would
    clear, whose plan read where each of 650,000 files is kept to add up
    what removing a few snapshots frees. It adds up each removed snapshot's
    own bytes instead (lock._plan_by_folders), told by its record.
    """

    def test_the_plan_reads_no_file_list(self, large_catalog, monkeypatch):
        from chartbook import lock

        _, store_dir = large_catalog
        decoded: list[int] = []
        real_kept_files, real_mentioned = store_mod._kept_files, store_mod._mentioned

        def counting(real):
            def wrapped(stored, *a, **kw):
                decoded.append(len(stored.get("files") or []) if isinstance(stored, dict) else 0)
                return real(stored, *a, **kw)
            return wrapped

        _clear_caches()
        monkeypatch.setattr(store_mod, "_kept_files", counting(real_kept_files))
        monkeypatch.setattr(store_mod, "_mentioned", counting(real_mentioned))
        plain = lock.plan_gc(FolderStore(store_dir), keep_days=0, recent_seconds=0, looks=False)
        assert len(plain.snapshots_delete) == LARGE_CATALOG_PIPELINES * (LARGE_CATALOG_SNAPSHOTS - 1)
        assert decoded == [], f"the line's plan read where the files of {len(decoded)} parts are kept"
        monkeypatch.undo()
        # Each removed snapshot's own bytes. (They are held against the plan of every file in stores whose files are
        # there: tests/test_snapshot_asks_the_disk_little.py. These records list files that were never written, which
        # that plan, looking, holds back)
        assert plain.freed_bytes == sum(store_mod.read_kept_record(taken.path).own_bytes for taken, _ in plain.snapshots_delete) > 0

    def test_a_records_own_bytes_are_its_own_folders_files(self, large_catalog):
        _, store_dir = large_catalog
        _clear_caches()
        records = [record for record in FolderStore(store_dir).records() if record.readable]
        assert records
        for record in records:
            own = {
                file.location: file.size_bytes
                for asset in record.assets for file in asset.files
                if hashing.parts_below(file.location, record.folder) is not None
            }
            assert record.own_bytes == sum(own.values()) > 0, record.path

    def _two_versions(self, tmp_path):
        from chartbook import snapshot
        from tests.test_spotcheck_0_6_fixes import _git, _make_pipeline

        store = FolderStore(tmp_path / "store")
        alpha = _make_pipeline(tmp_path, pid="acme/alpha", files={"data.bin": b"A" * 50_000, "other.bin": b"O" * 7000})
        (alpha / "chartbook.toml").write_text(
            '[project]\nid = "acme/alpha"\n\n[files.data]\npath = "data.bin"\n\n[files.other]\npath = "other.bin"\n',
            encoding="utf-8", newline="\n",
        )
        _git(alpha, "add", ".")
        _git(alpha, "commit", "-m", "m")
        assert snapshot.make(alpha, store=store, complete=True, made_at="2026-01-01T00:00:00Z").made
        (alpha / "data.bin").write_bytes(b"A2" * 25_000)
        _git(alpha, "add", ".")
        _git(alpha, "commit", "-m", "v2")
        assert snapshot.make(alpha, store=store, complete=True, made_at="2026-02-01T00:00:00Z").made
        return store, tmp_path

    def test_an_object_of_a_snapshots_bytes_is_counted_once(self, tmp_path):
        """An object no pipeline owns, of the bytes an asset of a snapshot that goes holds, is that asset's: counted once, as the plan of every file counts it (found by review)."""
        from chartbook import lock

        store, scratch = self._two_versions(tmp_path)
        (scratch / "v1.bin").write_bytes(b"A" * 50_000)
        store.put(scratch / "v1.bin")
        _clear_caches()
        plain = lock.plan_gc(FolderStore(store.root), keep_days=0, recent_seconds=0, looks=False)
        _clear_caches()
        looked = lock.plan_gc(FolderStore(store.root), keep_days=0, recent_seconds=0)
        assert len(plain.snapshots_delete) == 1
        assert plain.freed_bytes == looked.freed_bytes - looked.unused_bytes

    def test_a_part_the_store_does_not_follow_counts_nothing(self, tmp_path):
        """A part whose files do not make its hash is no part of the record's (`_kept_files`, `_makes`): its files are not counted (found by review)."""
        from chartbook import lock

        store, _ = self._two_versions(tmp_path)
        _clear_caches()
        before = lock.plan_gc(FolderStore(store.root), keep_days=0, recent_seconds=0, looks=False).freed_bytes
        going = min((r for r in FolderStore(store.root).records() if r.readable), key=lambda r: r.made_at)
        document = json.loads(going.path.read_text(encoding="utf-8"))
        (other,) = [record for record in document["records"] if record.get("stored", {}).get("files", [{}])[0].get("path") == "other.bin"]
        other["stored"]["files"][0]["content_hash"] = "sha256:" + "0" * 64
        going.path.write_text(json.dumps(document), encoding="utf-8", newline="\n")
        _clear_caches()
        after = lock.plan_gc(FolderStore(store.root), keep_days=0, recent_seconds=0, looks=False).freed_bytes
        assert before - after == 7000


class TestGitIsAskedOnceAFolder:
    """A gc plan asks git of a folder once, however many gone lockfiles lead to it.

    A lockfile that is gone is looked for in the repository of the nearest
    folder above it that is there: many gone clones under one folder all
    lead to it, and the catalog's build asked git about it again for each
    (and again for each store), about 113 times on a real catalog.
    """

    @staticmethod
    def _gone_lockfiles(tmp_path: Path, store: FolderStore, count: int) -> None:
        from chartbook import lock
        from tests.test_gc_notes_branches import _pin_lockfile
        from tests.test_pre_release_0_6_0_audit_26 import _rates_twice

        first, _ = _rates_twice(tmp_path, store)
        for number in range(count):
            folder = tmp_path / "gone" / f"forecast_{number}"
            folder.mkdir(parents=True)
            _pin_lockfile(folder, "acme/rates", first)
            assert lock.note_this_machine(folder / lock.LOCK_FILE, lock.read_lock(folder), store)[0]
            import shutil

            shutil.rmtree(folder)

    @staticmethod
    def _tops_asked(store: FolderStore, monkeypatch) -> int:
        from chartbook import lock

        asked = Counter()
        real_run = subprocess.run

        def counting(command, *a, **kw):
            if command and command[0] == "git" and "--show-toplevel" in command:
                asked[command[2]] += 1
            return real_run(command, *a, **kw)

        monkeypatch.setattr(subprocess, "run", counting)
        try:
            lock.plan_gc(store, looks=False)
        finally:
            monkeypatch.setattr(subprocess, "run", real_run)
        return sum(asked.values())

    @pytest.mark.parametrize("count", [2, 6])
    def test_gone_lockfiles_under_one_folder_ask_git_once(self, tmp_path, monkeypatch, count):
        root = tmp_path.resolve()
        store = FolderStore(root / "store")
        monkeypatch.setenv("CHARTBOOK_STORE", str(store.root))
        self._gone_lockfiles(root, store, count)
        assert self._tops_asked(store, monkeypatch) <= 1

    def test_what_is_remembered_is_forgotten_after(self, tmp_path):
        folder = tmp_path.resolve() / "plain"
        folder.mkdir()
        with snap_mod.code_remembered():
            with pytest.raises(snap_mod.NotInARepository):
                snap_mod.code_of(folder)
            subprocess.run(["git", "init", "--quiet", "-b", "main"], cwd=folder, check=True)
            with pytest.raises(snap_mod.NotInARepository):
                snap_mod.code_of(folder)  # the answer of this plan
        (folder / "a.txt").write_text("a\n", encoding="utf-8", newline="\n")
        subprocess.run(["git", "add", "a.txt"], cwd=folder, check=True)
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "--quiet", "-m", "a"],
            cwd=folder, check=True,
        )
        assert snap_mod.code_of(folder).top == folder  # asked anew once it is closed


class TestComparingIndexesCopiesNothing:
    """`indexdiff.diff` reads two indexes as published without copying them: only what differs is copied.

    A catalog build compares each snapshot's index with the one before
    (620 times on a real catalog), and copying both whole each time was
    about half a second of a build that changes nothing.
    """

    class _NotToCopy:
        def __deepcopy__(self, memo):
            raise AssertionError("an index was copied to be compared")

        def __eq__(self, other):
            return isinstance(other, type(self))

        __hash__ = object.__hash__

    def _index(self, value, extra=None) -> dict:
        records = [
            {"kind": "Dataframe", "id": "acme/x:df", "columns": [{"name": "a", "big": value}],
             "location": {"kind": "path", "resolved_path": "/tmp/x", "value": "x"}, "links": [{"path": "/p", "to": "y"}]},
            {"kind": "Pipeline", "id": "acme/x", "big": value, "site_url": "file:///tmp/site",
             "location": {"kind": "path", "value": "/tmp/x"}, "dependencies": [{"location": {"kind": "path", "value": "/d"}}],
             "site_dir": {"resolved_path": "/s"}},
        ]
        return {"records": records + (extra or [])}

    def test_what_is_the_same_is_not_copied(self):
        from chartbook import indexdiff

        same = self._NotToCopy()
        found = indexdiff.diff(self._index(same), self._index(same, [{"kind": "Chart", "id": "acme/x:c"}]))
        assert [r["id"] for r in found.added] == ["acme/x:c"]
        assert not found.changed and not found.removed

    def test_what_it_gives_is_its_own(self):
        from chartbook import indexdiff

        before = self._index("v1")
        after = self._index("v1", [{"kind": "Chart", "id": "acme/x:c", "tags": ["t"]}])
        after["records"][0]["columns"][0]["big"] = "v2"
        found = indexdiff.diff(before, after)
        found.added[0]["tags"].append("changed")
        found.changed[0].fields["columns"][1][0]["big"] = "changed"
        assert after["records"][2]["tags"] == ["t"]
        assert after["records"][0]["columns"][0]["big"] == "v2"


class TestStoreInfoAndLsSpeed:
    """`chartbook store info` and `chartbook store ls` stay fast and frugal with disk/trust reads."""

    def test_store_info_and_ls_import_no_heavy_modules(self, speed_catalog, tmp_path):
        _, store_dir = speed_catalog
        env = _cli_env(tmp_path)
        env["CHARTBOOK_STORE"] = str(store_dir)
        for args in (["store", "info"], ["store", "ls"]):
            probe = (
                "import json, sys\n"
                "from chartbook.cli import main\n"
                f"try:\n"
                f"    main.main(args={args!r}, standalone_mode=False)\n"
                f"except SystemExit as e:\n"
                f"    assert e.code in (None, 0), f'exit {{e.code}}'\n"
                f"loaded = [m for m in {list(HEAVY_MODULES)!r} if m in sys.modules]\n"
                "print('__HEAVY__=' + json.dumps(loaded))\n"
            )
            proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, env=env, check=True)
            marker = [line for line in proc.stdout.splitlines() if line.startswith("__HEAVY__=")]
            assert marker and json.loads(marker[-1].split("=", 1)[1]) == [], f"{args} imported heavy modules: {marker}"

    def test_is_whole_asks_disk_once_per_file(self, tmp_path, monkeypatch):
        from chartbook.store import KeptFile, _is_whole

        snap_dir = tmp_path / "snapshots" / "acme+p" / "2026-01-01T120000Z_0123456789ab"
        snap_dir.mkdir(parents=True)
        target = snap_dir / "data.parquet"
        target.write_bytes(b"hello world")
        kf = KeptFile("data.parquet", "data.parquet", 11, "sha256:" + "0" * 64, target)

        calls = Counter()
        real_lstat, real_stat, real_listdir = os.lstat, os.stat, os.listdir

        def count_lstat(p, *a, **kw):
            if str(tmp_path) in os.fspath(p):
                calls["lstat"] += 1
            return real_lstat(p, *a, **kw)

        def count_stat(p, *a, **kw):
            if str(tmp_path) in os.fspath(p):
                calls["stat"] += 1
            return real_stat(p, *a, **kw)

        def count_listdir(p="."):
            if str(tmp_path) in os.fspath(p):
                calls["listdir"] += 1
            return real_listdir(p)

        monkeypatch.setattr(os, "lstat", count_lstat)
        monkeypatch.setattr(os, "stat", count_stat)
        monkeypatch.setattr(os, "listdir", count_listdir)
        assert _is_whole(kf, snap_dir.parent) is True
        assert calls["lstat"] == 1 and calls["stat"] == 0 and calls["listdir"] == 0, calls

    def test_read_trust_caches_unchanged_file(self, tmp_path, monkeypatch):
        from chartbook import config

        trust_file = tmp_path / "trust.toml"
        trust_file.write_text('[[repository]]\nurl = "https://github.com/acme/repo"\nlevel = "run"\n', encoding="utf-8")
        monkeypatch.setattr(config, "get_trust_path", lambda: trust_file)
        config._trust_cache.clear()

        opens = 0
        real_open = builtins.open

        def count_open(file, *a, **kw):
            nonlocal opens
            if os.fspath(file) == str(trust_file):
                opens += 1
            return real_open(file, *a, **kw)

        monkeypatch.setattr(builtins, "open", count_open)
        for _ in range(10):
            entries = config.read_trust()
            assert len(entries) == 1 and entries[0]["level"] == "run"
        assert opens == 1, f"Expected trust.toml to be opened once, got {opens}"

        # Modifying trust.toml invalidates the cache immediately
        trust_file.write_text(
            '[[repository]]\nurl = "https://github.com/acme/repo"\nlevel = "render"\n'
            '[[repository]]\nurl = "https://github.com/acme/other"\nlevel = "run"\n',
            encoding="utf-8",
        )
        entries = config.read_trust()
        assert len(entries) == 2 and opens == 2

    @pytest.mark.parametrize("args", [["store", "info"], ["store", "ls"]])
    def test_store_commands_meet_wall_clock_budget(self, speed_catalog, tmp_path, args):
        _, store_dir = speed_catalog
        env = _cli_env(tmp_path)
        env["CHARTBOOK_STORE"] = str(store_dir)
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
