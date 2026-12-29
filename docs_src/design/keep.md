# Design: keeping costly outputs

```{note}
Decided with the maintainer on 2026-10-18, before 0.2.0. It says how a pipeline marks an output that
cost real money or compute to make, what the store then keeps for it, how the bytes come back to disk,
and what a build does when they are not there. Built with this page, 2026-10-18: `keep = true`, the
gc rule, `chartbook restore`, and the stop in `chartbook run` with `--remake`.
```

## The problem

A pipeline's outputs are not all alike. Most are cheap to make again: a chart, a notebook, a table
joined from two others. Some are not. The output of a paid API run over a large corpus, OpenAI's
batch API over every filing of a decade, costs money each time. A trained model, a PyTorch network
or a fine-tuned language model, costs GPU hours, and its exact weights never come back bit for bit.
A pull from a vendor with a daily quota or hours-long queries, Bloomberg or WRDS, costs a day. A
scrape of a page that has since changed, or a point-in-time vintage of a series that is revised,
cannot be made again at all. And data a person made by hand, labels or a curated list, costs
someone's week.

The store treats them all alike. A snapshot is kept or removed whole, by the rules `store gc` has
({doc}`versioned-catalog`): pinned, newest, labelled, tagged, or made in the last seven days. (Since
0.6.0 what gc removes waits 30 days in the store's trash, and `chartbook store gc --undo` puts a
run back: a mistake of gc's is undone. That is no keeping: the trash is emptied after its days.) So the
costly file lives only as long as some snapshot that happens to hold it, and a week of ordinary work
lets every earlier version of it go. And a folder that loses the file, by a clean or a fresh clone,
has a build tool that sees a target missing and makes it again, at the price.

Two things are wanted, then: a store that never lets the costly bytes go, and a cheap way to put
them back on disk, so that the build does not remake them.

## What you say

One key, on the asset, in the manifest:

```toml
[dataframes.embeddings]
path = "./_data/embeddings.parquet"
keep = true

[models.forecaster]
path = "./_models/forecaster.pt"
keep = true
```

`keep = true` goes on an asset of any kind. It takes `true`, or is left out; anything else is an error naming the entry. It means:
**every version of this asset's bytes is kept in the store.**

The mark is in the manifest, not in the store, because the author knows what their outputs cost and
the store does not; because it belongs beside `path` and `description`, versioned with the code; and
because it travels with the snapshot, so that in a store a team shares its owner's `gc` honours it.
*Decided 2026-10-18.*

## What the store keeps

`chartbook snapshot` writes the mark into the asset's record (`keep: true`). `store gc` then keeps,
**for each distinct version of a marked asset, the newest snapshot that holds it.** That is the rule
a model label already has ("a label points at a version in it"), with one holder per version: a
marked asset is a model whose every version is labelled. The snapshot stays whole, so each kept version
keeps its commit, its date, its data dictionary and its page in the catalog, and `chartbook restore`
has a record to read.

A structured table (`[tables.*]` with data) is versioned by its data. Each version of its data keeps
its newest snapshot, and with it the display file and preview drawn from that version, so the
drawing of every kept version survives. A display redrawn over the same data (a PDF's creation date,
an HTML file's random ids) is no version of its own: five builds that redraw it over unchanged data
keep one snapshot, not five (*decided 2026-12-12*).

"Every version" was chosen over "the newest only" (*decided 2026-10-18*). What it costs is bounded by
how many times the costly thing was in fact made, which is what was paid for; a version made twice
to the same bytes is one object, by content hash. The newest alone would lose the point: a bad
regeneration could not be undone, and the run before it cost as much.

Which assets are marked is read as labels are: from the pipeline's manifest in the folder the
snapshots were made from, and, where no folder is known (another machine's snapshots, a checkout
thrown away), from the newest snapshot's records. So the current intent governs, and taking `keep`
out of the manifest and running `chartbook snapshot` releases the old versions at the next `gc`. No
flag lifts a mark; the manifest does.

An entry that is renamed, or taken out of the manifest, releases nothing: the last snapshot that has
the asset says whether it was marked. A rename says nothing of whether what the old name cost may go
(*2026-12-27; before that, a rename let every earlier version go*). To let them go, put the entry back
without `keep`, make a snapshot (`chartbook snapshot --as-is`, since nothing builds it any more), and take it
out again.

Nor does the newest snapshot release what another branch marks. A snapshot with the mark holds the versions while a
branch, here or on a remote, has its commit and the newest snapshot's history does not (*2026-12-28; before, a snapshot
of `main` let go the versions of a branch that was not merged yet*). A later snapshot of that branch without the mark
releases them, and so does a merge, after which the newest snapshot speaks. After a squash merge the branch left behind
holds them until it is deleted; `--verbose` names it. This is asked of git in the folders the snapshots were made from.
Where git there lacks the newest snapshot's commit, every branch with the mark counts. Where none of the folders is on this
machine, and once the branch is deleted, the newest snapshot alone speaks. A branch that was rebased, or whose commit was
amended, has the commit of its snapshot no more: then the `chartbook.toml` at the end of each branch that the newest
snapshot's history does not have is read, and one that has the mark holds the versions (*2026-12-28; before, a rebase let
them go as a deleted branch does, until the branch's next snapshot*).

Nor does it release what a branch in its own history marks. An experiment that comes after `main` takes the mark out and
makes the newest snapshot: `main` took nothing out, and its versions went. So the `chartbook.toml` at the end of every
branch, here or on a remote, is read for an asset that a snapshot marked and that nothing above marks now, and a branch
that has the mark holds the versions of the snapshots made at its own commits, while it is there (*2026-12-29*). Only
those: what was built after the mark was taken out is no version that the branch paid for. This changes one case. A
branch that was merged and left behind, with the mark at its end, used to hold nothing once `main` took the mark out;
it now holds its own versions until it is deleted, as it did after a squash merge. `--verbose` names it. To let the
versions go, take the mark out on each branch that has it, or delete the branch. On a machine with no clone of the
repository this cannot be asked, and the newest snapshot alone speaks there, as above: a store's owner who has no clone
lets `main`'s versions go once an experiment without the mark has the newest snapshot. *Open, for the maintainer.*

`--aggressive` does not touch it. Aggressive means *names* keep nothing: tags, branches, labels. A
keep mark is not a name; it is a cost. `--aggressive --keep-days 0` leaves pins, the newest of each
pipeline, and every kept version.

`gc --verbose` shows the bill, one line per marked asset under its "Kept" lines, in a dry run too:

```text
  `keep = true` keeps 3 versions of acme/docs:embeddings in default, 4.2 GB
```

## Getting the bytes back

```console
chartbook restore                        # every kept asset that is not on disk
chartbook restore dataframe/embeddings   # one asset, kept or not
chartbook restore model/forecaster
```

`chartbook restore` copies an asset from a snapshot of the pipeline to the path the manifest
declares, and says which commit and date it came from. Of an asset that `chartbook.lock` locks it
takes the newest version that passes the lock and is whole in the store, and says so where it went
past a newer one. Of any other, and where none passes, it takes the newest version of this commit, else of this
branch. A commit of this branch that was amended or rebased since counts as this branch's, and that is
said; one that a `git reset` took off does not, since that is how an experiment is moved to another branch or thrown
away. Also said is a newer version of a commit that is not this branch's: another branch's, or one no branch has now. Only where this branch has none is another
branch's put back (*2026-12-27; it was the newest of all, so a side branch's model came back on `main` and was
snapshotted there*).

Git's log of a branch tells of a rebase only in the clone where it was typed, and for a while. So a snapshot of a
commit that this branch never had counts as this branch's too where its work is here: all that the commit changed in
the pipeline's folder, since it parted from this branch, is as it left it. That is so in a colleague's clone after a
rebase, after the branch was squashed into this one, and after a cherry-pick, and not of a branch that is not merged
(*2026-12-28; before, `chartbook restore` in a colleague's clone put back the version of the branch that this one was
rebased on*). It is the question asked of a file on disk after a switch of branches, below. Only the newest ten such
commits are asked about, and only commits the clone has: a clone made after the rebase lacks the old commit, finds no
snapshot of it, and gets the version of the branch below, with nothing said. A snapshot of the branch made after the
rebase puts that right.

Of this branch's versions the one made last is the newest, but for one case. A branch trains a model, the branch it
came from trains another later, and the first is rebased on the second: the one made last is then not the one this
branch's code makes. Where both commits changed a file since they parted, each to another content, and those files now
have the content the rebased commit left, its version is put back, and the later one is said. Where they changed no
file in common, the one made last stays the newest: nothing tells which the code makes.
It never writes over a file that is there: an asset on disk is left alone and said. An asset arrives
whole or not at all: a file is copied beside its path under a name of that restore's own
(`.cb-restoring-<machine>-<process>-<twelve hex digits at random>`) and put in place once all of it is there, a
folder's or a glob's files together, so a restore that is interrupted leaves no part of an asset
for the next build or snapshot to take for the whole. What is so named is never part of an asset
and never a change in the pipeline's folder, a folder of that name and what is in it included. Two
restores at once each write under their own names; the step that puts a file in place never
replaces one that is there, so the first to finish puts it there and the other is told it is on
disk. What a restore that was killed left is removed by the next restore on that machine once no
process has its number; what may still be being written (a process of that number is running, or
another machine wrote it in a folder two machines share) is left alone, and said. A folder, or a
glob's folder, that holds such a name is not the whole asset, since a restore killed (SIGKILL, the
power) as it put the files in place one after another left only some: the next restore puts the
rest back, and until then `run`, `run --check` and `snapshot` take the asset for one not on disk
and say a restore was cut short. Ctrl-C, SIGTERM and SIGHUP wait while the files are put in place.
It is the mirror
of `chartbook snapshot`, which copies the folder into the store. A table or query dataframe has no
file to put back, and is said so. With no argument it restores the kept assets that are missing;
with arguments, those assets, marked or not, since any asset a snapshot holds can be put back.

Whether the build then skips the step is the build tool's rule, and ChartBook does not try to know
it. doit skips a task whose targets exist and whose inputs it has seen before; on a fresh clone it
has seen nothing and runs the task anyway. The guide gives the recipe for a costly task: targets,
`uptodate: [True]` and no `file_dep`, so that it runs only when its file is missing.

A renamed asset is in no snapshot of its branch by its new name until the next one. It is taken for the one of its kind that the
manifest declares no more and that has its path, or the bytes `chartbook.lock` has for it, and what is printed says what
it was called (*2026-12-28; before, a clone made after a rename built the costly output again, with nothing said*). Once the
branch has a snapshot by the present name, those of that name alone count, since a different model may have had the path
for a while, in a commit that was reverted; a newer one by another name is said, and no more. That is the rule for
what is put back. Whose a file on disk is, after a switch of branches (below), is asked of every name the output had at
its path: the branch that renamed it has the other branch's versions by the old name (*2026-12-29; before, such a file
was taken for this branch's own, and its snapshot said that this branch made it*). One
whose name and path both changed, and that is not locked, cannot be told from a new one. A pipeline's snapshots are kept
by its folder in the repository, so where that folder moved, the ones made before are found by the renames git tells of
its `chartbook.toml`.

## After a switch of branches

*2026-12-28.* A kept output is made once and a build leaves the file that is there, so after `git checkout main` it is
the side branch's, and the note of the build (`chartbook run` leaves one) says that this build left it. The next snapshot
would hold it as `main`'s, and `chartbook restore` would then put that one back. So `chartbook run` says it, and
`chartbook snapshot` refuses it unless `--as-is`, where all of this holds: the output is kept and no lock covers it, this
branch has a version of it in the store, and what is on disk is, by its hash, a version of a commit that another branch
has and this one does not. Not where all that the commit changed in the pipeline's folder, since the two branches parted, is
as it left it here: then its work came along, by a squash or a cherry-pick, and the file with it, whether the branch was
deleted or not. Of a commit that no branch has now, whose work is here in part, only the run says it, since that is
mostly meant. A locked output is refused by its lock already, and the refusal names `chartbook restore` where the
store has the version that passes; it says to move the file away and not to delete it, since the output of a run that just
ended may be in no snapshot. Only a file of the same size as such a version is hashed, and once for as long as it does
not change.

The other direction, from `main` to a branch that is ahead of it, leaves `main`'s version, which is one of this branch's
older commits. It is told, and refused, where the branch's own newest version is another and something its commit changed
is still so. Where that was taken back (`git revert`), the older version is the right one, and nothing is said.

## The stop before a build

`chartbook run`, before it runs the build script, looks at each kept asset of the pipeline about to
be built. One that is not on disk while the store has a version of it stops
the command:

```text
Error: acme/docs: embeddings is kept, and is not on disk (./_data/embeddings.parquet).
The store has its version from 4f2a91c, made 2026-09-30 14:02 UTC.
Nothing was built. To put it back:
  chartbook restore
To make it again, which the build does:
  chartbook run --remake
```

Only ChartBook knows the three facts at once, and the stop fires in exactly the one dangerous
moment: the asset is marked, it is missing, and a copy is at hand. On a true first run nothing
stops, since the store has no version. Four cases are stopped without a copy at hand, since one may
be where it cannot be seen just now, and each message ends with `chartbook run --remake` on a line of
its own:

- The folder of the store that was named is not there. That looks the same for a new store and for a
  drive that is not mounted (*2026-12-28; before that, it was taken for a new one*). The message has
  the line that makes the folder (*2026-12-29*).
- The store's folder is there with nothing of a store in it, where this machine has seen a store
  there, or a snapshot of this very folder went there: the place a drive is mounted at stays when the
  drive goes. See "A store that is away", below.
- A snapshot of the pipeline is in the store with no record, or with one that cannot be read yet, and
  no snapshot that can be read holds the asset. Its record may come late: a sync brings files in any order, and a maker's laptop may
  sleep before it writes it. However old the folder is, and also where this machine's own
  `chartbook snapshot` was killed (*2026-12-29; before, a folder unchanged for a day was passed over
  with a warning, and the build made the asset again*). Where an older snapshot holds the asset, the
  folder is passed over as before, and that version is the one named and put back.
- The newest snapshot that holds the asset names bytes the store does not have, or has in part.

`--remake` is one flag, for every kept asset at once: to remake one and not another, restore
the other first. To remake on purpose, delete the file first: with the file on disk nothing
stops, and a target-only build task does not run either. The stop is strict, with a plain message, and asks no question, as every stop here
does. *Decided 2026-10-18, over three others: doing nothing (one forgotten restore is one bill);
restoring by itself before the build (after a change to the code the old bytes would come back, the
build would skip the step, and the output would be stale with nothing said); and a doit helper that
asks the store (ChartBook logic in dodo.py, for one build tool).*

A folder, or a glob, that is there and has lost some of its files stops the build too, and the message names the
files (*2026-12-28; before, the build made them again with nothing said, and `chartbook restore` said that nothing was
missing*). It has lost files where it has fewer than, and none other than, what the last build here left (the note
of that build, which costs no look at the store where the folder is whole), or, where no note says or the folder has
other files than that build left, the version that `chartbook restore` would put back. Only names are compared, so a
folder that something wrote again under other names (a writer of partitions names each file anew) is another
version, and stops nothing; a build tool run by hand that left fewer files of the same names is stopped once, and
`--remake` goes on. `chartbook restore` reads the files that are there, and puts the rest beside them only where each
is a file of the version it puts back, so that the folder is that version whole: two versions' files in one folder
are a folder no build made. Otherwise it puts none, exits 1, and says to move the folder away and restore, or to
build with `--remake`. Where the store's version does not have the files the last build left, it says that only a
build makes them. Before the first snapshot nothing stops, as for a file. `chartbook run --check` names the files
that the last build left and that are gone. `chartbook snapshot --as-is` still takes such a folder as it is.

`--frozen` stops the same way: the stop is about the folder, not the store. The stop and `restore`
agree on which snapshot an asset comes from (`snapshot.version_to_restore`). Where the asset is not
locked, a newest version whose bytes are gone is refused, never quietly replaced by an older one,
and a build stops for that too: the bytes may be on their way, in a sync, and `--remake` is the way
on where they are not. (*Until 2026-12-27 it did not stop, and made the output again without a word.*) A
snapshot dated after now is no holder, as it is not "the newest" elsewhere in gc. Snapshots are
found through the commits the clone has, so a shallow clone does not see those of the commits it lacks. There the
store is asked by the pipeline's ID: where it has a version from such a commit, the run stops and names `git fetch
--unshallow` and `chartbook restore`; where it has none, the run says in a line that the clone is shallow, and
builds (*2026-12-28; before, the output was made again with nothing said*).

`chartbook run --check` says the same of a kept asset that is missing, on its "not built yet" line, so
that a CI job, or a person who runs doit directly, hears of it.

### A store that is away

A store whose folder is there and empty is a new store, or the place a drive is mounted at while the drive is away. A
machine tells them apart by what it has seen. For a store that the catalog or the settings name, it notes once that a
store is there (`stores-seen/` in the cache), and an empty folder there afterwards stops every write too.

A store that only `CHARTBOOK_STORE` names has no such note, and a kept output was made again with "Built" where its
drive was away (*found 2026-12-28*). Two designs were weighed (*2026-12-29*). To note such a store as the others are
is one line, and wrong twice: a scratch store that is removed and made again at the same path would refuse every
snapshot, with a remedy (`store remove`, `store add`) that a variable has no use for; and its empty folder would stop
the first build of every project that names it. So the note is of the project instead: when `chartbook snapshot` puts
a snapshot in a folder store, the cache notes that a snapshot of this pipeline folder went to that store's folder
(`snapshots-went-to.json`, one file, written only when a folder and store are new to it). A store's folder that is
there with nothing of a store in it, and that this folder's snapshots went to, is away: `run` and `restore` stop and
say so. A new, empty store stops nothing for a project that made no snapshot there, which is every first step of the
docs and every CI job. The note is read only where such an empty folder is, so a run beside a store that is there opens
no file more. It costs what any note in the cache does: once the cache is cleared, or in a new clone of the project,
the empty folder is taken for a new store.

## The record

In a snapshot's asset record, `keep: true`, present only when the manifest says so. It is not
copied into a lockfile that pins the asset: the lockfile records what a dependant got, and the mark
is the owner's intent about the owner's store. The asset's index record carries it (`keep: true`),
so that a page or a program can say every version of it is kept.

## Not doing, and later

- A `keep` that is less than forever (`keep = "newest"`, `keep = "90d"`). Nothing asked for it;
  `true` leaves the string forms free.
- Restoring a particular version, `chartbook restore model/x@7f3a9c2e41b0`. `chartbook path
  model/x@<version>` gives its path in the store already.
- A store-side mark, for bytes no manifest claims. The manifest is the place.
- Restoring by itself before a build. See the stop above.
- A "kept" line in the provenance panel of the asset's page: proposed, not built, until the writers'
  panel has a row for it.
- The stop for a `git` dependency's build, which runs in ChartBook's own copy of the commit, where
  nothing is on disk and `chartbook restore` cannot be run; restoring into that copy before its
  build is the natural extension.
- Restoring from a snapshot found by the pipeline's ID and repository rather than through the clone's commits,
  so that a shallow clone in CI needs no history. Today it is told to get it.
- Restoring a folder asset at a path that changed since the snapshot; today that is refused,
  since a folder written where a file is now expected would be taken as built.

## The order of work

1. This page.
2. The manifest key, validated; the snapshot record; the index record.
3. The gc rule and its cost line.
4. `chartbook restore`.
5. The stop in `run` and `build`, with `--remake`; the line in `check`.
6. The guide page, the reference entries, the changelog.
