# Design: the plan for 0.7.0

```{note}
Master release and phased-PR plan for **ChartBook 0.7.0**, settled with the maintainer through
2026-12-07 on branch `design/claims`. Everything since `0.6.0`—the React site default + Sphinx
extra, gradual dimensional units, universal `cb:` cross-linking, first-class `[claims.*]`,
`mode = "claims"` git dependencies, append-only free-form `[[review]]` logs, Layer 1 deterministic
pedigree auditing, and the `chartbook.auditors` plugin seam—ships together as **`0.7.0`**.

Status: **design settled 2026-12-07; ready for multi-agent review before Slice 0/1 PRs.**
Read the four component specifications alongside this plan:

1. {doc}`units-and-types` — gradual dimensional unit & type system across series and claims.
2. {doc}`cross-links` — universal `cb:<ref>` Markdown linking, value checking, and backlinks.
3. {doc}`claims` — `[claims.*]`, TOML + keyed CSV, `chartbook.claims`, LaTeX `\cbcheck`,
   `chartbook.lock`, `mode = "claims"`, and catalog version diffs.
4. {doc}`reviews-and-audit` — append-only `[[review]]` logs, `verified_by`, Layer 1 pedigree audit,
   `[policy]` review gates, and the `chartbook.auditors` plugin seam.

*(The exploratory Factor Graph / Subjective Logic epistemic plugin design is deliberately deferred
out of `0.7.0` and preserved on branch `design/epistemic-plugin`.)*
```

## 1. What 0.7.0 delivers, in one picture

`0.6.0` solved reproducible data and model dependencies across pipelines. **`0.7.0` closes the last
mile to technical prose and empirical claims—and makes the lighter React site the default:**

1. **React by default; Sphinx as `[sphinx]` extra** (Slice 0): lighter default install (~30 fewer
   packages, no `pydata-sphinx-theme` / `sphinx-book-theme` / `Sphinx` pin conflicts), while
   `pip install "chartbook[sphinx]"` keeps both Sphinx themes working seamlessly.
2. **Gradual dimensional units & universal `cb:` cross-linking** (Slice 1): "TypeScript for
   technical prose" shared across dataframe series and claims, plus writer-agnostic `[label](cb:ref)`
   links and automatic **"Cited by"** backlinks across notes, site pages, asset write-ups, and
   notebooks.
3. **First-class Claims & `chartbook.claims` front door** (Slice 2): git-committed plain-text
   TOML + small keyed CSV claims with co-located `{ value / values, unit }` typing, inline checked
   prose numbers, Python (`claims.val/vec/load/get/path/write`) and CLI (`chartbook claims ...`)
   front doors leaving LaTeX `tabular` formatting to user scripts, `\cbcheck` `.tex` prose checking,
   and Claims hubs/pages on React & Sphinx sites.
4. **Claim locking, `mode = "claims"` dependencies & catalog claim diffs** (Slice 3): automatic
   claim pinning in `chartbook.lock`, zero-build / zero-Parquet claim-only git dependencies
   (`mode = "claims"`), and zero-data-read catalog version-to-version claim diffs.
5. **Reviews, verifiers, Layer 1 pedigree audit & `chartbook.auditors` seam** (Slice 4):
   append-only free-form `[[review]]` logs (`definition` vs. `value` scope) across all assets,
   multi-reviewer / repeated / AI-agent workflows, `verified_by` test/proof hooks, deterministic
   `chartbook claims audit` (open holes, shared-source provenance, blast radius), `[policy]` review
   gates, and the opt-in `chartbook.auditors` entry-point seam.

---

## 2. Backward compatibility & packaging invariants

Before landing any PR, hold these invariants across all five slices:

- **Every `0.6.0` manifest loads unchanged:** `[claims.*]`, `unit`, `cb:` links, and `[[review]]`
  are 100% opt-in. Legacy `[dataframes.x.series.y] units = "Percent"` continues to load and parses
  canonically as `pct` (free-text units remain valid custom display-only units).
- **`chartbook/lock/v2` compatibility:** Adding `Claim` records to `chartbook/lock/v2` preserves
  full compatibility with existing `0.6.0` lockfiles (a dependency without claims produces the exact
  same lockfile as `0.6.0`).
- **Keep `markdown-it-py` in core `dependencies`:** When moving the Sphinx stack to the `[sphinx]`
  extra in Slice 0, **`markdown-it-py` MUST remain in core `pyproject.toml` dependencies** because
  `chartbook/crosslinks.py` uses it for AST-accurate Markdown link extraction (skipping fenced code
  blocks and inline code).
- **Zero-data-read catalogs (`0.5.0` invariant):** Claims store their plain-text `body` and
  structured `values` inside the snapshot's `index.json`, so catalog sites render claim pages and
  version diffs without touching external data files.
- **Untrusted-store & trust-gate safety:** Claim text from remote snapshots passes through
  `stored.inert_markdown` + DOMPurify + safe `cb:` route-only rewriting. `mode = "claims"` never
  executes upstream code; `--run-verifiers` honors `chartbook trust` ({doc}`trust`).
- **Singular implementations:** Unit parsing (`chartbook/units.py`), link parsing
  (`chartbook/crosslinks.py`), reference parsing (`chartbook/refs.py`), and hashing
  (`chartbook/hashing.py`) each have exactly one implementation.

---

## 3. Phased implementation slices (5 PR groups)

Each slice leaves `main` green, ships real user value, and is reviewed independently. Do not bump
`__version__` until all slices land and release verification passes.

| Slice | Title | Depends on | Headline user payoff |
|---|---|---|---|
| **Slice 0** | React site default + `[sphinx]` extra | `0.6.0` | Lighter default install; React sites by default; Sphinx preserved behind `[sphinx]` |
| **Slice 1** | Dimensional units & universal `cb:` cross-linking | Slice 0 | Units & bounds on dataframe series; writer-agnostic `cb:` links & "Cited by" backlinks everywhere |
| **Slice 2** | Core Claims, `chartbook.claims` & `\cbcheck` | Slice 1 | `[claims.*]` (TOML + CSV), inline checked prose, Python/CLI front doors, LaTeX checking, Claims site hub/pages |
| **Slice 3** | Claim locking, `mode = "claims"` & catalog diffs | Slice 2 | Pin claims in `chartbook.lock`; cite upstream WRDS/CRSP claims from git with no Parquet store; version-to-version claim diffs |
| **Slice 4** | Free-form `[[review]]`, `verified_by`, Layer 1 audit & `chartbook.auditors` | Slice 3 | Multi-reviewer / AI-agent append-only reviews, `definition` vs. `value` scope, `chartbook claims audit`, `[policy.reviews]`, plugin seam |

---

### Slice 0 — React site default + Sphinx as `[sphinx]` extra

Follows the steps already verified in {doc}`../roadmap` (Section "0.7.0 (planned)"):

- **Code changes:**
  - `pyproject.toml`: move `Sphinx`, `pydata-sphinx-theme`, `sphinx-book-theme`, `myst-nb`,
    `myst-parser`, `ablog`, `sphinx-autodoc2`, `sphinx-copybutton`, `sphinx_design`,
    `sphinx_external_toc`, `linkify-it-py` into `[project.optional-dependencies] sphinx = [...]`.
    Keep `markdown-it-py` and `Jinja2` in core `dependencies`.
  - `src/chartbook/config.py`: change default `[site] writer` from `"sphinx"` to `"react"`.
  - `src/chartbook/cli.py`, `src/chartbook/build_docs.py`: run `_check_sphinx_installed()` only
    when `writer == "sphinx"`, with a clear install hint (`pip install "chartbook[sphinx]"`). Refuse
    a Sphinx-only `[site] theme` without `writer = "sphinx"` and explain the fix.
  - `src/chartbook/template/`, `examples/`: verify `chartbook init` template and all examples build
    cleanly with React and no Sphinx installed.
- **Acceptance tests:**
  - Test building a React pipeline and catalog site with `sphinx` blocked from import (`sys.modules`
    guard).
  - Test error messages when `writer = "sphinx"` is requested without the extra installed.

---

### Slice 1 — Dimensional units & universal `cb:` cross-linking

Implements {doc}`units-and-types` and the asset-level core of {doc}`cross-links`:

- **New modules:**
  - `src/chartbook/units.py` — `UnitSpec`, `parse_unit()`, `convert()`, `check_bounds()`,
    `parse_prose_value()`, `check_prose_match()`, `UnitError`. Pure `decimal.Decimal` arithmetic.
  - `src/chartbook/crosslinks.py` — `markdown-it-py` link extractor (ignoring code blocks/spans),
    `cb:<ref>[?<query>]` parser, target resolver, backlink inverter, writer URL rewriter.
- **Touched modules & schemas:**
  - `src/chartbook/manifest.py`: accept `unit` (canonical) and `units` (legacy alias, mutually
    exclusive with `unit`), `bounds`, and `range` on `[dataframes.x.series.*]`.
  - `src/chartbook/index.py`, `src/chartbook/schemas/chartbook/v1/Series.json` (plus other asset
    schemas): emit normalized `unit`, `unit_spec`, `bounds`, `range` on `Series`; emit `links_out`
    and `cited_by` on asset/pipeline records.
  - `src/chartbook/check.py`: validate series units/bounds (respecting `--skip-outputs` and
    `size_threshold`) and validate all `cb:` links across `[notes]`, `docs_src/site/*.md`, asset
    `docs`/`docs_path`, and notebook Markdown cells.
  - `src/chartbook/writers/react.py`, `src/chartbook/writers/sphinx.py`, `src/chartbook/sitefiles.py`,
    `web/src/`: rewrite `cb:` links to site routes / relative `.html` URLs (safely for untrusted
    store records) and render **"Cited by"** backlinks on every asset page.
- **Acceptance tests:**
  - `tests/test_units.py`: every unit family, FRED `pct` vs. CRSP `decimal` conversion, dimension
    mismatch errors, per-period non-compounding refusal, half-up & half-to-even rounding ties,
    explicit `?tol=`, `?as=` on untyped refusal, date granularity matching, ambiguous slash-date
    refusal, domain bounds.
  - `tests/test_crosslinks.py`: `cb:` extraction ignoring code blocks, broken-link errors,
    cross-pipeline dependency enforcement, React + Sphinx URL rewriting, backlinks in `index.json`,
    untrusted-store sanitization.

---

### Slice 2 — Core Claims, `chartbook.claims` front door & LaTeX `\cbcheck`

Implements Sections 1–6 and 8 of {doc}`claims`:

- **New modules & schemas:**
  - `src/chartbook/claims.py` — public front door (`val`, `vec`, `write`, `load`, `get`, `path`,
    `ClaimData`, `ClaimValue`, `ClaimVector`, `ClaimTable`), TOML + keyed CSV payload parser and
    atomic canonical writer, `\cbcheck{val}{ref}` parser & auto-numbered fact-checker appendix
    generator.
  - `src/chartbook/schemas/chartbook/v1/Claim.json` — JSON Schema for `Claim` index records.
- **Touched modules:**
  - `src/chartbook/refs.py`: add `"claim"` to `KINDS` and `"claim": "claims"` to `KIND_TABLES`.
  - `src/chartbook/manifest.py`: parse `[claims.*]` in `chartbook.toml` plus multi-file globs via
    `[project] claims = [...]`; validate mutual exclusivity of `body`/`body_path` and
    `data_path`/`table_path`/`values`; validate `key_col`, `units`, `bounds`, `derived_from`
    (strict DAG cycle detection; reject undeclared cross-pipeline deps); gentle non-blocking tip
    for long inline `[claims.x.values]`; `[project] tex_files` support.
  - `src/chartbook/resolve.py`, `src/chartbook/assets.py`: add `"claim"` to `RESOLVABLE_KINDS`;
    enforce `#part` data-only addressing on claims (`claims.get("claim/x#part")` and `cb:` links).
  - `src/chartbook/hashing.py`: compute canonical `definition_hash` and `content_hash` for claims.
  - `src/chartbook/check.py`: enforce git-tracked invariant for claim files (with
    `--allow-untracked` escape hatch for local drafting); validate TOML/CSV payloads, bounds,
    inline `#key` and `cb:claim/...#key` value/unit/rounding checks (including mixed-digits+words
    loud errors), and configured `tex_files` `\cbcheck` macros.
  - `src/chartbook/index.py`: emit `Claim` records (including inline `body` and structured `values`
    for zero-data-read catalogs).
  - `src/chartbook/cli.py`: add `chartbook ls claims`, `chartbook claims show/get/write/check-tex`.
  - `src/chartbook/writers/react.py`, `src/chartbook/writers/sphinx.py`, `web/src/`: Claims hub
    (shown only when claims exist), Claim detail pages with KaTeX/MyST math, hoverable exact
    value/unit tooltips, interactive value/CSV tables, `derived_from` graph, and `cited_by`
    backlinks.
  - `src/chartbook/agents_section.md`, `src/chartbook/skills/`: teach coding agents the new claim
    CLI commands.
- **Acceptance tests:**
  - `tests/test_claims.py`: minimal prose-only claim, numeric slug (`claim/0042`), multi-file
    `[project] claims` globs + duplicate ID error, TOML scalars/estimates/positional & labeled
    vectors, keyed CSV (Fama–French Table 6 fixture), `#part` data-only collision test (`name` /
    `body` key in data), `claims.write()` $\to$ `claims.load()` $\to$ `.as_unit()` round-trip,
    git-ignored claim failure, `\cbcheck` pass/fail + fact-checker appendix, React & Sphinx build
    smoke tests.

---

### Slice 3 — Claim locking, `mode = "claims"` dependencies & catalog diffs

Implements Sections 7–8 of {doc}`claims`:

- **Touched modules & schemas:**
  - `src/chartbook/manifest.py`: accept optional `mode = "claims"` on `[dependencies]` entries
    (for both `git` and `path` deps; refuse unknown `mode` values).
  - `src/chartbook/gitcache.py`, `src/chartbook/lock.py`, `src/chartbook/snapshot.py`,
    `src/chartbook/schemas/chartbook/lock/v2.json`:
    - Pin `Claim` records by default alongside `Dataframe` and `Model` records (checked by
      `content_hash`).
    - For `mode = "claims"` dependencies: fetch git commit into cache, extract and store only
      git-tracked claim files (and review / provenance files), pin `Claim` records, never run
      upstream build scripts and never require `chartbook trust` or a shared Parquet store.
    - Store `Claim` records inside `snapshot.json` / snapshot `index.json`.
  - `src/chartbook/resolve.py`: resolve cross-pipeline `claim/...` references through
    `chartbook.lock` + store; fail loudly with an actionable message if someone tries to load a
    dataframe/model/chart from a `mode = "claims"` dependency.
  - `src/chartbook/indexdiff.py`, `src/chartbook/versions.py`, `web/src/`: diff `Claim` records
    across catalog snapshots (`body` changes, key-level numeric value deltas, `definition_hash` vs.
    `content_hash` changes) with zero data-store reads.
  - `src/chartbook/lineage.py`: include `claim` dependencies and optional `provenance_path` upstream
    data stamps in lineage output.
- **Acceptance tests:**
  - `tests/test_claims_lock.py`: end-to-end FINM-style multi-repo fixture — upstream repo with a
    gitignored Parquet file and committed claims, downstream repo declaring `mode = "claims"` git
    dep, running `chartbook pin`, `chartbook check`, `claims.load("upstream:claim/...")`, and
    `chartbook claims check-tex` with **no** upstream build and **no** Parquet store; verify loading
    upstream dataframe fails loudly; verify catalog version diff shows exact numeric claim changes
    between two snapshots.

---

### Slice 4 — Free-form `[[review]]`, `verified_by`, Layer 1 audit & `chartbook.auditors`

Implements {doc}`reviews-and-audit`:

- **New modules & schemas:**
  - `src/chartbook/reviews.py` — discovery (`./claims/reviews/*.toml` or `[project] reviews`),
    validation (`asset`, `target_hash`, `scope`), free-form field preservation, hash-freshness
    evaluation (`definition_hash` vs. `content_hash`), and `tomlkit`-backed append helper for
    `chartbook review add`.
  - `src/chartbook/audit.py` — Layer 1 deterministic pedigree engine (transitive `derived_from`
    walk, inline & `\cbcheck` status, review coverage & open holes, shared-source provenance
    detection, `--impact` blast radius, `verified_by` execution behind `chartbook trust`, expired
    licenses, `[policy.reviews]` evaluation) + `ClaimAuditor` protocol & `chartbook.auditors`
    entry-point loader.
  - `src/chartbook/schemas/chartbook/v1/Review.json` — JSON Schema for `Review` index records.
- **Touched modules:**
  - `src/chartbook/hashing.py`: extend `definition_hash` to non-claim assets (`dataframe`, `chart`,
    `model`, `notebook`, `note`, `file`) so `scope = "definition"` reviews work uniformly across
    every asset kind.
  - `src/chartbook/manifest.py`, `src/chartbook/conf_validation.py`, `src/chartbook/diagnostics.py`:
    parse `[project] reviews`, `verified_by` on claims, `[policy.required] claims`,
    `[[policy.reviews]]`, and `[policy.units]`.
  - `src/chartbook/index.py`: emit `Review` records with computed `current` boolean.
  - `src/chartbook/cli.py`: add `chartbook review add <asset> ...` and
    `chartbook claims audit [<ref>] [--json] [--check] [--impact <ref>] [--run-verifiers]
    [--auditor <name>] [--auditor-opt k=v]`.
  - `src/chartbook/writers/react.py`, `src/chartbook/writers/sphinx.py`, `web/src/`: render
    append-only review history timeline (distinguishing current vs. historical, `definition` vs.
    `value`, human vs. AI) and verifier status on every asset page; filter Claims hub by review
    coverage / open holes.
  - `src/chartbook/agents_section.md`, `src/chartbook/skills/`: document `claims audit` and
    `review add` for coding agents.
- **Acceptance tests:**
  - `tests/test_reviews_and_audit.py`: multi-reviewer / repeated-review / AI-agent append-only
    timeline across `claim` and `chart` assets; `definition` review surviving a data refresh while
    `value` review becomes historical; `[policy.reviews]` rejecting AI-only clearance while passing
    human IV&V + legal; `verified_by` `pytest` execution gated by `chartbook trust`; Layer 1
    shared-source provenance detection & `--impact` blast radius; mock third-party
    `chartbook.auditors` plugin loading and read-only invocation.

---

## 4. End-to-end benchmark fixtures (release gate before tagging 0.7.0)

Before tagging `0.7.0`, two realistic example / integration fixtures must pass end-to-end (built
with React default *and* verified with `[sphinx]` extra):

1. **Multi-repo report fixture (modeled on `finm-32800/finm_midterm_report`):**
   - Upstream repo A (public FRED-like pipeline) + Upstream repo B (derived-only WRDS-like repo with
     gitignored raw data and committed claims, depended on via `mode = "claims"`).
   - Downstream report repo combining claims, a Python LaTeX `tabular` generator script reading
     `claims.load()`, `.tex` prose verified with `\cbcheck`, multi-file `./claims/*.toml`,
     append-only human + AI reviews in `./claims/reviews/`, and a simulated data refresh proving
     stale-prose detection + durable `definition` clearance.
2. **Empirical PaperLib fixture (modeled on Fama & French 1993 Table 6):**
   - Keyed CSV `table6_published.csv`, `table6_replicated.csv`, and `table6_extended.csv` with
     per-column units (`pct/mo`, `stat`, `decimal`), cross-linked via `cb:claim/...#S1B1/alpha`
     with automatic `pct/mo` $\leftrightarrow$ `bps/mo` checking and catalog version diffs.

---

## 5. Multi-agent review checklist (before starting Slice 0/1 code)

Reviewing agents auditing this `0.7.0` spec bundle should check these specific edge cases:

1. **Unit edge cases ({doc}`units-and-types`):**
   - Confirm per-period display shorthand (`[−0.34%](#S1B1/alpha)` on `pct/mo`) cannot silently mask
     an annualization error, or decide whether `/mo` must appear inside `?as=` / brackets.
   - Confirm `bbl:k`/`bbl:M` vs. `Mbbl`/`MMbbl` oil-volume spelling.
   - Confirm exact behavior for negative numbers with currency symbols (`-$1.2B` vs. `$-1.2B` vs.
     `($1.2B)` accounting parentheses).
2. **Link & `#part` edge cases ({doc}`cross-links`, {doc}`claims`):**
   - Confirm `markdown-it-py` AST extraction handles MyST math blocks (`$$...$$`) and links inside
     Markdown tables without false positives.
   - Confirm `#part` character set (`[A-Za-z0-9._/-]+`) suffices for CSV row keys (what about keys
     with spaces or `+`? Currently refused with clear guidance matching `Series` column rules).
3. **Lockfile & `mode = "claims"` edge cases ({doc}`claims`):**
   - Confirm `chartbook store gc` keeps claim objects referenced by `mode = "claims"` entries in
     `chartbook.lock`.
   - Confirm behavior when an upstream repo switches between `mode = "claims"` and a full
     dependency in `chartbook.toml`.
4. **Definition hash stability ({doc}`reviews-and-audit`):**
   - Confirm exact field set hashed into `definition_hash` for non-claim assets (`chart`,
     `dataframe`, `model`) so whitespace/reordering in `chartbook.toml` never causes spurious
     `definition` review invalidation.
5. **Untrusted-store & trust-gate audit:**
   - Confirm `mode = "claims"` never runs `git` hooks or upstream build/verifier scripts, and that
     all claim strings rendered in catalog sites pass through `stored.inert_markdown` / DOMPurify.
