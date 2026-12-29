"""The lineage of a pipeline: every snapshot upstream of it, walked through the pins, and checked.

A snapshot records what its pipeline was pinned to (``inputs``): for each
dependency, the commit and time of the snapshot pinned and one hash over
everything pinned from it (``pinned_hash``). Those snapshots record
theirs, and so on up: a graph whose every edge is a hash. :func:`walk`
follows it up from a pipeline's own lockfile and checks each edge:

- the snapshot an edge names is in the store and can be read;
- what was pinned from it is what it holds: each asset at its hash, for
  the pipeline's own lockfile (:func:`chartbook.snapshot.lineage_gaps`);
  the hash over everything pinned, recomputed from the snapshot as a pin
  would make it, for a snapshot's recorded input;
- each snapshot's recorded inputs cover every dependency its own manifest
  declares, the manifest kept with it in the store (a snapshot made before
  snapshots checked their pins may not);
- each asset of each snapshot is in the store, and with ``rehash`` still
  hashes to its name.

A ``git`` dependency is pinned from its clone, not from a snapshot, so the
walk stops there and says so. A snapshot met twice is walked once. Nothing
is written.

:func:`cycle` walks the same graph for another reason: dependencies between
pipelines must form a directed acyclic graph, and a pipeline that depends,
through what it depends on, on itself is refused by ``chartbook run``
and ``chartbook snapshot``, and reported by ``chartbook run --check``.
That walk reads a folder on this machine before the store, so a
cycle is found as soon as it is declared.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from pathlib import Path
import os
from typing import Iterable, Optional, Union

from chartbook import _say, lock, snapshot, tomlfile
from chartbook.refs import AssetRef
from chartbook.store import (
    Store, StoreError, StoreNotAvailableError, default_store, record_companions, what_is_wrong,
)

#: How many snapshots up the walk goes before it stops and says so:
#: deeper than any real graph, and a bound on one a store was made to loop
DEEPEST = 64

#: The most of a snapshot's kept manifest that is read
MANIFEST_LIMIT = 1024 * 1024

#: The most inputs of one snapshot that are walked: more than any pipeline
#: declares, and a bound on a record written to make the walk wide
MOST_INPUTS = 1000


@dataclass
class Node:
    """One pipeline in the lineage: the folder it starts from, or a snapshot upstream.

    Attributes:
        label: How the pipeline below names it: its key in ``[dependencies]``,
            or, at the top, the pipeline's ID.
        pipeline: The pipeline's ID, as its snapshot names it; where no
            snapshot was found, as the lockfile names it, and empty when it
            names none.
        commit: The commit of the snapshot, or of a ``git`` dependency's
            clone.
        made_at: When the snapshot was made.
        kind: ``working`` (the folder the walk starts from), ``snapshot``,
            ``git`` (pinned from a clone; not walked further), ``no_snapshot``
            (a pin that names no snapshot, as one in a lockfile changed by
            hand does), ``nothing`` (nothing pinned),
            ``missing`` (no such snapshot in the store), ``mismatch`` (the
            snapshot is there and does not hold what was pinned) or
            ``unreadable`` (a record that is not one ChartBook wrote).
        gaps: What is wrong at this point of the lineage, one line each.
        children: The pipelines it was pinned to.
        seen: Whether this snapshot was met before in the walk, and is
            shown there.
        checked: How the snapshot's lineage was checked when it was made,
            as its record says: ``pins``, ``deep``, or empty for one made
            before snapshots checked their pins.
        stands_in: Whether the snapshot is one of yours standing in for the
            one the lockfile names, which the store does not have: of the
            same pipeline at the same commit, and holding every pin of it,
            by the same bytes or by the same rows
            (:mod:`chartbook.standins`).
    """

    label: str
    pipeline: str = ""
    commit: str = ""
    made_at: str = ""
    kind: str = "snapshot"
    gaps: list[str] = field(default_factory=list)
    children: list["Node"] = field(default_factory=list)
    seen: bool = False
    checked: str = ""
    tags: list = field(default_factory=list)
    hashes: set = field(default_factory=set, repr=False)
    stands_in: bool = False
    #: Those of its gaps that are a table's display file or preview the store does not have: what no read of its data meets
    of_displays: list[str] = field(default_factory=list, repr=False)
    #: When the snapshot that the pin names was made, where one of yours, made at another time, stands in for it
    named_at: str = field(default="", repr=False)
    #: The snapshot found, as the walk read it: what a read of its assets is handed is checked from it
    taken: object = field(default=None, repr=False, compare=False)

    def to_dict(self) -> dict:
        """The node and everything under it, as JSON can hold it."""
        shown = {"label": self.label, "kind": self.kind}
        for key in ("pipeline", "commit", "made_at"):
            if getattr(self, key):
                shown[key] = getattr(self, key)
        if self.seen:
            shown["seen"] = True
        if self.stands_in:
            shown["stands_in"] = True
        if self.kind == "snapshot":
            shown["checked"] = self.checked or None
            shown["tags"] = list(self.tags)
            shown["let_through"] = list(getattr(self.taken, "let_through", ()))
        shown["gaps"] = list(self.gaps)
        shown["children"] = [child.to_dict() for child in self.children]
        return shown


@dataclass
class Lineage:
    """What :func:`walk` found.

    Attributes:
        root: The pipeline the walk started from, with everything upstream.
        snapshots: How many snapshots were walked.
        rehashed: How many objects were hashed again (with ``rehash``).
    """

    root: Node
    snapshots: int = 0
    rehashed: int = 0

    def gaps(self) -> list[tuple[Node, str]]:
        """Every gap, with the node it is at, from the top down."""
        found: list[tuple[Node, str]] = []

        def visit(node: Node) -> None:
            found.extend((node, gap) for gap in node.gaps)
            for child in node.children:
                visit(child)

        visit(self.root)
        return found

    def apart(self, through: Optional[Iterable[str]] = None) -> list["Apart"]:
        """Each pipeline that this lineage reads at two versions or more, whose data are not the same.

        A report may read one pipeline at one commit while another of its
        dependencies was built on an earlier one. Each pin holds, so it is
        no gap; what the report compares may still not be of one state of
        the data.

        :param through: Only the dependencies of this pipeline that something
            in it is made from, each by its ID; all of them by default.
        """
        only = None if through is None else set(through)
        read: dict[str, list[tuple[Node, str, Node]]] = {}

        def visit(node: Node, reached: str) -> None:
            for child in node.children:
                if node is self.root and only is not None and not only & {child.label, child.pipeline}:
                    continue
                top = reached or child.label
                if child.pipeline and child.commit:
                    read.setdefault(child.pipeline, []).append((node, top, child))
                visit(child, top)

        visit(self.root, "")
        found = []
        for pipeline, edges in sorted(read.items()):
            versions: dict[object, list] = {}
            for edge in edges:
                versions.setdefault(_data_of(edge[2]), []).append(edge)
            if len(versions) > 1:
                in_order = sorted(versions.values(), key=lambda same: max((child.named_at or child.made_at, child.commit) for _, _, child in same))
                found.append(Apart(pipeline, in_order, self.root))
        return found

    def to_dict(self) -> dict:
        return {
            "snapshots": self.snapshots,
            "rehashed": self.rehashed,
            "gaps": len(self.gaps()),
            "root": self.root.to_dict(),
        }


def _data_of(node: Node) -> object:
    """What tells one version of a pipeline from another, as what reads it: the dataframes and models of its snapshot; where there is none to look in, its commit and time."""
    if node.taken is None:
        return node.commit, node.made_at
    assets = getattr(node.taken, "assets", None)
    return frozenset(
        (name, record["content_hash"]) for name, record in (assets if isinstance(assets, dict) else {}).items()
        if isinstance(record, dict) and record.get("content_hash") and lock.in_lockfile(record)
    )


@dataclass
class Apart:
    """One pipeline that a lineage reads at several versions (:meth:`Lineage.apart`).

    Attributes:
        pipeline: Its ID.
        versions: For each version, from the earliest made to the latest,
            who reads it: the node that does, the dependency of the pipeline
            asked about that leads there, and the node that is read.
        root: The pipeline asked about.
    """

    pipeline: str
    versions: list
    root: Node

    def said(self, by_what: str = "") -> str:
        """That it is so, naming who reads which: one sentence, and what may be wrong with it.

        :param by_what: What is made from both, where that is known.
        """
        commits = [same[0][2].commit[:7] for same in self.versions]
        parts = []
        for same, commit in zip(self.versions, commits):
            at = commit if commits.count(commit) == 1 else f"{commit}, made {same[0][2].made_at[:16].replace('T', ' ')},"
            by = dict.fromkeys("this pipeline" if node is self.root else node.pipeline or node.label for node, _, _ in same)
            parts.append(f"{at} by {_say.a_few(by)}")
        return f"{self.pipeline} is read at {_say.count(len(parts), 'version')}: {', and '.join(parts)}. {by_what or 'What uses both'} may rest on data that differ."

    def way(self) -> tuple[str, list[str]]:
        """What brings the versions together: words, and the dependencies to move here once that is done."""
        behind = [edge for same in self.versions[:-1] for edge in same]
        if any(not child.made_at for same in self.versions for _, _, child in same):
            return "They are one again once each is built on the same commit.", []  # pinned from git: nothing says which is the later
        latest = self.versions[-1][0][2]
        others = dict.fromkeys(node.pipeline or node.label for node, _, _ in behind if node is not self.root)
        first = f"{_say.a_few(others)} first {'needs' if len(others) == 1 else 'need'} a new snapshot, built on {latest.commit[:7]} or later. Then, here:" if others else "To read the later one here too:"
        return first, list(dict.fromkeys(top for _, top, _ in behind))


def walk(project_dir: Union[str, Path] = ".", store: Optional[Store] = None, rehash: bool = False) -> Lineage:
    """Walk a pipeline's lineage up from its lockfile, through every snapshot it leads to, and check each edge.

    What is read from the store was written by whoever can write to it, so
    a record that is not what ChartBook writes is a gap where it is met,
    never an error that stops the walk.

    :param project_dir: The pipeline's folder.
    :param store: The store; this user's by default.
    :param rehash: Also hash every asset of every snapshot again, with its
        display file and preview, and every model version a label pinned,
        which reads all their bytes.
    :raises chartbook.snapshot.SnapshotError: If the folder holds no pipeline.
    """
    from chartbook.multi_store import with_dependencies

    directory = Path(project_dir).resolve()
    store = with_dependencies(directory, store)
    pipeline = snapshot.pipeline_in(directory)
    root = Node(label=pipeline, pipeline=pipeline, kind="working")
    locked = None
    displays: list = []
    with store.reading():
        try:
            root.gaps = snapshot.lineage_gaps(directory, store, displays)
            locked = lock.read_lock(directory / lock.LOCK_FILE)
        except StoreNotAvailableError:
            raise  # a store this version does not open stops every command with its one line, this one too
        except Exception as error:  # noqa: BLE001 - a lockfile written by hand: said, not raised
            root.gaps = [f"its lockfile cannot be checked: {error}"]
        found, unreadable = snapshot.readable_snapshots(store)
        walker = _Walker(store, found, unreadable)
        for problem in displays:
            if not problem.is_a_warning:
                root.gaps.append(f"{problem.asset}: {problem.message}")
                walker.said_gone.update(problem.companions)
        try:
            # The folder of each dependency named by its path, which says whose snapshots its pins came from
            folders = {key: declared.get("_resolved_path") for key, declared in lock._read_pipeline(directory)[1].items()}
        except Exception:  # noqa: BLE001 - a manifest that cannot be read: said above, with its lockfile
            folders = {}
        for entry in locked.dependencies if locked is not None else []:
            root.children.append(
                walker.guarded(
                    lambda: walker.from_lockfile(entry, locked.assets_of(entry.get("id")), folders.get(entry.get("id"))), entry  # noqa: B023 - called in this turn of the loop
                )
            )
        lineage = Lineage(root, snapshots=len(walker.visited))
        walker.check_objects(lineage, rehash)
    return lineage


def _text(value: object) -> str:
    """A value of a record as text, if it is text; else empty."""
    return value if isinstance(value, str) else ""


class _Walker:
    """One walk: the store's snapshots, read once, and what has been walked."""

    def __init__(self, store: Store, found: list, unreadable: list):
        self.store = store
        self.found = found
        self.unreadable = unreadable
        #: What the lockfile names of its git and results pins (each asset, and each table's display file and preview), as ``(node, its record)``: no snapshot is walked for them
        self.of_git: list[tuple[Node, dict]] = []
        #: The display files and previews said to be gone at the top, by the check of the pins: not said again below
        self.said_gone: set[str] = set()
        self.visited: dict[str, Node] = {}
        self.extra: dict[str, set] = {}

    def guarded(self, make, entry: object) -> Node:
        """A node made from records anyone may have written: a gap, not an error, if they are not what they should be."""
        try:
            return make()
        except Exception as error:  # noqa: BLE001 - a gap in the graph that says so
            key = entry.get("id") if isinstance(entry, dict) else None
            node = Node(label=_text(key) or "?", kind="unreadable")
            node.gaps.append(f"its record is not one ChartBook wrote ({type(error).__name__}: {error})")
            return node

    def _at(self, commit: str, made_at: str, pipeline: Optional[str] = None) -> list:
        return [
            taken for taken in self.found
            if taken.same_moment(commit, made_at) and (pipeline is None or taken.pipeline == pipeline)
        ]

    def _missing(self, commit: str, made_at: str) -> str:
        why = next((reason for path, reason in self.unreadable if snapshot.is_at(path, commit)), None)
        said = (
            f": a record at that commit cannot be read ({why})" if why
            else " (`store gc` lets old lineage go unless it is run with --keep-lineage)"
        )
        return f"its snapshot at {commit[:7]}, made {made_at}, is not in the store{said}"

    def _stood_in(self, entry: dict, node: Node):
        """The build of yours a snapshot recorded as standing in for the one its pin names (``stood_in``, when it was made), if the store has it; else None."""
        stood = entry.get("stood_in")
        if not isinstance(stood, str) or not stood:
            return None
        pipeline = lock.pinned_pipeline(entry)
        return next(
            (taken for taken in self._at(node.commit, stood) if pipeline is None or taken.pipeline == pipeline), None
        )

    def _missing_both(self, entry: dict, node: Node) -> str:
        """What to say where neither the snapshot a pin names nor the build recorded as standing in for it is in the store."""
        said = self._missing(node.commit, node.made_at)
        stood = entry.get("stood_in")
        if isinstance(stood, str) and stood:
            return f"{said}; nor is the build of {node.commit[:7]}, made {stood}, that stood in for it"
        return said

    def from_lockfile(self, entry: dict, records: dict, folder=None) -> Node:
        """A dependency of the pipeline's own lockfile. Its gaps are the pipeline's, said at the top.

        :param folder: The folder of a ``path`` dependency, as the manifest
            resolves it (:func:`chartbook.lock.pinned_pipeline`).
        """
        key = _text(entry.get("id")) or "?"
        location = entry.get("location") if isinstance(entry.get("location"), dict) else {}
        node = Node(
            label=key, commit=_text(location.get("commit")), made_at=_text(entry.get("snapshot")),
            # As the lockfile names it, where no snapshot of it is found to: a git pin, a gap
            pipeline=_text(entry.get("pinned_from")) or _text(location.get("pipeline")),
        )
        hashed = {
            asset_id: record for asset_id, record in records.items()
            if isinstance(record, dict) and _text(record.get("content_hash"))
        }
        if location.get("kind") == "git" or (entry.get("mode") == "results" and not node.made_at):
            for record in hashed.values():
                self.of_git.append((node, record))
                self.of_git += [
                    (node, companion) for which, part in record_companions(record)
                    if (companion := snapshot.companion_record(record, which, part)) is not None
                ]
        if location.get("kind") == "git":
            node.kind = "git"
            if entry.get("mode") == "results":
                node.hashes = {r["content_hash"] for r in hashed.values()}
            return node
        if entry.get("mode") == "results" and not node.made_at:
            node.kind = "results"
            node.hashes = {r["content_hash"] for r in hashed.values()}
            return node
        if not hashed and not lock.names_a_snapshot(entry):
            node.kind = "nothing"
            node.gaps.append("nothing of it is pinned yet")
            return node
        if not (node.commit and node.made_at):
            node.kind = "no_snapshot"
            return node
        # With nothing of it in the lockfile (its assets are all drawn anew
        # by every build), the snapshot its entry names is what was read
        plain = [record for record in hashed.values() if not (record.get("ref") or {}).get("rev")]
        labels = {record["content_hash"] for record in hashed.values() if (record.get("ref") or {}).get("rev")}
        at = self._at(node.commit, node.made_at, lock.pinned_pipeline(entry, folder))
        held = [
            taken for taken in at
            if all(taken.content().get(snapshot.local_name(record)) == record["content_hash"] for record in plain)
        ]
        if not held and not at:
            # The snapshot the lockfile names is not here. One of yours of
            # that commit that meets every pin of it stands in, as for
            # `chartbook lock inputs --check`: what is read is read from it
            from chartbook import standins

            stood = standins.find(entry, hashed, self.store, self.found, folder)
            if stood.stands_in:
                node.stands_in = True
                return self._up(node, stood.snapshot, depth=1, labels=labels)
        if not held:
            node.kind = "missing" if not at else "mismatch"
            return node
        return self._up(node, held[0], depth=1, labels=labels)

    def _from_input(self, key: str, entry: dict, depth: int) -> Node:
        """A dependency a snapshot recorded among its inputs."""
        location = entry.get("location") if isinstance(entry.get("location"), dict) else {}
        node = Node(
            label=key, commit=_text(location.get("commit")), made_at=_text(entry.get("snapshot")),
            # As the lockfile names it, where no snapshot of it is found to: a git pin, a gap
            pipeline=_text(entry.get("pinned_from")) or _text(location.get("pipeline")),
        )
        if location.get("kind") == "git":
            node.kind = "git"
            return node
        if entry.get("mode") == "results" and not node.made_at:
            node.kind = "results"
            return node
        pipeline = lock.pinned_pipeline(entry)
        expected = entry.get("pinned_hash")
        if not expected and lock.names_a_snapshot(entry):
            # Nothing of it was in the lockfile (its assets are all drawn anew
            # by every build): the snapshot the entry names is what was read
            at = self._at(node.commit, node.made_at, pipeline)
            if not at:
                yours = self._stood_in(entry, node)
                if yours is not None:
                    node.stands_in = True
                    return self._up(node, yours, depth)
                node.kind = "missing"
                node.gaps.append(self._missing_both(entry, node))
                return node
            return self._up(node, at[0], depth)
        if not expected:
            node.kind = "nothing"
            return node
        if not isinstance(expected, str):
            raise TypeError(f"its pinned_hash is {type(expected).__name__}, not text")
        if not (node.commit and node.made_at):
            node.kind = "no_snapshot"
            node.gaps.append(
                "its pin named no snapshot, so nothing says which commit its bytes came from"
            )
            return node
        at = self._at(node.commit, node.made_at, pipeline)
        if not at:
            # The snapshot that recorded this input read a build of its maker's own in the
            # place of the one pinned, having checked that it met every pin: the lineage
            # goes on up from that build
            yours = self._stood_in(entry, node)
            if yours is not None:
                node.stands_in = True
                return self._up(node, yours, depth)
        matching = []
        claims_only = entry.get("mode") == "results"
        for taken in at:
            made, labels = self._pinned_hash(taken, key, expected, claims_only=claims_only)
            if made == expected:
                matching.append((taken, labels))
        if not matching:
            node.kind = "missing" if not at else "mismatch"
            if not at:
                node.gaps.append(self._missing_both(entry, node))
            else:
                unlisted = getattr(self, "listing_error", "")
                said = f"; the store's objects could not be listed ({unlisted})" if unlisted else ""
                node.gaps.append(
                    f"the hash recorded over what was pinned from its snapshot at {node.commit[:7]} is "
                    f"{expected[:19]}…, and that snapshot gives another: what was pinned is not what it "
                    f"holds (or a version one of its labels names is no longer in the store){said}"
                )
            return node
        taken, labels = matching[0]
        return self._up(node, taken, depth, labels=labels)

    def _up(self, node: Node, taken, depth: int, labels: frozenset = frozenset()) -> Node:
        """A snapshot found: what it is, whether its inputs are complete, and what it was pinned to."""
        node.kind = "snapshot"
        node.taken = taken
        node.named_at = node.made_at
        node.pipeline, node.commit, node.made_at = taken.pipeline, taken.commit, taken.made_at
        recorded = (taken.built_with or {}).get("lineage") if isinstance(taken.built_with, dict) else None
        node.checked = recorded if recorded in ("pins", "deep") else ""
        node.tags = list(taken.tags or [])
        node.hashes = {h for h in taken.content().values() if isinstance(h, str) and h} | set(taken.companion_content().values()) | set(labels)
        if depth > DEEPEST:
            node.gaps.append(f"the walk stops here, {DEEPEST} snapshots up: the store may have been made to loop")
            return node
        place = str(taken.path)
        if place in self.visited:
            if labels:
                self.visited[place].hashes.update(labels)
            node.seen = True
            return node
        self.visited[place] = node
        listed = taken.inputs if isinstance(taken.inputs, list) else []
        inputs = {
            entry["id"]: entry for entry in listed[:MOST_INPUTS]
            if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry.get("id")
        }
        if len(listed) > MOST_INPUTS:
            node.gaps.append(f"its record lists {len(listed)} inputs; the first {MOST_INPUTS} are walked")
        declared, why = self._declared(taken)
        if declared is None:
            node.gaps.append(why)
        else:
            for key in sorted(declared - set(inputs)):
                node.gaps.append(
                    f"its manifest declares the dependency {key!r}, and the snapshot records no pin of "
                    f"it: it was made before snapshots checked their pins, or from a lockfile that did "
                    f"not list it"
                )
        for key, entry in sorted(inputs.items()):
            node.children.append(self.guarded(lambda: self._from_input(key, entry, depth + 1), entry))  # noqa: B023 - called in this turn of the loop
        return node

    def _declared(self, taken) -> tuple[Optional[set], str]:
        """The dependencies the snapshot's own manifest declares, as kept with it; None, and why, if that cannot be known."""
        documents = taken.documents
        if not isinstance(documents, dict) or not isinstance(documents.get("content_hash"), str):
            return None, (
                "its manifest is not kept with it (it was made before snapshots kept their documents), "
                "so whether its inputs are complete cannot be checked"
            )
        try:
            kept = self.store.files(documents["content_hash"], taken.pipeline, snapshot=(taken.commit, taken.made_at)).by_relative()
            manifest = kept.get("chartbook.toml")
            if manifest is None:
                raise StoreError("its documents keep no chartbook.toml")
            raw = tomlfile.loads(tomlfile.text_of(snapshot._read_regular_file(Path(manifest), MANIFEST_LIMIT)))
        except (OSError, ValueError, StoreError, UnicodeDecodeError, RecursionError) as error:
            return None, f"its manifest kept with it cannot be read ({error}), so whether its inputs are complete cannot be checked"
        dependencies = raw.get("dependencies")
        return (set(dependencies) if isinstance(dependencies, dict) else set()), ""

    def _pinned_hash(
        self, taken, key: str, expected: Optional[str] = None, *, claims_only: bool = False
    ) -> tuple[Optional[str], frozenset]:
        """The hash over everything a pin of this snapshot under this key would hold, as ``chartbook lock inputs`` makes it; and the label versions in it.

        When a label's version is named by more than one object (anyone who
        can write to the store can add one), each reading is tried, and the
        one that gives *expected* is taken. With *claims_only*, only what a
        ``mode = "results"`` pin holds is hashed (:func:`chartbook.lock.in_results_mode`).
        """
        import itertools

        every = {}
        for name in sorted(taken.assets):
            record = snapshot.renamed(taken.assets[name], key)
            every[record["id"]] = record
        if claims_only:
            results = {asset_id: record for asset_id, record in every.items() if lock.in_results_mode(record)}
            return lock.pinned_hash(results.values()), frozenset()
        labelled = self._label_records(taken, key)
        choices = [[(label_id, record) for record in options] for label_id, options in sorted(labelled.items())]
        # As a lockfile holds it now, the assets code reads
        # (lock.in_lockfile); then as a lockfile of version 1 held it, every
        # asset, which is what a snapshot made from one recorded
        held = {asset_id: record for asset_id, record in every.items() if lock.in_lockfile(record)}
        first = None
        for records in (held, every) if expected is not None and len(held) != len(every) else (held,):
            made = None
            for picked in itertools.islice(itertools.product(*choices), 64):
                trial = {**records, **dict(picked)}
                made = lock.pinned_hash(trial.values())
                if expected is None or made == expected:
                    return made, frozenset(record["content_hash"] for _, record in picked)
            if not choices:
                made = lock.pinned_hash(records.values())
            if first is None:
                first = made
        return first, frozenset()

    def _label_records(self, taken, key: str) -> dict:
        """The records a pin may have made of the snapshot's labels, by ID, each with the readings possible.

        As :func:`chartbook.snapshot.label_records` makes them. Each label
        names the start of a version's hash. The version is looked for among
        the snapshots this walk read (never the store's records again, so
        one that cannot be read does not stop it); failing that, among the
        store's objects. Only versions whose bytes are in the store count,
        as at pin time; a label with none is left out, as a pin leaves it.
        """
        records: dict[str, list] = {}
        labels = taken.labels if isinstance(taken.labels, dict) else {}
        for name, named in sorted(labels.items()):
            if not isinstance(named, dict) or name not in taken.assets:
                continue
            versions = None
            for label, start in sorted(named.items()):
                start = str(start).split(":", 1)[-1]
                if len(start) < 12:
                    continue
                if versions is None:
                    versions = {
                        content_hash for content_hash, _ in snapshot.versions_of_pipeline(
                            self.store, taken.pipeline, taken.subdirectory, name, found=self.found
                        )
                    }
                named_hashes = {h for h in versions if h.split(":", 1)[-1].startswith(start)}
                if not named_hashes:
                    named_hashes = {h for h in self._objects() if h.split(":", 1)[-1].startswith(start)}
                options = []
                for content_hash in sorted(named_hashes):
                    try:
                        if not self.store.has(content_hash, taken.pipeline):
                            continue
                    except (StoreError, OSError, ValueError):
                        continue
                    record = {k: v for k, v in snapshot.renamed(taken.assets[name], key).items() if k != "trained_on"}
                    ref = dataclasses.replace(AssetRef.from_dict(record["ref"]), rev=label)
                    options.append({**record, "id": str(ref), "ref": ref.to_dict(), "label": label, "content_hash": content_hash})
                if options:
                    records[options[0]["id"]] = options
        return records

    def _objects(self) -> set:
        """Every object's hash in the store, listed once a walk needs it."""
        if not hasattr(self, "_listed"):
            self.listing_error = ""
            try:
                self._listed = set(self.store.hashes())
            except (StoreError, OSError, ValueError) as error:
                self._listed = set()
                self.listing_error = str(error)
        return self._listed

    def check_objects(self, lineage: Lineage, rehash: bool) -> None:
        """Each walked snapshot's assets, with their display files and previews, and each label version pinned: in the store, and with ``rehash``, still what their names say.

        Asked of each snapshot's own pipeline: an asset of a pipeline is
        read from that pipeline's own snapshots, never from another's copy
        of the same bytes, so another's copy does not make it present here.
        """
        owners: dict[tuple, list[Node]] = {}
        for node in self.visited.values():
            for content_hash in sorted(node.hashes):
                owners.setdefault((node.pipeline or "", content_hash), []).append(node)
        present: dict[str, list] = {}
        for (pipeline, content_hash), nodes in sorted(owners.items()):
            try:
                there = self.store.has(content_hash, pipeline or None)
            except (StoreError, OSError, ValueError):
                there = False
            if there:
                present.setdefault(pipeline, []).append(content_hash)
                continue
            for node in nodes:
                drawn = node.taken is not None and content_hash not in node.taken.asset_hashes() and content_hash in node.taken.companion_content().values()
                if drawn and content_hash in self.said_gone:
                    continue
                gap = f"holds {content_hash[:19]}…, which the store does not have"
                if drawn:
                    of = next(
                        (f"{which} file of {name}, {part.get('path') or ''}".rstrip(", ") for name, record in sorted(node.taken.assets.items())
                         for which, part in record_companions(record) if part.get("content_hash") == content_hash), "display file",
                    )
                    gap = (
                        f"{gap}: the {of}. Its data is there. A new snapshot of {node.pipeline or 'that pipeline'} has the file, and then "
                        f"`chartbook lock inputs --update` takes it"
                    )
                node.gaps.append(gap)
                if drawn:
                    node.of_displays.append(gap)
        if not rehash:
            return
        # Each snapshot's assets as a read of them is handed them: that
        # snapshot's own copy, by the asset's name (:func:`chartbook.resolve.read_name`).
        # Another copy of the same bytes, whole in an older snapshot or under
        # another asset's name, is not what that read opens. A file is read
        # once, however many snapshots name it where it is
        read: dict = {}
        checked: dict[str, set] = {}
        for node in self.visited.values():
            taken = node.taken
            if taken is None or not isinstance(taken.assets, dict):
                continue
            for name, record in sorted(taken.assets.items()):
                content_hash = record.get("content_hash") if isinstance(record, dict) else None
                if content_hash not in present.get(node.pipeline or "", ()):
                    continue  # not in the store: said above
                message = self._handed_is_wrong(node, record, read)
                checked.setdefault(node.pipeline or "", set()).add(content_hash)
                if message is not None:
                    node.gaps.append(f"holds {content_hash[:19]}… as {name}, which is not what its name says: {message}")
            for name, record in sorted(taken.assets.items()):
                for which, part in record_companions(record):
                    companion = snapshot.companion_record(record, which, part)
                    if companion is None or part["content_hash"] not in present.get(node.pipeline or "", ()):
                        continue
                    message = self._handed_is_wrong(node, companion, read)
                    checked.setdefault(node.pipeline or "", set()).add(part["content_hash"])
                    if message is not None:
                        node.gaps.append(
                            f"holds {part['content_hash'][:19]}… as the {which} file of {name}, which is not what its name says: {message}"
                        )
        of_pins = set()
        for node, record in self.of_git:
            # As its pin names it: one the store does not have is said at the top, by the check of the pins
            if not self.store.has(record["content_hash"], node.pipeline or None):
                continue
            of_pins.add((node.pipeline, record["content_hash"]))
            message = self._handed_is_wrong(node, record, read)
            if message is not None:
                asset, _, which = str(record.get("id")).partition("#")
                what = f"the {which} file of {asset}" if which else asset
                node.gaps.append(f"{what}, pinned at {record['content_hash'][:19]}…, is not what its name says: {message}")
        # What no snapshot's own asset names, a model version a label pinned: as the store hands it by its hash
        for pipeline, hashes in sorted(present.items()):
            rest = [content_hash for content_hash in hashes if content_hash not in checked.get(pipeline, ())]
            if not rest:
                continue
            for problem in (self.store.verify(rest, pipeline) if pipeline else self.store.verify(rest)):
                for node in owners.get((pipeline, problem.content_hash), []):
                    node.gaps.append(f"holds {problem.content_hash[:19]}…, which is not what its name says: {problem.message}")
        lineage.rehashed = sum(len(hashes) for hashes in present.values()) + len(of_pins)

    def _handed_is_wrong(self, node: Node, record: dict, read: dict) -> Optional[str]:
        """What is wrong with the copy of one asset of a walked snapshot that a read of it is handed, reading every byte; None if nothing is.

        :param read: What each file read so far hashed to, by where it is.
        """
        from chartbook import hashing
        from chartbook.resolve import read_name

        content_hash = record["content_hash"]
        taken = node.taken if node.taken is not None else node  # a git pin's node names its commit alone
        try:
            kept = snapshot.files_where_whole(
                self.store, record, node.pipeline or None, read_name(record), (taken.commit or None, taken.made_at or None)
            )
        except (StoreError, OSError, ValueError, KeyError, TypeError) as error:
            return str(error)
        if not kept.files or any(not file.content_hash for file in kept.files):
            # An object no pipeline owns lists no hashes of its files: it is hashed whole
            return what_is_wrong(content_hash, kept.home)
        entries = []
        for file in kept.files:
            key = str(file.location)
            if key not in read:
                try:
                    read[key] = hashing.format_hash(hashing.HashCache().file_hex(Path(file.location)))  # fresh, so every byte is read
                except OSError as error:
                    read[key] = error
            actual = read[key]
            if isinstance(actual, OSError):
                return f"{file.path} cannot be read: {actual}"
            if actual != file.content_hash:
                return f"{file.path} is no longer what its record says (now {actual})"
            entries.append(hashing.FileEntry(file.relative, file.size_bytes, file.content_hash))
        made = entries[0].content_hash if kept.single else hashing.hash_listing(entries).content_hash
        if made != content_hash:
            return f"its record's files make {made}, not its hash: the record is not one a store wrote"
        return None


@dataclass
class Edge:
    """One pipeline depending on another, as met on the way to and round a cycle.

    Attributes:
        pipeline: The ID of the pipeline that depends.
        dependency: The ID of the pipeline it depends on.
        key: The key ``pipeline`` declares it under in ``[dependencies]``.
        where: Where the dependency was read: the manifest that declares it,
            or the snapshot whose record lists it among its inputs.
    """

    pipeline: str
    dependency: str
    key: str
    where: str


@dataclass
class Cycle:
    """A cycle :func:`cycle` found, and how the pipeline it started from reaches it.

    Attributes:
        edges: The edges round the cycle, starting at the pipeline in it
            that the walk met first, and ending with the edge back to it.
        way_in: The edges from the pipeline the walk started from down to
            that one; empty when the pipeline is in the cycle itself.
        two_places: ``(ID, folder, folder)`` when the cycle closes on its
            ID in another folder than the one it was met in: two checkouts
            of one repository, or two pipelines that share the ID. None
            otherwise.
    """

    edges: list[Edge]
    way_in: list[Edge] = field(default_factory=list)
    two_places: Optional[tuple] = None


def cycle(
    project_dir: Union[str, Path] = ".",
    store: Optional[Store] = None,
    follow_pins: bool = True,
    pipeline: Optional[str] = None,
    git_cache=None,
    lockfiles: Optional[dict] = None,
    shared: Optional[dict] = None,
    members: Optional[dict] = None,
    through: Optional[Iterable[str]] = None,
) -> Optional[Cycle]:
    """The first cycle among the pipelines upstream of this one, with the way to it; None if there is none.

    Dependencies between pipelines form a directed graph, and it has to be
    acyclic: a pipeline that depends, through what it depends on, on itself
    has no order to be built in, and its snapshot would carry itself in its
    lineage. The graph is walked from the pipeline's folder, each edge read
    from where it is best known:

    - a dependency whose folder is on this machine (a ``path`` one, or one
      named by the ID of a pipeline in *members*): that folder's own
      ``[dependencies]``, so a cycle is found as soon as it is declared,
      and the snapshot its pin names as well, since ``pin`` does not move
      a pin whatever the folder says now;
    - a ``git`` dependency, and one named by its ID that was got from its
      repository: its copy at the commit its pin names, if it is fetched;
    - any other (named by its ID, or a folder not on this machine): the
      snapshot its pin names, and what that snapshot recorded it was
      pinned to (a snapshot, or a clone that is fetched here), and so on
      up through the store.

    A pipeline is known by its ID, so one met as a folder and again as a
    snapshot is one node, and a cycle is a pipeline met again on the way up
    from itself. An ID names one pipeline: two folders, or two snapshots,
    under one ID are that pipeline (two clones or worktrees of one
    repository are). A copy that kept its original's ID and reads the
    original depends on itself; where the cycle closes on its ID in
    another folder (``two_places``), it names both, and says what to do
    whether they are one pipeline or two. A folder or a snapshot walked once is not walked again
    unless something above it is reachable from it, which is a cycle.
    Nothing is said of what cannot be read here: a dependency with no pin
    and no folder, a ``git`` one not fetched, a folder whose manifest or
    lockfile cannot be read, or a record in the store that is not one
    ChartBook wrote. ``chartbook run --check`` and ``chartbook lock inputs`` say what is
    wrong with those.

    :param project_dir: The pipeline's folder.
    :param store: The store; this user's by default.
    :param follow_pins: Whether to read the store for what the pins name.
        False keeps the walk to the folders on this machine, for a check
        that must not use the network.
    :param pipeline: What to call the pipeline walked from; its own ID by
        default. ``chartbook run`` names a ``git`` dependency's working
        copy by the key it is declared under, as the pipeline that declares
        it does.
    :param git_cache: Where ``git`` dependencies are fetched to; this
        user's by default.
    :param lockfiles: Lockfiles as they would be written, by the folder
        they belong to, read in place of the files there: ``chartbook run``
        walks the pins it is about to make before it makes them. A ``git``
        dependency's folder is its working copy, where ``chartbook run``
        builds and pins it.
    :param shared: A dict that walks share, so that the store is read
        once for all of them. A caller that writes snapshots between walks
        sets ``shared["may_be_old"]``: a walk then reads the store again
        when a pin names a snapshot the reading lacks, once for each.
    :param through: The keys of the pipeline's own ``[dependencies]`` to
        walk from; all of them by default. A pin's guard walks from those it
        pins or moves: a cycle reached only through what was pinned before
        is not that pin's doing.
    :param members: The pipelines of a run or a catalog, their folders by
        their IDs. A dependency named by the ID of one is followed through
        its folder, as a ``path`` dependency is: that is what the run
        builds, pins and makes a snapshot of.
    :raises chartbook.snapshot.SnapshotError: If the folder holds no pipeline.
    :raises ValueError: If the pipeline's own ``[dependencies]`` is malformed.
    """
    from chartbook.manifest import validate_dependencies

    directory = Path(project_dir).resolve()
    root = pipeline or snapshot.pipeline_in(directory)
    if follow_pins:
        from chartbook.multi_store import with_dependencies

        store = with_dependencies(directory, store)
    finder = _Finder(store, follow_pins, git_cache, lockfiles, shared, members)
    # The pipeline's own table is read as the command would read it: an
    # error in it is the command's to say, where one upstream is passed over
    validate_dependencies(snapshot._read_manifest_file(directory).get("dependencies") or {}, directory)
    #: The pipelines on the way down, by ID, and where each was met
    chain: list[str] = [root]
    places: list[object] = [directory]
    walk_from = None if through is None else set(through)
    edges: list[Edge] = []
    #: Every pipeline reachable from each folder or snapshot walked, by what
    #: names that place, once its walk is done
    reach: dict[str, set] = {}

    def visit(source: object, place: str) -> tuple[Optional[Cycle], set]:
        below: set = set()
        if len(chain) > DEEPEST:
            return None, below  # not recorded: a shorter way to it may still walk it
        for edge, child, named in finder.children(chain[-1], source):
            if walk_from is not None and len(chain) == 1 and edge.key not in walk_from:
                continue
            if edge.dependency in chain:
                at = chain.index(edge.dependency)
                return Cycle(edges[at:] + [edge], edges[:at], _two_places(edge.dependency, places[at], child)), below
            below.add(edge.dependency)
            known = reach.get(named)
            if known is not None and not (known & set(chain)):
                below |= known  # walked already, and nothing above here is reachable from it
                continue
            chain.append(edge.dependency)
            places.append(child)
            edges.append(edge)
            found, theirs = visit(child, named)
            chain.pop()
            places.pop()
            edges.pop()
            if found is not None:
                return found, below
            below |= theirs
        reach[place] = below
        return None, below

    found, _ = visit(directory, str(directory))
    return found


def _two_places(pipeline: str, one: object, other: object) -> Optional[tuple]:
    """Where a cycle closes on its ID, when that is another folder than the one it was met in: ``(ID, folder, folder)``; None otherwise."""
    if not (isinstance(one, Path) and isinstance(other, Path)):
        return None
    one, other = Path(one).resolve(), Path(other).resolve()
    if _same_folder(str(one), str(other)):
        return None
    return (pipeline, one, other)


def two_places_said(pipeline: str, one: Path, other: Path) -> str:
    """What to say of an ID met in one folder and again in another: both, and what to do either way."""
    return (
        f"{pipeline} is met in {one} and again in {other}, and an ID names one pipeline. If they are one "
        f"pipeline, as two checkouts of one repository are, take one of these dependencies out. If they are "
        f"two pipelines that share the ID (one kept another's `[project] id` or `repo_url`, say), give one of "
        f"them an ID of its own with `[project] id` in its chartbook.toml."
    )


def _same_folder(one: str, other: str) -> bool:
    """Whether two paths are one folder, on a disk that may not tell case apart too."""
    if one == other:
        return True
    try:
        return os.path.samefile(one, other)
    except OSError:
        return False


def explain_cycle(found: Cycle) -> str:
    """The edges to and round a cycle, one line each with where it was read, and what to do about it."""
    lines = []
    for edge in [*found.way_in, *found.edges]:
        named = "" if edge.key == edge.dependency else f" (as {edge.key!r})"
        lines.append(f"  {edge.pipeline} depends on {edge.dependency}{named}: {edge.where}")
    if found.two_places is not None:
        lines.append(two_places_said(*found.two_places))
        return "\n".join(lines)
    lines.append(
        "Dependencies between pipelines must form a graph with no cycles. Take one of these out of its "
        "[dependencies]; where a snapshot records it, that pipeline makes a new snapshot, and what pins "
        "it runs `chartbook lock inputs --update`."
    )
    return "\n".join(lines)


def cycle_lead(found: Cycle) -> str:
    """How a cycle is announced, after the name of the pipeline walked from: who is in it, in one clause."""
    if found.way_in:
        return (
            "a pipeline it depends on depends on itself" if len(found.edges) == 1
            else "pipelines it depends on depend on each other"
        )
    return "it depends on itself" if len(found.edges) == 1 else "these pipelines depend on each other"


class _Finder:
    """Where each pipeline's dependencies are read from, for :func:`cycle`: folders here, and the store once it is needed."""

    def __init__(
        self, store: Optional[Store], follow_pins: bool, git_cache=None, lockfiles: Optional[dict] = None,
        shared: Optional[dict] = None, members: Optional[dict] = None,
    ):
        self.store = store
        self.follow_pins = follow_pins
        self.git_cache = git_cache
        #: A folder's lockfile as it would be written, read in place of its file
        self.lockfiles = {Path(folder).resolve(): locked for folder, locked in (lockfiles or {}).items()}
        #: The store's snapshots, once read; shared between walks when the caller says so
        self.shared = shared if shared is not None else {}
        #: The folders of the pipelines a run builds, by their IDs
        self.members = {pipeline: Path(folder).resolve() for pipeline, folder in (members or {}).items()}
        #: Whether this walk read the store itself, rather than taking another walk's reading
        self.read_here = False

    def children(self, pipeline: str, source: object) -> list[tuple[Edge, object, str]]:
        """Each dependency of a pipeline as ``(edge, where to read its own from, what names that place)``.

        *source* is the pipeline's folder, the snapshot it was met as, or
        None for one known by its ID alone, which has nothing to read.
        """
        try:
            if isinstance(source, Path):
                return self._from_folder(pipeline, source)
            if isinstance(source, snapshot.Snapshot):
                return self._from_snapshot(pipeline, source)
        except Exception:  # noqa: BLE001 - a folder or a record that is not as it should be: not this walk's to say
            return []
        return []

    def _from_folder(self, pipeline: str, folder: Path) -> list:
        from chartbook.manifest import validate_dependencies
        from chartbook.resolve import MANIFEST_NAME

        raw = snapshot._read_manifest_file(folder)
        dependencies = validate_dependencies(raw.get("dependencies") or {}, folder)
        try:
            on_file = lock.read_lock(folder / lock.LOCK_FILE)
        except lock.LockError:
            on_file = None  # `chartbook lock inputs` says so; its pins cannot be followed
        would_be = self.lockfiles.get(folder.resolve())

        def by_key(locked) -> dict:
            return {
                entry["id"]: entry for entry in (locked.dependencies if locked is not None else [])
                if isinstance(entry, dict) and isinstance(entry.get("id"), str)
            }

        filed = by_key(on_file)
        pinned = by_key(would_be) if would_be is not None else filed
        where = f"declared in {folder / MANIFEST_NAME}"
        children = []
        for key in sorted(dependencies):
            # A pin the run would make, and has not: said as such
            new = would_be is not None and pinned.get(key) != filed.get(key)
            try:
                children.extend(self._declared(pipeline, folder, key, dependencies[key], pinned.get(key) or {}, where, new))
            except Exception:  # noqa: BLE001 - one that cannot be read here; the others are still followed
                continue
        return children

    def _declared(self, pipeline: str, folder: Path, key: str, entry: dict, listed: dict, where: str, new: bool = False) -> list:
        """One entry of a folder's ``[dependencies]``, as the edges it gives.

        A ``git`` dependency, and one named by its ID that was got from its
        repository, is read from its copy at the commit its pin names. A
        dependency whose folder is here (a ``path`` one, or one named by
        the ID of a pipeline of the run) is read from that folder, and from
        the snapshot its pin names too: ``pin`` does not move a pin, so the
        pipeline is built from that snapshot, whatever its folder says now.
        Any other is read from the snapshot its pin names. *new* says the
        pin is one the run would make, not one in the lockfile.
        """
        from chartbook.config import clone_url_for, get_default_host
        from chartbook.gitcache import default_git_cache, local_url
        from chartbook.identity import derive_pipeline_id
        from chartbook.manifest import resolve_project_type
        from chartbook.resolve import MANIFEST_NAME

        location = listed.get("location") if isinstance(listed.get("location"), dict) else {}
        if "git" in entry or (entry.get("_store") and location.get("kind") == "git"):
            # Fetched at the commit its pin names, or nothing of it is here
            commit = _text(location.get("commit"))
            if "git" in entry:
                url = local_url(entry["git"], folder)
            else:
                # Got from its repository by its ID, as `pin` finds that repository
                url = (entry.get("repository") if entry.get("_repository") else None) or clone_url_for(
                    entry["_store"], get_default_host()
                )
            cache = self.git_cache if self.git_cache is not None else default_git_cache()
            # Its working copy, where `chartbook run` builds and pins it, else its checkout
            checkout = cache.files(url, commit) if commit and url else None
            if checkout is None and entry.get("_store"):
                checkout = self._clone_of(entry["_store"], commit)  # the default host may have moved since
            if checkout is None or not (checkout / MANIFEST_NAME).is_file():
                return [(Edge(pipeline, entry["_store"], key, where), None, f"id:{entry['_store']}")] if entry.get("_store") else []
            project = snapshot._read_manifest_file(checkout).get("project")
            project = project if isinstance(project, dict) else {}
            # A checkout's folder is named after a commit, so only an ID the
            # manifest gives means something; else the ID it was named by, or
            # the key it is declared under, as `chartbook run` names it
            named = derive_pipeline_id(project, checkout) if project.get("id") else (entry.get("_store") or key)
            return [(Edge(pipeline, named, key, where), checkout, str(checkout))]
        children = []
        there = (
            Path(entry["_resolved_path"]).resolve() if entry.get("_resolved_path")
            else self.members.get(entry.get("_store")) if entry.get("_store")
            else None
        )
        if there is not None and (there / MANIFEST_NAME).is_file():
            theirs = snapshot._read_manifest_file(there)
            if resolve_project_type(theirs, source=str(there / MANIFEST_NAME)) != "pipeline":
                return []  # a catalog: `chartbook run --check` says so
            project = theirs.get("project")
            named = derive_pipeline_id(project if isinstance(project, dict) else {}, there)
            children.append((Edge(pipeline, named, key, where), there, str(there)))
        # The snapshot its pin names, if the store has it
        taken = self._pinned(
            _text(location.get("commit")),
            _text(listed.get("snapshot")),
            lock.pinned_pipeline(listed, there),
        )
        if taken is not None:
            at = _text(taken.commit)[:7]
            said = f"{where}; it would now be pinned to its snapshot at {at}" if new else f"{where}; pinned to its snapshot at {at}"
            children.append((Edge(pipeline, taken.pipeline, key, said), taken, str(taken.path)))
        elif entry.get("_store") and not children:
            children.append((Edge(pipeline, entry["_store"], key, where), None, f"id:{entry['_store']}"))
        return children

    def _clone(self, url: str, commit: str) -> Optional[Path]:
        """A repository's copy at a commit, if it is fetched here: its working copy, else its checkout."""
        from chartbook.gitcache import default_git_cache

        cache = self.git_cache if self.git_cache is not None else default_git_cache()
        return cache.files(url, commit) if url and commit else None

    def _clone_of(self, pipeline_id: str, commit: str) -> Optional[Path]:
        """A copy at a commit, in the git cache, of the repository whose manifest names this ID; None if there is none.

        For one got from its repository by its ID: its lockfile records no
        address, which is worked out from the default host, and that may
        have changed since the pin, which stays where it was. A commit and
        the ID its manifest gives are enough to find it. Working copies
        come first, as ``chartbook run`` builds and pins one there.
        """
        import os
        import re

        from chartbook.gitcache import CHECKOUTS_DIR, WORK_DIR, default_git_cache
        from chartbook.resolve import MANIFEST_NAME

        if not (pipeline_id and re.fullmatch(r"[0-9a-f]{40}", commit or "")):
            return None
        cache = self.git_cache if self.git_cache is not None else default_git_cache()
        for top in (Path(cache.root) / WORK_DIR, Path(cache.root) / CHECKOUTS_DIR):
            # Down the repositories' folders (host/owner/name, or a cache that
            # laid a repository on this disk out under its whole path), never
            # into a copy's own files
            stack = [(top, 0)]
            while stack:
                folder, depth = stack.pop()
                try:
                    entries = list(os.scandir(folder))
                except OSError:
                    continue
                for found in entries:
                    if not found.is_dir(follow_symlinks=False):
                        continue
                    if found.name == commit:
                        there = Path(found.path)
                        try:
                            project = snapshot._read_manifest_file(there).get("project") if (there / MANIFEST_NAME).is_file() else None
                        except Exception:  # noqa: BLE001 - a copy whose manifest cannot be read names nothing
                            project = None
                        if isinstance(project, dict) and project.get("id") == pipeline_id:
                            return there
                    elif depth < 64 and not re.fullmatch(r"[0-9a-f]{40}", found.name):
                        stack.append((Path(found.path), depth + 1))
        return None

    def _from_snapshot(self, pipeline: str, taken) -> list:
        listed = taken.inputs if isinstance(taken.inputs, list) else []
        where = f"recorded by the snapshot of {pipeline} at {_text(taken.commit)[:7]}, made {_text(taken.made_at)[:10]}"
        children = []
        for entry in listed[:MOST_INPUTS]:
            try:
                child = self._recorded(pipeline, entry, where)
            except Exception:  # noqa: BLE001 - an input not as ChartBook records one; the others are still followed
                continue
            if child is not None:
                children.append(child)
        return children

    def _recorded(self, pipeline: str, entry: object, where: str):
        """One input a snapshot recorded: the snapshot it names, if the store has it, else the ID it names."""
        if not isinstance(entry, dict) or not _text(entry.get("id")):
            return None
        key = entry["id"]
        location = entry.get("location") if isinstance(entry.get("location"), dict) else {}
        if location.get("kind") == "git":
            # Pinned from a clone, not a snapshot: known by the ID it was
            # named by, else by the key it was declared under, as a folder's
            # fetched git dependency is named; walked through the clone if
            # it is fetched here
            from chartbook.config import clone_url_for, get_default_host
            from chartbook.gitcache import local_url
            from chartbook.identity import derive_pipeline_id
            from chartbook.resolve import MANIFEST_NAME

            named = _text(location.get("pipeline")) or key
            try:
                url = _text(location.get("url"))
                if url and not (Path(url).is_absolute() or ":" in url):
                    url = ""  # a path relative to a folder the record does not name
                elif url:
                    url = local_url(url, Path("/"))
                checkout = self._clone(url, _text(location.get("commit"))) if url else None
                if checkout is None and _text(location.get("pipeline")):
                    # Got from its repository by its ID: the address recorded, else the default host's
                    for candidate in (lambda: _text(location.get("repository")), lambda: clone_url_for(location["pipeline"], get_default_host())):
                        try:
                            checkout = self._clone(candidate() or "", _text(location.get("commit")))
                        except Exception:  # noqa: BLE001 - not an address the git cache takes: the next
                            checkout = None
                        if checkout is not None:
                            break
                    if checkout is None:
                        checkout = self._clone_of(location["pipeline"], _text(location.get("commit")))
                if checkout is not None and (checkout / MANIFEST_NAME).is_file():
                    project = snapshot._read_manifest_file(checkout).get("project")
                    project = project if isinstance(project, dict) else {}
                    named = derive_pipeline_id(project, checkout) if project.get("id") else named
                    return Edge(pipeline, named, key, where), checkout, str(checkout)
            except Exception:  # noqa: BLE001 - no clone to be found from this record: known by its ID
                pass
            return Edge(pipeline, named, key, where), None, f"id:{named}"
        below = self._pinned(_text(location.get("commit")), _text(entry.get("snapshot")), lock.pinned_pipeline(entry))
        if below is not None:
            return Edge(pipeline, below.pipeline, key, where), below, str(below.path)
        if location.get("kind") == "store" and _text(location.get("pipeline")):
            return Edge(pipeline, location["pipeline"], key, where), None, f"id:{location['pipeline']}"
        return None

    def _pinned(self, commit: str, made_at: str, pipeline: Optional[str] = None):
        """The snapshot a pin names, if the store has one whose record names a pipeline."""
        if not (commit and made_at) or not self.follow_pins:
            return None
        if "found" not in self.shared:
            self._read()
        key = (commit, made_at, pipeline)
        while True:
            for taken in self.shared["found"]:
                if taken.same_moment(commit, made_at) and _text(taken.pipeline) and (pipeline is None or taken.pipeline == pipeline):
                    return taken
            missing = self.shared.setdefault("missing", set())
            if self.read_here or not self.shared.get("may_be_old") or key in missing:
                missing.add(key)
                return None
            # Another walk's reading, made before snapshots this pin may name: read once more
            self._read()

    def _read(self) -> None:
        """Read the store's snapshots, for this walk and those it shares with."""
        try:
            store = self.store if self.store is not None else default_store()
            self.shared["found"] = snapshot.readable_snapshots(store)[0]
        except StoreNotAvailableError:
            raise
        except (StoreError, OSError, ValueError):
            self.shared["found"] = []
        #: The pins this reading was found not to have: not read again for
        self.shared["missing"] = set()
        self.read_here = True
