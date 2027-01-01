"""Reviews as ChartBook 0.9.1 recorded them, of the numbers (``value``) or of the definition: ``chartbook review add`` writes neither now, and both are read."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import tomli_w

from chartbook import jsonfile, lock, reviewed, reviews, tomlfile
from chartbook.index import build_index
from chartbook.manifest import load_manifest
from chartbook.refs import parse_asset_ref


def add(folder: Path, asset: str, scope: str = "value", *, file: Optional[str] = None, **fields) -> dict:
    """Append a review of *asset* as it is now to its review file, and return it; approved by ann unless *fields* say otherwise."""
    manifest = load_manifest(folder)
    pipeline = manifest["project"]["id"]
    asset_id = reviews.canonical_asset_id(asset, pipeline, reviews.with_pinned_ids(manifest.get("dependencies") or {}, folder), where="a test")
    records = {r["id"]: r for r in build_index(manifest)["records"]}
    record = records.get(asset_id) or lock.read_lock(folder).assets[asset_id]
    entry = {"asset": asset, "target_hash": record["content_hash" if scope == "value" else "spec_hash"], "scope": scope}
    kept = []
    if scope == "value":
        if record.get("spec_hash"):
            entry["spec_hash"] = record["spec_hash"]
        if record["kind"] == "Model":
            metrics = record.get("metrics") or {}
            entry["scores_hash"] = reviews.scores_hash(metrics)
            kept.append(("scores", metrics if len(metrics) <= 50 else None))
        if record["kind"] in ("Claim", "Table"):
            kept.append((reviewed.VALUES, reviewed.values_of(record)))
        kept += [(reviewed.TEXT, reviewed.text_of(record)), (reviewed.DATA, reviewed.data_of(record))]
    else:
        kept.append((reviewed.DEFINITION, reviewed.definition_kept(reviews._definition_now(manifest, pipeline, asset_id, Path(folder)))))
    entry.update({key: jsonfile.in_words(one) if key != "scores" else one for key, one in kept if one and reviewed._fits(one)})
    entry.update({"reviewer": "ann", "verdict": "approved", "reviewed_at": "2026-12-01T10:00:00Z", **fields})
    path = Path(folder) / (file or f"reviews/{parse_asset_ref(asset).name}.toml")
    path.parent.mkdir(parents=True, exist_ok=True)
    before = tomlfile.read(path)["review"] if path.is_file() else []
    path.write_text(tomli_w.dumps({"review": [*before, {key: one for key, one in entry.items() if one is not None}]}), encoding="utf-8", newline="\n")
    return entry
