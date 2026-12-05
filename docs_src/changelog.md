# Changelog

All notable changes to chartbook will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **A second look for a pipeline's Sphinx site: `[site] theme = "report"`.** The site reads like a research note: serif text on warm paper with one navy accent, a front page set as a title page with the description as its abstract and a numbered list of contents (notebooks, charts, dataframes, models), each chart a figure between thin rules with its source under it, and tables with rules above and below and none between columns. Dark mode is a warm charcoal. Every fact the classic look shows is still there. `"classic"` stays the default and is unchanged. A Sphinx catalog keeps its one look. A theme is a folder of `chartbook/docs_src_pipeline/themes/` laid over the classic one, so more can follow.
- **The React site (`writer = "react"`) does four things the Sphinx site did and it did not:**
  - Its search reads the words of write-ups, READMEs, a pipeline's own site pages and a notebook's markdown, after names, tags and descriptions. A result found in the text shows the words around the match.
  - A write-up's relative links and pictures work: `![](figures/a.png)`, `<img src="figures/a.png">`, a MyST `{figure}`, and a link to a file in the pipeline's folder. The build copies each file a write-up names into the site, under `_files/`. A link to one of the pipeline's own site pages (`[method](site/method.md)`) opens that page's tab. A file outside the pipeline's folder, a hidden one, or one larger than `size_threshold` is not copied; from a pipeline you do not trust, only pictures are.
  - A dataframe's page has a download button where the pipeline sets `enable_data_download = true`.
  - A catalog has a diagnostics page: each pipeline's and asset's fields the catalog's policy requires and it does not declare.
- **A React site is built again only where it changed.** `chartbook catalog build` keeps its working folder and redoes only what changed, as it does for a Sphinx catalog; `chartbook docs build --incremental` does the same for a pipeline, and `--watch` works with both. A snapshot's site already in the catalog is not copied again, a chart, dataframe or notebook whose file did not change is not read again, and only the files that differ are copied to the site's folder. Files the site no longer has are removed, including the scripts of an older ChartBook and pages a Sphinx build left there. On a catalog of 575 MB, a rebuild with nothing changed takes 11 seconds and writes one file.
- **The React site takes its logo and favicon from the manifest, and an accent colour from the settings.** `[project] logo` shows in the sidebar and `[project] favicon` in the browser's tab, as the Sphinx site does. A new setting, `[site] accent_color = "#1f6feb"`, sets the colour of links, tags and highlights; the site mixes lighter and darker shades from it for light and dark mode. It must be a CSS hex colour, `#rgb` or `#rrggbb`, or the build stops. Only pictures are used (png, jpg, gif, svg, webp, ico), and an SVG is shown as a picture. In a catalog, only the catalog's own manifest sets the logo and favicon, never a pipeline's or a store's.
- **ipywidgets on the React site's notebook pages.** A notebook saved with its widget state (in Jupyter, "Save Widget State") shows its widgets: sliders, dropdowns, checkboxes, boxes, HTML and Output widgets. What runs in the browser still works: a slider moves, and a `jslink` moves the widget it links. Nothing runs Python, so a plot drawn by a Python callback (`interact`, an `observe` handler) does not change. Only ipywidgets 8's own widgets are drawn. A widget of another package (bqplot, ipyleaflet), one from ipywidgets 7, and one whose state was not saved show as their text, as before. Each widget is drawn in a sandboxed frame of its own that loads nothing from the web, so a script in a widget's HTML does not run. A widget's HTML is cleaned of links and of anything else that could send its frame to another page, and a frame that goes to another page anyway is closed and shows the widget's text. A page draws at most 100 widgets and 8 MB of their saved state; past either, every widget shows its text. The widget code (about 1.2 MB) is loaded only by a notebook page that has a widget.
- **A pipeline's own pages on the React site are listed as `index_toc.md` lists them.** Its toctrees decide which pages are in the list, in your order, under your captions, as on the Sphinx site; a page's own toctree nests its pages under it; an entry naming one of the pipeline's notebooks, by its path in the site folder or its Sphinx name `cb/notebooks/<pipeline>/<name>`, opens that notebook's page, and one naming a notebook that is not declared in `chartbook.toml` is said in a warning; anything else in the file is text on the pipeline's front page. A page it does not list is still built and opens from a link. Without `index_toc.md`, every page is listed by folder, but a dataframe's or chart's write-up, which shows on its own page. The list is in the sidebar and on the pipeline's new Pages tab, and each page links to the one before and after it. It replaces a strip of one tab per page, which ran to 43 tabs and cut titles at 40 characters.
- **The React build says which Sphinx syntax it does not draw**, once per page, with each line: `Warning: docs_src/site/notes/a.md uses Sphinx syntax the React site does not draw: the {eval-rst} directive (not drawn) on line 3.` It names `eval-rst`, `include`, `raw`, sphinx-design's `grid`, `card` and `tab-set`, `{cite}` and `bibliography`, glue on a site page, and any directive or role the site has no drawing for.
- **Four looks for the React site: `[site] theme = "mono"`, `"navy"`, `"slate"` or `"warm"`.** One shell, four sets of colours, for the catalog and the pipeline site alike. `"mono"`, the new default, is white with neutral greys and black as the accent, flat, with no shadows. `"navy"` is white with a deep navy sidebar. `"slate"` puts white cards on a faint cool grey, with a blue accent and sans-serif titles. `"warm"` is the off-white look the React site had until now. `[site] accent_color` replaces any look's accent.

### Fixed

- `chartbook docs build` refuses a `--docs-build-dir` or `--temp-docs-src-dir` that is the site's folder, holds it or is inside it, before anything changes. A build empties the one and replaces the other, and took a site's `.git` and `CNAME` with it.

- A pipe in a chart's, dataframe's, model's or files asset's name, or in a model's or files asset's description (`name = "Rates | daily"`), no longer breaks the table on its page into a paragraph of pipes, on the Sphinx and the MkDocs site alike.
- A whole `chartbook docs build` (with Sphinx or MkDocs) starts from nothing, as its help says: a build folder left by `--incremental` or `--keep-build-dirs` no longer brings the page and chart file of an asset since taken out of the manifest back into the site.
- `[site] writer`, `theme` or `accent_color` set to `""` in your `~/.chartbook/settings.toml` says the default, as the variable set empty does: `accent_color = ""` is the look's own, where the organization's accent used to show through.
- The MkDocs site names a note by its page's first heading, as the Sphinx site does, rather than by its key; a `#` line in a block of code or in front matter is no longer taken for a site page's title.
- Docs that said what the code no longer does: the Claude skill, `llm/llms.txt` and `llm/llms-full.txt` put `writer` (and `accent_color`) under `[project]`, which stops a site's build, rather than `[site]` in the settings; they said `chartbook build` stops for a missing `keep = true` asset, a command that is gone; the tutorial's sample output showed a `Stores: default` line printed only with several stores, and "3 pinned" where a pipeline of one dataframe and two charts pins 1 and says its charts are not pinned; and its last card offered a store in S3, which 0.6.0 does not have.
- A trusted folder that later becomes a symlink (a `git pull` can make one) no longer carries its trust to wherever it points: the trust record's paths are read as ChartBook wrote them, resolved when trusted, not resolved again at each read. One trusted `sub` folder turned into a link to `/` made every folder on the machine trusted. And on a disk that numbers every folder 0 (some network shares), trusting one folder no longer trusts the others on it.
- A notebook whose Markdown outputs start or end with a horizontal rule (`display(Markdown("---\n...\n---"))`, several in a row) no longer stops the Sphinx build with `KeyError: 'mime_type'`: such a rule is drawn as HTML in the copy the build renders. In a catalog this left the snapshot without a site, and its pipeline's page without its "Full site" link.
- The React site's search finds a store's write-up by any of its words: a write-up from a store keeps its punctuation as character references (`150&#44;000`), which the page shows as `150,000` and the search now reads the same way.
- The rebuild after a fresh one (a new ChartBook, or `--clean`) no longer copies every file of the site again: a file the fresh build found unchanged is now marked as current.
- A picture a notebook's markdown shows from the pipeline's own folder by a relative path (`![Figure 4](../assets/figure_4.png)`, `<img src="../assets/a.png">`) now shows on the notebook's page, in a Sphinx site and a React one: it is copied beside the notebook and the link points there. A snapshot keeps such a picture, when git tracks it, so that a version's site in a catalog shows it too (#160).
- `chartbook docs build` with Sphinx now says Sphinx's warnings about a page (a picture that is not there, a link that goes nowhere), each as a `warning:` line naming the page. It printed only the few warnings that name no page, so a broken picture went without a word. myst-nb's note on every Plotly figure, which the page draws all the same, is left out, and so is a site page that `index_toc.md` does not list, which is built as the docs say.
- A picture a note or a write-up (`docs_path`, or `docs` written inline) shows from the pipeline's folder by a relative path (`![](../_output/plot.png)`) now shows on its page in a Sphinx or MkDocs site. The page is made under `cb/`, away from where the link was written, and showed a broken picture; the picture is now copied beside the page, as a notebook's is, and an incremental build keeps it.
- `chartbook docs open SITE` with no site there said to run `chartbook docs build`, which builds `./docs`; it now names the command that builds the site it looked for (`chartbook docs build SITE`, with `--project-dir` when given).
- In a React catalog, the line atop each page of a snapshot's site leads back to its pipeline's page in the catalog. It led to the catalog's front page, and called that "this page in the catalog".
- In a React catalog, the `llms.txt` line for a pipeline's older versions links its page's Snapshots tab. It linked `cb/versions.html`, a page only a Sphinx or MkDocs site has.
- A catalog's `llms.txt` no longer says that every snapshot is a site of its own when only some are: it says which (the newest, and any that is pinned, tagged or a model was trained from), unless `--all-versions` gave every one a site.
- A note in `catalog.toml`'s `[pipelines]` with a key it does not take (`disable = true`, `path = …`) is said with the file and the key. It said to run `chartbook catalog migrate`, which refuses a catalog that already has a `catalog.toml`.
- **The React site draws what Sphinx's MyST pages say, where it drew nothing.** Found by building every one of the maintainer's pipelines with `writer = "react"`:
  - A `{toctree}` inside a page is a list of links to the pages it names, under its `:caption:` (a `:hidden:` one shows nothing). It drew nothing.
  - A bare `@word` in the text ("recession @3y.") shows as written. The parser took it for a citation and the word disappeared. A `{cite}` role shows its key.
  - A notebook's ``{glue:text}`name:.1%` ``, `{glue}` and the glue directives show the values its cells glued, formatted as myst-nb formats them. They showed as code. A name the notebook glued nothing for shows the name, muted.
  - A formula whose rows carry `\tag{1}`, `\tag{2}` (an `align` block) is drawn. It showed as red TeX, "Multiple \tag".
  - A `{ref}` to a label the page does not have shows the label, and a `{doc}` link with no text shows the page's title. Both showed nothing.
- On the React site, a notebook that was not built (or could not be read) says so on its page. The page showed a grey box that never finished loading, and an error in the browser's console.
- On the React site's notebook pages, the output Plotly saves before a notebook's first figure (`init_notebook_mode`, the first `fig.show()`) is no longer drawn as an empty white box above the figure.
- On a phone, the React site's top bar cuts a long site name short, so the menu button stays on the screen. A long name pushed it off the right edge.
- On a phone, the React site's pages no longer scroll sideways. The lineage box widened a chart's, data's, model's or file's page and a pipeline's page; a title, a pipeline's ID or an asset's path with no spaces (a notebook named `01_treasury_duration_supply_ipynb`), and a long link or file path in the text, ran off the screen. They now wrap.
- On the React site, Esc closes the search after Tab has moved into its results, and closes the phone menu. Both stayed open.
- `chartbook run --snapshot` stopped for a kept asset that is not on disk named `chartbook run --remake`, which builds and makes no snapshot. Its line is now the command as it was typed, with `--remake` (`chartbook run --snapshot --remake`; `--force`, `--frozen` and `--complete` too).
- `chartbook snapshot` refused for a kept asset that is gone (`emb.csv (gone)`, or nothing built in a fresh clone) said only `chartbook run`, which then stopped for that same asset. It now says so, and to run `chartbook restore` first, or `chartbook run --remake`.
- A `chartbook.lock` whose record of an asset has a `ref` or a `location` that is not an object (a hand edit) no longer ends `pin`, `pin --check`, `path` and `store gc` in a traceback: each says the file is not one ChartBook wrote, and to restore it from git or remove it and run `chartbook pin`.
- A `chartbook.lock` that is not JSON now says what to do, as the reference says `store gc` does: where a git merge left its conflict marks in it, to take one side (`git checkout --ours` or `--theirs`) and run `chartbook pin`; otherwise, to restore it from git or remove it and pin again. It said only `Expecting value: line 1 column 1 (char 0)`.
- On Windows, a git dependency whose repository or owner has a name Windows keeps for a device (`https://github.com/acme/aux`, `aux.js`, `nul/rates`), or ends in `.`, can be cloned: its folder in the clone cache gets a `_` and a short hash (`_aux~321f6814`). The folder had the name as it was, which Windows cannot make.
- `chartbook store gc --keep-days nan` is refused. It passed the check for a negative number and kept nothing for its age, as `--keep-days 0` does.
- `data.load(…, format="pandas")` of another pipeline's Hive folder gives its keys as categories, as it does for a folder of your own. Read from the store, `year` came back as plain integers.
- `data.load` of a file that is not there yet says so, naming the dataframe (`Dataframe 'rates': …/rates.parquet: no file is there yet.`), as it does for a glob that matches nothing, rather than with the reader's `No such file or directory (os error 2)`.
- A read of a pipeline that `[dependencies]` does not declare no longer asks "Did you mean" another, declared one when the store or the catalog has the pipeline by the very name you typed.
- The reference page said a catalog read (`data.load(pipeline=…, dataframe=…)`) of a pipeline with no snapshot reads the catalog's folder with a warning. It raises an error: a catalog reads no working folder.
- A read of a folder dependency with no snapshot (`data.load`) says what to do once: "up:rates has no snapshot at or before 4f2a91c, … In ../up: commit, then run `chartbook snapshot`, or explicitly link it …". It said "has no snapshot: it has no snapshot", and named `chartbook snapshot` a second time.
- `chartbook pin` says when the newest snapshot of a dependency no longer declares an asset it pinned, or did not build it: `changed upstream: up:rates (the newest snapshot here no longer declares it)`. It said `already pinned`, and `pin --update` then dropped the pin without warning.
- A `git` dependency whose `rev` its repository does not have says `could not fetch URL: it has no revision 'v9'`. It named the address twice and ended in `.;`.
- A pin refused for a cycle in a pipeline with no lockfile yet says `No lockfile was written.`, not `The lockfile was left as it was.`
- On macOS and Windows, whose disks do not tell letter case apart, `chartbook trust ~/repos/Rates` for the folder `~/repos/rates` now trusts it. The record kept the case as typed, and every build of the folder, which resolves the case on disk, found it untrusted; `--forget` in another case found nothing, and trusting again added a second entry.
- `[catalog] recent`, `recent_days` or `recent_count` that the organization's settings file sets to what it cannot be is warned about and passed over, as every fault of that file is. It stopped every React catalog build on the machine. A wrong one in your own settings still stops the build, and the message now names the file.
- A chart whose `dataframe` names no dataframe of the pipeline stops with the file, the chart and the pipeline's dataframes: `chartbook.toml: [charts.curve]: dataframe = 'yeild' names no dataframe of the pipeline; its dataframes are: yields.` It said `Dataframe yeild not found in dataframes section`.
- `chartbook run --check` no longer prints `[site] :` for a fault of a whole table, such as `site = "react"` in the settings where `[site]` belongs.
- The docs said `chartbook catalog init` records the catalog's folder as trusted; it does not, since a catalog needs no trust. Their example of `[catalog] path` named a `chartbook.toml`, which `chartbook config` refuses: a catalog is a `catalog.toml`.
- A terminal whose locale is not UTF-8 (Latin-1, say) no longer ends `chartbook lineage` and other commands that print `├──`, `→` or `…` in `UnicodeEncodeError`: a character the terminal has no room for shows as `?`.
- `NO_COLOR` set to anything (https://no-color.org) now takes the colour out of every command's output at a terminal, errors and usage errors included.
- `chartbook restore acme/alpha:prices` typed in `acme/alpha` itself said it named another pipeline's asset. It now says the reference names this pipeline, and the name to give (`prices`), as `chartbook path` does.
- `chartbook index diff` of an index whose `versions`, `columns`, `dependencies`, `snapshots` or `date_range` is not what this version writes (another schema's, or a file edited by hand) says what changed. It ended in a traceback (`TypeError: 'int' object is not iterable`).
- `chartbook store gc --undo` no longer refuses a run because ChartBook wrote one of its own notes again since: a snapshot of the same commit made from another clone (its note of the folders that commit's snapshots were made from now gets the run's lines too), or a `chartbook pin` of a lockfile whose note `--forget-missing` had forgotten (the note the pin wrote stays). It said to move the note out of the store by hand, which would have dropped what that lockfile pins now.
- Two `chartbook store gc` runs at once on one store (two terminals, or two machines sharing it) no longer end the slower one with exit 1 and "Cannot remove the snapshot record …: No such file or directory. It is another user's, most likely": a record, an object or a note that the other run moved meanwhile is gone, as asked, and is no failure.
- `chartbook restore` hashes the store's copy before it copies it. A copy damaged at its size was put back as the asset, with nothing said, and the next snapshot took it for a new version; now the same bytes are put back from an older snapshot that holds them whole, or the asset is not put back and the command says why and names `chartbook store verify`.

### Changed — how a site looks is a setting, never a project's (breaking)

- **`writer`, `theme` and `accent_color` moved from a project's `[project]` to `[site]` in the settings**: `~/.chartbook/settings.toml`, the organization's settings file, or `CHARTBOOK_SITE_WRITER`, `CHARTBOOK_SITE_THEME` and `CHARTBOOK_SITE_ACCENT_COLOR`, read in that order, as the store is. Every pipeline and catalog one person or one organization builds now looks the same; a project no longer chooses. A `chartbook.toml` or `catalog.toml` that still sets one of them stops every build of its site, with the lines to put in the settings (a read of its data goes on):

  ```toml
  [site]
  writer = "react"
  ```

  Remove the line from `[project]` and add it to `~/.chartbook/settings.toml` once. A snapshot's site, which a catalog builds from the store, passes such lines over and takes the look of whoever builds the catalog. A theme of another writer, or a writer ChartBook does not have, stops the build and names the setting it came from; in the organization's file it is warned about and passed over instead, as every fault of that file is. `chartbook run --check` reports what a build would stop on, and a `[site]` table pasted into a project's file is said to belong in the settings (it is not taken for the v1 format). Every build says in one line which look it uses and where each part was set, and a warning about the organization's file is said once per command. A change of look rebuilds every page and a catalog's snapshot sites. A React catalog now takes any React look; a Sphinx or MkDocs catalog keeps its one.

### Changed

- A catalog's build reads its stores once, not twice: the check of the catalog's policy now uses the index the build made. On stores in a synced folder this saves several seconds a build.
- `main` is a development version between releases (now `0.6.1.dev0`), so an install from `main` never reads as a release, and `pip install -U chartbook` replaces it with the release. A new project's `chartbook>=` floor stays at the last release.
- ChartBook describes itself as package management for data science projects. The README, the documentation's home page, the package's description on PyPI, `llms.txt` and the Claude skill's description say the same thing: a project declares what it makes and what it depends on, and from that come the lockfile, the lineage, the catalog and the skill for agents. Nothing a command does has changed.

## [0.6.0] - 2026-11-30

### Read this first: upgrading from 0.5

A 0.5.2 was prepared on 2026-11-04 and never published; what it held is at the end of this release's entries, under "Earlier in this release". Two names from it that a script or code may hold are gone: `CatalogNotConfiguredError` (a catalog is now made by the first command that needs one) and `chartbook trust --members` (`chartbook trust FOLDER` trusts a folder and every pipeline under it).

**A store of 0.5 is read as it is, and no snapshot is made in it.** This version lays a store out anew (below, "the store"), and a store it makes is one ChartBook 0.5 does not read: 0.5 says its layout is a later one, and writes nothing. A store that 0.5 made is read by this version as it stands: `chartbook pin`, `pin --update`, every read, the catalog, `store ls` and `store verify` work in it, the notes of lockfiles are written where 0.5 keeps them, and 0.5's `store gc` keeps what a lockfile of this version reads (on the machine that has that lockfile it stops, says it cannot read it, and removes nothing). What this version does not do there is make a snapshot or remove anything: `chartbook snapshot`, `chartbook run --snapshot` and `chartbook store gc` stop, say so, and name `chartbook store migrate`. A plain `chartbook run` builds there as it does anywhere: a run makes no snapshot in any store, and ends with `commit, then chartbook snapshot`, which is the command such a store refuses. To make snapshots in it again, move it with `chartbook store migrate`: upgrade ChartBook on every machine that uses the store first, since an earlier one will not read it afterwards; run the command on one machine, with nothing else using the store; and, in a synced folder, let the sync finish before another machine uses it. `chartbook store migrate --dry-run` says what would happen and moves nothing.

**A store that 0.5's `store verify` called OK may fail this version's, before it is moved.** ChartBook 0.5 found a file by its hash anywhere in its pipeline's folder, and this version asks each snapshot for its own files. `chartbook store migrate` takes such a file from where another snapshot of the pipeline keeps the same bytes, and says how many it took.

**On a synced folder the move takes longer.** Measured on Google Drive for desktop on Windows, it took 40 to 55 ms a file, against 3 ms on a local disk: minutes for a store of a few thousand files, and up to an hour for one of 50,000 to 75,000. If it stops, type the command again, and it goes on where it stopped.

**Where the move would copy much, remove old snapshots first, with ChartBook 0.5.** `chartbook store migrate --dry-run` says what the store takes now and what it will take: older snapshots that share files with each other that the newest lacks are each given their own copy, and in a synced folder every copied byte is uploaded again. A snapshot that is removed first is not copied, and this version removes nothing from a store of 0.5. So that is done with `chartbook store gc` of ChartBook 0.5, from an environment that still has it (`uvx --from 'chartbook==0.5.1' chartbook store gc --dry-run`), on a machine whose lockfiles this version has not written again yet (0.5 stops at a lockfile it cannot read, and removes nothing); and then the store is moved.

**A lockfile is written again once, and 0.5 cannot read what this version writes.** The first `chartbook pin`, `pin --update` or `run` after you upgrade writes `chartbook.lock` in its new version, without its charts and notebooks, and says so. No pin moves. ChartBook 0.5, given that lockfile, says only `its schema is 'chartbook/lock/v2', and this version of ChartBook reads 'chartbook/lock/v1'`. So where your `chartbook.toml` says which ChartBook it needs, `chartbook pin` and `chartbook pin --update` raise that line, and 0.5 then says what to install, with the command:

```text
$ chartbook pin
ftsfr/fed_yield_curve: 1 already pinned
chartbook.lock was in an earlier form, which pinned every asset. It is written again without its 1 chart and 2 notebooks: they are not pinned, and are read from the snapshot the lockfile names, or from your own build of that commit where the store does not have that snapshot.
1 dataframe is pinned by its file alone: its snapshot is from before ChartBook 0.6.0, which recorded no rows, and no rebuild meets such a pin. To pin its rows: `chartbook snapshot` again in its pipeline, with this version, then `chartbook pin --update` here. Nothing has to be built again: where a table's rows can be recorded, the same commit and the same files make a new snapshot, once.
chartbook.toml: requires_chartbook is now ">=0.6.0" (it was ">=0.5.0"). chartbook.lock is of a version that began with ChartBook 0.6.0, and an earlier one cannot read it: with this line it is told to upgrade, and how. Commit the manifest with the lockfile.
Wrote chartbook.lock.
```

**A pin made under 0.5 is met by the same file only,** since its snapshot recorded no rows. A team that shares a store reads the same files as before and needs no more than the upgrade. For pins that a build of someone's own can meet (the reason for this release), the other pipeline is snapshotted again, which takes no new build.

**`chartbook run` is stricter.** It fails when its build did not write something `chartbook.toml` declares (below, "`chartbook run` builds, and looks for what it was to make"). A manifest that declares an output its build does not make yet will stop the run: take the entry out, or make it.

**`chartbook snapshot` is held against a build.** It stops where what is committed, or what is on disk, is not what the last `chartbook run` here built from and left (below, "a snapshot is held against what `chartbook run` built"). A `dodo.py`, a Makefile or a CI file that built some other way and then ran `chartbook snapshot` stops there: build with `chartbook run`, or have it run `chartbook snapshot --as-is`.

In order:

1. Upgrade: `pip install -U chartbook`, or `uv add "chartbook>=0.6.0"` in a uv project, where everyone else then gets it at their next `uv sync`.
2. Once every machine that uses a store has upgraded, move the store: `chartbook store migrate` (above). Where your catalog names several stores, one is moved at a time, by its name: `chartbook store migrate --store NAME`; typed bare there, the command moves nothing and lists the stores that have something to move, with the command for each. Until a store is moved, step 3 stops there and names the command for it.
3. In each pipeline that others pin: `chartbook run`, and then `chartbook snapshot`. The same commit and the same files make one new snapshot, which records each dataframe's rows, and the command says that is why it was made. The run comes first because a snapshot is now held against what `chartbook run` built (below): with nothing to rebuild it takes a moment. Or `chartbook snapshot --as-is`, which takes the files as they are.
4. In each pipeline that pins them: `chartbook pin --update`, which says `already pinned`, since no file changed, and then what did: `1 dataframe has its rows pinned now, as well as its file: a build of someone's own that holds the same rows meets the pin.` Commit `chartbook.lock` and `chartbook.toml` together.
5. A script that ran `chartbook pin --frozen` runs `chartbook pin --check` (below), and one that ran `chartbook update` runs `chartbook pin --update`.
6. A CI file, a `dodo.py` or a Makefile that ran `chartbook check` runs `chartbook run --check`, without `--skip-outputs` (below).

A dataframe whose file has the column pandas makes of an index with no name is told of at step 3, and is worth mending there (`to_parquet(index=False)`): with it, no later build has the pinned rows.

### Added — `chartbook store gc` keeps what it removes in the store's trash for 30 days, and `--undo` puts it back

Every fault below in which `store gc` removed a snapshot still pinned was a lockfile's note dropped or not counted, and the removal could not be undone. Now nothing is removed for good at once. What `gc` removes (old snapshots, objects nothing names, the notes it forgets) is moved into the store's trash, `_chartbook/trash/`, which nothing reads, and stays there for 30 days; each later `gc` empties older runs for good and says what that freed. Its last line reads `Moved 6 snapshot(s) and 5 object(s), 2.1 GB, to the store's trash for 30 days: `chartbook store gc --undo` puts them back.` `chartbook store gc --undo` puts the last run back (a second `--undo`, the run before), and refuses, putting nothing back, where something has been made since at one of its paths. It puts back this machine's last run first, whatever another machine's clock said, and refuses a run that has not finished and has changed in the last 15 minutes (a `gc` on another machine may still be moving things into it). `chartbook store info` says what the trash holds. In a synced folder the trash is synced too: the space comes back after 30 days.

### Fixed — three ways a file or a snapshot could be lost

- **With several stores in the catalog, a lockfile's note is no longer dropped from a store that does not show the pin just now.** A pin or a read made while one store's record of a pinned snapshot could not be read (a sync in progress, a file held open) removed this lockfile's note from that store, and the next `chartbook store gc` there removed the snapshot the lockfile still pinned. The same happened after a `git pull` that brought a lockfile whose pin had moved, before the store's sync brought the new snapshot. A note now leaves a store only when the store shows a pin that the lockfile holds no more, every record of that store can be read, and every pin the lockfile holds now is shown by some store. A pin shown only by a store that is read-only here does not count, since no note can keep it there. A note that names nothing a store holds may stay there (after `chartbook store move`, say): it keeps nothing, and `chartbook store gc --forget-note` removes it.
- **`chartbook catalog build` and `chartbook docs build` remove no file they did not write.** A `docs/`, `_docs/` or `_docs_src/` that holds anything but a ChartBook site or build tree stops the build before it changes anything, naming the folder and what it found; before, a catalog whose `catalog.toml` sat beside a hand-written `docs/` had that folder emptied without a question, `-f` or no. Each folder a build fills now carries a `.chartbook-built` file. A folder of any earlier version, whether its build finished or was stopped, is known by what only ChartBook leaves (its `cb/` pages, the `charts/` and `dataframes/` of 0.0.11 and earlier, the theme's templates), never by what Sphinx or MkDocs write in any site, nor by `conf.py`, `index.md` or `mkdocs.yml`, so a site of your own in `docs/` is refused, not replaced; `.git`, `.gitkeep`, `.gitignore`, `.gitattributes` and `CNAME` at the top of a site are kept by every build; and a folder is emptied with its `.chartbook-built` removed last.
- **`chartbook publish` never stages over the project.** `--publish-dir FOLDER` stages into `FOLDER/<pipeline id>`, so `--publish-dir ..` in a pipeline named after its folder was the project itself, and its `dodo.py` and `chartbook.toml` were overwritten. Such a target is refused before a file is written. The `chartbook.toml` it stages no longer carries `site_url = "file:///Users/…"`, a path of the publisher's disk, where the loader filled it in; a `file://` address you wrote is staged as written.

### Fixed — `chartbook store gc` removed what was still needed, in three cases

- **A lockfile on another branch is not missing.** Where a clone was checked out on a branch with no `chartbook.lock`, gc called the lockfile "cannot be found" and suggested `--forget-missing`, which then removed what the lockfile on `main` pinned. gc now asks the repository's branches and tags: what each pins is kept, and `--forget-missing` does not forget it.
- **`--forget-note` on the note of a lockfile on this machine** keeps what that lockfile pins on every branch and tag, and lets go only of what the note kept beyond that; it removed the pinned snapshot.
- **`--keep-days 0` keeps a snapshot made on a machine whose clock is ahead,** up to 7 days ahead, the only copy of a `keep = true` version among them; the tolerance had shrunk to ten minutes.

### Fixed — a notebook's Plotly figures were missing from its page

A notebook run outside Jupyter (`jupyter nbconvert --execute`, as a pipeline's `doit` runs it) with Plotly's default renderer saves each figure only as Plotly's JSON (`application/vnd.plotly.v1+json`), which neither myst-nb (Sphinx) nor mkdocs-jupyter (MkDocs) renders: the page left each figure out, and the build said so only as a warning in its log. The example `yield_curve` site's notebook 04 showed none of its three charts. The build now gives each such output an HTML form that draws it, with Plotly loaded once a page from its CDN at the version plotly.py bundles, in the copy of the notebook it renders; the pipeline's notebook is not changed. An output that has HTML already is left as it is.

### Fixed — `chartbook snapshot` in a build script

- **A `chartbook snapshot` that a `dodo.py` or a Makefile runs inside `chartbook run`'s build is refused, with what to change:** take it out of the script and use `chartbook run --snapshot`, or make it `chartbook snapshot --as-is` there. It said "Build again: `chartbook run`", the command already running, on every run.

### Fixed — `chartbook restore` puts an asset back whole or not at all

Stopped part way (Ctrl-C, a kill), it left a cut-off file, or some of a folder's files, at the declared path, and the next `restore`, `run` and `snapshot` took that for the asset. A file is now written beside its path under a name of that restore's own (`.cb-restoring-…`) and put in place once whole, never over a file that is there, and a folder's or a glob's files arrive together. Two restores at once leave the asset whole, and the one that finds it put back says it is on disk. A restore of thousands of files into a folder that is there no longer gives up on the whole asset. On a disk without hard links (exFAT and the like), a killed restore leaves no empty file at the path. A folder or glob in which a restore was cut short while its files were being put in place is not on disk: `chartbook restore` puts the rest back, and until then `chartbook run` stops, `run --check` lists it, and `chartbook snapshot` records it as not built, each saying a restore was cut short; SIGTERM and SIGHUP, like Ctrl-C, wait until the last file is in place. What a killed restore left is no part of any asset and no change in the folder; the next restore removes it, or names it where another process may still be writing it. Interrupted, run the command again.

### Fixed — several stores, and a store that is away

- **`chartbook pin --update` does not move a pin back.** With a store of the catalog unreachable (a drive not mounted), the update took the newest snapshot among the stores it could reach, which could be older than the one pinned, and wrote the lockfile. It now leaves that pin, names the store, and exits 1; a snapshot newer than the pin is still taken. The line names the ways on: mount the store and update again; `chartbook store remove NAME` for a store that is gone for good; or, to take the older snapshot now, `CHARTBOOK_STORE=<folder> chartbook pin --update KEY` with the store that has it. The catalog's first store counts as away where its folder is missing and it is no new store (this machine has seen it, the catalog sends pipelines to it, or the folder it is in is missing too); no note is written into it then, and a snapshot, a move into it, or anything else that would write to it is refused, naming the store and its folder, so its folder is not made anew where its drive is not mounted: mount the drive, or make the folder to start the store again. The `CHARTBOOK_STORE=… chartbook pin --update KEY` line says that pins in the catalog's other stores are left as they are, though it reports them lost, and carries `--project-dir` when the update was run from another folder.
- **`chartbook pin --update` names the store that is away where it holds every snapshot of a dependency,** and leaves the pins; it said the repository may have moved and called the pins lost. **When the catalog's first store is away, `chartbook ls`, `catalog build` and `store gc` say so and pass over it,** where they took it for an empty store.
- **`chartbook store move` refuses while a store of the catalog cannot be reached.** It passed over such a store, said `Moved 0 snapshot(s)`, and rerouted the pipeline all the same. It also reads the catalog, and finds out that it can be rewritten, before it copies anything, and rewrites it before it removes anything, so a catalog that cannot be written leaves every snapshot where it came from. A snapshot that several stores hold is counted once.
- **A message that sends you to `chartbook store migrate` names the store** where the catalog has several: `chartbook store migrate --store NAME`. Typed bare there, the command said only `Select a store with --store NAME`; it now lists the stores that have something to move, with the command for each.
- **`chartbook snapshot` says first when its store takes no snapshot** (one ChartBook 0.5 laid out, a read-only one, one that cannot be reached). It used to say to build with `chartbook run`, and only after the build that the store must be moved.
- **`chartbook store add NAME ./folder` reads the folder from where the command is typed,** and writes it to the catalog absolute; it read it against `~/.chartbook`. **`chartbook store export --to`** a folder inside the store is refused, however the folder is spelled (another letter case on macOS or Windows, a link), as `store import` refuses the store it goes into.

### Fixed — links

- **A build that read through `chartbook.links.toml` is no snapshot's.** Deleting the file, as the message said, and typing `chartbook snapshot` made a snapshot of files built from another pipeline's working folder, under the lineage of the pin. The run's note now says which links the build read through and which files it made, and the snapshot is refused, with the file there or deleted, until a build without it has made those files again. A build tool that makes only what is out of date (doit, make) finds nothing to do, so the refusal names the files and says to delete them first.
- **`chartbook run` builds with a link in place for a dependency that has no snapshot yet,** which is what a link is for; it stopped with `cannot be built yet`. Its pin step says which dependencies the build reads from working folders, and the run ends by saying that such a build is not one to snapshot. A line of the links file whose folder is gone, or holds a pipeline of another ID than the line is written under, stops the run before its build in one line; it was a traceback from the build's own read.
- **The `chartbook link` command a failed read prints works when pasted:** it names the folder's own ID, where it printed the dependency's key. `chartbook link` says plainly when a folder holds no pipeline, and refuses a link to a pipeline this one does not depend on, or to itself.
- **A link is found by the dependency's key or its own ID, however code spells it.** `data.load("rates:x")` for `acme/rates` read the working files of a line written under `rates`, which is another pipeline's. A line for a pipeline this one does not depend on, as `chartbook link` wrote before 0.6.0, marks no build as linked.

### Fixed — a table's rows

- **A folder of parquet files that the reader does not read as one table has no rows hash.** Where a later file had a column the first lacked, the hash left the column out: a table kept as a file a day, with a column added part-way, was called "the same rows, in other bytes" after that column changed. So has one where a later file has a column as a type the reader will not read beside the first's: other widths or units, a polars `Enum` with other categories, `date32` beside `date64`. `chartbook snapshot` says `rows not hashed:` for such a table, naming the two files; a pin of it is met by the same file only.
- **A Hive key of times of day (`k=10:00:00/`) is text under every polars.** Polars 2.2 began to read it as a time, where earlier versions failed and ChartBook fell back to text, so `data.load`, `data.sql` and the rows hash of such a table went by the installed polars, and a pin's rows made on one machine were not met on another. This repository's lockfile now takes polars 2.2, which a new install gets.
- **Two dataframes (or charts, notebooks, notes, models, files) in one `chartbook.toml` whose names differ only in letter case are refused,** naming both. On macOS and Windows they were one file in a snapshot and one page in a site: the snapshot failed with a message of the store's insides, and the site kept one of the two without a word. A snapshot already in a store with such a pair is read and built as before, with a warning.
- `1 row before` and `1 more period`, where it said `1 rows` and `1 more periods`.

### Fixed — reads that gave other bytes than the pin's, without a word

- **`chartbook lineage --rehash` hashes the copy of each pinned file that a read opens:** each snapshot's own file, under the asset's own name. It passed when any intact copy of the same bytes was in the pipeline, an older snapshot's or a twin asset's in the same snapshot, while `data.load` returned the damaged bytes.

### Fixed — the catalog and a pipeline's site

- **A pipeline whose newest snapshot has no index no longer looks empty.** Where `chartbook snapshot` said `index not recorded`, or a synced folder had not brought the index yet, the catalog and `chartbook ls` said each asset was "not in its pipeline's newest snapshot" while `chartbook pin --update` took it from that snapshot. They now say that the index is missing, list the assets by ID, and show each from the newest snapshot that describes it.
- **A repository with no remote can be chosen by its first commit.** Such a repository is told from another by its first commit, so an amended first commit, a new `git init`, or a second folder of the same name made a second repository under one ID, and `chartbook ls` and `chartbook catalog build` stopped with advice (`repository = "URL"`) it could not follow. The message now prints a `first_commit = "…"` line for each, which `catalog.toml` and a `[dependencies]` entry take, and `chartbook snapshot` says so when it makes the snapshot, asking the store nothing more; where the catalog already names another repository, it says that nothing shows the snapshot and prints the line to change.
- **`[notes.charts]` is refused when the manifest is read.** Its page would be the site's own list of charts, and the note was left out of the site without a word. A snapshot already in a store keeps its site: it is built without that note, and the catalog's build says so.
- **A project's `name`, `maintainer` and `copyright` take letters of any script (Jiří Novák, Łukasz, 金利) and the copyright sign,** as the reference said they did. `chartbook init` and `chartbook catalog init --title` refuse a name the site would refuse, and `chartbook run --check` reports one, where the first `chartbook docs build` used to. A version whose site cannot be built says the build's own error, with the field, or the file that is not there, once.
- On macOS and Windows, a catalog over two pipelines whose IDs differ only in letter case no longer removes one pipeline's version sites, and its build says that the two share their pages.
- A table of no columns has a glimpse; a `|` in a tag, a source or a provider no longer ends its table cell; a MkDocs build with a notebook leaves no `.cache/` in the project.

### Fixed — `chartbook publish`, and a new project's own instructions

- **`chartbook publish` stages every file its staged `chartbook.toml` names:** notes, models with their scores, files assets, their write-ups, series write-ups, the logo and the favicon; `chartbook run --check` and `chartbook docs build` work in the staged folder, where they stopped on files it had not copied.
- **A second publish into a folder an earlier one made empties it first,** so a notebook no longer `publishable` is not left behind; `.git` and `CNAME` at its top stay, and a folder no publish made is never emptied. The staged `dodo.py` names the project's file as `dodo.py`, not its path on your disk, and none is written for a project without one.
- **A new project's README and its pixi `test` task give `pytest`,** the command `doit run_pytest` runs; `pytest --doctest-modules` failed on every new project. With R, the README no longer says to uncomment an R task that already runs.

### Fixed — files as an editor on Windows saves them

- **A `chartbook.toml`, `catalog.toml`, settings file, `chartbook.lock` or `chartbook.links.toml` saved as "UTF-8 with BOM" is read;** it was refused as `not valid TOML … at line 1, column 1`. One saved in another encoding is refused by every command, in one line that names the file and says to save it as UTF-8.
- **A `.env` that is not UTF-8 text** (Windows PowerShell 5.1's `>` writes UTF-16) **no longer ends every command in the folder, `chartbook --version` among them, in a traceback.** `chartbook.env.get` raises `EnvFileError` on such a file, naming it.
- **A `git` dependency's files are checked out with the commit's own bytes on every machine.** With `core.autocrlf=true`, which Git for Windows sets, a committed CSV was checked out with `\r\n` and pinned at another hash, so a lockfile made on macOS or Linux was called `lost` on Windows, and the reverse. On a machine that pinned with it on: remove that repository's folders under `checkouts/` and `work/` in `~/.chartbook/git/`, then `chartbook pin --update`, and the hashes of its committed text files move once.

### Fixed — commands that messages print, and help

- `chartbook restore fc`, for a model or a chart named as a dataframe is, said it was "not declared with a path"; it now says the name it goes by (`model/fc`), as `chartbook path` does.
- `chartbook run --project-dir FOLDER`, stopped because a `keep = true` asset is missing, printed `chartbook restore` and `chartbook run --remake` with no folder; both name it now, as do the commands `chartbook run --check --project-dir FOLDER` suggests.
- `chartbook get-docs` and `chartbook data get-path`, `get-docs` and `get-docs-path` said a name the catalog has not as Python's repr of the message, the whole of it in quotes.
- `chartbook store verify`, `path`, `init`, `data get-path` and `data get-docs-path` ran the examples of their `--help` together on one line.
- The guide "Start from the Full Template" went from `chartbook init` to `git commit` and `chartbook snapshot` without making a repository; it runs `git init` before the first build.

### Added — a third site tool: `[project] writer = "react"`

A pipeline's or a catalog's site can be laid out for a React app that comes with ChartBook (the **shell**), in place of Sphinx: `writer = "react"` in `[project]`. No site tool runs and nothing more is installed: the shell was compiled when ChartBook was released and is copied beside the site's data (`site.js`, and a file per chart and per notebook), and its pages are drawn in the reader's browser. The site is still a folder of files that opens from disk or from any web server. Each chart's page shows the chart's own file as the pipeline made it, in a sandboxed frame; a pipeline's page links its newest snapshot's full site (notebooks, write-ups) under `versions/`; a dataframe's page shows its newest rows, where each of its columns has values, and how to read it; notebooks and write-ups are MyST, with math, numbered equations and their references, admonitions and the cell tags myst-nb honours; there is a page of lineage from each source to every chart and model, a search, and a dark theme. Sphinx stays the default. `--incremental` and `catalog build --watch` are refused for it, as for MkDocs. A wheel or sdist built from a checkout compiles the shell with Node (`npm`), which `hatch_build.py` runs; without npm the package is built without it, with a warning, and a wheel built from the sdist needs no Node ({design}`react-writer`).

### Added — a catalog shows what was worked on lately

A React catalog (`writer = "react"`) opens with **Recently worked on**: the pipelines with commits in the last 7, 30 or 90 days, each with its count, its newest commit's first line and a bar of each day's work, and the last ten worked on. Each name opens the pipeline's page. The commits are read from the pipeline's folder on the machine that builds the catalog (a folder you have trusted, matched to the snapshot's repository), or, with `[catalog] recent = "remote"`, from its remote; failing both, the row says the snapshots instead. `[catalog] recent_days` and `recent_count` set the window and the list; all three are this machine's settings ({doc}`reference/configuration`).

### Withdrawn for now — a store in a bucket (breaking)

- **Breaking: a store in an S3 bucket cannot be opened in this version.** 0.6.0 lays a store out anew (complete snapshots and increments, below), and a bucket has not been brought to that layout yet; it is on the {doc}`roadmap <roadmap>`. Wherever a store's URL names one (`CHARTBOOK_STORE`, `[store] url` in a settings file, a store of a catalog, a dependency's `store`), the command or the read stops with one line and contacts nothing: `The store s3://team-bucket/chartbook is a store in a bucket, and a store in a bucket is not available in ChartBook 0.6: it has not been brought to this version's store layout yet, and is on the roadmap. Use a store in a folder ([store] url in your settings, or CHARTBOOK_STORE; in a catalog, that store's url): one on a network drive or in a synced folder is shared between machines. Nothing is lost: the bucket is as it was, and ChartBook 0.5 still reads and writes it.` In a catalog of several stores every command stops with that line, which names the store and the catalog and says `chartbook store remove NAME` takes it out; a removal is not stopped by another bucket in the catalog, so each is taken out in its turn. For a dependency's own `store` the line says where that URL is (`[dependencies."NAME"] store` in the pipeline's `chartbook.toml`) and to take the line out; `chartbook lineage` stops with it too, and no longer lists it as a gap. What to do: use a store in a folder, or stay on 0.5 for a pipeline whose store is a bucket. `chartbook[s3]` still installs, and `chartbook.stores.s3.S3Store` is still there for code that makes one directly. In Python: `store.StoreNotAvailableError` (a `StoreError`).

### Changed — the store: `snapshots/`, `increments/` and `_chartbook/` (breaking)

A store a person can read ({design}`snapshots-and-increments`): a folder store this version makes has three names at its top for a person, `snapshots/`, `increments/` and `README.txt`. A snapshot's folder under `snapshots/` holds every file of it; one under `increments/` holds the files that differ from one complete snapshot, and says which (the next entry).

```text
~/.chartbook/store/
  snapshots/
    acme+rates/
      2026-11-16T091500Z_4f2a91c0e1b2/      a snapshot: every file of it is here
        _data/treasury.parquet
        _output/curve.html
        README.md
        chartbook.toml
        _chartbook/index.json
        _chartbook/snapshot.json             its record
  increments/
    acme+rates/
      2026-11-19T140200Z_9b1e22d7a0c4/      a snapshot kept as an increment:
        _output/curve.html                   only the files that differ from the one above
        _chartbook/index.json
        _chartbook/snapshot.json
        _chartbook/INCREMENT.txt             one line: the snapshot the rest is in
  _chartbook/                                ChartBook's own notes; nothing here is for a person
  store.json
  README.txt
```

And in a pipeline whose store ChartBook 0.5 made, a run builds as anywhere, and a snapshot is refused (by `chartbook run --snapshot` too, before it builds):

```text
$ chartbook snapshot
Error: The store at /Users/x/.chartbook/store has the layout of ChartBook 0.5, which this ChartBook reads and does not write. `chartbook store migrate` moves it to this version's; an earlier ChartBook will not read it afterwards.
```

- **A complete snapshot's folder holds every file of it:** every file of every asset, of its documents and of its index, each at its own path, so it can be read, copied, zipped and sent as it is. A pipeline's first snapshot is complete, and so is one where every file differs, one asked for with `--complete`, and one that `chartbook pin` makes from a repository. A later one where little changed is kept as an increment, whose folder holds only the files that differ from one complete snapshot and says which one (the next entry). Since 0.3.0 a file was kept once in its pipeline's folder, and a later snapshot's folder held only what was new: nothing but its record said where the rest was. Two files of one complete snapshot with the same bytes are now two files. The record's format is the same (`chartbook/snapshot/v2`), and each file's `kept_in` names the folder that keeps it, which for a complete snapshot is its own. A complete snapshot of a large pipeline costs its whole size.
- **Where nothing changed, nothing is copied.** The same commit, the same bytes and the same pins make no new snapshot, as before, and none of the pipeline's files is copied to find that out (a note under `_chartbook/tmp/` is made, and removed; a pin from a repository also makes an empty folder for its snapshot, and removes it): a file an earlier snapshot of the pipeline has is copied only when the new snapshot's record is about to be written (and not at all where the new one is an increment on the snapshot that has it), from that snapshot or, where its copy has gone or is damaged, from the file the run has at hand.
- **A snapshot's folder is not changed once its record is written.** Each complete snapshot has its own copy of every file, so one folder can lose a file another still has (a sync that has not brought it, a file removed by hand). Since 0.3.0 a file the store had lost was put back where its record says; now no run and no pin writes into a snapshot that is there. Before a run says `No new snapshot` it asks of each snapshot of the same files, the newest first, whether it is whole, its own files at the sizes its record says, one question for each, and stands on the newest that is. Only where none is whole does the run make a new snapshot from the files at hand, leave the others as they are, and say which file the newest lacks: `The same files as the snapshot made 2026-11-19 14:02 UTC (2026-11-19T140200Z_4f2a91c0e1b2), which lacks _data/treasury.parquet in the store: this one is whole, and that one is left as it is.` The new one says that `chartbook run` built its files if that one said so. A pin of a `git` dependency whose bytes the store has lost puts them in a snapshot of its own in the same way, and adds nothing only where one snapshot of that pipeline holds every asset it would put, whole: never where each file is somewhere, in one snapshot or another.
- **`chartbook store verify` checks each snapshot for itself.** It reads every file of every snapshot where that snapshot's record says it is (its own folder, or, for one kept as an increment, the folder of the complete snapshot it builds on) and names every one that is missing or has other bytes, with the snapshot whose folder it is in or missing from, a snapshot's files together, though another snapshot has the same bytes: `_data/treasury.parquet is not in the store (the snapshot 2026-11-19T140200Z_4f2a91c0e1b2)`. Ahead of those lines it says what they add up to, since on a store that has lost many files they run to thousands: `2 file(s) of 1 snapshot(s) are missing or are not what their records say. By snapshot, and then each file:`, and one line for each such snapshot with its pipeline, its folder's name and how many files. A folder that files are missing from and that has no record (one cleared in a store of 0.5, a complete snapshot that has gone while increments still name it) is said to be that, `(the folder 2026-10-30T053455Z_9b1e22d7a0c4, which has no record)`, since `store ls` names the snapshots that lack those files and that folder is none of them; its count line names the one whose record keeps the files there, `(a folder with no record; the record of 2026-11-19T140200Z_4f2a91c0e1b2 keeps them there)`, the newest where several do, with how many more. And a record that cannot be read is named on a line of its own, with why, where it was passed over without a word: `The snapshot record … cannot be read: it is not JSON (…), as a file is that a sync has brought part of. Nothing of its snapshot is checked.`
- **While a snapshot that stays lacks a file of its own, `chartbook store gc` removes no snapshot of its pipeline,** since a read of the one with the hole is handed another snapshot's copy. It names the pipeline, the snapshot and the first such file, says why that snapshot stays, and what to do: `Nothing of acme/rates is removed: its snapshot 2026-11-19T140200Z_4f2a91c0e1b2 lacks _data/treasury.parquet, and stays because it is the newest of its pipeline.`, then to wait for a sync that is still bringing it, that `chartbook store verify` lists everything missing, and when a snapshot that has lost a file for good goes, which is by the reason it stays: once a newer snapshot of its pipeline is made, once no lockfile pins it, with `--forget-missing` for a lockfile that cannot be found, with `--aggressive` for a branch, a tag or a label, or once its asset is no longer marked `keep = true`. A snapshot that is itself to go holds nothing back, and bytes in another pipeline never count. And a snapshot that holds an asset a lockfile pins goes only when a snapshot of its pipeline that stays holds that asset intact: `store gc`, and its dry run, read and hash that asset's copy in every snapshot of the pipeline that stays and names it, since a read may be handed any of them, and where one has other bytes than its record says nothing of the pipeline goes, said in the same lines (`Nothing of acme/upstream is removed: in its snapshot 2026-11-19T140200Z_4f2a91c0e1b2, data/steady.parquet is no longer what its record says (now sha256:…), and it stays because it is the newest of its pipeline.`). Only where a copy would go is anything read, each file once per plan. A plain `store gc` makes two plans, one before the question and one when it removes, and so reads each twice; `lock.carry_out_gc` and `lock.run_gc` always plan again reading, whatever plan they are handed. The line a snapshot ends with reads nothing.
- **Before a snapshot is said to be in a store already, its own files there are read and hashed.** `chartbook store move` removes nothing from the source where the target's own snapshot of the same moment has a file missing or with other bytes, at the same size or not, and says which store, which snapshot and which file. `chartbook store import` says the same of a snapshot the store has and not whole (`Refused: acme/rates at 4f2a91c, made 2026-11-19T14:02:00Z: the store has it already, in 2026-11-19T140200Z_4f2a91c0e1b2, and not whole: _data/treasury.parquet is not in the store`), imports nothing over it, and exits `1`; its way out is to import again once the sync has brought the file, or, where the file is lost, to remove that snapshot's folder, which it names in full, and import again. It names the removal only where what is being imported was read and is whole; where that is not whole either it says to keep the folder. `store verify` lists a hash a record names without saying where its files are. A record that names an asset and does not say where its files are is not whole, for a run, for `store gc`, for `store move` and for a pin; and `store move` asks the target once more, by hash, after its copies and before it removes anything. A run that sends its snapshot to several stores stands on one (`No new snapshot`) only where it is whole in each of them that has it: where another store's copy of it lacks a file, that one is not stood on, as where it lacks one in the first store. An older one of the same files that is whole in each is stood on, and where there is none the run makes a new snapshot, which every store then holds whole, and names the store and the file: `The same files as the snapshot made 2026-11-19 14:02 UTC (2026-11-19T140200Z_4f2a91c0e1b2), which lacks _data/treasury.parquet in the store at /shared/store: this one is whole, and that one is left as it is.` The run after that stands on the new one. A store that has no record of the snapshot is sent it whole, as before. A copy there with other bytes at the size its record says, which only reading it shows, stops the run with that store, that snapshot and that file named, and nothing is written over it.
- **An asset of a pipeline is read only from that pipeline's own snapshots.** A read through a lockfile (`data.path`, `data.load`, `chartbook path`) is handed the pinned snapshot's own copy while that snapshot is in the store and holds the asset whole, so its path stays the same until the pin moves; for a `git` dependency, whose entry names a commit and no snapshot, the copy in the newest snapshot of that commit. Where the pinned snapshot is gone or has lost a file, the read is handed the newest snapshot of that pipeline that holds the asset whole, and never another pipeline's copy, whatever its bytes: where no snapshot of that pipeline holds it whole, the read stops and says so. A version of a model read by its hash (`models.path("m@7f3a9c2e41b0")`, in its own pipeline or through a lockfile), or by a label in its own pipeline (`models.path("m@champion")`), is handed the copy in the newest snapshot that holds it, so its path changes when a later snapshot holds that version too, though no pin has moved. A label read through a lockfile is the pinned snapshot's own copy where that snapshot holds the version, and the newest holder's where it does not. A lockfile entry that names no pipeline (one written before 0.3.0) is asked of the whole store, by a read and by `pin --check` alike, and never of a pipeline guessed from its folder. `chartbook store gc` counts as a holder of a pipeline's asset only that pipeline's snapshots, and keeps the newest of them: a read is handed the copy gc keeps, and gc keeps the copy a read is handed. The list of what is not in your store, which `chartbook run` and `chartbook pin` print, counts a pinned file as there by the same rule: a pipeline whose pinned bytes this store has only in another pipeline's snapshot, or in a snapshot of its own that is not whole, is on the list to build.
- **`snapshots/` where `pipelines/` was, and ChartBook's own notes under `_chartbook/`:** `_chartbook/roots/` (the notes of lockfiles, which the messages of `store gc` name), `_chartbook/origins/`, `_chartbook/tmp/`, and `_chartbook/unowned/` where `pipelines/+unowned/` was. `store.json` stays at the top and says `chartbook/store/v3`. A `README.txt` at the top, written once when the store is made, says what `snapshots/`, `increments/` and `_chartbook/` are; the one in each pipeline's folder under `snapshots/` says that each folder is a complete snapshot, the one under `increments/` that a folder there is not the whole snapshot by itself, and both that a snapshot is removed with `chartbook store gc`.
- **A store that ChartBook 0.5 made is read as it is, and not written.** Reads through pins, `chartbook pin` and `pin --update`, the catalog, `store ls` (each snapshot complete or an increment, as in any store), `store info` and `store verify` work in it, and the notes of lockfiles are written where it keeps them. Making a snapshot in it, putting an object in it and removing from it do not happen. `chartbook snapshot`, `chartbook run --snapshot`, `chartbook store gc`, and a `store move` or `store import` that would write to it or remove from it, stop with the error above (`run --snapshot` before it builds, ending `Nothing was built.`), and a plain `chartbook run` builds, exits `0`, and ends with the two lines above. `chartbook store migrate` moves it (below).
- **A folder with the folders of 0.5 in it and no `store.json` is a store of 0.5, not an empty folder.** Where `pipelines/` holds a snapshot's folder, with its files or before a sync has brought them, or `roots/` holds the note of a lockfile, the `store.json` has not arrived yet or was removed. No store of this layout is made over it: it is read as a store of 0.5 is, `chartbook pin` writes its note where 0.5 kept them, and making a snapshot in it stops with a message of its own, which says what was found (`no store.json, and holds a roots/ folder with notes in it`), that the `store.json` may not have arrived yet, and the way out: if the folder is no store of 0.5 any more, remove what was named and try again; if it is one whose `store.json` is lost for good, put one back that holds `{"schema": "chartbook/store/v2"}`.
- **A folder with both layouts in it is neither read nor written.** A `store.json` that says `chartbook/store/v3` over a `pipelines/` folder with snapshots in it, or one that says `chartbook/store/v2` over a `snapshots/` folder with snapshots in it, would pass the others' snapshots over without a word: most likely this version wrote into a store of 0.5 before its `store.json` had arrived. A folder with no `store.json` and snapshots under both `pipelines/` and `snapshots/` is the same case, and is refused in the same words. Every command that reads the store says so, `store info`, `store migrate` and `chartbook ls versions` among them (`store info` exits `1` where one store among several is not read; `chartbook ls` and each of its listings say it as a plain error and exit `1`), and the message says how to part the two with the store of 0.5 staying where every machine expects it: move `snapshots/` and `_chartbook/` out into a folder of their own, beside a `store.json` that says `chartbook/store/v3`, and see that the `store.json` left behind says `chartbook/store/v2`.
- **`chartbook store gc` removes a snapshot with its whole folder.** No folder stays behind with a `CLEARED.txt` and the files later snapshots kept in it. What only the removed snapshots hold goes with them at once, where before an object stored in the last hour was spared until the next `gc`; an object no pipeline owns, and one a snapshot that stays holds, are spared for an hour as before. The size it says before it asks is of everything that would go, which counts a removed snapshot's own copy of a file that a kept snapshot has too, in a snapshot's folder and in one a pin made from a repository (`Would remove 6 snapshot(s) and 5 object(s) that nothing names, 2.1 GB:`), and so does the line after a snapshot or a catalog build. Its last line says what was removed and freed, counted from what is gone from the store (`Removed 6 snapshot(s) and 5 object(s), 2.1 GB.`), after a line for each thing kept after all, with why: `Kept after all: acme/rates at 4f2a91c, made 2026-08-02 06:00 UTC: a lockfile pins it`. A snapshot that `chartbook pin` made from a repository is listed, asked about and counted as any that goes (`Would remove 1 snapshot(s) a pin made from a repository and 1 object(s) that nothing names, 4.1 KB:`, with a line for it, and `Removed 0 snapshot(s), 1 snapshot(s) a pin made from a repository and 1 object(s), 4.1 KB.`), and the line after a snapshot says it too. Each reason gc gives for keeping a snapshot that lacks a file has its own way out.
- **`chartbook store ls` says `complete` or `increment`** of every snapshot, with what its folder holds, in every store. The words of 0.5.0, standalone and shared, are gone: a snapshot whose folder holds every file of its version is complete, and one that keeps files in another's folder is an increment. The size on a line is its record's, so a snapshot that lacks files its record names (not in the store, or not at their size) says how many of how many, complete or increment alike (`2.1 GB here, lacks 38 of its 44 file(s)`), and a line below the listing names `chartbook store verify`, which says which. A size counts a file once, however many of a pipeline's assets name it: where a folder is declared as one asset and a folder inside it as another, the line said twice what the folder holds.
- **A folder store reads snapshots kept as increments.** An increment's folder is `increments/<pipeline>/<snapshot>/`. It holds the files that one complete snapshot of its pipeline, under `snapshots/`, does not have; its record lists every file of its version with the folder that keeps it, names that snapshot (`"stored": {"builds_on": "2026-11-16T091500Z_4f2a91c0e1b2"}`, at the top of the record and not among what the snapshot is), and `_chartbook/INCREMENT.txt` says the same in one line for a person. `chartbook snapshot` makes one where little changed (the next entry), and `chartbook store migrate` leaves them in a store of 0.5 that it moves. Reading one is all there: a pin, a read, `pin --check`, the catalog and lineage take an increment as the snapshot of its pipeline that it is; `store verify` reads each of its files where it is, and names an increment of a snapshot the pipeline also has complete; `store gc` removes an increment with its own folder and nothing of the one it builds on, removes increments before complete snapshots, and keeps a complete snapshot while an increment that stays builds on it (`an increment that stays builds on it`, with its way out); `store move`, `store import` and `store export` copy each complete snapshot and then the increments on it, an increment whose complete snapshot is not copied and is not in the target being written complete, so that `store export --latest` is one complete snapshot. Where the snapshot an increment builds on is gone, every file it kept there is missing, and what its own folder holds is still read. In Python: `Store.builds_on(record)`, `FolderStore.begin(..., builds_on=)`, `KeptRecord.increment` and `.builds_on`, `store.BuiltOnGoneError`, `lock.BUILT_ON`.
- **`chartbook store migrate` moves a store of 0.5 to this layout.** Upgrade ChartBook on every machine that uses the store, run it on one of them, and let a sync finish before another machine uses the store. In each pipeline the newest snapshot its owner made becomes complete under `snapshots/`, every other one its owner made an increment on it under `increments/`, and a snapshot a pin made complete. Files change folder by rename and are not read, so nothing is uploaded again for them. A file two folders must each hold is copied, hashed as it is written, and in a synced folder uploaded again. The copies are few where the snapshots of a pipeline share their files with the newest; where older snapshots share files with each other that the newest does not have, each of them but one is given its own copy, since an increment builds on one complete snapshot (on one real store, 31 GB of 43). Where much is copied (a hundredth of the store, or 100 MB), the lines say what the store takes now and what it will take, which snapshots are given the copies, the largest first, and that a snapshot removed before the move with ChartBook 0.5's `store gc` is not copied. A record is rewritten only in `stored`. Last, what is left of `pipelines/` (the old records, the notes, every file no record names, a second copy of a file whose bytes are moved in from another place a record names, a sync's second copy of a folder) is moved aside in one rename, to `_chartbook/left-by-0.5/pipelines`, which is where to look first when the last lines say that files are missing; the move removes nothing but its own journal and what is in its own folder `_chartbook/moving/`, where every file it writes is written first (no file anywhere else is taken for one of its own, whatever its name), and never renames a file onto one that is there: a file already where a record's file goes stays, the one at the old place goes aside with the old folder, and both the dry run and the last lines say so, for `chartbook store verify` to say whether what is in place is right. A rename that Windows refuses for a moment, while a virus scanner, the indexer or a sync client holds the file, is tried again for two seconds, with a look before every try, and never lands on a file that came to be there meanwhile. `--dry-run` says what would happen in counts and sizes; the run says the same, asks once, and says what it did. What ChartBook 0.5 could read, the moved store holds. A folder that holds files and has no record does not stop the move: the files in it that a record names are moved with that record, the rest goes aside, and the lines name the folder, and say to wait where a sync may still be bringing its record. A file that is not where its record says is taken from where another snapshot of its pipeline keeps the same bytes, as 0.5 found a file by its hash anywhere in its pipeline's folder, and the lines say how many were. A second record of a snapshot (in a sync's second copy of its folder, `<name> 2`) and a second copy of a pipeline's whole folder go aside and are said as that, and nobody is told to make anything again. Missing files, those that no record's place holds, are said first and by snapshot, how many of how many in each, and by the folders they are under (wherever the lines say which files, they say the folders, each with how many, and no names: `_data/llm_cache/ (58,196), _output/ (7)`), with what to ask before saying yes: if a sync may still be bringing them, wait, since a file that arrives after the move goes aside and does not reach its snapshot. Whatever was true before a move and would stop it half way is found before the first step and said with its way out: a record that cannot be followed, a snapshot being made, a link at any depth on the way to a file a record names, a locked file, a file that must be copied and that this user may not read, a folder that may not be written (the old folders at the top among them, which are moved themselves), a file where the move makes a folder, two names the disk does not tell apart, too little room, a path too long. A file a record names that is missing stops nothing, and neither does one to be copied that has its size and not the bytes its record says: it is copied as it is, and the last lines name it. Every plan is made from the folders as they are, so a move cut short goes on by running the command again, whatever became of its journal; while the journal is there every other command on that store says `A move of the store at … to this version's layout was cut short, or is still running.`, and one another machine began stops this one's move. With the journal gone, a store whose `store.json` says 0.5 over folders of this layout is refused by every other command, which names this one; none says to take a folder out of the store. This command tells such a store to wait for a sync before it asks anything, and so it tells one whose old folder is aside already where no journal of this machine says the move was its own. The snapshot the others build on does not change once a move has begun, and a move cut short after its last step, its old folder aside and `store.json` not yet written, is finished as a moved store is. A moved store that still has the move's own folder `_chartbook/moving/` (a move killed as it ended) is one the command has something to do in: it removes the folder. The last lines say what the whole move came to by what its journal carries, and leave out what went with a journal that is gone. The command can be run again on a moved store, and is the remedy where a machine that had not been brought the move wrote at its top afterwards: its notes are merged under `_chartbook/` (one the store has stays, and of two notes of one lockfile the later), and `pipelines/` goes aside whole, each snapshot there that the store does not have named, to be made again with this ChartBook. A store made by 0.2 is moved to the layout of 0.5 by the first run, as before, and on by a second. In Python: `chartbook.migrate_0_5` (`plan`, `check`, `run`, `MoveError`).
- **`chartbook store export` writes `FOLDER/snapshots/<pipeline>/`,** and `FOLDER/increments/<pipeline>/` for the snapshots the store keeps as increments, each in the form it has (the entry above), and `store import` takes that, a store, or one pipeline's folder from one. A folder that 0.5 exported, or a pipeline's folder copied out of a store of 0.5, is still taken in, each snapshot written complete. `store move` copies each snapshot in the form it has and leaves no folder of the pipeline in its source.
- **A bucket keeps the layout of 0.5 for now** (`s3://…`): each file once, `pipelines/` and `roots/` under its prefix, and `store ls` in the words of 0.5. A folder store of this version copied into a bucket is not that bucket's store until the bucket has this layout too, and the message says that it is one.
- In Python: `store.FolderStore.check_writable()` raises `store.EarlierLayoutError` (a `StoreError`, with the store in `.store`) for a store of 0.5, and `earlier_layout()` says whether it is one; `Store.check_writable()` does nothing for any other store. `store.FOLDER_SCHEMA` is `chartbook/store/v3`, and `store.SCHEMA` stays `chartbook/store/v2`, the layout of a bucket and of a store of 0.5. `FolderStore.pipelines_path()` and `roots_path()` say where the pipelines' folders and the notes are. `Store.files_left(hash, without)` says where an asset's files would be once the snapshots with those records were removed, and `lock.GcPlan.freed_bytes` is what a plan would free (`size_bytes`, of the objects nothing names, and `copies_bytes`, the total of `copies`). `Store.holes_of(record)` lists the files a snapshot names and does not itself have, and `Store.holes_left(without)` the pipelines `gc` removes nothing of (`GcPlan.held_back`, with `lock.HELD_BACK` for why). `lock.carry_out_gc(plan, store)` returns a `GcDone` (what was removed and freed, and what was kept after all); `lock.run_gc` returns its two counts as before. `PendingSnapshot.at_hand()` says which of the files it was given are to stay where they are until it is written. `Store.has(hash, pipeline)`, `Store.incomplete(…, pipeline=)` and `Store.verify(hashes, pipeline)` ask that pipeline's own snapshots alone, as `chartbook lineage` now does of each snapshot it walks; `Store.holds_whole(pipeline, hashes)` says whether one snapshot of a pipeline holds all of those assets whole; `Store.verify_snapshot(record, hashes)` reads and hashes one snapshot's own files; `transfer.NotWholeThere` (a `StoreError`) is what a copy of a snapshot raises where the target has it and not whole; and `lock.PinReport.pipelines` names the pipeline each dependency's pin is of. `lock.plan_gc(hashed=True)` is the plan that reads the copies a removal would leave a read with (`GcPlan.not_intact` names the pipelines held back by one, `lock.HELD_BACK_OTHER_BYTES` is why), `GcDone.pinned` counts the snapshots a pin made that went, `Store.verify_snapshot(record, hashes, only=True)` reads those assets alone, and `SnapshotReport.not_whole` has a third part, the store the file is missing from where it is not the first. `FolderStore.verify()` with no hashes checks every snapshot's own files; with hashes named it says, as before, whether the store has each intact somewhere.
- **For a store plugin:** `Store.files` takes one more argument, `snapshot=(commit, made_at)`, either of which may be `None`: the snapshot a read prefers the copy of. A store that keeps each file once accepts it and ignores it; one whose `files` does not take it raises `TypeError` on a read through a lockfile. `Store.incomplete` takes `pipeline=` in the same way, and `Store.verify` a second argument, the pipeline, and `Store.holds_whole` and `Store.verify_snapshot` have defaults that suit a store that keeps each file once. `Store.holes_of` takes a second argument, `asked`, a dictionary a listing hands to each call so that a file several snapshots name is asked about once; a store that lists snapshots (`records`) and has its own `holes_of` takes it, and may ignore it.

### Added — notes of every branch and tag; a one-pipeline gc reminder; forget one note

For `chartbook store gc`, as {design}`snapshots-and-increments` has it under "Where it stands":

- **A note of a lockfile names what every local branch and tag pins.** Each `chartbook pin`, `pin --update`, `run --frozen` and read through a lockfile, when the project is in a git clone, asks every tip of `refs/heads` and `refs/tags` for that lockfile (`git show <tip>:…/chartbook.lock`) and records those pins too. Each pin in the note carries the dependency's pipeline ID. The note is replaced only when git answered for the whole clone (every tip's lockfile resolved or clearly absent); a partial answer is merged into the note that is there, so pins are not dropped. A tip that is not checked out holds only the snapshot its lockfile names, never another of its commit. As before, the live lockfile on this machine is also read, and only adds.
- **After `chartbook snapshot` (and `run --snapshot`), the line about `store gc` is of this pipeline.** It says what gc could remove of the pipeline that was just snapshotted, and removes nothing. A catalog build's line, and `store info`, stay of the whole store.
- **`chartbook store gc` says which note holds a pin,** as `_chartbook/roots/<name>` beside the reason a snapshot stays for a note. **`--forget-note NAME`** forgets one of this machine's notes (the name gc prints), then plans as usual; another machine's note is refused, and removed by hand once no machine needs it.

### Added — `chartbook snapshot` keeps a snapshot complete or as an increment, and decides which; `--complete`

The store's next step ({design}`snapshots-and-increments`): a snapshot where little changed is kept in less room. A pipeline's first snapshot is complete, and so are one a pin makes from a repository and one asked for with `--complete`.

```text
$ chartbook snapshot
acme/rates at 4f2a91c: 2 asset(s) in the store
Snapshot made: 5 files, 23.0 MB.
A pipeline that depends on this one gets it with `chartbook pin --update`.

$ chartbook snapshot          # later: the chart was drawn again, and the table is the same file
acme/rates at 9b1e22d: 2 asset(s) in the store
Snapshot made, kept as an increment: 2 of 5 files, 409.6 KB. The rest is in the snapshot made 2026-11-16 09:15 UTC.
A pipeline that depends on this one gets it with `chartbook pin --update`.

$ chartbook snapshot --complete
acme/rates at 9b1e22d: 2 asset(s) in the store
Snapshot made: 5 files, 23.0 MB.
  /Users/x/.chartbook/store/snapshots/acme+rates/2026-11-20T101500Z_9b1e22d7a0c4
```

- **A snapshot is kept as an increment until the increments since the last complete snapshot, with this one, add up to the size of a complete one. Then it is a complete one,** and its line says so (`Snapshot made: 5 files, 23.0 MB. The increments since the last complete one had added up to its size.`), where this snapshot alone is less than the whole: one where every file differs says only what it holds. What the increments have added up to is kept in their records, and is the largest count that any increment on that complete snapshot carries, whatever the dates of the two (a machine whose clock is ahead or behind makes increments too); the count is of what snapshots made in this store copied, so an increment copied in from another store (`store move`, `store import`) carries none, as one `store migrate` wrote carries none, and the next snapshot counts from what this store's own increments carry. An increment's folder, under `increments/`, holds the files that the complete snapshot it builds on does not have, told by their bytes and their size whatever their names; that snapshot is the newest complete one of the pipeline in that store that its owner made, of the same repository, whole and not dated in the future. A size is the bytes of the files a snapshot's record lists: its assets' files, its documents and its index. So the first snapshot of a pipeline is complete, one where every file differs is complete, and no more is ever copied than a complete snapshot every time would copy. Nobody chooses, and nothing is set in `chartbook.toml`.
- **Nothing changes for whoever reads or pins.** A pin names a snapshot, and one kept as an increment is pinned, read, listed and shown in the catalog as any other. The lockfile says nothing of how a snapshot is kept. What a reader may notice is where a file is: one that an increment keeps in the complete snapshot it builds on is handed out there, under the name it has there (`data.files`, `assets.files`), as a bucket and a store of 0.5 hand files out; `data.load` and `data.sql` read a dataset by its paths inside it, wherever each file is kept.
- **Breaking, for a script that reads the last lines: they are two, and the first says how the snapshot is kept.** `Snapshot made. A pipeline that depends on this one gets it with `chartbook pin --update`.` was one line. The first now carries a count of files and a size, and the second is the sentence about `pin --update`. `chartbook run --upstream` says the same first words of a pipeline it snapshots for the run to pin (`Snapshot made: 5 files, 23.0 MB, for what depends on it in this run to pin.`).
- **`--complete`,** on `chartbook snapshot` and on `chartbook run --snapshot`, makes a complete snapshot whatever the store would choose and prints its folder, for a folder that stands by itself: to look at, to copy, to hand to somebody. Where the newest snapshot of the same commit, files and pins is an increment, it makes a new, complete one beside it; without the option there is no new snapshot, since nothing changed. Where that one is not an increment, it is named in place of a new one only where it is complete by what its record is (not one that keeps files in another snapshot's folder, as a pipeline's folder that 0.5 laid out does) and each of its own files, read and hashed, is what its record says: so the folder `--complete` names has been read, and one damaged at the same size is not handed on. Without the option no file is read. A plain `chartbook run` makes no snapshot, and refuses the option: ``--complete goes with --snapshot: `chartbook run --snapshot --complete`.``
- **Each store decides for itself.** A snapshot sent to several stores is kept in each as that store's own snapshots have it, and a line names a store that keeps it the other way (`Store team keeps it complete: 5 files, 23.0 MB.`). The record is the same in both but for `stored`, where a store says how it keeps a snapshot.
- **What the store promises is kept.** Nothing is written into a snapshot whose record is written: an increment is never completed in its place, and its `_chartbook/INCREMENT.txt` is now written before its record. An increment builds on one complete snapshot and never on another increment, and its record is written only while that snapshot's record is there. If the snapshot it was to build on goes, or loses a file, before this one has a folder, the snapshot is written complete; so is one with a file of its own that would not fit under `increments/` where it fits under `snapshots/` (Windows without long paths: the name is one letter longer), and no folder is made under `increments/` before that is found. A copy that keeps an increment's form (`store move`, `store import`) writes it complete in the same two cases. If that snapshot goes once this one's files are in its folder (a `chartbook store gc` at that moment), the command stops, leaves nothing of the new snapshot, and says `Run the command again.`, whichever it was: a snapshot, a move or an import. Which kind it is, is decided from the hashes and sizes its record is about to carry, and no file is read to decide. So **an increment takes the files of the snapshot it builds on by that one's record and their sizes on disk:** a snapshot with a file missing, or at another size, is not built on, and a copy damaged at the same size is named, not replaced. That is the trust a pin, a read and `No new snapshot` already give the store, and reading the whole of a snapshot to build on it would cost what the increment saves. `chartbook store verify` finds such a copy, and `chartbook snapshot --complete` ends with a complete snapshot every file of which has been read and checked: it writes every file again from bytes it has checked, or, where the snapshot of these same files that is there is complete and reads right, names that one and writes nothing.
- **`chartbook store gc` keeps a complete snapshot while an increment that stays builds on it,** as it has since increments were read. With increments made every day, an old complete snapshot stays for as long as the newest one builds on it, and goes after the next complete one. Its help and the reference's table of reasons list that reason with the others. Where a complete snapshot has lost a file that increments keep in it, `store gc` names that snapshot, the one whose folder the file is missing from, as `store verify` does, with the way out that is true of it; and `store verify` says the file once, under the name it has in that folder whatever name each increment has for it, with how many snapshots lack it with that one: `_data/treasury.parquet is not in the store (the snapshot 2026-11-16T091500Z_4f2a91c0e1b2), and 2 snapshots kept as increments on it keep it there`. Where the complete snapshot has itself gone from the store, `store gc` names the newest increment that kept the file there, which the store still has, and `store verify` the folder that has gone. The way out for a snapshot that stays as the newest of its pipeline, or for an asset marked `keep = true`, names `chartbook snapshot`, which makes a snapshot, where it named `chartbook run`, which no longer does.
- **`chartbook pin` names `chartbook pin --update` as the way on from a lost pin only where the newest snapshot is whole.** Where the newest is an increment on the same complete snapshot, it lacks the file too, and an update would move nothing.
- **The store's `README.txt` names `increments/`,** beside `snapshots/` and `_chartbook/`, for whoever opens the folder; it says "complete" of a folder under `snapshots/` only. It is written once, when a store is made, so a store this version made before says nothing of it.
- **`chartbook store export` says which folder to send.** An increment's files are in two folders of an export, `snapshots/` and `increments/`, so the last line names the export's folder where it holds one, and `FOLDER/snapshots` where every snapshot in it is complete, as before. `--latest` is one complete snapshot, as before.
- **A large table that grows by date is better written as a folder partitioned by year.** The store compares files: a table in one file changes whole when a day is added, and a folder by year changes in its newest part alone ({doc}`guide/depending-on-pipelines`).
- **Fixed, where the store read increments already.** A snapshot under `snapshots/` that keeps files in another snapshot's folder (a pipeline's folder that ChartBook 0.5 laid out, copied in by hand) is not complete, and nothing builds on it: taken for complete by its folder, it stopped the writer. Two snapshots made at one instant are two, whichever way each is kept: an increment made at the instant of a complete one was taken for that one kept twice, and not listed. And a file in an increment's own folder whose name a sync wrote in the other of Unicode's forms is found when a later snapshot asks whether the store has it.
- In Python: `snapshot.make(..., complete=True)`; `snapshot.to_be_kept(store, snapshot, complete=False)` is the rule, and `snapshot.as_kept(store, snapshot)` what a record says, each a `snapshot.Kept` (`files`, `size_bytes`, `builds_on`, `rest_made_at`, `own_files`, `own_bytes`, `increments_bytes`, `added_up`, `folder`, and `.increment`); `SnapshotReport.kept`, `.asked_complete` and `.kept_otherwise`. An increment's record carries the bytes of the increments made on its complete snapshot up to and with itself, beside what it builds on: `"stored": {"builds_on": "2026-11-16T091500Z_4f2a91c0e1b2", "increments_bytes": 430152}`, read as `KeptRecord.increments_bytes`; `KeptRecord.complete` says whether a record is a complete snapshot's. `FolderStore.begin(..., undecided=True)` begins a snapshot whose kind is said once every file is put (`keep_as_increment(builds_on, increments_bytes)` on what it returns), and `transfer.copy_snapshot(..., decides=True)` copies one into a store that decides for itself; `run.run(..., complete=True)`.

### Changed — a snapshot of a table in many files asks the store little

For a store in a folder that a sync service keeps, where each question of the disk takes the better part of a millisecond. A table kept as a file a day is thousands of small files, and a snapshot of it that adds twenty is kept as an increment: twenty files are copied. It still asked the store 26 questions for each file it did not copy, and read every one of them back. On Google Drive for desktop on Windows that was 22 to 29 seconds for a table of 500 files, whether 21 files were copied or 422.

It now asks 4 for each: whether the file is a link and how large it is, as the snapshot's kind is decided and once more before its record. Counted on a table of 2,020 files with 20 new, on a local disk: 8,553 questions of the store where there were 53,349, and no file of the table read from it where all 2,020 were. Not yet timed on a synced folder.

- **The line about a dataframe's rows** (`60 new rows, through 2026-11-11; earlier rows unchanged`) is told from the table in the pipeline's folder, where its rows were hashed a moment before, and no longer by reading the table back from the store. The line is the same; the folder is read a second time for it, where the store was. If the folder has changed since its files were put (a build under way again), the store's copy is read as before. What is read in the folder is said and is not remembered: the first `chartbook pin --update` that asks about that snapshot's rows reads the table in the store, once.
- **The rows a record says are those of the files that were put.** A dataframe's rows are hashed in the pipeline's folder once its files are put. If a build writes the table again in that moment, the record now says nothing of the rows, and the command says `rows not hashed this time (its files in the pipeline's folder changed while the snapshot was made)`; it used to record the rows of a file the snapshot did not hold.
- **`chartbook store gc` during a snapshot.** A snapshot being made noted each file of an earlier snapshot that it used, one line a file, and now notes that snapshot's folder, once. A `store gc` on the same machine removes nothing from a folder so noted until the snapshot is written or let go, where it used to keep the noted files alone. As before, it may clear that snapshot's record; an increment that was to build on it is then written complete, or stopped with `Run the command again.`
- **A file that the store has lost is found before the record, not as it is put.** When a file is put, the records say whether the store has its bytes. One that a record names and the store has lost is found by the two looks before the record, while the pipeline's own file is at hand, and the snapshot is written complete with it. Before a snapshot stops for want of a file's bytes, every copy of them that the pipeline's records name is tried. Where the store has no whole copy and the pipeline's own file has gone or changed since it was put (a build under way again), the snapshot stops with `Run the command again.`, where it used to be written from the bytes taken as the file was put.
- **The line about `chartbook store gc`** looks at no file of a snapshot: it goes by the records. It no longer walks every pipeline's folder, nor asks whether each snapshot that stays holds its files, each of which asked the disk about every file of many snapshots at each snapshot of any pipeline. In a healthy store it says what it said. It may now count a snapshot that `chartbook store gc` would hold back because a snapshot of its pipeline that stays has lost a file; `chartbook store gc --dry-run` and the real one look as before, and are exact.
- **A snapshot's record is read once.** A record lists every file of its snapshot (about 36 MB for a table of 127,000 files), and one `chartbook snapshot` opened each record of its pipeline ten times over. Each is read once by the store and once as a snapshot: with 20 snapshots of a table of 2,000 files in the store, 21 records are opened as snapshots. What a process remembers of snapshots read is bounded by what the records hold, 300,000 files listed in all (about 140 megabytes; two records of a table of 127,676 files fit together), the least recently read going first, so that one which reads every record of a store does not hold them all. A pipeline whose records list more than that between them has the ones that do not fit opened again at each pass over its history.
- In Python: `lock.plan_gc(..., looks=False)` plans by the records alone, with no look at a snapshot's files (`GcPlan.unused` and `GcPlan.held_back` are then empty), and `Store.check_tidy()` refuses what a sweep refuses; `store.increment_note()`; `standins.since(..., at_hand=...)`; `store.ALIVE_SECONDS`. `snapshot.read` hands out the one `Snapshot` it read of a record for as long as the file is unchanged and it is remembered (`snapshot.READ_KEPT_FILES`): do not change its records in place.

### Changed — `chartbook snapshot` stops where a table or a query it declares could not be read (breaking)

A dataframe that is a table or a query in a DuckDB file is written out as parquet when a snapshot is made. Where the engine could not read one (no such table, SQL that does not parse, a column Polars cannot import, a file written by a newer DuckDB than the environment's), the snapshot was made all the same, without that dataframe, and said so in one line among the others: `1 not built`. The maintainer met two such snapshots of an example on 2026-11-28, made in a Python 3.10 environment whose DuckDB 1.5 could not open a file the 3.13 environment's DuckDB had written; his catalog then showed that dataframe with no rows, and its history as data that had changed. Asked whether the snapshot should stop there: "Yes".

- **Where the DuckDB file is there and a declared table or query cannot be read from it, no snapshot is made**, with or without `--as-is`, and nothing is put in the store. The message names each such dataframe with the engine's own words, on one line each, says which DuckDB this environment has, and what to do: close whatever other program has the file open; or build and snapshot in one environment; or put the table or the query right, or take the dataframe out of `chartbook.toml`, then build, commit and snapshot again. `chartbook run --snapshot` and `chartbook run --upstream` stop on it as the snapshot does. A pin from a dependency's repository makes no snapshot of this kind and is as it was: it takes the files the repository holds, and such a dataframe is not built there.
- **Not changed:** a source whose DuckDB file is not there at all is not built yet, as a file that is not there is; a table in `:memory:` or in a warehouse is not held by a snapshot. Each is listed as not built, with why.
- What to do: nothing, for a pipeline whose tables and queries read. One that declares a table its build does not make, or a query that no longer binds, has to put that right before its next snapshot.
- In Python: `snapshot.SourceNotRead` (a `SnapshotError`, with `unread`, each dataframe's ID and why) is what `snapshot.make` raises; `snapshot.materialize_in_source` still gives each such dataframe with its reason and goes on to the next, the reason a `snapshot.NotRead` (text, told from the other reasons by what it is, since a table's own name is in every reason).

### Added — a snapshot is held against what `chartbook run` built

A snapshot is labelled with the commit you are on and holds the files on disk, and since a snapshot is typed after the build nothing tied the two: build, fix the code, commit, snapshot, and the old files were labelled with the fix ({design}`one-command`). A build that succeeds now leaves a note of what it ran on and what it left, and `chartbook snapshot` holds what is committed, and what is on disk, against it:

```text
$ chartbook run
$ git commit -am "Fix the day count"
$ chartbook snapshot
Error: acme/rates: these differ from what it was built from: load_rates.py.
  Build again: `chartbook run`, which rebuilds what your build finds out of date. Or, to take what is on disk as it is: `chartbook snapshot --as-is`.
```

- **Run, commit that same work, snapshot** passes, and nothing more is said. Its record says that ChartBook ran the build.
- **Files that no `chartbook run` built are refused too** (`doit` by hand, a notebook, a job elsewhere), and so is a snapshot after a build that failed, which used to be made of what there was. **`chartbook snapshot --as-is` takes what is on disk as it is.** A script that typed `chartbook snapshot` after building some other way needs `chartbook run` before it, or `--as-is`.
- **A pipeline with no `build` script is not asked:** it commits what it declares.
- **The note** is of each source file's bytes (a plain hash; a source file is one git tracks or would add) and of `chartbook.lock`, as they were when the run's script was about to start, and of the size and time of every file the build declares. It is kept with ChartBook's own things, `~/.chartbook/cache/built/`, and nothing is written in the project or in `.git`.
- **What it costs:** any change after a build is a difference, a word in the README among them (a second `chartbook run` takes a moment where the build has nothing to do); and `chartbook run` rebuilds what your build tool finds out of date and no more.
- `chartbook run --snapshot` is as it was, and is held against the note of its own build. The list of what is not in your store calls a folder `built already` only where its snapshot would be made.
- **The repository's examples show both ways** ({doc}`examples`): `yield_curve` and `rate_forecast` are built with `chartbook run` and their snapshots take no option; `fred_charts` is built by its own `doit` and taken with `--as-is`. So `doit` in `examples/` needs the examples trusted first: `chartbook trust .` there, once.
- In Python: `chartbook.built` (`began`, `finished`, `check`, `NotHeld`); `run.what_a_build_writes()` lists what a build is to write with its files.

### Changed — `chartbook run` builds, and looks for what it was to make; `chartbook snapshot` is typed

The first step of a smaller surface ({design}`one-command`): `chartbook run` builds, and `chartbook snapshot` makes that build what other pipelines read and the catalog shows.

```text
$ chartbook run
acme/rates: build
Ran build in 1 pipeline(s).
acme/rates: built.
  For other pipelines and the catalog: commit, then `chartbook snapshot`.

$ git add -A && git commit -m "Yields through October" && chartbook snapshot
acme/rates at 4f2a91c: 2 asset(s) in the store
Snapshot made: 5 files, 23.0 MB.
A pipeline that depends on this one gets it with `chartbook pin --update`.
```

- **Breaking: a build that did not write what `chartbook.toml` declares is a failed run.** `its build did not write 1 thing chartbook.toml declares: forecast (./_data/forecast.parquet)`, exit `1`, in a plain run and with `--snapshot`, `--frozen`, `--remake` and `--upstream` alike. Before, the run said `Ran build` and exited `0`, and the gap showed up later, in another pipeline. What is looked for is whatever the manifest gives a `path` that a build writes: a dataframe, a chart, a notebook, a model and its metrics file, a files asset; and the file of a DuckDB source. A path is written when it holds a file: a folder with nothing in it is not. A dataframe that is a table or a query in a database, and a page of prose kept in git, are not asked of a build. Only `build` is asked, not another script. A pipeline whose manifest declares an output its build does not make yet must take the entry out, or make it.
- **A run ends by saying what makes a snapshot, and makes none.** Its last two lines are the same whatever is committed, since most runs are of work in progress: commit, then `chartbook snapshot` (with `--project-dir` where the run was given it). A pipeline that declares nothing a snapshot would hold is told nothing of snapshots, and neither is a run with `--frozen`, which is for CI and for a store you may only read. Before, a run ended with `Ran build` and no word of what came next, and a pipeline that had been built and never snapshotted was the commonest reason another could not read it.
- **`chartbook snapshot` is as it was,** and is what you type when a build is ready: it takes what is on disk and builds nothing, with everything in the folder committed, `chartbook.lock` too. Where nothing it declares is built, it now names each thing: `not built: acme/rates:out (./out.csv)`. And where `chartbook.lock` is all that is not committed, it says so, and names `chartbook run --snapshot` for a clone at a commit somebody else pinned, where a commit of your own would meet no pin.
- **`chartbook run --snapshot` is the build and the snapshot in one command,** as it was: it refuses to build with anything uncommitted but the lockfile its own pin writes, it exits `1` where no snapshot can be made, and its snapshot records that the build ran in the same command. New: it refuses before it builds where the catalog says the store its snapshot goes to may only be read, and so does `--upstream`. For a script that must end with a snapshot, and for building someone's pipeline at the commit a lockfile names.
- **A run that is asked for a snapshot asks nothing about it.** With several stores in the catalog, `chartbook snapshot` at a terminal may ask which to write a new pipeline to; a run with `--snapshot` or `--upstream` writes where the catalog sends the pipeline, or to its first store.
- **A catalog whose first store may only be read** stops every snapshot of a pipeline it sends nowhere, as it did. Where the catalog has a store that can be written, `chartbook snapshot` now says how to send the pipeline to it (`To send this one to mine: add "acme/rates" to pipelines under [stores.mine] in /Users/x/.chartbook/catalog.toml`), or `chartbook snapshot --store mine` for the one snapshot.
- **`Stores:` is said only where there are several.** With one store, the line `Stores: default` after every snapshot told nothing.
- **A pipeline's folder is placed in its repository by the name the disk has for it,** however it was spelled to get there. On a disk that does not tell letter cases apart, `--project-dir ../Rates`, or a `[dependencies]` entry `path = "../RATES"`, of a folder named `rates` makes and finds the same snapshots as the folder's own name does. Before, on macOS, a snapshot made so recorded the spelling that was typed as the pipeline's place, where a reader of the folder under its own name did not find it; and where the repository's own folder was the one spelled otherwise, the command stopped with pathlib's words (`… is not in the subpath of …`). The same holds for a name written in the other of Unicode's two forms. A folder that is not under the top git gives for its repository (one whose `core.worktree` names another folder) is said so in words.
- **A repository that git does not trust is said to be one,** with the command that makes git trust it. Git reads no repository that another user owns until it is told to, and on Windows one on a network share, or on a drive letter mapped to a share, counts as such. ChartBook said of a pipeline there that it `is not in a git repository`, which was not so and left nothing to do. It now says that git does not trust the repository the folder is in, and gives git's own command for it: `git config --global --add safe.directory …`, with the folder as git names it, in the quotes every shell of the system reads (on Windows git's own line is in single quotes, which `cmd.exe` takes for part of the word). Where the folder's name holds what a shell on Windows reads even inside quotes, it gives no command of its own and names the one `git status` prints in that folder. And where git itself cannot be run (not installed, or not on the `PATH`), that is what is said: `git could not be run: …`, where the folder was said to be in no git repository. In the list of what is not in your store, the line of such a folder is that command and no other, and the list says it is not whole yet: git reads nothing of the repository, so how to build what is in it is said by the list made after the command has been typed. And `chartbook run` there, which builds as it does anywhere, ends by saying that it kept no note of the build, with the same command, where it would have named `chartbook snapshot`: a snapshot there would be refused until git trusts the repository and a run has left its note. In Python: `snapshot.code_of` raises `snapshot.RepositoryNotTrusted` for it (a `SnapshotError`; its `command` is the command alone, empty where there is none to give), and `snapshot.NotInARepository` for a folder in no repository.
- **A section of `chartbook.toml` that is not a table is said as such** (`[[dataframes]]`, `dataframes = "x"`): `acme/rates cannot have a snapshot: chartbook.toml: [dataframes] must be a table of tables, one per dataframe, e.g. [dataframes.<name>] with a path = "..." under it; it is an array.` `chartbook snapshot` ended in a traceback on one.
- In Python, `chartbook.run.run(...)` makes a snapshot only when told (`snapshot=True`), and what it built and did not snapshot is in `RunReport.to_snapshot`. `chartbook.run.unwritten(folder)` lists what a build was to write and did not. `snapshot.make(..., ask=False)` never asks which store, and `SnapshotReport.several` says whether there is more than one. `snapshot.NothingToSnapshot` is the `SnapshotError` of a pipeline that declares or has built nothing (its `not_built` says what), and `snapshot.NotInEveryStore` of a snapshot that reached the first of its stores and not another. `snapshot.code_of(folder)`, which says where a folder is in git, raises `snapshot.RepositoryNotTrusted` (a `SnapshotError`) where git does not trust the repository the folder is in, with the message above; every other case of it (no such folder, git that cannot be run, a folder in no repository, no commit yet, a top the folder is not under) is a plain `SnapshotError`.

### Changed — `chartbook check` is `chartbook run --check`, and an output that is not built is no problem

Nobody knew when to type `chartbook check`: before a build its findings were of files not there yet, and `chartbook run` did not call it after one. A run now looks for what its build was to write (above), and what is left of the check is what CI wants, an answer in seconds with nothing built ({design}`one-command`):

```text
$ chartbook run --check
chartbook.toml: [charts.repo_rates] path: not built yet: /work/repo/_output/repo_rates.html
chartbook.toml: [dataframes.repo_public] path: not built yet: /work/repo/_data/repo_public.parquet
chartbook.toml: OK (1 pipeline(s), 1 dataframes, 1 charts, 0 notebooks; 2 outputs are not built yet)
Nothing is built yet: `chartbook run` builds it.
```

- **Breaking: `chartbook check` is gone.** Typed, it says `chartbook check is gone: chartbook run --check` and exits `2`. `chartbook run --check` runs nothing, pins nothing and asks for no trust, and takes the same `--within DAYS`, `--policy PATH` and `--project-dir PATH`. It goes with no script and none of `--force`, `--snapshot`, `--frozen`, `--remake`, `--upstream`.
- **Breaking: `--skip-outputs` is gone, since it is how the check always is.** A data file, a chart, a notebook, a model, its metrics file or a source's DuckDB file that is not there is listed as `not built yet`, on stderr as a warning is, and counted as nothing: a checkout that has not been built is no mistake. Before, without `--skip-outputs`, each was a problem and the check exited `1`. What is kept in the repository is checked as before: a write-up, a note, the README, the logo, the fields a policy requires, a license's date. That a build left an output unwritten is `chartbook run`'s to say, which fails on it: the file of a DuckDB source too, which only the check failed on before.
- The template's CI file, its README and the line `chartbook init` ends with say `chartbook run --check`, and so do this repository's examples. A project made from an earlier template has `chartbook check --skip-outputs` in `.github/workflows/python_tests.yml`: change the line.
- In Python, `chartbook.check.run_checks(..., not_built=[])` gathers the outputs that are not built into the list and does not report them; `skip_outputs` is as it was.

### Changed — `chartbook --help` opens with the six commands most people type

```text
$ chartbook --help
…
Start with these:
  chartbook init            Start a project from the template
  chartbook run             Build this pipeline, pinning what it reads
  chartbook snapshot        Make this build what other pipelines read
  chartbook pin --update    Take newer snapshots of what this one reads
  chartbook catalog open    Browse every snapshot in your stores
  chartbook install agents  Teach your coding agent ChartBook

More:
  add                   Declare a dependency on another pipeline by its...
  …
```

Twenty-one commands in one alphabetical list said nothing of which matter ({design}`one-command`). The README, the docs' front page, the Quickstart, the CLI reference, the Claude Code skill and the llms files each have the same six in a section of their own, "Start with these", with one table, and a test holds its words in every one of them. Every other command is still listed, under "More", and every command is still documented.

### Added — `chartbook install agents`: one command for every coding agent

```text
$ chartbook install agents
…
Installed 3 skill file(s) to ~/.claude/skills/chartbook (ChartBook 0.6.0)
Wrote AGENTS.md: a ChartBook section, for the agents that read that file (ChartBook 0.6.0).
```

- **Two halves.** The Claude Code skill for you, as `chartbook install claude-skill` installs it, and, in a pipeline's folder, a ChartBook section in the project's `AGENTS.md`, which other coding agents read: what the project is, the commands that matter, where the whole reference is ({design}`one-command`).
- **The section is between two marker lines.** Run again after an upgrade, the command replaces what is between them and leaves the rest of the file alone, byte for byte; the file is written whole or not at all, and not at all where it is read-only, has a second name, or was saved by something else meanwhile.
- **Nothing a person wrote is replaced unasked.** The opening marker carries a hash of the section, so one that somebody wrote in, of any version, is replaced only at a yes or with `-f`; the question says which lines would go. A newer ChartBook's section is left as it is. A line that only mentions a marker is the project's own text; marker lines that do not hold one section are an error that says which lines, and nothing is written.
- **A section from an older ChartBook is said,** as a stale skill is: in one line to a person at a terminal, and by `chartbook run --check`.
- **The section says to build with `chartbook run`, and to make a snapshot when the person asks for one:** a snapshot goes into a store that other people may read.
- Outside a project it installs the skill and says what the other half is for. `chartbook install claude-skill` is as it was.

### Changed — a catalog's page of an asset is the whole page, its history lists changes, and fewer snapshots have a site of their own

Since 0.4.0 a catalog's page of a dataframe gave its name, its columns and a list of every snapshot, and the rest (the write-up, the first rows, the provenance panel, the manifests) was a click away, in the separate site of one snapshot, with its own contents and search and no way back. The list had a line for every snapshot, most of them saying `Nothing changed.`: a snapshot is of a commit, and a commit that touches nothing of the pipeline still makes one. And every snapshot had a site, twenty megabytes of pages each. The maintainer's catalog held 55 such sites in 1.0 GB; his word on opening a dataframe there was that it "doesn't contain the other metadata until you click into a specific snapshot". Now:

- **The page of a dataframe, a chart, a model or a files asset is the whole page, in the catalog's own site**, as its pipeline's newest snapshot records it: the description, the write-up, the columns and the first rows (or the chart, a model's scores, versions and what it was trained on, a files asset's listing and preview), the provenance panel, its manifest and its pipeline's. The catalog's search finds it, and its headings are in the page's contents. A line under the title says which snapshot the page shows, and since which one the asset has been as it is. A pipeline's page says its contributors, where it runs and what builds it, and that its notebooks and its own pages are in its newest snapshot's site.
- **A write-up from a store is shown as inert Markdown.** It is someone else's file, from a store others may write to, set into a site that is built as the catalog's own. It is read as CommonMark and written again from what was read: headings, paragraphs, lists, tables, emphasis and code are kept, and every piece of its text is set in as text. What is not carried over: raw HTML (shown as its text), MyST's directives and roles (shown as the text or the code they are), math (shown as its source), a picture (its alternative text), and a link that is not a plain web address (its text). A version's own site still renders the write-up in full.
- **History, at the foot of each page, lists the snapshots in which the asset changed**, newest first, each with its rows, its last date and its size then, and what changed in a reviewer's words (`data changed; data reaches further`). A later snapshot that left the asset as it was is counted on that line, and named, and has no line of its own. `Nothing changed.` is gone from the pages.

  ```text
  2026-11-04 · 8,612 rows · through 2025-12-31 · 392.4 KB · data changed; data reaches further · snapshot d539699 · the same in 4 later snapshots: 57f1adb, a5b79f7, 712d4ef, 2e68db6
  2026-11-01 · 9,132 rows · through 2024-12-31 · 1.7 MB · data changed · snapshot e8337e3
  2026-10-31 · 9,132 rows · through 2024-12-31 · 1.7 MB · the first snapshot with it · snapshot ce8d1a2
  ```
- **The Versions page and a pipeline's page list every snapshot in the same way**: one that changed nothing in the whole pipeline is on the line of the one it matches (`Nothing changed from 3 earlier snapshots: …`).
- **A snapshot has a site of its own when it is its pipeline's newest, or pinned, or tagged**: pinned by a pipeline of the catalog, or what a model of the catalog was trained from; tagged by a git tag. Every other snapshot is listed, with its commit, its time and its store, and is not linked. **`chartbook catalog build --all-versions`** renders a site for every snapshot, in that build; the next build without it takes them out of the site again (each is kept in the cache, so asking again costs a copy). What to expect on the first build after you upgrade: the sites of snapshots that are neither newest, pinned nor tagged leave `docs/versions/`.
- **Every page of a version's site says which snapshot it is, and leads back**: a line at its top, `This is an earlier snapshot of acme/rates: commit 4f2a91c, made 2026-11-04 16:49 UTC. Back to this page in the catalog, which shows its newest snapshot.` It links the catalog's page of the same asset, or the pipeline's page in the catalog where the catalog has no such page. The line is added as the site is copied into a catalog's; the site kept in the cache is as built.
- In the index a catalog's build makes: an asset's record has `stored` (the record its snapshot holds, as plain JSON of bounded size) and `write_up` (its text), which the published `index.json` leaves out; each entry of its `snapshots` has the facts a history line gives (`content_hash`, `row_count`, `last`, `size_bytes`), `changed` (whether its record differs from the snapshot before; absent where that cannot be said) and `words`; each entry of a pipeline's `snapshots` has `changes` (how many of its records differ from the snapshot before) and, where it has no site of its own, `site: false`. A store pipeline's record has `contributors`, `os_compatibility`, `scripts.build` and `code_changed_at` as its newest snapshot says them. In Python: `versions.wanted(index, all_versions=False)` is the set of snapshots a catalog renders, `versions.render_listed(…, all_versions=)` and `build_docs.generate_docs(…, all_versions=)` take the choice, `snapshot.stored_document(taken, store, path)` reads one document of a snapshot, `hubs.kept_for_a_page(value)` bounds a stored value, and `chartbook.writers.stored` has `inert(text)` and `inert_markdown(text)`.

### Changed — `chartbook catalog open` asks before it opens a site that is behind

Neither a run nor a snapshot builds the catalog's site: it is built when it is looked at ({design}`one-command`):

```text
$ chartbook catalog open
The catalog's site is behind your stores: 3 snapshots are not in it yet. Build it before opening? [Y/n]: 
```

- **Enter builds it,** as `chartbook catalog build` does, and opens it. `n` opens it as it is.
- **A site that was never built is asked for the same way,** where the command stopped with `Catalog docs not found`. Where nothing can ask, that is still an error, and it names `chartbook catalog build`.
- **Behind is worked out when you ask,** by comparing the snapshots the site was built from (the `index.json` beside it) with those in the catalog's stores now: ones the site does not show yet, and ones it shows that are gone. So a snapshot that came through a synced folder from another machine counts, and nothing has to be left behind by a run.
- **Where nothing can ask,** it opens what there is and says how far behind it is, on stderr.
- **What is only away is not called gone.** With a store that is not there now, a record that cannot be read, or an ID two repositories claim, nothing is asked: a build then would take pages out of the site. It says it cannot tell, and opens the site as it is.
- In Python: `chartbook.versions.behind(catalog_toml)` gives a `Behind` (`built`, `missing`, `gone`, and `unknown`, why it cannot be told; false when the site shows what the stores have), and `Behind.said()` the sentence.

### Added — What a pipeline reads that is not in your store: the list, in the order to build it

A class with no shared store, a new laptop. The lockfile pins snapshots this machine's store does not have, and each of those was built from others it may not have either. `chartbook run` and `chartbook pin` used to say it one dependency at a time, and nothing of what each of those reads. Now they say all of it, and stop ({design}`one-command`):

```text
$ chartbook run
Fetching https://github.com/ftsfr/he_kelly_manela, to see what ftsfr/he_kelly_manela reads in turn.
ftsfr/report cannot be built yet: 2 pipelines it reads are not in the store at /Users/x/.chartbook/store.
Build them in this order, with the commands below, one at a time. Each ends with a snapshot, which is what the next one reads.

1. ftsfr/he_kelly_manela at 7802799    https://github.com/ftsfr/he_kelly_manela
     git clone https://github.com/ftsfr/he_kelly_manela /work/he_kelly_manela
     git -C /work/he_kelly_manela checkout 7802799a41c2
     chartbook run --snapshot --project-dir /work/he_kelly_manela
2. ftsfr/fed_yield_curve at 0db8051    ../fed_yield_curve (a folder on this machine); reads 1 above
     git -C /work/fed_yield_curve checkout 0db8051e3f7b
     chartbook run --snapshot --project-dir /work/fed_yield_curve

Then here again:
     chartbook run --project-dir /work/report
Where a store is shared, nothing has to be built: point CHARTBOOK_STORE at the one that has them, or wait for its sync to finish.
```

- **On the list** is a dependency with no snapshot to pin, and one that is pinned where the store has neither the pinned snapshot nor a build of yours of that commit. A build of yours that does not meet the pins is said as before, with `chartbook pin --update`.
- **It goes up.** Each listed pipeline's own `chartbook.toml` and `chartbook.lock` are read at the commit to build, and what it reads that the store lacks comes before it. A folder a `path` entry names is asked through git and is not changed; a repository is fetched into the git cache, with nothing checked out, and a fetch that receives nothing for 30 seconds is given up.
- **A clone you already have is read where it is,** with nothing fetched: this pipeline's own repository, or a folder beside it whose `origin` is the address a pin records. A class has its clones side by side, and a repository that wants a password cannot be fetched from here.
- **A line says what is known:** it may lack its commit (never pinned), its address (`its repository is not recorded`), or what it reads in turn (`its repository could not be fetched (…)`).
- **A line is one command, the same in a POSIX shell, in `cmd.exe` and in PowerShell.** It names the folder it works in (`git -C FOLDER checkout …`, `chartbook run --snapshot --project-dir FOLDER`); none enters a folder or is joined to another with `&&`, so you stay where you are, and the last line is the command you typed, with this pipeline's folder. The list says to type them one at a time: typed together, each runs whatever the one before it did. On Windows a folder is in double quotes, and a line whose commands would hold what a shell there reads even inside quotes (a `$`, a backtick, a `!`, a `"`, a `%NAME%`) is given no command and says so: an address in a lockfile is anyone's, and so is a folder's name in a repository that was cloned.
- **Every command can be pasted from any folder, in order,** and following them ends in a build: tests type each line as printed, and then the last, for a chain, a repository of two pipelines, one pipeline wanted at two commits, and a pipeline in this pipeline's own repository. A pipeline with no `build` script is given `chartbook snapshot`, and so is a folder that was never pinned, is committed and has its declared files on disk (`built already`).
- **No command moves this pipeline's own repository:** a pipeline in it that is wanted at another commit is built in a `git worktree` of that commit. In any other repository the checkout is made at its top, so that a line holds whatever commit the lines above left the clone on.
- **An address is printed and fetched only if it is a plain web address,** a pipeline's name only if it is an ID, and all of it without control characters: a lockfile is anyone's. The words `chartbook pin --check` has for a pin that is not in the store follow the same rule now.
- **Pipelines that are not in the store and read each other** are an error, in the words of any cycle.
- `chartbook pin --update` is as it was. `chartbook pin --check` and `chartbook run --frozen`, which fetch nothing, say what this pipeline lacks and add `` `chartbook run` lists all there is to build, in order``.
- In Python: `chartbook.missing.find()` gives the list (`Listing`, of `Wanted` lines) and `missing.said()` its lines; `RunReport.not_in_store` and `PinReport.not_in_store` hold it, and a run stopped by nothing else has `reason == run.NOT_IN_STORE`. `GitCache.paths_at()` and `GitCache.text_at()` read a commit's files with nothing checked out.

### Fixed — building this repository's examples put their snapshots in your own store

`examples/dodo.py`, which this repository's `uv run doit` runs, typed `chartbook snapshot` in each example with no store named, so the snapshots went to whatever store the machine's catalog or settings name: a developer's own catalog listed `backofficedev/yield_curve`, `backofficedev/fred_charts` and `backofficedev/rate_forecast` at every commit of this repository they had built. The examples are test pipelines. Every chartbook command of `examples/dodo.py` is now given a store of the examples' own, `examples/_store/`, which git ignores, above any store the machine names (`CHARTBOOK_STORE` among them); the examples' catalog names the same folder. Each command is also given `examples/settings.toml` (as `CHARTBOOK_SYSTEM_SETTINGS`), which names the examples' catalog as the catalog: a snapshot on a machine with no catalog yet makes `~/.chartbook/catalog.toml` over the store in use, and would otherwise have made yours over the examples' store. What to do: nothing to build them. If your own store holds snapshots of the three, they are yours to remove: delete their folders under `snapshots/` and `increments/` in that store, and take their IDs out of any `pipelines` list in your `catalog.toml`. An `examples/rate_forecast/chartbook.lock` from an earlier build pins a snapshot that the examples' store does not hold: git ignores that lockfile, the build's own, and the examples' build now removes one that pins what its store has not, says so, and pins the snapshot that is there.

### Fixed — on Windows, a build in a network folder ran in `C:\Windows`

`cmd.exe`, which runs a script on Windows, takes no network folder (`\\server\…`) as the folder it works in: started in one it says "UNC paths are not supported", goes to `C:\Windows`, and runs the script there. A pipeline on a drive letter that is such a folder was run so too, since ChartBook follows a folder to where it really is: a home folder on a network, by someone who never typed a `\\`. A build of one line of shell ran in the Windows folder, and the run said `Ran build in 1 pipeline(s).` It was so in every release.

A script is now run from the drive letter its share is connected under, which ChartBook finds among the connected drives. Where the share has no letter, the run stops before anything is built: `… is a network folder with no drive letter … Connect the share to a drive letter (`net use Q: "\\server\share"`, with a letter that is free; in Git Bash, with the share in single quotes), and run this again. Nothing was built.`

### Fixed — on Windows, a command that a message prints can be pasted

A message that names a command to type, such as `chartbook restore --project-dir …`, `chartbook pin --project-dir …` or a line of the list above, wrote its folder for a POSIX shell: in single quotes, which `cmd.exe` reads as part of the folder's name, or bare, which Git Bash reads without its backslashes. On Windows a folder is now in double quotes, which `cmd.exe`, PowerShell and Git Bash all read, and a network folder is written with forward slashes (`"//server/share/…"`), since Git Bash reads the two backslashes of `"\\server\…"` as one and git and ChartBook take either. A word that one of them would read even inside quotes (a folder named `$(…)`, say) is never written into a command: `ITS-NAME-HOLDS-A-SIGN-A-SHELL-READS` stands in its place, which runs nothing. The `cruft link` line that `chartbook init` prints is as it was: its answers are JSON, which no one spelling gives to `cmd.exe` and PowerShell alike.

### Added — `chartbook run` offers to add a pipeline your code reads and `chartbook.toml` does not declare

You write `data.load("acme/rates:treasury")` and run. Nobody has to know `chartbook add` ({design}`one-command`):

```text
$ chartbook run
acme/report: build
…
acme/report: its code reads from a pipeline that chartbook.toml does not declare:
  acme/rates   (in your store: 2 snapshots, the newest of 4f2a91c)
Add it to [dependencies] and build again? [Y/n]: y
Added to [dependencies] in /work/report/chartbook.toml: "acme/rates" = {}
acme/rates: 1 pinned
  From its snapshot at 4f2a91c, made 2026-11-19 14:02 UTC.
Wrote chartbook.lock.
acme/report: build
Ran build in 1 pipeline(s).
acme/report: built.
  For other pipelines and the catalog: commit, then `chartbook snapshot`.
```

- **The read is found when the code makes it.** A read in a build of a pipeline that is not declared is refused, as before, and now tells the run that started the build which pipeline it asked for. Nothing reads source files for names.
- **Yes does what `chartbook add` does,** pins, and builds again, as the same run but for `--force`. One pipeline at a time: a build stops at the first read it is refused, so a second is asked of when the build is run again, and no pipeline is asked of twice in one command.
- **It asks only where yes can work:** a person is there to answer, the run is neither `--frozen` nor `--snapshot`, the read was made from this pipeline's own folder, and the stores have exactly one pipeline of that name, made in one repository. Otherwise the build's error stands as before, in CI above all.
- **It is asked of who is there now.** Keys pressed while the build ran are discarded before the question is shown, and Ctrl-C at the question ends the command. The question that makes a catalog where there is none (`Create one over your store at …?`) is asked the same way.
- **A build that is itself `chartbook run <script>`** passes what its script was refused up to the run you typed.
- **The read's error names the command** where your store has snapshots of the pipeline: `DependencyNotDeclaredError` says `chartbook add acme/rates` before the entry to write by hand. For a pipeline the store does not have, it says the entry alone, as before.
- `chartbook add` is as it was, for declaring a pipeline before any code reads it, under another name, or at a commit.
- In Python, `RunReport.undeclared` holds the pipelines a failed build read and its manifest does not declare. A build is told where to note such a read by `CHARTBOOK_RUN_UNDECLARED`, which `chartbook run` sets for it ({doc}`reference/configuration`).

### Changed — `chartbook update` is `chartbook pin --update`: `pin` is the word for the lockfile

`chartbook update` read as "update ChartBook". Everything about `chartbook.lock` is one command now ({design}`one-command`):

| You type | It does |
|---|---|
| `chartbook pin` | Pins what has no pin yet. `chartbook run` does this itself before a build |
| `chartbook pin --update [NAMES...]` | Moves pins to the newest snapshot: all of them, or those of the dependencies named |
| `chartbook pin --check` | Says whether everything pinned can be read here. Writes nothing |

- **Breaking: `chartbook update` is gone.** Typed, it says where it went and what to type, with its own arguments (`chartbook update is gone: chartbook pin --update. … Try: chartbook pin --update fed_yield_curve`), and exits `2`. `chartbook pin --update` does what it did, by the same code. Every message that named it names `chartbook pin --update`: `Snapshot made. A pipeline that depends on this one gets it with chartbook pin --update.`
- A name given to a plain `chartbook pin` is refused, with the command that was meant (or `--project-dir`, where the name is a folder); a name with `--check` is refused, since the check is of every pin; and `--update` with `--check` is refused.
- **Breaking: `chartbook pin --frozen` is gone.** In 0.5.1 it was the name of this check; it is `chartbook pin --check` now (below), and the old name is not kept beside it. Typed, it says what does each half of what it did, and exits `2`.
- A build file, a script or a README that says `chartbook update` says `chartbook pin --update`.

### Added — the move to a new version is told by the commands

- **`chartbook pin`, `pin --update` and `add` raise `[project] requires_chartbook`** when they leave a lockfile an earlier ChartBook cannot read under a manifest that admits one: `">=0.5.0"` becomes `">=0.6.0"`, and `">=0.5,<0.7"` becomes `">=0.6.0,<0.7"`. The line is rewritten in place, and every other character of the file stays: comments, order, quotes, line endings. The new text is written beside the file and moved over it, so the manifest is whole or as it was. A manifest without the key says nothing of versions and is left without it, and so is one whose lockfile git ignores while it does not ignore the manifest: that lockfile reaches no one else. What cannot be written so (an inline `project = { … }`, a string over several lines, a file made read-only or with a second name) is left, and the command says what to write there and why it did not.
- **A build and a read never write a manifest.** `chartbook run` and a first read that pins say which command does (`chartbook pin --project-dir FOLDER`, where the manifest is in another folder): `chartbook.toml: requires_chartbook = ">=0.5.0" admits a ChartBook that cannot read chartbook.lock, which is of a version that began with 0.6.0: such a one says only which version it reads. `chartbook pin` raises the line to ">=0.6.0", and it is then told to upgrade, and how.` A run that snapshots must leave the folder as its commit has it, so `run --snapshot` is not stopped by it, and a dependency built in ChartBook's own copy of its repository is neither written nor told of. `chartbook pin --check` and `run --frozen` say nothing of it.
- **`chartbook run --check` fails** on a lockfile of this version under a `requires_chartbook` that admits an earlier ChartBook, and names `chartbook pin`, which ends it, where that command can write the line.
- **A pin from a snapshot of an earlier ChartBook says what it is.** When `pin` or `pin --update` writes a lockfile, it says how many dataframes it has just pinned, moved, or written again from snapshots made before 0.6.0, that no rebuild meets such a pin, and the two commands that give pins one can meet. A pin that changes nothing says nothing, and a dependency told of once is not told of again when another one moves. A first read that writes the lockfile says it on stderr, as it says the rest. When a `pin --update` leaves a pin on the same file and takes its rows from a newer snapshot of it, it says how many pins record their rows from then on; a table whose rows cannot be hashed says why it stays pinned by its file alone.
- **`chartbook snapshot` says why a build that changed nothing has a new snapshot:** `The same files as the snapshot made 2026-11-04 05:46 UTC, which says nothing of the rows of 1 dataframe: this one records them, so that a rebuild can meet a pin of it.` Once: the next one says `No new snapshot`.
- **A file of a later version says how to get the ChartBook that wrote it.** A lockfile or a snapshot whose version is later than this ChartBook reads now ends: `A later ChartBook than this one (0.6.0) wrote it. Install it: \`pip install -U chartbook\`, or \`uv sync --upgrade-package chartbook\` in a uv project`. `chartbook store ls` lists what it can read and says `not listed:` of each record it cannot, where it said `No snapshots.` The next change of a file's version is then told by every ChartBook from this one on, whatever a manifest says.

### Added — `chartbook pin --update` and `chartbook snapshot` say what a dataframe's rows did

A pin that moves says, for each dataframe, what its rows are beside the pin it had; a snapshot says the same beside the snapshot before it:

```text
$ chartbook pin --update
ftsfr/fed_yield_curve: 1 moved. Its 1 chart is not pinned: each build draws it anew
  ftsfr/fed_yield_curve:treasury_yields
    sha256:b47d6f2bd9db… -> sha256:48b68a0be6a0…
    24 new rows, through 2026-11-11; earlier rows unchanged

$ chartbook snapshot
ftsfr/fed_yield_curve at f321fcb: 2 asset(s) in the store
  Beside the snapshot before it, of f321fcb, made 2026-11-17 09:41 UTC:
    ftsfr/fed_yield_curve:treasury_yields: earlier rows changed: the rows of 2025-09-26 to 2025-12-31 differ; 2 new rows, through 2026-11-12
```

So a refactor that changed no number says `earlier rows unchanged`, though a new day of data arrived between the two builds, and a revision by the source names the period it is in. Both only report: there the change is what was asked for. A table with no `date_col` says `its rows changed (2 rows before, 3 now)`, and nothing is said where the earlier record has no rows to compare. Only the periods the two records do not already show to be the same are hashed. Nothing in telling it stops either command, and a store that is not a folder on this machine is not read for it: there the line is said only where the two records already tell it.

`chartbook snapshot` and `chartbook run --check` now tell the author of a dataframe whose file has the column pandas makes of an index with no name, `__index_level_0__`: where it holds row positions, they shift when a pull has more rows, and no rebuild then has the rows a pin names. `to_parquet(index=False)` drops it; `reset_index()` keeps it as a column with a name. In `run --check` it is a warning, and fails nothing (skipping missing or unbuilt files). The column of a level with no name of an index of several (`__index_level_1__`) is told of too, and only a parquet file is looked at.

### Added — a read through a pin gives the pinned rows, and `data.as_of` says where they end

Where a build of your own stands in for a pinned dataframe (below), it holds the pinned rows and whatever the source has published since. A read through the pin now gives the pinned rows, on every machine: `data.load` and `data.sql` leave out the rows after the pin's last date, so two people with one lockfile load one table, and only `chartbook pin --update` brings later rows.

```python
data.load("fed_yield_curve:treasury_yields")     # the pinned rows: 800, through 2026-10-30
data.as_of("fed_yield_curve:treasury_yields")    # datetime.date(2026, 10, 30)
```

- **`data.as_of(ref)` is new:** the last date of a dataframe as `chartbook.lock` pins it, the data's own and never the clock's. A `date` or a `datetime`, as the file's date column is, so that it compares with the column; `None` for a dataframe with no `date_col`, with no dated row, or pinned before pins recorded their rows.
- **`data.path`, `data.files`, `assets.path` and `chartbook path`** hand over the file as it is, newer rows and all, and say so once on stderr: `…: this file is your own build's, and has 24 rows after 2026-10-30, the last date chartbook.lock pins. data.load() and data.sql() leave them out; a reader of your own keeps the rows up to data.as_of('…').` No copy of the file is cut and kept.
- **`data.sql` and `data.ref`** read a parquet file through `(select * from read_parquet(…) where "ds" is null or "ds" <= DATE '2026-10-30')`; where SQL has no sure way to say it (a date column of text, one beside another whose name differs only by case, times written as INT96, a CSV), DuckDB is handed what `data.load` gives.
- `format="pandas"` keeps its types and its index, and finds the date column wherever pandas put it: a column, the index, or a level of it, with a name or with none. Rows with no date are the pin's, and are kept. A dataframe with no `date_col` is read whole. A read of the pinned file itself, where the store has it, is as it was.
- Every way of reading gives the same rows. A comparison of your own with `data.as_of` is not as exact as `data.load`: it drops a row with no date, and its docstring says what else to mind.

### Added — a pin is met by a build of your own that holds the same rows

Where no store is shared, each person builds the other pipeline themselves, at the commit `chartbook.lock` names. That build has the pinned rows in other bytes, and newer rows besides, and until now it met no pin. Now, where the store does not have the snapshot the lockfile names, a snapshot of yours of the same pipeline at the same commit **stands in** for it when it meets every pin of that dependency: each by the same file or, for a dataframe, by the same rows up to the pin's last date.

```text
$ chartbook pin --check
ftsfr/fed_yield_curve: read from your own build of 0db8051, made 2026-11-17 09:22 UTC
  treasury_yields: the pinned rows, through 2026-10-30; 24 newer rows
1 pin(s) of 1 dependency: 0 in the store, 1 met by your own build. Nothing written.
```

`chartbook pin`, `chartbook run`, `run --frozen` and every read (`data.load`, `data.path`, `assets.path`, …) do the same: the dependency is read from your build, the lockfile is not touched, and stderr says so once. A value changed in the past is not met, and each of them stops with the periods that differ:

```text
$ chartbook pin --check
ftsfr/fed_yield_curve: your build of 79986dd, made 2026-11-17 09:21 UTC, does not match the pin
  treasury_yields: the rows of 2025-09-26 to 2025-12-31 differ
  To read your build instead: chartbook pin --update ftsfr/fed_yield_curve
```

- **Where a store is shared, nothing changes.** A store that has the snapshot the lockfile names has the pin: a file of it the store lacks is lost, or not synced yet, and is said to be, as before. No other build of that commit is read in its place.
- A build stands in for a dependency whole. A table is not read from a build that fails another pin of the same dependency; a chart that is not in the lockfile is read from the build that stands in, and from none where the dependency has pins that no build of yours meets.
- The check is cheapest first: the same file (nothing is read); then the two records of rows (nothing is read where they say it all); then only the periods still to be told, which for a build with newer rows is the last. What was found is remembered in this machine's cache folder, so a table is hashed once.
- A model is met by the same file only, and so is a dataframe whose pin records no rows: **a lockfile pinned before this version has to be pinned again, from a snapshot made by this version, before a rebuild can meet it.** A version pinned by its label (`model/ar1@champion`) is met by the same file only too.
- When a table that is not met has the column pandas makes of an index with no name (`__index_level_0__`), the message says that it may be the whole difference, and the two ways out.
- `chartbook lineage` says which build stands in, and `store gc` keeps it. A snapshot of a pipeline that read one records it: the dependency's entry among the snapshot's `inputs` gains `stood_in`, when that build was made, and the lineage of whatever depends on that snapshot goes on up from it.
- `chartbook lineage --check` and `chartbook snapshot`, where the store has the pinned snapshot, compare what the lockfile records of each table's rows with that snapshot's own record: a lockfile whose rows were changed by hand, or merged from two, is a gap.
- `chartbook run --check` counts a build that stands in when a dependency's folder is not on this machine.
- Where the store has neither the pinned bytes nor a build of yours, `pin --check` now says so once for each dependency, with each way on in a line, the first being how to build it yourself: `` in ../fed_yield_curve, `git checkout 0db8051` and `chartbook run --snapshot` ``. `chartbook pin` and a read name the same way. `chartbook pin --update` is offered only where the store has a snapshot to move to.
- A read raises `AssetNotPinnedError` with the new reason `"differs"` when a build of yours is there and does not match.

### Added — a snapshot records a dataframe's rows, by period, up to its last date

`chartbook snapshot` now records, for each dataframe, the hash of its rows beside the hash of its bytes, and `chartbook pin` and `chartbook pin --update` copy it into `chartbook.lock`:

```json
"date_col": "ds",
"as_of": "2026-10-30",
"rows": {
  "1961-06-14/1961-12-29": "sha256:7d02…",
  "2026-01-02/2026-10-30": "sha256:a31a…"
},
"row_count": 382802
```

`as_of` is the table's own last date, never the clock's. `rows` has a line for each period: a calendar year, or a month or a day of one where a year's rows count for more than 128 MB (eight bytes a value, and sixteen and its own bytes for one of text, counted from the rows, so that the same rows give the same lines whatever file they came in), written by the first and the last timestamp seen in it. Rows with no date are the period `none`, and a dataframe with no `date_col` has the one line `all`. When a pin moves, the lines before the last stay as they were unless a value in them changed, so a lockfile's diff shows which periods did. A folder of files, a glob and one file of the same rows give the same lines, and so does a table or a query written out from a DuckDB file. Nothing checks a pin by its rows yet: that is the next step ({design}`pins-and-rebuilds`).

A table is never held whole to be hashed. Its files are read a few thousand rows at a time, each row goes to a scratch file for its period in ChartBook's cache folder, and each period is sorted and hashed alone. On the four tables the design names, the largest 28 million rows of text, the peak was 1.36 GB, under the target of 2 GB that keeps a machine with 8 GB safe; `tests/test_rows_memory.py` holds that under a memory limit. The same bytes are hashed once: a later snapshot of them takes what an earlier one said. A snapshot from before this release has no rows, so the same commit and the same bytes make one new snapshot, once, to say them.

Some dataframes have no rows hash, and `chartbook snapshot` says which and why (`rows not hashed: …`): a column of lists or structs; one day, the rows with no date, or a table with no `date_col`, over 128 MB; more than 256 columns; a CSV or JSON lines table of more than 32 MB of text, which is read whole, and an Arrow IPC file, whose size in memory its file does not say; a date outside the years 1 to 9999, or dates in more than 1,024 calendar years; and a parquet file written so that it cannot be read a little at a time (a row group's largest pages and dictionaries more than 768 MB together, a value of text that may be more than 128 MB or one of a fixed length of more than a megabyte, a footer of more than 16 MB), which is told from the file's page headers before a row of it is read, and says that the same rows written with fewer values a page can be hashed. pandas with fastparquet and DuckDB write such files of large or wide tables (one page to a column chunk), and pyarrow of values of megabytes (a thousand to a page). Such a dataframe is pinned by its bytes alone, as before. A snapshot is never stopped by the rows: where they could not be hashed for want of room for the scratch files, say, it is made all the same, says `rows not hashed this time: …`, and the next `chartbook snapshot` hashes them.

### Added — a rows hash: a hash of a table's rows, and not of its file

`chartbook.rowhash.hash_frame(frame, date_col)` gives the hash of a polars DataFrame's rows. The same values give one hash whatever wrote them: another parquet writer, another compression, the rows or the columns in another order, whole numbers and floats in another width that holds them, dates in nanoseconds or microseconds, a category or its text. (An empty value is not NaN: pandas writes a float's NaN as an empty value, which is another value, and hashes otherwise.) Any value that differs gives another, down to one return changed in its ninth decimal place. A content hash cannot say "the same rows", and two people who build one table rarely write the same bytes. The form is ChartBook's own, since polars' `hash_rows` changes from one version of polars to the next, and it is written out byte by byte in the index specification ({design}`index-schema`, "The rows hash"): each column in the one type of its kind, the rows sorted on every column, the columns in the order of their names, and the values fed to SHA-256 with a bit for each empty one. A table with a column of lists or of structs has no rows hash yet. Nothing uses the hash in this step; a snapshot records it, by period, in the next ({design}`pins-and-rebuilds`).

### Changed — a lockfile holds what code reads: charts and notebooks are no longer pinned

A pin recorded the hash of every asset of every dependency, charts and notebooks among them. No rebuild gives those bytes again: a Plotly chart has a random id in its page, and an executed notebook the time of each cell. So for anyone who builds an upstream themselves, with no shared store, `chartbook pin --check` failed on every chart and notebook, however faithfully they had built it. A lockfile now holds a dataframe and a model always, and a chart, a notebook, a note or a plain file only when its owner's manifest says so, with one key on the asset: `lock = true` (the one value it takes; there is no setting for a whole kind). `chartbook pin` says what it left out: `rates: 2 pinned. Its 3 charts and 2 notebooks are not pinned: each build draws them anew`. That is for a dependency pinned from a snapshot, which is what each person may have to build again. A dependency that is a git repository is pinned whole, as before: its bytes are its commit's, the same for everyone.

An asset that is not in the lockfile is still read, `assets.path("rates:chart/curve")` and the rest, from the snapshot the lockfile names, by its commit and time, when a store has that snapshot: a team that shares a store reads the same chart as before, and `store gc` keeps that snapshot. Where the store does not have that snapshot, the asset is read from your own snapshot of that pipeline at that commit, the newest that holds it, with nothing checked, and `store gc` keeps your snapshots of that commit while a lockfile names one of it that the store does not have. With no snapshot at that commit the read stops and names the commit to build. A dependency that makes only charts is pinned by its entry in the lockfile, which names its snapshot; `pin` does not move it and `pin --update` does.

The lockfile is `chartbook/lock/v2`. One written before is still read, as the new form would have written it, and nothing fails for its age: `pin --check` passes on it and says `chartbook.lock is in an earlier form, which pinned every asset: its 10 charts and 7 notebooks are not checked…`, and the first command that writes the lockfile (`pin`, `pin --update`, `run`, a first read that pins) writes it again in the new form, once, and says so. The pin does not move, and writing it again takes no read away: where the store has an old record's bytes and no snapshot to read that chart from (a pin made before pins named snapshots, or a store whose record of the snapshot is gone), the record stays in the lockfile, a pin as it was, and the message says how many did; on another machine, whose store does not have those bytes, such a record is no pin and the chart is read from a build there. A ChartBook from before this release does not read a version 2 lockfile, and says which version it reads, unless the manifest's `requires_chartbook` tells it that it is too old: the command that writes the lockfile again sees to that line ("Read this first", above). The design, and what comes after this step, is {design}`pins-and-rebuilds`.

### Changed — `chartbook pin --frozen` is `chartbook pin --check`, and writes nothing

`pin --frozen` borrowed its name from `run --frozen`, where it means what it means in `cargo` and `uv`: build from the lockfile as it is. On `pin` it meant "do not pin, check", which the name did not say. `chartbook pin --check` is that check: it pins nothing, fetches nothing and writes nothing, not the lockfile, no object, and no longer the store's note that this machine reads these pins. It exits `1` unless the pipeline can be built from its lockfile alone, as before, and says `Nothing written.` The note that keeps a machine's pins from `store gc` on another machine is left by what reads them: `chartbook run --frozen`, which builds from the lockfile, and a read through it (`data.load`), as before. A CI job that only ran `pin --frozen`, and no build, no longer leaves that note; run `run --frozen`, or read through the lockfile, where gc on another machine must keep what CI pins. `pin --frozen` is gone: typed, it says what does each half of it (`pin --check`, `run --frozen`) and exits `2`. Read-only store errors now say to use `run --frozen`, or `pin --check` to only check. `chartbook run --frozen` is unchanged.

### Earlier in this release: prepared as 0.5.2 on 2026-11-04, and not published

#### Changed — the tutorial clones and builds; nothing is downloaded

{doc}`tutorials/explore-a-catalog` downloaded a zip of the tutorial's store from the 0.5.0 release and imported it. Its three pipelines are now repositories of their own, [backofficedev/treasury_curve](https://github.com/backofficedev/treasury_curve), [macro_basics](https://github.com/backofficedev/macro_basics) and [rate_outlook](https://github.com/backofficedev/rate_outlook), and the tutorial clones the first two, builds and snapshots each (`chartbook run --snapshot`), builds the catalog over them, then clones the third, whose committed `chartbook.lock` pins the author's snapshots: `chartbook run --snapshot` refuses, since your store has your own, `chartbook pin --update` moves the pins to them, and `git diff chartbook.lock` shows every hash that moved. That is the lesson: a pin never moves by itself. `rate_outlook`'s manifest names each dependency's repository, since the pipelines moved out of this one. `examples/tutorial/` and its `make_store.py` are gone from this repository, no zip is attached to a release, and the {doc}`getting-started` ends with a commit and the first snapshot. The terminal recordings and screenshots of the tutorial are of these steps.
#### Changed — by default a store and a catalog are one unit

The store was made silently on the first write, and the catalog was a separate thing to set up: `chartbook ls`, `chartbook get-docs` and `chartbook catalog build` refused without one, `ls` offered to make one with a `[y/N]` and a title question, and `chartbook catalog init` asked for a title. Now the first command that needs the catalog makes it, `~/.chartbook/catalog.toml`, over the store this machine uses: at a terminal it asks `No catalog yet. Create one over your store at …? [Y/n]`, and Enter says yes; a script, a pipe or CI is not asked, and one line on stderr says it was made, since it names the machine's store and nothing is lost by making it. `chartbook snapshot` and `chartbook run --snapshot` offer the same once the snapshot is made, so that `chartbook catalog build` is the next command that works; `n` there leaves the catalog unmade and the command succeeds. `data.load(pipeline=…, dataframe=…)` makes it the same way, and says so on stderr, so `CatalogNotConfiguredError` is gone. `chartbook catalog init` stays, for making the catalog ahead of time or with a title, and asks nothing: the title is "My Catalog" unless `--title` says otherwise. A catalog the settings name is used as it is, and an old `~/.chartbook/chartbook.toml` still stops the command and names `chartbook catalog migrate`.

And one rule a catalog read had skipped: `data.load(pipeline=…, dataframe=…)` in a batch run (`chartbook run`, `CHARTBOOK_BATCH=1`) outside any pipeline now refuses as a reference does, since nothing would record the read; it had read the newest snapshot through the catalog.
#### Changed — `chartbook snapshot` says plainly when it made nothing

When the build's bytes and the lockfile's pins are those of a snapshot already at this commit, the command now says `No new snapshot: the same bytes and the same pins as the one made 2026-10-13 18:22 UTC.` where it said "Nothing has changed since the snapshot of …". (One exception came later in this release: the same bytes as a snapshot made before rows were recorded make one new snapshot, once, to record them; see "a snapshot records a dataframe's rows" above.) The rule is written down under `chartbook snapshot` in the CLI reference and in {doc}`guide/depending-on-pipelines`: a snapshot is the hash of every file the build made, so the same bytes make no new one, and new data at the same commit makes one that holds only the files that changed.

#### Fixed — a hint named a flag that always errored

`chartbook run`, refusing untrusted folders, could say to run `chartbook trust --members`, a flag that did nothing but error since catalogs stopped having working members, and the contributing page said the same. The flag is gone, and the hint says `chartbook trust FOLDER`, which trusts a folder and every pipeline under it. The trust line of `chartbook run --check`, which had a catalog branch nothing could reach, speaks of pipelines only.

#### Changed — the repository's README is the landing page's pitch

It said "a developer platform for data science teams" and showed commands from before 0.2. It now says what the documentation's front page says, shows the Quickstart's three files and its commands through the first snapshot, and links the guides.

## [0.5.1] - 2026-11-03

### Changed — the template's data window is committed, not read from `.env`

`START_DATE` and `END_DATE` were defaults in `src/settings.py` that `.env` could override, so two people building the same commit could pull different windows while ChartBook named both snapshots by that commit. They are now constants of `settings.py`, imported by every pull (`from settings import START_DATE, END_DATE`); `config("END_DATE")` raises and says where the date lives, so an old `.env` cannot move it. `END_DATE` is the pipeline's cutoff: the FRED pull stops there instead of at today, the Fed yield curve and the OFR repo series are kept to the window, the repo-rate charts end there, and moving it is a commit. The rule, in the template's `README`, `.env.example` and the skill: `.env` holds secrets and machine facts (API keys, `WRDS_USERNAME`, `DATA_DIR`); anything that changes what is computed lives in a committed file. The `examples/` pipelines follow it.

### Fixed — a pipeline pinned from one store, on a machine that writes to another

- **`chartbook snapshot` and `chartbook run --snapshot` of a pipeline pinned from a read-only store write the snapshot to the writable one.** With a catalog of two stores, a class's read-only store holding the upstream snapshots and the student's own first, a consumer pinned from the class store was refused with "the store at mine does not have it": the pins were checked in every store, and then checked again in the store the snapshot goes to alone. The lineage, its cycles and `--deep`'s walk are now checked once, in every store of the catalog, and the snapshot is written to its own store; a pin that no store holds is refused as before. `chartbook lineage` of a pipeline downstream walks from the snapshot in one store to the one it was pinned from in the other. The workaround, `chartbook store import` of the class store into your own, is no longer needed. The upstream snapshots stay in the store they were pinned from: a catalog without it shows the lineage as a gap.
- **A `git` dependency's pins, put back in a store that lacks them, can be read.** On a machine whose store did not have what a committed lockfile pins from a `git` dependency (a classmate's clone of the pipeline, a CI runner), `chartbook pin` said "1 put back in the store" and wrote the pin's snapshot with no records, so every read of the dependency failed with `AssetNotPinnedError` and `chartbook run`, `pin --frozen` and `run --frozen` refused. What was put back was looked up by the stand-in it was put under, while a pin that does not move holds its own hash; it is now found by that hash too, for that dependency only. The lockfile is not changed.
- **`chartbook lineage --rehash` with several stores reads each object in the store that holds it.** With two stores in the catalog, the pins in the second, it said every object of every snapshot "is not what its name says: not in the store", since each store was asked to hash again every object, and the first holds none of them; with one store it was right. Each store is now asked only of what it holds, a changed object in any store is still found, and one that no store holds is still a gap.

### Fixed — the catalog's charts, its page layout, and a long first build

- **A catalog lists and shows its charts.** Every chart in a catalog comes from a stored pipeline, and the page of such a chart had no date, so ABlog left it off the Charts page and out of its categories, and the page showed no chart. The page now has the date, category and tags a pipeline's chart page has, and shows the chart from the newest version that has it, with a link to that version.
- **The catalog's pages lay out as the theme does.** The catalog carried a copy of pydata-sphinx-theme 0.15's page layout. Under 0.16 and later, its search box and sidebar toggles showed bare above the header, and an empty sidebar took the left of the home page. The catalog now uses the theme's own layout, adding only the previous/next bar above each chart.
- **`chartbook catalog build` says what it is building.** The first build after an upgrade builds the site of every version in the store again, one Sphinx build each, which can take minutes. It now says how many it will build and counts them off; each is kept, and later builds reuse it.

## [0.5.0] - 2026-11-02

### Read this first: upgrading from 0.4.0

Nothing in the store, the lockfile or `chartbook.toml` changes. Two things in code do. `data.path()`, `assets.path()`, `models.path()`, `data.get_data_path()`, `chartbook path` and `chartbook data get-path` no longer hand out a folder for another pipeline's dataset of several files (a Hive folder or a glob) or for a model or files asset that is a folder: they raise `NoSinglePathError`, which names the calls to use. Read a dataframe with `data.load()` or `data.sql()`, list the files with `data.files()`, `assets.files()` or `chartbook path REF --files`, and lay a model's files out in a temporary folder for a loader that needs one with `assets.gathered()`. A store plugin implements `Store.files()`, which returns each file of an asset by its path inside the asset and where the store keeps it, in place of `Store.get()`, which returned a folder. The first command run after upgrading removes `~/.chartbook/cache/views`, where 0.4 gathered copies of data, and says so.

### Changed — `chartbook init` makes a dataframe and a chart for each data source chosen

A project scaffolded with a data source declared no dataframe and no chart unless it had both FRED and the OFR API, so its first site showed a notebook and nothing that the catalog, provenance or a dependency could use. Each source now brings a dataframe of what it pulls and a chart of it, declared in `chartbook.toml` and made by a short script in `src/` that reads the dataframe by name (`data.load("fred")`) and saves the chart with `chartbook.plotting`: FRED's policy rates, the Fed's zero-coupon Treasury yields, the OFR's repo reference rates, Bloomberg's S&P 500, CRSP's value-weighted index and the Fama-French factors. One source or several, the first `chartbook run` builds a page for each. A project made without a ChartBook site (`include_chartbook` no) gets the pulls alone, as before: a chart's script reads its data by name from `chartbook.toml`, which such a project has not.

### Fixed — the template's pulls

- **The Fed's yield curve is pulled.** Choosing it brought `load_fed_yield_curve.py` and no task that ran it.
- **CRSP-Compustat is pulled once, not on every build.** Its task's target was `CRSP_Compustat.parquet`, a file the script does not write, so doit took the task as never done and pulled from WRDS again each time. Its targets are the four files it writes; CRSP's stock pull lists the index file it writes too.

### Changed — a Quickstart, a tutorial, and a guide rewritten around what you are trying to do

New: {doc}`getting-started`, five minutes from an empty folder to a pipeline that makes a dataset and a chart and a site that shows both, with what each was made from; {doc}`tutorials/explore-a-catalog`, fifteen minutes with a catalog of three pipelines built on public data, downloaded with the release (`chartbook-tutorial-store.zip`), browsed, traced back to its sources, asked about by an agent and built on; and {doc}`guide/agents`, how an agent finds what exists, reads what it is, uses it and checks it, with `chartbook ls --json` and `chartbook get-docs`. The home page opens with a chart and a replay of browsing a catalog.

Each guide page opens with a complete example to run in a template project, then the next most common scenarios, and stops. New: {doc}`guide/reading-and-writing-data`, how you write your own outputs by name, read any pipeline's data in any shape, and what to do when a dataset has files and no one path. The dependencies, catalogs (now "Catalogs and Stores"), documenting and build pages are cut to the common path, with the reference carrying the rest.

### Added — standalone and shared snapshots, in words a person reads; a gc reminder

The store keeps each file once, so a snapshot's folder may hold only what changed, the rest of its files sitting in other snapshots' folders: such a snapshot is **shared**; one whose folder holds every file of its version is **standalone**. `chartbook store ls [PIPELINE]` lists every snapshot with which it is and how much its folder holds, and says that snapshots are removed with `chartbook store gc` and never by hand, since deleting one snapshot's folder can take files another uses. The first snapshot of a pipeline leaves a `README.txt` in the pipeline's folder of the store saying the same. After `chartbook snapshot`, `chartbook run --snapshot` and `chartbook catalog build`, one line on stderr says what `chartbook store gc` would clear and how much it would free, if anything, in each of the catalog's stores by its name; `--no-gc-reminder` silences it, and `chartbook catalog build --gc` runs gc after the build. Nothing is removed unless you ask.

### Added — `data.path` makes the folder it writes into, and `[project] scratch`

`data.path("merged_rates")`, and `assets.path` and `models.path` of this pipeline's own assets, make the folder the file is written into if it is not there yet, inside the pipeline's folder only. A new pipeline's first `df.write_parquet(data.path("x"))` no longer fails for want of `_data/`; polars makes a folder dataset's own folder when it writes with `partition_by`. Nothing is made for another pipeline's asset, read where the store keeps it or, linked, in its own folder. `[project] scratch = "./_tmp"` names where `data.scratch()` puts throwaway files, a path inside the pipeline; the default stays `_data/_scratch`. The scratch folder is not to be inside a declared dataset, files asset or model, whose files it would join and go to the store with: a manifest that declares one there is refused, and `data.scratch()` refuses to make the default there. A dataset of many files is declared as a folder, which `data.path` hands to `write_parquet(..., partition_by=...)`; a glob reads the same but is not a place to write.

### Added — `chartbook get-docs` and `chartbook ls --json`, for a script or an agent working from the catalog

`chartbook data get-docs` printed a dataframe's write-up and nothing else, so nothing working from the catalog without a browser could read what a chart's, a model's or a files asset's page says. `chartbook get-docs` prints any of them, by the ID `chartbook ls` prints or with keywords, and with no asset the pipeline's README: `chartbook get-docs yield_curve:chart/repo_rates`, `chartbook get-docs --pipeline yield_curve --chart repo_rates`, `chartbook get-docs yield_curve`. A dataframe's is its whole page, in Markdown, from its snapshot's index: its name, description and ID; its sources, providers and license; how it is pulled; its rows and the span of its dates; the snapshot it is from; then its write-up, and a table of its columns and their types, so an agent sees what a dataset holds without loading it. `chartbook data get-docs` prints the same page, and `assets.get_docs_page()` returns it; `assets.get_docs()` is the write-up alone. A note is its own text; a notebook has no write-up apart from itself, and is refused, saying so. `--path` prints where the write-up's file is instead. In Python, `assets.get_docs(pipeline, "chart/repo_rates")` and `assets.get_docs_path(...)` take the asset as `kind/name`, a bare name for a dataframe, and `None` for the README. Each reads from the pipeline's newest snapshot in the catalog's stores. `chartbook data get-docs-path`, `data.get_docs` and `data.get_docs_path` are as they were, except that a dataframe with neither `docs` nor `docs_path` is a `KeyError` saying so, where it was empty text. In an ID the last colon divides the pipeline from the asset, as in any reference, so a pipeline named by its repository URL reads too: `chartbook get-docs https://github.com/acme/yield_curve:chart/repo_rates`.

`chartbook ls --json` prints the catalog as a list of records, one per pipeline and per asset, each with its `kind`, `id`, `name`, `description` and an asset's `pipeline`. It lists every kind, models, files assets, notes and notebooks too, which the tree leaves out, and cuts off none of a pipeline known from the store alone, which the tree lists 100 of. `ls pipelines`, `dataframes`, `charts`, `stores` and `versions` take `--json` too.

### Changed — the catalog reads no data

A version's site, which `chartbook catalog build` renders for every snapshot of every pipeline, is built from the snapshot's documents, charts, notebooks, notes and its own `index.json`. The data is not laid out and not read: no dataframe, files asset or model is copied out of the store for it, and a version is built even when its data is not in the store. The index now records, when it describes a dataframe's file, what its page shows of the data: `glimpse`, the first rows as text, and `last_dates`, the earliest and latest of the columns' last non-null dates; and a files asset's text `preview`. A version rendered from the store shows those from its snapshot's index, and the pipeline's own `chartbook docs build` shows what it has just recorded instead of reading the file a second time. A table or query in a `[sources]` database is shown the same way, from what the index recorded of it. `chartbook.snapshot.materialize` takes `data=False` for this; `chartbook restore` and `chartbook run --upstream` lay out everything, as before. What a version takes from a stored index is checked for shape, since anyone on a team can write to a shared store, and a glimpse is capped at 20,000 characters. The schemas declare the three fields (`docs_src/design/index-schema.md`). A snapshot made by 0.4 has no glimpse recorded, so its version pages say so where the first rows would be, and show the dictionary, the row count and the date range as before.

### Changed — the store hands out files, and nothing is gathered into the cache

The store keeps each file once, so a dataset that grew over several snapshots has its files in several snapshot folders. 0.4 gathered such an asset into `~/.chartbook/cache/views/<hash>/` on every machine that read it, by link or copy, and nothing ever removed the folder: one `chartbook catalog build` could put gigabytes there, and on a synced Drive store made the service download every dataset it touched. Now every reader takes the list of files where they sit: `data.load`, `data.sql`, `data.files`, `assets.files`, `assets.index`, a version laid out for the catalog or by `chartbook restore`, and `chartbook store move`. Hive keys are read from each file's path inside the asset, never from where the store keeps it, so a dataset spread over snapshots reads the same as one in a folder; two partitions of the same bytes, which the store keeps once, each read with their own keys; and an S3 store's copies, kept by their hashes, read with their keys too. An S3 store hands out a file of one by its own name, a hard link to the copy kept by its hash, so `data.path` ends as the file does. `data.path` of another pipeline's dataset of several files raises `NoSinglePathError`, by declaration, so that a call that works does not stop working when the upstream takes another snapshot; a dataset of one file has a path as before, and so does every dataset of your own pipeline. `data.files` is new, the dataframe front door to `assets.files`. `assets.gathered` lays an asset's files out in a temporary folder, for a model loader that takes a directory, and removes it when the block ends. `Store.files` replaces `Store.get` in the plugin contract, returning a `KeptFiles` (`chartbook.store`). The design is `docs_src/design/plan-data-reads.md`.

### Changed — shorter names for a version's site, in the catalog and in the cache

A version's name is its commit and the time the snapshot was made, to the second: `b6ea3aa-20261031T145410Z`, where it was `b6ea3aa-20261031T145410.668357Z`. It is the same in every store that holds the snapshot. Of two snapshots of one commit made in the same second, the later keeps the fraction of its second in its name. A catalog's links to its versions change with it (`versions/<pipeline>/<version>/`). The site a catalog build keeps on this machine is at `~/.chartbook/cache/versions/<12 hex digits>/`, a hash of the pipeline, the commit and the time the snapshot was made, rather than `versions/<pipeline>/<version>/<ChartBook's version>/`; which ChartBook built it is in its marker of done, and a change to ChartBook still builds it again. Under the default cache on Windows, the deepest file of a version's site was 234 characters, of the 259 Windows takes with long paths off; the same file is now 165, the pipeline's name in its path once rather than twice. What 0.4 kept of a version is removed once this version builds it, or when `store gc` removes its snapshot.

### Fixed — on Windows, after a test on a real store and catalog

- **A record past Windows' path limit is read, and gc takes nothing because of it.** With long paths off, a snapshot whose `_chartbook/snapshot.json` is 260 characters or more was passed over as one being made: `store ls`, `store info` and the catalog showed only the pipelines with shorter paths (2 of 16 on a store in a long folder), and `store gc` took a day-old folder whose record it could not see for one begun and given up, and removed its files. ChartBook now reads the store's own records in the form Windows takes whatever its length, as it already asked whether a file is there. `store info` warns of a catalog store in too long a folder, as it did of the store the settings name.
- **A version's site is built under the default cache.** It was built in a staging folder whose name was 34 characters longer than its own, which put Sphinx's files past 260 characters for a pipeline ID of 30 or so: the version was kept as one that could not be built, saying "No such file or directory". The staging folder's name is now shorter than the kept one's, and a site that would still be too deep says so, names the two ways out (long paths, or a shorter `[cache] path`) and is tried again next time. A version whose pages would be too deep in the catalog's own folder is linked to the page that says why, and no longer stops the whole `catalog build` when it is copied; each such warning is said once, where it was said twice.
- **ChartBook 0.4's `views/` is removed only when nothing is reading it.** A file a 0.4 process had open left the whole folder, and the marker said it was done, so it stayed for good. Each gathered asset now goes on its own, what is in use stays and is said, and the next command tries again.
- **A project made by `chartbook init` builds in a folder whose name has a space.** The template's `dodo.py` handed nbconvert, jupytext, `move` and Stata (under `C:\Program Files`) unquoted paths, so nbconvert wrote a notebook's HTML into a folder beside the project, named for the part before the space, and `move` failed. Every path is quoted, there, in the examples, in this repository's `dodo.py` and in the template's notebook skill.
- **A version's page no longer links the temporary folder it was built in.** Without a `site_url`, a version built from the store had the default, `file://C:/Users/.../Temp/chartbook-version-.../docs/index.html`, shown as "Pipeline Web Page". A build from the store has no default now, and a pipeline's own default is a proper file URI (`file:///C:/...`, a space as `%20`).
- **`file:///C:/My%20Drive/store` is read as `C:\My Drive\store`.** A store's file URL is percent-decoded, as a browser and `Path.as_uri()` write it, where it named a folder called `My%20Drive` and the store looked empty.
- **A link is used when code names the dependency by its short name.** `chartbook link acme/yield_curve FOLDER` was passed over by `data.load("yield_curve:x")`, the form the guide uses, which read the pin with no warning. The links file is written with `/`, and a working copy on another drive with its whole path, where `os.path.relpath` raised. A site folder, or a file to snapshot, on another drive than the pipeline no longer raises it either: the first is recorded by its whole path, the second refused with the store's message.
- **`store gc` prints another machine's lockfile as it wrote it** (`/Users/x/rates/chartbook.lock`, not `\Users\x\...`), and a note's path in the store's own separators.
- **A store in too long a folder says so when a snapshot would make it.** The store's folder was made before its paths were checked, so on Windows with long paths off a store in a folder of 248 characters or more stopped `chartbook snapshot` with "The system cannot find the path specified"; it now says the length, the limit and the two ways out, and writes nothing.
- **A `git` dependency's files fit where they did before they were checked out.** A checkout, a working copy and a clone were each made in a folder named for the commit and 32 more hex digits, 37 characters longer than the folder it became, so a dependency's deeper files went past 260 characters while being checked out (`chartbook run` said the dependency "could not be pinned"). The folder is now named shorter than the one it becomes. When Windows refuses for a moment to rename a folder just made, as it does while a virus scanner reads it, the rename is tried again for two seconds, there and for a version's site; a version's site that still could not be kept is said, and built again next time, where it was linked as built and was not there.
- **A file written in a store on Google Drive, or read by a virus scanner, is put in place.** Every file ChartBook writes whole (a snapshot's record, the note of what a lockfile keeps, an object, the store's marker, the lockfile, the trust file, the machine's ID, the hash cache, a file of a bucket's cache, and what `chartbook store migrate` moves) is written beside its place and then moved there, and Windows refuses that move ("Access is denied") while another program has the file open: a sync client such as Google Drive for desktop, the search indexer, or a virus scanner reading the one before. The move is now tried again for two seconds, as a folder's rename is above. It was seen once in about 40 runs of the lockfile tests on a machine with a scanner, where the note a pin writes of its lockfile was refused.
- **The template's LaTeX reports compile with TeX Live 2026.** Its header loaded `thmtools`, which nothing used, and whose 2023 release breaks `\newtheorem{mylemma}[proposition]{Lemma}` under the 2026 LaTeX kernel ("Command \c@mylemma already defined").

### Fixed — after building a real catalog with 0.5.0

- **What 0.4 gathered before the settings moved the cache is removed too.** The first command of 0.5 removed `views/` from the cache `[cache] path` names, and left the one in `~/.chartbook/cache`, where 0.4 gathered before the setting was made, which nothing reads now: 2.4 GB on the machine it was found on. It goes as well, when it holds only what 0.4 gathered. A cache that `CHARTBOOK_CACHE` moves for one process leaves the default one alone.
- **No page links to a chart feed that is not written.** ablog writes `atom.xml` only when `blog_baseurl` is set, and none is, but the charts page, and its archive, category and tag pages, linked to one in their head. The link is gone, from a pipeline's site and from a version's: the `setup()` a build from the store adds to `conf.py` now calls the template's, which it replaced.
- **`chartbook catalog build` no longer says "regenerated 0 of 0 pipeline(s)".** A catalog's pipelines are its stores' snapshots, which that count never saw; the line now says what changed and what Sphinx read. A pipeline's own build says it as before.

### Fixed — found while writing the tutorial

- **A command's output read through a pipe on Windows no longer stops it.** Windows writes a pipe or a file in its ANSI code page (cp1252), which has no `├──`, `→`, `·` or `…`, so `chartbook lineage | head`, and any command an agent ran, since an agent reads every command through a pipe, raised `UnicodeEncodeError` at the first such character. ChartBook writes a pipe or a file in UTF-8; a console is as it was (#164).
- **A static chart's caption, note and source are below the x-axis title.** They were drawn at a fixed place under the axes, on top of `x_title` in the PNG and PDF; they now go below whatever is under the axes (#166).
- **A dual-axis chart's caption, note and source are drawn** in its PNG and PDF. `DualAxisConfig` took them, and the static chart left them out.
- **A site whose `[project]` has no `maintainer`, or a blank one, says "© Copyright 2026." in its footer**, where it said "© Copyright 2026, .", and so does a catalog's (#166).

### Fixed — after a last review before the release

- **`data.sql` of another pipeline's dataset spread over snapshots, with a `*` in a Hive key's value** (`tag=a*`), stopped with "is not in the subpath of": the check for such a key read each file's place in the store, which leads into another snapshot's folder. It reads each file's path inside the dataset, as the rest of the read does.
- **The scratch folder is refused where a glob reaches, and where it holds an asset.** `path = "./_data/**/*.parquet"` (or `"./_data/**"`) matched the files of the default scratch folder, `_data/_scratch`, which were then hashed with the dataset and went to the store with it; `data.scratch()` now refuses that and says to name one outside (`[project] scratch = "./_scratch"`). `scratch = "./_data"` with a dataset in `_data/` is refused too: the scratch folder is throwaway, and deleting it would delete the dataset.
- **`data.path` of a deep Hive dataset in an S3 store raises `NoSinglePathError`**, where it raised `IndexError` counting the folders its files are kept in.
- **The guide no longer says `data.files` gives polars or DuckDB the Hive keys.** Where a file is kept need not say them; read a partitioned dataset with `data.load` or `data.sql`.
- **The removal of 0.4's `views/` takes only what 0.4 gathered.** In an S3 store's cache it also took a pipeline, an asset folder or a bucket's prefix named `views`; the cache is downloaded again, so nothing in a store was lost.
- **The gc reminder says nothing of what gc removes without saying.** A record a pin made, whose files a kept snapshot holds, was counted as a snapshot to clear "older than 7 days", where `store gc --dry-run` said "Nothing to remove."
- **A stored index whose `location` is not a table no longer stops a version's site**, and a `modified_at` not of the shape ChartBook writes is passed over, on a version's pages and the catalog's: anyone on a team can write a shared store.
- **`chartbook store ls` says when the store's folder is not there**: not made yet, or a synced folder that is not mounted, where it said only "No snapshots."
- **A version's name and kept site follow the snapshot, not its folder.** A copy of a snapshot in a second store, whose folder there may be named a second earlier or later, linked to a page that was not there, and two snapshots of one commit in the same second in two stores shared one kept site, so a catalog showed one version's pages for the other.
- **A table or a query from a 0.4 snapshot says its first rows were not recorded**, where its version's page said "Error reading file: … is not there" (found on a second machine; #158).
- **`chartbook add` with a bare name writes the pipeline's full ID, or nothing.** With the store holding `tutorial/treasury_curve`, `chartbook add treasury_curve` wrote `"treasury_curve" = {}`, failed to pin it, since no snapshot has that ID, and left it in `chartbook.toml`; after `chartbook add tutorial/treasury_curve`, `data.load("treasury_curve:zero_coupon_yields")` still read the bare entry and raised `AssetNotPinnedError` (#165). A bare name is now the one pipeline in the stores whose ID ends in it, as `chartbook get-docs` reads one, and that ID is written. When several end in it, they are listed; when none does, the command says which IDs the stores hold; either way nothing is written. An entry an earlier `add` left is named, with how to remove it: delete its line.
- `assets.gathered` is in `chartbook.assets.__all__`; the Claude skill and `llms.txt` describe `[project] scratch`, `data.files`, `NoSinglePathError` and the new guide page; the docs' own version comes from the package.

### Fixed — `chartbook store export` finds the store that holds the pipeline

With several stores in the catalog, `chartbook store export PIPELINE` stopped with "Select a store with --store NAME" however many of them held the pipeline. It now works in the one store that holds a snapshot of it, says which stores do when more than one does, and says so when none does; `--store NAME` still chooses. `import`, `migrate`, `gc` and `verify` are as they were.

### Fixed — `chartbook store move` leaves no copy of the pipeline in its source

`store move` cleared the source's snapshot records but left every file they named in the source store, so a move copied the data and removed none of it. It now removes the moved pipeline's files from each source once their copies are verified, as `store gc` would, and looks in no other pipeline's folder. A source that refuses a removal is reported after routing, saying the snapshots moved and which files stayed. Two names for one store (a folder spelled in another letter case, or reached through a link) are refused before anything is touched, since the move would take the store's own records for the copies and remove them. `--keep` leaves the source as it was. A store plugin gains `Store.tidy_pipeline(pipeline)`; the default removes nothing, as before. To clear what an earlier move left, run `chartbook store gc --store NAME` on the source.

## [0.4.0] - 2026-10-30

### Read this first: upgrading from 0.3.0

0.4.0 makes a catalog a view of stored snapshots. Its file is `catalog.toml`, and its `[stores]` table lists the stores to read. A pipeline appears after its owner makes a snapshot; the catalog no longer reads working folders. The snapshot layout, plugin Store contract, content hashes, and lockfile format are unchanged, so a 0.3.0 store needs no store migration.

Run `chartbook catalog migrate` once to convert your existing catalog. It keeps an exact `chartbook.toml.pre-0.4.bak` backup, preserves project settings and pipeline notes, and lists pipelines that need a snapshot. Run `chartbook snapshot` in each of those pipeline folders, then `chartbook catalog build -f`. With a catalog elsewhere, pass `--catalog PATH` to migration. After checking the new catalog's `[stores]`, remove the obsolete `[store]` table from `~/.chartbook/settings.toml` if you no longer need it as a fallback for other catalogs; leaving it there produces an ignored-setting warning.

Update build scripts, including `dodo.py`: replace `chartbook docs generate -f` with `chartbook docs build -f`, and `chartbook catalog generate` with `chartbook catalog build`. Replace calls that run the pipeline's build with `chartbook run`. The pipeline's build script must run `chartbook docs build -f` as its final documentation task; `run` does not add that step itself. To replace `chartbook catalog add FOLDER`, run `chartbook snapshot --project-dir FOLDER`. To connect an existing store, use `chartbook store add NAME URL`.

**Breaking changes:**

- Catalogs use `catalog.toml` and named `[stores]`. Working-folder `[pipelines]` paths and `members` are removed; optional notes may still disable a pipeline or select its repository.
- `chartbook catalog add`, catalog execution, catalog member checks and `chartbook trust --members` are removed. Run and check individual pipelines; the catalog's Diagnostics page checks snapshot metadata.
- `chartbook build` is removed. `docs generate` becomes `docs build`, and `catalog generate` becomes `catalog build`. Old spellings fail with replacement instructions.
- Catalog reads require snapshots. The implicit working-folder fallback is removed; use an explicit `chartbook.links.toml` override in a consumer during development.
- `CHARTBOOK_STORE` selects the process's only store, overriding the catalog's stores.
- Catalog pipeline and asset pages are hubs with new addresses. Version sites keep their paths.

### Added — named stores and publishing destinations

Reads choose the newest snapshots across stores. Writes follow catalog routing, allow repeated `snapshot --store NAME`, and can publish verified copies to several stores. Read-only stores refuse writes; unavailable stores are reported. `store add` and `store remove` preserve catalog comments. `store move` verifies copies before removing sources, supports a dry run and keeping source copies, and updates routing. Garbage collection uses each store's own retention notes.

Dependencies may name a portable publishing store URL. S3 supports `?anonymous=true`; `chartbook add URL` records the upstream repository. `chartbook ls stores`, `ls versions` and the catalog's Stores page show the configured stores and their snapshots.

### Added — explicit working-copy links

`chartbook link ID FOLDER` checks identity and writes `chartbook.links.toml`. Reads follow those overrides, warn, and record them in build indexes and provenance. Frozen runs and CI ignore links, and snapshots refuse while a links file exists.

### Changed — catalogs render snapshot hubs

Pipeline and asset hubs show versions, differences between their indexes, and current metadata from stored snapshots. Table and query version pages read stored parquet. Published indexes omit local store paths. Dataframe version entries stay beneath the Versions heading, separate from the current data dictionary. Catalog pages describe stored snapshots without claiming that a working folder is absent from this machine.

### Removed — working-folder catalog membership and combined builds

Pipelines enter catalogs through snapshots. The pipeline's task runner owns its final documentation step. Catalog migration reports missing snapshots and explains how to retire the settings' old store table. See {design}`plan-0.4.0` and {doc}`guide/catalogs-and-data`.

## [0.3.0] - 2026-10-29

### Read this first: upgrading from 0.2.0

0.3.0 makes the store a folder a person can read and send: one folder for each pipeline, one for each snapshot, the pipeline's files at their own paths, and each file kept once ({design}`plan-0.3.0`). A dataframe can be CSV, JSON lines or Arrow IPC as well as parquet, and a pipeline can keep files that are not tables under `[files]`. Lockfiles and content hashes are unchanged: everything pinned stays pinned to the same bytes.

**Upgrading a store.** 0.3 refuses a store of 0.2, and 0.2 refuses one 0.3 has moved, each saying what to do. Upgrade every machine that uses a store to 0.3, then run `chartbook store migrate --dry-run` and `chartbook store migrate` on one of them. It moves files by renaming them, so a store in a synced folder uploads nothing again; one cut short goes on when it is run again. A store in a bucket is moved by syncing it to a folder, moving that, and syncing it back.

**Breaking changes:**

- The store's layout, above. Its records are `chartbook/snapshot/v2`.
- For a store plugin: `Store.begin` makes a snapshot (`PendingSnapshot`), and `get` and `has` take the pipeline.
- ChartBook needs polars 1.33, DuckDB 1.5 and pyarrow 16 or later (was polars 1.20 and DuckDB 1.4).
- `data.load()` reads a file's schema when it is called: a file not built yet raises `FileNotFoundError`, and one that is not its format raises `UnreadableTableError`, then and not when the frame is collected.
- `data.sql()` and `data.ref()` read a folder of parquet as its parts, with its Hive keys from below it and none from the folders above it.
- A declared `path` whose own parts name a file or folder with `[`, `*` or `?` in its name is refused by `chartbook check` and `chartbook snapshot`.

### Added — `[files]`: files that are not tables, kept, pinned and documented (#133)

A pipeline can declare any file, folder or glob of files as an asset under `[files.<name>]`, whatever is inside: an archive of gzipped JSON lines kept in its source's format, a corpus of text or HTML, PDFs, images, NumPy arrays, a SQLite file, a vendor's zip. It takes `path` and the fields a dataframe has to say where it came from and who may use it (`description`, `docs_path` or `docs`, `sources`, `providers`, `license`, `restrictions`, `tags`, `keep`, and fields of your own). Its address is `file/<name>`, and another pipeline's is `pipeline:file/<name>`. `chartbook snapshot`, `pin`, `update`, `restore`, `lineage` and `store gc` treat it as any other asset. ChartBook never reads the files but for a short preview; reading them is your own code ({ref}`[files] <files>`).

- **`assets.files(ref)`** gives an asset's files, sorted: the file, a folder's files, or a glob's matches, the files its hash is made of. It works for a dataframe of many parts and a model that is a folder too, so a consumer no longer expands a glob itself (#135). `chartbook path REF --files` prints them.
- **`assets.index(ref)`** is a polars LazyFrame with one row per file, `path`, `size_bytes` and `sha256`, and a column for the key of each `key=value` folder, to pick files with before opening any. Of another pipeline's asset, the sizes and hashes come from the store's record, and nothing is read; of this pipeline's, the files are hashed, each read again only when it has changed.
- **Its page** says how many files it has, how large they are and how many of each type, lists the first 50 with their sizes, and previews one: the first lines of a text or JSON-lines file, gzip included, with a line of JSON pretty-printed (at most 4 KB is decompressed), or a thumbnail of an image. A pipeline's front page and a catalog list files assets, and the site's `llms.txt` has a section for them.
- **`index.json`** has a `File` record, with a JSON Schema: its content hash, `file_count`, a count by type (`extensions`: the 20 most common, the rest counted together) and its first 1000 files. A field of your own named `files`, `file_count` or `extensions`, on any asset, is left out of `index.json` with a warning, since the index uses those names; rename it to keep it.
- **`chartbook check`** reports a path that matches no file, a folder with nothing in it included (not with `--skip-outputs`, as for a dataframe), a write-up that is not there, and a license that has expired. A `[policy.required]` list may name `files`; by default `name`, `description`, `sources`, `providers`, `tags`, a write-up and `path` are recommended.

**A dataframe of many parts shows its parts** (#135). Its page lists each file with its size and its rows, read from the parquet footer alone, and, for data in `key=value` folders, each partition key and its values. Its record in `index.json` has the same, under `file_count` and `files`.

### Fixed — DuckDB 2.0

A fresh install of ChartBook takes DuckDB 2.0, in which a relation has no `fetchone()` and a result read only in part keeps its connection busy. A query in a DuckDB source was recorded by `chartbook snapshot` as not built, and the index had no row count or dates for a table or a query. ChartBook now fetches each result whole, which DuckDB 1.5 and 2.0 both take. So does the yield-curve example's `build_duckdb.py`. A build script of your own that calls `con.sql(...).fetchone()` calls `.fetchall()` instead under DuckDB 2.0.

### Added — tables stored as CSV, JSON lines or Arrow IPC

A dataframe's file can be CSV or TSV, JSON lines (NDJSON, gzipped or not) or Arrow IPC (Feather), as well as parquet, and `data.load()`, `data.sql()`, the dataframe's page, `chartbook create-data-glimpses` and the index read it as they read parquet. Data that arrives as CSV can stay that way, and an API's `.jsonl.gz` pull is a table of structs and lists. The format is the entry's new `format` key (`"parquet"`, `"csv"`, `"jsonl"` or `"ipc"`), else the ending of its path (`.parquet`, `.csv`, `.tsv`, `.csv.gz`, `.tsv.gz`, `.jsonl`, `.ndjson`, `.jsonl.gz`, `.ndjson.gz`, `.arrow`, `.feather`, `.ipc`); a path whose ending names none, a folder among them, is parquet, as every path was before. The new `read_options` gives the reader of a CSV or JSON lines file its options, by polars' names: `separator`, `has_header`, `quote_char`, `skip_lines`, `null_values`, `decimal_comma`, `schema_overrides` and `infer_schema_length`. `data.sql()` gives DuckDB the same ones in `read_csv(…)` or `read_json(…)`, under its own names and so that each means the same, and says what DuckDB would otherwise guess as polars reads it: the quote and its escape, the names of a file with no header (`column_1`, `column_2`, …, which ChartBook names alike in both engines and every polars) or with an empty or repeated name in its header, an empty field as null and a quoted one as empty text, and the 20480 rows both infer types from (polars' own default is 100). Polars' `comment_prefix` and `skip_rows` are left out, since DuckDB reads them otherwise. A JSON lines file's `schema_overrides` are cast by polars after the read, and `data.sql()` hands DuckDB the frame polars reads of such a file, since DuckDB's casts round, trim and parse otherwise. Each JSON lines file of a glob or a folder is inferred from its own lines, and the files read by one scan under all their columns, so a field the later ones bring is kept. DuckDB has no reader of Arrow IPC of its own, so `data.sql()` hands it the files as an Arrow dataset, once per set of files. `data.ref()` of an Arrow IPC file, or of a JSON lines file with overrides, says it has no text in SQL. A manifest with a `format` ChartBook does not read, or an option it does not pass on, does not load.

One reader does all of this, `chartbook.formats`, where `data.load()` and the glimpse each chose a reader before (the glimpse read a single `.csv`, and `data.load()` did not). `data.load()` reads a file's schema when it is called, not when the frame is collected, so a file that is not what it is taken to be raises `UnreadableTableError` then, saying which format it was read as, what said so and what the reader said; and a file not built yet, or a glob that matches nothing, raises `FileNotFoundError` then, where `data.load()` used to hand back a frame that failed when it was collected. A folder is read as its files of its format, with the Hive keys below it that every file has, of the types and values polars gives them, or as text where polars reads none (a time of day, or a value with a `*`, which polars takes for no key), and none of the folders above it; a filter on a key reads only the files it names, as it did, unless a `key=value` folder is above the one declared, whose files are then given their keys one by one and a file's own column of that key's name is kept. A folder of parquet with nothing else in it is handed to polars whole, as it was. A path that is there is itself, whatever its name holds: a `[`, `*` or `?` in it (`run [1]`, `tag=[draft]` as polars writes it) is not read as a glob, by polars or by DuckDB. With `format` given, a folder whose files lack that format's endings is read as the files with its most common ending, a `README` or a `schema.json` beside them passed over. A snapshot's or a pin's record keeps the `format` and `read_options` its manifest gives, and only when it gives them, and a pin of a folder declared as `prices.csv` is read by its declared ending, so a pipeline that reads another's CSV reads it as its owner does. A download from the dataframe's page keeps its file's ending (`rates.csv.gz`) and says its format. Hashing and the store do not change: they keep bytes, whatever the bytes are.

### Changed — `data.load()` reads a glob in every format

`data.load(..., format="pandas")` and `format="polars_eager"` read a glob as `format="polars"` does, collected, where they raised "Glob patterns in a dataframe's path only support format='polars'". A folder of parquet is read with pandas as before, its Hive keys as categories, and now as the parts the other formats read of it, so a `README.txt` or `_SUCCESS` beside them no longer breaks the read. `data.sql()` reads a folder of parquet as its parts too, so `data.ref()` of a folder lists its parts, with the types polars gives its Hive keys (`hive_types`), where it was `read_parquet('<the folder>')`: handed the folder, DuckDB took its `.parquet` files only (not Hive's `000000_0`), took the keys of the folders above it, and gave a key above and below the folder the value above, in every row.

### Changed — ChartBook needs polars 1.33, DuckDB 1.5 and pyarrow 16

`data.sql()` and a table or query in a DuckDB source come back as DuckDB's lazy frames, which are built on polars' plugin for readers. Later releases of DuckDB 1.5 ask polars for a part of that plugin that polars has from 1.33 (`is_pure`), and DuckDB 1.4's lazy frames close their connection under polars 1.33 and later, so ChartBook needs polars 1.33 or later and DuckDB 1.5 or later. They were 1.20 and 1.4, which `pip` could pair with a DuckDB or a polars they do not work with. Polars writes the text of an Arrow IPC file as `string_view`, which pyarrow reads from 16, so ChartBook needs pyarrow 16 too. The project template asks for the same.

### Added — `chartbook store export` and `store import`: one pipeline's snapshots, sent and taken in

`chartbook store export ID --to FOLDER` writes a pipeline's snapshots into a folder laid out as a store, `FOLDER/pipelines/<pipeline>/`, to send to a collaborator: every snapshot its owner made, the newest alone with `--latest` (one complete snapshot, every file it needs in its own folder), or those `--snapshot` names. `chartbook store import FOLDER` copies the snapshots of such a folder, of a store, or of a pipeline's folder copied by hand, into this machine's store, every file checked against its record as it is copied; a file the store holds is not copied again and nothing is written over. The collaborator's pipelines then pin it by its ID ({design}`plan-0.3.0`, "Sharing one pipeline").

### Fixed — on Windows, a path too long for it is said as such (#136)

Windows refuses a path of 260 characters or more unless long paths are turned on, which they are not by default, and said only "No such file or directory" for a file ChartBook was making. On such a machine the store now checks each path before it writes, and a snapshot or a pin that would make one too long writes nothing and says the path's length, the limit, and the two ways out: turn long paths on (`LongPathsEnabled`, which needs an administrator), or use a store in a shorter folder. A file another machine wrote under a path this one cannot take is said the same way when it is read. `chartbook store info` warns when the store's folder leaves its paths too little room. With long paths turned on, nothing is checked: Python takes them. The store's own paths are not given the `\\?\` form, which would lift the limit without the setting: a reader such as polars or DuckDB is not sure to take it.

### Changed — the store: a folder for each pipeline, a folder for each snapshot, each file once (breaking)

The store is laid out for a person to read ({design}`plan-0.3.0`). At its top, `pipelines/` holds one folder for each pipeline, named by its ID with `/` written as `+` (`ftsfr+fed_yield_curve`). In it, each snapshot is a folder named by when it was made and its commit, `2026-10-26T182205Z_9b1e22d7a0c4`, holding the pipeline's files at their own paths, as in a checkout: `_data/treasury_rates.parquet`. Each file is kept once, in the first snapshot that had it, so a dataset that grows by a file a year stores only the new year (#135): a later snapshot's folder holds what is new or changed, and its record, `_chartbook/snapshot.json`, says for every file of every asset its hash, its size, and which snapshot's folder keeps it. A table or query written out as parquet is in `_chartbook/tables/`, and the version's index in `_chartbook/index.json`. To give a collaborator one pipeline's data, copy its folder; copied into another store's `pipelines/`, it is that pipeline's snapshots there too.

Nothing about what is pinned changes: an asset's content hash is what it was, so every lockfile pins what it pinned. A reader is handed the asset's files under their own names, where the store keeps them when one snapshot's folder holds exactly them, else gathered into this machine's cache (`views/`, by link where the disk allows). The store keeps only its own bytes: a file goes in by a copy-on-write clone or a copy. A `git` dependency's pinned files are a snapshot of the same shape in that pipeline's folder, which says a pin made it (`"made_by": "pin"`), and which a pin by ID never takes for its owner's.

- **Upgrading.** A store of 0.2 is refused, and says what to do; `chartbook check` checks the rest and warns that a model's `trained_on` and labels could not be. Upgrade every machine that uses a store to 0.3, then run `chartbook store migrate` on one of them (`--dry-run` says what it would move). It moves files by renaming, so a store in a synced folder uploads nothing again, and a migrate cut short goes on when it is run again; until it has finished, `chartbook store gc` removes nothing from the store. A machine still on 0.2 refuses the moved store. A store in a bucket is moved by syncing it to a folder, moving that, and syncing it back.
- **`chartbook store gc`** clears snapshots as before, and their files with them, but a file a later snapshot uses, which stays where it is. A snapshot whose bytes a lockfile pins and that no kept snapshot holds is kept, since its record says where they are. In a store users share, what gc could not remove is listed with what to do.
- **The record** is `chartbook/snapshot/v2`.
- **For a store plugin:** `Store.begin` makes a snapshot (`PendingSnapshot`: `put`, then `write`, last); `get` and `has` take the pipeline, and `get` the name a one-file asset is read by; `put` with no snapshot keeps an object no pipeline owns, under `pipelines/+unowned/`. The S3 store has the same layout in its bucket.

### Added — `chartbook check` warns about a path that names one file of a set

A dataframe whose `path` names one file, beside files named the same but for a number or a date that no asset declares, draws a warning that gives the glob that names them all: `_data/transcripts_2026.parquet`, beside `transcripts_2014.parquet` … `transcripts_2025.parquet`, is told to write `path = "_data/transcripts_*.parquet"`. A pipeline whose manifest named the latest year shipped that year alone, and its earlier years went missing without an error (#135). It asks a lot before it speaks. Only the file's own folder is looked at. A sibling differs from the file only in its runs of digits or dates with `-` or `_` between their parts (`2026`, `20261027`, `2026-10`, `2026_10`), each with as many digits in each part, and at least one run that differs is a date or a number of two digits or more, so `results_v2` beside `results_v1` and `yields_10y` beside `yields_2y` are passed by. A file that some path of the manifest names already, a dataframe's, a model's or a glob's, is not counted, and it takes two that no path names. Where more than one run differs, each is a `*` (`transcripts_*_q*.parquet`); where a `*` would take in a file that is not one of them (`transcripts_sample.parquet`), the glob has a `[0-9]` for each digit. It is a warning and does not fail the check. Models are not looked at, since a model's path cannot be a glob.

### Fixed — a file in a folder with `[` in its name is hashed as itself

A path is joined to the pipeline's folder before its files are found, so a pipeline in a folder such as `Research [2026]/` had a glob character in every path, and a file or folder that was there was read as a glob that matched nothing: it had no hash or time in the index, and `chartbook snapshot` recorded it as not built. Now a path that is there as written is that file or folder, whatever characters are in it, and a glob in such a folder is matched below the folders that are there as named. So is a dataframe's download link. Its data is read there too: `data.load`, `data.sql`, the glimpse on a dataframe's page and the dates in its table read a file, a folder or a glob in such a folder, of every format.

A declared path whose own parts name such a file or folder, `path = "./_data/[raw]"` or `"./_data/[raw]/*.parquet"`, is refused: a reader decides from the declared path whether it is a glob, and would take `[raw]` for a pattern. `chartbook check` fails it, `chartbook snapshot` stops on it once it is there (and so does `chartbook run --snapshot`, which can only tell once the build has made it), and a `git` dependency's asset declared so is not pinned and is a problem, each saying to rename it. A folder above the pipeline's own, such as `Research [2026]/`, is not part of a declared path and is fine.

### Changed — a new project's CI runs `chartbook check --skip-outputs`

The GitHub Actions workflow the project template makes now runs `chartbook check --skip-outputs` after the tests, in the environment it installs, so a pull request that loses a write-up, a note or the README, or lets a license expire, fails its checks. Built files are not looked for, since a checkout has none. In a project made without a ChartBook site there is no `chartbook.toml`, and the step is skipped. This waited on 0.2.0 being on PyPI, which it is. A project made before can add the step to its own workflow:

```yaml
- name: Check the ChartBook manifest
  if: hashFiles('chartbook.toml') != ''
  run: |
    source .venv/bin/activate
    chartbook check --skip-outputs
```

The workflow also installs a project made for uv now. Such a project has a `pyproject.toml` and no `requirements.txt`, and the workflow's `pip install -r requirements.txt` stopped there, so nothing ran; it now runs `uv sync`, as the project's README says to, and `pip install -r requirements.txt` where there is one (pip, conda and pixi). It runs on the project's own Python where a `.python-version` names it, and on 3.12, not 3.10, where none does. A project made for uv now has one, holding the Python chosen when it was made, as `uv init` writes it: its `pyproject.toml` says only the least it takes (`>=3.12`), from which uv, or the action that sets up Python, would take the newest there is. uv uses the Python set up and downloads none, so a project that asks for another fails at the install and says so, and no interpreter outside `.venv` is left for the next run's cache to lack. The cache follows `pyproject.toml`, `uv.lock`, `.python-version` and the Python set up as well, and the workflow uses `actions/setup-python` v5 and `actions/cache` v4.

### Added — a lockfile says which pipeline each dependency's pins came from

Each dependency in `chartbook.lock` now has `pinned_from`: the pipeline its pins came from, by that pipeline's own ID rather than the key it is depended on under. For a `path` dependency, or one named by its ID, it is the pipeline of the snapshot pinned. For a `git` dependency it is the pipeline its clone holds: its `[project] id`, else the ID its repository's address gives (`repo_url` in its manifest, else the address it was fetched from), as for any clone at the top of its repository. The store keeps a snapshot by its pipeline's ID, and the layout planned for 0.3.0 keeps each pipeline's snapshots in a folder of its own ({design}`plan-0.3.0`), so this is how a reader of the lockfile will know where to look without searching the store.

A lockfile written by 0.2.0 is read as before. An entry gains `pinned_from` when its pin is made or moved: `chartbook update` adds it, and `chartbook pin` with nothing to pin still writes nothing. The field says where the pins are kept, not what they are, so `chartbook snapshot` does not take a lockfile that only gained it for pins that moved, and gives back the snapshot it made before.

## [0.2.0] - 2026-10-26

### Read this first: upgrading from 0.1.1

This is the first release since 0.1.1. A 0.2.0 was prepared on 2026-10-12 and never published; what it held is at the end of this release's entries, under "Earlier in this release", and its breaking changes are in the list below. The entries are newest first, each written as its piece landed. Where a later entry changed what an earlier one says, the later one holds.

**Breaking changes:**

- `chartbook install skill` is `chartbook install claude-skill`, and the skill's version is in its `SKILL.md`, not a `.chartbook-skill-version` file beside it.
- What `chartbook build` did in 0.1.1, render the site, is `chartbook docs generate` now, and `chartbook build` makes everything current: it runs the build script, then generates the site. A `dodo.py` task that says `chartbook build -f` must say `chartbook docs generate -f`: where the pipeline also has a build command, `chartbook build` stops and says so, and `chartbook check` reports it. `chartbook browse` is `chartbook docs open`; `chartbook catalog build` and `catalog browse` are `chartbook catalog generate` and `catalog open`.
- A pipeline's ID comes from its repository (`repo_url`, else the `origin` remote), not its folder's name, and a scope worked out from it is lowercased. A clone in a folder named otherwise than its repository now takes the repository's ID, so its ID changes (one in a subfolder, with no remote, or with `[project] id` keeps it). A pipeline whose ID changes gets new catalog keys and page addresses; a dependency or catalog entry naming the old ID stays on the old ID's snapshots, and `pin` and `update` say what to write instead.
- A write-up is plain text: Jinja syntax in a docs file (`{{ … }}`, `{% include %}`) is shown as written, not evaluated.
- Only the templates the build guide lists as overridable are read from a pipeline's or a catalog's root. `conf.py` is always rendered from the package's own template, so a `conf.py.j2` in a project is ignored.
- `chartbook.markdown_generator` is removed; the site is written by `chartbook.writers.sphinx` (or `chartbook.writers.mkdocs`).
- A `[pipelines]` entry with a key other than `path` and `disabled` is an error.
- A dataframe, chart, notebook or note key must match `[A-Za-z0-9._-]+`, since it becomes part of an address; a key such as `"10y spread"` stops the manifest from loading.
- `chartbook build` and `chartbook run` execute the build script (`[scripts] build`, or `[project] build`), which was only shown before. In that build, a read of another pipeline that is not in `[dependencies]`, or that has no snapshot, is an error, where before it was read through the catalog: declare it (`chartbook add`), and have its owner run `chartbook snapshot`.
- `data.load(pipeline=…, dataframe=…)` and `data.get_data_path` now read the store first: the pipeline's pin where the caller's `[dependencies]` declare it, else its newest snapshot, and its own folder only when it has no snapshot, with a `WorkingVersionWarning` (an error in a build run by `chartbook build` or `chartbook run`), where 0.1.1 read the pipeline's file through the catalog.
- ChartBook needs polars 1.20 or later (was 1.9), and now duckdb 1.4 or later and cookiecutter 2.2 or later.
- A build of a folder on this machine runs as its owner's only once you have trusted the pipeline. At a terminal, the first `chartbook build`, `run` or `docs generate` of a folder asks: `y` trusts it for good, `r` renders it without its code, Enter stops. Elsewhere (a script, CI) `chartbook build` refuses and `chartbook docs generate` renders without its queries and without files from outside the folder, until `chartbook trust` in the folder (a parent folder covers everything under it; `chartbook trust --members` in a catalog). A project `chartbook init` makes, a catalog `catalog init` makes and a folder `catalog add` adds are recorded for you.
- From the 0.2.0 that was prepared and not published: the `[all]`, `[data]`, `[plotting]` and `[sphinx]` install extras are gone (`pip install chartbook` installs everything; drop the bracket from a requirement that has one). `chartbook create-data-glimpses` reads `chartbook.toml`, not `dodo.py`. A pipeline ID with a registry prefix (`charthub.example/acme/rates`) and `chartbook push` are reserved and refused. The package's default logos moved from `chartbook/assets/` to `chartbook/branding/`. Gone with them, unused: `parse_dodo_tasks()`, `create_xml_report()`, `plotting.configure(default_backend=…)` and the `PlottingHookSpec` hook specifications.

**What later entries changed in earlier ones:**

- `chartbook install skill` is `chartbook install claude-skill`: where an earlier entry says `install skill`, read `install claude-skill`.
- The `[dev]` extra for contributors, which the entries below call unchanged, is gone: a contributor runs `uv sync` in a clone, which installs the `dev` dependency group (the {doc}`contributing` page). Nothing a user installs is affected.
- `chartbook docs` is a group now: where an earlier entry says `chartbook docs`, read `chartbook docs generate`. `chartbook browse` is `chartbook docs open`, and `chartbook catalog build` and `catalog browse` are `chartbook catalog generate` and `catalog open`.
- `chartbook check`, new in this release, with no policy anywhere (no `[policy]` in the pipeline, none in the catalog it is checked in, and no `--policy`) now reports missing recommended fields as `warning:` lines and exits 0, where the entry below that introduces it has it fail on them. CI that relied on that failure gives the pipeline a `[policy]`, or passes `--policy` with a file that has one.
- `pin --from-folder` and `update --from-folder` are removed. A pipeline reads another's snapshots, never its folder, except with a `WorkingVersionWarning` when it has none.
- `store gc` keeps an unneeded snapshot for 7 days, not 30.
- The store is set by `[store] url` (`[store] path` is still read, with a warning), and can be an S3 bucket or a synced folder that machines share.
- `data.load`, including the two-argument `data.load(pipeline=…, dataframe=…)`, reads the store first. A dependency declared and not pinned is pinned on its first read, not refused; one not declared is read with an `UnrecordedReadWarning`, and is an error only in a build run by `chartbook build` or `chartbook run`.
- `chartbook init` renders the template that comes with the installed ChartBook, with cookiecutter, and writes `.cruft.json` only when the template's commit is known. The template's `dodo.py` no longer builds the site.
- Built since the entries that call them "not built yet": sharing snapshots between machines, `--frozen`, versions and labels of a model, a dependency named by its ID alone and cloned from its repository, and tables and queries pinned as parquet (a Databricks source is still not pinned).
- The Markdown generator is gone, and the site is written from the index.

### Fixed — ChartBook on Windows

The tests now run on Windows too, on the oldest and newest Python ChartBook supports, and what they found there is fixed:

- **Text is UTF-8, written with `\n` line endings, on every system.** On Windows, ChartBook read and wrote text in the system's code page, and wrote `\r\n`: a snapshot's index came out bigger there than on a Mac, so a store that both share would have held two copies of the same thing. A file ChartBook writes is now the same bytes wherever it is written, and git's output is read as UTF-8.
- **A `git` dependency on a folder on this machine is fetched.** The git cache keeps such a clone under a folder named after the repository's path, which passed the 260 characters Windows allows a path; git now runs with long paths there.
- **`chartbook catalog add` writes a member's path with `/`**, as catalog discovery does, so a catalog file reads the same on every system.
- **A `file://` store URL that names a host is refused on Windows too.** There, `file://user:password@host/…` was read as drive `U:`, and printed with its password.
- **SQL names a parquet file with `/`**: `data.ref` and `data.sql` give the same text everywhere, and DuckDB reads it on Windows.
- **A symlink's target is said as it is written**, without the `\\?\` Windows may add.
- **A new project runs there.** The template's `dodo.py` no longer reads `USER`, which Windows does not set, and `chartbook init` from a ChartBook installed read-only no longer stops at removing a read-only file. The examples make their folders in Python, not with `mkdir -p`.
- **A wheel built on Windows** names its template files with `/`.

### Added — `chartbook run --upstream` builds and snapshots an upstream that has no snapshot

A pipeline that depends on another by `path` pins that pipeline's snapshot, which its owner makes with `chartbook snapshot`; with none, `chartbook run` stops and says so. With `--upstream` (on `chartbook run` and `chartbook build`), a `path` dependency on this machine that has no snapshot to pin, and is not pinned yet, is built first and snapshotted once its build succeeds, and each of its own the same way, as far up as they go, each before what depends on it; the run lists them before anything runs. Each must be trusted to run (asked at a terminal; elsewhere an untrusted one stops the run), have a `build` script, and have everything committed, and its build must leave its committed files as they were; the dependencies must form no cycle. The first that fails stops the run, and nothing that depends on it is built. An upstream that has a snapshot, or is pinned already, is not built again. Asked for by the maintainer on 2026-10-26.

### Changed — no pin closes a cycle of dependencies, whichever command pins

`chartbook pin`, `chartbook update`, `chartbook add` and the first read of a dependency now refuse a pin whose new or moved entries would lead back to the pipeline, or into pipelines that depend on each other, as `chartbook run` does: nothing is written, the lockfile and the store are as they were, and the message says who depends on whom. `chartbook add` puts `chartbook.toml` back as it was and says the dependency was not added; a first read raises `AssetNotPinnedError` with reason `"cycle"`, and is not walked again on every read of a loop for a while. Before, they wrote such a pin, and the next `chartbook run` refused it. A cycle reached only through pins made before is not the new pin's doing: the pin, a read of another dependency say, is not refused for it, while `chartbook run` and `chartbook check` say it, and `chartbook pin --frozen` now exits 1 for it, as `chartbook run --frozen` does. A pin that changes no entry's location or snapshot walks nothing. To see what a pin would close, `pin` reads the `chartbook.toml` and `chartbook.lock` of each folder it depends on, and the store's snapshot records; none of the other pipelines' data.

An ID names one pipeline. ChartBook takes it from `[project] id` where the manifest sets one, else from the repository (`repo_url`, else the git remote: the GitHub organization and repository, or the folder in it), else from the folder's name. Two clones or worktrees of one repository are one pipeline. A copy that kept another's ID (its `[project] id` or `repo_url` copied, or two subfolders with one name) and reads it depends on itself: its pin is refused, as `chartbook run`, `check` and `snapshot` refuse it. Where the cycle closes on the ID in another folder, the message names both, and says what to do either way: two checkouts of one repository are one pipeline, and one of the dependencies comes out; two pipelines that share the ID give one of them an ID of its own with `[project] id`. A fork with a remote of its own and neither setting gets an ID of its own from that remote.

### Added — dependencies between pipelines must form a directed acyclic graph

A pipeline that depends, through what it depends on, on itself has no order to be built in, and its snapshot would carry itself in its lineage. `chartbook snapshot` refuses such a cycle, and `chartbook check` reports it. `chartbook run` and `chartbook build` refuse it before anything is pinned or built: the pins the run would make are worked out first and not written, so a cycle a new pin would close is found too, and in a catalog none of its pipelines is built (a member with no build script is checked too). Such a refused run leaves every lockfile, and the store, as they were. Should what a pin would take change while the run goes on (another machine adds a snapshot to a shared store), that pin is refused in its turn and nothing of it is written, though the pipelines before it in the run were pinned and built by then, and with `--snapshot` snapshotted. Each command names who depends on whom and where that was read: the `chartbook.toml` that declares it, the snapshot its pin names, or the snapshot whose record holds it. The graph is walked from the pipeline's folder. A dependency whose folder is on this machine (a `path` one, or in a catalog's run one named by the ID of another of its pipelines) is followed through that folder's own `[dependencies]`, so a cycle is found as soon as it is declared, and through the snapshot its pin names as well, since a pin does not move whatever the folder says now. A `git` one, and one named by its ID that was got from its repository, is followed through its copy at its pinned commit (its working copy, where `chartbook run` built it, else its checkout). Any other named by its ID, or a folder not on this machine, is followed through the snapshot its pin names and what that snapshot was pinned to (a snapshot, or a clone that is fetched here), up through the store. A pin the run would make is checked against the snapshot the store has now, even under `--snapshot`, where the run may first make a newer one of that pipeline: if the store's snapshot leads back while the pipeline has since dropped the dependency, the run says to make its new snapshot first. `chartbook check` reads the store for this only when it is a folder on this disk, since a check uses no network. Before, `chartbook run` refused a cycle only among the pipelines of one catalog run. Asked for by the maintainer on 2026-10-25.

### Fixed — `chartbook snapshot` makes a new snapshot when what the pipeline is pinned to has moved

`chartbook snapshot` gives back the newest snapshot at a commit when nothing has changed, so that running it twice makes one. It compared the pipeline's bytes only: after `chartbook update`, with nothing committed (the lockfile is often not), a pipeline whose own data came out the same was given back its old snapshot, which records the old pins, and a pipeline that pinned it read the old lineage. What a snapshot records it was pinned to now counts too, here and for a newer snapshot of the same bytes another checkout made with other pins (a clone sharing the store), and a snapshot made again for moved pins does not say that a run built its bytes from them, unless a run in the same command did.

### Fixed — a git dependency's assets with the same bytes are all put back in the store

When the store had lost a `git` dependency's bytes (a fresh machine whose lockfile came with the clone), `chartbook pin` put them back from the checkout, one asset at a time. Two assets with the same bytes share one object, and the second found that object holding the first one's name only: it was reported as not fully synced, and the pin failed. Now, when the store has a pinned file's bytes under another name only (so too when another pipeline pinned the same bytes) and the file here still has them, they are put in again, which adds the name; under `chartbook run`, whose pins hold what they put until the lockfile may be written, the asset is said `restored` once it is put. So too an object folder that has arrived without its file: the bytes are the same. Nothing is put for a file that is there and still arriving, or for a directory in a folder store, which are still said to be not fully synced; nor where the store cannot be written, which is said as before. In an S3 store, a key an object lacks is uploaded from the checkout the same way, a directory's too, when this machine can tell it lacks one (it has a copy of the object from before).

### Added — `requires_chartbook`: a project says which ChartBook it needs; `chartbook build` says when a task still says `chartbook build`

Two things for moving pipelines from one ChartBook to the next, asked for by the maintainer on 2026-10-19 after a survey of 68 pipelines found 65 whose `dodo.py` renders the site with `chartbook build -f`.

`[project] requires_chartbook = ">=0.2.0"` names the ChartBook a project needs, as a version specifier. Every command that acts on the manifest reads it first, and a ChartBook that does not meet it stops with one message and the command that installs one that does, before anything newer in the manifest can confuse it, `chartbook add` included, before it writes; in a catalog, each member's is read, and the message names `chartbook catalog disable` to leave that member out meanwhile. A bare version, or the whole requirement with the package's name, is refused with the specifier to write. `chartbook init` writes it with the installed ChartBook's version, and the examples carry it. It is unlike `chartbook_format_version`, which format v2 removed: that was a number every file had to carry, compared by its minor version alone; this is optional, written by the project's owner, and compared as pip compares. A ChartBook before 0.2.0 does not know the key and warns that it is unknown, so it holds from 0.2.0 on.

A build tool's task that says `chartbook build`, written when that rendered the site, is now run by the build command `chartbook build` runs first: the site would be rendered twice, and a plain `doit` would run inside itself. Where the build command runs doit, make or just and that tool's task file runs `chartbook build` on the pipeline, `chartbook build` stops before building anything, names each line (a catalog's members' too), and says to write `chartbook docs generate -f`; a comment, a docstring and a `--project-dir` of another pipeline do not count. `chartbook check` reports it on the `build` field, and warns of such a line in a pipeline with no build command, where `chartbook build` still only renders.

### Changed — **breaking: `chartbook install claude-skill`; the skill names its ChartBook version, and a stale copy is said**

`chartbook install skill` is `chartbook install claude-skill`, since the skill is Claude Code's, and the old spelling says the new name and installs nothing. The skill's `SKILL.md` names the ChartBook version it was written for, in its front matter (`metadata: chartbook-version: "0.2.0"`), which a test keeps equal to the package's; the `.chartbook-skill-version` file installs wrote beside it is read as a copy's version and removed. Asked for by the maintainer on 2026-10-19, so that a skill installed long ago does not go on teaching an old ChartBook.

A copy for an older version is replaced without a question, and the command says which version it replaced; one for a newer version, or for this version changed by hand, is asked about. Every other command, run at a terminal, says in one line when your copy or the project's is for an older ChartBook, with the command that installs this one's; a script, CI or a test never sees the line, and a copy for a newer ChartBook is not mentioned. `chartbook check` warns the same. The skill and the `llm/` files now cover `keep = true`, `chartbook restore` and every command; a test fails when a command is named in neither; the root `llms.txt` is a copy of `llm/llms.txt`, and the copy in the built site links its pages, where it linked the source files.

**Breaking:** a script that says `chartbook install skill` says `chartbook install claude-skill`.

### Added — `keep = true`: every version of a costly output stays in the store; `chartbook restore`; a stop before a build remakes it

Some of what a pipeline makes costs real money or compute to make again: the output of a paid API run over a corpus, a trained model, a pull from a vendor with a quota, a scrape of a page that has since changed, data a person made by hand. The store treated them like a chart: a snapshot was kept or removed whole, and the costly file lived only as long as some snapshot that happened to hold it. Decided with the maintainer on 2026-10-18; the design is {design}`keep`, and the guide is {doc}`guide/keeping-costly-outputs`.

`keep = true` on a dataframe, chart, notebook, note or model says that every version of it is kept. `chartbook snapshot` records the mark with the asset, and `store gc` keeps, for each distinct version of its bytes, the newest snapshot holding it, with `--aggressive` or without, by the rule a model label already has; it says what the marks keep, one line per asset with the versions, the size and the snapshots. Which assets are marked is read as labels are, from the folder's manifest or the newest snapshot's records, so taking the key out and making a snapshot releases the old versions, from any machine that shares the store. The mark is in the asset's index record too, and not in a lockfile that pins the asset.

`chartbook restore` puts the pipeline's own assets back on disk from its snapshots: with no argument, every kept asset that is missing; by name, any asset a snapshot holds. Each comes from the newest snapshot holding it, is written where the manifest says now, and nothing on disk is written over. It is the mirror of `chartbook snapshot`.

`chartbook run` and `chartbook build` stop before the build script when a kept asset is not on disk while the store has a version of it, and say the two ways on: `chartbook restore`, or `--remake` to build without it. A first build, with no version in the store, is not stopped. `chartbook check` says the same of a kept asset that is missing. Whether the build tool then skips the step is its own rule; the guide gives the doit recipe (a target and `uptodate: [True]`, no `file_dep`), which was tried.

### Changed — **breaking: `docs` is a noun, so it is a group: `chartbook docs generate` and `chartbook docs open`**

`chartbook docs` named the thing and not the action, and with `chartbook run` and `chartbook build` beside it the commands that make a site took a table to explain. They follow dbt's `docs generate`, with `open` where dbt serves. `chartbook docs generate` renders the site, with every option `chartbook docs` took; `chartbook docs open` opens it in the browser, which `chartbook browse` did; and `chartbook build` is what it was, `chartbook run` and then `chartbook docs generate`. For the global catalog, `chartbook catalog build` and `chartbook catalog browse` are `chartbook catalog generate` and `chartbook catalog open`, so that "build" means "render" nowhere any more. `chartbook docs` on its own lists the two, and an old spelling (`chartbook docs -f`, `chartbook browse`, `chartbook catalog build`) is told the new one, with your arguments on the line to type, and runs nothing. Decided with the maintainer on 2026-10-18, before the release, while a rename costs nobody anything.

**Breaking:** a script or a `dodo.py` task that says `chartbook docs -f` must say `chartbook docs generate -f`, and `chartbook browse` is `chartbook docs open`. The template, the skill files and the guides say the new names.

### Added — **breaking: a build of a folder runs as its owner's only once you trust the pipeline**

A build of a folder on this machine trusted its `chartbook.toml` completely: `chartbook docs` ran a dataframe's SQL `query` for its first rows, and DuckDB's SQL reads any file on the machine; the manifest's `logo`, `favicon`, `site_dir` and a note's `path` could name any file on the disk, and the build copied it into the site; and `chartbook build` ran the pipeline's build script. None of it matters for your own work; it matters the day you clone a stranger's pipeline to look at it and publish what the build made. Decided with the maintainer after the review before this release; the design is {design}`trust`.

You now say which pipelines you trust, and at what level, and the record is yours: `~/.chartbook/trust.toml`, written by `chartbook trust` and read by every build on this machine. `chartbook trust` trusts the folder you are in at `run` (its build script may run, and its queries and the files its manifest names are read wherever they are); `chartbook trust --render` trusts it to render only; `chartbook trust PATH` another folder, and a folder's trust covers the folders inside it, so one command trusts every pipeline under `~/GitRepositories/ftsfr`; `chartbook trust --repository` trusts the folder's origin repository, so any clone of it; `chartbook trust --members` in a catalog trusts the catalog and each member folder on this machine; `--list` shows the record and `--forget` removes an entry. Trust is never by ID, since a manifest can claim any. A project `chartbook init` makes is trusted as it is made, and so is a catalog `chartbook catalog init` makes; a folder `chartbook catalog add` puts in your catalog is trusted to render there (its build script still needs `chartbook trust`, since `chartbook build` in a catalog runs every member's); under `CI` the checkout is trusted (a runner builds its own); `CHARTBOOK_TRUST=all` trusts every folder, which is how the test suite runs; and a build of files from a store is never trusted, whatever the record says. Trust a repository only for folders you cloned yourself: a folder's `origin` remote is read from its own `.git/config`, which an unpacked archive can carry.

What an untrusted folder gets. `chartbook docs` still builds its site, the way a version from the store is built: no query is run (the glimpse says so), no template or file from outside the folder is read, every template renders in Jinja's sandbox, and a warning names the one command. `chartbook build` and `chartbook run` refuse, naming the folder, its ID and repository, and the command; a pipeline trusted to render only is told so. A catalog with a member folder that is not trusted is refused by `docs`, `run` and `catalog build`, which list the folders and say `chartbook trust --members`; a store-only member has no folder and is unaffected. `chartbook create-data-glimpses` and `chartbook publish` read a manifest's files under the same rule. `chartbook check` reads and runs nothing, is not gated, and says the folder's level in its last line when it is not `run`. A `git` dependency's build in ChartBook's own copy is trusted by your declaring it; the pipeline that declares it must itself be trusted at `run`.

**Asked at a terminal** (changed 2026-10-19, at the maintainer's word: refusing until `chartbook trust` was typed was annoying). The first `chartbook build`, `chartbook run` or `chartbook docs generate` of a folder that is not trusted asks, when stdin and stderr are a terminal: `y`, it is mine, records the folder at `run`, the folders inside it too, and is not asked again (the question shows the build command a later `chartbook build` would then run); `r` renders the site without running its build command, an untrusted folder as above, and records nothing (`build` and `docs generate` only); Enter, `n`, end of input and Ctrl-C stop at once, and nothing is run. A catalog asks once about every folder of it that is not trusted. A script, a pipe, `CI` and a build that `chartbook run` is running are never asked, and behave as described above.

**Breaking:** every folder you build today is asked about once, at a terminal, or needs one `chartbook trust` first where no one is asked (a parent folder covers everything under it; `--members` in a catalog covers its members); unanswered, `chartbook build` refuses and `chartbook docs generate` renders without its queries. The `[dependencies]` reads of `data.load` are not gated: what a declared dependency's snapshot holds is read as before.

### Fixed — what an adversarial review before the release found

Seven reviewers read the code, the docs and the packaging of the release as it stood, each in one area, and then reviewed the fixes. What they found, by area.

**A write-up is text on the built page.** The writer kept Jinja syntax in a write-up as characters, as the entry above promises, but Sphinx then evaluated every `{{ … }}` on the page through MyST's `substitution` extension, with a Jinja environment that reaches Python from the Sphinx `env` object: a write-up, a README or a dataframe's name could run code at build time, in a catalog's build of a version from the store as well. The extension is off in both `conf.py` templates (the one substitution defined was a demo), and the test now reads the built HTML. The MkDocs writer was not affected.

**A record's path stays inside its object.** A snapshot record whose glob path climbed with `..` after its wildcard was laid onto the store's object unchecked, so a read, outside a pipeline or through a pin that reported no problem, read a file outside the store, and `pin` wrote the climbing glob into `chartbook.lock`. A snapshot with such a record, or with a listed file that is not a plain path, is refused when it is read, by a rule that is the same on every system (`..`, an empty part, a NUL); what one system reads otherwise (a colon in a name, on Windows) is that system's reader's concern, for that asset alone. A lockfile's record is refused at the read, and `chartbook path` says so rather than showing a traceback. A dependency's folder whose listed files are none of them parquet (a folder of CSVs) is still what `data.path()` gives, while `data.load` and `data.sql` say so and read nothing in its place, where they handed the engine the folder, which would take whatever it held. An object is checked whole before it is fetched, so a bucket's half-uploaded object is said as not synced.

**The store and `store gc`.** An S3 object of several files, interrupted while uploading, was taken as whole by `pin`, `update` and `pin --frozen`, and failed only at read; the S3 store now compares the keys under the object and their sizes with the record, and the four say it is not fully uploaded yet, as the folder store does. `store gc` removed the only snapshot holding a labelled model version that a dependant's lockfile pins at `@label`, after which that dependant could not make a snapshot; a lockfile's label pins, and a note's, keep the snapshot the version was resolved from, under `--aggressive` too (a note written before this has no label pins to keep; the next pin writes them). An object gc could not remove, another user's directory in a shared folder store, was a raw `PermissionError` after earlier removals; gc removes what it can, prints what it removed and each thing it could not with the remedy, and exits 1. An object gone between planning steps is passed over, by both stores. A record written on Windows named its file `_output\m.json`, and the object was refused as not synced on macOS and Linux; one rule now names a file in its object, for the store that puts it, the record that lists it and the reader that opens it: the last part of its path, whichever separator was written, so that a file whose own name holds a backslash, which only POSIX allows, is stored under what follows it. An empty or truncated note or record, a sync not finished, stopped gc with a bare JSON error; it gives the sync remedy, and a note that is JSON of another shape is said to be no note this version reads, with the same thing to do.

**Data access.** `data.load(pipeline=…, dataframe=…)` and `data.get_data_path` found which pipeline the call was in from the working directory alone, while the reference form starts from the calling file, so from another directory the catalog form read the newest snapshot with no pin, no warning and no lockfile, and under a build it succeeded where the reference form refused; both forms start from the calling file (`project_dir` serves either), a batch run outside any pipeline is refused, and `chartbook data get-path` is in the working directory's pipeline. A query ending in a semicolon and then a comment failed in DuckDB; a scanner that knows DuckDB's and Databricks' quotes (`'…'`, `E'…'`, `$$…$$`, `"…"`, `` `…` ``) and both comment styles drops a trailing comment and a trailing semicolon together and keeps what is quoted. A reference in another case (`Acme/Rates:treasury` for `acme/rates`) is told the ID, or the key it is declared under; a reference that is only `#part` or `@rev` is told the form a reference takes.

**The manifest and the commands.** A field of the wrong type, a `docs_path` that is a number, a `[notes.x]` without `path`, a list field written as one string (`tags = "rates"`, which was read as five one-letter tags), a `[policy.required]` list that is not a list of strings, was read as it came and failed later with a traceback, a bare `KeyError`, or wrongly; each is refused at load, naming the file, the table, the key and what to write. A TOML syntax error in one of a catalog's members, a `[pipelines]` key that is not an ID, and a `--policy` file that is not TOML name their file. `chartbook docs` in a folder with no `chartbook.toml` is a plain error. On Windows a several-line build script ran as a batch file that did not stop at a failing line, and reported the last line's exit code; it stops at the first failure with its code, as `bash -e` does elsewhere, and the docs say that a line there that runs another batch file, as `conda activate` does, must begin with `call`, or nothing after it runs. A drive-letter remote (`C:\repos\rates`) was read as a host named `C` and rendered as a repository link; it is a local path. The `.git` suffix of a remote is stripped whatever its case, so one repository spelled two ways is one ID. `[catalog] path` in a settings file resolves against the settings file, as the other paths there do. `chartbook store info` names the store's kind and says when its library is not installed, where that was left for the first pin or read. A message that quoted a store's address and then an `'@'` lost its words to the redaction of credentials, which ran to the last `@` of the line; it stops at the first `@` that no space or quote precedes. And `copyright = 2025`, refused as a number where a string is wanted, is told to write `"2025"`, not the example year.

**The site, publish and packaging.** A dataframe whose `path` is a bare folder of parquet parts glimpsed as "Unsupported file type:"; the folder's tables are chosen by the reader's rule and scanned, and an empty folder is said in a sentence. `chartbook publish --project-dir X` from another directory revised the manifest in the working directory, after copying files; it revises the one it copied. The data-glimpses report's time is UTC and says so. A `[project] name`, `maintainer` or `copyright` with a line break rendered an unterminated string in `conf.py`; it is refused, naming the field. A chart id of `.` or `..`, or starting with `-` or `.`, is refused. A stale `MANIFEST.in` and a nonexistent `templates/` folder on the writers' search path are gone, and the build needs `hatchling>=1.27` for the licence list it uses.

**The docs.** The guide to documenting a pipeline showed `build` under `[project]` and called `chartbook run` a future command; it shows `[scripts] build` and what `run`, `build` and `docs` do with it. The guide to catalogs and the skill files said a lone pipeline's build is always permissive, where its own `[policy]` counts. The vocabulary said the MkDocs writer and the catalog of every version were not built, and a dependency was `path` or `git` only. `llms.txt` said `repo_url` defaults to nothing, where the git remote fills it. The README named the example's dataframe wrongly. The skills' picture of `~/.chartbook` gains `store/`, `cache/`, `git/`, `machine-id` and `sources.toml`; the configuration reference gains the variables ChartBook sets for its own child processes, and its usage lines show every option, which a test now checks.

### Fixed — what a new user's walkthrough found in `check`

`chartbook check` said nothing of an unpinned dependency could be read until it was pinned, though the first read pins it; it now says the dependency is not pinned yet, and that `chartbook pin` pins the newest snapshot, as the first read does. With no policy, it recommended the build script at `[project] build`, the old place; it now names `[scripts] build`, and either place still counts, as it does for a policy's `project = ["build"]`. The synced-folder part of the configuration reference now says that a project that pinned its dependencies with another store runs `chartbook update` once with the new store, so that `chartbook.lock` names snapshots that store holds.

### Changed — a store in a synced folder: half-synced files, conflict copies, two machines, `chartbook store info`

A store in a folder that Google Drive, Dropbox or OneDrive keeps in step between machines is safer to share, within limits the synced-folder section of the configuration reference sets out (a machine that may only read the store leaves no note of what it reads, and a cloned virtual machine that kept its operating system's identity, with a copied home, is not told from its original). A file there before all of its bytes is no longer taken as whole: `chartbook pin`, `chartbook update`, `chartbook pin --frozen`, every read and a catalog's build of a version's site compare the files a pin reads, by name and size, with what its record gives (`size_bytes`, or each file's of a directory; nothing is read again), and when they differ say that the object is not fully synced yet and to run the command again once the sync has finished; `update` does not move to a snapshot that is not whole, a read raises `AssetNotPinnedError` with the reason `not_synced` in place of a parquet error, and a catalog builds that version's site again next time rather than keeping a placeholder. A directory's object that holds a file its record does not list, a sync service's copy that a reader would read as more rows, is said the same way. An object that is missing altogether is said with what to do on each machine, as a sync not finished is the likeliest cause, and the pin report no longer prints `(None)` for it. A sync service's conflict copy of a snapshot record or an origins note (`20261017T163232.294414Z (1).json`, `origins (1)`) is passed over, as records are read only under the names ChartBook writes, so the catalog no longer lists a version twice and `store gc` no longer counts a snapshot too many; a copy of a note of a lockfile is read, since it may hold what the note held before the conflict. A note of a lockfile under `roots/` now names the machine as well as the path, from a random name kept in `~/.chartbook/machine-id` beside what the operating system calls the machine, so that a home folder copied to another machine does not bring the name with it: before, one person's two machines with a project at the same path shared one note, and `store gc` on one read its own lockfile in place of the other's, and could remove a snapshot only the other machine pinned. A note only ever adds to what `store gc` keeps: what it recorded at its lockfile's last pin is kept, and a lockfile here at its path is read as well, after a pull or a switch of branch, which can only add; another machine's note, a note from before, which may be any machine's, and a copy of a note are never forgotten from here, `--forget-missing` or not, until you remove them, and `gc` names their files. In your own store under `~/.chartbook`, the default, a note from before can only be this machine's: as before, its lockfile alone is read, and `--forget-missing` forgets it when the lockfile is gone; the next pin or read writes this machine's note in its place, and `gc` removes one left behind, naming its file. `CHARTBOOK_MACHINE_ID` names a machine that comes and goes (a CI runner, a container), so that its notes replace each other. `chartbook store info` prints the store this machine uses, what set it (`CHARTBOOK_STORE`, the user's settings, the organization's, or the default), and the cache folder. A `path` dependency whose folder is not on this machine is a warning in `chartbook check`, not an error, when the lockfile pins it and the store has every pin; `check` and `update` both give the entry that names it by its ID, which is how a pipeline in another repository is read from a shared store, and the guide to depending on pipelines now leads with that form. The first read of a dependency that has no snapshot no longer writes an empty `chartbook.lock`.

With it, `--frozen` and a read through the lockfile now write this machine's note of the lockfile as a pin does, with what the lockfile pins now, where the store can be written and the note says otherwise, so that `store gc` on another machine keeps what a machine that only reads depends on; `--frozen` says when it could not, and otherwise still writes no lockfile and no object. Under CI (the `CI` environment variable, with no `CHARTBOOK_MACHINE_ID`), `pin`, `update`, `run`, `--frozen` and a read write their note under the lockfile's path alone, with no machine name, as before notes named machines: a runner with a fresh home would otherwise leave a note under a new name each run, while this way each run at the same checkout path replaces the last one's, and `store gc` on a runner whose store lasts keeps what its checkout pins. A note records the machine's host name and a hardware address for you to read; nothing goes by them, so a machine whose address changes (a dock, a restart of WSL) keeps its notes. Machines are told apart by what the operating system calls them, or by `CHARTBOOK_MACHINE_ID`, only, so runners that share one replace their note each run. A note records the snapshots its lockfile pins as well as the objects, and `gc` keeps exactly those for another machine's, a missing, or a changed lockfile, so an asset that never changes no longer keeps every old snapshot; a note from before keeps the newest snapshot holding each object it names. A pinned directory is read (`data.load`, `data.sql`) as the files its record lists, but those plainly not tables (`.txt`, `.md`, `.rst`, `.json`, `.yaml`, `.yml`, `.csv`, `.tsv`, `.xml`, `.html`, `.log`, `.crc`), so a Finder `.DS_Store`, a `README.txt` or a `schema.json` in its folder no longer breaks the read, while a listed file named otherwise than `.parquet` is read if it begins or ends as a parquet file does (Hive's `000000_0`, a `.pq`, or one half written or begun with zero bytes, which the read then says is broken) and passed over if neither (a `schema.avsc`, a `plot.png`, an Iceberg `snap-1.avro`), by its first and last four bytes. A name starting `.` (a Syncthing `.syncthing.*.tmp`) is not taken for a sync service's copy, nor is a listed name in Unicode's other form, which a sync between macOS and Linux may write. `store gc` takes an object's age from when it came to this machine as well as from its time, which a sync service may carry over from the machine it came from, so an object whose record has not synced yet is not removed as old. A copy of a note that cannot be read stops `gc`, naming the file. A process checks that an object is whole once, not on every read. And no user name or password in a store's path (`//alice:pw@fileserver/share/store`, or what Windows makes of it, beginning with two backslashes) or URL is printed by `store info`, `store gc`, `snapshot`, `pin`, `update` or `check`, or in their errors; an S3 store's options are shown by name only, and an S3 store's URL with an `@` in it, such as an endpoint with a user name, is refused, since its credentials are the AWS SDK's.

### Fixed — a new project's first five minutes

A new-user test of the getting-started page found that what it promised did not happen. `chartbook docs` in a project `chartbook init` had just made stopped on the notebook it declares, which nothing had built yet, and its hint offered `--no-strict`, which a lone pipeline refuses. Now a lone pipeline that has built none of the data, charts, notebooks and models it declares, as a new project or a fresh clone has not, is rendered all the same, with a warning that lists them and says that `chartbook build` builds them. Each keeps its record in `index.json`, without a hash, and its provenance panel says "not built"; a notebook's page, a chart's frame and full-screen link, and a dataframe's glimpse say "Not built yet" and how to build it, and the dataframe's page then has no dates and no download link. A version's site, built from the store, shows any output its snapshot did not build that way, built in part or not, saying that it was not built in that version, with no advice; before, such a version's site was not built, and the catalog's link to it gave the error's advice to run `chartbook build`. A pipeline built in part (a clone of one that commits some of its outputs is one), missing a write-up, a note or its README, or with an output that is there and cannot be read (named, and "could not be read" in a provenance panel), still stops the render; so does one that has built nothing, when `--strict` is given on the command line, and `chartbook build`, which has just run the build, makes no exception. The template keeps declaring its notebook, since that is how a manifest names what its build makes. A lone pipeline's error about missing files no longer suggests `--no-strict`; when an output is missing, it says that `chartbook build` makes it, or, after a build, that the build did not, and that a task the build tool does not run by default is not built. With them, three smaller things: with `enable_data_download`, a dataframe that is a folder of parts, a glob, a table or a query has no download link, which went nowhere; a date that cannot be read is left out of a dataframe's table, which said "None"; and a glob that matches only folders counts as missing, as the index already counted it. `chartbook check` in such a project says each output is "not built yet", not "file not found", and ends with what builds them (`chartbook build`, when there is a build script for it to run) and that the same check with `--skip-outputs` checks the rest; it still exits nonzero. A pipeline that has built some of its outputs and lacks others, and a catalog, are told a file is not found, as before.

The template changed with it. LaTeX reports are off by default, since they need TeX, and a project that has them builds without TeX, saying that the reports were not compiled. Its `dodo.py` no longer renders the site, which `chartbook build` renders after it, and `doit` alone runs every task defined above the `default_tasks` block at its end but the tests, which are `doit run_pytest`: the first build of a new project ran pytest and LaTeX and rendered the site twice, and now runs the notebook and renders once. The 19 questions say what they ask, and the second, the one a user answered with a project name when it was asked as `project_slug`, says it is the folder name, made from the name, and that Enter keeps it; a name that cannot be a folder name says what to type. When the template cannot be rendered, `chartbook init` says last what to do about a refused folder name, after the template's own message, with no traceback; a folder that is there already is said as that, and nothing is changed. The next steps it prints name `chartbook docs`, `chartbook build -f`, `chartbook browse` and `chartbook check`. Its environment files ask for the version of the ChartBook that rendered it or later (`chartbook>=0.2.0` from a ChartBook that says 0.2.0), and for a Polars that ChartBook can use (`>=1.20`). The getting-started page now says what is asked and what each step does.

**`chartbook init` renders the template that came with the installed ChartBook**, asked for by the maintainer: before, it rendered whatever was on GitHub's main branch, which could be ahead of or behind the ChartBook rendering it. A build hook, `hatch_build.py`, puts the files git tracks in `template/` into the wheel as `chartbook/template` and into the sdist as `template/` (a wheel built from the sdist takes the sdist's), so nothing git ignores there is shipped; a source checkout, an editable install among them, renders the same tracked files of its `template/` (`chartbook.scaffold.find_template`). There are no release tags to pin to, so the commit is recorded instead: built from a checkout, the hook writes the commit to a temporary folder, never into the source tree, and puts it in as `src/chartbook/built_from.txt` in the sdist, where a wheel built from the sdist finds it, and as `chartbook/built_from.txt` in the wheel, over any stray copy in the tree; built from an sdist, the sdist's own file ships. It records no commit for a `template/` with changes git has not committed to tracked files (an untracked file there is never shipped, and does not count). A folder with a `.git` that git cannot read, or a copy with neither a `.git` nor an sdist's `PKG-INFO`, cannot say which files to ship or at what commit, so a stray `built_from.txt` in the tree never passes for the commit. Each of those stops the build and says what to do, as do a `template/` with changes git has not committed and an sdist that records no commit: a wheel or an sdist always records its commit, and an editable install, which skips the hook, and a `pip install` from PyPI, which builds nothing, are untouched. An sdist is told by its `PKG-INFO` before git is asked, so one unpacked into a repository of its own ships its own commit, not that repository's. A source checkout is asked with git for its `HEAD`, and has none when its `template/` has such changes (`chartbook.scaffold.template_source`); one git cannot read, or a copy of a checkout with neither a `.git` nor an sdist's `PKG-INFO`, is not rendered from, since which of its files git tracks cannot be told, and the command says what to do. The version is not touched. The template is rendered with cookiecutter, with no network, since cruft would clone it with git and a wheel's folder is not a repository, and `.cruft.json` is written as cruft writes it (with no `skip`), naming the template on GitHub, its `template` folder and that commit, so `cruft update` and `cruft check` follow the template from there; init says when that commit is in no tag, and on no branch of a remote that is the template's repository, of the checkout it runs from, so may not be on GitHub. With no commit known there is no `.cruft.json`, since cruft takes a file naming none for up to date and never updates it, and init says why none is known and prints the `cruft link https://github.com/backofficedev/chartbook --directory template --checkout <commit> --no-input --extra-context '…'` that makes one once the commit is known, with the answers given at its questions, so that none is typed differently. Everything rendered can be written by its owner, though the installed template be read-only. With it, an older fault of the build: `packages = ["src/chartbook"]` and a `sources` remapping set for every target made the sdist strip `src/`, so a wheel built from the sdist (by `pip install --no-binary`, a conda-forge recipe, a distribution's package) had no ChartBook code in it. Only the wheel collapses `src/` now, by its own `packages`; the sdist keeps `src/chartbook/`, so a wheel built from it is the wheel built from the checkout. The environment files ask for the template's private variable `_chartbook_version`, whose default a test keeps equal to ChartBook's version, so that `cruft update` (which does not carry a private variable forward) moves the floor to the template's version. `cookiecutter>=2.2` is a dependency of its own now, since `chartbook init` uses it directly. Every check before rendering, the template's messages, the next steps, `--git` and `--github` are as they were; the stand-in for finding which folder cruft had made is gone, since rendering says which.

### Added — a roadmap

The documentation has a roadmap page: what ChartBook does now (one machine, and a store in a shared or synced folder between machines), what is an early experiment (reading a Databricks SQL warehouse, which has been tested only against a stand-in for the warehouse), and what may come next (pinning a Delta table by its version, held for a test of Delta's retention on a real workspace; Snowflake; other warehouses as plugins; a database as the store; an MCP server). The Databricks pages, the stability page, the changelog entry and the assistant files mark the Databricks source experimental.

### Changed — `chartbook check` with no policy warns about the recommended fields

`chartbook check` failed a pipeline made exactly as the docs show, on eleven recommended fields (`units`, `frequency`, `providers`, `repo_url` and the rest). When no policy is given anywhere, with no `[policy]` in the pipeline, none in the catalog it is checked in and no `--policy` (or a `--policy` file with no `[policy]` table, as a catalog that sets none), the recommended fields are now `warning:` lines and do not make it exit nonzero, as the docs said of the default lists. With a policy it fails as before; a pipeline's own `[policy]` is named as "the pipeline's policy". An empty write-up (`docs_path` or `docs`) still fails it whatever the policy, since the format requires one. CI that relied on `check` failing on missing fields with no policy should add a `[policy]` to the pipeline or the catalog, or pass `--policy`.

### Fixed — what a new user's first two pipelines ran into

`chartbook.plotting` takes a polars DataFrame and a polars LazyFrame, which is what `data.load()` returns, as well as a pandas DataFrame: polars data is collected and converted to pandas inside, since the plotting backends draw from pandas, with a category or an enum drawn as text and a decimal as a float. Before, it refused anything but pandas.

A pipeline's page lists what it depends on. Under "Dependencies", each pipeline in its `[dependencies]`, as declared, with what `chartbook.lock` pins it to: the snapshot's commit and when it was made, or a repository's commit, or "not pinned yet". In a catalog, each links the other pipeline's page, in the snapshot pinned when the catalog shows that version. The template is `pipeline_dependencies.md`. Before, a second pipeline's site never named the first.

`chartbook create-data-glimpses -o DIR` with no such `DIR` wrote the report as a file named `DIR`; the directory is made now, a path ending in `.md` is still the report's own path, and an existing file of another name is refused with a plain message. Its `--help`, and those of `publish` and `install skill`, no longer show `:param` lines.

The site, in small ways. A chart with no tags, or whose dataframe names no sources, no longer gives ABlog an empty category or tag, so there is no `cb/charts/index/category/.html` and no empty "(1)" under Categories; nor does the MkDocs chart page write them empty. The chart, dataframe and pipeline tables leave out the rows of fields left out, as the docs said they did; the "Download Data as Parquet" row is in its table rather than below it, and the "Pipeline Web Page" link is closed. A dataframe's glimpse shows its first five rows, not the last one, with a float rounded to fifteen significant digits only when what is cut is the noise of a binary fraction (`3.85`, not `3.8499999999999996`): a whole number such as `20240115.0` or a sixteen-digit ID, and a value such as `1/3`, show as they are. "Dataframe Path" is the path as the manifest gives it, relative to the pipeline, not this machine's absolute one, and it and a table's name are set in as code exactly as written. **Breaking:** only the templates the build guide lists as overridable are read from a pipeline's or a catalog's root; a `CHARTS.md` or a `models.md` there no longer replaces a page of the site. A dataframe's linked charts are named by their address, `first_pipeline:chart/rates_chart`. The times a page shows are in UTC and say so: "Date of Last Code Update", the freshness line's hover text, and "Last updated" (from Sphinx 8, and in the MkDocs writer; Sphinx 7 gives the local time with its offset). The one exception is a chart's day in the chart listings, which is in the build machine's own zone and can differ by a day from the UTC "Chart updated": ABlog publishes a chart only when it is dated before the machine's next local midnight, and keeps a later one as a draft, out of every listing. A chart whose file is dated in the future is listed as of the build, for the same reason. `chartbook update` and `pin` print a hash as its first twelve digits, `sha256:4b1f9a0c2e3d…`; the lockfile keeps it whole.

`chartbook install --help` said it installs "into the current project"; it says what it does, user-level by default and into the current directory with `--project`. The `catalog build` reference compares its `--no-strict` default with `chartbook docs`, not `build`.

### Changed — **breaking: a pipeline's ID is its repository's, whatever its folder is called**

A pipeline at the top of a git repository with a remote is now named after the repository, from its `repo_url` or else its `origin` remote, and no longer after the folder it is in: `https://github.com/testorg/first_pipeline` cloned into `first-copy/`, or checked out in a git worktree, is `testorg/first_pipeline`, where it was `testorg/first_copy`. A pipeline in a subfolder of a repository is still named by its subfolder, one with no remote by its folder, and an explicit `[project] id` still wins. A derived scope is now in lowercase (`github.com/Acme/rates` gave `Acme/rates`), a remote is read in every form git takes (`org-123@github.com:acme/rates.git` and `github.com:acme/rates.git` gave the folder's name), a repository named with nothing but dots gives the folder's name, a remote or `repo_url` that names no host (a path on disk, `"TBD"`) gives no scope, and `repo_url` then gives way to the remote, and a `GIT_DIR` in the environment, as a git hook has, no longer makes a subfolder look like the top of its repository, for its ID, its snapshot's folder or `check`. An address given as a pipeline reference, in any of those forms, finds the ID it derives: `https://github.com/ftsfr/crsp-treasury` finds `ftsfr/crsp_treasury`. A reference written in code or on the command line as GitHub shows the owner, `Acme/rates`, no longer finds a pipeline whose ID came from its remote, `acme/rates`: write it in lowercase; the error, and `chartbook pin` when the store has no snapshot of it, suggest the ID. The reference, the guides, the skill files and `llms-full.txt` now give this one rule; the guide said `catalog add` took the repository's name and the reference said the folder's. Found by a new-user test.

Who this changes. A pipeline whose folder is not named as its repository is (a clone into another folder, a worktree, a renamed folder), or whose remote's owner has a capital letter, gets a new ID with its next snapshot, and `chartbook catalog add` keys it by the new one. So does a project copied into a new repository whose manifest still has the original's `repo_url`: `repo_url` comes before the remote, so it now takes the original's whole ID, where it took only its scope, and two repositories then claim one ID in a store they share; `chartbook check` warns when `repo_url` and the git remote name two repositories, and says what the ID is without it. Whatever goes by the ID goes with it: a dependency or a catalog entry that names the old ID goes on seeing only the old ID's snapshots, and is now told so; a catalog's Versions page and a model's versions list the snapshots of each ID apart; and the pipeline's pages in a published site move, since their path holds the ID (`cb/pipelines/testorg--first_pipeline_README.html`). A pipeline whose folder has its repository's name and whose `repo_url`, if any, is its own repository's, one in a subfolder, one with no remote, and one with `[project] id` keep the ID they had.

Two checkouts of one repository, a repository and a worktree of it or two clones (one remote's address, or one first commit where either has no remote), now derive one ID, and are one pipeline. A catalog's `members` that find both list it once, from the main worktree (else the one found first), or from the catalog's explicit entry when it names one of them, with a warning naming the other, where loading the catalog would fail on two members of one ID; two repositories that derive one ID are still an error, two made from one template among them. `chartbook catalog add` of the second, whether the catalog lists the first under any key or finds it by `members`, says it is already in the catalog under that key, enables it if it was disabled, and does not add it, where it would add it as `testorg/first_pipeline_2`.

When an ID changes, this way or when a pipeline with no remote gets one, `chartbook snapshot` at a commit with a snapshot under the old ID makes one under the new ID, where it reused the old one when the bytes were the same; and what depended on the old ID is told. For a dependency named by its ID, `chartbook pin` and `chartbook update` say when the store has newer snapshots of the same repository and folder under another ID, and name the entry that follows it, `"first_pipeline" = { id = "testorg/first_pipeline" }`, where they said only `first_pipeline: 1 already pinned` (a `PinEvent` of status `id_changed`). The same repository is one address where both record one, so a fork is not taken for its original, and one first commit where either records none, or where the newer snapshot was made in a clone the old ID's snapshots were made in, its remote set to a new address since (a repository moved to another owner) and no folder of them still on the old one; with `repository` in the entry, that address only, and the entry named leaves `repository` out when the new ID's snapshots are made elsewhere. `chartbook check` warns when a catalog's `[pipelines]` key is not what the pipeline in its folder calls itself now, since the catalog then shows only the old key's snapshots, and when a dependency named by its ID, with no `commit`, is a pipeline whose folders on this machine all call themselves something else now: the catalog's own, and those a store on this disk notes its newest snapshots were made in that are checkouts of the repository those snapshots record. For this `check` reads a store that is a folder on this disk, and no other: it uses no network.

Three more from the same test. `chartbook catalog add` works out the path it writes between the catalog's folder and the pipeline's with every link in both followed, as the catalog is read: with a home folder reached through a link (a cluster's home, a moved macOS home, `/var` on macOS) it wrote a path that named no folder, and `chartbook catalog build` failed with `No chartbook.toml found`. A path that names no pipeline read that way is read as written from the catalog's folder as it was named (by `ls --catalog`, `check` in the folder or with `--project-dir`, and the commands that read the global catalog), so an entry the old `catalog add` wrote, and one read through a junction on Windows, still works where the catalog is reached that way, with a warning that names the path to write: write it, or remove the entry and add the folder again. A pipeline the catalog shows from the store alone now has its assets, as its newest snapshot's own index lists them: in the catalog's index, every one (`assets`, and each name as plain text in `asset_names`); and on its page (its dataframes, charts and models), on the catalog's Dataframes page (its dataframes, after the catalog's own), each linked to its page in that snapshot's site, and in `chartbook ls`, at most 100 of each pipeline's and then how many more; a name is shown as the rest of the store's text is, never read as markup. And `chartbook ls` writes an asset as its reference, `first_pipeline:rates` and `first_pipeline:chart/x`, where it wrote `first_pipeline/rates`, which reads as a scoped pipeline ID.

### Added, experimental — a source in a Databricks SQL warehouse

`[sources.x] backend = "databricks"` names a Databricks SQL warehouse, and a dataframe in it is a `table` or a `query` there, read where it is: `data.load()` gives a lazy frame whose columns the warehouse gives at once and whose rows it sends when the frame is collected (`head(n)` asks for `n`), `data.sql()` runs in the warehouse, `data.ref()` gives the name with backticks, `data.connect()` the connector's connection, and the index and the site describe it from the warehouse when the site is built. The driver is behind `pip install chartbook[databricks]`. The `url` names the workspace's host, the warehouse's `http_path`, and optionally a `catalog` and `schema`, and holds no token. The machine signs in: its own URL for the source (`CHARTBOOK_SOURCE_<NAME>_URL` or `~/.chartbook/sources.toml`), or `DATABRICKS_HOST` and `DATABRICKS_TOKEN`, Databricks' own variables, or `auth=oauth` in its own URL for one sign-in in the browser per process. A token is sent only to the host the machine names; a manifest or another pipeline's record that names another host stops the read, and a manifest's URL that names a user, a token or a way of signing in does not load. A build of a catalog's versions from the store gets none of these variables. A query that names a file of the pipeline alongside a warehouse's table is refused, since the warehouse reads its own tables only. A snapshot records a warehouse table without copying it, and another pipeline cannot pin it yet: pinning a Delta table by its version comes next. The backends are now a package with an interface, `chartbook.backends.Backend`, and a backend other than DuckDB is found by its name in the entry-point group `chartbook.backends`, as a kind of store is in `chartbook.stores`; a manifest that names one nothing provides is refused with the list of those there are. The new guide page, Reading From a Databricks Warehouse, includes a test with Databricks Free Edition. Databricks was chosen first by the maintainer on 2026-10-17.

### Removed — `--from-folder` on `pin` and `update`

The hidden `--from-folder` option of `chartbook pin` and `chartbook update`, and `from_folder` of `lock.pin` and `lock.update`, are removed, with `PinReport.from_folder`. A lockfile never records a read of another pipeline's working folder, so every pin can be traced to the commit it came from. To see a change in a pipeline you are changing too, commit it, run `chartbook snapshot` there and `chartbook update` here; in a notebook, `data.load()` reads a dependency that has no snapshot yet from its working folder, with a `WorkingVersionWarning`, and pins nothing. A lockfile made with the option, whose pins name no commit, still reads: `chartbook update` moves it to a snapshot, `chartbook snapshot` says that its pin names no snapshot, and the messages that named the option say what to run instead. In `chartbook lineage --json`, such a pin's `kind` is `no_snapshot`, where it was `folder`. Decided by the maintainer on 2026-10-16 (decision 4b).

With it, three smaller things. A snapshot made again at the same commit with the same bytes, after the store has lost what it holds, is now made anew when its index or documents are gone, so that the newest snapshot is whole; before, the assets came back and the old record was kept without them. `chartbook pin` says when an asset that was not built in the snapshot it pinned is built in a newer one, and that `chartbook update` pins it. And `store gc` says that what it keeps is named by the lockfiles or a kept snapshot, when a snapshot keeps some of it, rather than by the lockfiles alone.

### Added — `[resolve] default_host`: a pipeline with no snapshot is cloned from its repository

Step 4 of decision 1a. A dependency named by its ID alone, `"acme/rates" = {}`, is still read from the store first; when the store has no snapshot of it at all and the machine or the organization sets a default host, `[resolve] default_host = "github.com"`, its repository there, `https://github.com/acme/rates` (or the one its entry names with `repository`), is cloned, checked to call itself by that ID, pinned from, and built by `chartbook run`, as a `git` dependency is; a pipeline the same run builds, such as another of a catalog's, is built first and never cloned. The host may also be an address the repositories are under, or a folder of them, and `""` sets none. The lockfile lists such a dependency as from its repository by the pipeline's ID, with no address, which each machine works out from its own setting; a pin keeps where a dependency was pinned from, the store or its repository, and puts back what the store has lost, and `chartbook update` takes the store's newest snapshot once there is one. A read never clones, and says that `chartbook pin` gets it. A bare ID, or the pipeline itself, is never cloned. `rev` on a dependency named by its ID, `{ rev = "main" }`, asks the repository what commit that is and takes the newest snapshot of that repository at or before it, walking its history back; with none, the repository at that commit, which `chartbook run` builds. A plain pin keeps what it has; `update` asks again. A read never asks.

### Changed — `data.load` before a pin: pin on the first read, warn, and stay quiet outside a pipeline

Reading another pipeline in a notebook no longer stops at the first missing step. A dependency that is declared and not pinned is pinned on the first read, to its newest snapshot, and the read says so on stderr, as `uv` writes its lockfile on first use; a `git` dependency is still not fetched by a read. A pipeline not in `[dependencies]` is read from its newest snapshot with an `UnrecordedReadWarning` naming `chartbook add`. One with no snapshot, whose folder is a `path` dependency or in the catalog, is read from its working folder with a `WorkingVersionWarning`. Outside any pipeline, with no `chartbook.toml`, a read takes the newest snapshot silently, and `data.load(pipeline=..., dataframe=...)` and `get_data_path` do the same: the store first, the catalog's folder only with that warning, and the catalog's own messages when it has neither. `chartbook run` sets `CHARTBOOK_BATCH=1` for `build`, and in a batch run every one of these but the pin is an error. A read through a catalog that lists the pipeline's own folder is a local one, and a reference by its own ID or the end of it, with no dependency known to be that pipeline, is refused rather than guessed at; a pipeline that lists its own folder as a dependency is refused by `chartbook pin`, as one that lists its own ID is; a dependency declared under another key is found by its ID; a model version (`@hash`, `@label`) is found among its repository's snapshots; an ambiguous bare name or a store that cannot be read is an error, never a read of a folder; a notebook in a catalog's folder reads as one in no pipeline does. A warning points at the line that read and says why there was no snapshot. `lock.pin` takes `only=`, the dependencies to pin, and pins of one lockfile now take turns, so that two first reads at once do not lose one. `chartbook data get-path` reports these errors without a traceback. Decided by the maintainer on 2026-10-16 (decisions 2c, 3b, 4b and 5b, silent).

### Added — a dependency named by its ID alone, pinned from the store; `chartbook add`

A `[dependencies]` entry with neither `path` nor `git`, `"acme/rates" = {}`, names the pipeline by its ID and is pinned from its newest snapshot in the store, found by that ID: no folder of it on this machine, and no clone. With a store a team shares, or a folder synced between machines, a pipeline in development reads another's data with no checkout of it. `{ id = "acme/rates" }` gives it a shorter name in code, and `{ commit = "3f2a9c1" }` takes the newest snapshot at that commit. The lockfile names the snapshot (`via: store`), `chartbook update` moves it, `chartbook pin --frozen`, `chartbook snapshot`'s lineage check and `chartbook lineage` treat it as they treat a folder pinned from a snapshot, `chartbook check` says when it is not pinned, `chartbook run` builds nothing of it, and `index.json` records it (`location.kind: store`). `chartbook add acme/rates [--as NAME] [--commit C]` writes the entry into `chartbook.toml` as text, keeping the file's comments, and pins it. `chartbook check` warns when a `path` dependency is in another git repository, or in none, which works on this machine only, and shows the entry that names it by its ID. A snapshot now records the repository it was made in: its web address (`repository`) and its first commit (`first_commit`), which needs no remote and survives a new URL. Two snapshots are of one repository when they share an address or a first commit (a moved repository, a rewritten history, a clone with a path remote; a fork, as a branch is), and two ways of writing one address count as one. A dependency named by its ID keeps to the repository it was first pinned from, or to the address `repository = "..."` names; a newer snapshot of its ID from another repository is not taken, and `pin` says so; an ID claimed from two repositories is not pinned until one is named; older snapshots that name no repository count as the one repository's when only one claims the ID. `store gc` keeps the newest, and what labels point at, within each repository, and what says which repository the kept ones are of (the newest naming an address and first commit together where they would otherwise split, or where a kept one is from a clone with a path remote; the newest naming the repository where the rest name none); a label is resolved among its own repository's snapshots and those that name none; `chartbook snapshot` reuses a record of its commit that says as much of its repository, so the main checkout makes its own once and a clone of it reuses that. A snapshot dated after now is never the newest, for `pin`, for a new snapshot of the same commit, or for `store gc`, which keeps it as recent unless it is dated more than `--keep-days` ahead. A pipeline cannot depend on itself by its ID. Decided by the maintainer on 2026-10-16 (decision 1a); the repository worked out from the ID by a default host is still to come.

### Added — a git tag names a version; `store gc --aggressive`

A snapshot records the git tags on its commit when it is made, and `chartbook lineage` and a catalog's Versions page show them: a git tag is a version's name, given with `git tag` and taken away with `git tag -d`. `store gc` already kept the newest snapshot a tag can pin from; a name keeps that snapshot only, not its lineage. `store gc --aggressive` lets names keep nothing: no snapshot is kept for a tag or a branch, or for a model label, so only what a lockfile pins, the newest of each pipeline and the last `--keep-days` days stay. Tag names from a store's records are taken only in a tag's shape. Decided by the maintainer on 2026-10-16.

### Changed — `store gc` keeps an unneeded snapshot for 7 days, not 30

A snapshot that nothing pins, that is not the newest of its pipeline (or the newest a branch or tag can pin from), and that no label points into is now removed after 7 days rather than 30, so a store stays small. `--keep-days` still sets it. Decided by the maintainer on 2026-10-16.

### Added — `chartbook lineage`

`chartbook lineage` walks a pipeline's lineage up from its lockfile, through every snapshot it is pinned to and every snapshot those were pinned to, and checks each step by hash: the snapshot is in the store, what was pinned is what it holds (each asset for the pipeline's own pins; the recorded hash over everything pinned, made again, upstream), each snapshot's recorded pins cover what its own kept manifest declares, and each asset is in the store. It prints the graph as a tree with each gap under its pipeline; `--check` exits 1 on a gap, for CI; `--rehash` hashes every asset again; `--json` prints the graph. `chartbook snapshot --deep` also refuses when a snapshot upstream has a gap. The walk is `chartbook.lineage.walk`; a record in the store that is not what ChartBook writes is a gap where it is met, never an error. `chartbook store gc --keep-lineage` also keeps every snapshot a kept snapshot was made from, and those holding the versions the labels of what it was made from pointed at, as far up as they go; by default a store keeps what work needs now and lets old lineage go, and the walk says so. Each snapshot records how its lineage was checked when it was made (`built_with.lineage`: `pins`, or `deep` with `--deep`), and the tree shows it, for audit.

### Changed — a snapshot carries its lineage

`chartbook snapshot` is made only when the pipeline's pins account for every dependency: the check `chartbook pin --frozen` makes (every dependency in the lockfile, pinned from where the manifest says, its bytes in the store); no `path` dependency pinned from its working folder, which names no commit; and each snapshot pinned from in the store, holding each asset pinned from it at its hash (and each pinned label naming a version some snapshot of it holds), so a lockfile changed by hand is caught. Nothing that cannot have been read stops it: an asset the other pipeline had not built when it was pinned, or a dependency of which nothing is pinned. Before, a pipeline with no lockfile was snapshotted with its inputs recorded as empty. Each gap is listed with what to run. `chartbook run --snapshot` makes the check after it pins and before it builds. Decided by the maintainer on 2026-10-16.

### Documented — a store in a synced folder

The configuration reference says how to keep the store in a folder that a sync service such as Google Drive keeps in step between your machines: a pipeline cloned on another machine reads what its lockfile pins from it, with the pipeline it depends on neither there nor built, and a catalog there shows every snapshot. It says what still needs the other pipeline's folder (choosing a snapshot), and four things to know (keep the files on disk, sync lag and `store verify`, `gc` from one machine, who can write). A test covers reading with the other pipeline's folder gone, for a folder store and an S3 store.

### Added — an assistant file for every site

Every build writes `llms.txt` beside `index.json`, in the form of [llms.txt](https://llmstxt.org): the site's name, then one line per pipeline, dataframe, chart and model with its name linking its page, its ID and, in quotation marks, its owner's description, so that an assistant on the command line finds its way around a site without reading its HTML. It says how to use an ID. A version's site says which snapshot it is and that its names and descriptions are its owner's; a catalog's file lists each pipeline's ten newest versions under it, each linking that version's own `llms.txt`, and the versions page for the rest. What an owner wrote never starts a line, so it can make no heading, list or link of its own. The writer writes it from the index, and an incremental build that changes nothing leaves it alone. Step 4 of {design}`versioned-catalog`.

### Fixed — what a store holds is read as someone else's

- **The S3 store never writes outside its cache.** It made a file on the reading machine for every key under an object's prefix and every record key under `snapshots/`, wherever the key's path led: a key with `..` or a leading `/` wrote outside the cache, so anyone who could write to the bucket could write files on every machine that read from it. A key that is not a plain path inside its folder (on Windows, also one with a backslash or a colon) is now not a file of the object, or not a record, and is never downloaded; every path is checked to be inside the cache before it is written. `store gc` sizes, ages and deletes an object by every key under it, so an object of stray keys alone is removed rather than stopping it.
- **`store gc` reads only a lockfile on this machine.** A store notes each lockfile that pins into it, and gc reads each to see what it still pins; the note is written by whoever can write to the store. Only an absolute path named `chartbook.lock` that is not a network path is read now. Any other is not read: what its note names is kept, and `--forget-missing` does not forget it, so a lockfile in a project on a network drive keeps its pins as its last `pin` noted them. `store gc` says which lockfiles it did not read.
- **Text from the store keeps out HTML however it is read.** For a pipeline shown from the store, any character whose normalized form holds one of HTML's own characters (a fullwidth `＜`, a small `﹠`, `≮`) is caught as that character is; `&` is now written "and", which no normalization turns back; everything else stays as written (`R²`, `CO₂`); a name of blank fillers or combining marks is no name. The stored index is read up to 8 MiB, and long text is cut before it is looked at.
- **`chartbook catalog add` enables what it adds.** It takes the pipeline's ID off `[pipelines] disabled` in every case (a folder already listed, a new one, one filling in an entry shown from the store), and no longer fails on a folder listed by a plain path string.

### Added — a catalog can show a pipeline that is not on this machine

A `[pipelines]` entry with no path, `"acme/rates" = {}`, names a pipeline whose folder is not here: the catalog shows it from its snapshots in the store, its page named and described as its newest snapshot's own index says, linking its newest version and the Versions page. On a store a team shares, this is how to browse a colleague's pipeline without cloning it. What the snapshot says is shown as plain text, never read as Markdown or HTML (HTML's own characters as look-alikes, since a page title or a search index may decode the text again), and its repository and site only when they are web addresses: anyone who can write to the store wrote it, and the catalog's own pages are built as yours. `check`, `run` and the policy pass such an entry by; `chartbook ls` lists it as store only, and `data.load` through the catalog says it has no folder here. `chartbook catalog add` of a folder with its ID, or a `members` pattern that finds one, fills the entry in rather than making a second pipeline. **Breaking:** a `[pipelines]` entry with a key other than `path` and `disabled` is now an error, so a misspelt `path` does not quietly become an entry with none. Step 3 of {design}`versioned-catalog` is complete.

### Added — links follow pins

On a catalog's pages, a model's "Trained On" links its training data from another pipeline to its page in the snapshot it was trained on (a new index field, `trained_from`: the snapshot the model's pipeline was pinned to when the model's bytes were first snapshotted), and says when the pin has since moved; failing that, to the snapshot the lockfile pins for it; failing that, to the working version as before. The provenance panel links an input the lockfile pins to its page in the pinned snapshot. A link leads into a version only when the catalog shows it, and to the page that says why when its site could not be built; the catalog builds the versions' sites before its own pages, so it knows. An incremental build regenerates a pipeline's pages when any of this changes. A dependency's entry in the index says `key`, the name the pipeline knows it by, when that is not its ID; `chartbook index diff` words `trained_from` and a change only in which versions' sites were built. `chartbook store gc` now also clears the kept site of every snapshot it removes. Step 3 of {design}`versioned-catalog`, in part.

### Added — a catalog shows every snapshot of every pipeline, each its own site

A catalog's site now has a **Versions** page and, under `versions/<pipeline>/<commit>-<time>/`, the site of every snapshot of every pipeline in the store, built from the store alone as the pipeline's own site, with the write-ups and the data dictionary as they were when its owner declared it ready. The page lists each pipeline's working version and its snapshots, newest first, with the commit, the date, whether `chartbook run` built it, and which pipeline of the catalog pins it. A version's site is built once on a machine and kept in the cache, so later builds only copy it; one that cannot be built gets a page that says why, and a `warning:` line. Each Pipeline record of the index lists its `snapshots`; a folder laid out from a snapshot has `from_snapshot`, and its front page says which snapshot it is. `chartbook index diff` says "N new snapshot(s)". Both writers, full and incremental builds. A version's files may come from a store a team shares, so its build runs as a build of files that are not the user's own: no template from its folder, every template in Jinja's sandbox, only pages and pictures from its site folder, no page taking in a file, no table or query run (a query can read any file), no path in its manifest outside its folder, nothing from outside the site, and a time limit. **Breaking:** for every build, `conf.py` is now rendered from the package's own template, so a project's `conf.py.j2` is ignored, and a site page may not be `conf.py*`, `_templates/` or the tool's configuration. A snapshot record is checked when read, and `.` and `..` are no longer pipeline ID parts. Step 2 of {design}`versioned-catalog`; links that follow pins across versions are next.

### Added — a snapshot holds the index of its version, and can be laid out as a folder

A snapshot now carries the pipeline's own index at that commit, in the published form, as an object in the store, and the documentation files a writer needs that are not assets: the manifest, the lockfile, the README, every write-up, the pipeline's own site pages, the logo and the favicon. So the description of the data is preserved with the data, and a version's site can be built from the store alone: `chartbook.snapshot.materialize()` lays a snapshot out as a folder, and `chartbook docs` builds a site from it with the repository gone. Only files git tracks are taken, only plain paths inside the pipeline's folder (nothing absolute on any system, no `..`, no `.git`, no `:`, asked of git literally), and no file that is a link or under one; git's names are taken exactly as git gives them, a store's object folder that is a link is refused, a document is read only if it is the very file that was looked at, and `.git` is refused in every form a filesystem may make of it; each document named and not kept is listed. A laid-out version keeps its pipeline's ID through a `.chartbook-version.json` and gets its models' recorded scores written back. `store gc` keeps these objects as it keeps the assets'. Git is now asked without taking optional locks wherever ChartBook looks at a repository's status. The reasoning, and the plan for a catalog of every version of every pipeline, is the new design page {design}`versioned-catalog`; the vocabulary page now says how the snapshot and the index relate instead of saying they converge.

### Fixed — four links on the pages go where they say

A dataframe page's link to itself, a chart page's link to itself in its linked-charts list, and in a catalog a dataframe page's links to itself and to its pipeline, resolved to nothing in either site tool since the generator; Sphinx showed each as an anchor on the same page. So did a chart page's Parquet download link, and the Excel download link everywhere, since no Excel file is ever written: the first is relative to its page now and the second is gone; and in a catalog a pipeline without a `repo_url` showed an empty link. The link scheme is now relative to the page a link is on; both site tools' reports of an unresolved link are printed as `warning:` lines, and the MkDocs build tests, with downloads on and a model in the site, assert there is none.

### Added — a site can be built with MkDocs

`[project] writer = "mkdocs"` in `chartbook.toml`, with `pip install chartbook[mkdocs]`, and `chartbook docs` writes the same pages for MkDocs: the Material theme, search, notebooks through `mkdocs-jupyter`, the notes as pages, the chart listing written from the index, and the navigation written from the index into `mkdocs.yml`. `chartbook.writers.mkdocs.MkDocsWriter` reads the same index as the Sphinx writer and shares its templates where they are plain Markdown; a theme folder of its own holds the pages that differ. `pip install chartbook` still installs Sphinx and nothing of MkDocs; a manifest that asks for MkDocs where it is not installed gets one message naming the extra. A pipeline's own site pages are listed on the front page and in the navigation in the order of its `index_toc.md`, and one that carries a MyST fence is named in a warning. `--incremental` and `--watch` build with Sphinx and say so for an MkDocs site; `chartbook catalog build` builds whole when the catalog names MkDocs. The model page's versions table, which rendered as paragraphs in both tools, is a table now.

### Added — a test keeps the CLI reference in step with the CLI

`docs_src/reference/cli.md` is written by hand, in prose, because the reasons behind a command matter more than its signature. `tests/test_cli_reference.py` now keeps the hand honest: every command a user can run, a group that runs on its own included, has its `## chartbook <name>` section; a subcommand is named under its group's as `chartbook <group> <sub>` or by a `###` heading, and where it has a heading of its own its options are looked for there; every option, the program's own `--version` among them, is mentioned as a whole word by a spelling the CLI accepts, long or short (a section that says it takes the arguments of another command, as `build` does of `docs`, is read with that one); every positional argument is named or shown in use; and no heading or `chartbook <group> <sub>` line names a command the CLI does not have. This is what "regenerate the CLI reference from the CLI" came to: the page stays prose, and the CLI is its source of truth for what exists.

### Changed — `chartbook check` warns about a dependency that has no pin

A `path` dependency that is there but has no pin in `chartbook.lock` now draws a `warning:` line from `chartbook check`, saying that nothing of it can be read until `chartbook pin` or `chartbook run` (the build) pins it. It is a warning and not a failure because a fresh clone is in that state on purpose; `pin --frozen` and `run --frozen` remain the gates that fail on it. A lockfile this version cannot read is reported once, and no dependency is blamed for it. There is no `check --frozen`: the frozen check already exists under the commands that build.

### Added — the store can be an S3 bucket

`[store] url = "s3://bucket/prefix"`, with `pip install chartbook[s3]`, and every command and every `data.load()` work as they did: the bucket is laid out exactly as a folder store is, so `aws s3 sync` of a folder store into a bucket is this store. What a pipeline reads is read through a copy on this machine, under `~/.chartbook/cache/` (`[cache] path`, or `CHARTBOOK_CACHE`): the first read of a pinned asset downloads its files, checks that they hash to the object's name, and keeps them; `data.path()` is the path of that copy. Credentials are the AWS SDK's own and never in the URL, which may name another service with `?endpoint=` and a region with `?region=`. A bucket that is read-only for a machine serves `chartbook pin`, `run --frozen` and `data.load()`; what would write raises `chartbook.store.ReadOnlyStoreError`, which `pin` treats as it treats a read-only folder (the pins are in the store, only its note for `gc` is not left), and offline an object read and checked before is served from the cache. The store is found by its URL's scheme through the entry-point group `chartbook.stores`, which `chartbook.stores.s3.S3Store` is registered in, and it passes the same contract tests as the folder store. `pip install chartbook` installs no cloud library.

### Changed — the store is an interface, and a kind of store is a plugin

`chartbook.store.Store` is now what a store is: objects by content hash, the lockfiles that keep them, and the snapshot records. `FolderStore` is the implementation that is built, and the one every command uses today; `chartbook.store.store_for_url()` makes a store from a URL and finds another kind by the URL's scheme in the entry-point group `chartbook.stores`, so an object store or a database can be added as a plugin without a change here; `default_store()` reads the settings and calls it. The snapshot module no longer reaches into the store's folder. One thing a user could see changes: a store whose layout this version does not read is now refused when a pinned asset is read, as it is by every other command. `tests/test_store_contract.py` is what any kind of store must pass.

### Changed — settings are read in layers, and the store is a URL

An organization's settings file, `/etc/chartbook/settings.toml` (Windows: `%ProgramData%\chartbook\settings.toml`, or the file `CHARTBOOK_SYSTEM_SETTINGS` names), is read where the user's `~/.chartbook/settings.toml` is silent, key by key, below the environment variables and above the defaults. The store's setting is `[store] url`: a bare path or `file:///` is a folder, and another scheme names a kind of store a plugin will provide (none is built yet, and the setting says so). `[store] path` is still read as a folder, with a warning to rename it, and a user's `path` still wins over the organization's `url`. A relative folder in a settings file is relative to that file, not to where a command runs. A fault in the organization's file is reported and the file ignored; a fault in the user's names the file.

### Design — stores and backends

A design page, {design}`stores-and-backends`, for keeping the same experience from a laptop to an organization's own storage: the store is a setting of the machine, never of the pipeline, read in layers (the environment, the user's settings, a system-wide settings file, the default) and given as a URL; which engine a pipeline reads from stays in its manifest, located by the machine; stores and backends become plugins behind extras, so `pip install chartbook` installs no cloud library; a warehouse pins a table by version where it can. The settings layers are built with it (above); the store interface is the next work.

### Added — a table or query is pinned, and read across pipelines

`chartbook snapshot` writes a dataframe that is a table or a query in a DuckDB file out as a parquet file into the store, under the dataframe's name. Its record keeps the source's location and carries the parquet's hash, so `chartbook pin` pins it, `data.load("rates:curve")` and `data.path()` read the pinned copy by name, a model trained on it records its hash and goes out of date when the table moves. A query's rows are written sorted on every column, so the same rows give the same bytes whatever order the engine found them in. A table the machine cannot write out (one in `:memory:`, one the engine cannot read, one with a column Polars cannot import) is recorded as not built, and the snapshot says why; A folder has no table to take, so `update --from-folder` keeps such pins from the snapshot, and a fresh `pin --from-folder` lists them as not built and says that a snapshot writes them out. The file is read on one thread, so that a floating-point aggregate gives the same bytes run after run; a query the author ordered keeps that order in the pinned copy, and only an unordered one is sorted. A reference to a table that was pinned before it was written out says what to do.

### Documentation — the site, in the vocabulary, with diagrams

The front page now says what ChartBook is in the words of the vocabulary page, with two diagrams: the chain *repository → index → pages → site*, and the four documents and what each records. {doc}`guide/how-the-build-works` is rewritten around the three steps the build actually takes (resolve the index, write the pages, build the site) and what the index holds; it had still described the generator and said nothing read the index. A new page, {doc}`guide/depending-on-pipelines`, gathers snapshots, pins, the lockfile, `chartbook run`, the frozen check for CI and model versions in one place, with a diagram, where they had been two sections of the pipeline guide. Getting Started ends by pointing at the index the build wrote.

### Changed — **breaking: the build calls the Sphinx writer; the Markdown generator is gone**

`chartbook docs` and `chartbook build` now write the site through `chartbook.sitefiles.write_site()`: the index first, then every page rendered by `chartbook.writers.sphinx.SphinxWriter` from the index and the files it names, then the files themselves copied beside the pages from the index's records (charts, notebooks, notes, downloads, the theme's files, a pipeline's own site pages). `chartbook.markdown_generator` is removed; what the writer had still imported from it lives in the writer. Two small behaviours change: a catalog copies no pipeline's site pages (it had copied the first pipeline's to the catalog root, where nothing listed them), and the folders for charts, notebooks and downloads exist only when something is copied into them. Fixed on the way: a project under a folder named `models`, `charts`, `dataframes`, `notebooks` or `site` got no theme files, since the names to leave out were matched against the whole path.

### Added — the Sphinx writer's fifth slice: the catalog's own pages

`SphinxWriter.catalog_page()` writes the catalog's landing page, its lists of dataframes, models and pipelines, and its diagnostics page from the `Catalog` record and the records of the site. The diagnostics are a comparison the writer makes, each record's declared fields against the policy the `Catalog` record carries, where the generator read back the CSV the build had written; the build still writes that CSV, which the page links to. The `Catalog` record gains a `location`, as a pipeline's has, dropped when published; the `Pipeline` record carries `copyright` and the `Model` record `metrics_path`, as declared, so a policy may require them. Aligned on both sides: the lists and the diagnostics rows are by name, as the index orders records, and an empty "Missing Fields" cell is empty on the page where it had read "nan". Decided with it: a pipeline that `--no-strict` leaves out of the build is not part of the site, so the catalog's lists and diagnostics leave it out (they had listed pages that did not exist). The loader now refuses a dataframe, chart, notebook or note key that cannot be part of an address, as it already refused a model's: the index left such an asset out while the pages showed it.

### Added — the Sphinx writer's fourth slice: the pipeline page

`SphinxWriter.pipeline_page()` writes a pipeline site's front page (the README's text with the tables of contents made from the records) and, in a catalog, each pipeline's README page. For it the `Pipeline` record gains `site_dir` and `site_pages`: the folder of pages a pipeline supplies for its own site and every Markdown file under it, so a reader of the index knows them without walking the folder; `resolved_path` is dropped from the published index as for every location. Decided with it: the front page lists notebooks and notes by name, as the index does, where it had kept the manifest's order.

### Added — the Sphinx writer's third slice: the model page

`SphinxWriter.model_page()` writes a model's page from its index record alone, plus the write-up it names: scores, versions, files, what it was trained on (linked when that dataframe's pipeline is part of the site) and the out-of-date notice. It never reads the model's bytes. For the notice the `Model` record gains `inputs_now`: the content hash of each `trained_with` input now, keyed as `trained_with` is, so the record alone says which input moved from what to what (an adversarial review showed the mapping from those keys to `inputs` cannot be derived from the index once a declaration is reordered or two upstreams share a dataframe name). A model's write-up is text, not a template, like the others now. Aligned on both sides: a directory model's files are listed by path as text; a directory's `modified_at` in the index counts only the files its hash counts and is absent when there are none (an empty folder, or one holding only `.DS_Store`, no longer gets a time), and a dataframe that is a directory of parts now shows the same "Data updated" as its index record, the newest part's time, where the page had shown the folder's own; and training data that a pipeline in the site does not declare is named by its build ID with the note "which that pipeline does not declare", where the generator had called it "not part of this site".

### Added — the Sphinx writer's second slice: the chart page

`SphinxWriter.chart_page()` writes a chart's page from its record, the record of the dataframe it was made from (its `inputs`), its pipeline's record and the write-up the record names. It reads no chart file: the page embeds the chart by its path under the site. "Chart updated" is the chart file's `modified_at` and "Data updated" is its dataframe's, which for a table or query is the engine file's — the generator used to show the pipeline folder's own time there, and now says the same as the writer. A chart's write-up is text, not a template, as a dataframe's became with the first slice. The golden test now holds the chart pages equal too, on a file-backed pipeline, on a chart drawn from a DuckDB table, and on a catalog. Two things an adversarial review of the slice found, fixed: a chart's `series` list was missing from its index record (`series` had been treated as structural for every asset kind, where only a dataframe's become Series records), so a writer's page would have lacked the Data Series row; and the generator's provenance-panel cache was keyed by the `id()` of the records dict, which a later build in the same process could wrongly match once the first was freed.

### Added — the Sphinx writer's first slice: the dataframe page from the index

`chartbook.writers.sphinx.SphinxWriter` writes a dataframe's page from the index and the files the index names, and nothing else: the record for its declared fields, hashes, counts and dates; the pipeline's record for the manifest table; the write-up at the path the record gives; the data file for the glimpse, or the engine for a table or query, opened from the public `url` the location now carries. A golden test holds its page equal to the generator's, section for section, on a file-backed pipeline and on one with a DuckDB table and query. The generator still writes the site; the writer replaces it one page kind at a time. Two facts the slice needed are in the index: a pipeline's `site_url` (left out of the published index when it is a local `file://` path) and a table or query location's `url`. Decided with it, and **breaking**: a write-up is text, not a template — Jinja syntax inside one is no longer evaluated on the dataframe page; a table or query's date rows come from the index's `date_range`; a declared path is shown normalized.

### Added — the four facts a writer needs, in the index

From the page inventory: every write-up (an asset's `docs`, a pipeline's README) now carries its `content_hash`, so a build says which text it showed and `index diff` says *write-up changed*; a `file` location carries `modified_at`, when the file was last written, for the freshness lines; a dataframe with a `date_col` carries `date_range`, the first and last date in its data; a `Pipeline` record carries `code_changed_at`, when its code last changed as the docs build worked it out (git where the source is committed and unmodified, else the newest file time; absent from an index built outside a docs build). `index diff` reads what a file holds, not when it was written, so a touch is not a change; it says *write-up changed*, *data reaches further* or *less far*, and *source changed*.

### Documentation — the vocabulary page, and the inventory for the writer

`docs_src/design/writer.md` inventories every section of every page the generator writes today, says whether each is a fact (belongs in the index), a rendering (the writer makes it) or a file (the writer reads what the index names), and lists what the index must gain before a Sphinx writer can replace the generator: the write-up's path and hash, `modified_at` on file locations, `date_range` on dated dataframes, `code_changed_at` on the pipeline, the policy on the catalog. Nothing is built.

### Documentation — the vocabulary page

A page that defines ChartBook's words and is the one place they are defined: the chain *repository → index → pages → site*, with a *writer* per site tool; the four documents and the sentence that tells them apart — *a manifest asks, a lockfile records what was got, a snapshot records what was made, and an index records what a site shows*; the three rules that follow (the lockfile is never merged into the index; the index records facts and comparisons, no renderings; write-ups are not pinned, the commit holds them); and where this is going (snapshot and index converge). The design's own Words table now points at it.

### Added — a provenance panel on every dataframe, chart and model page

Each page now carries a **Provenance** section, before its manifest sections, that says, from `index.json` alone: what this is and where it is; its content hash, size, rows and columns (or its definition hash, for a table or query); which pipeline built it and with what script; what it was made from, at which hash, pinned from which snapshot at which commit, and whether that has moved since the model was trained; and what is made from it. The build makes the index first, once, and hands each page its record, so the pages are readers of the index and say what it says; `chartbook.provenance.panel()` is the reader; the same index is written beside the site at the end. An incremental build regenerates a pipeline's pages when what their panels would say has changed, even if none of its own files did, since a panel reads other pipelines' records.

### Added — `chartbook index diff`: what changed between two builds

The first reader of the index. Two `index.json` files, from two builds, say what a change did without anyone opening the site: records added and removed, and for each changed one, in a reviewer's words, whether its data moved (with the hashes and row counts), its pins moved, a model got a new version or its labels moved, it went out of date or came back up to date, or it is declared differently. The two are compared as published, so a build directory's index and the site's compare as equals, and `generated_at` is ignored. `--json` for a script or a bot; `--exit-code` for CI. In Python it is `chartbook.indexdiff.diff()`. A review of it found that a Plotly chart written without a fixed `div_id` embeds a fresh id on every render, so its hash in the index moved with nothing changed: ChartBook's plotting helpers, the examples and the template now pass one, and the docs say what to do in your own code.

### Added — a model shows as out of date when what it was trained on has moved

The last line of the loop in `models.md`. A snapshot now records, on each model's record, the content hash of every `trained_on` input at the time: a local dataframe's as the snapshot has it, another pipeline's as the lockfile pinned it. The model file's bytes are a version, and that version's record is compared with the inputs now: the local dataframe as it is in the folder, the other pipeline's as `chartbook.lock` pins it after `chartbook update`. The model's page says **Out of date** and lists each input then and now; the `Model` record in `index.json` gains `trained_with` and `stale_inputs`; `chartbook check` warns, and does not fail: a model may be kept on purpose, and `chartbook run` retrains it. A model that was just retrained and not yet snapshotted is no version yet, so nothing is said until the snapshot that makes it one. In Python it is `chartbook.models.staleness()`. An adversarial review found ten things, fixed with a test each except the two gaps written down in `overview.md` under "4i, as built" (a model retrained to the same bytes stays its version and is reported out of date; a renamed dependency key is not matched).

### Added — a version of another pipeline's model: `forecasting:model/x@champion`

The fifth row of the design's table in `models.md`, and the last piece of model versions. A pipeline that depends on another can ask for a labelled version of its model, `models.path("forecasting:rate_forecaster@champion")`, or an exact one, `@7f3a9c2e41b0`. The label is looked up when pinning and frozen in the lockfile: a snapshot records the labels its manifest gave (`labels` on the record, by label name now, not only by version), `chartbook pin` writes each as a record of its own, `forecasting:model/rate_forecaster@champion`, with the hash of the version it names, and `chartbook update` moves it with the owner's manifest (`moved`, or `dropped` when the label is gone; `pin` reports a label the owner has moved since as changed upstream). An exact version is found among the pipeline's snapshots in the store. Nothing of the other pipeline's folder is read. A label the owner gave after you pinned is not in your lockfile, and the error says `chartbook update` pins it. What a label pins is a root for `store gc`, so the version is kept; a label whose version the store cannot supply is pinned without bytes, with the reason, and `--frozen` reports it. An adversarial review found eleven things in the first commit, two of them crashes (an exact version of a dependency declared with a scope; a label name the owner's manifest spells illegally, which the snapshot recorded and every dependant's `pin` then fell over), fixed with a test each, except where `overview.md` says otherwise under "4h, as built". A second review found eight more, three about `git` dependencies, which have no versions: their messages said otherwise, and a dependency that went from `path` to `git` carried its label pins for ever (they are let go now). `chartbook snapshot` says which labels it did not record.

### Added — `--frozen`, and a store a team shares

`chartbook pin --frozen` and `chartbook run --frozen` write no lockfile and no object, and no `git` dependency is fetched or built (they may leave this machine's note for `store gc` in the store; see the entry on a store in a synced folder, above). They say whether the pipeline can be built from its lockfile alone (every dependency pinned from where the manifest says, every asset built when pinned, every pin in the store) and exit `1` if not; `run --frozen` builds only when that holds. It is what CI runs, and what anyone with a store they may only read runs. `--frozen` and `--snapshot` are one or the other. In Python it is `chartbook.lock.verify()`.

With it, a store a team shares works end to end: point every machine's `[store] path` or `CHARTBOOK_STORE` at one folder on a shared disk, and a snapshot made on one machine is what the others pin. Two things were in the way and are fixed. `pin` of a `path` dependency failed on a store that is read-only for this user, over the one write it still made, the note it leaves for `store gc`; it now pins, and says the note could not be left (what does have to write the store, a `git` dependency's first pin, `--from-folder` and `snapshot`, says that the store is read-only and stops). And `store gc` run from one machine could not see another machine's labels, which it reads from the folder a snapshot was made from, and would have removed a labelled version; a snapshot now records the labels its manifest had when it was made, and `gc` reads the newest snapshot's too, so labels travel with snapshots, and a label taken away releases its version once a snapshot follows. A review before merge found that the first design, keeping every snapshot whose folder is gone, would have kept every CI runner's snapshot for ever; it was replaced by this.

### Added — a dataframe can be a table or a query: `[sources]`, `data.sql()`, `data.ref()`, `data.connect()`

A dataframe was a parquet file. It can now be a table, or a query, in a database the pipeline names, and the same name loads it.

```toml
[sources.local]
backend = "duckdb"
url = "duckdb:///./_data/yield_curve.duckdb"

[dataframes.yield_slopes]
source = "local"
query = "select Date, SVENY10 - SVENY02 as slope_10y_2y from fed_yield_curve"
```

```python
data.load("yield_slopes")                                          # runs the query; a LazyFrame
data.sql("select * from {yield_slopes} s join {fed_yield_curve} r on r.Date = s.Date")
data.ref("yield_slopes")                                           # its name, for SQL you run yourself
data.connect("local")                                              # the raw connection, read-only
```

This is step 5 of the design, `data-access.md`, and the second of the two ways the maintainer said data should be read (2026-10-13): SQL that ChartBook passes through, or a path handed to polars. The rule is the design's: a name resolves to a location, the engine runs the query, Arrow comes back, Polars wraps it. ChartBook never parses, plans or rewrites SQL. In `data.sql()` the only thing it touches is what is between braces, which it replaces with the dataframe's name in SQL: `read_parquet('…')` for a file, a quoted identifier for a table, a sub-select for a query. Everything else is the user's, in the engine's dialect.

DuckDB is the engine that is built: a file the pipeline makes, or `:memory:`, opened read-only, and the fallback engine for SQL over files. It reads parquet, so one query can join a table with a file. Other engines are refused by name until they exist. A query runs in one source; one that names two is refused. A dataframe in a source has no file, so it is not pinned and not in a snapshot, and `data.path()` says so.

A source's `url` is the public part; a manifest with credentials in it does not load. The machine supplies the rest, from `CHARTBOOK_SOURCE_<NAME>_URL`, then `~/.chartbook/sources.toml`, then the manifest alone; a machine URL for another engine is refused. A DuckDB file is opened afresh for each load, so a rebuilt file is seen; a `:memory:` source is one writable connection for the process, since it holds only what is put in it. A literal brace in `data.sql()` is written twice. The index records a table or query dataframe's `location` with its source, backend and identifier or SQL, its columns as the engine describes them, and a `definition_hash` in place of a `content_hash`. The page shows the columns, the first rows and, with `date_col`, the first and last date; a query that cannot be read is said so on its page, and the site is still built. `chartbook check` reports a DuckDB file that is not built yet, and the index warns about a table it cannot describe. The `yield_curve` example gains `yield_slopes`, a query over a DuckDB table the pipeline builds from its own parquet. `duckdb` is a dependency of `chartbook`, at 1.4 or later; `polars` is 1.20 or later. An adversarial review of the step before merge found fifteen things, listed in `overview.md` under "Step 5, as built"; all but the dependency floors are fixed with a test each.

### Fixed — what two adversarial reviews of the asset graph found

None of this was released. It is listed because each item changes something the entries below describe.

- **A git dependency's manifest could name files outside its repository, and `chartbook pin` copied them.** An absolute `path`, a `..`, or a committed symlink pointing at, say, `~/.ssh/id_rsa` had `pin` copy that file into the store and write its hash into the committed lockfile, without running anything. Now a repository gives up nothing but its own files: every declared path is followed to where it really is, and one that reaches outside is reported as `outside the repository`, not pinned, and counted as a problem. `chartbook snapshot` refuses a pipeline whose manifest reaches outside its folder for the same reason.
- **`chartbook update` could write a lockfile that named a new snapshot beside an old asset's bytes**, when the store had lost one of the new snapshot's objects. A snapshot is now taken whole or not at all: if any object it names is missing, nothing moves, the lockfile is left as it was, and the missing object is reported.
- **`chartbook run --snapshot` refused itself in a project that commits `chartbook.lock`**, because the pin it made before the build changed that file and the check after the build blamed the build. The lockfile ChartBook itself writes no longer counts as an uncommitted change, before or after the build. A build that *commits* is refused: the label would name a commit that did not run the build.
- **Two pipelines whose build scripts ran each other looped without end.** The guard against a build script calling `chartbook build` or `chartbook run` saw only the innermost call. Every script ChartBook is running is now in `CHARTBOOK_RUN_STACK`, and a pipeline anywhere in it is refused. The guard also comes before the pin, so a refused call writes no lockfile.
- **A model version at a commit that was amended away was lost.** Amending right after `chartbook run --snapshot` is routine. Versions are now found among every commit the repository still has, not only those a branch points at.
- **A git dependency with `build = "./build.sh"` could not run**: the checkout made every file read-only and dropped the executable bit. It is kept.
- **Two different repositories could share one clone**, when their URLs differed only in port or in a character the cache does not keep (`a b` and `a_b`). A port stays in the clone's name, and a component that had to be cleaned carries a short hash of itself.
- **Two pipelines could share one folder of snapshots** (`a--b/c` and `a/b--c`; a folder named `_top` and the repository's top). Such names carry a short hash of themselves.
- **A frozen pin of bytes already in the store under another name dropped that name**, when the earlier object was a hard link or symlink made through the Python API. The other names are kept, as frozen copies.
- Smaller: two `pin`s at once no longer trip over one temporary file name; `pin` now says `relocated` and stays put when a `path` dependency is pointed at another folder, as it does for `git`; `pin --from-folder` that moves nothing keeps saying which snapshot the pins came from; `model/x@md5:…` is refused instead of being read as sha256; a label that is not text is not a label; `chartbook init` interrupted at the prompt exits cleanly; the template no longer ships a path from its author's machine.

Every snapshot was kept for ever, and on a disk without copy-on-write clones each one is a full copy of a pipeline's data. `chartbook store gc` now lets old ones go. A snapshot is kept if a lockfile pins it, if it is the newest of its pipeline or the newest that a branch or tag of its repository can pin from, if a label in that pipeline's `chartbook.toml` points at a model version it holds, or if it was made in the last 30 days (`--keep-days` changes the number; the default is 7 days since, as an entry above says). The rest are listed, and removed when you say yes, together with whatever only they named. The list is made again when the yes comes, so a pin that landed in between is kept.

```console
$ chartbook store gc --dry-run
Kept: 4 snapshot(s), naming 9 object(s): 1 because a lockfile pins it, 2 because it is the newest of its pipeline, 1 because it was made in the last 30 days
Would remove 6 snapshot(s):
  ftsfr/fed_yield_curve at 2a9c01d, made 2026-08-02 06:00 UTC: nothing pins it, it is not the newest, and it is older than 30 days
```

For the labels, the store notes beside each pipeline's snapshots the folder they were made from, and reads that folder's manifest when it clears. A folder that is gone says nothing, and the other three rules still hold.

`treasury_rates#dgs10` is the address of one column of a dataframe. It is what a `[dataframes.treasury_rates.series.dgs10]` table documents and what `index.json` lists. The design also had `data.load("treasury_rates#dgs10")` hand back that column, as the last part of this step.

That will not be built. The maintainer decided (2026-10-13) that ChartBook should not grow a language for loading data: it says where a dataframe is, what it is and which copy you get, and picking columns and rows is for the tools that already do it. Load the dataframe and select with polars, or take `data.path()` and hand it to anything else; a database is read with SQL passed through.

So a reference with `#` is still refused by `data.load()`, `data.path()` and `chartbook path`, and the message no longer says "not yet". It says what the address is for and what to do instead.

### Changed — the project template lives in this repository

`chartbook init` now renders the `template/` folder of ChartBook's own repository. It used to render a separate repository, `cookiecutter_chartbook`.

Three things were wrong with keeping it apart. The template could disagree with the ChartBook that rendered it: renaming `chartbook build` to `chartbook docs`, below, left it calling a command that no longer meant what it wanted. Nothing here tested it: the tests of `chartbook init` stand in for the download, so no test ever built a freshly made project. And a change to a command took two pull requests in two repositories. Now the template and the commands change in one pull request, the template's own tests run with ChartBook's, and one of them renders a project and builds it with the ChartBook in the same commit.

The template was brought over as it was (from `cookiecutter_chartbook` at commit `a67eeea`), with what the changes below need:

- Its build file no longer renders the site: `chartbook build` renders it after the build (see "a new project's first five minutes", above).
- Its manifest names its build, `[scripts] build = "doit"`, where it had a note about which modules to load, so `chartbook run` and `chartbook build` work in a new project.
- Its copy of ChartBook's skill is the package's own, and a test keeps it so.
- Its pixi file no longer asks for the `[all]` extra, which is gone.

A new project is still made with cruft, and `.cruft.json` in it records this repository and the `template` folder, so `cruft update` brings in later changes. (Since then `chartbook init` renders the template that comes with the package; see "Fixed — a new project's first five minutes" above.)

**For a project made before this:** its `.cruft.json` names the old repository, and `cruft update` there keeps reading the old one. To follow the template here, re-link it: `cruft link https://github.com/backofficedev/chartbook --directory template`.

**The old repository should be left as it is.** Released versions of ChartBook render it, and in those versions `chartbook build` still means "render the site". Not brought over: the generated `example/` project that the old repository keeps for reference, and its editor rules.

### Added — versions of a model, and labels: `model/x@7f3a9c2e41b0`, `model/x@champion`

A model now has versions, and a name can point at one.

```console
$ chartbook run --snapshot
ftsfr/rate_forecast: build
ftsfr/rate_forecast at 4f2a91c: 1 asset(s) in the store
  model/rate_forecaster: new version 7f3a9c2e41b0
```

```toml
[models.rate_forecaster.aliases]
champion = "7f3a9c2e41b0"
```

```python
models.path("rate_forecaster")             # what is in your folder now
models.path("rate_forecaster@7f3a9c2e41b0")     # that version, in the store
models.path("rate_forecaster@champion")    # the version the label points at
models.versions("rate_forecaster")         # all of them, with scores and commits
```

**A version is made by a snapshot**, the first one that holds new bytes for the model. The design had every build that changed a model make a version. The maintainer decided otherwise (2026-10-13), in line with snapshots: a version is something declared ready, with everything committed, so tuning a model all afternoon makes none and every version has a commit that describes it. A snapshot already records what a version needs: the commit (which code), what the pipeline was pinned to (which data), and now the model's scores as its metrics file had them at that moment, so two versions can be compared after the file has been written over.

**A version is named by the start of its content hash**, as git names a commit. The design proposed `v1`, `v2`, `v3`, and listed the problem with it as an open question: two branches that each retrain both make a `v4`, and the merge conflicts. A name worked out from the bytes is the same on every machine and every branch and never needs renumbering. The names people use are labels, in the manifest, so promoting a model is a one-line change reviewed in a pull request.

The model's page lists its versions, newest first, with their scores, and `index.json` has them under `versions` on the `Model` record. `chartbook check` warns about a label whose version is not on this machine, and does not fail: the version may be in the store of the machine that made it. A labelled version is kept by `chartbook store gc` for as long as the label is in a manifest the store knows about, or in the pipeline's newest snapshot.

`@` in a reference used to be refused everywhere as reserved. It now resolves for one thing, a version of one of this pipeline's own models. Not built: a version of another pipeline's model (`other:model/x@champion`), versions of anything but a model, and versions that travel between machines, which need a store to share.

### Changed — **breaking: `chartbook build` is now `chartbook docs`, and `chartbook build` builds everything**

| Command | Builds the data | Renders the site |
|---|---|---|
| `chartbook run` | Yes | No |
| `chartbook docs` | No | Yes |
| `chartbook build` | Yes | Yes |

**What to change.** Wherever a build script says `chartbook build`, make it say `chartbook docs`. That is the `dodo.py` of every project made by `chartbook init` so far (a project made from now on already says `chartbook docs`: see the entry above):

```python
"actions": ["chartbook docs -f"],     # was: chartbook build -f
```

`chartbook docs` takes every argument and option `chartbook build` took, and does exactly what it did: it renders the site and writes `index.json`.

**Why.** One word meant two things. `chartbook build` rendered the website, while `build` in a manifest is the script that makes a pipeline's data. Now each word means the plain thing: `run` runs a script, `docs` makes the documentation, and `build` builds everything, which is `chartbook run` followed by `chartbook docs`. The maintainer's instruction was to do the right thing and not to keep the old meaning working (2026-10-13).

`chartbook build` runs the `build` script first. If the script fails, the site is not rendered and the exit code is the script's. With no `build` script it says so and renders the site. In a catalog it runs the script in each of the catalog's pipelines and then renders the catalog's site.

**The one protection.** A build script that still says `chartbook build` would be run by the command it calls, without end. So a script is told which pipeline and script it is, and `chartbook build` called from inside the build script it is running renders the site and prints a warning that says to use `chartbook docs`. `chartbook run` called from inside the script it is running is refused. That is all the compatibility there is: started from plain `doit`, an old `dodo.py` runs its own build a second time, nested, before the warning stops it.

`chartbook catalog build` is unchanged. It renders the global catalog's site and runs no script, so its name now disagrees with `chartbook build`; what it should be called is not settled.

### Added — snapshots: `chartbook snapshot`

A pipeline's owner now says when a build is ready for others, and that is the only thing another pipeline ever reads.

```console
$ chartbook run --snapshot       # build it, and say it is ready
ftsfr/fed_yield_curve: build
ftsfr/fed_yield_curve at 4f2a91c: 3 asset(s) in the store
Snapshot made. A pipeline that depends on this one gets it with `chartbook update`.
Ran build in 1 pipeline(s).
```

A **snapshot** is every asset a pipeline declares, as built at one commit, copied into the store and labelled with that commit. `chartbook snapshot` makes one from what is on disk; `chartbook run --snapshot` builds first and makes one in the same command.

The reason is that pipelines are worked on at the same time, by people and by agents, one to a pipeline. Someone is always half-way through a change. Until now `chartbook pin` and `chartbook update` copied whatever was in the other pipeline's folder at the moment they ran, so an update made during a rebuild pinned a half-built folder, and one pipeline's work reached into another's working directory. Now nothing does. The store is the read-only middle that every pipeline reads from, and it changes slowly and on purpose. The maintainer decided this model on 2026-10-13; it is written up in the design overview.

Three rules. **Everything in the pipeline's folder must be committed before a snapshot**, because the label says "this is what that commit built"; what git ignores, such as built data, does not count. **A snapshot is made when its owner asks, not by every build.** And **nobody is moved to it**: a pipeline that depends on this one gets a new snapshot with `chartbook update`, and not before.

**This changes `chartbook pin` and `chartbook update` for a `path` dependency** (they are described under "pinning" below, and have not been released). They now choose among snapshots. `pin` takes the newest at the commit the other folder is on or, if that commit has none, at the nearest one before it; `update` moves to the newest. `chartbook.lock` records the snapshot's commit and time beside the hashes, so it says which code as well as which data, as it already did for a `git` dependency. A pipeline whose owner has made no snapshot cannot be pinned, and the command says what the owner has to do. A rebuild that has not been declared ready is not seen at all. A dependency is pinned to one snapshot, whole.

One commit can have several snapshots, since a pipeline that pulls data from outside builds other bytes on another day; rebuilding and making a snapshot again gives a new one at the same commit, and making one when nothing was rebuilt gives none. `chartbook store gc` keeps what a snapshot names for as long as it keeps the snapshot; see the entry above.

For working on two pipelines at once, `chartbook pin --from-folder` and `chartbook update --from-folder` still take what is in the folder this minute. (Removed since: see "Removed — `--from-folder` on `pin` and `update`" above.) The option is off by default and left out of `--help` on purpose, and a lockfile made with it names no commit.

**Build and snapshot together.** `chartbook snapshot` by itself takes its owner's word that what is on disk was built by the commit they are on: change a script, commit, forget to rebuild, and the old data gets the new commit's label. `chartbook run --snapshot` closes that. It checks that everything is committed before it builds, builds, checks again (a build that changes a committed file gets no snapshot), and records in the snapshot that the build ran in the same command. In a catalog each pipeline is built and declared ready in turn.

**What a snapshot records, and what it never does.** Which data: the hash of every file. Which code: the commit. What it was built from: `inputs`, what the pipeline was itself pinned to, so a snapshot of `rate_forecast` names the snapshot of `fed_yield_curve` it read. And a note of the conditions, `built_with`: whether the build ran in the same command, and the ChartBook, Python and platform versions. The note is there to explain a difference between two snapshots, not to make a build repeatable. Nothing of a pipeline's `.env` is copied, ever: it holds secrets, and a store is something to share.

Not built yet: sharing snapshots between machines.

### Added — `[scripts]` and `chartbook run`

A pipeline can now say how it is built, and one command gets it built.

```toml
[scripts]
build = "doit"
test = "pytest"
```

```console
$ chartbook run
ftsfr/rate_forecast: pinning what it depends on
ftsfr/fed_yield_curve: 3 pinned
Wrote chartbook.lock.
ftsfr/rate_forecast: build
Ran build in 1 pipeline(s).
```

Until now, a pipeline that read another's data was built by hand in steps: `chartbook pin`, then the build. `chartbook run` pins what has no pin yet and runs the pipeline's `build` script, so a fresh clone needs one command. `chartbook run test` runs another script by name, and in a catalog the script is run in each of the catalog's pipelines, one that another depends on first.

`build` is the one script name with a meaning: it makes a pipeline's data current. A script is one string handed to a shell (`bash`, or `sh` where there is none), so one of several lines is one script and it stops at its first failing command. The command exits with the script's exit code.

**It never builds in a folder the pipeline depends on.** A `path` dependency is a folder somebody works in, and they may be half-way through a change. This pipeline reads what is pinned, not what is in that folder, so building there would disturb its owner and change nothing this pipeline reads. The design had `chartbook run` build every pipeline in the dependency graph, and a first version did. The maintainer decided against it (2026-10-13): pipelines are worked on side by side, by people and by agents, and one of them must not reach into another's working directory.

**It never moves a pin.** If the other pipeline has newer data, this one is still built against the copy it pinned, and the command says what has changed; `chartbook update` moves the pins. The design had `run` pick up new upstream data by default. That was decided against too: a lockfile should change only in a commit someone meant to make.

**It builds a `git` dependency, once.** `chartbook pin` can pin only what a repository commits, because a clone has no built data in it. Nobody works in ChartBook's own copy of a commit, so there is nothing to disturb: `chartbook run` makes a writable copy of the checkout under `~/.chartbook/git/work/`, runs the dependency's `build` there, and pins what that produces. This is what the note under "`git` dependencies" below was waiting for. It is built once for a commit, and nothing builds it again by itself. `chartbook run --force` does, which is how data it pulls from outside is refreshed on purpose. `run` stays at the commit in the lockfile. `chartbook update` moves to a newer one, and when it does, data that was built at the old commit and is not built at the new one is let go from the lockfile, since it did not come from the commit now named; the next `chartbook run` builds it and pins it.

**`[project] build` is now executed** (**breaking**, for what a build may read: see the top of this section). It has always been described as a script, and until now it was only shown on the pipeline's page. It is the same thing as `[scripts] build` and is still read; a manifest that gives both, differently, does not load. If yours holds a note and not the command that builds the pipeline (one of the examples here had `build = "module load anaconda3/3.11.4 TeXLive/2023"`), `chartbook run` will run that note. Make it the command. Nothing else reads the field differently, so this matters only once you use `chartbook run`.

`index.json` lists all of a pipeline's scripts under `scripts`, where it had only `build`.

Not built yet: `--frozen` for CI. Scripts are not tasks, and that part is on purpose: one does not depend on another, and there are no retries, no schedule and no history.

### Added — `git` dependencies

A dependency no longer has to be on your disk. It can be a git repository:

```toml
[dependencies]
"ftsfr/ref_data" = { git = "https://gitlab.example.org/ftsfr/ref_data", rev = "v1.2" }
```

```console
$ chartbook pin
ftsfr/ref_data: fetched https://gitlab.example.org/ftsfr/ref_data at 4f2a91c (v1.2)
ftsfr/ref_data: 2 pinned, 1 not built
  not built: ftsfr/ref_data:daily_prices (./_data/daily_prices.parquet)
  A git dependency has only what its repository commits.
Wrote chartbook.lock.
```

`chartbook pin` clones the repository into `~/.chartbook/git/`, checks out the revision, and from there treats it like a directory: what it declares is pinned, and its assets are read with `data.load("ref_data:countries")` like any other dependency's. Any git host works, and so does a path to a repository on disk. `rev` is a branch, a tag or a commit, and may be left out for the default branch. `chartbook.lock` records the exact commit.

**It can pin only what the repository commits.** A clone has the other pipeline's code and whatever data it keeps in git. Data that is built and git-ignored is not in a clone, and ChartBook does not run another pipeline's build, so those assets are listed as not built and the command says why. This is useful today for reference data, small tables and models that are committed. Reading *built* data from a pipeline you only have as a repository needs ChartBook to be able to run that pipeline, which is a later step.

`pin` stays at the commit in the lockfile, and uses the network only if this machine has lost its copy of it. `chartbook update` fetches again and asks what the `rev` means now: a branch moves forward, a tag or a commit does not. Change `rev` in the manifest and `pin` points it out and stays put; `update` follows it.

ChartBook runs the `git` you already have, so SSH keys and credential helpers work as they do by hand. It never waits at a password prompt; it fails. A URL is handed to git on each call and is not written into the clone, and a URL is shown without its user name and password in every message and in the lockfile. A `git` URL or a `rev` that git could take for an option is refused when the manifest loads.

`chartbook check` looks at a `git` dependency where it has been fetched, and never uses the network: one that has not been fetched on this machine is a warning. To keep the clones somewhere else, set `CHARTBOOK_GIT_CACHE`, or `[git] path = "…"` in `~/.chartbook/settings.toml`.

Not handled: submodules, Git LFS, working out a repository from an ID alone, and clearing out old checkouts, which `chartbook store gc` does not touch.

### Added — reading another pipeline's assets: `data.load("pipeline:name")`

A pipeline can now read what another pipeline produces, by name, and get a copy that does not change under it.

```toml
[dependencies]
"ftsfr/fed_yield_curve" = { path = "../fed_yield_curve" }
```

```console
$ chartbook pin
$ chartbook path fed_yield_curve:treasury_rates
/Users/x/.chartbook/store/objects/sha256/4b/1f…/treasury_rates.parquet
```

```python
from chartbook import data

rates = data.load("fed_yield_curve:treasury_rates")     # the pinned copy
path = data.path("fed_yield_curve:treasury_rates")      # or just where it is
```

This is what the three entries below were for. A reference with a pipeline in front, `pipeline:name`, used to be refused as reserved. It now resolves, through `chartbook.lock`, to the copy in the store that `chartbook pin` froze, and never to the other pipeline's working directory. The rule is: **your own assets resolve live, another pipeline's resolve pinned.** So the other pipeline can rebuild, or be half-way through a change, and what you read stays the same until you run `chartbook update`. It works for every kind of asset and from every front door: `assets.path()`, `data.path()`, `models.path()`, `data.load()` and `chartbook path`, which makes it reachable from Make, a shell, R and Stata as well. No catalog is involved.

`data.load()` takes one reference now: `data.load("treasury_rates")` is this pipeline's own dataframe, and `data.load("fed_yield_curve:treasury_rates")` is another's, as pinned. The two-argument form, `data.load(pipeline=…, dataframe=…)`, is unchanged and still means "through a catalog", reading the other pipeline's own file. (Since then it reads the store first, as "`data.load` before a pin" above says.)

When something is missing, the error says which thing and what to do (since "`data.load` before a pin" above, a dependency declared and not pinned is pinned on its first read, and one not declared is read with a warning): the pipeline is not in `[dependencies]` (it shows the line to add, and looks in your catalog for where that pipeline is); it is declared and not pinned; the asset was not built when it was pinned; or it is pinned and the store does not have the bytes, as after a clone (`chartbook pin` puts them back).

**A model's record now names the bytes it is trained on.** In `index.json`, a model whose `trained_on` names another pipeline's dataframe has `pinned_inputs`: that input's ID and the content hash `chartbook.lock` pins it at. Each dependency in a pipeline's record has its `pinned_hash`. This says what is pinned, which is what the training code is handed; a record of what one particular run read comes later, with build records.

A `trained_on` that names a pipeline `[dependencies]` does not declare is now an error, not a warning.

**A new example, `examples/rate_forecast`**, is the whole thing in one small pipeline: a model trained on the `yield_curve` example's data. It declares the dependency, pins it, loads the pinned copy, and retrains exactly when `chartbook.lock` changes. Its README shows what happens when `yield_curve` rebuilds afterwards: nothing, until `chartbook update`.

Not yet: one column of another pipeline's dataframe (`…#dgs10`) and a version (`…@v3`). The design is "Pinning and isolation" in {design}`asset-graph`, and the reference grammar is {design}`references`.

### Added — pinning: `chartbook pin`, `chartbook update`, `chartbook.lock`

A pipeline can now freeze what it depends on.

```console
$ chartbook pin
ftsfr/fed_yield_curve: 3 pinned, 1 not built
  not built: ftsfr/fed_yield_curve:model/term_premium_ar1 (./_models/term_premium_ar1.json)
Wrote chartbook.lock.
```

For each pipeline in `[dependencies]`, every asset it declares is put in the store and its content hash is written to `chartbook.lock`, beside `chartbook.toml`. The lockfile is source: commit it, and a change to what the project depends on shows up in a diff. It is JSON in the same format as `index.json`, with no timestamp and no path from your machine, so pinning twice with nothing changed leaves it untouched.

**`pin` never moves a pin; `update` does.** Run `pin` again after the other pipeline has rebuilt and your pins stay where they were, with a line saying what has changed upstream. `chartbook update` moves them, for every dependency or the ones you name, and prints each old and new hash. The split is the one `cargo build` and `cargo update` have, and it means an accidental `pin` cannot undo a freeze.

`pin` also pins whatever has no pin yet, and puts back in the store anything the lockfile names that the store has lost, as long as the other pipeline still has those bytes. So it is the command to run after cloning. An asset that is declared and not built is listed and left unpinned; the rest is pinned.

**`chartbook store gc`** removes from the store what no lockfile names. The store is shared by all your projects, so each `pin` and `update` notes its lockfile there, and `gc` keeps whatever any of them names. It lists what it would remove and asks first. A lockfile it cannot find (a drive not plugged in) still keeps what it last pinned, unless you pass `--forget-missing`; nothing stored in the last hour is removed; and if a lockfile cannot be read, nothing is removed at all.

**A pin is a copy that cannot change.** It is a copy-on-write clone where the disk has them (a Mac; Linux with btrfs or XFS), which costs nothing, and a full copy everywhere else, which costs the file's size. It is never a hard link or a symlink to the other pipeline's file. Those are the cheapest ways to hold a file and the store offers them, but that file is rewritten in place when the other pipeline rebuilds (pandas and polars both write a parquet file that way), and a pin that changed with it would not be a pin.

A `git` dependency is fetched and then pinned the same way; see the entry on `git` dependencies above. The design is "Pinning and isolation" in {design}`asset-graph`.

### Added — the store: `chartbook.store` and `chartbook store verify`

ChartBook now has a store: a folder of files kept under the hash of what is in them, at `~/.chartbook/store/`. It is where a pinned copy of another pipeline's data will live, so that a project keeps reading the data it was built against while the other pipeline moves on. **Nothing puts anything in it yet.** This is the piece that pinning is built on, added first so that it can be tested alone.

An asset in the store is a directory named by its content hash, holding the asset's files under their own names, so a path into the store still ends in `.parquet` and a partitioned dataset keeps folders like `year=2024/`. The same bytes stored by ten projects are one object. The store has four operations, `has`, `get`, `put` and `delete`, in `chartbook.store.Store`.

A file that is stored never moves. The store can hold it four ways, tried in order: a copy-on-write clone, a hard link, a symlink, a copy. A clone and a copy are the store's own bytes and cannot change. A hard link is the original file under a second name, so it changes if the original is rewritten in place; a symlink changes whenever the original does. A caller says which of the four it will accept. Pinning accepts only the two that cannot change. The cheaper two are for what can simply be made again, and because an object held that way can change, there is one command already:

```console
$ chartbook store verify
/Users/x/.chartbook/store: OK (14 object(s))
```

`verify` hashes every object again and exits `1` if any is no longer what its name says, naming it and saying why when it can ("is a hard link to a file outside the store, which has been rewritten").

To keep the store on a bigger disk, or on a drive a team shares, set `CHARTBOOK_STORE`, or `[store] path = "…"` in `~/.chartbook/settings.toml` (`[store] url` since, as an entry above says). The design is "The store" in {design}`asset-graph`.

### Changed — a folder's hash ignores `.DS_Store` and its kind

A model or a dataset that is a folder has one content hash over all its files. Until now that meant *all*: opening the folder in Finder wrote a `.DS_Store`, and the hash in `index.json` changed although nothing in the model had. Four kinds of file that operating systems create by themselves are now left out: `.DS_Store`, `Thumbs.db`, `desktop.ini`, and any file whose name starts with `._`. They are also left out of a directory model's `files` in the index and of the Files table on its page.

Every other file still counts, hidden or not. Skipping every dotfile would have been simpler to say and wrong: a Zarr dataset keeps its real metadata in `.zarray` and `.zattrs`. A `path` that names a single file is unaffected, whatever the file is called.

The index and its hashes have not been in a release, so no stored hash changes meaning. The rule is in {design}`index-schema`, with a shell command that reproduces it.

### Added — dependencies: `[dependencies]`

A pipeline can now say which other pipelines it reads from, and where each one is:

```toml
[dependencies]
"ftsfr/fed_yield_curve" = { path = "../fed_yield_curve" }
"ftsfr/crsp_compustat"  = { git = "https://gitlab.example.org/ftsfr/crsp_compustat", rev = "a1b2c3d" }
```

Until now a pipeline could *state* that a model was trained on another pipeline's dataframe, and nothing knew where that pipeline was. So nothing could be checked unless both happened to sit in one catalog. The key is the name this pipeline uses for the other one, and the value is where to find it. Keeping the two apart means a repository can move and only one line changes: code, lineage and the index keep saying `ftsfr/fed_yield_curve`.

What declaring a dependency does today:

- **`chartbook check` says whether it can be found.** A `path` that is not there, has no `chartbook.toml`, is a catalog, or is the pipeline's own directory is reported, naming the entry. So is a model whose `trained_on` names a dataframe the other pipeline does not declare, which until now was caught only inside a catalog.
- **`index.json` lists them**, as `dependencies` in the pipeline's record. A model's training data in another pipeline is written by the dependency's name, so `fed_yield_curve:treasury_rates` in a manifest becomes `ftsfr/fed_yield_curve:treasury_rates` in the index. In a catalog, a dependency that is one of the catalog's own pipelines is written by the catalog's ID for it, so the entry matches a record in the same file.
- **A `trained_on` that names a pipeline not in `[dependencies]` does not load**, and the error shows the line to add. A manifest that named another pipeline's dataframe on trust, which `[models]` first allowed, needs that one line.

Declaring is the first half. Pinning what is declared, and reading the pinned copy, are the two entries above this one. A `git` dependency is fetched when it is pinned; `check` looks at it where it has been fetched, and never uses the network itself. `data.load(pipeline=…, dataframe=…)` still looks in a catalog and does not read this table (the store first, since; see "`data.load` before a pin" above).

A `[dependencies]` table used to be ignored. One that is malformed now stops the manifest from loading, with a message naming the entry, and a catalog that has one is refused: a catalog reads from no pipeline. This is the first of five parts of step 3 in {design}`overview`; the design is {design}`asset-graph`.

### Added — models: `[models]` and `chartbook.models`

A pipeline can now declare a trained model, the way it declares a dataframe or a chart:

```toml
[models.rate_forecaster]
name = "Rate Forecaster"
path = "./_models/rate_forecaster.joblib"
trained_on = ["treasury_rates"]
metrics_path = "./_output/rate_forecaster_metrics.json"
docs_path = "./docs_src/models/rate_forecaster.md"
```

A model is a file, or a directory of files, that the pipeline's own code produces. Six months after training one, the questions that matter are where it is, what data it was trained on, and how good it is. Declaring it puts the answers in one place. ChartBook records them and never looks inside the file: it does not load, run or serve a model, and it imports no machine-learning library. It is a registry of the models a pipeline chooses to keep, not a tracker of training runs.

What a declared model gets:

- **An address**, `model/rate_forecaster`, in the same grammar as every other asset. `chartbook path model/rate_forecaster` prints its path; `chartbook.models.path("rate_forecaster")` returns it in Python, for training code that writes the model and for anything that reads it. `chartbook.models` answers for models only, as `chartbook.data` does for dataframes.
- **A page** with its write-up, a table of its scores, links to the dataframes it was trained on, and its files if it is a directory. A pipeline's front page lists its models; a catalog gets a Models page when some pipeline declares one.
- **A record in `index.json`**, with a content hash (for a directory, one hash over all its files, and each file listed), its scores, and the dataframes it was trained on as `inputs`.
- **`chartbook check`** reports a missing model, metrics file or write-up; a metrics file that is not a flat JSON object; and, by default, a model with no `name`, `description`, `trained_on` or write-up. `--skip-outputs` leaves out the model and its metrics. A catalog sets its own list with `[policy.required] models = […]`, in which `docs` means a write-up given either way.

**Training data may be in another pipeline.** `trained_on = ["ftsfr/fed_yield_curve:treasury_rates"]` names a dataframe of a pipeline that `[dependencies]` declares. It is recorded in the index, listed on the model's page, linked to the dataframe's page when both pipelines are in one catalog, and checked against what the other pipeline declares. Once it is pinned, the model's record also says which bytes it is pinned at. See the entries on dependencies, pinning and references above.

Scores go in a small JSON file that the training code writes (`{"rmse": 0.21, "n_train": 5120}`), not in `chartbook.toml`, because they change with every retraining.

The `yield_curve` example now trains a small model end to end. Not built yet, and refused as "not yet supported": versions and labels (`model/x@v3`, `@champion`), and one file inside a directory model (`model/x#weights.pt`). The design is {design}`models`.

### Added — the index: `index.json`

Every build now writes one more file beside the HTML, `docs/index.json`: a description of everything the site contains, as a flat list of self-describing records. There is one record for each pipeline, dataframe, chart, notebook and note, and one for each column of each dataframe. Until now the only machine-readable description of a ChartBook project was its `chartbook.toml` files, which say what should exist; the index says what a build found. It is the first piece of the {design}`asset graph <asset-graph>`, and the file that later pieces read and write.

Each asset record has a fully qualified ID in the same grammar as `chartbook path` (`scope/pipeline:name`, `scope/pipeline:chart/name`), the same address as named fields (`ref`), a `content_hash` of its file, and every field its manifest entry declares. A dataframe record also has its columns and row count, read from the parquet footer without loading data, and a chart record names the dataframe it was made from in `inputs`. A dataframe stored as many files has one hash that covers all of them, computed in a way that can be reproduced with `sha256sum`.

The published file holds no path from the machine that built it. A fuller copy with absolute paths is written to the build directory (`_docs/index.json`). The same index is available from Python as `chartbook.index.build_index(manifest)`. An incremental build remembers file hashes and reads only the files that changed.

The format is specified in {design}`index-schema`, and a JSON Schema for each kind of record ships in the package under `chartbook/schemas/` and is published with this documentation. Nothing reads the index yet: the site is still rendered from the manifests.

### Added — `[dataframes.<id>.series.<key>]`: documenting a column

A column of a dataframe can now be given a name, units, a frequency and a write-up of its own:

```toml
[dataframes.treasury_rates.series.dgs10]
name = "10-Year Treasury Constant Maturity"
column = "DGS10"
units = "Percent"
```

The key is the series' address inside the dataframe (`treasury_rates#dgs10`). The index lists every column as a series whether or not it has a table; a table documents one, and gives an address to a column whose own name could not be one (`10Y 2Y Spread`).

The recommendation that goes with this: give columns code-friendly, SQL-compatible names (`spread_10y_2y`: letters, digits and underscores, starting with a letter), and put the name people read ("10Y-2Y Spread") in the series table. The `yield_curve` example's term premium dataframe now does exactly that; its columns used to be `10Y 2Y Spread` and the like. The loader rejects a malformed table, an illegal key, and two series that name one column. `chartbook check` reports a series `docs_path` that points at no file. Series are not shown on pages yet, and a series address does not resolve yet.

### Fixed

- A `[policy]` table in a *pipeline's* `chartbook.toml` crashed `chartbook docs` (then called `chartbook build`) and `chartbook check` with `KeyError`. It is now read the way a catalog's is, and says what that pipeline holds itself to when it is built or checked alone; inside a catalog, the catalog's policy still decides. A `strict` policy's message no longer says "Catalog policy" when the policy is a pipeline's.
- Two example dataframes declared `date_col = "date"` when their date columns are `DATE` and `Date`. The page generator swallowed the mismatch, and their pages showed `None` for "Data available up to". The manifests now name the columns, and building the index warns when a `date_col` names no column. That warning then found a second problem: the FRED example's live download left its date index unnamed, so the column existed only in the test suite's stand-in data. The pull script now names it.

### Earlier in this release: prepared as 0.2.0 on 2026-10-12, and not published

Tools around the manifest: a CI gate, paths you can ask for, freshness on every page, incremental builds, and a scaffolder that can put a new project on GitHub. The breaking changes are marked as such. ChartBook is still {doc}`experimental <reference/stability>`.

#### Added — `chartbook check`, the CI gate

`chartbook check` exits nonzero when a project is broken or non-compliant, and zero when it is healthy. It reports fields the policy requires that are missing or empty, declared paths (`path`, `docs_path`, `readme`, `logo`, `favicon`) that point at no file, and dataframes whose `license_expiration` has passed or falls within `--within` days (default 30). Every finding is one line naming the `chartbook.toml`, the table and the field.

Run in a catalog, it checks every member pipeline against the catalog's `[policy.required]`. Run in a standalone pipeline, it uses the built-in recommended-field lists; `--policy PATH` substitutes the `[policy]` table of a catalog (or of any TOML file), so a pipeline's own CI can hold it to the catalog it is published to without that catalog's other members being present. `policy.mode` still governs builds only — `check` always fails on a missing required field.

`--skip-outputs` is for CI that checks a project without building it. Data files, charts and notebooks are what a pipeline produces and are rarely in git, so on a fresh checkout they are all "missing"; with the flag they are left out, and required fields, license dates and the files that do live in the repository are still checked.

`license_expiration` is read as an ISO date. Empty, `"N/A"`, `"None"` and `"Never"` mean no expiry; any other unreadable value is reported rather than passed. Only metadata and file existence are checked — no data file is opened.

The example projects now set `repo_url` (required by the default policy), and `examples/dodo.py` runs `chartbook check` on the example catalog.

#### Added — `chartbook path`, `chartbook.assets` and `data.path()`

A build definition or a script can now ask the manifest where an asset belongs instead of repeating the path. There is one general function and one for the common case:

- `chartbook.assets.path(ref)` returns the `path` declared in the enclosing `chartbook.toml` for any asset — a dataframe, chart, notebook or note — as an absolute `Path`.
- `chartbook.data.path(name)` is the same thing for dataframes only: `assets.path(name, kind="dataframe")`.
- `chartbook path REF` prints the same answer, which is how Make, R, Stata and shell scripts reach it.

An asset is named by a *reference*. A dataframe is its key in `[dataframes]`; anything else has its kind in front: `merged_rates`, `chart/rates_over_time`, `notebook/analysis`, `note/methodology`. Each kind has its own names, so a dataframe and a chart may share one. In Python the kind may be the argument `kind="chart"` instead (`--kind chart` on the command line); it states what you expect, so it fills in a missing kind and rejects a different one. A reference can also be handled as an object, `assets.AssetRef`, which is what `assets.parse()` returns.

The manifest is found by walking up from the calling file, then from the working directory. The file need not exist, so the same call names a `dodo.py` target and the place a script writes to. A name the manifest does not declare raises `AssetNotDeclaredError` immediately, naming the table to add — or, if the name is declared as another kind of asset, saying how to refer to it — rather than surfacing later as a missing file. It is a convenience, never a requirement: a pipeline that hardcodes its paths, in any language, is unaffected.

These names are the local end of one address grammar, `[registry/][scope/]pipeline:[kind/]name[#part][@rev]`, specified in {design}`references`. All of it parses now. Only the local form resolves: another pipeline's asset, a `#part` (a column of a dataframe, a file in a model), an `@rev` and the `model` kind are refused as "reserved syntax and not yet supported".

`data.get_data_path(pipeline=, dataframe=)` keeps working and remains the way to locate another pipeline's dataframe through a catalog. It, the `path()` functions and `data.load()` share one internal resolver (`chartbook.resolve`) that returns a typed location, which is the seam table- and query-backed dataframes will later plug into; no behaviour changes.

Both example pipelines use `data.path()` and `assets.path()` for the declared targets in their `dodo.py`.

The folder of default logos inside the package moved from `chartbook/assets/` to `chartbook/branding/`, to free the name for the module.

`data.scratch()` completes the set: it returns `_data/_scratch/` inside the current pipeline, created on first use, for throwaway files that are not assets. The directory ignores itself in git, and nothing documents, publishes or depends on what is in it.

#### Changed — **breaking: data glimpses come from the manifest, not `dodo.py`**

`chartbook create-data-glimpses` no longer imports `dodo.py` and calls its task functions to find data files. It reads `chartbook.toml` and summarizes the dataframes declared there, so a project built with Snakemake, Make or plain scripts gets the same report as one built with doit — previously the command failed with `No dodo.py file found`.

What this changes for existing users:

- **Only declared dataframes are summarized.** A CSV or parquet file that appeared as a doit target but has no `[dataframes.*]` entry is no longer in the report. Declare it to include it.
- **The report is organized by dataframe.** Sections are titled by dataframe ID (`pipeline:dataframe` in a catalog) and show the declared name; the summary groups by pipeline instead of by doit task.
- **Partitioned dataframes work.** A glob `path` is summarized as one dataset across its part files.
- **Catalogs work.** Run in a catalog, the report covers every member pipeline.
- New `--project-dir` option. Declared dataframes whose files are not built yet are skipped with a note.

`create_data_glimpses.parse_dodo_tasks()` and its helpers are removed.

#### Changed — registry-prefixed IDs and `chartbook push` are reserved

Two pieces of future syntax are claimed now, while claiming them costs nothing.

A pipeline ID qualified with a registry — `charthub.example/acme/rates`, `localhost:5000/acme/rates` — is now recognized and refused with `UnsupportedRegistryError` ("reserved syntax and not yet supported; use 'acme/rates' instead"), wherever an ID or pipeline reference is accepted: `[project] id`, catalog keys, `data.load(pipeline=...)`, `chartbook data`, `data.path()`. Previously it failed with a generic "Invalid pipeline id" grammar error. A registry is the first of exactly three components and looks like a host (contains `.` or `:`, or is `localhost`), which is Docker's rule. No existing ID changes meaning: a bare `name` and a `scope/name` are untouched, including a `scope` that contains a dot.

`chartbook publish` keeps its one meaning, staging a pipeline's files into a directory, and its help now says so. Sending a pipeline to a registry will be a separate verb, `chartbook push`; the command exists (hidden from `--help`) only to say it is reserved and to point at `publish`.

#### Added — `chartbook init --git` and `--github`

`chartbook init` can now leave you with a repository rather than just a directory. `--git` runs `git init` in the new project and makes an initial commit, on a branch named `main` unless your git configuration says otherwise. `--github` does that, then creates a GitHub repository for it with `gh repo create`, adds it as `origin`, and pushes — private by default, `--public` to override. Both are off by default.

`--github` uses your existing `gh` login and never prompts for one. Everything it depends on is checked before the template is rendered — `git` and `gh` on `PATH`, a git identity for the commit, `gh` logged in — so a missing piece stops the command with the fix named and nothing created. The new project's directory is identified after `cruft` returns (it is named by an answer at the prompt), not guessed. After `--github` the `origin` remote exists, so the pipeline's ID is scoped (`owner/project`) from its first build; the command prints it.

#### Added — data freshness on every asset page

Dataframe and chart pages now say how fresh they are, directly under the title, in plain relative wording: a dataframe page says "Data updated 2 days ago", and a chart page says "Chart updated 2 days ago · Data updated 2 days ago", so a chart rendered before its data was last refreshed is visible at a glance. Hovering shows the exact time. A chart's date in listings is now when the chart itself was written.

A page says only things about its own asset. When the pipeline's *code* last changed is shown once, on the pipeline's front page ("Code updated 3 weeks ago") and on a catalog's Pipelines page, and no longer in the table at the foot of every chart and dataframe page. Besides being the right place for it, this means a code edit no longer alters every page of the pipeline.

The data and chart times are file modification times: the dataframe's file (the newest part file of a partitioned dataframe) and the chart's HTML. The dataframe's time was previously computed and never rendered.

Because the site is static, the page carries the timestamp and a small bundled script (`chartbook-freshness.js`) turns it into "2 days ago" when the page is read, so the wording is never stale. With scripts off, the date is shown. The line is a template, `freshness.md`, and can be overridden like the others.

Fixed along the way: a chart backed by a partitioned (glob-path) dataframe had its data time stamped with the moment of the build.

#### Added — documentation for writing a plotting backend

A new guide, *Writing a Plotting Backend*, documents the interface a third-party plotting backend implements: the `PlottingBackend` protocol and its `BaseBackend` starting point, what each `create_*` method is handed (`ChartConfig`, `OverlayConfig` and `DualAxisConfig`, field by field), the `chartbook_plotting` entry-point group, and a complete Vega-Lite backend in one dependency-free file that ChartBook's own tests run through a real entry point.

Three things about the machinery itself were fixed or removed along the way. An entry point (or `register_backend()`) may now name a backend **class** as well as an instance; naming a class used to register something unusable. A third-party entry point that is not a backend is skipped with a warning instead of breaking the built-in ones. And two pieces of dead code are gone: the pluggy hook specifications in `PlottingHookSpec`, which nothing ever called, and `configure(default_backend=...)`, which nothing ever read. A registered backend is still reachable through `get_backend()` and not yet selectable from `plotting.line()` and friends, which always use the built-in `plotly` and `matplotlib` backends.

#### Removed — **breaking: the `[all]`, `[data]`, `[plotting]` and `[sphinx]` extras**

The four install extras that became no-op aliases in 0.1.0 are gone, after the one release of notice they were given. `pip install chartbook` has installed everything since 0.1.0 and still does; drop the bracket from any requirement that has one (`chartbook[all]>=0.0.14` → `chartbook>=0.0.14`). pip and uv both still install the package for such a requirement rather than failing — uv warns that the extra does not exist — so nothing breaks at install time, but the bracket no longer names anything. The `[dev]` extra for contributors is unchanged.

#### Added — a note on stability

{doc}`reference/stability` says plainly that ChartBook is experimental and anything can change between releases. Breaking changes are listed in this changelog with what to do about each. A real stability promise will come with 1.0.

#### Added — incremental builds and a watch mode

`chartbook build --incremental` keeps the intermediate Sphinx project in `_docs/` and makes the next build redo only what changed. **`chartbook catalog build` now does this by default** — its working files live beside the catalog in `~/.chartbook/`, not in anyone's repository — and takes `--clean` to discard them and rebuild everything. A pipeline none of whose files changed — its manifest, `src/`, `docs_src/`, README, and every data file, chart and notebook it declares, compared by modification time and size — is not regenerated. A page whose content comes out the same is left untouched, so Sphinx, whose cache is now kept, does not read it again. If no page changed, Sphinx is not run at all. Each build prints one line saying what it redid.

On a synthetic catalog of 40 pipelines and 411 pages, a clean build took about 20 seconds; an incremental build took 0.4 seconds when nothing had changed and about 5 seconds after one write-up or one data file changed. Within a pipeline, editing one chart's write-up re-renders that chart's page and the front page, not every page.

`chartbook build --watch` is the same thing in a loop: build, check the project's files once a second (`--watch-interval`), rebuild on any change, report a failed build and keep going until Ctrl-C. It is a single polling process — no server, no live reload, no new dependency. Refresh the browser to see a rebuild.

A plain `chartbook build` is unchanged: a clean build that leaves nothing behind. Adding or removing a page re-renders every page from Sphinx's cache, so navigation stays right; upgrading ChartBook, Sphinx or a theme starts over from nothing. The kept `_docs/` carries its own `.gitignore`.

Fixed along the way, because it defeated Sphinx's cache: the generated `conf.py` now sets `fontawesome_included` explicitly. The themes switched it on mid-build, which Sphinx read as a changed configuration and answered by re-reading every page on every run.

#### Changed — `repo_url` and "code updated" come from git

Two things that should never have needed filling in by hand now come from the repository.

`[project] repo_url` defaults to the repo's `origin` remote, turned into a web address: `git@github.com:acme/rates.git` becomes `https://github.com/acme/rates`. Credentials embedded in a remote (`https://user:token@…`) are always dropped, and a remote that is a path on disk gives no URL. An explicit `repo_url` still wins. One consequence: a project with a remote no longer fails `chartbook check` for a missing `repo_url`.

The "Code updated" time on a pipeline's front page (and "Date of Last Code Update") is the time of the last commit that touched `src/`, `docs_src/` or `chartbook.toml`, when those are committed and unmodified. It was the newest file modification time, which on a fresh clone is the moment of the checkout — so every site built in CI claimed its code had changed just now. With uncommitted changes, or outside a git repository, the modification time is still used. Only a docs build asks git; loading a manifest (`data.load()`, `chartbook ls`) does not.

#### Fixed

- `chartbook build --no-strict` on a single pipeline with a missing file crashed with `UnboundLocalError`. It now reports the missing files and exits cleanly; skipping only makes sense in a catalog, which has other pipelines left to build.
- Sphinx is now run as `python -m sphinx` with the interpreter that is running ChartBook. It used to run whichever `sphinx-build` came first on `PATH`, which could be a different Sphinx from a different environment.
- `project.readme` is honoured by `build` and `check`. Only `publish` read it; the others always looked for `README.md`.
- Importing `chartbook` no longer replaces `shutil.copy2`, `shutil.copystat` and `shutil.copymode` for the whole Python process. ChartBook still copies file contents without metadata, for the sake of shared drives, but does so in its own helpers.
- A pipeline site's front page listed two appendix documents that do not exist in a generated site, producing two Sphinx warnings on every build and forcing that page to be re-read on every run. The entries are gone.
- `chartbook create-data-glimpses` crashed on a numeric column with no non-null values.
- A pipeline loaded from the relative path `.` derived the name `pipeline` instead of its directory's name, because `Path(".")` has no name. The directory is now resolved first.
- `chartbook build --project-dir PATH` failed with `TemplateNotFound` unless it was run from inside the project, and `--temp-docs-src-dir` failed with any name other than the default. The pipeline's front page included a template by a path that spelled out `_docs_src/`, which only resolved when a directory of that name sat inside the project. It now asks for the template by name, as the guide already told people writing their own templates to do.

#### Removed

- `create_data_glimpses.create_xml_report()`, which nothing called.

## [0.1.1] - 2026-07-23

### Changed — `install skill` defaults to user-level

`chartbook install skill` now installs to `~/.claude/skills/chartbook/` (honoring `$CLAUDE_CONFIG_DIR`), making the skill available in every Claude Code session rather than one repo; the previous per-repo behavior moved behind `--project`. The command is now idempotent ("already up to date" when the installed files match), removes files from older skill layouts on install, and records the installing chartbook version in a `.chartbook-skill-version` stamp.

## [0.1.0] - 2026-07-22

The format-v2 release. Everything below ships together: the breaking `chartbook.toml` redesign, catalog auto-discovery, single-install packaging, Sphinx 9 support, and rebuilt documentation.

### Changed — single install, extras retired

`pip install chartbook` now installs everything: data loading, plotting, the Sphinx documentation toolchain, and the `chartbook init` scaffolder. The old `[data]`, `[plotting]`, `[sphinx]`, and `[all]` extras remain as deprecated no-op aliases — specs like `chartbook[all]` still resolve and now install the same full package — and will be removed in a future release. `pandas-datareader` is now a declared dependency, so NBER recession shading (`nber_recessions=True`) works out of the box. The `[dev]` extra (contributor tooling) is unchanged. Longer term, the package may split into `chartbook-data` / `chartbook-plot` distributions that `chartbook` depends on; `pip install chartbook` will keep meaning "you get it all".

### Changed — Sphinx support widened to 9.x

The Sphinx constraint is now `>=7.2.6,<10` (was `<9.0`), verified against Sphinx 8.2 and 9.1 across pipeline, catalog, and API-doc builds. The test suite now runs a Sphinx version matrix (7.4 and 8.2 pinned on Python 3.13, with newer majors covered by the unpinned Python matrix), so every supported Sphinx major is exercised in CI.

### Added — catalog auto-discovery (`pipelines.members`)

A catalog's `[pipelines]` table now accepts reserved keys for glob-based membership, aimed at local catalogs so new projects join without `catalog add`:

- `members = ["../my_repos/*", ...]` — path patterns (relative to the catalog) whose matched directories join under their derived scoped IDs. Globs skip non-pipeline directories and catalogs silently; literal paths that are broken, v1-format members, and duplicate derived IDs are hard errors with "To fix" suggestions.
- `disabled = ["scope/name", ...]` — switch member pipelines off by ID (unknown IDs warn with a did-you-mean); `chartbook catalog disable/enable` maintains this list for member-discovered pipelines.
- `exclude = [...]` — paths removed from matching.
- Explicit entries coexist and override members pointing at the same directory; a plain string entry value is now shorthand for `{ path = ... }`.
- `chartbook catalog add` recognizes paths already covered by a members pattern, and manifest-loading errors in `build`/`ls`/`data` commands now print as clean messages instead of tracebacks.

### Changed — **breaking: chartbook.toml format v2**

The manifest format was redesigned; v1 files are no longer supported. Run `python scripts/migrate_toml_v2.py <project>` to rewrite a v1 file. The full specification and the reasoning behind each decision are in the {design}`design doc <toml-format-v2>`.

- The `[config]`, `[site]`, and `[pipeline]` sections are consolidated into a single `[project]` table. Every field is optional with sensible defaults (`name` defaults to the directory name, `copyright` to the current year, `maintainer` to the first contributor, …). The minimal valid pipeline manifest is an empty file.
- `chartbook_format_version` is removed. Project `type` is inferred from structure (`[pipelines]` registry → catalog, otherwise pipeline); explicit `type` is allowed and contradictions are hard errors.
- Entity fields are de-prefixed across `[charts]`, `[dataframes]`, `[notebooks]`, and `[notes]` (e.g. `chart_name` → `name`, `dataframe_id` → `dataframe`, `path_to_parquet_data` → `path`, `topic_tags` → `tags`, `*_docs_str` → `docs`, `*_docs_path` → `docs_path`). Every entity's primary artifact is now `path`.
- **Scoped pipeline identity**: pipelines are canonically identified as `scope/name` (e.g. `ftsfr/crsp_treasury`), derived from the git remote and directory name. `data.load(pipeline=...)` accepts bare names (when unambiguous), scoped names, or repository URLs; ambiguous bare names error with candidates. `scope/name@rev` is reserved for future version pinning. Catalog `[pipelines]` keys are scoped IDs (quoted), with `path` replacing `path_to_pipeline`.
- **Catalog policy**: requiredness moved out of the format. A catalog may declare `[policy]` (`mode = "warn"|"strict"`) and `[policy.required]` field lists per object type; strict mode fails the catalog build on missing metadata. Defaults preserve the old diagnostics behavior.
- `build` replaces `build_commands`/`software_modules_command`: one string with shell-script semantics (multi-line values are one script).
- `site_dir` now defaults to `./docs_src/site/` when that directory exists.
- Unknown keys in `[project]` produce a warning with a did-you-mean suggestion, preventing silent field-name drift.
- Fixed: catalog builds now generate per-pipeline README pages and render every member pipeline with the catalog theme (previously only the first member used it and README pages were skipped).

### Changed — documentation overhaul

The documentation was rebuilt around user tasks for this release: a `chartbook init`-based quick start (verified end-to-end), two consolidated guides (*Documenting a Pipeline* and *Catalogs and Data Access*) replacing the per-noun user guide, and a CLI reference regenerated from the actual command surface (adding `catalog build/browse/disable/enable` and `--strict`, dropping invented environment-variable and exit-code tables). Sections documenting features that don't exist (Trino upload, `chartbook.excel`, `chartbook.spec_reader`) were removed, duplicated field references were consolidated into a single configuration reference under `reference/`, and the site now carries roughly a third of its former word count. Old page URLs under `user-guide/` moved accordingly.

## [0.0.21]

### Fixed
- `chartbook catalog build` and `chartbook catalog browse` now respect the custom catalog path set via `chartbook config`. Previously these commands always used the default `~/.chartbook/chartbook.toml` location, ignoring the `catalog.path` setting in `settings.toml`. ([#2](https://github.com/backofficedev/chartbook/issues/2))

## [0.0.20]

### Added
- New `chartbook install skill` command to install the bundled Claude Code skill into the current project. Copies skill files to `.claude/skills/chartbook/` so Claude can assist with chartbook projects. Supports `-f/--force` to overwrite without prompting. The chartbook Claude skill is now shipped with the Python package.

## [0.0.19]

### Added
- `notebook_name` is now automatically inferred from the first level-1 markdown heading (`# Title`) in the notebook when not explicitly set in `chartbook.toml`. This makes `notebook_name` optional — notebooks just need a `# Heading` cell and the title will be extracted for the TOC and sidebar.

## [0.0.18] - 2026-03-25

### Fixed
- Notebooks silently fail to appear in the sidebar and toctree when they lack a top-level markdown heading (e.g., jupytext-generated notebooks whose first cell is code). Chartbook now injects a title cell using `notebook_name` from the manifest before Sphinx rendering, and toctree entries use explicit titles so links are always generated.

## [0.0.17] - 2026-03-25

### Changed
- `chartbook catalog build` now defaults to `--no-strict` (lenient): pipelines with missing source files are skipped with warnings instead of failing the build. Use `--strict` to restore the previous behavior. `chartbook build` remains strict by default.

## [0.0.16] - 2026-03-23

### Added
- New `path_validation` module for detecting shell/platform path mismatches. Detects MINGW/Git Bash, Cygwin, and WSL environments and warns when Windows-style paths (e.g., `C:\Users\...`) are used in POSIX-like shells. Provides actionable suggestions with corrected paths (e.g., `/c/Users/...` for Git Bash, `/mnt/c/Users/...` for WSL).
- Path validation integrated into `catalog add`, `build`, `browse`, and `publish` commands, as well as TOML path resolution in `manifest.py`.

### Changed
- Renamed `validation.py` to `conf_validation.py` for clarity — it contains conf.py security validation, not general validation.
- Improved "No matching directories found" error in `catalog add` to show which paths were tried.

## [0.0.15] - 2026-03-22

### Added
- New `chartbook browse` command to open project documentation in your default browser. Works cross-platform (macOS, Windows, Linux). Accepts an optional output directory argument (default: `./docs`).

## [0.0.14] - 2026-03-22

### Added
- New `chartbook catalog browse` command to open global catalog documentation in your default browser.
- New `chartbook catalog add` CLI command for adding pipeline directories to the global catalog. Supports single paths, glob patterns (e.g., `/path/to/projects/*`), duplicate detection, and a `-y` flag to skip confirmation prompts.

### Changed
- **Breaking:** Replaced `--warn-missing` flag with `--strict` on both `chartbook build` and `chartbook catalog build`. The default behavior is now lenient: pipelines with missing source files are skipped with warnings and the build continues. Use `--strict` to restore the previous behavior of erroring on any missing file.

### Fixed
- Fixed empty Dataframes page in catalog builds. The toctree in `cb/dataframes.md` used paths prefixed with `cb/`, but since the file itself lives inside `cb/`, Sphinx resolved them as `cb/cb/dataframes/...` which didn't exist. Paths are now relative to the document location.

## [0.0.13] - 2026-03-11

### Fixed
- Charts silently fail to appear in the Chart List when TOML field values (e.g. `data_sources`, `topic_tags`) contain YAML-special characters like colons, brackets, or ampersands. YAML frontmatter values in chart templates are now quoted and escaped, and a post-generation validation step raises a clear error if frontmatter is malformed.

## [0.0.12] - 2026-03-09

### Added
- New `site_dir` option in `[pipeline]` for adding custom markdown pages alongside auto-generated documentation. Supports `index_toc.md` for explicit toctree control or auto-discovery of `.md` files. Site pages are copied to the docs root alongside the `cb/` directory.
- New "Build Pipeline Internals" user guide page documenting the two-stage build process, intermediate file inspection, template customization, and debugging tips.

### Changed
- All auto-generated content (charts, dataframes, pipelines, notebooks, diagnostics) is now placed under a `cb/` subdirectory in the built docs. This separates generated content from custom site pages and prevents naming conflicts. Relative links and template paths updated accordingly.
- `dodo.py` test tasks now produce JUnit XML reports, track file dependencies for incremental runs, and fail explicitly on test failures or errors.

## [0.0.11] - 2026-03-02

### Fixed
- `date_col` is now optional in `chartbook.toml` dataframe definitions. Previously, omitting `date_col` caused a `KeyError` crash during `chartbook build`. When not specified, date range fields display "N/A" in the generated docs.

## [0.0.10] - 2026-02-22

### Added
- Glob pattern support in `path_to_parquet_data` for hive-style partitioned parquet datasets. Use patterns like `_data/hive_dataset/**/*.parquet` in `chartbook.toml`. Polars `scan_parquet` handles these natively with automatic hive partitioning.
- New `format="polars_eager"` option for `data.load()` to explicitly request an eager Polars DataFrame.

### Changed
- **Breaking**: Default `data.load()` format changed from `"pandas"` to `"polars"`. The default now returns a Polars LazyFrame. Pass `format="pandas"` to restore the previous behavior.
- **Breaking**: `format="polars"` now returns a Polars LazyFrame instead of an eager DataFrame. Use `format="polars_eager"` for the previous eager loading behavior.
- `format="polars-lazyframe"` is now deprecated. Use `format="polars"` instead (which now returns a LazyFrame by default).

## [0.0.9] - 2026-02-19

### Added
- New `chartbook init` CLI command to scaffold a new chartbook project from the [cookiecutter template](https://github.com/backofficedev/cookiecutter_chartbook). Wraps `cruft create` so projects can later pull upstream template updates. Requires `pip install "chartbook[all]"` (adds `cruft` dependency).

## [0.0.8] - 2026-02-17

### Added
- New `--strip-mathjax2/--no-strip-mathjax2` CLI flag for `chartbook build` (enabled by default). Automatically strips Plotly's MathJax 2 script tags from notebook cell outputs during the build, preventing them from conflicting with Sphinx's MathJax 3 and crashing LaTeX math rendering in the generated HTML.

## [0.0.7] - 2026-02-02

### Changed
- Configuration fields in `chartbook.toml` are now more forgiving with sensible defaults:
  - `logo_path` and `favicon_path` are now optional; missing values use default assets
  - `chartbook_format_version` defaults to current version instead of failing validation
  - `copyright` auto-generates current year when the key is missing (explicit empty string `""` still respected)
  - `charts`, `dataframes`, and `notebooks` sections are now optional (default to empty)
- Minimal `chartbook.toml` now only requires `[config]` section with `type = "pipeline"`

## [0.0.6] - 2026-02-01

### Added
- `data.get_docs(pipeline, dataframe)` returns the documentation content for a dataframe as a string (works with both `dataframe_docs_path` and `dataframe_docs_str` modes)
- `data.get_docs_path(pipeline, dataframe)` returns the path to the documentation source file (`.md` file for path mode, `chartbook.toml` for inline mode)
- New `chartbook ls` CLI command to list catalog objects:
  - `chartbook ls` lists all pipelines, dataframes, and charts in a tree format
  - `chartbook ls pipelines` lists pipelines only
  - `chartbook ls dataframes` lists all dataframes across pipelines
  - `chartbook ls charts` lists all charts across pipelines
  - Supports `--catalog` option to override the default catalog
- New `chartbook data` CLI command group for data operations:
  - `chartbook data get-path --pipeline <id> --dataframe <id>` prints the parquet file path
  - `chartbook data get-docs --pipeline <id> --dataframe <id>` prints the documentation content
  - `chartbook data get-docs-path --pipeline <id> --dataframe <id>` prints the documentation source path
  - All commands support `--catalog` option to override the default catalog

### Changed
- `data.get_path()` renamed to `data.get_data_path()` for clarity
- Data download links (Parquet/Excel) are now disabled by default in generated documentation. Set `enable_data_download = true` in the `[site]` section of `chartbook.toml` to enable them.

### Fixed
- Fixed "Linked Charts" not rendering correctly in dataframe documentation pages. The linked charts are now displayed as a bulleted list below the metadata table instead of inside a table cell.
- Extended full-width page layout to dataframe, pipeline, and diagnostics pages (previously only chart pages had full-width styling).
- Fixed Git Repo URL in pipeline manifest displaying a broken icon (box character) by converting it to a proper markdown link.

## [0.0.5] - 2026-01-26

### Added
- Catalog-aware data loading: `data.load(pipeline="yield_curve", dataframe="repo_public")` loads dataframes from registered pipelines in a catalog
- `data.get_path()` returns the resolved parquet path for a pipeline's dataframe
- `polars-lazyframe` format option for `data.load()` (returns `pl.scan_parquet`)
- New `chartbook config` CLI command to set the default catalog path in `~/.chartbook/settings.toml`
- New `chartbook.config` module for reading/writing global settings
- `CatalogNotConfiguredError` exception with actionable message when no catalog is configured

### Changed
- `data.load()` and `data.get_path()` now use `pipeline` and `dataframe` parameters (replaces `pipeline_id`, `dataframe_id`, `base_dir`)
- `tomli` and `tomli_w` moved from the `[data]` optional dependency group to base dependencies

## [0.0.4] - 2026-01-22

### Added
- New `--warn-missing` CLI flag for `chartbook build` to warn instead of error when source files are missing.

### Fixed
- Fixed notebook rendering in Sphinx documentation where notebooks were not appearing in the generated docs. The `notebook_list` was incorrectly using dictionary keys instead of the actual notebook paths, resulting in toctree entries missing the `.ipynb` extension.
- Build process now validates that all source files (notebooks, charts, dataframes) specified in `chartbook.toml` exist before starting the build. Missing files now produce a clear error message with the file path and the `chartbook.toml` entry that references it. Use `--warn-missing` to continue with warnings instead.

### Changed
- Standardized all docstrings across the codebase to use Sphinx-style format with `:param`, `:type`, `:returns`, and `:rtype` tags for improved API documentation rendering

## [0.0.3] - 2026-01-16

### Added
- New `chartbook.env` module (renamed from `chartbook.settings`) for project path management
  - `get_project_root()` function with configurable `start`, `markers`, `max_levels`, and `use_cache` parameters
  - `get_os_type()` function for cross-platform scripts (returns "nix", "windows", or "unknown")
  - `get()` function (renamed from `config()`) for reading environment variables and `.env` files
  - `clear_cache()` function to reset cached project root lookups
  - `ProjectRootNotFoundError` exception with helpful error messages
  - Backwards compatibility alias: `config = get`

## [0.0.2] - 2026-01-03

### Added
- New `chartbook.plotting` submodule for creating charts directly from DataFrames
  - Simple, consistent API for common chart types: `line()`, `bar()`, `scatter()`, `pie()`, and `area()`
  - `dual()` function for dual-axis charts combining different chart types on left and right y-axes
  - Built-in support for chart overlays: NBER recession shading, horizontal/vertical reference lines, shaded regions, confidence bands, and regression lines
  - `ChartResult` object with `.show()` for inline display and `.save(chart_id)` for multi-format export (HTML, PNG, SVG)
  - Global configuration via `configure()` for default output directory, backends, NBER recessions, and styling
  - `set_style()` for applying matplotlib styles, including a bundled "chartbook" style
  - Support for both Plotly (interactive) and Matplotlib backends
  - Rich annotation support: titles, captions, notes, and source attribution


### Added
- Initial release