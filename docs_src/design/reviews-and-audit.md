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

ChartBook Core validates **only three fields** that a person writes on each `[[review]]` entry
(`review add` adds the hashes `spec_hash` and, of a model, `scores_hash`, and what the reviewer had
before them: `reviewed_values`, `reviewed_data`, `reviewed_definition`, `reviewed_title` or `reviewed_shown`, from which `chartbook.reviewed` says what changed since):

| Field | Required | Meaning |
|---|---|---|
| `asset` | yes | Valid ChartBook asset reference (local, e.g. `claim/credit_spreads`, `chart/ig_hy_oas`, `treasury_rates`, or pinned dependency ref) |
| `target_hash` | yes | Algorithm-prefixed hash (`"sha256:..."`) that this review attests to |
| `scope` | no | `"value"` (default) or `"definition"` |

**Every other key** (`reviewer`, `reviewer_type`, `role`, `verdict`, `reviewed_at`, `ticket`,
`agent_model`, `notes`, …) is **100% free-form TOML**:

- ChartBook Core never prescribes fixed enums for `role`, `verdict`, or `reviewer_type`. It warns of a
  name that is nearly one it reads (`verdit`), and of a verdict under another name with none given
  (`status = "approved"`), and refuses neither. A `reviewed_at` that is no ISO date, nor a date and time,
  is refused where a review is written and where a project's own files are read (0.9.0): it decides which
  of a person's reviews is the last. In a dependency's files, which its reader cannot mend, it is read as a
  time that is not known.
- Every key is preserved verbatim in `index.json` (`Review` records) and displayed in the asset's
  review timeline on the site.
- Organizations and catalogs define their own review schema and clearance rules via `[policy]`
  (Section 5).

- **A review of an asset that is not there counts for nothing, and is said (0.9.0):** one of the project's
  own that it does not declare, one of a dependency that `chartbook.lock` does not pin, and one of a pipeline
  that is no dependency. `chartbook audit` and `chartbook run --check` fail with the file and the name, and
  `chartbook review ls` lists it. Of a dependency nothing pins yet, nothing is known and nothing is said.

### 2.3 How `scope = "definition"` vs. `scope = "value"` checks freshness (`spec_hash` vs. `content_hash`)

For every `[[review]]`, Core normalizes `asset` (resolving any local dependency alias to its
canonical `<pipeline_id>:<kind>/<name>` ID so catalog and cross-pipeline reviews stay stable) and
compares `target_hash` against the asset's current hash:

- **`scope = "value"` (default):** matches iff `target_hash == asset.content_hash`, the definition is the one it saw (`spec_hash`), of a model, its scores are the ones it saw (`scores_hash`, below), and all else that the page shows is what it saw (`reviewed_shown`, below). Any change to
  the asset's data bytes or specification marks this review as **superseded (historical)**, never
  deleted. If the target asset is unbuilt (`content_hash` absent), `current` is `false` (reported as
  `"unbuilt"`, never passing silently).
- **A model's scores** *(added 2026-12-28)*. A model's `content_hash` is of its file. Its scores are in
  another (`metrics_path`) and change with that file as it was: newer test data, a mistake in the
  scoring mended. An approval matched by the file alone went on counting for numbers nobody approved.
  So a value review of a model has `scores_hash`, and `scores` beside it where they are at most 50 in
  2,000 characters, so that a reader is told what changed. The hash is of names and values: `0.50` and
  `0.5` are one, `NaN` equals `NaN`, order and white space are nothing, and a score added or taken away
  is a change. A number with a fraction is hashed at 12 significant digits (0.9.0), so the binary noise of
  a sum added up in another order (`0.30000000000000004` for `0.3`) is no change; a whole number keeps every
  digit, and so does a number whose whole part alone is that long. `scores` keeps the numbers as the file had
  them. With no `scores_hash` (0.8.0 wrote none) a review of a model that has scores is out
  of date: nothing says which scores it was given for. While the model's file is the one reviewed, it
  says so (`hashed_before = "0.9.0"`), with the line that records it again. A model with no scores keeps such a review. A pin has the scores in its record in `chartbook.lock`, from
  the snapshot, and a catalog has them from the snapshot's index: the same comparison is made there.
  A `definition` review is not concerned: `spec_hash` leaves out what a build makes.
- **What a reader sees and no hash held** *(added 2026-12-31, 0.9.2)*. An inspection changed one thing at a
  time under a review, and four changes went by.
  - *What no hash of the asset is of.* A printed table, a preview, a number of another claim, a chart drawn in
    a text, a picture. Each inspection found one more, so there is one list now
    ({ref}`reviews-what-is-covered`), one function that makes it (`chartbook.shown.of_asset`), one field that keeps
    it (`reviewed_shown`) and one comparison (`chartbook.reviewed.shown_since`).
  - *A dependency's definition.* `chartbook.lock` has a `spec_hash` for claims and tables alone, so a
    dataframe in another unit looked the same. The definition is read from the pinned snapshot (its index,
    else its files), or from the pinned commit. Where neither can be read, the review is `unbuilt`, never
    current. One's own review of a dataframe that names no definition is out of date (`"0.9.2"`); an adopted
    one is judged as its owner's project judges it.
  - *A title and a description.* Of a claim or a table they are in neither hash, on purpose: rewording a
    title must not move every pin. A review of either scope keeps them (`reviewed_title`), and
    `chartbook.reviewed.title_changed` compares. A review with none counts, as it did: it never said that it
    was of them, and nearly every review would have to be given again. Once its reviewer has given a fuller one
    of the same thing, that one speaks for both (`chartbook.reviews.outdone`). Where the title of a pinned asset
    cannot be looked up, nothing is said of it.
  - *The numbers, under a review of the definition alone.* `chartbook.audit.standing` gives
    `method_reviewed`, a state of its own, where the only current review is of the definition. The audit
    prints the mark it did (`✓ ... definition reviewed by`); a site says `Method reviewed`. A claim that shows
    no number, its own or a cited one, is its words, which are its definition: that is `reviewed`.
  - *What cannot be checked.* `unchecked` is the state of an asset whose only reviews are `unbuilt`. It was
    `none`, and a fresh clone said `not reviewed` of a table that somebody had approved.

  What stays as it is: code is in no hash, so a change of a script that leaves the results as they were puts
  no review out of date.

(reviews-what-is-covered)=
#### What a review covers of what a page shows

A review says that somebody saw a thing and approved it. So whatever a page or a catalog puts before a reader,
and that can change, is covered by a review, or is left out on purpose and named here.

| What a reader sees | Of which kinds | `value` | `definition` |
|---|---|---|---|
| Its own file, data, values, rows | all | yes (`target_hash`) | no |
| Its words: body, write-up, units, bounds, columns, `depends_on` | all | yes (`spec_hash`) | yes (`target_hash`) |
| Title and description | all | yes | yes |
| A model's scores | model | yes (`scores_hash`) | no |
| The file it is printed from | table | yes: `printed` | no |
| Its preview | table, chart | yes: `preview` | no |
| A number that its text cites | all with a text | yes: `cb:claim/peak#ten_year` | no |
| A chart, a table or a claim drawn in its text | all with a text | yes: `cb:chart/curve` | no |
| A picture in its text | all with a text | yes: `figures/fit.png` | no |

A review of the definition covers no number and nothing that is drawn. So a page with nothing else says
`Method reviewed`, and never `Reviewed`; a claim that shows nothing but words is its definition, and says `Reviewed`.

**The last five rows are one mapping.** `chartbook.shown.of_asset` makes it from the asset's entry and a reader of
files, which may read a folder, a snapshot or a commit. An index has it as `shown` in each asset's record, and a
`value` review keeps it as `reviewed_shown` (one hash of it all, `all`, where it is longer than 2,000 characters). A
number is kept as it is typed, and a file by its hash. A text's `\r\n` is read as `\n`; a file with a null byte in it
is no text. What is drawn in a text counts as its files and its inline data, and not what its own text draws, which
is a link there. A text is a body, a write-up, a note's file, or the Markdown cells of a notebook.

A review holds while each thing shown now is the one that it keeps. What is shown no more puts nothing out of date,
since the text that showed it is in another hash. A file that is not there, or that is only known by the bytes a pin
names, cannot be compared: the review is `unbuilt`, and says what it waits for. No `spec_hash`, `content_hash` or
lockfile changed for this.

**A review recorded before 0.9.2** keeps none of it. It counts where the page shows nothing that the hashes it names
are not of, which is most claims: the numbers a claim or a table with data cites are in its `content_hash`, and a
review from before 0.9.0 names a definition that has the numbers any other asset cites. Else it is
out of date (`hashed_before = "0.9.2"`). An older review of a title goes on counting, as said above.

**Of a dependency**, the same mapping is read from the pinned snapshot's index, from its files, or from the pinned
commit. A file that neither has a copy of (git ignores it, say) was seen by nobody here: one's own review is recorded
without it and `chartbook review add` says so, and one adopted from its owner cannot be checked.

Left out, on purpose:

- where a link leads, and the title or tooltip it shows of its target: that asset has reviews of its own;
- a picture on the web, and any address outside the project;
- the lineage, "Used by", what is out of date upstream, the results of tests, dates and sizes: a page works them out
  and no person approves them;
- where a file lies; and of a claim or a table its tags, its license and its source;
- the list of a model's versions;
- a chart of another project, drawn in a text, where `chartbook.lock` has no pin of it. A site then draws the newest.
  One that is pinned is covered, by what the pin names;
- the line ends of the own file of a chart, a note or a file: their `target_hash` is of the bytes. A table that is only
  its printed file is compared with its line ends as LF.

`tests/test_a_review_covers_every_page.py` changes each thing in the table, for each kind, and asserts that no surface
says `Reviewed` over it. What a page shows from now on goes into that table and into `chartbook.shown`.

- **`scope = "definition"`:** matches iff `target_hash == asset.spec_hash` (falling back to legacy
  `definition_hash` on 0.6 table/query `Dataframe` records that predate `spec_hash`).
  - **Why `spec_hash` (not `definition_hash`):** ChartBook v1 already uses `definition_hash` on
    source-backed table/query Dataframes (`index.py`), and multiple build/site modules check
    `"definition_hash" in record` to mean *"built/described without a local file"*. Introducing a
    dedicated **`spec_hash`** across all 7 asset kinds avoids colliding with stored `0.6.0`
    snapshots and keeps existing build guards intact!
  - **Exact `spec_hash` canonicalization:** SHA-256 of canonical sorted-key UTF-8 JSON (`\r\n`
    $\to$ `\n` normalized, excluding machine-local `resolved_path` / `modified_at`):
    - For a **Claim:** `body` text (from `body` or `body_path`), sorted `derived_from`,
      `data_format`, `key_col`, `units`, `bounds`, `verified_by`, and `docs` text — identical to the
      SHA-256 of `definition.json` in the claim's store bundle ({doc}`claims`, Section 7.1). Routine
      data refreshes that leave prose valid never invalidate a `definition` review!
      *(Since 0.9.0, a refresh that moves a cited number does not either: the text of each
      link that the check holds to a stored value, `4.26%` in `[4.26%](#ten_year)`, is left out
      of the body and the `docs` before they are hashed, here and for every other kind. The
      bundle's `definition.json` holds the text as typed, so `spec_hash` is its SHA-256 only
      where it cites no checked number; `chartbook.hashing.spec_hash_of_definition` gives it from the
      file.)*
      *(A review recorded before 0.9.0 names the hash of the text as typed. One rule judges it wherever it is read,
      `chartbook.reviewed.is_of_definition`: it is of the definition whose text as typed has that hash, words
      and numbers, and a review recorded since is of the one whose words have the hash it names. An index
      stores the hash that the review's file names, never another: which definition it is of is worked out when
      it is judged. While an index is made, each asset's record has both hashes; for an asset of a stored
      snapshot they are worked out from the snapshot's own files, whichever version made it
      (`chartbook.snapshot.rehashed_definitions`). Those files are somebody else's, so they are read as the
      build of a stored version reads them: nothing outside their own folder is opened, and where the manifest
      names a file outside it, an old review of such an asset stays out of date. 0.9.0 and 0.9.1 called such a review out of date and asked
      for it once more (`hashed_before = "0.9.0"` in the index of their snapshots). That asked a person to
      approve what they had approved.)*
    - For a **Dataframe, Chart, Model, Notebook, Note, or File:** canonicalized manifest declaration
      (`inputs`/`trained_on`, declared `series` units/bounds, declared metadata, `docs`/`docs_path`
      text, excluding runtime `content_hash`, `rows`, `glimpse`, `last_dates`, and machine paths).
      *(Whitespace or key-order changes in `chartbook.toml` never change `spec_hash`.)*

A single asset may hold **arbitrarily many** `[[review]]` entries—both current (matching today's
hash) and historical (matching earlier hashes). Both remain visible in audit logs and on site pages
so reviewers can inspect the full audit trail over time.

### 2.4 Flexible file discovery & snapshot transport (zero merge conflicts)

Recommended convention: `./claims/reviews/*.toml` (for example, split by team `ivv.toml`,
`legal.toml`, `ai_audits.toml`, or by release date `2026-11.toml` so concurrent reviewers never hit
git merge conflicts).

- Default discovery: if `[project] reviews` is omitted, ChartBook automatically discovers
  `./claims/reviews/*.toml` if that directory exists.
- Custom locations: `[project] reviews = ["./reviews/**/*.toml", "./audit/*.toml"]` overrides the
  globs cleanly (preferred convention, never enforced; paths validated against `safe_relative` and
  escaping/symlink checks in `manifest.py`).
- **Snapshot & catalog transport:** `snapshot.document_paths()` expands `[project] reviews` globs
  into concrete git-tracked relative paths so review files travel inside `snapshot.documents` (and
  `Review` records travel inside snapshot `index.json` + `hubs.py`) without ever entering any
  asset's `content_hash`. `snapshot.says_as_much()` also checks `documents["content_hash"]` so
  adding reviews produces a fresh snapshot cleanly.

### 2.5 CLI helper (`chartbook review add`)

```console
$ chartbook review add claim/credit_spreads \
    --scope definition \
    --file ./claims/reviews/ivv.toml \
    --set reviewer=alice@org.gov \
    --set reviewer_type=human \
    --set role=ivv \
    --verdict approved \
    --set notes="Verified OAS alignment."
```

Computes the current `spec_hash` (`scope = "definition"`) or `content_hash` (`scope = "value"`)
automatically, normalizes `asset` to canonical ID form, fills `reviewed_at` as UTC RFC 3339 with
`Z` suffix unless supplied (and refuses one that is no date), refuses reserved keys (`asset`, `target_hash`, `scope`) in `--set`
(parsing `--set k=v` as plain strings unless `--set-toml k=v` is used), and appends one `[[review]]`
table via `tomlkit` without reformatting existing entries or comments.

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

Supported verifier shapes in `0.7.0` (with configurable timeout, default `120s`, capturing
stdout/stderr for `--json`):
- `{ tool = "pytest", target = "<nodeid>" }` — runs `[sys.executable, "-m", "pytest", "-q", target]`
  with `cwd = project_dir` (static check in `chartbook run --check` splits `target` on `::` once and
  verifies the file is `safe_relative`, inside the repo, and exists).
- `{ tool = "lean", file = "<path>", theorem = "<name>" }` — validates `theorem` against strict
  identifier regex `^[A-Za-z_][A-Za-z0-9_'.]*$`, compiles `<path>` with `lake env lean <file>`, then
  checks axioms **without mutating the `.lean` file** via `lake env lean --stdin` importing the
  module and running `#print axioms <theorem>` (failing if missing or containing `sorryAx`).
- `{ tool = "command", run = "<cmd>" }` — generic verifier for R (`testthat`), Stata, Julia, or
  custom assertion scripts using `chartbook.run.execute()` shell semantics (exit code `0` = pass).

**Security & trust invariant:** `chartbook run --check` validates only that referenced files exist
on disk without executing any code. Actually executing verifiers (`chartbook claims audit
--run-verifiers`) requires **`trust_of(project_dir) == "run"`** (never `"render"`), **always
refuses** when `untrusted_source()` is True, prompts interactively with the sanitized command list
when `_can_ask()` is True (matching `chartbook run`), and **never** executes verifiers declared in
remote `git`/`store`/`mode = "claims"` dependencies ({doc}`trust`).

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
   back to the **exact same upstream asset ID** (shared `Dataframe`, `Series`, or upstream `Claim`
   ID, reporting minimal shared ancestors / LCAs in diamond DAGs so transitive ancestors are not
   double-counted), surfacing objective provenance overlap to humans and AI agents without inventing
   heuristic discount weights. Flags upstream `mode = "claims"` claims lacking `provenance_path` as
   `unprovenanced`.
5. **Downstream blast-radius impact (`--impact <asset-ref>`):** given any dataframe, model, chart,
   or upstream claim, traverses reverse `derived_from`, chart/model `inputs`, `cb:` prose links, and
   `\cbcheck` references to print the exact set of downstream claims and documents that depend on it
   (using a `visited` set and depth cap `DEEPEST = 64`, since `cb:` links between notes/claims can
   form cycles). In a single pipeline, covers that pipeline and its `tex_files`; in a catalog,
   covers the cross-pipeline reverse graph.
6. **Verifier & license checks:** exit status of `verified_by` checks (when `--run-verifiers` is
   passed) and any expired upstream data licenses (reusing `check.parse_expiration()` over local
   manifests, stored snapshot indexes, and `provenance_path` stamps).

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
mode = "strict"   # "warn" or "strict" (matching manifest.py & Catalog.json)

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

- `kinds` filters by asset kind (`"claim"`, `"dataframe"`, `"chart"`, `"model"`, `"notebook"`,
  `"note"`, `"file"` — matching `(kind, name)`, never naive ID-string globbing since Dataframes
  omit the `dataframe/` prefix).
- `scope` matches strictly (`"definition"` requires a current `definition` review; `"value"`
  requires a current `value` review); all matching rules must pass.
- `match` checks exact key/value equality (or list membership, e.g., `role = ["ivv", "lead"]`) over
  the free-form fields of **current** (hash-matching) reviews.
- **A rule counts approvals (0.9.0).** A rule whose `match` names no `verdict` is met only by a
  current review whose verdict is a word known for an approval (`approved`, `accepted`, `passed`,
  `verified`, `signed off` and a few more): a rejection, a review with no verdict and a verdict in
  a word of the team's own met such a rule before, and a rejected claim passed its gate. A team that
  says `validated` names it in the rule, `match = { verdict = "validated" }`. So `verdict` is the one
  free-form key Core reads a meaning from, and `chartbook review add` asks for it with `--verdict`.
- **Which verdicts approve (0.9.0).** A verdict approves when it begins with a word of approval and
  nothing in it negates it (`not`, `no`, `never`, `wrong`, `incorrect`, `false`, `failed`, `rejected`,
  `errors`, `problems`, `mismatch`, `missing`, `withdrawn`, `cannot`, a word ending in `n't`) or qualifies it (`in principle`, `provisionally`,
  `conditionally`, `subject to`, `pending`, `with changes`, `changes requested`, `revise`, `but`, `except`, `partly`, `if`, `once`,
  `until`, `unless`, a question mark). What follows a colon, a dash or a comma, or stands in brackets,
  is a comment and is read by the same rule: `Approved: all good` and `approved (second pass)` count,
  `Approved: but fix the unit` and `approved - not the footnote` do not. What says that nothing is
  asked (`with no changes`, `no comments`) takes nothing back; `Verified: no. Errors in table 2` says no. In doubt, it is no approval. Before,
  only the words right after the approving word were read, so `approved in principle`, `checked and
  wrong` and `verified incorrect` met a rule, and `Approved: all good` did not. The audit and
  `chartbook review ls` say each verdict that begins as an approval and is not counted as one, once
  for each verdict and not for each asset, with the words that take it back. The rule is
  `chartbook.reviews.approves`; a site colours a verdict by the same patterns
  (`web/src/snapshotWords.ts`), and `web/test/verdict_cases.json` is one table of cases that the
  Python tests and the site's tests both read.
- Policy precedence reuses `cli.py`'s existing chain (`--policy` > pipeline `[policy]` > default
  catalog `[policy]`), and `manifest._resolve_policy()` + `Catalog.json` + `hubs.py` preserve
  `reviews` and `units` rules across both pipeline checks and store-only catalog builds.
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
  "id": "ftsfr/midterm_report:review/0a91f4c28e11b704",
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

- **Single-colon deterministic `Review.id`:** `<pipeline_id>:review/<16-hex>` (compatible with
  `refs.py`'s `rsplit(":", 1)` and `provenance._owner()` — no second colon!). The 16-hex digest is
  the prefix of `SHA-256` over canonical sorted JSON of `{"source_path": <posix-rel>, "asset":
  <canonical-asset-id>, "target_hash": <str>, "scope": <str>, "fields": <canonical-fields-UTC-Z>,
  "seq": <0-based-duplicate-index-within-file>}`. Appending new reviews or reordering unrelated
  entries never shifts existing `Review.id`s (zero `index.json` churn), and identical reviews within
  the same second never collide.
- `current` is computed at index-build time by comparing `target_hash` against the target asset's
  `content_hash` (for `scope = "value"`) or `spec_hash` (for `scope = "definition"`).
- All UTC datetimes in `fields` normalize to RFC 3339 `Z` format, and every rendered value in
  React/Sphinx passes through `hubs.kept_for_a_page()` / `stored.inert` to prevent injection from
  untrusted stores.

---

## 7. Extension seam: `chartbook.auditors` plugin group

*Decided 2026-12-07.* Following the exact same entry-point pattern as `chartbook.stores` and
`chartbook.backends` ({doc}`stores-and-backends` — `@functools.lru_cache`, `entry_points(group=...)`,
zero-arg class instantiation, clean `ValueError` listing installed auditors on miss), ChartBook
exposes an optional auditor plugin group:

```toml
# Third-party or experimental package pyproject.toml
[project.entry-points."chartbook.auditors"]
my_auditor = "my_pkg:MyClaimAuditor"
```

```python
@dataclass(frozen=True)
class AuditorFinding:
    code: str
    severity: Literal["error", "warning", "info"]
    asset: Optional[str]
    message: str
    details: dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class AuditorResult:
    auditor: str
    ok: bool
    summary: str
    findings: list[AuditorFinding] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)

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
        trusted: bool = False,
    ) -> AuditorResult: ...
```

- **Zero default-in opinionated scoring:** ChartBook `0.7.0` ships **no** built-in subjective
  probability engine; Layer 1 deterministic auditing is the default and only built-in auditor.
- **Opt-in execution & trust safety:** Auditors may **never** be declared in `chartbook.toml` (only
  via explicit CLI `--auditor <name> [--auditor-opt k=v]` or machine `settings.toml` `[auditors]`,
  validated in `config.py:_normalized`). Auto-enabled auditors from `settings.toml` are skipped with
  a warning on untrusted folders (`trust_of(project_dir) is None` or `untrusted_source()`), and
  `audit()` always receives a deep copy of the index plus `trusted: bool`.
- **Read-only guarantee:** Auditors never mutate manifests, claim data, lockfiles, or asset hashes.
- **Future pluggability:** Any future epistemic scoring plugin (Factor Graph / Subjective Logic), Bayesian meta-analysis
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
