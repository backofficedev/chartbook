# How the Build Works

`chartbook docs build` turns a repository into a site in three steps. Each leaves something you
can look at, which is what you want when a build fails or a page looks wrong.

```console
$ chartbook docs build --keep-build-dirs
$ cat _docs/index.json                                  # 1. the index: every fact the pages show
$ cat _docs/cb/dataframes/acme--rates/repo_public.md    # 2. the page, as the writer wrote it (when using Sphinx or MkDocs)
$ open docs/index.html                                  # 3. the site
```

:::{div} cb-diagram
```{image} ../_static/diagrams/chain-light.svg
:alt: repository, resolved into an index, written into pages, built into a site
:class: only-light cb-wide
```

```{image} ../_static/diagrams/chain-tall-light.svg
:alt: repository, resolved into an index, written into pages, built into a site
:class: only-light cb-tall
```

```{image} ../_static/diagrams/chain-dark.svg
:alt: repository, resolved into an index, written into pages, built into a site
:class: only-dark cb-wide
```

```{image} ../_static/diagrams/chain-tall-dark.svg
:alt: repository, resolved into an index, written into pages, built into a site
:class: only-dark cb-tall
```
:::

1. **Resolve.** Read `chartbook.toml` and the files it names, and write the **index**: one record
   for every pipeline, every asset and every column.
2. **Write.** A **writer** turns the index into Markdown **pages** for one site tool. It reads the
   index and the write-ups the index names, and nothing else.
3. **Build.** The site tool turns the pages into HTML: the React shell by default, or Sphinx or MkDocs when the settings name one. The published index is
   written beside the site. It is your own site, so it also has the assets marked `publish = false`;
   {ref}`publish-stops` says how to make one without them.

The site shows what is on disk. Where the last `chartbook run` failed or was stopped, or left an output
older than its data ({ref}`more <older-than-its-data>`), or the pins moved and nothing was built since, a warning after `Built the site` says so.

Before the three steps comes one question: whose folder this is. A folder you did not make is
rendered as a version from a store is, no query run and no script run, until `chartbook trust` says
it is yours. A project `chartbook init` made is trusted already.

## 1. Resolve: the index

The index is a flat list of records, built before any page, so that every page says what it says:

```json
{ "kind": "Dataframe", "version": "chartbook/v1",
  "id": "ftsfr/fed_yield_curve:treasury_rates",
  "pipeline": "ftsfr/fed_yield_curve",
  "location": { "kind": "file", "path": "./_data/treasury_rates.parquet", "modified_at": "2026-10-14T07:54:35Z" },
  "content_hash": "sha256:4b1f…", "size_bytes": 2148374, "row_count": 15842,
  "columns": [ { "name": "date", "dtype": "date" }, { "name": "DGS10", "dtype": "float64" } ],
  "date_range": { "first": "1962-01-02", "last": "2026-10-10" },
  "glimpse": "Rows: 15842\nColumns: 2\n$ date  <date> 1962-01-02, …",
  "last_dates": { "min": "2026-10-10 00:00:00", "max": "2026-10-10 00:00:00" },
  "docs": { "path": "./docs_src/dataframes/treasury_rates.md", "content_hash": "sha256:9c0e…" } }
```

Every record has an ID in the form `chartbook path` takes, a content hash for every file, when the
file was last written, and whatever the manifest declares. A dataframe's record has its columns and
row count, the span of its date column, and what its page shows of the data, the glimpse and the
last dates, read once here so that no page reads the file again and a version rendered from the
store shows them without the data. A chart's record names the dataframe that feeds it, a model's
the data it was trained on and whether that has moved since. {design}`index-schema`
specifies every record.

Two copies are written. `docs/index.json` beside the site is **published**, with no path from the
machine that built it. `_docs/index.json` in the build directory is **full**, each location with its
absolute `resolved_path`. Beside the site goes `docs/llms.txt`, one line per pipeline and asset, for
an assistant that reads the site. `chartbook index diff` says in words what changed between two
builds.

## 2. Write: the writer

The writer reads the index and the files the index names, and nothing else: no manifest, no folder
walk, no git. `[site] writer` in the settings chooses the React shell (the default), Sphinx or
MkDocs, the same for every site one builds ({doc}`../reference/configuration`). The React site has no page
files: its pages are drawn in the browser from what the writer took from the index. An asset's page
is at `index.html#/p/{pipeline}/{kind}/{name}`, with the kind as a reference writes it (`chart`,
`dataframe`, `table`, `claim`, `model`, `note`, `notebook`, `file`); the site's own links say `data`
for a dataframe. The page lists what the asset names in `depends_on`, what names it ("Used by"), and
the notes, write-ups and tables whose text links to it or checks a number against it ("Cited by").
The line under a chart names the `sources` of everything it is made from, through models and tables
too, each once; on a pipeline's own site, data of another pipeline is named by that pipeline.
Under the title of a claim, table, model, chart or dataframe a badge says how its reviews stand:
`Reviewed: method, text`, `Out of date: text`, `Not approved: text` or `Not reviewed`. It is green only
where every kind of review that the asset takes is there: a claim with `Reviewed: method` is grey.
A kind that no person approved has the `reviewer_type` of those who did behind it: `Reviewed: method, text (ai)`.
It is grey too where a `[[policy.reviews]]` rule asks for more, with what is still to review: `Reviewed: method; to review: text`.
Where a person's approval is out of date and no person has approved what is there now, it is `Out of date: text`, whatever an AI approved since. The writer decides which, by the
rule that marks a line of `chartbook audit` (`✓`, `!`, `!`, `·`), and writes it into the page's data
as `review`; the shell only shows it. A review that a later one by the same reviewer replaced is
listed under "Earlier" and is not counted. A note's page counts the numbers it cites by how the
reviews of their claims and tables stand, in one line under its title that leads to the list of
them; a number that another pipeline made and that this project pins counts by the reviews this project
has of it, and one with none is said as that. A pipeline's page counts its claims and tables the same way, and a click on a count
leaves only those in its lists, with `Show all` beside them. There is no badge where `show_reviews = false`, nor on
the pages of a pipeline that records no review of anything; in a catalog that is decided pipeline by
pipeline. For Sphinx and MkDocs there is one page per record:

| Record | Page |
|---|---|
| `Dataframe` | `cb/dataframes/{pipeline}/{name}.md`: the write-up, the glimpse, the parts of a folder, the manifest tables, the provenance panel |
| `Chart` | `cb/charts/{pipeline}.{name}.md`: the chart in an iframe, the write-up, the specs |
| `Model` | `cb/models/{pipeline}/{name}.md`: scores, versions, what it was trained on, files |
| `File` | `cb/files/{pipeline}/{name}.md`: the files, a preview, how to read them |
| `Claim`, `Table` | `cb/claims/{pipeline}/{name}.md`, `cb/tables/{pipeline}/{name}.md` |
| `Note`, `Notebook` | `cb/{name}.md`, `cb/notebooks/{pipeline}/{name}.ipynb` |
| `Pipeline` | `index.md`: the README with the tables of contents, and what each dependency is pinned to |

`{pipeline}` is the ID with `/` written `--`. Everything generated lives under `cb/`, so your own
site pages never collide with it. The build also copies the files the pages need: a chart's HTML
into `_static/`, a notebook into `cb/notebooks/`, a dataframe's file for download when
`enable_data_download = true`. A React site also copies a files asset that is one document (a PDF,
a Word or PowerPoint file, up to 40 MB) into `_static/{pipeline}/files/`, and its page opens
or downloads it; a catalog links the copy in the newest snapshot's own site under `versions/`, which
is laid out from the store with the snapshot's documents and without its data. The link is relative,
so it works in a site opened from the disk and in one that is served.

With Sphinx and MkDocs, each page is rendered from Jinja2 templates. To change one, put a file of the same name in the
pipeline's root: `freshness.md` (the "Data updated …" line), `chart_entry_top.md` and
`chart_entry_bottom.md`, the manifest tables (`dataframe_manifest.md`, `pipeline_manifest.md`,
`model_manifest.md`, `file_manifest.md`), `provenance.md`, `pipeline_dependencies.md` and
`index.md`. The defaults are in `_docs_src/_templates/` (`index.md` in `_docs_src/` itself) after
a build with `--keep-build-dirs`.
In them a value set into a table's cell (a name, a description, tags, sources, providers) goes through the `cell` filter,
which writes a `|` as `\|` and a line break as a space, so that neither ends the cell: use it in a template of your own.

## 3. Build: React, Sphinx, or MkDocs

By default (`writer = "react"`), ChartBook bundles the React shell into `./docs` alongside `docs/index.json` and `docs/llms.txt`—no Sphinx or MkDocs installation is needed.

When `[site] writer` is set to `"sphinx"` (with `uv tool install "chartbook-cli[sphinx]"`), ChartBook renders `conf.py` from the packaged theme and runs `python -m sphinx -M html _docs _docs/_build` with the Python that is running ChartBook, then copies the HTML to `./docs` with a `.nojekyll` file for GitHub Pages. `_docs/` and `_docs_src/` are deleted afterwards unless `--keep-build-dirs` keeps them, which is what you want when a build fails.

`_docs/` and `_docs_src/` are the build's own, and it empties them. In `docs/` it replaces what it
wrote and nothing else: `docs/.chartbook-files` lists that. A file of yours there is kept, and the
build names it. If a page needs the name of a file of yours, yours becomes `NAME.yours`.

The build asks before it replaces a site that has no such list, as one made by ChartBook 0.8 or
earlier, and a site of another project. `-f` answers yes, for a script. A folder that holds
anything but a ChartBook site is refused, and nothing in it changes. `chartbook catalog build` never
asks. `.git`, `.gitkeep`, `.gitignore`, `.gitattributes` and `CNAME` at the top of the
site's folder are yours, and every build leaves them there.

(publish-stops)=
## A site without some of the assets: `chartbook publish`

`chartbook publish` copies the declared files, the README and the manifest into a folder of their own, without the
assets marked `publish = false`, and `chartbook docs build` makes a site there ({doc}`../guide/catalogs-and-data`).
It stops, and stages nothing, where the site would have a hole in it:

- **A declared file is not there.** Run `chartbook run` first, then publish.
- **A published page links to an asset with `publish = false`.** Take the link out, or publish the asset.
  `--allow-unpublished-links` stages the page with the link's words and no link. A page that embeds such an asset is
  refused all the same.

## Incremental builds and watch mode

`chartbook docs build --incremental` keeps `_docs/` and makes the next build do less: a pipeline
whose files have not changed is not rewritten, a page whose content did not change is not touched,
and Sphinx re-renders only what changed. Deleting `_docs/` is always safe, and a clean build is
never wrong. `--watch` is the incremental build in a loop; open the site with `chartbook docs open`
and refresh.

A page of a React site that is open when the site is built again takes the new build by itself: as
you move to another page it reads `stamp.js`, one line beside `site.js` that says when the site was
made, and loads again where that time is no longer its own. This holds for `chartbook docs build`
and `chartbook catalog build`, on a site opened from a disk and on one that is served. A build that
changed nothing keeps the time, and no page loads again. The page you are looking at is not
redrawn until you move; refresh it to see it at once.

## Debugging

- **A value on a page is wrong.** Find the record in `_docs/index.json`. If the record is right,
  the template is; if the record is wrong, the manifest or the file is.
- **A dataframe page shows an error instead of a glimpse.** The file the record locates is missing
  or not of its format, or the database could not be opened; the page says which.
- **A chart does not show.** `chartbook run --check` names a chart whose file, or a file it loads,
  is not there. With Sphinx or MkDocs, check `_static/{pipeline}/{name}.html` and the iframe's `src` in the
  chart's page.
- **A template override has no effect.** It must be in the root of the pipeline whose pages it
  should change, under the template's own name.
- **Sphinx errors** name paths inside `_docs/`; `--keep-build-dirs` lets you open them.

{doc}`vocabulary` defines the words; {doc}`../reference/cli` has every option of `chartbook docs
build`; {design}`writer` the design of the writer.
