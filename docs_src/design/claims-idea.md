# Idea: Claims as First-Class Assets

> **Status:** Early brainstorm / working draft (revised 2026-12-06, branch `design/claims`).  
> Captures the motivation, worked economics examples, core architecture, progressive typing "tracks," graph/causality analysis, universal `cb:` cross-linking, and the bundled epistemic plugin model. Parts of Sections 1–2 are written with an eye toward reuse in the README and website documentation.  
> **Companion document:** See [`claims-open-questions.md`](claims-open-questions.md) for the agent handoff brief, summary of provisional decisions, and the full list of unresolved design questions to work through next.

---

## 1. Motivation & Vision: Package Management for Empirical Research

**Lean is for deductive mathematics; ChartBook is package management for empirical research.**

In mathematics, truth is binary and deductive: a proof either compiles in Lean or it does not, and `#print axioms` tells you every premise a theorem rests on. In empirical research—economics, finance, policy analysis, and data science—nothing is 100% certain. Every headline number, statistical estimate, and policy takeaway is a **claim**, backed by some combination of raw data, code, statistical assumptions, formal logic, and human review.

### Where this idea comes from

ChartBook's intellectual predecessor was built inside an enterprise organization publishing high-stakes public reports. Getting a single report cleared for publication required repeated, expensive review loops:

- **Independent Verification & Validation (IV&V):** independently verifying calculations and charts.
- **Graphic design & accessibility:** enforcing house style guides (chart sizes, fonts, line weights, tick placement) and Section 508 accessibility standards.
- **Legal & licensing review:** confirming redistribution rights, data licenses, and proper attribution.
- **Editorial & copy-editing:** repeated analyst proofreading and revisions.
- **Third-party fact-checking:** enumerating *every* factual statement and number in the prose, checking each one independently against source data, and maintaining citations.
- **Data refreshes:** because review cycles take months, the underlying data regularly goes stale mid-review—threatening to invalidate prior sign-offs.

Code-driven pipelines and ChartBook already solved much of the **data and chart** layer:

- Charts refresh automatically and meet style and accessibility rules by construction.
- Shifting IV&V and legal sign-off from *individual rendered charts* to *the code and data metadata* (`date_cleared_by_iv_and_v`, `last_legal_clearance_date`, `last_cleared_by`, `license`, `pre_approved`) allows sign-offs to hold across future refreshes and reuse.
- Content-addressed snapshots and `chartbook.lock` make cross-pipeline data lineage verifiable.

**What remains unsolved is the prose and claim layer.** Today, the pipeline ends at binary Parquet tables, HTML charts, and trained models. The moment an analyst—or an AI coding agent—extracts a number or takeaway and writes it into a note, memo, or LaTeX paper, it detaches from the graph. Binary Parquet snapshots are unreadable in `git diff`, and fact-checkers still have to rediscover and re-verify every sentence by hand.

**The central shift:** make **`claim`** a first-class asset in ChartBook. Close the last mile from raw data and code all the way to the sentences in a published document—and turn a catalog of pipelines into a **verifiable, composable knowledge graph**.

### Why one word: `claim` (not `fact`)

One word should cover everything, and **`claim`** is the right level of generality for empirical science:

- "Fact" is a strong epistemic commitment that feels awkward the moment a statement is a statistical estimate, a working hypothesis, an unreviewed draft, or something with a 75% posterior confidence.
- With **`claim`** as the universal primitive, **"fact" becomes a policy or threshold chosen by the user**—for instance, a catalog `[policy]` that treats a claim as cleared for publication once IV&V + legal have signed off, or an analyst who treats claims above posterior confidence `0.99` as established facts.
- It also stays cleanly distinct from ChartBook's vocabulary doc, where `index.json` records build-time metadata.

---

## 2. Three Layers of "How Much Should I Trust This Claim?" (Worked Examples)

Different projects need different levels of rigor. The claim system is designed as three progressive layers—each useful on its own, and each building cleanly on the one below.

### Layer 1: Deterministic Pedigree (the Lean `#print axioms` model)

No probabilities required—just strict provenance, hashing, and verification accounting across a claim's upstream tree.

In Lean, if Theorem C depends on 20 lemmas, `#print axioms C` walks the entire dependency tree and reveals if *any* upstream lemma quietly relied on an unproven assumption (or a `sorry`).

In ChartBook, suppose a report makes Claim **C**: *"High-yield bond spreads widened 45 bps after the announcement."* Walking its upstream lineage automatically produces a pedigree report:

- **Claim A** *(spread calculation)*: deterministically computed from pinned FRED and TRACE data; code IV&V-cleared; content hash matches.
- **Claim B** *(attribution regression)*: statistically estimated; reviewed by Alice and an independent reviewer agent against the current hash.
- **Claim D** *(qualitative premise: "TRACE reporting rules did not change in Q3")*: **unreviewed**.

You immediately get a **weakest-link view** of Claim C: *0 broken hashes, 0 expired data licenses, 1 unreviewed qualitative assumption*. If FRED later revises historical rows and Claim A's hash changes, Claim C is automatically flagged as needing re-check. Zero arbitrary numbers—immediately useful to analysts, IV&V, legal, and fact-checkers on day one.

### Layer 2: Quantitative Uncertainty Propagation (Error bars flowing through the graph)

Many empirical claims are not yes/no statements—they are **numeric estimates with statistical noise** (standard errors, confidence intervals, bootstrap draws):

- **Claim A** estimates bond duration elasticity: `-7.2 ± 0.4`.
- **Claim B** forecasts a policy rate move: `+0.50% ± 0.15%`.
- **Claim C** combines them to project a price change (`A × B`).

In ordinary workflows, authors multiply the point estimates (`-3.6%`) and quietly lose track of the combined error bar—or copy-paste stale standard errors across drafts. When claims optionally carry structured uncertainty alongside their values, downstream claims can propagate uncertainty automatically, answering *"how noisy is this number?"*

### Layer 3: Epistemic & Bayesian Reasoning ("How probable is this claim?")

For higher-level synthesis, policy memos, and multi-paper research programs, you often want to ask: *"Given all of my evidence, reviews, and upstream premises, how confident should I be that this conclusion actually holds?"*

In Bayesian reasoning, instead of binary `True` / `False`, a claim carries a **credence** (degree of belief):
- A **prior** is your confidence before seeing new evidence.
- When new evidence arrives (a replication, an IV&V check, a second dataset, a bug discovery), Bayes' rule updates the prior into a **posterior** proportionally to the strength of the evidence:
  $$\text{Posterior odds} = \text{Prior odds} \times \text{Strength of the new evidence}$$

When claims are linked in a graph, different relationship types behave differently:

- **Premise / `requires` links (chains weaken):** Suppose Claim **C** (*"Our model beats the consensus forecast"*) requires three premises to all hold:
  - **A:** *"No look-ahead bias in the training data"* (90% confident)
  - **B:** *"No bugs in the evaluation script"* (95% confident)
  - **D:** *"The historical macro regime still holds"* (60% confident)

  Even when every piece sounds "pretty likely," chaining uncertain premises multiplies risk: if all three must hold independently, $0.90 \times 0.95 \times 0.60 \approx 51\%$.
  - If IV&V formally verifies **B** (`95% → 99.9%`), **C** moves up automatically.
  - If someone discovers look-ahead bias in **A** (`90% → 10%`), **C** collapses automatically—*across every downstream repo and report that depended on A*.

- **Corroborating / `supports` links (independent evidence strengthens):** Suppose Claim **C** is supported by *two independent lines of evidence*: a US empirical study AND a European replication (plus perhaps a formal Lean proof of a theoretical mechanism). Agreeing independent lines of evidence push **C**'s posterior *higher* than any single study alone—and if one study is later retracted, **C** weakens rather than collapsing to zero.

#### Three superpowers this unlocks

1. **"`git blame` for conclusions" (Belief revision across repos):** A paper from last year is corrected, or a shared upstream assumption fails. Lowering that one claim's confidence immediately surfaces every downstream claim across your entire catalog whose credibility dropped below your threshold.
2. **Smart review triage (Value of Information):** A flagship report contains 200 claims, and your team only has IV&V / fact-checker budget to deeply audit 10 of them. Sensitivity analysis identifies *which 10 unverified upstream claims would move your headline conclusions' confidence the most*—directing human and agent review to the load-bearing bottlenecks.
3. **Explicit disagreement ("Whose priors?"):** Because personal priors/belief profiles live *outside* the shared claim definitions (as a lens over the graph), two researchers can share the exact same data, code, and Claim Graph, plug in their own priors on two contested assumptions, and see *precisely* why they disagree on the headline conclusion—and what single piece of new evidence would settle it.

#### Making it practical (avoiding the two classic Bayesian traps)

1. **Typed edges + Subjective Logic instead of hand-authored probability tables:**
   - Rather than forcing users to write full conditional probability tables (`P(C | A=true, B=false) = 0.37`), users declare intuitive relationship types (`requires`, `supports`, `contradicts`, `equivalent`, `proves`).
   - Instead of a single probability—where `0.50` confuses *"I know this is a fair coin"* with *"nobody has checked this yet"*—**Subjective Logic** represents belief as a triple `(belief, disbelief, uncertainty)` summing to 1 (equivalent to a Beta distribution). A brand-new unreviewed claim starts at `(0, 0, 1.0)` = 100% *uncertainty*, not "50% false." As reviews, replications, or proofs arrive, uncertainty shrinks into belief or disbelief.
2. **ChartBook's unfair advantage against false independence:**
   - Naive Bayesian graphs get overconfident when two "independent" supporting claims secretly depend on the same dataset or script.
   - Because ChartBook *already* tracks the true data and pipeline lineage in `chartbook.lock` and `index.json`, the epistemic layer can **detect shared upstream datasets and pipelines automatically** and avoid double-counting correlated evidence.

---

## 3. Core Architecture (What Lives in ChartBook Core)

ChartBook Core stays minimal, deterministic, and language-agnostic—honoring its rules (*scale to zero*, *manifest is the contract*, *plain files stay plain*, *no features for machines alone*).

### 3.1 Minimal Claim Shape & Self-Referencing Body

A claim does **not** have to contain numbers, error bars, or probabilities. The minimal valid claim is pure prose: just an ID and a `body` (`name` defaults from the key; `description` is optional).

```toml
# Minimal qualitative claim in chartbook.toml
[claims.trace_reporting_stable]
body = "TRACE corporate bond reporting lags did not materially change in 2023 Q3."
```

When a claim *does* carry structured numbers or objects, `chartbook.toml` remains human-authored while full-precision computed values live in a **separate plain-text TOML file committed to git** (just as `[models.*]` separates hand-authored metadata from `metrics_path`).

**One prose format everywhere:** A claim's `body` uses the **exact same Markdown + `$...$`/`$$...$$` LaTeX math rules** as `docs`, `[notes]`, `docs_src/site/*.md`, and notebook Markdown cells (already rendered by both ChartBook's React/KaTeX writer and Sphinx's MyST/`dollarmath` writer). TOML single-quoted literal strings (`'...'` / `'''...'''`) let authors write LaTeX backslashes without double-escaping.

**Hybrid readable & verified inline numbers (`[value](#key)`):** Rather than hiding numbers behind opaque template placeholders (`{{ peak_pct }}`), the `body` shows the human-readable number right in git using standard Markdown link syntax—while ChartBook verifies it against the full-precision TOML file:

```toml
[claims.peak_10y_yield]
name = "Peak 10-Year Treasury Yield (2023)"
body = "The 10-year constant-maturity Treasury yield peaked at [4.98%](#peak_pct) on [2023-10-19](#peak_date)."
description = "Maximum daily DGS10 observation during calendar year 2023."
derived_from = ["ftsfr/fed_yield_curve:treasury_rates#dgs10", "chart/curve_today"]
data_path = "./_claims/peak_10y_yield.toml"
```

```toml
# _claims/peak_10y_yield.toml — full precision, generated by code, committed raw to git
peak_pct = 4.98142
peak_bps = 498.142
peak_date = 2023-10-19
```

- **Zero-config rounding tolerance inferred from written digits:** Writing `[5%](#peak_pct)` checks to integer rounding ($\pm 0.5$); `[5.0%](#peak_pct)` checks to 1 decimal ($\pm 0.05$); `[4.98%](#peak_pct)` checks to 2 decimals ($\pm 0.005$). Meaningful data shifts fail `chartbook run --check` and prompt a human to re-read the prose (preventing blind auto-substitution from silently printing nonsense like *"Inflation remained subdued at 9.4%"*).
- **Zero collision with LaTeX math:** Because Markdown `[value](#key)` uses square brackets instead of `{...}`, it coexists cleanly with LaTeX math braces inside `body` (and the inline-number checker skips `$...$`/`$$...$$` math spans).
- **Readable even outside ChartBook:** Plain GitHub Markdown already renders `[4.98%](#peak_pct)` cleanly as `4.98%`.

**Commitment rule: everything in a claim lives in git as plain text.**
- Every change to a claim's wording or headline numbers is immediately readable in `git diff`.
- Unlike Parquet files in `~/.chartbook/store`, claims never require binary inspection to audit.

**Data file format — committing to TOML (singular by design):**
- ChartBook already uses TOML across every human-facing file (`chartbook.toml`, `catalog.toml`, `settings.toml`, `trust.toml`), and TOML brings native `date`/`datetime` types, comments, and clean diffs.
- *Why R/Stata scripts shouldn't hand-serialize TOML—and why we don't need separate R/Stata packages yet:* CRAN's most common TOML library (`RcppTOML`) is read-only, Stata has no native TOML serializer, and hand-rolling TOML with `sprintf`/`file write` trips over string escaping, dates, and `NaN`/`Inf`. Rather than immediately maintaining CRAN and SSC packages, ChartBook follows the exact pattern of `chartbook path`: ship a small **CLI helper** (`chartbook claims write <slug> --from-json` or `--set key=value`) so R, Stata, Julia, or Bash can emit canonical, valid TOML via one shell call. Thin wrapper packages (`chartbookr`, `chartbook.ado`) can shell out to that CLI later only if real user demand justifies the maintenance.
- If a claim's evidence is an entire table, declare it as a `[dataframes.*]` (which already supports small git-committed CSVs) and reference it via `derived_from`.

### 3.2 Universal Addressing

Adding `claim` as a kind fits directly into ChartBook's existing reference grammar ([`references.md`](references.md)):

```text
[registry/][scope/]pipeline:[kind/]name[#part][@rev]
```

| Reference | Meaning |
|---|---|
| `claim/peak_10y_yield` | Local claim in the current pipeline |
| `ftsfr/fed_yield_curve:claim/peak_10y_yield` | Claim in another pipeline |
| `ftsfr/fed_yield_curve:claim/peak_10y_yield#peak_pct` | A named value inside the claim's data file |
| `ftsfr/fed_yield_curve:claim/peak_10y_yield@sha256:7f3a…` | That exact locked version of the claim |

*(Detail to settle: distinguishing user data keys like `#peak_pct` from built-in fields like `body`, `name`, `description`—e.g. `#part` for data keys and `.body` / `.name` in templates/API, or reserved keys.)*

### 3.3 Universal Cross-Linking (`cb:`), Site Rendering, and Templating

Generalizing the exact same Markdown link syntax across **claim bodies, `[notes]`, `docs_src/site/*.md`, `docs` write-ups, and Jupyter notebook Markdown cells** turns every pipeline site and catalog into an interconnected knowledge base:

```markdown
Using [the FRED pull](cb:fred) and [Exhibit 24](cb:chart/recession_signals),
the 10-year yield rose [0.83 pp](cb:claim/real_yields#dgs10_yoy), consistent with
[the Fed curve peak](cb:ftsfr/fed_yield_curve:claim/peak_10y_yield#peak_pct).
```

- **Writer-agnostic internal links (`cb:<ref>`):** Zero ambiguity with web URLs (`https://...`), relative file links (`./foo.md`), or heading anchors (`#summary`), while still accepting bare dataframe names (`cb:fred`). At build time, both the React and Sphinx writers resolve `cb:` links to the right URL—whether in a standalone pipeline site, a multi-pipeline catalog, or a versioned historical snapshot.
- **Link & number verification:** `chartbook run --check` verifies every `cb:` target exists (no dead links) and checks any inline numeric label pointing at a claim `#key` against its full-precision TOML value.
- **Pipeline & Catalog Site surfaces:**
  - A first-class **Claims hub** beside Dataframes, Charts, Models, Notebooks, and Notes (searchable and filterable by review status, staleness, open holes, track, or epistemic confidence).
  - **Claim pages** displaying the rendered `body` (LaTeX math + clickable/hoverable inline numbers revealing full precision and hash), values table, `derived_from` provenance, interactive local claim graph, and human/agent review logs.
  - **Automatic backlinks ("Cited by"):** Every claim, dataframe, chart, and model page lists every downstream claim, note, notebook, and catalog pipeline that links to it.
  - **Versioned claim diffs:** The catalog's Versions view can diff which claims' numbers or bodies moved between snapshots.
- **LaTeX & Jinja auto-fill where desired:** Alongside checked inline prose, ChartBook can export full-precision LaTeX macros (`_build/chartbook_claims.tex`) and Jinja helpers for tables and reports that *should* refresh automatically, plus a machine-generated fact-checker appendix of every claim cited in a document.

### 3.4 Hashing, `chartbook.lock`, and Claim-Only Dependencies

- **`chartbook.lock` hashes claims too:** alongside pinned dataframes and models, `chartbook.lock` records the hashes of upstream claims (and their plain-text data files).
- **Lightweight "Claim-Only" Dependencies:** Because claims and their data live in plain text committed in the upstream git repository, a downstream project can depend on an upstream pipeline's claims **without needing its binary Parquet store, proprietary credentials (e.g., WRDS), or hours of rebuild compute**:

```toml
[dependencies]
# Full dependency: pins dataframe snapshots from the store
"ftsfr/fed_yield_curve" = { git = "https://github.com/ftsfr/fed_yield_curve", rev = "a1b2c3d" }

# Claim-only dependency: reads committed plain-text claims from git; zero store required
"ftsfr/crsp_treasury"   = { git = "https://github.com/ftsfr/crsp_treasury", rev = "9f8e7d6", mode = "claims" }
```

Meta-analyses, policy briefs, and papers can compose verified claims across dozens of upstream repositories with zero data weight.

### 3.5 Separate, Hash-Bound Review & Attestation Logs

To avoid a **hash cycle** (where adding a reviewer's signature mutates the claim's own hash), human and independent agent reviews live in separate, git-committed review/attestation files that point to a claim by ID and hash.

Crucially, reviews distinguish **two separate targets** matching real enterprise governance:

1. **Definition / Code approval** (bound to the claim definition + pipeline code commit): IV&V and legal sign off *once*; routine data refreshes do not invalidate the methodology sign-off.
2. **Value / Edition approval** (bound to the concrete data hash): fact-checkers and copy-editors verify the exact printed numbers for a release; any number that shifts during a refresh is immediately highlighted as needing re-check while unchanged claims stay cleared.

Both human sign-offs (analyst, IV&V, legal, copy-editor, third-party fact-checker) and independent AI agent audit logs are committed as readable plain text in git.

---

## 4. Progressive Rigor: Typing "Tracks"

Because ChartBook aims to be general, **nothing beyond `id` and `body` is forced on any user.** Instead, ChartBook can define a small set of opt-in **tracks** (gradual typing profiles) that a claim can adhere to—and that a pipeline or catalog `[policy]` can optionally require:

| Track | What it adds | What it unlocks |
|---|---|---|
| **Track 0: Plain Claim** *(default)* | `body`, optional `description`, citations, reviews | Unique ID, git history, review/attestation logs, document citation checklist |
| **Track 1: Grounded Quantitative** | `data_path` (TOML values) + `derived_from` (assets) | Self-referencing body, Markdown/LaTeX templating, `chartbook.lock` value hashing, staleness detection |
| **Track 2: Statistical Estimate** | Standardized uncertainty fields (`estimate`, `se`, `ci`, `n`, `p_value`, sample span) | Automated error-bar / uncertainty propagation (Layer 2), replication comparison |
| **Track 3: Formal / Deductive** | Link to machine-checked proof or test (`lean` theorem, property test, assertion script) | CI-verified deductive certainty (`proves` edges with zero epistemic uncertainty) |
| **Track 4: Epistemic / Identification** | Typed inter-claim relations (`requires`, `supports`, `contradicts`, `equivalent`, causal/equilibrium identifying assumptions) | Layer 1 pedigree audits, Layer 3 belief propagation, Value-of-Information triage, "whose priors?" views |

A user can start at Track 0 on day one and adopt deeper tracks only on the claims that warrant the rigor.

---

## 5. Minimal Epistemic Basis, Graphs, Equilibrium, and Causality

### 5.0 Minimal 4-Relation Basis & Injective Embedding of Deductive Math

To keep the epistemic surface area small enough to learn in seconds—while strictly generalizing deductive mathematics—we want a clean **injective embedding**:

$$\text{Deductive math} \;\hookrightarrow\; \text{ChartBook claims}$$

where deductive mathematics is simply the **zero-uncertainty boundary case** (truth values in $\{0, 1\}$, timeless statements), and empirical science is the strict superset with uncertainty in $[0, 1]$ and moving data vintages.

Only **4 inter-claim relations** are needed (alongside `derived_from` for data/asset provenance):

1. **`requires`** — necessary premise (if $A$ fails, $B$ loses its backing). *Zero-uncertainty limit:* deductive implication ($A_1 \land A_2 \implies B$).
2. **`equivalent`** — bidirectional equivalence ($A \iff B$). Covers both mathematical `iff` and two-way economic equilibrium identities.
3. **`contradicts`** — mutual exclusion ($\neg(A \land B)$), or soft downward tension in the empirical layer.
4. **`supports`** — non-necessary corroborating evidence (*"$A$ raises confidence in $B$, even if $B$ does not strictly require $A$"*). This is the one purely empirical addition beyond deductive logic (independent replications, second datasets, robustness checks).

*(A formal mathematical proof needs no separate `proves` relation—it is simply `requires` at uncertainty $= 0$. Counter-evidence against a premise needs no separate `weakens` relation—it `contradicts` that premise.)*

On individual claims, just three roles mirror ordinary math: **premise** (axiom / external input), **derived claim** (lemma / theorem), and **open** (unverified hole or stale claim).

A critical insight from economics and logic: **a single Directed Acyclic Graph (DAG) is NOT the right model for every relationship.** Three distinct kinds of graphs exist in empirical research, and keeping them separate prevents deep conceptual bugs:

### 5.1 Graph 1 — Data & Build Provenance (`derived_from`): **Strictly a DAG**
Files, snapshots, scripts, and computed TOML values happen forward in time and are content-hashed (a Merkle DAG). Claim B's numbers cannot be computed from Claim A's numbers while Claim A's numbers are computed from Claim B's. Provenance and lockfile hashing are **always acyclic**.

### 5.2 Graph 2 — Logical & Epistemic Claim Relationships: **A General Graph / Factor Graph (Cycles Allowed!)**
In logic and argumentation, relationships are frequently **bidirectional, symmetric, or cyclic**:
- **Logical equivalence ("if and only if", $A \iff B$):** if $A$'s credibility rises or falls, $B$'s must move with it symmetrically.
- **Mutual contradiction ($A \perp B$):** two competing hypotheses cannot both hold with high probability.
- **Coherentist / mutual reinforcement:** a theoretical model predicts an empirical regularity, and observing the regularity reinforces the theory.
- **Multi-claim constraints:** e.g., accounting identities or *"at least one of $\{A, B, C\}$ must be true."*

In probabilistic graphical models, the clean generalization of a Bayesian DAG that natively handles all of these is a **Factor Graph**:
- Every claim is a variable node; every relationship (`requires`, `supports`, `equivalent`/`iff`, `contradicts`, linear/accounting constraint) is a **factor** connecting two or more claims.
- Every Bayesian DAG is just a special case of a factor graph—and inference (exact junction-tree, sampling, or belief propagation) handles realistic research graphs (tens to thousands of claims) effortlessly, including `iff` equivalences and mutual constraints!
- *(Note the parallel to Lean itself: in Lean, a theorem's compilation dependency graph is a DAG, even while logical statements inside it freely express symmetric `P ↔ Q` equivalences.)*

### 5.3 Graph 3 — Causality in the Real World (Pearl vs. Rubin vs. Economic Equilibrium)
Empirical fields disagree deeply on how to model causality in the world—most famously in economics (e.g., Guido Imbens's 2020 JEL comparison and structural econometrics critiques of Judea Pearl's causal DAGs):

- **Judea Pearl (Causal DAGs / Structural Causal Models):** models causality via directed acyclic graphs of variables (`Treatment → Outcome`, confounders, colliders, backdoor/frontdoor criteria).
- **Donald Rubin (Potential Outcomes / Neyman–Rubin Causal Model):** dominant in applied econometrics (RCTs, DiD, IV, RDD). Focuses on counterfactual outcomes $Y_i(1) - Y_i(0)$ and *identifying assumptions* (SUTVA / no spillovers, parallel trends, exclusion restriction) without requiring a full causal DAG of the economy.
- **Simultaneous / Equilibrium Models (Supply & Demand, General Equilibrium, Game Theory):** the classic economic objection to causal DAGs—in market equilibrium, price $P$ and quantity $Q$ are **simultaneously determined two ways** ($Q_d(P) = Q_s(P)$), and in Nash equilibrium two firms' choices simultaneously determine each other. There is no simple acyclic arrow `P → Q` or `Q → P`.

**How ChartBook handles all three without taking sides:**
ChartBook does **not** force the world into a Pearl causal DAG. Instead, ChartBook models **how claims are justified by other claims and identifying assumptions**:

- *Rubin / Applied Econometrics example:*
  - Claim `policy_effect`: *"Policy X increased employment by +2.3% ± 0.6%"*
  - `requires = ["claim/parallel_trends", "claim/no_spillovers_sutva", "claim/did_code_verified"]`
- *Economic Equilibrium example:*
  - Claim `demand_elasticity`: *"Demand elasticity is -1.2 (estimated via IV)"*
  - Claim `supply_elasticity`: *"Supply elasticity is +0.8"*
  - Claim `market_clearing`: *"In equilibrium, $Q_d(P) = Q_s(P)$"*
  - Claim `tax_incidence`: *"A 10% tax raises equilibrium price by 4%"* — `requires = ["claim/demand_elasticity", "claim/supply_elasticity", "claim/market_clearing"]`
  - Meanwhile, if two equilibrium formulations are logically equivalent (`walras_law` $\iff$ `market_clearing`), the factor graph links them with an `equivalent` (`iff`) factor!
- *Pearl Causal DAG example:*
  - A researcher using a Pearl DAG can declare the DAG structure/exclusion assumptions as claims that the identified estimand `requires` (and attach the DAG artifact itself as a file/chart).

In every paradigm—Pearl, Rubin, or simultaneous equilibrium—**making identifying assumptions explicit, addressable, reviewable claims** is universal and immediately valuable.

---

## 6. The Lean ↔ ChartBook Rosetta Stone

Lean 4 is the cleanest mental model in computing for composable, machine-checked knowledge. Mapping Lean's primitives directly to empirical research shows both what to steal—and the three places empirical science genuinely differs.

| Lean 4 Concept | What It Does in Lean | ChartBook Equivalent |
|---|---|---|
| **`Prop` vs. Proof term** | Separates *what is stated* from *what justifies it* | A claim's **`body`** vs. its **evidence** (`derived_from`, code, data, tests, reviews, Lean links) |
| **`def`** | Precise computational definition | **`[dataframes.*]`**, Python/R/Stata transforms (`spreads_bps()`, `monthly_spread()`), metric code |
| **`axiom`** | Trusted foundation not proved inside Lean (`propext`, `Classical.choice`) | **Primitive / external premises**: raw data feeds (FRED, CRSP, Databento), legal definitions, identifying assumptions (`parallel_trends`, `sutva`), qualitative priors |
| **`lemma` / `theorem`** | Derived statement backed by earlier definitions, axioms, and lemmas | **Derived `[claims.*]`**: exhibit-level findings (`lemma`) composed into executive/Foreword synthesis claims (`theorem`) |
| **`sorry`** | First-class explicit hole ("claimed without proof yet"); compiles with loud warning and taints downstream theorems via `sorryAx` | **Explicit unverified / stale hole**: a placeholder claim, an unreviewed qualitative assumption, or a claim whose upstream hash moved since last review |
| **Tactics & Elaborator (untrusted)** vs. **Kernel (small trusted checker)** *(the de Bruijn criterion)* | Messy automation, heuristics, and LLMs search for proofs, but a tiny deterministic **Kernel** verifies them | Analysts, scripts, and AI agents produce charts, claims, and draft reviews—while a tiny deterministic **ChartBook checker** verifies hashes, lockfile pins, committed TOML values, tests/Lean exit codes, and hash-bound sign-offs |
| **`#print axioms`** | Walks the full dependency cone and lists every axiom or `sorryAx` a theorem transitively rests on | **`chartbook claims audit <claim>`**: walks the full cone and prints every external/impure pull, unreviewed hole (`sorry`), stale hash, expired data license, and human/agent review |
| **`lakefile.toml` + `lake-manifest.json`** | Manifest of project + dependencies, lockfile pinning exact upstream git commits | **`chartbook.toml` + `chartbook.lock`** |
| **`.olean` compiled interfaces** | Lets you `import Mathlib` and use a theorem's verified signature without recompiling all of Mathlib | **Claim-only dependencies (`mode = "claims"`)**: import committed plain-text claims from upstream git repos without downloading gigabytes of Parquet or needing WRDS/Databento credentials |
| **`Mathlib`** | Shared, composable library of verified mathematics | A shared **ChartBook Catalog** (e.g., `ftsfr` + `finm-32800`) of composable datasets and verified empirical claims |
| **`P ↔ Q` (`Iff`) inside a DAG of imports** | File/module imports stay a DAG while logical statements freely express symmetric equivalences | Provenance (`derived_from`) stays a DAG while epistemic relations allow symmetric `equivalent` (`iff`) and `contradicts` edges |

### Three places empirical research diverges from Lean

1. **Integrity kernel vs. truth kernel:** Lean's kernel certifies deductive *truth*. ChartBook's core kernel certifies *integrity, provenance, and review coverage* (these exact numbers came from this commit and those pinned rows, and these reviewers signed off on that hash). Real-world validity is graded—which is why empirical claims need **attestations + the epistemic plugin** on top of the deterministic core.
2. **Moving vintages:** Mathematical theorems do not revise next Tuesday; FRED and Ken French data do. Separating **code/definition sign-off** from **value/edition sign-off** (and ChartBook's row-period hashing) handles time-varying data cleanly.
3. **Claims carry values and uncertainty, not just truth values:** Lean theorems do not emit `146.1 bps` or `0.90 pp` to typeset into a LaTeX report; ChartBook claims carry git-committed TOML payloads that render straight into prose.

---

## 7. Packaging: Core vs. First-Class Bundled Epistemic Plugin

Keeping the boundary clean protects ChartBook's simplicity while giving users the full vision out of the box:

- **ChartBook Core:**
  - `[claims.*]` in `chartbook.toml`, plain-text git-committed claim data files, `claim/...` references, `chartbook.lock` hashing, claim-only dependencies, Markdown/LaTeX templating, separate hash-bound review/attestation logs, catalog pages, and Layer 1 deterministic pedigree checks (`#print axioms` / `sorry` tracking).
  - Writes claims, typed relations, and review records into `index.json`.
- **First-Class Epistemic Plugin (bundled by default, opt-out via settings/policy):**
  - Connects through ChartBook's existing `pluggy` seam, reading `index.json` + optional user/team belief-profile files ("lenses").
  - Provides Track validation helpers, uncertainty propagation (Layer 2), factor-graph / Subjective Logic / Bayesian inference (Layer 3), Value-of-Information review triage, and belief-revision impact reports.
  - Because it lives behind a clean seam, users who only want rock-solid fact-checking and templating can disable it with one line, while researchers can experiment with alternative reasoning engines without touching the manifest format.

---

## 8. Concrete Walkthrough: Converting the FINM 32800 Class Report

A real benchmark for this design is [`finm-32800/finm_midterm_report`](https://github.com/finm-32800/finm_midterm_report) (*The Economy & Financial Markets, Autumn 2026*): a 104-page, 70+ exhibit, publication-grade LaTeX report built collaboratively by students on top of ChartBook 0.6 and ~30 pinned upstream repositories.

### What the report already does—and the exact gap it hits today

Its Foreword declares: *"No number in this document was produced by hand."* Yet look at what contributors and reviewers currently have to do manually:

1. **Hand-transcribing numbers from stdout to LaTeX:** Every exhibit script computes a summary dictionary and prints it to stdout so reviewers can eyeball it against the `.tex` file. In `src/exhibits/recession_signals.py`, the function docstring literally says:
   ```python
   def latest_readings(signals):
       """Every number the write-up quotes, so a reviewer can match text to output."""
   ```
   And `README.md` instructs reviewers to verify that each `.tex` write-up *"quotes numbers that match what the script prints,"* and warns the maintainer after `chartbook pin --update` to *"rebuild, and check that the write-ups' numbers still hold."*
2. **Stale numbers on refresh:** `corporate_credit_spreads.tex` embeds 10 hardcoded numbers (`146.1`, `167.3`, `106.5`, `98.6`, `21.2`, `7.9`, `25.0`, `11.9`, `47.6`, `60.8`) and a hardcoded cutoff date (`October 30, 2026`). Moving `END_DATE` for the next edition turns all 70+ `.tex` sections into a manual fact-checking marathon.
3. **An empty Foreword placeholder:** Page 2 of the Autumn 2026 PDF still reads `"[The editors' summary of this edition's findings goes here.]"`—because synthesizing 70+ prose `.tex` sections into executive findings requires reading every page by hand.
4. **Implicit cross-exhibit epistemic links:** In the real Table of Contents, Exhibit 43 (*"Un-inverted, but the 10y−2y is flattening"*, reading `ftsfr/fed_yield_curve`) is explicitly corroborated by Exhibit 45 (*"An independent fit confirms the flattening"*, reading WRDS CRSP via a student's derived-only HW2 repo)—and Exhibit 45 explicitly notes both use Svensson curves, so they are *partially correlated*, not fully independent. None of that structure is machine-readable yet.

### What the exact same exhibits look like with ChartBook Claims

#### A. Exhibit 24 (`recession_signals`): replacing `print()` + manual transcription + capturing epistemic tension

Instead of printing `latest_readings(signals)` to stdout for a reviewer to eyeball, `src/exhibits/recession_signals.py` writes `_claims/recession_signals.toml` (committed to git):

```toml
# _claims/recession_signals.toml — emitted by src/exhibits/recession_signals.py, committed in git
spread_monthly_oct = 0.90
spread_monthly_date = 2026-10-01
spread_positive_since = 2025-09-01
spread_last_daily_inversion = 2025-10-16
spread_last_as_steep = 2022-06-01
spread_longest_inversion_months = 25
sahm_nov_2025 = 0.43
sahm_latest = 0.00
sahm_latest_date = 2026-10-01
sahm_trigger_months_2024 = ["2024-07", "2024-08", "2024-09"]
recessions_since_1983_all_positive_at_start = true
recessions_since_1983_count = 4
```

In `chartbook.toml` (or an included `claims/01_economy.toml`), the author declares the exhibit's quantitative readings *and* the exact epistemic argument already present in their prose:

```toml
[claims.recession_spread_clear]
body = "The 10y-3m monthly average spread stood at [0.9](#spread_monthly_oct) pp in Oct 2026 (positive since Sep 2025)."
derived_from = ["fred", "chart/recession_signals"]
data_path = "./_claims/recession_signals.toml"

[claims.recession_sahm_clear]
body = "The real-time Sahm indicator fell from [0.43](#sahm_nov_2025) in Nov 2025 to [0.00](#sahm_latest) in Oct 2026."
derived_from = ["fred", "chart/recession_signals"]
data_path = "./_claims/recession_signals.toml"

[claims.recession_signals_false_positives]
body = "Both indicators cried wolf this cycle: T10Y3M inverted for [25](#spread_longest_inversion_months) months and Sahm fired Jul-Sep 2024 without a recession; in all [4](#recessions_since_1983_count) recessions since 1983, T10Y3M had already turned positive before the recession started."
derived_from = ["fred"]
data_path = "./_claims/recession_signals.toml"

[claims.no_recession_underway]
name = "Recession signals have stood down"
body = "Neither benchmark recession signal is flashing, pointing to no recession currently under way—reassuring, though not decisive."
supports    = ["claim/recession_spread_clear", "claim/recession_sahm_clear"]
contradicts = ["claim/recession_signals_false_positives"]
```

ChartBook automatically emits `_build/chartbook_claims.tex` with typed macros, turning `recession_signals.tex` from brittle hardcoded prose into live, hash-verified LaTeX:

```latex
The monthly-average spread has been positive since
\cbclaim{recession_spread_clear}{spread_positive_since} and averaged
\cbclaim{recession_spread_clear}{spread_monthly_oct} percentage points in
October 2026. The Sahm indicator fell from
\cbclaim{recession_sahm_clear}{sahm_nov_2025} in November 2025 to
\cbclaim{recession_sahm_clear}{sahm_latest}.
```

Now *"No number in this document was produced by hand"* is literally enforced by the build.

#### B. Additional financial-economics patterns in the same report

- **Math theorem + identifying assumption + empirical option data (`svix_equity_premium.tex`, Ian Martin 2017):**
  - `claim/martin_ncc_theorem` (zero-uncertainty deductive math, with LaTeX in `body`: `'''If $\operatorname{Cov}_t(M_T R_{m,T}, R_{m,T}) \le 0$, then $R_{f,t}\,\text{SVIX}_{t,T}^2 \le \mathbb{E}_t[R_{m,T}] - R_{f,t}$.'''`)
  - `claim/ncc_holds_nov2026` (identifying premise—uncertain and contestable!)
  - `claim/svix_bound_nov2026` (computed from `jonaslu26/svix_crash_monitor`: `[2.4%](#nov04)` on Nov 4 to `[6.0%](#nov05)` on Nov 5, `[2.5%](#nov11)` on Nov 11, `[5.2%](#nov17)` on Nov 17)
  - `claim/erp_floor_doubled_nov2026`: `requires = ["claim/martin_ncc_theorem", "claim/ncc_holds_nov2026", "claim/svix_bound_nov2026"]`. A skeptical referee can question *only* the NCC assumption without disputing the math or the Databento option calculation.
- **2-decimal precision & cross-section macro tension (`real_yields_breakevens.tex` vs. `headline_core_inflation.tex`):**
  - `real_yields_breakevens.tex` explicitly footnotes quoting 2 decimals because breakeven inflation moved only `[0.05](#t10yie_yoy)` pp (`[0.78](#dfii10_yoy)` of the `[0.83](#dgs10_yoy)`-pp rise in 10-year yields came from real TIPS yields).
  - Linking `claim/markets_expect_2pct_return` (`supports`) against `claim/pce_moving_away_from_target` (`contradicts`, headline PCE `[3.6%](#pce_oct)`, core `[3.1%](#core_oct)`) surfaces the report's central macro puzzle directly in the graph.
- **Simultaneous equilibrium (`equivalent`) + spotting data gaps (`hkm_intermediary_stress.tex`, He–Kelly–Manela 2017):**
  - Intermediary capital ratio $\eta_t$ and equilibrium risk premia are jointly determined two ways (`equivalent`, no fake Pearl arrow).
  - Because `ftsfr/he_kelly_manela` ends in Nov 2018 while 2026 dealer and hedge-fund leverage come from prose citations to the Nov 2026 Fed Financial Stability Report, auditing the synthesis claim immediately highlights that all 2026 evidence is Track 0 prose rather than a live pinned pipeline.
- **Reduced-form causal inference (Rubin / DiD, inspired by `trade_tariffs.tex`):**
  - `claim/tariffs_caused_price_jump` `requires` the reduced-form statistical estimate (`beta`, `se`) plus explicit identifying assumptions (`claim/tariff_parallel_trends`, `claim/no_tariff_frontrunning`). When `claim/import_frontrunning_2025` `contradicts` `claim/no_tariff_frontrunning`, readers see *which* assumption is under pressure while agreeing on the OLS coefficient.
- **Cross-exhibit corroboration & claim-only WRDS upstreams (`slope_of_the_curve_over_time.tex` + `treasury_curve_fit.tex`):**
  - `Weijie-Shen/finm32800_hw2_curve_data` pulls licensed CRSP Treasury data via WRDS on the student's machine, fits Svensson curves, and commits only the derived summary claims (honoring the report's **derived-only rule** with zero raw CRSP files).
  - The class report pins that upstream with `mode = "claims"`—no binary Parquet store transfer needed.
  - `claim/curve_flattening_crsp_fit` has `supports = ["claim/curve_flattening_fed"]`, while both `requires = ["claim/svensson_model_adequate"]`—so the epistemic plugin sees their shared modeling assumption and shared Fed benchmark rather than falsely treating them as independent.

#### C. The Foreword & Next Edition Refresh

- The Foreword becomes four part-level synthesis claims (`claim/part01_economy_outlook`, `claim/part02_financial_system_outlook`, ...) pointing to the headline exhibit claims beneath them.
- When the Spring 2027 class advances `END_DATE` and runs `chartbook pin --update && uv run doit`:
  - Every `_claims/*.toml` updates; `git diff _claims/` shows every number in the 104-page report that moved, in plain text.
  - Checked prose claims whose numbers drifted past their written decimal precision are flagged automatically; templated LaTeX macros refresh automatically.
  - `chartbook claims audit` tells the editors and student reviewers: *"54 claims have unchanged values (reviews still valid); 18 claims moved (re-verify prose takeaways); 2 exhibits have unreviewed qualitative premises (open holes)."*

---

## 9. Open Questions to Settle Before Writing the Plan

For the full, option-by-option breakdown of unresolved design decisions—plus the handoff brief for the next agent—see [`claims-open-questions.md`](claims-open-questions.md). High-level summary:

1. **Exact `cb:` vs. bare Markdown link rules** across claim bodies, `[notes]`, `docs_src/site/*.md`, and Jupyter notebooks.
2. **Sub-object addressing (`#part`) vs. claim metadata** (`body`, `name`, `description`) without key collisions.
3. **Splitting claims across files** (`claims/*.toml` includes/discovery vs. inline in `chartbook.toml`) for 70+ exhibit reports.
4. **Where review logs & belief profiles live** (repo-committed attestations separating code/definition approval from value approval vs. user-local belief lenses).
5. **Exact inline tolerance & unit-scaling rules** (e.g., decimal-rounding default, explicit `~` overrides, `0.03018` vs. `3.0%`).
6. **Epistemic plugin semantics & phased implementation slicing** (Factor Graph / Subjective Logic defaults, `index.json` schema, and splitting `cb:` cross-linking vs. Core Claims vs. Epistemic Plugin into clean PRs).
