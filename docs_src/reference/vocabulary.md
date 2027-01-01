# Vocabulary

ChartBook has few words, and they are used exactly. This page is where they are defined; every
other page uses them in these senses.

## The sentence

**A manifest asks, a lockfile records what was got, a snapshot records what was made, and an
index records what a site shows.**

## The chain

A pipeline is a folder of code in git. ChartBook turns it into a site in three steps, each a
transformation of the one before:

```text
 repository ──resolve──▶ index ──write──▶ pages ──build──▶ site
 (source)               (the facts)       (text for a tool)   (HTML)
```

| Word | What it is | Who makes it |
|---|---|---|
| **repository** | A pipeline's folder in git: its manifest, its code, its write-ups and the data it builds. For a catalog, several of these. The **source**: when anything disagrees with the repository, the repository is right | People |
| **index** | One JSON file, `index.json`, describing everything a site contains: every pipeline and asset by ID, where each is, its content hash, what it was made from and at which hashes, what pins what. The record of what was true when the build ran | `chartbook docs build`, which a build script usually runs last. Never `chartbook snapshot` or `chartbook lock` |
| **pages** | The files a site tool reads: Markdown for Sphinx or MkDocs. Text, never data | A **writer**: one per site tool, reading the index and the write-ups it points at |
| **site** | HTML | The site tool, by its name: the React shell by default, Sphinx when the settings say `[site] writer = "sphinx"` (`uv tool install "chartbook-cli[sphinx]"`), or MkDocs when they say `[site] writer = "mkdocs"` |

Two roles, named by what each does and not by what it produces:

- A **writer** turns the index into pages for one site tool. ChartBook's writers are its own:
  `chartbook.writers.sphinx`, `chartbook.writers.mkdocs` and `chartbook.writers.react`, reading the same index.
  `[site] writer` in the user's or the organization's settings chooses one, for every site they build;
  `react` is the default; `sphinx` needs `uv tool install "chartbook-cli[sphinx]"`.
- A **site tool** turns pages into a site: Sphinx or MkDocs. ChartBook writes neither and calls
  each by its name.

## The four documents

Four files, one record format. Each answers a different question, and none is another in
disguise.

:::{div} cb-diagram
```{image} ../_static/diagrams/documents-light.svg
:alt: The manifest, the lockfile, the snapshot and the index: what each records, who writes it, where it lives
:class: only-light cb-wide
```

```{image} ../_static/diagrams/documents-tall-light.svg
:alt: The manifest, the lockfile, the snapshot and the index: what each records, who writes it, where it lives
:class: only-light cb-tall
```

```{image} ../_static/diagrams/documents-dark.svg
:alt: The manifest, the lockfile, the snapshot and the index: what each records, who writes it, where it lives
:class: only-dark cb-wide
```

```{image} ../_static/diagrams/documents-tall-dark.svg
:alt: The manifest, the lockfile, the snapshot and the index: what each records, who writes it, where it lives
:class: only-dark cb-tall
```
:::

| Document | File | Records | Written by | Where it lives |
|---|---|---|---|---|
| **manifest** | `chartbook.toml` | What a pipeline *asks*: which assets it declares, where they are, what it depends on, what its scripts are | People | In the repository, committed |
| **lockfile** | `chartbook.lock` | Two halves (`chartbook/lock/v4`): `inputs` (what was *got*: for each dependency, its pinned snapshot, commit, and asset hashes, with the hash of each pinned table's display file and preview) and `outputs` (this pipeline's own pulled/built dataframe hashes, row-period hashes, schemas, and `as_of` dates — verifiable on disk without a store) | `chartbook lock inputs`, `chartbook lock outputs` (and `chartbook run`, which locks anything unlocked) | In the repository, committed. No timestamp on purpose: a `git diff` of it means a lock moved |
| **snapshot** | `<store>/snapshots/<pipeline>/<time>_<commit>/_chartbook/snapshot.json` | What was *made*: every asset one pipeline built at one commit, with its hash, declared ready by its owner; with it, the pipeline's own index at that commit and the files a writer needs | `chartbook snapshot`, `chartbook run --snapshot` | In the store, with the bytes. Not in git, since one commit can have several |
| **index** | `index.json` beside the site | What a site *shows*: every record of every pipeline the site contains, as built now, with each dependency's pins reported | `chartbook docs build` | Beside the site, so it travels with it |

Three rules follow, and they settle arguments:

1. **The lockfile is an input to a build; the index is its output.** One cannot be the other.
   The index *reports* pins and never makes one. They share one record format, and that is the
   only merge there is.
2. **The index records facts about the build, including comparisons it made, and no
   renderings.** A fact is an ID, a location, a hash, a row count, an input, a pin, a version, a
   label, the path and hash of a write-up, or a comparison such as which of a model's inputs
   have moved since it was trained. A rendering is anything a writer makes from facts: a table of
   first rows, a "2 days ago", a link, a page. Renderings stay out, so that the index can be
   turned into pages for any tool.
3. **Write-ups are not pinned.** A snapshot records the commit it was made at, and the commit
   holds the write-ups as they were. The index records each write-up's path and hash, so a build
   can say which text it showed.

## How the snapshot and the index relate

They stay two documents, and the record format is the only thing they share. A snapshot is a
preservation act: the bytes one pipeline built at one commit, copied into the store and declared
ready. An index is a description of what a site shows, taken from whatever is in the folders
now, across many pipelines, with comparisons no one pipeline can make. Neither can be derived
from the other.

A snapshot *holds* the index of its version: the pipeline's own index at that commit, with the
write-ups and the other files a writer needs, so that the description of the data is preserved
with the data and a site can be built for any version from the store alone. A catalog reads
stores, never a pipeline's folder: it shows each pipeline as its newest snapshot records it, each
asset's page made from that snapshot's index and write-up, with no data laid out or read. It
lists every snapshot on its Versions page, and builds a site of its own, under `versions/`, for
each pipeline's newest and for any that is pinned or tagged (`chartbook catalog build
--all-versions` builds one for every snapshot). The catalog's own index has each pipeline's
record listing its snapshots, with the comparisons only a site can make
({doc}`../guide/catalogs-and-data`). The reasoning is in {design}`versioned-catalog`.

## The rest of the words

| Word | Means |
|---|---|
| **pipeline** | One project with a `chartbook.toml`: code that produces assets. Identified as `scope/name`, e.g. `ftsfr/fed_yield_curve` |
| **scope** | The organization or owner half of a pipeline's ID. Taken from the git remote's owner |
| **catalog** | A `catalog.toml` that lists stores and builds one site over all of their pipelines. It declares no assets of its own |
| **asset** | Something a pipeline declares: a dataframe, chart, notebook, note, model, table, claim or files asset |
| **kind** | Which of those eight an asset is. Written singular: `chart` |
| **dataframe** | A table of data: a file (parquet, CSV, JSON lines or Arrow IPC), a folder or a glob of files, or a table or query in a source |
| **series** | One column of a dataframe, given its own address and documentation |
| **part** | Something inside an asset, addressed with `#`. A series is a dataframe's part; a file is a model's part |
| **reference** | The address of an asset: `[registry/][scope/]pipeline:[kind/]name[#part][@rev]` |
| **local reference** | A reference with no `pipeline:` in front: "in the pipeline I am in" |
| **files asset** | A file, a folder or a glob of files that a pipeline keeps whatever is inside, declared in `[files]`: `file/name`. ChartBook does not read it, but for a short preview on its page |
| **front door** | A Python module that hands out one kind of asset: `chartbook.data` for dataframes, `chartbook.models` for models, `chartbook.files` for files assets, `chartbook.claims` and `chartbook.tables` for claims and tables, `chartbook.assets` for any kind |
| **location** | Where an asset physically is: a file, or a table or query in a source |
| **record** | One entry in the index, a lockfile or a snapshot. Each has a `kind` (`Dataframe`, `Chart`, …) and a `version` |
| **store** | A folder of snapshots, one folder per pipeline under `snapshots/`: `~/.chartbook/store`, or one a team shares (a shared or synced folder; a store in an S3 bucket is not available, and is on the roadmap). Each folder there is a complete snapshot: it holds every file of that version, and can be read or copied as it is. A snapshot kept as an increment is under `increments/`. ChartBook's own notes are under `_chartbook/`. A store that ChartBook 0.5 laid out (`pipelines/` at the top, each file kept once) is read as it is, and not written |
| **owner** | The person a store belongs to, by the email git has for them: whoever made it, or whoever typed `chartbook store own`. Only the owner's `chartbook store gc` and `chartbook store move` take anything out of it. It is a label, and changes nobody's access |
| **note** | What a store keeps about a project that reads from it: the person, the project, the day it was last used, and the snapshots it needs. `chartbook store gc` goes by the notes |
| **object** | An asset as the store holds it, named by its content hash: its files, each where the store keeps it, under their own names inside the asset |
| **dependency** | Another pipeline this one reads from, declared in `[dependencies]`: its ID, and where to find it: the store alone (`"acme/rates" = {}`), a folder (`path`) or a repository (`git`) |
| **pin** | To freeze which snapshot of a dependency a pipeline reads; also the record of it in the lockfile's `inputs` half. `chartbook lock inputs` makes pins, and asks before it moves one; `chartbook lock inputs --update` moves them without asking |
| **input lock**, **output lock** | An entry in the lockfile. An input lock says which data of another pipeline this one reads. An output lock is the fingerprint of something this pipeline makes (a dataframe, unless its entry says `lock_output`), so that another build of it can be compared |
| **review** | A record in `reviews/` of who looked at an asset and what they found, committed in git. It is of one of two kinds |
| **method** | The kind of review that says an asset is made the right way: what `chartbook.toml` declares of it, and its code where that is named. A refresh does not end it, since the method makes the numbers |
| **text** | The kind of review that says what is written is right, the typed numbers included: of a claim's sentence, a note or a file. A word or a typed number that changes ends it |
| **version** | A model's bytes as a snapshot first held them, named by the first twelve digits of their hash (more, if two would otherwise share a name); `[models.x.aliases]` gives labels such as `champion` |
| **source / backend** | A named database connection in a manifest / the engine behind it. DuckDB is the engine that is built |
| **writer** | What turns the index into pages for one site tool |
| **scratch** | `_data/_scratch/` inside a pipeline (or what `[project] scratch` names): throwaway files that are not assets |
| **complete snapshot** | A snapshot whose folder in the store holds every file of its version. The first snapshot of a pipeline is one, and so is one that `chartbook snapshot --complete` makes; `chartbook store ls` says which are; `chartbook store gc` is how to remove one |
| **complete**, **increment** | How the store keeps a snapshot. The two words are met in the store's folders, in `chartbook store ls`, in what `chartbook snapshot` and `chartbook store migrate` say, in the option `--complete`, in the help of `chartbook store export` and `chartbook store import`, in a reason `chartbook store gc` gives for keeping a snapshot, and in what `chartbook store verify` says of a file that increments keep in a complete snapshot. A lockfile never says how a snapshot is kept, and nothing that `chartbook lock`, a read or the catalog prints says it of a snapshot; the pages of a read say only where its files may sit. A complete snapshot's folder, under `snapshots/`, holds every file of its version and can be read or copied as it is. An increment's folder, under `increments/`, holds the files that one complete snapshot of its pipeline does not have; the rest of its files are read from that one's folder, which its `_chartbook/INCREMENT.txt` names. `chartbook snapshot` decides which to make: a snapshot is kept as an increment until the increments since the last complete one, with this one, add up to the size of a complete one. A pin, a read and the catalog take either as the snapshot it is |

Three different things are called "kind", and they do not mix: an **asset kind**, lowercase, in
a reference (`chart`); a **record kind**, capitalized, in the index (`Chart`, plus the non-asset
records `Catalog`, `Pipeline`, `Series`, `Review`); and a **location kind**, inside a record's `location`
(`file`, `table`, `query`).
