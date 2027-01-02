# Let Your Agent Use It

> "My agent writes good analysis code, but it guesses file paths and rebuilds data my team already cleaned."

One command teaches your coding agent how to discover and reuse your catalog instead of guessing paths or duplicating work. You review its work in git as a `chartbook.lock` diff.

```{raw} html
<div class="cb-video-wrap">
  <video loop muted playsinline controls preload="none" poster="../_static/tapes/agent-poster.png" aria-label="Terminal recording: an agent querying chartbook ls --json, get-docs, add, and lineage">
    <source src="../_static/tapes/agent.webm" type="video/webm">
    <source src="../_static/tapes/agent.mp4" type="video/mp4">
  </video>
</div>
```

## Install the agent instructions

```bash
chartbook install agents
```

This installs the ChartBook skill for Claude Code (`~/.claude/skills/chartbook/`) and adds a ChartBook section to `AGENTS.md` for Cursor, Codex, and other coding agents. Run it in the project's folder: the `AGENTS.md` half is written there, for everyone who works on the project, so commit it. Run it again after you upgrade ChartBook.

For Claude Code alone, `chartbook install claude-skill` installs the skill and leaves `AGENTS.md` as it is. With `--project`, it goes into the project's own `.claude/skills/chartbook/`, to commit with it.

## How your agent uses ChartBook

Once taught, an agent follows four steps before writing analysis code:

| Step | What the agent runs | What it gets |
|---|---|---|
| 1. Search | `chartbook ls --json` | Every pipeline in your stores, and every asset of each |
| 2. Read docs | `chartbook get-docs us_treasury_curve:fed_yield_curve` | Schema, units, and write-up—without loading data into context |
| 3. Depend & load | `chartbook add backofficedev/us_treasury_curve` + `data.load(...)` | Adds the dependency, locks its newest snapshot in `chartbook.lock`, and loads that data |
| 4. Trace | `chartbook lineage --json` | Verifies upstream commits, hashes, and freshness |

For example:

```console
$ chartbook ls dataframes --json | jq -c '.result.dataframes[] | [.id, .description]'
["backofficedev/us_macro_indicators:dataframe/fred","GDP, real GDP, the unemployment rate, the CPI and the federal funds rate, from FRED."]
["backofficedev/us_macro_indicators:dataframe/growth","Real GDP and the CPI as percent changes from a year earlier, with the Federal Reserve's inflation goal."]
…
["backofficedev/us_treasury_curve:dataframe/fed_yield_curve","Zero-coupon Treasury yield curve from the Federal Reserve."]
…

$ chartbook get-docs backofficedev/us_treasury_curve:fed_yield_curve
# Fed Yield Curve

Zero-coupon Treasury yield curve from the Federal Reserve.

- ID: backofficedev/us_treasury_curve:fed_yield_curve
- Sources: Federal Reserve Board
…
- Tags: Yield Curve, Treasury
- Rows: 16,841
- Dates: 1961-06-14 to 2025-12-31, in column Date
- Snapshot: 9825608, made 2027-01-02T06:52:41Z
…

## Columns

| Column | Type | Unit | Description |
|---|---|---|---|
| SVENY01 | float64 | pct | 1-year zero-coupon yield, continuously compounded |
…
| Date | datetime[us] |  |  |
```

Every command answers in JSON with `--json`, in one form: {doc}`../reference/json`.

The agent then writes `data.load("us_treasury_curve:fed_yield_curve")` in Python—never hardcoding `_data/fed_yield_curve.parquet` or `../us-treasury-curve/`.

## Several agents at once

Give each agent a git worktree of the project. Each has its own files, and all of them read the same store:

```bash
git worktree add ../my-project-agent1 -b agent1
```

If you trust the project's folder, its worktrees are trusted too, so an agent there runs `chartbook run` without a question. A clone is not: trust it by itself ({ref}`more <trust>`).

## Agents build; people snapshot

Coding agents can run `chartbook add`, `chartbook run`, `chartbook run --check`, `chartbook ls`, and `chartbook get-docs`. **`chartbook snapshot` is yours to run or to ask for**, after you have read the git diff and the change to `chartbook.lock`: other people may read what it puts in the store.

If a source can only be pulled elsewhere, such as at a Bloomberg Terminal, your agent builds from the files of the last pull and tells you how old they are and what is left to pull ({ref}`more <cannot-pull-here>`).

The same goes for `chartbook lock outputs`. It accepts changed data, so look at what changed first.

After new data, ask your agent to bring the text up to date. It types the new numbers, reads each sentence around them, and tells you which words no longer fit. You can ask it for a first review too. It signs with its own name and is marked `ai`, and the reviews that a rule asks of a person stay yours ({ref}`a first read by an agent <agent-first-read>`).

An agent that sees `Upgrade: ` and a command gives you that line, and does not run it unasked: it changes the ChartBook of every project on your computer, or the version that this project pins ({ref}`more <update-notice>`).
