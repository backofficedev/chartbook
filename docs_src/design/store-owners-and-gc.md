# Design: who uses a store, who owns it, and one gc

```{note}
Status: **decided and built, 2026-12-23, for 0.8.0.** It changes what a store's notes say, gives each
store an owner, and replaces the screens of `chartbook store gc`. There is no backwards compatibility:
three options of gc go away. What gc keeps for a tag, a label or `keep = true` ({doc}`keep`) stays as it is.
```

## In three sentences

1. When your project uses a snapshot, the store keeps a **note**: who, which project, and when last.
2. Every store has one **owner**, and only the owner's gc moves anything out of it.
3. `chartbook store gc` looks at all your stores, shows one screen, and asks one question.

In the examples, Maya has four stores in her catalog: `personal` and `course` are hers, `lab` is
Sam's, and `archive` was made before stores had owners.

## Part 1: better notes

### Maya runs a homework that reads a snapshot

```console
$ chartbook run
```

Nothing new is printed. The store that holds the snapshot now has this note:

```json
{
 "person": "maya@example.edu",
 "project": "course/hw2",
 "last_used": "2026-12-23",
 "snapshots": [{"pipeline": "course/hw-data", "commit": "349cd7f…", "made_at": "2026-10-02T15:04:05Z"}]
}
```

(It also lists the hashes it needs, as today.) `lock inputs`, `run`, and a read from Python all write
it. The date changes at most once a day, so a synced folder is not kept busy.

- The person is the email git has: `git config --global user.email`. Everyone who can open the
  store can read it. The store holds plain text and never says where the name came from, so another
  kind of identity can come later. If git has no email, the note says the login and the computer.
- The project is its ID, never a folder. Two clones, or two computers, each keep a note of their
  own, so neither replaces the other's. On screen they are one line.
- As today, a note covers what every local branch and tag of the clone pins.
- gc goes by the notes alone. It no longer opens lockfiles on the computer it runs on.

### A student reads a store they cannot write to

```console
$ chartbook run
Note: course is read-only for you, so its owner cannot see that course/hw2 uses it, and `chartbook store gc` there could clear what you are pinned to.
Ask the owner to keep course/hw_data at 1234567.
```

The run goes on, and says it again only when the project is pinned to a snapshot it has not named yet. The owner decides what stays: a snapshot the owner's own projects use is kept.

### Sam has moved on

```console
$ chartbook store forget sam@example.edu
personal   sam@example.edu   acme/curve     last used 2026-03-11   keeps 3 snapshots, 1.2 GB
course     sam@example.edu   course/hw1     last used 2025-11-02   keeps 2 snapshots, 1.1 GB
Forget these 2 notes? No snapshot is moved now. [y/N] y
Forgotten. `chartbook store gc` shows what can go.
```

It works in the stores Maya owns. If Sam uses one of them again, a new note is written.

## Part 2: owners

A new store belongs to whoever makes it. The owner is one line in `store.json`:

```json
{"schema": "…", "owner": "maya@example.edu"}
```

It is a label, not a lock: it does not change who can read or write. `chartbook store info` shows it.

### Maya takes a store that has no owner

```console
$ chartbook store own archive
archive is yours now (maya@example.edu). It had no owner.
```

It is the same command for a store that is someone else's. It then says `It was sam@example.edu's.`

### The store has notes from before

Old notes name a file and a computer, not a person. `store own` turns them into new ones, once:

```console
$ chartbook store own archive
archive is yours now (maya@example.edu). It had no owner.
12 old notes now name you and your project.
2 old notes could not be changed, as their projects are not on this computer:
  /Users/maya/old/hw3/chartbook.lock      on maya-laptop   keeps 2 snapshots, 140.0 MB
  C:\Users\sam\curve\chartbook.lock       on SAM-PC        keeps 1 snapshot, 2.1 GB
If one is still in use, answer no and run its project once on that computer.
Remove these 2 notes? No snapshot is moved now. [y/N]
```

After a no, they still keep their snapshots, and `store own archive` asks again.

## Part 3: the gc screen

```console
$ chartbook store gc
Stores
  personal   yours
  course     yours
  lab        sam@example.edu's: skipped
  archive    no owner: skipped. To make it yours: chartbook store own archive

Kept: 41 snapshots, 22.4 GB
  14  used by a project
  21  the newest of their pipeline
   6  made in the last 7 days

Can go: 11 snapshots, 6.6 GB
  personal   acme/rates       7 snapshots   5.9 GB
  personal   acme/bonds       2 snapshots   310.4 MB
  course     course/hw-data   2 snapshots   405.2 MB
No project uses these, and each pipeline keeps a newer one.

Move these 11 snapshots to the trash for 30 days? [y/N] y
Moved 11 snapshots, 6.6 GB. To put them back: chartbook store gc --undo
```

"Kept" is green, "Can go" is yellow, skipped stores are dim. The words say it all without colour.

- **All notes count, from every store.** If a note in `lab` names a snapshot that is in `personal`,
  it stays in `personal`.
- **Another store is never a reason to remove.** gc never says "`lab` has this too, so it can go
  here", so the last good copy is safe.
- **Undo is one step too.** `gc --undo` puts back the last gc, in every store it moved from.

### The other things the screen can say

Nothing to do. The two lists above it are the same, and there is no question:

```text
Nothing can go.
```

A store cannot be reached. Its notes may name what is in the others, so gc stops:

```text
course cannot be reached: /Volumes/course is not there. Its notes may name snapshots in your other stores.
Nothing was moved. Connect it and try again, or take it out of your catalog: chartbook store remove course
```

A snapshot that stays has lost a file, or a sync has not brought it. As today, that pipeline is left alone:

```text
Left alone: acme/bonds in personal. Its snapshot of 2026-12-01 lacks prices.parquet.
  If a sync is still running, wait for it. `chartbook store verify` lists every missing file.
```

Files that belong to no snapshot get one line in "Can go":

```text
  personal   leftover files                 12.0 MB
```

Git has no email for you:

```text
Git does not know your email, so ChartBook cannot tell which stores are yours. Set it once:
  git config --global user.email "you@example.com"
```

### Who needs a snapshot

`--verbose` adds a line for each snapshot, under "Kept" and under "Can go":

```text
  personal   acme/rates   2026-10-02 15:04   349cd7f   1.2 GB   used by maya@example.edu, course/hw2, last on 2026-12-23
```

## The options of gc

| Option | |
|---|---|
| `--verbose` | New. One line for each snapshot. |
| `--dry-run`, `--yes`, `--undo` | Stay. |
| `--keep-days`, `--keep-lineage`, `--aggressive` | Stay as they are. |
| `--forget-missing`, `--forget-note` | Gone. `chartbook store forget` does it. |
| `--store` | Gone from gc: it always looks at every store. |

## What it does and does not fix

| Fixes | Does not |
|---|---|
| gc moved a snapshot a homework needs, as no store knew of the homework | A project nobody has run since this change has no new note. Run it once |
| One question for each store | |
| Notes nobody could read, or knew how to remove | A read-only reader still leaves no note |
| Anyone's gc could clear a shared store | The owner is a label. Someone who can write can make themselves the owner |

## What was decided

1. **Age never moves anything.** A snapshot only used by a project nobody has run for a year is kept.
   gc shows it, and prints the command that lets it go:

   ```text
   Not used for a year, still kept: 2 snapshots, 1.1 GB
     sam@example.edu   course/hw1   last used 2025-11-02
     To let it go: chartbook store forget sam@example.edu course/hw1
   ```

2. **`chartbook store forget EMAIL [PROJECT]`** names a person, and one project of theirs if you add it.
3. **Old notes are converted at `chartbook store own`**, since every store there was before has to be
   taken once anyway.
