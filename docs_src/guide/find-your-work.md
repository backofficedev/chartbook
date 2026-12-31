# Find Your Work Again

> "My charts live in scripts nobody can find. Six months later I don't know which file made Figure 3, or what the columns mean."

Once your projects have snapshots, everything they made is in one catalog: each chart, dataset, table and note, with what it means and what it was made from. You find it by what you remember of it, in the browser or in the terminal, from any folder.

A project that is not in the catalog yet takes one small file: {doc}`convert-a-project`.

## Look in the browser

```bash
chartbook catalog open
```

Type a few words into the search box at the top left. A chart's page has the picture, its units, what it says, and the data it was drawn from:

```{image} ../_static/screenshots/guide-chart-light.png
:alt: Chart page in a ChartBook site showing the interactive Term Premium (10Y-1Y) plot, units, and source metadata
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-chart-dark.png
:alt: Chart page in a ChartBook site showing the interactive Term Premium (10Y-1Y) plot, units, and source metadata
:class: only-dark cb-screenshot
:align: center
```

A dataset's page has its columns, how many rows and which dates it covers, and the line that loads it:

```{image} ../_static/screenshots/guide-dataframe-light.png
:alt: Dataframe page showing row count, date coverage, data dictionary, provenance, and Use it / Versions tabs
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-dataframe-dark.png
:alt: Dataframe page showing row count, date coverage, data dictionary, provenance, and Use it / Versions tabs
:class: only-dark cb-screenshot
:align: center
```

## Search by what you remember

Once a project has a snapshot, `chartbook search` finds its assets from any folder, by name, by what a claim says, by the words of a write-up, by the name of a column, by its source, or by who maintains it:

```bash
chartbook search term premium
chartbook search "10-year yield"
chartbook search SVENY10 --type dataframe
chartbook search CPIAUCSL
chartbook search curve --tag "Yield Curve"
```

Each line gives the ID that `data.load()`, `chartbook add` and `chartbook get-docs` take. Capitals count in a tag, and nowhere else.

### How the search decides

Several words are one search, with quotes around them or without. The results come in the order the site's search gives them: one rule, in the terminal and in the browser.

1. Names first: a name that says what you typed, then a name that has each of its words. An asset whose entry gives no `name` goes by its key, as a site shows it.
2. Then claims. A claim's body is what it says, so `10-year yield` brings up the claim whose body states the 10-year yield, before any description or write-up that mentions it. A claim is also found by the keys of its values: `ten-year`, `ten year` and `ten_year` all find the claim with the key `ten_year`.
3. Then tags, descriptions, IDs, the columns of a dataset and the columns and rows of a table, an asset's `sources`, `providers` and the series code at the end of a `provider_links` address (`DGS10`), the maintainer and contributors, and the words of write-ups, a pipeline's pages and notebooks. A dataset's ID is found written with its kind or without, `acme/rates:dataframe/yields` or `acme/rates:yields`.

Several words are found in any order, each where it starts a word: `yield` finds `yields`, and `ten` does not find `often`. The words `a`, `an`, `and`, `at`, `in`, `of`, `the` and `to` are not looked for, unless they are all you typed. A digit and its word are two things: `ten-year` does not find `10-year`. In the browser, the words of your search are marked in each result where they start a word.

## List what there is

`chartbook ls` lists everything that every project in the catalog has:

```console
$ chartbook ls
oil_prices   Oil Prices
  dataframe/prices   Daily Oil Prices
  chart/oil          The Price of Oil
```

To list one kind, name it: `chartbook ls dataframes`, `ls charts`, `ls tables`, `ls notebooks`, `ls notes`, `ls models`, `ls files` or `ls claims`. Each lists that kind for every pipeline in the catalog, as its newest snapshot has it. In a project, the list begins with the project's own, as its `chartbook.toml` declares them now, whether or not a snapshot has them yet. Each of those is named by its `KIND/NAME`, as the project's own commands take it, and marked `this folder`; they stand for that pipeline in the list:

```console
$ chartbook ls claims
claim/curve_slope                                    Yield curve level and 10y-2y slope         this folder
claim/forecast_band                                  A band around the twenty-day forecast      this folder
backofficedev/us_treasury_curve:claim/curve_at_end   The yield curve at the end of the sample
```

So the same line answers "which claims are there to cite?" in a paper's project and in an empty folder. A table marked `no data` is a file to show, with no value to cite.

## Link and embed assets in Markdown

In your `README.md`, a note, or an asset's write-up (`docs` or `docs_path`), link to assets with `cb:` links so ChartBook checks them and turns them into navigable links on the site:

```markdown
See the [FRED dataset](cb:dataframe/fred) for the underlying series.

![US GDP over time](cb:chart/gdp_chart)
```

A `![caption](cb:chart/...)` or `![caption](cb:table/...)` on its own line embeds the interactive chart or rendered table directly in the page. An ordinary link to the file of a declared note or notebook opens its page. Where a `cb:` link names nothing you have, `chartbook docs build` says how many do and still builds the site, and `chartbook run --check` lists each. On the catalog site, every asset page also lists **Cited by**—every note or claim that links to it.

```{image} ../_static/screenshots/tutorial-pipeline-light.png
:alt: Pipeline overview page organizing every declared chart, table, model, and claim in one place
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-pipeline-dark.png
:alt: Pipeline overview page organizing every declared chart, table, model, and claim in one place
:class: only-dark cb-screenshot
:align: center
```

## Next

- {doc}`convert-a-project` — bring in a project that is not there yet, and describe what it makes
- {doc}`catalogs-and-data` — share your results with your co-authors
- {doc}`depending-on-pipelines` — read a dataset you found from another project
