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

This installs the ChartBook skill for Claude Code (`~/.claude/skills/chartbook/`) and adds a ChartBook section to `AGENTS.md` for Cursor, Codex, and other coding agents. Pass `--project` to install into the current repository instead of your user directory.

## How your agent uses ChartBook

Once taught, an agent follows four steps before writing analysis code:

| Step | What the agent runs | What it gets |
|---|---|---|
| 1. Search | `chartbook ls --json` | Every pipeline, dataframe, chart, table, and claim in your stores |
| 2. Read docs | `chartbook get-docs us_treasury_curve:fed_yield_curve` | Schema, units, and write-up—without loading data into context |
| 3. Depend & load | `chartbook add backofficedev/us_treasury_curve` + `data.load(...)` | Adds the dependency, pins `chartbook.lock`, and loads pinned bytes |
| 4. Trace | `chartbook lineage --json` | Verifies upstream commits, hashes, and freshness |

For example:

```console
$ chartbook ls dataframes --json
[{"pipeline": "backofficedev/us_treasury_curve", "name": "fed_yield_curve", ...}]

$ chartbook get-docs backofficedev/us_treasury_curve:fed_yield_curve
# Federal Reserve Yield Curve (GSW)
Columns: DATE (date), SVENY01..SVENY30 (pct) ...
```

The agent then writes `data.load("us_treasury_curve:fed_yield_curve")` in Python—never hardcoding `_data/fed_yield_curve.parquet` or `../us-treasury-curve/`.

## Agents build; people snapshot

Coding agents can run `chartbook add`, `chartbook run`, `chartbook run --check`, `chartbook ls`, and `chartbook get-docs`. **Snapshotting (`chartbook snapshot`) is for people**, after reviewing the git diff and `chartbook.lock` changes.
