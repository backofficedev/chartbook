# Claims & `cb:` Cross-Linking: Settled Decisions & Agent Handoff

> **Status:** **All design questions (Q1–Q13) settled on 2026-12-07** (branch `design/claims`, targeting **ChartBook 0.7.0**).  
> The formal `0.7.0` specification bundle is now written and ready for multi-agent design review before implementation PRs open.

---

## 1. Handoff Brief: Formal `0.7.0` Specification Bundle

Read these documents in order:

1. [`plan-0.7.0.md`](plan-0.7.0.md) — master `0.7.0` release plan, phased PR slices (Slices 0–4), module/schema map, backward-compatibility guarantees, benchmark fixtures, and multi-agent review checklist.
2. [`units-and-types.md`](units-and-types.md) — gradual dimensional unit & type system across `[dataframes.x.series.*]` and `[claims.*]`.
3. [`cross-links.md`](cross-links.md) — universal `cb:<ref>` Markdown links across prose/notebooks, inline value checking, and automatic "Cited by" backlinks.
4. [`claims.md`](claims.md) — `[claims.*]`, TOML + keyed CSV, `{ value / values, unit }`, `chartbook.claims` Python/CLI front door, `\cbcheck` LaTeX checking, `chartbook.lock` pinning, `mode = "claims"`, and catalog version diffs.
5. [`reviews-and-audit.md`](reviews-and-audit.md) — append-only free-form `[[review]]` logs (`definition` vs. `value` scope) across all assets, `verified_by` hooks, Layer 1 deterministic pedigree audit, `[policy.reviews]`, and the `chartbook.auditors` extension seam.
6. [`claims-idea.md`](claims-idea.md) — background motivation narrative and real-world `finm-32800/finm_midterm_report` + Empirical PaperLib worked examples (preserved for eventual README/docs reuse).
7. **Branch `design/epistemic-plugin` (`docs_src/design/epistemic-plugin.md`):** archived post-`0.7.0` design for an optional external epistemic/uncertainty plugin (Factor Graph + Subjective Logic + revisable `[[link]]` weights + VoI triage) behind `chartbook.auditors`.

Existing ChartBook design docs this builds directly on: [`overview.md`](overview.md), [`references.md`](references.md), [`models.md`](models.md), [`pins-and-rebuilds.md`](pins-and-rebuilds.md), [`index-schema.md`](index-schema.md), [`stores-and-backends.md`](stores-and-backends.md), [`trust.md`](trust.md), and [`react-writer.md`](react-writer.md).

---

## 2. Complete Log of Locked-In Decisions (Q1–Q13)

1. **Release target (`0.7.0`):** Everything since `0.6.0` (React site default + `[sphinx]` extra, dimensional units, `cb:` cross-links, Claims, `mode = "claims"`, append-only reviews, Layer 1 audit, and the `chartbook.auditors` plugin seam) ships together as **`0.7.0`**.
2. **Package name stays `ChartBook`:** Broadened positioning *"Package management for empirical research."*
3. **One word for everything: `claim`** (re-verified even without Subjective Logic in `0.7.0`; `"fact"` is a user/catalog `[policy]` status).
4. **Defining rule separating `[dataframes.*]` and `[claims.*]`:** Claims **must be committed raw in git as plain text** so they can be read, diffed, cited, and audited without running upstream code or pulling binary stores. Minimal claim needs only an ID and `body`.
5. **Claim IDs (Q2):** Both semantic slugs (`claim/peak_10y_yield`) and numeric slugs (`claim/0042`) are allowed natively under `[A-Za-z0-9._-]+`; no separate `code`/`number` field; fact-checker appendices auto-number citations in document order.
6. **Two plain-text data formats (TOML + small keyed CSV):** TOML (`data_path`) for scalars/estimates/lists/positional & labeled vectors; small keyed CSV (`table_path` + `key_col`) for 2D paper tables and multi-column curves, sharing identical `#key/subkey` addressing. Non-Python stacks write CSV natively and emit valid TOML via `chartbook claims write`.
7. **Co-located types & unified `{ value / values, unit }` grammar (Q6):** Untyped scalars/lists stay bare; typed scalars/estimates use `{ value, unit, se, ... }`; typed positional/labeled vectors use `{ values, unit }`; CSVs declare per-column `units = { ... }` on `[claims.x]`.
8. **Gradual dimensional unit/type system (Q6):** Shared across `[dataframes.x.series.*]` and `[claims.*]` (`decimal`/`pct`/`bps`, scaled currencies `USD:M`/`USD:B`/`USD:T`, per-period denominators without silent compounding, optional bounds `probability`/`correlation`/`nonnegative`/`range`). Auto-converts within matching dimensions; hard `UnitError` on mismatch; `?as=<unit>` requires declared unit; untyped uses scale `1` or explicit `?scale=`.
9. **Always hand-written, checked inline prose numbers (Q6):** Same Markdown + `$...$`/`$$...$$` LaTeX math everywhere; no `{{ var }}` in `body` and ChartBook never auto-mutates `chartbook.toml`. Default rounding from written decimal places (accepting half-up & half-to-even), explicit `?tol=`, date granularity matching, pure prose labels check existence, mixed digits + words error loudly.
10. **Universal `cb:<ref>` cross-linking (Q5):** Mandatory `cb:` prefix across claim bodies, `[notes]`, `docs_src/site/*.md`, asset `docs`, and notebook Markdown cells (plus local `#key` shorthand inside a claim's own `body`), generating automatic **"Cited by"** backlinks on every asset page.
11. **Objective `derived_from` only in `[claims.*]` (Q10–Q11):** `[claims.*]` carries only objective acyclic `derived_from` lineage (zero `supports`/`contradicts`/`equivalent` keywords). Tracks are purely **inferred** from declared fields (no mandatory `track` field).
12. **Flexible file layout & inline values (Q1, Q4):** Preferred (not enforced) convention: `./claims/` (`[project] claims = ["./claims/*.toml"]`), `./claims/data/` (or `./claims/_data/`), `./claims/reviews/`. Inline `[claims.x.values]` allowed (mutually exclusive with `data_path`/`table_path`) with a gentle non-blocking tip when long. Only hard invariant: claim files must be git-tracked when snapshotted/pinned.
13. **Append-only, hash-bound, free-form `[[review]]` across all assets (Q9, Q10):** Lives outside hashed bytes, targets any asset (`asset = "..."`), supports arbitrarily many reviews over time (different humans, repeated reviews by the same person across refreshes, AI agents), requires only `asset`, `target_hash`, and optional `scope = "definition" | "value"`; all other fields are free-form and queried via `[policy.reviews]`. Claims also support list-valued `verified_by` automated test/proof hooks (`pytest`, `lean`, `command`) gated by `chartbook trust`.
14. **LaTeX separation & `chartbook.claims` front door (Q7, Q10):** Leave LaTeX `tabular` layout to user Python/R/Stata scripts reading `chartbook.claims.{val, vec, load, get, path, write}` (deferring Pydantic-style `Schema`/`Annotated` wrappers to post-`0.7.0`) and CLI `chartbook claims show/get/write`, plus `\cbcheck{val}{ref}` `.tex` prose checking.
15. **`chartbook.lock` pinning, `mode = "claims"` & `#part` data-only rule (Q3, Q8):** `chartbook.lock` pins claims by default on both full and `mode = "claims"` dependencies; `mode = "claims"` fetches committed plain-text claims via `gitcache.py` + `lock.py` without running upstream builds or requiring Parquet stores. `#part` *always* addresses data keys, never claim metadata.
16. **Strictly deterministic Core `0.7.0` + `chartbook.auditors` plugin seam (Q11):** Subjective Logic / Factor Graph epistemic scoring is **deferred out of `0.7.0`** and archived on branch `design/epistemic-plugin`. `0.7.0` ships 100% objective Layer 1 deterministic pedigree auditing (`chartbook claims audit`: open holes, stale hashes, shared-source provenance, `--impact` blast radius, licenses, verifiers) plus the opt-in read-only `chartbook.auditors` entry-point seam.
17. **Site, Catalog & CLI/Agent UX (Q12–Q13):** Claims hub + detail pages + `cb:` backlinks on React (default) and Sphinx (`[sphinx]` extra); claim payloads stored inside snapshot `index.json` for zero-data-read catalog version diffs; public docs use *"claim graph"* / *"citable, verifiable catalog"*; CLI commands taught via `chartbook install agents`; implemented across 5 phased slices (Slices 0–4 in [`plan-0.7.0.md`](plan-0.7.0.md)).

---

## 3. Next Step

All multi-agent design-review findings (3 parallel specialist reviews against the real codebase:
Units/Writers, Claims/Lockfile/Store, Reviews/Hashing/Security) have been incorporated into
[`plan-0.7.0.md`](plan-0.7.0.md) and the four component specs. Proceeding into Slice 0–4
implementation on `design/claims`.
