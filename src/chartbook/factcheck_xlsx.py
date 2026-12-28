"""Automated Excel (``.xlsx``) fact-checking and IV&V workbook for LaTeX documents."""

from __future__ import annotations

import contextlib
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence

from chartbook.export_tex import _validate_catalog_url, catalog_asset_url
from chartbook.replacing import replace_when_let

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_MACRO_RE = re.compile(
    r"\\(?P<macro>cbvallink|cbval|cbtable|cbchart)"
    r"(?:\s*\[[^\[\]{}]*\])?"
    r"\s*\{(?P<arg1>[^{}]*)\}"
    r"(?:\s*\{(?P<arg2>[^{}]*)\})?"
)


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
    if not summary:
        return ""
    parts: list[str] = []
    for scope, key in (("def", "current_definition"), ("val", "current_value")):
        entries = summary.get(key) or []
        names = [
            ((e.get("fields") or {}).get("reviewer") or e.get("reviewer") or "anon")
            for e in entries
            if isinstance(e, dict)
        ]
        if names:
            parts.append(f"{scope}: {', '.join(names)}")
    return "; ".join(parts) if parts else "0 current"


def _strip_comments_keep_lines(text: str) -> str:
    """Strip unescaped LaTeX ``%`` comments while preserving line numbers."""
    from chartbook.claims import _is_escaped

    out: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        cut = len(line)
        i = line.find("%")
        while i != -1:
            if not _is_escaped(line, i):
                cut = i
                break
            i = line.find("%", i + 1)
        out.append(line[:cut])
    return "\n".join(out)


def _scan_doc_macros(
    tex_files: Sequence[Path],
    base_dir: Path,
    pipeline_id: Optional[str],
    deps: dict[str, Any],
    known_ids: set[str],
) -> list[tuple[Path, int, str, str, Optional[str]]]:
    """Scan *tex_files* (following ``\\input`` / ``\\include``) for ``\\cbval``, ``\\cbvallink``, ``\\cbtable``, and ``\\cbchart``."""
    from chartbook.claims import _resolve_tex_include
    from chartbook.texir import unescape_ref

    input_re = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
    found: list[tuple[Path, int, str, str, Optional[str]]] = []
    seen: set[Path] = set()
    root_resolved = base_dir.resolve()

    def walk(path: Path, folders: tuple[Path, ...]) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            return
        if resolved in seen or not resolved.is_file():
            return
        seen.add(resolved)
        try:
            raw = resolved.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        cleaned = _strip_comments_keep_lines(raw)
        if resolved.name != "chartbook-values.tex":
            for match in _MACRO_RE.finditer(cleaned):
                macro = match.group("macro")
                arg1 = unescape_ref(match.group("arg1").strip())
                arg2 = unescape_ref((match.group("arg2") or "").strip())
                line = cleaned.count("\n", 0, match.start()) + 1
                if macro in ("cbval", "cbvallink") and arg2:
                    raw_ref = f"{arg1}#{arg2}"
                elif macro == "cbtable":
                    raw_ref = arg1 if "/" in arg1 else f"table/{arg1}"
                elif macro == "cbchart":
                    raw_ref = arg1 if "/" in arg1 else f"chart/{arg1}"
                else:
                    continue
                qref = _qualify_ref(raw_ref, pipeline_id, deps, known_ids)
                found.append((resolved, line, f"\\{macro}", raw_ref, qref))
        for inc in input_re.finditer(cleaned):
            target_name = inc.group(1).strip()
            if not target_name:
                continue
            cand = _resolve_tex_include(target_name, resolved, root_resolved, folders)
            if cand is not None:
                walk(cand, folders)

    for path in tex_files:
        try:
            main_dir = path.resolve().parent
        except OSError:
            main_dir = root_resolved
        walk(path, (main_dir,))
    return found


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
                    "kind": item.get("kind") or "",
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
                        "kind": cone_item.get("kind") or (cid.split(":", 1)[-1].split("/", 1)[0] if "/" in cid else ""),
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
) -> Path:
    """Write a styled IV&V / legal fact-checking ``.xlsx`` workbook to *output*."""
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

    for path, line, macro, raw_ref, qref in _scan_doc_macros(tex_files, base_dir, pipeline_id, deps, known_ids):
        idx += 1
        rows.append(
            _DocCitationRow(
                index=idx,
                citation_type=macro,
                location=_rel_location(path, line, base_dir),
                written=f"{macro}{{{raw_ref}}}",
                ref=raw_ref,
                canonical_ref=qref,
                stored_value="",
                unit="",
                status="EXHIBIT" if macro in (r"\cbtable", r"\cbchart") else "VALUE",
                content_hash="",
            )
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
        "Current Reviews",
        "Catalog Link",
        "IV&V Reviewer",
        "IV&V Verdict",
        "Legal Reviewer",
        "Legal Verdict",
        "Notes",
    ]
    doc_widths = [6, 14, 22, 22, 36, 15, 10, 13, 21, 24, 17, 16, 15, 16, 15, 28]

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
        stored = row.stored_value if isinstance(row.stored_value, (int, float)) else _safe_str(row.stored_value)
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
        "Current Reviews",
        "Upstream Cone",
        "Licenses",
        "Catalog Link",
    ]
    asset_widths = [38, 12, 26, 21, 21, 26, 40, 14, 17]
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
