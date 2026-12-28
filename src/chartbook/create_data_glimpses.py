"""
create_data_glimpses.py

Summarizes every dataframe a project declares in its chartbook.toml: file
metadata, column types, null rates, sample rows and numeric statistics.

The list of data files comes from the manifest and nowhere else. Whatever
builds the project (doit, Snakemake, Make, plain scripts) is not consulted,
and a data file the manifest does not declare is not a catalogued asset.
"""

import argparse
import glob
import os
import re
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from typing import Optional

import polars as pl

from chartbook import formats
from chartbook.manifest import _working_pipeline_ids, get_pipeline_manifest, load_manifest
from chartbook.utils import is_glob_pattern

# Default file size threshold (in MB) above which to use memory-efficient loading
DEFAULT_SIZE_THRESHOLD_MB = 50


def fix_glimpse_row_count(glimpse_text: str, actual_row_count: int) -> str:
    """Replace the sample row count in glimpse output with the actual total row count.

    Polars glimpse output starts with "Rows: X" where X is the number of rows in the
    sampled DataFrame. This function replaces that with the actual total row count.

    :param glimpse_text: The glimpse output text from Polars.
    :type glimpse_text: str
    :param actual_row_count: The actual total number of rows in the dataset.
    :type actual_row_count: int
    :returns: The glimpse text with the corrected row count.
    :rtype: str
    """
    return re.sub(r"^Rows: \d+", f"Rows: {actual_row_count}", glimpse_text)


@dataclass(frozen=True)
class DeclaredDataframe:
    """A dataframe as a manifest declares it.

    Attributes:
        pipeline_id: The pipeline that declares it.
        dataframe_id: Its key in that pipeline's ``[dataframes]`` table.
        name: Its display name (the ID when no ``name`` is set).
        path: Where its data lives, absolute. Contains glob characters for
            partitioned data.
        format: Its ``format``, if the manifest gives one; else its path's
            ending says it (:mod:`chartbook.formats`).
        read_options: Its ``read_options``, if the manifest gives them.
        files, listed, inside: For one read from the store, its files as
            :class:`chartbook.resolve.FileLocation` has them: a store may
            keep each file once (a store that ChartBook
            0.5 laid out), so they may sit in several snapshot folders, and
            *path* is then no folder to read.
    """

    pipeline_id: str
    dataframe_id: str
    name: str
    path: Path
    format: Optional[str] = field(default=None, compare=False)
    read_options: Optional[dict] = field(default=None, compare=False)
    files: tuple = field(default=(), compare=False)
    listed: tuple = field(default=(), compare=False)
    inside: Optional[dict] = field(default=None, compare=False)

    @property
    def is_glob(self) -> bool:
        # A path that is there is itself, whatever it holds (``run [1]``)
        return is_glob_pattern(self.path) and not self.path.exists()

    def data_files(self) -> list[str]:
        """The files on disk behind this dataframe; empty if not built yet."""
        if self.inside:
            return [str(where) for _, where in sorted(self.inside.items())]
        if self.is_glob:
            from chartbook.hashing import split_glob

            return sorted(glob.glob(split_glob(self.path)[1], recursive=True))
        return [str(self.path)] if self.path.exists() else []


def find_declared_dataframes(manifest):
    """List the dataframes a manifest declares, in manifest order.

    For a catalog this covers every member pipeline. A dataframe declared
    without a ``path`` has no data to summarize and is left out.

    :param manifest: A manifest from :func:`chartbook.manifest.load_manifest`.
    :type manifest: dict
    :returns: One entry per declared dataframe that has a path.
    :rtype: list[DeclaredDataframe]
    """
    declared = []
    if manifest["project"]["type"] == "catalog":
        from chartbook import snapshot
        from chartbook.hubs import said_which, selected_snapshots
        from chartbook.refs import AssetRef
        from chartbook.resolve import _held_in
        stores = manifest["stores"]
        found, unreadable = snapshot.readable_snapshots(stores)
        from chartbook.hubs import read_whole

        whole = read_whole(stores, unreadable)
        for pipeline_id in manifest.get("store_pipelines", []):
            candidates = selected_snapshots(found, pipeline_id, **said_which(manifest.get("pipeline_notes", {}).get(pipeline_id)), complete=whole)
            if not candidates:
                continue
            newest = max(candidates, key=lambda t: t.made_at)
            names = {r["id"]: r["name"] for r in snapshot.stored_assets(newest, stores)}
            for record in newest.assets.values():
                if record.get("kind") != "Dataframe" or not record.get("content_hash"):
                    continue
                name = record["ref"]["name"]
                location, why = _held_in(AssetRef(name=name).in_pipeline(pipeline_id), newest, found, stores)
                if location is None:
                    raise ValueError(f"{pipeline_id}:{name}: {why}")
                declared.append(DeclaredDataframe(pipeline_id=pipeline_id, dataframe_id=name,
                    name=names.get(record["id"]) or name, path=location.path,
                    format=location.format, read_options=location.read_options,
                    files=tuple(location.files), listed=tuple(location.listed), inside=dict(location.inside)))
        return sorted(declared, key=lambda r: (r.pipeline_id, r.dataframe_id))
    for pipeline_id in _working_pipeline_ids(manifest):
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        for dataframe_id, dataframe in pipeline_manifest.get("dataframes", {}).items():
            resolved_path = dataframe.get("_resolved_path")
            if resolved_path is None:
                continue
            declared.append(
                DeclaredDataframe(
                    pipeline_id=pipeline_id,
                    dataframe_id=dataframe_id,
                    name=dataframe.get("name", dataframe_id),
                    path=Path(resolved_path),
                    format=dataframe.get("format"),
                    read_options=dataframe.get("read_options"),
                )
            )
    return declared


def get_dataset_report(
    filepath,
    include_stats=True,
    size_threshold_mb=DEFAULT_SIZE_THRESHOLD_MB,
    format=None,
    read_options=None,
    files=(),
    listed=(),
    inside=None,
):
    """Return a dict with file metadata, shape, columns, sample values, numeric stats, and glimpse.

    For files larger than size_threshold_mb, uses memory-efficient loading by only
    collecting sampled data and correcting the row count in glimpse output. The
    file is read as ``data.load()`` reads it (:mod:`chartbook.formats`).

    :param filepath: Path to the file, a glob pattern matching the files of a
        partitioned dataset, or a folder of them.
    :type filepath: str or Path
    :param include_stats: If True, include numeric column statistics.
    :type include_stats: bool
    :param size_threshold_mb: File size threshold in MB above which to use memory-efficient loading.
    :type size_threshold_mb: float
    :param format: The dataframe's ``format``, if its manifest gives one; else its path's ending says it.
    :type format: str, optional
    :param read_options: The dataframe's ``read_options``, if its manifest gives them.
    :type read_options: dict, optional
    :param files: For a dataframe read from the store, its files, where the
        store keeps them, as :class:`chartbook.resolve.FileLocation` has them.
    :param listed: And every file of it, by its path inside the asset.
    :param inside: And where each is, by that path.
    :returns: A dict containing file metadata, shape, columns, sample values, numeric stats, and glimpse.
    :rtype: dict
    """
    report = {}
    filepath = str(filepath)
    try:
        # File info; a glob or a folder is one dataset spread over many files
        reading = formats.reading(filepath, format, read_options)
        if inside or is_glob_pattern(filepath) or os.path.isdir(filepath):
            # From the store, the files where they are kept; a glob or a folder is one dataset spread over many files
            part_files = formats.files_of(filepath, reading, files, listed, inside)
            report["file_size_bytes"] = sum(os.path.getsize(f) for f in part_files)
        else:
            report["file_size_bytes"] = os.path.getsize(filepath)
        report["file_size_mb"] = report["file_size_bytes"] / (1024 * 1024)
        report["file_type"] = reading.format.upper()

        # Determine if this is a large file
        is_large_file = report["file_size_mb"] > size_threshold_mb

        # Load data lazily, as data.load() does
        lf = formats.scan(filepath, format, read_options, files=files, listed=listed, inside=inside)

        # Get schema without loading data
        schema = lf.collect_schema()
        report["n_cols"] = len(schema)

        # Get row count efficiently (works for both small and large files)
        row_count_df = lf.select(pl.len().alias("count")).collect()
        report["n_rows"] = row_count_df["count"][0]

        # Get null counts - skip for large files to avoid OOM
        if not is_large_file and len(schema) > 0:
            null_count_exprs = [formats._this_column(col).null_count().alias(col) for col in schema]
            null_counts = lf.select(null_count_exprs).collect().to_dicts()[0]
        else:
            null_counts = {}

        # Columns info
        columns = []
        for col in schema:
            dtype = str(schema[col])
            if is_large_file:
                n_null = None
                pct_null = None
            else:
                n_null = null_counts.get(col, 0)
                pct_null = (
                    (n_null / report["n_rows"] * 100) if report["n_rows"] > 0 else 0.0
                )
            columns.append(
                {"name": col, "dtype": dtype, "pct_null": pct_null, "n_null": n_null}
            )
        report["columns"] = columns

        # Sample values - only collect first 5 rows
        sample_df = lf.head(5).collect()
        sample = sample_df.to_dicts()
        report["sample_values"] = sample

        # Capture polars text representation of first 5 rows
        if sample_df.width > 0:
            output = StringIO()
            with redirect_stdout(output):
                sample_df.glimpse()
            sample_text = output.getvalue()
            # Fix row count in sample text to show actual total rows
            report["sample_text"] = fix_glimpse_row_count(sample_text, report["n_rows"])
        else:
            report["sample_text"] = f"Rows: {report['n_rows']}\nColumns: 0\n"

        # Numeric stats (only if requested)
        numeric_types = {
            pl.Int8,
            pl.Int16,
            pl.Int32,
            pl.Int64,
            pl.UInt8,
            pl.UInt16,
            pl.UInt32,
            pl.UInt64,
            pl.Float32,
            pl.Float64,
        }
        numeric_cols = [c for c in schema if schema[c] in numeric_types]
        numeric_stats = []

        if include_stats and numeric_cols and not is_large_file:
            # Only compute stats for small files - large files skip entirely to avoid OOM
            stats_exprs = []
            for c in numeric_cols:
                expr = formats._this_column(c)
                stats_exprs.extend(
                    [
                        expr.min().alias(f"{c}_min"),
                        expr.max().alias(f"{c}_max"),
                        expr.mean().alias(f"{c}_mean"),
                        expr.median().alias(f"{c}_median"),
                    ]
                )

            stats_df = lf.select(stats_exprs).collect()
            stats_dict = stats_df.to_dicts()[0]

            for col in numeric_cols:
                numeric_stats.append(
                    {
                        "name": col,
                        "min": stats_dict.get(f"{col}_min"),
                        "max": stats_dict.get(f"{col}_max"),
                        "mean": stats_dict.get(f"{col}_mean"),
                        "median": stats_dict.get(f"{col}_median"),
                    }
                )
        report["numeric_stats"] = numeric_stats

        # Glimpse - use memory-efficient loading for large files
        if is_large_file:
            # For large files, only collect a sample and fix the row count
            glimpse_df = lf.head(100).collect()
        else:
            # For small files, collect more data for better representation
            glimpse_df = lf.head(100).collect()

        if glimpse_df.width > 0:
            output = StringIO()
            with redirect_stdout(output):
                glimpse_df.glimpse(max_items_per_column=0)
            glimpse_text = output.getvalue()
            # Fix row count in glimpse to show actual total rows
            report["glimpse"] = fix_glimpse_row_count(glimpse_text, report["n_rows"])
        else:
            report["glimpse"] = f"Rows: {report['n_rows']}\nColumns: 0\n"

    # A panic in polars is a BaseException: one dataframe's error, not the report's end
    except (Exception, pl.exceptions.PanicException) as e:
        report["error"] = f"Could not read file - {e!s}"
    return report


def format_file_size(size_bytes):
    """Format file size in human-readable format.

    :param size_bytes: The file size in bytes.
    :type size_bytes: int
    :returns: The formatted file size string.
    :rtype: str
    """
    size_mb = size_bytes / (1024 * 1024)
    if size_mb < 1:
        return f"{size_bytes} bytes"
    elif size_mb < 1024:
        return f"{size_mb:.1f} MB"
    else:
        return f"{size_mb / 1024:.1f} GB"


def heading_anchors(headings):
    """The anchor of each heading of one report, in their order, as GitHub and Sphinx name it.

    In small letters, a space as ``-`` and any other sign but ``-`` and ``_``
    left out: ``acme/rates:my_data`` is ``#acmeratesmy_data``. The second of
    two alike gets ``-1``, so each place is its own.

    :param headings: Every heading in the report, in order, whether linked to or not.
    :returns: Their anchors, without ``#``.
    """
    anchors, seen = [], set()
    for heading in headings:
        plain = "".join(c for c in heading.strip().lower().replace(" ", "-") if c.isalnum() or c in "-_")
        anchor, number = plain, 0
        while anchor in seen:
            number += 1
            anchor = f"{plain}-{number}"
        seen.add(anchor)
        anchors.append(anchor)
    return anchors


def _section_headings(dataframes):
    """Map each dataframe to a unique section heading.

    A dataframe's own ID is enough within one pipeline. Across the pipelines
    of a catalog, IDs can repeat, so each is qualified as ``pipeline:dataframe``.
    """
    qualify = len({d.pipeline_id for d in dataframes}) > 1
    return {
        d: f"{d.pipeline_id}:{d.dataframe_id}" if qualify else d.dataframe_id
        for d in dataframes
    }


def _same_but_for_time(path: Path, text: str) -> bool:
    """Whether the report at *path* says what *text* says, but for the line that says when it was made."""
    try:
        kept = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    return re.sub(r"(?m)^Generated: .*$", "", kept, count=1) == re.sub(r"(?m)^Generated: .*$", "", text, count=1)


def create_txt_report(
    dataframes,
    include_samples=True,
    include_stats=True,
    size_threshold_mb=DEFAULT_SIZE_THRESHOLD_MB,
):
    """Create a human-readable TXT format Data Glimpses Report.

    :param dataframes: The declared dataframes to include, each with its data on disk.
    :type dataframes: list[DeclaredDataframe]
    :param include_samples: If True, include sample values sections.
    :type include_samples: bool
    :param include_stats: If True, include numeric column statistics sections.
    :type include_stats: bool
    :param size_threshold_mb: File size threshold in MB above which to use memory-efficient loading.
    :type size_threshold_mb: float
    :returns: The report content as a string.
    :rtype: str
    """
    output_lines = []
    headings = _section_headings(dataframes)

    # Header
    output_lines.append("# Data Glimpses Report")
    # In UTC, and said so, as every time on the site is
    output_lines.append(f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}")
    output_lines.append(f"Total dataframes: {len(dataframes)}")
    output_lines.append("")

    # Summary section grouped by the pipeline that declares each dataframe
    output_lines.append("## Summary of Dataframes by Pipeline")
    output_lines.append("")

    by_pipeline = {}
    for dataframe in dataframes:
        by_pipeline.setdefault(dataframe.pipeline_id, []).append(dataframe)

    # Those of the summary come first, and count: a dataframe may be named as its pipeline is
    before = ["Data Glimpses Report", "Summary of Dataframes by Pipeline", *by_pipeline]
    anchors = dict(zip(dataframes, heading_anchors([*before, *(headings[d] for d in dataframes)])[len(before):]))
    for pipeline_id, pipeline_dataframes in by_pipeline.items():
        output_lines.append(f"### {pipeline_id}")
        for dataframe in pipeline_dataframes:
            output_lines.append(
                f"- [`{dataframe.dataframe_id}`](#{anchors[dataframe]}): {dataframe.name}"
            )
        output_lines.append("")

    output_lines.append("---")

    # Process each dataframe
    for dataframe in dataframes:
        report = get_dataset_report(
            dataframe.path,
            include_stats=include_stats,
            size_threshold_mb=size_threshold_mb,
            format=dataframe.format,
            read_options=dataframe.read_options,
            files=dataframe.files,
            listed=dataframe.listed,
            inside=dataframe.inside,
        )

        output_lines.append("")
        output_lines.append(f"## {headings[dataframe]}")
        output_lines.append(f"**Name:** {dataframe.name}")
        output_lines.append(f"**Path:** `{dataframe.path}`")

        if "error" in report:
            output_lines.append(f"**ERROR:** {report['error']}")
            output_lines.append("---")
            continue

        # File metadata
        kind = formats.NAMES.get(report["file_type"].lower(), report["file_type"])
        output_lines.append(
            f"**Size:** {format_file_size(report['file_size_bytes'])} | **Type:** {kind[0].upper() + kind[1:]} | **Shape:** {report['n_rows']:,} rows × {report['n_cols']} columns"
        )
        output_lines.append("")

        # Columns section
        output_lines.append("### Columns")
        output_lines.append("```")
        for col in report["columns"]:
            if col["pct_null"] is not None and col["pct_null"] > 0:
                null_info = f" ({col['pct_null']:.1f}% null)"
            else:
                null_info = ""
            output_lines.append(f"{col['name']:<40} {col['dtype']:<15}{null_info}")
        output_lines.append("```")
        output_lines.append("")

        # Sample values section (conditional)
        if include_samples:
            output_lines.append("### Sample Values (first 5 rows)")
            output_lines.append("```")
            output_lines.append(report["sample_text"].rstrip())
            output_lines.append("```")
            output_lines.append("")

        # Numeric statistics section (conditional)
        if include_stats and report["numeric_stats"]:
            output_lines.append("### Numeric Column Statistics")
            output_lines.append("```")
            for stat in report["numeric_stats"]:
                # A column with no non-null values has no mean to format
                mean = "None" if stat["mean"] is None else f"{stat['mean']:.2f}"
                output_lines.append(
                    f"{stat['name']}: min={stat['min']}, max={stat['max']}, "
                    f"mean={mean}, median={stat['median']}"
                )
            output_lines.append("```")
            output_lines.append("")

        # Add separator between datasets
        output_lines.append("---")

    # Remove the final separator so document doesn't end with a transition
    if output_lines and output_lines[-1] == "---":
        output_lines.pop()
        # Also remove the empty line before it if it exists
        if output_lines and output_lines[-1] == "":
            output_lines.pop()

    return "\n".join(output_lines)


def main(
    output_dir=None,
    no_samples=False,
    no_stats=False,
    size_threshold=DEFAULT_SIZE_THRESHOLD_MB,
    project_dir=None,
):
    """Main function to create the data glimpses report for a project.

    :param output_dir: Directory to save ``data_glimpses.md`` in, made if it does not
        exist; a path ending in ``.md`` is the report's own path. If None, saves to
        the current directory.
    :type output_dir: str or Path, optional
    :param no_samples: If True, exclude sample values sections from the report.
    :type no_samples: bool
    :param no_stats: If True, exclude numeric column statistics sections from the report.
    :type no_stats: bool
    :param size_threshold: File size threshold in MB above which to use memory-efficient loading.
    :type size_threshold: float
    :param project_dir: Directory holding the project's chartbook.toml. If None, uses the
        current directory.
    :type project_dir: str or Path, optional
    :returns: The report's path, whether it was written anew, and the dataframes it describes.
    :raises FileNotFoundError: If the project directory has no chartbook.toml.
    :raises NotADirectoryError: If ``output_dir`` is there, is not a directory, and does not end in ``.md``.
    """
    project_dir = Path(project_dir) if project_dir is not None else Path.cwd()
    print(f"Reading declared dataframes from {project_dir / 'chartbook.toml'}...")

    manifest = load_manifest(base_dir=project_dir)
    declared = find_declared_dataframes(manifest)
    dataframes = [d for d in declared if d.data_files()]

    print(
        f"Found {len(declared)} declared dataframes, "
        f"{len(dataframes)} with data on disk"
    )
    if manifest["project"]["type"] != "catalog":
        in_a_source = sorted(name for name, entry in (manifest.get("dataframes") or {}).items() if entry.get("source") and not entry.get("path"))
        if in_a_source:
            print(f"  - Not among them, being tables or queries in a database: {', '.join(in_a_source)}")
    with_data = {id(dataframe) for dataframe in dataframes}
    for dataframe in declared:
        if id(dataframe) not in with_data:
            print(
                f"  - Skipping {dataframe.pipeline_id}:{dataframe.dataframe_id} "
                f"(no data at {dataframe.path})"
            )

    # Determine output directory: a directory, made below if it does not
    # exist yet, unless it names the report itself
    if output_dir is None:
        output_path = Path.cwd() / "data_glimpses.md"
    else:
        output_path = Path(output_dir)
        # Something already there that is not a directory: a file, a link
        # to nothing, a pipe
        taken = output_path.exists() or output_path.is_symlink()
        if taken and not output_path.is_dir() and output_path.suffix.lower() != ".md":
            raise NotADirectoryError(
                f"{output_path} is there and is not a directory. Give a directory to "
                f"write data_glimpses.md in, or a path ending in .md for the report itself."
            )
        if output_path.is_dir() or output_path.suffix.lower() != ".md":
            output_path = output_path / "data_glimpses.md"

    # Create parent directory if it doesn't exist
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Generate and save TXT report
    print("\nGenerating report...")
    include_samples = not no_samples
    include_stats = not no_stats

    if no_samples:
        print("  - Excluding sample values sections")
    if no_stats:
        print("  - Excluding numeric statistics sections")

    txt_content = create_txt_report(
        dataframes,
        include_samples=include_samples,
        include_stats=include_stats,
        size_threshold_mb=size_threshold,
    )

    changed = not _same_but_for_time(Path(output_path), txt_content)
    if not changed:
        print(f"Nothing in it has changed: {output_path} is left as it was.")
    else:
        from chartbook.replacing import write_whole

        write_whole(output_path, txt_content.encode("utf-8"))
        print(f"Report saved to: {output_path}")

    print(f"\nProcessed {len(dataframes)} dataframes")
    print("Report generated successfully!")
    return output_path, changed, dataframes


if __name__ == "__main__":
    # Parse command line arguments for standalone usage
    parser = argparse.ArgumentParser(
        description="Generate a data glimpses report for the dataframes "
        "declared in chartbook.toml"
    )
    parser.add_argument(
        "--project-dir",
        type=str,
        default=None,
        help="Directory holding chartbook.toml (default: current directory)",
    )
    parser.add_argument(
        "--no-samples",
        action="store_true",
        help="Exclude sample values sections from the report",
    )
    parser.add_argument(
        "--no-stats",
        action="store_true",
        help="Exclude numeric column statistics sections from the report",
    )
    parser.add_argument(
        "--output-dir",
        "-o",
        type=str,
        default=None,
        help="Directory to save the output file (default: current directory)",
    )
    parser.add_argument(
        "--size-threshold",
        type=float,
        default=DEFAULT_SIZE_THRESHOLD_MB,
        help=f"File size threshold in MB above which to use memory-efficient loading (default: {DEFAULT_SIZE_THRESHOLD_MB})",
    )
    args = parser.parse_args()

    main(
        output_dir=args.output_dir,
        no_samples=args.no_samples,
        no_stats=args.no_stats,
        size_threshold=args.size_threshold,
        project_dir=args.project_dir,
    )
