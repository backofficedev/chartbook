"""End-to-end and unit tests for git-committed output locks (chartbook/lock/v4)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import audit, built, config, data, lock, rowhash, run as runner, snapshot, standins
from chartbook.cli import main
from chartbook.store import FolderStore
from tests.fixtures import answer


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return res.stdout


def _init_git(repo: Path) -> None:
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    (repo / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")


def _commit_all(repo: Path, msg: str = "commit") -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", msg)


def _write_standalone_repo(
    repo: Path,
    manifest: str,
    build_py: str,
    *,
    init_git: bool = True,
    commit: bool = True,
) -> Path:
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
    (repo / "build.py").write_text(build_py, encoding="utf-8", newline="\n")
    (repo / "README.md").write_text("# Test repo\n", encoding="utf-8", newline="\n")
    if init_git:
        _init_git(repo)
        if commit:
            _commit_all(repo, "initial")
        config.record_trust(repo, "run")
    return repo


def _py(script: str) -> str:
    exe = sys.executable.replace("\\", "\\\\")
    return f'\\"{exe}\\" {script}'


def test_standalone_auto_lock_zero_store_and_verify_cascade(tmp_path, monkeypatch):
    def _boom():
        raise AssertionError("default_store() must never be touched for output locks")

    monkeypatch.setattr("chartbook.store.default_store", _boom)

    repo = _write_standalone_repo(
        tmp_path / "crsp",
        manifest=f"""
[project]
id = "ftsfr/crsp_demo"
name = "CRSP Demo"

[scripts]
build = "{_py('build.py')}"

[dataframes.daily]
path = "./_data/daily.parquet"
date_col = "date"
""",
        build_py="""
from datetime import date
from pathlib import Path
import polars as pl

Path("_data").mkdir(exist_ok=True)
df = pl.DataFrame({
    "date": [date(2024, 1, 2), date(2024, 6, 3), date(2024, 12, 31)],
    "ret": [0.01, -0.02, 0.03],
})
df.write_parquet("_data/daily.parquet", compression="zstd")
""",
    )

    cli = CliRunner()
    res = cli.invoke(main, ["run", "--project-dir", str(repo)])
    assert res.exit_code == 0, res.output
    assert "Locked 1 output in chartbook.lock:" in res.output

    lock_path = repo / "chartbook.lock"
    doc = json.loads(lock_path.read_text(encoding="utf-8"))
    assert doc["schema"] == "chartbook/lock/v4"
    assert "inputs" not in doc
    assert "outputs" in doc
    assert len(doc["outputs"]["records"]) == 1
    rec = doc["outputs"]["records"][0]
    assert "files" not in rec
    assert rec["column_kinds"] == {"date": "timestamp", "ret": "float"}
    assert rec["date_col"] == "date"
    assert rec["as_of"] == "2024-12-31"
    assert rec["row_count"] == 3
    assert "2024-01-02/2024-12-31" in rec["rows"]

    # No store root note written for standalone pipeline
    from chartbook.config import get_cache_path

    store_roots = get_cache_path().parent / "store" / "_chartbook" / "roots"
    assert not store_roots.exists() or not list(store_roots.iterdir())

    # Exact match on second run
    res2 = cli.invoke(main, ["run", "--project-dir", str(repo)])
    assert res2.exit_code == 0, res2.output
    assert "1 output matches chartbook.lock." in res2.output

    # Same rows, different compression/order -> MATCH
    pl.DataFrame({
        "ret": [0.03, 0.01, -0.02],
        "date": [date(2024, 12, 31), date(2024, 1, 2), date(2024, 6, 3)],
    }).write_parquet(repo / "_data/daily.parquet", compression="snappy")
    ver_match = lock.verify_outputs(repo)
    assert ver_match.ok
    assert ver_match.checks[0].status == "MATCH"
    assert not lock.verify_outputs(repo, strict_bytes=True).ok

    # Appended newer row -> APPENDED (passes default, fails --strict-dates)
    pl.DataFrame({
        "date": [date(2024, 1, 2), date(2024, 6, 3), date(2024, 12, 31), date(2025, 1, 15)],
        "ret": [0.01, -0.02, 0.03, 0.04],
    }).write_parquet(repo / "_data/daily.parquet", compression="snappy")
    ver_app = lock.verify_outputs(repo)
    assert ver_app.ok
    assert ver_app.checks[0].status == "APPENDED"
    assert ver_app.checks[0].newer == 1
    assert ver_app.checks[0].actual_as_of == "2025-01-15"
    assert not lock.verify_outputs(repo, strict_dates=True).ok
    assert cli.invoke(main, ["lock", "--check", "--strict-dates", "--project-dir", str(repo)]).exit_code == 1
    assert cli.invoke(main, ["lock", "outputs", "--check", "--project-dir", str(repo)]).exit_code == 0

    # Historical revision -> MISMATCH (plain run exits 0 with warning; --frozen / --check exit 1)
    (repo / "build.py").write_text("""
from datetime import date
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({
    "date": [date(2024, 1, 2), date(2024, 6, 3), date(2024, 12, 31)],
    "ret": [0.01, -0.99, 0.03],
}).write_parquet("_data/daily.parquet", compression="zstd")
""", encoding="utf-8", newline="\n")
    res_mis = cli.invoke(main, ["run", "--project-dir", str(repo)])
    assert res_mis.exit_code == 0, res_mis.output
    assert "Warning: The output does not match chartbook.lock:" in res_mis.output
    assert "some rows between 2024-01-02 and 2024-12-31 differ" in res_mis.output

    res_froz = cli.invoke(main, ["run", "--frozen", "--project-dir", str(repo)])
    assert res_froz.exit_code == 1
    assert cli.invoke(main, ["lock", "--check", "--project-dir", str(repo)]).exit_code == 1
    assert cli.invoke(main, ["lock", "outputs", "--check", "--project-dir", str(repo)]).exit_code == 1


def test_column_kinds_fast_fail_all_null_list_and_not_hashed(tmp_path):
    repo = _write_standalone_repo(
        tmp_path / "schema_cases",
        manifest=f"""
[project]
id = "ftsfr/schema_cases"

[scripts]
build = "{_py('build.py')}"

[dataframes.tbl]
path = "./_data/tbl.parquet"

[dataframes.wide]
path = "./_data/wide.parquet"
""",
        build_py="""
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({
    "id": [1, 2],
    "val": [1.5, 2.5],
    "empty_col": pl.Series("empty_col", [None, None], dtype=pl.Float64),
}).write_parquet("_data/tbl.parquet", compression="zstd")
pl.DataFrame({f"c{i}": [i] for i in range(260)}).write_parquet("_data/wide.parquet", compression="zstd")
""",
    )
    assert CliRunner().invoke(main, ["run", "--project-dir", str(repo)]).exit_code == 0

    # All-null column written as String instead of Float64 still matches via rowhash
    pl.DataFrame({
        "id": [1, 2],
        "val": [1.5, 2.5],
        "empty_col": pl.Series("empty_col", [None, None], dtype=pl.String),
    }).write_parquet(repo / "_data/tbl.parquet", compression="snappy")
    # Wide (>256 cols) with different bytes -> UNVERIFIABLE
    pl.DataFrame({f"c{i}": [i] for i in range(260)}).write_parquet(repo / "_data/wide.parquet", compression="snappy")
    ver = lock.verify_outputs(repo)
    by_name = {c.name: c for c in ver.checks}
    assert by_name["tbl"].status == "MATCH"
    assert by_name["wide"].status == "UNVERIFIABLE"

    # Missing/extra column fast-fails with clear names
    pl.DataFrame({
        "id": [1, 2],
        "val_renamed": [1.5, 2.5],
        "empty_col": [None, None],
    }).write_parquet(repo / "_data/tbl.parquet", compression="snappy")
    chk_col = {c.name: c for c in lock.verify_outputs(repo).checks}["tbl"]
    assert chk_col.status == "MISMATCH"
    assert "missing column 'val'" in chk_col.detail
    assert "extra column 'val_renamed'" in chk_col.detail

    # Type change surfaced post-mismatch
    pl.DataFrame({
        "id": [1.0, 2.0],
        "val": [1.5, 2.5],
        "empty_col": [None, None],
    }).write_parquet(repo / "_data/tbl.parquet", compression="snappy")
    chk_type = {c.name: c for c in lock.verify_outputs(repo).checks}["tbl"]
    assert chk_type.status == "MISMATCH"
    assert "column 'id' is float, expected int" in chk_type.detail

    # Existing column changed to unsupported List type -> MISMATCH (not UNVERIFIABLE)
    pl.DataFrame({
        "id": [[1], [2]],
        "val": [1.5, 2.5],
        "empty_col": [None, None],
    }).write_parquet(repo / "_data/tbl.parquet", compression="snappy")
    chk_list = {c.name: c for c in lock.verify_outputs(repo).checks}["tbl"]
    assert chk_list.status == "MISMATCH"
    assert "unsupported type" in chk_list.detail


def test_zero_row_tables_and_hive_directory_no_files_array(tmp_path):
    repo = _write_standalone_repo(
        tmp_path / "zeros",
        manifest=f"""
[project]
id = "ftsfr/zeros"

[scripts]
build = "{_py('build.py')}"

[dataframes.undated_empty]
path = "./_data/undated_empty.parquet"

[dataframes.dated_empty]
path = "./_data/dated_empty.parquet"
date_col = "date"

[dataframes.nonempty]
path = "./_data/nonempty.parquet"

[dataframes.partitioned]
path = "./_data/parts"
""",
        build_py="""
from datetime import date
from pathlib import Path
import polars as pl
Path("_data/parts/year=2024").mkdir(parents=True, exist_ok=True)
pl.DataFrame({"x": pl.Series([], dtype=pl.Int64)}).write_parquet("_data/undated_empty.parquet", compression="zstd")
pl.DataFrame({"date": pl.Series([], dtype=pl.Date), "x": pl.Series([], dtype=pl.Int64)}).write_parquet("_data/dated_empty.parquet", compression="zstd")
pl.DataFrame({"x": [1, 2]}).write_parquet("_data/nonempty.parquet", compression="zstd")
pl.DataFrame({"x": [10]}).write_parquet("_data/parts/year=2024/part-0.parquet", compression="zstd")
""",
    )
    assert CliRunner().invoke(main, ["run", "--project-dir", str(repo)]).exit_code == 0
    doc = json.loads((repo / "chartbook.lock").read_text(encoding="utf-8"))
    for rec in doc["outputs"]["records"]:
        assert "files" not in rec

    # Rewrite with different bytes (pyarrow metadata/compression differs from polars) & empty nonempty
    pl.DataFrame({"x": pl.Series([], dtype=pl.Int64)}).write_parquet(
        repo / "_data/undated_empty.parquet", compression="uncompressed", use_pyarrow=True
    )
    pl.DataFrame({"date": pl.Series([], dtype=pl.Date), "x": pl.Series([], dtype=pl.Int64)}).write_parquet(
        repo / "_data/dated_empty.parquet", compression="uncompressed", use_pyarrow=True
    )
    pl.DataFrame({"x": pl.Series([], dtype=pl.Int64)}).write_parquet(repo / "_data/nonempty.parquet", compression="snappy")
    by_name = {c.name: c for c in lock.verify_outputs(repo).checks}
    assert by_name["undated_empty"].status == "MATCH"
    assert by_name["dated_empty"].status == "UNVERIFIABLE"
    assert by_name["nonempty"].status == "MISMATCH"


def test_fork_safe_local_identity_and_no_local_data_load_slicing(tmp_path):
    repo = _write_standalone_repo(
        tmp_path / "original_repo",
        manifest=f"""
[project]
name = "Forkable"

[scripts]
build = "{_py('build.py')}"

[dataframes.raw]
path = "./_data/raw.parquet"
date_col = "date"
""",
        build_py="""
from datetime import date
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({
    "date": [date(2024, 1, 1), date(2024, 6, 1)],
    "v": [1, 2],
}).write_parquet("_data/raw.parquet")
""",
    )
    assert CliRunner().invoke(main, ["run", "--project-dir", str(repo)]).exit_code == 0
    original_lock = (repo / "chartbook.lock").read_text(encoding="utf-8")

    # Simulate fork/ZIP clone (different folder name => different derived pipeline ID)
    fork = tmp_path / "alice_fork_main"
    fork.mkdir()
    for name in ("chartbook.toml", "build.py", "README.md", "chartbook.lock"):
        (fork / name).write_text((repo / name).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    (fork / "_data").mkdir()
    pl.DataFrame({
        "date": [date(2024, 1, 1), date(2024, 6, 1), date(2024, 12, 1)],
        "v": [1, 2, 3],
    }).write_parquet(fork / "_data/raw.parquet", compression="snappy")

    ver = lock.verify_outputs(fork)
    assert ver.ok
    assert ver.checks[0].status == "APPENDED"
    assert (fork / "chartbook.lock").read_text(encoding="utf-8") == original_lock

    # Local data.load() never silently slices to chartbook.lock outputs.as_of
    loaded = data.load("raw", project_dir=fork, format="polars_eager")
    assert len(loaded) == 3
    assert data.as_of("raw", project_dir=fork) is None


def test_transitive_depends_on_sample_drift_and_cycle_safety(tmp_path):
    repo = _write_standalone_repo(
        tmp_path / "drift_repo",
        manifest=f"""
[project]
id = "ftsfr/drift"

[scripts]
build = "{_py('build.py')}"

[dataframes.raw_crsp]
path = "./_data/raw_crsp.parquet"
date_col = "date"

[dataframes.mid]
path = "./_data/mid.parquet"
depends_on = ["dataframe/raw_crsp"]

[dataframes.summary_stats]
path = "./_data/summary_stats.parquet"
depends_on = ["dataframe/mid"]
""",
        build_py="""
from datetime import date
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({"date": [date(2024, 1, 1), date(2024, 12, 31)], "x": [1.0, 2.0]}).write_parquet("_data/raw_crsp.parquet")
pl.DataFrame({"mean_x": [1.5]}).write_parquet("_data/mid.parquet")
pl.DataFrame({"total_mean": [1.5]}).write_parquet("_data/summary_stats.parquet")
""",
    )
    assert CliRunner().invoke(main, ["run", "--project-dir", str(repo)]).exit_code == 0

    pl.DataFrame({"date": [date(2024, 1, 1), date(2024, 12, 31), date(2025, 2, 1)], "x": [1.0, 2.0, 3.0]}).write_parquet(repo / "_data/raw_crsp.parquet")
    pl.DataFrame({"mean_x": [2.0]}).write_parquet(repo / "_data/mid.parquet")
    pl.DataFrame({"total_mean": [2.0]}).write_parquet(repo / "_data/summary_stats.parquet")

    ver = lock.verify_outputs(repo)
    assert not ver.ok
    by_name = {c.name: c for c in ver.checks}
    assert by_name["raw_crsp"].status == "APPENDED"
    assert by_name["summary_stats"].status == "MISMATCH"
    assert by_name["summary_stats"].drift_source == "raw_crsp"
    assert by_name["summary_stats"].drift_newer == 1
    msg = lock.format_output_check(by_name["summary_stats"])
    assert "as raw_crsp, which it reads" in msg
    assert "after 2024-12-31" in msg


def test_lock_outputs_mixed_prompt_no_churn_date_col_upgrade_partial_clear(tmp_path):
    repo = _write_standalone_repo(
        tmp_path / "ops",
        manifest=f"""
[project]
id = "ftsfr/ops"

[scripts]
build = "{_py('build.py')}"

[dataframes.a]
path = "./_data/a.parquet"

[dataframes.b]
path = "./_data/b.parquet"
""",
        build_py="""
from datetime import date
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({"date": [date(2024, 1, 1), date(2024, 6, 1)], "x": [1, 2]}).write_parquet("_data/a.parquet", compression="zstd")
pl.DataFrame({"y": [10, 20]}).write_parquet("_data/b.parquet", compression="zstd")
""",
    )
    cli = CliRunner()
    assert cli.invoke(main, ["run", "--project-dir", str(repo)]).exit_code == 0
    a_hash_before = lock.read_lock(repo).outputs[("dataframe", "a")]["content_hash"]

    # Cross-OS no-churn: rewrite a with different bytes, same rows -> unchanged
    pl.DataFrame({"date": [date(2024, 1, 1), date(2024, 6, 1)], "x": [1, 2]}).write_parquet(repo / "_data/a.parquet", compression="snappy")
    rep_same = lock.lock_outputs(repo, update=True, as_is=True)
    assert rep_same.up_to_date
    assert not rep_same.written
    assert lock.read_lock(repo).outputs[("dataframe", "a")]["content_hash"] == a_hash_before

    # Modify b AND add new c AND add date_col to a (metadata-change bypass)
    (repo / "chartbook.toml").write_text(f"""
[project]
id = "ftsfr/ops"

[scripts]
build = "{_py('build.py')}"

[dataframes.a]
path = "./_data/a.parquet"
date_col = "date"

[dataframes.b]
path = "./_data/b.parquet"

[dataframes.c]
path = "./_data/c.parquet"
""", encoding="utf-8", newline="\n")
    pl.DataFrame({"y": [10, 99]}).write_parquet(repo / "_data/b.parquet")
    pl.DataFrame({"z": [1]}).write_parquet(repo / "_data/c.parquet")

    # Without --update (non-TTY): newly added c IS written; existing a & b stay untouched
    res_new = cli.invoke(main, ["lock", "outputs", "--as-is", "--project-dir", str(repo)])
    assert res_new.exit_code == 0, res_new.output
    lk = lock.read_lock(repo)
    assert ("dataframe", "c") in lk.outputs
    assert "date_col" not in lk.outputs[("dataframe", "a")]
    assert "They stay locked as they were." in res_new.output

    # With --update/-y: date_col upgrade on a and new rows on b are applied
    res_upd = cli.invoke(main, ["lock", "outputs", "-y", "--as-is", "--project-dir", str(repo)])
    assert res_upd.exit_code == 0, res_upd.output
    lk2 = lock.read_lock(repo)
    assert lk2.outputs[("dataframe", "a")]["date_col"] == "date"
    assert lk2.outputs[("dataframe", "a")]["as_of"] == "2024-06-01"

    # Partial build (--as-is with missing file) preserves existing lock
    (repo / "_data/b.parquet").unlink()
    res_part = cli.invoke(main, ["lock", "outputs", "-y", "--as-is", "--project-dir", str(repo)])
    assert res_part.exit_code == 0, res_part.output
    assert ("dataframe", "b") in lock.read_lock(repo).outputs

    # Clear one output lock, then clear all -> removes chartbook.lock
    assert cli.invoke(main, ["lock", "outputs", "--clear", "c", "--project-dir", str(repo)]).exit_code == 0
    assert ("dataframe", "c") not in lock.read_lock(repo).outputs
    assert cli.invoke(main, ["lock", "outputs", "--clear", "--project-dir", str(repo)]).exit_code == 0
    assert not (repo / "chartbook.lock").exists()


def test_built_snapshot_links_and_policy_enforcement(tmp_path):
    store_dir = tmp_path / "store"
    store = FolderStore(store_dir)
    repo = _write_standalone_repo(
        tmp_path / "snap_repo",
        manifest=f"""
[project]
id = "ftsfr/snap_repo"

[scripts]
build = "{_py('build.py')}"

[dataframes.x]
path = "./_data/x.parquet"
""",
        build_py="""
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({"x": [1, 2, 3]}).write_parquet("_data/x.parquet")
""",
    )
    cli = CliRunner()
    # Standalone run creates chartbook.lock with outputs only; built.py omits it!
    res = cli.invoke(main, ["run", "--project-dir", str(repo)])
    assert res.exit_code == 0, res.output
    assert "chartbook.lock" not in (built.source_files(repo) or {})
    _commit_all(repo, "commit output lock")
    # Snapshot succeeds cleanly (no chartbook.lock (new) refusal!)
    made = snapshot.make(repo, store=store, built_by_run=True)
    assert made.snapshot is not None

    # Clearing output lock does not trigger chartbook.lock (gone) in built.py
    assert cli.invoke(main, ["lock", "outputs", "--clear", "--project-dir", str(repo)]).exit_code == 0
    note = built.read(repo)
    assert note is not None
    of_source, of_out = built._differences(repo, note)
    assert of_source == []
    assert of_out == []

    # Policy require_outputs = true overrides lock_outputs = false in run --check, audit, snapshot
    (repo / "chartbook.toml").write_text(f"""
[project]
id = "ftsfr/snap_repo"
lock_outputs = false

[scripts]
build = "{_py('build.py')}"

[policy.locks]
require_outputs = true

[dataframes.x]
path = "./_data/x.parquet"

[dataframes.ephemeral]
path = "./_data/eph.parquet"
lock_output = false
""", encoding="utf-8", newline="\n")
    (repo / "_data/eph.parquet").write_bytes(b"")
    pl.DataFrame({"e": [1]}).write_parquet(repo / "_data/eph.parquet")
    _commit_all(repo, "require outputs")
    assert cli.invoke(main, ["run", "--check", "--project-dir", str(repo)]).exit_code == 1
    aud_res = cli.invoke(main, ["audit", "--json", "--project-dir", str(repo)])
    assert aud_res.exit_code == 1
    aud_json = answer(aud_res)
    assert aud_json["passed"] is False
    assert aud_json["outputs_check"]["passed"] is False
    with pytest.raises(snapshot.SnapshotError, match="require_outputs"):
        snapshot.make(repo, store=store)

    # Active chartbook.links.toml hard-refuses lock outputs even with --as-is
    (repo / "chartbook.links.toml").write_text('x = "../other"\n', encoding="utf-8", newline="\n")
    rep_link = lock.lock_outputs(repo, as_is=True)
    assert "chartbook.links.toml" in rep_link.refused
    (repo / "chartbook.links.toml").unlink()

    # Stale source edit refuses lock outputs without --as-is
    (repo / "build.py").write_text((repo / "build.py").read_text(encoding="utf-8") + "\n# edit\n", encoding="utf-8", newline="\n")
    rep_stale = lock.lock_outputs(repo, as_is=False)
    assert "--as-is" in rep_stale.refused


def test_run_flags_frozen_snapshot_no_output_lock_and_pin_redirect(tmp_path):
    store = FolderStore(tmp_path / "store")
    repo = _write_standalone_repo(
        tmp_path / "flags_repo",
        manifest=f"""
[project]
id = "ftsfr/flags_repo"

[scripts]
build = "{_py('build.py')}"
test = "{_py('noop.py')}"

[dataframes.d]
path = "./_data/d.parquet"

[dataframes.opt_out]
path = "./_data/opt.parquet"
lock_output = false
""",
        build_py="""
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({"a": [1, 2]}).write_parquet("_data/d.parquet")
pl.DataFrame({"b": [3, 4]}).write_parquet("_data/opt.parquet")
""",
    )
    (repo / "noop.py").write_text("print('ok')\n", encoding="utf-8", newline="\n")
    _commit_all(repo, "add noop")
    cli = CliRunner()

    # Non-build script skips output locking
    assert cli.invoke(main, ["run", "test", "--project-dir", str(repo)]).exit_code == 0
    assert not (repo / "chartbook.lock").exists()

    # --no-output-lock skips auto-lock and prints tip
    res_no = cli.invoke(main, ["run", "--no-output-lock", "--project-dir", str(repo)])
    assert res_no.exit_code == 0, res_no.output
    assert not (repo / "chartbook.lock").exists()
    assert "chartbook lock outputs" in res_no.output

    # --frozen fails pre-build when verifiable output is unlocked
    res_froz_pre = cli.invoke(main, ["run", "--frozen", "--project-dir", str(repo)])
    assert res_froz_pre.exit_code == 1
    assert " not locked: " in res_froz_pre.output and "--frozen locks nothing." in res_froz_pre.output
    # A fresh clone has no run for `lock outputs --update` to go by: the command it names has to work there
    from chartbook.run import in_its_folder

    there = in_its_folder(repo)
    assert f"To put it right, and then commit chartbook.lock:\n  chartbook run{there}\n" in res_froz_pre.output

    # --snapshot skips auto-locking
    res_snap = cli.invoke(main, ["run", "--snapshot", "--project-dir", str(repo)])
    assert res_snap.exit_code == 0, res_snap.output
    assert not (repo / "chartbook.lock").exists()

    # Lock outputs; opt_out is exempt; --frozen now passes
    assert cli.invoke(main, ["lock", "outputs", "--project-dir", str(repo)]).exit_code == 0
    assert ("dataframe", "opt_out") not in lock.read_lock(repo).outputs
    _commit_all(repo, "commit lock")
    assert cli.invoke(main, ["run", "--frozen", "--project-dir", str(repo)]).exit_code == 0

    # A lock that no output has any more: the two commands it names, run in turn, put it right
    path = repo / "chartbook.toml"
    path.write_text(path.read_text(encoding="utf-8").replace('[dataframes.d]\npath = "./_data/d.parquet"\n', ""), encoding="utf-8")
    _commit_all(repo, "d is gone")
    orphan = cli.invoke(main, ["run", "--frozen", "--project-dir", str(repo)])
    assert orphan.exit_code == 1
    assert f":\n  chartbook run{there}\n  chartbook lock outputs --update{there}\n" in orphan.output, orphan.output
    assert cli.invoke(main, ["run", "--project-dir", str(repo)]).exit_code == 0
    updated = cli.invoke(main, ["lock", "outputs", "--update", "--project-dir", str(repo)], input="y\n")
    assert updated.exit_code == 0, updated.output
    _commit_all(repo, "commit lock again")
    assert cli.invoke(main, ["run", "--frozen", "--project-dir", str(repo)]).exit_code == 0

    # `chartbook pin` redirects cleanly
    redir = cli.invoke(main, ["pin", "--check"])
    assert redir.exit_code == 2
    assert "chartbook lock --check" in redir.output


def test_rows_fields_cache_distinguishes_csv_and_tsv(tmp_path):
    csv_file = tmp_path / "same.csv"
    tsv_file = tmp_path / "same.tsv"
    payload = b"a,b\n1,2\n"
    csv_file.write_bytes(payload)
    tsv_file.write_bytes(payload)
    ch = "sha256:identicalbytesfortest"

    csv_fields = rowhash.fields_of(rowhash.Table(csv_file), content_hash=ch)
    tsv_fields = rowhash.fields_of(rowhash.Table(tsv_file), content_hash=ch)
    assert csv_fields != tsv_fields
    assert csv_fields["rows"]["all"] != tsv_fields["rows"]["all"]


def test_rows_fields_cache_respects_disk_cache_clear(tmp_path, monkeypatch):
    import shutil
    from chartbook.config import get_cache_path

    path = tmp_path / "sample.parquet"
    pl.DataFrame({"x": [1, 2, 3]}).write_parquet(path)
    ch = "sha256:diskcachecleartest"

    first = rowhash.fields_of(rowhash.Table(path), content_hash=ch)
    cache_dir = get_cache_path() / "rows" / "fields"
    assert cache_dir.exists()
    shutil.rmtree(cache_dir, ignore_errors=True)

    calls = 0
    real_hash_rows = rowhash.hash_rows

    def counting_hash_rows(*args, **kwargs):
        nonlocal calls
        calls += 1
        return real_hash_rows(*args, **kwargs)

    monkeypatch.setattr(rowhash, "hash_rows", counting_hash_rows)
    second = rowhash.fields_of(rowhash.Table(path), content_hash=ch)
    assert second == first
    assert calls == 1

    third = rowhash.fields_of(rowhash.Table(path), content_hash=ch)
    assert third == first
    assert calls == 1


def test_lock_inputs_preserves_outputs_and_gc_ignores_outputs(tmp_path):
    store = FolderStore(tmp_path / "store")
    up = _write_standalone_repo(
        tmp_path / "up",
        manifest=f"""
[project]
id = "ftsfr/up"

[scripts]
build = "{_py('build.py')}"

[dataframes.u]
path = "./_data/u.parquet"
""",
        build_py="""
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({"u": [1, 2]}).write_parquet("_data/u.parquet")
""",
    )
    assert CliRunner().invoke(main, ["run", "--project-dir", str(up)]).exit_code == 0
    _commit_all(up, "lock up")
    snapshot.make(up, store=store, built_by_run=True)

    down = _write_standalone_repo(
        tmp_path / "down",
        manifest=f"""
[project]
id = "ftsfr/down"

[dependencies]
up = {{ path = "../up" }}

[scripts]
build = "{_py('build.py')}"

[dataframes.d]
path = "./_data/d.parquet"
""",
        build_py="""
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({"d": [10, 20]}).write_parquet("_data/d.parquet")
""",
    )
    # Run locks both inputs and outputs
    rep = runner.run(down, store=store)
    assert rep.exit_code == 0, rep.reason
    lk = lock.read_lock(down)
    assert lk.has_inputs and lk.has_outputs
    assert ("dataframe", "d") in lk.outputs

    # Re-running lock.pin / inputs preserves outputs verbatim
    out_before = dict(lk.outputs)
    lock.pin(down, store=store)
    assert lock.read_lock(down).outputs == out_before

    # Clearing outputs preserves inputs
    lock.clear_outputs(down)
    lk_after = lock.read_lock(down)
    assert lk_after is not None and lk_after.has_inputs and not lk_after.has_outputs

    # Lock.hashes() reads inputs only
    out_only = lock.Lock(
        root="x/y",
        outputs={("dataframe", "d"): {"content_hash": "sha256:deadbeef"}},
    )
    assert out_only.hashes() == set()
    assert out_only.snapshots() == set()


def test_audit_regression_fixes(tmp_path):
    # 1. built._lock_inputs_digest() matches across v3 -> v4 upgrade with identical inputs
    v3_doc = {
        "schema": "chartbook/lock/v3",
        "records": [
            {"kind": "Pipeline", "id": "a/b", "dependencies": [{"id": "u/p", "via": "path"}]},
            {"kind": "Dataframe", "id": "u/p:t", "content_hash": "sha256:11"},
        ],
    }
    v4_doc = {
        "schema": "chartbook/lock/v4",
        "inputs": {
            "dependencies": [{"id": "u/p", "via": "path"}],
            "records": [{"kind": "Dataframe", "id": "u/p:t", "content_hash": "sha256:11"}],
        },
        "outputs": {"records": [{"ref": {"kind": "dataframe", "name": "x"}, "content_hash": "sha256:22"}]},
    }
    p3 = tmp_path / "v3.lock"
    p4 = tmp_path / "v4.lock"
    p3.write_text(json.dumps(v3_doc), encoding="utf-8", newline="\n")
    p4.write_text(json.dumps(v4_doc), encoding="utf-8", newline="\n")
    assert built._lock_inputs_digest(p3) == built._lock_inputs_digest(p4)

    # Corrupt v4 inputs falls back to full-file hash (never None)
    corrupt = tmp_path / "corrupt.lock"
    corrupt.write_text(json.dumps({"schema": "chartbook/lock/v4", "inputs": []}), encoding="utf-8", newline="\n")
    assert built._lock_inputs_digest(corrupt) == built._hash(corrupt)

    # Nested chartbook.lock uses full-file hash when is_root_lock=False
    sub = tmp_path / "sub"
    sub.mkdir()
    nested_lock = sub / "chartbook.lock"
    nested_lock.write_text(json.dumps(v4_doc), encoding="utf-8", newline="\n")
    assert built._as_it_is(nested_lock, is_root_lock=False)["hash"] == built._hash(nested_lock)

    # 2. [project] lock_outputs = false still auto-locks per-asset lock_output = true
    repo = _write_standalone_repo(
        tmp_path / "override",
        manifest=f"""
[project]
id = "ftsfr/override"
lock_outputs = false

[scripts]
build = "{_py('build.py')}"

[dataframes.opted_in]
path = "./_data/in.parquet"
lock_output = true

[dataframes.skipped]
path = "./_data/out.parquet"
""",
        build_py="""
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({"a": [1]}).write_parquet("_data/in.parquet")
pl.DataFrame({"b": [2]}).write_parquet("_data/out.parquet")
""",
    )
    cli = CliRunner()
    res = cli.invoke(main, ["run", "--project-dir", str(repo)])
    assert res.exit_code == 0, res.output
    lk = lock.read_lock(repo)
    assert ("dataframe", "opted_in") in lk.outputs
    assert ("dataframe", "skipped") not in lk.outputs

    # 3. Switching lock_output = true <-> "bytes" on identical bytes updates chartbook.lock
    _commit_all(repo, "commit override")
    (repo / "chartbook.toml").write_text(
        (repo / "chartbook.toml").read_text(encoding="utf-8").replace("lock_output = true", 'lock_output = "bytes"'),
        encoding="utf-8",
        newline="\n",
    )
    res_bytes = cli.invoke(main, ["lock", "outputs", "--as-is", "--update", "--project-dir", str(repo)])
    assert res_bytes.exit_code == 0, res_bytes.output
    rec_bytes = lock.read_lock(repo).outputs[("dataframe", "opted_in")]
    assert "rows" not in rec_bytes and "column_kinds" not in rec_bytes

    (repo / "chartbook.toml").write_text(
        (repo / "chartbook.toml").read_text(encoding="utf-8").replace('lock_output = "bytes"', "lock_output = true"),
        encoding="utf-8",
        newline="\n",
    )
    res_rows = cli.invoke(main, ["lock", "outputs", "--as-is", "--update", "--project-dir", str(repo)])
    assert res_rows.exit_code == 0, res_rows.output
    rec_rows = lock.read_lock(repo).outputs[("dataframe", "opted_in")]
    assert "rows" in rec_rows and "column_kinds" in rec_rows

    # 4. dataframes.*.lock_output = 1 is rejected (not treated as True)
    bad_toml = tmp_path / "bad_int"
    bad_toml.mkdir()
    (bad_toml / "chartbook.toml").write_text(
        '[project]\nid = "ftsfr/bad"\n[dataframes.x]\npath = "./x.parquet"\nlock_output = 1\n',
        encoding="utf-8",
        newline="\n",
    )
    res_bad = cli.invoke(main, ["run", "--check", "--project-dir", str(bad_toml)])
    assert res_bad.exit_code != 0
    assert "lock_output" in res_bad.output


def test_final_audit_h1_h2_h3_h4_m1_m2_m3_l2_l4(tmp_path, monkeypatch):
    cli = CliRunner()

    # H1: --strict-bytes on unchanged row-hashed dataframe reports up to date (no phantom change)
    repo = _write_standalone_repo(
        tmp_path / "h123",
        manifest=f"""
[project]
id = "ftsfr/h123"

[scripts]
build = "{_py('build.py')}"

[dataframes.d]
path = "./_data/d.parquet"
date_col = "date"

[dataframes.b]
path = "./_data/b.parquet"
date_col = "date"
lock_output = "bytes"
""",
        build_py="""
from datetime import date
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({"date": [date(2024, 1, 1)], "v": [1.0]}).write_parquet("_data/d.parquet")
pl.DataFrame({"date": [date(2024, 1, 1)], "v": [2.0]}).write_parquet("_data/b.parquet")
""",
    )
    assert cli.invoke(main, ["run", "--project-dir", str(repo)]).exit_code == 0
    _commit_all(repo, "commit locks")
    res_sb = cli.invoke(main, ["lock", "outputs", "--strict-bytes", "--project-dir", str(repo)])
    assert res_sb.exit_code == 0, res_sb.output
    assert "are up to date" in res_sb.output

    # H2: date_col + lock_output = "bytes" does NOT trigger false date_col_drift in run --check
    res_chk = cli.invoke(main, ["run", "--check", "--project-dir", str(repo)])
    assert res_chk.exit_code == 0, res_chk.output

    # H3: [policy.locks] require_outputs = true fails lock --check and lock outputs --check on unlocked output
    pol_repo = _write_standalone_repo(
        tmp_path / "h3_pol",
        manifest=f"""
[project]
id = "ftsfr/h3_pol"

[policy.locks]
require_outputs = true

[scripts]
build = "{_py('build.py')}"

[dataframes.d]
path = "./_data/d.parquet"
""",
        build_py="""
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({"x": [1]}).write_parquet("_data/d.parquet")
""",
    )
    assert cli.invoke(main, ["lock", "--check", "--project-dir", str(pol_repo)]).exit_code == 1
    assert cli.invoke(main, ["lock", "outputs", "--check", "--project-dir", str(pol_repo)]).exit_code == 1

    # L2: lock outputs --clear when nothing is locked says "No output locks"
    res_clr = cli.invoke(main, ["lock", "outputs", "--clear", "--project-dir", str(pol_repo)])
    assert res_clr.exit_code == 0 and "No output locks" in res_clr.output

    # L4: chartbook pin redirect preserves --project-dir and mentions run --frozen
    res_pin = cli.invoke(main, ["pin", "--frozen", "--project-dir", str(repo)])
    assert res_pin.exit_code == 2
    assert "--project-dir" in res_pin.output and "chartbook run --frozen" in res_pin.output

    # M3: read_lock rejects "inputs": null, "outputs": null, and malformed rows
    bad_lock = tmp_path / "bad_v4.lock"
    for payload in (
        {"schema": "chartbook/lock/v4", "root": "a/b", "inputs": None},
        {"schema": "chartbook/lock/v4", "root": "a/b", "outputs": None},
        {
            "schema": "chartbook/lock/v4",
            "root": "a/b",
            "outputs": {
                "records": [
                    {
                        "kind": "Dataframe",
                        "version": "1",
                        "id": "a/b:d",
                        "ref": {"kind": "dataframe", "name": "d"},
                        "rows": "oops",
                        "row_count": 1,
                    }
                ]
            },
        },
    ):
        bad_lock.write_text(json.dumps(payload), encoding="utf-8", newline="\n")
        with pytest.raises(lock.LockError):
            lock.read_lock(bad_lock)

    # H4: rowhash.NotNow in fields_of converts cleanly to LockError (exit 1, no unhandled traceback)
    assert cli.invoke(main, ["run", "--no-output-lock", "--project-dir", str(pol_repo)]).exit_code == 0

    def _boom_not_now(*args, **kwargs):
        raise rowhash.NotNow("No space left on device")

    monkeypatch.setattr(rowhash, "fields_of", _boom_not_now)
    res_not_now = cli.invoke(main, ["lock", "outputs", "--as-is", "--project-dir", str(pol_repo)])
    assert res_not_now.exit_code == 1
    assert "No space left on device" in res_not_now.output

    # Audit --target on a claim depending on a local dataframe detects output mismatch in cone
    monkeypatch.undo()
    audit_repo = _write_standalone_repo(
        tmp_path / "audit_cone",
        manifest=f"""
[project]
id = "ftsfr/audit_cone"

[scripts]
build = "{_py('build.py')}"

[dataframes.yields]
path = "./_data/yields.parquet"

[claims.c1]
body = "Mean is [1.0](#m)."
depends_on = ["dataframe/yields"]

[claims.c1.data]
m = 1.0
""",
        build_py="""
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({"x": [1.0]}).write_parquet("_data/yields.parquet")
""",
    )
    assert cli.invoke(main, ["run", "--project-dir", str(audit_repo)]).exit_code == 0
    _commit_all(audit_repo, "commit lock")
    # Mutate local dataframe so output lock mismatches
    pl.DataFrame({"x": [999.0]}).write_parquet(audit_repo / "_data/yields.parquet")
    rep = audit.audit_assets(audit_repo, target="claim/c1")
    assert rep.output_locks is not None
    assert rep.output_locks["ok"] is False
    assert any(c["name"] == "yields" and c.get("in_cone") is True for c in rep.output_locks["checks"])

    # Round 3 H1: auditing the dataframe target itself catches its own output-lock mismatch
    rep_df = audit.audit_assets(audit_repo, target="dataframe/yields")
    assert rep_df.output_locks is not None
    assert rep_df.output_locks["ok"] is False
    assert any(c["name"] == "yields" and c.get("in_cone") is True for c in rep_df.output_locks["checks"])

    # Round 3 M2: built._lock_inputs_digest treats corrupt "inputs": null as full-file hash (not None)
    null_in = tmp_path / "null_inputs.lock"
    null_in.write_text(json.dumps({"schema": "chartbook/lock/v4", "root": "a/b", "inputs": None}), encoding="utf-8", newline="\n")
    assert built._lock_inputs_digest(null_in) == built._hash(null_in)

    # Round 3 M4: v4 rejects "mode": "claims" and mixed "all" + period keys in rows
    for bad_payload in (
        {
            "schema": "chartbook/lock/v4",
            "root": "a/b",
            "inputs": {
                "dependencies": [{"id": "u/p", "via": "path", "mode": "claims", "location": {"kind": "path", "path": "../u"}}],
                "records": [],
            },
        },
        {
            "schema": "chartbook/lock/v4",
            "root": "a/b",
            "outputs": {
                "records": [
                    {
                        "kind": "Dataframe",
                        "version": "1",
                        "id": "a/b:d",
                        "ref": {"kind": "dataframe", "name": "d"},
                        "rows": {"all": "sha256:aa", "2024-01-01/2024-12-31": "sha256:bb"},
                        "row_count": 2,
                    }
                ]
            },
        },
    ):
        bad_lock.write_text(json.dumps(bad_payload), encoding="utf-8", newline="\n")
        with pytest.raises(lock.LockError):
            lock.read_lock(bad_lock)

    # Round 3 L4: corrupt chartbook.lock prints Error once (not twice) in `chartbook lock --check`
    corrupt_repo = _write_standalone_repo(
        tmp_path / "corrupt_check",
        manifest='[project]\nid = "ftsfr/corrupt_check"\n',
        build_py="",
    )
    (corrupt_repo / "chartbook.lock").write_text("{not json", encoding="utf-8", newline="\n")
    res_corrupt = cli.invoke(main, ["lock", "--check", "--project-dir", str(corrupt_repo)])
    assert res_corrupt.exit_code == 1
    assert res_corrupt.output.count("Error:") == 1


class TestFoundBeforeTheRelease:
    """Found by a review of 0.8.0 before its release."""

    def _pipeline(self, tmp_path, entry: str, build: str, script: str = ""):
        return _write_standalone_repo(
            tmp_path / "repo",
            manifest=f'[project]\nid = "acme/repo"\nname = "Repo"\n\n[scripts]\nbuild = "{script or _py("build.py")}"\n\n{entry}\n',
            build_py="from pathlib import Path\nPath('_data').mkdir(exist_ok=True)\n" + build,
        )

    def _say(self, *arguments, code: "int | None" = 0) -> str:
        said = CliRunner().invoke(main, list(arguments))
        assert said.exit_code == code or (code is None and said.exit_code), said.output + repr(said.exception)
        return said.output

    def test_a_model_is_held_to_its_bytes(self, tmp_path, monkeypatch):
        """It was "not built yet", changed or not, and every gate let a changed one through."""
        repo = self._pipeline(tmp_path, '[models.m]\npath = "./_data/m.pkl"\nlock_output = true', "Path('_data/m.pkl').write_bytes(b'one')\n")
        monkeypatch.chdir(repo)
        assert "Locked 1 output" in self._say("run")
        _commit_all(repo, "locked")
        assert "1 output matches chartbook.lock." in self._say("lock", "outputs", "--check") and "1 output matches" in self._say("run")
        (repo / "_data" / "m.pkl").write_bytes(b"two")
        for command in (["lock", "--check"], ["lock", "outputs", "--check"], ["run", "--check"]):
            assert "✗ m: a model is verified by exact bytes only, and the file bytes differ" in self._say(*command, code=1)

    def test_lock_true_alone_locks_no_output(self, tmp_path, monkeypatch):
        """It says what another pipeline pins. A Plotly chart has other bytes at every build, and its owner could make no snapshot."""
        repo = self._pipeline(
            tmp_path, '[charts.c]\npath = "./_data/c.html"\nlock = true',
            "import uuid\nPath('_data/c.html').write_text(f'<div id=\"{uuid.uuid4()}\"></div>')\n",
        )
        monkeypatch.chdir(repo)
        for _ in range(2):
            assert "differ" not in self._say("run")
        assert "No outputs are locked" in self._say("lock", "outputs", "--check")
        assert "Nothing to lock. " in self._say("lock", "outputs")
        said = self._say("lock", "outputs", "c", code=1)
        assert "is not locked, as its entry in chartbook.toml does not ask for it" in said and "lock_output = true" in said

    @pytest.mark.parametrize("what", ["locked", "checked"])
    def test_a_file_written_while_it_is_read_is_neither_locked_nor_taken_as_a_match(self, tmp_path, monkeypatch, what):
        """The one file's hash was kept with the other's rows, and every later look went by it."""
        from chartbook import lock, rowhash, standins

        write = "import polars as pl\npl.DataFrame({'d': ['a', 'b'], 'v': [%s, 2.0]}).write_parquet('_data/t.parquet', compression='%s')\n"
        repo = self._pipeline(tmp_path, '[dataframes.t]\npath = "./_data/t.parquet"\nlock_output = true', write % ("1.0", "zstd"))
        monkeypatch.chdir(repo)
        built = repo / "_data" / "t.parquet"

        def put(value: float, compression: str) -> None:
            pl.DataFrame({"d": ["a", "b"], "v": [value, 2.0]}).write_parquet(built, compression=compression)

        if what == "checked":
            self._say("run")
            put(9.0, "snappy")  # other data: to be hashed, and then replaced by the locked data in other bytes
        else:
            built.parent.mkdir()
            put(9.0, "snappy")
        standins._compared.clear()
        name = "hash_in" if what == "checked" else "hash_rows"
        real = getattr(rowhash, name)

        def meanwhile(*arguments, **options):
            put(1.0, "uncompressed")
            return real(*arguments, **options)

        monkeypatch.setattr(rowhash, name, meanwhile)
        if what == "checked":
            (check,) = lock.verify_outputs(repo).checks
            assert check.status == "UNVERIFIABLE" and "changed while it was read" in check.detail
        else:
            assert "changed while it was read" in self._say("lock", "outputs", "--as-is", code=1)
        monkeypatch.setattr(rowhash, name, real)
        put(9.0, "snappy")
        if what == "checked":
            (check,) = lock.verify_outputs(repo).checks
            assert check.status == "MISMATCH"
        else:
            self._say("lock", "outputs", "--as-is")
            put(1.0, "uncompressed")
            (check,) = lock.verify_outputs(repo).checks
            assert check.status == "MISMATCH"

    def test_the_same_data_makes_the_same_lockfile(self, tmp_path, monkeypatch):
        """Its lines were in another order where the rows were hashed before."""
        repo = self._pipeline(
            tmp_path, '[dataframes.d]\npath = "./_data/d.parquet"\ndate_col = "date"',
            "import polars as pl\nfrom datetime import date\npl.DataFrame({'date': [date(2024, 1, 1), date(2025, 1, 1)], 'a': [1, 2]}).write_parquet('_data/d.parquet')\n",
        )
        monkeypatch.chdir(repo)
        self._say("run")
        first = (repo / "chartbook.lock").read_bytes()
        self._say("lock", "outputs", "--clear")
        self._say("lock", "outputs", "--as-is")
        assert (repo / "chartbook.lock").read_bytes() == first

    def test_a_dataframe_that_is_no_table_settles(self, tmp_path, monkeypatch):
        repo = self._pipeline(tmp_path, '[dataframes.x]\npath = "./_data/x.xlsx"', "Path('_data/x.xlsx').write_bytes(b'PK not a table')\n")
        monkeypatch.chdir(repo)
        self._say("run")
        assert "are up to date" in self._say("lock", "outputs") and "1 output matches chartbook.lock." in self._say("lock", "outputs", "--check")

    def test_how_it_is_read_is_compared_and_not_how_that_is_written(self, tmp_path, monkeypatch):
        repo = self._pipeline(tmp_path, '[dataframes.d]\npath = "./_data/d.csv"', "for e in ('csv', 'tsv'):\n    Path(f'_data/d.{e}').write_text('a,b\\n1,2\\n')\n")
        monkeypatch.chdir(repo)
        self._say("run")
        manifest = repo / "chartbook.toml"
        text = manifest.read_text(encoding="utf-8")
        manifest.write_text(text + 'format = "csv"\nread_options = { separator = "," }\n', encoding="utf-8")
        assert "1 output matches chartbook.lock." in self._say("lock", "outputs", "--check")
        manifest.write_text(text.replace("d.csv", "d.tsv"), encoding="utf-8")
        assert "its format or read_options" in self._say("lock", "outputs", "--check", code=1)

    def test_restore_takes_the_locked_version_where_a_snapshot_holds_it(self, tmp_path, monkeypatch):
        repo = self._pipeline(
            tmp_path, '[models.m]\npath = "./_data/m.bin"\nkeep = true\nlock_output = true',
            "Path('_data/m.bin').write_bytes(Path('v.txt').read_bytes())\n",
        )
        monkeypatch.chdir(repo)
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
        for version in ("one", "two"):
            (repo / "v.txt").write_text(version, encoding="utf-8")
            _commit_all(repo, version)
            self._say("run", "--remake")
            self._say("lock", "outputs", "--update")
            _commit_all(repo, f"{version} locked")
            self._say("snapshot", "--as-is")
        _git(repo, "checkout", "--quiet", "HEAD~2")
        (repo / "_data" / "m.bin").unlink()
        self._say("restore")
        assert (repo / "_data" / "m.bin").read_bytes() == b"one"
        (repo / "chartbook.lock").write_text(
            (repo / "chartbook.lock").read_text(encoding="utf-8").replace(hashlib.sha256(b"one").hexdigest(), "0" * 64), encoding="utf-8"
        )
        (repo / "_data" / "m.bin").unlink()
        assert "No snapshot holds the version chartbook.lock has" in self._say("restore")

    def _growing(self, tmp_path, monkeypatch, versions, date_col=True):
        """A kept dataframe, locked at its first version, with a snapshot of each version in *versions*: ``(rows, multiplier, compression)``."""
        repo = self._pipeline(
            tmp_path, '[dataframes.d]\npath = "./_data/d.parquet"\nkeep = true' + ('\ndate_col = "date"' if date_col else ""),
            "import polars as pl\nfrom datetime import date, timedelta\nn, by, how = Path('v.txt').read_text().split()\n"
            "pl.DataFrame({'date': [date(2024, 1, 1) + timedelta(days=i) for i in range(int(n))], 'a': [i * int(by) for i in range(int(n))]})"
            ".write_parquet('_data/d.parquet', compression=how)\n",
        )
        monkeypatch.chdir(repo)
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
        for at, (rows, by, how) in enumerate(versions):
            (repo / "v.txt").write_text(f"{rows} {by} {how}", encoding="utf-8")
            _commit_all(repo, f"v{at}")
            self._say("run", "--remake")
            if at == 0:
                _commit_all(repo, "locked")
                self._say("snapshot", "--as-is")
            else:
                from chartbook import snapshot

                with monkeypatch.context() as patched:  # a version that fails the lock has a snapshot all the same: made before it was locked
                    patched.setattr(snapshot, "_check_output_locks_for_snapshot", lambda *_: None)
                    self._say("snapshot", "--as-is")
        (repo / "_data" / "d.parquet").unlink()
        return repo

    def test_restore_keeps_the_newer_rows_of_a_growing_dataframe(self, tmp_path, monkeypatch):
        """They pass the lock, so it stays at the first version: that one was put back, and a paid pull had to be paid for again."""
        import polars as pl

        repo = self._growing(tmp_path, monkeypatch, [(3, 1, "zstd"), (30, 1, "zstd")])
        said = self._say("run", code=1)
        newest = _git(repo, "rev-parse", "--short=7", "HEAD").strip()
        assert newest in said
        said = self._say("restore")
        assert newest in said and "chartbook.lock" not in said
        assert pl.read_parquet(repo / "_data" / "d.parquet").height == 30

    def test_restore_passes_over_newer_versions_that_fail_the_lock(self, tmp_path, monkeypatch):
        import polars as pl

        repo = self._growing(tmp_path, monkeypatch, [(3, 1, "zstd"), (30, 1, "zstd"), (31, 2, "zstd")])
        stopped = self._say("run", code=1)
        assert _git(repo, "rev-parse", "--short=7", "HEAD~1").strip() in stopped  # the one `restore` takes
        assert "chartbook.lock" not in self._say("restore")
        assert pl.read_parquet(repo / "_data" / "d.parquet").height == 30

    def test_restore_says_nothing_of_the_lock_where_the_rows_are_the_locked_ones(self, tmp_path, monkeypatch):
        self._growing(tmp_path, monkeypatch, [(3, 1, "zstd"), (3, 1, "snappy")], date_col=False)
        assert "chartbook.lock" not in self._say("restore")
        assert "rows match (different file bytes)" in self._say("lock", "outputs", "--check")

    def _lose(self, tmp_path, rows: int, damage: bool = False) -> None:
        """The store loses its file of the version with this many rows, or has it damaged at its size."""
        import polars as pl

        (kept,) = [file for file in (tmp_path / "store").rglob("*.parquet") if pl.read_parquet(file, memory_map=False).height == rows]
        os.chmod(kept.parent, 0o755)
        os.chmod(kept, 0o644)
        kept.write_bytes(b"x" * kept.stat().st_size) if damage else kept.unlink()

    @pytest.mark.parametrize("lost, damage, there", [(30, False, 3), (31, False, 30), (30, True, 3), (3, False, 30)])
    def test_restore_goes_on_to_an_older_version_that_passes_the_lock(self, tmp_path, monkeypatch, lost, damage, there):
        """A version that a sync has not brought left the locked one where it was, or gave the newest, which fails the lock."""
        import polars as pl

        repo = self._growing(tmp_path, monkeypatch, [(3, 1, "zstd"), (30, 1, "zstd"), (31, 2, "zstd")])
        self._lose(tmp_path, lost, damage)
        standins._compared.clear()  # what another test found of the same bytes: this one cannot read them
        assert "chartbook restore" in self._say("run", code=1)  # a build would make it again
        said = self._say("restore")
        assert pl.read_parquet(repo / "_data" / "d.parquet").height == there
        assert ("an older one that passes chartbook.lock" in said) == (lost != 3), said
        self._say("lock", "outputs", "--check")

    def test_restore_compares_how_the_file_is_read(self, tmp_path, monkeypatch):
        """The same rows in another format, or with another separator, were put at the locked version's path."""
        repo = self._pipeline(
            tmp_path, '[dataframes.d]\npath = "./_data/d.csv"\nkeep = true',
            "for e, s in (('csv', Path('v.txt').read_text()),):\n    Path(f'_data/d.{e}').write_text(f'a{s}b\\n1{s}2\\n')\n",
        )
        monkeypatch.chdir(repo)
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
        manifest = repo / "chartbook.toml"
        for separator in (",", ";"):
            (repo / "v.txt").write_text(separator, encoding="utf-8")
            if separator == ";":
                with open(manifest, "a", encoding="utf-8") as f:
                    f.write('read_options = { separator = ";" }\n')
            _commit_all(repo, separator)
            self._say("run", "--remake")
            self._say("lock", "outputs", "--update")
            _commit_all(repo, f"{separator} locked")
            self._say("snapshot", "--as-is")
        _git(repo, "checkout", "--quiet", "HEAD~2")
        (repo / "_data" / "d.csv").unlink()
        self._say("restore")
        assert (repo / "_data" / "d.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"

    @pytest.mark.parametrize("path", ["_data/d.parquet", "./_data/renamed.parquet"])
    def test_restore_gives_the_newest_rows_where_the_path_was_written_anew(self, tmp_path, monkeypatch, path):
        """The oldest version came back, with nothing said."""
        import polars as pl

        repo = self._growing(tmp_path, monkeypatch, [(3, 1, "zstd"), (30, 1, "zstd")])
        manifest = repo / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace("./_data/d.parquet", path), encoding="utf-8")
        _commit_all(repo, "renamed")
        self._say("restore")
        assert pl.read_parquet(repo / path).height == 30

    def test_restore_gives_the_newest_rows_where_the_file_is_read_another_way_now(self, tmp_path, monkeypatch):
        """The locked bytes passed, though `lock outputs --check` refused them: the oldest version, with nothing said."""
        repo = self._pipeline(
            tmp_path, '[dataframes.d]\npath = "./_data/d.csv"\ndate_col = "date"\nkeep = true',
            "n = int(Path('v.txt').read_text())\nPath('_data/d.csv').write_text('date,a\\n' + ''.join(f'2024-01-{i + 1:02d},{i}\\n' for i in range(n)))\n",
        )
        monkeypatch.chdir(repo)
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
        for rows in (3, 20):
            (repo / "v.txt").write_text(str(rows), encoding="utf-8")
            _commit_all(repo, str(rows))
            self._say("run", "--remake")
            if rows == 3:
                _commit_all(repo, "locked")
            self._say("snapshot", "--as-is")
        with open(repo / "chartbook.toml", "a", encoding="utf-8") as manifest:
            manifest.write('read_options = { null_values = ["NA"] }\n')
        _commit_all(repo, "NA is null")
        (repo / "_data" / "d.csv").unlink()
        said = self._say("restore")
        assert len((repo / "_data" / "d.csv").read_text(encoding="utf-8").splitlines()) == 21
        assert "chartbook.toml reads it another way than when it was locked, so this is the newest one." in said

    def test_restore_puts_no_parquet_file_under_a_csv_name(self, tmp_path, monkeypatch):
        repo = self._growing(tmp_path, monkeypatch, [(3, 1, "zstd")])
        manifest = repo / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace("d.parquet", "d.csv"), encoding="utf-8")
        said = self._say("restore", code=None)
        assert "chartbook.toml gives it another format than the snapshot" in said and "`chartbook run --remake`" in said
        assert not (repo / "_data" / "d.csv").exists()
        stopped = self._say("run", code=1)  # and the stop before a build does not send you to it
        assert "in another format than chartbook.toml gives it now" in stopped
        assert "chartbook restore" not in stopped and "--remake" in stopped

    def test_lock_check_names_an_output_that_is_not_locked(self, tmp_path, monkeypatch):
        """It was all ticks, and `run --frozen` stopped."""
        repo = self._pipeline(tmp_path, '[dataframes.d]\npath = "./_data/d.csv"', "Path('_data/d.csv').write_text('a\\n1\\n')\n")
        monkeypatch.chdir(repo)
        self._say("run", "--no-output-lock")
        assert "Not locked yet: d." in self._say("lock", "--check")
        self._say("run", "--frozen", code=1)

    def test_clear_takes_a_bare_name_for_what_is_locked(self, tmp_path, monkeypatch):
        repo = self._pipeline(tmp_path, '[dataframes.d]\npath = "./_data/d.csv"', "Path('_data/d.csv').write_text('a\\n1\\n')\n")
        monkeypatch.chdir(repo)
        self._say("run")
        with open(repo / "chartbook.toml", "a", encoding="utf-8") as manifest:
            manifest.write('\n[models.d]\npath = "./_data/d.bin"\nlock_output = true\n')
        assert "Not locked in chartbook.lock: nothing to clear." in self._say("lock", "outputs", "--clear", "model/d")
        self._say("lock", "outputs", "--clear", "d")
        assert not (repo / "chartbook.lock").exists()

    def test_a_build_before_there_was_a_repository_is_said_to_need_another(self, tmp_path, monkeypatch):
        folder = tmp_path / "new"
        folder.mkdir()
        (folder / "chartbook.toml").write_text(
            '[project]\nid = "acme/new"\nname = "New"\n\n[scripts]\nbuild = "echo a > m.bin"\n\n[models.m]\npath = "./m.bin"\n', encoding="utf-8",
        )
        monkeypatch.chdir(folder)
        assert "Put this folder in git and commit. Then, to put it in your catalog, where other projects can read it too:\n  chartbook run\n  chartbook snapshot\n" in self._say("run")

    def test_lock_outputs_with_nothing_built_fails(self, tmp_path, monkeypatch):
        (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/n"\nname = "N"\n\n[dataframes.d]\npath = "./d.csv"\n', encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        assert "not built yet" in self._say("lock", "outputs", code=1)
        self._say("lock", "outputs", "--clear", "d")
        assert "nonesuch" in self._say("lock", "outputs", "--clear", "nonesuch", code=1)

    @pytest.mark.parametrize("command, code", [(["lock", "outputs", "--clear"], 1), (["lineage"], 2), (["add", "acme/rates"], 1)])
    def test_a_folder_with_no_manifest_is_said_to_have_none(self, tmp_path, monkeypatch, command, code):
        monkeypatch.chdir(tmp_path)
        assert "No chartbook.toml in" in self._say(*command, code=code)

    @pytest.mark.parametrize("command", [["claims", "show", "claim/x"], ["tables", "show", "table/x"], ["path", "chart/x"], ["lineage"]])
    def test_a_manifest_that_is_not_toml_is_named(self, tmp_path, monkeypatch, command):
        (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/x', encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        assert "chartbook.toml is not valid TOML" in self._say(*command, code=None)
        monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
        assert "chartbook.toml is not valid TOML" in self._say(*command, code=None)

    def test_a_claim_with_grouped_values_is_shown(self, tmp_path, monkeypatch):
        (tmp_path / "chartbook.toml").write_text(
            '[project]\nid = "acme/x"\nname = "X"\n\n[claims.c]\nname = "C"\nstatement = "It holds."\n\n[claims.c.data]\nn = 3\n\n[claims.c.data.ols]\nbeta = 0.42\n',
            encoding="utf-8",
        )
        monkeypatch.chdir(tmp_path)
        assert "  [ols]\n    beta = 0.42" in self._say("claims", "show", "claim/c")

    def test_a_manifest_for_another_chartbook_is_said_once(self, tmp_path, monkeypatch):
        (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/x"\nname = "X"\nrequires_chartbook = ">=99"\n', encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        assert self._say("lock", "--check", code=1).count("needs ChartBook 99 or later") == 1

    def test_a_file_that_is_no_table_now_is_said_to_be_that(self, tmp_path, monkeypatch):
        repo = self._growing(tmp_path, monkeypatch, [(3, 1, "zstd")])
        (repo / "_data" / "d.parquet").write_bytes(b"garbage")
        said = self._say("lock", "outputs", "--as-is")
        assert "it cannot be read as a table now" in said and "exact-bytes mode" not in said

    def test_restore_reads_no_version_that_the_records_tell_apart(self, tmp_path, monkeypatch):
        from chartbook import rowhash

        self._growing(tmp_path, monkeypatch, [(3, 1, "zstd"), (4, 1, "zstd"), (5, 1, "zstd")], date_col=False)
        monkeypatch.setattr(rowhash, "hash_in", lambda *_, **__: pytest.fail("a table was read"))
        self._say("restore")

    def test_restore_stops_at_a_lockfile_with_a_merges_marks(self, tmp_path, monkeypatch):
        repo = self._growing(tmp_path, monkeypatch, [(3, 1, "zstd")])
        (repo / "chartbook.lock").write_text("<<<<<<< HEAD\n{}\n", encoding="utf-8")
        assert "Nothing was put back" in self._say("restore", code=1)

    @pytest.mark.parametrize("by, said", [(1, False), (5, True)])
    def test_a_new_date_col_does_not_hide_that_the_data_changed(self, tmp_path, monkeypatch, by, said):
        repo = self._growing(tmp_path, monkeypatch, [(3, 1, "zstd")], date_col=False)
        (repo / "v.txt").write_text(f"3 {by} snappy", encoding="utf-8")
        with open(repo / "chartbook.toml", "a", encoding="utf-8") as manifest:
            manifest.write('date_col = "date"\n')
        self._say("run", "--remake")
        shown = self._say("lock", "outputs")
        assert "date_col 'date' added" in shown and ("and its data changed: some rows were added, removed or changed" in shown) == said, shown

    def test_what_takes_an_output_out_of_the_lock_takes_no_other(self, tmp_path, monkeypatch):
        repo = self._pipeline(
            tmp_path, '[models.m]\npath = "./_data/m.bin"\nlock_output = true\n\n[models.n]\npath = "./_data/n.bin"\nlock_output = true',
            "for m in 'mn':\n    Path(f'_data/{m}.bin').write_bytes(b'one')\n",
        )
        monkeypatch.chdir(repo)
        self._say("run")
        manifest = repo / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace("lock_output = true\n\n", "\n"), encoding="utf-8")
        (repo / "_data" / "n.bin").write_bytes(b"two")
        command = "chartbook lock outputs model/m --update --as-is"
        assert f"`{command}` takes it out of the lock. `lock_output = true`" in self._say("lock", "--check", code=1)
        self._say(*command.split()[1:])
        said = self._say("lock", "outputs", "--check", code=1)
        assert "✗ n: " in said and "✗ m" not in said

    def test_outputs_are_locked_where_the_build_note_cannot_be_written(self, tmp_path, monkeypatch):
        """The tip then named a command that refused, and asked for the run that had just ended."""
        from chartbook import built

        def refuse(*_):
            raise PermissionError(13, "Permission denied")

        repo = self._pipeline(tmp_path, '[models.m]\npath = "./_data/m.bin"\nlock_output = true', "Path('_data/m.bin').write_bytes(b'one')\n")
        monkeypatch.chdir(repo)
        monkeypatch.setattr(built, "_write", refuse)
        assert "Locked 1 output" in self._say("run")

    def test_outputs_are_not_locked_where_another_run_began(self, tmp_path, monkeypatch):
        from chartbook import built

        repo = self._pipeline(tmp_path, '[models.m]\npath = "./_data/m.bin"\nlock_output = true', "Path('_data/m.bin').write_bytes(b'one')\n")
        monkeypatch.chdir(repo)
        finished = built.finished

        def after_another(building):
            built.began(building.directory, building.pipeline)
            return finished(building)

        monkeypatch.setattr(built, "finished", after_another)
        said = self._say("run")
        assert "its outputs were not locked, as another run of it began" in said and "Tip:" not in said
        assert not (repo / "chartbook.lock").exists()

    def test_the_catalogs_rule_is_not_for_a_clone_of_another(self, tmp_path, monkeypatch):
        from chartbook import lock

        repo = self._pipeline(tmp_path, '[models.m]\npath = "./_data/m.bin"\nlock_output = true', "")
        catalog = tmp_path / "catalog" / "chartbook.toml"
        catalog.parent.mkdir()
        catalog.write_text('[project]\ntype = "catalog"\nname = "C"\n\n[policy.locks]\nrequire_outputs = true\n', encoding="utf-8")
        monkeypatch.setattr("chartbook.config.get_default_catalog_path", lambda *_, **__: catalog)
        assert lock.verify_outputs(repo).require_outputs
        monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(tmp_path))
        assert lock.verify_outputs(repo).require_outputs  # its owner's own, in the folder that also has the cache
        repo = repo.rename((tmp_path / "work").mkdir() or tmp_path / "work" / "repo")
        assert not lock.verify_outputs(repo).require_outputs

    def test_the_catalogs_rule_that_outputs_are_locked_holds_everywhere(self, tmp_path, monkeypatch):
        """Only `run --check` and `audit` asked the catalog."""
        repo = self._pipeline(
            tmp_path, '[dataframes.d]\npath = "./_data/d.csv"\ndescription = "D"', "Path('_data/d.csv').write_text('a\\n1\\n')\n",
        )
        manifest = repo / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace('name = "Repo"', 'name = "Repo"\nlock_outputs = false'), encoding="utf-8")
        monkeypatch.chdir(repo)
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
        self._say("run")
        _commit_all(repo, "built")
        self._say("lock", "--check")
        catalog = tmp_path / "catalog.toml"
        catalog.write_text("[policy.locks]\nrequire_outputs = true\n", encoding="utf-8")
        monkeypatch.setattr("chartbook.config.get_default_catalog_path", lambda: catalog)
        for command in (["lock", "--check"], ["lock", "outputs", "--check"], ["snapshot"], ["run", "--frozen"], ["run", "--check"]):
            assert "locked" in self._say(*command, code=1)
        assert "Locked 1 output" in self._say("run")

    @pytest.mark.parametrize("folder", ["", "mono/a pipe"])
    def test_a_uv_lock_is_to_be_committed_wherever_the_pipeline_is(self, tmp_path, monkeypatch, folder):
        repo = self._pipeline(tmp_path, '[dataframes.d]\npath = "./_data/d.csv"\ndescription = "D"', "Path('_data/d.csv').write_text('a\\n1\\n')\nPath('uv.lock').write_text('version = 1')\n")
        if folder:
            _git(repo, "rm", "-r", "--quiet", "--cached", ".")
            (repo / folder).mkdir(parents=True)
            for name in ("chartbook.toml", "build.py", "README.md", ".gitignore"):
                if (repo / name).exists():
                    (repo / name).rename(repo / folder / name)
            _commit_all(repo, "moved")
        monkeypatch.chdir(repo / folder)
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
        self._say("run")
        (repo / folder / "uv.lock").unlink()
        _commit_all(repo, "locked")
        assert "its build wrote uv.lock, which belongs in git" in self._say("run", "--snapshot", code=1)

    def test_a_lockfile_with_a_merges_marks_stops_the_build(self, tmp_path, monkeypatch):
        repo = self._pipeline(tmp_path, '[dataframes.d]\npath = "./_data/d.csv"', "Path('_data/d.csv').write_text('a\\n1\\n')\n")
        (repo / "chartbook.lock").write_text("<<<<<<< HEAD\n{}\n=======\n", encoding="utf-8")
        monkeypatch.chdir(repo)
        said = self._say("run", code=1)
        assert "the marks a git merge leaves" in said and "It was not built" in said and not (repo / "_data").exists()

    def test_run_check_in_a_fresh_clone(self, tmp_path, monkeypatch):
        """A traceback: the output that is not built was added to the list as text."""
        repo = self._pipeline(
            tmp_path, '[dataframes.d]\npath = "./_data/d.parquet"\ndescription = "D"',
            "import polars as pl\npl.DataFrame({'a': [1, 2]}).write_parquet('_data/d.parquet')\n",
        )
        monkeypatch.chdir(repo)
        self._say("run")
        _commit_all(repo, "locked")
        _git(tmp_path, "clone", "--quiet", str(repo), "clone")
        monkeypatch.chdir(tmp_path / "clone")
        said = CliRunner().invoke(main, ["run", "--check"])
        assert said.exception is None or isinstance(said.exception, SystemExit)
        assert "1 output is not built yet" in said.output and "outputs" not in said.stdout

    @pytest.mark.parametrize("text", ["<<<<<<< HEAD\n{}\n", "{", "[]", '{"schema": "chartbook/lock/v5"}'])
    def test_a_lockfile_that_cannot_be_read_fails_run_check(self, tmp_path, monkeypatch, text):
        repo = self._pipeline(tmp_path, '[dataframes.d]\npath = "./_data/d.parquet"', "")
        (repo / "chartbook.lock").write_text(text, encoding="utf-8", newline="\n")
        monkeypatch.chdir(repo)
        assert "1 problem in chartbook.lock" in self._say("run", "--check", code=1)
        # And is what `lock outputs` says is wrong, before it asks whether the build is current
        assert "Build it first" not in self._say("lock", "outputs", code=1)

    def test_a_name_that_is_not_locked_fails_its_check(self, tmp_path, monkeypatch):
        repo = self._pipeline(
            tmp_path, '[dataframes.a]\npath = "./_data/a.parquet"\n[dataframes.b]\npath = "./_data/b.parquet"\nlock_output = false',
            "import polars as pl\nfor n in 'ab':\n    pl.DataFrame({'a': [1, 2]}).write_parquet(f'_data/{n}.parquet')\n",
        )
        monkeypatch.chdir(repo)
        self._say("run")
        (repo / "chartbook.toml").write_text((repo / "chartbook.toml").read_text(encoding="utf-8").replace("lock_output = false", ""), encoding="utf-8")
        assert "✗ b (dataframe): not locked\nTo lock what was built:\n  chartbook lock outputs b\n" in self._say("lock", "outputs", "--check", "b", code=1)
        assert "not locked" in self._say("lock", "outputs", "--check", "a", "b", code=1)
        self._say("lock", "outputs", "--check", "a")

    def test_the_same_bytes_read_another_way_are_another_table(self, tmp_path):
        repo = self._pipeline(tmp_path, '[dataframes.d]\npath = "./_data/d.csv"', "", script="")
        (repo / "_data").mkdir()
        (repo / "_data" / "d.csv").write_text("a;b\n1;2\n", encoding="utf-8", newline="\n")
        lock.lock_outputs(repo, as_is=True)
        assert lock.verify_outputs(repo).ok
        with open(repo / "chartbook.toml", "a", encoding="utf-8") as f:
            f.write('read_options = { separator = ";" }\n')
        (check,) = lock.verify_outputs(repo).checks
        assert check.status == "MISMATCH" and "read_options in chartbook.toml changed" in check.detail

    def test_a_record_whose_rows_are_wrong_is_put_right(self, tmp_path):
        repo = self._pipeline(tmp_path, '[dataframes.d]\npath = "./_data/d.csv"', "")
        (repo / "_data").mkdir()
        (repo / "_data" / "d.csv").write_text("a,b\n1,2\n", encoding="utf-8", newline="\n")
        lock.lock_outputs(repo, as_is=True)
        path = repo / "chartbook.lock"
        right = path.read_text(encoding="utf-8")
        found = json.loads(right)
        (record,) = [one for ones in found["outputs"].values() for one in ones]
        record["row_count"] = 7
        path.write_text(json.dumps(found), encoding="utf-8")
        lock.lock_outputs(repo, as_is=True, update=True)
        assert json.loads(path.read_text(encoding="utf-8")) == json.loads(right)

    def test_a_uv_lock_the_build_makes_is_what_it_ran_on(self, tmp_path, monkeypatch):
        """`uv run doit` writes uv.lock in a new project: the run called it a changed source file, and the snapshot after it was refused."""
        repo = self._pipeline(
            tmp_path, '[dataframes.d]\npath = "./_data/d.parquet"\ndescription = "D"',
            "import polars as pl\npl.DataFrame({'a': [1, 2]}).write_parquet('_data/d.parquet')\nPath('uv.lock').write_text('version = 1')\n",
        )
        monkeypatch.chdir(repo)
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
        assert "changed source files" not in self._say("run")
        _commit_all(repo, "built")
        self._say("snapshot")
        # One that was there, and that the build changes, is a change like any
        (repo / "build.py").write_text((repo / "build.py").read_text(encoding="utf-8").replace("version = 1", "version = 2"), encoding="utf-8")
        assert "uv.lock changed as it ran. Commit it and `chartbook run` once more" in self._say("run")
        _commit_all(repo, "resolved again")
        assert "changed as it ran" not in self._say("run")
        self._say("snapshot")

    def test_the_way_to_write_a_switch_says_the_one_meant(self, tmp_path, monkeypatch):
        repo = self._pipeline(tmp_path, '[dataframes.d]\npath = "./_data/d.csv"', "")
        path = repo / "chartbook.toml"
        path.write_text(path.read_text(encoding="utf-8").replace('name = "Repo"', 'name = "Repo"\nlock_outputs = "false"'), encoding="utf-8")
        monkeypatch.chdir(repo)
        assert "Write lock_outputs = false." in self._say("run", "--check", code=1)


def test_ctrl_c_at_the_question_is_said_as_aborted(tmp_path, monkeypatch):
    """It is a RuntimeError with no words, and was printed as `Error: `."""
    import click

    repo = _write_standalone_repo(tmp_path / "repo", "[project]\nname = 'R'\nid = 'acme/r'\n", "")

    def interrupted(*args, **kwargs):
        raise click.Abort()

    monkeypatch.setattr(lock, "lock_outputs", interrupted)
    result = CliRunner().invoke(main, ["lock", "outputs", "--project-dir", str(repo)])
    assert result.exit_code == 1 and "Aborted!" in result.output and "Error:" not in result.output
