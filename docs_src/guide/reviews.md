# Reviews and Audits

Someone checked a claim's numbers. A coauthor approved the method. A fact-checking agent went
over the prose. A **review** records each of these in git, tied to the exact version of the
asset it looked at, so a sign-off goes stale on its own when the asset changes.

Reviews work on any asset: claims ({doc}`claims`), dataframes, charts, models, notebooks, notes and
files.

## Record a review

```console
$ chartbook review add claim/peak_10y --set reviewer=jeremy --set reviewer_type=human --set verdict=approved
Added value review acme/rates:review/75e0ed6b8057911d for acme/rates:claim/peak_10y (sha256:a7a95cdfe129…) in ./claims/reviews/peak_10y.toml
```

That appends to a TOML file you commit:

```toml
[[review]]
asset = "claim/peak_10y"
target_hash = "sha256:a7a95cdfe1296c963c8abac8bb50f03b0d86dc68ebd5f15b6d9daa0689928e94"
scope = "value"
reviewer = "jeremy"
reviewer_type = "human"
verdict = "approved"
reviewed_at = "2026-12-08T22:00:37Z"
```

Only `asset`, `target_hash` and `scope` mean anything to ChartBook. Every other field is yours:
`reviewer`, `role`, `verdict`, `ticket`, `notes`, an agent's model name. `--set-toml score=95`
adds a field with a TOML type. You can also write the entries by hand.

Reviews are never deleted. A file is only appended to, so the history of who looked at what stays
in git. Reviews live outside the asset, so recording one never changes the asset's hash.

**Where they go.** `./claims/reviews/<asset>.toml` by default, `--file` to choose. ChartBook reads
every `./claims/reviews/*.toml`, or the files `[project] reviews = ["./reviews/*.toml"]` names.
One file per team or per month keeps two reviewers out of each other's merge conflicts.

## Value or definition

A review vouches for one of two things:

| `--scope` | Vouches for | Goes stale when |
|---|---|---|
| `value` (default) | these exact numbers | the data changes, or the definition does |
| `definition` | the method: the claim's text, lineage, units and checks | the definition changes; a data refresh leaves it current |

A coauthor who approved the method once records a `definition` review, and it survives every
monthly refresh. Clearing this month's numbers for publication is a `value` review.

## Audit

`chartbook claims audit` reports, for each claim: whether its linked numbers match, which reviews
are current, and everything upstream of it.

```console
$ chartbook claims audit
acme/rates:claim/peak_10y  (spec: aab7dda1…  val: a7a95cdf…)
  Inline checks:  OK
  Reviews:        2 current  def: jeremy  val: factcheck-agent
  Upstream cone:  1 dataframe
    ✓ acme/rates:yields
  Licenses:       OK (0 expired)
```

After the data is refreshed, the value review goes stale and the definition review holds:

```console
$ chartbook claims audit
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
- **Unprovenanced** claims from a `mode = "claims"` dependency that commit no `provenance_path`
  record of the data they came from.
- **Expired licenses** on any data in the cone.

`chartbook claims audit claim/peak_10y` audits one claim and what it rests on.
`--impact yields` turns it around: every claim and document downstream of `yields`, which is what
to re-check before you change it. `--json` gives the same report to a script or an agent.

```{note}
For now the audit reads the reviews of your own pipeline only. A claim from a dependency shows as
an open hole even when its own repository holds a current review of it.
```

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
$ chartbook claims audit --check
...
Policy (warn): 1 finding(s)
  [warning] acme/rates:claim/peak_10y: A person approved the current numbers: requires >= 1 current value review(s) matching reviewer_type='human', verdict='approved', found 0.
```

`match` checks for equal values; a list (`role = ["ivv", "lead"]`) accepts any of its entries.
Because `reviewer_type` is just a field, an agent's `reviewer_type = "ai"` review is recorded and
shown without counting toward a rule that asks for a person.

With `[policy] mode = "warn"` (the default) findings are warnings. With `mode = "strict"`,
`chartbook claims audit --check` exits 1 on any of them, which is the form for CI.

```{important}
A `[policy]` table of any kind, review rules included, makes ChartBook's recommended fields
(`maintainer`, `sources`, and so on) required for that pipeline, as described in
{ref}`[policy] <config-policy>`. Add `[policy.required]` lists if you want fewer.
```

`[policy.units] require_units = true` makes the audit flag numeric claim values and declared
series with no unit.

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

`chartbook run --check` only checks that the files exist. `chartbook claims audit --run-verifiers`
runs them, and only in a folder trusted to run code ({doc}`../reference/cli`, `chartbook trust`).
Checks a dependency declares are never run. `{ tool = "lean", file = ..., theorem = ... }` checks
a Lean proof and fails on one that uses `sorry`.

## Auditors of your own

A package can add an auditor under the `chartbook.auditors` entry point. Run it with
`chartbook claims audit --auditor NAME`, or turn it on for your machine in
`~/.chartbook/settings.toml`:

```toml
[auditors]
enabled = ["my_auditor"]
```

An auditor reads the index and reports findings; it never changes a file. It cannot be turned on
from `chartbook.toml`, so cloning a repository never runs one.
