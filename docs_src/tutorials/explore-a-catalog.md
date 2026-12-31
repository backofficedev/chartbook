# Tutorial: Three Projects, One Catalog

In about fifteen minutes you build three small projects that read each other. The last one is a paper, and ChartBook checks each number in it against the data it came from.

:::{div} cb-diagram
```{image} ../_static/diagrams/tutorial-light.svg
:alt: us-treasury-curve downloads the data, treasury-rate-forecasts reads it, and us-rates-outlook, the paper, cites both. A snapshot of each goes to your catalog.
:class: only-light
```

```{image} ../_static/diagrams/tutorial-dark.svg
:alt: us-treasury-curve downloads the data, treasury-rate-forecasts reads it, and us-rates-outlook, the paper, cites both. A snapshot of each goes to your catalog.
:class: only-dark
```
:::

At the end you have:

- **a catalog** on your computer, with every chart, table and number of the three. [See the one this tutorial makes](https://backofficedev.github.io/chartbook/demo-catalog/).
- **a paper** as a PDF, in which each number can link to its source. [Open ours](https://backofficedev.github.io/chartbook/_static/examples/us-rates-outlook.pdf), and click an underlined number.

All the data is public, and you need no account. Under each command is what it printed for us, with `…` where we left something out. Your commits and times will differ, and so may some numbers.

## 1. Get the three projects

You need git and [uv](https://docs.astral.sh/uv/). Then install the `chartbook` command, once for all your projects:

```bash
uv tool install chartbook-cli
```

Make a folder, and clone the three projects into it:

```bash
mkdir chartbook-tutorial
cd chartbook-tutorial
git clone https://github.com/backofficedev/us-treasury-curve.git
git clone https://github.com/backofficedev/treasury-rate-forecasts.git
git clone https://github.com/backofficedev/us-rates-outlook.git
```

Each project is a git repository of its own, and the three lie side by side. Keep your own the same way.

## 2. Build the first project

`us-treasury-curve` downloads the yields of US Treasury bonds and draws them. Go into its folder:

```bash
cd us-treasury-curve
```

**Say that you trust it.** You cloned this code, so ChartBook runs none of it until you say so. You type this once for each clone:

```console
$ chartbook trust .
Trusted to run: …/us-treasury-curve (backofficedev/us_treasury_curve)
```

**Build it.** The first build takes a minute or two, as it also installs the Python packages of the project:

```console
$ chartbook run
backofficedev/us_treasury_curve: build
…
Locked 3 outputs in chartbook.lock:
  fed_yield_curve: 16,841 rows, through 2025-12-31
  repo_public: 8,612 rows, through 2025-12-31
  term_premium: 16,841 rows, through 2025-12-31
Built backofficedev/us_treasury_curve.
…
```

That ran the project's own build script, and checked that it made what the file `chartbook.toml` says it makes. *Locked* means that `chartbook.lock` now holds a fingerprint of each dataset. If one changes later, the next run tells you.

**Keep a copy of the results.** It asks whether to create your catalog, if you have none yet. Press **Enter**:

```console
$ chartbook snapshot
Snapshot made: backofficedev/us_treasury_curve at 7b18df4
  13 assets; 31 files, 36.0 MB
…
Create one over your store at ~/.chartbook/store? [Y/n]:
Made ~/.chartbook/catalog.toml.
```

A snapshot is a copy that never changes, named by the git commit that made it: here `7b18df4`. It is in your *store*, a folder on your computer. Other projects read it there, and your catalog shows it.

## 3. Build a project that reads the first

`treasury-rate-forecasts` forecasts the 10-year yield. It reads the yields from the snapshot you just made, and never from the other folder:

:::{div} cb-diagram
```{image} ../_static/diagrams/depending-light.svg
:alt: The other project makes a snapshot, chartbook.lock pins it, and your project reads that copy and not the folder
:class: only-light
```

```{image} ../_static/diagrams/depending-dark.svg
:alt: The other project makes a snapshot, chartbook.lock pins it, and your project reads that copy and not the folder
:class: only-dark
```
:::

So somebody can go on working in the first project, and your forecast does not move. The commands are the same three:

```console
$ cd ../treasury-rate-forecasts
$ chartbook trust .
…
$ chartbook run
backofficedev/us_treasury_curve: 6 pinned
  From its snapshot at 7b18df4, made 2026-12-31 05:07 UTC, …
Wrote chartbook.lock.
…
Built backofficedev/treasury_rate_forecasts.
…
$ chartbook snapshot
Snapshot made: backofficedev/treasury_rate_forecasts at 67388ce
…
```

New here is the **pin**. The run wrote down which snapshot it read: six things of it, which are four datasets, a model and a claim. It did so by itself, and reads that same snapshot at every run from now on, until you ask for a newer one. {ref}`How to do that <tutorial-newer-data>` is at the end of this page.

## 4. Build the paper, and break a number

`us-rates-outlook` is a short LaTeX paper. Its numbers come from the two projects above, and each is tied to its source.

```console
$ cd ../us-rates-outlook
$ chartbook trust .
…
$ chartbook run
…
OK: 59 \cbcheck citations verified.
…
Wrote paper/main.pdf
…
Built backofficedev/us_rates_outlook.
…
```

`\cbcheck` is how the paper ties a number to its value, and all 59 are right. The PDF is `paper/main.pdf`. It needs LaTeX with `xelatex`. If you have none, the build says so and makes everything else, and [our PDF](https://backofficedev.github.io/chartbook/_static/examples/us-rates-outlook.pdf) is the same paper.

### Make a number wrong

Open `paper/main.tex` in an editor. On line 91, change `4.26` to `4.30`, and save. Then ask ChartBook to check the paper:

```console
$ chartbook claims check-tex
FAIL [3] paper/main.tex:91: \cbcheck{4.30\%}{us_treasury_curve:claim/curve_at_end#ten_year}: Value mismatch: prose wrote '4.30\%', expected 4.26 pct (exact 4.2568 pct).

1 of 59 \cbcheck citations failed.
```

It names the line, what you wrote, and what the data says. `chartbook run` would stop here too, so a paper with a wrong number is not built. The same happens when the data changes and the text does not.

Put the number back:

```console
$ git checkout paper/main.tex
$ chartbook claims check-tex
OK: 59 \cbcheck citations verified.
```

### Link each number to its source

This step needs LaTeX. Give the build the address of a catalog on the web, and it makes a second PDF for proofreading, in which you can click each number. Here the address is that of our demo catalog:

::::{tab-set}
:::{tab-item} macOS and Linux
```bash
export CHARTBOOK_CATALOG_URL="https://backofficedev.github.io/chartbook/demo-catalog"
chartbook run
```
:::
:::{tab-item} Windows PowerShell
```powershell
$env:CHARTBOOK_CATALOG_URL = "https://backofficedev.github.io/chartbook/demo-catalog"
chartbook run
```
:::
::::

```text
…
Wrote paper/main.pdf
Wrote paper/main-proofread.pdf
…
```

Open `paper/main-proofread.pdf` and click a number. Your browser shows the value behind it, what it was made from, and who reviewed it.

```{image} ../_static/screenshots/tutorial-proofread.png
:alt: A page of the proofreading PDF. Each number in the text and in the table is orange and underlined.
:class: cb-screenshot
:align: center
```

The variable is this project's own: its build script passes the address to `chartbook export tex`. {doc}`../guide/numbers-in-a-paper` shows how to do it in a paper of yours.

### See what the paper rests on

```console
$ chartbook audit
Audit of backofficedev/us_rates_outlook: OK (10 claims, 3 tables, …)
  ✓ claim/band_asymmetry_check      numbers match; definition reviewed by …
  ✓ claim/curve_slope               numbers match; definition reviewed by …
…
  · table/rmse_by_horizon           numbers match; not reviewed
…
```

A *claim* is a statement with its numbers. `✓` means that somebody has read how it is computed and approved it. `·` means that nobody has yet, which is no error.

Then keep the results of this project too:

```console
$ chartbook snapshot
Snapshot made: backofficedev/us_rates_outlook at 437909a
  18 assets; 66 files, 14.0 MB
…
```

## 5. Open your catalog

Press **Enter** when it asks whether to build the site first:

```bash
chartbook catalog open
```

Your browser shows one site, with everything from the three projects. Three things to click:

::::{tab-set}
:::{tab-item} A claim
Open **Claims**, then **A band around the twenty-day forecast**. You see the sentence, its exact values, and what they were made from. The numbers in the PDF link to pages like this one.

```{image} ../_static/screenshots/guide-claim-light.png
:alt: The page of a claim, with its sentence, its values and what they were made from
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-claim-dark.png
:alt: The page of a claim, with its sentence, its values and what they were made from
:class: only-dark cb-screenshot
:align: center
```
:::
:::{tab-item} Snapshots
Open **Pipelines**, then **US Treasury Yield Curve**, then its **Snapshots** tab. Yours has one snapshot so far. After a few more it looks like this, and says what changed from one to the next.

```{image} ../_static/screenshots/tutorial-versions-light.png
:alt: The Snapshots tab of a project, with each snapshot's commit, when it was made and what changed
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-versions-dark.png
:alt: The Snapshots tab of a project, with each snapshot's commit, when it was made and what changed
:class: only-dark cb-screenshot
:align: center
```
:::
:::{tab-item} Lineage
Open **Lineage**. It shows which chart, table and claim was made from which data, across the projects. The picture has a fourth project, which you can add below.

```{image} ../_static/screenshots/tutorial-lineage-light.png
:alt: The lineage graph, from the datasets of one project to the tables and claims of another
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-lineage-dark.png
:alt: The lineage graph, from the datasets of one project to the tables and claims of another
:class: only-dark cb-screenshot
:align: center
```
:::
::::

### Ask the same in the terminal

`chartbook ls` lists what is in your catalog:

```console
$ chartbook ls
backofficedev/treasury_rate_forecasts   Treasury Rate Forecasts
  table/diebold_li                Random walk and AR(1) forecasts, as in …
  table/forecast_eval             AR(1) forecasts of the 10-year yield, by horizon
  model/rate_forecast             10-Year Rate AR(1)
  claim/forecast_vs_random_walk   The AR(1) forecast against no change
…
```

`chartbook get-docs` says what one of them is:

```bash
chartbook get-docs backofficedev/us_treasury_curve:claim/curve_at_end
```

```text
# The yield curve at the end of the sample
…
On the last day of the sample, the 10-year zero-coupon yield was above the 2-year: …

## Values

- as_of = 2025-12-31
- slope_10y_2y = 0.7851 pp
- ten_year = 4.2568 pct
- two_year = 3.4717 pct
```

`chartbook lineage` says what a project was made from:

```console
$ chartbook lineage --project-dir ../treasury-rate-forecasts
backofficedev/treasury_rate_forecasts (this folder)
└── backofficedev/us_treasury_curve at 7b18df4, made 2026-12-31 05:07 UTC
No gaps: 1 snapshot upstream.
```

This is how a coding agent finds your data as well: {doc}`../guide/agents`.

### One more project

`us-macro-indicators` has charts of growth, inflation and unemployment, and two notebooks. Add it in the same way, and open the catalog again:

```bash
cd ..
git clone https://github.com/backofficedev/us-macro-indicators.git
cd us-macro-indicators
chartbook trust .
chartbook run
chartbook snapshot
chartbook catalog open
```

## When it is your own project

You have now typed the commands you need every day. A few things are different in a project of your own.

### Commit before the snapshot

A snapshot is named by a commit, so `chartbook snapshot` asks you to commit first:

```bash
chartbook run
git add chartbook.lock
git commit -m "Update the lockfile"
chartbook snapshot
```

`chartbook.lock` belongs in git. It holds fingerprints and not the data, so a co-author can tell whether they have the same data as you, and `git diff` shows when it changed. The tutorial's projects leave it out of git, because everybody who builds them pins snapshots of their own. That is why you had nothing to commit.

(tutorial-newer-data)=
### Ask for newer data

The first pin is made for you. When the other project has a newer snapshot, `chartbook run` says so and goes on reading the one you pinned. To move to the newer one:

```bash
chartbook lock inputs --update
chartbook run
```

The first line lists what changed. Your own results usually change with it, and the run says so. If that is what you expect, accept them with `chartbook lock outputs --update`, then commit and snapshot. {doc}`../guide/depending-on-pipelines` has more, such as how to stay on one version.

### Keep your projects side by side

Clone a project that yours reads beside it, and never inside it. If a co-author's snapshot is in a store that you both use, you need no clone at all. {ref}`where-to-keep-repositories` says why.

### Keep your build tool

`chartbook run` runs whatever you type today, such as `make` or `uv run doit`: it is the `build` line under `[scripts]` in `chartbook.toml`. You can also build without ChartBook and type `chartbook snapshot --as-is`. The catalog marks that snapshot to show that its files were not built with `chartbook run`. {doc}`../guide/convert-a-project` takes a project that works already into your catalog, step by step.

## Next

- {doc}`../getting-started`: a first project of your own, in five minutes
- {doc}`../guide/convert-a-project`: bring in a project you already have
- {doc}`../guide/starting-a-project`: start a new one from the template, for your coding agent to go on with
- {doc}`../guide/numbers-in-a-paper`: tie the numbers in your own paper to your data
- {doc}`../guide/catalogs-and-data`: share a catalog with your co-authors
- {doc}`../guide/audit-a-result`: record that you reviewed a result

## If a command stops

::::{dropdown} `chartbook` is not found
uv puts commands in a folder that your terminal may not know yet. Type this, and open a new terminal:

```bash
uv tool update-shell
```
::::

::::{dropdown} You have used an older ChartBook
Bring the command up to date first:

```bash
uv tool upgrade chartbook-cli
```

**The snapshot stops because of an old catalog.** A catalog from before 0.4 is in the file `~/.chartbook/chartbook.toml`. Move it once. The old file is kept as a backup:

```bash
chartbook catalog migrate
```

**A command says that your store is of an older ChartBook.** A store from 0.5 or earlier has to be moved once too. The first line shows what would be done, and the second does it:

```bash
chartbook store migrate --dry-run
chartbook store migrate
```

**A note says that your Claude Code skill is for an older ChartBook.** It stops nothing. If you use Claude Code, this brings the skill up to date:

```bash
chartbook install claude-skill
```
::::
