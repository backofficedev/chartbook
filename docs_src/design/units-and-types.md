# Design: dimensional units and types

```{note}
A design document specifying ChartBook's gradual dimensional unit and type system, shared across
dataframe series (`[dataframes.x.series.*]`) and claims (`[claims.*]`). Read {doc}`references` and
{doc}`claims` alongside this document. New to the project? Start with {doc}`overview`.

Status: **decided 2026-12-07 for ChartBook 0.7.0 (Slice 1 of {doc}`plan-0.7.0`).** Everything
marked *decided* was settled with the maintainer; implementation details marked *proposed* wait on
review during PR implementation.
```

## 1. The problem

Empirical research mixes unit conventions constantly across data providers:

- FRED stores 10-year Treasury yields (`DGS10`) in **percent** (`4.94` means `4.94%`).
- CRSP and Ken French store stock and factor returns as **decimals** (`-0.00341` means `-0.341%`, or
  `-34.1 bps`).
- Compustat reports balance-sheet values in **millions of USD** (`14250.0` means `$14.25B`), while
  macro series report GDP in **billions** or **trillions**.

Without declared units, automated prose checking hits a fatal trap: if an analyst writes
`[4.94%](#dgs10)` or `[−0.34%](#alpha)`, a tool that guesses `×100` whenever it sees `%` silently
explodes FRED's `4.94` into `494%`, while a tool that never scales refuses CRSP's `-0.00341`.

ChartBook's answer is **gradual dimensional typing ("TypeScript for technical prose")**:

1. **Completely optional.** Untyped numbers continue to work everywhere with scale `1` (zero
   friction for quick scripts and existing `0.6.0` manifests).
2. **One shared system.** The exact same canonical unit grammar attaches to dataframe columns
   (`[dataframes.x.series.*]`) and to claim payloads (`[claims.*]`).
3. **Exact conversions within a dimension; hard errors across dimensions.** Converting `decimal`
   $\leftrightarrow$ `pct` $\leftrightarrow$ `bps`, or `USD:M` $\leftrightarrow$ `USD:B`, happens
   automatically and deterministically. Comparing `USD:M` against `%`, or silently annualizing a
   monthly return, raises a loud error.
4. **Refuse, do not guess.** Never infer a stored unit from the magnitude of a number (`0.05` could
   be `5%` in decimal or `0.05%` = `5 bps` in percent).

---

## 2. Canonical unit grammar

*Decided 2026-12-07; tightened after multi-agent design review.* Every unit string parses in one
singular module (`chartbook.units`) into a frozen
`UnitSpec(canonical, dimension, scale_num, scale_den, currency, period, display, custom)` object,
where `scale = Fraction(scale_num, scale_den)` gives exact rational scaling (exact for both powers
of 10 and sexagesimal/calendar factors like `60` or `12`).

### 2.1 Built-in unit families (exact rational scaling)

| Family (dimension) | Canonical spelling | Accepted aliases (case-insensitive) | Exact scale relative to base | Notes |
|---|---|---|---|---|
| **Ratio / rate** (`ratio`) | `decimal` | `ratio` | `1` | Base unit for dimensionless ratios & returns |
| | `pct` | `%`, `percent`, `percentage` | `1/100` | Display defaults to `%` |
| | `pp` | `percentage point`, `percentage points` | `1/100` | Same `ratio` dimension and `1/100` scale as `pct`, preserving `display = "pp"` in tooltips/UI |
| | `bps` | `bp`, `basis point`, `basis points` | `1/10000` | Basis points ($100\text{ bps} = 1\text{ pct} = 0.01\text{ decimal}$) |
| **Count** (`count`) | `count` | `1` | `1` | Counts, observations, firms |
| | `count:k`, `count:M`, `count:B` | — | `10^3`, `10^6`, `10^9` | Scaled counts |
| **Currency** (`currency:<ISO>`) | `USD`, `EUR`, `GBP`, `JPY`, … | Any 3-letter ISO 4217 uppercase code | `1` | Distinct dimension per currency code: `USD` and `EUR` **never** convert to each other |
| | `<ISO>:k`, `<ISO>:M`, `<ISO>:B`, `<ISO>:T` | — | `10^3`, `10^6`, `10^9`, `10^12` | Exact base-10 scaling within the same currency (`USD:M` $\leftrightarrow$ `USD:B`) |
| **Energy** (`energy`) | `Wh`, `kWh`, `MWh`, `GWh`, `TWh` | — | `1`, `10^3`, `10^6`, `10^9`, `10^12` | Common in macro/climate/commodity work |
| **Volume (oil/gas)** (`oil_volume`) | `bbl`, `bbl:k`, `bbl:M`, `bbl:B` | `kbbl` $\to$ `bbl:k`, `MMbbl` $\to$ `bbl:M` | `1`, `10^3`, `10^6`, `10^9` | Bare `Mbbl` is **refused** with `UnitError` pointing to `bbl:k` or `bbl:M` (Roman `M` = $10^3$ in oil data vs. SI `M` = $10^6$ — refuse, do not guess) |
| **Time duration (exact)** (`duration`) | `sec`, `min`, `hr`, `day`, `wk` | `s`, `h`, `d`, `days` | `1`, `60`, `3600`, `86400`, `604800` | Exact conversions within `{sec, min, hr, day, wk}` |
| **Time duration (calendar)** (`duration_calendar`) | `mo`, `qtr`, `yr` | `month`, `months`, `quarter`, `quarters`, `year`, `years` | `1`, `3`, `12` | Separate dimension from `duration`: `mo`/`qtr`/`yr` **never** convert silently to `day` (no 30/360 vs. 365.25 guessing) |
| **Statistics** (`stat`) | `stat` | `t_stat`, `z_stat`, `f_stat` | `1` | Test statistics; does **not** convert to `pct` or `bps` |

Colon scale suffixes (`<base>:k`, `<base>:M`, `<base>:B`, `<base>:T`) are canonical everywhere
(`USD:M`, `bbl:M`, `count:k`) so `M` unambiguously means $10^6$.

### 2.2 Per-period denominators (`/period`)

Any unit above may carry a single per-period denominator:

```text
<numerator>[/<period>]
period = "sec" | "min" | "hr" | "day" | "wk" | "mo" | "qtr" | "yr"
```

Examples: `pct/mo`, `bps/mo`, `decimal/yr`, `USD:B/yr`, `USD:M/qtr`, `count/day`.

**Rules for per-period units:**
1. **Same period converts freely:** `decimal/mo` $\leftrightarrow$ `pct/mo` $\leftrightarrow$
   `bps/mo`, and `USD:M/yr` $\leftrightarrow$ `USD:B/yr`.
2. **Different periods NEVER convert silently:** converting `pct/mo` to `pct/yr` is **refused**
   with an error explaining why (simple `×12` vs. geometric $(1 + r)^{12} - 1$ vs. trading-day
   annualization is a domain modeling choice, never a pure unit conversion). Write the annualized
   value explicitly in your analysis script.
3. **Display shorthand in prose vs. explicit `?as=`:** When a stored value has unit `pct/mo` and
   prose writes `[−0.34%](#S1B1/alpha)` (no `/mo` inside the link brackets because the surrounding
   sentence says *"monthly alpha of [−0.34%](#S1B1/alpha)"*), matching the **numerator dimension**
   (`ratio`) succeeds—**provided** the link does not specify a *conflicting* period
   (`[−0.34%/yr](#S1B1/alpha)` is a hard error). However, `?as=` on a per-period value **always
   requires the explicit matching period** (`?as=bps/mo`; `?as=bps` without `/mo` is refused), and
   tooltips / fact-checker appendices always show the full stored period.

### 2.3 Custom / display-only units

Real pipelines have specialized units (`"index (2015=100)"`, `"tons CO2e"`, `"points"`). Any unit
string that does not match a built-in canonical family is accepted as a **custom display-only unit**
(`custom = True`):

- It is stored verbatim in `index.json` and shown on site pages.
- Exact string equality (case-insensitive, trimmed) matches at scale `1`.
- Any conversion attempt (`?as=<other>`) fails loudly (`UnitError: cannot convert custom unit …`).
- Existing `[dataframes.x.series.y] units = "Percent"` from `0.6.0` manifests parses seamlessly as
  canonical `pct` (via the case-insensitive alias `percent`), while free-text strings like
  `"Index 1982-84=100"` degrade cleanly to custom display-only units without breaking any existing
  manifest!

---

## 3. Optional domain bounds & statistical estimate metadata

*Decided 2026-12-07.* Beyond dimensional units, a series or claim value may optionally declare
domain bounds validated by `chartbook run --check` (and post-build validation in `chartbook run`):

| Bound | Meaning | Valid values |
|---|---|---|
| `bounds = "probability"` | Value must lie in $[0, 1]$ (in base `decimal` dimension; i.e. $[0, 100]$ if `unit = "pct"`) | Requires `ratio` dimension or untyped (refused on `USD`, `stat`, etc. at manifest load) |
| `bounds = "correlation"` | Value must lie in $[-1, 1]$ | Requires `ratio` dimension or untyped (refused on `USD`, `stat`, etc. at manifest load) |
| `bounds = "nonnegative"` | Value must satisfy $x \ge 0$ | Works with any numeric unit |
| `range = { min = lo, max = hi }` | Value must satisfy $\text{lo} \le x \le \text{hi}$ in the value's declared unit | TOML inline table: either `min` or `max` (or both) with finite numeric values; open-ended bounds omit the unused key (never invalid TOML `null` or JSON-breaking `±inf`) |

**Nulls, `NaN`, and `±Inf`:**
- In dataframe columns, Polars/Arrow **`null` (missing) observations are skipped** during bounds
  checking (so staggered FRED time series do not fail spuriously).
- IEEE `NaN` and `±Inf` **always fail** a declared bound check (and warn on claim payloads).

### Statistical estimate subfields (on claim values)

A typed claim scalar in TOML may carry standard statistical metadata co-located in the same inline
table ({doc}`claims`):

```toml
alpha = { value = -0.00341, unit = "decimal", se = 0.00142, p_value = 0.016, n = 348 }
```

- `se` and `ci = [lo, hi]` automatically **inherit `alpha`'s `unit`** (`decimal` here), so
  `[0.14%](#alpha/se)` converts `-0.00142` $\to$ `0.142%` using the exact same dimensional rule!
- `p_value` is implicitly checked as a `probability` in $[0, 1]$.
- `n` is implicitly checked as a non-negative integer (`count`).

---

## 4. Where units are declared

### 4.1 On dataframe series (`[dataframes.x.series.y]`)

```toml
[dataframes.treasury_rates.series.dgs10]
column = "DGS10"
name = "10-Year Treasury Constant Maturity"
unit = "pct"                 # canonical (legacy `units = "Percent"` continues to work as an alias)
bounds = "nonnegative"
frequency = "Daily"
```

*Compatibility note:* `[dataframes.x.series.y]` already permits `units` in `0.6.0` manifests.
`0.7.0` accepts both `unit` (preferred, singular, matching claim values) and `units` (legacy alias;
declaring both on the same series is a manifest validation error). ChartBook does **not** enforce
dimensional unit parsing on `[charts.*] units` (dual-axis charts legitimately hold free-text labels
like `"Billions of Dollars / Percent"`). During `chartbook run --check`, dataframe column bounds
are checked only when the dataframe output is built (skipped for `not_built` outputs) and respect
the same `size_threshold` guard as data glimpses so multi-gigabyte tables are never scanned
unexpectedly.

### 4.2 On claims (`[claims.x]`)

Co-located right next to the values in TOML (`data_path` or inline `values`), or per column on keyed
CSVs (`table_path`):

```toml
# In TOML claim data (claims/data/ff3.toml)
alpha = { value = -0.00341, unit = "decimal/mo", se = 0.00142 }
irf   = { values = [0.0, -0.12, -0.34], unit = "pct" }
yield_curve = { unit = "pct", values = { "2y" = 4.55, "10y" = 4.94 } }
```

```toml
# In chartbook.toml for a plain keyed CSV claim
[claims.table6_ff3]
table_path = "./claims/data/table6_ff3.csv"
key_col    = "portfolio"
units      = { alpha = "pct/mo", t_alpha = "stat", r2 = "decimal" }
```

See {doc}`claims` for the full payload grammar.

---

## 5. Dimensional conversion, precision, and tolerance rules

*Decided 2026-12-07.* These rules govern every inline prose check (`[label](#key)` /
`[label](cb:claim/x#key)`), `\cbcheck{val}{ref}`, and Python `.as_unit(...)`.

### 5.1 Resolving the target display unit

Given a stored numeric value $v_{\text{stored}}$ (with optional `stored_unit`) and a prose display
token (plus optional link query `?as=<unit>`, `?scale=<number>`, `?tol=<number>`):

1. **Both `stored_unit` and an explicit display unit exist** (either parsed from the label like
   `%`, `pp`, `bps`, `$...B`, `€...M`, `MWh`, or given via `?as=<unit>`):
   - If `?as=` AND a unit symbol in the label are both present, they must agree (otherwise error).
   - Check that `stored_unit` and `display_unit` share the same dimension (and compatible period).
     If not $\implies$ **hard `UnitError`**.
   - Compute exact converted value using Python `fractions.Fraction` (converting stored floats via
     `Fraction(Decimal(str(v_stored)))`, **never** raw `Decimal(float)`!) so both base-10 and
     non-decimal (`1/60`, `1/12`) conversions suffer zero floating-point drift before rounding:
     $$v_{\text{expected}} = v_{\text{stored}} \times \frac{\text{scale}(\text{stored})}{\text{scale}(\text{display})}$$
   - **Prose currency & sign rules:**
     - Currency prefixes: `$` $\to$ `USD`, `€` $\to$ `EUR`, `£` $\to$ `GBP` (bare `¥` is **refused**
       as ambiguous between `JPY` and `CNY` — write `JPY`/`CNY`). Scale suffixes accept `k`/`K`,
       `M`, `B`, `T` (e.g. `$14.25B`, `€500M`).
     - Both `-$1.2B` / `−$1.2B` and `$-1.2B` / `$−1.2B` are accepted.
     - **Accounting parentheses `($1.2B)` are refused** with a clear message (*"use `-$1.2B` instead
       of accounting parentheses"*) so standard errors written `[(0.14%)](#alpha/se)` are never
       silently negated!
   - Examples:
     - `dgs10 = { value = 4.9412, unit = "pct" }` vs. `[4.94%](#dgs10)` $\to$ $4.9412 \times 10^{0} = 4.9412$ $\to$ **PASS**.
     - `alpha = { value = -0.00341, unit = "decimal" }` vs. `[−0.34%](#alpha)` $\to$ $-0.00341 \times 10^{2} = -0.341$ $\to$ **PASS**.
     - `alpha = { value = -0.00341, unit = "decimal" }` vs. `[−34.1](#alpha?as=bps) bps` $\to$ $-0.00341 \times 10^{4} = -34.1$ $\to$ **PASS**.
     - `mkt_cap = { value = 14250.0, unit = "USD:M" }` vs. `[$14.25B](#mkt_cap)` $\to$ $14250.0 \times 10^{-3} = 14.25$ $\to$ **PASS**.
     - `mkt_cap = { value = 14250.0, unit = "USD:M" }` vs. `[14.25%](#mkt_cap)` $\to$ **`UnitError` (dimension mismatch: `currency:USD` vs. `ratio`)**.
2. **`stored_unit` is declared, label is bare number with no `?as=`** (e.g., `dgs10 = { value = 4.9412, unit = "pct" }` and prose writes `[4.94](#dgs10) percent`):
   - Treated as scale `1` in the stored unit ($v_{\text{expected}} = v_{\text{stored}}$). No silent
     scaling.
3. **`stored_unit` is NOT declared (untyped value):**
   - If `?as=<unit>` is given $\implies$ **hard `UnitError`** (*"cannot convert with `?as=bps` because
     `#alpha` has no declared unit; add `unit = ...` or use `?scale=`"*).
   - If the label carries a unit symbol like `%` or `$...B` on an untyped number:
     - *Decided behavior:* strip decorative symbols and compare at scale `1` unless `?scale=<k>` is
       supplied (so existing untyped claims like `peak_pct = 4.98` with `[4.98%](#peak_pct)` work
       naturally at scale `1`, while never silently multiplying by `100`!).
     - If the user wants explicit arithmetic scaling on an untyped value, `?scale=100` multiplies
       $v_{\text{expected}} = v_{\text{stored}} \times 100$. (`?scale=` is refused when a canonical
       unit *is* declared, guiding the user to `?as=` instead.)

### 5.2 Default decimal-place rounding & explicit `?tol=`

Let the written number in prose have $d \ge 0$ digits after the decimal point (e.g., `3` $\to d=0$;
`3.0` $\to d=1$; `4.94` $\to d=2$; commas like `14,200` and Unicode minus `−` (`U+2212`) are
normalized; leading `+` is accepted; leading `~` or `≈` is permitted only with explicit `?tol=`).

- **Default rule (no `?tol=`):**
  Let $\epsilon = \frac{1}{2} \cdot 10^{-d}$. Using exact `Decimal` arithmetic:
  - Inside, or exactly half way: $|v_{\text{written}} - v_{\text{expected}}| \le \epsilon \implies$ **PASS**.
    At an exact half either neighbour passes, since each is one that a program prints: `2.675` is
    `2.68` by hand, in Excel and by `ROUND_HALF_UP`, and `2.67` from Python's `round()` and
    `f"{x:.2f}"`, from R, Stata and C, which round the binary number that is a hair under it.
    (Until 0.9.0 only the half-up and the half-to-even neighbour passed, which refused what Python
    prints of `2.675` and of `0.155`.) A written zero never gains a minus (`-0.0` is
    refused for `0.03`) and may drop one (`0.0` and `-0.0` both pass for `-0.04`).
  - Outside: **FAIL**, printing stored value, stored unit, converted value, written value, and exact
    difference.
- **Explicit tolerance (`?tol=<t>`):**
  Passes iff $|v_{\text{written}} - v_{\text{expected}}| \le t$ (in the display unit). Example:
  `[~3%](#cpi_yoy?tol=0.25)` passes for any value in `[2.75%, 3.25%]`.

### 5.3 Date granularity matching

When the stored value is a TOML date/datetime or ISO-8601 date string (e.g., `2026-10-30`):

| Prose format | Granularity checked | Passes against `2026-10-30`? |
|---|---|---|
| `2026-10-30`, `October 30, 2026`, `Oct 30, 2026`, `30 Oct 2026` | Year + Month + Day | Yes |
| `2026-10`, `October 2026`, `Oct 2026` | Year + Month | Yes |
| `2026 Q4`, `Q4 2026` | Year + Quarter | Yes |
| `2026` | Year | Yes |
| `September 2026` | Year + Month | **No** (month mismatch) |

*Proposed:* Ambiguous slash dates (`04/05/2026` — April 5 vs. May 4) are **refused** with a clear
message asking for ISO (`2026-04-05`) or named months (`April 5, 2026`). Refuse, do not guess.

---

## 6. In the index & codebase

### 6.1 Singular module: `chartbook/units.py`

Following rule 5 (*some things are singular*), one module owns all unit parsing, conversion, and
comparison:

- `parse_unit(text: str) -> UnitSpec`
- `convert(value: Decimal, from_unit: UnitSpec, to_unit: UnitSpec) -> Decimal`
- `check_bounds(value: Decimal, unit: Optional[UnitSpec], bounds: ..., range_: ...) -> Optional[str]`
- `parse_prose_value(label: str) -> ParsedLabel` (distinguishes pure prose, numeric+optional unit,
  date, or invalid mixed digits+words)
- `check_prose_match(stored, written, query) -> MatchResult`
- `UnitError(ValueError)` (dimension mismatch, period mismatch, missing unit on `?as=`)

### 6.2 `index.json` representation

- **`Series` record:** gains optional normalized `unit` (`"pct"`) and `unit_spec` (structured object
  `{ "canonical": "pct", "dimension": "ratio", "scale_num": 1, "scale_den": 100, "currency": null, "period": null, "display": "%", "custom": false }`)
  plus optional `bounds` / `range` (`{"min": ..., "max": ...}`, serialized with strict
  `allow_nan=False` JSON numbers). Existing `units` field remains for backward compatibility with
  `0.6.0` consumers.
- **`Claim` record:** each typed entry in `values` carries its canonical `unit` string (and optional
  `bounds`/`range`), while `units` maps column names for CSV-backed claims ({doc}`claims`).

---

## 7. Not doing

- **No FX or price-level conversion.** `USD` never converts to `EUR`, and nominal dollars never
  auto-deflate to real dollars. Exchange rates and deflators are empirical data, not fixed constants.
- **No silent time-period compounding.** `pct/mo` never converts silently to `pct/yr`.
- **No symbolic dimensional algebra engine** (no `pint` dependency, no compound physics expressions
  like `kg*m^2/s^3`). Built-in families cover economics, finance, macro, energy, and counts with
  exact `Decimal` base-10 arithmetic; anything else is a clean custom display-only unit.
- **No guessing units from magnitudes.** Untyped numbers stay untyped until declared.
