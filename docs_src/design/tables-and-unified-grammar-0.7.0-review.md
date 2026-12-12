# ChartBook 0.7.0 Multi-Agent Design Review Report

> **Audited specification:** [`tables-and-unified-grammar-0.7.0.md`](tables-and-unified-grammar-0.7.0.md)  
> **Codebase baseline:** `origin/feat/0.7.0` (`67e668cc`) + released `v0.6.0` (`lock.py`, `lock/v2.json`)  
> **Reviewers:** Two rounds of 3 independent fresh-context specialist subagents (Manifest & Grammar; Tables, Lockfile & Security; Notes, UI & Ergonomics).

---

## Executive Summary

All three reviewers validated the core architecture — separating `[tables.*]` from `[claims.*]`, unifying lineage under `depends_on` + explicit `kind/name`, keeping `chartbook.lock` upstream-only, dropping `provenance_path` and `claims.table_path`, and making `[notes.*]` live-embed exhibits via `![Caption](cb:...)` — **and surfaced 12 concrete, codebase-verified design holes in Round 1 and 8 surgical implementation traps in Round 2, all resolved in Revision 3.**

---

## Round 1 Critical Findings (Resolved in Rev 2)

### 1. Tier 3 Hybrid Table Hash Split-Brain (`content_hash` vs. `mode = "results"` vs. `store._makes`)
- **Found by:** Reviewer 2 (`hashing.py:684–773`, `store.py:2343–2463`, `lock.py:2277,4220,4654,5675`, `reviews.py:296–305`, `lineage.py:446–468`).
- **Problem:** Putting gitignored display `path` (e.g., `_output/table2.html`) inside the same `_chartbook/tables/<name>/` bundle hash as git-tracked `data_path` (`tables/data/table2.toml`) produces two different `content_hash` values for the exact same commit (`H_full` in snapshots vs. `H_partial` in bare-git `mode = "results"`), breaking store dedup, adopted value reviews, and determinism (volatile HTML/PDF bytes poison data pins).
- **Resolution (Decision `1A`):** Keep Tier 1 display-only tables bundle-free (`location.kind = "file"`); on Tier 2/3 structured tables, hash ONLY the deterministic git-tracked structured bundle (`definition.json` + `data.*`) and store Tier 3 `display` / `preview` as separate companion stored objects (under `chartbook/snapshot/v3`, see Round 2 #1).

### 2. Two Name Collisions in Existing Store/Schema Code (`location.kind = "table"` & `_chartbook/tables/`)
- **Found by:** Reviewers 1 & 2 (`snapshot.py:629,823,5237,5333,5418`, `resolve.py:1003,1422`, `lock.py:3177`, `writers/sphinx.py:841,1886,2190`).
- **Problem:** `location["kind"] in ("table", "query")` already means a SQL database dataframe across 30+ callsites, and `_chartbook/tables/<name>.parquet` (`snapshot.py:5333`) is already used for materialized DuckDB/SQL database tables.
- **Resolution:** Use `location.kind = "file"` (Tier 1) and `location.kind = "table_bundle"` (Tier 2/3); stage structured table bundles under `_chartbook/table_bundles/<name>/`.

### 3. Explicit `kind/name` Wire-ID vs. User-Input Split-Brain + Historical `0.6.0` Snapshots
- **Found by:** Reviewer 1 (`refs.py:51,178,206`, `snapshot.py:1104,3914,5847`, `lock.py:375,4098`, `hubs.py:118`, `manifest.py:2171,2352`, `reviews.py:250`).
- **Problem:** Persisted `0.6.0` snapshots, lockfiles, hubs, and reviews store dataframe IDs without `dataframe/` (`pipe:rates`), and materialized `stored_version` folders hold `0.6.0` manifests (`dataframe`, `trained_on`, `inputs`, `publishable`).
- **Resolution:** `parse_asset_ref(..., require_kind=True)` on user-authored cross-kind surfaces; `require_kind=False` for persisted wire records; keep `AssetRef.__str__()` wire-compatible and add `AssetRef.explicit_str()` for human CLI/UI display; translate legacy manifest keys in-memory when `stored_version == True`.

### 4. `[project] includes` Single-Reader Invariant & `store gc` Data-Loss Risk
- **Found by:** Reviewers 1 & 2 (`snapshot.py:2231,2260,3746,4526,5325`, `run.py:283,550`, `lock.py:4453,5126`, `publish.py:373–404`, `data.py:227`).
- **Problem:** ~20 call sites read raw root `chartbook.toml` without merging includes, risking `store gc` deleting `keep = true` assets in included files and `publish.py` double-including flattened manifests.
- **Resolution:** All relative paths inside included files resolve relative to pipeline root; consolidate onto one cached pure `read_merged_manifest(base_dir)`; strip `project.includes` when writing flattened `chartbook.toml`.

### 5. `publish = false` Confidentiality & Cross-Reference Contract
- **Found by:** Reviewers 1 & 3 (`publish.py:250–405`, `hubs.py:118,215`, `writers/react.py:1036,1422–1510`, `Shell.tsx:129`, `check.py:2110,2634`).
- **Resolution (Decision `2A`):** Hard-block `![](cb:...)` live embeds of `publish = false` assets; hard-exclude `publish = false` records from catalog `site.js`, search, Sphinx pages, and `versions/` sub-sites (see Round 2 #4); prune omitted local `depends_on` edges & `verified_by` in `chartbook publish`.

### 6. `#` in `\cbval{claim/peak_10y#peak}` Breaks LaTeX + `export tex` Path & Formatting Holes
- **Found by:** Reviewer 3 (`claims.py:1528–1538, 1682–1690`).
- **Resolution:** Two-argument `\cbval{claim/peak_10y}{peak}` (with `\detokenize`, see Round 2 #8); unescape `\#`/`\_` in `_parse_cbcheck_ref` for `tabularx`; `--relative-to` defaulting to `tex_files[0]`’s parent; emit `\cbtable`/`\cbchart` only for LaTeX-includable formats.

### 7. Live Markdown Embeds (`![Caption](cb:...)`) Recursion, DOM Validity & Existing Untrusted-Store Bugs
- **Found by:** Reviewer 3 (`crosslinks.py:59–73,243`, `writers/stored.py:90,260`, `writers/react.py:1126,1439,1868`, `writers/sphinx.py:674,2354,2908`, `Myst.tsx:268,385`, `hubs.py:118`).
- **Resolution:** Standalone block-only, depth = 1, max 50 embeds/page; fix pre-existing untrusted-store bugs in `stored.py`, `react.py:1127,1439`, `sphinx.py:2354`; wire `[notes.*]` and `[notebooks.*]` cleanly across catalogs & writers.

### 8. Free-DAG Runtime Crash in React `Lineage` (`parts.tsx`)
- **Found by:** Reviewer 3 (`web/src/components/parts.tsx:153,159,195,249–250`).
- **Resolution:** Generalize `Lineage` across all 8 asset kinds with topological layering, cycle guard, and defensive `nodes.has(a) && nodes.has(b)`.

### 9. Untrusted-Store Security: Crafted `tex_ir`, Parser DoS, KaTeX XSS & HTML Iframe Sandboxing
- **Found by:** Reviewers 2 & 3 (`index.py:794–848`, `hubs.py:29–61`, `web/src/components/Frame.tsx:45–57`, `AssetPages.tsx:197`, `react.py:198`, `claims.py:1556,1573`).
- **Resolution:** Closed, bounded `.tex` IR schema validated in both `index.py:_well_formed` and `hubs.py`; KaTeX `{ trust: false, maxExpand: 100, maxSize: 10 }`; bump `STORED_DEPTH` 6 → 10; fixed/expandable `sandbox="allow-scripts"` iframe + dedicated `UNTRUSTED_IFRAME_POLICY` CSP (see Round 2 #7); `O(N)` `\cbcheck` scanner.

### 10. Trust-Prompt Security Bypass on Generalized `verified_by`, Claim-Only `audit.py`, & Broken `models.staleness()` / Cycle Check
- **Found by:** Reviewers 1 & 2 (`cli.py:7941–7955`, `audit.py:677,859,1180,1278,1320,1682`, `models.py:227–295`, `snapshot.py:1969–2020`, `manifest.py:2644–2680`, `diagnostics.py:37,53,78,295`).
- **Resolution:** Scan all 8 merged kinds in the trust prompt; generalize `audit_claims` → `audit_assets`, `models.staleness()`, 8-kind cycle detection, and `diagnostics.py`/`check.py`/`[policy.units]`.

### 11. Lockfile Determinism (`in_lockfile` & `resolve.py:957`) + `v0.6.0` Forward-Compatibility
- **Found by:** Reviewer 2 (`lock.py:125–188,514`, `resolve.py:957`, `lineage.py:462–475`, `schemas/chartbook/lock/v2.json`).
- **Resolution (Decision `3A`):** Bump lockfile to `chartbook/lock/v3` (reading v1/v2/v3); strictly mode-consistent `in_lockfile` & `in_results_mode` (`results ⊆ full`, see Round 2 #2).

### 12. Nested TOML Group-vs-Leaf Ambiguity (`value` Regressor)
- **Found by:** Reviewer 2 (`claims.py:85–88,695–780`, `indexdiff.py:330–361`, `audit.py:943–975`).
- **Resolution:** Strict shared leaf predicate catching typos loudly while supporting wrapped `value = { value = ... }` groups (see Round 2 #3).

---

## Round 2 Adversarial Review Summary (Rev 2 → Rev 3)

Three fresh-context specialist reviewers (Store & Lockfile; Manifest & Audit; LaTeX, Embeds & UX) re-audited Revision 2 against `origin/feat/0.7.0` (`67e668cc`), including live AST tests against `web/src/myst.ts` and `markdown-it-py`.

**Consensus Verdict:** **GO — Ready to Implement (all 8 surgical catches below folded into Revision 3; zero conceptual redesign required).**

### 8 Round 2 Showstoppers Resolved in Revision 3
1. **Mandatory `chartbook/snapshot/v3` bump** *(unanimously caught by all 3 reviewers)*: `0.6.x` `store gc` (`FolderStore.sweep`) and `transfer`/`sharing` only read top-level `stored` and would silently delete or drop Option `1A`’s nested `display`/`preview` companions under `snapshot/v2`. Bumping to `snapshot/v3` makes `0.6.x` safely refuse sweeping across `v3` records. Also pinned down the snapshot-only companion contract (never copied into `chartbook.lock`), `_PutLater`, `_plan_pinned` GC, `_make` dedup, and the 13-callsite `snapshot_parts()` checklist.
2. **Mode-consistent `in_lockfile` & `in_results_mode` (`results ⊆ full`)**: Fixed Tier 1 `.tex`/`.md` divergence between store snapshots and bare git by making `in_lockfile` mode-independent and defining `in_results_mode` = `claim` + `table_bundle` + `table(lock=true)`, plus guarding `resolve.py:957` (`_read_unlocked`) with `mode != "results"` and keeping `SINCE = "0.7.0.dev0"` on the dev branch until release cut.
3. **Strict nested-TOML leaf predicate**: Fixed Rev 2’s loose fallback so typos like `{ value = 0.45, units = "bps" }` still fail loudly with `ValueError` while wrapped groups (`value = { value = 0.45 }`) recurse cleanly across `claims.py`, `indexdiff.py`, `audit.py`, and `web/src/data.ts`.
4. **Closed `publish = false` `versions/` & side-channel leaks** *(caught by Reviewers B & C)*: Added a single `published_only` projection (`CHARTBOOK_PUBLISHED_ONLY=1` + `materialize(..., published_only=True)`) covering both catalog builds and `versions.py` subprocesses, stripping `Series`/`Review`/`links_out`/`cited_by`/Diagnostics entries and passing `unpublished_ids` to `_version_page()` to eliminate 404 dead links.
5. **Fixed `reviews.py`, `audit.py`, `stored_version`, and `[project] includes` self-crashes**: `add_review` & `audit.py` use `explicit_str()`; `stored_version` detection runs before `read_merged_manifest()` and normalizes legacy `dataframe` (string → list) + bare refs without hiding historical `0.6.0` notebooks; `audit.py` reuses the 3-way `git`/`path`/`store` reader from `reviews.py:631-740` (covering `[dataframes.*]` and `[files.*]` licenses); `read_merged_manifest()` returns pure dicts + separate origin map, re-expands globs for `docs watch`, and wires into `document_paths()`, `materialize()`, `_write_back()`, `restore()`, and `assets.py:_docs_info()`.
6. **Fixed React `Myst.tsx` AST lifting, `Shell.tsx` scroll wipe & blank catalog `[notes.*]`**: Intercept `cb:` embeds in **`case "image":`** (using `inInline` context flag) since `myst-transforms` lifts standalone images out of `paragraph`; skip `Shell.tsx:239` `window.scrollTo({ top: 0 })` when `?part=` is present; update `hubs.py:_write_up()` to read `location.path` for `kind == "Note"` and populate `view["search_text"]` for Tables.
7. **Hardened untrusted-store CSP & `stored.py` XSS**: Added dedicated `UNTRUSTED_IFRAME_POLICY` injected unconditionally at byte 0 across all writers (fixing `UNTRUSTED_POLICY`’s missing `script-src`/`connect-src` and comment-bypass); sanitized alt-text with `inert()` before emitting canonicalized `cb:` embeds; fixed `react.py:1127` call order (extract `cb:` before `inert_markdown`) and blocked raw open links on store-backed `.svg` tables.
8. **Hardened LaTeX `\cbval`, `\cbcheck` & `.tex` IR parser**: Added `\detokenize{#1}`/`\detokenize{#2}` + purely expandable `\newcommand` for `\cbval` (immune to `babel` active `:` and `underscore`); added `\DeclareRobustCommand`/`\NewDocumentCommand`, leading-dot decimals (`.421`), `siunitx` `{0.421}`, `\ast`/`\star`, `\tabularnewline`, nested header `tabular`, and flat ordered cell `runs` (`text`/`math`/`sup`).
