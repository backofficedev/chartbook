"""Tests for the project template: ``template/``, which ``chartbook init`` renders.

The first part of this file came with the template from its own repository
(``backofficedev/cookiecutter_chartbook``, at commit a67eeea) and verifies
that it generates valid projects with different combinations of options.

The classes at the end are what having the template here is for. One checks
that the template's copy of ChartBook's skill is the package's own. One
renders a project and builds it with the ChartBook in this repository, so a
change to a command the template uses is caught by the pull request that
makes it. The last is a new user's first five minutes: what `chartbook init`
asks, what pressing Enter at each question makes, and what it says next.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from cookiecutter.main import cookiecutter

TEMPLATE_DIR = Path(__file__).parent.parent / "template"
PROJECT_TEMPLATE = TEMPLATE_DIR / "{{cookiecutter.project_slug}}"


@pytest.fixture
def temp_dir():
    """Create a temporary directory for test output."""
    temp_path = tempfile.mkdtemp()
    yield Path(temp_path)
    shutil.rmtree(temp_path, ignore_errors=True)


@pytest.fixture
def template_dir():
    """Return the path to the cookiecutter template."""
    return TEMPLATE_DIR


# Base context with all features disabled (uses pip by default)
MINIMAL_CONTEXT = {
    "project_name": "Test Project",
    "project_slug": "test_project",
    "project_description": "A test project",
    "author_name": "Test Author",
    "author_email": "test@example.com",
    "python_version": "3.12",
    "environment_manager": "pip",
    "include_latex_reports": False,
    "include_jupyter_notebooks": False,
    "include_r_scripts": False,
    "include_stata_scripts": False,
    "include_chartbook": False,
    "include_github_actions": False,
    "include_fred": False,
    "include_fed_yield_curve": False,
    "include_ofr_api": False,
    "include_bloomberg": False,
    "include_crsp_stock": False,
    "include_crsp_compustat": False,
}

# Full context with all features enabled (uses conda for R support)
FULL_CONTEXT = {
    **MINIMAL_CONTEXT,
    "environment_manager": "conda",  # Required for R scripts
    "include_latex_reports": True,
    "include_jupyter_notebooks": True,
    "include_r_scripts": True,
    "include_stata_scripts": True,
    "include_chartbook": True,
    "include_github_actions": True,
    "include_fred": True,
    "include_fed_yield_curve": True,
    "include_ofr_api": True,
    "include_bloomberg": True,
    "include_crsp_stock": True,
    "include_crsp_compustat": True,
}


def generate_project(template_dir, output_dir, context):
    """Generate a project from the template using cookiecutter."""
    return cookiecutter(
        str(template_dir),
        output_dir=str(output_dir),
        no_input=True,
        extra_context=context,
    )


def test_minimal_project_generation(template_dir, temp_dir):
    """Test generating a minimal project with all optional features disabled."""
    project_path = generate_project(template_dir, temp_dir, MINIMAL_CONTEXT)
    project_dir = Path(project_path)

    # Core files should exist
    assert (project_dir / "README.md").exists()
    assert (project_dir / "dodo.py").exists()
    assert (project_dir / "requirements.txt").exists()  # pip uses requirements.txt
    assert (project_dir / ".gitignore").exists()
    assert (project_dir / "src" / "settings.py").exists()
    assert (project_dir / "src" / "misc_tools.py").exists()

    # Environment files for other managers should NOT exist (pip is default)
    assert not (project_dir / "environment.yml").exists()
    assert not (project_dir / "pyproject.toml").exists()
    assert not (project_dir / "pixi.toml").exists()

    # Optional files should NOT exist
    assert not (project_dir / "reports").exists()
    assert not (project_dir / "chartbook.toml").exists()
    assert not (project_dir / "docs_src").exists()
    assert not (project_dir / ".github").exists()
    assert not (project_dir / ".latexmkrc").exists()

    # Data pull scripts should NOT exist
    assert not (project_dir / "src" / "pull_fred.py").exists()
    assert not (project_dir / "src" / "pull_ofr_api_data.py").exists()
    assert not (project_dir / "src" / "pull_bloomberg.py").exists()

    # example_plot.py only belongs with FRED or the LaTeX reports
    assert not (project_dir / "src" / "example_plot.py").exists()

    # Only the R and Stata examples need directories defined in .env
    assert "DATA_DIR" not in (project_dir / ".env.example").read_text(encoding="utf-8")


def test_full_project_generation(template_dir, temp_dir):
    """Test generating a full project with all optional features enabled."""
    project_path = generate_project(template_dir, temp_dir, FULL_CONTEXT)
    project_dir = Path(project_path)

    # Core files should exist
    assert (project_dir / "README.md").exists()
    assert (project_dir / "dodo.py").exists()
    assert (project_dir / "requirements.txt").exists()

    # Optional files should exist
    assert (project_dir / "reports").exists()
    assert (project_dir / "chartbook.toml").exists()
    assert (project_dir / "docs_src").exists()
    assert (project_dir / ".github").exists()
    assert (project_dir / ".latexmkrc").exists()

    # Site pages should exist
    site_dir = project_dir / "docs_src" / "site"
    assert (site_dir / "index_toc.md").exists()
    assert (site_dir / "project_overview.md").exists()
    assert (site_dir / "project_overview" / "goals.md").exists()
    assert (site_dir / "project_overview" / "data_sources.md").exists()
    assert (site_dir / "project_overview" / "methodology.md").exists()

    # Data pull scripts should exist
    assert (project_dir / "src" / "pull_fred.py").exists()
    assert (project_dir / "src" / "pull_ofr_api_data.py").exists()
    assert (project_dir / "src" / "pull_bloomberg.py").exists()
    assert (project_dir / "src" / "pull_CRSP_stock.py").exists()
    assert (project_dir / "src" / "pull_CRSP_Compustat.py").exists()

    # Notebooks should exist
    assert (project_dir / "src" / "01_example_notebook_interactive.ipynb.py").exists()
    assert (project_dir / "src" / "02_example_with_dependencies.ipynb.py").exists()
    assert (project_dir / "src" / "03_public_repo_summary_charts.ipynb.py").exists()

    # R files should exist
    assert (project_dir / "src" / "example_r_plot.r").exists()
    assert (project_dir / "src" / "04_example_regressions.Rmd").exists()

    # Stata files should exist
    assert (project_dir / "src" / "example_stata_plot.do").exists()


def test_notebooks_with_fred_only(template_dir, temp_dir):
    """Test that notebook 02 is included when FRED is selected, but not notebook 03."""
    context = {
        **MINIMAL_CONTEXT,
        "include_jupyter_notebooks": True,
        "include_fred": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    # Notebook 01 should exist (no dependencies)
    assert (project_dir / "src" / "01_example_notebook_interactive.ipynb.py").exists()
    # Notebook 02 should exist (requires FRED)
    assert (project_dir / "src" / "02_example_with_dependencies.ipynb.py").exists()
    # Notebook 03 should NOT exist (requires FRED + OFR)
    assert not (project_dir / "src" / "03_public_repo_summary_charts.ipynb.py").exists()
    # example_plot.py should exist (it plots FRED data)
    assert (project_dir / "src" / "example_plot.py").exists()


def test_notebooks_with_fred_and_ofr(template_dir, temp_dir):
    """Test that all notebooks are included when FRED and OFR are selected."""
    context = {
        **MINIMAL_CONTEXT,
        "include_jupyter_notebooks": True,
        "include_fred": True,
        "include_ofr_api": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    # All notebooks should exist
    assert (project_dir / "src" / "01_example_notebook_interactive.ipynb.py").exists()
    assert (project_dir / "src" / "02_example_with_dependencies.ipynb.py").exists()
    assert (project_dir / "src" / "03_public_repo_summary_charts.ipynb.py").exists()


def test_latex_only(template_dir, temp_dir):
    """Test generating a project with only LaTeX reports."""
    context = {
        **MINIMAL_CONTEXT,
        "include_latex_reports": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    assert (project_dir / "reports").exists()
    assert (project_dir / ".latexmkrc").exists()
    assert (project_dir / "src" / "example_table.py").exists()
    assert (project_dir / "src" / "example_plot.py").exists()
    assert (project_dir / "src" / "pandas_to_latex_demo.py").exists()


def test_latex_reports_avoid_eps_graphics(template_dir, temp_dir):
    """Test that the reports don't include EPS figures.

    pdfLaTeX, the default engine in most editors, can only use EPS by converting
    it on the fly. Default (restricted shell escape) settings refuse to write the
    converted file outside the document's directory, so the build fails.
    """
    context = {
        **MINIMAL_CONTEXT,
        "include_latex_reports": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    for tex_file in (project_dir / "reports").glob("*.tex"):
        graphics = re.findall(
            r"\\includegraphics(?:ifexists)?(?:\[[^\]]*\])?\{([^}]+)\}",
            tex_file.read_text(encoding="utf-8"),
        )
        eps_graphics = [g for g in graphics if g.lower().endswith(".eps")]
        assert not eps_graphics, f"{tex_file.name} includes EPS: {eps_graphics}"

    assert (project_dir / "assets" / "star_network_n_nodes.pdf").exists()


def test_latex_reports_guard_generated_outputs(template_dir, temp_dir):
    """Test that reports only include pipeline outputs after checking they exist.

    A plain \\input or \\includegraphics of a file in _output is a fatal error
    until doit has been run, which is what a new user hits on their first build.
    """
    context = {
        **MINIMAL_CONTEXT,
        "include_latex_reports": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    for tex_file in (project_dir / "reports").glob("*.tex"):
        text = tex_file.read_text(encoding="utf-8")
        checked = set(re.findall(r"\\IfFileExists\{([^}]+)\}", text))
        included = re.findall(
            r"\\(?:input|includegraphics(?:\[[^\]]*\])?)"
            r"\{((?:\\PathToOutput|\.\./_output)/[^}]+)\}",
            text,
        )
        unchecked = [path for path in included if path not in checked]
        assert not unchecked, f"{tex_file.name} includes unchecked outputs: {unchecked}"

    # doit, unlike an editor, must still build the outputs before compiling
    dodo = (project_dir / "dodo.py").read_text(encoding="utf-8")
    for output in ["example_plot.png", "example_table.tex", "pandas_to_latex_simple_table1.tex"]:
        assert f'OUTPUT_DIR / "{output}",' in dodo


@pytest.mark.integration
def test_latex_reports_compile_before_outputs_exist(template_dir, temp_dir):
    """Integration test: compile the reports with pdfLaTeX on a brand-new project.

    This is what an editor's build button does before doit has been run.
    """
    if shutil.which("latexmk") is None or shutil.which("pdflatex") is None:
        pytest.skip("requires latexmk and pdflatex")

    context = {
        **MINIMAL_CONTEXT,
        "include_latex_reports": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    reports_dir = Path(project_path) / "reports"

    for name in ["report_example", "slides_example", "report_simple_example"]:
        result = subprocess.run(
            ["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", f"{name}.tex"],
            cwd=reports_dir,
            capture_output=True,
            text=True, encoding="utf-8", errors="replace"
        )
        assert result.returncode == 0, f"{name} failed to compile:\n{result.stdout[-3000:]}"
        assert (reports_dir / f"{name}.pdf").exists()


def test_latex_without_fred_has_no_fred_dependency(template_dir, temp_dir):
    """Test that the LaTeX example inputs don't need FRED when it isn't selected.

    The .tex files are copied without rendering, so they always include
    example_plot.png and example_table.tex. Both must be buildable without
    pull_fred.py, which is removed when FRED is not selected.
    """
    context = {
        **MINIMAL_CONTEXT,
        "include_latex_reports": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    assert not (project_dir / "src" / "pull_fred.py").exists()
    for script in ["example_plot.py", "example_table.py"]:
        assert "import pull_fred" not in (project_dir / "src" / script).read_text(encoding="utf-8")

    dodo = (project_dir / "dodo.py").read_text(encoding="utf-8")
    assert "def task_example_plot" in dodo
    assert "pull_fred" not in dodo


@pytest.mark.integration
def test_latex_examples_run_without_fred(template_dir, temp_dir):
    """Integration test: build the LaTeX example inputs with FRED not selected."""
    for package in ["decouple", "matplotlib", "numpy", "pandas", "seaborn"]:
        pytest.importorskip(package)

    context = {
        **MINIMAL_CONTEXT,
        "include_latex_reports": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    result = subprocess.run(
        ["doit", "config", "summary_stats", "example_plot"],
        cwd=project_dir,
        capture_output=True,
        text=True, encoding="utf-8", errors="replace"
    )

    assert result.returncode == 0, f"doit failed: {result.stderr}\n{result.stdout}"
    output_dir = project_dir / "_output"
    assert (output_dir / "example_plot.png").exists()
    assert (output_dir / "example_table.tex").exists()
    assert (output_dir / "pandas_to_latex_simple_table1.tex").exists()


def test_r_only(template_dir, temp_dir):
    """Test generating a project with only R scripts."""
    context = {
        **MINIMAL_CONTEXT,
        "environment_manager": "conda",  # R requires conda or pixi
        "include_r_scripts": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    assert (project_dir / "src" / "example_r_plot.r").exists()
    assert (project_dir / "src" / "04_example_regressions.Rmd").exists()
    # Conda projects should have environment.yml
    assert (project_dir / "environment.yml").exists()
    # The R example takes these two folders from .env where they are set, and needs neither
    env_example = (project_dir / ".env.example").read_text(encoding="utf-8")
    assert "DATA_DIR=_data" in env_example
    assert "OUTPUT_DIR=_output" in env_example


def test_stata_only(template_dir, temp_dir):
    """Test generating a project with only Stata scripts."""
    context = {
        **MINIMAL_CONTEXT,
        "include_stata_scripts": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    assert (project_dir / "src" / "example_stata_plot.do").exists()
    # The Stata example reads these directories from .env
    env_example = (project_dir / ".env.example").read_text(encoding="utf-8")
    assert "DATA_DIR=_data" in env_example
    assert "OUTPUT_DIR=_output" in env_example


def test_r_without_fred_has_no_fred_dependency(template_dir, temp_dir):
    """Test that the R examples don't read FRED data when FRED isn't selected."""
    context = {
        **MINIMAL_CONTEXT,
        "environment_manager": "conda",  # R requires conda or pixi
        "include_r_scripts": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    for script in ["example_r_plot.r", "04_example_regressions.Rmd"]:
        assert "fred.parquet" not in (project_dir / "src" / script).read_text(encoding="utf-8")
    assert "pull_fred" not in (project_dir / "dodo.py").read_text(encoding="utf-8")


def test_stata_without_fred_has_no_fred_dependency(template_dir, temp_dir):
    """Test that the Stata example doesn't read FRED data when FRED isn't selected."""
    context = {
        **MINIMAL_CONTEXT,
        "include_stata_scripts": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    assert "fred.csv" not in (project_dir / "src" / "example_stata_plot.do").read_text(encoding="utf-8")
    assert "pull_fred" not in (project_dir / "dodo.py").read_text(encoding="utf-8")


def test_wrds_sources(template_dir, temp_dir):
    """Test generating a project with WRDS data sources."""
    context = {
        **MINIMAL_CONTEXT,
        "include_crsp_stock": True,
        "include_crsp_compustat": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    assert (project_dir / "src" / "pull_CRSP_stock.py").exists()
    assert (project_dir / "src" / "pull_CRSP_Compustat.py").exists()

    # Check requirements.txt includes wrds
    requirements = (project_dir / "requirements.txt").read_text(encoding="utf-8")
    assert "wrds" in requirements


#: Each data source: the dataframe and the chart its project declares, the script that makes the
#: chart, the file the chart is made from, and the task that pulls it
SOURCES = {
    "include_fred": ("fred", "policy_rates", "chart_fred.py", "fred.parquet", "pull:fred"),
    "include_fed_yield_curve": ("fed_yield_curve", "treasury_yields", "chart_fed_yield_curve.py", "fed_yield_curve.parquet", "pull:fed_yield_curve"),
    "include_ofr_api": ("ofr_repo", "repo_reference_rates", "chart_ofr.py", "ofr_public_repo_data.parquet", "pull:ofr"),
    "include_bloomberg": ("bloomberg", "sp500", "chart_bloomberg.py", "bloomberg.parquet", "pull:bloomberg"),
    "include_crsp_stock": ("crsp_index", "crsp_value_weighted", "chart_crsp_stock.py", "CRSP_MSIX.parquet", "pull:crsp_stock"),
    "include_crsp_compustat": ("fama_french_factors", "fama_french_factors", "chart_crsp_compustat.py", "FF_FACTORS.parquet", "pull:crsp_compustat"),
}


@pytest.mark.parametrize("source", sorted(SOURCES))
def test_each_source_gives_a_dataframe_and_a_chart(template_dir, temp_dir, source):
    """A project with one data source declares its data and a chart of it, which its build makes:
    a first site has pages for both, and none for the sources not chosen."""
    import tomli

    dataframe, chart, script, data_file, pull = SOURCES[source]
    context = {**MINIMAL_CONTEXT, "include_chartbook": True, source: True}
    project_dir = Path(generate_project(template_dir, temp_dir, context))

    manifest = tomli.loads((project_dir / "chartbook.toml").read_text(encoding="utf-8"))
    assert list(manifest["dataframes"]) == [dataframe]
    assert list(manifest["charts"]) == [chart]
    assert manifest["dataframes"][dataframe]["path"] == f"./_data/{data_file}"
    assert manifest["charts"][chart]["depends_on"] == [f"dataframe/{dataframe}"]
    assert manifest["charts"][chart]["path"] == f"./_output/{chart}.html"

    # The chart's script reads the dataframe by its name and saves the chart the manifest names
    made = (project_dir / "src" / script).read_text(encoding="utf-8")
    assert f'data.load("{dataframe}"' in made
    assert f'assets.path("chart/{chart}")' in made
    assert sorted(p.name for p in (project_dir / "src").glob("chart_*.py")) == [script]

    # The build pulls the file the chart is made from, then makes the chart
    tasks = subprocess.run(
        [sys.executable, "-m", "doit", "list", "--all", "--deps"],
        cwd=project_dir, capture_output=True, text=True, check=True,
    ).stdout
    assert pull in tasks
    assert f"charts:{chart}" in tasks
    dodo = (project_dir / "dodo.py").read_text(encoding="utf-8")
    assert f'DATA_DIR / "{data_file}"' in dodo.split("def task_charts")[0], "no pull lists the chart's file as its target"



def test_a_source_without_a_chartbook_site_brings_no_chart(template_dir, temp_dir):
    """A chart's script reads its data by name from chartbook.toml, which a project with no ChartBook site
    has not, nor chartbook among its requirements: its build would stop at the chart."""
    context = {**MINIMAL_CONTEXT, "include_chartbook": False, **{source: True for source in SOURCES}}
    project_dir = Path(generate_project(template_dir, temp_dir, context))
    assert not (project_dir / "chartbook.toml").exists()
    assert [script for *_, script, _, _ in SOURCES.values() if (project_dir / "src" / script).exists()] == []
    tasks = subprocess.run(
        [sys.executable, "-m", "doit", "list", "--all"], cwd=project_dir, capture_output=True, text=True, check=True,
    ).stdout
    names = {line.split()[0].split(":")[0] for line in tasks.splitlines() if line.strip()}
    assert "charts" not in names and "pull" in names


def test_every_pull_lists_the_files_its_script_writes(template_dir, temp_dir):
    """A pull whose targets name a file its script never writes runs again on every build: for
    CRSP and Compustat, a pull from WRDS each time."""
    project_dir = Path(generate_project(template_dir, temp_dir, {**FULL_CONTEXT, "include_r_scripts": False}))
    pulls = (project_dir / "dodo.py").read_text(encoding="utf-8").split("def task_pull")[1].split("\ndef ")[0]
    for script in ("pull_fred.py", "load_fed_yield_curve.py", "pull_ofr_api_data.py", "pull_bloomberg.py", "pull_CRSP_stock.py", "pull_CRSP_Compustat.py"):
        written = re.findall(r'"(\w+\.parquet)"', (project_dir / "src" / script).read_text(encoding="utf-8").split("__main__")[-1])
        assert written, script
        for name in written:
            assert f'DATA_DIR / "{name}"' in pulls, f"{script} writes {name}, which no pull lists"


def test_the_data_window_is_committed(template_dir, temp_dir):
    """START_DATE and END_DATE are constants of settings.py, and `.env` cannot move them.

    Two people with different `.env` files who build the same commit must get
    the same bytes: `.env` holds secrets and machine facts, and the window,
    which changes what is computed, is committed. A snapshot is named by its
    commit, so a window read from `.env` would be a record of bytes the
    commit does not determine. An old `.env` that still sets END_DATE is
    ignored by the constants and refused by `config()`.
    """
    project_dir = Path(generate_project(template_dir, temp_dir, FULL_CONTEXT))
    (project_dir / ".env").write_text("START_DATE=1999-01-01\nEND_DATE=1999-12-31\n", encoding="utf-8")
    script = (
        "import settings\n"
        "print('window', settings.START_DATE.date(), settings.END_DATE.date())\n"
        "try:\n"
        "    settings.config('END_DATE')\n"
        "except ValueError as e:\n"
        "    print('refused', e)\n"
        "else:\n"
        "    print('accepted')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=project_dir / "src",
        capture_output=True,
        text=True, encoding="utf-8", errors="replace",
    )
    assert result.returncode == 0, result.stderr
    assert "window 1913-01-01 2026-10-31" in result.stdout, "the committed window, not .env's"
    assert "refused END_DATE is committed in settings.py" in result.stdout, result.stdout

    # No script reads the window through config(); each imports the constants.
    for script_path in (project_dir / "src").glob("*.py"):
        if script_path.name == "settings.py":
            continue
        text = script_path.read_text(encoding="utf-8")
        assert not re.search(r"""config\(\s*["'](START|END)_DATE["']""", text), script_path.name
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for name in re.findall(r"\b((?:START|END)_DATE)\b", code):
            assert re.search(rf"^from settings import .*\b{name}\b", code, re.MULTILINE), (script_path.name, name)
    assert "START_DATE" not in (project_dir / ".env.example").read_text(encoding="utf-8").split("\n\n", 1)[1]


def test_dodo_py_syntax(template_dir, temp_dir):
    """Test that generated dodo.py has valid Python syntax."""
    project_path = generate_project(template_dir, temp_dir, FULL_CONTEXT)
    project_dir = Path(project_path)

    dodo_path = project_dir / "dodo.py"
    assert dodo_path.exists()

    # Check Python syntax by compiling
    import py_compile

    try:
        py_compile.compile(str(dodo_path), doraise=True)
    except py_compile.PyCompileError as e:
        pytest.fail(f"dodo.py has invalid Python syntax: {e}")


def test_dodo_quotes_every_path_it_hands_a_shell(template_dir, temp_dir):
    """A project in a folder whose name has a space ("C:\\Users\\Jane Doe", "My Drive") builds.

    Found on Windows: unquoted, nbconvert wrote the notebook's HTML into a
    folder beside the project, named for the part before the space, and
    `move` failed; and Stata is installed under "C:\\Program Files".
    """
    project_dir = Path(generate_project(template_dir, temp_dir, FULL_CONTEXT))
    dodo = (project_dir / "dodo.py").read_text(encoding="utf-8")
    for quoted in (
        '--inplace "{notebook_path}"',
        '--output-dir="{output_dir}" "{notebook_path}"',
        'move /Y "{from_path}" "{to_path}"',
        'mv "{from_path}" "{to_path}"',
        '--output "{notebook_path}" "{pyfile_path}"',
    ):
        assert quoted in dodo
    if "STATA_COMMAND" in dodo:
        assert '"{config("STATA_EXE")}" /e' in dodo
    assert not re.search(r"[ =]\{(notebook_path|output_dir|from_path|to_path|pyfile_path)\}", dodo)


def test_dodo_src_references_match_filenames(template_dir, temp_dir):
    """Test that every src file named in dodo.py exists with that exact case.

    Compares against the directory listing rather than using exists(), so a
    case mismatch is caught on case-insensitive filesystems too.
    """
    project_path = generate_project(template_dir, temp_dir, FULL_CONTEXT)
    project_dir = Path(project_path)

    src_files = set(os.listdir(project_dir / "src"))
    referenced = set(re.findall(r"\./src/([\w.]+)", (project_dir / "dodo.py").read_text(encoding="utf-8")))

    assert referenced, "expected dodo.py to reference files in ./src"
    assert referenced <= src_files, f"not found in src/: {sorted(referenced - src_files)}"


def test_doit_list_command(template_dir, temp_dir):
    """Test that 'doit list' runs successfully on the generated project."""
    project_path = generate_project(template_dir, temp_dir, MINIMAL_CONTEXT)
    project_dir = Path(project_path)

    # Run doit list to verify the dodo.py is valid
    result = subprocess.run(
        ["doit", "list"],
        cwd=project_dir,
        capture_output=True,
        text=True, encoding="utf-8", errors="replace"
    )

    # doit list should succeed (return code 0)
    assert result.returncode == 0, f"doit list failed: {result.stderr}"


def test_doit_list_with_chartbook(template_dir, temp_dir):
    """Test that 'doit list' runs successfully when chartbook is enabled."""
    context = {
        **MINIMAL_CONTEXT,
        "include_chartbook": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    result = subprocess.run(
        ["doit", "list"],
        cwd=project_dir,
        capture_output=True,
        text=True, encoding="utf-8", errors="replace"
    )

    assert result.returncode == 0, f"doit list failed: {result.stderr}"


def test_doit_list_with_fred(template_dir, temp_dir):
    """Test that 'doit list' runs successfully with FRED enabled."""
    context = {
        **MINIMAL_CONTEXT,
        "include_fred": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    result = subprocess.run(
        ["doit", "list"],
        cwd=project_dir,
        capture_output=True,
        text=True, encoding="utf-8", errors="replace"
    )

    assert result.returncode == 0, f"doit list failed: {result.stderr}"


def test_doit_task_dependencies_resolve(template_dir, temp_dir):
    """Test that every task_dep in the full project names a task that exists.

    'doit list' doesn't check task_dep, but running any task does, so run the
    lightweight config task.
    """
    project_path = generate_project(template_dir, temp_dir, FULL_CONTEXT)
    project_dir = Path(project_path)

    result = subprocess.run(
        ["doit", "config"],
        cwd=project_dir,
        capture_output=True,
        text=True, encoding="utf-8", errors="replace"
    )

    assert result.returncode == 0, f"doit config failed: {result.stderr}"


def test_readme_contains_project_name(template_dir, temp_dir):
    """Test that README.md contains the project name."""
    context = {
        **MINIMAL_CONTEXT,
        "project_name": "My Awesome Project",
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    readme = (project_dir / "README.md").read_text(encoding="utf-8")
    assert "My Awesome Project" in readme


@pytest.mark.skip(
    reason="pandas-datareader incompatible with pandas>=2.2 (deprecate_kwarg signature change). "
    "See: https://github.com/pydata/pandas-datareader/issues"
)
@pytest.mark.integration
def test_doit_runs_with_fred(template_dir, temp_dir):
    """Integration test: generate project with FRED and run doit.

    This test creates a conda environment with Python and pip installs
    requirements, then runs doit to verify the full pipeline works end-to-end.
    """
    context = {
        **MINIMAL_CONTEXT,
        "include_fred": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    # Create conda env and run doit
    env_name = f"test_env_{os.getpid()}"
    try:
        # Create a minimal conda environment with just Python
        create_result = subprocess.run(
            ["conda", "create", "-n", env_name, "python=3.12", "-y"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=300,  # 5 minute timeout for env creation, encoding="utf-8", errors="replace", encoding="utf-8", errors="replace"
        )
        if create_result.returncode != 0:
            pytest.fail(f"Failed to create conda env: {create_result.stderr}")

        # Install requirements via pip
        pip_result = subprocess.run(
            ["conda", "run", "-n", env_name, "pip", "install", "-r", "requirements.txt"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=600,  # 10 minute timeout for pip install, encoding="utf-8", errors="replace", encoding="utf-8", errors="replace"
        )
        if pip_result.returncode != 0:
            pytest.fail(f"Failed to pip install: {pip_result.stderr}")

        # Run doit in the conda environment
        result = subprocess.run(
            ["conda", "run", "-n", env_name, "doit"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=300,  # 5 minute timeout for doit, encoding="utf-8", errors="replace", encoding="utf-8", errors="replace"
        )

        assert result.returncode == 0, f"doit failed: {result.stderr}\n{result.stdout}"
    finally:
        # Cleanup: remove conda environment
        subprocess.run(
            ["conda", "env", "remove", "-n", env_name, "-y"],
            capture_output=True,
        )


# ============================================================================
# Environment Manager Tests
# ============================================================================


def test_environment_manager_pip(template_dir, temp_dir):
    """Test that pip environment manager creates correct files."""
    context = {
        **MINIMAL_CONTEXT,
        "environment_manager": "pip",
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    # pip should have requirements.txt only
    assert (project_dir / "requirements.txt").exists()
    assert not (project_dir / "environment.yml").exists()
    assert not (project_dir / "pyproject.toml").exists()
    assert not (project_dir / "pixi.toml").exists()

    # Check README mentions pip
    readme = (project_dir / "README.md").read_text(encoding="utf-8")
    assert "python -m venv" in readme
    assert "pip install -r requirements.txt" in readme


def test_environment_manager_uv(template_dir, temp_dir):
    """Test that uv environment manager creates correct files."""
    context = {
        **MINIMAL_CONTEXT,
        "environment_manager": "uv",
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    # uv should have pyproject.toml only
    assert (project_dir / "pyproject.toml").exists()
    assert not (project_dir / "requirements.txt").exists()
    assert not (project_dir / "environment.yml").exists()
    assert not (project_dir / "pixi.toml").exists()

    # Check pyproject.toml has correct structure
    pyproject = (project_dir / "pyproject.toml").read_text(encoding="utf-8")
    assert "[project]" in pyproject
    assert "dependencies" in pyproject
    assert "[tool.pytest.ini_options]" in pyproject

    # Check README mentions uv
    readme = (project_dir / "README.md").read_text(encoding="utf-8")
    assert "uv run" in readme
    assert "uv run doit" in readme
    assert "uv run pytest" in readme


def test_default_environment_manager_is_uv_with_uv_run_doit(template_dir, temp_dir):
    """Default `chartbook init` uses uv and sets `[scripts] build = "uv run doit"`."""
    import json
    from chartbook import tomlfile

    cookiecutter_json = json.loads((template_dir / "cookiecutter.json").read_text(encoding="utf-8"))
    assert cookiecutter_json["environment_manager"][0] == "uv"

    project_dir = Path(generate_project(template_dir, temp_dir, None))
    assert (project_dir / "pyproject.toml").is_file()
    assert (project_dir / ".python-version").is_file()
    assert not (project_dir / "requirements.txt").exists()

    config = tomlfile.loads((project_dir / "chartbook.toml").read_text(encoding="utf-8"))
    assert config["scripts"]["build"] == "uv run doit"


@pytest.mark.parametrize(
    ("manager", "expected_build"),
    [("uv", "uv run doit"), ("pip", "doit"), ("conda", "doit"), ("pixi", "pixi run doit")],
)
def test_build_script_matches_environment_manager(template_dir, temp_dir, manager, expected_build):
    from chartbook import tomlfile

    project_dir = Path(generate_project(template_dir, temp_dir, {**WITH_CHARTBOOK, "environment_manager": manager}))
    config = tomlfile.loads((project_dir / "chartbook.toml").read_text(encoding="utf-8"))
    assert config["scripts"]["build"] == expected_build


def test_environment_manager_conda(template_dir, temp_dir):
    """Test that conda environment manager creates correct files."""
    context = {
        **MINIMAL_CONTEXT,
        "environment_manager": "conda",
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    # conda should have environment.yml and requirements.txt
    assert (project_dir / "environment.yml").exists()
    assert (project_dir / "requirements.txt").exists()
    assert not (project_dir / "pyproject.toml").exists()
    assert not (project_dir / "pixi.toml").exists()

    # Check README mentions conda
    readme = (project_dir / "README.md").read_text(encoding="utf-8")
    assert "conda env create" in readme


def test_environment_manager_pixi(template_dir, temp_dir):
    """Test that pixi environment manager creates correct files."""
    context = {
        **MINIMAL_CONTEXT,
        "environment_manager": "pixi",
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    # pixi should have pixi.toml and requirements.txt
    assert (project_dir / "pixi.toml").exists()
    assert (project_dir / "requirements.txt").exists()
    assert not (project_dir / "environment.yml").exists()
    assert not (project_dir / "pyproject.toml").exists()

    # Check pixi.toml has correct structure
    pixi_toml = (project_dir / "pixi.toml").read_text(encoding="utf-8")
    assert "[workspace]" in pixi_toml  # pixi warns of the older name, [project]
    assert "[dependencies]" in pixi_toml
    assert "[tasks]" in pixi_toml

    # Check README mentions pixi
    readme = (project_dir / "README.md").read_text(encoding="utf-8")
    assert "pixi install" in readme


def test_r_with_pip_fails(template_dir, temp_dir):
    """Test that R scripts with pip environment manager fails validation."""
    context = {
        **MINIMAL_CONTEXT,
        "environment_manager": "pip",
        "include_r_scripts": True,
    }

    with pytest.raises(Exception) as exc_info:
        generate_project(template_dir, temp_dir, context)

    # Should fail due to pre-gen hook validation
    assert "Hook script failed" in str(exc_info.value) or "FailedHookException" in str(
        type(exc_info.value).__name__
    )


def test_r_with_uv_fails(template_dir, temp_dir):
    """Test that R scripts with uv environment manager fails validation."""
    context = {
        **MINIMAL_CONTEXT,
        "environment_manager": "uv",
        "include_r_scripts": True,
    }

    with pytest.raises(Exception) as exc_info:
        generate_project(template_dir, temp_dir, context)

    # Should fail due to pre-gen hook validation
    assert "Hook script failed" in str(exc_info.value) or "FailedHookException" in str(
        type(exc_info.value).__name__
    )


def test_r_with_pixi_works(template_dir, temp_dir):
    """Test that R scripts with pixi environment manager works."""
    context = {
        **MINIMAL_CONTEXT,
        "environment_manager": "pixi",
        "include_r_scripts": True,
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    # Should have R files and pixi.toml
    assert (project_dir / "pixi.toml").exists()
    assert (project_dir / "src" / "example_r_plot.r").exists()

    # Check pixi.toml includes R dependencies
    pixi_toml = (project_dir / "pixi.toml").read_text(encoding="utf-8")
    assert "r-base" in pixi_toml


def test_doit_list_with_uv(template_dir, temp_dir):
    """Test that 'doit list' runs successfully with uv environment manager."""
    context = {
        **MINIMAL_CONTEXT,
        "environment_manager": "uv",
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    result = subprocess.run(
        ["doit", "list"],
        cwd=project_dir,
        capture_output=True,
        text=True, encoding="utf-8", errors="replace"
    )

    assert result.returncode == 0, f"doit list failed: {result.stderr}"


def test_doit_list_with_pixi(template_dir, temp_dir):
    """Test that 'doit list' runs successfully with pixi environment manager."""
    context = {
        **MINIMAL_CONTEXT,
        "environment_manager": "pixi",
    }
    project_path = generate_project(template_dir, temp_dir, context)
    project_dir = Path(project_path)

    result = subprocess.run(
        ["doit", "list"],
        cwd=project_dir,
        capture_output=True,
        text=True, encoding="utf-8", errors="replace"
    )

    assert result.returncode == 0, f"doit list failed: {result.stderr}"



@pytest.mark.parametrize("manager", ["uv", "pip", "conda", "pixi"])
def test_the_ruff_lines_of_the_readme(template_dir, temp_dir, manager):
    """The code of a new project passes the check its README names, and the formatter leaves the assistant's files alone.

    A later ruff formats the Python inside Markdown, so ``ruff format .`` rewrote the skill.
    The settings were in pyproject.toml, which only a project made for uv keeps.
    """
    import tomli

    ruff = shutil.which("ruff", path=str(Path(sys.executable).parent)) or shutil.which("ruff")
    if ruff is None:
        pytest.skip("ruff is not installed")
    context = {**FULL_CONTEXT, "environment_manager": manager, "include_r_scripts": manager in ("conda", "pixi")}
    project = Path(generate_project(template_dir, temp_dir, context))
    checked = subprocess.run([ruff, "check", "--no-cache", "."], cwd=project, capture_output=True, text=True, encoding="utf-8")
    assert checked.returncode == 0, checked.stdout
    assert tomli.loads((project / "ruff.toml").read_text(encoding="utf-8"))["extend-exclude"] == [".claude"]


class TestOneSourceForTheSkill:
    """The template hands every new project a copy of ChartBook's skill."""

    @pytest.mark.parametrize("name", ["SKILL.md", "catalog_system.md", "manifest_files.md"])
    def test_the_templates_copy_is_the_packages(self, name):
        package = Path(__file__).parent.parent / "src" / "chartbook" / "skills" / name
        copy = PROJECT_TEMPLATE / ".claude" / "skills" / "chartbook" / name
        assert copy.read_text(encoding="utf-8") == package.read_text(encoding="utf-8"), (
            f"template/.../.claude/skills/chartbook/{name} differs from "
            f"src/chartbook/skills/{name}. Edit the one in src/, then copy it here."
        )

    @pytest.mark.parametrize("name", ["SKILL.md", "catalog_system.md", "manifest_files.md"])
    def test_so_is_this_repositorys_own_copy(self, name):
        root = Path(__file__).parent.parent
        package = root / "src" / "chartbook" / "skills" / name
        copy = root / ".claude" / "skills" / "chartbook" / name
        assert copy.read_text(encoding="utf-8") == package.read_text(encoding="utf-8"), (
            f".claude/skills/chartbook/{name} differs from src/chartbook/skills/{name}. "
            f"Edit the one in src/, then copy it here."
        )

    def test_a_rendered_project_gets_it_unchanged(self, template_dir, temp_dir):
        """The skill has braces in it, and must not be read as a template."""
        project_dir = Path(generate_project(template_dir, temp_dir, WITH_CHARTBOOK))
        package = Path(__file__).parent.parent / "src" / "chartbook" / "skills" / "SKILL.md"
        rendered = project_dir / ".claude" / "skills" / "chartbook" / "SKILL.md"
        assert rendered.read_text(encoding="utf-8") == package.read_text(encoding="utf-8")


class TestTheWorkflow:
    """The GitHub Actions workflow a project gets runs its tests, then `chartbook run --check`."""

    WORKFLOW = Path(".github") / "workflows" / "python_tests.yml"

    def _steps(self, project):
        import yaml

        return yaml.safe_load((project / self.WORKFLOW).read_text(encoding="utf-8"))["jobs"]["build"]["steps"]

    def test_it_is_copied_as_it_is(self, template_dir, temp_dir):
        """GitHub's `${{ … }}` is not cookiecutter's to render."""
        project = Path(generate_project(template_dir, temp_dir, {**WITH_CHARTBOOK, "include_github_actions": True}))
        rendered = (project / self.WORKFLOW).read_text(encoding="utf-8")
        assert rendered == (PROJECT_TEMPLATE / self.WORKFLOW).read_text(encoding="utf-8")
        assert "key: ${{ runner.os }}-venv-${{ steps.python.outputs.python-version }}-${{ hashFiles(" in rendered

    #: What setup-python is given: the project's .python-version where there is one, else 3.12
    PYTHON = {
        "python-version": "${{ hashFiles('.python-version') == '' && '3.12' || '' }}",
        "python-version-file": "${{ hashFiles('.python-version') != '' && '.python-version' || '' }}",
    }

    @pytest.mark.skipif(os.name == "nt" or shutil.which("bash") is None, reason="the workflow's steps are run by bash, on Linux")
    @pytest.mark.parametrize(
        "manager, python, installs",
        [
            ("pip", "3.12", "pip install -r requirements.txt"),
            ("uv", "3.12", "uv sync --python {interpreter}"),
            ("uv", "3.11", "uv sync --python {interpreter}"),
            ("conda", "3.12", "pip install -r requirements.txt"),
            ("pixi", "3.12", "pip install -r requirements.txt"),
        ],
    )
    def test_it_installs_a_project_made_for_any_environment_manager(self, template_dir, temp_dir, manager, python, installs):
        """Found by a reviewer: a project made for uv has no requirements.txt, and the install stopped there.

        And then that its Python was always 3.12, while the project asks for
        the one chosen when it was made, which uv went and downloaded.
        """
        import tomli
        from packaging.specifiers import SpecifierSet

        context = {**WITH_CHARTBOOK, "include_github_actions": True, "environment_manager": manager, "python_version": python}
        project = Path(generate_project(template_dir, temp_dir, context))
        steps = {step.get("name"): step for step in self._steps(project)}

        # The Python set up is the one the project names, which a project made for uv does
        assert steps["Set up Python"]["uses"] == "actions/setup-python@v5"
        assert steps["Set up Python"]["with"] == self.PYTHON
        named = project / ".python-version"
        assert named.is_file() == (manager == "uv")
        set_up = named.read_text(encoding="utf-8").strip() if named.is_file() else "3.12"
        if manager == "uv":
            assert set_up == python
            requires = tomli.loads((project / "pyproject.toml").read_text(encoding="utf-8"))["project"]["requires-python"]
            assert SpecifierSet(requires).contains(set_up)

        # Each command the step runs writes down what it was asked, and does nothing
        fake, ran = temp_dir / "bin", temp_dir / "ran.txt"
        fake.mkdir()
        for command in ("python", "pip", "uv"):
            (fake / command).write_text(
                f'#!/bin/sh\necho "{command} $*" >> "{ran}"\nmkdir -p .venv/bin && touch .venv/bin/activate\n', encoding="utf-8"
            )
            (fake / command).chmod(0o755)
        install = steps["Install Python environment"]
        # uv downloads no Python of its own: one outside .venv would be gone on the next cache hit
        assert install["env"] == {"UV_PYTHON_DOWNLOADS": "never"}
        interpreter = f"/opt/hostedtoolcache/Python/{set_up}.7/x64/bin/python"  # what setup-python says it set up
        script = install["run"].replace("${{ steps.python.outputs.python-path }}", interpreter)
        assert "${{" not in script
        subprocess.run(
            ["bash", "-e", "-c", script],
            cwd=project, check=True, env={**os.environ, **install["env"], "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}"},
        )
        assert ran.read_text(encoding="utf-8").splitlines()[-1] == installs.format(interpreter=interpreter)

        # The cache is of what it installs from, and of the Python set up
        cache = steps["Cache Python environment"]
        assert cache["uses"] == "actions/cache@v4"
        assert all(name in cache["with"]["key"] for name in ("requirements.txt", "pyproject.toml", "uv.lock", ".python-version"))
        assert cache["with"]["key"].startswith("${{ runner.os }}-venv-${{ steps.python.outputs.python-version }}-")

    def test_it_checks_the_manifest_in_the_environment_it_installs(self, template_dir, temp_dir):
        from click.testing import CliRunner

        from chartbook.cli import main

        project = Path(generate_project(template_dir, temp_dir, {**WITH_CHARTBOOK, "include_github_actions": True}))
        steps = self._steps(project)
        names = [step.get("name") for step in steps]
        (check,) = [step for step in steps if "chartbook" in step.get("run", "")]
        assert names.index(check["name"]) > names.index("Install Python environment")
        # The project's environment has the client; the command is a tool of its own (GitHub's runners have pipx)
        assert check["run"].splitlines() == ["pipx install chartbook-cli", "source .venv/bin/activate", "chartbook run --check"]
        # A project made without ChartBook has no manifest, and no chartbook installed
        assert check["if"] == "hashFiles('chartbook.toml') != ''"

        # What it runs passes on a project just made, with nothing built
        command = check["run"].splitlines()[-1].split()[1:]
        result = CliRunner().invoke(main, [*command, "--project-dir", str(project)])
        assert result.exit_code == 0, result.output

    def test_without_chartbook_there_is_no_manifest_to_check(self, template_dir, temp_dir):
        project = Path(generate_project(template_dir, temp_dir, {**MINIMAL_CONTEXT, "include_github_actions": True}))
        assert (project / self.WORKFLOW).is_file()
        assert not (project / "chartbook.toml").exists()
        assert "chartbook" not in (project / "requirements.txt").read_text(encoding="utf-8")


# A project with a ChartBook site and one notebook, and nothing that needs a
# network, a licence or LaTeX: what pressing Enter at every question makes
WITH_CHARTBOOK = {
    **MINIMAL_CONTEXT,
    "project_name": "Scaffold Test",
    "project_slug": "scaffold_test",
    "include_jupyter_notebooks": True,
    "include_chartbook": True,
}

NOTEBOOK = "01_example_notebook_interactive"


def _environment(path=None):
    """The environment a new user has: this Python's tools first on PATH."""
    path = path if path is not None else os.environ["PATH"]
    return {**os.environ, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{path}"}


def _chartbook(project, *args, path=None):
    """Run this environment's `chartbook` in a project, as a user would."""
    return subprocess.run(
        [str(Path(sys.executable).with_name("chartbook")), *args],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=600,
        env=_environment(path), encoding="utf-8", errors="replace"
    )


def _doit_lines(output):
    """The tasks doit ran (".  name") or found current ("-- name")."""
    return sorted(line.split()[-1] for line in output.splitlines() if line.startswith((".  ", "-- ")))


@pytest.mark.posix
class TestARenderedProjectBuilds:
    """A project made today builds with the ChartBook of today."""

    @pytest.fixture
    def project(self, template_dir, temp_dir):
        return Path(generate_project(template_dir, temp_dir, WITH_CHARTBOOK))

    def test_it_names_its_build_and_leaves_the_site_to_chartbook(self, project):
        from chartbook.manifest import load_manifest

        assert load_manifest(project)["scripts"] == {"build": "doit"}
        code = [line for line in (project / "dodo.py").read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")]
        # `chartbook build` renders the site after `doit`; doit rendering it
        # too was every build rendering it twice. And `chartbook build`
        # there would run this file again
        assert any("chartbook docs build -f" in line for line in code)

    def test_chartbook_docs_renders_it_before_anything_is_built(self, project):
        """The first thing the getting-started page has a new user run."""
        result = _chartbook(project, "docs", "build")
        assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
        assert "scaffold_test has built nothing it declares yet" in result.stderr
        assert f"\n  notebook: _output/{NOTEBOOK}.ipynb\n" in result.stderr
        assert "\n  chartbook run\n  chartbook docs build\n" in result.stderr
        assert (project / "docs" / "index.html").is_file()
        page = project / "docs" / "cb" / "notebooks" / "scaffold_test" / f"{NOTEBOOK}.html"
        assert "Not built yet" in page.read_text(encoding="utf-8")
        assert not (project / "_output" / f"{NOTEBOOK}.ipynb").exists()

    def test_chartbook_build_builds_it(self, project):
        """`chartbook build` runs its `doit`, and then renders its site."""
        result = _chartbook(project, "run")
        assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
        assert "scaffold_test: build" in result.stdout
        assert "Built scaffold_test." in result.stdout
        # The template's own build does not render the site, so nothing warned
        assert "was called from this pipeline's own build script" not in result.stderr
        # doit ran what a first project needs, once each: not the tests, and
        # not the site, which `chartbook build` renders after it
        assert _doit_lines(result.stdout + result.stderr) == ["chartbook_docs", "config", f"run_notebooks:{NOTEBOOK}.ipynb.py"]
        assert not (project / "_output" / "pytest_results.xml").exists()
        assert (project / "docs" / "index.html").is_file()
        assert (project / "docs" / "index.json").is_file()
        assert (project / "_output" / f"{NOTEBOOK}.ipynb").is_file()
        page = project / "docs" / "cb" / "notebooks" / "scaffold_test" / f"{NOTEBOOK}.html"
        assert "Not built yet" not in page.read_text(encoding="utf-8")

    def test_without_tex_the_latex_reports_are_skipped_and_the_rest_builds(self, template_dir, temp_dir):
        """With LaTeX chosen and no TeX installed, `doit` used to stop at `latexmk: command not found`."""
        for package in ["decouple", "matplotlib", "numpy", "pandas", "seaborn"]:
            pytest.importorskip(package)
        project = Path(generate_project(template_dir, temp_dir, {**MINIMAL_CONTEXT, "include_latex_reports": True}))
        no_tex = os.pathsep.join(
            folder for folder in os.environ["PATH"].split(os.pathsep) if not (Path(folder) / "latexmk").exists()
        )
        result = subprocess.run(
            [str(Path(sys.executable).with_name("doit"))],
            cwd=project,
            capture_output=True,
            text=True,
            timeout=600,
            env=_environment(no_tex), encoding="utf-8", errors="replace"
        )
        assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
        assert "latexmk was not found, so the reports in ./reports are not compiled" in result.stderr
        assert (project / "_output" / "example_plot.png").is_file()
        assert not (project / "reports" / "report_example.pdf").exists()

    def test_chartbook_check_has_one_thing_to_say_about_it(self, project):
        """A project with no git remote yet has no `repo_url`. Nothing else is wrong."""
        from click.testing import CliRunner

        from chartbook.cli import main

        result = CliRunner().invoke(
            main, ["run", "--check", "--project-dir", str(project)]
        )
        # With no [policy], a recommended field is a warning, not a failure
        assert result.exit_code == 0, result.output
        assert "1 recommended field is empty, which is no problem:\n  [project]   repo_url\n" in result.output, result.output


@pytest.mark.posix
class TestARunWithNothingChangedRunsNothing:
    """`chartbook_docs` said nothing of what it is made from, and every run built the site again."""

    def _ran(self, project):
        result = _chartbook(project, "run")
        assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
        return [line.split()[-1] for line in result.stdout.splitlines() if line.startswith(".  ")]

    def test_the_site_is_built_again_after_a_change_and_only_then(self, template_dir, temp_dir):
        project = Path(generate_project(template_dir, temp_dir, {**MINIMAL_CONTEXT, "include_chartbook": True}))
        manifest = project / "chartbook.toml"
        manifest.write_text(
            manifest.read_text(encoding="utf-8").replace("[dataframes]", '[dataframes]\n\n[dataframes.rides]\nname = "Rides"\npath = "_data/rides.csv"\n', 1),
            encoding="utf-8", newline="\n",
        )
        (project / "_data").mkdir(exist_ok=True)
        (project / "_data" / "rides.csv").write_text("month,rides\n1,10\n", encoding="utf-8", newline="\n")
        assert "chartbook_docs" in self._ran(project)
        assert (project / "chartbook.lock").is_file()  # written after the site was built: no change to it
        typed = subprocess.run(
            [str(Path(sys.executable).with_name("doit"))], cwd=project, capture_output=True, text=True, timeout=600, env=_environment(), encoding="utf-8", errors="replace",
        )
        assert typed.returncode == 0 and "-- chartbook_docs" in typed.stdout, typed.stdout
        assert not [line for line in typed.stdout.splitlines() if line.startswith(".  ")], typed.stdout  # nor to what `doit` has to do
        assert self._ran(project) == []
        (project / "notes").mkdir()
        for name, text in {
            "chartbook.toml": manifest.read_text(encoding="utf-8") + "\n# a word\n", "docs_src/site/new.md": "# New\n", "notes/one.md": "# One\n",
            "_data/rides.csv": "month,rides\n1,10\n2,12\n", "_output/picture.html": "<p>A picture</p>\n",
        }.items():
            (project / name).write_text(text, encoding="utf-8", newline="\n")
            assert self._ran(project) == ["chartbook_docs"], name
        assert self._ran(project) == []
        (project / "docs" / "index.html").unlink()
        assert self._ran(project) == ["chartbook_docs"]

    variants = pytest.mark.parametrize("context", [
        WITH_CHARTBOOK, FULL_CONTEXT, {**MINIMAL_CONTEXT, "include_latex_reports": True}, {**FULL_CONTEXT, "include_fred": False},
    ], ids=["with_chartbook", "full", "latex", "full_without_fred"])

    @variants
    def test_every_task_lists_the_scripts_it_runs_what_they_import_and_the_data_they_read(self, template_dir, temp_dir, context):
        """A change to one of them makes the task run again: `summary_stats` ran a script it did not list, and new data of FRED made no new plot."""
        project = Path(generate_project(template_dir, temp_dir, context))
        (project / "listed.py").write_text(
            "import json, runpy\n"
            "for name, creator in runpy.run_path('dodo.py').items():\n"
            "    if name.startswith('task_'):\n"
            "        found = creator()\n"
            "        for task in [found] if isinstance(found, dict) else found:\n"
            "            print('TASK', json.dumps([name + ':' + task.get('name', ''), [str(one) for one in task['actions'] if isinstance(one, str)], [str(one) for one in task.get('file_dep', ())], [str(one) for one in task.get('targets', ())]]))\n",
            encoding="utf-8", newline="\n",
        )
        result = subprocess.run(
            [sys.executable, "listed.py"], cwd=project, capture_output=True, text=True, timeout=600, env=_environment(), encoding="utf-8", errors="replace",
        )
        assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
        sources = {file.name: file.read_text(encoding="utf-8") for file in (project / "src").iterdir() if file.is_file()}

        def with_imports(name, found):
            if name not in found:
                found.add(name)
                for one in re.findall(r"^(?:import|from) (\w+)", sources[name], re.MULTILINE) if name.endswith(".py") else ():
                    if f"{one}.py" in sources:
                        with_imports(f"{one}.py", found)
            return found

        missing, ran, read = {}, set(), set()
        for task, actions, file_dep, targets in (json.loads(line[5:]) for line in result.stdout.splitlines() if line.startswith("TASK ")):
            needed = set()
            for script in re.findall(r"src/([\w.]+\.(?:py|r|Rmd|do))\b", " ".join(actions)):
                with_imports(script, needed)
            ran |= needed
            # A data file that one of them names, outside a comment, is read by the task or made by it
            data = {name for script in needed for line in sources[script].splitlines() for name in re.findall(r"([\w-]+\.parquet)\b", line.split("#")[0])}
            read |= data
            lacks = (needed | data) - {Path(one).name for one in (*file_dep, *targets)}
            if lacks:
                missing[task] = sorted(lacks)
        assert not missing
        assert "settings.py" in ran and ("fred.parquet" in read or not (project / "src" / "pull_fred.py").is_file())

    @variants
    @pytest.mark.parametrize("latexmk", [True, False], ids=["tex", "no_tex"])
    def test_no_task_of_any_variant_runs_a_second_time(self, template_dir, temp_dir, context, latexmk):
        """Each task for itself, with what its actions would make put there in their place."""
        project = Path(generate_project(template_dir, temp_dir, context))
        (project / "twice.py").write_text(
            "import shutil\n"
            f"shutil.which = lambda name, *args, **kwargs: {'name' if latexmk else None!r}\n"
            "import sys\nfrom pathlib import Path\n"
            "sys.argv = ['doit']\n"
            "import runpy\nfrom doit.cmd_base import ModuleTaskLoader\nfrom doit.doit_cmd import DoitMain\n"
            "def made(task):\n"
            "    if all(map(callable, task['actions'])):\n"
            "        return task\n"  # it runs as it is: what is said where there is no TeX
            "    def make():\n"
            "        for target in map(Path, task.get('targets', ())):\n"
            "            if target.suffix:\n"
            "                target.parent.mkdir(parents=True, exist_ok=True)\n"
            "                target.write_text('made', encoding='utf-8')\n"
            "            else:\n"
            "                target.mkdir(parents=True, exist_ok=True)\n"
            "    return {**task, 'actions': [make]}\n"
            "def in_its_place(creator):\n"
            "    def task():\n"
            "        found = creator()\n"
            "        return made(found) if isinstance(found, dict) else (made(one) for one in found)\n"
            "    return task\n"
            "names = runpy.run_path('dodo.py')\n"
            "tasks = {name: in_its_place(value) if name.startswith('task_') else value for name, value in names.items()}\n"
            "for _ in range(2):\n"
            "    print('RUN', flush=True)\n"
            "    assert DoitMain(ModuleTaskLoader(tasks)).run([]) == 0\n",
            encoding="utf-8", newline="\n",
        )
        result = subprocess.run(
            [sys.executable, "twice.py"], cwd=project, capture_output=True, text=True, timeout=600, env=_environment(), encoding="utf-8", errors="replace",
        )
        assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
        _, first, second = result.stdout.split("RUN\n")
        assert ".  config" in first and "-- config" in second
        assert not [line for line in second.splitlines() if line.startswith(".  ")], second


@pytest.mark.parametrize("context", [WITH_CHARTBOOK, FULL_CONTEXT], ids=["with_chartbook", "full"])
def test_doit_alone_runs_every_task_but_the_tests(template_dir, temp_dir, context):
    """The tests are their own task, `doit run_pytest`; a build used to run them every time."""
    project = Path(generate_project(template_dir, temp_dir, context))
    listed = subprocess.run(["doit", "list"], cwd=project, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert listed.returncode == 0, listed.stderr
    tasks = {line.split()[0] for line in listed.stdout.splitlines() if line.strip()}
    assert "run_pytest" in tasks
    loaded = subprocess.run(
        [sys.executable, "-c", "import json, runpy; print(json.dumps(runpy.run_path('dodo.py')['DOIT_CONFIG']['default_tasks']))"],
        cwd=project,
        capture_output=True,
        text=True, encoding="utf-8", errors="replace"
    )
    assert loaded.returncode == 0, loaded.stderr
    assert sorted(json.loads(loaded.stdout)) == sorted(tasks - {"run_pytest"})


def test_default_tasks_are_only_tasks_and_say_why_they_come_last(template_dir, temp_dir):
    """The default tasks are what doit takes for tasks: functions named `task_…`, but `task_params`.

    Anything else named `task_…` (a value, doit's own `task_params`
    decorator imported as its documentation shows, a partial) listed as a
    default task stopped every plain `doit` with "Invalid parameter"; a task
    imported from a helper module, which doit runs, was left out. And the
    list is made when the file is read, so a task added after it is not
    run: the block says so.
    """
    project = Path(generate_project(template_dir, temp_dir, WITH_CHARTBOOK))
    (project / "src" / "more_tasks.py").write_text('def task_lint():\n    return {"actions": ["true"]}\n', encoding="utf-8", newline="\n")
    dodo = project / "dodo.py"
    text = dodo.read_text(encoding="utf-8")
    block = text.index("## `doit` on its own")
    assert "must stay the last thing in the file" in text[block:]
    others = (
        "import functools\n"
        "from doit import task_params\n"
        "from more_tasks import task_lint\n"
        'task_owner = "the data team"\n'
        'task_later = functools.partial(print, "later")\n'
        # doit also takes a bound method named task_..., and anything with create_doit_tasks
        "class _Checks:\n"
        "    def task_style(self):\n"
        '        return {"actions": ["true"]}\n'
        "task_style = _Checks().task_style\n"
        "class _Report:\n"
        "    def create_doit_tasks(self):\n"
        '        return {"actions": ["true"]}\n'
        "report = _Report()\n"
        # The class has create_doit_tasks too, which doit would call unbound
        "del _Report\n\n\n"
    )
    dodo.write_text(text[:block] + others + text[block:], encoding="utf-8", newline="\n")
    listed = subprocess.run(["doit", "list"], cwd=project, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert listed.returncode == 0, listed.stderr
    tasks = {line.split()[0] for line in listed.stdout.splitlines() if line.strip()}
    loaded = subprocess.run(
        [sys.executable, "-c", "import json, runpy; print(json.dumps(runpy.run_path('dodo.py')['DOIT_CONFIG']['default_tasks']))"],
        cwd=project,
        capture_output=True,
        text=True, encoding="utf-8", errors="replace"
    )
    assert loaded.returncode == 0, loaded.stderr
    defaults = set(json.loads(loaded.stdout))
    assert defaults <= tasks, sorted(defaults - tasks)
    assert {"lint", "style", "report"} <= tasks
    assert defaults == tasks - {"run_pytest"}


class TestTheQuestions:
    """What `chartbook init` asks, and what an answer left at its default makes."""

    def test_pressing_enter_at_every_question_makes_a_site_without_latex(self, template_dir, temp_dir, monkeypatch):
        from click.testing import CliRunner

        from chartbook.cli import main

        project = Path(generate_project(template_dir, temp_dir, {}))
        # LaTeX needs TeX, which a new user may not have
        assert not (project / "reports").exists()
        assert (project / "chartbook.toml").is_file()
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build"])
        assert result.exit_code == 0, result.output
        assert (project / "docs" / "index.html").is_file()

    def test_every_question_says_what_it_asks(self, template_dir):
        questions = json.loads((template_dir / "cookiecutter.json").read_text(encoding="utf-8"))
        prompts = questions["__prompts__"]
        asked = [name for name in questions if not name.startswith("_")]
        assert sorted(prompts) == sorted(asked)
        # A user typed a project name here when it was asked as `project_slug`
        assert "Folder name" in prompts["project_slug"]
        assert "Enter" in prompts["project_slug"]
        assert "TeX" in prompts["include_latex_reports"]

    def test_a_name_typed_for_the_folder_name_says_what_to_do(self, template_dir, temp_dir, capfd):
        context = {**MINIMAL_CONTEXT, "project_name": "Rates Study", "project_slug": "Rates Study"}
        with pytest.raises(Exception, match="Hook script failed"):
            generate_project(template_dir, temp_dir, context)
        said = capfd.readouterr().out
        assert "'Rates Study' cannot be the project's folder name" in said
        assert "press Enter at the second question to take 'rates_study'" in said
        assert not any(temp_dir.iterdir())

    def test_next_steps_name_the_chartbook_commands(self, template_dir, temp_dir, capfd):
        generate_project(template_dir, temp_dir, WITH_CHARTBOOK)
        said = capfd.readouterr().out
        steps = said[said.index("To begin:"):]
        for command in ("chartbook docs build", "chartbook run", "chartbook docs open", "chartbook run --check"):
            assert f"  {command}" in steps
        # In the order to type them: a site built before the project is has nothing in it
        typed = [line.strip() for line in steps.splitlines() if line.startswith("  ")]
        assert typed[-5:] == ["pip install -r requirements.txt", "chartbook run", "chartbook docs open", "chartbook run --check", "chartbook docs build"]

    def test_with_uv_every_next_step_is_typed_with_uv_run(self, template_dir, temp_dir, capfd):
        generate_project(template_dir, temp_dir, {**WITH_CHARTBOOK, "environment_manager": "uv"})
        steps = capfd.readouterr().out.split("To begin:")[1]
        typed = [line.strip() for line in steps.splitlines() if line.startswith("  ") and "chartbook" in line and not line.strip().startswith("cd ")]
        assert len(typed) == 4 and all(line.startswith("uv run chartbook ") for line in typed)

    def test_with_uv_the_readme_uses_uv_run_without_redundant_sync(self, template_dir, temp_dir):
        """`uv run` creates and syncs .venv automatically, so Quick Start does not require `uv sync`."""
        project = Path(generate_project(template_dir, temp_dir, {**WITH_CHARTBOOK, "environment_manager": "uv"}))
        readme = (project / "README.md").read_text(encoding="utf-8")
        quick_start = readme[readme.index("## Quick Start"):readme.index("And that's it!")]
        assert "uv run chartbook run" in quick_start
        assert "uv sync" not in quick_start

    def test_without_chartbook_the_next_step_is_doit(self, template_dir, temp_dir, capfd):
        generate_project(template_dir, temp_dir, MINIMAL_CONTEXT)
        steps = capfd.readouterr().out.split("To begin:")[1]
        assert "  doit" in steps
        assert "chartbook" not in steps

    @pytest.mark.parametrize("manager", ["pip", "uv", "conda", "pixi"])
    def test_the_floor_is_the_templates_version(self, temp_dir, manager, capfd):
        """`render` used to put ChartBook's version over the template's: cruft, which does not carry a
        private variable forward, then took the template's at `cruft update`, and the two disagreed.
        """
        from chartbook import scaffold

        answers = {**WITH_CHARTBOOK, "environment_manager": manager, "_chartbook_version": "9.8.7"}
        project = scaffold.render(temp_dir, no_input=True, answers=answers).project_dir
        floors = {
            "pip": [("requirements.txt", "chartbook>=9.8.7")],
            "conda": [("requirements.txt", "chartbook>=9.8.7"), ("environment.yml", "- chartbook>=9.8.7")],
            "uv": [("pyproject.toml", '"chartbook>=9.8.7"')],
            "pixi": [("pixi.toml", 'chartbook = ">=9.8.7"')],
        }[manager]
        for name, floor in floors:
            assert floor in (project / name).read_text(encoding="utf-8"), name

    def test_the_template_is_of_the_version_of_the_chartbook_it_comes_with(self, template_dir):
        """So the floor is the rendering ChartBook's, and `cruft update` moves it to the template's: a
        release bumps both. Between releases main is a development version (`0.6.1.dev0`), which is on
        no index: the template then asks for the last release, so that a project made from main, or
        moved to it by `cruft update`, can be installed."""
        from chartbook.__about__ import __version__

        questions = json.loads((template_dir / "cookiecutter.json").read_text(encoding="utf-8"))
        assert _floor_of(questions["_chartbook_version"], __version__)

    @pytest.mark.parametrize("manager", ["pip", "uv", "conda", "pixi"])
    def test_it_asks_for_the_chartbook_that_renders_it(self, template_dir, temp_dir, manager):
        """The project asks for the ChartBook that rendered it, or later: the template's version is its.

        `chartbook>=0.1.0` let in versions older than the newest release,
        and a fixed floor goes out of date with each one. And no file may
        keep out the Polars the tool needs, or an environment with both does
        not resolve.
        """
        import chartbook
        import tomli
        from packaging.requirements import Requirement
        from packaging.specifiers import SpecifierSet
        from packaging.version import Version

        from chartbook import scaffold

        answers = {**WITH_CHARTBOOK, "environment_manager": manager}
        project = scaffold.render(temp_dir, no_input=True, answers=answers).project_dir
        found = {}  # file -> {package: specifier}

        def keep(where, line):
            line = line.strip().lstrip("-").strip()
            if re.match(r"^(chartbook|polars)\b", line):
                requirement = Requirement(line)
                found.setdefault(where, {})[requirement.name] = requirement.specifier

        for name in ("requirements.txt", "environment.yml"):
            if (project / name).exists():
                for line in (project / name).read_text(encoding="utf-8").splitlines():
                    keep(name, line)
        if (project / "pyproject.toml").exists():
            for line in tomli.loads((project / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]:
                keep("pyproject.toml", line)
        if (project / "pixi.toml").exists():
            pixi = tomli.loads((project / "pixi.toml").read_text(encoding="utf-8"))
            found["pixi.toml"] = {
                "chartbook": SpecifierSet(pixi["pypi-dependencies"]["chartbook"]),
                "polars": SpecifierSet(pixi["dependencies"]["polars"]),
            }
        assert found

        # The tool's, which is the higher: the project may have chartbook-cli, or chartbook[sql], in its environment
        tool = Path(__file__).parent.parent / "packages" / "chartbook-cli" / "pyproject.toml"
        ours = tomli.loads(tool.read_text(encoding="utf-8"))["project"]
        polars_floor = next(
            Version(spec.version)
            for spec in next(Requirement(d) for d in ours["dependencies"] if d.startswith("polars")).specifier
            if spec.operator == ">="
        )
        for where, specifiers in found.items():
            if "chartbook" in specifiers:
                (spec,) = specifiers["chartbook"]
                assert spec.operator == ">=" and _floor_of(spec.version, chartbook.__version__), where
            if "polars" in specifiers:
                assert specifiers["polars"].contains(polars_floor), f"{where}: polars{specifiers['polars']}"


def _floor_of(floor: str, version: str) -> bool:
    """Whether *floor* is what a template that comes with ChartBook *version* asks for.

    A release asks for itself; a development version for an earlier release.
    """
    from packaging.version import Version

    asked, this = Version(floor), Version(version)
    if this.is_devrelease:
        return not asked.is_prerelease and asked < this
    return asked == this


@pytest.mark.parametrize("manager, name", [("pip", "requirements.txt"), ("uv", "pyproject.toml"), ("conda", "environment.yml"), ("pixi", "pixi.toml")])
def test_what_the_scripts_import_through_another_package_is_listed(template_dir, temp_dir, manager, name):
    """pandas' to_latex() imports jinja2, and pandas-datareader six; neither is brought by what does, and notebooks hid the first."""
    context = {**MINIMAL_CONTEXT, "environment_manager": manager, "include_latex_reports": True, "include_fred": True}
    listed = (Path(generate_project(template_dir, temp_dir, context)) / name).read_text(encoding="utf-8")
    for package in ("jinja2", "six"):
        assert re.search(rf'^[\s"-]*{package}\b', listed, re.MULTILINE), f"{package} is not in {name}"


@pytest.mark.parametrize("fred", [True, False])
def test_the_r_example_loads_only_what_the_environment_has(template_dir, temp_dir, fred):
    """dotenv is on no conda channel, and no example needs it."""
    context = {**MINIMAL_CONTEXT, "environment_manager": "pixi", "include_r_scripts": True, "include_fred": fred}
    project = Path(generate_project(template_dir, temp_dir, context))
    listed = (project / "pixi.toml").read_text(encoding="utf-8")
    scripts = [*(project / "src").glob("*.r"), *(project / "src").glob("*.Rmd")]
    assert len(scripts) == 2
    for script in scripts:
        for package in re.findall(r"^library\((\w+)\)", script.read_text(encoding="utf-8"), re.MULTILINE):
            assert f"r-{package} = " in listed or package == "fs", f"{script.name} loads {package}"  # fs comes with tidyverse
    assert "rmarkdown" in listed and "install_r_packages" not in (project / "dodo.py").read_text(encoding="utf-8")
