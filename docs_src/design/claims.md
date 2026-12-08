# Design: claims

```{note}
A design document specifying `claim` as a first-class ChartBook asset. Read {doc}`references`,
{doc}`units-and-types`, and {doc}`cross-links` alongside this document, and
{doc}`reviews-and-audit` for hash-bound review logs and Layer 1 pedigree auditing. New to the
project? Start with {doc}`overview`.

Status: **decided 2026-12-07 for ChartBook 0.7.0 (Slices 2 & 3 of {doc}`plan-0.7.0`).** All
core directions below were settled with the maintainer; implementation details marked *proposed*
await review on PRs. For the full motivation narrative and worked FINM 32800 / Empirical PaperLib
examples, see {doc}`claims-idea`.
```

## 1. The problem and the defining boundary

Today, a ChartBook pipeline stops at binary Parquet tables, HTML charts, notebooks, and trained
models. The moment an analyst—or an AI coding agent—extracts a headline number, regression table, or
qualitative takeaway into prose or LaTeX, it detaches from the asset graph:

- Binary Parquet snapshots cannot be read or diffed in `git diff`.
- Downstream repos cannot cite a headline figure from an upstream WRDS/CRSP pipeline without
  sharing a Parquet store or running the upstream code with private credentials.
- Refreshing data for a new edition turns prose reports (like a 104-page, 70-exhibit class report)
  into a manual fact-checking marathon.

**The defining rule separating `[dataframes.*]` and `[claims.*]` (*decided 2026-12-07*):**

| | `[dataframes.*]` | `[claims.*]` |
|---|---|---|
| **Role** | Working datasets (large, often binary Parquet/DuckDB) | Finished empirical assertions, summary numbers, vectors, and small paper tables |
| **Git status** | Typically gitignored; shared via `~/.chartbook/store` | **Must be committed raw in git as plain text** (TOML + small keyed CSV) |
| **Upstream access** | Requires shared store or running upstream code | Readable, diffable, citable, and auditable directly from git (`mode = "claims"`) without running upstream code |

**Why one word (`claim`, not `fact`):** Every verified descriptive datum (*"10Y yield peaked at
4.94% on Oct 19, 2023"*) is cleanly a `claim`, whereas statistical estimates with standard errors,
policy interpretations, unreviewed drafts, AI-proposed findings, and stale entries are never
comfortably called "facts." `"Fact"` / `"cleared for publication"` becomes a user or catalog
`[policy]` status over claims ({doc}`reviews-and-audit`).

---

## 2. Manifest syntax and flexible repository layout

*Decided 2026-12-07.*

### 2.1 Minimal claim (zero numbers required)

A claim does **not** require data files, units, or numbers. The minimal valid claim is pure prose—an
ID and a `body`:

```toml
[claims.trace_reporting_stable]
body = "TRACE corporate bond reporting lags did not materially change in 2023 Q3."
```

- **Claim IDs:** Follow ChartBook's standard asset-name pattern `[A-Za-z0-9._-]+`. Both semantic
  slugs (`claim/peak_10y_yield`) and numeric slugs (`claim/0042`, helpful for third-party
  fact-checkers) are valid natively; there is no separate `code`/`number` field.
- **`name`:** Optional; defaults from the key (`trace_reporting_stable` $\to$ `"Trace Reporting
  Stable"` or key display, matching other asset tables).
- **Prose format (`body` or `body_path`):** Exact same Markdown + `$...$` / `$$...$$` LaTeX math
  rules as `docs`, `[notes]`, `docs_src/site/*.md`, and notebook Markdown cells. TOML literal
  strings (`'...'` / `'''...'''`) avoid double-escaping LaTeX backslashes. `body` and `body_path`
  are mutually exclusive.
- **No `{{ var }}` template placeholders in `body`:** Prose always hand-writes human-readable
  numbers linked via `[4.98%](#peak_yield)` ({doc}`cross-links`), and ChartBook **never** mutates
  `chartbook.toml`. When a value drifts past its written decimal precision, `chartbook check` /
  `chartbook run` fails loudly so a human re-verifies both the number *and* the surrounding wording.

### 2.2 Full `[claims.<name>]` manifest table

```toml
[claims.recession_spread_clear]
name = "10Y-3M spread remains positive"
description = "Monthly-average 10Y-3M Treasury spread from FRED."
body = "The 10y-3m monthly spread stood at [0.90 pp](#spread_monthly_oct) in [October 2026](#spread_date)."
derived_from = ["fred", "chart/recession_signals"]
data_path = "./claims/data/recession_signals.toml"
verified_by = [
    { tool = "pytest", target = "tests/test_recession_signals.py::test_spread_sign" },
]
tags = ["Macro", "Yield Curve"]
docs_path = "./docs_src/claims/recession_spread_clear.md"   # optional extended write-up
```

| Field | Required | Meaning |
|---|---|---|
| `body` or `body_path` | yes | The claim text (Markdown + LaTeX math + `#key` / `cb:` links). Mutually exclusive |
| `name`, `description`, `tags` | no | Standard asset metadata |
| `derived_from` | no | **Objective construction lineage only**: list of asset references (dataframes, charts, models, notebooks, files, and upstream `claim/...`s). Strictly acyclic (a DAG). **No** subjective `supports`/`contradicts`/`equivalent` keywords |
| `data_path` | no | Relative path to a git-tracked TOML file holding this claim's values (mutually exclusive with `table_path` and inline `values`) |
| `table_path` | no | Relative path to a git-tracked small keyed CSV file (requires `key_col`; mutually exclusive with `data_path` and inline `values`) |
| `key_col` | with `table_path` | Column in the CSV whose values are unique row keys (`#row/col`) |
| `units` | no | Per-column canonical unit map for `table_path` CSVs, e.g. `{ alpha = "pct/mo", r2 = "decimal" }` ({doc}`units-and-types`) |
| `bounds` | no | Optional per-column bound map for `table_path` CSVs, e.g. `{ r2 = "probability" }` |
| `values` | no | Inline TOML subtable `[claims.x.values]` for tiny static constants (mutually exclusive with `data_path` / `table_path`). Emits a gentle non-blocking tip if it grows long (*proposed threshold: >15 keys or >40 lines*) |
| `verified_by` | no | List of automated test/proof checks attached to this claim ({doc}`reviews-and-audit`) |
| `docs` or `docs_path` | no | Optional extended write-up beyond `body` |
| `provenance_path` | no | Optional git-tracked lightweight provenance stamp recording upstream dataframe hashes and `as_of` dates when the claim was generated (*proposed*, Section 7.3) |

*Note on progressive tracks (*decided 2026-12-07*):* There is **no** required `track = "..."` field.
ChartBook infers a claim's rigor level automatically from which fields it fills in (Plain prose,
Grounded quantitative, Statistical estimate, Automated verifier), and `[policy]` enforces whatever a
catalog requires.

### 2.3 Multi-file claim manifests & flexible folder convention

Small pipelines declare `[claims.*]` directly in `chartbook.toml`. Large reports (such as a 70-exhibit
collaborative report) can split claim declarations across files using `[project] claims`:

```toml
# chartbook.toml
[project]
claims = ["./claims/*.toml"]   # optional list of relative paths or globs (sorted deterministically)
```

- Each included file holds standard `[claims.<name>]` tables (no `[project]` or `[dependencies]`
  tables allowed in included files).
- Duplicate claim IDs across `chartbook.toml` and included files are a hard manifest error.
- **Recommended (not enforced) folder convention:**
  - `./claims/` — included claim manifest files (e.g., `01_economy.toml`, `02_credit.toml`)
  - `./claims/data/` (or `./claims/_data/`) — code-generated, git-committed TOML & CSV claim data
  - `./claims/reviews/` — append-only, git-committed review logs ({doc}`reviews-and-audit`)
- **The single hard invariant:** every file referenced by `claims`, `body_path`, `data_path`,
  `table_path`, and `provenance_path` **must be git-tracked (not gitignored)** when running
  `chartbook snapshot`, `chartbook pin`, or `chartbook check` (unless `--allow-untracked` is passed
  during local drafting). Plain text in git is the whole contract.

---

## 3. Plain-text data formats & co-located `{ value / values, unit }` grammar

*Decided 2026-12-07.* Two plain-text formats—TOML and small keyed CSV—cover every empirical shape
while keeping types co-located right next to numbers and sharing identical `#key/subkey` addressing.

### 3.1 TOML (`data_path` or inline `[claims.x.values]`)

| Shape | How it is written | How it is cited (`#part`) |
|---|---|---|
| Untyped scalar | `n_obs = 14200` | `[14,200](#n_obs)` |
| Untyped date | `peak_date = 2023-10-19` | `[October 19, 2023](#peak_date)` |
| Typed scalar / estimate | `alpha = { value = -0.00341, unit = "decimal", se = 0.00142, p_value = 0.016, n = 348 }` | `[−0.34%](#alpha)`, `[0.14%](#alpha/se)`, `[0.016](#alpha/p_value)` |
| Untyped list | `months = ["2024-07", "2024-08"]` | `[2024-07](#months/0)` |
| Typed positional vector | `irf = { values = [0.0, -0.12, -0.34], unit = "pct" }` | `[−0.34%](#irf/2)` |
| Typed labeled vector (inline or multiline) | `yield_curve = { unit = "pct", values = { "2y" = 4.55, "10y" = 4.94 } }` | `[4.94%](#yield_curve/10y)` |

Multiline form for longer labeled vectors (identical parsed representation):

```toml
# claims/data/peak_10y_yield.toml — generated by code, committed in git
peak_yield = { value = 4.98142, unit = "pct" }
peak_date  = 2023-10-19

[yield_curve]
unit = "pct"
[yield_curve.values]
"3m"  = 5.48
"2y"  = 5.16
"10y" = 4.98
"30y" = 5.10
```

**Parsing rule:** A TOML table whose keys are a subset of `{ value, unit, se, ci, p_value, n,
bounds, range, note }` (with `value` present) is a **typed scalar / estimate**. A TOML table with
`values` (list or flat key$\to$value table) plus optional `{ unit, bounds, range, note }` is a
**typed vector**. Unknown keys inside a typed value/vector table raise a clear validation error.
Nested tables without `value`/`values` are refused (use `table_path` CSV for 2D structures).

### 3.2 Small keyed CSV (`table_path` + `key_col`)

For 2D paper tables (e.g. Fama–French 1993 Table 6, 25 Size $\times$ B/M portfolios) and
multi-column curves (IRFs with point estimate + lower/upper confidence bands):

```csv
portfolio,alpha,t_alpha,r2
S1B1,-0.34,-2.91,0.91
S1B5,0.12,1.18,0.94
S5B5,-0.04,-0.42,0.89
```

```toml
[claims.table6_published]
table_path = "./claims/data/table6_published.csv"
key_col    = "portfolio"
units      = { alpha = "pct/mo", t_alpha = "stat", r2 = "decimal" }
body       = "Fama & French (1993) Table 6 reports small-growth alpha of [−0.34%](#S1B1/alpha)."
```

- Every row key in `key_col` must be non-empty, unique, and match `[A-Za-z0-9._-]+`.
- Every column header must match `[A-Za-z0-9._-]+`.
- **Size guardrail (*proposed*):** `chartbook check` warns if a claim CSV exceeds 5,000 cells or
  1 MB (suggesting a `[dataframes.*]` asset instead; non-blocking unless `[policy]` sets a cap).
- **Zero-dependency non-Python authoring:** R (`write.csv`), Stata (`export delimited`), Julia, and
  shell scripts write plain CSV natively, and emit canonical TOML via `chartbook claims write`.

---

## 4. Addressing & the `#part` rule

Adding `claim` to `KINDS` and `"claim": "claims"` to `KIND_TABLES` in `chartbook/refs.py` makes all
existing reference forms work identically ({doc}`references`):

```text
claim/peak_10y_yield                                   local claim
claim/peak_10y_yield#peak_yield                        scalar value inside it
claim/ff_alpha#alpha/se                                standard error subfield
claim/irf_gdp#irf/2                                    positional vector element (0-indexed)
claim/peak_10y_yield#yield_curve/10y                   labeled vector element
econlib/fama_french_1993:claim/table6_ff3#S1B1/alpha   one cell (row, col) of a CSV table
```

**Strict `#part` rule (*decided 2026-12-07*):** `#part` **always** addresses data keys inside the
claim's payload (`values` / `data_path` / `table_path`), and **never** built-in claim metadata
(`body`, `name`, `description`, `derived_from`). That guarantees zero namespace collisions if a
claim's data happens to contain a key named `description` or `name`. Metadata is read via
`claims.meta()` / `chartbook claims show` / `index.json`.

---

## 5. Python and CLI front doors (`chartbook.claims`)

*Decided 2026-12-07.* Mirroring `chartbook.data` and `chartbook.models`, `chartbook.claims` is the
typed Python front door for reading and writing claims (deferring Pydantic-style `Schema` /
`Annotated` class wrappers to post-`0.7.0`).

### 5.1 Python API (`chartbook/claims.py`)

```python
from chartbook import claims

# 1. Writing typed claim data from an analysis script (atomic write; never touches chartbook.toml)
claims.write(
    "real_yields_breakevens",
    {
        "dgs10_peak": claims.val(4.9412, unit="pct"),
        "dgs10_yoy": claims.val(0.83, unit="pp"),
        "alpha": claims.val(-0.00341, unit="decimal", se=0.00142, p_value=0.016),
        "yield_curve": claims.vec({"2y": 4.55, "10y": 4.94}, unit="pct"),
        "n_obs": 14200,
    },
)

# 2. Reading local or pinned cross-pipeline claims (for downstream analysis OR LaTeX formatting)
c = claims.load("real_yields_breakevens")
c["dgs10_peak"].value            # 4.9412
c["dgs10_peak"].unit             # "pct"
c["alpha"].as_unit("bps")        # -34.1  (raises UnitError on dimension mismatch)
c["alpha"].se                    # 0.00142
c["yield_curve"]["10y"].value    # 4.94

# Direct single-part lookup (local or cross-pipeline)
val = claims.get("ftsfr/fed_yield_curve:claim/peak_10y_yield#peak_yield")

# CSV-backed claim: supports row/col access AND Polars DataFrame conversion
t6 = claims.load("econlib/fama_french_1993:claim/table6_published")
t6["S1B1"]["alpha"].as_unit("bps/mo")   # -34.0
df = t6.to_dataframe()                  # polars.DataFrame for formatting scripts

# Raw file path (for custom readers or doit/make file_dep)
p = claims.path("real_yields_breakevens")
```

- `claims.write(name, payload)` resolves the declared `data_path` (creating parent dirs if needed,
  just like `data.path()`), validates units and bounds before writing, and writes canonical, sorted,
  cleanly diffable TOML atomically (via temp file + rename). If the claim uses `table_path`, passing
  a Polars/Pandas DataFrame or list of dicts validates `key_col` uniqueness and writes canonical CSV.
- `claims.load(ref)` returns a `ClaimData` object (works locally against working tree, or against
  pinned copies via `chartbook.lock` + store for cross-pipeline references).

### 5.2 CLI surface (and `chartbook install agents`)

| Command | Behavior |
|---|---|
| `chartbook ls claims [--json]` | List all declared claims with ID, name, data format, and quick check status |
| `chartbook claims show <ref> [--json]` | Display claim `body`, metadata, values/table, `derived_from`, and recent reviews |
| `chartbook claims get <ref> [--as <unit>] [--json]` | Print the resolved value (or converted value) for a `#part` — script-friendly for R/Stata/shell |
| `chartbook claims write <name> --set k=v ...` / `--from-json <path>` | Emit canonical TOML/CSV to the claim's declared `data_path` / `table_path` from any language |
| `chartbook claims audit [<ref>] [--json] [--check]` | Run Layer 1 deterministic pedigree & review audit ({doc}`reviews-and-audit`) |
| `chartbook claims check-tex <paths...>` | Check `\cbcheck{val}{ref}` macros in `.tex` files and optionally emit an auto-numbered fact-checker appendix (`--appendix <path>`) |

`chartbook install agents` updates `agents_section.md` and the Claude Code skill to teach coding
agents these exact commands.

---

## 6. LaTeX and presentation separation

*Decided 2026-12-07.* ChartBook does **not** build a LaTeX table-layout engine (replacing
`great_tables`, `modelsummary`, `pyfixest`, `booktabs`, or `esttab`). Instead:

1. **Tables:** User analysis scripts compute results and write committed claim TOML/CSV via
   `claims.write()`. Separate user formatting scripts (Python, R, Stata) read `claims.load(...)` and
   emit bespoke `\begin{tabular}...\end{tabular}` fragments `\input` into `report.tex`'s
   `\begin{table}` environment (keeping captions/labels in `report.tex` and allowing coauthors to
   tweak table layout without re-running raw data pipelines!).
2. **LaTeX prose verification (`\cbcheck`):** Authors define a 1-line no-op LaTeX macro in their
   preamble (`\newcommand{\cbcheck}[2]{#1}` — optional second version can print margin citation IDs
   in draft mode!) and wrap numbers in `.tex` prose:
   ```latex
   The 10y-3m monthly spread stood at \cbcheck{0.90}{recession_spread_clear#spread_monthly_oct}
   percentage points in \cbcheck{October 2026}{recession_spread_clear#spread_date}.
   ```
   `chartbook claims check-tex` (also invoked automatically by `chartbook check` when `[project]
   tex_files = ["./reports/**/*.tex"]` is declared) parses every `\cbcheck{written}{ref[?query]}`
   using the **exact same** `chartbook.units` + `chartbook.crosslinks` checker as Markdown prose,
   and can emit an **auto-numbered fact-checker appendix** listing every cited claim, exact
   precision, hash, and upstream lineage in document order.

---

## 7. Hashing, `chartbook.lock`, and `mode = "claims"` dependencies

*Decided 2026-12-07.*

### 7.1 Dual hashes on every claim (`definition_hash` and `content_hash`)

To support reviews that survive routine data refreshes ({doc}`reviews-and-audit`), every claim has
two canonical SHA-256 hashes computed in `chartbook/hashing.py`:

1. **`definition_hash`** (`"sha256:..."`): SHA-256 of canonical JSON encoding the claim's
   human-authored specification: `body` text (or `body_path` bytes), `derived_from` (sorted),
   `key_col`, `units`, `bounds`, and `verified_by`. Changes when prose, methodology, lineage, or
   unit contracts change—**does not change** when only numbers in `data_path`/`table_path` refresh
   within valid prose precision.
2. **`content_hash`** (`"sha256:..."`): SHA-256 combining `definition_hash` and the exact bytes of
   the claim's data payload (`data_path`, `table_path`, or canonicalized inline `values`). Every
   lockfile pin and value-level review binds to `content_hash`.

### 7.2 `chartbook.lock` pins claims by default

Updating the by-kind table in {doc}`pins-and-rebuilds`:

| Kind | In `chartbook.lock` (`chartbook/lock/v2`) | Checked by |
|---|---|---|
| Dataframes | Yes | Same file; else same rows up to `as_of` |
| Models | Yes | Same file |
| **Claims** | **Yes (by default, on both full and `mode = "claims"` deps)** | **Same `content_hash`** (committed plain text is byte-deterministic across machines!) |
| Charts, notebooks, notes, files | No, unless `lock = true` | Same file, when locked |

Because claims are tiny committed plain text, pinning them by default never hits the rebuild
problems charts and notebooks had in `0.6.0`.

### 7.3 Claim-only dependencies (`mode = "claims"`)

```toml
[dependencies]
# Full dependency: pins dataframes, models, AND claims (requires store or upstream build)
"ftsfr/fed_yield_curve" = { git = "https://github.com/ftsfr/fed_yield_curve", rev = "a1b2c3d" }

# Claim-only dependency: fetches committed claims from git only; zero Parquet store or build
"ftsfr/crsp_treasury"   = { git = "https://github.com/ftsfr/crsp_treasury", rev = "9f8e7d6", mode = "claims" }
```

- Reuses `chartbook/gitcache.py`, `chartbook/lock.py`, and the local store directly: fetches the git
  commit into `~/.chartbook/git/`, parses the upstream manifest's `[claims.*]` and copies only the
  tiny git-tracked claim files (`body_path`, `data_path`, `table_path`, `provenance_path`, review
  files) into the store, and pins each claim's `content_hash` in `chartbook.lock`.
- **Never executes upstream build scripts** and **never requires `chartbook trust`** or WRDS /
  database credentials!
- Attempting to load a `dataframe`, `model`, or `chart` from a `mode = "claims"` dependency fails
  loudly with an actionable error telling the user to remove `mode = "claims"` (and pin a snapshot).
- Also supported for `path` dependencies (`{ path = "../other", mode = "claims" }`), pinning only
  the upstream's committed claims without requiring it to be built.
- *Optional provenance stamp (`provenance_path`, proposed):* An upstream pipeline can emit a tiny
  git-tracked TOML stamp alongside its claim data recording the pinned/local dataframe hashes and
  `as_of` dates that produced the claim, allowing downstream `chartbook claims audit` to trace
  transitive upstream data hashes even across `mode = "claims"` boundaries.

---

## 8. In `index.json`, `snapshot.json`, and Catalog Sites

### 8.1 `Claim` record (`schemas/chartbook/v1/Claim.json`)

```json
{
  "kind": "Claim",
  "version": "chartbook/v1",
  "id": "ftsfr/fed_yield_curve:claim/peak_10y_yield",
  "ref": {
    "scope": "ftsfr",
    "pipeline": "fed_yield_curve",
    "kind": "claim",
    "name": "peak_10y_yield"
  },
  "pipeline": "ftsfr/fed_yield_curve",
  "name": "Peak 10-Year Treasury Yield",
  "body": "The 10-year yield peaked at [4.98%](#peak_yield) on [October 19, 2023](#peak_date).",
  "location": {
    "kind": "file",
    "path": "./claims/data/peak_10y_yield.toml",
    "resolved_path": "/work/fed_yield_curve/claims/data/peak_10y_yield.toml"
  },
  "data_format": "toml",
  "definition_hash": "sha256:1a2b…",
  "content_hash": "sha256:7f3a…",
  "inputs": ["ftsfr/fed_yield_curve:treasury_rates"],
  "values": {
    "peak_yield": { "value": 4.98142, "unit": "pct" },
    "peak_date": "2023-10-19"
  },
  "verified_by": [],
  "links_out": ["ftsfr/fed_yield_curve:claim/peak_10y_yield#peak_yield"],
  "cited_by": ["finm/midterm_report:claim/part02_rates_summary"],
  "tags": ["Interest Rates"]
}
```

- `derived_from` in the manifest maps to `inputs` in `index.json` (matching how a model's
  `trained_on` maps to `inputs`, {doc}`models`).
- **Zero-data-read catalogs (`0.5.0` invariant):** Because claims are tiny plain-text payloads, their
  `body` and structured `values` (or bounded CSV rows) are stored right inside the snapshot's
  `index.json`. Catalog sites render claim pages and version-to-version **claim diffs**
  (`chartbook/indexdiff.py` comparing `body`, `values`, `definition_hash`, and `content_hash`)
  without touching any external data files.
- **Untrusted-store safety:** Claim `body` and string values read from another pipeline's snapshot
  pass through the exact same sanitization rules (`stored.inert_markdown`, DOMPurify, safe `cb:`
  route-only rewriting) as asset write-ups ({doc}`react-writer`).

### 8.2 Site UX (React default + Sphinx `[sphinx]` extra)

- **Claims hub:** First-class tab/section beside Dataframes, Charts, Models, Notebooks, and Notes
  (shown only when at least one claim exists, so pipelines without claims stay unchanged). Searchable
  and filterable by tags, staleness, and review coverage.
- **Claim detail page:**
  - Rendered `body` (Markdown + KaTeX/MathJax math) with verified inline values styled with hover
    tooltips revealing full stored precision, canonical unit, and content hash.
  - Structured values table (or interactive CSV table with per-column units).
  - **Derived From** links (upstream dataframes, charts, models, and claims) + local claim graph.
  - **Cited By** automatic backlinks ({doc}`cross-links`).
  - **Verifiers & Review History** timeline (humans, repeated reviews across hashes, AI agents,
    `definition` vs. `value` scope badges; {doc}`reviews-and-audit`).
- **Public documentation vocabulary:** Use *"claim graph"* / *"citable, verifiable catalog"* (never
  *"knowledge graph"*).

---

## 9. Not doing

- **No auto-rewriting `chartbook.toml` or prose.** Prose is human-edited; checks fail loudly on
  material numeric drift.
- **No built-in LaTeX `tabular` layout engine.** User scripts format tables via `claims.load()`.
- **No subjective epistemic link keywords (`supports`, `contradicts`, `equivalent`) in `[claims.*]`.**
  Construction lineage (`derived_from`) stays purely objective; epistemic scoring lives in future
  opt-in plugins behind `chartbook.auditors` (archived on branch `design/epistemic-plugin`).
- **No special Core replication schema** for Published / Replicated / Extended tables — ordinary
  linked claims with keyed CSVs already model Empirical PaperLib cleanly.
- **No binary data in claims.** Large or binary tables belong in `[dataframes.*]`.
