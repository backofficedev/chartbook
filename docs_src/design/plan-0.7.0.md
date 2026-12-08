# Design: the plan for 0.7.0

```{note}
Master release and phased-PR plan for **ChartBook 0.7.0**, settled with the maintainer through
2026-12-07 on branch `design/claims`. Everything since `0.6.0`—the React site default + Sphinx
extra, gradual dimensional units, universal `cb:` cross-linking, first-class `[claims.*]`,
`mode = "claims"` git dependencies, append-only free-form `[[review]]` logs, Layer 1 deterministic
pedigree auditing, and the `chartbook.auditors` plugin seam—ships together as **`0.7.0`**.

Status: **design settled & multi-agent reviewed 2026-12-07; ready for Slice 0–4 implementation.**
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
- **Keep `markdown-it-py`, `Jinja2`, and `pandas` in core `dependencies`:** When moving the Sphinx
  stack to `[sphinx]` in Slice 0, watch out that `Jinja2`, `markdown-it-py`, and `pandas` are
  currently interleaved inside the `# Sphinx ecosystem` block of `pyproject.toml:51-67` — all three
  **must** stay in core `dependencies` (`pandas` is used by `formats.py`/`plotting/`;
  `markdown-it-py` by `writers/stored.py` and `crosslinks.py`; `Jinja2` by `build_docs.py`). Also
  move `import yaml` inside `writers/sphinx.py:check_front_matter()` so `ReactWriter` never pulls
  undeclared `PyYAML`.
- **Zero-data-read catalogs (`0.5.0` invariant) & store `whole` invariant:** Claims store their
  canonical staged bundle (`_chartbook/claims/<name>/` with `definition.json` + optional payload +
  optional `provenance.toml`) so `content_hash == hashing.hash_directory(...)` satisfies `store.py`
  and `store gc` natively, while storing `body`/`values` inside snapshot `index.json` (and
  whitelisting `Claim` + `Review` in `hubs.py` and `snapshot.stored_assets`) so catalogs render
  claim pages and version diffs without touching external data files.
- **Zero collision with v1 `definition_hash`:** Existing table/query Dataframes use
  `definition_hash` across 9 build/site guards (`sitefiles.py`, `build_docs.py`, etc.). The new
  declaration hash across all 7 asset kinds is named **`spec_hash`** (`Review.scope = "definition"`
  checks `spec_hash`).
- **Untrusted-store & trust-gate safety:** Claim text from remote snapshots passes through
  `stored.inert_markdown(..., resolve_cb=...)` + DOMPurify. `gitcache.py` hardens all git commands
  against hooks/submodules/symlinks/filters, and `mode = "claims"` reads git blobs directly from
  the bare clone (`git ls-tree` + `git cat-file`) with zero worktree checkout. `--run-verifiers`
  requires `trust_of(project_dir) == "run"` ({doc}`trust`).
- **Command surface consistency (`0.6.0`):** `chartbook check` and `--skip-outputs` were removed in
  `0.6.0` (`cli.py:147`); all unit, cross-link, claim, and policy validations run via
  `chartbook run --check` (using `not_built` semantics) and post-build validation in `chartbook run`.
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
    Keep `markdown-it-py`, `Jinja2`, and `pandas` in core `dependencies`. Add `features = ["sphinx"]`
    to `[tool.hatch.envs.hatch-test]` and keep the Sphinx stack in `[dependency-groups] dev` so
    `uv run pytest` and `hatch test` stay green.
  - `src/chartbook/writers/sphinx.py`: move top-level `import yaml` into `check_front_matter()` so
    `ReactWriter` never touches `PyYAML`.
  - `src/chartbook/config.py`: change `DEFAULT_WRITER` from `"sphinx"` to `"react"`, and update the
    theme-without-writer error hint (`config.py:1357`) to recommend setting `writer = "sphinx"` and
    installing `chartbook[sphinx]`.
  - `src/chartbook/cli.py`, `src/chartbook/build_docs.py`: run `_check_sphinx_installed()` (checking
    full Sphinx extension imports) only when `writer == "sphinx"`, remove the unused Sphinx check
    from `chartbook publish` (`cli.py:1305`), and add `sphinx_writer.is_installed()` inside
    `build_docs.py` on the `writer == "sphinx"` path.
  - `hatch_build.py`, `src/chartbook/template/`, `examples/`, `tests/test_packaging.py`,
    `tests/test_site_look.py`, `tests/test_site_themes.py`, `tests/test_writer_mkdocs.py`: update
    stale default-writer assertions and verify `chartbook init` template + examples build cleanly
    with React and no Sphinx installed.
- **Acceptance tests:**
  - Test building a React pipeline and catalog site with `sphinx` blocked from import (`sys.modules`
    guard).
  - Test error messages when `writer = "sphinx"` is requested without the extra installed.

---

### Slice 1 — Dimensional units & universal `cb:` cross-linking

Implements {doc}`units-and-types` and the asset-level core of {doc}`cross-links`:

- **New modules:**
  - `src/chartbook/units.py` — `UnitSpec`, `parse_unit()`, `convert()`, `check_bounds()`,
    `parse_prose_value()`, `check_prose_match()`, `UnitError`. Exact `Fraction` + `Decimal(str(x))`
    arithmetic; split `duration` vs `duration_calendar`; refuses `Mbbl`, `($1.2B)`, `¥`; inline
    `range = { min, max }`.
  - `src/chartbook/crosslinks.py` — MyST-aware `markdown-it-py` link extractor (pre-masking math,
    recursing into non-code directive fences, span-level rewriting for inline/reference/autolinks),
    `cb:<ref>[?<query>]` parser, target resolver, backlink inverter, writer route/URL rewriter.
- **Touched modules & schemas:**
  - `src/chartbook/manifest.py`: accept `unit` (canonical) and `units` (legacy alias, mutually
    exclusive with `unit`), `bounds`, and `range = { min, max }` on `[dataframes.x.series.*]`
    (validating bound–unit compatibility at load time; leaving `[charts.*] units` free-text).
  - `src/chartbook/index.py`, `src/chartbook/hubs.py`, `src/chartbook/schemas/chartbook/v1/Series.json`:
    emit normalized `unit`, `unit_spec`, `bounds`, `range` on `Series`; emit `links_out` and
    `cited_by` on asset/pipeline records; propagate `links_out`/`cited_by` in `hubs.py`.
  - `src/chartbook/check.py`, `src/chartbook/run.py`: validate series units/bounds (skipping Polars
    `null`s, failing on `NaN`/`±Inf`, respecting `not_built` and `size_threshold`) and add
    `check_crosslinks()` (distinct from `check_links()` for `chartbook.links.toml`) across
    `[notes]`, `docs_src/site/*.md`, asset `docs`/`docs_path`, and notebook Markdown cells; wire
    into `chartbook run --check` and post-build validation in `chartbook run`.
  - `src/chartbook/writers/react.py`, `src/chartbook/writers/sphinx.py`,
    `src/chartbook/writers/stored.py`, `src/chartbook/sitefiles.py`, `src/chartbook/incremental.py`,
    `web/src/`:
    - React: emit resolved `cb_links` map in `site.js`, handle `cb:` links natively via TanStack
      `<Link>` in `Myst.tsx` (never raw `#/p/...`), add first-class `Note` pages (`/p/$pipe/note/$name`),
      expose series `unit`/`bounds`/`range` on Dataframe Columns tab, and render **"Cited by"**
      backlinks.
    - Sphinx: rewrite `cb:` links across all 5 prose paths (`sitefiles.py` + `index_toc.md`) to
      relative `.md`/`.ipynb` source paths (or `<a href="...html#part">` for HTML anchors), extend
      `SphinxWriter.page_path()` to cover `Note`/`Notebook`/`Series`, and include `cited_by` in
      incremental build salts.
    - Untrusted stores: pass trusted `resolve_cb` callback to `stored.inert_markdown()`.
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
  - `src/chartbook/manifest.py`, `src/chartbook/incremental.py`, `src/chartbook/built.py`,
    `src/chartbook/run.py`: parse `[claims.*]` + multi-file `[project] claims` globs via one
    singular `manifest.merged_claims_raw()` helper (validating paths in `_named_paths()`, rejecting
    duplicates/cycles/undeclared cross-pipeline deps); include matched claim files in
    `incremental.py` and `SOURCE_PATHS`; classify `data_path`/`table_path`/`provenance_path` as
    build-writable in `run.what_a_build_writes()` so `claims.write()` during `chartbook run` does
    not trigger false `built.py` source-change failures.
  - `src/chartbook/resolve.py`, `src/chartbook/assets.py`: add `"claim"` to `RESOLVABLE_KINDS` and
    `_EXAMPLE_PATHS`; add `ClaimLocation`; invalidate `_raw_manifest_cache` on claim file edits;
    enforce `#part` data-only addressing on claims (`assets.path("claim/x#part")` keeps raising
    `UnsupportedReferenceError` directing to `claims.get()`).
  - `src/chartbook/hashing.py`: build canonical staged claim bundle (`definition.json` $\to$
    `spec_hash`, `hashing.hash_directory(bundle)` $\to$ `content_hash`).
  - `src/chartbook/check.py`: enforce git-tracked invariant for claim files (with
    `--allow-untracked` for local drafting); validate TOML/CSV payloads, bounds, inline `#key` and
    `cb:claim/...#key` value/unit/rounding checks (including mixed-digits+words loud errors), and
    configured `tex_files` balanced-brace `\cbcheck` macros (defaulting `kind="claim"`).
  - `src/chartbook/index.py`, `src/chartbook/hubs.py`: emit `Claim` records (whitelisted in
    `RECORDED_FACTS` and `hubs.py` for zero-data-read catalogs).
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
  - `src/chartbook/manifest.py`, `src/chartbook/run.py`: add `"mode"` to `DEPENDENCY_KEYS`
    (accepting `mode = "claims"` on `git` and `path` deps); skip `mode == "claims"` in `run.plan()`.
  - `src/chartbook/gitcache.py`, `src/chartbook/lock.py`, `src/chartbook/snapshot.py`,
    `src/chartbook/schemas/chartbook/lock/v2.json`, `src/chartbook/schemas/chartbook/snapshot/v2.json`:
    - Harden `gitcache.py` globally against hooks/submodules/symlinks/filters, and read git
      `mode = "claims"` blobs directly from the bare clone via `git ls-tree -r` + `git cat-file
      --batch` (zero worktree checkout; reject `120000` symlinks and `160000` submodules).
    - Pin `Claim` records by default (`LOCKED_KINDS`) via their canonical staged bundle
      (`_chartbook/claims/<name>/`, `single=False`) so `store.py`, `lineage.py`, `standins.py`, and
      `store gc` verify `_makes(...) == content_hash` natively.
    - Compare `(mode, location)` in `lock._declared_elsewhere()` so toggling `mode = "claims"`
      triggers re-pinning cleanly.
    - Update `snapshot._make()` (allow claims-only snapshots), `snapshot.document_paths()` (expand
      `[project] claims` globs safely to concrete paths), `snapshot.materialize()`, and
      `snapshot.stored_assets()` (add `"Claim"`).
  - `src/chartbook/resolve.py`: resolve cross-pipeline `claim/...` references through
    `chartbook.lock` + canonical store bundle (`ClaimLocation`); fail early with an actionable
    message if a caller requests any non-claim asset from a `mode = "claims"` dependency.
  - `src/chartbook/indexdiff.py`, `src/chartbook/versions.py`, `web/src/`: distinguish `spec_hash`
    ("claim definition changed") vs. `content_hash` ("claim values changed") and emit key-by-key
    numeric/cell deltas in `format_diff()` with zero data-store reads.
  - `src/chartbook/lineage.py`: treat `mode = "claims"` deps as commit-pinned leaves, filter
    `_pinned_hash()` to `Claim` records when `mode == "claims"`, and surface optional
    `provenance_path` (`chartbook/provenance/v1`) stamps.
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
  - `src/chartbook/hashing.py`: compute canonical `spec_hash` across all 7 asset kinds (zero
    collision with v1's table/query `definition_hash`).
  - `src/chartbook/manifest.py`, `src/chartbook/conf_validation.py`, `src/chartbook/diagnostics.py`,
    `src/chartbook/schemas/chartbook/v1/Catalog.json`: parse `[project] reviews`, `verified_by` on
    claims, `[policy.required] claims`, `[[policy.reviews]]`, and `[policy.units]` in
    `_resolve_policy()` (keeping `[policy] mode` as `"warn" | "strict"`).
  - `src/chartbook/snapshot.py`, `src/chartbook/hubs.py`, `src/chartbook/index.py`: expand
    `[project] reviews` globs into `snapshot.documents` (check `documents["content_hash"]` in
    `says_as_much()`), emit single-colon deterministic `Review` records (`<pipeline>:review/<16-hex>`),
    and propagate `Review` records in `hubs.py` with `kept_for_a_page()` sanitization.
  - `src/chartbook/config.py`, `src/chartbook/cli.py`: validate `[auditors]` in `settings.toml`
    (forbidding it in `chartbook.toml`), share policy-precedence helper between `run --check` and
    `claims audit --check`, add `chartbook review add` and `chartbook claims audit`.
  - `src/chartbook/writers/react.py`, `src/chartbook/writers/sphinx.py`, `web/src/`: exclude
    `spec_hash` from all four Sphinx manifest-table skip sets; sanitize all free-form
    `Review.fields`; render append-only review timeline and verifier status on every asset page.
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

## 5. Multi-agent review checklist (completed 2026-12-07)

A 3-way parallel review against the real codebase (`Units & Writers`, `Claims & Lockfile`, and
`Reviews & Security`) resolved all five checklist items and caught additional architectural
invariants now folded directly into Slices 0–4 above:

1. **Unit edge cases ({doc}`units-and-types`) — resolved:** exact `Fraction` scaling + split
   `duration`/`duration_calendar`; `range = { min, max }` (valid TOML 1.0 & strict JSON); bare
   `Mbbl` and accounting parentheses `($1.2B)` and ambiguous `¥` refused loudly; explicit period
   required on `?as=bps/mo`; Polars `null`s skipped in dataframe bounds.
2. **Link, writer & `#part` edge cases ({doc}`cross-links`, {doc}`claims`) — resolved:** React uses
   a build-time `cb_links` lookup map + `Myst.tsx` `<Link>` (never raw `#/p/...`), adds first-class
   `Note` pages; Sphinx rewrites to relative `.md`/`.ipynb` source paths (zero `myst.xref_missing`
   warnings); `crosslinks.py` pre-masks math and scans non-code MyST directive fences; `\cbcheck`
   defaults `kind="claim"` with a balanced-brace scanner + LaTeX normalization.
3. **Lockfile, store & `built.py` invariants ({doc}`claims`) — resolved:** claims stored as
   canonical `_chartbook/claims/<name>/` directories so `_makes(...) == content_hash` passes
   `store.py` & `store gc` natively; `data_path`/`table_path`/`provenance_path` marked
   build-writable in `run.what_a_build_writes()`; `lock._declared_elsewhere()` compares `mode`;
   `run.plan()` skips `mode = "claims"`.
4. **Declaration hash & review ID stability ({doc}`reviews-and-audit`) — resolved:** renamed to
   `spec_hash` (zero collision with v1's table/query `definition_hash` across 9 code sites);
   single-colon deterministic `Review.id` (`<pipeline>:review/<16-hex>`); `[policy] mode = "strict"`;
   `Review` + `Claim` whitelisted in `hubs.py` & `snapshot.documents`.
5. **Security & trust-gate audit — resolved:** `gitcache.py` hardened globally + zero-worktree
   `git ls-tree`/`git cat-file` blob reads for `mode = "claims"`; `--run-verifiers` requires
   `trust_of(project_dir) == "run"` + `--stdin` Lean `#print axioms`; `chartbook.auditors` forbidden
   in `chartbook.toml` with explicit `AuditorFinding` / `AuditorResult` contracts.
