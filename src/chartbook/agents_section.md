## ChartBook

This project is a ChartBook pipeline. `chartbook.toml` declares what it builds (dataframes, charts, notebooks, models, claims) and which other pipelines it reads. `chartbook.lock` has two halves — `inputs` (upstream dependency locks) and `outputs` (this pipeline's own dataframe hashes, verified on disk without a store) — and is committed. `chartbook --help` lists every command.

- **Build:** `chartbook run`. It locks any unpinned inputs and unlocked outputs, runs the `build` script of `[scripts]`, verifies already-locked outputs against `chartbook.lock`, and fails if the build did not write something `chartbook.toml` declares. To build the pipeline, run this, not the build script by itself.
- **Let other pipelines read the build:** `chartbook snapshot`, once everything is committed. A run does not do it. It writes to the store, which other people may read from: do it when the person asks for it.
- **Check, building nothing:** `chartbook run --check` (or `chartbook lock --check` for lockfile verification alone).
- **Read another pipeline's data:** in Python, `from chartbook import data`, then `data.load("owner/pipeline:name")` for a table or `data.path("owner/pipeline:name")` for its file. The pipeline is declared in `[dependencies]` (`chartbook add owner/pipeline` writes the entry). Never read its files by a path into its folder.
- **Update locks:** `chartbook lock inputs --update` moves upstream `inputs` forward; `chartbook lock outputs --update` updates (and `--clear` removes) this pipeline's own `outputs` hashes: ask the person first, since it accepts changed data. Never edit `chartbook.lock` by hand.
- **Add an output:** declare it in `chartbook.toml` first (a `[dataframes.NAME]` table with `path` and `docs`, or `[charts.NAME]`, `[notebooks.NAME]`, `[models.NAME]`, `[claims.NAME]`), then have the build write that path.
- **Read or write claims:** `chartbook claims show`, `chartbook claims get`, `chartbook claims write`, and `chartbook claims check-tex`, or in Python `from chartbook import claims` (`claims.load()`, `claims.get()`, `claims.write()`). Keep LaTeX `tabular` formatting in your own Python scripts reading `claims.load()`.
- **Audit claims and log reviews:** `chartbook claims audit` checks pedigree, freshness, shared sources, and policies (`--impact` for blast radius; `--run-verifiers` only on trusted folders); `chartbook review add` appends a hash-bound `[[review]]` entry to `./reviews/`.
- **Find what there is to read:** `chartbook ls --json` lists every pipeline and asset in the catalog, and `chartbook get-docs ID` prints one's page. Neither changes anything in this project.
- **When a command stops,** its message says what is wrong and what a person would type next. Show it to the person. Do not answer a question it asks, add `--force` or `-f`, or run `chartbook trust` on your own: each of those can replace files or run code the person has not looked at.

The reference written for agents is at https://backofficedev.github.io/chartbook/llms.txt (short) and https://backofficedev.github.io/chartbook/llms-full.txt (whole). Claude Code has the same as a skill: `chartbook install claude-skill`.
