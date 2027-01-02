"""The ``result`` of each command with ``--json``, made from what the command found.

What a command finds in a word or two it gives itself, where it finds it
(``_answer.give(path=...)``). What takes more is made here, out of the
command's way. The same thing has the same key in every answer:
:mod:`chartbook._answer_shapes` says what each key is.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional


def asset_id(text, pipeline: str = "", kind: Optional[str] = None) -> str:
    """An asset's ID in full, ``PIPELINE:KIND/NAME``: a lockfile and an index write a dataframe's without its kind. A pipeline's stays as it is."""
    from chartbook.refs import parse_asset_ref

    text = str(text)
    if not kind and ":" not in text and "#" not in text and not pipeline:
        return text  # a pipeline
    try:
        return parse_asset_ref(text if ":" in text.partition("#")[0] or not pipeline else f"{pipeline}:{text}", kind=kind).explicit_str()
    except ValueError:
        return text


def listed_asset(record: dict) -> dict:
    """One line of a list of assets and pipelines. What nothing says is null."""
    return {
        "id": record["id"], "kind": record["kind"], "pipeline": record.get("pipeline") or (record["id"] if record["kind"] == "pipeline" else None),
        "name": record.get("name") or None, "description": record.get("description") or None,
    }


def read_asset(record: dict) -> dict:
    """A line of ``ls``: the asset, and the snapshot it is read from, or the project's folder that declares it, of which only a claim's and a table's values are hashed."""
    taken, content_hash = record.get("taken"), (record.get("indexed") or {}).get("content_hash")
    return {
        **listed_asset(record), "commit": taken.commit if taken else None, "made_at": taken.made_at if taken else None, "store": record.get("store") or None,
        "content_hash": content_hash if isinstance(content_hash, str) and content_hash else None, "folder": record.get("folder") or None,
    }


def read_dataframe(record: dict) -> dict:
    """A line of ``ls dataframes``: with what the snapshot's index has of the data. ``ls`` leaves that out, which is most of it."""
    indexed = record.get("indexed") or {}
    columns = indexed.get("columns")
    if not (isinstance(columns, list) and all(isinstance(one, dict) and all(isinstance(one.get(key), str) for key in ("name", "dtype")) for one in columns)):
        columns = None  # anyone who can write to the store wrote these
    rows = indexed.get("row_count")
    return {
        **read_asset(record), "row_count": rows if type(rows) is int else None,
        "columns": columns and [{"column": one["name"], "dtype": one["dtype"]} for one in columns],
    }


def problem(one) -> dict:
    """A :class:`chartbook.check.Problem`: where it is and what is wrong, and of a number cited what would be right. Null where it does not apply.

    ``cited`` is the very characters of the text and ``expected`` the same
    with the stored value in their place, so a program can put one for the
    other at ``file`` and ``line``.
    """
    return {
        "file": Path(one.file), "line": one.line, "position": one.position, "section": one.table or None, "field": one.field or None,
        "message": one.told(), "fault": one.fault, "ref": one.ref, "cited": one.cited, "expected": one.expected, "stored_value": one.stored_value,
        "stored_unit": one.stored_unit,
    }


def to_review(pipeline: str, todo: list) -> list:
    """The reviews left to give, as ``review ls`` lists them. What a reviewer did not approve has no line to type: it would approve it as it stands. Nor has what a rule asks a person for, which *why* then says."""
    from chartbook.to_review import REFUSED, WRONG

    def typed(item) -> Optional[str]:
        who = item.by_a_program()
        return None if item.state == REFUSED or (who is None and item.state != WRONG) else item.to_type(pipeline, who=() if item.state == WRONG else who)

    def why(item) -> Optional[str]:
        for_a_person = item.state not in (REFUSED, WRONG) and item.by_a_program() is None
        return "; ".join(filter(None, (item.why, item.asks_for() if for_a_person else None))) or None

    return [
        {"id": asset_id(item.asset), "scope": item.scope, "state": item.state, "why": why(item), "rule": "; ".join(item.rules) or None, "to_type": typed(item)}
        for item in todo
    ]


class Results:
    """The answers that take more than a line, a method for each."""

    def give(self, **found) -> None:
        raise NotImplementedError

    def warn(self, said: Iterable[str]) -> None:
        raise NotImplementedError

    def listed(self, catalog, records: Iterable[dict], kind: Optional[str] = None, **found) -> None:
        """``ls``: a list for each kind, or for the one asked for. ``ls KIND`` gives the project's ``pipeline`` beside it."""
        from chartbook.refs import KIND_TABLES

        lists = {"pipeline": "pipelines", **KIND_TABLES}
        found.update({lists[one]: [] for one in ([kind] if kind else lists)})
        for record in records:
            found[lists[record["kind"]]].append(read_dataframe(record) if kind == "dataframe" else read_asset(record))
        self.give(catalog=catalog, **found)

    def stores(self, stores, catalog) -> None:
        takes = stores.goes().takes_new()
        self.give(catalog=catalog, stores=[
            {
                "store": one.name, "url": str(one.store), "read_only": bool(one.read_only), "reachable": bool(one.reachable),
                "takes_new_snapshots": one.name in takes and not one.gone_from_here, "routed": list(one.pipelines),
            }
            for one in stores.entries
        ])

    def versions(self, stores, catalog, found) -> None:
        self.give(catalog=catalog, snapshots=[{**snapshot_line(taken, stores.name_of(taken.path)), "let_through": list(taken.let_through)} for taken in found])

    def searched(self, query: str, found: dict, shown: list) -> None:
        extra = ("snippet", "collection", "lead_id", "note_count")
        self.give(
            query=query, match_count=found["total"],
            results=[{**listed_asset(one), "tags": list(one.get("tags") or []), **{key: one.get(key) for key in extra}} for one in shown],
            by_kind=found["by_type"], by_pipeline=found["by_pipeline"],
        )

    def index_diff(self, found: dict) -> None:
        def line(one: dict) -> dict:
            return {"id": asset_id(one["id"]) if one["kind"] != "Pipeline" else one["id"], "kind": one["kind"].lower()}

        def fields(changed: dict) -> list:
            return [{"field": name, **change} for name, change in changed.items()]

        self.give(
            same=not any(found.values()), index_changes=fields(found["envelope"]), added_assets=[line(one) for one in found["added"]],
            removed_assets=[line(one) for one in found["removed"]],
            changed_assets=[{**line(one), "said": one["words"], "changes": fields(one["fields"])} for one in found["changed"]],
        )

    def staged(self, pipeline: str, folder, count: int, summary: dict, in_a_source: list, reviews: list, dead: list) -> None:
        """``publish``: what is in the folder now, and what is not."""
        from chartbook.refs import KIND_TABLES

        kinds = {table: kind for kind, table in KIND_TABLES.items()}
        self.give(
            pipeline=pipeline, path=folder, file_count=count,
            asset_ids=[f"{pipeline}:{kinds[table]}/{name}" for table, names in summary.items() for name in names],
            not_staged=[f"{pipeline}:dataframe/{name}" for name in in_a_source],
            reviews_not_staged=[asset_id(one, pipeline) for one in reviews],
            dead_links=[{"page": str(page), "target": str(target)} for page, target in dead],
        )

    # --- Claims, tables, audits ---

    def valued(self, kind: str, found: dict, pipeline: Optional[str]) -> None:
        """``claims show`` and ``tables show``: what the entry says, and its values."""
        extra = {"body": found.get("body") or None} if kind == "claim" else {
            "tier": found.get("tier"), "key_cols": list(found.get("key_cols") or []), "display_path": found.get("display_path"),
        }
        self.give(
            **listed_asset({**found, "id": asset_id(found["ref"], pipeline or "", kind), "kind": kind, "pipeline": pipeline}), **extra,
            data_format=found.get("data_format"), path=found.get("path") or found.get("data_path"),
            spec_hash=found.get("spec_hash"), content_hash=found.get("content_hash"), depends_on=list(found.get("depends_on") or []),
            tags=list(found.get("tags") or []), verified_by=list(found.get("verified_by") or []), values=found.get("values"), table=found.get("table"),
        )

    def one_value(self, kind: str, ref: str, pipeline: Optional[str], found: dict, source) -> None:
        """``claims get`` and ``tables get``: one value, in the unit asked for, and as it is written."""
        keys = ("value", "unit", "se", "ci", "p_value", "n", "bounds", "range", "note")
        self.give(
            id=asset_id(ref, pipeline or "", kind), **{key: found.get(key) for key in keys}, source_value=source.value, source_unit=source.unit,
        )

    def wrote(self, kind: str, name: str, pipeline: Optional[str], path, changed: bool) -> None:
        self.give(id=asset_id(name, pipeline or "", kind), path=path, changed=changed)

    def citations(self, results: list, macros: list, appendices, read=(), nothing: Optional[str] = None, refused: bool = False) -> None:
        """``claims check-tex``: every ``\\cbcheck``, and each other macro that names nothing.

        :param read: Each file that was read, those read in among them.
        :param nothing: What is said where the files hold no citation, which is no pass: a warning.
        :param refused: Whether that fails: files typed to be checked, with nothing in them to check.
        """
        if nothing is not None:
            self.warn([nothing])
        from chartbook.check import placed, tex_problem

        places = {id(one): at.position for one, at in zip(results, placed([tex_problem(one) for one in results]))}
        wrong = [{
            "macro": one.kind, "number": None, "file": Path(one.file), "line": one.line, "position": None, "cited": one.written, "ref": one.ref or None,
            "passed": False,
            "unchecked": False, "message": one.message, "fault": None, "expected": None, "stored_value": None, "stored_unit": None, "content_hash": None,
            "warnings": [],
        } for one in macros]
        checked = [{
            "macro": "cbcheck", "number": one.index, "file": Path(one.hit.file), "line": one.hit.line, "position": places[id(one)],
            "cited": one.hit.written,
            "ref": one.resolved_ref or one.hit.raw_ref or None, "passed": one.ok, "unchecked": bool(one.unchecked), "message": one.message or None,
            "fault": None if one.ok else one.fault, "expected": None if one.ok else one.expected,
            "stored_value": one.stored_value, "stored_unit": one.stored_unit, "content_hash": one.content_hash, "warnings": list(one.warnings),
        } for one in results]
        self.give(
            passed=not wrong and not refused and all(one["passed"] for one in checked), citation_count=sum(1 for one in results if one.hit.problem is None),
            citations=wrong + checked, tex_files=[Path(one) for one in read], appendices=[Path(one) for one in appendices],
        )

    def unlinked(self, report) -> None:
        """``claims unlinked``: each number typed without a link, with the citation it sits beside."""
        def beside(cited, matches) -> dict:
            return {
                "ref": cited.ref, "cited": cited.written, "file": Path(cited.file), "line": cited.line,
                "stored_value": cited.stored_value, "stored_unit": cited.stored_unit, "matches": matches,
            }

        self.give(
            unlinked=[{
                "file": Path(one.file), "line": one.line, "position": one.position, "section": one.table, "typed": one.typed,
                "beside": None if one.beside is None else beside(one.beside, one.matches), "also_beside": [beside(*other) for other in one.also],
            } for one in report.numbers],
            read_files=[Path(one) for one in report.files], cited_count=report.cited,
        )

    def impact(self, found: dict, base) -> None:
        """``audit --impact``: what depends on an asset, in the project and then in the other pipelines of the catalog, each with the snapshot it is known from."""
        self.give(
            id=asset_id(found["source"]),
            assets=[
                {"id": asset_id(one["id"]), "kind": one["kind"].lower(), "via": one["via"], "depth": one["depth"], "snapshot": one.get("snapshot"), "other_id": one.get("other_id")}
                for one in found["impacted_assets"]
            ],
            citations=[
                {"file": Path(base) / one["file"], "line": one["line"], "macro": one["macro"], "cited": one["written"] or None, "id": asset_id(one["claim"])}
                for one in found["impacted_tex"]
            ],
            depth_capped=found["depth_capped"], catalog=Path(found["catalog"]) if found["catalog"] else None, pipeline_count=found["pipelines_read"],
            pipeline=found["pipeline"] or None,
        )

    def nobody_to_ask(self, pipeline: str, todo: list) -> None:
        """``review add`` with no asset where nobody is at a terminal: what it would have asked about."""
        self.code = "not_at_a_terminal"
        self.beside = {"todo": to_review(pipeline, todo)}

    def reviews(self, pipeline: str, assets: list, problems: list, todo: list) -> None:
        """``review ls``: what is left to review, and each asset a pipeline declares, with how the reviews of its method and of its text stand."""
        from chartbook.audit import review_state, verdicts_not_counted
        from chartbook.reviews import WORDS, scopes_of

        def stands(of) -> dict:
            asked = {*scopes_of(of.kind.lower()), *(word for word in WORDS if of.current[word] or of.stale[word])}
            return {f"{word}_review": review_state(of, word) if word in asked else None for word in WORDS}

        self.give(
            pipeline=pipeline,
            todo=to_review(pipeline, todo),
            assets=[
                {**reviewed(of.to_dict()), **stands(of)} for of in assets
            ],
            problems=[{"message": said} for said in problems],
            verdicts_not_counted=verdicts_not_counted(assets),
        )

    def audited(self, found: dict, moved_by) -> None:
        """``audit``: each asset with what was checked of it, and what is wrong in the pipeline as a whole."""
        root = found["root"]
        self.warn(found["warnings"])
        self.give(
            pipeline=root, passed=found["ok"], assets=[audited_asset(one) for one in found["assets"]],
            violations=[_about(one, "rule", "severity", "message") for one in found["policy_violations"]],
            auditors=[{
                "auditor": one["auditor"], "passed": one["ok"], "summary": one["summary"] or None, "data": one["data"],
                "findings": [_about(finding, "code", "severity", "message", "details") for finding in one["findings"]],
            } for one in found["plugin_results"]],
            problems=[{"message": one} for one in found["problems"]], numbers=[problem(one) for one in found["numbers"]],
            citation_count=found["tex_checks"], outputs_check=output_locks(root, found.get("output_locks")),
            older_outputs=older_outputs(root, found["older"]),
            reviews_out_of_date=[reviewed(one) for one in found["reviews_out_of_date"]],
            verdicts_not_counted=found["verdicts_not_counted"],
            versions_apart=[{**versions_apart(one, moved_by), "shared_by": [asset_id(claim) for claim in of]} for one, of in found["versions_apart"]],
        )

    def lineage(self, found, rehashed: bool, moved_by) -> None:
        self.give(
            snapshot_count=found.snapshots, rehashed_count=found.rehashed if rehashed else None, gap_count=len(found.gaps()),
            versions_apart=[versions_apart(one, moved_by) for one in found.apart()], root=lineage_node(found.root.to_dict()),
        )

    # --- The lockfile, a snapshot, a run ---

    def not_in_store(self, said: list, listing) -> None:
        """What stops a run whose dependencies are in no store: the list as a person reads it, and as data."""
        self.fail(*said)
        self.beside = {"to_build": to_build(listing)}
        self.code = "not_in_store"

    def check_failed(self, report, listed_by: str) -> None:
        """What stops a run that built, where a number in the text is not the one the build made, or what it made is not as declared: each as ``run --check`` has it."""
        from chartbook._say import count

        found = report.not_as_it_says
        after = " Nothing after it was run." if report.steps > 1 else ""
        self.fail(f"{report.failed.id}: the build ran, and the check after it found {count(len(found), 'problem')}.{after}", listed_by)
        self.beside = {"problems": [problem(one) for one in found]}
        self.code = "check_failed"

    def pinned(self, report, listing, build_first=()) -> None:
        """``lock inputs``: what became of each pin, and what has to be built first, with the lines to type (*build_first*, as they are printed)."""
        self.give(**pins(report, listing, build_first))

    def not_added(self, pipeline: str, manifest) -> None:
        """``add`` that took its line out again: an error, with why the pin could not be made."""
        found = self.taken()
        if found is not None:
            said = [one["detail"] for one in found["events"] if one["detail"] and one["id"] is None]
            self.fail(f"{pipeline} was not added: {manifest} is as it was.", *said)

    def lock_checked(self, folder, inputs, outputs, inputs_failed: bool, outputs_failed: bool, loop=None) -> None:
        """``lock --check`` and its two halves."""
        import textwrap

        found = None
        if inputs is not None:
            # What to do about a pin no store has is said once for its dependency, and here with each of its pins
            ways = {dependency: textwrap.dedent("\n".join(said[1:])) for dependency, said in inputs.not_in_store.items()}
            problems = [{"status": one.kind or None, "dependency": one.dependency or None, "id": asset_id(one.asset) if one.asset else None, "message": one.message,
                         "hint": ways.get(one.dependency) if one.kind == "not_in_store" else None}
                        for one in inputs.problems]
            if loop is not None:
                problems.append({"status": "cycle", "dependency": None, "id": None, "message": "The pipelines depend on each other in a circle, so there is no order to build in.", "hint": None})
            found = {"passed": not inputs_failed, "dependency_count": inputs.dependencies, "pin_count": inputs.pins, "problems": problems}
            self.warn(one.message for one in inputs.warnings)
        self.give(
            lockfile=(outputs or inputs).lockfile, passed=not inputs_failed and not outputs_failed, inputs_check=found,
            outputs_check=verified_outputs(folder, outputs, outputs_failed) if outputs is not None else None,
        )

    def locked(self, folder, report) -> None:
        """``lock outputs``."""
        self.give(
            lockfile=report.lockfile, written=report.written, deleted=report.deleted, up_to_date=report.up_to_date,
            outputs=output_events(folder, report.events), pending=output_events(folder, report.pending_changes),
            skipped_sources=list(report.skipped_sources), requires_chartbook=_raised(report),
        )

    def snapshotted(self, report) -> None:
        self.give(**made_snapshot(report))

    def ran(self, report, pinned: list, to_see: Optional[dict] = None) -> None:
        """``run``: where the script ran, what was pinned and locked for it, the snapshots it made, and how the reviews of what it built stand.

        :param to_see: By pipeline, how many reviews are out of date and how many review rules are not met, or why neither is known, where the audit was asked.
        """
        checks = {step.id: verified_outputs(step.directory, one, not one.ok) for step, one in report.output_verify}
        to_see = to_see or {}
        self.give(
            script=report.script,
            ran=[
                {
                    "pipeline": one.id, "path": one.directory, "origin": one.source, "to_snapshot": one in report.to_snapshot,
                    "outputs_check": checks.get(one.id), "older_outputs": older_outputs(one.id, report.older.get(one.id, ())),
                    "reviews_out_of_date_count": to_see[one.id].out_of_date if one.id in to_see else None,
                    "review_rules_not_met_count": to_see[one.id].rules_not_met if one.id in to_see else None,
                    "reviewed_and_gone_count": to_see[one.id].gone if one.id in to_see and not to_see[one.id].problem else None,
                    "reviews_problem": (to_see[one.id].problem or None) if one.id in to_see else None,
                }
                for one in report.ran
            ],
            skipped=[{"pipeline": one.id, "path": one.directory, "message": why} for one, why in report.skipped],
            inputs=[{"pipeline": step.id, **pins(one, getattr(one, "not_in_store", None))} for step, one in pinned],
            outputs=[line for step, one in report.output_locks for line in output_events(step.directory, one.events, step.id)],
            snapshots=[made_snapshot(one) for one in report.snapshots],
        )

    def checked(self, manifest, problems: list, not_built: list) -> None:
        """``run --check``."""
        self.give(path=manifest, passed=not problems, problems=[problem(one) for one in problems], not_built=[problem(one) for one in not_built])

    def restored(self, folder, report) -> None:
        pipeline = pipeline_of(folder)
        self.give(
            restored=[
                {"id": asset_id(name, taken.pipeline), "path": Path(folder) / path, "commit": taken.commit, "made_at": taken.made_at, "size_bytes": size,
                 "message": report.remarks.get(name)}
                for name, path, taken, size in report.put_back
            ],
            not_restored=[{"id": asset_id(name, pipeline), "message": why} for name, why in report.left],
            arriving=list(report.arriving),
        )

    def upgraded(self, plan, diff: str, written: bool, undecided) -> None:
        self.give(
            written=written, diff=diff, old_catalog=plan.old_catalog,
            manifests=[{"path": one.path, "changed": one.changed, "by_hand": list(one.by_hand)} for one in plan.files],
            undecided_notebooks=[{"path": path, "name": name} for path, name in undecided],
        )


    # --- This machine: what is trusted, a new project, what is installed for an agent ---

    def trusted(self, path, everything: bool, ci_folder, pipelines: list, repositories: list) -> None:
        """``trust --list``."""
        from chartbook.config import worktrees_trusted_with

        self.give(
            path=path, everything=everything, ci_folder=ci_folder,
            folders=[
                {**{key: one[key] or None for key in ("path", "level", "id", "repository", "since")}, "worktrees": worktrees_trusted_with(one["path"])}
                for one in pipelines
            ],
            repositories=[{"repository": one["url"], "level": one["level"], "since": one["since"] or None} for one in repositories],
        )

    # --- Stores ---

    def stores_info(self, entry, **found) -> dict:
        """A line of ``store info``, which the command fills as it reads the store. What is not known of it is null."""
        owner = owner_of(entry.store)
        about = {
            "store": entry.name, "url": str(entry.store), "read_only": bool(entry.read_only), "reachable": bool(entry.reachable), "message": None,
            "owner": owner, "yours": is_you(owner), "holds": None, "routed": list(entry.pipelines or ()), "newest": None, "unreadable_count": None,
            "clearable": None, "trash": None, **found,
        }
        self.add(stores=about)
        return about

    def store_not_there(self, name: str, folder) -> None:
        """Say in the line that ``store ls`` has of a store that its folder is not there: it lists nothing, and that is not a store with nothing in it."""
        for about in self.result["stores"]:
            if about["store"] == name:
                about["message"] = f"Its folder {folder} is not there: not made yet, or a synced folder that is not mounted."

    def held(self, about: dict, snapshots: list, unreadable: list) -> None:
        """What a store holds, for its line in ``store info``."""
        counts: dict = {}
        for taken in snapshots:
            counts[taken.pipeline] = counts.get(taken.pipeline, 0) + 1
        about.update(
            holds=[{"pipeline": pipeline, "snapshot_count": count} for pipeline, count in sorted(counts.items())],
            newest=max((taken.made_at for taken in snapshots), default=None), unreadable_count=len(unreadable),
        )

    def copied(self, done, **found) -> None:
        """``store export`` and ``store import``: what was copied, what was there already and what was refused."""
        def line(one: tuple) -> dict:
            return dict(zip(("pipeline", "commit", "made_at"), one))

        self.give(
            **found, snapshots=[line(one) for one in done.copied], already_there=[line(one) for one in done.there],
            refused=[{"name": str(what), "message": str(why)} for what, why in done.refused], size_bytes=done.size_bytes,
        )

    def verified(self, the_store, total: int, problems: list) -> None:
        """``store verify``, of one store: the command puts the stores together."""
        self.give(object_count=total, problems=[{
            "content_hash": one.content_hash or None, "path": one.path, "message": one.message,
            "status": "unreadable_record" if getattr(one, "of_record", False) else "no_record" if getattr(one, "no_record", False) else "wrong_file",
            "kept_by": list(getattr(one, "kept_by", ())),
        } for one in problems])

    def verified_store(self, entry, *, skipped: Optional[str] = None) -> dict:
        """What was found in one of the stores, taken for the list of them; ``skipped`` says why nothing was."""
        found, error = self.taken(), self.error() if skipped is None else (skipped, None)
        problems = (found or {}).get("problems")
        return {
            "store": entry.name, "url": str(entry.store), "passed": problems == [], "message": None if found is not None else error[0],
            "object_count": (found or {}).get("object_count"), "problems": problems or [],
        }

    def migrated(self, the_store, *, needed: bool, moved: bool, pipeline_count=None, snapshot_count=None, missing=(), kept=None) -> None:
        """``store migrate``: whether the store is laid out as an earlier version did, and whether it was moved."""
        self.give(
            store=None, url=str(the_store) if the_store is not None else None, needed=needed, moved=moved, pipeline_count=pipeline_count,
            snapshot_count=snapshot_count, missing_count=len(missing), old_folder=kept and Path(kept),
        )

    def cleared(self, rows: list, entries: list, plans: list, own_size, **found) -> None:
        """``store gc``: what every snapshot is kept for, and what can go."""
        names = {entry.name: entry for entry in entries}

        def line(one, taken, size: int, why: str) -> dict:
            return {**snapshot_line(taken, one.entry.name), "size_bytes": size, "message": why}

        self.give(
            stores=[{"store": name, "url": str(names[name].store) if name in names else None, "yours": yours, "message": said} for name, said, yours in rows],
            kept=[line(one, taken, own_size(taken), why) for one in plans for taken, why in one.kept],
            going=[line(one, taken, one.sizes[str(taken.path)], why) for one in plans for taken, why in one.going],
            left_alone=[
                {"store": one.entry.name, "pipeline": pipeline, "path": record.parent.parent, "missing": str(file), "missing_count": count}
                for one in plans for pipeline, (record, file, count) in sorted(one.plan.held_back.items())
            ] + [
                # Of one that a sync gave a second name, what is missing is its folder under its own
                {
                    "store": one.entry.name, "pipeline": pipeline, "path": waiting.folder,
                    "missing": "_chartbook/snapshot.json" if waiting.folder == waiting.own else str(waiting.own), "missing_count": 1,
                }
                for one in plans for pipeline, waiting in sorted(one.plan.arriving.items())
            ],
            left_over=[{"store": one.entry.name, "size_bytes": one.left_over} for one in plans if one.left_over],
            freed_bytes=sum(one.plan.freed_bytes for one in plans), **found,
        )


def owner_of(the_store) -> Optional[str]:
    """Whose a store is; None where it says nobody's, or cannot be read."""
    try:
        return the_store.owner() or None
    except Exception:  # noqa: BLE001 - a store that cannot be read is said as such by the command
        return None


def is_you(owner: Optional[str]) -> bool:
    from chartbook.config import get_person, same_person

    return bool(owner) and same_person(owner, get_person())


def kept_line(record, store: Optional[str], own_bytes: int, elsewhere: int, lacking) -> dict:
    """A line of ``store ls``: a snapshot, and what its folder holds of it."""
    return {
        **snapshot_line(record, store), "path": record.folder, "complete": not record.increment and not elsewhere, "made_by": record.made_by,
        "added_bytes": own_bytes, "elsewhere_count": elsewhere, "builds_on": record.builds_on or None, "missing_count": lacking[0] if lacking else 0,
    }


def pipeline_of(folder) -> str:
    """The ID of the pipeline in a folder; empty where its manifest does not say."""
    from chartbook.snapshot import SnapshotError, pipeline_in

    try:
        return pipeline_in(Path(folder))
    except (SnapshotError, OSError, ValueError):
        return ""


def _raised(report) -> Optional[str]:
    """What ``requires_chartbook`` became, where the command wrote it."""
    floor = getattr(report, "floor", None)
    return floor.now if floor is not None and floor.written else None


def pins(report, listing, build_first=()) -> dict:
    """What a pin did: each dependency with the snapshot it is pinned to, each asset with what became of its pin; and what has to be built first, with the lines to type (*build_first*, as they are printed)."""
    from chartbook.lock import to_have_it_again
    from chartbook.multi_store import with_dependencies

    sources = with_dependencies(report.lockfile.parent) if report.snapshots else None
    named = getattr(sources, "name_of", lambda path: None)
    keys = dict.fromkeys(event.dependency for event in report.events)

    def read(key: str) -> Optional[dict]:
        """The snapshot a dependency is read from: the one it was pinned to now, or before."""
        if key in report.linked:
            return None
        if key in report.snapshots:
            return snapshot_line(report.snapshots[key], named(report.snapshots[key].path))
        return pinned_before.get(key)

    pinned_before = {} if all(key in report.snapshots for key in keys) else pinned_snapshots(report.lockfile)
    return {
        "lockfile": report.lockfile, "written": report.written, "requires_chartbook": _raised(report),
        "dependencies": [{"dependency": key, "linked": key in report.linked, "snapshot": read(key)} for key in keys],
        "events": [{
            "dependency": one.dependency, "id": asset_id(one.asset) if one.asset else None, "status": one.status, "old": one.old, "new": one.new,
            "detail": one.detail or None,
            "what_changed": [said for said in (getattr(report, of, {}).get(one.asset) for of in ("units_said", "called_said", "rows_said", "files_said")) if said],
        } for one in report.events],
        "to_build": to_build(listing), "hint": "\n".join([*build_first[1:], *(line for key in keys for line in to_have_it_again(report, key))]).strip() or None,
    }


def to_build(listing) -> list:
    """The pipelines that have to be built and snapshotted first, in that order (:class:`chartbook.missing.Listing`)."""
    return [
        {"pipeline": one.pipeline, "commit": one.commit or None, "repository": one.repository or None, "folder": one.folder} for one in (listing.wanted if listing else ())
    ]


def pinned_snapshots(lockfile) -> dict:
    """The snapshot that a lockfile pins each dependency to, by its key. The lockfile names no store."""
    from chartbook.lock import LockError, read_lock

    try:
        pinned = read_lock(lockfile)
    except (LockError, OSError, ValueError):
        return {}
    found = {}
    for entry in pinned.dependencies if pinned is not None else ():
        commit, made_at = (entry.get("location") or {}).get("commit"), entry.get("snapshot")
        if commit and made_at:
            found[entry["id"]] = {"pipeline": entry.get("pinned_from") or entry["id"], "commit": commit, "made_at": made_at, "store": None}
    return found


def output_events(folder, events: Iterable, pipeline: Optional[str] = None) -> list:
    pipeline = pipeline or pipeline_of(folder)
    return [{"id": f"{pipeline}:{one.kind}/{one.name}", "kind": one.kind, "status": one.status, "detail": one.detail or None} for one in events]


def verified_outputs(folder, report, failed: bool) -> dict:
    """What ``lock --check`` says of the outputs, in the form an audit has it (:func:`output_locks`)."""
    return output_locks(pipeline_of(folder), {
        "ok": not failed, "require_outputs": report.require_outputs,
        "checks": [{"kind": one.kind, "name": one.name, "status": one.status, "detail": one.detail or None, "drift_source": one.drift_source} for one in report.checks],
        "orphans": [{"kind": kind, "name": name} for kind, name in report.orphans],
        "unlocked": [{"kind": kind, "name": name} for kind, name in sorted({*report.unlocked, *report.optional_unlocked})],
        "date_col_drift": [
            {"kind": kind, "name": name, "lock_date_col": locked, "manifest_date_col": now} for kind, name, locked, now in report.date_col_drift
        ],
        "skipped_sources": list(report.skipped_sources),
    })


def made_snapshot(report) -> dict:
    """A snapshot, whether it is new, and what of the pipeline is not in it."""
    taken, kept = report.snapshot, report.kept

    def left(found: Iterable, key: str = "message") -> list:
        return [{"id": asset_id(asset, taken.pipeline), key: str(why)} for asset, why in found]

    other = snapshot_line(report.newer) if report.newer is not None else None
    stays = not report.made or report.newer_why == "ahead"
    return {
        "pipeline": taken.pipeline, "commit": taken.commit, "made_at": taken.made_at, "made": report.made, "store_names": list(report.stores),
        "passed_over": list(report.passed_over), "let_through": list(taken.let_through),
        "path": taken.path.parent.parent, "complete": None if kept is None else not kept.increment, "file_count": None if kept is None else kept.files,
        "size_bytes": None if kept is None else kept.size_bytes, "added_bytes": None if kept is None else kept.own_bytes,
        "asset_ids": [asset_id(one, taken.pipeline) for one, record in taken.assets.items() if record.get("content_hash")],
        "not_built": left(report.not_built, "declared_path"), "new_versions": left(report.new_versions, "version_name"),
        "rows_not_hashed": left([*report.not_hashed, *report.not_hashed_now]),
        "documents_skipped": [{"name": name, "message": why} for name, why in report.documents_skipped],
        "index_skipped": report.index_skipped or None,
        "newest_snapshot": other if other is not None and stays else snapshot_line(taken),
        "replaced_snapshot": None if stays else other,
        "compared_to": snapshot_line(report.rows_beside) if report.rows_beside is not None else None, "rows_changed": left(report.rows_said),
    }


def _about(found: dict, *keys: str) -> dict:
    """What an audit says of an asset, or of the whole pipeline."""
    return {"id": asset_id(found["asset"]) if found.get("asset") else None, **{key: found.get(key) for key in keys}}


def review_line(one: dict) -> dict:
    return {
        "review": one.get("id"), "id": asset_id(one.get("asset")) if one.get("asset") else None, "scope": one.get("scope"),
        "target_hash": one.get("target_hash"), "current": bool(one.get("current")), "source": one.get("source_path"),
        "adopted": bool(one.get("adopted")), "why": one.get("why") or None,
        "scores_hash": one.get("scores_hash"), "scores": one.get("scores"), "fields": one.get("fields") or {},
    }


def reviewed(found: dict) -> dict:
    """The reviews of one asset, current and stale."""
    from chartbook.reviews import WORDS

    lists = (*(f"{held}_{word}" for held in ("current", "stale") for word in WORDS), "unbuilt", "stale_pipeline")
    flags = ("open_hole", "unprovenanced")
    return {
        "id": asset_id(found["asset_id"]), "kind": found["kind"].lower(), "spec_hash": found["spec_hash"], "content_hash": found["content_hash"],
        **{key: [review_line(one) for one in found[key]] for key in lists}, **{key: bool(found[key]) for key in flags},
    }


def versions_apart(one, moved_by) -> dict:
    """A pipeline that is read at two versions (:class:`chartbook.lineage.Apart`)."""
    first, keys = one.way()
    return {
        "pipeline": one.pipeline, "message": one.said(), "hint": f"{first}\n{moved_by(keys)}" if keys else first,
        "read_by": [
            {"reader": node.pipeline or node.label, "commit": child.commit or None, "made_at": child.made_at or None}
            for same in one.versions for node, _, child in same
        ],
    }


def older_outputs(pipeline: str, found) -> list:
    """The outputs that are older than their data (:class:`chartbook.older.Older`, or as a dictionary)."""
    return [
        {
            "id": asset_id(one["output"], pipeline), "declared_path": one["path"],
            "changed_ids": [asset_id(data, pipeline) for data in one["changed"]], "resting_ids": [asset_id(name, pipeline) for name in one["under"]],
        }
        for one in (one if isinstance(one, dict) else one.to_dict() for one in found)
    ]


def audited_asset(found: dict) -> dict:
    return {
        "id": asset_id(found["asset"]), "kind": found["kind"], "name": found["name"] or None,
        "spec_hash": found["spec_hash"], "content_hash": found["content_hash"], "passed": found["ok"], "inline_passed": found["inline_ok"],
        "inline_errors": found["inline_errors"], "tex_check_count": found["tex_checks_total"], "tex_errors": found["tex_errors"],
        "lock_errors": found["lock_errors"], "older_ids": [asset_id(one, found["asset"].rpartition(":")[0]) for one in found["older"]],
        "own_reviews": reviewed(found["own_reviews"]) if found["own_reviews"] else None,
        "cone": [{**reviewed(one), "commit": one["commit"]} for one in found["cone_assets"]], "open_holes": [asset_id(one) for one in found["open_holes"]],
        "shared_sources": [{"id": asset_id(one["source_id"]), "shared_by": [asset_id(by) for by in one["shared_by"]]} for one in found["shared_sources"]],
        "unprovenanced_ids": [asset_id(one) for one in found["unprovenanced_upstream"]],
        "verifiers": [{key: one.get(key) for key in ("tool", "target", "status", "message", "exit_code", "stdout", "stderr", "note")} for one in found["verifiers"]],
        "licenses": [{"id": asset_id(one["asset_id"]), "expiration": one["expiration"], "expired": one["expired"], "message": one["message"]} for one in found["license_issues"]],
        "unresolved": found["unresolved_upstream"],
    }


def output_locks(pipeline: str, found: Optional[dict]) -> Optional[dict]:
    """How a pipeline's outputs compare with what its ``chartbook.lock`` says of them, as an audit and ``lock --check`` have it."""
    if found is None:
        return None

    def line(one: dict, *keys: str) -> dict:
        return {"id": f"{pipeline}:{one['kind']}/{one['name']}", "kind": one["kind"], **{key: one.get(key) for key in (*keys, "in_cone")}}

    return {
        "passed": found["ok"], "required": found["require_outputs"], "message": found.get("error"),
        "checks": [{**line(one, "detail", "drift_source"), "status": one["status"].lower()} for one in found["checks"]],
        "orphans": [line(one) for one in found["orphans"]], "unlocked": [line(one) for one in found["unlocked"]],
        "date_col_drift": [line(one, "lock_date_col", "manifest_date_col") for one in found["date_col_drift"]],
        "skipped_sources": found["skipped_sources"],
    }


def lineage_node(found: dict) -> dict:
    keys = ("label", "pipeline", "commit", "made_at", "checked")
    return {
        **{key: found.get(key) or None for key in keys}, "status": found["kind"], "seen": bool(found.get("seen")), "stands_in": bool(found.get("stands_in")),
        "tags": found.get("tags") or [], "let_through": found.get("let_through") or [], "gaps": found["gaps"], "children": [lineage_node(one) for one in found["children"]],
    }


def snapshot_line(taken, store: Optional[str] = None) -> dict:
    """A snapshot, as every list and report has it."""
    return {"pipeline": taken.pipeline, "commit": taken.commit, "made_at": taken.made_at, "store": store or None}
