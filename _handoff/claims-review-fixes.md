# Handoff: fixing the review of PR #320 (2026-12-09)

Branch `fix/claims-review` (off `design/claims` aef26c27). WORK IN PROGRESS: code edited, NOT
tested, no tests written yet. Merge into `design/claims` (PR #320) when done.

The independent review found 12 problems (no security escape). Status:

| # | Problem | Status |
|---|---|---|
| 1 | `$5 ... [$9.9B](#a)` read as inline math, hiding the link (crosslinks.py `_INLINE_MATH_RE`) | fixed: closing `$` may not be followed by a digit (pandoc's rule). Needs tests |
| 2 | non-number in a bounded value crashed checks (units.check_bounds); run.py swallowed every post-build exception | fixed both. Needs tests (`value = "n/a"` + probability; CSV `nan`; run with a bad cell must still fail on a mismatch) |
| 3 | check-tex `\input` resolved against the wrong folder, missing inputs skipped silently; `\cbcheck{5}` with one argument skipped | fixed in claims.py (main file's folder first; `TexCheckHit.problem` reported as a failure). Needs tests; check how a problem hit with line 0 prints, and that a generated input missing before a build is acceptable |
| 4 | whole-dependency review stays current when a new snapshot of the same commit is pinned | fixed: `snapshot` key written by `review add`, target `commit:<sha>@<snapshot>`; `pinned_snapshots()`. Needs tests |
| 5 | dependency whose key differs from its ID: its assets cannot be reviewed | fixed: `canonical_asset_id` names a dependency's asset by its `[dependencies]` key (as the lock does); whole-dependency review asset too. Needs tests, and a check that `index.build_index` matches |
| 6 | `review add` ignored `[project] reviews` | fixed: `_default_review_file`; and `review add` refuses a `--file` reviews are not read from (`_reviews_are_read_from`). Needs tests |
| 7 | value review of a dataframe/chart did not go stale when its definition changed | fixed: value reviews write `definition_hash`; `evaluate_review_freshness(..., definition_hash)`; Review.json has the field. Needs tests; docs (guide/reviews.md, cli.md example TOML) should show `definition_hash` |
| 8 | series bounds never checked on glob-path dataframes (check.py ~1831) | TODO |
| 9 | `[policy.units] require_units` ignores CSV (`table_path`) claims (audit.evaluate_review_policies) | TODO |
| 10 | old free-text units like `GBP/USD`, `USD/bbl` no longer load (units.parse_unit) | TODO: fall back to a label when the right side is not a time period, as configuration.md promises |
| 11 | verifier refusal says `chartbook trust --level run` (no such flag), audit.py:278 | TODO: say `chartbook trust` |
| 12 | `\cbcheck` with a missing argument skipped | fixed with 3 |

After: full suite (expect only test_code_of x2 and store gc second undo, which fail on main on the Mac),
changelog entries, docs build, push, merge into design/claims, watch PR #320 CI (6 Windows jobs).

## Other open work from that night
- PR #320 (design/claims -> main): CI was running; merge after the fixes above and a green CI.
- PR for `fix/catalog-trust` (security: a catalog folder skipped the trust gate). Full suite clean.
  Its independent review was stopped before it reported: run one, then merge.
- Not done: upgrade pass of 0.7.0 on scratch copies of ~10 local pipelines; React ipywidgets
  browser test. Both agents were stopped before reporting.
- Release: no version bump or tag without Jeremy's word.
