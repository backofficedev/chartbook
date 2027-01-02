import filecmp
import importlib.resources
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from chartbook import _say, chartstyle, hashing, index, jsonfile, looking, sitefiles
from chartbook.config import site_look_of
from chartbook.diagnostics import generate_metadata_diagnostics
from chartbook.errors import MissingSourceFilesError, ValidationError, handle_validation_error
from chartbook.manifest import (
    get_favicon_path,
    get_logo_path,
    get_pipeline_manifest,
    load_manifest,
)
from chartbook.utils import copy_file, copy_tree, move_tree
from chartbook.writers import ASSISTANT_FILE
from chartbook.conf_validation import (
    OUTPUT_FILE_TYPES,
    built_nothing,
    validate_conf_py_values,
    validate_source_files,
)


#: The stylesheet a site's ``[site] accent_color`` is written to, after every other, so that it wins
ACCENT_CSS = "chartbook-accent.css"


def _accent_css(manifest: dict, sources_dir: Path) -> str:
    """Write the settings' accent colour as the Sphinx site's theme colours; the lines conf.py adds to load it, or "".

    The build said "accent colour #ff0000" of a Sphinx site, which used it nowhere. The colour is a
    hex colour, checked when the settings are read (:func:`chartbook.config.get_site_look`).
    """
    accent = site_look_of(manifest).get("accent_color") or ""
    if not accent:
        return ""
    static = Path(sources_dir) / "_static"
    static.mkdir(parents=True, exist_ok=True)
    (static / ACCENT_CSS).write_text(
        ':root, html[data-theme="light"], html[data-theme="dark"] {\n'
        f"    --pst-color-primary: {accent};\n    --pst-color-secondary: {accent};\n"
        f"    --pst-color-link: {accent};\n    --rp-accent: {accent};\n}}\n",
        encoding="utf-8",
        newline="\n",
    )
    return f"\n# [site] accent_color, after every other stylesheet\nhtml_css_files = html_css_files + [{ACCENT_CSS!r}]\n"


def python_module(module: str) -> list:
    """The command that runs *module* as ``python -m`` would, without the folder it is run in on ``sys.path``.

    ``python -m`` puts its working folder first on ``sys.path``, ahead of what is installed: a
    ``sphinx_copybutton.py`` or ``chartbook/__init__.py`` in a folder nobody trusted (the project
    `docs build` is run in, a snapshot laid out from a store) would be imported in place of the
    real one, and run before any setting of the build is read. Python 3.11's ``-P`` does this,
    and 3.10 has no ``-P``: the entries are taken out here, and the module run as ``-m`` runs it.
    """
    # Before any import but sys and os (both loaded before -c's code runs, so read from no folder): on
    # 3.10 a runpy.py in the folder was imported first. Every entry that is the folder goes, not only
    # the first: a PYTHONPATH with an empty part ("src:") adds the folder again, made absolute by site.
    code = (
        "import sys, os\n"
        "here = os.path.realpath(os.getcwd())\n"
        "sys.path[:] = [p for p in sys.path if p not in ('', '.') and os.path.realpath(p) != here]\n"
        # What PYTHONPATH names is the project's, and none of a tool's of its own (_launcher._leave_the_projects_path)
        "from chartbook._launcher import _leave_the_projects_path\n"
        "_leave_the_projects_path()\n"
        "import runpy\n"
        f"runpy.run_module({module!r}, run_name='__main__', alter_sys=True)"
    )
    return [sys.executable, "-c", code]


def get_docs_src_path(pipeline_theme: str = "pipeline", writer: str = "sphinx"):
    """Get the path to the docs_src directory included in the package.

    :param pipeline_theme: Theme to use for pipeline documentation.
    :type pipeline_theme: str
    :param writer: The site tool, ``sphinx`` or ``mkdocs``; each has its own theme folders.
    :type writer: str
    :returns: Path to the docs_src directory.
    :rtype: Path
    """
    package_path = importlib.resources.files("chartbook")
    if pipeline_theme not in ("pipeline", "catalog"):
        raise ValueError(f"Invalid pipeline theme: {pipeline_theme}")
    if writer == "mkdocs":
        return Path(str(package_path)) / "docs_src_mkdocs" / pipeline_theme
    return Path(str(package_path)) / f"docs_src_{pipeline_theme}"


#: What a theme folder holds that is not a file of the site: the other themes, and the
#: configuration a theme adds to conf.py, rendered from the package itself.
THEME_SOURCE_ONLY = ("themes", "conf_theme.py.j2")


def site_theme_dirs(manifest: dict, pipeline_theme: str = "pipeline", writer: str = "sphinx") -> list[Path]:
    """The folders a site's theme files come from, the one that wins first.

    The classic look is the theme folder alone. Another Sphinx look
    (``[site] theme`` in the settings) is a folder of
    ``docs_src_pipeline/themes`` laid over it: its files replace the classic
    ones of the same name, and its ``conf_theme.py.j2``, when it has one, is
    rendered at the end of ``conf.py``. A catalog's Sphinx site has one look.
    """

    base = get_docs_src_path(pipeline_theme, writer)
    name = site_look_of(manifest)["theme"]
    if pipeline_theme != "pipeline" or writer != "sphinx" or name == "classic":
        return [base]
    return [base / "themes" / name, base]


def run_build_markdown(
    project_dir: Path,
    pipeline_theme: str = "catalog",
    _docs_dir: Path = Path("./_docs"),
    docs_src_dir: Path = Path("_docs_src"),
    size_threshold: float = 50,
    skip_pipelines: set[str] | None = None,
    reuse_pipelines: set[str] | None = None,
    code_times: dict[str, str] | None = None,
    hash_cache=None,
    built_index: dict | None = None,
):
    """Run the pipeline publish script to generate markdown files.

    :param project_dir: Root directory of the project.
    :type project_dir: Path
    :param pipeline_theme: Theme to use for pipeline documentation.
    :type pipeline_theme: str
    :param _docs_dir: Directory where documentation will be built.
    :type _docs_dir: Path
    :param docs_src_dir: Directory containing documentation source files.
    :type docs_src_dir: Path
    :param size_threshold: File size in MB above which a dataframe page does not read the file for its date range.
    :type size_threshold: float
    :param skip_pipelines: Set of pipeline IDs to skip due to missing files.
    :type skip_pipelines: set[str] | None
    :param reuse_pipelines: Set of pipeline IDs whose existing pages an
        incremental build is keeping, so they are not regenerated.
    :type reuse_pipelines: set[str] | None
    :param code_times: Code-change times already known, by pipeline ID.
    :type code_times: dict[str, str] | None
    """
    project_dir = Path(project_dir).resolve()
    _docs_dir = Path(_docs_dir).resolve()
    docs_src_dir = Path(docs_src_dir).resolve()

    sitefiles.write_site(
        docs_build_dir=_docs_dir,
        base_dir=project_dir,
        pipeline_theme=pipeline_theme,
        docs_src_dir=docs_src_dir,
        size_threshold=size_threshold,
        skip_pipelines=skip_pipelines,
        reuse_pipelines=reuse_pipelines,
        code_times=code_times,
        hash_cache=hash_cache,
        built_index=built_index,
    )


def run_sphinx_build(_docs_dir: Path):
    """Run sphinx-build to generate HTML files.

    Sphinx keeps its cache under ``_docs_dir/_build``. When that directory
    survives from an earlier build, Sphinx re-reads only the source files
    that are newer than its cache and re-renders only their pages.

    :param _docs_dir: Directory where documentation is built.
    :type _docs_dir: Path
    :returns: What sphinx-build printed to standard output.
    :rtype: str
    :raises RuntimeError: If the sphinx-build command fails.
    """
    # The Sphinx installed alongside this interpreter, not whichever
    # sphinx-build happens to be first on PATH
    build_cmd = [
        *python_module("sphinx"),
        "-M",
        "html",
        str(_docs_dir),
        str(_docs_dir / "_build"),
    ]

    result = subprocess.run(build_cmd, capture_output=True, text=True, check=False, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise RuntimeError(f"Sphinx build failed:\n{result.stderr}")
    _echo_sphinx_warnings(result.stderr, _docs_dir)
    from chartbook.sitefiles import copy_pictures_in_html

    copy_pictures_in_html(Path(_docs_dir), Path(_docs_dir) / "_build" / "html")
    return result.stdout


def _strip_mathjax2_from_notebooks(docs_dir: Path):
    """Strip MathJax 2 script tags from all notebooks in the build directory.

    :param docs_dir: The documentation build directory containing .ipynb files.
    :type docs_dir: Path
    """
    from chartbook.utils import strip_mathjax2_from_notebook

    for nb_path in docs_dir.rglob("*.ipynb"):
        strip_mathjax2_from_notebook(nb_path)


def _write_sphinx_project(
    manifest: dict,
    project_dir: Path,
    pipeline_theme: str,
    sources_dir: Path,
    temp_docs_src_dir: Path,
    size_threshold: float,
    strip_mathjax2: bool,
    skip_pipelines: set[str],
    reuse_pipelines: set[str] | None = None,
    code_times: dict[str, str] | None = None,
    hash_cache=None,
    built_index: dict | None = None,
    render_versions: bool = False,
    versions_into: tuple = (),
):
    """Write the complete Sphinx project for a site into a directory.

    With *render_versions*, a catalog's versions are built after the policy
    check and before the pages, and what was built is returned.

    This is the first of the build's two stages: theme files, generated
    Markdown pages, copied charts and notebooks, the diagnostics CSV and a
    rendered ``conf.py``. The second stage is running Sphinx over the result.

    :param sources_dir: Where to write the project. A clean build writes
        straight into the Sphinx directory; an incremental build writes into
        a staging directory and syncs it across afterwards.
    :type sources_dir: Path
    :param reuse_pipelines: Pipelines whose pages are being kept from an
        earlier build and so are not written here.
    :type reuse_pipelines: set[str] | None
    """
    # Select the correct docs_src directory
    if pipeline_theme in ("pipeline", "catalog"):
        _retrieve_correct_docs_src_dir(
            temp_docs_src_dir, manifest, project_dir, pipeline_theme
        )
    else:
        raise ValueError(f"Invalid pipeline theme: {pipeline_theme}")

    # Generate diagnostics CSV first so it's available during markdown build
    generate_metadata_diagnostics(
        manifest=manifest, docs_build_dir=sources_dir, skip_pipelines=skip_pipelines, built=built_index
    )

    rendered = _render_versions(manifest, built_index, versions_into) if render_versions and built_index is not None else None

    # Run pipeline publish
    run_build_markdown(
        project_dir=project_dir,
        pipeline_theme=pipeline_theme,
        _docs_dir=sources_dir,
        docs_src_dir=temp_docs_src_dir,
        size_threshold=size_threshold,
        skip_pipelines=skip_pipelines,
        reuse_pipelines=reuse_pipelines,
        code_times=code_times,
        hash_cache=hash_cache,
        built_index=built_index,
    )

    # Strip MathJax 2 from notebook outputs (prevents Plotly/Sphinx conflict)
    if strip_mathjax2:
        _strip_mathjax2_from_notebooks(sources_dir)

    # Validate configuration values for conf.py
    try:
        site_config = validate_conf_py_values(manifest, pipeline_theme)
    except ValidationError as e:
        # Handle with user-friendly CLI output
        handle_validation_error(e, config_path=_manifest_file(project_dir))

    # Render conf.py from the package's own template, never from the build
    # tree, where a site page could stand in for it and Sphinx runs conf.py
    from chartbook.config import untrusted_source

    conf_output_path = sources_dir / "conf.py"
    env = Environment(
        loader=FileSystemLoader(site_theme_dirs(manifest, pipeline_theme)),  # the theme's own templates first
        undefined=StrictUndefined,
    )
    conf_content = env.get_template("conf.py.j2").render(site_config=site_config)
    conf_content += _accent_css(manifest, sources_dir)
    if untrusted_source():
        conf_content += _UNTRUSTED_CONF
        # No page takes in a file (include, literalinclude, csv-table)
        (sources_dir / "docutils.conf").write_text("[general]\nfile_insertion_enabled: false\n", encoding="utf-8", newline="\n")
    with open(conf_output_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(conf_content)
    (sources_dir / "conf.py.j2").unlink(missing_ok=True)
    return rendered


#: Added to conf.py for a build of files from a store: a picture or a download
#: that names a file outside the site is not copied into it.
_UNTRUSTED_CONF = """

# A build of files laid out from a store (chartbook.config.untrusted_source):
# a picture or a download that names a file outside the site is dropped
def _chartbook_keep_inside(app, doctree):
    import os
    from docutils import nodes
    from sphinx import addnodes

    root = os.path.realpath(app.srcdir)
    here = os.path.dirname(os.path.realpath(app.env.doc2path(app.env.docname)))
    named = list(doctree.findall(nodes.image)) + list(doctree.findall(addnodes.download_reference))
    for node in named:
        targets = [str(node.get("uri") or node.get("reftarget") or "")]
        targets += [str(t) for t in (node.get("candidates") or {}).values()]
        for target in targets:
            if "://" in target or target.startswith("data:") or not target:
                continue
            # Sphinx reads a target that starts with / from the site's root
            from pathlib import Path

            base = root if target.startswith("/") else here
            full = os.path.realpath(os.path.join(base, target.lstrip("/")))
            if not Path(full).is_relative_to(Path(root)):
                node.replace_self(nodes.literal(text=f"[{target}: outside the site, not included]"))
                break


# The template's own setup, which this one would otherwise replace
_chartbook_template_setup = globals().get("setup")


def setup(app):
    if _chartbook_template_setup is not None:
        _chartbook_template_setup(app)
    app.connect("doctree-read", _chartbook_keep_inside, priority=100)
"""


def _manifest_file(project_dir) -> Path:
    """The file a project's ``[project]`` table is in, for an error that names it: a catalog's ``catalog.toml``, else ``chartbook.toml``."""
    project_dir = Path(project_dir)
    return project_dir / ("catalog.toml" if (project_dir / "catalog.toml").is_file() else "chartbook.toml")


def _not_shown_from_the_index(missing_files: list, project_dir) -> list:
    """The missing files of a version laid out from the store, less the data its snapshot's index describes.

    A version is laid out without its dataframes, files assets and models
    (``chartbook.snapshot.materialize``, ``data=False``): the site shows each
    from the snapshot's own index, which recorded them when it had the files
    (``chartbook.index.stored_index_records``), so they are not missing.
    """
    from chartbook import index

    stored = index.stored_index_records(Path(project_dir))
    if not stored:
        return missing_files
    prefixes = {"dataframe": "", "file": "file/", "model": "model/"}
    kept = []
    for missing in missing_files:
        prefix = prefixes.get(missing.file_type)
        record = stored.get(f"{missing.pipeline_id}:{prefix}{missing.item_id}") if prefix is not None else None
        # Built (a hash of its bytes), or a table or query in a source (a hash of its definition)
        if isinstance(record, dict) and (isinstance(record.get("content_hash"), str) or isinstance(record.get("definition_hash"), str)):
            continue
        kept.append(missing)
    return kept


def _missing_files_hint(manifest: dict, missing_files: list, after_build: bool, project_dir: Path) -> list[str] | None:
    """What to do about missing files, a line each, for the error that lists them.

    A catalog takes the error's own hint, which offers --no-strict. A lone
    pipeline has nothing left to build once it is skipped, so its hint never
    does: a missing output is made by the build script, unless that has
    just run. A version laid out from the store is as it was made: nothing
    is to be built or edited there, and the hint says only that.
    """
    from chartbook.config import stored_version_build

    if stored_version_build():
        # Its last line is what a catalog's link to the version says
        return ["This version's snapshot does not hold them."]
    if manifest["project"]["type"] != "pipeline":
        return None
    from chartbook import textcharts
    from chartbook.run import in_its_folder

    drawn = [missing for missing in missing_files if missing.item_id in textcharts.names_in(manifest) and "chart" in missing.file_type.lower()]
    if len(drawn) == len(missing_files):
        wrong = [why for name in dict.fromkeys(missing.item_id for missing in drawn) if (why := textcharts.why_not_drawn(project_dir, name, manifest))]
        if wrong:  # the command would say the same
            return ["ChartBook draws these charts of their data.", *wrong]
        return ["ChartBook draws these charts. To draw them:", f"  chartbook charts draw{in_its_folder(project_dir)}"]
    hint = ["Put them there, or correct the paths in chartbook.toml."]
    if any(missing.file_type in OUTPUT_FILE_TYPES for missing in missing_files):
        if after_build:
            hint.append(
                "The build script has just run and did not make the data, charts, notebooks or models listed."
            )
            hint.append(
                "A task the build tool does not run by default is not built: in a project made by "
                "`chartbook init`, `doit` runs the tasks defined above the `default_tasks` block "
                "at the end of dodo.py."
            )
        elif os.environ.get("CHARTBOOK_RUN_SCRIPT"):
            # The build script ends with `chartbook docs build`, as a project of `chartbook init` has it
            hint.append(
                "The build script has come to its site, and nothing it ran before made the data, charts, notebooks or "
                "models listed. Give it a step that does: in a project made by `chartbook init`, a task in dodo.py."
            )
        elif manifest["project"].get("build"):
            hint += _to_build(project_dir)
    return hint


def _to_build(project_dir: Path) -> list[str]:
    """The lines that say how a pipeline's outputs are built, and its site after them."""
    from chartbook.run import in_its_folder

    there = in_its_folder(project_dir)
    return ["To build the data, charts, notebooks and models, and then the site:", f"  chartbook run{there}", f"  chartbook docs build{there}"]


def _say_not_built_yet(manifest: dict, missing_files: list, project_dir: Path) -> None:
    """Say that the pipeline has built nothing yet, what the site shows instead, and what builds it.

    In a version laid out from the store, what is missing was not built in
    that version, and there is nothing to advise.
    """
    import click

    from chartbook.config import stored_version_build

    root = Path(project_dir).resolve()

    def shown(path: Path) -> str:
        try:
            return Path(path).relative_to(root).as_posix()
        except ValueError:
            return str(path)

    listed = _say.first(f"  {missing.file_type}: {shown(missing.file_path)}" for missing in missing_files)
    if stored_version_build():
        click.echo(
            "\n".join(
                [f"{missing_files[0].pipeline_id}: not built in this version, so the site shows each as not built:"]
                + listed
            ),
            err=True,
        )
        return
    lines = [
        click.style("Warning: ", fg="yellow", bold=True)
        + f"{missing_files[0].pipeline_id} has built nothing it declares yet, so the site shows each as not built:"
    ]
    lines += listed
    if manifest["project"].get("build"):
        lines += _to_build(project_dir)
    else:
        lines += ["Build them, and then the site again:", _to_build(project_dir)[-1]]
    lines.append("With --strict, this is an error.")
    click.echo("\n".join(lines), err=True)


def _refuse_unreadable(built: dict) -> None:
    """Stop on a declared output that is there and could not be read.

    The index has no hash for it, as for one that is not built, and warned
    when it tried. It is not "not built": the site would say so of a file
    that is there, so the build stops and names it.
    """
    from chartbook.sitefiles import not_built

    unreadable = [
        record
        for record in built.get("records", [])
        if record.get("kind") in ("Dataframe", "Chart", "Notebook", "Model", "File")
        and (record.get("location") or {}).get("kind") == "file"
        and (record.get("location") or {}).get("resolved_path")
        and "content_hash" not in record
        and "definition_hash" not in record  # a table or query a version shows from its index: no file, and none expected
        and not not_built(record)
    ]
    if not unreadable:
        return
    import click

    lines = [click.style("Error: ", fg="red", bold=True) + "These files are there and could not be read:"]
    lines += [f"  - {record['id']}: {record['location']['resolved_path']}" for record in unreadable]
    lines.append("Make them readable, or rebuild them.")
    click.echo("\n".join(lines), err=True)
    raise SystemExit(1)


def warn_of_wrong_links(manifest: dict, project_dir: Path, broken: bool = True, *, tex: bool = False) -> None:
    """Say, in one warning, that links in the text of this site lead nowhere, or cite a number that is not the stored one or whose stored value is gone, and what lists them.

    The site is built all the same: it is how its author looks at a draft.

    :param broken: Whether links that lead nowhere are looked for too.
    :param tex: Whether the paper's ``\\cbcheck`` numbers are looked at too, as for a snapshot, which is of the paper as well.
    """
    from chartbook.check import LINKS_NAMED, GoneNumber, broken_links, place_of, shown_file, wrong_numbers
    from chartbook.run import in_its_folder

    nowhere = broken_links(manifest, project_dir) if broken else []
    said = [f"{_say.count(len(nowhere), 'broken `cb:` link')}: {_say.a_few(nowhere, LINKS_NAMED)}."] if nowhere else []
    base = Path(project_dir).resolve()
    uncompared: list = []
    try:
        wrong = wrong_numbers(manifest, project_dir, tex=tex, uncompared=uncompared)
    except Exception:  # noqa: BLE001 - what cannot be checked, `chartbook run --check` says; it stops no site
        wrong = []
    # Of a link that leads nowhere, its number is not said again
    gone = [problem for problem in uncompared if isinstance(problem, GoneNumber) and place_of(problem, base) not in nowhere]
    if wrong:
        pages = list(dict.fromkeys(shown_file(problem.file, base) for problem in wrong))
        said.append(
            f"{_say.count(len(wrong), 'number')} cited in {_say.a_few(pages)} {'is' if len(wrong) == 1 else 'are'} not the stored "
            f"{'one' if len(wrong) == 1 else 'ones'}."
        )
    if gone:
        pages = list(dict.fromkeys(shown_file(problem.file, base) for problem in gone))
        said.append(
            f"{_say.count(len(gone), 'number')} cited in {_say.a_few(pages)} {'has a stored value' if len(gone) == 1 else 'have stored values'} "
            f"that {'is' if len(gone) == 1 else 'are'} gone or cannot be read."
        )
    if said:
        _say.warning(_say.then("\n".join([*said, f"To see {'it' if len(nowhere) + len(wrong) + len(gone) == 1 else 'each'}:"]), f"chartbook run --check{in_its_folder(project_dir)}"))


def _draw_its_text_charts(manifest: dict, project_dir: Path) -> None:
    """Draw the charts that are written as text, of their data as they are now.

    A site is often built inside the project's own build, as the template's is, and ``chartbook run`` draws them after it.
    One whose data are not here is left: it is shown as it was drawn, or said to be missing.

    :raises chartbook.textcharts.TextChartError: If one cannot be drawn of its data, naming it.
    """
    from chartbook import textcharts

    for name in textcharts.names_in(manifest):
        try:
            textcharts.draw(project_dir, [name], manifest=manifest)
        except textcharts.DataNotThereError:
            continue


@looking.fetches()
def generate_docs(
    output_dir: Path,
    project_dir: Path,
    _docs_dir: Path = Path("./_docs"),
    keep_build_dirs: bool = False,
    temp_docs_src_dir: Path = Path("_docs_src"),
    should_remove_existing: bool = False,
    size_threshold: float = 50,
    strict: Optional[bool] = None,
    strip_mathjax2: bool = True,
    incremental: bool = False,
    after_build: bool = False,
    all_versions: bool = False,
):
    """Generate documentation by running both pipeline publish and sphinx build.

    :param output_dir: Directory where output will be generated.
    :type output_dir: Path
    :param project_dir: Root directory of the project.
    :type project_dir: Path
    :param _docs_dir: Directory where documentation will be built.
    :type _docs_dir: Path
    :param keep_build_dirs: If True, keeps temporary build directory after generation.
    :type keep_build_dirs: bool
    :param temp_docs_src_dir: Temporary directory for documentation source files.
    :type temp_docs_src_dir: Path
    :param should_remove_existing: If True, removes existing output directory after successful generation.
    :type should_remove_existing: bool
    :param size_threshold: File size in MB above which a dataframe page does not read the file for its date range.
    :type size_threshold: float
    :param strict: None (the default) errors and exits when source files are
        missing, except that a lone pipeline that has built none of its
        outputs yet (see :func:`chartbook.conf_validation.built_nothing`) is
        rendered, with a warning and each of them shown as not built. True,
        what ``--strict`` asks for, errors on that one too. False skips the
        pipelines that have missing files, with warnings, and renders a lone
        pipeline that has built nothing as None does.
    :type strict: bool | None
    :param strip_mathjax2: If True, strip Plotly's MathJax 2 scripts from notebook outputs
        to prevent conflicts with Sphinx's MathJax 3. Defaults to True.
    :type strip_mathjax2: bool
    :param incremental: If True, keep ``_docs_dir`` between builds and redo only
        what changed since the last one: pipelines whose inputs are unchanged are
        not regenerated, and Sphinx re-renders only pages whose source differs.
        The output directory is updated in place. Defaults to False, a clean build.
    :type incremental: bool
    :param after_build: True when the pipeline's build script has just run,
        as in ``chartbook run``. An output still missing then is one the
        build did not make, and is an error even when it is all of them.
    :type after_build: bool
    :param all_versions: In a catalog, render a site of its own for every
        snapshot in its stores, and not only for those a reader is led to
        (:func:`chartbook.versions.wanted`).
    :type all_versions: bool
    :returns: For an incremental build, a summary of what was redone. None otherwise.
    :rtype: IncrementalBuildSummary or None
    """

    output_dir = Path(output_dir).resolve()
    _docs_dir = Path(_docs_dir).resolve()
    temp_docs_src_dir = Path(temp_docs_src_dir).resolve()

    # Before anything is read, written or removed: a build replaces the site
    # and empties its two working folders, so each is ChartBook's own or empty
    from chartbook.incremental import refuse_files_not_chartbooks

    refuse_files_not_chartbooks(output_dir, _docs_dir, temp_docs_src_dir)

    # Load configuration
    manifest = load_manifest(project_dir)
    from chartbook.hubs import without_several

    # A catalog's site shows the rest of its pipelines where several projects have one's ID
    for error in without_several(manifest):
        _say.warning(_say.plain(error.said(left_out=True, catalog=_say.near(Path(project_dir) / "catalog.toml"), at=Path(project_dir) / "catalog.toml")))
    # The look, read once: a manifest that sets its own stops the build here, before anything else
    site_writer = site_look_of(manifest)["writer"]
    pipeline_theme = manifest["project"]["type"]
    if all_versions and pipeline_theme != "catalog":
        raise ValueError(
            "--all-versions is for a catalog, which lists every snapshot of its pipelines and renders a site for "
            "some. A pipeline's own site is of its folder as it is: run it without the option."
        )
    # Read where a catalog's versions are rendered (_render_versions), whichever way the site is built
    manifest["all_versions"] = bool(all_versions)

    # The site's name, maintainer and copyright line are written into its configuration. One that a
    # build refuses is said now: a catalog otherwise built the site of every version first
    try:
        validate_conf_py_values(manifest, pipeline_theme, site_writer)
    except ValidationError as e:
        handle_validation_error(e, config_path=_manifest_file(project_dir))

    # Validate that all source files exist
    from chartbook.config import stored_version_build, untrusted_source

    if pipeline_theme == "pipeline" and not untrusted_source():
        _draw_its_text_charts(manifest, project_dir)
    missing_files = validate_source_files(manifest, project_dir, allow_empty_dirs=True)
    if stored_version_build():
        missing_files = _not_shown_from_the_index(missing_files, project_dir)
    skip_pipelines: set[str] = set()
    if (
        missing_files
        and pipeline_theme == "pipeline"
        and strict is not True
        and not after_build
        and (
            built_nothing(manifest, missing_files)
            # A version laid out from the store holds what it built: the
            # rest was not built in that version, which is no mistake
            or (stored_version_build() and all(m.file_type in OUTPUT_FILE_TYPES for m in missing_files))
        )
    ):
        # Not built yet, as a new project or a fresh clone is: the site is
        # rendered all the same, with each output shown as not built
        _say_not_built_yet(manifest, missing_files, project_dir)
    elif missing_files:
        error = MissingSourceFilesError(
            missing_files, hint=_missing_files_hint(manifest, missing_files, after_build, project_dir)
        )
        if strict is not False:
            # Raise error and exit
            error.exit_with_message()
        else:
            # Skip affected pipelines and continue
            skip_pipelines = error.get_pipelines_to_skip()
            import click
            for warning in error.format_skip_warnings():
                click.echo(click.style(warning, fg="yellow"), err=True)
            if pipeline_theme == "pipeline":
                # Skipping only helps a catalog, which has other pipelines
                # left to build. A pipeline on its own has nothing left.
                _say.error(
                    "This project is a single pipeline, so there is nothing "
                    "left to build once it is skipped.\n"
                    + "\n".join(error.hint)
                )
                raise SystemExit(1)

    if pipeline_theme == "pipeline" and not stored_version_build():
        # Sphinx warns of each broken link itself; and a folder that is not trusted is asked nothing of its links
        warn_of_wrong_links(manifest, project_dir, broken=site_writer != "sphinx" and not untrusted_source())

    writer = site_look_of(manifest)["writer"]
    if writer == "mkdocs" and incremental:
        import click

        _say.error(
            "--incremental and --watch build with Sphinx or the React shell; a site with [site] writer = "
            f"\"{writer}\" is built whole. Run `chartbook docs build` without them."
        )
        raise SystemExit(1)
    if writer == "react":
        return _generate_docs_react(
            manifest=manifest,
            output_dir=output_dir,
            project_dir=project_dir,
            _docs_dir=_docs_dir,
            keep_build_dirs=keep_build_dirs,
            should_remove_existing=should_remove_existing,
            size_threshold=size_threshold,
            skip_pipelines=skip_pipelines,
            incremental=incremental,
        )
    if writer == "mkdocs":
        return _generate_docs_mkdocs(
            manifest=manifest,
            output_dir=output_dir,
            project_dir=project_dir,
            _docs_dir=_docs_dir,
            keep_build_dirs=keep_build_dirs,
            temp_docs_src_dir=temp_docs_src_dir,
            should_remove_existing=should_remove_existing,
            size_threshold=size_threshold,
            strip_mathjax2=strip_mathjax2,
            skip_pipelines=skip_pipelines,
        )

    from chartbook.writers import sphinx as sphinx_writer

    if not sphinx_writer.is_installed():
        import click

        from chartbook._installs import install_line

        _say.error(
            'this site is built with Sphinx ([site] writer = "sphinx"), which is not installed: '
            f"{install_line(sphinx_writer.EXTRA)}"
        )
        raise SystemExit(1)

    if incremental:
        return _generate_docs_incremental(
            manifest=manifest,
            output_dir=output_dir,
            project_dir=project_dir,
            _docs_dir=_docs_dir,
            keep_build_dirs=keep_build_dirs,
            temp_docs_src_dir=temp_docs_src_dir,
            size_threshold=size_threshold,
            strip_mathjax2=strip_mathjax2,
            skip_pipelines=skip_pipelines,
        )

    # FULLY clean temp_docs_src_dir first
    from chartbook.incremental import KEPT_IN_A_TREE, mark_own, remove_own

    remove_own(temp_docs_src_dir, keep=KEPT_IN_A_TREE, ignore_errors=False)
    mark_own(temp_docs_src_dir)
    _start_from_nothing(_docs_dir)

    try:
        # The index first, once: the pages' provenance panels read it, and
        # it is written beside the site at the end. The code-change times
        # are worked out once here, for the index and then for the pages
        from chartbook.manifest import apply_code_change_times

        code_times = apply_code_change_times(manifest)
        mark_own(_docs_dir)
        cache = hashing.HashCache(_docs_dir / hashing.CACHE_FILE)
        built = index.build_site_index(manifest, cache=cache, skip_pipelines=skip_pipelines, size_threshold=size_threshold)
        _refuse_unreadable(built)
        rendered = _write_sphinx_project(
            manifest=manifest,
            project_dir=project_dir,
            pipeline_theme=pipeline_theme,
            sources_dir=_docs_dir,
            temp_docs_src_dir=temp_docs_src_dir,
            size_threshold=size_threshold,
            strip_mathjax2=strip_mathjax2,
            skip_pipelines=skip_pipelines,
            code_times=code_times,
            hash_cache=cache,
            built_index=built,
            render_versions=True,
            versions_into=(_docs_dir / "_build" / "html", output_dir),
        )

        # Run sphinx build
        run_sphinx_build(_docs_dir)

        # Copy build files to output
        html_build_dir = _docs_dir / "_build" / "html"
        if html_build_dir.exists():
            _add_versions(manifest, built, html_build_dir, rendered)
            _install_site(html_build_dir, output_dir, should_remove_existing, project_dir)
            _write_index(manifest, _docs_dir, output_dir, skip_pipelines, built=built, cache=cache)

    finally:
        if not keep_build_dirs:
            # Each with its mark last: Ctrl-C here leaves folders the next build still knows as its own
            remove_own(_docs_dir, keep=KEPT_IN_A_TREE)
            remove_own(temp_docs_src_dir, keep=KEPT_IN_A_TREE)
        else:
            print(f"Keeping temporary build directory: {_docs_dir.resolve()}")


def _start_from_nothing(_docs_dir: Path) -> None:
    """Empty the build directory before a whole build, as the build is said to start: from nothing.

    A tree that ``--incremental`` or ``--keep-build-dirs`` left there held the
    pages of the last build, and a page of an asset since taken out of the
    manifest stayed in the site the next whole build made. The cache of file
    hashes stays: it only saves reading files again
    (:class:`chartbook.hashing.HashCache`). The folder is ChartBook's own by now
    (:func:`chartbook.incremental.refuse_files_not_chartbooks`).
    """
    from chartbook.incremental import KEPT_IN_A_TREE, remove_own

    # as the end of a build has it: a file held open (Windows) stays, and the build goes on
    remove_own(_docs_dir, keep=KEPT_IN_A_TREE + (hashing.CACHE_FILE,), ignore_errors=True)


def _render_versions(manifest: dict, built: dict, into: tuple = ()) -> Optional[dict]:
    """In a catalog, build each listed snapshot's site before the pages, so that they know which were built.

    *into* are the folders the catalog's site is laid out in, where each
    version's site is copied: one too deep for Windows in any of them is
    not linked as built.
    """
    if manifest["project"]["type"] != "catalog":
        return None
    import click

    from chartbook import versions
    from chartbook.reviews import shown_on_sites

    # Two pipelines whose IDs differ only in letter case: a page is named by its pipeline's ID, and a
    # disk that ignores case has one file for both. Said, since the pages cannot say it themselves
    alike: dict = {}
    for record in built.get("records", []):
        if record.get("kind") == "Pipeline" and isinstance(record.get("id"), str):
            alike.setdefault(record["id"].casefold(), []).append(record["id"])
    for ids in alike.values():
        if len(ids) > 1:
            _say.warning(
                f"{' and '.join(sorted(ids))} differ only in letter case. A page is named by its pipeline's ID, and "
                f"on a disk that ignores case (macOS, Windows) the pages of both are one file, so a catalog cannot show "
                f"both. Leave out the one whose snapshots are older: `chartbook catalog disable {sitefiles.older_of(ids, built)}`."
            )

    return versions.render_listed(
        built,
        store=manifest.get("stores"),
        into=into,
        all_versions=bool(manifest.get("all_versions")),
        show_reviews=shown_on_sites(manifest),
        chart_colors=chartstyle.in_words(chartstyle.of_site(manifest)),
        echo=lambda line: _say.warning(line.removeprefix("warning: ")),
        progress=lambda line: click.echo(line, err=True),
    )


def _add_versions(manifest: dict, built: dict, html_build_dir: Path, rendered: Optional[dict] = None) -> None:
    """In a catalog, put each snapshot's own site into the rendered site, under ``versions/``."""
    if manifest["project"]["type"] != "catalog":
        return

    from chartbook import versions
    from chartbook.reviews import shown_on_sites

    versions.add_to_site(
        built,
        html_build_dir,
        store=manifest.get("stores"),
        echo=lambda line: _say.warning(line.removeprefix("warning: ")),
        rendered_by_moment=rendered,
        react=site_look_of(manifest)["writer"] == "react",
        show_reviews=shown_on_sites(manifest),
        chart_colors=chartstyle.in_words(chartstyle.of_site(manifest)),
    )


def _make_way(output_dir: Path, written: set) -> list:
    """The files in a site that no build wrote, once those that stand where this one writes are renamed; each is said."""
    import click

    from chartbook.incremental import ASSISTANT_FILE, files_of_a_person, is_an_earlier_builds, set_aside

    def named(files):
        return ", ".join(str(file) for file in files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")

    moved = set_aside(output_dir, {*written, Path("index.json"), Path(ASSISTANT_FILE)})
    if moved:
        _say.warning(
            f"In {output_dir}, this site needs names that files of yours had, so yours were renamed: "
            + ", ".join(f"{before} is now {after}" for before, after in moved) + "."
        )
    theirs = files_of_a_person(output_dir)
    said = {after for _, after in moved}
    kept = [file for file in theirs if file not in written and file not in said]
    # Its list goes back with `git checkout`, and its new pages stay
    left = [file for file in kept if is_an_earlier_builds(output_dir, file)]
    if kept:
        click.echo(
            f"Kept in {output_dir}, not on the list of what ChartBook wrote there: {named(kept)}."
            + (f" If an earlier build left {named(left)}, delete {'it' if len(left) == 1 else 'them'}." if left else ""),
            err=True,
        )
    replaced = [file for file in theirs if file in written]
    if replaced:
        _say.warning(f"Replaced in {output_dir}, since this site has a file of the same name: {named(replaced)}.")
    return theirs


def _install_site(html_build_dir: Path, output_dir: Path, should_remove_existing: bool, project_dir: Path) -> None:
    """Put a rendered site in the output directory, whole or not at all when one is replaced.

    The directory is ChartBook's own by now (:func:`generate_docs` refuses
    one that holds someone else's files), and the file that says so is left
    in it for the next build, with the list of what this one wrote: a file
    that a person put beside the pages stays.
    """
    from chartbook.incremental import (
        KEPT_IN_A_SITE, SITE_LIST, _walk_files, mark_own, read_site_list, remove_listed, remove_own, write_site_list,
    )

    written = {file.relative_to(html_build_dir) for file in _walk_files(html_build_dir)}
    if should_remove_existing and output_dir.exists():
        # Use atomic replacement: copy to temp, remove old, rename temp
        import tempfile

        temp_output_dir = Path(tempfile.mkdtemp(prefix="chartbook_output_"))
        try:
            copy_tree(html_build_dir, temp_output_dir)
            (temp_output_dir / ".nojekyll").touch()
            mark_own(temp_output_dir)
            write_site_list(temp_output_dir, project_dir, written)
            if read_site_list(output_dir) is not None:
                remove_listed(output_dir, _make_way(output_dir, written))
            else:
                # The site that is there goes, its mark last. What a person keeps at its top stays (.git,
                # CNAME, a placeholder), and the folder with it: the new site is then copied in beside it
                remove_own(output_dir, keep=KEPT_IN_A_SITE, ignore_errors=False)
            if output_dir.exists():
                # Marked first: a copy stopped part-way leaves a folder the next build knows as its own
                mark_own(output_dir)
                shutil.copyfile(temp_output_dir / SITE_LIST, output_dir / SITE_LIST)
                copy_tree(temp_output_dir, output_dir)
                shutil.rmtree(temp_output_dir, ignore_errors=True)
            else:
                move_tree(temp_output_dir, output_dir)
        except Exception:
            if temp_output_dir.exists():
                shutil.rmtree(temp_output_dir, ignore_errors=True)
            raise
    else:
        # Marked before it is filled: a build stopped half-way leaves a folder the next one still knows as its own
        mark_own(output_dir)
        _write_over(html_build_dir, output_dir, project_dir, lambda theirs: copy_tree(html_build_dir, output_dir))
        _no_jekyll(output_dir)


def _write_over(html_dir: Path, output_dir: Path, project_dir: Path, write, mirrors: bool = False):
    """Write a site into a folder that may hold an earlier one, by ``write(theirs)``, and list what is a build's there.

    *theirs* are the files in it that no build wrote, which stay. A folder
    that held files and no list (0.8.0 and earlier) gets one that calls
    every file in it a build's, as those versions did. The list is written
    before the files are, with the old site's names in it, so that a build
    stopped part-way leaves no page of its own that is taken for a person's.

    :param mirrors: Whether *write* removes what the new site lacks, so that
        the old names go from the list once it is done.
    """
    from chartbook.incremental import _walk_files, read_site_list, write_site_list

    written = {file.relative_to(html_dir) for file in _walk_files(html_dir)}
    listed = read_site_list(output_dir)
    theirs = _make_way(output_dir, written)
    before = listed[1] if listed is not None else {file.relative_to(output_dir) for file in _walk_files(output_dir)}
    write_site_list(output_dir, project_dir, {*written, *map(Path, before)})
    result = write(theirs)
    if mirrors:
        write_site_list(output_dir, project_dir, written)
    return result


def _generate_docs_mkdocs(
    manifest: dict,
    output_dir: Path,
    project_dir: Path,
    _docs_dir: Path,
    keep_build_dirs: bool,
    temp_docs_src_dir: Path,
    should_remove_existing: bool,
    size_threshold: float,
    strip_mathjax2: bool,
    skip_pipelines: set[str],
) -> None:
    """Build a site with MkDocs: the writer's pages under ``pages/``, ``mkdocs.yml`` beside them, then ``mkdocs build``.

    The same index, the same copied files and the same checks as the Sphinx
    build (:func:`_write_sphinx_project`), with the MkDocs writer's pages
    and its configuration in place of a Sphinx project and ``conf.py``.
    """
    import yaml

    from chartbook.manifest import apply_code_change_times
    from chartbook.writers import mkdocs as mkdocs_writer

    if not mkdocs_writer.is_installed():

        from chartbook._installs import install_line

        _say.error(
            f"this site is built with MkDocs ([site] writer = \"mkdocs\"), which is not installed: "
            f"{install_line(mkdocs_writer.EXTRA)}"
        )
        raise SystemExit(1)
    pipeline_theme = manifest["project"]["type"]
    from chartbook.incremental import KEPT_IN_A_TREE, mark_own, remove_own

    remove_own(temp_docs_src_dir, keep=KEPT_IN_A_TREE, ignore_errors=False)
    mark_own(temp_docs_src_dir)
    _start_from_nothing(_docs_dir)
    try:
        code_times = apply_code_change_times(manifest)
        mark_own(_docs_dir)
        pages_dir = _docs_dir / mkdocs_writer.PAGES_DIR
        pages_dir.mkdir(parents=True, exist_ok=True)
        cache = hashing.HashCache(_docs_dir / hashing.CACHE_FILE)
        built = index.build_site_index(manifest, cache=cache, skip_pipelines=skip_pipelines, size_threshold=size_threshold)
        _refuse_unreadable(built)
        _retrieve_correct_docs_src_dir(temp_docs_src_dir, manifest, project_dir, pipeline_theme)
        generate_metadata_diagnostics(manifest=manifest, docs_build_dir=pages_dir, skip_pipelines=skip_pipelines, built=built)
        rendered = _render_versions(manifest, built, (_docs_dir / "_build" / "html", output_dir))
        run_build_markdown(
            project_dir=project_dir,
            pipeline_theme=pipeline_theme,
            _docs_dir=pages_dir,
            docs_src_dir=temp_docs_src_dir,
            size_threshold=size_threshold,
            skip_pipelines=skip_pipelines,
            code_times=code_times,
            hash_cache=cache,
            built_index=built,
        )
        if strip_mathjax2:
            _strip_mathjax2_from_notebooks(pages_dir)
        # The theme's second copy of the logo and favicon is for Sphinx's conf.py; Material shares that folder name.
        # Remove only theme assets not provided by any pipeline's own site_dir/assets/.
        theme_assets = temp_docs_src_dir / "assets"
        user_assets: set[str] = set()
        for record in built.get("records", []):
            if record.get("kind") == "Pipeline":
                site_dir = (record.get("site_dir") or {}).get("resolved_path")
                if site_dir and (Path(site_dir) / "assets").is_dir():
                    for item in (Path(site_dir) / "assets").rglob("*"):
                        if item.is_file():
                            user_assets.add(item.relative_to(Path(site_dir) / "assets").as_posix())
        if theme_assets.is_dir() and (pages_dir / "assets").is_dir():
            for item in theme_assets.rglob("*"):
                if item.is_file():
                    rel = item.relative_to(theme_assets).as_posix()
                    if rel not in user_assets:
                        (pages_dir / "assets" / rel).unlink(missing_ok=True)
            try:
                if not any((pages_dir / "assets").iterdir()):
                    (pages_dir / "assets").rmdir()
            except OSError:
                pass
        _warn_about_sphinx_syntax_in_site_pages(built, pages_dir)
        try:
            site_config = validate_conf_py_values(manifest, pipeline_theme, "mkdocs")
        except ValidationError as e:
            handle_validation_error(e, config_path=_manifest_file(project_dir))
        writer = mkdocs_writer.MkDocsWriter(built, theme=pipeline_theme, docs_src_dir=temp_docs_src_dir)
        configuration = writer.config(
            site_name=manifest["project"].get("name", ""),
            site_url=manifest["project"].get("site_url", ""),
            copyright=str(getattr(site_config, "copyright", "") or ""),
        )
        accent = site_look_of(manifest).get("accent_color") or ""
        if accent:
            # The settings' accent colour, said by the build as in use: Material's primary and accent colours
            (pages_dir / "_static").mkdir(parents=True, exist_ok=True)
            (pages_dir / "_static" / ACCENT_CSS).write_text(
                f":root, [data-md-color-scheme] {{\n    --md-primary-fg-color: {accent};\n"
                f"    --md-accent-fg-color: {accent};\n    --md-typeset-a-color: {accent};\n}}\n",
                encoding="utf-8",
                newline="\n",
            )
            configuration["extra_css"] = [*configuration.get("extra_css", []), f"_static/{ACCENT_CSS}"]
        (_docs_dir / "mkdocs.yml").write_text(yaml.safe_dump(configuration, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n")
        run_mkdocs_build(_docs_dir)
        _add_versions(manifest, built, _docs_dir / "_build" / "html", rendered)

        _install_site(_docs_dir / "_build" / "html", output_dir, should_remove_existing, project_dir)
        _write_index(manifest, _docs_dir, output_dir, skip_pipelines, built=built, cache=cache)
    finally:
        if not keep_build_dirs:
            # Each with its mark last: Ctrl-C here leaves folders the next build still knows as its own
            remove_own(_docs_dir, keep=KEPT_IN_A_TREE)
            remove_own(temp_docs_src_dir, keep=KEPT_IN_A_TREE)
        else:
            print(f"Keeping temporary build directory: {_docs_dir.resolve()}")


#: In a React build's kept tree: what the tree was built by, and what the writer read from files
REACT_STATE_FILE = "react-build.json"
REACT_MEMORY_FILE = "react-memory.json"


def _generate_docs_react(
    manifest: dict,
    output_dir: Path,
    project_dir: Path,
    _docs_dir: Path,
    keep_build_dirs: bool,
    should_remove_existing: bool,
    size_threshold: float,
    skip_pipelines: set[str],
    incremental: bool = False,
) -> None:
    """Build a site for the React shell: the shell copied from the package, and the data the writer reads from the index.

    The same index, the same checks and, in a catalog, the same versions as
    the Sphinx build (:func:`_write_sphinx_project`). No site tool runs: the
    shell was built when ChartBook was released, and the pages are drawn in
    the reader's browser from ``site.js`` (``docs_src/design/react-writer.md``).

    An *incremental* build keeps its tree in ``_docs_dir`` and does again only
    what changed: a snapshot's site copied in before is left (versions'
    ``.cb-copied``), a chart, a dataframe or a notebook whose file is as it
    was is not read again (the writer's memory), a file the site holds
    already is not written again, and the site is brought to the output
    directory by copying what differs and removing what is gone. A tree of
    another ChartBook, or of another site tool, is emptied first.
    """


    from chartbook import incremental as kept_tree
    from chartbook.incremental import KEPT_IN_A_TREE, mark_own, remove_own
    from chartbook.manifest import apply_code_change_times
    from chartbook.writers import react

    if not react.is_installed():
        _say.error(react.NOT_INSTALLED)
        raise SystemExit(1)
    pipeline_theme = manifest["project"]["type"]
    html_dir = _docs_dir / "_build" / "html"
    from chartbook.reviews import shown_on_sites
    from chartbook.versions import fingerprint

    built_by = {"writer": "react", "chartbook": fingerprint(), "theme": pipeline_theme, "look": site_look_of(manifest), "reviews": shown_on_sites(manifest), "shell": _shell_mark(react.shell_path())}
    fresh = True
    if incremental:
        kept_tree.check_build_tree(_docs_dir)
        try:
            before = jsonfile.loads((_docs_dir / REACT_STATE_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            before = None
        fresh = before != built_by
        kept_tree.prepare_build_tree(_docs_dir, fresh=fresh)
    try:
        apply_code_change_times(manifest)  # into the manifest, for the index; the pages read the index
        mark_own(_docs_dir)
        if not incremental:
            # The build directory is ChartBook's own (marked above): a site kept from an earlier build goes
            shutil.rmtree(html_dir, ignore_errors=True)
        html_dir.mkdir(parents=True, exist_ok=True)
        cache = hashing.HashCache(_docs_dir / hashing.CACHE_FILE)
        built = index.build_site_index(manifest, cache=cache, skip_pipelines=skip_pipelines, size_threshold=size_threshold)
        _refuse_unreadable(built)
        generate_metadata_diagnostics(manifest=manifest, docs_build_dir=_docs_dir, skip_pipelines=skip_pipelines, built=built)
        try:
            validate_conf_py_values(manifest, pipeline_theme, "react")
        except ValidationError as e:
            handle_validation_error(e, config_path=_manifest_file(project_dir))
        rendered = _render_versions(manifest, built, (html_dir, output_dir))
        # In a catalog, each snapshot's own site first: a chart from the store is read from there
        _add_versions(manifest, built, html_dir, rendered)
        writer = react.ReactWriter(
            built,
            theme=pipeline_theme,
            size_threshold=size_threshold,
            enable_data_download=bool(manifest["project"].get("enable_data_download", False)),
        )
        if incremental:
            writer.memory_file = _docs_dir / REACT_MEMORY_FILE
        writer.manifest = manifest  # its [project] sets the logo, favicon and accent colour
        if pipeline_theme == "catalog":
            writer.recent = _recent_work(manifest, built)
        # A build that finds nothing new leaves the site's files as they are, `docs/` in a repository among them
        writer.before = output_dir if index.is_published(built, output_dir / index.INDEX_FILE) else None
        writer.write(html_dir, site_name=manifest["project"].get("name", ""))
        if incremental:
            _sweep(html_dir, writer.produced)
            (_docs_dir / REACT_STATE_FILE).write_text(jsonfile.dumps(built_by), encoding="utf-8", newline="\n")
            _sync_site(html_dir, output_dir, project_dir, by_content=fresh)
        else:
            _install_site(html_dir, output_dir, should_remove_existing, project_dir)
        _write_index(manifest, _docs_dir, output_dir, skip_pipelines, built=built, cache=cache)
    finally:
        if not keep_build_dirs and not incremental:
            remove_own(_docs_dir, keep=KEPT_IN_A_TREE)
        elif keep_build_dirs:
            print(f"Keeping temporary build directory: {_docs_dir.resolve()}")


def _shell_mark(shell: Path) -> str:
    """What tells one build of the shell from another: its index.html, which names its scripts by their hash."""
    import hashlib

    try:
        return hashlib.sha256((shell / "index.html").read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def _sweep(html_dir: Path, produced: set) -> None:
    """Remove from a kept React site what this build did not lay out: an asset gone, a shell's old scripts, a page of
    another site tool. The snapshots' sites under ``versions/`` are pruned by :func:`chartbook.versions.add_to_site`."""
    from chartbook.versions import VERSIONS_DIR

    # Compared without case: on a disk that ignores it, a file spelled otherwise (a.png, linked now as A.png) is the
    # one the pages read, and ReactWriter._copy gives it the new spelling
    kept = {path.casefold() for path in produced}
    for file in [f for f in html_dir.rglob("*") if f.is_file() or f.is_symlink()]:
        relative = file.relative_to(html_dir)
        if relative.parts[0] == VERSIONS_DIR or relative.as_posix().casefold() in kept:
            continue
        file.unlink()
    for folder in sorted((d for d in html_dir.rglob("*") if d.is_dir()), key=lambda d: len(d.parts), reverse=True):
        if folder.relative_to(html_dir).parts[0] != VERSIONS_DIR and not any(folder.iterdir()):
            folder.rmdir()


def _no_jekyll(output_dir: Path) -> None:
    """The file that has GitHub Pages serve ``_static``: written once, so a build that changes nothing leaves its time as it was."""
    if not (output_dir / ".nojekyll").exists():
        (output_dir / ".nojekyll").touch()


def _sync_site(html_dir: Path, output_dir: Path, project_dir: Path, by_content: bool = False) -> None:
    """Bring a site to the output directory by copying what differs and removing what is gone, and say how much.

    A file is compared by its size and time, as Sphinx's incremental build
    does; *by_content*, after a fresh tree, by its bytes: the shell's files
    keep the times of the release, and another release's ``index.html`` has
    the same size (its scripts are named by a hash of one length).
    """
    import click

    from chartbook import incremental

    # Marked before it is filled: a build stopped half-way leaves a folder the next one still knows as its own
    incremental.mark_own(output_dir)
    result = _write_over(html_dir, output_dir, project_dir, lambda theirs: incremental.sync_tree(
        html_dir,
        output_dir,
        # The build's own beside the pages, and what a person keeps in a site (.git, CNAME, files of their own)
        preserve=[
            Path(".nojekyll"), Path(incremental.OWN_FILE), Path(incremental.SITE_LIST), Path(index.INDEX_FILE), Path(ASSISTANT_FILE),
            *(Path(name) for name in incremental.KEPT_IN_A_SITE), *theirs,
        ],
        same=incremental.same_bytes if by_content else incremental.same_as_copied,
        keep_time=True,
    ), mirrors=True)
    _no_jekyll(output_dir)
    done = [f"{_say.count(len(files), 'file')} {what}" for files, what in ((result.written, "written"), (result.deleted, "removed")) if files]
    click.echo(f"Site: {', '.join(done) or 'nothing changed'}.", err=True)


def _recent_work(manifest: dict, built: dict) -> dict:
    """What a catalog's front page says was worked on lately (:mod:`chartbook.recent`), as this machine's settings ask."""

    from chartbook import recent
    from chartbook.store import default_store

    try:
        chosen = recent.settings()
    except ValueError as error:
        _say.error(str(error))
        raise SystemExit(1)
    store = manifest.get("stores")
    store = store if store is not None else default_store()
    return {
        "days": chosen["days"],
        "count": chosen["count"],
        "source": chosen["source"],
        "pipelines": recent.recent_work(built.get("records", []), store, chosen["source"]),
    }


def _warn_about_sphinx_syntax_in_site_pages(built: dict, pages_dir: Path) -> None:
    """Say which of a pipeline's own site pages carry a MyST fence, which MkDocs shows as code."""

    for record in built.get("records", []):
        if record.get("kind") != "Pipeline":
            continue
        for page in record.get("site_pages") or []:
            path = pages_dir / page
            if path.is_file() and "```{" in path.read_text(encoding="utf-8", errors="replace"):
                _say.warning(
                    f"{page} uses Sphinx syntax (a ```{{...}} block), which MkDocs shows as code; "
                    f"this site is built with MkDocs ([site] writer = \"mkdocs\")."
                )


def run_mkdocs_build(_docs_dir: Path) -> str:
    """Run ``mkdocs build`` over the project in ``_docs_dir``; the site lands in ``_build/html``.

    :raises RuntimeError: If MkDocs fails; its output is in the message.
    """
    import subprocess

    result = subprocess.run(
        [*python_module("mkdocs"), "build", "-f", str(Path(_docs_dir).resolve() / "mkdocs.yml")],
        capture_output=True,
        # In the build directory: mkdocs-jupyter keeps a .cache/ where it is run, which was the project's folder
        cwd=str(Path(_docs_dir).resolve()),
        text=True, encoding="utf-8", errors="replace"
    )
    if result.returncode != 0:
        raise RuntimeError(f"mkdocs build failed:\n{result.stdout}\n{result.stderr}")
    output = result.stdout + result.stderr
    _echo_site_tool_warnings(output, "WARNING")
    return output


def _echo_site_tool_warnings(output: str, prefix: str) -> None:
    """Print the site tool's warnings as the build's own ``warning:`` lines.

    Both tools say when a link on a page goes nowhere, and a build that
    swallowed that would hide a broken link scheme.
    """

    for line in output.splitlines():
        if line.startswith(prefix):
            _say.warning(line.removeprefix(prefix).lstrip(" -"))


#: What myst-nb says of every Plotly figure in a notebook, beside the HTML form it draws instead
#: (one saved as JSON alone is given that form first: sitefiles.draw_plotly_outputs)
_PLOTLY_FIGURE_SKIPPED = "skipping unknown output mime type: application/vnd.plotly.v1+json"


#: Sphinx's warning for a page no toctree lists (older Sphinx gives it no type to suppress)
_NOT_IN_A_TOCTREE = "document isn't included in any toctree"


def _in_site(where: str, roots: list[str]) -> str:
    """*where* (a page's place as Sphinx says it, maybe with ``:line``) said from the site's folder.

    Windows may write the same folder with another letter case or as its short
    (8.3) name, so the place is also resolved and compared with case folded.
    """
    for root in roots:
        if where.startswith(root):
            return where[len(root):].lstrip("/\\").replace("\\", "/")
    path, colon, line = where.rpartition(":") if re.search(r":\d+$", where) else (where, "", "")
    try:
        written = str(Path(path).resolve())
    except (OSError, ValueError):
        return where
    resolved = os.path.normcase(written)
    for root in roots:
        try:
            base = os.path.normcase(str(Path(root).resolve()))
        except (OSError, ValueError):
            continue
        if resolved == base or resolved.startswith(base.rstrip("/\\") + os.sep):
            return written[len(base):].lstrip("/\\").replace("\\", "/") + colon + line
    return where


def _echo_sphinx_warnings(stderr: str, _docs_dir: Path) -> None:
    """Print Sphinx's warnings and errors as the build's own ``warning:`` lines.

    Sphinx starts a warning about a page with where it is
    (``/abs/_docs/cb/note.md:3: WARNING: image file not readable: ...``),
    so a line is one of its warnings wherever ``WARNING:`` comes. The place
    is said as the page's path in the site, since the build's working
    folder is gone once the build is done.
    """
    import re


    roots = sorted({str(Path(_docs_dir).resolve()), str(Path(_docs_dir))}, key=len, reverse=True)
    # Sphinx colours its lines on Windows (with colorama) even when they are captured
    stderr = re.sub(r"\x1b\[[0-9;]*m", "", stderr)
    for line in stderr.splitlines():
        match = re.match(r"^(?:(?P<where>.*?): )?(?:WARNING|ERROR|CRITICAL): (?P<what>.*)\Z", line)
        if match is None or match.group("what").startswith(_PLOTLY_FIGURE_SKIPPED):
            continue
        # a site page index_toc.md does not list is built by design; Sphinx before 7.3
        # cannot suppress this by its type (toc.not_included), so it is left out here
        if match.group("what").startswith(_NOT_IN_A_TOCTREE):
            continue
        where = _in_site(match.group("where") or "", roots)
        _say.warning((f"{where}: " if where else "") + match.group("what"))


def _write_index(
    manifest: dict,
    _docs_dir: Path,
    output_dir: Path,
    skip_pipelines: set[str],
    built: dict | None = None,
    cache=None,
) -> None:
    """Write the build's index: everything the site contains, as one JSON file.

    The full index goes in the build directory. The published one, with no
    path that is specific to this machine, goes beside the HTML so that it
    travels with the site. File hashes are remembered in the build
    directory, so a kept one means unchanged files are not read again.

    See :mod:`chartbook.index`.
    """
    from chartbook import hashing, index

    if cache is None:
        cache = hashing.HashCache(_docs_dir / hashing.CACHE_FILE)
    if built is None:
        built = index.build_site_index(manifest, cache=cache, skip_pipelines=skip_pipelines)
    # An index that differs only in when it was generated is left alone, so
    # a build that changes nothing writes nothing.
    if _docs_dir.is_dir():
        cache.save()
        # Without the notebooks' text, which nothing reads from here: with ten of 30 MB, the comparison took 4.7 GB
        bare = {**built, "records": [
            {key: value for key, value in record.items() if key != "_notebook_text"} if "_notebook_text" in record else record
            for record in built.get("records", [])
        ]}
        index.write_index(bare, _docs_dir / index.INDEX_FILE, only_if_changed=True)
    index.write_index(
        index.published(built), output_dir / index.INDEX_FILE, only_if_changed=True
    )
    _write_assistant_file(manifest, built, output_dir)


def _write_assistant_file(manifest: dict, built: dict, output_dir: Path) -> None:
    """Write the site's assistant file beside its index: what is in the site and where, for a command-line agent.

    Written by the site's own writer, from the index (see
    :meth:`chartbook.writers.sphinx.SphinxWriter.assistant_file`); left
    alone when its text has not changed, as the index is.
    """
    from chartbook.writers import writer_class

    writer = writer_class(site_look_of(manifest)["writer"])(built, theme=manifest["project"]["type"])
    target = output_dir / writer.ASSISTANT_FILE
    text = writer.assistant_file()
    try:
        if target.read_text(encoding="utf-8") == text:
            return
    except OSError:
        pass
    target.write_text(text, encoding="utf-8", newline="\n")


@dataclass
class IncrementalBuildSummary:
    """What an incremental build redid.

    Attributes:
        fresh: True if the build tree was rebuilt from empty.
        reason: Why, when *fresh* is True.
        regenerated: Pipelines whose pages were generated.
        reused: Pipelines whose pages were kept from the previous build.
        sources_written: Files written into the Sphinx project because they
            were new or their content had changed.
        sources_deleted: Files removed from it because nothing produces them
            any more.
        rendered: Whether Sphinx was run. It is not when no source changed
            and the last render succeeded.
        pages_read: Source pages Sphinx re-read (added plus changed), or None
            if that could not be read from its output.
        output_written: Files written to the output directory.
    """

    fresh: bool
    reason: str
    regenerated: list[str]
    reused: list[str]
    sources_written: int
    sources_deleted: int
    rendered: bool
    pages_read: int | None
    output_written: int

    def describe(self) -> str:
        """One line for the console."""
        total = len(self.regenerated) + len(self.reused)
        if self.fresh:
            lead = f"Full build ({self.reason})"
        else:
            lead = "Incremental build"
        if not self.rendered:
            sphinx = "nothing to render"
        elif self.pages_read is None:
            sphinx = "Sphinx ran"
        else:
            sphinx = f"Sphinx re-read {_say.count(self.pages_read, 'page')}"
        # A catalog's pipelines are its stores' snapshots, whose pages are written again on every
        # build and kept only where they differ: there is no working pipeline to count
        pipelines = f"regenerated {len(self.regenerated)} of {_say.count(total, 'pipeline')}; " if total else ""
        return (
            f"{lead}: {pipelines}"
            f"{_say.count(self.sources_written, 'source file')} changed, "
            f"{self.sources_deleted} removed; {sphinx}."
        )


def _pages_sphinx_read(sphinx_output: str) -> int | None:
    """Count the source pages Sphinx re-read, from its "updating environment" line."""
    match = re.search(r"(\d+) added, (\d+) changed, (\d+) removed", sphinx_output or "")
    if match is None:
        return None
    return int(match.group(1)) + int(match.group(2))


def _said_on_other_pages(source: Path) -> list:
    """What the other pages of a Sphinx site say of a page, from its source: its title, its tags, and the names its toctrees give (its date is on pages that ABlog writes each time)."""
    if source.suffix not in (".md", ".ipynb"):
        return []
    text = source.read_text(encoding="utf-8", errors="replace")
    title = re.search(r'^#+ .*|^\S.*\n(?:=+|-+)[ \t]*$|"\s*#+ [^"]*"', text, re.MULTILINE)
    front_matter = re.match(r"---\n.*?\n---\n", text, re.DOTALL)
    # Past the front matter, whose last line would make a title of the one before it
    if front_matter and title and title.start() < front_matter.end():
        title = re.compile(r"^#+ .*|^\S.*\n(?:=+|-+)[ \t]*$", re.MULTILINE).search(text, front_matter.end())
    return [title and title[0], front_matter and re.sub(r"^date:.*", "", front_matter[0], flags=re.MULTILINE), *re.findall(r"^```+\{toctree\}.*?^```+", text, re.DOTALL | re.MULTILINE)]


def _generate_docs_incremental(
    manifest: dict,
    output_dir: Path,
    project_dir: Path,
    _docs_dir: Path,
    keep_build_dirs: bool,
    temp_docs_src_dir: Path,
    size_threshold: float,
    strip_mathjax2: bool,
    skip_pipelines: set[str],
) -> IncrementalBuildSummary:
    """Build a site, redoing only what changed since the last incremental build.

    The Sphinx project in ``_docs_dir`` is kept. The pages of every pipeline
    whose inputs changed, and the site-wide pages, are generated into a
    staging directory and synced into it file by file; pipelines whose inputs
    did not change are left as they are. Sphinx then runs over the kept
    project with its cache intact, and the rendered site is synced to the
    output directory the same way.

    See :mod:`chartbook.incremental` for how "changed" is decided.
    """
    import tempfile

    from chartbook import hashing, incremental, index

    from chartbook import provenance
    from chartbook.manifest import _working_pipeline_ids

    pipeline_theme = manifest["project"]["type"]
    options = {"size_threshold": size_threshold, "strip_mathjax2": strip_mathjax2}
    # A directory that is not a build tree is refused before any work is done
    incremental.check_build_tree(_docs_dir)
    # The index first, once. A pipeline's pages carry provenance panels that
    # read other pipelines' records, so whether its pages can be reused
    # depends on what those panels would say as well as on its own files
    cache = hashing.HashCache(_docs_dir / hashing.CACHE_FILE)
    built = index.build_site_index(
        manifest,
        cache=cache,
        skip_pipelines=skip_pipelines,
        size_threshold=size_threshold,
    )
    _refuse_unreadable(built)
    rendered = _render_versions(manifest, built, (_docs_dir / incremental.SPHINX_BUILD_DIR / "html", output_dir))
    records = {record["id"]: record for record in built["records"]}
    salts = {
        pipeline_id: provenance.digest(pipeline_id, records)
        for pipeline_id in _working_pipeline_ids(manifest)
        if pipeline_id not in set(skip_pipelines)
    }
    plan = incremental.plan_build(
        manifest,
        build_dir=_docs_dir,
        theme_dir=get_docs_src_path(pipeline_theme),
        options=options,
        skip_pipelines=skip_pipelines,
        salts=salts,
    )
    incremental.prepare_build_tree(_docs_dir, fresh=plan.fresh)

    # When each pipeline's code changed. Asking git costs two calls per
    # pipeline, so the answer recorded for a reused pipeline is used again.
    from chartbook.manifest import CODE_TIME_FORMAT, find_latest_code_change

    for pipeline_id in plan.regenerate + plan.reuse:
        if pipeline_id not in plan.code_times:
            base_dir = get_pipeline_manifest(manifest, pipeline_id)["pipeline_base_dir"]
            plan.code_times[pipeline_id] = find_latest_code_change(base_dir).strftime(
                CODE_TIME_FORMAT
            )
    # The index was made before the plan; now that the times are known it
    # says when each pipeline's code last changed
    from chartbook.manifest import apply_code_change_times

    plan.code_times.update(apply_code_change_times(manifest, known=plan.code_times))
    index.apply_code_times(built, manifest)

    # FULLY clean temp_docs_src_dir first
    incremental.remove_own(temp_docs_src_dir, keep=incremental.KEPT_IN_A_TREE, ignore_errors=False)
    incremental.mark_own(temp_docs_src_dir)

    try:
        with tempfile.TemporaryDirectory(prefix="chartbook_staging_") as staging:
            staging_dir = Path(staging)
            _write_sphinx_project(
                manifest=manifest,
                project_dir=project_dir,
                pipeline_theme=pipeline_theme,
                sources_dir=staging_dir,
                temp_docs_src_dir=temp_docs_src_dir,
                size_threshold=size_threshold,
                strip_mathjax2=strip_mathjax2,
                skip_pipelines=skip_pipelines,
                reuse_pipelines=set(plan.reuse),
                code_times=plan.code_times,
                # The build directory's hash cache, not one in the staging copy
                hash_cache=cache,
                built_index=built,
            )
            named_anew: list = []

            def same_source(new: Path, old: Path) -> bool:
                if filecmp.cmp(new, old, shallow=False):
                    return True
                if _said_on_other_pages(new) != _said_on_other_pages(old):
                    named_anew.append(new)
                return False

            sources = incremental.sync_tree(
                staging_dir,
                _docs_dir,
                same=same_source,
                preserve=[
                    Path(incremental.SPHINX_BUILD_DIR),
                    Path(incremental.STATE_FILE),
                    Path(incremental.OWN_FILE),
                    Path(incremental.GITIGNORE_FILE),
                    Path(index.INDEX_FILE),
                    Path(hashing.CACHE_FILE),
                    *plan.preserved_paths(manifest),
                ],
            )
        html_build_dir = _docs_dir / incremental.SPHINX_BUILD_DIR / "html"
        sources_changed = bool(sources.written or sources.deleted)
        render = (
            sources_changed
            or not plan.rendered
            or not (html_build_dir / "index.html").is_file()
        )
        pages_read: int | None = 0
        if render:
            # The sources now reflect these inputs whether or not Sphinx
            # succeeds, so a failed render is retried without regenerating
            incremental.write_state(_docs_dir, plan, rendered=False)

            if (sources.pages_added_or_removed or named_anew) and not plan.fresh:
                # Sphinx neither deletes the HTML of a page that is gone, or of
                # a tag that nothing has, nor redraws the navigation of pages
                # that did not themselves change: they said the old name of a
                # chart that was renamed. Dropping the rendered site makes it write every
                # page again from its cache, which stays, so nothing is
                # re-read to do it.
                shutil.rmtree(html_build_dir, ignore_errors=True)

            pages_read = _pages_sphinx_read(run_sphinx_build(_docs_dir))
        incremental.write_state(_docs_dir, plan, rendered=True)

        output_written = 0
        if html_build_dir.exists():
            _add_versions(manifest, built, html_build_dir, rendered)
            # Marked before it is filled: a build stopped half-way leaves a folder the next one still knows as its own
            incremental.mark_own(output_dir)
            output = _write_over(html_build_dir, output_dir, project_dir, lambda theirs: incremental.sync_tree(
                html_build_dir,
                output_dir,
                # The build's own beside the pages, and what a person keeps in a site (.git, CNAME, files of their own)
                preserve=[
                    Path(".nojekyll"), Path(incremental.OWN_FILE), Path(incremental.SITE_LIST), Path(index.INDEX_FILE), Path(ASSISTANT_FILE),
                    *(Path(name) for name in incremental.KEPT_IN_A_SITE), *theirs,
                ],
                # A fresh tree's static files have the times of the release they came with, as another release's may
                same=incremental.same_bytes if plan.fresh else incremental.same_as_copied,
                keep_time=True,
            ), mirrors=True)
            _no_jekyll(output_dir)
            output_written = len(output.written)
            _write_index(manifest, _docs_dir, output_dir, skip_pipelines, built=built, cache=cache)
    finally:
        # The theme copy is rebuilt every time; only the Sphinx project is kept
        if not keep_build_dirs:
            incremental.remove_own(temp_docs_src_dir, keep=incremental.KEPT_IN_A_TREE)

    return IncrementalBuildSummary(
        fresh=plan.fresh,
        reason=plan.reason,
        regenerated=plan.regenerate,
        reused=plan.reuse,
        sources_written=len(sources.written),
        sources_deleted=len(sources.deleted),
        rendered=render,
        pages_read=pages_read,
        output_written=output_written,
    )


def _retrieve_correct_docs_src_dir(
    temp_docs_src_dir: Path,
    manifest: dict,
    project_dir: Path,
    pipeline_theme: str = "pipeline",
):
    """Copy documentation source files and setup directory structure.

    :param temp_docs_src_dir: Temporary directory for documentation source files.
    :type temp_docs_src_dir: Path
    :param manifest: The loaded manifest dictionary.
    :type manifest: dict
    :param project_dir: Root directory of the project.
    :type project_dir: Path
    :param pipeline_theme: Theme to use for pipeline documentation.
    :type pipeline_theme: str
    """
    # The classic theme folder first, then the chosen theme's files over it
    base, *over = reversed(site_theme_dirs(manifest, pipeline_theme, site_look_of(manifest)["writer"]))
    for item in base.glob("*"):
        dest = temp_docs_src_dir / item.name
        if item.name in THEME_SOURCE_ONLY:
            continue
        if item.is_file():
            copy_file(item, temp_docs_src_dir / item.name)
        elif item.is_dir():
            if dest.exists():
                shutil.rmtree(
                    dest, ignore_errors=True
                )  # manually delete first to avoid permission errors
            copy_tree(item, dest)
    for theme_dir in over:
        for item in theme_dir.glob("*"):
            if item.name in THEME_SOURCE_ONLY:
                continue
            if item.is_file():
                copy_file(item, temp_docs_src_dir / item.name)
            elif item.is_dir():
                copy_tree(item, temp_docs_src_dir / item.name)

    (temp_docs_src_dir / "_static").mkdir(exist_ok=True)
    (temp_docs_src_dir / "assets").mkdir(exist_ok=True)

    logo_path = get_logo_path(manifest, project_dir)
    for dest_dir in ["_static", "assets"]:
        copy_file(logo_path, temp_docs_src_dir / dest_dir / "logo.png")

    favicon_path = get_favicon_path(manifest, project_dir)
    for dest_dir in ["_static", "assets"]:
        copy_file(favicon_path, temp_docs_src_dir / dest_dir / "favicon.ico")
