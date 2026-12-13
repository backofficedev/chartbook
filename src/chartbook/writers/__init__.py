"""Writers: each turns the index into pages for one site tool.

A writer reads the index and the files the index names, write-ups, data
files and chart files, at the paths the index gives, and nothing else: no
manifest, no folder walk, no git (``docs_src/design/writer.md``). The
Sphinx writer came first and replaced the page generator; the MkDocs
writer is a subclass of it, with a theme folder of its own. ``[project]
writer`` in a manifest names which one builds a site, and
:func:`writer_class` finds it.
"""


#: The assistant file's name, at a site's root beside ``index.json``, after
#: the llms.txt convention (https://llmstxt.org): what is in the site and
#: where, for a command-line agent. Every writer writes one.
ASSISTANT_FILE = "llms.txt"

#: The pages a pipeline's site has directly under ``cb/`` that are the site's
#: own, with either site tool: the list of its charts. A note's page is
#: ``cb/<its name>.md`` too, so a note of one of these names would be
#: written over; the manifest's check refuses one (:func:`note_names_taken`).
PIPELINE_SITE_PAGES = ("cb/charts.md",)

#: Page names under ``cb/`` held back for the site's own hubs even before a
#: writer renders one (the tables hub), so a note never takes the name.
RESERVED_PAGE_NAMES = ("tables",)


def note_names_taken() -> tuple:
    """The names a note cannot have, since its page would be one of the site's own (:data:`PIPELINE_SITE_PAGES`, :data:`RESERVED_PAGE_NAMES`)."""
    own = {page.removeprefix("cb/").removesuffix(".md") for page in PIPELINE_SITE_PAGES}
    return tuple(sorted(own | set(RESERVED_PAGE_NAMES)))


def writer_class(name: str):
    """The writer class for a site tool named in ``[site] writer`` (:func:`chartbook.config.get_site_look`).

    :raises ValueError: If no writer has that name.
    """
    if name == "sphinx":
        from chartbook.writers.sphinx import SphinxWriter

        return SphinxWriter
    if name == "mkdocs":
        from chartbook.writers.mkdocs import MkDocsWriter

        return MkDocsWriter
    if name == "react":
        from chartbook.writers.react import ReactWriter

        return ReactWriter
    raise ValueError(f"No writer is named {name!r}; the writers are: sphinx, mkdocs, react.")
