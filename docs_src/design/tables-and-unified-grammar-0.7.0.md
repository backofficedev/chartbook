# ChartBook 0.7.0 Design Specification (Rev 3 — Code-Ready): First-Class Tables, Living Notes & Unified Asset Grammar

> **Status:** **Revision 3 (Final, Code-Ready)** — passed two full rounds of 3-way fresh-context adversarial review against `origin/feat/0.7.0` (`67e668cc`; see [`tables-and-unified-grammar-0.7.0-review.md`](tables-and-unified-grammar-0.7.0-review.md)) and incorporates maintainer decisions `1A`, `2A`, `3A` (2026-12-10).  
> **Baseline:** `origin/feat/0.7.0` (`67e668cc`: PR #320 `design/claims`, PR #321 `fix/catalog-trust`, PR #322 `fix/overnight-claims`, PR #323 `chore/ignore-pipeline-outputs`).  
> **Release policy:** Pre-`0.7.0` stealth release — intentional breaking manifest changes on working pipelines are explicitly accepted; **historical `0.6.0` snapshots and lockfiles in existing stores remain readable, GC-safe, and renderable**.  
> **Workflow invariant:** Preserves ChartBook’s **4-command everyday workflow** (`chartbook run`, `chartbook snapshot`, `chartbook pin --update`, `chartbook catalog open`) and **1 lockfile (`chartbook.lock` = upstream inputs only, bumped to `chartbook/lock/v3`)**.

---

## 1. Conceptual Model & Layer 0 Substrate

ChartBook Core (`0.7.0`) is deterministic Layer 0/1 infrastructure for empirical research (inspired by Google DeepMind’s **PaperLib / Formal Papers**, leaving optional epistemic/belief plugins behind `chartbook.auditors` on `design/epistemic-plugin`).

- **Universal Layer 0 substrate (`Asset`):** Every declared object is a peer `Asset` in one free, acyclic dependency graph (DAG) across **8 asset kinds**:
  1. **Data & Compute:** `dataframe`, `model`, `file`, `notebook`
  2. **Exhibits ("flip to the back of the paper"):** `chart`, **`table`** *(new)*
  3. **Assertions (propositions, numbers, assumptions, Lean 4 proofs):** `claim`
  4. **Narratives (living memos, reports, papers):** `note`
- Every asset shares: `AssetRef`, `spec_hash` (canonical SHA-256 of declaration + docs/body, **never** named `source_hash`), `content_hash`, `inputs` (from `depends_on`), `links_out` & inverted `cited_by` backlinks, append-only `[[review]]` logs, `verified_by`, `publish`, `keep`, `lock`, and snapshots.

---

## 2. Unified `chartbook.toml` Grammar, References & Compatibility

### 2.1 Explicit `kind/name` Grammar — User Surfaces vs. Wire IDs (`refs.py`)

1. **Parser API (`refs.py`):**
   - `parse_asset_ref(text, kind=None, *, require_kind: bool = False)`
   - Exact enforcement predicate: `if explicit_kind is None and kind is None and require_kind: raise ValueError(...)` (so `assets.path("x", kind="chart")` and `chartbook path forecaster@champion --kind model` stay valid).
   - **`require_kind=True`** on all **user-authored cross-kind surfaces**: `depends_on`, `cb:` links/embeds (on working/current builds), `[[review]] asset` (local/current reviews; whole-dependency pipeline names remain unambiguous), `\cbcheck` (`kind in ("claim", "table")`), `assets.*` when `kind is None`, cross-kind CLI (`chartbook path`, `chartbook audit`, `chartbook review add`) when `--kind` is omitted.
   - **Bare names remain valid** in: kind-specific Python front doors (`data.load`, `tables.load`, `claims.load`, `models.path`), kind-specific CLI subcommands (`chartbook data/tables/claims ...`, fixing `resolve.py:1984` to call `parse_asset_ref(ref, kind="dataframe")` so `dataframe/x` works there too), explicit `kind=`/`--kind` calls, and local `#key` shorthand **inside a claim’s own `body` only**.
   - **`require_kind=False`** for deserializing persisted `chartbook/v1` wire records (`snapshot`, `lock`, `hubs`, `index`, `audit` edges), `stored_version` / `from_store` historical `cb:` links, adopted/historical review files (`_ReviewReader` when `self.adopted or stored_version`), and `cli.py:_split_docs_id` splitting (`chartbook get-docs pipe:asset`).
2. **Wire IDs vs. Human Display:**
   - Persisted `chartbook/v1` wire IDs (`AssetRef.__str__()`) stay backward-compatible (`pipe:name` for dataframes) so `0.6.0` stores, lockfiles, hubs, diffs, and review IDs remain intact.
   - **`AssetRef.explicit_str()`** (always `pipe:kind/name` or `kind/name`, including `dataframe/name`) is used for ALL human-facing CLI output (`chartbook ls` text **and** `--json`, `chartbook audit`, error messages, UI copy buttons), for `add_review` writing `asset = "..."` to TOML (`reviews.py:837`), and for passing targets into `canonical_asset_id` (`audit.py:1201,1577`).
   - Add `"table"` (and `"claim"` to `cli.py:_KIND_OPTIONS`) and `"table"` to `assets.py:WRITE_UP_KINDS`.

### 2.2 Universal Asset Fields (valid on all 8 kinds)

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | string | inferred from key (or notebook H1) | Display title |
| `description` | string | `""` | Short summary |
| `tags` | list of strings | `[]` | Filtering & grouping tags |
| `depends_on` | list of strings | `[]` | Acyclic lineage (`["kind/name", "pipeline:kind/name"]`, whole assets only, no `#part`) |
| `verified_by` | list of tables | `[]` | Verifiers (`pytest`, `lean`, `command`), gated by `chartbook trust` |
| `publish` | bool | `true` | `false` = hard-excluded from `chartbook publish`, shared catalogs, and catalog `versions/` (§2.5) |
| `keep` | `true` | *(absent)* | Preserve every version’s bytes across `store gc` |
| `lock` | `true` | *(absent)* | Force pinning in downstream `chartbook.lock` |

### 2.3 Breaking Unifications & Historical `stored_version` Compatibility

1. **One lineage key (`depends_on = [...]`):**
   - Replaces `derived_from` (`[claims.*]`), `dataframe` (`[charts.*]`), `trained_on` (`[models.*]`), and `inputs` (`[dataframes.*]`). Working folders (`not stored_version`) hard-error with clear migration hints.
   - **Historical `0.6.0` snapshots (`stored_version == True`):** Detect `stored_version` **before** calling `read_merged_manifest()` (`manifest.py:2320` vs `2352`). On `stored_version == True`, silently translate legacy `dataframe` (wrapping string into a 1-element list), `trained_on`, and `inputs` entries into `depends_on` via `parse_asset_ref(x, kind="dataframe", require_kind=False).explicit_str()`, and drop legacy `publishable` without hiding historical `0.6.0` notebooks from `versions/` (preserving `0.6.0` notebook visibility!).
   - Optional on all kinds in the parser (including `[charts.*]`), enforceable via `[policy.required]`.
   - `index.json` keeps `"inputs"` with uniform `_input_id()` dependency-alias normalization and `_pinned_inputs()` across all 8 kinds.
   - Single **8-kind local DAG cycle detector** over `(kind, name)` replacing `_check_claim_cycles()`; generalize `check_model_lineage` into `check_depends_on_lineage` across all 8 kinds.
   - Generalize `training_inputs()` & `models.staleness()` (`models.py:277`, `snapshot.py:1969`) to hash all `depends_on` kinds (dispatching by kind; keeping `require_kind=False` when reading `0.6.0` snapshot `trained_on` keys).
   - Drop precomputed `dataframe_to_charts`/`linked_charts` mutation in `manifest.py`; update Sphinx chart templates (`writers/sphinx.py:2206`) to show all `depends_on` inputs.
2. **Strict `path` vs. `<noun>` / `<noun>_path` rule:**
   - **`path`** = primary file/folder/glob on disk (required on all 7 file-backed kinds, except database-backed dataframes using `source` + `table`/`query`).
   - **`<noun>` ↔ `<noun>_path`** mutually exclusive pairs:
     - `docs` ↔ `docs_path` — optional on `dataframe`, `model`, `file`, `chart`, `table`, `claim` (**forbidden on `[notes.*]` and `[notebooks.*]`**). Remove hardcoded mandatory `docs` errors in `manifest.py`, `diagnostics.py:295,314`, `check.py:238`; enforce via `[policy.required]`.
     - `body` ↔ `body_path` — required prose on `[claims.*]`.
     - `data` ↔ `data_path` — structured committed data on `[claims.*]` (replacing inline `values`; vector leaves keep `{ values = [...] }`) and `[tables.*]`.
   - Companion `*_path` keys: `excel_path` (`dataframe`, `chart`), `metrics_path` (`model`), `preview_path` (`table`).
   - **Drop `provenance_path` completely.**
3. **`spec_hash` normalization (`hashing.py`):** Exclude `publish`, `keep`, `lock`, inline `data`, and file paths (`path`/`data_path`/`preview_path`/`excel_path`/`metrics_path`) from `spec_hash`; unify `claim_definition_dict` and `asset_spec_dict` so `depends_on` normalizes identically.
4. **Universal `verified_by` security:** Validate `verified_by[].file` (and `pytest` target file prefix) in `_refuse_paths_outside()` and `_refuse_backslashes()`; scan **all 8 merged asset kinds** in `cli.py`’s `chartbook trust` prompt before executing any verifier; iterate all 8 kinds in `check_reviews_and_verifiers()` and `audit.py`.
5. **Diagnostics & Policy updates:** Replace `"dataframe"`/`"trained_on"` with `"depends_on"` in `diagnostics.py`, `hubs.py:458`, `writers/sphinx.py:1895`; add `"tables"` and `"notes"` to `DEFAULT_RECOMMENDED_FIELDS`; support `[policy.units] require_units = true` or `["claims", "tables", "series"]`; add `"tables"` to reserved note names (`PIPELINE_SITE_PAGES`, `note_names_taken()`, `incremental._OUR_PAGES`).

### 2.4 General Multi-File Manifests (`[project] includes = [...]`)

- Replaces `[project] claims = [...]`; `[project] reviews = [...]` and `[project] tex_files = [...]` stay dedicated keys.
- **Path base rule:** All relative paths inside included `.toml` files resolve **relative to pipeline root (`chartbook.toml`’s directory)**. No recursive `includes`; exclude `chartbook.toml` from self-inclusion; refuse overlap with `[project] reviews`; refuse duplicate or case-colliding `(kind, name)` across all files; warn in `run --check` if an include glob matches 0 files; require all included files to be git-tracked (`--allow-untracked` drafting escape hatch).
- **Single pure merged reader (`read_merged_manifest(base_dir)`):**
  - Returns `(merged_pure_toml_dict, source_map)` — **never** mutating `_source_file` into asset dicts so `tomli_w.dumps()` and `spec_hash` stay clean.
  - Always re-expands `[project] includes` globs on disk before checking the cache key so `chartbook docs watch` sees newly created `.toml` files.
  - Used uniformly across `manifest.py`, `resolve.py`, `snapshot.py` (including `_keeps_in`, `_labels_in`, `document_paths()`, `_markdown_pictures()`, `materialize()` DB rewrite, `_write_back()`, `restore()`), `run.py`, `lock.py` (allowing mixed-kind included files in `mode = "results"`), `check.py`, `data.py`, `incremental.py`, and `assets.py:_docs_info()` (expanding `project.includes` from `taken.documents`!).
  - `publish.py` and `snapshot.materialize()` strip `project.includes` when writing flattened `chartbook.toml`.

### 2.5 Universal `publish = true | false` — Hard-Exclusion Contract (Decision `2A`)

Replaces notebook-only `publishable` (default **`publish = true`** on all 8 kinds; working manifests using `publishable` raise a clear error; `chartbook publish` prints a prominent staged-asset summary calling out staged notebooks).

- **Internal-store vs. published-site boundary:** `publish = false` assets **do** snapshot into internal stores (so downstream internal pipelines like `pipeline B` can pin/`data.load()` them) and appear on the pipeline’s own local standalone site. They are **hard-excluded** from `chartbook publish` AND all shared catalog + `versions/` outputs.
- **Hard block on live embeds:** A `publish = true` asset live-embedding (`![...](cb:...)`) a `publish = false` asset fails `chartbook run --check` and `chartbook publish` (and degrades to a redacted placeholder in catalogs).
- **Single `published_only` projection (`project.type == "catalog"` OR `versions.py` via `CHARTBOOK_PUBLISHED_ONLY=1`):**
  1. Load `publish = false` declarations to build `unpublished_ids` (so `publish = true` assets with `depends_on` pointing to them load cleanly in `versions.py`).
  2. Skip laying out `publish = false` files in `snapshot.materialize(..., published_only=True)` (while leaving `chartbook restore` unaffected).
  3. Strip `publish = false` records, their **`Series`** records, their **`Review`** records, and all **`links_out`/`cited_by`** references from `index.published()` (`index.json`), `site.js`, Search, Sphinx/MkDocs pages, and Diagnostics.
  4. Pass `unpublished_ids` to `writers/react.py` and `writers/sphinx.py:_version_page()` so local and cross-pipeline `depends_on` edges render as muted unclickable `<kind>/<name> (unpublished)` pills (zero 404 dead links, zero metadata leak) and `cb:` hyperlinks degrade to plain text.
- **`chartbook publish` staging (`publish.py`):** Stage all 8 `publish != false` kinds (plus `site_dir` and `excel_path`); skip `publish = false` in `unbuilt_outputs()`; strip `publish = false` entries, `project.includes`, and `verified_by` (uncopied tests/proofs) from staged `chartbook.toml`; prune omitted local `depends_on` edges (and filter/omit reviews targeting omitted assets); fail on `cb:` links to omitted assets unless `--allow-unpublished-links` is passed.

---

## 3. First-Class `[tables.*]` Asset & Slimmer `[claims.*]`

### 3.1 Three Progressive Tiers (`[claims.*]` drops `table_path`/`key_col`)

`[tables.*]` always requires **`path`** (so Tier 1 display-only Stata/R/Python `.tex`/`.html` exhibits need zero extra data files!):

1. **Tier 1 — Display-Only Exhibit (`path` only, no `data`/`data_path`):** `.tex`, `.html`, `.md`, `.png`, `.svg`, or `.pdf` (+ optional `preview_path`). Stored bundle-free with **`location.kind = "file"`** (never `"table"`, which means SQL database dataframes in 30+ callsites!). `content_hash = hash_path(path)`.
2. **Tier 2 — Data-First Table (`path` is `.csv` or `.toml`, no `data`/`data_path`):**
   - **CSV:** `key_col` (string) OR `key_cols` (non-empty list of unique headers, mutually exclusive), plus optional `units` & `bounds` maps.
   - **TOML:** nested groups + `{ value, unit, se, ci, p_value, n, bounds, range, note }` leaves. Forbids `key_col`/`key_cols`/`units`/`bounds`.
   - Must be git-tracked (`--allow-untracked` drafting escape hatch).
3. **Tier 3 — Publication Exhibit + Structured Companion (`path` + `data_path` or inline `data`):**
   - `path` is a display format (`.tex`/`.html`/`.md`/`.png`/`.svg`/`.pdf`); `data_path` is git-tracked `.toml`/`.csv` (or inline `[tables.x.data]`). Refused if `path` is already `.csv`/`.toml`.
   - `path`, `data_path`, and `preview_path` are all classified in `run.what_a_build_writes()`.

### 3.2 Separated Structured Bundles & `chartbook/snapshot/v3` Companion Storage (Decision `1A`)

- **Structured bundle (`location.kind = "table_bundle"`):** Tier 2 & Tier 3 stage **only** deterministic git-tracked structured files in **`_chartbook/table_bundles/<name>/`** (avoiding `snapshot.py:5333`’s `_chartbook/tables/<name>.parquet` collision!):
  - `definition.json` (SHA-256 = `spec_hash`; contains normalized `key_cols`, `data_format`, `depends_on`, `units`, `bounds`, `verified_by`, resolved `docs`; excludes `publish`, `keep`, `lock`, inline `data`, display/preview paths; `\r\n` → `\n` normalized)
  - `data.toml` / `data.csv` / `data.json` (`\r\n` → `\n` normalized).
  - **`content_hash = hashing.hash_directory(staged_dir)`** — identical across snapshots, full pins, bare-git `mode = "results"`, and adopted reviews; immune to volatile HTML/PDF renders!
- **Companion objects (`record["display"]`, `record["preview"]`) require `chartbook/snapshot/v3`:**
  - Bump snapshot schema to **`chartbook/snapshot/v3`** (`READS = ("chartbook/snapshot/v1", "chartbook/snapshot/v2", "chartbook/snapshot/v3")`; `store.py:2420` updated) so released `0.6.x` marks `v3` records `readable=False` and refuses to sweep/corrupt companion blobs during `store gc`, `store move`, or `transfer`!
  - **Snapshot-only contract:** `record["display"]` and `record["preview"]` are **never copied into `chartbook.lock`** (stripped alongside `trained_on`/`keep` at `lock.py:4288`).
    - *Changed 2026-12-25 ([issue #359](https://github.com/backofficedev/chartbook/issues/359)):* a lockfile's record of a pinned structured table now names both, as `{path, content_hash, size_bytes}` without `stored`, beside its `content_hash` and never in it (nor in `pinned_hash`). A read gives the file the lockfile names, or none. A file the store cannot give stops that read alone: a build and a snapshot need the table's data, warn, and go on. The fields are optional in `chartbook/lock/v4`; where a lockfile has none, reads go by the snapshot, as described below.
  - **One shared `snapshot_parts(document)` walker** wired into all 13 callsites:
    1. `store.py:2433` (`read_kept_record` — automatically covers `sweep`, `verify`, `holds_whole`, `files`, `has`, `holes_of`, `S3Store`)
    2. `snapshot.py:359` (`Snapshot.hashes`), `400-410` (`to_document`), `842-867` (`improper_path` validating `display.path`/`preview.path` against path traversal!), `884-898` (`not_whole`), `1525` (`_how_many_listed`), `1582-1597` (`_read` popping `"stored"` into `Snapshot.stored`), `3385` (`_files_listed`), `4023` (`_make` dedup comparing companion hashes alongside `taken.content()`!), `5232-5284` (`materialize` including companions in `named` even when `data=False`), `5393-5473` (`_place_asset`), `5479-5625` (`newest_holder` & `restore`)
    3. `transfer.py:94,124`, `sharing.py:227,293`, `multi_store.py:467` (popping `"stored"` in logical views & copying companion blobs).
  - **No double-placement in `materialize()`:** `snapshot.document_paths()` includes `[tables.*]` `docs_path`, Tier 2 `path`, and Tier 3 `data_path` — and **never** Tier 1 `path`, Tier 3 `path` (`display`), or `preview_path` (`preview`), which are laid out exclusively by `_place_asset()`.
  - **`made_by = "pin"` companion lifecycle (`lock.py`, `resolve.py`):**
    - `_PutLater` (`lock.py:5548-5730`) resolves and attaches companion `display`/`preview` puts on `made_by = "pin"` `snapshot/v3` records (without copying them into `chartbook.lock`) and checks companion hashes in `holds_whole`.
    - `_plan_pinned` (`lock.py:6599`) keeps the newest `made_by = "pin"` snapshot matching any active commit-pinned `(pinned_from, commit)` so `store gc` never sweeps updated git-tracked `.tex` displays when `table_bundle` hash didn’t change.
    - `tables.path("dep:t")` on bare-git / `git` deps resolves git-tracked `display` via `store.pinned_snapshot_files()` matching `(pipeline, commit, content_hash)`, raising an actionable `AssetNotPinnedError("results_only_no_display")` if `display` was gitignored (while `tables.data_path`/`load`/`get` always resolve directly from `table_bundle`).
  - Keep `Table`’s `index.json` companion schema cleanly distinct from `File`’s `"preview"` snippet dict (`index.py:842`, `indexdiff.py:279`).

### 3.3 Strict Nested TOML Leaf Predicate & Composite-Key CSV

1. **Shared strict leaf predicate** (used identically across `claims.py`, `indexdiff.py`, `audit.py`, and `web/src/data.ts` — catches typos loudly instead of silently swallowing them as untyped groups!):
   - If `"value" in d`:
     - `isinstance(d["value"], dict)` → **named group** (cleanly supports wrapped `value = { value = 0.45, unit = "pct" }`!).
     - `isinstance(d["value"], list)` → raise `ValueError` (`'value' must be scalar; use 'values'`).
     - `set(d) <= TYPED_VALUE_KEYS` → **`ClaimValue`**.
     - Else → raise `ValueError` (catches typos like `units`/`pvalue`, with a hint to wrap `value = { value = ... }` if `value` was a regressor name).
   - If `"values" in d`:
     - `isinstance(d["values"], dict)` and any child is a `dict`/`list` → **named group**.
     - Else if `set(d) <= TYPED_VECTOR_KEYS` → **`ClaimVector`**.
     - Else → raise `ValueError`.
   - Reject empty `{}` groups; cap group nesting at **3 levels**; bump `hubs.py:STORED_DEPTH` from `6` → **`10`**.
   - `serialize_toml_payload` emits all bare/inline keys of a group *before* child `[group.sub]` / multiline headers, quoting each segment individually (`[spec1."panel.a"]`).
2. **Composite-key CSV (`key_cols`):**
   - Normalize `key_col` → `key_cols: list[str]` everywhere (`TableFrame`, `index.json`, `index.RECORDED_FACTS`, `index._well_formed`, `indexdiff.py`, `audit.py`, `AssetPages.tsx`).
   - Every key cell matches `ID_COMPONENT_PATTERN` (`[A-Za-z0-9._-]+`); numeric key columns are exempt from `[policy.units]`; `TableFrame` checks `len(segments) == len(key_cols) + 1`, stringifies `int` lookup keys, and supports `for k in tbl: tbl[k]`.
   - `indexdiff.py:91,163,412` generalizes `Claim`-only branches to `("Claim", "Table")`, reports `key_cols` changes cleanly, and surfaces `truncated: true` notices when `row_count > 500`.

### 3.4 `\cbcheck` in `.tex` Papers & `.tex` Tables

- **Unified scan:** Run `scan_tex_cbchecks` whenever `[project] tex_files` OR any `[tables.*]` `.tex` file exists, ordered `[*project_tex_files, *table_tex_paths]` so document reading order is preserved when `paper/main.tex` `\input`s a table. Report unbuilt gitignored `.tex` tables cleanly.
- **Self-citation exclusion:** For a `.tex` Table record’s `links_out`/`cited_by`, scan with `follow_inputs=False` and drop `parent_ref == rid` *before* adding to `outgoing`.
- **TeX macro & econ-table normalization (`claims.py`, `units.py`):**
  - Add `\DeclareRobustCommand`, `\NewDocumentCommand`, `\RenewDocumentCommand`, `\ProvideDocumentCommand`, `\DeclareDocumentCommand` to `_DEF_MACROS` (`claims.py:1462`).
  - Unescape `\#` → `#` and `\_` → `_` in `_parse_cbcheck_ref` (for `tabularx`/`\caption`/`beamer`).
  - Replace `O(N^2)` `text[i:]` slicing in `claims.py:1556,1573` with `pattern.match(text, i)` and precomputed line offsets.
  - Support leading-dot decimals (`.421`, `-.421`, `(.083)`), `siunitx` `S`-column braces (`{0.421}`, `{(0.083)}`, `{-}0.421`), `\num[...]{...}` optional args, and looped trailing stripping of significance/footnote decorators (`*`, `\ast`, `\star`, `\sym{...}`, `\tnote{...}`, `\textsuperscript{...}`, `†`, `‡`, `\dagger`, `\ddagger`) — never stripping general `^{...}` (`10^{-3}`).
  - Unwrap `(0.083)` ONLY when `part.endswith("/se")` AND `stored_value >= 0` (keeping accounting-negative `(1.23)` refusal).
  - Add non-fatal `warnings: tuple[str, ...] = ()` on `MatchResult` / `TexCheckResult` to warn if stars are stripped when `cv.p_value is not None and cv.p_value > 0.10`.

### 3.5 Zero-TeX-Live `.tex` IR Rendering & Untrusted-Store Security

1. **Closed, bounded `.tex` IR schema** (added to `index.RECORDED_FACTS`, validated in BOTH `index.py:_well_formed` and `hubs.py` whitelist sanitizer):
   - Linear-time hand-written tokenizer supporting real econ/finance outputs (`esttab`, `fixest::etable`, `modelsummary`, `stargazer`, `pyfixest`, `kableExtra`, `pandas.to_latex`): `tabular`/`tabularx`/`tabular*`/`longtable`/`threeparttable`, `\\` / `\\*` / `\\[...]` / `\tabularnewline`, `\toprule`/`\midrule`/`\bottomrule`/`\hline`/`\cline`/`\specialrule`/`\addlinespace`/`\cmidrule(lr){...}`, `\multicolumn`/`\multirow`, `colspec` skipping `{...}`/`[...]` (`@{\extracolsep}`, `S[...]`), `longtable` head/foot markers, nested `\begin{tabular}`/`\makecell` inside header cells, `\sym{...}`/`\tnote{...}`, `siunitx` `{...}`, `\caption`, `\begin{tablenotes}`, `\cbcheck` (second-pass tooltip population in `index.py`), and preamble `\def\sym#1{...}` skipping.
   - Cell IR uses a flat bounded `runs` list (`{ t: "text" | "math" | "sup", v: string }`, max 64 runs/cell) preserving interleaved text, math, and superscripts cleanly within `STORED_DEPTH = 10`.
   - **Hard DoS/security bounds:** max `.tex` size **512 KB**, max **500 rows × 50 cols**, `colspan`/`rowspan` **≤ 50**, brace depth **≤ 32**, `*{N}` **≤ 50**, **NEVER follow `\input`/`\include`**.
   - **Safe math:** Export `renderMath(tex, displayMode)` from `vendor/myst.js` enforcing KaTeX `{ trust: false, maxExpand: 100, maxSize: 10, throwOnError: false }`; render pure React nodes (zero `dangerouslySetInnerHTML`); in Sphinx emit `<span class="math notranslate nohighlight">\(...\)</span>` + `stored.inert()` and ensure MathJax loads (documenting plain/Unicode fallback for MkDocs where no MathJax/Arithmatex is configured).
2. **Hardened `.html` table & chart CSP + iframe sandboxing:**
   - Define dedicated **`UNTRUSTED_IFRAME_POLICY`**:
     `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:; connect-src 'none'`
   - Inject unconditionally (checking only ChartBook’s own marker, never `"Content-Security-Policy" in text`, using a BOM-safe, comment-immune anchored match at byte 0) across **all** writers (`ReactWriter`, `SphinxWriter`, `MkDocsWriter`) when copying `.html` charts/tables under `untrusted_source()`, updating `_copy` memoization to record post-CSP size.
   - Render `.html` tables in a fixed/expandable `<iframe src={file} sandbox="allow-scripts">` (never `allow-same-origin`, never `srcDoc` wrapping full `<!doctype html>`).
   - Never render direct `"Open raw file"` `<a href={r.file}>` links for store-backed `.html` **or `.svg`** tables (`AssetPages.tsx:208`).

### 3.6 Thin `chartbook.tables` Python API & CLI
- **Python:** `path(ref)`, `data_path(ref)`, `load(ref)` (`TableData`/`TableFrame`), `get(ref)`, `write(name, payload)`, plus shared `val(...)`/`vec(...)`. No layout engine.
- **CLI:** `chartbook ls tables`, `chartbook tables show NAME`, `chartbook tables get REF [--as UNIT]`, `chartbook tables write NAME ...`.

---

## 4. Living `[notes.*]` (Live Embeds) & Opt-In `chartbook export tex`

### 4.1 Live Markdown Embeds (`![Caption](cb:...)`)

- **Rules:** Standalone block images only (`![Caption](cb:chart|table|claim/...)`), **depth = 1 (non-recursive)**, capped at **50 embeds/page** (nested or inline embeds degrade to hyperlinks; reference-style definitions are not expanded as block embeds).
- **React (`Myst.tsx`) — intercept in `case "image":` (NOT `case "paragraph":`!):** Because `myst-transforms` (`web/src/myst.ts:215`) lifts standalone single-image paragraphs out of `paragraph` into top-level `image` nodes, intercept `cb:` embeds in **`case "image":`** using a lightweight `inInline` context flag (set inside `paragraph`, tasklist `listItem`, `heading`, `tableCell`, `emphasis`, `strong`, `link`) — rendering `<CbEmbed>` when `!inInline` (omitting outer `<figure>` inside `container`) and degrading to `<Link>` when `inInline`.
- **Crosslinks & Notebooks (`crosslinks.py`, `react.py`):** Extend `_blank_fences` (`crosslinks.py:44`) to handle `:{3,}` MyST colon fences so `:::{note}\n![Cap](cb:chart/x)\n:::` detects standalone embeds cleanly; extract embeds via dedicated `markdown-it-py` `image` token pass; wire `cb_links`/`cb_embeds` for `[notebooks.*]` (resolved **outside** `_read_notebook` memoization at `react.py:1875`!) and `front_text` (`PipelinePage.tsx:158`).
- **Untrusted-store safety (`writers/stored.py`, `writers/react.py`, `writers/sphinx.py`):**
  - Run `build_react_cb_links` and `build_react_cb_embeds` on **raw** `record["write_up"]` *before* `inert_markdown` (`react.py:1127,1454`).
  - In `stored.py`: sanitize alt-text via `inert(child.content)` FIRST (preventing Markdown breakout XSS), emit only **canonicalized validated** `cb:` hrefs, allow `#key` when `owner_claim` is set (`stored.py:259`), propagate `resolve_cb`/`resolve_cb_embed` through nested `_blocks()` (`stored.py:166`).
  - Fix `sphinx.py:2354` (`try/except CrosslinkError` unpacking `parse_cb_href` tuple + passing `owner_claim`).
- **Complete `[notes.*]` wiring across catalogs & writers:**
  - Update **`hubs.py:_write_up()` (`hubs.py:61-67`)** to read `record["location"]["path"]` for `kind == "Note"` (fixing blank catalog Notes!), and wire `"Note"` + `"Table"` through `hubs.py`, `snapshot.py`, `sphinx.py:674,2330,2443,2912` (`cb/notes/<pipe>/<name>.md`), `mkdocs.py:208,275-303`, `react.py:1143` (`_write_up_folder`), `Shell.tsx`, `Lists.tsx`, `main.tsx` (`/notes`), and `AssetPages.tsx:17`.
- **4-tier cross-pipeline fallback matrix:** (1) full live embed → (2) structured `data_path` / thumbnail card fallback when display file missing → (3) embed pinned upstream `claim`/git-tracked `table` directly from lockfile/store in standalone sites → (4) clean reference card linking to upstream `site_url` + commit.

### 4.2 Opt-In `chartbook export tex <output.tex>` (e-TeX Safe Macros)

- **Two-argument purely expandable `\cbval{asset}{part}`:**
  - Uses **`\detokenize{#1}`** and **`\detokenize{#2}`** inside `\csname cb@val@\detokenize{...}@\detokenize{...}\endcsname` in BOTH definitions and lookup (neutralizing `babel` active `:` and `\usepackage{underscore}` active `_` across pdfLaTeX, XeLaTeX, LuaLaTeX!).
  - Defined with purely expandable **`\newcommand`** (never `\DeclareRobustCommand`) using `\expandafter\@firstoftwo\else\expandafter\@secondoftwo\fi` (saving/restoring `\catcode64` around the file instead of raw `\makeatother`) so it works seamlessly inside `siunitx` `\num{...}`, `tabularx`, `\caption`, `\footnote`, and `beamer`, raising `\PackageError` on unknown keys.
  - Expands to raw number or LaTeX-escaped text (escaping `#` → `\#` inside macro bodies), exporting both local and pinned upstream dependency claims/tables.
- **Safe relative paths for `\cbtable` / `\cbchart`:** `--relative-to <dir>` defaults to `tex_files[0]`’s parent dir (else `<output.tex>`’s parent, warning if different), emitting POSIX `/` paths only for LaTeX-includable files (`.tex`/`.pdf`/`.png`/`.eps`/`.jpg`, using `preview_path` fallback; compile-time `\PackageError` macro for HTML-only exhibits).

---

## 5. Lockfile (`chartbook/lock/v3`) & `mode = "results"` (Decision `3A`)

- **`chartbook.lock` remains upstream inputs only** (no own-outputs section; preserves the 4-command day).
- **Bump to `chartbook/lock/v3`** (`READS = ("chartbook/lock/v1", "chartbook/lock/v2", "chartbook/lock/v3")`; keep `SINCE = "0.7.0.dev0"` during dev and switch to `"0.7.0"` at release cut so PEP 440 never locks out `0.7.0.dev0`!). Update `lock.py:514,567,716,3256` so `v2` lockfiles don’t print `v1`’s upgrade text.
- **Strictly mode-consistent pinning (`results ⊆ full`, zero `.gitignore` guessing):**
  - **`in_lockfile(record)` (mode-independent):** `dataframe`, `model`, `claim`, structured `table` (`location.kind == "table_bundle"`), OR any asset with `lock = true`. (Tier 1 display tables follow `chart` rules uniformly.)
  - **`in_results_mode(record)`** (shared across `lock.py:_sync_from_snapshots`, bare-git `mode = "results"`, and `lineage.py:446`): `claim`, structured `table` (`location.kind == "table_bundle"`), OR `table` with `lock = true` (`run --check` warns if `lock = true` is set on a gitignored Tier 1 table).
  - Update `resolve.py:912` to allow `pinned.kind in ("claim", "table")` under `mode = "results"`, and guard `resolve.py:957` (`_read_unlocked`) with `mode != "results"` so unpinned Tier 1 `.html`/`.pdf` tables never leak out of full store snapshots in `mode = "results"`.

---

## 6. Curated Pipeline & Catalog Site UX

- **Topological Free-DAG `Lineage` (`parts.tsx:152-336`):** Generalize across all 8 kinds with topological longest-path column layout (Kahn’s algorithm + cycle guard for corrupt store snapshots), defensive `nodes.has(a) && nodes.has(b)`, and compact kind-filter pills / isolated-node hiding on large pipelines.
- **Pipeline Overview & Tables Hub:** Charts + Tables grids up top; miniature Table preview cards render crisp native HTML 4×4–5×5 slices (zero card iframes; plain-text stdlib `html.parser` slice for Tier 1 `.html`-only; progressive KaTeX math once `useMyst()` loads; never `<iframe src="*.pdf">` inside cards).
- **Table Detail Page & Deep-Linking:**
  - Clean tier-appropriate tabs: Tier 1 text → `[Table | Source]`; Tier 1 image/PDF → `[Table]`; Tier 2 `.csv`/`.toml` → `[Table | Source]`; Tier 3 → `[Table | Data | Source]`.
  - Explicit `?tab=` always wins over the `?part=` auto-tab heuristic.
  - **Fix `Shell.tsx:239-241`:** Skip `window.scrollTo({ top: 0 })` when `location.search` contains `part` so child `scrollIntoView()` isn’t snapped back to top!
  - Fix composite-key segment matching (`AssetPages.tsx:912`), nested TOML path matching in `ClaimValuesTable` (`AssetPages.tsx:830`), `DataPage` `?tab=columns&part=` (`AssetPages.tsx:327`), `ClaimPage` `scrollIntoView()` (`AssetPages.tsx:891`), and `ChartPage` input icons + `unpublished_inputs` (`AssetPages.tsx:182,253`).
- **Paginated Claims Ledger & Search (`PipelinePage.tsx`, `Lists.tsx`, `search.ts`):**
  - Default **10 rows** on Pipeline pages / **25 rows** on `/claims` hub (`10 / 25 / 50 / All` + Prev/Next); filter across all claims before pagination; run `decodeReferences()` (`search.ts:13`) on `c.body` so searching `"4.98%"` matches HTML-entity-encoded store claims.
  - Populate `view["search_text"]` for Tables in `react.py`; wire `Tables` and `Notes` into `Shell.tsx`, `Home.tsx`, `data.ts`, and `search.ts`; deduplicate sidebar exhibit claims from `<CitedBy>`.

---

## 7. Reviews, Policies & Audit Generalization

- **Reviews cleanup (`reviews.py`, `hubs.py`, `index.py`):**
  - Change `DEFAULT_REVIEWS_DIR` from `"claims/reviews"` → **`"reviews"`**.
  - Rename reserved `[[review]]` key `definition_hash` → **`spec_hash`** (keeping both in `RESERVED_REVIEW_KEYS` and reading `rec.get("spec_hash") or rec.get("definition_hash")` in `hubs.py:288`, `index.py:1710`, `reviews.py:721`).
  - Handle reviewing unlocked cross-pipeline Tier 1 tables in `_resolve_target_hashes` (`reviews.py:766`) via `lock.read_from(entry, snapshots)` or an actionable hint.
- **Generalized `chartbook audit` (`audit.py`, `cli.py`):**
  - Promote **`chartbook audit`** to top-level command; refactor `audit_claims` → `audit_assets` accepting any explicit `kind/name` asset target; update `audit.py:1566` (`impact_analysis`) to scan both `claim` and `table` `\cbcheck` refs.
  - **Clean `provenance_path` replacement:** Reuse the proven 3-way reader in `reviews.py:631-740` across `location.kind == "git"` (`gitcache`, graceful warning if uncached/offline), `"path"` (local repo tree), and `"store"` (`taken.index`/`taken.documents`), expanding upstream `[project] includes` and checking `license_expiration` on both `[dataframes.*]` and `[files.*]`, marking gitignored upstream data cleanly as `results-only boundary`.
