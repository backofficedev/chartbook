# Let Your Agent Use It

> "My agent writes good analysis code, but it guesses file paths and rebuilds data my team already cleaned."

One command teaches your coding agent how to discover and reuse your catalog instead of guessing paths or duplicating work. You review its work in git as a `chartbook.lock` diff.

```{raw} html
<div class="cb-video-wrap">
  <video autoplay loop muted playsinline controls aria-label="Terminal recording: an agent querying chartbook ls --json, get-docs, add, and lineage">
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
| 1. Search | `chartbook ls --json` | Every pipeline, dataframe, chart, table, and claim in your stores |
| 2. Read docs | `chartbook get-docs us_treasury_curve:fed_yield_curve` | Schema, units, and write-up—without loading data into context |
| 3. Depend & load | `chartbook add backofficedev/us_treasury_curve` + `data.load(...)` | Adds the dependency, locks its newest snapshot in `chartbook.lock`, and loads that data |
| 4. Trace | `chartbook lineage --json` | Verifies upstream commits, hashes, and freshness |

For example:

```console
$ chartbook ls dataframes --json
[
  {
    "kind": "dataframe",
    "id": "backofficedev/us_treasury_curve:dataframe/fed_yield_curve",
    "name": "Fed yield curve",
    "description": "Zero-coupon Treasury yields, daily",
    "pipeline": "backofficedev/us_treasury_curve"
  }
]

$ chartbook get-docs backofficedev/us_treasury_curve:fed_yield_curve
# Fed yield curve

Zero-coupon Treasury yields, daily

- ID: backofficedev/us_treasury_curve:fed_yield_curve
- Rows: 122
- Dates: 2026-01-01 to 2026-05-02, in column DATE
- Snapshot: b3500e4, made 2026-12-24T04:32:49Z

## Columns

| Column | Type |
|---|---|
| DATE | date |
| SVENY10 | float64 |
```

The agent then writes `data.load("us_treasury_curve:fed_yield_curve")` in Python—never hardcoding `_data/fed_yield_curve.parquet` or `../us-treasury-curve/`.

## Agents build; people snapshot

Coding agents can run `chartbook add`, `chartbook run`, `chartbook run --check`, `chartbook ls`, and `chartbook get-docs`. **`chartbook snapshot` is yours to run or to ask for**, after you have read the git diff and the change to `chartbook.lock`: other people may read what it puts in the store.

The same goes for `chartbook lock outputs`. It accepts changed data, so look at what changed first.

An agent that sees `Upgrade: ` and a command gives you that line, and does not run it unasked: it changes the ChartBook of every project on your computer, or the version that this project pins ({ref}`more <update-notice>`).
