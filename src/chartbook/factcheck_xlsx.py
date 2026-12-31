"""Automated Excel (``.xlsx``) fact-checking and IV&V workbook for LaTeX documents."""

from __future__ import annotations

import contextlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence

from chartbook.export_tex import _validate_catalog_url, catalog_asset_url
from chartbook.replacing import replace_when_let

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
#: The longest whole number a spreadsheet holds: past 15 digits it keeps zeros
_WHOLE_IN_A_SHEET = 10**15


@dataclass(frozen=True)
class _DocCitationRow:
    index: int
    citation_type: str
    location: str
    written: str
    ref: str
    canonical_ref: Optional[str]
    stored_value: Any
    unit: str
    status: str
    content_hash: str
    notes: str = ""


def _safe_str(value: Any) -> str:
    """Guard plain string cells against spreadsheet formula injection."""
    text = "" if value is None else str(value)
    if text and text[0] in _FORMULA_PREFIXES:
        return "'" + text
    return text


def _rel_location(path: Path, line: int, base_dir: Path) -> str:
    try:
        rel = path.resolve().relative_to(base_dir.resolve()).as_posix()
    except ValueError:
        rel = path.name
    return f"{rel}:{line}"


def _qualify_ref(raw_ref: str, pipeline_id: Optional[str], deps: dict[str, Any], known_ids: set[str]) -> Optional[str]:
    from chartbook.crosslinks import qualify_ref
    from chartbook.refs import parse_asset_ref

    if not pipeline_id:
        return None
    try:
        ref = parse_asset_ref(raw_ref, require_kind=True)
    except ValueError:
        return None
    qref, err = qualify_ref(ref, pipeline_id, deps, known_ids)
    if err or qref is None or not qref.pipeline_id:
        return None
    return str(qref)


def _format_reviews(summary: Optional[dict[str, Any]]) -> str:
    """How an asset's reviews stand, in the words `chartbook audit` prints for it.

    Each reviewer once, with their last verdict (who rejected it is not named
    as if they vouched for it), and a review that is out of date said as that.
    """
    if not summary:
        return ""
    from chartbook.audit import AssetReviewSummary, _reviews_said, _stale_pipeline_said

    # The audit's own class, so that a list the audit gains is one the words can be made of here too
    of = AssetReviewSummary(asset_id=str(summary.get("asset_id") or ""), kind=str(summary.get("kind") or ""), content_hash=summary.get("content_hash"))
    for name, value in vars(of).items():
        for into, said in ((value, name),) if isinstance(value, list) else ((revs, f"{name}_{word}") for word, revs in value.items()) if isinstance(value, dict) else ():
            into.extend(e for e in summary.get(said) or [] if isinstance(e, dict))
    said = [_reviews_said(of)]
    if not of.holds:
        said += _stale_pipeline_said(of.stale_pipeline)
        if len(said) > 1 and said[0] == "not reviewed":
            del said[0]
    return "; ".join(said)


def _macro_rows(
    tex_files: Sequence[Path], base_dir: Path, problems: Sequence[Any], qualify, first: int,
) -> list[_DocCitationRow]:
    """A row for each ``\\cbval``, ``\\cbvallink``, ``\\cbtable`` and ``\\cbchart`` the check reads, and FAIL with the reason for one in *problems*."""
    from chartbook import claims as claims_mod
    from chartbook.refs import declared_in
    from chartbook.resolve import reads_only

    said = {(p.file, p.line, p.written): " ".join(p.message.split()) for p in problems}
    loaded: dict[str, Any] = {}
    rows: list[_DocCitationRow] = []
    with reads_only(), declared_in(base_dir):  # as in the check: nothing is pinned for a workbook
        for path, line, written, asset in claims_mod.tex_macros(tex_files, base_dir):
            value = claims_mod.CBVAL_AT.fullmatch(written)
            part = value.group(2).strip() if value else ""
            ref = f"{asset}#{part}" if value else asset
            problem = said.get((path, line, written))
            held = data = None
            if value:
                problem = claims_mod._cbval_problem(asset, part, base_dir, loaded) or problem
                data = loaded.get(asset)
                with contextlib.suppress(LookupError, ValueError):
                    held = data.get_part(part) if data is not None else None
            rows.append(
                _DocCitationRow(
                    index=first + len(rows),
                    citation_type=written.split("{", 1)[0].split("[", 1)[0].strip(),
                    location=_rel_location(path, line, base_dir),
                    written=written,
                    ref=ref,
                    canonical_ref=qualify(ref),
                    stored_value="" if held is None else held.value,
                    unit=(held.unit if held is not None else None) or "",
                    status="FAIL" if problem else "VALUE" if value else "EXHIBIT",
                    content_hash=(getattr(data, "content_hash", None) or "")[:19],
                    notes=problem or "",
                )
            )
    return rows


def _collect_audit_context(base_dir: Path) -> tuple[Optional[str], dict[str, Any], set[str], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Load manifest/audit metadata read-only; returns ``(pipeline_id, deps, known_ids, review_by_id, asset_rows)``."""
    pipeline_id: Optional[str] = None
    deps: dict[str, Any] = {}
    known_ids: set[str] = set()
    review_by_id: dict[str, dict[str, Any]] = {}
    asset_rows: list[dict[str, Any]] = []

    try:
        from chartbook.manifest import load_manifest
        from chartbook.reviews import with_pinned_ids

        manifest = load_manifest(base_dir)
        pipeline_id = (manifest.get("project") or {}).get("id") or base_dir.name
        deps = with_pinned_ids(manifest.get("dependencies") or {}, base_dir)
        known_ids = {pipeline_id, *deps}
    except Exception:  # noqa: BLE001 - the sheet is made without them
        return pipeline_id, deps, known_ids, review_by_id, asset_rows

    try:
        from chartbook.audit import audit_assets

        report = audit_assets(base_dir).to_dict()
    except Exception:  # noqa: BLE001 - the sheet is made without them
        return pipeline_id, deps, known_ids, review_by_id, asset_rows

    seen_assets: set[str] = set()
    for item in report.get("assets") or []:
        aid = item.get("asset") or ""
        own = item.get("own_reviews") or {}
        if aid:
            review_by_id[aid] = own
        if aid and aid not in seen_assets:
            seen_assets.add(aid)
            cone = item.get("cone_assets") or []
            lic_issues = item.get("license_issues") or []
            asset_rows.append(
                {
                    "asset": aid,
                    "kind": str(item.get("kind") or "").lower(),
                    "pipeline": aid.split(":", 1)[0] if ":" in aid else (pipeline_id or ""),
                    "spec_hash": (item.get("spec_hash") or "")[:19],
                    "content_hash": (item.get("content_hash") or "")[:19],
                    "reviews": _format_reviews(own),
                    "upstream": ", ".join(c.get("asset_id", "") for c in cone if c.get("asset_id")) or "—",
                    "licenses": "OK" if not lic_issues else f"{len(lic_issues)} {'issue' if len(lic_issues) == 1 else 'issues'}",
                }
            )
        for cone_item in item.get("cone_assets") or []:
            cid = cone_item.get("asset_id") or ""
            if cid and cid not in review_by_id:
                review_by_id[cid] = cone_item
            if cid and cid not in seen_assets:
                seen_assets.add(cid)
                asset_rows.append(
                    {
                        "asset": cid,
                        "kind": str(cone_item.get("kind") or (cid.split(":", 1)[-1].split("/", 1)[0] if "/" in cid else "")).lower(),
                        "pipeline": cid.split(":", 1)[0] if ":" in cid else "",
                        "spec_hash": (cone_item.get("spec_hash") or "")[:19],
                        "content_hash": (cone_item.get("content_hash") or "")[:19],
                        "reviews": _format_reviews(cone_item),
                        "upstream": "—",
                        "licenses": "—",
                    }
                )
    return pipeline_id, deps, known_ids, review_by_id, asset_rows


def _style_sheet(ws, headers: Sequence[str], widths: Sequence[int]) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    header_fill = PatternFill(start_color="1F2937", end_color="1F2937", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    ws.append(list(headers))
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(col_idx)].width = widths[col_idx - 1]
    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(ws.max_row, 1)}"


def _write_catalog_link(
    cell,
    norm_catalog: Optional[str],
    canonical_ref: Optional[str],
    *,
    default_kind: Optional[str] = None,
) -> None:
    from openpyxl.styles import Font

    if not norm_catalog or not canonical_ref:
        cell.value = ""
        return
    try:
        url = catalog_asset_url(norm_catalog, canonical_ref, default_kind=default_kind)
    except ValueError:
        cell.value = ""
        return
    cell.value = "Open in Catalog"
    cell.hyperlink = url
    cell.font = Font(color="0563C1", underline="single")


def write_factcheck_xlsx(
    output: Path,
    results: Sequence[Any],
    *,
    base_dir: Path,
    tex_files: Sequence[Path] = (),
    catalog_url: Optional[str] = None,
    macro_problems: Sequence[Any] = (),
) -> Path:
    """Write a styled IV&V / legal fact-checking ``.xlsx`` workbook to *output*.

    :param macro_problems: What :func:`chartbook.claims.check_tex_macros`
        found of the paper's ``\\cbval``, ``\\cbtable`` and ``\\cbchart``, an old value among them.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, PatternFill

    norm_catalog = _validate_catalog_url(catalog_url) if catalog_url is not None else None
    pipeline_id, deps, known_ids, review_by_id, asset_rows = _collect_audit_context(base_dir)

    rows: list[_DocCitationRow] = []
    idx = 0
    for res in results:
        idx += 1
        ref_str = res.resolved_ref or res.hit.raw_ref
        qref = _qualify_ref(ref_str, pipeline_id, deps, known_ids)
        status = "UNCHECKED" if res.unchecked else ("OK" if res.ok else "FAIL")
        if res.hit.problem is not None:
            notes = " ".join(res.message.split())
        elif res.unchecked:
            notes = " ".join((res.unchecked_why or res.message or "").split())
        else:
            notes = ""
        rows.append(
            _DocCitationRow(
                index=idx,
                citation_type=r"\cbcheck",
                location=_rel_location(res.hit.file, res.hit.line, base_dir),
                written=" ".join(res.hit.written.split()),
                ref=ref_str,
                canonical_ref=qref,
                stored_value=res.stored_value,
                unit=res.stored_unit or "",
                status=status,
                content_hash=(res.content_hash or "")[:19],
                # A file that could not be read, or a citation that is not one, has nothing else to say for itself
                notes=notes,
            )
        )

    rows += _macro_rows(
        tex_files, base_dir, macro_problems, lambda ref: _qualify_ref(ref, pipeline_id, deps, known_ids), idx + 1,
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Document Citations"
    doc_headers = [
        "#",
        "Citation Type",
        "Location",
        "Written in Document",
        "Asset Reference",
        "Stored Value",
        "Unit",
        "Check Status",
        "Content Hash",
        "Reviews",
        "Catalog Link",
        "IV&V Reviewer",
        "IV&V Verdict",
        "Legal Reviewer",
        "Legal Verdict",
        "Notes",
    ]
    doc_widths = [6, 14, 22, 22, 36, 15, 10, 13, 21, 36, 17, 16, 15, 16, 15, 28]

    fills = {
        "OK": PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid"),
        "FAIL": PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid"),
        "UNCHECKED": PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid"),
        "VALUE": PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid"),
        "EXHIBIT": PatternFill(start_color="F3F4F6", end_color="F3F4F6", fill_type="solid"),
    }

    _style_sheet(ws, doc_headers, doc_widths)
    for r_offset, row in enumerate(rows, start=2):
        base_asset = (row.canonical_ref or row.ref).split("#", 1)[0]
        rev_text = _format_reviews(review_by_id.get(base_asset))
        stored = row.stored_value
        if not isinstance(stored, (int, float)):
            stored = _safe_str(stored)
        elif isinstance(stored, int) and abs(stored) >= _WHOLE_IN_A_SHEET:
            stored = str(stored)
        ws.append(
            [
                row.index,
                _safe_str(row.citation_type),
                _safe_str(row.location),
                _safe_str(row.written),
                _safe_str(row.canonical_ref or row.ref),
                stored,
                _safe_str(row.unit),
                _safe_str(row.status),
                _safe_str(row.content_hash),
                _safe_str(rev_text),
                "",
                "",
                "",
                "",
                "",
                _safe_str(row.notes),
            ]
        )
        status_cell = ws.cell(row=r_offset, column=8)
        if row.status in fills:
            status_cell.fill = fills[row.status]
        _write_catalog_link(ws.cell(row=r_offset, column=11), norm_catalog, row.canonical_ref)
        for col_idx in range(1, len(doc_headers) + 1):
            ws.cell(row=r_offset, column=col_idx).alignment = Alignment(vertical="top", wrap_text=True)

    from openpyxl.utils import get_column_letter

    ws.auto_filter.ref = f"A1:{get_column_letter(len(doc_headers))}{max(ws.max_row, 1)}"

    seen_assets = {item["asset"] for item in asset_rows}
    for row in rows:
        base_asset = (row.canonical_ref or row.ref).split("#", 1)[0]
        if not base_asset or ":" not in base_asset or base_asset in seen_assets:
            continue
        seen_assets.add(base_asset)
        pipe, rest = base_asset.split(":", 1)
        asset_rows.append(
            {
                "asset": base_asset,
                "kind": rest.split("/", 1)[0] if "/" in rest else "",
                "pipeline": pipe,
                "spec_hash": "",
                "content_hash": row.content_hash,
                "reviews": _format_reviews(review_by_id.get(base_asset)),
                "upstream": "—",
                "licenses": "—",
            }
        )

    ws_assets = wb.create_sheet(title="Assets & Lineage")
    asset_headers = [
        "Asset ID",
        "Kind",
        "Pipeline",
        "Definition Hash",
        "Content Hash",
        "Reviews",
        "Upstream Cone",
        "Licenses",
        "Catalog Link",
    ]
    asset_widths = [38, 12, 26, 21, 21, 36, 40, 14, 17]
    _style_sheet(ws_assets, asset_headers, asset_widths)
    for r_offset, item in enumerate(asset_rows, start=2):
        ws_assets.append(
            [
                _safe_str(item["asset"]),
                _safe_str(item["kind"]),
                _safe_str(item["pipeline"]),
                _safe_str(item["spec_hash"]),
                _safe_str(item["content_hash"]),
                _safe_str(item["reviews"]),
                _safe_str(item["upstream"]),
                _safe_str(item["licenses"]),
                "",
            ]
        )
        _write_catalog_link(
            ws_assets.cell(row=r_offset, column=9),
            norm_catalog,
            item["asset"],
            default_kind=item["kind"].lower() if item.get("kind") else None,
        )
        for col_idx in range(1, len(asset_headers) + 1):
            ws_assets.cell(row=r_offset, column=col_idx).alignment = Alignment(vertical="top", wrap_text=True)
    ws_assets.auto_filter.ref = f"A1:{get_column_letter(len(asset_headers))}{max(ws_assets.max_row, 1)}"

    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = out.with_name(f".{out.name}.{uuid.uuid4().hex[:12]}.tmp")
    try:
        wb.save(tmp_name)
        replace_when_let(tmp_name, out)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise
    return out
