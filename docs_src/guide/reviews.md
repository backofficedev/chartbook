# Reviews and Audits

Someone checked a claim's numbers. A coauthor approved the method. A fact-checking agent went
over the prose. A **review** records each of these in git, tied to the exact version of the
asset it looked at, so a sign-off goes stale on its own when the asset changes.

Reviews work on any asset: claims ({doc}`claims`), tables ({doc}`tables`), dataframes, charts,
models, notebooks, notes and files.

## Record a review

```console
$ chartbook review add claim/peak_10y --set reviewer=jeremy --set reviewer_type=human --set verdict=approved
Added value review acme/rates:review/75e0ed6b8057911d for acme/rates:claim/peak_10y (sha256:a7a95cdfe129…) in ./reviews/peak_10y.toml
```

That appends to a TOML file you commit:

```toml
[[review]]
asset = "claim/peak_10y"
target_hash = "sha256:a7a95cdfe1296c963c8abac8bb50f03b0d86dc68ebd5f15b6d9daa0689928e94"
scope = "value"
spec_hash = "sha256:aab7dda1c0e4f7a2b9d3c5e8f1a4b7c0d3e6f9a2b5c8d1e4f7a0b3c6d9e2f5a8"
reviewer = "jeremy"
reviewer_type = "human"
verdict = "approved"
reviewed_at = "2026-12-08T22:00:37Z"
```

Only `asset`, `target_hash`, `scope` and `spec_hash` mean anything to ChartBook. A value
review records the definition it saw in `spec_hash`, so it goes stale when the definition
changes too (a column's unit, the claim's text, the asset's write-up), not only the data; one written without it is of
the data alone. Every other field is yours:
`reviewer`, `role`, `verdict`, `ticket`, `notes`, an agent's model name. `--set-toml score=95`
adds a field with a TOML type. You can also write the entries by hand; `asset` names its kind
(`claim/peak_10y`, `dataframe/yields`). A review recorded by a development version before 0.7.0
(its file says `definition_hash` where 0.7.0 writes `spec_hash`) is stale: 0.7.0 hashes claims and
tables anew, so no hash it recorded matches. `chartbook audit` says so; record it again with
`chartbook review add`.

Reviews are never deleted. A file is only appended to, so the history of who looked at what stays
in git. Reviews live outside the asset, so recording one never changes the asset's hash.

**Where they go.** `./reviews/<asset>.toml` by default, `--file` to choose. ChartBook reads
every `./reviews/*.toml`, or the files `[project] reviews` names; with that set, `review add`
writes `<asset>.toml` in the folder the first pattern names (`reviews = ["./audit/*.toml"]` gives
`./audit/<asset>.toml`), or to the one file a pattern names, and refuses a `--file` the setting
does not name, since a review there would not be read.
One file per team or per month keeps two reviewers out of each other's merge conflicts.
Review files left in `./claims/reviews/`, where development versions before 0.7.0 kept them, are
not read: `chartbook run --check` and `chartbook audit` warn of them and give the line that moves
them (`git mv claims/reviews/*.toml reviews/`).

## Value or definition

A review vouches for one of two things:

| `--scope` | Vouches for | Goes stale when |
|---|---|---|
| `value` (default) | these exact numbers | the data changes, or the definition does (its write-up included) |
| `definition` | the method: the claim's text, lineage, units and checks | the definition changes; a data refresh leaves it current |

A coauthor who approved the method once records a `definition` review, and it survives every
monthly refresh. Clearing this month's numbers for publication is a `value` review.

## Audit

`chartbook audit` reports, for each claim and table: whether its linked numbers match, which
reviews are current, and everything upstream of it.

```console
$ chartbook audit
acme/rates:claim/peak_10y  (spec: aab7dda1…  val: a7a95cdf…)
  Inline checks:  OK
  Reviews:        2 current  def: jeremy  val: factcheck-agent
  Upstream cone:  1 dataframe
    ✓ acme/rates:yields
  Licenses:       OK (0 expired)
```

After the data is refreshed, the value review goes stale and the definition review holds:

```console
$ chartbook audit
acme/rates:claim/peak_10y  (spec: aab7dda1…  val: 6b7c7d54…)
  Inline checks:  FAILED (1 issue(s))
    ! line 1: [4.98%](#peak): Value mismatch: prose wrote '4.98%', expected 5.02 pct (exact 5.0213 pct, stored 5.0213 pct).
  Reviews:        1 current  def: jeremy  val: STALE (value refreshed since last value review)
  Upstream cone:  1 dataframe
    ✓ acme/rates:yields
  Licenses:       OK (0 expired)
```

The audit also reports:

- **Open holes:** a claim with no current review, here or upstream.
- **Shared sources:** two claims in the cone that trace back to the same dataset, so they are not
  independent evidence.
- **Unprovenanced** claims from a `mode = "results"` dependency that say nothing of what they
  were made from (no `depends_on`).
- **Expired licenses** on any data in the cone.

`chartbook audit claim/peak_10y` audits one asset and what it rests on; the target names its
kind, and may be any kind (`table/table6`, `dataframe/yields`). `--impact dataframe/yields` turns
it around: everything downstream of `yields`, which is what to re-check before you change it.
`--json` gives the same report to a script or an agent. `chartbook claims audit` is the same
audit over claims alone.

## Require reviews

A policy says which reviews a claim needs. The rules match the free-form fields of current
reviews:

```toml
[[policy.reviews]]
kinds = ["claim"]
scope = "value"
min_count = 1
match = { reviewer_type = "human", verdict = "approved" }
label = "A person approved the current numbers"
```

```console
$ chartbook audit --check
...
Policy: 1 finding(s)
  [error] acme/rates:claim/peak_10y: A person approved the current numbers: requires >= 1 current value review(s) matching reviewer_type='human', verdict='approved', found 0.
```

`match` checks for equal values; a list (`role = ["ivv", "lead"]`) accepts any of its entries.
A value of one TOML type matches only that type: `true` is not `1`, and a date
(`reviewed_on = 2026-12-08`) matches the date a review records.
`min_count` counts reviewers, by the `reviewer` field: two reviews by `jeremy` are one toward
`min_count = 2`. A review with no `reviewer` counts on its own.
Because `reviewer_type` is just a field, an agent's `reviewer_type = "ai"` review is recorded and
shown without counting toward a rule that asks for a person.

A rule is a requirement: `chartbook run --check` and `chartbook audit --check` exit 1 on
any finding, which is the form for CI. A rule asks for nothing else; the fields a pipeline must
fill in are a separate list ({ref}`[policy] <config-policy>`).

`[policy.units] require_units = true` makes the same checks flag numeric claim and table values
and declared series with no unit; a list, `require_units = ["claims", "tables"]`, picks which.

## Claims from a dependency

A rule covers the assets your pipeline cites from its dependencies too: every one that
`chartbook.lock` pins. Who may vouch for them is your organization's call, and the policy says
which of three ways it takes.

**Review each one yourself.** Record a review here of the dependency's asset, as of your own:

```console
$ chartbook review add acme/rates:claim/peak_10y --scope definition --set reviewer=jeremy --set reviewer_type=human --set verdict=approved
```

This is the default (`reviews = "own"`): only reviews in this repository count.

**Adopt the dependency's reviews.** When you trust the people who review the other pipeline, let
its reviews count:

```toml
[policy.dependencies]
reviews = "adopt"
```

The reviews are read at the commit `chartbook.lock` pins: from the dependency's repository for a
`git` or `path` dependency (no checkout, no build), from its pinned snapshot for one in the store.
Each is judged against the pinned asset, so a review of an older version is stale. Only a
dependency's reviews of its own assets are adopted.

**Vouch for the whole dependency.** Name the dependency instead of an asset:

```console
$ chartbook review add acme/rates --set reviewer=desk --set reviewer_type=human --set verdict=approved
Added review acme/report:review/3c1f… of all of acme/rates at 4f2a91c, the commit chartbook.lock pins, in ./reviews/rates.toml
```

```toml
[[review]]
pipeline = "acme/rates"
commit = "4f2a91c0d3e5b7a9c1e3f5a7b9d1c3e5f7a9b1d3"
snapshot = "2026-12-08T21:14:03.512000Z"
reviewer = "desk"
reviewer_type = "human"
verdict = "approved"
```

It vouches for every asset of `acme/rates` at that commit, definitions and values, and meets any
rule its other fields match. Where `chartbook.lock` pins a snapshot, `snapshot` says
which one: a new snapshot of the same commit, its data built again, is another version. A
review written by hand without `snapshot` vouches for no snapshot, and is stale while the pin is one;
`chartbook audit` says why, and `review add` writes the field.
`chartbook pin --update` moves the pin, and the review goes stale
until someone records a new one. It counts under either `reviews` setting.

## Automated checks: `verified_by`

A claim can name tests that back it:

```toml
[claims.credit_spreads]
body = "IG spreads widened [21.2 bps](#ig_chg)."
data_path = "./claims/data/credit_spreads.toml"
verified_by = [
    { tool = "pytest", target = "tests/test_credit_spreads.py::test_spread_bounds" },
    { tool = "command", run = "Rscript tests/check_spreads.R" },
]
```

Any kind of asset takes `verified_by`. `chartbook run --check` only checks that the files exist.
`chartbook audit --run-verifiers`
runs them, and only in a folder trusted to run code ({doc}`../reference/cli`, `chartbook trust`).
Checks a dependency declares are never run. `{ tool = "lean", file = ..., theorem = ... }` checks
a Lean proof and fails on one that uses `sorry`.

## Auditors of your own

A package can add an auditor under the `chartbook.auditors` entry point. Run it with
`chartbook audit --auditor NAME`, or turn it on for your machine in
`~/.chartbook/settings.toml`:

```toml
[auditors]
enabled = ["my_auditor"]
```

An auditor reads the index and reports findings; it never changes a file. It cannot be turned on
from `chartbook.toml`, so cloning a repository never runs one.
