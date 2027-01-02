# Configuration file for the Sphinx documentation builder.
#
# For the full list of built-in configuration values, see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

import sys
from pathlib import Path

# Add the src directory to sys.path for autodoc2
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

# -- Project information -----------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#project-information

project = "chartbook"
copyright = "2026, Jeremiah Bejarano"
author = "Jeremiah Bejarano"
from chartbook import __version__  # noqa: E402

release = __version__

# -- General configuration ---------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#general-configuration

extensions = [
    "myst_nb",
    "autodoc2",
    "sphinx.ext.intersphinx",
    "sphinx.ext.napoleon",
    "sphinx_design",
    "sphinx_click",
    "sphinx_reredirects",
    "sphinx_copybutton",
    "sphinx.ext.viewcode",
    "sphinx.ext.githubpages",
    "sphinx.ext.extlinks",
]

# The design notes live in the repository, not on the site: {design}`trust` links
# docs_src/design/trust.md on GitHub
extlinks = {
    "design": ("https://github.com/backofficedev/chartbook/blob/main/docs_src/design/%s.md", "%s"),
}

# autodoc2 configuration
autodoc2_packages = [
    "../src/chartbook",
]

# Use MyST for docstrings
autodoc2_render_plugin = "myst"
# These modules write reStructuredText (:func:`...`, :param x:); the others are read as MyST
autodoc2_docstring_parser_regexes = [
    (r"chartbook\.(data|assets|files|claims|tables)(\..*)?", "rst"),
]
autodoc2_hidden_objects = ["dunder", "private", "inherited"]
autodoc2_skip_module_regexes = [r"chartbook\.backends\.databricks"]  # Untested; coming soon
autodoc2_sort_names = True
autodoc2_class_doc_style = "both"  # Include both class and __init__ docstrings

# Suppress specific warnings
suppress_warnings = [
    "autodoc2.dup_item",  # Suppress duplicate item warnings (e.g., settings.defaults intentional redefinition)
]

# The copy button takes what is typed: of a block that shows a command and what it prints, the
# lines after "$ ", without it. A block with no "$ " is copied whole.
copybutton_prompt_text = r"\$ "
copybutton_prompt_is_regexp = True
copybutton_only_copy_prompt_lines = True
copybutton_copy_empty_lines = False

# MyST configuration
myst_heading_anchors = 3
myst_enable_extensions = [
    "amsmath",
    "colon_fence",
    "deflist",
    "dollarmath",
    "fieldlist",
    "html_admonition",
    "html_image",
    "linkify",
    "replacements",
    "smartquotes",
    "strikethrough",
    "substitution",
    "tasklist",
]

# An address with its https:// is made a link, and the name of a file is not: dodo.py and plotly.py end as sites do
myst_linkify_fuzzy_links = False

# MyST-NB configuration
nb_execution_mode = "off"
nb_execution_timeout = 300
nb_output_stderr = "show"

# Intersphinx configuration
intersphinx_mapping = {
    "python": ("https://docs.python.org/3/", None),
    "pandas": ("https://pandas.pydata.org/docs/", None),
    "plotly": ("https://plotly.com/python-api-reference/", None),
}

templates_path = ["_templates"]
exclude_patterns = [
    "_build",
    "Thumbs.db",
    ".DS_Store",
    "**.ipynb_checkpoints",
    # In the repository, linked with {design}`name`
    "design",
    # Files the pages include and the scripts build, not pages
    "_examples",
    "_screenshots",
    "_diagrams",
    "apidocs/index.rst",
    "apidocs/chartbook/chartbook.md",
    "apidocs/chartbook/chartbook.__about__.md",
    "apidocs/chartbook/chartbook.build_markdown.md",
    "apidocs/chartbook/chartbook.create_data_glimpses.md",
    # One of its values is a <script>, which a browser would run in place of the rest of the page
    "apidocs/chartbook/chartbook.framepolicy.md",
    "apidocs/chartbook/chartbook.orgvars.md",
    "apidocs/chartbook/chartbook.plotting.md",  # removed in 0.8.0: importing it says so
    "apidocs/chartbook/chartbook.publish.md",
    "apidocs/chartbook/chartbook.scripts.md",
    "apidocs/chartbook/chartbook.settings.md",
    "apidocs/chartbook/chartbook.utils.md",
    # Untested; coming soon
    "reference/databricks.md",
]

# Date format
today_fmt = "%B %d, %Y"

# -- Options for HTML output -------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#options-for-html-output

import importlib.util

if importlib.util.find_spec("sphinx_clarity_theme") is not None:
    html_theme = "sphinx_clarity_theme"
    html_theme_options = {
        "header_title": False,
        "logo_dark": "_static/logo-dark.png",
        "header_menu": [
            {"content": "Quickstart", "url": "getting-started"},
            {"content": "AI Agents", "url": "guide/agents"},
            {"content": "CLI", "url": "reference/cli"},
            {
                "content": "GitHub",
                "url": "https://github.com/backofficedev/chartbook",
                "as": "button",
                "tooltip": "View ChartBook on GitHub",
            },
        ],
        "edit_page_label": "Edit on GitHub",
        "edit_page_url": "https://github.com/backofficedev/chartbook/edit/main/docs_src/$FILENAME$",
    }
    # Custom CSS (minimal additions on top of Clarity's native Tailwind/DaisyUI defaults)
    html_css_files = [
        "custom.css",
    ]
else:
    # sphinx-clarity-theme requires Python >= 3.11; fall back to sphinx_book_theme on 3.10.
    html_theme = "sphinx_book_theme"
    html_theme_options = {}
    html_css_files = []

html_static_path = ["_static"]

# What a link to these pages shows on Slack, X or LinkedIn (_templates/layout.html)
html_context = {
    "social_card": "https://backofficedev.github.io/chartbook/_static/social-card.png",
    "social_description": (
        "Package management for data science projects. Lock the versions, trace the lineage and "
        "catalog every dataset, chart and model, for you and your coding agents."
    ),
}

html_title = "ChartBook Documentation"
html_logo = "_static/logo-light.png"

# Redirects for pages moved or merged in the 0.7.0 docs redesign
redirects = {
    "guide/documenting-a-pipeline": "convert-a-project.html",
    "guide/reading-and-writing-data": "convert-a-project.html",
    "guide/claims": "numbers-in-a-paper.html",
    "guide/tables": "a-whole-paper.html",
    "guide/reviews": "audit-a-result.html",
    "guide/how-the-build-works": "../reference/sites.html",
    "guide/plotting": "../reference/configuration.html#charts-chart-definitions",
    "reference/plotting": "configuration.html#charts-chart-definitions",
    "guide/plotting-backends": "../reference/configuration.html#charts-chart-definitions",
    "guide/gallery": "../reference/configuration.html#charts-chart-definitions",
    "guide/reading-a-warehouse": "../roadmap.html",
    "guide/vocabulary": "../reference/vocabulary.html",
    "examples": "tutorials/explore-a-catalog.html",
    "upgrading-to-0.9.0": "upgrading.html#upgrading-to-0-9-0",
    "upgrading-to-0.8.0": "upgrading.html#upgrading-to-0-8-0",
    "upgrading-to-0.7.0": "upgrading.html#upgrading-to-0-7-0",
}
html_favicon = "_static/logo.png"


def _publish_index_schemas(app, exception):
    """Publish the index's JSON Schemas with the docs, where each "$id" says."""
    if exception is not None or app.builder.format != "html":
        return
    import shutil
    from pathlib import Path

    import chartbook.index

    shutil.copytree(
        chartbook.index.SCHEMAS_DIR,
        Path(app.outdir) / "schemas" / "chartbook",
        dirs_exist_ok=True,
    )


def setup(app):
    app.connect("build-finished", _publish_index_schemas)
