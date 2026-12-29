"""Which outputs of a pipeline are older than the data they are made from.

A build may leave an output as it is: a build tool finds it up to date, a
script was renamed, a chart was made by hand once. That is right for most
of what a build leaves alone, and ``docs_src/design/one-command.md`` says
why no output is marked for it. It is wrong in one case that can be told:
``chartbook.toml`` says that the output is made from a dataframe
(``depends_on``), a build changed the rows of that dataframe, and the
output has not been written since. A snapshot would then hold new data
beside a chart of the old, and nothing would say so.

So the note of a build (:mod:`chartbook.built`) has a part, ``made_with``, that
says for each output which rows it was made with:

- ``files``: each output's files as the build left them, by size, times
  and inode. An output whose files are another by any of these was written
  since: by a build, by hand, by git, with other bytes or with the same.
- ``data``: what each thing that an output depends on held at the end of
  the build. Of a dataframe that is its rows, as the look at
  ``chartbook.lock`` after the build hashed them; nothing is hashed for
  this alone. Of an asset of a dependency it is its pin.
- ``with``: for an output that was not written since something it depends
  on changed, what that held when the output was last written. It is kept
  from build to build until the output is written, so a second run,
  ``chartbook lock outputs --update`` or a commit makes no output new, and
  data that goes back to what it was makes it right again.
- ``older``: what follows from these, for whoever asks between two builds.

**One step at a time.** A chart of ``cleaned``, which is made from
``raw``, is held against ``cleaned``: where ``raw`` changed and
``cleaned`` came out with the same rows, the chart is as it should be. And
where ``cleaned`` is what was left, it is what is named, with what rests on
it. A model or another file between the two has no rows; its bytes say
whether it changed, and it counts only where data under it changed too,
since a file may have a date in it.

**What is not known is not said.** The first build in a folder, a clone, a
note that is gone, a build that read a link, data that git or
``chartbook restore`` put back, pins that came with somebody's commit,
rows that were not hashed: each output is then taken to be of the data
that is there, and held against it from there on. An output marked ``keep
= true`` is left alone on purpose, and is never named.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Union

from chartbook import _say

#: A file between a dataframe and an output (a model, a table's data) is told by its bytes up to this size, and not beyond:
#: a large one would cost every build the time to read it
MOST_BYTES = 16 * 1024 * 1024
#: The periods of a dataframe that a note names one by one: a lifetime of years, and not every day of a table of trades
MOST_PERIODS = 200


@dataclass(frozen=True)
class Older:
    """An output that no build has written since data it is made from changed.

    Attributes:
        output: Which, as a person writes it: ``chart/prices``.
        path: Its file, as ``chartbook.toml`` has it.
        changed: The dataframes that changed, and the assets of other
            pipelines whose pin did: ``dataframe/prices``,
            ``acme/rates:dataframe/yields``.
        under: The outputs that are made from it in turn.
    """

    output: str
    path: str
    changed: tuple
    under: tuple = ()

    def to_dict(self) -> dict:
        return {"output": self.output, "path": self.path, "changed": list(self.changed), "under": list(self.under)}


# --- What the manifest says -----------------------------------------------


def _made_from(manifest: Mapping) -> dict[str, dict]:
    """What each asset of a loaded manifest says it is made from: ``{"chart/prices": {"path": …, "on": ["dataframe/prices"], "kept": False}}``."""
    from chartbook.index import _input_id
    from chartbook.refs import KIND_TABLES, parse_asset_ref

    root = str((manifest.get("project") or {}).get("id") or "")
    dependencies = manifest.get("dependencies") or {}
    found: dict = {}
    for kind, table in KIND_TABLES.items():
        entries = manifest.get(table)
        for name, entry in entries.items() if isinstance(entries, dict) else ():
            if not isinstance(entry, dict):
                continue
            on = []
            for reference in entry.get("_depends_on") or ():
                if reference.is_local:
                    on.append(reference.explicit_local_name)
                    continue
                try:
                    on.append(parse_asset_ref(_input_id(reference, root, dependencies, {})).explicit_str())
                except ValueError:
                    continue
            path = next((entry[key] for key in ("path", "data_path", "table_path") if isinstance(entry.get(key), str) and entry[key].strip()), "")
            found[f"{kind}/{name}"] = {"path": path, "on": list(dict.fromkeys(on)), "kept": entry.get("keep") is True}
    return found


def _outputs(made_from: Mapping) -> dict[str, dict]:
    """Of these, what a build writes and says what it is made from: not a note, which is prose."""
    return {name: one for name, one in made_from.items() if one["on"] and one["path"] and not name.startswith("note/")}


def files_by_asset(written: Iterable[tuple]) -> dict[str, list]:
    """The files of each asset, of what :func:`chartbook.run.what_a_build_writes` gives: a model's scores are the model's, and a source is no asset."""
    found: dict = {}
    for shown, _, files in written:
        name = shown.removesuffix("'s scores")
        if name.startswith("source "):
            continue
        found.setdefault(name if "/" in name else f"dataframe/{name}", []).extend(Path(file) for file in files)
    return found


# --- What each thing held -------------------------------------------------


def _short(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str, allow_nan=True).encode("utf-8")).hexdigest()[:32]


def of_rows(check: Any, reading: Any) -> dict:
    """What a dataframe held at the end of a build, from the look at its lock (:class:`chartbook.standins.OutputCheck`).

    ``rows`` has the hash of its rows in each period that was hashed, and
    ``count`` how many it has. ``whole`` says that no row is outside those
    periods. That is so of the very table that is locked. Of another the
    look hashed the periods the lock names, and counted the rest.

    :param reading: How ``chartbook.toml`` says its file is read. The same
        bytes read another way are other rows, though no build changed them.
    """
    held = {"read": _short(reading), "content": check.actual_content_hash}
    rows, told = check.expected.get("rows"), check.compared
    if check.expected.get("content_hash") and not isinstance(rows, dict) and "not_hashed" not in check.expected:
        held["bytes"] = True  # lock_output = "bytes": its bytes are what counts
    if isinstance(rows, dict) and rows:
        if check.status in ("EXACT", "MATCH"):
            held.update(_of_locked(check.expected))
        elif told is not None and not told.undated and told.hashed:
            held.update(_by_period(told.hashed), dated=_short(check.expected.get("date_col")), count=told.rows, whole="all" in told.hashed)
        elif check.status == "MISMATCH" and check.detail.startswith(("missing column", "extra column")):
            held["not"] = _short(rows)
    return held


def _by_period(rows: Mapping) -> dict:
    """Hashes of rows by period, short; of a table cut into very many, one of them all."""
    return {"rows": {period: hashed[-24:] for period, hashed in rows.items()} if len(rows) <= MOST_PERIODS else {"many": _short(rows)}}


def _of_locked(record: Mapping) -> dict:
    """What a lock's record says of a dataframe's rows."""
    return {
        **_by_period(record["rows"]), "is": _short(record["rows"]), "dated": _short(record.get("date_col")),
        "whole": True, "count": record.get("row_count"),
    }


def _as_locked_since(then: Any, check: Any) -> Any:
    """What a dataframe held, with all its rows, where they were not hashed whole then and ``chartbook lock outputs --update`` locked those very bytes since."""
    if not isinstance(then, dict) or then.get("whole") or check is None or not then.get("content") or then["content"] != check.expected.get("content_hash"):
        return then
    rows = check.expected.get("rows")
    return {"read": then.get("read"), "content": then["content"], **_of_locked(check.expected)} if isinstance(rows, dict) and rows else then


def _changed(then: Any, now: Any) -> Optional[bool]:
    """Whether what something held then and holds now is another; None where that cannot be told."""
    if not isinstance(then, dict) or not isinstance(now, dict):
        return None
    if "pin" in then or "pin" in now:
        return _pin_moved(then.get("pin"), now.get("pin"))
    if then.get("read") != now.get("read"):
        return None
    if then.get("content") is not None and then.get("content") == now.get("content"):
        return False
    if then.get("bytes") and now.get("bytes"):
        return True
    if any(one.get("is") and one["is"] == other.get("not") for one, other in ((then, now), (now, then))):
        return True  # one is what was locked, and the other has not even its columns
    was, has = then.get("rows"), now.get("rows")
    if not was or not has or then.get("dated") != now.get("dated"):
        return None
    if any(was[period] != has[period] for period in was if period in has):
        return True
    if type(then.get("count")) is int and type(now.get("count")) is int and then["count"] != now["count"]:
        return True
    return False if was == has and then.get("whole") and now.get("whole") else None


def _pin_moved(then: Any, now: Any) -> Optional[bool]:
    """Whether a pin holds other values: of rows where both say them, dated by one column."""
    if not isinstance(then, str) or not isinstance(now, str):
        return None
    if then == now:
        return False
    return True if then.partition(":")[0] == now.partition(":")[0] else None


def _data_changed(name: str, then: Any, now: Any) -> list[str]:
    """The data that changed between two states of what an output depends on, by name; empty where none did, or it cannot be told.

    A dataframe or a pin is itself. A model or another file counts where
    its bytes are others and so is data that it was made from.
    """
    if not isinstance(then, dict) or not isinstance(now, dict):
        return []
    if "of" not in then and "of" not in now:
        return [name] if _changed(then, now) else []
    if not then.get("content") or not now.get("content") or then["content"] == now["content"]:
        return []
    was, has = then.get("of") or {}, now.get("of") or {}
    return sorted(one for one in was if one in has and _changed(was[one], has[one]))


# --- The files ------------------------------------------------------------


def _as_left(path: Path, tracked: Optional[str] = None) -> list:
    """What tells a file from the same path written again: size, times and inode, as git's index has them; and its hash, of data that git tracks."""
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino, *([tracked] if tracked else [])]


def _same(was: Any, now: Any) -> bool:
    """Whether an asset's files are the very ones they were as a build began, none written since: the build that copies a file with its times (``cp -p``) wrote it."""
    return isinstance(was, dict) and isinstance(now, dict) and bool(was) and was.keys() == now.keys() and all(
        isinstance(was[name], list) and was[name][:4] == now[name][:4] for name in was
    )


def _unwritten(was: Any, now: list) -> bool:
    """Whether a file is as a build left it, between two builds: by its size, its time of last change and its inode.

    Not by the time its attributes changed. macOS notes on a file that it was
    opened, and a sync that it was sent: to look at the chart that is said to
    be old made it a new one.
    """
    return isinstance(was, list) and [*was[:2], *was[3:4]] == [*now[:2], *now[3:4]]


def _may_be_new(files: Mapping, began: int) -> bool:
    """Whether a file may have been written since a build began though its times are the ones it had: on a disk that keeps them by the whole second or two."""
    from chartbook.built import COARSEST_TIMES

    return any(one[1] % 1_000_000_000 == 0 and one[1] // 1_000_000_000 >= began - COARSEST_TIMES for one in files.values())


def _still(directory: Path, was: Any) -> bool:
    """Whether the files a build left are there as it left them."""
    if not isinstance(was, dict) or not was:
        return False
    for name, one in was.items():
        try:
            if not _unwritten(one, _as_left(directory / name)):
                return False
        except OSError:
            return False
    return True


#: What a person writes, and no build: the scripts and texts that a notebook is made from, and those of a paper
_CODE = (".py", ".r", ".jl", ".md", ".rmd", ".qmd", ".do", ".sql")
_PAPER = (".tex", ".bib", ".sty", ".cls", ".bst", ".typ", ".rst")


def _is_code(files: Iterable[Path], texts: tuple = _CODE) -> bool:
    """Whether a notebook is the source of one, with no result in it to be old: a script, a text file, an ``.ipynb`` that was not run."""
    from chartbook import jsonfile

    for file in files:
        if file.suffix.lower() == ".ipynb":
            try:
                with open(file, encoding="utf-8") as opened:
                    cells = jsonfile.load(opened).get("cells")
            except (OSError, ValueError, AttributeError):
                return False
            if any(isinstance(cell, dict) and cell.get("outputs") for cell in cells or ()):
                return False
        elif file.suffix.lower() not in texts:
            return False
    return True


# --- At a build -----------------------------------------------------------


@dataclass(frozen=True)
class Since:
    """What became of the files a build left until the next one began.

    Attributes:
        put_back: The dataframes that git tracks and that are not as they
            were left, though no change of anybody's stands in them: a
            checkout or a pull put them there.
        by_hand: The outputs that were written by hand, with their files:
            of the data that lay there, where that was as it was left.
        same: What is as it was left.
        as_it_began: The files of *same* as they are now, with whatever
            was noted on them since (:func:`_unwritten`).
    """

    put_back: frozenset = frozenset()
    by_hand: Mapping = field(default_factory=dict)
    same: frozenset = frozenset()
    as_it_began: Mapping = field(default_factory=dict)


def since(directory: Path, made: Mapping) -> Since:
    """Look, as a build begins, at the files that the one before it left. Git is asked only where one that it tracks is another."""
    from chartbook import built

    files = made.get("files") if isinstance(made.get("files"), dict) else {}
    now: dict = {}
    tracked: dict = {}
    for name, of in files.items():
        for file, was in of.items() if isinstance(of, dict) else ():
            with contextlib.suppress(OSError):
                now.setdefault(name, {})[file] = _as_left(directory / file)
                if isinstance(was, list) and len(was) > 4 and not _unwritten(was, now[name][file]):
                    tracked.setdefault(name, []).append((file, was))
    modified = built._listed_by_git(directory, "--modified") if tracked else ()
    put_back = set()
    for name, of in list(tracked.items()):
        if modified is None or any(file not in modified for file, _ in of):
            # Git's own, or the same bytes that it wrote again
            with contextlib.suppress(OSError):
                if not all(now[name][file][0] == was[0] and built._hash(directory / file) == was[4] for file, was in of):
                    put_back.add(name)
        else:
            del tracked[name]
    left = {
        name for name, of in files.items() if isinstance(of, dict) and of and now.get(name, {}).keys() == of.keys()
        and all(_unwritten(was, now[name][file]) for file, was in of.items())
    }
    same = left | {name for name in tracked if name not in put_back}
    by_hand = {name: now[name] for name in files if name not in same and name not in tracked and now.get(name, {}).keys() == files[name].keys()}
    return Since(frozenset(put_back), by_hand, frozenset(same), {name: now[name] for name in left})


def noted(
    building: Any, note: dict, manifest: Mapping, written: Iterable[tuple], checks: Iterable[Any],
) -> dict:
    """What the note of a build that ended well says of what each output was made with (the module's own text has the form).

    :param building: The build (:class:`chartbook.built.Building`).
    :param note: Its finished note, without this part.
    :param written: What :func:`chartbook.run.what_a_build_writes` gave as it ended.
    :param checks: What the look at ``chartbook.lock`` found of each dataframe (:func:`chartbook.lock.verify_outputs`).
    """
    from chartbook.lock import _read_as

    if note.get("links") or note.get("linked_outputs"):
        return {}  # what it read is not what a pin or a hash says
    made_from = _made_from(manifest)
    outputs = _outputs(made_from)
    if not outputs:
        return {}
    directory = building.directory
    before = building.made if isinstance(building.made, dict) else {}
    was_files, was_data, was_with = (before.get(part) if isinstance(before.get(part), dict) else {} for part in ("files", "data", "with"))
    concerned = set(outputs) | {one for output in outputs.values() for one in output["on"]}
    left = note.get("outputs") if isinstance(note.get("outputs"), dict) else {}
    from chartbook.built import _within

    paths = {name: files for name, files in files_by_asset(written).items() if name in concerned}
    files: dict = {}
    tracked = set()
    for name, of in paths.items():
        files[name] = {}
        for path in of:
            inside = _within(directory, path)
            hashed = (left.get(inside) or {}).get("hash")
            if hashed:
                tracked.add(name)
            with contextlib.suppress(OSError):
                files[name][inside] = _as_left(path, hashed)

    between = building.since or Since()

    def is_left(name: str) -> bool:
        return _same(between.as_it_began.get(name, was_files.get(name)), files.get(name)) and not _may_be_new(files[name], building.hashed_at)

    data: dict = {name: {"pin": pin} for name, pin in _pins_said(building.pins).items() if name in concerned}
    by_name = {one.name: one for one in checks if one.kind == "dataframe" and one.actual_content_hash}
    dataframes = manifest.get("dataframes") or {}
    for name in concerned:
        kind, _, local = name.partition("/")
        if kind == "dataframe" and local in by_name:
            data[name] = of_rows(by_name[local], _read_as(dataframes.get(local) or {}))

    def held(name: str, above: tuple = ()) -> Optional[dict]:
        """What a file between data and an output holds; what it held, where the build left it."""
        if name in data or ":" in name or name in above:
            return data.get(name)
        if is_left(name) and isinstance(was_data.get(name), dict):
            data[name] = was_data[name]
        if name in data or name.startswith("dataframe/"):
            return data.get(name)
        of: dict = {}
        for one in made_from.get(name, {}).get("on", ()):
            under = held(one, (*above, name))
            if under is not None:
                of.update(under["of"] if "of" in under else {one: under})
        if of:
            data[name] = {"content": _contents(directory, files.get(name)), "of": of}
        return data.get(name)

    moved_here = building.pins_here == pins_digest(building.pins)
    made_with: dict = {}
    older: dict = {}
    for name, output in sorted(outputs.items()):
        here = is_left(name)
        by_hand = not here and _same(between.by_hand.get(name), files.get(name)) and not _may_be_new(files[name], building.hashed_at)
        for one in output["on"]:
            now = held(one)
            if one in between.put_back or (":" in one and name in tracked and not moved_here):
                continue  # the data came from elsewhere, and may be what it was made with
            if here:
                then = (was_with.get(name) or {}).get(one) or was_data.get(one)
            elif by_hand and one in between.same:
                then = was_data.get(one)  # written by hand before this build, with what lay there
            else:
                continue  # written since: it is of what is there
            then = _as_locked_since(then, by_name.get(one.removeprefix("dataframe/")))
            if not isinstance(then, dict) or then == now:
                continue
            changed = _data_changed(one, then, now)
            if not changed and now is not None and _changed(then, now) is False:
                continue  # the same rows, written again
            made_with.setdefault(name, {})[one] = then
            if changed and not output["kept"]:
                older.setdefault(name, {})[one] = changed
    for name in list(older):
        # The source of a paper under [files], kept in git, is prose as a note is: its numbers are held to the data by `run --check`
        of_a_paper = name.startswith("file/") and name in tracked and _is_code(paths.get(name, ()), (*_CODE, *_PAPER))
        if of_a_paper or (name.startswith("notebook/") and _is_code(paths.get(name, ()))):
            del older[name]
    under = {name: sorted(_resting_on(name, outputs) - set(older)) for name in older}
    return {
        "files": files, "data": data, **({"with": made_with} if made_with else {}),
        **({"older": {name: {"path": outputs[name]["path"], "changed": changed, "under": under[name]} for name, changed in older.items()}} if older else {}),
    }


def _pins_said(pins: Mapping) -> dict[str, str]:
    """Pins by the text of their assets, kind and all."""
    from chartbook.refs import parse_asset_ref

    said = {}
    for name, pin in pins.items():
        with contextlib.suppress(ValueError):
            said[parse_asset_ref(name).explicit_str()] = pin
    return said


def _contents(directory: Path, files: Optional[Mapping]) -> Optional[str]:
    """One hash over an asset's files; None where they are large, or cannot be read."""
    from chartbook.built import _hash

    if not files or sum(one[0] for one in files.values()) > MOST_BYTES:
        return None
    try:
        return _short(sorted((name, _hash(directory / name)) for name in files))
    except OSError:
        return None


def _resting_on(name: str, outputs: Mapping) -> set[str]:
    """The outputs that are made from one, through others too."""
    found: set = set()
    more = [name]
    while more:
        one = more.pop()
        for output, said in outputs.items():
            if one in said["on"] and output not in found and output != name and not said["kept"]:
                found.add(output)
                more.append(output)
    return found


def pins_digest(pins: Mapping) -> str:
    return _short(sorted(pins.items()))


def without(made: Any, paths: Iterable[str]) -> Any:
    """A note's part without what it says of the data at *paths*, as declared: ``chartbook restore`` put back another version of it, and what an output was made with is no longer known."""
    if not isinstance(made, dict) or not isinstance(made.get("files"), dict):
        return made
    from fnmatch import fnmatch

    names = {
        name for name, files in made["files"].items() if isinstance(files, dict)
        for file in files if any(file == one or file.startswith(one + "/") or fnmatch(file, one) for one in paths)
    }
    if not names:
        return made
    kept = {part: {name: one for name, one in (made.get(part) or {}).items() if name not in names} for part in ("files", "data", "with", "older")}
    kept["with"] = {output: rest for output, of in kept["with"].items() if (rest := {one: then for one, then in of.items() if one not in names})}
    kept["older"] = {
        output: {**said, "changed": rest} for output, said in kept["older"].items()
        if (rest := {one: changed for one, changed in said["changed"].items() if one not in names})
    }
    return {part: said for part, said in kept.items() if said}


# --- Asked of a folder ----------------------------------------------------


def found(directory: Union[str, Path], note: Optional[dict] = None, manifest: Optional[Mapping] = None) -> list[Older]:
    """The outputs of a pipeline's folder that are older than their data, as the last build here left them; none where that is not known.

    An output that was written since the build is not one of them, nor one
    whose data is no longer the build's.

    :param note: The note of its last build, where it was read already.
    :param manifest: The manifest as it is now, loaded: an output that no
        longer says it is made from what changed, or is now marked ``keep =
        true``, is not named.
    """
    from chartbook import built

    directory = Path(os.path.abspath(directory))
    note = built.read(directory) if note is None else note
    if not isinstance(note, dict) or note.get("state") != "built" or note.get("links") or note.get("linked_outputs"):
        return []
    made = note.get("made_with")
    older = made.get("older") if isinstance(made, dict) else None
    if not isinstance(older, dict) or not older or note.get("machine") != built._machine():
        return []
    now = _outputs(_made_from(manifest)) if manifest is not None else None
    files = made.get("files") or {}
    said = []
    for name, one in sorted(older.items()):
        changed = one["changed"]
        if now is not None:
            if name not in now or now[name]["kept"]:
                continue
            changed = {by: data for by, data in changed.items() if by in now[name]["on"]}
        own = {data for of in changed.values() for data in of if ":" not in data}
        if not changed or not _still(directory, files.get(name)) or not all(_is_the_builds(directory, files.get(data)) for data in own):
            continue
        said.append(Older(name, one["path"], tuple(sorted({data for of in changed.values() for data in of})), tuple(one.get("under") or ())))
    return said


def _is_the_builds(directory: Path, was: Any) -> bool:
    """Whether data is still what the build left; one that has no entry, which nothing depends on directly, is taken to be."""
    from chartbook import built

    if not isinstance(was, dict):
        return True
    if _still(directory, was):
        return True
    try:
        return all(len(one) > 4 and (directory / name).stat().st_size == one[0] and built._hash(directory / name) == one[4] for name, one in was.items())
    except OSError:
        return False


# --- What is said ---------------------------------------------------------


def said(older: Iterable[Older]) -> list[str]:
    """What is wrong, in a line for one output, and one for each of several under a first: the same words in every command."""
    older = list(older)
    lines = []
    if len(older) == 1:
        one = older[0]
        lines.append(f"{one.output} is older than its data: {_say.a_few(list(one.changed), 6)} changed, and {one.path} was not written again.")
    else:
        lines.append(f"{len(older):,} outputs are older than their data, which changed, and were not written again:")
        lines += _say.first([f"  {one.output} ({one.path}): {_say.a_few(list(one.changed), 6)} changed" for one in older])
    under = sorted({name for one in older for name in one.under})
    if under:
        lines.append(f"What is made from {'it' if len(older) == 1 else 'them'} is no newer: {_say.a_few(under, 6)}.")
    return lines


def to_do(older: Iterable[Older], here: str = "") -> list[str]:
    """The way out, the command on a line of its own.

    To delete the file is said only for a build that does write it: of one
    made by hand, the run after it would say that the build did not write it.
    """
    one = len(list(older)) == 1
    it, file = ("it", "this file") if one else ("them", "these files")
    return [
        f"If the build writes {file}, delete {it}, so that it does so again. If not, add {it} to the build, or make {it} again by hand.",
        f"If {'it is' if one else 'they are'} right as {'it is' if one else 'they are'}, say so in chartbook.toml: take data that {'it does' if one else 'they do'} not use out of `depends_on`, "
        f"or mark {it} `keep = true`, to be left while the data changes. Then:",
        f"  chartbook run{here}",
    ]


def said_whole(older: Iterable[Older], here: str = "") -> str:
    """Both, as one text: for a problem of ``chartbook run --check``, and for the refusal of a snapshot."""
    older = list(older)
    return "\n".join([*said(older), *to_do(older, here)])
