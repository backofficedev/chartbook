# Claims & `cb:` Cross-Linking: Open Questions & Agent Handoff

> **Status:** Unresolved design questions & handoff brief (updated 2026-12-07, branch `design/claims`, targeting **ChartBook 0.7.0**).  
> **Read first:** [`claims-idea.md`](claims-idea.md) holds the full vision, motivation, architecture, and worked economics examples. This document summarizes what is locked in, gives context for any reviewing agent, and tracks the remaining concrete questions to settle before drafting the formal specification bundle.

---

## 1. Handoff Brief for the Next Agent

If you are picking up this thread fresh, read these files in order:

1. [`claims-idea.md`](claims-idea.md) — the full brainstorm draft from the initial design session.
2. Existing ChartBook architecture docs this feature builds directly on:
   - [`overview.md`](overview.md) & [`asset-graph.md`](asset-graph.md) — design rules (*scale to zero*, *manifest is the contract*, *no features for machines alone*, *plain files stay plain*, *singular implementations*).
   - [`references.md`](references.md) — the canonical asset reference grammar (`[registry/][scope/]pipeline:[kind/]name[#part][@rev]`).
   - [`models.md`](models.md) — precedent for adding a new asset kind + separating human-authored manifest fields from code-generated output files (`metrics_path`).
   - [`pins-and-rebuilds.md`](pins-and-rebuilds.md) — `chartbook.lock` v2 rules (by-kind locking, row-period hashing).
   - [`index-schema.md`](index-schema.md) — `index.json` record schemas (`kind` + per-record `version`).
   - [`react-writer.md`](react-writer.md) & [`writer.md`](writer.md) — how React (planned default in 0.7.0) and Sphinx render sites and MyST/KaTeX math.
3. **Real-world benchmark repo:** `finm-32800/finm_midterm_report` (104-page Autumn 2026 FINM 32800 class report, 70+ LaTeX exhibits, ~30 pinned upstream repos; see `claims-idea.md` Section 8 for concrete exhibits already analyzed: `recession_signals`, `corporate_credit_spreads`, `svix_equity_premium`, `real_yields_breakevens`, `headline_core_inflation`, `hkm_intermediary_stress`, `slope_of_the_curve_over_time`, `treasury_curve_fit`).

**Maintainer context & communication notes:**
- The maintainer has a **math degree and a PhD in economics** (plus enterprise public-report / IV&V / Section 508 / legal-clearance background). Frame epistemic/graph ideas using clean mathematics and financial-economics examples rather than Lean-specific syntax (conceptually inspired by Lean, not tied to Lean jargon).
- The goal after resolving these questions is to produce a clean, formal **design & implementation plan bundle** (alongside the rest of `docs_src/design/`) on a feature branch for multi-agent review before writing implementation code.
- Sections 1–2 of `claims-idea.md` contain motivation prose and worked examples the maintainer wants to preserve and eventually adapt for the README and documentation website.

---

## 2. Locked-In Directions (Decided Through 2026-12-07)

These choices have been settled with the maintainer:

1. **Release target (`0.7.0`):** Everything since `0.6.0` (React site default + Sphinx extra, Claims, dimensional Units/Types, `cb:` cross-links, and the bundled epistemic plugin) targets **`0.7.0`**.
2. **Package name stays `ChartBook`:** Keeps `chartbook` (`chartbook.toml`, `chartbook.lock`, `cb:` links, existing pipelines and courseware) with the broadened positioning *"Package management for empirical research."*
3. **One word for everything: `claim`** (not `fact`). Empirical claims live under uncertainty; "fact" is a user/catalog policy threshold.
4. **Defining rule separating `[dataframes.*]` and `[claims.*]`:** Claims **must be committed raw in git as plain text** specifically so anyone can read, diff, cite, and audit them without executing upstream code or pulling binary stores. Minimal claim needs no numbers—just an ID and a `body`.
5. **Two plain-text data formats (TOML + small keyed CSV):**
   - **TOML (`data_path`):** scalars, untyped lists, positional vectors, labeled map vectors, and compact specs.
   - **Small keyed CSV (`table_path` + `key_col`):** 2D paper tables (e.g., Fama–French 1993 Table 6) and multi-column curves (IRFs with confidence bands), sharing identical `#key/subkey` (`#row/col`) addressing.
   - Non-Python stacks (R, Stata, shell) write CSV natively and emit valid TOML via `chartbook claims write`.
6. **Co-located types & unified `{ value / values, unit }` grammar:**
   - Untyped scalars/lists stay bare (`n_obs = 14200`, `months = ["2024-07", "2024-08"]`).
   - Typed scalars/estimates co-locate types right next to the number via standard TOML inline tables: `alpha = { value = -0.00341, unit = "decimal", se = 0.00142 }`.
   - Typed 1D vectors use the exact mirror `{ values = [...], unit = "..." }` (positional list) or `{ unit = "...", values = { "2y" = 4.55, "10y" = 4.94 } }` / multiline `[yield_curve.values]` (labeled map).
   - Plain CSV files stay plain CSV with per-column `units = { ... }` declared on `[claims.x]`.
7. **Gradual dimensional unit & type system ("TypeScript for technical prose"):** Shared across `[dataframes.x.series.*]` and `[claims.*]` (ratios `decimal`/`pct`/`bps`, counts & scaled currencies `USD:M`/`USD:B`/`USD:T`, per-period denominators checked without silent compounding, energy/SI prefixes, optional domain bounds `probability`/`correlation`/`nonnegative`/`range`). Auto-converts when stored and displayed dimensions match (`[−0.34%](#alpha)` on `decimal` → `×100`; `[4.94%](#dgs10)` on `pct` → `×1`); hard type error on dimension mismatch; `?as=<unit>` requires a declared unit; untyped values use scale `1` or explicit `?scale=`.
8. **One prose format everywhere + always hand-written, checked inline numbers:** A claim's `body` uses the exact same Markdown + `$...$`/`$$...$$` LaTeX math rules as `docs`, `[notes]`, `docs_src/site/*.md`, and notebooks (TOML literal strings `'...'`/`'''...'''`). **No `{{ var }}` placeholders in `body`, and ChartBook never auto-edits `chartbook.toml`:** failing `chartbook run --check` when a number drifts past written decimal precision forces a human to re-verify the surrounding prose. Explicit `?tol=` handles intentional approximations; dates match at written granularity; pure prose labels (`[the peak yield](cb:claim/x#peak)`) check existence; mixed digits + words error loudly. Auto-generation is reserved for mechanical displays (e.g., LaTeX `booktabs` tables, site tables), with `\cbcheck{val}{ref}` available for LaTeX prose.
9. **Universal `cb:<ref>` cross-linking:** Generalize Markdown links (`[label](cb:<ref>)`) across claim bodies, `[notes]`, `docs_src/site/*.md`, `docs` write-ups, and notebook Markdown cells for writer-agnostic resolution, `chartbook run --check` validation, and automatic backlinks ("Cited by") on pipeline and catalog sites.
10. **Objective `derived_from` lineage (Core) separated from revisable weighted `[[link]]` assessments (Epistemic Plugin):**
    - `[claims.*]` in `chartbook.toml` holds **only objective construction lineage (`derived_from`)** covering both assets and upstream claims (strict DAG; zero `supports`/`contradicts`/`equivalent` keywords on `[claims.*]`).
    - Signed, weighted evidential links (`weight` $\in [-1, +1]$ / Weight of Evidence, directional `from` → `to` or `symmetric = true`) live in a **separate, freely revisable assessment file** so changing your mind never breaks claim hashes or `chartbook.lock`. Deductive math embeds injectively at zero uncertainty ($u = 0, w \in \{-1, +1\}$); Pearl, Rubin, and simultaneous economic equilibrium models all work cleanly; Empirical PaperLib replications (`published`, `replicated`, `extended`) are modeled as ordinary linked claims with no special core schema.
11. **Flexible file layout & inline static values:** Recommended convention is `./claims/` (declarations, optional multi-file includes via `[project] claims = ["./claims/*.toml"]`), `./claims/data/` (or `./claims/_data/`), and `./claims/reviews/`—recommended and scaffolded, **not enforced**. Only hard invariant: claim files must be git-tracked (not gitignored) when snapshotted/pinned. Inline `[claims.x.values]` is allowed for tiny static claims (mutually exclusive with `data_path`), with a gentle non-blocking tip if it grows long.
12. **Free-form, hash-bound `[[review]]` generalized to all assets:** Reviews live outside hashed asset bytes (e.g., `./claims/reviews/`) and target any asset (`asset = "claim/..."`, `chart/...`, `dataframe/...`, `model/...`). Core requires only `asset`, `target_hash`, and optional `scope = "definition" | "value"` (code/definition clearance surviving refreshes vs. value clearance); every other review field (`reviewer`, `role`, `kind`, `verdict`, `notes`, …) is completely free-form and governed by org/catalog `[policy]`.
13. **`mode = "claims"` dependencies & `chartbook.lock`:** `chartbook.lock` pins claims by default on *both* full and `mode = "claims"` dependencies. Claim-only dependencies reuse `gitcache.py` + `lock.py` + local store for tiny plain-text claim files without running upstream builds or requiring Parquet stores. Sub-object `#part` *always* addresses data keys (`#alpha`, `#alpha/se`, `#yield_curve/10y`, `#S1B1/alpha`), never claim metadata (`body`, `name`, `description`).
14. **LaTeX & presentation separation via `chartbook.claims` front door:** ChartBook does **not** build a bespoke LaTeX table-layout engine. Users write their own Python/R/Stata formatting scripts reading **`chartbook.claims.load()` / `claims.get()` / `claims.path()`** (mirroring `chartbook.data.load()`) and CLI **`chartbook claims show/get/write`** to generate custom `\begin{tabular}...\end{tabular}` fragments `\input` into `report.tex`—plus optional `\cbcheck{val}{ref}` macros for checking `.tex` prose.
15. **Core vs. first-class bundled plugin:** Core ChartBook owns `[claims.*]`, TOML/CSV data, dimensional type/unit checks, inline/`cb:` link checking, `chartbook.claims` Python/CLI front door, `chartbook.lock` hashing, `mode = "claims"` dependencies, `\cbcheck` LaTeX checking, free-form review logs, site pages, and Layer 1 deterministic pedigree auditing. The epistemic/uncertainty engine (Factor Graph / Subjective Logic / weighted `[[link]]` belief propagation, Value-of-Information triage, "whose priors?" lenses) ships as a **bundled, default-in, opt-out `pluggy` plugin** reading `index.json`.

---

## 3. Remaining Open Questions (Most of Q1–Q9 Now Resolved!)

### Resolved in Section 2 (kept here for traceability)
- **Q1 (Multi-file claim manifests & folder layout):** Resolved — Section 2, #11.
- **Q3 (`#part` always data, never metadata):** Resolved — Section 2, #13.
- **Q4 (Inline static values + gentle tip):** Resolved — Section 2, #11.
- **Q5 (Mandatory `cb:` prefix across notes/notebooks/claims/docs):** Resolved — Section 2, #8–#9.
- **Q6 (Dimensional units, `{ value / values, unit }`, rounding & tolerance rules):** Resolved — Section 2, #6–#8.
- **Q7 (User scripts format LaTeX via `chartbook.claims.load()` + optional `\cbcheck`):** Resolved — Section 2, #14.
- **Q8 (`mode = "claims"` via git cache/lockfile + automatic claim pinning on full deps):** Resolved — Section 2, #13.
- **Q9 (Free-form hash-bound `[[review]]` generalized to `asset = "..."`, flexible paths):** Resolved — Section 2, #12.

---

### Still Open to Settle Before Writing the Formal `0.7.0` Spec Bundle

#### Q2. Claim IDs: semantic slugs vs. numeric IDs (for third-party fact-checkers)
ChartBook assets use slugs (`peak_10y_yield`, `recession_spread_clear`), and numeric slugs (`claim/0042`) are already legal under `[A-Za-z0-9._-]+`.
- **Question:** Is allowing numeric slugs natively + auto-numbering citations inside any document's fact-checker appendix sufficient, without adding a separate `code`/`number` field?

#### Q10. Exact Track definitions, Python schema sugar & proof/test hooks
1. **Inferred vs. declared tracks:** Should Tracks (Plain, Grounded Quantitative, Statistical Estimate, Formal/Deductive, Epistemic) be purely **inferred** from which fields a claim fills in (matching ChartBook's philosophy), with `[policy]` enforcing whatever a catalog requires?
2. **Optional Python typed schema helper:** Should `chartbook.claims` include an optional `Annotated[float, Unit(...)]` / `claims.Schema` helper in `0.7.0`, or start with plain `claims.write()` / `claims.load()` first?
3. **Formal/test verification hook (Track 3):** How should a claim optionally link to a machine-checked verifier (e.g., `verified_by = { tool = "pytest", target = "tests/test_x.py::test_y" }` or `{ tool = "lean", file = "...", theorem = "..." }`) so `chartbook run --check` / `claims audit` surfaces verification status cleanly?

#### Q11. Epistemic plugin math: Factor Graph + Subjective Logic + Revisable `[[link]]` Assessments
With `[[link]]` entries cleanly separated out of `[claims.*]` (Section 2, #10), confirm the exact mathematical defaults for the default-in epistemic plugin:
1. **Default belief representation:** Subjective Logic opinions `(b, d, u)` where $b + d + u = 1$ (unreviewed claims start at `(0, 0, 1)` = total uncertainty), with projected probability $p = b + a \cdot u$ when a scalar threshold (`p > 0.99`) is wanted.
2. **Exact weight parameterization on `[[link]]`:** Bounded signed strength `weight` $\in [-1, +1]$ (intuitive for humans!) mapped monotonically to Weight of Evidence / Factor Graph potentials, with `symmetric = true` for `iff` / equilibrium (`+1.0`) and mutual exclusion (`-1.0`), and shared-upstream correlation discounting automatically read from `index.json`.
3. **Repo-default assessments vs. personal belief lenses:** Authors can commit a default `claims/epistemics.toml` (their argument's `[[link]]` weights); readers/reviewers layer an optional personal `beliefs.toml` overriding weights and premise priors without touching any claim hash.
4. **How reviews interact with the epistemic layer:** Keep reviews strictly in Layer 1 (objective audit facts) by default, with an opt-in mapping in a belief lens if a user wants human/IV&V reviews to reduce uncertainty $u$.

#### Q12. Pipeline Site, Catalog Site, CLI & Agent UX
1. **React & Sphinx sites:** Claims hub + rich Claim pages (rendered `body` with LaTeX math and hoverable full-precision values/units, interactive CSV/TOML value tables, `derived_from` lineage, local claim graph, free-form review logs) + automatic `cb:` backlinks ("Cited by") on *every* asset page (Dataframes, Charts, Models, Claims, Notes).
2. **Catalog Versions claim diffs:** Store claim records and small plain-text claim payloads inside `snapshot.json` / `index.json` so catalogs render claim pages and version-to-version claim diffs with zero data-store reads (honoring 0.5's rule).
3. **Public docs vocabulary:** Prefer *"claim graph"* / *"citable, verifiable catalog"* over *"knowledge graph"* in public documentation.
4. **CLI & Agent surface:** Confirm the exact subcommands taught by `chartbook install agents`:
   - `chartbook ls claims [--json]`
   - `chartbook claims show <ref> [--json]`
   - `chartbook claims get <ref>`
   - `chartbook claims write <slug> ...`
   - `chartbook claims audit [<ref>]`
   - `chartbook review add <asset> ...`

#### Q13. Sequencing the `0.7.0` Design Spec Bundle & Phased PRs
Confirm how to split the formal design docs (`docs_src/design/`) and PRs leading up to `0.7.0`:
- **Slice 0 (already planned in `roadmap.md`):** React site default + Sphinx as `[sphinx]` extra.
- **Slice 1 — Dimensional Units & Universal `cb:` Cross-Linking:** Shared canonical unit/type parser on `[dataframes.x.series.*]` and claims; `cb:<ref>` link resolution, validation, and backlinks across `[notes]`, `docs_src/site/*.md`, `docs`, and notebooks on React/Sphinx.
- **Slice 2 — Core Claims (`[claims.*]`, TOML + Keyed CSV, `{ value / values, unit }`, Inline Checking & `chartbook.claims` Front Door):** Manifest loader (inline + multi-file globs), committed-in-git checks, inline `[value](#key)` dimensional & rounding checker, `chartbook.claims.{load,get,path,write}` + CLI, `\cbcheck` LaTeX prose check, Claims hub & pages on React/Sphinx.
- **Slice 3 — Locking, `mode = "claims"` Dependencies & Catalog Claim Diffs:** `chartbook.lock` claim pinning, claim-only dependencies via `gitcache.py`, snapshot claim storage, version-to-version claim diffs on catalog sites.
- **Slice 4 — Free-Form Hash-Bound Reviews & Layer 1 Pedigree Audit:** `[[review]]` logs (`definition` vs. `value` scope) generalized across all assets, `chartbook review` helper, Track 3 verifier hooks, `chartbook claims audit`.
- **Slice 5 — First-Class Bundled Epistemic Plugin (`pluggy`, default-in / opt-out):** Factor Graph over `derived_from` + revisable signed `[[link]]` assessments, Subjective Logic `(b, d, u)` with shared-data correlation awareness, statistical uncertainty propagation, personal `beliefs.toml` lenses, belief-revision impact tracing, and Value-of-Information triage.

---

## 4. Suggested Next Steps

1. Quickly settle the 5 remaining open questions (**Q2, Q10, Q11, Q12, Q13**) above.
2. Convert the settled blueprint into ChartBook's formal design document bundle under `docs_src/design/` (e.g., `units-and-types.md`, `cross-links.md`, `claims.md`, `reviews.md`, `epistemic-plugin.md`, and `plan-0.7.0.md`), updating `docs_src/design/overview.md` and `docs_src/roadmap.md`.
3. Run multi-agent design review on branch `design/claims` before opening Slice 1 implementation PRs.
