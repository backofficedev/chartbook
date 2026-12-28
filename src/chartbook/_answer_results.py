"""The ``result`` of each command with ``--json``, made from what the command found.

What a command finds in a word or two it gives itself, where it finds it
(``_json.give(path=...)``). What takes more is made here, out of the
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


class Results:
    """The answers that take more than a line, a method for each."""

    def give(self, **found) -> None:
        raise NotImplementedError

    def warn(self, said: Iterable[str]) -> None:
        raise NotImplementedError

    def listed(self, catalog, records: Iterable[dict], kind: Optional[str] = None) -> None:
        """``ls``: a list for each kind, or for the one asked for."""
        from chartbook.refs import KIND_TABLES

        lists = {"pipeline": "pipelines", **KIND_TABLES}
        found: dict = {lists[one]: [] for one in ([kind] if kind else lists)}
        for record in records:
            found[lists[record["kind"]]].append(listed_asset(record))
        self.give(catalog=catalog, **found)

    def declared(self, pipeline: str, kind: str, rows: list) -> None:
        """``ls claims`` and ``ls tables``: what one pipeline declares, with its hashes."""
        self.give(pipeline=pipeline, **{f"{kind}s": [{**listed_asset({**row, "kind": kind, "pipeline": pipeline}), **{key: one for key, one in row.items() if key not in ("name", "description")}} for row in rows]})

    def stores(self, stores, catalog) -> None:
        self.give(catalog=catalog, stores=[
            {"store": one.name, "url": str(one.store), "read_only": bool(one.read_only), "reachable": bool(one.reachable)} for one in stores.entries
        ])

    def versions(self, stores, catalog, found) -> None:
        self.give(catalog=catalog, snapshots=[snapshot_line(taken, stores.name_of(taken.path)) for taken in found])

    def searched(self, query: str, found: dict, shown: list) -> None:
        extra = ("snippet", "collection", "lead_id", "note_count")
        self.give(
            query=query, total=found["total"],
            results=[{**listed_asset(one), "tags": list(one.get("tags") or []), **{key: one.get(key) for key in extra}} for one in shown],
            by_kind=found["by_type"], by_pipeline=found["by_pipeline"],
        )

    def index_diff(self, found: dict) -> None:
        def line(one: dict) -> dict:
            return {"id": asset_id(one["id"]) if one["kind"] != "Pipeline" else one["id"], "kind": one["kind"].lower()}

        def fields(changed: dict) -> list:
            return [{"field": name, **change} for name, change in changed.items()]

        self.give(
            same=not any(found.values()), index=fields(found["envelope"]), added=[line(one) for one in found["added"]],
            removed=[line(one) for one in found["removed"]],
            changed=[{**line(one), "said": one["words"], "fields": fields(one["fields"])} for one in found["changed"]],
        )

    def staged(self, pipeline: str, folder, count: int, summary: dict, in_a_source: list, reviews: list, dead: list) -> None:
        """``publish``: what is in the folder now, and what is not."""
        from chartbook.refs import KIND_TABLES

        kinds = {table: kind for kind, table in KIND_TABLES.items()}
        self.give(
            pipeline=pipeline, path=folder, file_count=count,
            assets=[f"{pipeline}:{kinds[table]}/{name}" for table, names in summary.items() for name in names],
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

    def citations(self, results: list, macros: list, appendices) -> None:
        """``claims check-tex``: every ``\\cbcheck``, and each other macro that names nothing."""
        wrong = [{
            "macro": one.kind, "number": None, "file": Path(one.file), "line": one.line, "written": one.written, "ref": one.ref or None, "passed": False,
            "unchecked": False, "message": one.message, "stored_value": None, "stored_unit": None, "content_hash": None, "warnings": [],
        } for one in macros]
        checked = [{
            "macro": "cbcheck", "number": one.index, "file": Path(one.hit.file), "line": one.hit.line, "written": one.hit.written,
            "ref": one.resolved_ref or one.hit.raw_ref or None, "passed": one.ok, "unchecked": bool(one.unchecked), "message": one.message or None,
            "stored_value": one.stored_value, "stored_unit": one.stored_unit, "content_hash": one.content_hash, "warnings": list(one.warnings),
        } for one in results]
        self.give(
            passed=not wrong and all(one["passed"] for one in checked), citations=wrong + checked, appendices=[Path(one) for one in appendices],
        )

    def impact(self, found: dict, base) -> None:
        """``audit --impact``: what depends on an asset."""
        self.give(
            id=asset_id(found["source"]),
            assets=[{"id": asset_id(one["id"]), "kind": one["kind"].lower(), "via": one["via"], "depth": one["depth"]} for one in found["impacted_assets"]],
            citations=[
                {"file": Path(base) / one["file"], "line": one["line"], "macro": one["macro"], "written": one["written"] or None, "id": asset_id(one["claim"])}
                for one in found["impacted_tex"]
            ],
            depth_capped=found["depth_capped"],
        )

    def audited(self, found: dict) -> None:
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
            problems=found["problems"], outputs=output_locks(root, found.get("output_locks")),
        )

    def lineage(self, found, rehashed: bool) -> None:
        self.give(
            snapshot_count=found.snapshots, rehashed_count=found.rehashed if rehashed else None, gap_count=len(found.gaps()),
            root=lineage_node(found.root.to_dict()),
        )


def _about(found: dict, *keys: str) -> dict:
    """What an audit says of an asset, or of the whole pipeline."""
    return {"id": asset_id(found["asset"]) if found.get("asset") else None, **{key: found.get(key) for key in keys}}


def review_line(one: dict) -> dict:
    return {
        "review": one.get("id"), "id": asset_id(one.get("asset")) if one.get("asset") else None, "scope": one.get("scope"),
        "target_hash": one.get("target_hash"), "current": bool(one.get("current")), "source": one.get("source_path"),
        "adopted": bool(one.get("adopted")), "why": one.get("why") or None, "fields": one.get("fields") or {},
    }


def reviewed(found: dict) -> dict:
    """The reviews of one asset, current and stale."""
    lists = ("current_definition", "current_value", "stale_definition", "stale_value", "unbuilt", "stale_pipeline")
    flags = ("open_hole", "value_refreshed_since_review", "unprovenanced")
    return {
        "id": asset_id(found["asset_id"]), "kind": found["kind"].lower(), "spec_hash": found["spec_hash"], "content_hash": found["content_hash"],
        **{key: [review_line(one) for one in found[key]] for key in lists}, **{key: bool(found[key]) for key in flags},
    }


def audited_asset(found: dict) -> dict:
    return {
        "id": asset_id(found["asset"]), "kind": found["kind"], "name": found["name"] or None,
        "spec_hash": found["spec_hash"], "content_hash": found["content_hash"], "passed": found["ok"], "inline_passed": found["inline_ok"],
        "inline_errors": found["inline_errors"], "tex_check_count": found["tex_checks_total"], "tex_errors": found["tex_errors"],
        "lock_errors": found["lock_errors"], "own_reviews": reviewed(found["own_reviews"]) if found["own_reviews"] else None,
        "cone": [reviewed(one) for one in found["cone_assets"]], "open_holes": [asset_id(one) for one in found["open_holes"]],
        "shared_sources": [{"id": asset_id(one["source_id"]), "shared_by": [asset_id(by) for by in one["shared_by"]]} for one in found["shared_sources"]],
        "unprovenanced": [asset_id(one) for one in found["unprovenanced_upstream"]],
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
        "tags": found.get("tags") or [], "gaps": found["gaps"], "children": [lineage_node(one) for one in found["children"]],
    }


def snapshot_line(taken, store: Optional[str] = None) -> dict:
    """A snapshot, as every list and report has it."""
    return {"pipeline": taken.pipeline, "commit": taken.commit, "made_at": taken.made_at, "store": store or None}
