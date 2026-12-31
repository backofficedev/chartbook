"""Store-only catalog records. Stored text remains data, never templates.

A catalog shows each asset as its pipeline's newest snapshot records it:
the asset's record in a catalog's index (its "hub") carries that stored
record (``stored``) and its write-up's text (``write_up``), for the page a
writer makes of them, and its ``snapshots``, each with whether the asset's
record differs from the snapshot before and the facts a history line
gives. A stored record is whatever its owner put in the store: it is kept
as plain JSON of bounded size (:func:`kept_for_a_page`) and never trusted
for its shape; the writer sets every value into a page as text.

Whether a snapshot has an asset is what the snapshot's own record lists
(:attr:`chartbook.snapshot.Snapshot.assets`), not what its index does: a
snapshot may have been made without an index, and one in a synced folder
may not have arrived. Such a snapshot is marked ``no_index``, with why,
and an asset's page is then made of the newest snapshot whose index
describes it (``shown_from``).
"""
from __future__ import annotations

import re
from functools import partial
from typing import Optional

from chartbook import reviewed, shown, snapshot
from chartbook.identity import plain_line
from chartbook.refs import parse_asset_ref
from chartbook.reviews import PIPELINE_SCOPE, definitions_named, why_in_short

#: How much of a stored record a catalog's page is given: whoever can write to the store chose its size
STORED_TEXT = 20_000
STORED_ITEMS = 2_000
STORED_DEPTH = 10
#: Past this a number a record gives is no size, count or score: JSON allows any, and formatting one is not free
BIGGEST = 2**63
#: And no number in a claim or a table is longer than this, that a page shows with all its digits
BIGGEST_VALUE = 10**40
#: The longest write-up a catalog's page shows, in characters; a longer one is cut there
WRITE_UP_LIMIT = 200_000


def kept_for_a_page(value, depth: int = 0, biggest: int = BIGGEST):
    """A stored value as plain JSON of bounded size and depth: text, numbers, lists and tables of them; anything else is None.

    A whole number of *biggest* or more is None: a size or a count is never so large. A claim's or a table's may be.
    """
    import math

    from chartbook.models import scores_said

    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if abs(value) < biggest else None
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return value[:STORED_TEXT]
    if depth >= STORED_DEPTH:
        return None
    if isinstance(value, list):
        return [kept_for_a_page(item, depth + 1, biggest) for item in value[:STORED_ITEMS]]
    if isinstance(value, dict):
        return {
            key[:200]: kept_for_a_page(scores_said(item) if key == "metrics" and isinstance(item, dict) else item, depth + 1, BIGGEST_VALUE if key in ("values", "table") else biggest)
            for key, item in list(value.items())[:STORED_ITEMS]
            if isinstance(key, str)
        }
    return None


def _write_up(record: dict, taken, stores, kept: Optional[dict] = None) -> str:
    """An asset's write-up as its snapshot holds it: the text its record gives, or the document it names; empty when there is none.

    *kept* is as for :func:`chartbook.snapshot.stored_document`: one dictionary for all that a caller reads.
    """
    docs = record.get("docs") if isinstance(record.get("docs"), dict) else {}
    text = docs.get("text")
    if not isinstance(text, str) or not text.strip():
        doc_path = docs.get("path")
        text = snapshot.stored_document(taken, stores, doc_path, WRITE_UP_LIMIT * 4, kept) if isinstance(doc_path, str) else None
    if (not isinstance(text, str) or not text.strip()) and record.get("kind") == "Note":
        loc = record.get("location") if isinstance(record.get("location"), dict) else {}
        note_path = loc.get("path") if isinstance(loc.get("path"), str) else None
        if record.get("format") == "notebook" or (isinstance(note_path, str) and note_path.lower().endswith(".ipynb")):
            return ""
        if isinstance(note_path, str):
            text = snapshot.stored_document(taken, stores, note_path, WRITE_UP_LIMIT * 4, kept)
        if not isinstance(text, str) or not text.strip():
            text = snapshot.stored_asset_text(taken, stores, record.get("content_hash"), WRITE_UP_LIMIT * 4)
    return text.replace("\r\n", "\n")[:WRITE_UP_LIMIT] if isinstance(text, str) else ""


def _facts(record: dict) -> dict:
    """What a line of an asset's history gives of one snapshot's record: its hash, size, rows and last date, where they read as such."""
    facts = {}
    for key in ("content_hash", "definition_hash", "spec_hash"):
        if isinstance(record.get(key), str):
            facts[key] = record[key][:200]
    for key in ("size_bytes", "row_count", "file_count"):
        if isinstance(record.get(key), int) and not isinstance(record.get(key), bool) and 0 <= record[key] < BIGGEST:
            facts[key] = record[key]
    span = record.get("date_range") if isinstance(record.get("date_range"), dict) else {}
    if isinstance(span.get("last"), str):
        facts["last"] = span["last"][:40]
    return facts


#: What a link to a value of a claim or table reads of its record (:func:`chartbook.writers.values.part_title`), and an embed draws
_PINNED_FIELDS = ("values", "table", "body", "content_hash")


def _pins(pipelines) -> set:
    """Each snapshot a pipeline of the catalog pins of another: its ID, commit and time made (None where the pin names none)."""
    pins = set()
    for pipeline in pipelines:
        for dep in pipeline.get("dependencies") or []:
            location = dep.get("location") if isinstance(dep, dict) else None
            if isinstance(location, dict) and all(isinstance(v, str) for v in (dep.get("id"), location.get("commit"))):
                moment = dep.get("snapshot")
                pins.add((dep["id"], location["commit"], moment if isinstance(moment, str) else None))
    return pins


def enrich(records, stores, notes=None, *, unpublished_out=None):
    found, unreadable = snapshot.readable_snapshots(stores)
    whole = read_whole(stores, unreadable)
    pipelines = [r for r in records if r.get("kind") == "Pipeline"]
    pins = _pins(pipelines)
    documents: dict = {}  # where each snapshot keeps its documents, asked once for all its assets
    shown_of: dict = {}  # the assets listed here of each snapshot, by its path: the snapshot, and each asset's record
    for pipeline in pipelines:
        versions = sorted(selected_snapshots(found, pipeline["id"], **said_which((notes or {}).get(pipeline["id"])), complete=whole), key=lambda t: t.made_at, reverse=True)
        if not versions:
            continue
        indexes = [(taken, snapshot._stored_records(taken, stores)) for taken in versions]
        # The pipeline's README, as the newest snapshot whose index has the pipeline holds it: a catalog's page
        # of the pipeline has no folder to read it from
        for taken, listed in indexes:
            own = next((r for r in _records_of(listed) if r["kind"] == "Pipeline" and r["id"] == pipeline["id"]), None)
            if own is not None:
                readme = _write_up(own, taken, stores, documents)
                if readme:
                    pipeline["write_up"] = readme
                if own.get("show_reviews") is False:
                    pipeline["show_reviews"] = False  # as its newest snapshot says, for the older ones too
                break
        # Why a snapshot's index gave no records, where it has none that can be read: such a snapshot
        # still holds what its own record lists, and nothing here says an asset of it is gone
        no_index = {
            (taken.commit, taken.made_at): why
            for taken, listed in indexes if not listed
            for why in [snapshot.stored_index(taken, stores)[1]] if why
        }
        held = [{record.get("id"): record for record in _own_records(taken)} for taken in versions]
        # What each snapshot's index says of an asset, found once for all the assets
        by_id = [_by_id(listed) for _, listed in indexes]
        columns = {id(listed): _columns_of(listed) for _, listed in indexes}
        charted = {
            asset_id for r in indexes[0][1] if isinstance(r, dict) and r.get("kind") == "Chart" and isinstance(r.get("inputs"), list)
            for asset_id in r["inputs"] if isinstance(asset_id, str)
        }
        assets = {}
        from chartbook import indexdiff
        for taken, listed in indexes:
            for record in listed:
                if not isinstance(record, dict) or not isinstance(record.get("kind"), str) or record.get("kind") not in snapshot.RECORD_KINDS:
                    continue
                try:
                    ref = parse_asset_ref(record.get("id", ""))
                except ValueError:
                    continue
                if ref.pipeline_id != pipeline["id"] or ref.rev or ref.part or ref.registry:
                    continue
                expected = snapshot.RECORD_KINDS[record["kind"]]
                if ref.kind != expected:
                    continue
                assets.setdefault(record["id"], []).append((taken, record, listed))
        newest_records = {r.get("id"): r for r in indexes[0][1] if isinstance(r, dict) and isinstance(r.get("id"), str)}
        # How many records of the pipeline differ from the snapshot before, on each of its snapshots:
        # the versions page says a snapshot that changed nothing as that, and not as a version to read
        by_moment = {(e.get("commit"), e.get("made_at")): e for e in pipeline.get("snapshots") or [] if isinstance(e, dict)}
        for moment, why in no_index.items():
            if moment in by_moment:
                by_moment[moment]["no_index"] = why
        for i, (taken, listed) in enumerate(indexes[:-1]):
            listing = by_moment.get((taken.commit, taken.made_at))
            if listing is None or not _records_of(listed) or not _records_of(indexes[i + 1][1]):
                continue  # an index that is not there, or cannot be read, is not one that changed nothing
            try:
                found_diff = indexdiff.diff(
                    {"records": _with_training(indexes[i + 1][0], _records_of(indexes[i + 1][1]))}, {"records": _with_training(taken, _records_of(listed))},
                    snapshots=True,
                )
                # Its assets, as they are listed: not the pipeline's own record, nor one of a dataframe's columns
                kinds = [r["kind"] for r in (*found_diff.added, *found_diff.removed)] + [c.kind for c in found_diff.changed]
                listing["changes"] = sum(kind in snapshot.RECORD_KINDS for kind in kinds)
                listing["details"] = "Pipeline" in kinds
            except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
                pass  # not said: a record that cannot be compared is not called unchanged
        unpublished_here: set[str] = set()
        pictures_of: dict = {}  # the pictures each snapshot keeps, asked of the store once for all its notebooks
        for asset_id, history in assets.items():
            # In the newest snapshot by that snapshot's own record, which it has with or without an index
            current = asset_id in newest_records or asset_id in held[0]
            latest = newest_records.get(asset_id) or history[0][1]
            if not isinstance(latest.get("kind"), str) or latest.get("kind") not in snapshot.RECORD_KINDS:
                continue
            if latest.get("publish") is False:
                unpublished_here.add(asset_id)
                if unpublished_out is not None:
                    unpublished_out.add(asset_id)
                continue
            ref = parse_asset_ref(asset_id)
            hub = {"kind": latest["kind"], "version": "chartbook/v1", "id": asset_id, "pipeline": pipeline["id"],
                   "ref": {"name": ref.name, "kind": ref.kind}, "location": {"kind": "store"},
                   "metadata_present": metadata_present(latest), "current": current, "name": plain_line(latest.get("name") or ref.name, 200),
                   "description": plain_line(latest.get("description"), 2000), "snapshots": []}
            for i, (taken, listed) in enumerate(indexes):
                entry = {"commit": taken.commit, "made_at": taken.made_at, "present": False}
                from chartbook.versions import name_of
                entry["name"] = name_of(taken, found)
                entry["store"] = stores.name_of(taken.path)
                own = next(iter(by_id[i].get(asset_id, ())), None)
                entry["present"] = own is not None or asset_id in held[i]
                if entry["present"] and taken.let_through:
                    entry["let_through"] = taken.let_through
                if own is not None:
                    entry.update(_facts(own))
                elif entry["present"]:
                    # Held, by the snapshot's own record, and described by no index: its hash and size are in that record
                    entry.update(_facts(held[i][asset_id]))
                    if (taken.commit, taken.made_at) in no_index:
                        entry["no_index"] = no_index[(taken.commit, taken.made_at)]
                if own is not None and i + 1 < len(indexes) and _records_of(indexes[i + 1][1]):
                    # (An index before that is not there, or cannot be read, says nothing of whether this was added)
                    before = by_id[i + 1].get(asset_id, [])
                    try:
                        diff = indexdiff.diff(
                            {"records": _with_training(indexes[i + 1][0], before)}, {"records": _with_training(taken, [own])}, snapshots=True,
                        )
                        entry["changes"] = indexdiff.format_diff(diff)
                        # Whether this snapshot's record of the asset differs from the one before, and how, in a
                        # reviewer's words: a history lists the changes, and counts the snapshots that made none
                        entry["changed"] = not diff.empty
                        if diff.changed:
                            entry["words"] = "; ".join([*diff.changed[0].words, *indexdiff.column_words(diff.changed[0])])[:500]
                        elif diff.added:
                            entry["words"] = "added"
                    except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
                        entry["changes"] = "The stored metadata could not be compared."
                hub["snapshots"].append(entry)
            # What the page is made of: the record as the newest snapshot that has the asset holds it, and its write-up
            hub["stored"] = kept_for_a_page(latest)
            # A .tex table's IR, drawn as it is: only of the closed shape chartbook.texir makes, or not at all
            from chartbook import texir

            if isinstance(hub["stored"], dict):
                hub["stored"].pop("tex", None)
            if texir.well_formed(latest.get("tex")):
                hub["tex"] = latest["tex"]
                if isinstance(hub["stored"], dict):
                    hub["stored"]["tex"] = latest["tex"]
            if isinstance(latest.get("columns"), list):
                hub["column_count"] = len(latest["columns"])  # all of them: a page lists the first, and says how many more
            write_up = _write_up(latest, history[0][0], stores, documents)
            if write_up:
                hub["write_up"] = write_up
            # What it said in each snapshot that another pipeline pins: a citation there is of that value, not the newest.
            # Of one in which it was not published, that alone
            pinned = {}
            for taken, record, _ in history[1:]:
                if (pipeline["id"], taken.commit, taken.made_at) not in pins and (pipeline["id"], taken.commit, None) not in pins:
                    continue
                if record.get("publish") is False:
                    said = {"unpublished": True}
                elif latest["kind"] in ("Claim", "Table"):
                    said, now = ({k: kept_for_a_page(r[k]) for k in _PINNED_FIELDS if k in r} for r in (record, latest))
                    said["same"] = said == now
                else:
                    continue
                for entry in hub["snapshots"]:
                    if (entry["commit"], entry["made_at"]) == (taken.commit, taken.made_at):
                        pinned[entry["name"]] = said
            if pinned:
                hub["_pinned"] = pinned
            if history[0][0] is not versions[0]:
                # The page is made of an earlier snapshot's index: the newest has none, or does not have the asset
                hub["shown_from"] = {"commit": history[0][0].commit, "made_at": history[0][0].made_at}
            series = columns[id(history[0][2])].get(asset_id, [])
            hub["series"] = sum(1 for r in series if r.get("declared") is True)  # documented ones: every column that can be addressed has a Series record
            if latest["kind"] == "Dataframe":
                # What each column declares of itself: the pipeline's index has it in a record of its own, which a catalog's does not list
                said = {}
                for r in series:
                    if isinstance(r.get("column"), str):
                        declared = {k: kept_for_a_page(r[k]) for k in ("description", "unit", "units", "bounds", "range") if k in r}
                        if declared:
                            said[r["column"]] = declared
                if said:
                    hub["series_meta"] = dict(list(said.items())[:STORED_ITEMS])
            if latest["kind"] == "Dataframe":
                present = set(hub["metadata_present"])
                if any(r.get("declared") is True for r in columns[id(indexes[0][1])].get(asset_id, [])):
                    present.add("series")
                if asset_id in charted:
                    present.add("linked_charts")
                hub["metadata_present"] = sorted(present)
            from chartbook.index import stored_modified_at

            modified = stored_modified_at(latest)
            if modified:
                hub["location"]["modified_at"] = modified
            for key in ("license", "source", "sources", "tags", "columns", "row_count", "content_hash", "spec_hash", "size_bytes",
                        "inputs", "pinned_inputs", "trained_with", "trained_from", "inputs_now", "stale_inputs", "metrics", "date_range",
                        "frequency", "units", "category", "provider", "license_expiration", "maintainer", "links_out", "cited_by",
                        "body", "values", "table", "key_col", "bounds", "verified_by", "provenance", "format", "collection", "lead", "order", "tier"):
                if key in latest:
                    hub[key] = kept_for_a_page({key: latest[key]}, depth=-1)[key] if key in ("body", "values", "table", "bounds", "verified_by", "provenance") else latest[key]
            # What a reader sees of it beside, which a review of its numbers is of too: all of it to judge by, and as a page keeps it
            if (more := shown.well_formed(latest.get("shown"))) is not None:
                hub["shown"] = kept_for_a_page({"values": more}, depth=-1)["values"]
                hub[reviewed.SHOWN_HERE] = reviewed.Once(partial(dict, more))
            if (whole := reviewed.title_of(latest)) is not None:
                hub[reviewed.WHOLE_TITLE] = whole  # a page has a long one cut
            loc_path = (latest.get("location") or {}).get("path") if isinstance(latest.get("location"), dict) else None
            if isinstance(loc_path, str):
                safe_path = snapshot.safe_relative(loc_path)
                if safe_path is not None:
                    hub["location"]["path"] = safe_path
            is_nb = latest["kind"] == "Notebook" or (
                latest["kind"] == "Note"
                and (latest.get("format") == "notebook" or (isinstance(loc_path, str) and loc_path.lower().endswith(".ipynb")))
            )
            if is_nb:
                if latest["kind"] == "Note":
                    hub["format"] = "notebook"
                from chartbook.writers.react import MAX_DATA_BYTES

                # As much as the pipeline's own site shows of one
                nb_text = snapshot.stored_asset_text(history[0][0], stores, latest.get("content_hash"), MAX_DATA_BYTES)
                if not nb_text and isinstance(loc_path, str):
                    nb_text = snapshot.stored_document(history[0][0], stores, loc_path, MAX_DATA_BYTES, documents)
                size = latest.get("size_bytes")
                if not nb_text and type(size) is int and MAX_DATA_BYTES < size < BIGGEST:
                    hub["_notebook_too_large"] = size
                if nb_text:
                    hub["_notebook_text"] = nb_text
                    moment = (history[0][0].commit, history[0][0].made_at)
                    if moment not in pictures_of:
                        pictures_of[moment] = snapshot.stored_pictures(history[0][0], stores)
                    if pictures_of[moment]:
                        hub["_notebook_pictures"] = pictures_of[moment]
            # A page and a listing print these as numbers and as a hash: anything else a record says there is no fact
            for field in ("row_count", "size_bytes"):
                if field in hub and (not isinstance(hub[field], int) or isinstance(hub[field], bool) or not 0 <= hub[field] < BIGGEST):
                    del hub[field]
            if "content_hash" in hub and not isinstance(hub["content_hash"], str):
                del hub["content_hash"]
            if "spec_hash" in hub and not isinstance(hub["spec_hash"], str):
                del hub["spec_hash"]
            for field in ("inputs", "stale_inputs", "links_out", "cited_by"):
                value = hub.get(field)
                if value is not None:
                    hub[field] = [v for v in value if isinstance(v, str)] if isinstance(value, list) else []
            for field in ("pinned_inputs", "trained_with", "inputs_now"):
                value = hub.get(field)
                if value is not None:
                    hub[field] = {k: v for k, v in value.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(value, dict) else {}
            canonical = named_in_a_catalog(pipeline.get("dependencies", []))
            hub["inputs"] = [canonical(v) for v in (hub.get("inputs") or [])]
            hub["pinned_inputs"] = {canonical(k): v for k, v in (hub.get("pinned_inputs") or {}).items()}
            if hub.get("links_out"):
                # A link is written by the dependency's key too (`cb:r:claim/band#low`): the part after # is not of the name
                hub["links_out"] = [canonical(whole) + mark + part for whole, mark, part in (v.partition("#") for v in hub["links_out"])]
            shown_of.setdefault(str(history[0][0].path), (history[0][0], {}))[1][asset_id] = hub
            hub.pop("trained_from", None)  # computed from verified snapshot identities below
            records.append(hub)

        # Propagate sanitized Review records from this pipeline's newest indexed snapshot
        newest_indexed = next((listed for _, listed in indexes if listed), [])
        seen_review_ids = {r.get("id") for r in records if isinstance(r, dict) and r.get("kind") == "Review"}
        # A pipeline's index names a dependency's asset by its key in [dependencies], as its lock
        # does; the catalog names it by the dependency's ID, as its page is named
        named_as = {d.get("key", d["id"]): d["id"] for d in pipeline.get("dependencies", [])}

        def in_the_catalog(value: str) -> str:
            owner, separator, local = value.rpartition(":")
            return named_as.get(owner, owner) + separator + local if separator else named_as.get(value, value)  # noqa: B023 - called in this turn of the loop

        for raw_rec in newest_indexed:
            if not isinstance(raw_rec, dict) or raw_rec.get("kind") != "Review":
                continue
            rid = raw_rec.get("id")
            asset = raw_rec.get("asset")
            target_hash = raw_rec.get("target_hash")
            scope = raw_rec.get("scope", "value")
            if (
                not isinstance(rid, str)
                or rid in seen_review_ids
                or not rid.startswith(f"{pipeline['id']}:review/")
                or rid.count(":") != 1
                or not isinstance(asset, str)
                or not isinstance(target_hash, str)
                or scope not in ("value", "definition", PIPELINE_SCOPE)
                or (scope == PIPELINE_SCOPE and in_the_catalog(asset) not in named_as.values())
            ):
                continue
            resolved_asset = plain_line(in_the_catalog(asset), 300)
            if resolved_asset.split("#", 1)[0] in unpublished_here:
                continue
            seen_review_ids.add(rid)
            fields_clean = kept_for_a_page(raw_rec.get("fields") if isinstance(raw_rec.get("fields"), dict) else {})
            if not isinstance(fields_clean, dict):
                fields_clean = {}
            review = {
                "kind": "Review",
                "version": "chartbook/v1",
                "id": rid[:200],
                "pipeline": pipeline["id"],
                "asset": resolved_asset,
                "target_hash": plain_line(target_hash, 200),
                "scope": scope,
                "current": bool(raw_rec.get("current", False)),
                "status": raw_rec.get("status") if raw_rec.get("status") in ("fresh", "stale", "unbuilt", "unmatched") else "unmatched",
                "source_path": plain_line(raw_rec.get("source_path") or "", 500),
                "fields": fields_clean,
            }
            seen_definition = raw_rec.get("spec_hash") or raw_rec.get("definition_hash")
            if scope == "value" and isinstance(seen_definition, str) and re.fullmatch(r"[a-z0-9]+:[0-9a-f]{16,128}", seen_definition):
                review["spec_hash"] = seen_definition
            # The scores a review of a model was given for: judged anew with the hub's own, below
            if scope == "value" and isinstance(raw_rec.get("scores_hash"), str) and re.fullmatch(r"[a-z0-9]+:[0-9a-f]{16,128}", raw_rec["scores_hash"]):
                review["scores_hash"] = raw_rec["scores_hash"]
                if isinstance(raw_rec.get("scores"), dict):
                    review["scores"] = kept_for_a_page({"metrics": raw_rec["scores"]}, depth=-1)["metrics"]
            review.update({key: kept_for_a_page({"values": table}, depth=-1)["values"] for key, table in reviewed.read(raw_rec).items()})
            why = _why_out_of_date(raw_rec, [record for _, record, _ in assets.get(resolved_asset, ())])
            if why:
                review["why"] = plain_line(why, 600)
                if isinstance(raw_rec.get("hashed_before"), str):
                    review["hashed_before"] = plain_line(raw_rec["hashed_before"], 20)
            records.append(review)
    # Each review is judged by the assets as they are listed here, whichever snapshot it is from: those need both hashes of a definition
    given: dict = {}
    for review in records:
        if review.get("kind") == "Review":
            given.setdefault(review["asset"], []).append(review)
    for taken, hubs in shown_of.values():
        of_these = [review for asset_id in hubs for review in given.get(asset_id, ())]
        for asset_id, found in definitions_named(of_these, hubs, taken, stores, documents).items():
            hubs[asset_id].update({key: found[key] for key in ("spec_hash", reviewed.OTHER_HASH)})
        # And, to say what of a definition is another, the definitions themselves: laid out once, where one of these is out of date
        asked = [asset_id for asset_id in hubs if any(reviewed.DEFINITION in review for review in given.get(asset_id, ()))]
        declared = reviewed.Once(partial(_definitions_in, taken, stores, asked))
        for asset_id in asked:
            hubs[asset_id][reviewed.DEFINITION_HERE] = partial(_definition_of, declared, asset_id)
        # And of an index made before 0.9.2, what a page shows, from the files themselves
        silent = [asset_id for asset_id in hubs if reviewed.SHOWN_HERE not in hubs[asset_id] and given.get(asset_id)]
        hubs_shown = snapshot.shown_in_its_files(taken, stores, silent)
        for asset_id in silent:
            hubs[asset_id][reviewed.SHOWN_HERE] = here = hubs_shown(asset_id)
            if hubs[asset_id]["kind"] == "Claim" and here() is not None:
                hubs[asset_id]["shown"] = kept_for_a_page({"values": here()}, depth=-1)["values"]  # whether it is words alone
    result = []
    for entry in stores.entries:
        from chartbook.store import StoreUnreachableError
        try:
            held, unreadable = snapshot.readable_snapshots(entry.store) if entry.reachable else ([], [])
        except (StoreUnreachableError, OSError) as error:
            stores._unreachable(entry, error)
            held, unreadable = [], []
        counts = {}
        for taken in held:
            counts[taken.pipeline] = counts.get(taken.pipeline, 0) + 1
        from chartbook.config import shown_store_url
        result.append({"name": entry.name, "url": shown_store_url(entry.url), "read_only": entry.read_only,
                       "reachable": entry.reachable, "pipelines": counts, "routing": list(entry.pipelines),
                       "newest": held[-1].made_at if held else None, "unreadable": len(unreadable)})
    return result


def _definitions_in(taken, stores, asked: list) -> dict:
    from chartbook.store import StoreError

    try:
        return snapshot.definitions_in_its_files(taken, stores, asked, whole=True)
    except (StoreError, OSError, ValueError):
        # A store that went away since its index was read may be passed over: the review is out of date
        # all the same, and only which part of the definition changed is not said
        return {}


def _definition_of(declared: reviewed.Once, asset_id: str) -> Optional[dict]:
    return declared().get(asset_id, {}).get(snapshot.WHOLE_DEFINITION)


def _why_out_of_date(review: dict, history: list) -> Optional[str]:
    """Why a stored review of a pipeline's own asset is out of date, as a page says it; None where it holds, or nothing is said.

    As the snapshot's own index says it, which read the review's file and
    the definition. A review that keeps no numbers (there were too many, or
    ChartBook before 0.9.0 recorded it) is told from the snapshot that has
    the version it is of, where a store still has one.

    :param history: The asset's records, the newest snapshot's first; empty for another pipeline's asset.
    """
    if not history or review.get("status") not in ("stale", "unbuilt"):
        return None
    said = why_in_short(review)
    if review["status"] == "unbuilt":
        return said
    if (review.get("scope") or "value") == "value" and not reviewed.keeps_its_numbers(review) and history[0].get("kind") in ("Claim", "Table", "Dataframe"):
        then = next((record for record in history if record.get("content_hash") == review.get("target_hash")), None)
        if then is not None:
            given_for = {reviewed.VALUES: reviewed.values_of(then), reviewed.TEXT: reviewed.text_of(then), reviewed.DATA: reviewed.data_of(then)}
            change = reviewed.what_changed({**review, **{key: held for key, held in given_for.items() if held}}, history[0])
            if change.named:
                return change.why
    return said


def named_in_a_catalog(dependencies):
    """How a catalog names an asset that a pipeline's index names: by the dependency's ID, where the index has its key in ``[dependencies]``.

    A pipeline's index writes what an asset is made from as its lockfile
    does, ``KEY:KIND/NAME``; a catalog's pages, and the lines of its
    lineage, are by the ID. The catalog's site and ``chartbook audit
    --impact`` both read a snapshot's ``inputs`` through this.

    :param dependencies: The ``dependencies`` of the pipeline's own record in its index.
    :returns: A function of one reference, which leaves a pipeline's own (``KIND/NAME`` with no owner) as it is.
    """
    aliases = {
        d.get("key", d["id"]): d["id"] for d in (dependencies if isinstance(dependencies, list) else ())
        if isinstance(d, dict) and isinstance(d.get("id"), str) and isinstance(d.get("key", d["id"]), str)
    }

    def canonical(value):
        owner, separator, local = value.rpartition(":")
        return aliases.get(owner, owner) + separator + local if separator else value

    return canonical


def _own_records(taken) -> list:
    """The records a snapshot's own record lists of its assets, each a table; none where it lists none."""
    assets = getattr(taken, "assets", None)
    return [record for record in assets.values() if isinstance(record, dict)] if isinstance(assets, dict) else []


def _by_id(listed) -> dict[str, list]:
    """The records of a stored index by their ID, in the order listed; a list each, since an index from a store may have an ID twice."""
    found: dict[str, list] = {}
    for record in listed:
        if isinstance(record, dict) and isinstance(record.get("id"), str):
            found.setdefault(record["id"], []).append(record)
    return found


def _columns_of(listed) -> dict[str, list]:
    """The records of a stored index's columns, by the dataframe each is of."""
    found: dict[str, list] = {}
    for record in listed:
        if isinstance(record, dict) and record.get("kind") == "Series" and isinstance(record.get("dataframe"), str):
            found.setdefault(record["dataframe"], []).append(record)
    return found


def _with_training(taken, records: list) -> list:
    """The records of a snapshot's index, each model with what its version was trained on, which the index of the first snapshot to hold it leaves to the snapshot's own record."""

    def told(record: dict) -> dict:
        if record.get("kind") != "Model" or record.get("trained_with"):
            return record
        then = (taken.assets.get(record["id"].rpartition(":")[2]) or {}).get("trained_on")
        return {**record, "trained_with": then} if isinstance(then, dict) and then else record

    return [told(record) for record in records]


def _records_of(listed) -> list:
    """The records of a stored index that can be compared: each a table with a kind and an ID."""
    return [r for r in listed if isinstance(r, dict) and isinstance(r.get("kind"), str) and isinstance(r.get("id"), str)]


def read_whole(stores, unreadable=()) -> bool:
    """Whether the snapshots read from *stores* are all there are: no store away, and no record that could not be read."""
    if unreadable:
        return False
    away = getattr(stores, "not_reached", None)
    return not (away() if callable(away) else [])


def said_which(note) -> dict:
    """What a catalog's ``[pipelines."<id>"]`` table says of which repository an ID means, as :func:`selected_snapshots` takes it."""
    note = note if isinstance(note, dict) else {}
    return {"repository": note.get("repository"), "first_commit": note.get("first_commit")}


class SeveralProjects(ValueError):
    """An ID that snapshots of several projects have, where the catalog does not say which of them it means.

    What reads or writes by the ID stops on it. A listing leaves the
    pipeline out, lists the rest, and says so (:func:`without_several`).
    """

    def __init__(self, pipeline: str, why: str, projects: list):
        self.pipeline = pipeline
        self.why = why
        #: Each of them, newest first (:func:`chartbook.snapshot.claiming`)
        self.projects = projects
        super().__init__(self.said())

    def said(self, left_out: bool = False, catalog: str = "catalog.toml", at=None) -> str:
        """The pipeline's ID and what is wrong, the line that names each project, and what to do.

        :param left_out: Whether the rest is listed all the same.
        :param catalog: The file to write the line in, as it is shown.
        :param at: That file, for the command that leaves the pipeline out.
        """
        pipeline = self.pipeline
        lines = [f"{pipeline}{' is left out' if left_out else ''}: {self.why}.", f"To choose one, write its line in {catalog}, under the first:"]
        lines += [f'  [pipelines."{pipeline}"]', *(f"  {one['line']}  # {snapshot.said_of_claiming(one)}" for one in self.projects)]
        return "\n".join([*lines, "Or leave the pipeline out of the catalog:", f"  {to_leave_out(pipeline, at)}"])


def to_leave_out(pipeline: str, catalog=None) -> str:
    """The command that leaves a pipeline out of a catalog, which it names where that is not the one a command reads unasked."""
    from pathlib import Path

    from chartbook.config import get_default_catalog_path
    from chartbook.missing import _quoted

    try:
        named = catalog is not None and Path(catalog).resolve() != Path(get_default_catalog_path() or "").resolve()
    except (ValueError, OSError):  # settings that cannot be read: naming it is right whatever they say
        named = True
    return f"chartbook catalog disable {_quoted(pipeline)}{f' --catalog {_quoted(catalog)}' if named else ''}"


def without_several(manifest: dict) -> list:
    """A catalog without the pipelines whose ID several projects have, so that a listing shows the rest; and the :class:`SeveralProjects` of each.

    For what lists: `ls`, `search` and the catalog's site. What reads or
    writes by an ID loads the catalog whole, and stops on it.
    """
    if not manifest.get("store_pipelines") or manifest.get("_snapshots") is None:
        return []
    found, unreadable = manifest["_snapshots"]
    whole = read_whole(manifest.get("stores"), unreadable)
    of: dict = {}
    for taken in found:
        of.setdefault(taken.pipeline, []).append(taken)
    several = []
    for pipeline in manifest["store_pipelines"]:
        try:
            selected_snapshots(of.get(pipeline, []), pipeline, **said_which(manifest.get("pipeline_notes", {}).get(pipeline)), complete=whole)
        except SeveralProjects as error:
            several.append(error)
    left_out = {error.pipeline for error in several}
    manifest["store_pipelines"] = [pipeline for pipeline in manifest["store_pipelines"] if pipeline not in left_out]
    manifest["_left_out"] = left_out
    return several


def selected_snapshots(found, pipeline, repository=None, first_commit=None, complete=True):
    """Keep a catalog's versions within its selected repository identity.

    One ID is one pipeline, so where snapshots from several repositories
    claim an ID the catalog stops rather than guess, until its
    ``[pipelines."<id>"]`` table says which: by its address
    (*repository*), or, for a repository with no remote, by its first
    commit (*first_commit*), which is all that tells such a repository
    from another. The error prints the line to write for each of them.

    :param complete: Whether every store was read, and every record in
        them: where one is away (a drive not mounted), a note naming none
        of the repositories found may name one whose snapshots are there,
        and is not said to be wrong (:func:`read_whole`).
    :raises ValueError: If several repositories claim the ID and neither
        says which, or, of what was read whole, the note names none of them.
    """
    from chartbook.identity import repository_key
    chosen = [taken for taken in found if taken.pipeline == pipeline]
    groups = snapshot.by_repository(chosen)
    if repository or first_commit:
        if repository:
            key = repository_key(repository)
            kept = [taken for group in groups if any(repository_key(t.repository) == key for t in group if t.repository) for taken in group]
            line = f"repository = {repository!r}"
        else:
            kept = [taken for group in groups if any(t.first_commit == first_commit for t in group) for taken in group]
            line = f"first_commit = {first_commit!r}"
        if chosen and not kept and complete:
            # A note naming none of the repositories whose snapshots claim the ID (one renamed or moved, a hash
            # from another) would show the pipeline with no snapshot, and say nothing
            raise SeveralProjects(
                pipeline, f"the catalog's {line} is of none of the projects that have this ID", snapshot.claiming(chosen)
            )
        return kept
    if len(groups) > 1:
        raise SeveralProjects(pipeline, f"{len(groups)} projects have this ID", snapshot.claiming(chosen))
    return chosen


def dependency_records(dependencies, pins=()):
    """Only portable, typed dependency identity from a stored index."""
    import re
    from chartbook.identity import validate_pipeline_id
    if not isinstance(dependencies, list):
        return []
    pinned = {p.get("id"): p for p in pins if isinstance(p, dict) and isinstance(p.get("id"), str)}
    result = []
    for entry in dependencies:
        if not isinstance(entry, dict):
            continue
        pin = pinned.get(entry.get("key") or entry.get("id"), {})
        pin_location = pin.get("location") if isinstance(pin.get("location"), dict) else {}
        identity = pin.get("pinned_from") or pin_location.get("pipeline") or entry.get("pinned_from") or entry.get("id")
        try:
            validate_pipeline_id(identity)
        except ValueError:
            continue
        location = entry.get("location")
        if not isinstance(location, dict):
            location = {}
        commit = location.get("commit")
        moment = entry.get("snapshot")
        safe = {"id": identity, "via": "store", "location": {"kind": "store"}}
        alias = entry.get("key") or (entry.get("id") if identity != entry.get("id") else None)
        if isinstance(alias, str):
            try:
                validate_pipeline_id(alias)
            except ValueError:
                pass
            else:
                safe["key"] = alias
        if isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit):
            safe["location"]["commit"] = commit
        if isinstance(moment, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", moment):
            safe["snapshot"] = moment
        result.append(safe)
    return result


def metadata_present(record):
    """Remember completeness without retaining or following any stored machine path."""
    from chartbook.diagnostics import _value_is_missing
    present = {key for key, value in record.items() if not _value_is_missing(value)}
    location = record.get("location") if isinstance(record.get("location"), dict) else {}
    docs = record.get("docs") if isinstance(record.get("docs"), dict) else {}
    present.discard("docs")
    if docs.get("path"):
        present.add("docs_path")
    if not _value_is_missing(docs.get("text")):
        present.add("docs")
    if location.get("kind") == "file" and location.get("path"):
        present.add("path")
    if location.get("kind") in ("table", "query"):
        present.add(location["kind"])
        present.add("source")
    if record.get("kind") == "Pipeline":
        present.update(("id", "type", "enable_data_download"))
        if isinstance(record.get("scripts"), dict) and record["scripts"].get("build"):
            present.add("build")
        if docs.get("path"):
            present.add("readme")
    if record.get("inputs"):
        present.update(("depends_on", "dataframe", "trained_on"))
    return sorted(present)
