# Catalogs and Data Access

A catalog is a view of its stores. It shows every pipeline with a snapshot in any of them, and every published version, without reading a working repository. A pipeline enters the catalog when its owner runs `chartbook snapshot`.

## The catalog manifest

A catalog's file is `catalog.toml`. A pipeline's file remains `chartbook.toml`.

```toml
[project]
name = "Team Analytics Catalog"

[stores.mine]
url = "~/data/chartbook"

[stores.collaboration]
url = "~/shared/project-data"
pipelines = ["acme/rates"]

[stores.public]
url = "/shared/public-data/chartbook"
read_only = true

[pipelines."acme/retired"]
disabled = true
```

Store locations can be folders, `file://` URLs, or schemes supplied by a store plugin. A store in an S3 bucket is not available: a command that meets one stops, and `chartbook store remove NAME` takes it out of the catalog. Relative folders are relative to the catalog file; `chartbook store add` reads a relative folder typed on its command line from the working directory, and writes it absolute. Platform-specific locations use `{ unix = "…", windows = "…" }`. Store names are single ID components. Two names for the same location are rejected.

The first store that is not `read_only` is the default. New snapshots go there unless a store's `pipelines` list routes the pipeline elsewhere. Listing a pipeline in several stores writes it to all of them, with verified copies. `chartbook snapshot --store NAME` overrides routing once; repeat the option for several destinations. At a terminal, the first snapshot asks where to route an unassigned pipeline if several writable stores exist. In batch mode the default applies. Where the default cannot be written and is not marked `read_only`, a snapshot stops, before the build with `run --snapshot`, and names the two ways on: `chartbook snapshot --store OTHER`, or `read_only = true` in the catalog if that store is only for reading. Read-only stores are never written; `--store` or `pipelines` naming one is refused. So one project may be in two stores, one that somebody shared and one of the user's own: reads take the newest of both, and snapshots go to the user's. Where every store is read-only, a snapshot asks at a terminal whether to open one of the user's own; elsewhere it stops with the command to type (`chartbook store add default ~/.chartbook/store`). `chartbook ls stores` shows where snapshots go: the one store that takes them, or, where several can be written, the pipelines that go to each. With `--json`, `routed` has those pipelines, and `takes_new_snapshots` is true of each store that a pipeline in no list may go to: where it is true of several, a terminal is asked, and batch mode takes the first. `chartbook store add` says it too.

A store whose named folder is missing cannot be reached: reads warn and continue with the remaining stores, and writes fail. `chartbook lock inputs --update` does not move a pin back to an older snapshot for it: where the pinned snapshot is in none of the stores it could read, it leaves the pin, names the store and exits 1. The default store's folder may be created on first use if the catalog lists that store first, or if it is `~/.chartbook/store`. Listed after a read-only store, any other missing folder cannot be reached: make it first if the store is new. Where it is missing and is no store yet to be made (this machine has seen the store there, the catalog routes a pipeline to it, or its parent folder is missing too), it is away as any other: `lock inputs --update` and `store move` say so, and no lockfile note is written into it. Where this machine has seen the store there, nothing makes its folder anew: a snapshot or a move into it is refused, saying to mount it, or to make the folder to start the store again.

## The machine's catalog

The machine uses `[catalog] path` in `~/.chartbook/settings.toml`, or `~/.chartbook/catalog.toml`. By default a store and a catalog are one unit: the first command that needs the catalog (`chartbook ls`, `get-docs`, `catalog build`, `catalog open`, a snapshot) makes `~/.chartbook/catalog.toml` over the machine's store, asking at a terminal (`[Y/n]`, Enter says yes) and saying so on stderr where nothing can ask. `chartbook catalog init` makes it ahead of time, with no questions (`--title`). A catalog that `[catalog] path` names and that is not there (a drive not mounted) stops whatever needs the stores it lists; what a lockfile pins is still read.

```console
chartbook store add collaborator /path/to/shared/store --read-only
chartbook store info
chartbook catalog build
chartbook catalog open
```

`store add` lists the pipelines it discovers and preserves catalog comments. `store remove NAME` removes the definition and leaves the files untouched. `store move ID --to NAME --dry-run` previews a move; without the dry run it verifies the destination, copies retention notes, removes source snapshots, and changes future routing. A store that someone else owns, or that is read-only, is left as it is, and the move says how many snapshots stay there (`left_in` with `--json`); where only such a store has the pipeline, the move is refused, in a dry run too (`chartbook store own NAME` first, if it is yours now). `--keep` retains the sources, and copies someone else's snapshots only where no other store of yours has the pipeline; `--no-route` retains the routing. While another store of the catalog cannot be reached, which may hold snapshots of the pipeline, a move is refused, in a dry run too: it names the store, and moves and reroutes nothing. So is one where a snapshot of the pipeline cannot be read, or has files and no record yet, as while a sync is still bringing it. Where the newest snapshot's record cannot be read, `lock inputs`, a first read and `restore` stop too, and take no older one: wait for the sync, and ask the person before you remove anything.

`chartbook store gc` removes nothing for good at once: what it removes goes to the store's trash (`_chartbook/trash/`, which nothing reads) for 30 days, the first gc after that removes it for good, and `chartbook store gc --undo` puts the last gc back, in every store it moved from. A gc changes only the stores you own (`chartbook store own NAME`), and counts the notes in all of them.

With no configured stores, `[store] url` in settings remains the fallback, then `~/.chartbook/store`. `CHARTBOOK_STORE` isolates a process to exactly one store, including tests and CI.

## Reading data

Pins and updates choose the newest snapshot across all configured stores, within the selected repository. An existing pin stays in that repository. If two repositories claim an ID, declare `repository = "https://github.com/acme/rates"`, or, for a repository with no remote, the `first_commit = "…"` line the message prints. The lockfile records snapshot identity and hashes, never a machine's store path.

```python
from chartbook import data

frame = data.load(pipeline="acme/rates", dataframe="rates")
```

Outside a consumer pipeline, this reads the catalog's newest snapshot. Inside a consumer pipeline, declared dependencies read their pins. There is no implicit working-folder fallback. While fixing two pipelines together, use `chartbook link acme/rates ../rates`; delete `chartbook.links.toml` to restore pinned reads. A snapshot refuses while that file exists, and of a build that ran while it did (once it is deleted, delete what that build made and run the build again); CI and frozen runs ignore it.

## Catalog pages

The catalog's pipeline and asset pages are hubs over snapshot versions. A version's own site is rendered from its stored documents and built files in a sandbox; notebooks are never executed again. Asset hubs compare consecutive indexes, including column and row changes. The Stores page shows locations, reachability, routing, and snapshot counts. Published indexes keep store names while omitting local folder locations. `chartbook ls stores` and `chartbook ls versions` expose those facts on the command line.

The catalog does not run build scripts or check working members. Use `chartbook run` and `chartbook run --check` inside a pipeline. Its own site is built with `chartbook docs build`; a task runner can make that the final step of the build script.

## Upgrading a folder catalog

Run `chartbook catalog migrate` once on each machine. It keeps an exact backup, writes `catalog.toml` with the former machine store, retains project metadata, policy, and disabled notes, and lists the working pipelines that need snapshots before they appear. It does not change store layout, snapshot hashes, or lockfiles.
