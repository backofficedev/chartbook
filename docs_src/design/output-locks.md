# Design: locking a pipeline's own outputs

```{note}
A design document specifying git-committed verification for a pipeline's own pulled and built
dataframes in `chartbook.lock`, alongside upstream dependency locks, under a unified
`chartbook lock inputs` / `chartbook lock outputs` CLI. Read {doc}`pins-and-rebuilds`,
{doc}`index-schema`, {doc}`one-command`, and {doc}`reviews-and-audit` alongside this document.

Status: **implemented in 0.8.0 (2026-12-23).** Because
ChartBook is pre-1.0, this design prioritizes first-principles clarity over backwards
compatibility with earlier lockfile versions and `chartbook pin`.
```

## 1. The problem

Public replication repositories (such as financial time-series repos in `ftsfr`) pull licensed
datasets from WRDS, CRSP, Compustat, TRACE, OptionMetrics, Bloomberg, or live APIs like FRED.

Because of data licensing agreements, the maintainer **cannot share a ChartBook store or
snapshots**. Every user who clones the repository must pull the data themselves with their own
credentials. Today, ChartBook already has the exact hashing primitives needed to verify cross-machine
pulls ({mod}`chartbook.hashing` and {mod}`chartbook.rowhash`), **but only uses them for upstream
`[dependencies]`**:

- `chartbook.lock` pins assets read from *other* pipelines, never dataframes pulled and written by
  the current pipeline itself.
- Snapshots record a pipeline's own `content_hash` and period-level `rows` hashes, but snapshots
  live in the store, outside git.
- A standalone data-pull repository has no git-committed data fingerprint and no built-in way for a
  replicator to verify that their fresh pull matches the original sample (exact bytes, or identical
  historical rows through the original `as_of` date even when a live source appends newer dates or a
  different Polars/Parquet version writes different file bytes).

---

## 2. Core mental model: one file, one rule, two directions

Every repository keeps **one** committed lockfile beside `chartbook.toml`: **`chartbook.lock`**.
Internally it has two strictly separated halves:

- **`inputs`** — upstream pipelines this repo reads from (`[dependencies]`), locked **before** a
  build runs and backed by the store / git.
- **`outputs`** — this pipeline's own pulled/built dataframes, locked **after** a build runs and
  verified directly against local files on disk (**zero store required**).

### The single rule for `chartbook run`

> **`chartbook run`** locks anything **not yet** in `chartbook.lock`, and **checks** anything
> **already** in `chartbook.lock` (never moving an existing lock).

- **Before the build script (`build` only):** lock any unpinned `[dependencies]` into `inputs`, and
  check any already-locked `inputs`.
- **After the build script (`build` only):** lock any unlocked built dataframes into `outputs`
  (unless opted out, linked via `chartbook.links.toml`, or running `--snapshot`), and verify any
  already-locked `outputs` against disk.

Moving an existing lock forward is always explicit, with separate subcommands for the two
directions:

- **`chartbook lock inputs`** — lock unpinned inputs and optionally move upstream `inputs` forward
  (run **before** `chartbook run`).
- **`chartbook lock outputs`** — lock/update your own `outputs` hashes (run **after**
  `chartbook run`).

`chartbook lock` and `chartbook snapshot` remain separate commands because they live on opposite
sides of `git commit`: `chartbook lock` modifies `chartbook.lock` *before* committing, while
`chartbook snapshot` requires a clean git tree *after* committing so stored artifacts are labelled
with an exact commit.

---

## 3. Happy-path examples

### Example 1: Standalone WRDS / FRED replication repo (no upstream deps)

**Maintainer (first time):**
```console
$ chartbook run
ftsfr/crsp_treasury: build
…
ftsfr/crsp_treasury: built.
Locked 2 output(s) in chartbook.lock:
  crsp_treasury_daily:   382,802 rows, through 2024-12-31
  crsp_treasury_monthly:  18,410 rows, through 2024-12-31
Commit chartbook.lock so others can verify their pulls.

$ git add chartbook.lock && git commit -m "Lock WRDS Treasury data through 2024-12-31"
```

**External user (clones repo or fork with their own credentials, months later):**
```console
$ chartbook run
ftsfr/crsp_treasury: build
…
ftsfr/crsp_treasury: built.
Verified against chartbook.lock:
  ✓ crsp_treasury_daily:   rows match through 2024-12-31 (+412 newer rows through 2025-03-14)
  ✓ crsp_treasury_monthly: rows match through 2024-12-31 (different file bytes)
```

Nothing in `chartbook.lock` is modified on the replicator's machine; `git status` remains clean.

**External user when historical data or code drifted:**
```console
$ chartbook run
ftsfr/crsp_treasury: build
…
ftsfr/crsp_treasury: built.
Verified against chartbook.lock:
  ✓ crsp_treasury_monthly: exact match
  ✗ crsp_treasury_daily:   some rows between 2022-01-03 and 2022-12-30 differ; 412 newer rows through 2025-03-14
Warning: 1 output(s) differ from or could not be verified against chartbook.lock.
  If this change is intended, run `chartbook lock outputs --update` to update chartbook.lock.
```

**Maintainer intentionally changing code or advancing the locked sample:**
```console
$ chartbook run
…
$ chartbook lock outputs
ftsfr/crsp_treasury: outputs changed since chartbook.lock:
  crsp_treasury_daily: 412 new rows, through 2025-03-14; earlier rows unchanged
  crsp_treasury_monthly: unchanged
Update outputs in chartbook.lock? [y/N]: y
Wrote chartbook.lock.

$ git add chartbook.lock && git commit -m "Advance WRDS Treasury sample through 2025-03-14"
```

### Example 2: Repo that ALSO depends on an upstream pipeline

```console
$ chartbook lock inputs         # shows upstream diff, asks "Update inputs in chartbook.lock? [y/N]"
$ chartbook run                 # rebuilds using the new inputs; verifies outputs
$ chartbook lock outputs        # shows output diff, asks "Update outputs in chartbook.lock? [y/N]"
$ git add chartbook.lock && git commit
```

`chartbook lock inputs` never touches `outputs`, and `chartbook lock outputs` never touches
`inputs`.

### Example 3: Clearing output locks while prototyping

```console
$ chartbook lock outputs --clear                       # drops all outputs, leaves inputs intact
$ chartbook lock outputs --clear crsp_treasury_daily   # drops one output lock
```

---

## 4. Lockfile format (`chartbook/lock/v4`)

`chartbook.lock` remains canonical sorted UTF-8 JSON with no wall-clock timestamps, no ChartBook
version, and no absolute paths, so locking twice on unchanged data produces identical bytes.

```json
{
  "schema": "chartbook/lock/v4",
  "root": "ftsfr/rate_forecast",
  "inputs": {
    "dependencies": [
      {
        "id": "ftsfr/fed_yield_curve",
        "via": "store",
        "location": { "kind": "store", "commit": "5bb7217…" },
        "snapshot": "2026-11-04T05:46:12.000000Z",
        "pinned_from": "ftsfr/fed_yield_curve",
        "pinned_hash": "sha256:9ac2…"
      }
    ],
    "records": [
      {
        "kind": "Dataframe",
        "version": "chartbook/v1",
        "id": "ftsfr/fed_yield_curve:treasury_yields",
        "ref": {
          "scope": "ftsfr",
          "pipeline": "fed_yield_curve",
          "kind": "dataframe",
          "name": "treasury_yields"
        },
        "pipeline": "ftsfr/fed_yield_curve",
        "location": { "kind": "file", "path": "./_data/treasury_yields.parquet" },
        "content_hash": "sha256:4c04…",
        "size_bytes": 5123456,
        "date_col": "ds",
        "as_of": "2026-10-30",
        "row_count": 382802,
        "rows": {
          "1961-06-14/1961-12-29": "sha256:7d02…",
          "2026-01-02/2026-10-30": "sha256:a31a…"
        }
      }
    ]
  },
  "outputs": {
    "records": [
      {
        "kind": "Dataframe",
        "version": "chartbook/v1",
        "id": "ftsfr/rate_forecast:forecast_panel",
        "ref": {
          "scope": "ftsfr",
          "pipeline": "rate_forecast",
          "kind": "dataframe",
          "name": "forecast_panel"
        },
        "pipeline": "ftsfr/rate_forecast",
        "location": { "kind": "file", "path": "./_data/forecast_panel.parquet" },
        "content_hash": "sha256:88fa…",
        "size_bytes": 1940220,
        "column_kinds": {
          "ds": "timestamp",
          "horizon": "int",
          "y_hat": "float"
        },
        "date_col": "ds",
        "as_of": "2026-10-30",
        "row_count": 48200,
        "rows": {
          "1990-01-02/1990-12-31": "sha256:1b40…",
          "2026-01-02/2026-10-30": "sha256:9c12…"
        }
      }
    ]
  }
}
```

### Schema rules

1. **Strict structural separation:** `inputs` and `outputs` are distinct top-level objects (and
   distinct fields `Lock.inputs` / `Lock.outputs` in Python), never mixed into one list.
   - `inputs` is omitted when the pipeline has no locked upstream dependencies.
   - `outputs` is omitted when the pipeline has no locked outputs.
   - If both would be empty (e.g., after `chartbook lock outputs --clear` in a standalone repo, or
     after removing the last dependency when no outputs are locked), `chartbook.lock` is removed.
2. **Fork-safe local identity matching for `outputs`:** When a repo has no explicit `[project] id`,
   `derive_pipeline_id()` derives an ID from `git origin` (e.g., `alice/crsp_treasury` on a GitHub
   fork) or the folder name (`crsp_treasury_main` on a ZIP download). Therefore, **`Lock.outputs`
   MUST always key and match records by local `(ref["kind"], ref["name"])`** (matching
   `snapshot.local_name(record)`), never by full pipeline-prefixed `record["id"]`. A fork or ZIP
   clone verifies identically without dirtying `chartbook.lock`.
3. **Compatible with `schemas/chartbook/v1/Dataframe.json`:**
   - Every record in `inputs.records` and `outputs.records` conforms to ChartBook's index record
     schemas, sorted by local asset reference `(ref["kind"], ref["name"])` (for `outputs`) or `id`
     (for `inputs`).
   - `outputs.records` uses **`column_kinds`** (`{"<name>": "<rowhash_kind>"}`, added as an optional
     property in `Dataframe.json` and `lock/v4.json`), **not** `"columns"` — `Dataframe.json`
     already defines `"columns"` as physical `[{"name", "dtype"}]` items with
     `"additionalProperties": false`.
   - `column_kinds` records Polars schema kinds from `rowhash.kinds_of(table.schema())` (`int`,
     `float`, `bool`, `text`, `binary`, `timestamp`, `duration`, `time`, `decimal`, `null`).
     Because `rowhash` resolves `"uint64"` and all-null `"null"` per-frame from cell values,
     `column_kinds` is used for **column-name fast-fail** and **post-mismatch type diagnostics**
     (see Section 6).
   - **No `"files"` listing in `outputs.records`:** Unlike snapshots of directories, `outputs`
     records omit the per-file `"files"` array so Hive-partitioned WRDS/TAQ directories with
     thousands of partition files never bloat git-committed `chartbook.lock`.
   - `location` includes `format` and `read_options` whenever declared in `chartbook.toml` (as
     `snapshot.asset_record()` already does).
4. **Output record fields for `Dataframe`:**
   - `content_hash` and `size_bytes` (exact file/folder/glob bytes, {mod}`chartbook.hashing`).
   - `date_col`, `as_of`, `row_count`, and `rows` (by period) — or `not_hashed` — identical to
     {doc}`pins-and-rebuilds` and {doc}`index-schema`.
   - `as_of` is **always** the data's own last timestamp in `date_col`, never a wall-clock
     timestamp. Undated dataframes have `"rows": {"all": "sha256:…"}` and no `as_of`.
5. **Licensing / privacy safety:** `outputs` records commit only SHA-256 digests, byte/row counts,
   column names/canonical kinds, and per-period min/max timestamps — never cell values or
   redistributable licensed data bytes.
6. **Cross-OS `content_hash` stability (with metadata-change escape hatch):**
   - When running `chartbook lock outputs`, if an existing locked dataframe has **identical rows
     and 0 newer rows** (`MATCH` in different Parquet bytes, e.g., macOS Polars 2.1 vs. Linux
     Polars 1.38), it is treated as **unchanged** and its `content_hash` / `size_bytes` are NOT
     rewritten.
   - **Exceptions where the record *does* update** (even if `content_hash` or rows match):
     1. Manifest reading metadata changed: `date_col`, `location.path`, `format`, or `read_options`
        differs from the locked record (e.g., user added `date_col = "date"` after locking an
        undated table and wants to upgrade `"all"` to period hashes).
     2. The dataframe is configured with `lock_output = "bytes"` (or `--strict-bytes` was passed),
        where exact bytes are the lock contract.
     3. The locked record has `not_hashed` and the table can now be hashed (or vice versa).

---

## 5. Which outputs are locked, by kind

| Asset kind | In `outputs` by default? | Checked by |
|---|---|---|
| **Dataframes** (file / folder / glob) | **Yes** | Exact bytes → logical column names → canonical `rows` up to `as_of` |
| **Dataframes** (DuckDB `table` / `query` without `path`) | **No** *(Phase 2; reported clearly as skipped)* | — |
| **Models** | **No** *(unless `lock_output = true`)* | Exact bytes (`content_hash`) |
| **Charts, notebooks, notes, plain files** | **No** *(unless `lock_output = true`)* | Exact bytes (`content_hash`) |
| **Claims and structured tables** | **No** *(already git-tracked plain text)* | `git diff` + `check_claims` |

**Why models aren't auto-locked in `outputs`:** Unlike `inputs` (where trained weights travel
byte-for-byte in a store), retraining a model locally rarely reproduces identical bytes.

### Manifest controls in `chartbook.toml`

Zero configuration is needed for the common case. Optional escape hatches:

```toml
[project]
lock_outputs = false         # opt whole pipeline out of automatic output locking (default: true)

[dataframes.ephemeral_debug]
path = "./_data/debug.parquet"
lock_output = false          # opt one dataframe out of outputs locking

[dataframes.exact_lookup]
path = "./_data/lookup.parquet"
lock_output = "bytes"        # require exact content_hash match (no row-hash or newer-row stand-in)

[files.raw_fed_csv]
path = "./_data/feds200628.csv"
lock_output = true           # opt any file-backed asset (file, model, chart, notebook, note) into outputs locking
```

**Uniform rule for `lock_output` vs. `lock`:**
- `lock_output` controls **this pipeline's `outputs` locking** across every file-backed asset kind:
  - Valid values: `true`, `false`, and (on dataframes only) `"bytes"`.
  - Defaults: `true` for file-backed dataframes; `false` for models, charts, notebooks, notes, and
    plain files. `lock = true` does not change this: many such files (a Plotly chart, an executed
    notebook) have other bytes at every build, and their owner could then make no snapshot.
- `lock = true` retains its existing meaning for **downstream `inputs` pinning** ({doc}`pins-and-rebuilds`).
- Opting a dataframe out via `lock_output = false` never prevents a downstream pipeline from
  pinning it in `inputs`.
- `[project] lock_outputs = true` is registered in `manifest.PROJECT_DEFAULTS` so unknown-key
  validation accepts it cleanly.

---

## 6. Verification cascade and verdict states

Verification runs **cheapest first**, reusing {mod}`chartbook.rowhash` and a store-independent
helper extracted from {mod}`chartbook.standins` (sharing `~/.chartbook/cache/rows/met/`):

1. **Existence check:** If the declared file/folder/glob does not exist on disk → **`UNBUILT`**.
2. **Exact byte check (`content_hash` via `HashCache`):** If `actual.content_hash ==
   expected.content_hash` → **`EXACT`** (<50 ms, zero rows read).
3. **Strict-bytes / non-row-hashed check:**
   - If `lock_output = "bytes"`, CLI `--strict-bytes`, or non-dataframe asset (`Model`/`File`/etc.)
     → **`MISMATCH`** (file bytes differ).
   - If expected record has `not_hashed`, OR is a dated 0-row table (`rows == {}`, which has no
     period hashes to verify against) → **`UNVERIFIABLE`** (reports why rows could not be verified,
     e.g., >256 columns or List/Struct column; distinct from corruption in messages, but treated as
     a failure in strict gates because exact bytes did not match).
   - *(Note: an undated 0-row table has `rows == {"all": "sha256:…"}`, which falls through to Step 5
     and verifies normally; an expected non-empty table whose actual file now has 0 rows is always
     **`MISMATCH`**.)*
4. **Logical column-name pre-check (via `rowhash.Table.schema()`, including Hive keys):**
   - **Never** fast-fails on raw Parquet footer dtypes (`Int32` vs `Int64`, `Date` vs `Datetime`,
     column order) AND **never** fast-fails on `column_kinds` before `hash_in` — Pandas writes an
     all-null column as `Float64` while Polars/Arrow writes it as `String`/`Int64`, and `rowhash`
     hashes both as `"null"` and says they match.
   - If `rowhash.Table.schema()` raises `rowhash.NotRead` (corrupt/unreadable file) →
     **`MISMATCH`**.
   - If `expected` records `column_kinds` and `set(actual_schema.keys()) !=
     set(expected["column_kinds"].keys())` → **`MISMATCH`** immediately (`missing column 'bidlo',
     extra column 'bid_low'`).
5. **Canonical period `rows` check (`rowhash.hash_in`, cached by expected record + `content_hash`):**
   - If `hash_in` raises `rowhash.NotHashed`:
     - If raised because an existing column changed to an unsupported type (e.g., `List`/`Struct`)
       while `expected` *was* hashed → **`MISMATCH`**.
     - If raised due to size/day/CSV/footer ceilings → **`UNVERIFIABLE`**.
   - Same rows, `0` newer rows → **`MATCH`** (*"rows match through 2024-12-31 (different file
     bytes)"*).
   - Dated table, same rows through `as_of`, `N > 0` newer rows → **`APPENDED`** (*"rows match
     through 2024-12-31 (+412 newer rows through 2025-03-14)"*; treated as `MISMATCH` only under
     `--strict-dates`).
   - Any period ≤ `as_of` differs, rows added/missing ≤ `as_of`, or undated (`"all"`) rows differ
     → **`MISMATCH`**, naming the differing periods, checking `column_kinds` to surface any
     human-readable type change (`column 'permno' is float, expected int`), and appending the
     pandas `__index_level_0__` hint if present.

### Diagnosing undated derived tables cleanly (`depends_on`)

A repository often pulls a **dated** raw dataframe (`raw_crsp`, `date_col = "date"`) and computes an
**undated** summary dataframe (`summary_stats`, no `date_col`) from it. When a replicator runs the
pull a month later, `raw_crsp` returns **`APPENDED`**, while `summary_stats` covers a longer sample
and its `"all"` hash changes.

**Design rules for this case:**

1. **Never silently slice local `data.load("raw_crsp")` to `chartbook.lock`'s `outputs.as_of`.**
   Unlike cross-pipeline reads (`data.load("fed:yields")`), where the cutoff sits cleanly at the
   upstream boundary, silently slicing a local file creates an internally inconsistent `_data/`
   folder (`raw_crsp.parquet` holds Nov 30 while `summary_stats.parquet` holds Oct 30), breaks
   `doit`/`make` mtime tracking, forces multi-pass `run → lock → run` refreshes, and fails for R,
   Stata, SQL, and `pd.read_parquet(data.path(...))`.
2. **How authors handle fixed-sample vs. living repos:**
   - **Fixed-sample paper/benchmark repo:** Put `END_DATE` in code/config (applied at the pull/query
     boundary), or split data-pull and analysis into two pipelines so cross-pipeline `data.load`
     slicing applies cleanly.
   - **Living pull repo:** Declare `depends_on = ["dataframe/raw_crsp"]` on `summary_stats` (using
     ChartBook's required `kind/name` grammar in `manifest.validate_depends_on()`). When an undated
     output `MISMATCH`es **and** any transitive local `depends_on` ancestor (cycle-safe BFS over
     local dataframes) is `APPENDED`, ChartBook keeps its verdict as **`MISMATCH`** (so strict
     gates `--frozen`, `snapshot`, `--check` never silently pass changed data) but labels it
     distinctly as **sample-extension drift**:
     ```text
     ! summary_stats: rows differ — depends on raw_crsp, which gained 412 newer rows after 2024-12-31
       (To match an exact historical sample, set an end date in code or split analysis into a downstream pipeline.)
     ```
3. **No hidden slicing in `data.py`:** Local `data.load()` always reads the full file on disk, and
   `data.as_of()` remains `None` for local dataframes.

---

## 7. Command behavior and exit codes

### Verdict exit-code matrix

| Command | `EXACT` / `MATCH` / `APPENDED` | `UNBUILT` | `UNVERIFIABLE` | `MISMATCH` *(incl. sample-extension drift)* | Orphaned output in `chartbook.lock` |
|---|---|---|---|---|---|
| **`chartbook run`** *(build)* | **0** | *(build already failed earlier)* | **0** *(warning)* | **0** *(prominent warning)* | **0** *(warning)* |
| **`chartbook run --no-output-lock`** | **0** | *(build already failed earlier)* | **0** *(warning)* | **0** *(warning)* | **0** *(warning)* |
| **`chartbook run --frozen`** | **0** | *(fails pre-build if unlocked; fails build if not written)* | **1** | **1** | **1** *(pre-build)* |
| **`chartbook run --snapshot`** | **0** | *(build already failed earlier)* | **1** *(refuses snapshot)* | **1** *(refuses snapshot)* | **1** *(refuses snapshot)* |
| **`chartbook snapshot`** | **0** | **0** *(not built, as today)* | **1** *(refuses snapshot)* | **1** *(refuses snapshot)* | **1** *(refuses snapshot)* |
| **`chartbook run --check`** | **0** | **0** *(listed under `not built yet`)* | **1** | **1** | **1** |
| **`chartbook lock --check`** | **0** | **0** *(notes `outputs: not built yet`)* | **1** | **1** | **1** |
| **`chartbook lock inputs --check`** | *(inputs only)* | *(inputs only)* | *(inputs only)* | *(inputs only)* | *(inputs only)* |
| **`chartbook lock outputs --check`** | **0** | **1** *(post-build gate)* | **1** | **1** | **1** |
| **`chartbook audit --check`** | **0** | **0** *(warned as `unbuilt`)* | **1** | **1** | **1** |

*(With `--strict-dates`, `APPENDED` is treated as `MISMATCH`. With `--strict-bytes`, `MATCH`,
`APPENDED`, and `UNVERIFIABLE` are treated as `MISMATCH`.)*

### Exact CLI surface (`chartbook lock`, replacing `chartbook pin`)

`chartbook lock` is a Click group (`invoke_without_command=True`):

- **`chartbook lock`** *(bare, no subcommand, no `--check`)*: prints concise help showing the two
  subcommands (`inputs`, `outputs`) and `--check` (and exits 0).
- **`chartbook lock --check [--strict-dates] [--strict-bytes] [--project-dir DIR]`**: read-only
  verification of `inputs` + any built `outputs`. Exits 0 on a fresh unbuilt clone (printing
  `outputs: not built yet` so CI can check `inputs` pre-build), exits 1 on any input problem or
  built-output `MISMATCH`/`UNVERIFIABLE`/orphan.
- **`chartbook lock inputs [NAMES...] [--update / -y] [--check] [--project-dir DIR]`**:
  - Touches **`inputs` only** (never modifies `outputs`).
  - Always locks any newly declared, unpinned `[dependencies]` without prompting.
  - For already-pinned dependencies (all, or `NAMES`), checks if newer snapshots exist:
    - Nothing moved → prints `No dependencies to pin.` (or `chartbook.lock is unchanged.`)
    - Something moved → prints the diff (`standins.since()`), then prompts `Update inputs in
      chartbook.lock? [y/N]` in an interactive TTY (or updates immediately with `--update` / `-y`).
    - Answering `N` (or running non-interactively without `--update`/`-y`) still writes any
      *newly added* unpinned dependencies while leaving existing pins untouched.
  - `--check` verifies `inputs` only (pre-build gate; exits 1 on missing/invalid inputs).
- **`chartbook lock outputs [NAMES...] [--update / -y] [--clear] [--as-is] [--check] [--strict-dates] [--strict-bytes] [--project-dir DIR]`**:
  - Touches **`outputs` only** (never modifies `inputs`).
  - **Without `--clear` / `--check`:**
    - Checks `built.py` (see Section 8.1): hard-refuses linked builds (`chartbook.links.toml`),
      refuses stale source edits unless `--as-is` is passed, skips check outside git repos or
      pipelines without `[scripts] build`.
    - Always locks newly declared, unlocked built outputs without prompting.
    - For already-locked outputs (all, or `NAMES`), computes diff against disk (pruning orphaned
      entries that were deleted/opted out in `chartbook.toml`, shown as `old_df: removed`).
    - **Partial builds (`--as-is` or missing file):** never silently drops an existing lock for an
      `UNBUILT` output — preserves its existing lock and prints a warning (and with explicit
      `NAMES`, leaves all unnamed outputs untouched).
    - Nothing changed (respecting cross-OS no-churn + metadata-change check) → prints `outputs in
      chartbook.lock are up to date.`
    - Existing outputs changed/removed → prints period-level diff, then prompts `Update outputs in
      chartbook.lock? [y/N]` in TTY (or updates immediately with `--update` / `-y`). Answering `N`
      still writes newly unlocked outputs while preserving existing locks.
  - **`--clear [NAMES...]`:** bypasses `built.py`; removes all (or named) entries from `outputs`;
    deletes `chartbook.lock` if `inputs` is also empty. Mutually exclusive with `--check`,
    `--update`, `--as-is`.
  - **`--check`:** verifies `outputs` only; exits 1 on `UNBUILT`, `MISMATCH`, `UNVERIFIABLE`, or
    orphaned entries.
- **`chartbook pin` redirect:** `_Main.parse_args()` prints a concise redirect naming
  `chartbook lock inputs` / `chartbook lock outputs` / `chartbook lock --check` (matching how
  `cli.py` handles removed `build`/`update`/`check`).
- **Options on `chartbook run`:**
  - `--no-output-lock`: skips post-build auto-locking of unlocked outputs; still verifies any
    already-locked outputs.
  - `--frozen`: checks inputs AND unlocked/orphaned verifiable outputs **pre-build** (failing fast
    before a slow pull!), runs the build, then verifies all locked outputs post-build (exits 1 on
    any `MISMATCH` or `UNVERIFIABLE`). Exempts opted-out outputs (`lock_outputs = false`,
    `lock_output = false`) and Phase-2 DuckDB table/query dataframes.
  - `--snapshot`: does **not** auto-lock unlocked outputs (so it never creates an untracked
    `chartbook.lock` that `snapshot.document_paths()` would miss); verifies all locked outputs
    post-build and refuses snapshot on `MISMATCH`/`UNVERIFIABLE`/orphan (or if `[policy.locks]
    require_outputs = true` and outputs are unlocked).
  - Non-`build` scripts (`chartbook run test`): skip output locking and output verification
    entirely.
  - `git` dependencies (`step.source == "git"` built inside `~/.chartbook/git`): never
    auto-lock outputs into the git cache; if the cloned repo commits `outputs` in its
    `chartbook.lock`, run post-build verification and warn on drift.
  - `--upstream`: if building an upstream local path dependency auto-locks outputs in its
    `chartbook.lock`, set `wrote_lockfile = True` so `run.py` prints the commit reminder for that
    folder.

### Helpful tips emitted when locking outputs

When auto-locking in `chartbook run` or running `chartbook lock outputs`:
- **Missing `date_col`:** If a dataframe has no `date_col` in `chartbook.toml` but its schema
  contains a `Date`/`Datetime` column, print a tip explaining that adding `date_col` allows newer
  appended dates to pass verification.
- **Pandas unnamed index (`__index_level_0__`):** Emit `rowhash.index_column_said()`.
- **Unhashable table (`not_hashed`):** Print why (`>256` columns, `List`/`Struct`, `>128 MB`/day,
  etc.) and note that cross-machine verification falls back to exact bytes only.

---

## 8. Integration with ChartBook internals

### 8.1 `built.py` (build note & clean-source guard)

Four concrete rules make `built.py` completely consistent across all flows:

1. **Omit `chartbook.lock` from `built.source_files()` whenever `inputs` is empty:**
   - If `chartbook.lock` does not exist OR has an empty `inputs` section, `built.source_files()`
     omits `"chartbook.lock"` altogether.
   - If `chartbook.lock` has a non-empty `inputs` section, `built.source_files()` includes
     `"chartbook.lock"` hashed over a **canonical JSON projection of `inputs` only** (ignoring
     `outputs`).
   - Result: on a standalone repo, `chartbook run` auto-creating `chartbook.lock` never triggers
     `chartbook.lock (new)` in `built.changed_by_the_build()` or `chartbook snapshot`; and
     `chartbook lock outputs --clear` deleting `chartbook.lock` never triggers `chartbook.lock
     (gone)`. Modifying `inputs` *still* invalidates the build note, as required.
2. **Never auto-lock linked builds in `chartbook run`:** Post-build auto-locking checks
   `built.linked(left)` and `links.followed(directory)`. If any dependency link is active or
   inherited, auto-locking is skipped with a 1-line notice.
3. **`chartbook lock outputs` build-note guard:**
   - **Hard-refuses** (no `--as-is` override) if `built.linked(left)` or active
     `chartbook.links.toml` is present — uncommitted local dependency overrides can never be frozen
     into `chartbook.lock`.
   - **Refuses with `--as-is` override** if the pipeline is in a git repo with `[scripts] build`
     and `built.check()` reports `differ` / `began` / `none`.
   - **Skips staleness refusal** outside a git repo (where `built.began()` returns `None`) or in a
     pipeline with no `[scripts] build`.
   - `chartbook lock outputs --clear` always bypasses `built.py`.
4. **Order in `chartbook run`:** `built.finished(noted)` is written **before** post-build output
   locking/verification so a long pull's build note is never left in `"began"` state if verification
   warns or fails under `--frozen`.

### 8.2 Zero-store guarantee, `store gc`, and existing `Lock` callers

- **Zero-store guarantee:** `lock_outputs()`, `clear_outputs()`, and `verify_outputs()` **never**
  instantiate `default_store()` or touch `~/.chartbook/store/`, so standalone repos work cleanly
  with no store or a read-only store.
- **`store gc` & notes:** `Lock.hashes()`, `Lock.snapshots()`, `Lock.labelled()`,
  `pins_for_note()`, and `plan_gc()` read **only `Lock.inputs`**. Standalone pipelines with empty
  `inputs` never write machine root notes into `~/.chartbook/store/_chartbook/roots/`.
- **Preserving `outputs` during input syncs:** `lock._sync_now()` and `_sync_body()` MUST preserve
  `before.outputs` when rewriting `inputs`, and only remove `chartbook.lock` when *both* `inputs`
  and `outputs` are empty.
- **Updating all `Lock` consumers:** Provide clean `Lock.inputs` (`dependencies`, `assets`) and
  `Lock.outputs` (`records` keyed by `(kind, name)`) APIs, and update all 11 existing readers
  (`audit.py`, `check.py`, `index.py`, `lineage.py`, `links.py`, `missing.py`, `models.py`,
  `resolve.py`, `reviews.py`, `run.py`, `snapshot.py`) — specifically fixing `snapshot._inputs()`
  (`snapshot.py:3607`), which currently parses raw `json.loads(...)["records"]` instead of calling
  `lock.read_lock()`.
- **`requires_chartbook` floor & merge-conflict remedy:** Update `lock.SCHEMA = "chartbook/lock/v4"`,
  `lock.SINCE`, `lock.see_to_the_floor()` (called by both `lock inputs` and `lock outputs`),
  `check._asks_for_too_little()`, and `lock._not_json_remedy()` (naming `chartbook lock`).

### 8.3 `snapshot.py`

- `chartbook snapshot` checks locked `outputs` against disk before copying files into the store:
  `EXACT`, `MATCH`, and `APPENDED` pass; `MISMATCH`, `UNVERIFIABLE`, and orphaned outputs refuse
  with a clear message telling the author to run `chartbook lock outputs --update` and commit first.
- `snapshot.document_paths()` continues to bundle git-tracked `chartbook.lock` into
  `snapshot.documents`.
- When `chartbook run --snapshot` builds a dependency or local checkout, post-build output
  verification catches historical revisions immediately inside the data-pull repo.

### 8.4 `audit.py` and `check.py`

- **`chartbook audit`:** Add a pipeline-level `output_locks` section on `AuditReport` evaluated
  for **every pipeline** (including standalone data-pull repos with zero `[claims.*]` or
  `[tables.*]`, where `audit.py` previously walked zero targets and returned `ok = True`!). When an
  explicit target is audited (`chartbook audit claim/x`), report verification status for every
  local dataframe in that target's upstream cone. Wire `MISMATCH`, `UNVERIFIABLE`, orphaned locks,
  and `[policy.locks]` violations into `AuditReport.ok` and `--check` / `--json`.
- **`chartbook run --check`:**
  - Always validates `chartbook.lock` structure, git-tracked status (unless `--allow-untracked`),
    orphaned `outputs`, `date_col` alignment, and `[policy.locks] require_outputs`.
  - When outputs exist on disk, verifies them (using `HashCache` + `~/.chartbook/cache/rows/met/`;
    note that cold-cache row-hashing on a 28M-row table with different Parquet bytes can take
    several seconds, after which repeated checks take milliseconds).
  - When outputs are `UNBUILT` (fresh CI clone without WRDS credentials), lists them under
    `not built yet` and passes.

### 8.5 `rowhash` caching (`rows/fields/`)

Hashing a 28M-row table takes ~7–29 s ({doc}`pins-and-rebuilds`, "What it costs"). Today
`~/.chartbook/cache/rows/met/` caches *comparisons* `(expected, actual_content_hash) -> Compared`
(used by `hash_in`), but not *single-file period hashes* `rowhash.fields_of()`.

Add a content-addressed cache at **`~/.chartbook/cache/rows/fields/<key>.json`** keyed by
`(REMEMBERED_AS, __version__, rowhash.FORM, content_hash, date_col, resolved_format,
effective_read_options, location)` (including the resolved format and location path/extension so
`.csv` vs. `.tsv` never collides when `format` is `None`):
- Speeds up `run` auto-lock / `lock outputs` → `snapshot` / `run --check` / `audit` on the same
  file bytes (<10 ms on cache hit).
- Verification of already-locked outputs against different bytes continues to use `rows/met/` via
  `rowhash.hash_in()`.

### 8.6 `[policy]` enforcement and incentives

Following ChartBook's *"policy owns requiredness"* rule and existing `[policy.<subtable>]`
nesting (`manifest._resolve_policy()`):

- **Zero-config nudge:** When outputs are unlocked after a run (with `--no-output-lock`), `chartbook
  run` prints a 1-line hint naming `chartbook lock outputs`; with `lock_outputs = false` it says nothing. Once locked, every `chartbook run` displays the live `✓ Verified`
  summary.
- **Optional org/catalog CI gate:**
  ```toml
  [policy.locks]
  require_outputs = true
  ```
  When enabled, `chartbook run --check`, `chartbook audit --check`, and `chartbook snapshot`
  require every verifiable dataframe to be locked in `chartbook.lock`'s `outputs`. Catalog/policy
  `require_outputs = true` overrides a pipeline's `[project] lock_outputs = false` (per-asset
  `lock_output = false` remains an explicit per-table exemption for genuinely ephemeral tables).

### 8.7 Known limitations (explicitly documented)

- **`rowhash` size/type ceilings (`not_hashed`):** Tables with >256 columns (e.g. wide Compustat
  `funda`), >128 MB in a single day (e.g. TAQ/OptionMetrics), List/Struct columns, >32 MB CSVs, or
  Arrow IPC files cannot be row-hashed yet; cross-machine byte differences report `UNVERIFIABLE`.
- **Floating-point ULP drift (`1e-16`):** Raw vendor pulls (WRDS, CRSP, FRED) match bit-for-bit,
  but derived numerical outputs using BLAS/LAPACK or parallel reductions can differ by 1–10 ULPs
  across Apple Silicon Accelerate vs. Linux OpenBLAS/MKL. Exact `rowhash` is designed primarily for
  raw/cleaned data pulls and deterministic transforms; approximate numeric tolerances are out of
  scope for SHA-256 `rows/v1`.
- **Non-causal dated transforms:** Even a dated table whose values depend on the full sample (e.g.
  full-sample standardization, PCA, two-sided HP filter) will change historical periods when newer
  dates arrive; use an explicit `END_DATE` for fixed-sample replication.

---

## 9. Order of work

1. **Shared local-table comparison + `fields` cache (`rowhash.py`, `standins.py`):**
   - Add `~/.chartbook/cache/rows/fields/` cache for `rowhash.fields_of()` keyed by resolved format,
     read options, location, `date_col`, and `content_hash`.
   - Extract store-independent `compare_local_table(expected, table, actual_content_hash)` from
     `standins.py`, with column-name fast-fail, post-mismatch `column_kinds` diagnostics, and
     `UNVERIFIABLE` state.
2. **Lockfile `v4` schema & core API (`lock.py`, `schemas/chartbook/lock/v4.json`, `schemas/chartbook/v1/Dataframe.json`):**
   - Add optional `column_kinds` to `Dataframe.json`; create `lock/v4.json`.
   - Split `Lock` into `inputs` and `outputs` (matching `outputs` by local `(kind, name)`);
     preserve `before.outputs` in `_sync_now()`; add `lock_outputs()`, `clear_outputs()`, and
     `verify_outputs()` (zero-store, cross-OS no-churn + metadata-change check, transitive
     `depends_on` sample-extension drift diagnosis).
   - Update all 11 existing `Lock` readers (`audit`, `check`, `index`, `lineage`, `links`,
     `missing`, `models`, `resolve`, `reviews`, `run`, `snapshot` — including `snapshot._inputs()`).
   - Ensure `Lock.hashes()`, `store gc`, and store notes read `inputs` only.
3. **`built.py` and `snapshot.py` integration:**
   - Omit `chartbook.lock` from `built.source_files()` when `inputs` is empty; hash canonical
     `inputs` projection when non-empty.
   - Enforce `built.py` link/staleness guard in `lock_outputs()` (hard-refuse links, `--as-is` for
     stale git builds, skip non-git/no-build pipelines) and skip auto-locking linked builds in
     `run.py`.
   - Enforce output verification (`EXACT`/`MATCH`/`APPENDED` pass; `MISMATCH`/`UNVERIFIABLE`/orphan
     refuse) in `snapshot.make()`.
4. **CLI (`cli.py`, `run.py`):**
   - Implement `chartbook lock` group (`lock inputs`, `lock outputs [--clear] [--update/-y]
     [--as-is]`, `lock --check`, `--strict-dates`, `--strict-bytes`) and `_Main.parse_args()`
     redirect from `chartbook pin`.
   - Wire pre-build `--frozen` checks and post-build auto-lock / auto-verify into `chartbook run`,
     `--no-output-lock`, `--frozen`, `--snapshot`, `--upstream`, and `git` dependencies.
5. **Manifest, CI & audit (`manifest.py`, `check.py`, `audit.py`):**
   - Register `[project] lock_outputs`, per-asset `lock_output`, and `[policy.locks]
     require_outputs` in `manifest.py`.
   - Wire output-lock checks into `chartbook run --check` and pipeline-level + cone-level
     verification into `chartbook audit [--check] [--json]`.
6. **Docs & end-to-end tests:**
   - Tests covering standalone WRDS/FRED simulation (exact match, cross-writer match, fork/ZIP
     clone, appended dates, historical revision, column add/remove/type change, all-null column
     Pandas vs. Polars, undated `depends_on` drift, `not_hashed`, 0-row tables, `date_col`
     upgrade, `--clear`, `built.py` + `snapshot`, `chartbook.links.toml`, `run --frozen`, `check`,
     and `audit`).
   - Update user guide, CLI reference, and `docs_src/design/overview.md`.
