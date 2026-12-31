"""
Test fixtures for creating realistic project structures.

This module provides utilities to create complete pipeline and catalog
projects for integration testing.
"""

import contextlib
import functools
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

import polars as pl
import pytest
import tomli_w

#: The variable that holds the day of the whole run (``2026-12-23``): what :func:`chartbook.store.today` gives in every test (tests/conftest.py)
THE_DAY = "TESTS_DAY"


def copy_under_test(first="") -> str:
    """``PYTHONPATH`` for a command in a program of its own: the chartbook these tests import, never another that is installed; after the folder *first*, if any."""
    import chartbook

    return os.pathsep.join(filter(None, [str(first), str(Path(chartbook.__file__).resolve().parents[1])]))


@functools.lru_cache(maxsize=None)
def symlinks_work() -> bool:
    """Whether this user may make a symlink: on Windows only with Developer Mode on, or as an administrator."""
    with tempfile.TemporaryDirectory() as folder:
        try:
            os.symlink(os.path.join(folder, "target"), os.path.join(folder, "link"))
        except (OSError, NotImplementedError):
            return False
    return True


#: For a test that makes a symlink: skipped where this user may not make one, as on Windows by default
needs_symlinks = pytest.mark.skipif(not symlinks_work(), reason="this user may not make a symlink here (Windows without Developer Mode)")


def remove_tree(path) -> None:
    """Remove a folder and what is in it, read-only files included.

    git's objects and the store's are read-only, and Windows does not remove
    a read-only file: ``shutil.rmtree`` alone stops there.
    """
    from chartbook.store import _remove_tree

    _remove_tree(path)  # as given: a test that sets os.name to "nt" cannot make a Path on POSIX


def rmdir_when_let(folder) -> None:
    """``os.rmdir`` of a folder a helper has just emptied, tried again for a moment where Windows refuses it.

    A virus scanner or the search indexer opens a folder just written to
    read it, and a file removed from it a moment ago may not be gone yet:
    Windows then refuses the removal ("Access is denied", "The directory
    is not empty"), and lets go in a moment. What a helper renames goes
    through :func:`chartbook.replacing.rename_when_let`, for the same
    reason; on any other system the first refusal is said at once.
    """
    import sys
    import time

    for attempt in range(40):
        try:
            os.rmdir(folder)
            return
        except OSError:
            if sys.platform != "win32" or attempt == 39:
                raise
            time.sleep(0.05)


#: The home folder of whoever runs the tests, read before any test has another (:func:`kept_out_of_home`)
REAL_HOME = Path.home()

#: Who the user of a test is, as git's own settings say (:func:`kept_out_of_home`)
PERSON = "tester@example.edu"


@contextlib.contextmanager
def kept_out_of_home(scratch: Path):
    """Point all that ChartBook keeps for a user at folders under *scratch*, until the block ends.

    The store, the caches, the settings, the trust file and the machine's name
    are per user and live under ``~/.chartbook`` (or where its settings say:
    a store may be a synced folder). A test that pins, or a command it runs
    in a subprocess, must never read or write there. Setting the environment
    variables is what a user would do to move them, so code that asks for
    "this user's store" gets a scratch one. Tests of where the default is
    clear the variables themselves.

    What is set is set by patches of this block's own, never by the
    ``monkeypatch`` a test asks for, and is undone when the block ends,
    however it ends. ``tests/conftest.py`` uses it twice: around every test,
    and around the whole run.
    """
    with pytest.MonkeyPatch.context() as monkeypatch:
        # The home folder itself, so that nothing a test or a command it runs writes under `~` is the real one's
        home = scratch / "user"
        home.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("USERPROFILE", str(home))
        monkeypatch.setenv("CHARTBOOK_STORE", str(scratch / "store"))
        monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(scratch / "git"))
        monkeypatch.setenv("CHARTBOOK_CACHE", str(scratch / "cache"))
        # The organization's settings file, read where the user's is silent:
        # a real one on this machine must not reach a test
        monkeypatch.setenv("CHARTBOOK_SYSTEM_SETTINGS", str(scratch / "system-settings.toml"))
        # What made the environment the tests run in, uv or not, whose it is and which pip is on the PATH, is nothing
        # to what a message says to type in one: tests/test_installs.py asks the functions themselves
        monkeypatch.setattr("chartbook._installs._made_by_uv", lambda *_: False)
        monkeypatch.setattr("chartbook._installs.uv_project", lambda *_: "")
        monkeypatch.setattr("chartbook._installs._its_pip_is_first", lambda *_: True)
        # No test asks PyPI for a later ChartBook, nor does a command that one starts. Two locks: a test that takes
        # the first away, to see the notice, has an index of its own, or none that answers
        # (tests/test_newer.py, which also holds that every test has both)
        monkeypatch.setenv("CHARTBOOK_NO_UPDATE_CHECK", "1")
        monkeypatch.setenv("CHARTBOOK_TESTS_UPDATE_INDEX", "http://127.0.0.1:9/no-index-for-tests/")
        # A test is interactive unless it says otherwise, even under `chartbook run`
        monkeypatch.delenv("CHARTBOOK_BATCH", raising=False)
        # Every folder a test builds is trusted to run, as the user's own would
        # be once trusted, and CI's own `CI=true` does not reach a test: the
        # tests of trust itself (tests/test_trust.py) clear the first and set
        # the second themselves
        monkeypatch.setenv("CHARTBOOK_TRUST", "all")
        monkeypatch.delenv("CI", raising=False)
        # The name of the machine in a store's notes, which is otherwise made
        # once and kept under the home folder: a `chartbook` a test runs in a
        # subprocess, with the real home, must not make one there. A test of
        # two machines clears it
        monkeypatch.setenv("CHARTBOOK_MACHINE_ID", "a-test-machine")
        # The user-level Claude Code skill, which commands compare with the
        # package: this machine's own copy, perhaps an old one, must not reach a
        # test's output (`chartbook run --check` warns of it)
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(scratch / "claude"))
        # No git housekeeping in the background: `git commit` may start `gc
        # --auto` or maintenance detached, which goes on writing under
        # .git/objects after the command returns, and a test that then removes
        # the repository (shutil.rmtree) races it: "No such file or directory:
        # 'fb'" on CI, once in many runs. These are git's own environment
        # settings, read before any config file, so every git a test or a
        # command it runs starts has them
        monkeypatch.setenv("GIT_CONFIG_COUNT", "2")
        monkeypatch.setenv("GIT_CONFIG_KEY_0", "gc.auto")
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", "0")
        monkeypatch.setenv("GIT_CONFIG_KEY_1", "maintenance.auto")
        monkeypatch.setenv("GIT_CONFIG_VALUE_1", "false")
        # Who the user is, which a store's notes and its owner say, is asked of
        # git's own settings for the user: this one's here, never the real one's
        settings = scratch / "gitconfig"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(f"[user]\n\temail = {PERSON}\n\tuseConfigOnly = true\n", encoding="utf-8", newline="\n")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
        # Nor does the user's own ~/.chartbook (their catalog and settings) reach
        # a test; a test that moves HOME gets the one under it
        from chartbook import backends, config

        real_home = Path.home()

        def config_dir() -> Path:
            return Path.home() / ".chartbook" if Path.home() != real_home else scratch / "user" / ".chartbook"

        monkeypatch.setattr(config, "get_global_config_dir", config_dir)
        monkeypatch.setattr(backends, "get_global_config_dir", config_dir)
        # The site's look is the user's setting: theirs, in their environment or in the real
        # ~/.chartbook/settings.toml a `chartbook` run in a subprocess reads, must not reach a
        # test. The defaults, said in the environment, which a test changes with use_site()
        for key, value in DEFAULT_SITE.items():
            monkeypatch.setenv(config.SITE_ENV_VARS[key], value)
        try:
            yield
        finally:
            import sys

            prefixes = tuple({str(scratch), str(scratch.resolve())})
            store_mod = sys.modules.get("chartbook.store")
            if store_mod is not None:
                store_mod._found_whole.difference_update({
                    seen for seen in store_mod._found_whole
                    if seen and isinstance(seen[0], str) and seen[0].startswith(prefixes)
                })
                for cache in (store_mod._read_records, store_mod._parsed_records):
                    for key in [k for k in cache if isinstance(k, str) and k.startswith(prefixes)]:
                        cache.pop(key, None)
            snap_mod = sys.modules.get("chartbook.snapshot")
            if snap_mod is not None:
                for key in [k for k in snap_mod._read_snapshots if isinstance(k, str) and k.startswith(prefixes)]:
                    snap_mod._read_snapshots.pop(key, None)


#: The look every test starts with: the defaults, whatever this machine's settings say.
DEFAULT_SITE = {"writer": "sphinx", "theme": "classic", "accent_color": ""}


def as_printed(line: str) -> str:
    """A line to type that a test expects, with each ``--set KEY=VALUE`` word as this system's shells take it.

    ChartBook prints ``--set "reviewer=ann"`` on Windows, where ``cmd.exe``
    reads a bare ``=`` as a space, and ``--set reviewer=ann`` elsewhere.
    """
    from chartbook import missing

    return re.sub(r"(--set(?:-toml)?) ([^\s`]+=[^\s`]+)", lambda found: f"{found[1]} {missing._quoted(found[2])}", line)


def use_site(writer: Optional[str] = None, theme: Optional[str] = None, accent_color: Optional[str] = None) -> None:
    """Set the site's look for this test, as ``[site]`` in the settings would: through its environment variables.

    A writer without a theme takes the writer's first. Set directly in the environment, which
    the guard around every test (:func:`kept_out_of_home`) puts back when the test ends; a fixture
    of a module or a class uses :func:`site_look` instead.
    """
    from chartbook import config

    if writer is not None and theme is None:
        theme = config.WRITER_THEMES.get(writer, ("",))[0]  # "" for a writer ChartBook does not have: the default
    for key, value in (("writer", writer), ("theme", theme), ("accent_color", accent_color)):
        if value is not None:
            os.environ[config.SITE_ENV_VARS[key]] = value


@contextlib.contextmanager
def site_look(**look):
    """:func:`use_site` until the block ends: for a fixture of a module or a class."""
    from chartbook import config

    saved = {variable: os.environ.get(variable) for variable in config.SITE_ENV_VARS.values()}
    try:
        use_site(**look)
        yield
    finally:
        for variable, value in saved.items():
            if value is None:
                os.environ.pop(variable, None)
            else:
                os.environ[variable] = value


def create_sample_parquet(path: Path, columns: dict = None, rows: int = 10) -> Path:
    """Creates a real parquet file using polars.

    Args:
        path: Path where the parquet file will be created
        columns: Dict of column_name -> data_type. Defaults to sample columns.
        rows: Number of rows to generate

    Returns:
        Path to the created parquet file
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if columns is None:
        # Default sample data with various types
        df = pl.DataFrame(
            {
                "date": pl.date_range(
                    pl.date(2020, 1, 1), pl.date(2020, 1, 1), eager=True
                ).extend_constant(pl.date(2020, 1, 1), rows - 1),
                "value": list(range(rows)),
                "category": ["A", "B"] * (rows // 2) + ["A"] * (rows % 2),
                "amount": [float(i) * 1.5 for i in range(rows)],
            }
        )
    else:
        # Build dataframe from column specs
        data = {}
        for col_name, col_type in columns.items():
            if col_type == "date":
                data[col_name] = pl.date_range(
                    pl.date(2020, 1, 1), pl.date(2020, 1, 1), eager=True
                ).extend_constant(pl.date(2020, 1, 1), rows - 1)
            elif col_type == "int":
                data[col_name] = list(range(rows))
            elif col_type == "float":
                data[col_name] = [float(i) for i in range(rows)]
            elif col_type == "str":
                data[col_name] = [f"value_{i}" for i in range(rows)]
            else:
                data[col_name] = [None] * rows
        df = pl.DataFrame(data)

    df.write_parquet(path)
    return path


def create_hive_partitioned_parquet(
    base_dir: Path,
    partition_col: str = "category",
    partitions: list = None,
    rows_per_partition: int = 5,
) -> Path:
    """Creates a hive-style partitioned parquet dataset.

    Creates:
        base_dir/
        ├── {partition_col}={partitions[0]}/
        │   └── data.parquet
        └── {partition_col}={partitions[1]}/
            └── data.parquet

    Args:
        base_dir: Root directory for the partitioned dataset
        partition_col: Name of the partition column
        partitions: List of partition values. Defaults to ["A", "B"]
        rows_per_partition: Number of rows per partition file

    Returns:
        Path to the base directory containing the partitioned data
    """
    if partitions is None:
        partitions = ["A", "B"]

    base_dir = Path(base_dir)

    for partition_value in partitions:
        partition_dir = base_dir / f"{partition_col}={partition_value}"
        partition_dir.mkdir(parents=True, exist_ok=True)

        df = pl.DataFrame(
            {
                "date": pl.date_range(
                    pl.date(2020, 1, 1), pl.date(2020, 1, 1), eager=True
                ).extend_constant(pl.date(2020, 1, 1), rows_per_partition - 1),
                "value": list(range(rows_per_partition)),
                "amount": [float(i) * 1.5 for i in range(rows_per_partition)],
            }
        )
        df.write_parquet(partition_dir / "data.parquet")

    return base_dir


def create_sample_html_chart(path: Path, chart_id: str = "chart") -> Path:
    """Creates a simple HTML chart file.

    Args:
        path: Path where the HTML file will be created
        chart_id: ID to include in the chart content

    Returns:
        Path to the created HTML file
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    html_content = f"""<!DOCTYPE html>
<html>
<head><title>{chart_id}</title></head>
<body>
<div id="chart">Sample chart: {chart_id}</div>
</body>
</html>
"""
    path.write_text(html_content, encoding="utf-8", newline="\n")
    return path


def create_pipeline_project(
    base_dir: Path,
    pipeline_id: str = "test_pipeline",
    pipeline_name: str = "Test Pipeline",
    include_dataframes: bool = True,
    include_charts: bool = True,
    include_notes: bool = False,
    include_notebooks: bool = False,
    include_site_dir: bool = False,
    site_dir_in_docs_src: bool = True,
    dataframe_count: int = 1,
    charts_per_dataframe: int = 1,
    use_inline_docs: bool = False,
    use_glob_paths: bool = False,
) -> Path:
    """Creates a complete pipeline project structure.

    Creates:
        base_dir/
        ├── chartbook.toml
        ├── src/
        │   └── dummy.py
        ├── docs_src/
        │   └── index.md
        ├── _data/
        │   └── {pipeline_id}/
        │       └── *.parquet files
        └── _output/
            └── charts/
                └── *.html files

    Args:
        base_dir: Root directory for the project
        pipeline_id: ID for the pipeline
        pipeline_name: Display name for the pipeline
        include_dataframes: Whether to include dataframes section
        include_charts: Whether to include charts section
        include_notes: Whether to include notes section
        include_notebooks: Whether to include notebooks section
        dataframe_count: Number of dataframes to create
        charts_per_dataframe: Number of charts per dataframe
        use_inline_docs: If True, uses inline docs instead of docs_path
        include_site_dir: Whether to create a site directory with sample pages
        site_dir_in_docs_src: If True, creates site dir inside docs_src/; otherwise top-level

    Returns:
        Path to the project directory
    """
    base_dir = Path(base_dir)
    base_dir.mkdir(parents=True, exist_ok=True)

    # Create directory structure
    (base_dir / "src").mkdir(exist_ok=True)
    (base_dir / "docs_src").mkdir(exist_ok=True)
    data_dir = base_dir / "_data" / pipeline_id
    data_dir.mkdir(parents=True, exist_ok=True)
    charts_dir = base_dir / "_output" / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)

    # Create source file for modification tracking
    (base_dir / "src" / "dummy.py").write_text("# Dummy source file\n", encoding="utf-8", newline="\n")

    # Create docs_src file
    (base_dir / "docs_src" / "index.md").write_text("# Documentation\n", encoding="utf-8", newline="\n")

    # Create README.md (required by build_markdown for pipeline theme)
    (base_dir / "README.md").write_text(
        f"# {pipeline_name}\n\nThis is a test pipeline.\n", encoding="utf-8", newline="\n"
    )

    # Build chartbook.toml (format v2)
    config = {
        "project": {
            "id": pipeline_id,
            "name": pipeline_name,
            "description": f"Description for {pipeline_name}",
            "maintainer": "Test Developer",
            "copyright": "2024",
        },
    }

    # Create docs_src subdirectories for dataframes and charts
    (base_dir / "docs_src" / "dataframes").mkdir(parents=True, exist_ok=True)
    (base_dir / "docs_src" / "charts").mkdir(parents=True, exist_ok=True)

    if include_dataframes:
        config["dataframes"] = {}
        for i in range(dataframe_count):
            df_id = f"dataframe_{i}"
            dataframe_docs_path = f"docs_src/dataframes/{df_id}.md"

            if use_glob_paths:
                # Create hive-partitioned data
                hive_dir = base_dir / "_data" / pipeline_id / f"{df_id}_hive"
                create_hive_partitioned_parquet(hive_dir)
                parquet_path = f"_data/{pipeline_id}/{df_id}_hive/**/*.parquet"
            else:
                parquet_path = f"_data/{pipeline_id}/{df_id}.parquet"
                # Create the actual parquet file
                create_sample_parquet(base_dir / parquet_path)

            # Create the dataframe documentation file
            (base_dir / dataframe_docs_path).write_text(
                f"# Dataframe {i}\n\nDocumentation for dataframe {i}.\n", encoding="utf-8", newline="\n"
            )

            df_config = {
                "name": f"Dataframe {i}",
                "description": f"Description for dataframe {i}",
                "path": parquet_path,
                "date_col": "date",
                "tags": ["test tag", "UPPERCASE TAG"],
                "sources": ["Test Source"],
                "providers": ["Test Provider"],
            }

            if use_inline_docs:
                df_config["docs"] = (
                    f"# Dataframe {i}\n\nInline documentation for dataframe {i}.\n"
                )
            else:
                df_config["docs_path"] = dataframe_docs_path

            config["dataframes"][df_id] = df_config

            if include_charts:
                if "charts" not in config:
                    config["charts"] = {}
                for j in range(charts_per_dataframe):
                    chart_id = f"chart_{i}_{j}"
                    chart_path = f"_output/charts/{chart_id}.html"
                    chart_docs_path = f"docs_src/charts/{chart_id}.md"

                    # Create the actual HTML chart file
                    create_sample_html_chart(base_dir / chart_path, chart_id)

                    # Create the chart documentation file
                    (base_dir / chart_docs_path).write_text(
                        f"# Chart {i}-{j}\n\nDocumentation for chart {i}-{j}.\n", encoding="utf-8", newline="\n"
                    )

                    config["charts"][chart_id] = {
                        "name": f"Chart {i}-{j}",
                        "description": f"Description for chart {i}-{j}",
                        "depends_on": [f"dataframe/{df_id}"],
                        "path": chart_path,
                        "docs_path": chart_docs_path,
                        "tags": ["chart tag"],
                    }

    # Always include empty notebooks section (required by build_markdown)
    config["notebooks"] = {}

    if include_notes:
        # Notes should be in docs_src directory
        notes_dir = base_dir / "docs_src"
        (notes_dir / "note1.md").write_text("# Note 1\nSome content.\n", encoding="utf-8", newline="\n")

        config["notes"] = {
            "note1": {
                "path": "docs_src/note1.md",
            }
        }

    if include_site_dir:
        if site_dir_in_docs_src:
            site_dir = base_dir / "docs_src" / "site"
            config["project"]["site_dir"] = "./docs_src/site/"
        else:
            site_dir = base_dir / "site"
            config["project"]["site_dir"] = "./site/"

        site_dir.mkdir(parents=True, exist_ok=True)
        (site_dir / "index_toc.md").write_text(
            "```{toctree}\n:maxdepth: 2\n:caption: Site Pages\nsample_page.md\n```\n", encoding="utf-8", newline="\n"
        )
        (site_dir / "sample_page.md").write_text(
            "# Sample Page\n\nThis is a sample site page.\n", encoding="utf-8", newline="\n"
        )

    # Write chartbook.toml
    with open(base_dir / "chartbook.toml", "wb") as f:
        tomli_w.dump(config, f)

    return base_dir


def create_catalog_project(
    base_dir: Path,
    pipeline_ids: list = None,
    use_platform_paths: bool = False,
    use_inline_docs: bool = False,
    use_glob_paths: bool = False,
) -> Path:
    """Creates a catalog project with multiple sub-pipelines.

    Creates:
        base_dir/
        ├── chartbook.toml
        ├── pipelines/
        │   ├── pipeline_a/
        │   │   └── (full pipeline structure)
        │   └── pipeline_b/
        │       └── (full pipeline structure)

    Args:
        base_dir: Root directory for the catalog
        pipeline_ids: List of pipeline IDs to create. Defaults to ["pipeline_a", "pipeline_b"]
        use_platform_paths: If True, uses platform-specific path dicts
        use_inline_docs: If True, uses inline docs instead of docs_path

    Returns:
        Path to the catalog directory
    """
    base_dir = Path(base_dir)
    base_dir.mkdir(parents=True, exist_ok=True)

    if pipeline_ids is None:
        pipeline_ids = ["pipeline_a", "pipeline_b"]

    pipelines_dir = base_dir / "pipelines"
    pipelines_dir.mkdir(exist_ok=True)

    # Create each sub-pipeline
    pipelines_config = {}
    for pid in pipeline_ids:
        pipeline_dir = pipelines_dir / pid
        create_pipeline_project(
            pipeline_dir,
            pipeline_id=pid,
            pipeline_name=f"Pipeline {pid.upper()}",
            include_dataframes=True,
            include_charts=True,
            use_inline_docs=use_inline_docs,
            use_glob_paths=use_glob_paths,
        )

        if use_platform_paths:
            pipelines_config[pid] = {
                "path": {
                    "unix": f"pipelines/{pid}",
                    "windows": f"pipelines\\{pid}",
                }
            }
        else:
            pipelines_config[pid] = {
                "path": f"pipelines/{pid}",
            }

    # Create main chartbook.toml for catalog (format v2)
    config = {
        "project": {
            "type": "catalog",
            "name": "Test Catalog",
            "maintainer": "Test Author",
            "copyright": "2024",
        },
        "pipelines": pipelines_config,
    }

    with open(base_dir / "chartbook.toml", "wb") as f:
        tomli_w.dump(config, f)

    return base_dir


def create_invalid_toml_project(base_dir: Path, error_type: str) -> Path:
    """Creates a project with invalid chartbook.toml for testing error handling.

    Args:
        base_dir: Root directory for the project
        error_type: One of "missing_file", "invalid_type", "v1_format",
                   "type_conflict", "invalid_toml_syntax"

    Returns:
        Path to the project directory
    """
    base_dir = Path(base_dir)
    base_dir.mkdir(parents=True, exist_ok=True)

    # Create minimal directory structure
    (base_dir / "src").mkdir(exist_ok=True)
    (base_dir / "docs_src").mkdir(exist_ok=True)
    (base_dir / "src" / "dummy.py").write_text("# Dummy\n", encoding="utf-8", newline="\n")
    (base_dir / "docs_src" / "index.md").write_text("# Docs\n", encoding="utf-8", newline="\n")

    if error_type == "missing_file":
        # Don't create chartbook.toml
        return base_dir

    if error_type == "invalid_type":
        config = {
            "project": {
                "type": "invalid_type",
                "name": "Test",
            },
        }
    elif error_type == "v1_format":
        config = {
            "config": {
                "type": "pipeline",
                "chartbook_format_version": "0.0.2",
            },
            "site": {
                "title": "Test",
            },
            "pipeline": {
                "id": "test",
                "pipeline_name": "Test",
            },
        }
    elif error_type == "type_conflict":
        config = {
            "project": {
                "type": "pipeline",
                "name": "Test",
            },
            "pipelines": {
                "other": {"path": "../other"},
            },
        }
    elif error_type == "invalid_toml_syntax":
        # Write invalid TOML directly
        (base_dir / "chartbook.toml").write_text("this is not valid toml {{{\n", encoding="utf-8", newline="\n")
        return base_dir
    else:
        raise ValueError(f"Unknown error_type: {error_type}")

    with open(base_dir / "chartbook.toml", "wb") as f:
        tomli_w.dump(config, f)

    return base_dir


def _git(directory: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *arguments],
        cwd=directory,
        capture_output=True,
        text=True,
        check=True, encoding="utf-8", errors="replace"
    )
    return result.stdout.strip()


def commit_pipeline(folder: Path) -> None:
    """Commit a pipeline's folder, as its owner does before a snapshot.

    The folder is a repository of its own, made here unless it has one
    already, so that nothing is committed into a repository the test did
    not make. In a new one only the manifest is committed: everything else
    in the folder stands for what a build writes, and git ignores it. Only
    the folder's own changes are committed, if there are any.
    """
    folder = Path(folder).resolve()
    if not (folder / ".git").exists():
        (folder / ".gitignore").write_text("/*\n!/chartbook.toml\n!/.gitignore\n", encoding="utf-8", newline="\n")
        _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A", "--", ".")
    if _git(folder, "status", "--porcelain", "--", "."):
        _git(folder, "commit", "--quiet", "-m", "Work", "--", ".")


def snapshot_dependencies(project_dir: Path, store=None, made_at: str = None) -> list:
    """Make a snapshot of each ``path`` dependency of a pipeline, as its folder stands.

    What each one's owner does before another pipeline can pin it: commit
    (:func:`commit_pipeline`), and ``chartbook snapshot``. Made again after
    the folder's data changed, at the same commit, it is a new snapshot. A
    folder with no pipeline in it is passed over: there is nothing to make
    one of, and pinning says so. So is a *project_dir* with no manifest.

    :param store: The store to make them in; this user's by default.
    :param made_at: The time to record, for a test; now by default.
    :returns: What :func:`chartbook.snapshot.make` reported for each.
    """
    import tomli

    from chartbook import snapshot

    project_dir = Path(project_dir)
    if not (project_dir / "chartbook.toml").is_file():
        return []
    raw = tomli.loads((project_dir / "chartbook.toml").read_text(encoding="utf-8"))
    made = []
    for entry in (raw.get("dependencies") or {}).values():
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            continue
        folder = (project_dir / entry["path"]).resolve()
        if not (folder / "chartbook.toml").is_file():
            continue
        commit_pipeline(folder)
        made.append(snapshot.make(folder, store=store, made_at=made_at))
    return made


def pin_from_snapshots(project_dir: Path, store=None, *arguments, **options):
    """:func:`chartbook.lock.pin`, once each ``path`` dependency has a snapshot of it as it stands."""
    from chartbook import lock

    snapshot_dependencies(project_dir, store)
    return lock.pin(project_dir, store, *arguments, **options)


def update_from_snapshots(project_dir: Path, dependencies=(), store=None, **options):
    """:func:`chartbook.lock.update`, once each ``path`` dependency has a snapshot of it as it stands."""
    from chartbook import lock

    snapshot_dependencies(project_dir, store)
    return lock.update(project_dir, dependencies, store, **options)


def name_no_snapshot(project_dir: Path, dependency: str) -> None:
    """Take the commit and time of its snapshot out of a dependency's pin in a lockfile.

    As in a lockfile changed by hand, or one written by ``--from-folder``
    before that was removed: a pin that names no snapshot.
    """
    from chartbook import lock

    path = Path(project_dir) / lock.LOCK_FILE
    locked = lock.read_lock(path)
    (entry,) = [entry for entry in locked.dependencies if entry["id"] == dependency]
    del entry["location"]["commit"], entry["snapshot"]
    lock.write_lock(locked, path)


def clear_keeping_its_bytes(store, taken) -> None:
    """Remove a snapshot's record and keep its assets' bytes, as objects no pipeline owns.

    What a store holds of a snapshot whose record is gone while a lockfile
    still pins its bytes: a store migrated from ChartBook 0.2, whose ``gc``
    cleared a record and kept what a lockfile named. A store of 0.3 never
    clears a snapshot whose bytes a lockfile pins.
    """
    import os
    import shutil
    import tempfile

    from chartbook.snapshot import materialized_name
    from chartbook.store import declared_name
    from chartbook.utils import is_glob_pattern

    for record in taken.assets.values():
        content_hash = record.get("content_hash")
        if not content_hash:
            continue
        location = record.get("location") or {}
        if location.get("kind") in ("table", "query"):
            name = materialized_name(record)
        elif isinstance(record.get("files"), list) or is_glob_pattern(location.get("path", "")):
            name = None
        else:
            name = declared_name(location.get("path", ""))
        kept = store.files(content_hash, taken.pipeline, name=name)
        # Laid out whole in a scratch folder, as a 0.2 object was, and put from there
        with tempfile.TemporaryDirectory() as scratch:
            whole = Path(scratch) / "asset"
            for file in kept.files:
                target = whole.joinpath(*file.relative.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file.location, target)
            store.put(whole / name if name else whole, links=("copy",))
    os.chmod(taken.path, 0o600)
    taken.path.unlink()


def publish_catalog(root):
    """Publish a synthetic folder catalog's fixtures, then use its store as a 0.4 catalog."""
    import os
    import tomli
    import tomli_w
    from chartbook import snapshot
    from chartbook.manifest import _catalog_entries, resolve_platform_path, catalog_entry_dir
    from chartbook.config import get_store_url
    from tests.test_model_versions import _git
    root = Path(root)
    if (root / "catalog.toml").is_file():
        return root
    legacy = root / "chartbook.toml"
    raw = tomli.loads(legacy.read_text(encoding="utf-8"))
    entries = _catalog_entries(raw, root, str(legacy))
    try:
        _git(root, "rev-parse", "--show-toplevel")
    except subprocess.CalledProcessError:
        _git(root, "init", "--quiet", "-b", "main")
    _git(root, "add", "-A")
    if _git(root, "status", "--porcelain"):
        _git(root, "commit", "--quiet", "-m", "Catalog fixtures")
    for pipeline, entry in entries.items():
        if entry.get("path"):
            folder = catalog_entry_dir(root, resolve_platform_path(entry["path"]))
            from chartbook.store import default_store
            from chartbook.resolve import _own_id
            known, _ = snapshot.readable_snapshots(default_store())
            if not any(t.pipeline == _own_id(folder) for t in known):
                snapshot.make(folder)
    document = {"project": raw.get("project", {}), "stores": {"default": {"url": get_store_url()}}}
    if "policy" in raw:
        document["policy"] = raw["policy"]
    (root / "catalog.toml").write_text(tomli_w.dumps(document), encoding="utf-8", newline="\n")
    legacy.unlink()
    return root


def republish_catalog(root):
    """Publish edits to already modern synthetic catalogs before testing their pages."""
    from chartbook import snapshot
    from tests.test_model_versions import _git
    root = Path(root)
    _git(root, "add", "-A")
    if _git(root, "status", "--porcelain"):
        _git(root, "commit", "--quiet", "-m", "Publish edited metadata")
    for path in sorted((root / "pipelines").glob("*/chartbook.toml")):
        snapshot.make(path.parent)


def short_base_folder(windows: bool, on_several_cores: bool, parent: Optional[str] = None) -> Optional[str]:
    """A short folder of a test run's own for every test's folder, on Windows; None elsewhere, where pytest's own does.

    On Windows a test's files must stay under 260 characters, and not
    only where long paths are off: git keeps to 260 whatever Windows is
    set to. (Found on a hosted runner, where they are on, 2026-11-21: with
    the suite on several cores, ``git add -A`` in a test's catalog ended
    128.) So the folder is short on every Windows machine.

    On several cores (pytest-xdist) each worker's folders are one level
    deeper, ``popen-gw0\\``, ten characters. The run's folder is then
    named in four characters where it has twelve, so that a test's paths
    are no longer than in a run of one process.
    """
    import random
    import string
    import tempfile

    if not windows:
        return None
    parent = parent or tempfile.gettempdir()
    if on_several_cores:
        for _ in range(200):
            folder = os.path.join(parent, "c" + "".join(random.choices(string.ascii_lowercase + string.digits, k=3)))
            try:
                os.mkdir(folder)
            except FileExistsError:
                continue
            return folder
    return tempfile.mkdtemp(prefix="cbt-", dir=parent)


def answer(ran) -> dict:
    """The ``result`` of a command that click's runner ran with ``--json``, of a document that is all it printed on standard output."""
    import json

    # Before click 8.2 the runner puts standard error in the same text
    said = ran.stdout
    document = json.loads(said[max(said.find('{\n  "schema"'), 0):])
    assert document["ok"] is (ran.exit_code == 0), (ran.exit_code, document)
    assert "result" in document, document
    return document["result"]
