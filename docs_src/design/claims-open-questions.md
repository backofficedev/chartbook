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
11. **Hash-bound reviews separated from claim bytes:** Reviews/attestations live outside the hashed claim payload (avoiding hash cycles) and distinguish **definition/code approval** (survives data refreshes) from **value/edition approval** (invalidated when numbers shift).
12. **Core vs. first-class bundled plugin:** Core ChartBook owns `[claims.*]`, TOML/CSV data, dimensional type/unit checks, inline/`cb:` link checking, `chartbook.lock` hashing, `mode = "claims"` dependencies, LaTeX export, review logs, site pages, and Layer 1 deterministic pedigree auditing. The epistemic/uncertainty engine (Factor Graph / Subjective Logic / weighted `[[link]]` belief propagation, Value-of-Information triage, "whose priors?" lenses) ships as a **bundled, default-in, opt-out `pluggy` plugin** reading `index.json`.

---

## 3. Open Questions to Resolve

### Group A — Manifest Layout & Claim Organization

#### Q1. Splitting claims across multiple files (`chartbook.toml` vs. `claims/*.toml`)
In a small pipeline, 3–5 `[claims.*]` entries fit nicely inside `chartbook.toml`. In a 70-exhibit collaborative report like `finm_midterm_report`, putting 150–250 claims into `chartbook.toml` will cause constant Git merge conflicts across contributors (the exact reason `finm_midterm_report` keeps each student's exhibit in its own `.py` and `.tex` file!).
- **Option A:** Allow a manifest key like `claims_dir = "./claims"` (or `[claims] include = ["./claims/*.toml"]`) where each file declares `[claims.<slug>]` (or one claim per file).
- **Option B:** Keep `[claims.*]` strictly in `chartbook.toml` in v1 (matching `[charts.*]` and `[dataframes.*]`), and add multi-file includes only if needed.
- **Current leaning:** Option A feels essential for collaborative reports (like `finm_midterm_report`), provided every claim ID remains globally unique within the pipeline and the loader errors loudly on duplicate keys.
- **Needs decision:** What file layout works best for both solo pipelines and 70-contributor repos?

#### Q2. Claim IDs: semantic slugs vs. numeric IDs (for third-party fact-checkers)
ChartBook assets use lowercase slugs (`peak_10y_yield`, `recession_spread_clear`). Traditional enterprise fact-checkers often prefer sequential numbers (`F001`, `C042`, *"Claim #14 on page 23"*).
- **Option A:** Canonical IDs are semantic slugs (`claim/peak_10y_yield`), with an optional human-facing `code` or `number` field—or auto-numbered per rendered document in the fact-checker appendix.
- **Option B:** Allow numeric slugs natively (`claim/0042` is already legal under `[A-Za-z0-9._-]+`), leaving naming convention to the author/policy.
- **Needs decision:** Does Option B + per-document appendix numbering cover enterprise fact-checkers cleanly?

#### Q3. Sub-object addressing (`#part`) vs. built-in claim metadata (`body`, `name`, `description`)
Under `references.md`, `claim/peak_10y_yield#peak_pct` addresses key `peak_pct` inside `data_path` (and nested TOML keys could use `#stats/mean` since `#part` already permits `/`). What if a user or template wants the claim's `body`, `name`, or `description` instead of a user key?
- **Option A:** `#part` **always** means a key in `data_path` (never metadata). Built-in metadata is accessed via API/template properties (`claim("...").body`, `claim("...").name`, `\cbclaimbody{...}`), avoiding any reserved-key collision.
- **Option B:** Reserve `#body`, `#name`, `#description` (refusing user TOML keys with those names) or namespace user keys under `#data/peak_pct`.
- **Current leaning:** Option A is cleaner, shorter (`#peak_pct` instead of `#data/peak_pct`), and matches how `dataframe#series` addresses columns rather than dataframe metadata.

#### Q4. Inline static values vs. always requiring `data_path`
If a Track 1 claim has only 1–2 tiny hand-entered constants (e.g., the Fed's 2% inflation target, or a historical benchmark cited from a paper), must it create a separate `_claims/fed_target.toml` file, or can `[claims.fed_target.values]` live inline in `chartbook.toml`?
- **Option A:** Allow **either** inline `[claims.x.values]` (for static/hand-authored numbers) **or** `data_path = "./_claims/x.toml"` (for code-generated outputs), mutually exclusive—exactly mirroring ChartBook's `docs` vs. `docs_path` pattern!
- **Option B:** Always require `data_path` when a claim carries structured values.
- **Current leaning:** Option A matches `docs` / `docs_path` idiomatically and avoids tiny one-line files for static external benchmarks.

---

### Group B — Inline Number Checking & `cb:` Cross-Linking

#### Q5. Exact `cb:` link grammar & local `#key` disambiguation
We want one Markdown link syntax across claim bodies, `[notes]`, `docs_src/site/*.md`, `docs`, and notebooks:
- Inside a claim `body`: `[1.82%](#dfii10_prev)` refers to `dfii10_prev` in *this* claim's values.
- Anywhere (including notes, notebooks, and other claims): `[0.83 pp](cb:claim/real_yields#dgs10_yoy)` or `[FRED pull](cb:fred)` or `[Exhibit 24](cb:chart/recession_signals)`.
- **Edge cases to settle:**
  1. Should `cb:` be mandatory for all cross-asset links (so `[text](guide/intro.md)` and `[text](#section-heading)` in a note are never misread as ChartBook refs)? *(Strongly recommended: yes!)*
  2. Inside a claim `body`, what if someone writes a regular prose link to a claim without a number (`As shown in [our real-yields claim](cb:claim/real_yields)`) vs. quoting a checked number (`[0.83 pp](cb:claim/real_yields#dgs10_yoy)`)? How does the checker distinguish a **checked value link** from a **plain descriptive label link** to the same `#key` (e.g., `[the YoY change](cb:claim/real_yields#dgs10_yoy)`)?
     - *Candidate rule:* If the link points to a claim `#key` **and** the link text parses as a number/date/boolean (optionally with unit suffix like `%`, `pp`, `bp`, `bps`, `$`, `B`, `M`), verify it against the TOML value! If the link text is purely prose words (`[the peak yield](cb:claim/x#peak_pct)`), verify the key exists and link to it without failing numeric comparison. (Wait: what about mixed text like `[up 0.83 pp](...)`? Needs a crisp, predictable rule—no magic guessing!)
  3. Should `cb:` links in **Jupyter notebooks** be resolved only in Markdown cells during `chartbook docs build`, and checked by `chartbook run --check`?

#### Q6. ~~Exact rounding tolerance, unit scaling, and explicit overrides~~ *(RESOLVED — see Section 2, items #6–#8)*
Settled: gradual dimensional unit system (`decimal`/`pct`/`bps`, scaled currencies `USD:M`/`USD:B`/`USD:T`, per-period denominators without silent compounding, optional bounds), co-located `{ value / values, unit }` syntax in TOML + per-column `units` for keyed CSVs, exact decimal-place rounding (accepting half-up & half-to-even), explicit `?tol=` overrides, date granularity matching, pure prose labels vs. loud error on mixed digits+words, `?as=` strictly requiring a declared unit, and `?scale=` for untyped values.
- *Tiny remaining edge case to confirm:* optional Python `claims.Schema` / `Annotated[float, Unit(...)]` helper API surface (whether it ships in Phase 1 or right after core TOML/CSV).

#### Q7. LaTeX export & templating ergonomics
For reports like `finm_midterm_report`:
- Should ChartBook generate a `.tex` macro file (`_build/chartbook_claims.tex` or a manifest-configured path) on `chartbook run` / `chartbook claims export --latex`?
- What macro shape feels best in real `.tex` files?
  - E.g. `\cbclaim{recession_spread_clear}{spread_monthly_oct}` (raw/formatted) vs. `\cbclaim[fmt=.1f]{recession_spread_clear}{spread_monthly_oct}` vs. checking hardcoded `.tex` prose too via a LaTeX macro `\cbcheck{0.9}{recession_spread_clear#spread_monthly_oct}`?
  - *(Note: `\cbcheck{0.9}{...}` brings the exact same "readable in git + checked against TOML" superpower to `.tex` files too!)*

---

### Group C — Dependencies, `chartbook.lock`, and Derived-Only Workflows

#### Q8. Claim-only dependencies (`mode = "claims"`) in `[dependencies]` and `chartbook.lock`
```toml
[dependencies]
"Weijie-Shen/finm32800_hw2_curve_data" = { git = "https://github.com/...", rev = "report-data", mode = "claims" }
```
Questions to settle:
1. Where do the committed plain-text claim files live locally once pinned—inside ChartBook's git cache (`~/.chartbook/git/`), copied into the store, or embedded/hashed right inside `chartbook.lock` (so even an offline machine with zero cache and zero store can read pinned upstream claim values straight from the repo)?
2. For a **full dependency**, should `chartbook.lock` pin claims by default (just like dataframes and models—yes, because they're committed plain text and tiny!), or only claims actually referenced?
3. **Transitive lineage across claim-only dependencies:** If Repo B pins Repo A with `mode = "claims"`, and Repo A's claim was `derived_from` a Parquet dataframe in Repo A (which Repo B does not have in its store), should Repo A commit a lightweight provenance summary (e.g., dataframe hash / `as_of` date / commit) in its claim/index metadata so Repo B's `chartbook claims audit` can still inspect the full upstream chain without needing Repo A's Parquet store?
4. **Clean-repo / committed-only rule for claims:** If a user edits a claim's `data_path` locally and hasn't committed it yet, `chartbook run --check` works live (just like local dataframes), while `chartbook snapshot` (and `mode = "claims"` pinning) requires everything in the claim to be committed in git. Confirm?

---

### Group D — Reviews, Attestations, and Governance

#### Q9. File layout & schema for human and agent review logs
To avoid hash cycles, reviews must live outside the hashed claim payload and point to `(claim_id, hash)`.
- **Where should they live?**
  - Option A: One committed file `_claims/reviews.toml` (append-only `[[review]]` entries—simple, one place to read, easy `git diff`, minor merge conflict risk in 70-student repos).
  - Option B: One review file per claim or per reviewer (`_claims/reviews/<claim_id>.toml` or `_claims/reviews/<claim_id>/<timestamp>_<reviewer>.toml`)—zero merge conflicts across concurrent reviewers and agents!
- **Two approval scopes:** Confirm the exact distinction between:
  - `scope = "definition"` (or `"method"`): binds to `definition_hash` + `code_commit` (IV&V / legal clearance that **survives routine data refreshes** as long as the pipeline code & claim definition haven't changed!).
  - `scope = "value"` (or `"edition"`): binds to `value_hash` (point-in-time fact-check / copy-edit that **invalidates if a number moves**).
- **Unified governance with existing chart/dataframe fields:** `[charts.*]` already has `date_cleared_by_iv_and_v`, `last_legal_clearance_date`, `last_cleared_by`. Should the new attestation/review mechanism stay claim-specific first, or generalize cleanly to cover *any* asset (`chart/x`, `dataframe/y`, `claim/z`)?
- **Independent AI agent reviews:** What fields should an agent review entry record (e.g., `reviewer`, `kind = "human" | "agent"`, `model`, `prompt_or_rubric`, `verdict = "approved" | "flagged" | "comment"`, `notes`, `reviewed_at`, `target_hash`)?

---

### Group E — Epistemic Plugin, Tracks, and Mathematical Semantics

#### Q10. Exact Track definitions & `[policy]` integration
In `claims-idea.md` Section 4 we sketched 5 tracks (0: Plain, 1: Grounded Quantitative, 2: Statistical Estimate, 3: Formal/Deductive, 4: Epistemic/Identification).
- Should tracks be **inferred from which fields a claim fills in** (ChartBook's existing philosophy: *"infer what can be inferred; policy decides what is required"*), OR explicitly declared (`track = "statistical"`)?
- For **Track 2 (Statistical Estimate)**, what minimal standard key names in `_claims/*.toml` should the uncertainty-propagation plugin recognize (e.g., `estimate`, `se`, `ci_low`, `ci_high`, `ci_level`, `n`, `p_value`, `sample_start`, `sample_end`), while still keeping the TOML file completely free-form?
- For **Track 3 (Formal / Deductive)**, how should a claim link to a verifier (e.g., `proof = { tool = "lean", file = "...", theorem = "..." }` or `test = "tests/test_corporate_credit_spreads.py::test_..."`) so `chartbook run --check` knows whether the proof/test passed at this commit?

#### Q11. Epistemic plugin math: Factor Graph + Subjective Logic + Revisable `[[link]]` Assessments
With `[[link]]` entries separated out of `[claims.*]` (Section 2, item #10), settle the exact mathematical contract for the default-in epistemic plugin:
1. **Default belief representation:** Subjective Logic opinions `(b, d, u)` where $b + d + u = 1$ (with unreviewed claims starting at `(0, 0, 1)` = total uncertainty), mapping cleanly to a scalar projected probability $p = b + a \cdot u$ when someone wants a single number or threshold (`p > 0.99`). Does this feel right as the default?
2. **How `derived_from` and signed `[[link]]` entries act as factors:**
   - `derived_from` (objective upstream claim in Core): defaults to a necessary-premise factor (if a required upstream premise drops, downstream belief drops; at $u=0$, exact Boolean implication).
   - `[[link]]` with `weight` $\in [-1, +1]$ (or log Bayes factor): `weight > 0` strengthens belief (discounted when `index.json` shows two supporting claims share an upstream dataset or pipeline!); `weight < 0` lowers belief; `symmetric = true` couples both directions (`+1.0` = `iff` / equilibrium equivalence, `-1.0` = mutual exclusion).
3. **Where default author assessments vs. personal priors ("belief lenses") live:**
   - Authors can commit a repo-default `epistemics.toml` (their argument's weights); readers/reviewers layer an optional personal `beliefs.toml` (gitignored or named per reviewer/team) overriding weights and premise priors without touching any claim hash.
4. **How reviews feed into the epistemic layer (optional vs. separate):** Should human/agent reviews stay strictly in Layer 1 (objective audit facts), or can a belief lens optionally map *"IV&V cleared + 2 human reviews"* to reduced uncertainty $u$?

---

### Group F — Site UX, Agent CLI, and Phased Delivery

#### Q12. Pipeline Site, Catalog Site, and Coding Agent (`llms.txt` / CLI) UX
- **React & Sphinx sites:** How prominent should the Claims hub and interactive local graph be? Should `cb:` backlinks appear on every asset page (Dataframes, Charts, Models, Claims, Notes)?
- **Catalog Versions diff:** Showing plain-text claim diffs between two snapshots of a pipeline looks huge—should snapshots store claims directly in `snapshot.json` / `index.json` so catalogs render claim pages and diffs without touching data files (keeping 0.5's "catalog reads no data" rule)?
- **Public docs vocabulary:** Decide where public-facing docs should say *"claim graph"* / *"verifiable, citable catalog"* rather than *"knowledge graph"* (keeping documentation plain and avoiding semantic-web jargon).
- **Coding agents:** What new CLI commands should `chartbook install agents` teach? Candidate minimal set:
  - `chartbook ls claims [--json]`
  - `chartbook claims show <ref> [--json]`
  - `chartbook claims write <slug> ...`
  - `chartbook claims audit [<ref>]` (Layer 1 pedigree + open holes + review coverage)
  - `chartbook claims export --latex <path>`

#### Q13. Phasing the design docs & implementation PRs
Before implementation begins, how should we split this into bite-sized, independently shippable releases/PRs (matching ChartBook's incremental style in `overview.md`)?
A natural 4-phase cut to critique:
- **Phase 1 — Universal `cb:` cross-linking + Core Claims (Track 0 & Track 1):** `[claims.*]` (and multi-file include if chosen), TOML `data_path`, Markdown + LaTeX `body`, `[value](#key)` precision checking, `cb:<ref>` link resolution + backlinks across claims/notes/notebooks/sites, Claims hub & claim pages on React/Sphinx, `chartbook claims write` CLI.
- **Phase 2 — Locking, Claim-Only Dependencies & LaTeX Export:** `chartbook.lock` claim hashing, `mode = "claims"` dependencies, `_build/chartbook_claims.tex` macro export + document fact-checker checklist, catalog versioned claim diffs.
- **Phase 3 — Hash-Bound Reviews & Layer 1 Pedigree Audit:** Separate git-committed human/agent review logs (code/definition approval vs. value approval), Track 3 proof/test hooks, `chartbook claims audit` (weakest-link / open holes / license & staleness report).
- **Phase 4 — First-Class Bundled Epistemic Plugin (`pluggy`, default-in / opt-out):** Minimal 4-relation Factor Graph over `index.json`, Track 2 statistical uncertainty propagation, Subjective Logic `(b, d, u)` inference with shared-data correlation awareness, personal `beliefs.toml` lenses, belief-revision impact tracing, and Value-of-Information review triage.

---

## 4. Suggested Next Steps (For Tomorrow's Session)

1. Walk through **Q1–Q13** above with the maintainer and record concrete decisions (moving items from *Open* to *Decided*).
2. Once decided, split the settled design into formal ChartBook design documents under `docs_src/design/` (e.g., `claims.md`, `cross-links.md`, `epistemic-plugin.md`, and a phased `plan-claims.md`), cross-linked from `docs_src/design/overview.md` and `docs_src/roadmap.md`.
3. Have independent review agents critique the formal design bundle on this feature branch before starting Phase 1 implementation.
