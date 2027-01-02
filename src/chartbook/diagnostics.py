"""Utilities for generating metadata diagnostics reports."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from chartbook.config import published_only_build
from chartbook.manifest import _working_pipeline_ids, get_pipeline_manifest
from chartbook.textcharts import names_in

PROJECT_FIELDS: list[str] = [
    "name",
    "description",
    "maintainer",
    "contributors",
    "build",
    "os_compatibility",
    "repo_url",
]

DATAFRAME_FIELDS: list[str] = [
    "name",
    "description",
    "sources",
    "providers",
    "provider_links",
    "tags",
    "pull_method",
    "path",
]

CHART_FIELDS: list[str] = [
    "name",
    "description",
    "depends_on",
    "tags",
    "frequency",
    "observation_period",
    "release_lag",
    "release_timing",
    "units",
    "path",
]

TABLE_FIELDS: list[str] = []

NOTEBOOK_FIELDS: list[str] = []

NOTE_FIELDS: list[str] = []

#: "docs" means a write-up, however it is given: ``docs`` or ``docs_path``.
MODEL_FIELDS: list[str] = [
    "name",
    "description",
    "depends_on",
    "docs",
    "path",
]

#: A files asset is described as a dataframe is: where it came from, and a write-up.
FILES_FIELDS: list[str] = [
    "name",
    "description",
    "sources",
    "providers",
    "tags",
    "docs",
    "path",
]

#: Claims carry no mandatory metadata beyond body/body_path unless policy requires them.
CLAIM_FIELDS: list[str] = []

# Mutually exclusive doc fields (optional unless [policy.required] asks for "docs")
DOCS_FIELDS: tuple[str, str] = ("docs_path", "docs")

#: What is required where a policy does not say: a chart names the dataframes it is drawn from
DEFAULT_REQUIRED_FIELDS: dict[str, list[str]] = {"charts": ["depends_on"]}

#: ChartBook's recommended fields, by kind: what a missing field is warned about, never
#: failed for. A policy's [policy.recommended] replaces a kind's list.
DEFAULT_RECOMMENDED_FIELDS: dict[str, list[str]] = {
    "project": PROJECT_FIELDS,
    "dataframes": DATAFRAME_FIELDS,
    "charts": CHART_FIELDS,
    "tables": TABLE_FIELDS,
    "notebooks": NOTEBOOK_FIELDS,
    "notes": NOTE_FIELDS,
    "models": MODEL_FIELDS,
    "files": FILES_FIELDS,
    "claims": CLAIM_FIELDS,
}

# Optional chart fields (not required for diagnostics)
OPTIONAL_CHART_FIELDS: list[str] = [
    "series",
]


@dataclass
class DiagnosticRow:
    object_type: str
    object_name: str
    metadata_complete: bool
    identifier: str
    pipeline_id: str
    missing_fields: str
    page_link: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "Name": self.object_name,
            "Metadata Complete": self.metadata_complete,
            "Object Type": self.object_type,
            "Identifier": self.identifier,
            "Pipeline": self.pipeline_id,
            "Missing Fields": self.missing_fields,
            "Page Link": self.page_link,
        }


def _value_is_missing(value: Any) -> bool:
    """Return True if a metadata value should be treated as missing."""

    if value is None:
        return True

    if isinstance(value, str):
        return value.strip() == ""

    if isinstance(value, (list, tuple, set)):
        if len(value) == 0:
            return True
        return all(_value_is_missing(item) for item in value)

    if isinstance(value, dict):
        return len(value) == 0

    return False


def lines_have_units(words: Any) -> bool:
    """Whether each line of a chart written as text has a unit, by what the chart prints (:func:`chartbook.textcharts.drawn_words`): `units` would say it again."""
    lines = words.get("lines") if isinstance(words, dict) else None
    return isinstance(lines, dict) and bool(lines) and all(isinstance(one, dict) and one.get("unit") for one in lines.values())


def _with_its_words(name: str, entry: dict, pipeline_manifest: dict, asked: Iterable[str]) -> dict:
    """A chart's *entry* with what it prints, where `units` is asked for and the entry has none."""
    from chartbook import hashing, textcharts

    if "units" not in asked or not _value_is_missing(entry.get("units")) or not textcharts.is_text(entry, name):
        return entry
    try:
        return {**entry, "drawn_words": hashing.words_drawn(name, entry, pipeline_manifest, None)}
    except (OSError, ValueError):
        return entry  # what another pipeline declares is not here to read


def _collect_missing_fields(
    spec: dict[str, Any], required_fields: Iterable[str]
) -> list[str]:
    missing: list[str] = []
    for field in required_fields:
        if field == "docs":
            # A write-up counts whichever way it is given
            if all(_value_is_missing(spec.get(key)) for key in DOCS_FIELDS):
                missing.append(field)
        elif field == "path" and not all(
            _value_is_missing(spec.get(key)) for key in ("table", "query")
        ):
            # A dataframe in a source has a table or a query where a file
            # has a path: the place is given, which is what the rule asks
            continue
        elif field == "depends_on" and isinstance(spec.get(field), list):
            continue  # an empty list is an answer: made from nothing
        elif field == "units" and lines_have_units(spec.get("drawn_words")):
            continue  # a chart written as text, whose axes say them
        elif field not in spec or _value_is_missing(spec[field]):
            missing.append(field)
    return missing


def _check_mutually_exclusive_doc_fields(
    spec: dict[str, Any], doc_fields: tuple[str, str]
) -> list[str]:
    """Check mutually exclusive doc fields (exactly one must be provided).

    :param spec: The object specification dict.
    :param doc_fields: Tuple of (path_field, str_field) names.
    :returns: List of missing field descriptors (empty if valid).
    """
    path_key, str_key = doc_fields
    has_path = path_key in spec and not _value_is_missing(spec[path_key])
    has_str = str_key in spec and not _value_is_missing(spec[str_key])

    # Exactly one must be present
    if has_path or has_str:
        return []  # Valid - one is provided
    else:
        return [f"{path_key} or {str_key}"]  # Neither provided


def _build_page_link(object_type: str, identifier: str, pipeline_id: str) -> str:
    """Build relative page link for the diagnostics page.

    Returns paths relative to the cb/ directory (where diagnostics.md lives):
    - ./charts/{pipeline_id}.{chart_id}.html
    - ./dataframes/{pipeline_id}/{dataframe_id}.html
    - ./models/{pipeline_id}/{model_id}.html
    - ./files/{pipeline_id}/{files_id}.html
    - ./{note_id}.html
    - ../index.html (for pipelines, from cb/ up to root)
    """
    pipeline_slug = pipeline_id.replace("/", "--")
    if object_type == "chart":
        return f"./charts/{pipeline_slug}.{identifier}.html"
    elif object_type == "table":
        return f"./tables/{pipeline_slug}/{identifier}.html"
    elif object_type == "dataframe":
        return f"./dataframes/{pipeline_slug}/{identifier}.html"
    elif object_type == "model":
        return f"./models/{pipeline_slug}/{identifier}.html"
    elif object_type == "file":
        return f"./files/{pipeline_slug}/{identifier}.html"
    elif object_type == "claim":
        return f"./claims/{pipeline_slug}/{identifier}.html"
    elif object_type == "note":
        return f"./{identifier}.html"
    elif object_type == "pipeline":
        return f"./pipelines/{pipeline_slug}_README.html"
    else:
        return ""


def default_policy() -> dict[str, Any]:
    """The policy with nothing written: a chart names its dataframes, ChartBook's recommended fields, own reviews only."""
    return {
        "required": {kind: list(DEFAULT_REQUIRED_FIELDS.get(kind, [])) for kind in DEFAULT_RECOMMENDED_FIELDS},
        "recommended": {
            kind: [field for field in fields if field not in DEFAULT_REQUIRED_FIELDS.get(kind, [])] for kind, fields in DEFAULT_RECOMMENDED_FIELDS.items()
        },
        "dependencies": {"reviews": "own"},
    }


def get_active_policy(manifest: dict[str, Any]) -> dict[str, Any]:
    """Return the manifest's resolved policy, or :func:`default_policy`.

    Catalog manifests carry a resolved ``policy`` key; standalone pipelines
    fall back to the defaults.
    """
    policy = manifest.get("policy")
    if policy:
        return policy
    return default_policy()


def policy_fields(policy: dict[str, Any], lists: Iterable[str] = ("required", "recommended")) -> dict[str, list[str]]:
    """The fields of the named *lists* of a policy, by kind, in order and once each."""
    found: dict[str, list[str]] = {kind: [] for kind in DEFAULT_RECOMMENDED_FIELDS}
    for name in lists:
        for kind, fields in (policy.get(name) or {}).items():
            for field_name in fields:
                if field_name not in found.setdefault(kind, []):
                    found[kind].append(field_name)
    return found


def build_diagnostics(
    manifest: dict[str, Any],
    skip_pipelines: Iterable[str] = (),
    built: Optional[dict] = None,
    lists: Iterable[str] = ("required", "recommended"),
) -> list[DiagnosticRow]:
    """Generate diagnostics rows for all pipelines, dataframes, charts and models.

    Required fields come from the manifest's [policy] section when present
    (catalogs), otherwise from the default lists in this module.

    :param skip_pipelines: Pipelines left out of this build (``--no-strict``
        skips one whose files are missing): not part of the site, so not in
        its report either.
    :param built: A catalog's index, built already with the same
        *skip_pipelines*: not built again (reading a store in a synced
        folder takes seconds).
    """

    if manifest["project"]["type"] == "catalog":
        from chartbook import index
        from chartbook.writers.sphinx import SphinxWriter
        if built is None:
            built = index.build_index(manifest, skip_pipelines=skip_pipelines)
        writer = SphinxWriter(built, theme="catalog")
        catalog = next(r for r in built["records"] if r["kind"] == "Catalog")
        return [DiagnosticRow(row["Object Type"], row["Name"], row["Metadata Complete"], row["Identifier"], row["Pipeline"], row["Missing Fields"], row["Page Link"])
                for row in writer._diagnostics(catalog)]
    diagnostics: list[DiagnosticRow] = []
    # Pipelines and their assets by name, as the index lists them, so the
    # report does not change when a chartbook.toml is reordered
    skipped = set(skip_pipelines)
    pipeline_ids = sorted(p for p in _working_pipeline_ids(manifest) if p not in skipped)
    # The report shows what is required and what is recommended; `chartbook run --check` asks for each list alone
    asked = policy_fields(get_active_policy(manifest), lists)

    published_only = published_only_build()
    for pipeline_id in pipeline_ids:
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        project_meta = pipeline_manifest.get("project", {})
        # What [project] names as its code is the code of each of its assets
        required = {kind: [one for one in fields if one != "code" or kind == "project" or not project_meta.get("code")] for kind, fields in asked.items()}

        # (`chartbook run` draws the charts of one with no build script, which then needs none)
        of_project = [one for one in required["project"] if one != "build" or not names_in(pipeline_manifest)]
        pipeline_missing = _collect_missing_fields(project_meta, of_project)
        diagnostics.append(
            DiagnosticRow(
                object_type="pipeline",
                object_name=project_meta.get("name", pipeline_id),
                metadata_complete=len(pipeline_missing) == 0,
                identifier=pipeline_id,
                pipeline_id=pipeline_id,
                missing_fields=", ".join(pipeline_missing),
                page_link=_build_page_link("pipeline", pipeline_id, pipeline_id),
            )
        )

        dataframes = pipeline_manifest.get("dataframes", {})
        for dataframe_id, dataframe_meta in sorted(dataframes.items()):
            if published_only and dataframe_meta.get("publish") is False:
                continue
            dataframe_missing = _collect_missing_fields(
                dataframe_meta, required["dataframes"]
            )
            diagnostics.append(
                DiagnosticRow(
                    object_type="dataframe",
                    object_name=dataframe_meta.get("name", dataframe_id),
                    metadata_complete=len(dataframe_missing) == 0,
                    identifier=dataframe_id,
                    pipeline_id=pipeline_id,
                    missing_fields=", ".join(dataframe_missing),
                    page_link=_build_page_link("dataframe", dataframe_id, pipeline_id),
                )
            )

        charts = pipeline_manifest.get("charts", {})
        for chart_id, chart_meta in sorted(charts.items()):
            if published_only and chart_meta.get("publish") is False:
                continue
            chart_missing = _collect_missing_fields(_with_its_words(chart_id, chart_meta, pipeline_manifest, required["charts"]), required["charts"])
            diagnostics.append(
                DiagnosticRow(
                    object_type="chart",
                    object_name=chart_meta.get("name", chart_id),
                    metadata_complete=len(chart_missing) == 0,
                    identifier=chart_id,
                    pipeline_id=pipeline_id,
                    missing_fields=", ".join(chart_missing),
                    page_link=_build_page_link("chart", chart_id, pipeline_id),
                )
            )

        if required.get("tables"):
            for table_id, table_meta in sorted(
                (pipeline_manifest.get("tables") or {}).items()
            ):
                if published_only and table_meta.get("publish") is False:
                    continue
                table_missing = _collect_missing_fields(table_meta, required["tables"])
                diagnostics.append(
                    DiagnosticRow(
                        object_type="table",
                        object_name=table_meta.get("name", table_id),
                        metadata_complete=len(table_missing) == 0,
                        identifier=table_id,
                        pipeline_id=pipeline_id,
                        missing_fields=", ".join(table_missing),
                        page_link=_build_page_link("table", table_id, pipeline_id),
                    )
                )

        for model_id, model_meta in sorted((pipeline_manifest.get("models") or {}).items()):
            if published_only and model_meta.get("publish") is False:
                continue
            model_missing = _collect_missing_fields(
                model_meta, required.get("models", [])
            )
            diagnostics.append(
                DiagnosticRow(
                    object_type="model",
                    object_name=model_meta.get("name", model_id),
                    metadata_complete=len(model_missing) == 0,
                    identifier=model_id,
                    pipeline_id=pipeline_id,
                    missing_fields=", ".join(model_missing),
                    page_link=_build_page_link("model", model_id, pipeline_id),
                )
            )

        for files_id, files_meta in sorted((pipeline_manifest.get("files") or {}).items()):
            if published_only and files_meta.get("publish") is False:
                continue
            files_missing = _collect_missing_fields(files_meta, required.get("files", []))
            diagnostics.append(
                DiagnosticRow(
                    object_type="file",
                    object_name=files_meta.get("name", files_id),
                    metadata_complete=len(files_missing) == 0,
                    identifier=files_id,
                    pipeline_id=pipeline_id,
                    missing_fields=", ".join(files_missing),
                    page_link=_build_page_link("file", files_id, pipeline_id),
                )
            )

        if required.get("claims"):
            for claim_id, claim_meta in sorted(
                (pipeline_manifest.get("claims") or {}).items()
            ):
                if published_only and claim_meta.get("publish") is False:
                    continue
                claim_missing = _collect_missing_fields(claim_meta, required["claims"])
                diagnostics.append(
                    DiagnosticRow(
                        object_type="claim",
                        object_name=claim_meta.get("name", claim_id),
                        metadata_complete=len(claim_missing) == 0,
                        identifier=claim_id,
                        pipeline_id=pipeline_id,
                        missing_fields=", ".join(claim_missing),
                        page_link=_build_page_link("claim", claim_id, pipeline_id),
                    )
                )

        if required.get("notes"):
            for note_id, note_meta in sorted(
                (pipeline_manifest.get("notes") or {}).items()
            ):
                if published_only and note_meta.get("publish") is False:
                    continue
                note_missing = _collect_missing_fields(note_meta, required["notes"])
                diagnostics.append(
                    DiagnosticRow(
                        object_type="note",
                        object_name=note_meta.get("name", note_id),
                        metadata_complete=len(note_missing) == 0,
                        identifier=note_id,
                        pipeline_id=pipeline_id,
                        missing_fields=", ".join(note_missing),
                        page_link=_build_page_link("note", note_id, pipeline_id),
                    )
                )

        if required.get("notebooks"):
            for notebook_id, notebook_meta in sorted(
                pipeline_manifest.get("notebooks", {}).items()
            ):
                if published_only and notebook_meta.get("publish") is False:
                    continue
                notebook_missing = _collect_missing_fields(
                    notebook_meta, required["notebooks"]
                )
                diagnostics.append(
                    DiagnosticRow(
                        object_type="notebook",
                        object_name=notebook_meta.get("name", notebook_id),
                        metadata_complete=len(notebook_missing) == 0,
                        identifier=notebook_id,
                        pipeline_id=pipeline_id,
                        missing_fields=", ".join(notebook_missing),
                        page_link="",
                    )
                )

    return diagnostics


def write_diagnostics_csv(diagnostics: list[DiagnosticRow], output_path: Path) -> None:
    """Write diagnostics rows to a CSV file."""

    output_path.parent.mkdir(parents=True, exist_ok=True)

    if not diagnostics:
        # Write empty file with headers only
        fieldnames = [
            "Name",
            "Metadata Complete",
            "Object Type",
            "Identifier",
            "Pipeline",
            "Missing Fields",
            "Page Link",
        ]
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            import csv

            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
        return

    import csv

    rows = [row.to_dict() for row in diagnostics]
    fieldnames = list(rows[0].keys())

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def generate_metadata_diagnostics(
    manifest: dict[str, Any], docs_build_dir: Path, skip_pipelines: Iterable[str] = (), built: Optional[dict] = None
) -> list[DiagnosticRow]:
    """Create the metadata diagnostics CSV inside the docs build directory.

    :param built: The index this build made already (:func:`build_diagnostics`).
    :returns: The diagnostic rows, so callers can enforce strict policy.
    """

    diagnostics = build_diagnostics(manifest, skip_pipelines, built=built)
    diagnostics_dir = docs_build_dir / "_static" / "diagnostics"
    diagnostics_path = diagnostics_dir / "chartbook_metadata_diagnostics.csv"
    write_diagnostics_csv(diagnostics, diagnostics_path)
    return diagnostics
