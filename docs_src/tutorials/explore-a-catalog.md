# Tutorial: Three Projects, One Catalog

In about fifteen minutes you build three small projects that read each other. The last one is a paper, and ChartBook checks each number in it against the data it came from.

:::{div} cb-diagram
```{image} ../_static/diagrams/tutorial-light.svg
:alt: us-treasury-curve downloads the data, treasury-rate-forecasts reads it, and us-rates-outlook, the paper, cites both. A snapshot of each goes to your catalog.
:class: only-light cb-wide
```

```{image} ../_static/diagrams/tutorial-tall-light.svg
:alt: us-treasury-curve downloads the data, treasury-rate-forecasts reads it, and us-rates-outlook, the paper, cites both. A snapshot of each goes to your catalog.
:class: only-light cb-tall
```

```{image} ../_static/diagrams/tutorial-dark.svg
:alt: us-treasury-curve downloads the data, treasury-rate-forecasts reads it, and us-rates-outlook, the paper, cites both. A snapshot of each goes to your catalog.
:class: only-dark cb-wide
```

```{image} ../_static/diagrams/tutorial-tall-dark.svg
:alt: us-treasury-curve downloads the data, treasury-rate-forecasts reads it, and us-rates-outlook, the paper, cites both. A snapshot of each goes to your catalog.
:class: only-dark cb-tall
```
:::

At the end you have:

- **a catalog** on your computer, with every chart, table and number of the three. [See the one this tutorial makes](https://backofficedev.github.io/demo-catalog/).
- **a paper** as a PDF, in which each number can link to its source. [Open ours](https://backofficedev.github.io/chartbook/_static/examples/us-rates-outlook.pdf), and click an underlined number.

```{image} ../_static/screenshots/tutorial-catalog-home-light.png
:alt: The first page of the catalog, with the projects worked on last and their charts
:class: only-light cb-screenshot
:target: https://backofficedev.github.io/demo-catalog/
:align: center
```

```{image} ../_static/screenshots/tutorial-catalog-home-dark.png
:alt: The first page of the catalog, with the projects worked on last and their charts
:class: only-dark cb-screenshot
:target: https://backofficedev.github.io/demo-catalog/
:align: center
```

The picture has a fourth project, which you can add at the end. All the data is public, and you need no account. Under each command is what it printed for us, with `…` where we left something out. Your commits and times will differ, and so may some numbers.

## 1. Get the three projects

You need git, [uv](https://docs.astral.sh/uv/) and about 2 GB of free disk, most of it for Python packages. LaTeX is optional: without it you get everything but the PDF. Install the `chartbook` command, once for all your projects:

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

Each project is a git repository of its own, and the three lie side by side.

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
Locked 5 outputs in chartbook.lock:
  fed_yield_curve: 16,841 rows, through 2025-12-31
  nber_recessions: 12 rows
  repo_public: 8,612 rows, through 2025-12-31
  term_premium: 13,564 rows, through 2025-12-31
  yield_curve_current: 30 rows
Built backofficedev/us_treasury_curve.
…
```

That ran the project's own build script, and checked that it made what the file `chartbook.toml` says it makes. *Locked* means that `chartbook.lock` now holds a fingerprint of each dataset. If one changes later, the next run tells you. A project that ChartBook builds is a *pipeline* in its messages and in the catalog.

**Keep a copy of the results.** If you have no catalog yet, it asks whether to make one. Press **Enter**:

```console
$ chartbook snapshot
Snapshot made: backofficedev/us_treasury_curve at 9825608
  16 assets; 43 files, 16.5 MB
…
You have no catalog yet, the site that shows your snapshots.
Make one for your store at ~/.chartbook/store? [Y/n]:
Made ~/.chartbook/catalog.toml.
…
```

A snapshot is a copy that never changes, named by the git commit that made it: here `9825608`. It is in your *store*, the folder `~/.chartbook/store`. Other projects read it there, and your catalog shows it. If the command stops because of an old catalog, see {ref}`tutorial-stops`.

## 3. Build a project that reads the first

`treasury-rate-forecasts` forecasts the 10-year yield. It reads the yields from the snapshot you just made:

:::{div} cb-diagram
```{image} ../_static/diagrams/tutorial-pin-light.svg
:alt: us-treasury-curve makes a snapshot, chartbook.lock pins it, and treasury-rate-forecasts reads that copy and not the folder
:class: only-light cb-wide
```

```{image} ../_static/diagrams/tutorial-pin-tall-light.svg
:alt: us-treasury-curve makes a snapshot, chartbook.lock pins it, and treasury-rate-forecasts reads that copy and not the folder
:class: only-light cb-tall
```

```{image} ../_static/diagrams/tutorial-pin-dark.svg
:alt: us-treasury-curve makes a snapshot, chartbook.lock pins it, and treasury-rate-forecasts reads that copy and not the folder
:class: only-dark cb-wide
```

```{image} ../_static/diagrams/tutorial-pin-tall-dark.svg
:alt: us-treasury-curve makes a snapshot, chartbook.lock pins it, and treasury-rate-forecasts reads that copy and not the folder
:class: only-dark cb-tall
```
:::

So work can go on in the first project, and the forecast does not move. The commands are the same three:

```console
$ cd ../treasury-rate-forecasts
$ chartbook trust .
…
$ chartbook run
backofficedev/us_treasury_curve: 9 pinned
  From its snapshot at 9825608, made 2027-01-02 06:52 UTC, …
Wrote chartbook.lock.
…
Built backofficedev/treasury_rate_forecasts.
…
$ chartbook snapshot
Snapshot made: backofficedev/treasury_rate_forecasts at 0980775
…
```

New here is the **pin**. The run wrote down by itself which snapshot it read, and the nine things in it: six datasets, a model, a table and a claim (a sentence with its numbers). Every later run reads the same one, until you {ref}`ask for a newer one <tutorial-newer-data>`.

**A chart with no script.** This project has one chart, and it is a few lines of its `chartbook.toml`:

```toml
[charts.ten_year_yield]
name = "10-Year Yield and the Test Sample"
data = "us_treasury_curve:dataframe/fed_yield_curve"
y = ["SVENY10"]
shade = [{ label = "Test sample", x = ["2015-02-26", ""] }]
```

`chartbook run` drew it from the pinned data. It shades the days that the forecast is tested on. You see it in the catalog in step 5.

## 4. Build the paper, and break a number

`us-rates-outlook` is a short LaTeX paper that cites numbers of the first two projects. It does not read your snapshots. It needs only the other projects' published numbers, their claims and tables, which are small files in git. ChartBook fetches those from GitHub, at a commit that it pins:

```console
$ cd ../us-rates-outlook
$ chartbook trust .
…
$ chartbook run
backofficedev/treasury_rate_forecasts: fetched https://github.com/… at 0980775
backofficedev/treasury_rate_forecasts: 3 pinned
backofficedev/us_treasury_curve: fetched https://github.com/… at 9825608
backofficedev/us_treasury_curve: 2 pinned
…
OK: 63 \cbcheck citations verified.
…
Wrote paper/main.pdf
…
Built backofficedev/us_rates_outlook.
…
```

Reading them from git is a choice, made with `mode = "results"` in the paper's `chartbook.toml`: a co-author can build the paper without building the other two. A project that needs the data itself reads a snapshot, as in step 3.

`\cbcheck` is how the paper ties a number to its value, and all 63 are right. The PDF is `paper/main.pdf`. Without `xelatex`, the build says that it skips the PDF, and [ours](https://backofficedev.github.io/chartbook/_static/examples/us-rates-outlook.pdf) is the same paper.

### Make a number wrong

Open `paper/main.tex` in an editor. On line 91, change `4.26` to `4.30`, and save. Then ask ChartBook to check the paper:

```console
$ chartbook claims check-tex
FAIL paper/main.tex:91: \cbcheck{4.30\%}{us_treasury_curve:claim/curve_at_end#ten_year}: the text says '4.30\%', the data says '4.26\%' (exactly 4.2568 pct).

1 of 63 \cbcheck citations failed.
```

It names the line, what you wrote, and what the data says. `chartbook run` would stop here too, so a paper with a wrong number is not built. A number that was right fails in the same way once the paper pins newer results that differ.

Put the number back:

```console
$ git checkout paper/main.tex
$ chartbook claims check-tex
OK: 63 \cbcheck citations verified.
```

### Link each number to its source

This step needs LaTeX. Give the build the web address of a catalog, and it makes a second PDF, in which you can click each number. Your own catalog is a folder on your computer and has no such address, so here it is our demo catalog's:

::::{tab-set}
:::{tab-item} macOS and Linux
```bash
export CHARTBOOK_CATALOG_URL="https://backofficedev.github.io/demo-catalog"
chartbook run
```
:::
:::{tab-item} Windows PowerShell
```powershell
$env:CHARTBOOK_CATALOG_URL = "https://backofficedev.github.io/demo-catalog"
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

`chartbook audit` says of each claim and table whether its numbers match their source, and whether somebody has reviewed it:

```console
$ chartbook audit
Audit of backofficedev/us_rates_outlook: OK (10 claims, 3 tables, …)
  ✓ claim/band_asymmetry_check      numbers match; method reviewed by …
  ✓ claim/curve_slope               numbers match; method reviewed by …
…
  · table/rmse_by_horizon           numbers match; not reviewed
Note: 2 of these rest on things that share a source, so those do not confirm each other. To see which:
  chartbook audit claim/band_asymmetry_check
  chartbook audit claim/headline_risk_summary
```

`✓` means that somebody has read how it is computed and approved it, and `·` that nobody has yet, which is no error. The note is none either. Each of the two claims it names was made from several things that come from the same data, so it proves little that those agree.

Then keep the results of this project too:

```console
$ chartbook snapshot
Snapshot made: backofficedev/us_rates_outlook at 53c8915
  20 assets; 71 files, 14.0 MB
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
Open **Claims**, then **A band around the twenty-day forecast**. You see the sentence, its exact values, and what they were made from. The PDF links to pages like this one.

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
  chart/ten_year_yield            10-Year Yield and the Test Sample
  table/diebold_li                Random walk and AR(1) forecasts, as in …
  table/forecast_eval             AR(1) forecasts of the 10-year yield, by horizon
  model/rate_forecast             10-Year Rate AR(1)
  claim/forecast_vs_random_walk   The AR(1) forecast against no change
…
```

`chartbook get-docs` says what one of them is, with its exact values:

```bash
chartbook get-docs backofficedev/us_treasury_curve:claim/curve_at_end
```

`chartbook lineage` says which snapshots the project in this folder was made from:

```console
$ cd ../treasury-rate-forecasts
$ chartbook lineage
backofficedev/treasury_rate_forecasts (this folder)
└── backofficedev/us_treasury_curve at 9825608, made 2027-01-02 06:52 UTC
No gaps: 1 snapshot upstream.
```

This is how a coding agent finds your data as well: {doc}`../guide/agents`.

### One more project

`us-macro-indicators` has growth, inflation, unemployment and the federal funds rate. Add it in the same way:

```bash
cd ..
git clone https://github.com/backofficedev/us-macro-indicators.git
cd us-macro-indicators
chartbook trust .
chartbook run
chartbook snapshot
chartbook catalog open
```

**From a sentence to its data.** Open **Claims**, then **The rise of the federal funds rate, 2022 to 2023**. The sentence cites two points of a chart, and under it is the part of the chart that it is about. Click `5.33%`: the whole chart opens, with that point marked. Under **Made from** is the dataset, `fred`, with what each column means and where it was downloaded. The project's `chartbook.toml` names the code that did it, `src/pull_fred.py`, and the snapshot's commit says which version of it ran.

The sentence is an entry of `chartbook.toml` too:

```toml
[claims.rate_rise]
name = "The rise of the federal funds rate, 2022 to 2023"
body = "The federal funds rate rose from [0.20%](cb:chart/fedfunds_chart#FEDFUNDS/2022-03-01) in March 2022 to [5.33%](cb:chart/fedfunds_chart#FEDFUNDS/2023-08-01) in August 2023, its highest since early 2001."
shown_by = [{ asset = "chart/fedfunds_chart", x_range = ["2021-01", "2025-12"] }]
```

Type a wrong number there, and `chartbook run --check` names it, as the check of the paper did.

## When it is your own project

You have now typed the commands you need every day. The {doc}`Quickstart <../getting-started>` starts a new project in five minutes. One that works already needs only one more file: {doc}`../guide/convert-a-project`.

### Read another project's data

Name it once, in the folder of your project. `treasury-rate-forecasts` came with its line under `[dependencies]` in `chartbook.toml`. This writes yours, and pins the newest snapshot:

```bash
chartbook add us_treasury_curve
```

### Commit before the snapshot

`chartbook snapshot` asks you to commit first:

```bash
chartbook run
git add -A
git commit -m "Say what changed"
chartbook snapshot
```

The snapshot is named by that commit, so a year from now you, or a co-author, can get the code that made exactly these files. Commit `chartbook.lock` too: it holds fingerprints, and `git diff` shows when the data changed. The data itself stays out of git, by a line in `.gitignore`. You had nothing to commit today because the tutorial's projects leave `chartbook.lock` out: everybody who builds them pins snapshots of their own.

(tutorial-newer-data)=
### Ask for newer data

When the other project has a newer snapshot, `chartbook run` says so and goes on reading the one you pinned. To move to the newer one:

```bash
chartbook lock inputs --update
chartbook run
```

The first line lists what changed. Your own results usually change with it, and the run says so. If that is what you expect, accept them with `chartbook lock outputs --update`, then commit and snapshot. More is in {doc}`../guide/depending-on-pipelines`.

### Keep your projects side by side

Clone a project that yours reads beside it, and never inside it: {ref}`where-to-keep-repositories`. If a co-author's snapshot is in a store that you both use, you need no clone at all.

### Keep your build tool

`chartbook run` runs whatever you type today, such as `make` or `uv run doit`: it is the `build` line under `[scripts]` in `chartbook.toml`. You can also build without ChartBook and type `chartbook snapshot --as-is`. The catalog then shows that the files were not built with `chartbook run`.

## When you are done

You can delete the folder `chartbook-tutorial`: with the Python packages of each project, it takes about 1.6 GB, and 2.3 GB with the fourth project. The snapshots stay in `~/.chartbook/store`, and your catalog shows them as before. To hide a project there, type `chartbook catalog disable` and its name, such as `backofficedev/us_rates_outlook`.

## Next

- {doc}`../guide/starting-a-project`: a folder that is set up for you and your coding agent
- {doc}`../guide/numbers-in-a-paper`: tie the numbers in your own paper to your data
- {doc}`../guide/catalogs-and-data`: share your results with your co-authors
- {doc}`../guide/audit-a-result`: record that you reviewed a result

(tutorial-stops)=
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
