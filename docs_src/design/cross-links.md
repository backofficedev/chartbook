# Design: universal `cb:` cross-linking

```{note}
A design document specifying writer-agnostic `cb:<ref>` Markdown links across ChartBook prose,
inline numeric/date checking, and automatic backlinks ("Cited by") on pipeline and catalog sites.
Read {doc}`references`, {doc}`units-and-types`, and {doc}`claims` alongside this document. New to
the project? Start with {doc}`overview`.

Status: **decided 2026-12-07 for ChartBook 0.7.0 (Slice 1 & Slice 2 of {doc}`plan-0.7.0`).**
```

## 1. The problem

Until `0.7.0`, prose inside a ChartBook project (`docs_src/site/*.md`, `[notes]`, asset write-ups,
and Jupyter notebook Markdown cells) had no portable way to link to another asset:

- Hardcoded relative HTML paths break when a pipeline is rendered inside a multi-pipeline catalog
  or inside a versioned historical snapshot.
- Sphinx-only `{doc}` / `{ref}` roles do not work cleanly across the React writer (the new `0.7.0`
  default) and MkDocs, and never check whether the target asset still exists in `chartbook.toml`.
- There is no graph of which notes, site pages, notebooks, or claims cite a given dataframe, chart,
  model, or claim—so readers cannot see *"Cited by"* backlinks on an asset's page.

Making `cb:<ref>` a universal Markdown link scheme fixes all three at once, and doubles as the
inline verification syntax for claim values.

---

## 2. Syntax and rules

*Decided 2026-12-07.*

### 2.1 Mandatory `cb:` prefix for cross-asset links

Every cross-asset link in Markdown prose uses the `cb:` scheme followed by any valid ChartBook
reference ({doc}`references`) and an optional query string:

```markdown
Using [the FRED pull](cb:fred) and [Exhibit 24](cb:chart/recession_signals),
the 10-year yield rose [0.83 pp](cb:claim/real_yields#dgs10_yoy), consistent with
[the Fed curve peak](cb:ftsfr/fed_yield_curve:claim/peak_10y_yield#peak_yield).
```

Why the mandatory `cb:` prefix:
- **Zero ambiguity** with web URLs (`https://...`), relative files (`./appendix.md`), or Markdown
  heading anchors (`#methodology`).
- **Bare dataframe names stay natural:** `[FRED](cb:fred)` works without needing `dataframe/fred`,
  matching the reference grammar's default kind.
- **Valid standard Markdown:** any Markdown editor, GitHub preview, or MyST parser parses
  `[text](cb:...)` as a normal link AST node (no bespoke preprocessor syntax like `[[...]]`).

### 2.2 Local `#key` shorthand inside a claim's own `body`

Inside `[claims.<name>]`'s own `body` text, links to values in **that same claim** may omit
`cb:claim/<name>` and write just the fragment:

```toml
[claims.peak_10y_yield]
data_path = "./claims/data/peak_10y_yield.toml"
body = "The 10-year yield peaked at [4.98%](#peak_yield) on [October 19, 2023](#peak_date)."
```

- `#peak_yield` inside `[claims.peak_10y_yield] body` is strictly equivalent to
  `cb:claim/peak_10y_yield#peak_yield`.
- Inside `[notes]`, `docs_src/site/*.md`, asset `docs`, and notebooks, `#heading` remains an
  ordinary heading anchor and cross-asset links **always** use `cb:`.

### 2.3 Where `cb:` links are scanned, checked, and resolved

Every prose surface ChartBook owns:

| Surface | Local `#key` shorthand? | `cb:<ref>` resolved & checked? | Backlinks recorded? |
|---|---|---|---|
| `[claims.*]` `body` (and `body_path`) | Yes (own claim's keys) | Yes | Yes |
| `[notes.*]` Markdown files | No (`#` = heading) | Yes | Yes |
| `docs_src/site/*.md` (pipeline site pages) | No | Yes | Yes |
| Asset `docs` / `docs_path` (dataframes, charts, models, files, pipelines) | No | Yes | Yes |
| `[notebooks.*]` Markdown cells | No | Yes | Yes |

Code spans (`` `cb:foo` ``) and fenced code blocks are **ignored** (never treated as links).

---

## 3. Link query parameters (`?as=`, `?tol=`, `?scale=`)

`AssetRef` in `chartbook/refs.py` stays pure—it never parses query strings. When a Markdown link
target starts with `cb:` (or `#` inside a claim `body`), `chartbook.crosslinks` splits at the first
`?` into `(ref_text, query_dict)`, parses `ref_text` via `parse_asset_ref()`, and validates the
allowed query keys:

| Query parameter | Allowed on | Meaning |
|---|---|---|
| `as=<unit>` | Claim `#part` (numeric with declared unit) | Convert stored value to `<unit>` before checking ({doc}`units-and-types`). Hard error if stored value has no unit |
| `tol=<number>` | Claim `#part` (numeric) | Explicit absolute tolerance in display unit (required for approximate labels like `[~3%](#cpi?tol=0.25)`) |
| `scale=<number>` | Claim `#part` (untyped numeric only) | Explicit multiplicative factor on an untyped stored value. Refused when the stored value declares a canonical unit |

Any unknown query parameter (e.g. `?foo=bar`) raises a validation error (*refuse, do not guess*).

---

## 4. Label checking modes (when linking to a claim `#part`)

*Decided 2026-12-07.* When a link targets a claim data part (`#key`, `#key/subkey`, `#row/col`), the
visible link label falls into exactly one of **three** cases:

1. **Pure prose label (no digits, no date):**
   - Example: `[the peak yield](cb:claim/peak_10y_yield#peak_yield)`
   - **Check:** target claim and `#part` exist. Renders as a normal hyperlink (with hover tooltip
     showing the full-precision value and unit).
2. **Numeric or date literal (with optional unit/currency/sign/tilde):**
   - Examples: `[4.98%](#peak_yield)`, `[−34.1 bps](#alpha)`, `[$14.25B](#mkt_cap)`,
     `[14,200](#n_obs)`, `[October 2023](#peak_date)`, `[~3%](#cpi?tol=0.25)`
   - **Check:** target exists **and** value passes dimensional conversion + decimal-place rounding
     or date-granularity matching ({doc}`units-and-types`, Section 5).
   - **Formatting tolerance:** standard thousands commas (`14,200`), ASCII `-` or Unicode minus `−`
     (`U+2212`), leading `+`, and optional space before unit (`34.1 bps` or `34.1bps`) are accepted.
3. **Mixed digits and prose words (neither pure prose nor a clean literal):**
   - Example: `[rose 0.83 points](cb:claim/real_yields#dgs10_yoy)` or `[peak of 4.98%](#peak_yield)`
   - **Behavior:** **Loud validation error!** The error tells the author to put only the number
     inside the brackets (`rose [0.83 pp](cb:claim/real_yields#dgs10_yoy)`) or make the label pure
     prose (`[the 10-year yield rise](cb:claim/real_yields#dgs10_yoy)`).
   - **Why:** If mixed labels silently fell back to existence-only checking, a single stray word
     inside brackets would quietly turn off numeric fact-checking without anyone noticing.

Links targeting a **whole asset** (no `#part`, e.g. `[Exhibit 24](cb:chart/recession_signals)` or
`[the FRED dataset](cb:fred)`) accept any label and verify target existence only.

---

## 5. Resolution, validation, and security

### 5.1 Resolution rules
1. **Local reference (`cb:chart/x`, `cb:fred`, `cb:claim/c#k`):** resolves against the current
   pipeline's manifest (and committed claim payload for `#k`).
2. **Cross-pipeline reference (`cb:ftsfr/fed_yield_curve:claim/peak#peak_yield`):**
   - In a **pipeline build / `chartbook check`**: the named pipeline must be declared in
     `[dependencies]` (or resolvable via `chartbook.lock` / catalog during catalog builds). Checking
     a claim value reads the pinned claim payload from the store / lockfile (never reaching into an
     unpinned working directory!).
   - In a **catalog build**: resolves across all pipelines in the catalog at the appropriate snapshot
     version; links to an asset absent from the catalog render as plain styled text with a clear
     build warning (never broken `href="cb:..."` links).
3. **Unsupported forms:** `@rev` or registry prefixes in `cb:` links follow `chartbook/resolve.py`
   — refused loudly until unlocked.

### 5.2 `chartbook run --check` and post-build validation
- `chartbook run --check` (via `chartbook/check.py:check_crosslinks()` — distinct from the existing
  `check_links()` that validates `chartbook.links.toml`) validates every `cb:` link and local claim
  `#key` link across all five prose surfaces, and `chartbook run` invokes it after the build
  succeeds.
- Missing build outputs follow `chartbook run --check`'s existing `not_built` semantics:
  - Existence checks against manifest declarations **always run**.
  - Value checks against **git-committed** claim payloads **always run** (because claims are
    committed in git). Only checks against unbuilt local outputs are skipped.
- Errors report file path, exact 1-based line number (or claim ID), raw link, and actionable fix.

### 5.3 Writer rendering (React, Sphinx, MkDocs) & untrusted-store safety

- **React writer (0.7.0 default):**
  - **Never rewrite `cb:` links into raw `#/p/...` in Markdown** (`web/src/components/Myst.tsx`
    intercepts any `#`-prefixed URL as an in-page DOM anchor scroll, and double `#` collides with
    `createHashHistory()`).
  - Instead, `ReactWriter` emits a build-time resolved `cb_links` lookup map in `site.js`
    (mirroring `docs_links` / `page_links`), mapping each validated `cb:` href (and local `#key`
    within a claim body) to `{ to, params, search?, part?, tooltip? }` using React's real route
    segments (`REACT_SEGMENT`: `Dataframe` $\to$ `data`, `Chart` $\to$ `chart`, `Model` $\to$
    `model`, `File` $\to$ `file`, `Note` $\to$ `note`, `Claim` $\to$ `claim`; `Series` $\to$
    `/p/$pipe/data/$name?tab=columns&part=$col`; `site/<page>` $\to$
    `/p/$pipe?tab=page:<path>`).
  - `Myst.tsx` handles `cb:` links explicitly via TanStack `<Link>` + `search` (with
    scroll-to-element for `part`), and renders checked claim links with verified styling and a
    hover popover showing exact full-precision stored value, canonical unit (including `/period`),
    source claim ID, and short `content_hash`.
  - Slice 1 also adds first-class **`Note` pages** (`/p/$pipe/note/$name`) to `ReactWriter` and
    `web/` so `cb:note/<name>` resolves natively on the default React site.
- **Sphinx writer (`chartbook[sphinx]` extra):**
  - Because `myst_url_schemes = ["mailto", "http", "https"]` causes MyST-Parser to warn
    (`myst.xref_missing`) on relative `.html` Markdown links, `SphinxWriter` rewrites `cb:` links
    in Markdown to **relative source paths** (`.md` / `.ipynb` — extending `SphinxWriter.page_path`
    to cover `Note`, `Notebook`, `Series`, and `Claim`), using raw `<a href="relative.html#part">`
    only when targeting an HTML-only `#part` anchor.
  - All five prose paths in `sitefiles.py` / `writers/sphinx.py` are rewritten: asset write-ups &
    README, `[notes.*]`, `[notebooks.*]` Markdown cells, `site_dir/*.md`, and `index_toc.md`.
- **Untrusted store safety ({doc}`react-writer`, "Someone else's text"):**
  - `stored.inert_markdown(text, *, resolve_cb=...)` accepts an optional build-time callback
    resolving `cb:` hrefs strictly against the catalog's own trusted index (resolving local refs
    against the snapshot's owning `pipeline_id` and dropping unknown/unsafe targets to plain text).
    External links remain governed by `identity.web_link`.
  - When a catalog renders `cb:` links to store-only pipelines, `hubs.py` routes `Dataframe`/
    `Chart`/`Model`/`File`/`Claim` to their catalog hubs (`Series` to parent `Dataframe` hub),
    and `Note`/`Notebook` to the newest rendered snapshot site under `versions/` (or degrades to
    plain styled text with a warning if absent).

---

## 6. Backlinks ("Cited by") and `index.json`

Every build records resolved outgoing links and computes inverted backlinks inside `index.json`:

- Each asset record (`Dataframe`, `Series`, `Chart`, `Notebook`, `Note`, `Model`, `File`, `Claim`)
  and `Pipeline` record gains optional:
  - `links_out`: sorted list of resolved target asset IDs (including `#part` when present) referenced
    via `cb:` links from this record's prose.
  - `cited_by`: sorted list of source IDs (`<pipeline>:<kind>/<name>`, or
    `<pipeline>:site/<page>` for `docs_src/site/*.md`) that link to this asset (computed across the
    pipeline or across the whole catalog during a catalog build).
- Every asset page in the React and Sphinx writers renders a **"Cited by"** section whenever
  `cited_by` is non-empty, turning the entire catalog into a bidirectional navigable web.

---

## 7. Implementation seam & Not doing

- **Singular module:** `chartbook/crosslinks.py` owns Markdown link extraction, `cb:` + query
  parsing, label classification, value checking (via `chartbook/units.py`), writer URL/table
  resolution, and backlink inversion.
  - **MyST-accurate extraction:** uses `markdown-it-py` (kept in core dependencies) paired with:
    1. pre-masking `$...$`, `$$...$$`, and ```` ```{math} ```` blocks so math expressions like
       `$a[0](cb:foo)$` never produce false-positive links;
    2. recursively scanning backtick MyST directive fences (e.g. ```` ```{note} ````,
       `{admonition}`, `{tip}`, `{dropdown}`) whose directive is not a code block (reusing the
       `_CODE_DIRECTIVES` rule from `writers/react_nav.py`) so links inside MyST blocks are never
       silently skipped;
    3. span-level extraction/rewriting (extending `writers/react.py:link_spans()` to support
       inline links, reference-style links `[FRED][f]`, and autolinks `<cb:fred>`) for exact
       1-based line numbers and lossless source rewriting.
  - **Incremental invalidation:** `cited_by` is included in `provenance.digest` / incremental build
    salts so changing a `cb:` link in Pipeline B invalidates Pipeline A's "Cited by" page.
- **Not doing:**
  - No `[[wikilink]]` syntax — standard Markdown `[label](cb:...)` works in every editor and tool.
  - No auto-editing of Markdown files when a number changes (prose stays human-edited; checks fail
    loudly so humans re-verify surrounding wording).
  - No live external HTTP link checking (`https://...` links are left untouched).
