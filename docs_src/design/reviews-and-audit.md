# Design: reviews, verifiers, and Layer 1 audit

```{note}
A design document specifying append-only, hash-bound, free-form `[[review]]` logs generalized across
all ChartBook asset kinds, automated verifier hooks (`verified_by`), Layer 1 deterministic pedigree
auditing (`chartbook claims audit`), `[policy]` review rules, and the `chartbook.auditors` plugin
seam. Read {doc}`claims` and {doc}`index-schema` alongside this document. New to the project? Start
with {doc}`overview`.

Status: **decided 2026-12-07 for ChartBook 0.7.0 (Slice 4 of {doc}`plan-0.7.0`).**
```

## 1. The problem: sign-offs, refreshes, and the hash cycle

Publishing high-stakes research or public reports requires repeated, independent reviews across time
and roles—IV&V engineers, legal/licensing counsel, Section 508 accessibility reviewers, third-party
fact-checkers, coauthors, and AI review agents—often reviewing the **same asset multiple times** as
data refreshes or methodology evolves.

Earlier ad-hoc metadata fields on a manifest entry (such as `date_cleared_by_iv_and_v` or
`last_legal_clearance_date` inside `[charts.x]`) hit three structural limits:

1. **Hash cycle:** Storing a review inside the asset's own manifest block mutates the asset's bytes
   the moment someone signs off on it.
2. **Single-slot overwrite:** One scalar date field cannot record five different reviewers, repeated
   reviews over months, or a mix of human and AI-agent audits.
3. **Refresh churn:** Re-running a monthly FRED pull changes a chart's or claim's *values* even when
   the underlying *code and methodology* did not change—forcing reviewers to distinguish durable
   code/definition clearance from point-in-time value clearance.

---

## 2. Append-only, hash-bound, free-form `[[review]]` logs

*Decided 2026-12-07.*

### 2.1 Generalized across every asset kind, outside hashed bytes

Reviews live in separate, git-committed TOML files **outside** the hashed bytes of the assets they
review. They apply uniformly to **any** ChartBook asset (`claim/...`, `chart/...`, `dataframe/...`,
`model/...`, `notebook/...`, `note/...`, `file/...`):

```toml
# claims/reviews/credit_spreads.toml (recommended location; flexible and not enforced)

# 1. Human IV&V clears the methodology/definition (survives monthly FRED refreshes)
[[review]]
asset = "claim/credit_spreads"
target_hash = "sha256:9f3a…"
scope = "definition"
reviewed_at = 2026-10-12T14:20:00Z
reviewer = "alice@org.gov"
reviewer_type = "human"
role = "ivv"
verdict = "approved"
notes = "Verified OAS series alignment and recession shading."

# 2. AI fact-checker audits prose numbers after a monthly FRED refresh
[[review]]
asset = "claim/credit_spreads"
target_hash = "sha256:c41b…"
scope = "value"
reviewed_at = 2026-11-02T09:05:11Z
reviewer = "factcheck-agent"
reviewer_type = "ai"
verdict = "approved"
notes = "All 4 inline figures match FRED BAMLH0A0HYM2 within 0.01 pp."

# 3. Human legal/comms clears the same value hash
[[review]]
asset = "claim/credit_spreads"
target_hash = "sha256:c41b…"
scope = "value"
reviewed_at = 2026-11-03T16:40:00Z
reviewer = "bob@org.gov"
reviewer_type = "human"
role = "legal"
verdict = "approved"

# 4. Same human reviews again months later after a methodology edit produces a new hash
[[review]]
asset = "claim/credit_spreads"
target_hash = "sha256:e88d…"
scope = "definition"
reviewed_at = 2027-01-15T11:00:00Z
reviewer = "alice@org.gov"
reviewer_type = "human"
role = "ivv"
verdict = "approved"

# 5. Reviews target charts, dataframes, and models with the exact same syntax
[[review]]
asset = "chart/ig_hy_oas"
target_hash = "sha256:55aa…"
scope = "value"
reviewed_at = 2026-11-03T16:45:00Z
reviewer = "carol@org.gov"
role = "section_508"
verdict = "approved"
```

### 2.2 Minimal Core contract + completely free-form user/org fields

ChartBook Core validates **only three fields** on each `[[review]]` entry:

| Field | Required | Meaning |
|---|---|---|
| `asset` | yes | Valid ChartBook asset reference (local, e.g. `claim/credit_spreads`, `chart/ig_hy_oas`, `treasury_rates`, or pinned dependency ref) |
| `target_hash` | yes | Algorithm-prefixed hash (`"sha256:..."`) that this review attests to |
| `scope` | no | `"value"` (default) or `"definition"` |

**Every other key** (`reviewer`, `reviewer_type`, `role`, `verdict`, `reviewed_at`, `ticket`,
`agent_model`, `notes`, …) is **100% free-form TOML**:

- ChartBook Core never prescribes fixed enums for `role`, `verdict`, or `reviewer_type`.
- Every key is preserved verbatim in `index.json` (`Review` records) and displayed in the asset's
  review timeline on the site.
- Organizations and catalogs define their own review schema and clearance rules via `[policy]`
  (Section 5).

### 2.3 How `scope = "definition"` vs. `scope = "value"` checks freshness

For every `[[review]]`, Core compares `target_hash` against the asset's current hash:

- **`scope = "value"` (default):** matches iff `target_hash == asset.content_hash`. Any change to
  the asset's data bytes or definition marks this review as **superseded (historical)**, never
  deleted.
- **`scope = "definition"`:** matches iff `target_hash == asset.definition_hash`.
  - For a **Claim**, `definition_hash` covers `body` + `derived_from` + `key_col` + `units` +
    `bounds` + `verified_by` ({doc}`claims`, Section 7.1). Routine data refreshes that leave the
    prose valid do **not** invalidate a `definition` review!
  - For a **Dataframe, Chart, Model, Notebook, Note, or File**, `definition_hash` covers the
    manifest declaration (`inputs`, `docs`, declared metadata, and—if declared—its producing script
    / `code_path` bytes; *proposed* exact field list finalized in Slice 4).

A single asset may hold **arbitrarily many** `[[review]]` entries—both current (matching today's
hash) and historical (matching earlier hashes). Both remain visible in audit logs and on site pages
so reviewers can inspect the full audit trail over time.

### 2.4 Flexible file discovery (zero merge conflicts)

Recommended convention: `./claims/reviews/*.toml` (for example, split by team `ivv.toml`,
`legal.toml`, `ai_audits.toml`, or by release date `2026-11.toml` so concurrent reviewers never hit
git merge conflicts).

- Default discovery: if `[project] reviews` is omitted, ChartBook automatically discovers
  `./claims/reviews/*.toml` if that directory exists.
- Custom locations: `[project] reviews = ["./reviews/**/*.toml", "./audit/*.toml"]` overrides the
  globs cleanly (preferred convention, never enforced).

### 2.5 CLI helper (`chartbook review add`)

```console
$ chartbook review add claim/credit_spreads \
    --scope definition \
    --file ./claims/reviews/ivv.toml \
    --set reviewer=alice@org.gov \
    --set reviewer_type=human \
    --set role=ivv \
    --set verdict=approved \
    --set notes="Verified OAS alignment."
```

Computes the current `definition_hash` or `content_hash` automatically, fills `reviewed_at` (UTC
RFC 3339) unless supplied, and appends one `[[review]]` table via `tomlkit` without reformatting
existing entries or comments.

---

## 3. Automated verifiers (`verified_by`)

*Decided 2026-12-07.* Any claim may optionally attach one or more machine-checked tests or formal
proofs via `verified_by`:

```toml
[claims.credit_spreads]
body = "IG OAS widened [21.2 bps](#ig_chg) while HY OAS narrowed [7.9 bps](#hy_chg)."
data_path = "./claims/data/credit_spreads.toml"
verified_by = [
    { tool = "pytest", target = "tests/test_credit_spreads.py::test_spread_bounds" },
    { tool = "lean",   file = "proofs/SpreadBounds.lean", theorem = "oas_nonneg" },
]
```

Supported verifier shapes in `0.7.0`:
- `{ tool = "pytest", target = "<nodeid>" }` — runs `pytest -q <target>`
- `{ tool = "lean", file = "<path>", theorem = "<name>" }` — verifies `file` compiles cleanly with
  `lake env lean` (and confirms `<name>` exists with no `sorryAx` via `#print axioms`)
- `{ tool = "command", run = "<cmd>" }` — generic verifier for R (`testthat`), Stata, Julia, or
  custom assertion scripts (exit code `0` = pass)

**Security & trust invariant:** `chartbook check` validates that referenced files/targets exist on
disk without executing arbitrary code. Actually executing verifiers (`chartbook claims audit
--run-verifiers`) obeys ChartBook's existing trust gate ({doc}`trust`, `chartbook trust`): it never
executes commands in an untrusted repository, and never executes verifiers for remote `mode =
"claims"` dependencies.

---

## 4. Layer 1 deterministic pedigree audit (`chartbook claims audit`)

*Decided 2026-12-07.* Layer 1 requires **zero probabilities and zero subjective weights**—only
objective, verifiable facts over the asset & claim graph.

Running `chartbook claims audit [<ref>] [--json] [--check] [--run-verifiers]` inspects one claim's
transitive `derived_from` cone (or every claim in the pipeline/catalog when `<ref>` is omitted) and
reports six objective diagnostics:

1. **Inline & LaTeX value integrity:** every inline `[val](#key)` / `[val](cb:claim/x#key)` check,
   unit/bound validation, and configured `\cbcheck` pass/fail.
2. **Upstream hash & lockfile integrity:** whether every local and pinned dependency hash matches
   `chartbook.lock` / current committed files (including transitive upstream data hashes when
   `provenance_path` stamps are present).
3. **Review coverage & open holes:** for every claim (and asset) in the upstream cone:
   - current matching `definition` and `value` reviews;
   - superseded historical reviews (flagging *"value refreshed since last value review"*);
   - **unreviewed upstream claims ("open holes")** — analogous to Lean's `#print axioms` surfacing
     every `sorry` or external axiom a theorem rests on!
4. **Shared-source provenance detection:** detects when two or more sibling claims in the cone trace
   back to the **exact same upstream dataframe or external source** (e.g., both
   `yc_10y_2y_positive` and `yc_10y_3m_positive` read `fred:dgs10`), surfacing objective provenance
   overlap to humans and AI agents without inventing heuristic discount weights.
5. **Downstream blast-radius impact (`--impact <asset-ref>`):** given any dataframe, model, chart,
   or upstream claim, prints the exact transitive set of downstream claims and documents that depend
   on it (directly or via `cb:` links).
6. **Verifier & license checks:** exit status of `verified_by` checks (when `--run-verifiers` is
   passed) and any expired upstream data licenses (`license_expiration`).

Example terminal output:

```console
$ chartbook claims audit claim/no_recession_underway
claim/no_recession_underway  (def: 81ab…  val: 81ab…)
  Inline checks:  OK (0 numeric links)
  Reviews:        0 current (OPEN HOLE — unreviewed)
  Upstream cone:  3 claims, 1 dataframe, 1 chart
    ✓ claim/recession_spread_clear       val: OK  def-review: alice (ivv)  val-review: bob (legal)
    ✓ claim/recession_sahm_clear         val: OK  def-review: alice (ivv)  val-review: STALE (hash moved)
    ! claim/recession_signals_false_pos  val: OK  0 current reviews (OPEN HOLE)
  Shared sources: fred is shared by 3 upstream claims in this cone
  Licenses:       OK (0 expired)
```

With `--json`, the exact same structured audit report is emitted for CI gates, custom scripts, and
coding agents.

---

## 5. Declarative `[policy]` rules for claims and reviews

Following ChartBook's rule that **policy owns requiredness**, Core imposes no workflow mandates; a
pipeline or catalog opts into whatever rules fit its organization:

```toml
[policy]
mode = "error"   # or "warn"

[policy.required]
claims = ["name", "body", "derived_from"]

# Optional review gates evaluated against free-form [[review]] fields
[[policy.reviews]]
kinds = ["claim"]
scope = "definition"
min_count = 1
match = { reviewer_type = "human", role = "ivv", verdict = "approved" }
label = "Human IV&V definition sign-off"

[[policy.reviews]]
kinds = ["claim", "chart"]
scope = "value"
min_count = 1
match = { reviewer_type = "human", role = "legal", verdict = "approved" }
label = "Human legal clearance on current value"
```

- `match` checks exact key/value equality (or list membership, e.g., `role = ["ivv", "lead"]`) over
  the free-form fields of **current** (hash-matching) reviews.
- Because `reviewer_type = "human"` is just a policy filter, teams can encourage AI agents to log
  fast `reviewer_type = "ai"` preliminary audits while strictly preventing AI-only sign-off from
  satisfying publication clearance!
- `[policy.units]` can optionally set `require_units = true` on claims and/or dataframe series.

---

## 6. In `index.json`: `Review` record (`schemas/chartbook/v1/Review.json`)

```json
{
  "kind": "Review",
  "version": "chartbook/v1",
  "id": "ftsfr/midterm_report:review/sha256:0a91…",
  "pipeline": "ftsfr/midterm_report",
  "asset": "ftsfr/midterm_report:claim/credit_spreads",
  "target_hash": "sha256:c41b…",
  "scope": "value",
  "current": true,
  "source_path": "./claims/reviews/credit_spreads.toml",
  "fields": {
    "reviewed_at": "2026-11-03T16:40:00Z",
    "reviewer": "bob@org.gov",
    "reviewer_type": "human",
    "role": "legal",
    "verdict": "approved"
  }
}
```

`current` is computed at index-build time by comparing `target_hash` against the target asset's
`content_hash` (for `scope = "value"`) or `definition_hash` (for `scope = "definition"`).

---

## 7. Extension seam: `chartbook.auditors` plugin group

*Decided 2026-12-07.* Following the exact same entry-point pattern as `chartbook.stores` and
`chartbook.backends` ({doc}`stores-and-backends`), ChartBook exposes an optional auditor plugin
group:

```toml
# Third-party or experimental package pyproject.toml
[project.entry-points."chartbook.auditors"]
my_auditor = "my_pkg:MyClaimAuditor"
```

```python
class ClaimAuditor(Protocol):
    name: str
    description: str

    def audit(
        self,
        index: dict,
        project_root: Path,
        *,
        target: Optional[str] = None,
        options: dict[str, str] | None = None,
    ) -> AuditorResult: ...
```

- **Zero default-in opinionated scoring:** ChartBook `0.7.0` ships **no** built-in subjective
  probability engine; Layer 1 deterministic auditing is the default and only built-in auditor.
- **Opt-in execution:** Users invoke an installed plugin explicitly with `chartbook claims audit
  --auditor <name> [--auditor-opt key=val]` (or configure enabled auditors in `settings.toml`).
- **Read-only guarantee:** Auditors read `index.json` and project files; they never mutate
  manifests, claim data, lockfiles, or asset hashes.
- **Future pluggability:** Any future epistemic scoring plugin (such as the Factor Graph /
  Subjective Logic design archived on branch `design/epistemic-plugin`), Bayesian meta-analysis
  runner, or LLM argument-critique agent drops straight into this seam—and can be replaced or
  removed at any time without touching Core.

---

## 8. Not doing

- **No review server, approval buttons, or RBAC database.** Reviews are plain git-committed TOML
  files; pull requests and branch protections own who may commit a reviewer's sign-off.
- **No cryptographic GPG/Sigstore enforcement in Core** (teams that want signed commits already get
  git commit signing natively, and may add signature fields inside free-form `[[review]]` entries).
- **No default-in probabilistic/epistemic scoring in `0.7.0`.** Layer 1 stays 100% objective and
  deterministic.
