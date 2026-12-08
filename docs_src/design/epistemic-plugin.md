# Design: optional epistemic & uncertainty plugin (post-0.7.0)

```{note}
An exploratory design document preserved on branch `design/epistemic-plugin` so none of the
epistemic-graph thinking from the `0.7.0` Claims brainstorm is lost.

Status: **deliberately deferred out of ChartBook 0.7.0 (decided 2026-12-07).** ChartBook `0.7.0`
ships the strictly deterministic core—`[claims.*]`, dimensional units, `cb:` cross-links,
`mode = "claims"` lockfiles, append-only `[[review]]` logs, Layer 1 pedigree auditing, and the
`chartbook.auditors` extension seam—without forcing any subjective probability model onto users.
This document specifies how an **opt-in external or experimental plugin** (e.g.,
`chartbook-epistemics`, or a future LLM-assisted argument auditor) builds on that seam without
touching ChartBook Core or mutating any claim hash.
```

## 1. Why this lives in a plugin, not in Core

Real empirical inference—econometrics, structural identification, Bayesian hierarchical models,
bootstrap/MCMC uncertainty—belongs in the researcher's own Python, R, Stan, PyMC, or Stata scripts.
ChartBook Core never pretends to replace statistical modeling; it guarantees **deterministic
integrity**: exact values, dimensional units, git hashes, `derived_from` provenance, test/proof
exit codes, and hash-bound review logs.

Yet on large multi-repo reports (70+ exhibits, hundreds of claims) and in **LLM-assisted review
workflows**, a lightweight qualitative/epistemic layer over the claim graph can still be useful for
four specific jobs:

1. **Distinguishing ignorance from conflict:** separating *"nobody has checked this claim yet"* from
   *"two solid studies genuinely disagree."*
2. **Argument sensitivity ("whose priors?"):** letting a skeptical referee or reader perturb one
   identifying assumption or link weight and see which downstream conclusions shift—without touching
   the repo or mutating a single claim hash.
3. **Shared-data correlation detection:** preventing naive double-counting when two seemingly
   independent supporting claims trace back in `index.json` to the same upstream FRED/CRSP dataset.
4. **Value-of-Information (VoI) review triage:** telling a human IV&V team or an AI review agent
   which 3 unreviewed upstream claims would reduce uncertainty on the executive summary the most.

Keeping all of this inside a pluggable extension behind `chartbook.auditors` honors two rules:

- **Zero fake precision on default sites:** users never see heuristic belief scores unless they
  explicitly opt in.
- **Swappable models:** Subjective Logic, Factor Graphs, Bayesian meta-analysis, or LLM argument
  critique can compete or replace each other over time while `[claims.*]` and `chartbook.lock` stay
  completely untouched.

---

## 2. Clean Separation from Core: Objective `derived_from` vs. Revisable `[[link]]`

The single most important boundary—already preserved by Core `0.7.0`—is that **`[claims.*]` carries
zero subjective relationship keywords**:

- **In Core (`[claims.*]`):** only objective construction lineage `derived_from = [...]` (assets
  and upstream claims). Construction lineage is a historical fact about how a claim was produced; it
  is strictly acyclic (a Merkle DAG) and content-hashed.
- **In the Epistemic Plugin (separate file, e.g., `./claims/epistemics.toml`):** signed, weighted
  evidential assessments (`[[link]]`) and optional personal lenses (`beliefs.toml`). Whether
  Claim A supports or weakens Claim B—and by how much—is a revisable judgment, never baked into a
  claim's bytes or `chartbook.lock`.

```toml
# claims/epistemics.toml — author's optional default argument weights (freely revisable)

[[link]]
from = "claim/yc_10y_2y_positive"
to = "claim/recession_risk_low"
weight = 0.55
note = "Uninverted curve historically reduces 12m recession odds, though disinversion can precede downturns."

[[link]]
from = "claim/yc_10y_3m_positive"
to = "claim/recession_risk_low"
weight = 0.55

[[link]]
from = "claim/hy_spreads_tight"
to = "claim/recession_risk_low"
weight = 0.70
note = "Tight credit spreads indicate low market-implied near-term default stress."

[[link]]
from = "claim/recession_signals_false_positives"
to = "claim/recession_risk_low"
weight = -0.35
note = "Both indicators gave false alarms during the current cycle."
```

### Unified signed weight $w \in [-1, +1]$

Rather than multiplying binary edge keywords (`supports`, `contradicts`, `equivalent`, `proves`),
all evidential links use a single bounded signed weight $w \in [-1, +1]$ (mapped monotonically to
Weight of Evidence / Factor Graph potentials):

| `weight` | Direction | Meaning |
|---|---|---|
| `+1.0` | `from` $\to$ `to` | Deductive entailment / proof (zero epistemic leakage when premise holds) |
| `(0, +1)` | `from` $\to$ `to` | Supporting empirical evidence (`+0.2` mild, `+0.7` strong) |
| `0.0` | — | Irrelevant / disconnected |
| `(-1, 0)` | `from` $\to$ `to` | Weakening / contradicting evidence (`-0.3` tension, `-0.8` strong counter-evidence) |
| `-1.0` | `from` $\to$ `to` | Logical refutation / contradiction |
| `+1.0` with `symmetric = true` | `from` $\leftrightarrow$ `to` | Logical equivalence (`iff`) or two-way economic equilibrium constraint |
| `-1.0` with `symmetric = true` | `from` $\perp$ `to` | Mutual exclusion (at most one can hold) |

Deductive mathematics embeds injectively into the model ($\text{Deductive math} \hookrightarrow
\text{Epistemic graph}$) as the zero-uncertainty boundary case ($u = 0$, $w \in \{-1, +1\}$).

---

## 3. Why Three Graphs Stay Separate (DAG vs. Factor Graph vs. Causality)

Empirical research involves three distinct graph structures that must never be conflated:

1. **Data & Build Provenance (`derived_from` in Core) — Strictly a DAG.**
   Files, scripts, and committed claim payloads are produced forward in time and content-hashed.
   Core enforces acyclicity.
2. **Logical & Epistemic Claim Relationships (`[[link]]` in Plugin) — A General Factor Graph
   (Cycles Allowed).**
   Equivalences (`walras_law` $\iff$ `market_clearing`), mutual exclusion (`fed_hikes_dec` $\perp$
   `fed_cuts_dec`), accounting identities, and mutual theory–evidence reinforcement are inherently
   symmetric or cyclic. A **Factor Graph** treats each claim as a variable node and each relation
   (premise conjunction from `derived_from`, signed `[[link]]` potential, or multi-claim constraint)
   as a factor. Every Bayesian DAG is a special case.
3. **Real-World Causality (Pearl vs. Rubin vs. Economic Equilibrium) — Paradigm-Neutral.**
   The plugin never forces economic phenomena into a Judea Pearl causal DAG. Applied econometricians
   using Donald Rubin's potential outcomes express identifying assumptions (`claim/parallel_trends`,
   `claim/no_spillovers_sutva`) as upstream claims in `derived_from`; structural/equilibrium
   economists express simultaneous market-clearing or intermediary-capital relations
   ($\eta_t \iff \text{risk premia}$) with `symmetric = true` factors; Pearl users declare DAG
   exclusion restrictions as upstream claims.

---

## 4. Belief Representation: Subjective Logic `(b, d, u)`

A single scalar probability hides the difference between **ignorance** and **conflict**:

- `(b = 0.00, d = 0.00, u = 1.00)` $\implies$ projected $p = 0.50$: *"Nobody has examined this yet."*
- `(b = 0.45, d = 0.45, u = 0.10)` $\implies$ projected $p = 0.50$: *"Well-studied, with strong
  conflicting evidence."*

Each claim carries a Subjective Logic opinion triple $(b, d, u)$ satisfying:

$$b + d + u = 1, \qquad b, d, u \in [0, 1]$$

- $b$: **belief** (weight of supporting evidence)
- $d$: **disbelief** (weight of contradicting evidence)
- $u$: **epistemic uncertainty** (absence of evidence; unreviewed claims start at $(0, 0, 1)$)
- **Projected probability** (when a scalar ranking or policy threshold is desired):
  $$p = b + a \cdot u$$
  where $a \in [0, 1]$ is the base rate (default `0.5`).

Equivalently, $(b, d, u)$ corresponds to a Beta distribution $\text{Beta}(\alpha, \beta)$ with
prior weight $W$ (commonly $W = 2$): $b = r/(r+s+W)$, $d = s/(r+s+W)$, $u = W/(r+s+W)$.

### Worked examples

1. **Shared-data correlation discounting (Macro recession signals):**
   Suppose `claim/yc_10y_2y_positive` (`derived_from = ["fred:dgs10", "fred:dgs2"]`) and
   `claim/yc_10y_3m_positive` (`derived_from = ["fred:dgs10", "fred:dgs3mo"]`) both link to
   `claim/recession_risk_low` with `weight = +0.55`. Reading `index.json`, the plugin detects their
   overlapping upstream asset (`fred:dgs10`) and discounts their combined evidence weight instead of
   double-counting two independent votes.
2. **Competing evidence (Fama–French value premium):**
   - `claim/ff93_table6_replicated` (1963–1991, tightly verified) $\to$ `claim/value_premium_structural`
     (`weight = +0.75`)
   - `claim/ff93_table6_post2000` (2000–2025, HML weakens) $\to$ `claim/value_premium_structural`
     (`weight = -0.65`)
   - Resulting opinion on `value_premium_structural`: roughly $(b = 0.44, d = 0.39, u = 0.17)$ —
     immediately showing low uncertainty (lots of evidence) paired with genuine empirical conflict.
3. **Deductive special case (TIPS breakeven identity / Lean theorem):**
   - `claim/tips_and_nominal_10y` $\leftrightarrow$ `claim/breakeven_10y_identity`
     (`weight = +1.0, symmetric = true`).
   - Verified premise $(1, 0, 0)$ propagates exact $(1, 0, 0)$ with zero uncertainty leakage.
4. **Skeptical referee lens (`beliefs.toml`, never modifying the repo):**
   ```toml
   # local referee_beliefs.toml
   [priors]
   "claim/ncc_holds_nov2026" = { b = 0.30, d = 0.30, u = 0.40 }

   [[override]]
   from = "claim/yc_10y_2y_positive"
   to = "claim/recession_risk_low"
   weight = -0.35
   note = "Historically, recessions begin after disinversion, not during inversion."
   ```
   Running `chartbook claims audit --auditor epistemics --lens referee_beliefs.toml` recomputes
   downstream opinions and attributes the exact delta per edge/prior.

---

## 5. Additional Plugin Capabilities

### 5.1 Quantitative uncertainty propagation (Layer 2)
When upstream claims carry structured statistical estimate metadata (`{ value, unit, se, ci, n }`)
and a downstream claim declares a numeric composition or Monte Carlo / delta-method expression, the
plugin can optionally propagate standard errors across claims (catching silent error-bar drift when
point estimates are combined across exhibits).

### 5.2 Opt-in `[[review]]` $\to$ uncertainty mapping
By default, Core `[[review]]` records remain strictly Layer 1 objective audit facts. Inside a belief
lens, a team may opt in to mapping review events to uncertainty reduction—for example:

```toml
# Optional section inside a team's belief lens
[review_weights]
"ivv:approved"   = { reduce_u = 0.60 }
"legal:approved" = { reduce_u = 0.40 }
"ai:approved"    = { reduce_u = 0.15 }   # AI triage shrinks u slightly, never replaces human sign-off
```

### 5.3 Value-of-Information (VoI) review triage & belief-revision blame
- **VoI triage:** rank unreviewed upstream claims by $\partial u_{\text{target}} / \partial u_i$
  (or expected entropy reduction on designated executive-summary claims) so human IV&V reviewers and
  coding agents audit the highest-leverage bottlenecks first.
- **Belief-revision blame:** when an upstream claim's status or prior drops, list every downstream
  claim across the catalog whose belief $b$ or projected $p$ crosses a configured alert threshold.

---

## 6. Integration Contract (`chartbook.auditors` Entry Point)

A future epistemic plugin installs cleanly alongside ChartBook without touching Core:

```toml
# In external package chartbook-epistemics's pyproject.toml
[project.entry-points."chartbook.auditors"]
epistemics = "chartbook_epistemics:EpistemicAuditor"
```

- **Reads:** `index.json` (all `Claim`, `Dataframe`, `Model`, `Review` records and resolved
  `derived_from` edges) + optional repo `claims/epistemics.toml` + optional `--lens beliefs.toml`.
- **Writes:** structured `AuditFinding` / `ClaimAnnotation` objects returned to `chartbook claims
  audit` (plain text or `--json` for coding agents and LLMs), and optional opt-in badge panels on
  the React/Sphinx claim pages when the plugin is explicitly enabled in settings.
- **Never mutates:** `chartbook.toml`, claim data files, `chartbook.lock`, or any asset content hash.
