"""Append-only, hash-bound, free-form ``[[review]]`` logs across all ChartBook assets.

Implements Sections 2 and 6 of ``docs_src/design/reviews-and-audit.md``:

- Reviews live in separate git-committed TOML files outside any asset's hashed
  bytes (default ``./claims/reviews/*.toml``, customizable via ``[project] reviews``).
- ChartBook Core validates only three fields: ``asset``, ``target_hash``, and
  optional ``scope`` (``"value"`` default or ``"definition"``). Every other key
  is 100% free-form TOML, preserved verbatim in ``index.json`` and sanitized
  before rendering.
- ``scope = "value"`` matches ``asset.content_hash``; ``scope = "definition"``
  matches ``asset.spec_hash`` (falling back to legacy ``definition_hash`` on
  0.6 table/query Dataframes).
- Every review gets a deterministic, single-colon ID:
  ``<pipeline_id>:review/<16-hex>``.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional, Union

import tomlkit

from chartbook import tomlfile
from chartbook.hashing import escapes
from chartbook.refs import AssetRef, parse_asset_ref
from chartbook.replacing import replace_when_let
from chartbook.snapshot import safe_relative

#: Default directory scanned for ``*.toml`` review files when ``[project] reviews`` is omitted.
DEFAULT_REVIEWS_DIR = "claims/reviews"

#: Valid review scope values.
REVIEW_SCOPES = ("value", "definition")

#: Fields validated by ChartBook Core (cannot be overridden via ``--set`` in ``review add``).
RESERVED_REVIEW_KEYS = frozenset({"asset", "target_hash", "scope"})

#: Hash format expected in ``target_hash`` (e.g. ``sha256:<64-hex>``).
_HASH_RE = re.compile(r"^[a-z][a-z0-9_-]*:[0-9a-f]{8,128}\Z")


@dataclass(frozen=True)
class ReviewEntry:
    """One validated ``[[review]]`` entry from a git-committed TOML file."""

    id: str
    pipeline: str
    asset: str
    raw_asset: str
    target_hash: str
    scope: str
    source_path: str
    fields: dict[str, Any] = field(default_factory=dict)
    current: bool = False
    status: str = "unmatched"

    def to_record(self) -> dict[str, Any]:
        """Serialize as a ``chartbook/v1`` ``Review`` index record."""
        return {
            "kind": "Review",
            "version": "chartbook/v1",
            "id": self.id,
            "pipeline": self.pipeline,
            "asset": self.asset,
            "target_hash": self.target_hash,
            "scope": self.scope,
            "current": self.current,
            "status": self.status,
            "source_path": self.source_path,
            "fields": dict(self.fields),
        }


def utc_now_iso() -> str:
    """Current UTC timestamp in RFC 3339 format with trailing ``Z``."""
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_datetime(value: _dt.datetime) -> str:
    if value.tzinfo is None:
        dt_utc = value.replace(tzinfo=_dt.timezone.utc)
    else:
        dt_utc = value.astimezone(_dt.timezone.utc)
    if dt_utc.microsecond:
        return dt_utc.strftime("%Y-%m-%dT%H:%M:%S.%f").rstrip("0") + "Z"
    return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_review_value(value: Any, *, where: str = "review") -> Any:
    """Normalize a free-form TOML review value into strict JSON-compatible data (UTC ``Z`` datetimes)."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{where}: non-finite float {value!r} is not allowed in a review.")
        return value
    if isinstance(value, _dt.datetime):
        return _normalize_datetime(value)
    if isinstance(value, _dt.date):
        return value.isoformat()
    if isinstance(value, _dt.time):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [normalize_review_value(item, where=where) for item in value]
    if isinstance(value, Mapping):
        return {
            str(k): normalize_review_value(v, where=f"{where}.{k}")
            for k, v in value.items()
        }
    return str(value)


def normalize_review_fields(raw_fields: Mapping[str, Any], *, where: str = "review") -> dict[str, Any]:
    """Normalize all free-form review keys verbatim, formatting datetimes as UTC ``Z``."""
    return {
        str(k): normalize_review_value(v, where=f"{where}.{k}")
        for k, v in raw_fields.items()
        if k not in RESERVED_REVIEW_KEYS
    }


def discover_review_files(
    raw_manifest: Mapping[str, Any],
    base_dir: Union[str, Path],
    *,
    source: str = "chartbook.toml",
) -> list[Path]:
    """Return sorted absolute paths of review TOML files for a pipeline.

    - When ``[project] reviews`` is declared, expands those globs/paths safely
      via :func:`chartbook.manifest.expand_project_globs`.
    - When ``[project] reviews`` is omitted, discovers ``./claims/reviews/*.toml``
      if that directory exists.
    """
    from chartbook.manifest import expand_project_globs

    base = Path(base_dir).resolve()
    project = raw_manifest.get("project") if isinstance(raw_manifest.get("project"), Mapping) else {}
    declared = project.get("_reviews_declared") if isinstance(project, Mapping) else None
    patterns = project.get("reviews") if isinstance(project, Mapping) else None
    if declared is True or (declared is None and patterns is not None):
        return expand_project_globs(patterns or [], base, field="reviews", source=source)

    default_dir = base / DEFAULT_REVIEWS_DIR
    if not default_dir.is_dir():
        return []
    if escapes(default_dir, base) is not None:
        return []
    found: list[Path] = []
    for candidate in sorted(default_dir.glob("*.toml"), key=lambda p: p.name):
        if not candidate.is_file():
            continue
        if escapes(candidate, base) is not None:
            raise ValueError(
                f"{source}: review file {candidate} escapes the pipeline directory {base}."
            )
        found.append(candidate.resolve())
    return found


def canonical_asset_id(
    asset_ref_text: str,
    pipeline_id: str,
    dependencies: Optional[Mapping[str, Any]] = None,
    *,
    where: str = "review",
) -> str:
    """Normalize a review's ``asset`` reference to canonical ``<pipeline_id>:<asset>`` form."""
    if not isinstance(asset_ref_text, str) or not asset_ref_text.strip():
        raise ValueError(f"{where}: 'asset' must be a non-empty ChartBook asset reference.")
    try:
        ref = parse_asset_ref(asset_ref_text.strip())
    except ValueError as err:
        raise ValueError(f"{where}: invalid asset reference {asset_ref_text!r}: {err}") from err
    if ref.part is not None:
        raise ValueError(
            f"{where}: review asset {asset_ref_text!r} must target a whole asset (no '#{ref.part}' part)."
        )
    if ref.rev is not None:
        raise ValueError(
            f"{where}: review asset {asset_ref_text!r} cannot include '@{ref.rev}'; bind hashes via 'target_hash'."
        )
    if ref.registry is not None:
        raise ValueError(f"{where}: review asset {asset_ref_text!r} cannot include a registry prefix.")

    if ref.is_local:
        owner = pipeline_id
    else:
        owner = ref.pipeline_id or ""
        deps = dependencies or {}
        if owner in deps and isinstance(deps[owner], Mapping):
            dep_entry = deps[owner]
            owner = str(dep_entry.get("_canonical_id") or dep_entry.get("id") or owner)

    if "/" in owner:
        scope_part, pipe_part = owner.split("/", 1)
    else:
        scope_part, pipe_part = None, owner

    canonical = AssetRef(
        registry=None,
        scope=scope_part,
        pipeline=pipe_part,
        kind=ref.kind,
        name=ref.name,
    )
    return str(canonical)


def deterministic_review_id(
    pipeline_id: str,
    source_path: str,
    asset_id: str,
    target_hash: str,
    scope: str,
    fields: Mapping[str, Any],
    seq: int = 0,
) -> str:
    """Compute single-colon deterministic ``Review.id``: ``<pipeline_id>:review/<16-hex>``."""
    payload = {
        "source_path": source_path,
        "asset": asset_id,
        "target_hash": target_hash,
        "scope": scope,
        "fields": fields,
        "seq": seq,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()[:16]
    return f"{pipeline_id}:review/{digest}"


def evaluate_review_freshness(
    scope: str,
    target_hash: str,
    target_record: Optional[Mapping[str, Any]],
) -> tuple[bool, str]:
    """Compare a review's ``target_hash`` against *target_record* for *scope*.

    Returns ``(current, status)`` where ``status`` is one of:
    - ``"fresh"``: ``target_hash`` matches the current hash.
    - ``"stale"``: target asset exists and has a different current hash.
    - ``"unbuilt"``: target asset exists but has no current hash for *scope*.
    - ``"unmatched"``: target asset is not present in the index.
    """
    if target_record is None:
        return False, "unmatched"
    if scope == "value":
        actual = target_record.get("content_hash")
        if not isinstance(actual, str) or not actual:
            return False, "unbuilt"
        return (True, "fresh") if actual == target_hash else (False, "stale")
    if scope == "definition":
        actual = target_record.get("spec_hash") or target_record.get("definition_hash")
        if not isinstance(actual, str) or not actual:
            return False, "unbuilt"
        return (True, "fresh") if actual == target_hash else (False, "stale")
    return False, "unmatched"


def load_reviews(
    manifest: Mapping[str, Any],
    base_dir: Union[str, Path],
    *,
    records_by_id: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> list[ReviewEntry]:
    """Discover, validate, and evaluate all ``[[review]]`` entries for a pipeline.

    :param manifest: Loaded or raw pipeline manifest dict.
    :param base_dir: Pipeline root directory.
    :param records_by_id: Optional index record map (ID -> record) to compute
        ``current`` and ``status``.
    :raises ValueError: On malformed TOML, disallowed top-level tables, or
        invalid Core fields (``asset``, ``target_hash``, ``scope``).
    """
    base = Path(base_dir).resolve()
    project = manifest.get("project") if isinstance(manifest.get("project"), Mapping) else {}
    pipeline_id = str(project.get("id") or "")
    if not pipeline_id:
        from chartbook.identity import derive_pipeline_id

        pipeline_id = derive_pipeline_id(dict(project), base)
    dependencies = manifest.get("dependencies") if isinstance(manifest.get("dependencies"), Mapping) else {}

    files = discover_review_files(manifest, base, source=str(base / "chartbook.toml"))
    entries: list[ReviewEntry] = []

    for review_file in files:
        rel_posix = review_file.relative_to(base).as_posix()
        rel_display = f"./{rel_posix}"
        try:
            parsed = tomlfile.read(review_file)
        except Exception as err:  # noqa: BLE001
            raise ValueError(f"{review_file}: could not parse review TOML: {err}") from err

        bad_top = sorted(k for k in parsed if k != "review")
        if bad_top:
            hint = " Use [[review]], not [[reviews]]." if "reviews" in bad_top else ""
            raise ValueError(
                f"{review_file}: review files may only declare [[review]] entries; "
                f"found unexpected top-level key(s): {', '.join(bad_top)}.{hint}"
            )
        raw_list = parsed.get("review")
        if raw_list is None:
            continue
        if not isinstance(raw_list, list):
            raise ValueError(
                f"{review_file}: 'review' must be an array of tables ([[review]]), "
                f"got {type(raw_list).__name__}."
            )

        seen_fingerprints: dict[str, int] = {}
        for idx, item in enumerate(raw_list):
            where = f"{review_file}: review[{idx}]"
            if not isinstance(item, Mapping):
                raise ValueError(f"{where} must be a table.")

            raw_asset = item.get("asset")
            asset_id = canonical_asset_id(raw_asset, pipeline_id, dependencies, where=where)

            target_hash = item.get("target_hash")
            if not isinstance(target_hash, str) or not _HASH_RE.match(target_hash.strip()):
                raise ValueError(
                    f"{where}: 'target_hash' must be an algorithm-prefixed hash "
                    f'(e.g. "sha256:<hex>"), got {target_hash!r}.'
                )
            target_hash = target_hash.strip()

            scope = item.get("scope", "value")
            if not isinstance(scope, str) or scope not in REVIEW_SCOPES:
                raise ValueError(
                    f"{where}: 'scope' must be 'value' or 'definition', got {scope!r}."
                )

            fields = normalize_review_fields(item, where=where)

            # Duplicate-within-file disambiguation (seq = 0, 1, ...) so identical entries never collide
            fp_key = json.dumps(
                {
                    "source_path": rel_posix,
                    "asset": asset_id,
                    "target_hash": target_hash,
                    "scope": scope,
                    "fields": fields,
                },
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            seq = seen_fingerprints.get(fp_key, 0)
            seen_fingerprints[fp_key] = seq + 1

            review_id = deterministic_review_id(
                pipeline_id=pipeline_id,
                source_path=rel_posix,
                asset_id=asset_id,
                target_hash=target_hash,
                scope=scope,
                fields=fields,
                seq=seq,
            )

            target_record = records_by_id.get(asset_id) if records_by_id is not None else None
            current, status = evaluate_review_freshness(scope, target_hash, target_record)

            entries.append(
                ReviewEntry(
                    id=review_id,
                    pipeline=pipeline_id,
                    asset=asset_id,
                    raw_asset=raw_asset.strip(),
                    target_hash=target_hash,
                    scope=scope,
                    source_path=rel_display,
                    fields=fields,
                    current=current,
                    status=status,
                )
            )

    return entries


def _resolve_target_hashes(
    project_dir: Path,
    asset_ref: str,
) -> tuple[str, str, Optional[str], Optional[str], dict]:
    """Resolve *asset_ref* in *project_dir* and return ``(pipeline_id, canonical_id, spec_hash, content_hash, dependencies)``."""
    from chartbook import index, lock
    from chartbook.manifest import load_manifest

    manifest = load_manifest(project_dir)
    pipeline_id = manifest["project"]["id"]
    dependencies = manifest.get("dependencies") or {}
    canon_id = canonical_asset_id(asset_ref, pipeline_id, dependencies, where="review add")

    built = index.build_index(manifest)
    by_id = {r["id"]: r for r in built.get("records", []) if isinstance(r, dict) and isinstance(r.get("id"), str)}
    rec = by_id.get(canon_id)
    if rec is not None:
        spec_h = rec.get("spec_hash") or rec.get("definition_hash")
        content_h = rec.get("content_hash")
        return pipeline_id, canon_id, spec_h, content_h, dependencies

    # Cross-pipeline asset: inspect chartbook.lock
    locked = lock.read_lock(project_dir)
    if locked is not None and canon_id in locked.assets:
        lrec = locked.assets[canon_id]
        spec_h = lrec.get("spec_hash") or lrec.get("definition_hash")
        content_h = lrec.get("content_hash")
        return pipeline_id, canon_id, spec_h, content_h, dependencies

    raise ValueError(
        f"Asset {asset_ref!r} (canonical ID {canon_id!r}) was not found in {project_dir} "
        f"or its chartbook.lock. Check the reference or run `chartbook pin` first."
    )


def _default_review_file(base: Path, asset_ref: str) -> Path:
    ref = parse_asset_ref(asset_ref)
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", ref.name).strip("_") or "reviews"
    return base / DEFAULT_REVIEWS_DIR / f"{safe_name}.toml"


def add_review(
    project_dir: Union[str, Path],
    asset_ref: str,
    *,
    scope: str = "value",
    file_path: Optional[Union[str, Path]] = None,
    extra_fields: Optional[Mapping[str, Any]] = None,
) -> ReviewEntry:
    """Append one hash-bound ``[[review]]`` table using ``tomlkit`` without reformatting existing content.

    Computes ``spec_hash`` (when ``scope = "definition"``) or ``content_hash``
    (when ``scope = "value"``) automatically, fills ``reviewed_at`` as UTC RFC 3339
    ``Z`` unless already provided, and writes atomically.
    """
    if scope not in REVIEW_SCOPES:
        raise ValueError(f"Invalid review scope {scope!r}. Must be 'value' or 'definition'.")

    base = Path(project_dir).resolve()
    fields_in = dict(extra_fields or {})
    bad_reserved = sorted(set(fields_in) & RESERVED_REVIEW_KEYS)
    if bad_reserved:
        raise ValueError(
            f"Reserved review key(s) {', '.join(bad_reserved)} cannot be passed in extra fields; "
            f"they are computed automatically from the target asset and --scope."
        )

    pipeline_id, canon_id, spec_h, content_h, dependencies = _resolve_target_hashes(base, asset_ref)
    if scope == "definition":
        if not spec_h:
            raise ValueError(
                f"Asset {canon_id!r} has no spec_hash available to pin a definition review."
            )
        target_hash = spec_h
    else:
        if not content_h:
            raise ValueError(
                f"Asset {canon_id!r} has no content_hash (it has not been built yet). "
                f"Build the pipeline first, or use --scope definition to review its specification."
            )
        target_hash = content_h

    if "reviewed_at" not in fields_in:
        fields_in["reviewed_at"] = utc_now_iso()
    normalized_fields = normalize_review_fields(fields_in, where="review add")

    if file_path is not None:
        fp = Path(file_path)
        target_file = fp.resolve() if fp.is_absolute() else (base / fp).resolve()
    else:
        target_file = _default_review_file(base, asset_ref).resolve()

    if escapes(target_file, base) is not None:
        raise ValueError(
            f"Review file {target_file} escapes the pipeline directory {base}."
        )
    rel_posix = target_file.relative_to(base).as_posix()
    if safe_relative(rel_posix) is None:
        raise ValueError(f"Review file path {rel_posix!r} is not a safe relative path.")

    target_file.parent.mkdir(parents=True, exist_ok=True)
    if target_file.is_file():
        existing_text = target_file.read_text(encoding="utf-8")
        doc = tomlkit.parse(existing_text)
    else:
        doc = tomlkit.document()

    tbl = tomlkit.table()
    # Keep canonical ID for cross-pipeline refs; local form (e.g. claim/x or chart/y) for readability
    local_prefix = f"{pipeline_id}:"
    stored_asset = canon_id[len(local_prefix):] if canon_id.startswith(local_prefix) else canon_id
    tbl.add("asset", stored_asset)
    tbl.add("target_hash", target_hash)
    tbl.add("scope", scope)
    for k, v in normalized_fields.items():
        tbl.add(k, v)

    if "review" in doc:
        aot = doc["review"]
        if not isinstance(aot, tomlkit.items.AoT):
            raise ValueError(f"{target_file}: existing 'review' key is not an array of tables ([[review]]).")
        aot.append(tbl)
    else:
        aot = tomlkit.aot()
        aot.append(tbl)
        doc.add("review", aot)

    rendered = tomlkit.dumps(doc)
    if not rendered.endswith("\n"):
        rendered += "\n"

    tmp = target_file.with_name(f"{target_file.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(rendered)
        replace_when_let(tmp, target_file)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise

    # Recompute exact seq from updated file so returned ReviewEntry matches index.json identically
    parsed_after = tomlfile.read(target_file)
    all_raw = parsed_after.get("review") or []
    seq = max(
        sum(
            1
            for item in all_raw[:-1]
            if isinstance(item, Mapping)
            and canonical_asset_id(
                item.get("asset", ""),
                pipeline_id,
                dependencies,
                where=str(target_file),
            ) == canon_id
            and item.get("target_hash") == target_hash
            and item.get("scope", "value") == scope
            and normalize_review_fields(item, where=str(target_file)) == normalized_fields
        ),
        0,
    )
    review_id = deterministic_review_id(
        pipeline_id=pipeline_id,
        source_path=rel_posix,
        asset_id=canon_id,
        target_hash=target_hash,
        scope=scope,
        fields=normalized_fields,
        seq=seq,
    )
    return ReviewEntry(
        id=review_id,
        pipeline=pipeline_id,
        asset=canon_id,
        raw_asset=stored_asset,
        target_hash=target_hash,
        scope=scope,
        source_path=f"./{rel_posix}",
        fields=normalized_fields,
        current=True,
        status="fresh",
    )


def match_review_rule(review: Mapping[str, Any], rule: Mapping[str, Any]) -> bool:
    """Whether one *review* record satisfies a ``[[policy.reviews]]`` rule's scope & free-form match filters."""
    if not review.get("current"):
        return False
    if review.get("scope", "value") != rule.get("scope", "value"):
        return False
    match_spec = rule.get("match") or {}
    fields = review.get("fields") or {}
    for key, expected in match_spec.items():
        if key not in fields:
            return False
        actual = fields[key]
        if isinstance(expected, list):
            if actual not in expected:
                return False
        else:
            if actual != expected:
                return False
    return True
