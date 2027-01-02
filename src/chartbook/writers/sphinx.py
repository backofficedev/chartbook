"""The Sphinx writer: pages for Sphinx, from the index and the files it names.

The slices so far are the dataframe, chart, model, files and pipeline pages. Each
renders today's templates with a context built from the record, its
pipeline's record, the records of its inputs or assets and the files the
records name, and writes the same page the generator writes, which a
golden test holds it to. The "manifests" the templates read are made here
from the records; the templates are unchanged until the generator is gone,
so that the two can be compared.
"""

from __future__ import annotations

import html
import importlib.resources
import os
import posixpath
import re
import string
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional
from urllib.parse import quote

import jinja2
import polars as pl

from chartbook import _say
from chartbook.errors import ChartBookError
from chartbook.provenance import panel, reverse
from chartbook.snapshot import let_through_said
from chartbook.utils import get_dataframe_glimpse
from chartbook.writers import ASSISTANT_FILE

#: The tool's extra that brings Sphinx, its themes and extensions.
EXTRA = "sphinx"

#: Python modules imported by the Sphinx writer's generated ``conf.py``.
REQUIRED_MODULES = (
    "sphinx",
    "myst_nb",
    "ablog",
    "sphinx_book_theme",
    "pydata_sphinx_theme",
    "sphinx_design",
    "sphinx_copybutton",
    "sphinx_external_toc",
)


def is_installed() -> bool:
    """Whether Sphinx and the themes and extensions the writer's configuration names are installed."""
    import importlib.util
    import sys

    for name in REQUIRED_MODULES:
        if name in sys.modules and sys.modules[name] is None:
            return False
        try:
            if importlib.util.find_spec(name) is None:
                return False
        except (ValueError, ModuleNotFoundError):
            return False
    return True

#: What a version's dataframe page shows where the first rows would be, when its snapshot's index recorded none.
NO_GLIMPSE_RECORDED = (
    "The first rows were not recorded when this snapshot was made (a snapshot made by ChartBook 0.4 or earlier). "
    "A version's page shows its data from the snapshot's index, and the data is not laid out for it."
)

#: The sections of a dataframe page, as the generator orders them.
_DATAFRAME_PAGE = (
    """# Dataframe: `{{pipeline_id}}:{{dataframe_id}}`{% if name %} - {{name | heading}}{% endif %}\n\n"""
    """{% include "freshness.md" %}\n\n"""
    """{{ write_up }}"""
    """\n\n
## DataFrame Glimpse
{% if glimpse_note %}
{{glimpse_note}}
{% else %}
{{glimpse_fence}}text
{{dataframe_glimpse}}
{{glimpse_fence}}
{% endif %}{% if parts %}
## Parts

{{ parts.summary }}

| File | Size | Rows |{% for key in parts.partition_keys %} {{key}} |{% endfor %}
|------|------|------|{% for key in parts.partition_keys %}------|{% endfor %}
{% for part in parts.rows %}| {{part.path | literal}} | {{part.size}} | {{part.rows}} |{% for value in part.partition_values %} {{value | literal}} |{% endfor %}
{% endfor %}{% if parts.more %}
And {{parts.more}} more: `assets.files("{{dataframe_id}}")` gives every file.
{% endif %}
{% endif %}

{% include "provenance.md" %}

## Dataframe Manifest

{% include "dataframe_manifest.md" %}

## Pipeline Manifest

{% include "pipeline_manifest.md" %}

"""
)

#: The sections of a chart page, as the generator orders them: the entry's
#: top (front matter, title, freshness, the chart itself), the write-up,
#: the provenance panel, then the specs and the two manifests.
_CHART_PAGE = (
    """{% include "chart_entry_top.md" %}\n\n\n\n"""
    """{{ write_up }}"""
    """\n\n\n{% include "provenance.md" %}\n\n{% include "chart_entry_bottom.md" %}\n"""
)

#: The sections of a model page: title and freshness, the write-up, then the
#: scores, versions, what it was trained on, files, panel and manifests.
_MODEL_PAGE_HEAD = """# Model: `{{pipeline_id}}:model/{{model_id}}` - {{model_name | heading}}

{% include "freshness.md" %}

"""

_MODEL_PAGE_TAIL = """

{% if metrics %}
## Scores

| Metric | Value |
|--------|-------|
{% for name, value in metrics.items() %}| {{name | literal}} | {{value}} |
{% endfor %}
{% endif %}

{% if versions %}
## Versions

A version is made by a snapshot. Its name is the start of the model's content hash:
`chartbook path model/{{model_id}}@<version>` gives its path.

| Version | Made | Commit | Labels |{% for name in version_metrics %} {{name | literal}} |{% endfor %}
|---------|------|--------|--------|{% for name in version_metrics %}------|{% endfor %}
{% for version in versions %}| `{{version.name}}` | {{version.made}} | `{{version.commit}}` | {{version.labels}} |{% for name in version_metrics %} {{version.metrics.get(name, "")}} |{% endfor %}
{% endfor %}
{% endif %}

## Trained On

{% if trained_on %}
{% for dataframe in trained_on %}
- {% if dataframe.html_link %}<a href="{{dataframe.html_link}}">`{{dataframe.label}}`</a>{% elif dataframe.link %}[{{dataframe.label}}]({{dataframe.link}}){% else %}`{{dataframe.label}}`{% endif %}{% if dataframe.name %} - {{dataframe.name}}{% endif %}{% if dataframe.note %} ({{dataframe.note}}){% endif %}

{% endfor %}
{% else %}
- Not declared
{% endif %}
{% if staleness %}

**Out of date.** This file is version `{{staleness.version}}`, trained on inputs that have since moved:

{% for input in staleness.stale %}
- `{{input}}`: trained with `{{staleness.trained_with[input][:19]}}…`, now `{{staleness.now[input][:19]}}…`
{% endfor %}

`chartbook run` retrains it. One with `keep = true` is left as it is: delete its file and run `chartbook run --remake`.
{% endif %}

{% if model_files %}
## Files

| File | Size |
|------|------|
{% for file in model_files %}| {{file.path | literal}} | {{file.size}} |
{% endfor %}
{% endif %}

{% include "provenance.md" %}

## Model Manifest

{% include "model_manifest.md" %}

## Pipeline Manifest

{% include "pipeline_manifest.md" %}

"""


#: The sections of a files asset's page: title and freshness, the write-up,
#: then its files, a preview, how to read it, the panel and the manifests.
_FILES_PAGE_HEAD = """# Files: `{{pipeline_id}}:file/{{files_id}}` - {{files_name | heading}}

{% include "freshness.md" %}

"""

_FILES_PAGE_TAIL = """

## Files

{% if listing %}
{{ listing.summary }}

| File | Size |
|------|------|
{% for file in listing.rows %}| {{file.path | literal}} | {{file.size}} |
{% endfor %}{% if listing.more %}
And {{listing.more}} more: `assets.index("file/{{files_id}}")` lists every one.
{% endif %}
{% else %}
{{ not_built }}
{% endif %}
{% if preview %}
## Preview

{% if preview.kind == "image" %}{{ preview.path }}:

<img src="{{preview.src}}" alt="{{preview.alt}}" class="cb-thumbnail">

{% else %}The first lines of {{ preview.path }}:

{{preview.fence}}text
{{preview.text}}
{{preview.fence}}
{% endif %}
{% endif %}
## Reading Them

ChartBook keeps these files as they are and does not read them. In this pipeline:

```python
from chartbook import _say, assets

paths = assets.files("file/{{files_id}}")      # every file, sorted
table = assets.index("file/{{files_id}}")      # path, size_bytes, sha256{% if listing and listing.partition_keys %} and the folders' keys{% endif %}: a LazyFrame
```

In a pipeline that depends on this one, name it `<dependency>:file/{{files_id}}`.

{% include "provenance.md" %}

## Files Manifest

{% include "file_manifest.md" %}

## Pipeline Manifest

{% include "pipeline_manifest.md" %}

"""

#: The most files a page lists; the index lists more (``chartbook.index.FILES_LISTED``), and `assets.index` all.
FILES_SHOWN = 50


def _is_from_the_store(record: dict) -> bool:
    """Whether a record is of a pipeline the catalog shows from the store alone."""
    return record.get("kind") == "Pipeline" and (record.get("location") or {}).get("kind") == "store"


#: HTML's own characters, and what stands in for each in someone else's text:
#: look-alikes that no normalization turns back, and a word
_LOOK_ALIKES = str.maketrans({"<": "‹", ">": "›", "&": " and ", '"': "”", "'": "’", "`": "‘"})


def _without_html(character: str) -> str:
    """A character, or, if any normalization of it holds one of HTML's own characters, that form with look-alikes.

    A fullwidth ``＜`` or a small ``﹠`` normalizes (NFKC) to ``<`` or ``&``,
    and ``≮`` decomposes (NFKD) to ``<`` and a combining mark; each is
    caught as ``<`` and ``&`` are. Anything else is kept as written: ``R²``,
    ``CO₂`` and ``…`` stay. One character at a time is enough, as
    composing characters never makes an ASCII one.
    """
    import unicodedata

    form = unicodedata.normalize("NFKD", character)
    if any(c in form for c in "<>&\"'`"):
        return form.translate(_LOOK_ALIKES)
    return character


def _let_through(entry: dict, option: str = "`--as-is`") -> str:
    """What a page says of a snapshot that ``--as-is`` let through (:func:`chartbook.snapshot.let_through_said`), the option as code, whose dashes a page would join; empty for any other."""
    said = let_through_said(entry.get("let_through"))
    before, typed, why = said.partition("--as-is")
    return f"{before}{option}{_as_text(why)}" if typed else ""


def _page_of(record: dict) -> Optional[Path]:
    """The file a chart is drawn in, by its record; None where the index names none here."""
    path = (record.get("location") or {}).get("resolved_path")
    return Path(path) if path else None


def _as_text(value: object, as_written: bool = False) -> str:
    """Text someone else wrote, made safe to set into a page: it shows as written and is never read as markup.

    The text is one line of what can be seen (:func:`chartbook.identity.plain_line`).
    HTML's own characters (``< > " '`` and the backtick) are replaced by
    look-alikes, and ``&`` by "and", as is any character that normalizes to
    one of them (:func:`_without_html`), since a page title, a search index
    or a theme may decode the text and set it into HTML again; then each
    other ASCII punctuation character becomes its numeric character
    reference. CommonMark (and so MyST), Python-Markdown and HTML show a
    character reference as its character and never read it as syntax: no
    role, directive, link, list, table cell or HTML element can start in
    the text, decoded or not, and it cannot leave an HTML attribute either.

    :param as_written: Keep HTML's own characters, as references too: for the
        React site, which reads them once, sets what it read as text, and
        never as HTML. ``S&P 500`` is not "S and P 500" there.
    """
    from chartbook.identity import plain_line

    text = " ".join("".join(c if as_written else _without_html(c) for c in plain_line(value)).split())
    return "".join(f"&#{ord(c)};" if c in string.punctuation else c for c in text)


def _without_markup(value: object) -> str:
    """Text someone else wrote, as one line with HTML's own characters replaced by look-alikes, other punctuation kept.

    For a chart's category and tags, which ABlog makes page names of: the
    character references of :func:`_as_text` would show in those names.
    """
    from chartbook.identity import plain_line

    return " ".join("".join(_without_html(c) for c in plain_line(value)).split())


def _name_text(value: object) -> str:
    """A name a person gave, as one line of Markdown in which no HTML starts. Emphasis, code and math in it are read.

    A line break in a chart's name ended its heading, and the list of
    charts, and what came after was a list or a heading of its own;
    ``<!--`` in one commented out the rest of the page.
    """
    text = " ".join(str(value).split())
    # What is in code is shown as it is. A look-alike, as for anyone else's text (_as_text): Sphinx's theme and ABlog
    # take a page's title as text, and set it into other pages as HTML
    return re.sub(r"(`+)(?!`).*?(?<!`)\1(?!`)|&(?=#?\w+;)|<(?=[A-Za-z/!?])", lambda found: found[0] if found[1] else {"&": "&amp;", "<": "‹"}[found[0]], text)


def _heading_text(value: object) -> str:
    """A name for the end of a heading: Python-Markdown (MkDocs) takes a run of # there for the heading's closing marks, and one that ends in a backslash for no heading, so both are escaped; CommonMark shows the escaped ones as written too."""
    text = _name_text(value)
    stripped = text.rstrip("#")
    # A backslash just before them would escape the first escape: each is doubled
    before = stripped.rstrip("\\")
    return before + "\\\\" * (len(stripped) - len(before)) + "\\#" * (len(text) - len(stripped))


def _readme_body(lines: list) -> str:
    """A README without its title, which the page gives in its own heading: a first heading of the first level, and the blank lines after it.

    A README that opens with anything else is kept whole.
    """
    rest = list(lines)
    if rest:
        rest[0] = rest[0].removeprefix("\ufeff")
    whole = list(rest)
    # Front matter, then blank lines and HTML comments (badges, a licence line) before the title, go with it
    if rest and rest[0].strip() == "---":
        closing = next((i for i, line in enumerate(rest[1:], 1) if line.strip() in ("---", "...")), None)
        if closing is not None:
            rest = rest[closing + 1:]
            whole = list(rest)  # never shown, title or not
    while rest:
        if not rest[0].strip():
            rest.pop(0)
        elif rest[0].lstrip().startswith("<!--"):
            end = next((i for i, line in enumerate(rest) if "-->" in line), None)
            if end is None:
                break
            rest = rest[end + 1:]
        else:
            break
    if rest and re.match(r"^ {0,3}#(?:[ \t]|$)", rest[0]):
        rest = rest[1:]
    elif rest and re.match(r"^ {0,3}<h1[\s>].*</h1>\s*\Z", rest[0], re.I):
        rest = rest[1:]
    elif len(rest) > 1 and rest[0].strip() and re.match(r"^ {0,3}=+\s*\Z", rest[1]):
        rest = rest[2:]
    else:
        while whole and not whole[0].strip():
            whole.pop(0)
        return "".join(whole)
    while rest and not rest[0].strip():
        rest.pop(0)
    return "".join(rest)


def _one_line(text: object, longest: int = 200) -> str:
    """Text as one line of what can be seen, cut at a word to at most ``longest`` characters (with an ellipsis when cut)."""
    from chartbook.identity import plain_line

    line = plain_line(text, longest + 1)
    if len(line) <= longest:
        return line
    cut = line[: longest - 1]
    if line[longest - 1] != " ":
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" .,;:") + "…"


#: A git commit as a record names it, and the time a snapshot was made (UTC)
_COMMIT = re.compile(r"[0-9a-f]{7,64}")
_MADE_AT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


def _is_commit(value: object) -> bool:
    """Whether a record's value is a commit as text: one that can be matched and cut."""
    return isinstance(value, str) and _COMMIT.fullmatch(value) is not None


def _is_moment(value: object) -> bool:
    """Whether a record's value is a time a snapshot was made, as text."""
    return isinstance(value, str) and _MADE_AT.match(value) is not None


#: The longest value set into a page as code; a longer one is cut, with an ellipsis
_LONGEST_CODE = 200


def _code(value: object) -> str:
    """A record's value as inline code; as :func:`_as_text` when it has what would end the code or the table cell it is in.

    Either way it is one line of what can be seen (:func:`chartbook.identity.plain_line`):
    no control or direction-changing character, and at most :data:`_LONGEST_CODE`
    characters.
    """
    from chartbook.identity import plain_line

    text = plain_line(str(value), _LONGEST_CODE + 1)
    if len(text) > _LONGEST_CODE:
        text = text[: _LONGEST_CODE - 1] + "…"
    if text and not any(c in text for c in "`|\\<>"):
        return f"`{text}`"
    return _as_text(text)


def _literal(value: object, escape_pipes: bool = True) -> str:
    """A value that must stay exactly as written, a path or a table's name, as inline code in a table cell.

    Unlike :func:`_code`, nothing is cut or rewritten, so that it can be
    copied: spaces, backslashes and ``&`` stay. Only control and
    direction-changing characters are taken out. A backtick in it gets a
    longer fence. A pipe would end the table cell: it is written ``\\|``,
    which markdown-it (MyST) reads back as a pipe in a cell, code or not.
    Python-Markdown (MkDocs) reads a pipe in code as text and would show the
    backslash, so the MkDocs writer passes ``escape_pipes=False``.
    """
    text = "".join(c for c in str(value) if c == " " or c.isprintable())
    if not text:
        return ""
    if escape_pipes:
        text = text.replace("|", "\\|")
    fence = "`" * (max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
    # CommonMark takes one space off each end of code that starts and ends with one
    pad = " " if text[0] in "` " or text[-1] in "` " else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _in_a_table_cell(value: object) -> str:
    """Text a template sets into a table's cell, with a backslash before each pipe, which would otherwise end the cell.

    A source written ``CRSP | WRDS`` was cut at the pipe, and the rest of
    it left off the page. Both site tools read ``\\|`` in a cell as a
    pipe. One written that way already is left as it is. A value that is
    not there (None) is an empty cell. A line break, which would end the
    table's row, is a space.
    """
    text = " ".join(("" if value is None else str(value)).splitlines())
    return re.sub(r"(?<!\\)\|", r"\\|", text)


def _inside_code(value: object, longest: int = _LONGEST_CODE) -> str:
    """A value someone else wrote as one line that stays inside the inline code or the fence a template sets it in.

    No backtick is left to end the code, and no pipe to end a table's
    cell: each becomes a look-alike. Otherwise as written, cut to *longest*.
    """
    from chartbook.identity import plain_line

    return plain_line(value if isinstance(value, str) else "", longest).replace("`", "‘").replace("|", "¦")


def _one_printed_line(value: object) -> str:
    """A value someone else wrote as one line of what can be seen, for the ``literal`` filter to set as code; empty if it is no text."""
    from chartbook.identity import plain_line

    return plain_line(value) if isinstance(value, str) else ""


def _place(part: object) -> str:
    """Where a link to a value of a claim or a table lands on its page in a catalog: an empty element with the part's name; nothing for a part of odd characters."""
    return f'<span id="{part}"></span>' if isinstance(part, str) and re.fullmatch(r"[\w./-]+", part) else ""


def _texts(value: object, as_written: bool = False) -> list:
    """A list of someone else's values, or one, as text each (:func:`_as_text`); what is not text, or shows nothing, is left out."""
    values = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [text for text in (_as_text(item, as_written) for item in values[:200] if isinstance(item, str)) if text]


def _links(value: object) -> list:
    """A list of someone else's addresses, each a link when it is a plain web address, and its text otherwise."""
    import html

    from chartbook.identity import web_link

    values = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    shown = []
    for item in values[:200]:
        if not isinstance(item, str) or not _as_text(item):
            continue
        address = web_link(item)
        target = html.escape(address, quote=True).replace("|", "%7C") if address else ""
        shown.append(f'<a href="{target}">{_as_text(item)}</a>' if target else _as_text(item))
    return shown


#: The most columns a catalog's page of a dataframe lists, and the most later snapshots a line of a history names
COLUMNS_SHOWN = 500
HISTORY_NAMED = 8


def _link_text(text: str) -> str:
    """Text set into the assistant file, with a backslash before what would start a link, an autolink or code."""
    return "".join("\\" + c if c in "\\[]<>`" else c for c in text)


def _local_or_id(record: dict) -> str:
    """A record's local name, or its ID when it has none (a pipeline)."""
    return (record.get("ref") or {}).get("name") or record["id"]


def _from_the_store(record: dict, as_written: bool = False) -> dict:
    """A pipeline's record from the store, as the writer shows it: what it says of itself as text, and plain web links.

    Anyone who can write to the store wrote these, through the snapshot's
    own index, and the catalog's site is built as the catalog's own, where a
    directive could read a file on this machine: so only the fields the
    pages show are kept, each as :func:`_as_text`, and a link only when it
    is a plain web address.
    """
    from chartbook.identity import web_link

    shown = {key: record[key] for key in ("kind", "version", "id", "snapshots") if key in record}
    shown["location"] = {"kind": "store"}
    shown["metadata_present"] = record.get("metadata_present", [])
    from chartbook.hubs import dependency_records
    shown["dependencies"] = dependency_records(record.get("dependencies", []))
    for key in ("name", "description", "maintainer"):
        if _as_text(record.get(key), as_written):
            shown[key] = _as_text(record[key], as_written)
    shown.setdefault("name", _as_text(record["id"], as_written))
    for key in ("repo_url", "site_url"):
        if web_link(record.get(key)):
            shown[key] = web_link(record[key])
    for key in ("contributors", "os_compatibility"):
        if _texts(record.get(key), as_written):
            shown[key] = _texts(record[key], as_written)
    for key, kind in (("code", list), ("code_files", dict)):
        if isinstance(record.get(key), kind):
            shown[key] = record[key]  # what chartbook.code.shown reads, which judges each path
    if isinstance(record.get("write_up"), str):
        # Its README from the snapshot (chartbook.hubs), kept as written: a writer that shows it makes it inert first
        shown["write_up"] = record["write_up"]
    scripts = record.get("scripts") if isinstance(record.get("scripts"), dict) else {}
    if _inside_code(scripts.get("build")):
        # Set by the templates inside a fence and inside inline code
        shown["scripts"] = {"build": _inside_code(scripts["build"], 500)}
    try:
        if _as_utc(record.get("code_changed_at")) is not None:
            shown["code_changed_at"] = record["code_changed_at"]
    except (ValueError, TypeError):
        pass
    # Its assets, as its newest snapshot lists them: each an ID of this
    # pipeline's that reads as one, and its name as text
    shown["assets"] = [asset_id for asset_id in record.get("assets") or [] if _own_asset(record["id"], asset_id)]
    names = record.get("asset_names") if isinstance(record.get("asset_names"), dict) else {}
    shown["asset_names"] = {
        asset_id: _as_text(names[asset_id]) for asset_id in shown["assets"] if _as_text(names.get(asset_id))
    }
    return shown


def _own_asset(pipeline_id: str, asset_id: object):
    """An asset ID as a reference, if it reads as one of this pipeline's assets with no part or revision; else None."""
    from chartbook.refs import parse_asset_ref

    try:
        ref = parse_asset_ref(asset_id) if isinstance(asset_id, str) else None
    except ValueError:
        return None
    if ref is None or ref.pipeline_id != pipeline_id or ref.registry or ref.part or ref.rev:
        return None
    return ref


@dataclass
class SphinxWriter:
    """Pages for Sphinx, from one index.

    :param index: The full index of the site, as the build made it: with
        `resolved_path` on locations, since the writer reads the files
        the index names.
    :param theme: `pipeline` or `catalog`: which theme's templates and link
        scheme.
    :param docs_src_dir: The site's own `docs_src`, where a project may
        override a template.
    :param size_threshold: Files over this many megabytes get no date
        range. The glimpse reads only the first rows, at any size.
    :param enable_data_download: Whether pages link to downloads.
    """

    #: Whether text from a store keeps HTML's own characters (:func:`_as_text`): not in a theme that may decode it into HTML
    WORDS_AS_WRITTEN = False

    #: Whether the theme's ``_templates`` folder belongs in the site tree: Sphinx reads its HTML templates there.
    THEME_TEMPLATES_IN_SITE = True
    #: Whether a pipe in code in a table's cell is written ``\|`` (:func:`_literal`): markdown-it reads it back, Python-Markdown shows it.
    ESCAPE_PIPES_IN_CODE = True

    index: dict
    theme: str = "pipeline"
    docs_src_dir: Optional[Path] = None
    size_threshold: float = 50
    enable_data_download: bool = False
    records: dict = field(init=False)
    _reversed: dict = field(init=False)
    #: How this site's tag pages spell each tag, by the tag in small letters; worked out when first asked
    _tag_spellings: Optional[dict] = field(init=False, default=None)
    #: The pictures each pipeline's README shows, by its ID: where its page links each, beside the page, to its path in the pipeline's folder
    readme_pictures: dict = field(init=False, default_factory=dict)

    def __post_init__(self):
        self.unpublished_ids: set[str] = set(self.index.get("unpublished_ids") or ())
        self.records = {
            record["id"]: _from_the_store(record, self.WORDS_AS_WRITTEN) if _is_from_the_store(record) else record
            for record in self.index.get("records", [])
        }
        #: Every pipeline's ID, asked for with each link of a site
        self.pipeline_ids = {r["id"] for r in self.records.values() if r.get("kind") == "Pipeline"}
        self._reversed = reverse(self.records)
        self._changed: Optional[dict] = None  # what each snapshot changed, made once (_changed_in)
        if self.docs_src_dir is None:
            self.docs_src_dir = Path("_docs_src").resolve()
        for record in self.records.values():
            location = record.get("location") or {}
            if record.get("kind") == "Pipeline" and location.get("kind") != "store" and not location.get("value"):
                raise ValueError(
                    "SphinxWriter needs the full index, the one the build directory holds, "
                    "not the published one beside the site: it reads the files the index "
                    "names, and the published index has no local paths."
                )

    # --- the link scheme ---------------------------------------------------

    def pipeline_page_link(self, record: dict) -> str:
        """The link from an asset's page to its pipeline's page.

        Relative to the page: in the pipeline theme up to the site's root,
        in a catalog up to `cb/` and into `pipelines/`.
        """
        depth = self.page_path(record).count("/")
        if self.theme == "pipeline":
            return "../" * depth + "index.md"
        import posixpath
        return posixpath.relpath(self.pipeline_page_path(self.records[record["pipeline"]]), posixpath.dirname(self.page_path(record)))

    def page_path(self, record: dict) -> str:
        """Where a record's page is, under the pages folder."""
        return {
            "Dataframe": self.dataframe_page_path,
            "Chart": self.chart_page_path,
            "Table": self.table_page_path,
            "Model": self.model_page_path,
            "File": self.files_page_path,
            "Claim": self.claim_page_path,
            "Note": self.note_page_path,
            "Notebook": self.notebook_page_path,
            "Series": self.series_page_path,
            "Pipeline": self.pipeline_page_path,
        }[record["kind"]](record)

    def pipeline_page_path(self, record: dict) -> str:
        """Where a pipeline's page is: the site's front page in the pipeline theme, a README page in a catalog."""
        if self.theme == "pipeline":
            return "index.md"
        if self.index.get("stores") is not None:
            return f"cb/pipelines/{_slug(record['id'])}.md"
        return f"cb/pipelines/{_slug(record['id'])}_README.md"

    def dataframe_page_path(self, record: dict) -> str:
        """Where a dataframe's page is, under the pages folder."""
        return f"cb/dataframes/{_slug(record['pipeline'])}/{_local_name(record)}.md"

    def chart_page_path(self, record: dict) -> str:
        """Where a chart's page is, under the pages folder."""
        return f"cb/charts/{_slug(record['pipeline'])}.{_local_name(record)}.md"

    def table_page_path(self, record: dict) -> str:
        """Where a table's page is, under the pages folder."""
        return f"cb/tables/{_slug(record['pipeline'])}/{_local_name(record)}.md"

    def model_page_path(self, record: dict) -> str:
        """Where a model's page is, under the pages folder."""
        return f"cb/models/{_slug(record['pipeline'])}/{_local_name(record)}.md"

    def files_page_path(self, record: dict) -> str:
        """Where a files asset's page is, under the pages folder."""
        return f"cb/files/{_slug(record['pipeline'])}/{_local_name(record)}.md"

    def claim_page_path(self, record: dict) -> str:
        """Where a claim's page is, under the pages folder."""
        return f"cb/claims/{_slug(record['pipeline'])}/{_local_name(record)}.md"

    def note_page_path(self, record: dict) -> str:
        """Where a note's page is, under the pages folder."""
        return f"cb/{_local_name(record)}.md"

    def notebook_page_path(self, record: dict) -> str:
        """Where a notebook's page is, under the pages folder."""
        loc = record.get("location") or {}
        filename = Path(loc["path"]).name if isinstance(loc.get("path"), str) and loc["path"] else f"{_local_name(record)}.ipynb"
        return f"cb/notebooks/{_slug(record['pipeline'])}/{filename}"

    def notebook_link(self, page: str) -> str:
        """A link to another page, as it is written in a notebook: Sphinx reads one there as it does in Markdown."""
        return page

    def linked_pages(self, texts: Iterable[str], written_in: Path, pipeline: dict, base_dir: Path, from_page: str) -> dict:
        """The relative links of markdown read from *written_in* that name the file of a page of this site, by each as written: where that page is.

        The file of a declared note or notebook, the README, or one of the pipeline's own site pages, a notebook among them too. The markdown
        is shown on *from_page*, away from the folder its links were written from, and led nowhere.
        """
        from chartbook.sitefiles import site_notebook
        from chartbook.writers.react import as_the_page_reads, link_targets, relative_target

        if self.theme != "pipeline":
            return {}
        readme = (pipeline.get("docs") or {}).get("path")
        pages = {posixpath.normpath(readme): self.pipeline_page_path(pipeline)} if isinstance(readme, str) else {}
        site_folder = (pipeline.get("site_dir") or {}).get("resolved_path")
        try:
            folder = posixpath.normpath(Path(os.path.relpath(Path(written_in).parent, base_dir)).as_posix())
            under = Path(os.path.relpath(site_folder, base_dir)).as_posix() if site_folder else ""
        except (OSError, ValueError):
            return {}
        for page in (pipeline.get("site_pages") or []) if site_folder else []:
            if str(page).endswith(".md") and not str(page).endswith("_toc.md"):
                pages[posixpath.normpath(posixpath.join(under, page))] = str(page)
        for record in self.records.values():
            named = (record.get("location") or {}).get("path")
            if record.get("kind") in ("Notebook", "Note") and record.get("pipeline") == pipeline.get("id") and isinstance(named, str):
                pages[posixpath.normpath(named.replace("\\", "/"))] = self.page_path(record)
        moved = {}
        for text in texts:
            for written in link_targets(text):
                split = relative_target(as_the_page_reads(written))
                named = posixpath.normpath(posixpath.join(folder, split[0])) if split else ""
                page = pages.get(named)
                if page is None and site_folder and named.lower().endswith(".ipynb"):
                    page = site_notebook(site_folder, posixpath.relpath(named, under))
                if page is not None:
                    # As an address: with a space in it, `[x](a page.md)` is no link
                    link = quote(posixpath.relpath(page, posixpath.dirname(from_page) or "."))
                    link += "#" + re.sub(r"[\s()<>]", lambda sign: quote(sign[0], safe=""), split[1]) if split[1] else ""
                    moved[written] = self.notebook_link(link) if from_page.endswith(".ipynb") else link
        return moved

    def has_page(self, record: dict) -> bool:
        """Whether this site has a page of the record: a catalog has none of a note or a notebook, which are on their pipeline's own site."""
        return self.theme == "pipeline" or record.get("kind") not in ("Note", "Notebook")

    def series_page_path(self, record: dict) -> str:
        """A series lives on its parent dataframe's page."""
        parent = self.records.get(record.get("dataframe", ""))
        if parent is not None:
            return self.dataframe_page_path(parent)
        return f"cb/dataframes/{_slug(record['pipeline'])}/{record['ref']['name']}.md"

    def resolve_cb_url(self, link, from_page: str, pipeline_id: str) -> Optional[tuple[Optional[str], bool]]:
        """Resolve a parsed ``ProseLink`` to ``(relative_target, as_raw_html)`` for Sphinx/MkDocs."""
        from chartbook import crosslinks
        from chartbook.refs import AssetRef

        if link.error or link.ref is None:
            return None
        pipe_rec = self.records.get(pipeline_id) or {}
        deps = {d["id"]: d for d in (pipe_rec.get("dependencies") or []) if isinstance(d, dict) and d.get("id")}
        qref, err = crosslinks.qualify_ref(link.ref, pipeline_id, deps, self.pipeline_ids)
        if err or qref is None:
            return None
        qid = str(qref)
        if qid in self.unpublished_ids or qid.split("#", 1)[0] in self.unpublished_ids:
            return None, False
        target_rec = self.records.get(qid)
        part = qref.part
        if target_rec is None and part is not None:
            parent_ref = AssetRef(
                registry=qref.registry,
                scope=qref.scope,
                pipeline=qref.pipeline,
                kind=qref.kind,
                name=qref.name,
            )
            target_rec = self.records.get(str(parent_ref))
        if target_rec is None:
            # a pinned dependency's asset this site has no page of: the dependency's page when the site has it,
            # else the citing pipeline's (where its dependencies are listed); never a dead cb: link
            shown_pipe = self._dependency_page_owner(qref, pipeline_id, deps)
            if shown_pipe is None:
                return None
            target_rec = self.records[shown_pipe]
            part = None
        if not self.has_page(target_rec):
            return None, False
        try:
            target_path = self.page_path(target_rec)
        except KeyError:
            return None
        from_dir = posixpath.dirname(from_page) or "."
        rel = posixpath.relpath(target_path, from_dir)
        if part is not None and target_rec.get("kind") in ("Table", "Claim"):  # a dataframe's page has no place of its own for a column
            html_rel = re.sub(r"\.(?:md|ipynb)$", ".html", rel)
            # the id of the part's row on its page is the part as written (_data_lines); a browser decodes the fragment
            return f"{html_rel}#{quote(part, safe=_FRAGMENT_SAFE)}", True
        return rel, False

    def part_title(self, link, pipeline_id: str) -> Optional[str]:
        """The title of a link to a value of a table or claim (``ols/beta = 0.4213 decimal``); None for any other link."""
        from chartbook import crosslinks
        from chartbook.writers.values import part_title

        if link.error or link.ref is None:
            return None
        deps = {d["id"]: d for d in ((self.records.get(pipeline_id) or {}).get("dependencies") or []) if isinstance(d, dict) and d.get("id")}
        qref, err = crosslinks.qualify_ref(link.ref, pipeline_id, deps, self.pipeline_ids)
        if err or qref is None or qref.part is None:
            return None
        target = self.records.get(str(qref).split("#", 1)[0])
        if target is None or target.get("kind") not in ("Table", "Claim"):
            return None
        return part_title(target, qref.part)

    def _dependency_page_owner(self, qref, pipeline_id: str, deps: dict) -> Optional[str]:
        """The pipeline whose page stands for an asset of a pinned dependency this site has no record of; None for any other ref."""
        dep_id = qref.pipeline_id
        if dep_id is None or dep_id == pipeline_id or dep_id not in deps:
            return None
        if (self.records.get(dep_id) or {}).get("kind") == "Pipeline":
            return dep_id
        return pipeline_id if (self.records.get(pipeline_id) or {}).get("kind") == "Pipeline" else None

    def dependency_note(self, ref, pipeline_id: str) -> Optional[str]:
        """Why an embed of a pinned dependency's asset is not drawn (a link's title); None when the site has its record."""
        from chartbook import crosslinks

        deps = {d["id"]: d for d in ((self.records.get(pipeline_id) or {}).get("dependencies") or []) if isinstance(d, dict) and d.get("id")}
        qref, err = crosslinks.qualify_ref(ref, pipeline_id, deps, self.pipeline_ids)
        if err or qref is None or str(qref).split("#", 1)[0] in self.records:
            return None
        if self._dependency_page_owner(qref, pipeline_id, deps) is None:
            return None
        dep_id = qref.pipeline_id
        commit = ((deps.get(dep_id) or {}).get("location") or {}).get("commit")
        pinned = f" at {commit[:12]}" if isinstance(commit, str) and commit else ""
        whole = str(qref).split("#", 1)[0]
        return f"{whole} is in the pinned dependency {dep_id}{pinned}, which this site does not show: not drawn here"

    def rewrite_cb(
        self,
        text: str,
        from_page: str,
        pipeline_id: str,
        *,
        owner_claim: Optional[str] = None,
        budget=None,
    ) -> str:
        """Rewrite ``cb:`` links in *text* into relative Sphinx source links (zero myst.xref_missing warnings).

        Embeds go first, where :func:`chartbook.crosslinks.extract_embeds`
        reads them (as ``chartbook run --check`` and the React site do), so that a
        reference-style picture still names its ``cb:`` definition. The
        texts of one page pass one *budget*
        (:class:`chartbook.crosslinks.EmbedBudget`): a page draws so many
        embeds, however many texts it is made of.
        """
        from chartbook import crosslinks
        from chartbook.config import stored_version_build

        if not text:
            return text
        text = crosslinks.rewrite_embeds(
            text,
            lambda embed, block: self._embed(embed, block, from_page, pipeline_id),
            require_kind=not stored_version_build(),
            budget=budget,
            drawable=lambda embed: self._embed_drawable(embed, from_page, pipeline_id),
        )
        def _resolve(link):
            resolved = self.resolve_cb_url(link, from_page, pipeline_id)
            if resolved is None or resolved[0] is None or not resolved[1]:
                return resolved
            title = self.part_title(link, pipeline_id)
            return (*resolved, title) if title else resolved

        return crosslinks.rewrite_sphinx_links(
            text,
            _resolve,
            owner_claim=owner_claim,
            require_kind=not stored_version_build(),
        )

    #: What a page draws in place: a chart, a table, a claim (react.py ``_EMBEDDED_KINDS``); anything else is a link
    _DRAWN_KINDS = ("Chart", "Table", "Claim")

    def _embed_drawable(self, embed, from_page: str, pipeline_id: str) -> bool:
        """Whether an embed's record has something to draw, so that it counts toward the cap of a page.

        The React shell's rule (``web/src/embedBudget.ts``, from
        ``ReactWriter._embed_route``): a chart, table or claim this site has a
        record of. A note, a pinned dependency's asset the site does not
        show, or a name it does not know is a link and uses none of the cap.
        """
        from chartbook import crosslinks

        if embed.ref is None:
            return False
        link = crosslinks.ProseLink(
            label="", raw_href=embed.raw_href, ref_text=embed.ref_text, ref=embed.ref, query=embed.query,
            line=embed.line, start=0, end=0, href_start=0, href_end=0,
        )
        resolved = self.resolve_cb_url(link, from_page, pipeline_id)
        if resolved is None or resolved[0] is None:
            return False
        deps = {d["id"]: d for d in ((self.records.get(pipeline_id) or {}).get("dependencies") or []) if isinstance(d, dict) and d.get("id")}
        qref, err = crosslinks.qualify_ref(embed.ref, pipeline_id, deps, self.pipeline_ids)
        if err or qref is None:
            return False
        return (self.records.get(str(qref).split("#", 1)[0]) or {}).get("kind") in self._DRAWN_KINDS

    #: The most values or rows an embedded claim or structured table shows; its page has the rest
    EMBED_ROWS = 20

    def _embed(self, embed, block: bool, from_page: str, pipeline_id: str) -> Optional[str]:
        """What ``![caption](cb:...)`` becomes on a page: the asset drawn in place, or a link to its page, or its caption.

        In place (a picture alone on its line): a chart in a sandboxed frame,
        a ``.tex`` table from its IR, a structured table's or a claim's values;
        under it the caption, linked to the asset's page. In a sentence, or an
        asset with nothing to draw here, a link; an asset this site does not
        have, the caption as words.
        """

        from chartbook import crosslinks

        from chartbook import shown

        caption = crosslinks.text_shown(embed.caption.strip()) or self._name_of_embedded(embed, pipeline_id)
        link = crosslinks.ProseLink(
            label=caption, raw_href=embed.raw_href, ref_text=embed.ref_text, ref=embed.ref, query=embed.query,
            line=embed.line, start=0, end=0, href_start=0, href_end=0,
        )
        resolved = self.resolve_cb_url(link, from_page, pipeline_id)
        words = _as_text(caption or embed.ref_text)
        if resolved is None or resolved[0] is None:
            return f"*{words}*"
        target, as_html = resolved
        page_href = target if as_html else re.sub(r"\.(?:md|ipynb)$", ".html", target)
        drawn = self._embed_block(embed, from_page, pipeline_id) if block else None
        shown_caption = _html_line(caption or embed.ref_text)
        if drawn is None:
            note = self.dependency_note(embed.ref, pipeline_id)
            title = f' title="{_html_line(note)}"' if note else ""
            limits = shown.said_of(embed.query)
            return _one_html_line(f'<a href="{_html_line(page_href)}"{title}>{shown_caption}</a>' + (f" ({_html_line(limits)})" if limits else ""))
        return _one_html_line(
            f'<figure class="cb-embed">{drawn}<figcaption><a href="{_html_line(page_href)}">'
            f"{shown_caption}</a>{self._under_an_embed(embed, pipeline_id)}</figcaption></figure>"
        )

    def _embedded(self, embed, pipeline_id: str) -> Optional[dict]:
        """The record of what an embed draws; None for one this site does not have."""
        from chartbook import crosslinks

        if embed.ref is None:
            return None
        deps = {d["id"]: d for d in ((self.records.get(pipeline_id) or {}).get("dependencies") or []) if isinstance(d, dict) and d.get("id")}
        qref, err = crosslinks.qualify_ref(embed.ref, pipeline_id, deps, self.pipeline_ids)
        return None if err or qref is None else self.records.get(str(qref).split("#", 1)[0])

    def _name_of_embedded(self, embed, pipeline_id: str) -> str:
        name = (self._embedded(embed, pipeline_id) or {}).get("name")
        return name.strip() if isinstance(name, str) else ""

    def _under_an_embed(self, embed, pipeline_id: str) -> str:
        """What is said under a chart after its title: which part of it is shown, whose whole the title links to, and where its data are from."""
        from chartbook.provenance import sources_line
        from chartbook.shown import limits_of

        record = self._embedded(embed, pipeline_id)
        if record is None or record.get("kind") != "Chart":
            return ""
        limits, sources = limits_of(embed.query, _page_of(record)), sources_line(record, self.records)
        note = record.get("caption") or (record.get("stored") or {}).get("caption")
        lines = [f"Note: {note.strip()}"] if isinstance(note, str) and note.strip() else []
        return (f" ({_html_line(limits[1])})" if limits else "") + "".join(f"<br>{_html_line(line)}" for line in [*lines, *([sources] if sources else [])])

    def _embed_block(self, embed, from_page: str, pipeline_id: str) -> Optional[str]:
        """The HTML of an asset drawn in place (:meth:`_embed`); None when it has nothing to draw here.

        It is set into the page's Markdown as raw HTML, so it is one line:
        a line end from the data, then a blank line, would end the HTML block
        and let the rest be read as Markdown and directives (:func:`_one_html_line`).
        """
        from chartbook.shown import in_address, limits_of

        record = self._embedded(embed, pipeline_id)
        if record is None:
            return None
        drawn = self.drawn_html(record, posixpath.dirname(from_page) or ".")
        page = _page_of(record) if record.get("kind") == "Chart" else None
        limits = limits_of(embed.query, page) if page is not None else None
        if drawn is not None and limits:  # the chart's own page reads them (textcharts._AXES_ASKED)
            drawn = drawn.replace('.html"', f'.html{in_address(limits[0], page=page)}"', 1)
        return None if drawn is None else _one_html_line(drawn)

    def drawn_html(self, record: dict, from_dir: str, *, structured: bool = True) -> Optional[str]:
        """The HTML that draws a chart, table or claim on a page in *from_dir*: what an embed and a table's page show.

        A ``.tex`` table from its IR; a table's own file (HTML in a frame
        that runs its scripts, a picture, a PDF); a claim's or table's values
        or rows. A PDF is framed with no sandbox only in a site of the
        user's own files: a sandboxed frame shows no PDF in Chrome, and a
        site laid out from a store links it instead. With *structured*
        False, never the values or rows: a table's page lists them itself.
        """
        import html as html_mod

        from chartbook import texir
        from chartbook.config import untrusted_source
        from chartbook.indexdiff import _leaves
        from chartbook.sitefiles import _pipeline_folders, table_display_file
        from chartbook.writers.values import row_cells, short_text

        kind = record.get("kind")
        location = record.get("location") or {}
        if kind == "Chart" and location.get("kind") == "file" and location.get("resolved_path"):
            from chartbook.sitefiles import TABLE_FILES, not_built

            suffix = Path(location["resolved_path"]).suffix.lower() or ".html"
            chart_kind = TABLE_FILES.get(suffix)
            if chart_kind is None or (untrusted_source() and suffix == ".svg"):
                return None
            if chart_kind != "html" and not_built(record):
                return None  # no file to draw, and no page stands in for it (write_not_built): the embed is its caption
            src = posixpath.relpath(f"_static/{_slug(record['pipeline'])}/{_local_name(record)}{suffix}", from_dir)
            name = _html_line(record.get("name") or _local_name(record))
            if chart_kind == "image":
                return f'<img src="{html_mod.escape(src, quote=True)}" alt="{name}" style="max-width:100%">'
            if chart_kind == "pdf":
                if untrusted_source():
                    return f'<p class="cb-embed-pdf"><a href="{html_mod.escape(src, quote=True)}">Open the PDF of {name}</a></p>'
                return f'<iframe src="{html_mod.escape(src, quote=True)}" title="{name}" height="480px" width="100%"></iframe>'
            return f'<iframe src="{html_mod.escape(src, quote=True)}" height="460px" width="100%" sandbox="allow-scripts"></iframe>'
        if kind == "Table" and texir.well_formed(record.get("tex")):
            return texir.to_html(record["tex"]) or None
        if kind == "Table" and (markdown := _markdown_table_html(record, lambda href: self._md_table_cb(href, record, from_dir))) is not None:
            # a .md table: its text as Markdown, raw HTML in it escaped (as the React site's safe renderer shows it)
            return markdown
        folder = _pipeline_folders(self.index).get(record.get("pipeline"))
        if kind == "Table" and (shown := table_display_file(record, folder)) is not None:
            # its own file, copied by copy_plan: as the React site's ExhibitFile shows it
            src = _html_line(posixpath.relpath(shown[1], from_dir))
            name = _html_line(record.get("name") or _local_name(record))
            if shown[2] == "image":
                return f'<img src="{src}" alt="{name}" style="max-width:100%">'
            if shown[2] == "pdf":
                if untrusted_source():
                    return f'<p class="cb-embed-pdf"><a href="{src}">Open the PDF of {name}</a></p>'
                return f'<iframe src="{src}" title="{name}" height="480px" width="100%"></iframe>'
            return f'<iframe src="{src}" title="{name}" height="360px" width="100%" sandbox="allow-scripts"></iframe>'
        if not structured:
            # the page itself lists the values or rows (_data_lines): drawn once, there
            return None
        values = record.get("values") if isinstance(record.get("values"), dict) else None
        if kind in ("Table", "Claim") and values:
            rows = list(_leaves(values).items())[: self.EMBED_ROWS]
            cells = "".join(
                f"<tr><th>{_html_line(part)}</th><td>{_html_line(short_text(leaf))}</td></tr>"
                for part, leaf in rows
            )
            more = _first_of(self.EMBED_ROWS, len(_leaves(values)), "values", tag=True)
            return f'<table class="cb-embed-values docutils"><tbody>{cells}</tbody></table>{more}'
        table = record.get("table") if isinstance(record.get("table"), dict) else None
        if kind in ("Table", "Claim") and table and isinstance(table.get("columns"), list):
            columns = [c for c in table["columns"] if isinstance(c, str)]
            units = table.get("units") if isinstance(table.get("units"), dict) else {}
            head = "".join(f"<th>{_html_line(_column_head(c, units))}</th>" for c in columns)
            body = "".join(
                "<tr>" + "".join(f"<td>{_html_line(cell)}</td>" for cell in row_cells(row, columns, table)) + "</tr>"
                for row in (table.get("rows") or [])[: self.EMBED_ROWS] if isinstance(row, dict)
            )
            more = _first_of(self.EMBED_ROWS, len(table.get("rows") or []), "rows", tag=True)
            return f'<table class="cb-embed-rows docutils"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>{more}'
        return None

    def _md_table_cb(self, href: str, record: dict, from_dir: str) -> Optional[tuple]:
        """Where a ``cb:`` link of a ``.md`` table goes on a page in *from_dir*, and its title: as the same link in prose; None when nowhere."""
        from chartbook import crosslinks
        from chartbook.config import stored_version_build

        link = crosslinks.link_from_href(href, require_kind=not stored_version_build())
        if link is None:
            return None
        resolved = self.resolve_cb_url(link, posixpath.join(from_dir, "page.md"), record["pipeline"])
        if resolved is None or resolved[0] is None:
            return None
        target, as_html = resolved
        return (target if as_html else re.sub(r"\.(?:md|ipynb)$", ".html", target)), self.part_title(link, record["pipeline"])

    def cited_by_section(self, record: dict, from_page: str) -> str:
        """Render a 'Cited By' Markdown section when other pages or claims link to *record*."""
        sources = record.get("cited_by") or []
        if not sources:
            return ""
        from_dir = posixpath.dirname(from_page) or "."
        lines = ["", "## Cited By", ""]
        for source_id in sources:
            src_rec = self.records.get(source_id)
            if src_rec is not None and not self.has_page(src_rec):
                lines.append(f"- {_code(source_id)}")
            elif src_rec is not None:
                try:
                    rel = posixpath.relpath(self.page_path(src_rec), from_dir)
                except KeyError:
                    rel = None
                # another's name: never read as markup. A pipeline's from the store is text already (_from_the_store), and made so twice it was "Rates and #44; Spreads"
                label = src_rec["name"] if _is_from_the_store(src_rec) else _as_text(src_rec.get("name") or source_id)
                lines.append(f"- [{label}]({rel}) ({_code(source_id)})" if rel else f"- {_code(source_id)}")
            elif ":site/" in source_id:
                pipe_part, _, page_rel = source_id.partition(":site/")
                if self.theme == "pipeline" and pipe_part == record.get("pipeline"):
                    # index_toc.md is a part of the front page, and no page of its own
                    rel = posixpath.relpath("index.md" if page_rel.lower() == "index_toc.md" else page_rel, from_dir)
                    lines.append(f"- [{page_rel}]({rel})")
                else:
                    lines.append(f"- `{source_id}`")
            else:
                lines.append(f"- `{source_id}`")
        return "\n".join(lines) + "\n"

    def reviews_section(self, record: dict) -> str:
        """Render a sanitized append-only 'Reviews' timeline section for *record*, newest first."""
        asset_id = record.get("id")
        if not isinstance(asset_id, str):
            return ""
        matched = [
            r for r in self.records.values()
            if isinstance(r, dict) and r.get("kind") == "Review" and r.get("asset") == asset_id
        ]
        if not matched:
            return ""
        from chartbook.reviews import newest_first, called, is_of, why_in_short

        lines = ["", "## Reviews", ""]
        for rev in newest_first(matched):
            scope = rev.get("scope") or "value"
            status = rev.get("status") or ("fresh" if rev.get("current") else "stale")
            # the words `chartbook audit` uses: a review of another hash is out of date
            stands = {"fresh": "current", "unbuilt": "not built", "unmatched": "not in this pipeline"}.get(status, "out of date")
            thash = str(rev.get("target_hash") or "")
            fields = rev.get("fields") if isinstance(rev.get("fields"), dict) else {}
            said = {key: _as_text(fields[key]) for key in sorted(fields) if fields[key] is not None}
            verdict = said.pop("verdict", "") or "Reviewed"
            if re.fullmatch("[a-z]+(_[a-z]+)+", str(fields.get("verdict") or "")):
                verdict = str(fields["verdict"]).replace("_", " ")  # `changes_requested`; any other is as its reviewer wrote it
            by = said.pop("reviewer", "") or "someone unnamed"
            said.pop("reviewed_at", None)
            given = _as_text(str(fields.get("reviewed_at") or "")[:10])  # its day
            who = ", ".join(one for one in (said.pop("role", ""), said.pop("reviewer_type", "")) if one)
            if scope == "pipeline":
                of = f"of the whole pipeline at {_code(thash.partition(':')[2].partition('@')[0][:7])}"
            else:
                of = f"of its {called(is_of(rev), str(record.get('kind')).lower())}"
            # Why it is out of date, as a model scored again, without the line that records it again
            about = None if rev.get("current") else why_in_short(rev)
            line = f"- **{verdict[:1].upper()}{verdict[1:]}** by {by}{f' ({who})' if who else ''}{f' on {given}' if given else ''}, {of}: {stands}"
            line += f" ({_as_text(about)})" if about else ""
            notes = [f"{_as_text(key)}: {value}" if key not in ("notes", "comment") else value for key, value in said.items()]
            lines.append(line + (f". {' · '.join(notes)}" if notes else ""))
        return "\n".join(lines) + "\n"

    def link_to_dataframe(self, record: dict, from_kind: str = "Dataframe") -> str:
        """The link to a dataframe's page from a page of the given kind, relative to that page.

        A dataframe page is at `cb/dataframes/<pipeline>/<name>.md`, a chart
        page at `cb/charts/<pipeline>.<name>.md`, a model page at
        `cb/models/<pipeline>/<name>.md`; the same in both themes.
        """
        target = f"{_slug(record['pipeline'])}/{_local_name(record)}.md"
        if from_kind == "Dataframe":
            return f"../{target}"
        if from_kind == "Model":
            return f"../../dataframes/{target}"
        return f"../dataframes/{target}"

    # --- the pages ---------------------------------------------------------

    def dataframe_page(self, record_id: str) -> str:
        """The Markdown page of one dataframe, from its record and the files it names."""
        from chartbook.sitefiles import download_link, downloadable, not_built, not_built_text

        record = self.records[record_id]
        if (record.get("location") or {}).get("kind") == "store":
            return self._asset_hub(record)
        pipeline = self.records[record["pipeline"]]
        base_dir = Path(pipeline["location"]["value"])
        environment = self._environment(base_dir)
        location = record.get("location") or {}
        dataframe_manifest = self._dataframe_manifest(record, base_dir)
        unbuilt = not_built(record)
        if location.get("kind") in ("table", "query"):
            recorded = record.get("glimpse")
            glimpse = recorded if isinstance(recorded, str) else _source_glimpse(record, base_dir)
            span = record.get("date_range") or {}
            first, last = span.get("first"), span.get("last")
            freshness = [_freshness("Data updated", location.get("modified_at"))]
        elif unbuilt:
            # Declared and not built yet: the provenance panel says so too.
            # The glimpse is shown as code, so this is plain text, and there
            # are no dates to give
            glimpse = not_built_text(path=location.get("path", ""), command="chartbook run")
            first, last = None, None
            freshness = []
        else:
            resolved = location.get("resolved_path") or str(base_dir / location.get("path", ""))
            # What the index recorded when it described the file (chartbook.index): a
            # version rendered from the store has the record and not the data. A record
            # that says nothing is read as data.load() reads it: its format and the
            # reader's options are the record's
            recorded = record.get("glimpse")
            if isinstance(recorded, str):
                glimpse = recorded
            else:
                from chartbook import hashing

                found = hashing.find_files(resolved) if hashing.is_pattern(resolved) else None
                has_local_files = Path(resolved).exists() or bool(found and found.files)
                if (record.get("content_hash") or record.get("definition_hash")) and not has_local_files:
                    # A version laid out without its data, from a snapshot whose index recorded no glimpse (ChartBook 0.4);
                    # a table or query has a definition hash, and its parquet is not laid out either
                    glimpse = NO_GLIMPSE_RECORDED
                else:
                    glimpse = get_dataframe_glimpse(Path(resolved), record.get("format"), record.get("read_options"))
            dates = record.get("last_dates")
            if isinstance(dates, dict) and isinstance(dates.get("min"), str) and isinstance(dates.get("max"), str):
                first, last = dates["min"], dates["max"]
            else:
                try:
                    first, last = _most_recent_valid_datapoints(
                        Path(resolved),
                        record.get("date_col", ""),
                        size_threshold_mb=self.size_threshold,
                        format=record.get("format"),
                        read_options=record.get("read_options"),
                    )
                except (Exception, pl.exceptions.PanicException):  # noqa: BLE001 - as the generator does: a page, not a crash
                    first, last = None, None
            freshness = [_freshness("Data updated", location.get("modified_at"))]
        # The glimpse is shown as code; a record from the store is anyone's text, so the fence outruns any run of backticks in it
        longest = max((len(run) for run in re.findall(r"`+", str(glimpse))), default=0)
        template = environment.from_string(_DATAFRAME_PAGE)
        page = template.render(
            dataframe_manifest,
            glimpse_fence="`" * max(3, longest + 1),
            # Our own sentence is a paragraph; anything else is the data's text, shown as code
            glimpse_note=glimpse if glimpse == NO_GLIMPSE_RECORDED else "",
            write_up=self._write_up(record, base_dir, environment),
            provenance=self._panel(record_id, self.page_path(record)),
            dataframe_manifest=dataframe_manifest,
            link_to_dataframe_docs=self.link_to_dataframe(record),
            dataframe_id=_local_name(record),
            pipeline_id=record["pipeline"],
            pipeline_manifest=self._pipeline_manifest(pipeline),
            pipeline_page_link=self.pipeline_page_link(record),
            # A date that is not known is not shown, rather than said "None"
            most_recent_data_min="" if first is None else first,
            most_recent_data_max="" if last is None else last,
            dot_or_dotdot="../..",
            dataframe_glimpse=glimpse,
            parts=_parts(record),
            # Only a file the build copies for download is linked
            enable_data_download=self.enable_data_download and downloadable(record),
            **download_link(record),
            freshness=[fact for fact in freshness if fact],
        )
        return page + self.reviews_section(record) + self.cited_by_section(record, self.page_path(record))

    def chart_page(self, record_id: str) -> str:
        """The Markdown page of one chart, from its record, its dataframe's record and the write-up.

        The chart's HTML is not read: the page embeds it by its path under
        the site, and the build copies the file there. "Chart updated" is
        the chart file's ``modified_at``; "Data updated" is its dataframe's,
        which for a table or query is the engine file's.
        """
        from chartbook.sitefiles import download_link, downloadable

        record = self.records[record_id]
        if (record.get("location") or {}).get("kind") == "store":
            return self._asset_hub(record)
        pipeline = self.records[record["pipeline"]]
        base_dir = Path(pipeline["location"]["value"])
        environment = self._environment(base_dir)
        dataframe = self._input_dataframe(record)
        location = record.get("location") or {}
        pipeline_manifest = self._pipeline_manifest(pipeline)
        chart_manifest = self._chart_manifest(record, dataframe)
        # The chart listing's date is the one time on the site in the build
        # machine's local time, with no zone named: ABlog publishes a post
        # dated before its next local midnight, and keeps any later one as a
        # draft, out of every listing. A chart written in the evening west of
        # UTC is dated tomorrow in UTC. A time still to come (a skewed clock,
        # copied times, a commit dated ahead) is taken as now, for the same reason
        chart_updated = _as_utc(location.get("modified_at") or pipeline.get("code_changed_at"))
        chart_updated = min(chart_updated or datetime.now(timezone.utc), datetime.now(timezone.utc))
        chart_date = chart_updated.astimezone().strftime("%Y-%m-%d %H:%M:%S")
        if dataframe is not None:
            dataframe_manifest = self._dataframe_manifest(dataframe, base_dir)
            data_updated = (dataframe.get("location") or {}).get("modified_at")
            link_to_dataframe_docs = self.link_to_dataframe(dataframe, from_kind="Chart")
            dataframe_id = _local_name(dataframe)
        else:
            dataframe_manifest, data_updated, link_to_dataframe_docs, dataframe_id = {}, None, "", ""
        freshness = [
            _freshness("Chart updated", location.get("modified_at")),
            _freshness("Data updated", data_updated),
        ]
        depends_on_inputs = self._chart_inputs(record, self.page_path(record))
        from chartbook import chartwords
        from chartbook.config import untrusted_source
        from chartbook.provenance import drawn_from, sources_line
        from chartbook.sitefiles import TABLE_FILES, not_built, not_built_text

        chart_ext = Path(location.get("path", "") or ".html").suffix.lower() or ".html"
        chart_kind = TABLE_FILES.get(chart_ext, "html")
        if untrusted_source():
            if chart_ext == ".svg":
                chart_kind = "svg_withheld"
            elif chart_kind == "pdf":
                chart_kind = "pdf_link"
        # What the page says where it has no chart to show, nor a file to link to
        chart_said = None
        if chart_kind == "svg_withheld":
            preview = record.get("preview_path")
            held = isinstance(preview, str) and bool(preview) and (base_dir / preview).is_file()
            chart_said = self._svg_withheld(record if held else {**record, "preview_path": None, "stored": None}, "../../")
        elif chart_kind != "html" and not_built(record):
            chart_said = not_built_text(path=_code(location.get("path", "")), command="`chartbook run`")
        template = environment.from_string(_CHART_PAGE)
        page = template.render(
            chart_manifest,
            tag_pages=self._tag_pages(chart_manifest.get("tags")),
            write_up=self._write_up(record, base_dir, environment),
            provenance=self._panel(record_id, self.page_path(record)),
            chart_manifest=chart_manifest,
            chart_id=_local_name(record),
            chart_ext=chart_ext,
            chart_kind=chart_kind,
            chart_said=chart_said,
            chart_sources=drawn_from(record, self.records)["sources"],
            sources_line=sources_line(record, self.records),
            caption=record.get("caption") if isinstance(record.get("caption"), str) else None,
            lines_said=_as_text(chartwords.lines_said(record)),
            dataframe_id=dataframe_id,
            dataframe_manifest=dataframe_manifest,
            depends_on_inputs=depends_on_inputs,
            link_to_dataframe_docs=link_to_dataframe_docs,
            pipeline_id=record["pipeline"],
            pipeline_manifest=pipeline_manifest,
            path_to_html_chart_unix=base_dir / Path(location.get("path", "")),
            pipeline_page_link=self.pipeline_page_link(record),
            freshness=[fact for fact in freshness if fact],
            chart_date=chart_date,
            dot_or_dotdot="..",
            # Its dataframe's manifest is on the page, with a download only of a file the build copies
            enable_data_download=self.enable_data_download and dataframe is not None and downloadable(dataframe),
            **(download_link(dataframe) if dataframe is not None else {}),
        )
        return page + self.reviews_section(record) + self.cited_by_section(record, self.page_path(record))

    def model_page(self, record_id: str) -> str:
        """The Markdown page of one model, from its record, its inputs' records and the write-up.

        Everything on the page is in the record: scores, versions, files,
        what it was trained on (its ``inputs``), and whether it is out of
        date (``stale_inputs``). The notice's "now" hashes are the inputs'
        own facts: a local dataframe's ``content_hash``, another pipeline's
        pin in ``pinned_inputs``. The model's bytes are never read.
        """
        record = self.records[record_id]
        if (record.get("location") or {}).get("kind") == "store":
            return self._asset_hub(record)
        pipeline = self.records[record["pipeline"]]
        base_dir = Path(pipeline["location"]["value"])
        environment = self._environment(base_dir)
        location = record.get("location") or {}
        name = _local_name(record)
        kept = record.get("versions") or []
        versions = [
            {
                "name": version["version"],
                "made": f"{version['made_at'][:10]} {version['made_at'][11:16]} UTC",
                "commit": version["commit"][:7],
                "labels": ", ".join(f"`{label}`" for label in version.get("labels", [])),
                "metrics": {k: _format_metric(v) for k, v in (version.get("metrics") or {}).items()},
            }
            for version in reversed(kept)
        ]
        template = environment.from_string(_MODEL_PAGE_HEAD + "{{ write_up }}" + _MODEL_PAGE_TAIL)
        model_manifest = self._model_manifest(record)
        page = template.render(
            model_manifest,
            write_up=self._write_up(record, base_dir, environment),
            provenance=self._panel(record_id, self.page_path(record)),
            model_manifest=model_manifest,
            model_id=name,
            model_name=record.get("name", name),
            link_to_model_docs=f"../../models/{_slug(record['pipeline'])}/{name}.md",
            pipeline_id=record["pipeline"],
            pipeline_manifest=self._pipeline_manifest(pipeline),
            pipeline_page_link=self.pipeline_page_link(record),
            dot_or_dotdot="../..",
            metrics={k: _format_metric(v) for k, v in (record.get("metrics") or {}).items()},
            versions=versions,
            version_metrics=sorted({k for version in kept for k in (version.get("metrics") or {})}),
            trained_on=self._trained_on(record, self.page_path(record)),
            staleness=self._staleness(record),
            model_files=[
                {"path": file["path"], "size": _format_size(file["size_bytes"])}
                for file in record.get("files") or []
            ],
            freshness=[fact for fact in [_freshness("Model updated", location.get("modified_at"))] if fact],
        )
        return page + self.reviews_section(record) + self.cited_by_section(record, self.page_path(record))

    def files_page(self, record_id: str) -> str:
        """The Markdown page of one files asset, from its record and the write-up.

        Its files are as the record lists them: how many, how large, of
        which types, and the first :data:`FILES_SHOWN`. The one file read is
        the one previewed, the first the record lists that a preview can
        show, and only its first few KB (:func:`chartbook.files.preview_of`).
        """
        from chartbook.sitefiles import not_built_text, thumbnail_path

        record = self.records[record_id]
        if (record.get("location") or {}).get("kind") == "store":
            return self._asset_hub(record)
        pipeline = self.records[record["pipeline"]]
        base_dir = Path(pipeline["location"]["value"])
        environment = self._environment(base_dir)
        location = record.get("location") or {}
        name = _local_name(record)
        preview = self.files_preview(record)
        if preview is not None:
            src = "../" * self.files_page_path(record).count("/") + thumbnail_path(record, preview)
            preview = dict(preview, path=_code(preview["path"]))
            if preview["kind"] == "image":
                preview["src"] = src
                preview["alt"] = _as_text(Path(preview["file"]).name)
            else:
                longest = max((len(run) for run in re.findall(r"`+", preview["text"])), default=0)
                preview["fence"] = "`" * max(3, longest + 1)
        template = environment.from_string(_FILES_PAGE_HEAD + "{{ write_up }}" + _FILES_PAGE_TAIL)
        files_manifest = self._files_manifest(record)
        page = template.render(
            files_manifest=files_manifest,
            write_up=self._write_up(record, base_dir, environment),
            provenance=self._panel(record_id, self.page_path(record)),
            files_id=name,
            files_name=record.get("name", name),
            link_to_files_docs=f"../../files/{_slug(record['pipeline'])}/{name}.md",
            pipeline_id=record["pipeline"],
            pipeline_manifest=self._pipeline_manifest(pipeline),
            pipeline_page_link=self.pipeline_page_link(record),
            dot_or_dotdot="../..",
            listing=_listing(record),
            not_built=not_built_text(path=_code(location.get("path", "")), command="`chartbook run`"),
            preview=preview,
            freshness=[fact for fact in [_freshness("Files updated", location.get("modified_at"))] if fact],
        )
        return page + self.reviews_section(record) + self.cited_by_section(record, self.page_path(record))

    def files_preview(self, record: dict) -> Optional[dict]:
        """What a files asset's page previews, from the files its record lists (:func:`chartbook.files.preview_of`)."""
        from chartbook import hashing
        from chartbook.files import listing_root, preview_of

        resolved = (record.get("location") or {}).get("resolved_path")
        if not resolved or not record.get("content_hash"):
            return None
        # Only where the files are: an absent folder's listing root would be its parent, another asset's files
        found = (
            preview_of(record.get("files") or [], listing_root(resolved))
            if hashing.is_pattern(resolved) or Path(resolved).exists()
            else None
        )
        if found is not None:
            return found
        # The files are not here (a version laid out from the store without
        # its data): the text the index recorded when it had them, if any
        recorded = record.get("preview")
        if (
            isinstance(recorded, dict) and recorded.get("kind") == "text"
            and isinstance(recorded.get("text"), str) and isinstance(recorded.get("path"), str)
        ):
            return {"path": recorded["path"], "kind": "text", "text": recorded["text"]}
        return None

    def _files_manifest(self, record: dict) -> dict:
        """The files asset as the templates read it: its declared fields and its path."""
        skip = {"kind", "version", "id", "ref", "pipeline", "location", "content_hash", "size_bytes",
                "file_count", "extensions", "files", "docs", "spec_hash", "links_out", "cited_by"}
        shown = {key: value for key, value in record.items() if key not in skip}
        shown["path"] = (record.get("location") or {}).get("path", "")
        return shown

    def _data_lines(self, record: dict) -> list:
        """A claim's or table's data as its page lists it: its values (TOML or inline), or its keyed CSV rows.

        Values as the React pages show them (:mod:`chartbook.writers.values`):
        a group flattened by ``/``, an estimate one row with its unit and
        details. Each value row, and each keyed row, has the id of its part
        (``ols/beta``, ``full/1``), where a link to it lands.
        """
        from chartbook.writers import values as values_mod

        lines: list = []
        # Structured values (TOML / inline)
        values = record.get("values")
        if isinstance(values, dict) and values:
            rows = [values_mod.value_row(part, leaf) for part, leaf in values_mod.leaves(values)]
            body = "".join(
                f'<tr id="{_html_line(row["part"])}"><td><code>#{_html_line(row["part"])}</code></td>'
                f'<td>{_html_line(row["value"])}</td><td>{_html_line(row["unit"])}</td>'
                f'<td>{_html_line(" · ".join(row["details"]))}</td></tr>'
                for row in rows
            )
            lines += [
                "## Values", "",
                _one_html_line(
                    '<table class="cb-values docutils"><thead><tr><th>Key</th><th>Value</th><th>Unit</th><th>Details</th></tr>'
                    f"</thead><tbody>{body}</tbody></table>"
                ),
                "",
            ]

        # Keyed CSV table
        table = record.get("table")
        if isinstance(table, dict) and table.get("columns"):
            cols = [c for c in table["columns"] if isinstance(c, str)]
            units_map = table.get("units") if isinstance(table.get("units"), dict) else {}
            key_cols = values_mod.key_columns(table)
            keyed = ", ".join(_code(c) for c in key_cols)
            lines += [f"## Table (keyed by {keyed})" if keyed else "## Table", ""]
            head = "".join(f"<th>{_html_line(_column_head(c, units_map))}</th>" for c in cols)
            body = "".join(
                (f'<tr id="{_html_line(values_mod.row_key(row, key_cols))}">' if key_cols else "<tr>")
                + "".join(f"<td>{_html_line(cell)}</td>" for cell in values_mod.row_cells(row, cols, table))
                + "</tr>"
                for row in (table.get("rows") or [])[:PAGE_ROWS] if isinstance(row, dict)
            )
            lines += [
                _one_html_line(f'<table class="cb-rows docutils"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'),
                "",
            ]
            more = _first_of(PAGE_ROWS, len(table.get("rows") or []), "rows")
            if more:
                lines += [more, ""]

        return lines

    def table_page(self, record_id: str) -> str:
        """The Markdown page of one table: drawn as its embeds draw it, its data, where it comes from, and who cites it.

        A ``.tex`` table is drawn from its IR, a table's own file (HTML,
        picture, PDF) as :meth:`drawn_html` shows it, a structured one from its
        values or rows; under it the data, the files it is made from, what
        it depends on, its write-up, reviews and the pages that cite it.
        """
        from chartbook.crosslinks import EmbedBudget

        record = self.records[record_id]
        if (record.get("location") or {}).get("kind") == "store":
            return self._asset_hub(record)
        pipeline = self.records[record["pipeline"]]
        base_dir = Path(pipeline["location"]["value"])
        environment = self._environment(base_dir)
        from_page = self.page_path(record)
        from_dir = posixpath.dirname(from_page) or "."
        name = _local_name(record)
        lines = [f"# Table: `{record['id']}` — {_as_text(record.get('name') or name)}", ""]
        if record.get("description"):
            lines += [_as_text(record["description"]), ""]
        if record.get("tags"):
            lines += ["**Tags:** " + ", ".join(_code(t) for t in record["tags"]), ""]
        drawn = self.drawn_html(record, from_dir, structured=False)
        if drawn:
            lines += [_one_html_line(f'<figure class="cb-embed cb-table">{drawn}</figure>'), ""]
        data = self._data_lines(record)
        if data:
            lines += data
        write_up = self._write_up(record, base_dir, environment, budget=EmbedBudget())
        if write_up:
            lines += ["## Notes", "", write_up, ""]
        location = record.get("location") or {}
        source = [
            (label, value) for label, value in (
                ("File", location.get("path")), ("Data", record.get("data_path")), ("Preview", record.get("preview_path")),
            ) if isinstance(value, str) and value
        ]
        if source or record.get("content_hash"):
            lines += ["## Source", "", "| Field | Value |", "|---|---|"]
            lines += [f"| {label} | {_code(value)} |" for label, value in source]
            if record.get("content_hash"):
                lines.append(f"| Checksum | {_code(record['content_hash'])} |")
            lines += [""]
        inputs = record.get("inputs") or []
        if inputs:
            lines += ["## Depends On", ""]
            for inp in inputs:
                target = self.records.get(inp)
                try:
                    rel = posixpath.relpath(self.page_path(target), from_dir) if target is not None else None
                except KeyError:
                    rel = None
                lines.append(f"- [{_as_text(target.get('name') or inp)}]({rel}) ({_code(inp)})" if rel else f"- {_code(inp)}")
            lines += [""]
        revs = self.reviews_section(record)
        if revs:
            lines += [revs.strip("\n"), ""]
        cited = self.cited_by_section(record, from_page)
        if cited:
            lines += [cited.strip("\n"), ""]
        return "\n".join(lines) + "\n"

    def claim_page(self, record_id: str) -> str:
        """The Markdown page of one claim: rendered body, values/table, derived_from, cited_by, and hashes."""
        record = self.records[record_id]
        if (record.get("location") or {}).get("kind") == "store":
            return self._asset_hub(record)
        pipeline = self.records[record["pipeline"]]
        base_dir = Path(pipeline["location"]["value"])
        environment = self._environment(base_dir)
        from_page = self.page_path(record)
        name = _local_name(record)
        title = _as_text(record.get("name") or name)
        lines = [f"# Claim: `{record['id']}` — {title}", ""]
        if record.get("description"):
            lines += [_as_text(record["description"]), ""]
        if record.get("tags"):
            lines += ["**Tags:** " + ", ".join(f"{_code(t)}" for t in record["tags"]), ""]
        from chartbook.crosslinks import EmbedBudget

        budget = EmbedBudget()  # the body and the write-up are one page: it draws so many embeds in all
        body_raw = record.get("body") or ""
        if body_raw:
            body_rewritten = self.rewrite_cb(body_raw, from_page, record["pipeline"], owner_claim=name, budget=budget)
            lines += [body_rewritten, ""]

        lines += self._data_lines(record)

        # Extended write-up
        write_up = self._write_up(record, base_dir, environment, budget=budget)
        if write_up:
            lines += ["## Notes", "", write_up, ""]

        # Derived From
        inputs = record.get("inputs") or []
        if inputs:
            from_dir = posixpath.dirname(from_page) or "."
            lines += ["## Derived From", ""]
            for inp in inputs:
                target = self.records.get(inp)
                if target is not None:
                    try:
                        rel = posixpath.relpath(self.page_path(target), from_dir)
                        lines.append(f"- [{_as_text(target.get('name') or inp)}]({rel}) (`{inp}`)")
                    except KeyError:
                        lines.append(f"- `{inp}`")
                else:
                    lines.append(f"- `{inp}`")
            lines += [""]

        # Verifiers
        verifiers = record.get("verified_by") or []
        if verifiers:
            lines += ["## Verifiers", ""]
            for v in verifiers:
                if isinstance(v, dict):
                    tool = _as_text(v.get("tool", ""))
                    if v.get("tool") == "lean":
                        target_lbl = f"{v.get('file', '')}::{v.get('theorem', '')}"
                    elif v.get("tool") == "command":
                        target_lbl = str(v.get("run", ""))
                    else:
                        target_lbl = str(v.get("target", ""))
                    note_txt = f" — {_as_text(v['note'])}" if v.get("note") else ""
                    lines.append(f"- `{tool}`: {_code(target_lbl)}{note_txt}")
            lines += [""]

        # Hashes & provenance
        lines += ["## File", "", "| Field | Value |", "|---|---|"]
        loc = record.get("location") or {}
        if loc.get("data_format"):
            lines.append(f"| Format | `{loc['data_format']}` |")
        if loc.get("path"):
            lines.append(f"| File | `{loc['path']}` |")
        if record.get("content_hash"):
            lines.append(f"| Checksum | `{record['content_hash']}` |")
        lines += [""]

        revs = self.reviews_section(record)
        if revs:
            lines += [revs.strip("\n"), ""]
        cited = self.cited_by_section(record, from_page)
        if cited:
            lines += [cited.strip("\n"), ""]
        return "\n".join(lines) + "\n"

    def pipeline_page(self, pipeline_id: str) -> str:
        """The Markdown page of one pipeline, from its record, its assets' records and the files they name.

        In the pipeline theme this is the site's front page: the README's
        text under the theme's `index.md`, with the tables of contents made
        from the records (notebooks, notes, dataframes, models, by name) and
        from the pipeline's own site pages (`site_pages`; `index_toc.md`
        among them is read and merged in). In a catalog it is the pipeline's
        README page, with its repository and site named above the text.
        Either way it lists the pipelines it depends on, with what each is
        pinned to (:meth:`_dependencies`).
        """
        pipeline = self.records[pipeline_id]
        if (pipeline.get("location") or {}).get("kind") == "store":
            return self._from_the_store_page(pipeline)
        base_dir = Path(pipeline["location"]["value"])
        readme = self._readme_with_pictures(pipeline, base_dir, self._readme_lines(pipeline, base_dir))
        environment = self._environment(base_dir)
        dependencies = self._dependencies(pipeline, self.pipeline_page_path(pipeline))
        from chartbook.crosslinks import EmbedBudget

        budget = EmbedBudget()  # index_toc.md and the README are one page: it draws so many embeds in all
        if self.theme == "catalog":
            readme_text = self.rewrite_cb(_readme_body(readme), self.pipeline_page_path(pipeline), pipeline_id, budget=budget)
            repo_url, site_url = pipeline.get("repo_url", ""), pipeline.get("site_url", "")
            page = f"# `{pipeline_id}` {pipeline.get('name', '')} \n\n " + (
                f'Pipeline GitHub Repo <a href="{repo_url}">{repo_url}.</a>\n\n\n'
                + (f'Pipeline Web Page <a href="{site_url}">{site_url}.</a>\n\n\n' if site_url and not site_url.startswith("file:") else "")
                + readme_text
            )
            if dependencies:
                page += "\n\n" + environment.get_template("pipeline_dependencies.md").render(dependencies=dependencies)
            return page
        own = [self.records[i] for i in pipeline.get("assets", []) if i in self.records]
        notebooks = sorted((r for r in own if r["kind"] == "Notebook"), key=_local_name)
        notes = sorted((r for r in own if r["kind"] == "Note"), key=_local_name)
        slug = _slug(pipeline_id)
        site_pages = pipeline.get("site_pages") or []
        index_toc_content = ""
        if "index_toc.md" in site_pages and (pipeline.get("site_dir") or {}).get("resolved_path"):
            from chartbook.config import untrusted_source
            from chartbook.hashing import escapes

            site_root = Path(pipeline["site_dir"]["resolved_path"])
            toc_path = site_root / "index_toc.md"
            if not untrusted_source() or escapes(toc_path, site_root) is None:
                # its cb: links and embeds, as any page's (it is put in this page, above the README)
                index_toc_content = self.rewrite_cb(toc_path.read_text(encoding="utf-8"), self.pipeline_page_path(pipeline), pipeline_id, budget=budget)
        readme_text = self.rewrite_cb(_readme_body(readme), self.pipeline_page_path(pipeline), pipeline_id, budget=budget)
        from chartbook.sitefiles import _a_site_page

        template = environment.get_template("index.md")
        return template.render(
            pipeline_manifest=self._pipeline_manifest(pipeline),
            dataframe_file_list=[self.dataframe_page_path(r) for r in self.records.values() if r["kind"] == "Dataframe"],
            model_file_list=[self.model_page_path(r) for r in self.records.values() if r["kind"] == "Model"],
            files_file_list=[self.files_page_path(r) for r in self.records.values() if r["kind"] == "File"],
            table_file_list=[self.table_page_path(r) for r in self.records.values() if r["kind"] == "Table"],
            claim_file_list=[self.claim_page_path(r) for r in self.records.values() if r["kind"] == "Claim"],
            readme_text=readme_text,
            pipeline_page_link="./index.md",
            dot_or_dotdot="cb",
            pipeline_id=pipeline_id,
            notebook_list=[
                f"{' '.join(str(r.get('name') or _local_name(r)).split())} <cb/notebooks/{slug}/{Path((r.get('location') or {}).get('path', '')).stem}>"
                for r in notebooks
            ],
            notes_list=[f"cb/{_local_name(r)}.md" for r in notes],
            # The theme's front page lists the pipeline's own pages, but not
            # the two it merges or replaces at the root, nor build config/templates
            site_pages_list=[
                p for p in site_pages
                if ("/" in p or p.lower() not in ("index_toc.md", "index.md")) and _a_site_page(Path(p))
            ],
            index_toc_content=index_toc_content,
            show_code_updated=True,
            freshness=[fact for fact in [_freshness("Code updated", pipeline.get("code_changed_at"))] if fact],
            version=_laid_out_version(pipeline),
            dependencies=dependencies,
        )

    # --- the assistant file --------------------------------------------------

    #: The assistant file's name, at the site's root beside `index.json`
    ASSISTANT_FILE = ASSISTANT_FILE

    #: The kinds the assistant file lists, under these headings, in this order
    ASSISTANT_SECTIONS = (
        ("Pipeline", "Pipelines"), ("Dataframe", "Dataframes"), ("Chart", "Charts"), ("Table", "Tables"),
        ("Model", "Models"), ("File", "Files"), ("Claim", "Claims"),
    )

    #: How many versions of a pipeline the assistant file lists, newest first;
    #: the versions page lists them all
    ASSISTANT_VERSIONS = 10

    def versions_page(self, record: dict) -> tuple:
        """Where every version of a pipeline is listed, relative to the site's root, and what the link says."""
        return "cb/versions.html", "the versions page"

    def assistant_file(self) -> str:
        """The site as an assistant reads it: one line per pipeline, dataframe, chart, table, model, files asset and claim, with where its page is.

        In the llms.txt form: the site's name as the title, what it is as the
        summary, then a list per kind, each line ``- [name](page): `ID`.
        “Description”``, every link relative to the site's root, where the
        file is. In a catalog, each pipeline's line has its newest versions
        under it, each linking the version site's own assistant file. The
        records in full are in ``index.json`` beside it.

        What a record's owner wrote (a name, a description) is one line,
        with what would start a link, an autolink or code escaped, and a
        description is always in quotation marks after words of the file's
        own, so that it never starts a line: it can make no heading, list
        or link of its own, and reads as the owner's words. The summary is
        the file's own words only.
        """
        raw = {record["id"]: record for record in self.index.get("records", []) if isinstance(record, dict) and "id" in record}
        shown = {kind: sorted((r for r in self.records.values() if r["kind"] == kind and r.get("current", True)), key=lambda r: r["id"]) for kind, _ in self.ASSISTANT_SECTIONS}
        catalog = next((r for r in self.records.values() if r["kind"] == "Catalog"), None)
        about = []
        if self.theme == "catalog":
            own = raw.get(catalog["id"], {}) if catalog else {}
            title = _one_line(own.get("name") or "") or "ChartBook catalog"
            count = len(shown["Pipeline"])
            every = [s for r in shown["Pipeline"] for s in r.get("snapshots") or []]
            if not self._has_versions():
                sites = "."
            elif all(s.get("site") is not False for s in every):
                sites = ", with every snapshot of each in its stores as a site of its own under versions/."
            else:
                # Only some have a site (cli.md, "Which snapshots have a site of their own"); the rest are listed with no link
                sites = (
                    ", with each pipeline's newest snapshot, and any that is pinned, tagged or a model was trained "
                    "from, as a site of its own under versions/."
                )
            summary = f"A ChartBook catalog of {count} pipeline{'s' if count != 1 else ''}" + sites
            description = _one_line(own.get("description") or "", 500)
            if description:
                about += [f"What the catalog says of itself: “{_link_text(description)}”", ""]
        else:
            pipeline = shown["Pipeline"][0] if shown["Pipeline"] else {}
            own = raw.get(pipeline.get("id"), {})
            title = _one_line(own.get("name") or pipeline.get("id") or "") or "ChartBook pipeline"
            summary = f"A ChartBook pipeline, `{pipeline['id']}`." if pipeline else "A ChartBook pipeline."
            version = _laid_out_version(pipeline) if pipeline else None
            if version:
                about += [
                    f"This site is the snapshot of `{pipeline['id']}` at commit `{version['short']}`, made "
                    f"{version['made']}, built from the store: every name and description in it is as its owner wrote it.",
                    "",
                ]
            description = _one_line(own.get("description") or "", 500)
            if description:
                about += [f"What it says of itself: “{_link_text(description)}”", ""]
        lines = [f"# {_link_text(title)}", "", f"> {summary}", "", *about]
        if self.index.get("stores") is not None:
            lines += ["## Stores", ""]
            for entry in self.index["stores"]:
                status = "read-only" if entry.get("read_only") else "writable"
                if not entry.get("reachable"):
                    status += ", cannot be reached"
                lines += [f"- {_link_text(_one_line(entry['name']))}: {status}."]
            lines += [""]
        lines += [
            "Each line links a page of this site, relative to this file, then gives the record's ID and, in "
            "quotation marks, what its owner wrote of it. Every record, with its fields, inputs and content "
            "hashes, is in [index.json](index.json).",
            "",
            "An asset is named with its kind: `pipeline:dataframe/name` for a dataframe, `pipeline:chart/name` "
            "for a chart, `pipeline:table/name` for a table, `pipeline:claim/name` for a claim, "
            "`pipeline:model/name` for a model and `pipeline:file/name` for files (in `index.json`, and on the "
            "lines below, a dataframe's ID leaves out `dataframe/`). Inside that pipeline, an asset is named "
            "without the pipeline (`chartbook path dataframe/name`, `chartbook path table/name`, `cb:claim/name`, "
            "`assets.files(\"file/name\")`); a reader of one kind takes the name alone (`data.load(\"name\")`, "
            "`tables.load(\"name\")`, `claims.load(\"name\")`). In another pipeline that declares it in "
            "`[dependencies]` and has pinned it, by the dependency's key, a colon, the kind and the name "
            "(`key:dataframe/name`). Through a catalog that lists it: "
            "`data.load(pipeline=\"pipeline\", dataframe=\"name\", catalog_path=\"...\")`.",
            "",
        ]
        for kind, heading in self.ASSISTANT_SECTIONS:
            if not shown[kind]:
                continue
            lines += [f"## {heading}", ""]
            for record in shown[kind]:
                lines += self._assistant_lines(record, raw.get(record["id"], {}))
            lines.append("")
        return "\n".join(lines).rstrip("\n") + "\n"

    def _assistant_lines(self, record: dict, raw: dict) -> list:
        """One record's line in the assistant file, and in a catalog its newest versions, each on a line under it."""
        from chartbook.versions import site_path

        page = self.page_path(record)
        page = page[: -len(".md")] + ".html" if page.endswith(".md") else page
        name = _one_line(raw.get("name") or "") or _local_or_id(record)
        line = f"- [{_link_text(name)}]({page}): `{record['id']}`."
        description = _one_line(raw.get("description") or "", 300)
        if _is_from_the_store(record):
            line += " The catalog shows its stored snapshots."
            if description:
                line += f" Its newest snapshot says: “{_link_text(description)}”"
        elif description:
            line += f" “{_link_text(description)}”"
        lines = [line]
        every = (record.get("snapshots") or []) if self.theme == "catalog" else []
        # Those with a site of their own: the newest, and any that is pinned or tagged
        listed = [entry for entry in every if entry.get("site") is not False]
        for entry in listed[: self.ASSISTANT_VERSIONS]:
            try:
                root = site_path(record["id"], entry["name"])
            except (KeyError, ValueError):
                continue
            made = f"{entry['made_at'][:10]} {entry['made_at'][11:19]} UTC"
            if entry.get("rendered", True):
                lines.append(f"  - Version `{entry['commit'][:7]}`, made {made}, store {_link_text(_one_line(entry.get('store', 'default')))}: [its llms.txt]({root}/{self.ASSISTANT_FILE})")
            else:
                lines.append(f"  - Version `{entry['commit'][:7]}`, made {made}, whose site could not be built: [why]({root}/index.html)")
        older = len(every) - min(len(listed), self.ASSISTANT_VERSIONS)
        if older > 0:
            word = "older" if len(listed) == len(every) else "more"
            where, said = self.versions_page(record)
            lines.append(f"  - {older} {word} version{'s' if older != 1 else ''}: [{said}]({where})")
        return lines

    # --- the catalog's own pages ---------------------------------------------

    #: The pages a catalog renders from its records, by path under the pages
    #: folder. `charts.md` and `contributing.md` are static files of the
    #: theme that the build copies; they are not rendered.
    CATALOG_PAGES = (
        "index.md", "cb/dataframes.md", "cb/tables.md", "cb/claims.md", "cb/models.md", "cb/files.md", "cb/pipelines.md", "cb/diagnostics.md",
        "cb/versions.md",
    )
    #: Of those, the lists that a catalog has only where some pipeline has one of that kind, by the kind
    LISTS_OF = {"cb/tables.md": "Table", "cb/claims.md": "Claim", "cb/models.md": "Model", "cb/files.md": "File"}

    def own_page_paths(self) -> list:
        """The site's own pages this writer renders besides the records': a catalog's pages; none for a pipeline site."""
        return self.catalog_page_paths() if self.theme == "catalog" else []

    def own_page(self, page_path: str) -> str:
        """One of :meth:`own_page_paths`."""
        return self.catalog_page(page_path)

    def catalog_page_paths(self) -> list:
        """The catalog pages this index has: the lists of :attr:`LISTS_OF` only where some pipeline has
        one of that kind, `cb/versions.md` only when some pipeline has a snapshot in the store."""
        kinds = {r["kind"] for r in self.records.values()}
        has_versions = self._has_versions()
        return (["cb/stores.md"] if self.index.get("stores") is not None else []) + [
            p for p in self.CATALOG_PAGES
            if (p not in self.LISTS_OF or self.LISTS_OF[p] in kinds)
            and (has_versions or p != "cb/versions.md")
        ]

    def _has_versions(self) -> bool:
        return any(r["kind"] == "Pipeline" and r.get("snapshots") for r in self.records.values())

    def _from_the_store_page(self, pipeline: dict) -> str:
        """The page of a pipeline the catalog shows from the store alone: what it is, and its versions."""
        from chartbook.versions import site_path

        # The record's text is already plain (see _from_the_store): never markup
        lines = [f"# `{pipeline['id']}` {pipeline.get('name', '')}", ""]
        lines.append(
            "The catalog shows this pipeline as its newest snapshot in the store records it, "
            "as its owner declared it ready."
        )
        lines.append("")
        snapshots = pipeline.get("snapshots") or []
        said = [
            (label, pipeline[key])
            for label, key in (("Maintainer", "maintainer"), ("Repository", "repo_url"), ("Web page", "site_url"))
            if pipeline.get(key)
        ]
        if pipeline.get("description") or said:
            lines += ["As its newest snapshot describes it:", ""]
        if pipeline.get("description"):
            lines += [pipeline["description"], ""]
        for label, value in said:
            shown = f'<a href="{value}">{value}</a>' if label != "Maintainer" else value
            lines += [f"{label}: {shown}", ""]
        if snapshots:
            newest = snapshots[0]
            made = f"{newest['made_at'][:10]} {newest['made_at'][11:16]} UTC"
            target = site_path(pipeline["id"], newest["name"])
            lines.append(
                f'The newest snapshot: <a href="../../{target}/index.html">`{newest["commit"][:7]}`, made {made}</a>. '
                f"Its notebooks, its write-ups and the pipeline’s own pages are in that snapshot’s site. "
                f"[Every version](../versions.md)."
            )
            if _as_text(newest.get("no_index")):
                # Said, and never as a pipeline that holds nothing: its assets are those the snapshot's own record lists
                lines += [
                    "",
                    f"**That snapshot’s index {_as_text(newest.get('no_index'))}**, so the catalog knows what it holds "
                    f"by ID alone, and shows each asset as the newest snapshot whose index describes it records it. "
                    f"An index is not recorded where a site’s build would refuse the pipeline’s `chartbook.toml` "
                    f"(`chartbook run --check` in its folder says what); one in a synced folder may not have arrived yet.",
                ]
            assets = self.from_the_store_assets(
                ("dataframe", "chart", "table", "claim", "model", "file"), self.pipeline_page_path(pipeline), pipeline["id"]
            )
            if assets:
                lines += ["", "What its newest snapshot holds:", ""]
                lines += [
                    f'- and {a["more"]} more, in <a href="{a["link"]}">the snapshot\'s site</a>'
                    if a.get("more")
                    else f'- <a href="{a["link"]}">{a["title"]}</a> · {a["kind"]} `{a["id"]}`'
                    for a in assets
                ]
            if pipeline.get("dependencies"):
                lines += ["", "## Dependencies", ""]
                for dependency in pipeline["dependencies"]:
                    commit = dependency.get("location", {}).get("commit")
                    name = dependency["id"]
                    version = self._version_site(name, commit, dependency.get("snapshot"))
                    link = "../" * self.pipeline_page_path(pipeline).count("/") + version[0] + "/index.html" if version else ""
                    label = f"{_as_text(name)} · {_as_text((commit or '')[:7])} · {_as_text(dependency.get('snapshot', ''))}"
                    lines += [f'- <a href="{link}">{label}</a>' if link else "- " + label]
            lines += [
                "",
                "## Versions",
                "",
                "Newest first. A snapshot that changed nothing is on the line of the one it matches. The newest "
                "snapshot has a site of its own, as has one that is pinned or tagged.",
                "",
            ]
            for group in self._version_groups(pipeline):
                line = "- " + self._version_words(pipeline, group[0], "../../")
                changed = self._changed_in(pipeline, group[-1], self.pipeline_page_path(pipeline))
                line += f"<br>{changed}" if changed else ""
                if len(group) > 1:
                    earlier = "; ".join(self._version_words(pipeline, entry, "../../") for entry in group[1:][:HISTORY_NAMED])
                    more = f"; and {len(group) - 1 - HISTORY_NAMED} more" if len(group) - 1 > HISTORY_NAMED else ""
                    line += (
                        f"<br>Nothing changed from {len(group) - 1} earlier snapshot{'s' if len(group) != 2 else ''}: "
                        f"{earlier}{more}"
                    )
                lines.append(line)
        else:
            lines.append("No snapshot of it is in the store yet.")
        return "\n".join(lines) + "\n"

    def _version_groups(self, pipeline: dict) -> list:
        """A pipeline's snapshots, newest first, in runs of the same content: each run's entries, newest first.

        A snapshot the index says differs in nothing from the one before it
        (``changes`` is 0, from :mod:`chartbook.hubs`) is in the run of
        that one. One that differs, or that could not be compared, ends
        the run.
        """
        groups: list = []
        joins = False  # whether the entry before this one, a newer snapshot, changed nothing from this one
        for entry in pipeline.get("snapshots") or []:
            if not isinstance(entry, dict) or not _is_commit(entry.get("commit")) or not _is_moment(entry.get("made_at")):
                continue
            if joins and groups:
                groups[-1].append(entry)
            else:
                groups.append([entry])
            joins = entry.get("changes") == 0 and not entry.get("details")
        return groups

    def _pinned_by(self) -> dict:
        """Which pipelines of the site pin each snapshot, by its pipeline, commit and time, as their records say."""
        pinned: dict = {}
        for record in self.records.values():
            if record.get("kind") != "Pipeline":
                continue
            for dependency in record.get("dependencies") or []:
                commit = (dependency.get("location") or {}).get("commit") if isinstance(dependency, dict) else None
                if commit and dependency.get("snapshot"):
                    pinned.setdefault((dependency.get("id"), commit, dependency["snapshot"]), []).append(record["id"])
        return pinned

    def _changed_in(self, pipeline: dict, entry: dict, from_path: str) -> str:
        """What a snapshot changed, by name, each linked to its page here with what of it changed: one line of HTML; empty where it changed nothing.

        The first few are on the line and the rest folded. An asset that its
        owner keeps out of the site is counted and not named.
        """
        if not isinstance(entry.get("changes"), int) or not entry["changes"]:
            return ""
        if self._changed is None:
            self._changed = {}
            for record in self.records.values():
                if (record.get("location") or {}).get("kind") != "store" or record.get("kind") == "Pipeline":
                    continue
                listed = [one for one in record.get("snapshots") or [] if isinstance(one, dict)]
                for now, before in zip(listed, [*listed[1:], {}]):
                    gone = now.get("present") is False and before.get("present") is True
                    if now.get("changed") or gone:
                        words = "no longer made" if gone else _as_text(now.get("words")) or "changed"
                        self._changed.setdefault((record.get("pipeline"), now.get("name")), []).append((record, words, gone))
        named = []
        for record, words, gone in self._changed.get((pipeline["id"], entry.get("name")), []):
            page = self.page_path(record).removesuffix(".md").removesuffix(".ipynb") + ".html"
            if self.has_page(record):
                link = posixpath.relpath(page, posixpath.dirname(from_path) or ".")
            elif gone:
                link = ""  # the snapshot's own site has no page of it either
            else:  # a note or a notebook: on the snapshot's own site, where it has one
                up = "../" * from_path.count("/")
                link = self._site_of(pipeline["id"], entry, up, page, _react_route(record))
            name = _as_text(record.get("name")) or _as_text(_local_name(record))
            named.append(f'<a href="{link}">{name}</a> ({words})' if link else f"{name} ({words})")
        more = entry["changes"] - len(named)
        shown, folded = named[:HISTORY_NAMED], named[HISTORY_NAMED:]
        line = "Changed: " + ", ".join(shown) if shown else f"{entry['changes']} changed"
        if folded:
            line += f"<details><summary>and {len(folded)} more</summary>{', '.join(folded)}</details>"
        if shown and more > 0:
            line += f"{'' if folded else ', '}and {more} more that this site does not show"
        return line

    def _version_words(self, pipeline: dict, entry: dict, prefix: str) -> str:
        """One snapshot as a list of versions says it: its commit and when it was made, linked to its site where it has one, then its store, tags and who pins it."""
        made = f"{entry['made_at'][:10]} {entry['made_at'][11:16]} UTC"
        label = f"`{entry['commit'][:7]}`, made {made}"
        link = self._site_of(pipeline["id"], entry, prefix)
        said = [f'<a href="{link}">{label}</a>' if link else label, _as_text(entry.get("store", "default"))]
        tags = [tag for tag in entry.get("tags") or [] if isinstance(tag, str)]
        if tags:
            said.append("tagged " + ", ".join(_as_text(tag) for tag in tags))
        pinned_by = sorted(self._pinned_by().get((pipeline["id"], entry["commit"], entry["made_at"]), []))
        if pinned_by:
            said.append("pinned by " + ", ".join(_as_text(owner) for owner in pinned_by))
        if _as_text(entry.get("no_index")):
            said.append(f"its index {_as_text(entry.get('no_index'))}")
        if let_through := _let_through(entry):
            said.append(let_through)
        return " · ".join(said)

    def from_the_store_assets(
        self,
        kinds: tuple,
        from_path: str,
        pipeline_id: Optional[str] = None,
        *,
        exclude_indexed: bool = False,
    ) -> list:
        """The assets of the pipelines shown from the store alone, as each one's newest snapshot lists them.

        Each is linked to its page in that snapshot's site, relative to the
        page at *from_path*, or to the page there that says why the site
        could not be built; one of a kind with no page (a notebook, a note)
        is left out. The title is the asset's name as text
        (:func:`_as_text`), else its name in its pipeline. At most
        :data:`chartbook.snapshot.STORED_ASSETS_SHOWN` of each pipeline's are
        listed, since anyone who can write to the store chose how many there
        are; then one entry with ``more``, how many are not, linked to the
        snapshot's site.

        :param kinds: The kinds to list, as a reference names them: ``dataframe``, ``chart``, ``table``, ``claim``, ``model``, ``file``.
        :param pipeline_id: Only this pipeline's; every one's by default.
        :returns: Each as ``{"kind", "id", "title", "pipeline", "link"}``, by pipeline, then kind, then name.
        """
        from chartbook.snapshot import STORED_ASSETS_SHOWN
        from chartbook.versions import site_path

        listed = []
        for pipeline in sorted((r for r in self.records.values() if _is_from_the_store(r)), key=lambda r: r["id"]):
            if pipeline_id is not None and pipeline["id"] != pipeline_id:
                continue
            newest = (pipeline.get("snapshots") or [{}])[0]
            own = []
            for asset_id in pipeline.get("assets") or []:
                ref = _own_asset(pipeline["id"], asset_id)
                if ref is None or ref.kind not in kinds:
                    continue
                if exclude_indexed and asset_id in self.records:
                    continue
                if asset_id in self.records:
                    import posixpath
                    link = posixpath.relpath(self.page_path(self.records[asset_id]), posixpath.dirname(from_path)).removesuffix(".md") + ".html"
                else:
                    link = self._version_page(from_path, asset_id, newest.get("commit"), newest.get("made_at"))
                if link:
                    title = (pipeline.get("asset_names") or {}).get(asset_id) or _as_text(ref.name)
                    own.append({"kind": ref.kind, "id": asset_id, "title": title, "pipeline": pipeline["id"], "link": link})
            own.sort(key=lambda a: (kinds.index(a["kind"]), a["id"]))
            listed += own[:STORED_ASSETS_SHOWN]
            if len(own) > STORED_ASSETS_SHOWN:
                root = "../" * from_path.count("/") + site_path(pipeline["id"], newest["name"])
                listed.append({"more": len(own) - STORED_ASSETS_SHOWN, "pipeline": pipeline["id"], "link": f"{root}/index.html"})
        return listed

    def _versions(self) -> list:
        """Each pipeline with its snapshots, for the versions page: in runs of the same content, newest first.

        A snapshot is said to be pinned by each pipeline of the site whose
        lockfile pins it, by commit and time, as its record says. It is
        linked to its own site where it has one (``link`` is empty
        otherwise). ``groups`` are the runs (:meth:`_version_groups`), each
        its newest snapshot (``head``) and the earlier ones it changed
        nothing from (``same``); ``versions`` is every snapshot in turn.
        """
        pinned = self._pinned_by()

        def shown(record: dict, entry: dict) -> dict:
            return {
                "short": entry["commit"][:7],
                "store": entry.get("store", "default"),
                "made": f"{entry['made_at'][:10]} {entry['made_at'][11:16]} UTC",
                "link": self._site_of(record["id"], entry, "../"),
                "built_by_run": bool(entry.get("built_by_run")),
                "tags": [tag for tag in entry.get("tags") or [] if isinstance(tag, str)],
                "pinned_by": sorted(pinned.get((record["id"], entry["commit"], entry["made_at"]), [])),
                # Why it has no index that can be read, where it has none: said on its line
                "no_index": _as_text(entry.get("no_index")),
                "let_through": _let_through(entry, "<code>--as-is</code>"),
            }

        pipelines = []
        for record in sorted((r for r in self.records.values() if r["kind"] == "Pipeline"), key=lambda r: r["id"]):
            groups = [[shown(record, entry) for entry in group] for group in self._version_groups(record)]
            pipelines.append(
                {
                    "id": record["id"],
                    "name": record.get("name") or record["id"],
                    "readme": self.pipeline_page_path(record).removeprefix("cb/"),
                    "working": (record.get("location") or {}).get("kind") != "store",
                    "versions": [version for group in groups for version in group],
                    "groups": [
                        {"head": group[0], "same": group[1:], "changed": self._changed_in(record, run[-1], "cb/versions.md")}
                        for group, run in zip(groups, self._version_groups(record))
                    ],
                }
            )
        return pipelines

    def catalog_page(self, page_path: str) -> str:
        """One of the catalog's own pages, from the `Catalog` record and the records of the site.

        The landing page and the lists are renderings of the records; the
        diagnostics page is a comparison the writer makes, of each record's
        declared fields against the policy the `Catalog` record carries (the
        build also writes the same comparison as a CSV file, which the page
        links to).
        """
        catalog = next((r for r in self.records.values() if r["kind"] == "Catalog"), None)
        if catalog is None:
            raise ValueError("This index has no Catalog record: it is a pipeline's, and a pipeline site has no catalog pages.")
        base_dir = Path((catalog.get("location") or {}).get("value") or self.docs_src_dir)
        environment = self._environment(base_dir)
        dataframes = sorted(self.dataframe_page_path(r) for r in self.records.values() if r["kind"] == "Dataframe" and r.get("current", True))
        models = sorted(self.model_page_path(r) for r in self.records.values() if r["kind"] == "Model" and r.get("current", True))
        files = sorted(self.files_page_path(r) for r in self.records.values() if r["kind"] == "File" and r.get("current", True))
        tables, claims = (
            sorted(self.page_path(r) for r in self.records.values() if r["kind"] == kind and r.get("current", True)) for kind in ("Table", "Claim")
        )
        if page_path == "cb/stores.md":
            lines = ["# Stores", ""]
            for entry in self.index.get("stores", []):
                lines += [f"## {_as_text(entry['name'])}", "", _code(entry.get("url", "")), ""]
                lines += ["Read-only" if entry["read_only"] else "Writable", "Reachable" if entry["reachable"] else "Unreachable", ""]
                for pipeline, count in entry.get("pipelines", {}).items():
                    lines += [f"- {_as_text(pipeline)}: {_say.count(count, 'snapshot')}"]
                lines += ["", "Routed: " + ", ".join(_as_text(p) for p in entry.get("routing", [])), ""]
                if entry.get("newest"):
                    lines += ["Newest: " + _as_text(entry["newest"]), ""]
            return "\n".join(lines)
        if page_path == "index.md":
            return environment.get_template("index.md").render(
                manifest={"project": {"name": catalog.get("name", "")}},
                dataframe_file_list=dataframes,
                table_file_list=tables,
                claim_file_list=claims,
                model_file_list=models,
                files_file_list=files,
                readme_text="",
                dot_or_dotdot="cb",
                has_versions=self._has_versions(),
                has_stores=self.index.get("stores") is not None,
            )
        if page_path == "cb/versions.md":
            return environment.get_template("versions.md").render(pipelines=self._versions(), from_stores=self.index.get("stores") is not None)
        if page_path == "cb/dataframes.md":
            return environment.get_template("dataframes.md").render(
                dataframe_file_list=[p.removeprefix("cb/") for p in dataframes],
                stored_dataframes=self.from_the_store_assets(("dataframe",), page_path, exclude_indexed=True),
            )
        if page_path == "cb/tables.md":
            return environment.get_template("tables.md").render(table_file_list=[p.removeprefix("cb/") for p in tables])
        if page_path == "cb/claims.md":
            return environment.get_template("claims.md").render(claim_file_list=[p.removeprefix("cb/") for p in claims])
        if page_path == "cb/models.md":
            return environment.get_template("models.md").render(
                model_file_list=[p.removeprefix("cb/") for p in models]
            )
        if page_path == "cb/files.md":
            return environment.get_template("files.md").render(files_file_list=[p.removeprefix("cb/") for p in files])
        if page_path == "cb/pipelines.md":
            pipelines = {
                r["id"]: self._pipeline_manifest(r) for r in self.records.values() if r["kind"] == "Pipeline"
            }
            return environment.get_template("pipelines.md").render(
                manifest={"pipelines": pipelines},
                dot_or_dotdot=".",
                show_code_updated=True,
            )
        if page_path == "cb/diagnostics.md":
            rows = self._diagnostics(catalog)
            summary = None
            if rows:
                complete = sum(1 for row in rows if row["Metadata Complete"])
                summary = {
                    "total_count": len(rows),
                    "complete_count": complete,
                    "incomplete_count": len(rows) - complete,
                    "complete_pct": round(100 * complete / len(rows), 1),
                    "incomplete_pct": round(100 * (1 - complete / len(rows)), 1),
                }
            required = self._required_fields(catalog)
            return environment.get_template("diagnostics.md").render(
                diagnostics_data=rows,
                diagnostics_summary=summary,
                required_fields=required,
                pipeline_field_count=len(required["project"]),
                dataframe_field_count=len(required["dataframes"]),
                chart_field_count=len(required["charts"]),
            )
        raise KeyError(f"No catalog page at {page_path!r}; the pages are {', '.join(self.CATALOG_PAGES)}.")

    @staticmethod
    def _required_fields(catalog: dict) -> dict:
        """The fields the report looks for, by object type: the policy's required and recommended ones.

        A record resolved before policies had a ``recommended`` list holds
        ChartBook's lists in ``required`` already, for each kind it left out.
        """
        from chartbook.diagnostics import DEFAULT_RECOMMENDED_FIELDS, default_policy, policy_fields

        policy = catalog.get("policy") or {}
        if "recommended" not in policy:
            declared = policy.get("required") or {}
            return {kind: list(declared.get(kind, fields)) for kind, fields in DEFAULT_RECOMMENDED_FIELDS.items()}
        return policy_fields({**default_policy(), **policy})

    def _diagnostics(self, catalog: dict) -> list:
        """The diagnostics rows: each pipeline's and asset's declared fields against the policy.

        What the generator works out from the manifests, worked out from the
        records: a record carries the fields its entry declared, and its
        structure stands in for the rest — a `location` is the `path`, a
        `docs` is the write-up, a chart's `inputs` is its `dataframe`, a
        model's `inputs` are its `trained_on`.
        """
        from chartbook.diagnostics import _collect_missing_fields

        required = self._required_fields(catalog)
        rows = []
        kinds = {
            "Dataframe": "dataframes",
            "Chart": "charts",
            "Table": "tables",
            "Model": "models",
            "File": "files",
            "Notebook": "notebooks",
            "Note": "notes",
            "Claim": "claims",
        }
        for pipeline_id in catalog.get("pipelines", []):
            pipeline = self.records.get(pipeline_id)
            if pipeline is None:
                continue
            project = {
                key: pipeline.get(key)
                for key in ("name", "description", "maintainer", "contributors", "os_compatibility", "repo_url",
                            "site_url", "copyright", "logo", "favicon")
            }
            # What the loader always fills, and the record states in another form
            project["build"] = (pipeline.get("scripts") or {}).get("build")
            project["readme"] = (pipeline.get("docs") or {}).get("path")
            project["site_dir"] = (pipeline.get("site_dir") or {}).get("path")
            project["id"], project["type"] = pipeline_id, "pipeline"
            project["enable_data_download"] = self.enable_data_download  # a bool is never missing
            if (pipeline.get("location") or {}).get("kind") == "store" and "metadata_present" in pipeline:
                project = {field: True for field in pipeline["metadata_present"]}
            missing = _collect_missing_fields(project, required["project"])
            pipeline_link = "./" + self.pipeline_page_path(pipeline).removeprefix("cb/").removesuffix(".md") + ".html"
            rows.append(self._row("pipeline", pipeline.get("name", pipeline_id), pipeline_id, pipeline_id, missing, pipeline_link))
            for kind, table in kinds.items():
                if kind in ("Table", "Notebook", "Note", "Claim") and not required.get(table):
                    continue
                for record in [self.records[i] for i in pipeline.get("assets", []) if self.records.get(i, {}).get("kind") == kind]:
                    spec = self._as_declared(record)
                    missing = _collect_missing_fields(spec, required.get(table, []))
                    name = _local_name(record)
                    slug = _slug(pipeline_id)
                    link = {
                        "Dataframe": f"./dataframes/{slug}/{name}.html",
                        "Chart": f"./charts/{slug}.{name}.html",
                        "Table": f"./tables/{slug}/{name}.html",
                        "Model": f"./models/{slug}/{name}.html",
                        "File": f"./files/{slug}/{name}.html",
                        "Claim": f"./claims/{slug}/{name}.html",
                        # a note has a page (cb/<name>.md) only in a pipeline's site: a catalog copies none
                        "Note": f"./{name}.html" if self.theme == "pipeline" else "",
                        "Notebook": "",
                    }[kind]
                    rows.append(self._row(kind.lower(), _as_text(record.get("name", name)) if (record.get("location") or {}).get("kind") == "store" else record.get("name", name), name, pipeline_id, missing, link))
        return rows

    def _as_declared(self, record: dict) -> dict:
        """A record as its manifest entry read, for the policy's rules.

        A record carries the fields its entry declared, and states the rest
        in another form; each is put back under the name the entry used, so
        that a policy may require any of them: `path`, `table`, `query` and
        `source` from the location; `docs_path` or `docs` from the write-up;
        a chart's `dataframe` from its inputs; a dataframe's `linked_charts`
        and `series` from the records that point at it; a model's
        `trained_on` from its inputs.
        """
        if (record.get("location") or {}).get("kind") == "store" and "metadata_present" in record:
            return {field: True for field in record["metadata_present"]}
        skip = {"kind", "version", "id", "ref", "pipeline", "location", "content_hash", "size_bytes", "row_count",
                "columns", "definition_hash", "spec_hash", "date_range", "docs", "inputs", "files", "pinned_inputs",
                "trained_with", "trained_from", "inputs_now", "stale_inputs", "metrics", "versions",
                "file_count", "extensions", "links_out", "cited_by"}
        spec = {key: value for key, value in record.items() if key not in skip}
        location = record.get("location") or {}
        if location.get("kind") == "file":
            spec["path"] = location.get("path")
        elif location.get("kind") in ("table", "query"):
            spec[location["kind"]] = location.get("identifier") or location.get("sql")
            spec["source"] = location.get("source")
        docs = record.get("docs") or {}
        if "path" in docs:
            spec["docs_path"] = docs["path"]
        if "text" in docs:
            spec["docs"] = docs["text"]
        kind = record.get("kind")
        if record.get("inputs"):
            spec["depends_on"] = list(record["inputs"])
        if kind == "Chart" and record.get("inputs"):
            spec["dataframe"] = record["inputs"][0]
        if kind == "Dataframe":
            spec["linked_charts"] = [
                _local_name(self.records[other])
                for other in self._reversed["used_by"].get(record["id"], [])
                if self.records.get(other, {}).get("kind") == "Chart"
            ]
            spec["series"] = {
                _local_name(series): {}
                for series in self.records.values()
                if series.get("kind") == "Series" and series.get("declared") and series["id"].startswith(record["id"] + "#")
            }
        if kind == "Model":
            spec["trained_on"] = list(record.get("inputs") or [])
        return spec

    @staticmethod
    def _row(object_type, name, identifier, pipeline_id, missing, link) -> dict:
        return {
            "Name": name,
            "Metadata Complete": not missing,
            "Object Type": object_type,
            "Identifier": identifier,
            "Pipeline": pipeline_id,
            "Missing Fields": ", ".join(missing),
            "Page Link": link,
            "Page Link (HTML)": link,
        }

    def _readme_with_pictures(self, pipeline: dict, base_dir: Path, lines: list) -> list:
        """The README's lines with each picture it shows from the pipeline's folder linked where the site has it.

        Its page (the site's front page, or a catalog's pipeline page) is away
        from the folder the README's links were written from: each picture is
        linked at ``_files/<pipeline>/<its path there, plain>`` beside the page,
        and listed in :attr:`readme_pictures` for the build to copy there
        (:func:`chartbook.sitefiles.copy_readme_pictures`). Only the README's
        own text is rewritten, never what the page sets around it.
        """
        import io

        from chartbook.config import untrusted_source
        from chartbook.sitefiles import NOTEBOOK_FILES_DIR, _plain_path, _rewritten, markdown_pictures

        docs = pipeline.get("docs") or {}
        if not lines or not isinstance(docs.get("path"), str):
            return lines
        text = "".join(lines)
        try:
            pictures = markdown_pictures([text], base_dir / docs["path"], base_dir, untrusted=untrusted_source())
        except (OSError, ValueError):
            return lines
        linked = self.linked_pages([text], base_dir / docs["path"], pipeline, base_dir, self.pipeline_page_path(pipeline))
        if not pictures and not linked:
            return lines
        under = f"{NOTEBOOK_FILES_DIR}/{_slug(pipeline['id'])}"
        moved = {written: f"{under}/{_plain_path(relative)}" for written, relative in pictures.items()}
        self.readme_pictures[pipeline["id"]] = {moved[written]: relative for written, relative in pictures.items()}
        moved = {**linked, **moved}
        # readlines() again, not splitlines(): a form feed inside a line is not a line break to the page
        return io.StringIO(_rewritten(text, moved), newline="\n").readlines()

    def _readme_lines(self, pipeline: dict, base_dir: Path) -> list:
        """The pipeline's README, line by line, from the file its record names."""
        from io import StringIO

        from chartbook.writers.stored import without_front_matter

        docs = pipeline.get("docs") or {}
        if not docs.get("path"):
            return []
        from chartbook.config import untrusted_source
        from chartbook.hashing import escapes

        readme_path = base_dir / docs["path"]
        if untrusted_source() and escapes(readme_path, base_dir) is not None:
            return []
        # readlines(), not splitlines(): a form feed or a NEL inside a line
        # is not a line break to the page
        with open(readme_path, encoding="utf-8") as file:
            return StringIO(without_front_matter(file.read())).readlines()

    def _model_manifest(self, record: dict) -> dict:
        """The model as the templates read it: its declared fields and its path."""
        skip = {"kind", "version", "id", "ref", "pipeline", "location", "content_hash", "size_bytes",
                "files", "inputs", "pinned_inputs", "trained_with", "trained_from", "inputs_now", "stale_inputs", "metrics",
                "versions", "docs", "spec_hash", "links_out", "cited_by"}
        shown = {key: value for key, value in record.items() if key not in skip}
        shown["path"] = (record.get("location") or {}).get("path", "")
        return shown

    def _panel(self, record_id: str, from_path: str) -> Optional[dict]:
        """The provenance panel's facts, with each pinned input of another pipeline linked to its pinned version."""
        facts = panel(record_id, self.records, self._reversed)
        for entry in (facts or {}).get("inputs", []):
            if entry.get("id") in self.unpublished_ids:
                entry["link"] = ""
                entry["unpublished"] = True
                continue
            pin = entry.get("pin") or {}
            pinned = entry.get("cross") and entry.get("pinned")  # the lockfile pins this input, not only its pipeline
            entry["link"] = self._version_page(from_path, entry["id"], pin.get("commit"), pin.get("snapshot")) if pinned else ""
        if facts:
            facts["code"] = self._made_by(self.records[record_id])
        return facts

    def _made_by(self, record: dict) -> str:
        """The code that an asset names, as its page says it (:func:`chartbook.code.shown`)."""
        from chartbook import code

        said = ((self._in_a_cell(one["path"]), one.get("href")) for one in code.shown(record, self.records.get(record.get("pipeline")) or {}))
        return ", ".join(f'<a href="{html.escape(address)}">{path}</a>' if address else path for path, address in said)

    def _chart_inputs(self, record: dict, from_path: str) -> list[dict]:
        """All ``depends_on`` inputs of a chart for display in ``chart_entry_bottom.md``."""
        from chartbook.refs import parse_asset_ref

        items: list[dict] = []
        from_dir = posixpath.dirname(from_path) or "."
        for input_id in record.get("inputs") or []:
            try:
                parsed = parse_asset_ref(input_id, require_kind=False)
                label = parsed.explicit_local_name if parsed.pipeline_id == record.get("pipeline") else parsed.explicit_str()
            except ValueError:
                label = input_id
            if input_id in self.unpublished_ids:
                items.append({"label": label, "link": "", "unpublished": True})
                continue
            other = self.records.get(input_id)
            link = ""
            if other is not None:
                try:
                    link = posixpath.relpath(self.page_path(other), from_dir)
                except KeyError:
                    link = ""
            items.append({"label": label, "link": link, "unpublished": False})
        return items

    def _version_page(self, from_path: str, input_id: str, commit: Optional[str], made_at: Optional[str]) -> str:
        """The link from a page to an input's page in one snapshot of its pipeline; empty if the catalog does not show it.

        In a catalog, each snapshot of a pipeline is its own site under
        ``versions/`` (:mod:`chartbook.versions`). What a pipeline read of
        another is a snapshot, not that pipeline's folder as it is now; so
        an input links to its page in the snapshot's site. When that site
        could not be built, to the page there that says why.
        """
        if input_id in self.unpublished_ids:
            return ""
        owner, _, local = input_id.rpartition(":")
        found = self._version_site(owner, commit, made_at)
        if found is None:
            return ""
        root, entry = found
        kind, _, asset = local.rpartition("/")
        pages = {
            "": f"cb/dataframes/{_slug(owner)}/{asset}",
            "dataframe": f"cb/dataframes/{_slug(owner)}/{asset}",
            "chart": f"cb/charts/{_slug(owner)}.{asset}",
            "table": f"cb/tables/{_slug(owner)}/{asset}",
            "model": f"cb/models/{_slug(owner)}/{asset}",
            "file": f"cb/files/{_slug(owner)}/{asset}",
            "claim": f"cb/claims/{_slug(owner)}/{asset}",
            "note": f"cb/notes/{_slug(owner)}/{asset}",
        }
        if kind not in pages or not asset or any(c in asset for c in "#@"):
            return ""
        if not entry.get("rendered", True):
            page = "index.html"
        elif entry.get("writer") == "react":  # its pages are routes of its index.html (writers/react.py page_path)
            page = f"index.html#/p/{_slug(owner)}/{_REACT_SEGMENT[kind]}/{asset}"
        else:
            page = f"{pages[kind]}.html"
        return "../" * from_path.count("/") + f"{root}/{page}"

    def _version_site(self, owner: str, commit: Optional[str], made_at: Optional[str]) -> Optional[tuple]:
        """Where one snapshot of a pipeline is in a catalog's site, and its entry in the pipeline's `snapshots`; None if the catalog does not show it."""
        from chartbook.versions import site_path

        if self.theme != "catalog" or not commit or not made_at:
            return None
        entry = next(
            (
                e for e in (self.records.get(owner) or {}).get("snapshots") or []
                if e.get("commit") == commit and e.get("made_at") == made_at
            ),
            None,
        )
        if entry is None or entry.get("site") is False:
            return None  # not a snapshot of the catalog, or one it has no site of (versions.wanted)
        try:
            return site_path(owner, entry.get("name")), entry  # named as versions.name_of names it
        except (ValueError, TypeError):
            return None

    def _dependencies(self, pipeline: dict, from_path: str) -> list:
        """What a pipeline's page lists under "Dependencies": each pipeline it reads from, how it is declared, what it is pinned to.

        All of it is the pipeline record's ``dependencies``, which the index
        copies from ``[dependencies]`` and ``chartbook.lock``. A pin from a
        snapshot is said as the snapshot's commit and when it was made; a
        pin from a repository, as its commit. In a catalog that shows the
        other pipeline, the entry links its page in the snapshot pinned, or
        failing that its page here; a repository with a web address is
        linked there. What a record says is set into the page as code when
        it cannot end the code, and as text otherwise.
        """
        from chartbook.identity import web_link

        entries = []
        for dependency in pipeline.get("dependencies") or []:
            if not isinstance(dependency, dict) or not isinstance(dependency.get("id"), str):
                continue
            location = dependency.get("location") or {}
            rev = f", rev {_code(location['rev'])}" if location.get("rev") else ""
            if location.get("kind") == "path":
                declared = f"path {_code(location.get('path', ''))}"
            elif location.get("kind") == "git" and location.get("url"):
                declared = f"git {_code(location['url'])}{rev}"
            elif location.get("kind") == "git":
                declared = f"by its ID, from its repository{rev}"
            else:
                declared = f"by its ID, from the store{rev}"
            if dependency.get("key"):
                # The name its code reads it by, when that is not its ID here
                declared = f"as {_code(dependency['key'])}, {declared}"
            commit = location.get("commit") if _COMMIT.fullmatch(str(location.get("commit"))) else None
            made = dependency.get("snapshot") if _MADE_AT.match(str(dependency.get("snapshot"))) else None
            if commit and made:
                pinned = f"pinned to the snapshot at commit `{commit[:7]}`, made {made[:10]} {made[11:16]} UTC"
            elif commit:
                pinned = f"pinned to commit `{commit[:7]}` of its repository"
            else:
                pinned = "not pinned yet; `chartbook lock inputs` pins it"
            entry = {"label": _code(dependency["id"]), "declared": declared, "pinned": pinned, "html_link": "", "link": ""}
            other = self.records.get(dependency["id"]) or {}
            found = self._version_site(dependency["id"], commit, dependency.get("snapshot"))
            if found is not None:
                entry["html_link"] = "../" * from_path.count("/") + f"{found[0]}/index.html"
            elif other.get("kind") == "Pipeline" and other is not pipeline:
                entry["link"] = posixpath.relpath(self.pipeline_page_path(other), posixpath.dirname(from_path) or ".")
            elif web_link(location.get("url")):
                entry["link"] = web_link(location["url"])
            entries.append(entry)
        return entries

    def _trained_on(self, record: dict, from_path: str = "") -> list:
        """What the page lists under "Trained On": a link to each input's page, or its name.

        An input of another pipeline links, in a catalog, to its page in the
        snapshot that held the bytes the model was trained on
        (``trained_from``); failing that, in the snapshot the lockfile pins
        for it. Otherwise an input in this site links to its page here. An
        input with no record is named with a note: its pipeline is in the
        site but does not declare it, or its pipeline is not in the site.
        """
        from chartbook.provenance import _dependency_for

        pipeline = self.records.get(record.get("pipeline")) or {}
        trained_from = record.get("trained_from") or {}
        pinned_inputs = record.get("pinned_inputs") or {}
        entries = []
        for input_id in record.get("inputs", []):
            if input_id in self.unpublished_ids:
                from chartbook.refs import parse_asset_ref

                try:
                    p = parse_asset_ref(input_id, require_kind=False)
                    lbl = p.explicit_local_name if p.pipeline_id == record.get("pipeline") else p.explicit_str()
                except ValueError:
                    lbl = input_id
                entries.append({"label": lbl, "name": "", "link": "", "html_link": "", "note": "unpublished"})
                continue
            other = self.records.get(input_id)
            dependency = _dependency_for(pipeline, input_id)
            pin = {}
            if dependency and input_id in pinned_inputs:
                pin = {"commit": (dependency.get("location") or {}).get("commit"), "made_at": dependency.get("snapshot")}
            held = trained_from.get(input_id) or {}
            if held and self._version_page(from_path, input_id, held.get("commit"), held.get("made_at")):
                note = f"as trained: the snapshot at {held['commit'][:7]}, made {held['made_at'][:10]}"
                if pin.get("commit") and (pin["commit"], pin["made_at"]) != (held["commit"], held["made_at"]):
                    note += f"; the pin has since moved to {pin['commit'][:7]}"
                entries.append(
                    {
                        "label": input_id,
                        "name": (other or {}).get("name", ""),
                        "link": "",
                        "html_link": self._version_page(from_path, input_id, held["commit"], held["made_at"]),
                        "note": note,
                    }
                )
            elif pin and self._version_page(from_path, input_id, pin["commit"], pin["made_at"]):
                entries.append(
                    {
                        "label": input_id,
                        "name": (other or {}).get("name", ""),
                        "link": "",
                        "html_link": self._version_page(from_path, input_id, pin["commit"], pin["made_at"]),
                        "note": f"as pinned: the snapshot at {pin['commit'][:7]}, made {pin['made_at'][:10]}",
                    }
                )
            elif other is not None and other.get("kind") == "Dataframe":
                entries.append(
                    {
                        "label": input_id,
                        "name": other.get("name", ""),
                        "link": self.link_to_dataframe(other, from_kind="Model"),
                        "note": "",
                    }
                )
            else:
                owner = self.records.get(input_id.rsplit(":", 1)[0]) or {}
                note = (
                    "which that pipeline does not declare"
                    if owner.get("kind") == "Pipeline"
                    else "in another pipeline, which is not part of this site"
                )
                entries.append({"label": input_id, "name": "", "link": "", "note": note})
        return entries

    def _staleness(self, record: dict) -> Optional[dict]:
        """The out-of-date notice, if the record says the model is: which version, trained with what, what is there now.

        All three are on the record, keyed alike: ``trained_with`` (then),
        ``inputs_now`` (now) and ``stale_inputs`` (the comparison).
        """
        stale = record.get("stale_inputs") or []
        trained_with = record.get("trained_with") or {}
        if not stale or not trained_with:
            return None
        version = next(
            (v["version"] for v in record.get("versions") or [] if v.get("content_hash") == record.get("content_hash")),
            "",
        )
        return {"version": version, "trained_with": trained_with, "now": record.get("inputs_now") or {}, "stale": stale}

    # --- what the templates read, made from records ------------------------

    def _dataframe_manifest(self, record: dict, base_dir: Path) -> dict:
        """The dataframe as the templates read it: its declared fields, and where it is."""
        skip = {"kind", "version", "id", "ref", "pipeline", "location", "content_hash", "size_bytes",
                "row_count", "columns", "definition_hash", "spec_hash", "date_range", "docs", "inputs",
                "file_count", "files", "links_out", "cited_by"}
        shown = {key: value for key, value in record.items() if key not in skip}
        location = record.get("location") or {}
        # The charts made from this dataframe, by their local names: they are its pipeline's, and the page may be another's chart
        shown["linked_charts_of"] = record["pipeline"]
        shown["linked_charts"] = sorted(
            _local_name(other)
            for other_id in self._reversed["used_by"].get(record["id"], [])
            for other in [self.records.get(other_id, {})]
            if other.get("kind") == "Chart" and other.get("pipeline") == record["pipeline"]
        )
        if location.get("kind") == "table":
            shown["table"], shown["source"] = location.get("identifier"), location.get("source")
        elif location.get("kind") == "query":
            shown["query"], shown["source"] = location.get("sql"), location.get("source")
        else:
            shown["path"] = location.get("path", "")
            shown["_resolved_path"] = location.get("resolved_path") or str(base_dir / location.get("path", ""))
        return shown

    def _chart_manifest(self, record: dict, dataframe: Optional[dict]) -> dict:
        """The chart as the templates read it: its declared fields, its file and its dataframe."""
        skip = {"kind", "version", "id", "ref", "pipeline", "location", "content_hash", "size_bytes",
                "inputs", "docs", "spec_hash", "links_out", "cited_by"}
        shown = {key: value for key, value in record.items() if key not in skip}
        shown["path"] = (record.get("location") or {}).get("path", "")
        shown["name"] = shown.get("name") or _local_name(record)  # a name is optional: `Chart: `, with nothing after it
        if dataframe is not None:
            shown["dataframe"] = _local_name(dataframe)
        return shown

    def _input_dataframe(self, record: dict) -> Optional[dict]:
        """The dataframe a chart was made from: the first of its inputs that is one, and published."""
        for input_id in record.get("inputs", []):
            if input_id in self.unpublished_ids:
                continue  # an unpublished input is never this page's dataframe
            other = self.records.get(input_id)
            if other is not None and other.get("kind") == "Dataframe":
                return other
        return None

    def _pipeline_manifest(self, pipeline: dict) -> dict:
        """The pipeline as the templates read it: a `project` table, and its dataframes."""
        project = {
            key: pipeline.get(key, "")
            for key in ("name", "description", "maintainer", "contributors", "repo_url", "site_url", "os_compatibility")
        }
        project["build"] = (pipeline.get("scripts") or {}).get("build", "")
        dataframes = {
            _local_name(self.records[asset_id]): {}
            for asset_id in pipeline.get("assets", [])
            if self.records.get(asset_id, {}).get("kind") == "Dataframe"
        }
        shown = {"project": project, "dataframes": dataframes, "from_the_store": _is_from_the_store(pipeline), "page": self.pipeline_page_path(pipeline).removeprefix("cb/")}
        if pipeline.get("code_changed_at"):
            # In UTC, and said so, as every time on the site is
            shown["source_last_modified_date"] = _as_utc(pipeline["code_changed_at"]).strftime("%Y-%m-%d %H:%M:%S UTC")
        return shown

    def _write_up(self, record: dict, base_dir: Path, environment: jinja2.Environment, budget=None) -> str:
        """The write-up's text, from the file the record names, rendered as the generator does.

        *budget* is the page's embed count, when the page has other text that draws embeds (a claim's body).
        """
        docs = record.get("docs") or {}
        text = ""
        if docs.get("text"):
            text = docs["text"]
        elif docs.get("path"):
            # Text, read from the pipeline's folder; never a template, and never from elsewhere
            from chartbook.snapshot import safe_relative
            from chartbook.writers.stored import without_front_matter

            plain = safe_relative(docs["path"])
            if plain is None:
                raise FileNotFoundError(f"The write-up {docs['path']!r} is not a path inside {base_dir}.")
            text = without_front_matter((Path(base_dir) / plain).read_text(encoding="utf-8"))
        if text and environment is not None:
            # Rewrite cb: cross-links for Sphinx/MkDocs (React passes environment=None and uses site.js cb_links)
            try:
                from_page = self.page_path(record)
                pipe_id = record["id"] if record.get("kind") == "Pipeline" else record.get("pipeline", "")
                if pipe_id:
                    text = self.rewrite_cb(text, from_page, pipe_id, budget=budget)
            except KeyError:
                pass
        return text

    def _environment(self, base_dir: Path) -> jinja2.Environment:
        """The templates: the project's own first, then the build's copy of the theme, then the package's.

        Rendered in Jinja's sandbox, so that a template, a project's own
        included, can read what it is given and nothing of Python beyond it.
        A build of files from a store takes no template from the project.
        """
        from chartbook.config import untrusted_source

        package = Path(str(importlib.resources.files("chartbook")))
        theme_dir = package / ("docs_src_catalog" if self.theme == "catalog" else "docs_src_pipeline")
        paths = []
        if self.docs_src_dir is not None:
            paths += [Path(self.docs_src_dir), Path(self.docs_src_dir) / "_templates"]
        paths += [theme_dir, theme_dir / "_templates"]
        return _sandboxed(paths, own=None if untrusted_source() else base_dir)

    # --- one entry point for the build ---------------------------------------

    def _asset_hub(self, record):
        """The page of an asset a catalog shows from the store (:meth:`_page_from_the_store`), or a page that says it could not be made.

        Whoever can write to a store wrote the record. Its values are read
        with care, and still one of a shape nobody thought of must not stop
        the catalog's build, which is of every pipeline of every store: the
        page then says so, and links the newest snapshot's own site.
        """
        try:
            return self._page_from_the_store(record)
        except Exception as error:  # noqa: BLE001 - one record a page cannot be made from is one page, not the build
            name = _local_name(record) if isinstance(record.get("ref"), dict) and isinstance(record["ref"].get("name"), str) else ""
            lines = [f"# {_as_text(record.get('name')) or _as_text(name) or 'An asset'}", ""]
            lines += [
                f"This page could not be made from what the pipeline’s newest snapshot records of it "
                f"({_as_text(type(error).__name__)}). The snapshot’s own site may show it.",
                "",
            ]
            try:
                prefix = "../" * self.page_path(record).count("/")
                held = next((e for e in record.get("snapshots") or [] if isinstance(e, dict) and e.get("present")), None)
                site = self._site_of(record["pipeline"], held, prefix) if held else ""
            except Exception:  # noqa: BLE001 - as above
                site = ""
            if site:
                lines += [f'<a href="{site}">The newest snapshot’s site</a>.', ""]
            return "\n".join(lines) + "\n"

    def _page_from_the_store(self, record):
        """The page of an asset a catalog shows from the store: all that its pipeline's newest snapshot says of it, then its history.

        The same sections a pipeline's own site gives the asset (its
        write-up, what its kind shows, the provenance panel, its manifest
        and its pipeline's), made from the record the newest snapshot holds
        (``stored``) and its write-up's text (``write_up``), which
        :mod:`chartbook.hubs` put on the record. Whoever can write to the
        store wrote both: every value is set into the page as text, or as
        code that cannot end, a link only when it is a plain web address,
        and the write-up as inert Markdown (:mod:`chartbook.writers.stored`).
        The history lists the snapshots in which the asset's record changed,
        and counts on each line the later ones that left it as it was.
        """
        from chartbook.writers.stored import fenced, inert_markdown

        kind = record.get("kind")
        stored = record.get("stored") if isinstance(record.get("stored"), dict) else {}
        pipeline = self.records[record["pipeline"]]
        from_path = self.page_path(record)
        prefix = "../" * from_path.count("/")
        environment = self._catalog_environment()
        name = _local_name(record)
        word = {"Dataframe": "dataframe", "Chart": "chart", "Model": "model", "File": "files asset", "Claim": "claim", "Table": "table"}.get(kind, "asset")
        # A link MyST resolves for each page it is shown on: ABlog copies this paragraph, as the post's
        # excerpt, into listing pages at other depths, where a written-out relative address names nothing
        pipeline_link = self.pipeline_page_link(record)
        lines = [f"# {_as_text(record.get('name')) or _as_text(name)}", ""]
        if _as_text(record.get("description")):
            lines += [_as_text(record.get("description")), ""]
        try:
            label = {"Dataframe": "Data updated", "Chart": "Chart updated", "Model": "Model updated", "File": "Files updated"}.get(kind, "Updated")
            facts = [_freshness(label, (record.get("location") or {}).get("modified_at"))]
        except (ValueError, TypeError):
            facts = []
        facts = [fact for fact in facts if fact]
        if facts:
            lines += [environment.get_template("freshness.md").render(freshness=facts), ""]
        lines += [
            f'`{record["id"]}` · a {word} of [{pipeline.get("name") or _as_text(pipeline["id"])}](<{pipeline_link}>)',
            "",
            *self._as_of(record, prefix, word),
        ]
        if kind == "Chart":
            # A chart gone from the newest version stays out of the listings, as other kinds do
            front = self._chart_hub_front_matter(record) if record.get("current", True) else []
            lines = front + lines + self._chart_hub_embed(record, prefix)
        elif kind == "Table" and not (record.get("tex") or stored.get("tex")) and self._stored_table_ext(record):
            lines += self._chart_hub_embed(record, prefix)
        def _resolve_stored_cb(href: str) -> Optional[str]:
            from chartbook import crosslinks

            owner = _local_name(record) if record.get("kind") == "Claim" else None
            parsed = crosslinks.link_from_href(href, owner_claim=owner, require_kind=False)
            if parsed is None:
                return None
            resolved = self.resolve_cb_url(parsed, from_path, record["pipeline"])
            if resolved is None:
                return None
            url, as_html = resolved
            if not as_html and url.endswith(".md"):
                return url[:-3] + ".html"
            return url

        def _canonical_embed(href: str) -> Optional[str]:
            # a picture of a record this site has: kept as its canonical cb: href, then drawn as a folder's page draws it
            from chartbook import crosslinks

            owner = _local_name(record) if record.get("kind") == "Claim" else None
            parsed = crosslinks.link_from_href(href, owner_claim=owner, require_kind=False)
            resolved = self.resolve_cb_url(parsed, from_path, record["pipeline"]) if parsed is not None else None
            if resolved is None or resolved[0] is None:
                return None
            return crosslinks.canonical_cb(href, record["pipeline"], {d["id"]: d for d in (pipeline.get("dependencies") or []) if isinstance(d, dict) and d.get("id")},
                                           self.pipeline_ids, owner_claim=owner, require_kind=False)

        from chartbook.crosslinks import EmbedBudget

        budget = EmbedBudget()  # the write-up and a claim's body are one page

        def _stored_text(text) -> str:
            import html as html_mod
            from dataclasses import replace

            from chartbook import crosslinks

            shown = inert_markdown(text, resolve_cb=_resolve_stored_cb, resolve_cb_embed=_canonical_embed)
            return crosslinks.rewrite_embeds(
                shown,
                lambda embed, block: self._embed(replace(embed, caption=html_mod.unescape(embed.caption)), block, from_path, record["pipeline"]),
                require_kind=False,
                budget=budget,
                drawable=lambda embed: self._embed_drawable(embed, from_path, record["pipeline"]),
            )

        write_up = _stored_text(record.get("write_up"))
        if write_up:
            lines += [write_up, ""]

        common = dict(
            pipeline_id=record["pipeline"],
            pipeline_manifest=self._pipeline_manifest(pipeline),
            pipeline_page_link=self.pipeline_page_link(record),
            show_code_updated=True,
            enable_data_download=False,
        )
        panel_lines = environment.get_template("provenance.md").render(
            provenance=self._stored_panel(record, stored, pipeline, from_path)
        ).strip("\n").split("\n")

        if kind == "Dataframe":
            columns = [c for c in stored.get("columns") or [] if isinstance(c, dict)] if isinstance(stored.get("columns"), list) else []
            if columns:
                lines += ["## Columns", "", "| Column | Type |", "|---|---|"]
                lines += [f"| {_as_text(c.get('name'))} | {_as_text(c.get('dtype'))} |" for c in columns[:COLUMNS_SHOWN]]
                every = record.get("column_count") if isinstance(record.get("column_count"), int) else len(columns)
                if every > COLUMNS_SHOWN:
                    lines += ["", f"And {every - COLUMNS_SHOWN:,} more columns."]
                lines += [""]
            if isinstance(stored.get("glimpse"), str) and stored["glimpse"].strip():
                lines += ["## DataFrame Glimpse", "", *fenced(stored["glimpse"]), ""]
            lines += self._stored_parts(stored)
            lines += [*panel_lines, "", "## Dataframe Manifest", ""]
            lines += [self._stored_dataframe_manifest(environment, record, "../..", self.link_to_dataframe(record), common), ""]
        elif kind == "Chart":
            dataframe = self._input_dataframe(record)
            lines += [*panel_lines, "", *self._stored_chart_specs(record, stored, prefix)]
            if dataframe is not None and (dataframe.get("location") or {}).get("kind") == "store":
                lines += ["## Dataframe Manifest", ""]
                lines += [
                    self._stored_dataframe_manifest(
                        environment, dataframe, "..", self.link_to_dataframe(dataframe, from_kind="Chart"), common
                    ),
                    "",
                ]
        elif kind == "Model":
            lines += self._stored_model_sections(record, stored, from_path)
            lines += [*panel_lines, "", "## Model Manifest", ""]
            lines += [
                environment.get_template("model_manifest.md").render(
                    model_manifest={
                        "description": _as_text(stored.get("description")),
                        "tags": _texts(stored.get("tags")),
                        "path": _inside_code((stored.get("location") or {}).get("path", "") if isinstance(stored.get("location"), dict) else ""),
                    },
                    model_name=_as_text(record.get("name")) or _as_text(name),
                    model_id=name,
                    link_to_model_docs=f"../../models/{_slug(record['pipeline'])}/{name}.md",
                    **common,
                ),
                "",
            ]
        elif kind == "File":
            lines += self._stored_files_sections(stored, name)
            location = stored.get("location") if isinstance(stored.get("location"), dict) else {}
            manifest = {key: _as_text(stored.get(key)) for key in ("description", "license", "license_expiration", "restrictions", "pull_method")}
            manifest.update({key: _texts(stored.get(key)) for key in ("sources", "providers", "tags")})
            manifest["provider_links"] = _links(stored.get("provider_links"))
            manifest["path"] = _one_printed_line(location.get("path"))
            lines += [*panel_lines, "", "## Files Manifest", ""]
            lines += [
                environment.get_template("file_manifest.md").render(
                    files_manifest=manifest,
                    files_name=_as_text(record.get("name")) or _as_text(name),
                    files_id=name,
                    link_to_files_docs=f"../../files/{_slug(record['pipeline'])}/{name}.md",
                    **common,
                ),
                "",
            ]
        elif kind in ("Claim", "Table"):
            from chartbook.indexdiff import _leaves
            from chartbook.writers import values as values_mod

            body_text = _stored_text(stored.get("body")) if kind == "Claim" else ""
            if body_text:
                lines += [body_text, ""]
            from chartbook import texir

            if kind == "Table" and texir.well_formed(stored.get("tex")) and texir.to_html(stored["tex"]):
                # drawn from its IR, checked as anyone's (texir.well_formed), on one line of HTML
                lines += [_one_html_line(f'<figure class="cb-embed cb-table">{texir.to_html(stored["tex"])}</figure>'), ""]
            vals = _leaves(stored["values"]) if isinstance(stored.get("values"), dict) else {}  # a group's values by their path
            if vals:
                lines += ["## Values", "", "| Key | Value | Unit | Details |", "|---|---|---|---|"]
                for k in sorted(vals):
                    shown = values_mod.value_row(k, vals[k])
                    lines.append(
                        f"| {_place(k)}{_code(k)} | {_code(shown['value'])} | {_code(shown['unit']) if shown['unit'] else ''} |"
                        f" {_as_text(' · '.join(shown['details']))} |"
                    )
                lines += [""]
            tbl = stored.get("table") if isinstance(stored.get("table"), dict) else {}
            if isinstance(tbl.get("columns"), list) and tbl["columns"]:
                cols = [str(c) for c in tbl["columns"]]
                key_cols = values_mod.key_columns(tbl)
                lines += ["## Table", "", "| " + " | ".join(_as_text(c) for c in cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
                for row in (tbl.get("rows") or [])[:PAGE_ROWS]:
                    if isinstance(row, dict):
                        at = _place(values_mod.row_key(row, key_cols)) if key_cols else ""
                        lines.append("| " + at + " | ".join(_as_text(cell) for cell in values_mod.row_cells(row, cols, tbl)) + " |")
                lines += [""]
                more = _first_of(PAGE_ROWS, len(tbl.get("rows") or []), "rows")
                if more:
                    lines += [more, ""]
            lines += [*panel_lines, ""]
        lines += ["## Pipeline Manifest", ""]
        lines += [environment.get_template("pipeline_manifest.md").render(dot_or_dotdot=".." if kind == "Chart" else "../..", **common), ""]
        revs = self.reviews_section(record)
        if revs:
            lines += [revs.strip("\n"), ""]
        cited = self.cited_by_section(record, from_path)
        if cited:
            lines += [cited.strip("\n"), ""]
        lines += self._history(record, prefix, word)
        return "\n".join(lines) + "\n"

    def _in_a_cell(self, value: object) -> str:
        """A value that must stay as written, as code in a table's cell of this site tool (:func:`_literal`)."""
        return _literal(value, escape_pipes=self.ESCAPE_PIPES_IN_CODE)

    def _catalog_environment(self) -> jinja2.Environment:
        """The catalog's templates, its own overrides first: what a page of the catalog's own is rendered with."""
        catalog = next((r for r in self.records.values() if r.get("kind") == "Catalog"), None) or {}
        return self._environment(Path((catalog.get("location") or {}).get("value") or self.docs_src_dir))

    def _site_of(self, pipeline_id: str, entry: dict, prefix: str, page: str = "index.html", route: str = "") -> str:
        """The link to a page of one snapshot's own site, from a page *prefix* below the site's root; empty where the catalog has no site of it.

        A snapshot has a site of its own when it is its pipeline's newest,
        or pinned, or tagged, or the catalog was built with every version's
        (:func:`chartbook.versions.wanted`). One whose site could not be
        built has a page that says why, and that is what is linked.

        *page* is the page's file in a site this writer built; *route*, the
        same page in a site the React writer built (``#/p/…``), whose pages
        are routes of its ``index.html``. A file under ``_static/`` is in
        both.
        """
        from chartbook.versions import site_path

        listed = next(
            (
                e for e in (self.records.get(pipeline_id) or {}).get("snapshots") or []
                if isinstance(e, dict) and e.get("commit") == entry.get("commit") and e.get("made_at") == entry.get("made_at")
            ),
            None,
        )
        if listed is None or listed.get("site") is False:
            return ""
        try:
            root = site_path(pipeline_id, listed.get("name"))
        except (ValueError, TypeError):
            return ""
        if not listed.get("rendered", True):
            return f"{prefix}{root}/index.html"
        if listed.get("writer") == "react" and not page.startswith("_static/"):
            return f"{prefix}{root}/index.html{route}"
        return f"{prefix}{root}/{page}"

    def _snapshot_label(self, record: dict, entry: dict, prefix: str) -> str:
        """One snapshot as a line names it: the start of its commit, linked to the asset's page in its own site where it has one."""
        short = f"`{entry['commit'][:7]}`" if _is_commit(entry.get("commit")) else "(a snapshot)"
        page = self.page_path(record).removesuffix(".md") + ".html"
        link = self._site_of(record["pipeline"], entry, prefix, page, _react_route(record)) if entry.get("present") else ""
        return f'<a href="{link}">{short}</a>' if link else short

    def _as_of(self, record: dict, prefix: str, word: str) -> list:
        """The line under an asset's title that says which snapshot the page shows, and since when it has been as it is.

        The page is made of the newest snapshot whose index describes the
        asset (``shown_from``, where that is not the pipeline's newest).
        Where the newest snapshot has the asset and no index that can be
        read, the line says so, and which snapshot the page shows instead:
        it never says the asset is gone from a snapshot that holds it.
        """
        entries = [e for e in record.get("snapshots") or [] if isinstance(e, dict) and _is_moment(e.get("made_at"))]
        held = next((e for e in entries if e.get("present")), None)
        if held is None:
            return []
        source = record.get("shown_from") if isinstance(record.get("shown_from"), dict) else {}
        shown = next(
            (e for e in entries if e.get("commit") == source.get("commit") and e.get("made_at") == source.get("made_at")),
            held,
        )

        def made(entry: dict) -> str:
            return f"{entry['made_at'][:10]} {entry['made_at'][11:16]} UTC"

        if record.get("current", True) and shown is held:
            said = f"As its pipeline’s newest snapshot records it: {self._snapshot_label(record, held, prefix)}, made {made(held)}."
        elif record.get("current", True):
            why = _as_text(held.get("no_index")) or "does not describe it"
            said = (
                f"**Its pipeline’s newest snapshot, {self._snapshot_label(record, held, prefix)}, made {made(held)}, "
                f"holds this {word}, and that snapshot’s index {why}.** The page shows it as the newest snapshot "
                f"whose index describes it records it: {self._snapshot_label(record, shown, prefix)}, made {made(shown)}."
            )
        else:
            last = "the last snapshot that had it" if shown is held else "the last snapshot whose index describes it"
            said = (
                f"**This {word} is not in its pipeline’s newest snapshot.** It is shown as recorded by "
                f"{last}: {self._snapshot_label(record, shown, prefix)}, made {made(shown)}."
            )
        groups = self._history_groups(record)
        if let_through := _let_through(shown):
            said += f" That snapshot was {let_through}"
        if shown is held and groups and groups[0]["present"] and groups[0]["entries"][-1] is not held:
            said += f" Unchanged since the snapshot made {groups[0]['entries'][-1]['made_at'][:10]}."
        return [said, ""]

    def _history_groups(self, record: dict) -> list:
        """An asset's snapshots, newest first, in runs that left its record as it was: each run's entries, newest first.

        A snapshot whose record differs from the one before starts a run,
        as does one that cannot be compared (the first, or a record that
        could not be read): only a snapshot the index says changed nothing
        (``changed`` is False) is counted with the one before it.
        """
        groups: list = []
        for entry in reversed([e for e in record.get("snapshots") or [] if isinstance(e, dict) and _is_moment(e.get("made_at"))]):
            present = bool(entry.get("present"))
            same = bool(groups) and groups[-1]["present"] == present and (not present or entry.get("changed") is False)
            if same:
                groups[-1]["entries"].insert(0, entry)
            else:
                groups.append({"present": present, "entries": [entry]})
        return list(reversed(groups))

    def _history(self, record: dict, prefix: str, word: str) -> list:
        """The "History" section: one line for each snapshot in which the asset changed, newest first."""
        groups = self._history_groups(record)
        if not groups:
            return []
        lines = [
            "## History",
            "",
            f"Each line is a snapshot in which this {word} changed, newest first. A later snapshot that left it as "
            f"it was is counted on that line, and has no line of its own.",
            "",
        ]
        for number, group in enumerate(groups):
            first = group["entries"][-1]  # the snapshot the run began with
            later = group["entries"][:-1]
            said = [f"**{first['made_at'][:10]}**"]
            if not group["present"]:
                said.append(f"not in the snapshot {self._snapshot_label(record, first, prefix)}")
            else:
                if isinstance(first.get("row_count"), int):
                    said.append(f"{first['row_count']:,} rows")
                if isinstance(first.get("last"), str) and re.match(r"\d{4}-\d{2}-\d{2}", first["last"]):
                    said.append(f"through {first['last'][:10]}")
                if isinstance(first.get("file_count"), int) and record.get("kind") == "File":
                    said.append(f"{first['file_count']:,} file{'s' if first['file_count'] != 1 else ''}")
                if isinstance(first.get("size_bytes"), int):
                    said.append(_format_size(first["size_bytes"]))
                if _as_text(first.get("no_index")):
                    # Held, and described by no index: what it was then is not known here, and it is not called gone
                    said.append(f"its snapshot’s index {_as_text(first.get('no_index'))}")
                elif number == len(groups) - 1:
                    said.append("the first snapshot with it")
                elif _as_text(first.get("words")):
                    said.append(_as_text(first.get("words")))
                elif first.get("changed") is None:
                    said.append("could not be compared with the snapshot before")
                said.append(f"snapshot {self._snapshot_label(record, first, prefix)}")
            if later:
                shown = ", ".join(self._snapshot_label(record, entry, prefix) for entry in reversed(later[-HISTORY_NAMED:]))
                more = f", and {len(later) - HISTORY_NAMED} more" if len(later) > HISTORY_NAMED else ""
                said.append(f"the same in {len(later)} later snapshot{'s' if len(later) != 1 else ''}: {shown}{more}")
            lines.append("- " + " · ".join(said))
        return lines + [""]

    def _stored_panel(self, record: dict, stored: dict, pipeline: dict, from_path: str) -> dict:
        """The provenance panel of an asset shown from the store: the facts its stored record gives, each as text or as code that cannot end."""
        try:
            facts = self._panel(record["id"], from_path) or {}
        except (TypeError, ValueError, KeyError, AttributeError):
            facts = {}  # a record of some other shape: the panel says what this reads of it, and no inputs
        location = stored.get("location") if isinstance(stored.get("location"), dict) else {}
        if location.get("kind") == "table":
            where = f"table {self._in_a_cell(str(location.get('identifier')))} in source {self._in_a_cell(str(location.get('source')))}"
        elif location.get("kind") == "query":
            where = f"a query in source {self._in_a_cell(str(location.get('source')))}"
        elif isinstance(location.get("path"), str) and location["path"].strip():
            where = self._in_a_cell(location["path"])
        else:
            where = "(no location recorded)"
        content = []
        if isinstance(stored.get("content_hash"), str):
            content.append(_code(stored["content_hash"]))
        elif isinstance(stored.get("definition_hash"), str):
            content.append(f"definition {_code(stored['definition_hash'])}")
        else:
            content.append("not built")
        for key, unit in (("size_bytes", "bytes"), ("file_count", "files"), ("row_count", "rows")):
            value = stored.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and (key != "file_count" or record.get("kind") == "File"):
                content.append(f"{value:,} {unit}")
        if isinstance(stored.get("columns"), list) and stored["columns"]:
            every = record.get("column_count") if isinstance(record.get("column_count"), int) else len(stored["columns"])
            content.append(f"{every:,} columns")
        version = None
        if record.get("kind") == "Model" and isinstance(stored.get("content_hash"), str):
            for candidate in stored.get("versions") if isinstance(stored.get("versions"), list) else []:
                if (
                    isinstance(candidate, dict) and candidate.get("content_hash") == stored["content_hash"]
                    and _is_moment(candidate.get("made_at")) and _is_commit(candidate.get("commit"))
                ):
                    version = {
                        "name": _inside_code(candidate.get("version")),
                        "made_at": candidate["made_at"],
                        "commit": candidate["commit"],
                        "labels": _texts(candidate.get("labels")),
                    }
                    break
        inputs = []
        for entry in facts.get("inputs") or []:
            owner = str(entry.get("id")).rpartition(":")[0]
            # A link only for an ID that reads as an asset's: what a record says is not set into an address otherwise
            link = entry.get("link") if _own_asset(owner, entry.get("id")) is not None else ""
            # The words set hashes in code, which a record's own text would end: as text, with no code
            words = _as_text(str(entry.get("words") or "").replace("`", ""))
            inputs.append({"id": _inside_code(entry.get("id")), "link": link or "", "words": words})
        build = (pipeline.get("scripts") or {}).get("build")
        return {
            "kind": record["kind"],
            "id": record["id"],
            "pipeline": record["pipeline"],
            "where": where,
            "content": " · ".join(content),
            "build": build.replace("|", "\\|") if isinstance(build, str) and build else None,
            "code": self._made_by(record),
            "version": version,
            "series": record.get("series") if isinstance(record.get("series"), int) else 0,
            "inputs": inputs,
            "used_by": [other for other in facts.get("used_by") or [] if other in self.records],
            "links": [],
        }

    def _stored_dataframe_manifest(self, environment, record: dict, dot_or_dotdot: str, link: str, common: dict) -> str:
        """The "Dataframe Manifest" table of a dataframe shown from the store, through the theme's template."""
        stored = record.get("stored") if isinstance(record.get("stored"), dict) else {}
        location = stored.get("location") if isinstance(stored.get("location"), dict) else {}
        name = _local_name(record)
        shown = {
            "name": _as_text(record.get("name")) or _as_text(name),
            "pull_method": _as_text(stored.get("pull_method")),
            "provider_links": _links(stored.get("provider_links")),
            "linked_charts_of": record["pipeline"],
            "linked_charts": sorted(
                _local_name(other)
                for other_id in self._reversed["used_by"].get(record["id"], [])
                for other in [self.records.get(other_id, {})]
                if other.get("kind") == "Chart" and other.get("pipeline") == record["pipeline"]
            ),
        }
        shown.update({key: _texts(stored.get(key)) for key in ("sources", "providers", "tags", "access_types")})
        if location.get("kind") == "table":
            shown["table"], shown["source"] = _one_printed_line(location.get("identifier")), _one_printed_line(location.get("source"))
        elif location.get("kind") == "query":
            # In a fence the template writes: three backticks or more in the SQL would end it
            sql = "".join(c if c == "\n" or c.isprintable() else " " for c in str(location.get("sql") or ""))
            shown["query"] = re.sub(r"`{3,}", lambda run: "‘" * len(run.group()), sql)
            shown["source"] = _one_printed_line(location.get("source"))
        else:
            shown["path"] = _one_printed_line(location.get("path"))
        dates = stored.get("last_dates") if isinstance(stored.get("last_dates"), dict) else {}
        return environment.get_template("dataframe_manifest.md").render(
            dataframe_manifest=shown,
            dataframe_id=name,
            link_to_dataframe_docs=link,
            most_recent_data_min=_as_text(dates.get("min")),
            most_recent_data_max=_as_text(dates.get("max")),
            dot_or_dotdot=dot_or_dotdot,
            **common,
        ).strip("\n")

    def _stored_parts(self, stored: dict) -> list:
        """The "Parts" section of a dataframe of many files shown from the store; nothing for one file, or a listing that does not read as one."""
        try:
            parts = _parts(stored) if isinstance(stored.get("file_count"), int) and stored["file_count"] > 1 else None
        except (TypeError, ValueError, KeyError, AttributeError):
            parts = None
        if not parts or not parts["rows"]:
            return []
        keys = parts["partition_keys"]
        lines = ["## Parts", "", parts["summary"], ""]
        lines += ["| File | Size | Rows |" + "".join(f" {key} |" for key in keys), "|---|---|---|" + "---|" * len(keys)]
        for part in parts["rows"]:
            values = "".join(f" {self._in_a_cell(value)} |" for value in part["partition_values"])
            lines.append(f"| {self._in_a_cell(part['path'])} | {part['size']} | {part['rows']} |{values}")
        if parts["more"] > 0:
            lines += ["", f"And {parts['more']:,} more."]
        return lines + [""]

    def _stored_chart_specs(self, record: dict, stored: dict, prefix: str) -> list:
        """The "Chart Specs" table of a chart shown from the store: the fields its record gives, and its file in the newest snapshot's site that has it."""
        rows = [("Chart Name", _as_text(record.get("name")) or _as_text(_local_name(record))), ("Chart ID", f"`{_local_name(record)}`")]
        rows += [("Tags", ", ".join(_texts(stored.get("tags"))))]
        for label, key in (
            ("Data Series Start Date", "start_date"), ("Data Frequency", "frequency"), ("Observation Period", "observation_period"),
            ("Lag in Data Release", "release_lag"), ("Data Release Timing", "release_timing"),
            ("Seasonal Adjustment", "seasonal_adjustment"), ("Units", "units"),
        ):
            rows.append((label, _as_text(stored.get(key))))
        from chartbook import chartwords
        from chartbook.provenance import sources_line

        rows.append(("Data Series", ", ".join(_texts(stored.get("series"))) or _as_text(chartwords.lines_said(stored))))

        rows += [("Note", _as_text(stored.get("caption"))), ("Sources", _as_text(sources_line(record, self.records).removeprefix("Sources: ")))]
        held = next((e for e in record.get("snapshots") or [] if isinstance(e, dict) and e.get("present")), None)
        ext = self._stored_chart_ext(record)
        site = self._site_of(record["pipeline"], held, prefix, f"_static/{_slug(record['pipeline'])}/{_local_name(record)}{ext}") if held and ext != ".svg" else ""
        if site and not site.endswith("/index.html"):
            rows.append(("Chart File", f'<a href="{site}">{ext[1:].upper()}</a>'))
        lines = ["## Chart Specs", "", "| | |", "|---|---|"]
        lines += [f"| {label} | {value} |" for label, value in rows if value]
        return lines + [""]

    def _stored_model_sections(self, record: dict, stored: dict, from_path: str) -> list:
        """A model's scores, versions, what it was trained on and its files, from the record its snapshot holds."""
        lines: list = []
        metrics = stored.get("metrics") if isinstance(stored.get("metrics"), dict) else {}
        from chartbook.writers.react import _score

        # A score may be a word (`best_split = "2019"`): what the React page shows is what this one does
        scores = [(name, value) for name, value in metrics.items() if isinstance(name, str) and _score(value)]
        if scores:
            lines += ["## Scores", "", "| Metric | Value |", "|---|---|"]
            lines += [f"| {_as_text(name)} | {_format_metric(value)} |" for name, value in scores[:100]]
            lines += [""]
        from chartbook.writers.react import model_versions

        # The snapshot's own index was made before the snapshot, so lacks the version it was the first to hold
        snapshots = record.get("snapshots") if isinstance(record.get("snapshots"), list) else []
        kept = model_versions(record, [entry for entry in snapshots if isinstance(entry, dict)])
        if kept:
            lines += [
                "## Versions",
                "",
                "A version is made by a snapshot. Its name is the start of the model’s content hash.",
                "",
                "| Version | Made | Commit | Labels |",
                "|---|---|---|---|",
            ]
            for version in kept[:100]:
                made = f"{version['made_at'][:10]} {version['made_at'][11:16]} UTC"
                labels = ", ".join(_texts(version.get("labels")))
                this = " (this page)" if version["current"] else ""
                lines.append(f"| {_code(version.get('version', ''))}{this} | {made} | `{version['commit'][:7]}` | {labels} |")
            lines += [""]
        lines += ["## Trained On", ""]
        trained = self._trained_on(record, from_path)
        for entry in trained:
            link = entry.get("html_link") or (entry.get("link", "").removesuffix(".md") + ".html" if entry.get("link") else "")
            label = _as_text(entry["label"])
            if link and _own_asset(str(entry["label"]).rpartition(":")[0], entry["label"]) is None:
                link = ""  # what a record says is not set into an address unless it reads as an asset's ID
            shown = f'<a href="{link}">{label}</a>' if link else label
            rest = " ".join(text for text in (_as_text(entry.get("name", "")), _as_text(entry.get("note", ""))) if text)
            lines.append(f"- {shown}" + (f" - {rest}" if rest else ""))
        if not trained:
            lines.append("- Not declared")
        lines += [""]
        staleness = self._staleness(record)
        if staleness:
            lines += ["**Out of date.** It was trained on inputs that have since moved:", ""]
            lines += [f"- {_as_text(name)}" for name in staleness["stale"][:50] if isinstance(name, str)]
            lines += [""]
        files = _listed(stored)
        if files:
            lines += ["## Files", "", "| File | Size |", "|---|---|"]
            lines += [f"| {self._in_a_cell(file['path'])} | {_format_size(file['size_bytes'])} |" for file in files[:FILES_SHOWN]]
            lines += [""]
        return lines

    def _stored_files_sections(self, stored: dict, name: str) -> list:
        """A files asset's listing, its preview and how to read it, from the record its snapshot holds."""
        from chartbook.writers.stored import fenced

        lines = ["## Files", ""]
        try:
            listing = _listing(stored)
        except (TypeError, ValueError, KeyError, AttributeError):
            listing = None
        if listing:
            lines += [listing["summary"], "", "| File | Size |", "|---|---|"]
            lines += [f"| {self._in_a_cell(file['path'])} | {file['size']} |" for file in listing["rows"]]
            if listing["more"] > 0:
                lines += ["", f"And {listing['more']:,} more: `assets.index(\"file/{name}\")` lists every one."]
        else:
            lines += ["Its snapshot lists no files."]
        lines += [""]
        preview = stored.get("preview") if isinstance(stored.get("preview"), dict) else {}
        if preview.get("kind") == "text" and isinstance(preview.get("text"), str) and isinstance(preview.get("path"), str):
            lines += ["## Preview", "", f"The first lines of {_code(preview['path'])}:", "", *fenced(preview["text"]), ""]
        lines += [
            "## Reading Them",
            "",
            "ChartBook keeps these files as they are and does not read them. In a pipeline that depends on this one, "
            f"name it `<dependency>:file/{name}`:",
            "",
            "```python",
            "from chartbook import assets",
            "",
            f'paths = assets.files("<dependency>:file/{name}")      # every file, sorted',
            f'table = assets.index("<dependency>:file/{name}")      # path, size_bytes, sha256: a LazyFrame',
            "```",
            "",
        ]
        return lines

    def _tag_pages(self, tags: object) -> list:
        """The tags of a chart as this site's tag pages name them: of tags that differ only in capitals, the spelling most charts have.

        ABlog names a tag's page in small letters, so ``GDP`` and ``Gdp``
        (a chart's before its tags were kept as written, and after) were
        one page written twice, and the charts of the first were lost.
        """
        if self._tag_spellings is None:
            counts: dict = {}
            for record in self.records.values():
                if record.get("kind") == "Chart" and isinstance(record.get("tags"), list):
                    for tag in record["tags"]:
                        spelled = counts.setdefault(str(tag).casefold(), {})
                        spelled[str(tag)] = spelled.get(str(tag), 0) + 1
            self._tag_spellings = {folded: min(spelled, key=lambda t: (-spelled[t], t)) for folded, spelled in counts.items()}
        tags = tags if isinstance(tags, list) else []
        return list(dict.fromkeys(self._tag_spellings.get(str(tag).casefold(), tag) for tag in tags))

    def _chart_hub_front_matter(self, record: dict) -> list:
        """A chart hub's front matter, as a chart page has it: ABlog lists only a page with a date.

        The date is the chart file's ``modified_at``, else its newest
        snapshot's time; the category is its tags and the tags its
        dataframe's sources, as on a chart page.
        """
        moment = _as_utc((record.get("location") or {}).get("modified_at"))
        snapshots = record.get("snapshots") or []
        if moment is None and snapshots:
            moment = _as_utc(snapshots[0]["made_at"][:19] + "Z")
        moment = min(moment or datetime.now(timezone.utc), datetime.now(timezone.utc))
        lines = ["---", f'date: "{moment.astimezone().strftime("%Y-%m-%d %H:%M:%S")}"']
        dataframe = self._input_dataframe(record)
        sources = (dataframe or {}).get("sources")
        if isinstance(sources, list) and sources:
            lines.append(f'tags: "{yaml_escape(", ".join(_without_markup(s) for s in sources))}"')
        tags = record.get("tags")
        if isinstance(tags, list) and tags:
            lines.append(f'category: "{yaml_escape(", ".join(_without_markup(t) for t in self._tag_pages(tags)))}"')
        return lines + ["---", ""]

    @staticmethod
    def _stored_chart_ext(record: dict) -> str:
        """The ending of a stored chart's file in its version's site: its declared path's, where the site shows such a file."""
        from chartbook.sitefiles import TABLE_FILES

        declared = (record.get("location") or {}).get("path")
        ext = Path(declared).suffix.lower() if isinstance(declared, str) and declared else ".html"
        return ext if ext in TABLE_FILES else ".html"

    @staticmethod
    def _stored_table_ext(record: dict) -> str:
        """The ending of a stored table's display file, or else of its preview, in its version's site (``sitefiles.table_display_file``); empty for neither."""
        from chartbook.sitefiles import TABLE_FILES

        preview = record.get("preview_path") or (record.get("stored") or {}).get("preview_path")
        for declared in ((record.get("location") or {}).get("path"), preview):
            ext = Path(declared).suffix.lower() if isinstance(declared, str) else ""
            if ext in TABLE_FILES and ext != ".svg":
                return ext
        return ""

    @staticmethod
    def _svg_withheld(record: dict, site: str) -> str:
        """What the page of an SVG chart says in a site made from a store, with the chart's preview picture where it names one.

        :param site: The way from the page to the root of the site that holds the chart's files.
        """
        from chartbook.sitefiles import NAME_A_PREVIEW, PREVIEW_SHOWN, TABLE_FILES, WITHHELD

        preview = record.get("preview_path") or (record.get("stored") or {}).get("preview_path")
        ext = Path(preview).suffix.lower() if isinstance(preview, str) else ""
        if TABLE_FILES.get(ext) != "image" or ext == ".svg":
            return f"{WITHHELD['svg']} {NAME_A_PREVIEW}".replace("preview_path", "`preview_path`")
        name = _local_name(record)
        shown = f"{site}_static/{_slug(record['pipeline'])}/{name}.preview{ext}"
        said = f"{WITHHELD['svg']} {PREVIEW_SHOWN}".replace("preview_path", "`preview_path`")
        return f'{said}\n\n<p><img src="{shown}" alt="{name}" style="max-width: 100%; height: auto;"></p>'

    def _under_a_stored_chart(self, record: dict) -> list:
        """What is said under a chart, its note and where its data are from, as its pipeline's own site has it."""
        from chartbook.provenance import sources_line

        note = _as_text((record.get("stored") or {}).get("caption") or record.get("caption"))
        said = [f"Note: {note}"] if note else []
        said += [line] if (line := _as_text(sources_line(record, self.records))) else []
        return [part for line in said for part in (f'<p style="text-align: center;">{line}</p>', "")]

    def _chart_hub_embed(self, record: dict, prefix: str) -> list:
        """The chart itself on its hub, or a table's display file: the file in the newest version's site that has it, named as that version."""
        from chartbook.versions import site_path

        for entry in record.get("snapshots") or []:
            if not entry.get("present"):
                continue
            pipeline_entry = next(
                (p for p in self.records[record["pipeline"]].get("snapshots", []) if p.get("name") == entry["name"]), {}
            )
            if pipeline_entry.get("rendered") is not True:
                continue  # its site was not built, or its snapshot has left the store
            from chartbook.sitefiles import TABLE_FILES

            site = prefix + site_path(record["pipeline"], entry["name"])
            is_table = record.get("kind") == "Table"
            word = "table" if is_table else "chart"
            ext = self._stored_table_ext(record) if is_table else self._stored_chart_ext(record)
            if ext == ".svg":
                return ["## Chart", "", self._svg_withheld(record, f"{site}/"), ""]
            kind = TABLE_FILES[ext]
            chart = f"{site}/_static/{_slug(record['pipeline'])}/{'tables/' if is_table else ''}{_local_name(record)}{ext}"
            if kind == "image":
                # In a paragraph: MyST takes a bare <img> for an image of its own, and looks for the file in the sources
                embed = f'<p><img src="{chart}" alt="{_local_name(record)}" style="max-width: 100%; height: auto;"></p>'
            elif kind == "pdf":
                embed = f'<a href="{chart}" target="_blank" rel="noopener noreferrer">Open PDF {word}</a>'
            else:
                # Another person's chart: its scripts run, apart from the catalog's page
                embed = f'<iframe src="{chart}" height="500px" width="100%" sandbox="allow-scripts"></iframe>'
            return [
                f"## {word.capitalize()}",
                "",
                embed,
                "",
                *([] if is_table else self._under_a_stored_chart(record)),
                f'<a href="{chart}">Full screen {word}</a>, as the snapshot at `{entry["commit"][:7]}` holds it.',
                "",
            ]
        return []

    def page(self, record: dict) -> str:
        """The page of any record that has one: dataframe, chart, model, files, claim, table or pipeline."""
        if record.get("kind") != "Pipeline" and (record.get("location") or {}).get("kind") == "store":
            return self._asset_hub(record)
        return {
            "Dataframe": self.dataframe_page,
            "Chart": self.chart_page,
            "Model": self.model_page,
            "File": self.files_page,
            "Claim": self.claim_page,
            "Table": self.table_page,
            "Pipeline": self.pipeline_page,
        }[record["kind"]](record["id"])


def _slug(pipeline_id: str) -> str:
    return pipeline_id.replace("/", "--")


#: What a link's fragment keeps as written: a part's ``/`` and the punctuation a URL fragment allows
_FRAGMENT_SAFE = "/!$&'()*+,;=:@-._~"


#: The most rows of a table's data its own page shows
PAGE_ROWS = 200


def _first_of(shown: int, there: int, what: str, tag: bool = False) -> str:
    """The line under a table that is cut, saying so; empty where all of it is shown."""
    if there <= shown:
        return ""
    said = f"The first {shown} of {there} {what}."
    return f'<p class="cb-more">{said}</p>' if tag else f"*{said}*"


def _html_line(value: object) -> str:
    """A value set into raw HTML in a page's Markdown: escaped, its control characters and line ends spaces."""
    import html as html_mod

    from chartbook.texir import no_line_ends

    return html_mod.escape(no_line_ends(str(value)), quote=True)


#: The largest ``.md`` table a Sphinx or MkDocs page draws from its text
MAX_MD_TABLE_BYTES = 1024 * 1024


def _markdown_table_html(record: dict, resolve_cb: Optional[Callable[[str], Optional[tuple]]] = None) -> Optional[str]:
    """A ``.md`` table's file drawn as HTML: its Markdown read by markdown-it with raw HTML escaped; None for any other table.

    A link in it to ``javascript:`` or the like is refused by markdown-it's
    own check; the result is set on one line (:func:`_one_html_line`), so a
    blank line in the file never ends the HTML block of the page it is in.
    In a site laid out from a store (:func:`~chartbook.config.untrusted_source`)
    a picture fetched from elsewhere is said by its words, ``(picture: …)``, as
    the React site says it: a page opened fetches nothing from elsewhere.

    A ``cb:`` link goes where the same link in prose goes: *resolve_cb* gives
    its ``(href, title)``, or None, and then it is its words. A ``cb:``
    picture is a link too (a table cell draws nothing in place). ``$...$``
    is math as a ``.tex`` table's (:func:`chartbook.texir.math_html`): a
    span MathJax reads, or its text when it holds a command that is not
    safe; nothing else in the table is read by MathJax.
    """
    import html as html_mod

    from markdown_it import MarkdownIt
    from mdit_py_plugins.dollarmath import dollarmath_plugin

    from chartbook import texir
    from chartbook.config import untrusted_source

    location = record.get("location") or {}
    found = location.get("resolved_path")
    if location.get("kind") != "file" or not isinstance(found, str) or not found:
        return None
    path = Path(found)
    if path.suffix.lower() not in (".md", ".markdown") or not path.is_file() or path.stat().st_size > MAX_MD_TABLE_BYTES:
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    dollarmath_plugin(md, allow_digits=False, allow_labels=False)
    md.add_render_rule("math_inline", lambda self, tokens, idx, options, env: texir.math_html(tokens[idx].content))
    md.add_render_rule("math_inline_double", lambda self, tokens, idx, options, env: texir.math_html(tokens[idx].content, display=True))
    md.add_render_rule("math_block", lambda self, tokens, idx, options, env: texir.math_html(tokens[idx].content, display=True))

    def _cb_target(href: object) -> Optional[tuple]:
        if not isinstance(href, str) or not href.lower().startswith("cb:"):
            return None
        from urllib.parse import unquote

        found = resolve_cb(unquote(href)) if resolve_cb is not None else None
        return found if found else ("", None)

    def _link_open(self, tokens, idx, options, env):
        token = tokens[idx]
        target = _cb_target(token.attrGet("href"))
        dropped = target is not None and not target[0]
        env.setdefault("cb_dropped", []).append(dropped)
        if dropped:
            return ""  # a cb: link this site has no page for: its words
        if target is not None:
            token.attrSet("href", target[0])
            if target[1]:
                token.attrSet("title", " ".join(str(target[1]).split()))
        return self.renderToken(tokens, idx, options, env)

    def _link_close(self, tokens, idx, options, env):
        stack = env.get("cb_dropped") or []
        if stack and stack.pop():
            return ""
        return self.renderToken(tokens, idx, options, env)

    md.add_render_rule("link_open", _link_open)
    md.add_render_rule("link_close", _link_close)
    default_image = md.renderer.rules.get("image")

    def _image(self, tokens, idx, options, env):
        token = tokens[idx]
        alt = self.renderInlineAsText(token.children or [], options, env) or token.attrGet("title") or ""
        target = _cb_target(token.attrGet("src"))
        if target is not None:
            words = html_mod.escape(str(alt or token.attrGet("src")), quote=True)
            if not target[0]:
                return words
            title = f' title="{html_mod.escape(" ".join(str(target[1]).split()), quote=True)}"' if target[1] else ""
            return f'<a href="{html_mod.escape(target[0], quote=True)}"{title}>{words}</a>'
        if untrusted_source() and _fetched_from_elsewhere(token.attrGet("src")):
            return f"<em>(picture: {html_mod.escape(str(alt or 'not shown'), quote=True)})</em>"
        return default_image(tokens, idx, options, env)

    md.add_render_rule("image", _image)
    rendered = md.render(text).strip()
    if not rendered:
        return None
    return _one_html_line(f'<div class="mathjax_ignore tex2jax_ignore"><div class="cb-embed-md">{rendered}</div></div>')


def _fetched_from_elsewhere(src: object) -> bool:
    """Whether a picture's address is fetched from elsewhere as a browser reads it: any scheme but ``data:``, or ``//host``.

    A browser drops tabs and line ends in an address and spaces before it,
    and reads ``http:host/x`` and ``/\\host/x`` as web addresses too.
    """
    if not isinstance(src, str):
        return False
    address = re.sub(r"[\t\n\r]", "", src).lstrip("".join(map(chr, range(0x21))))  # C0 controls and space
    if address.lower().startswith("data:"):
        return False
    return re.match(r"(?i)(?:[a-z][a-z0-9+.\-]*:|[\\/]{2})", address) is not None


def _one_html_line(fragment: str) -> str:
    """Raw HTML a page sets into its Markdown, made one line whatever went into it.

    In CommonMark (and so MyST) and Python-Markdown, a blank line ends an
    HTML block and what follows is read as Markdown again, a directive
    included: a value with ``\\n\\n`` in it, from a store anyone can write,
    would be a directive in the page. Every value is set with
    :func:`_html_line`; this is the last guard, and no fragment the writers
    make has a ``<pre>`` whose line ends would matter.
    """
    from chartbook.texir import no_line_ends

    return no_line_ends(fragment)


def _column_head(column: str, units: dict) -> str:
    """A column's head with its unit, as a table's page and its embed both show it: ``mean (pct)``."""
    unit = units.get(column) if isinstance(units, dict) else None
    return f"{column} ({unit})" if isinstance(unit, str) and unit else str(column)


#: The templates a project may replace with a file of the same name in its own
#: root (a catalog's root, for the catalog's own pages), as the template table
#: of docs_src/guide/how-the-build-works.md lists them. Any other file there
#: is the project's own, a CHARTS.md or a models.md, and is never a template.
OVERRIDABLE_TEMPLATES = frozenset(
    {
        "freshness.md",
        "chart_entry_top.md",
        "chart_entry_bottom.md",
        "dataframe_manifest.md",
        "pipeline_manifest.md",
        "model_manifest.md",
        "file_manifest.md",
        "provenance.md",
        "pipeline_dependencies.md",
        "index.md",
    }
)


class _Overrides(jinja2.FileSystemLoader):
    """A project's own root as a place for templates: only the names in :data:`OVERRIDABLE_TEMPLATES` are taken from it."""

    def get_source(self, environment, template):
        if template not in OVERRIDABLE_TEMPLATES:
            raise jinja2.TemplateNotFound(template)
        return super().get_source(environment, template)

    def list_templates(self):
        return sorted(name for name in OVERRIDABLE_TEMPLATES if (Path(self.searchpath[0]) / name).is_file())


def _sandboxed(paths: list, own: Optional[Path] = None) -> jinja2.Environment:
    """A Jinja environment in the sandbox, loading templates from these folders in order.

    :param own: The project's own root, searched first for the templates a
        project may override, and for nothing else.
    """
    from jinja2.sandbox import SandboxedEnvironment

    loader = jinja2.FileSystemLoader([str(p) for p in paths])
    if own is not None:
        loader = jinja2.ChoiceLoader([_Overrides([str(own)]), loader])
    environment = SandboxedEnvironment(loader=loader)
    environment.filters["yaml_escape"] = yaml_escape
    environment.filters["literal"] = _literal
    environment.filters["cell"] = _in_a_table_cell
    environment.filters["heading"] = _heading_text
    environment.filters["name"] = _name_text
    return environment


def _laid_out_version(pipeline: dict) -> Optional[dict]:
    """Which snapshot a pipeline's folder is, for its front page; None for a working folder."""
    version = pipeline.get("from_snapshot") or {}
    if not isinstance(version, dict) or not version.get("commit") or not version.get("made_at"):
        return None
    made = version["made_at"]
    return {"short": version["commit"][:7], "made": f"{made[:10]} {made[11:16]} UTC"}


def _local_name(record: dict) -> str:
    return record["ref"]["name"]


#: A record's kind as a route of a site the React writer built names it
REACT_SEGMENT = {"Dataframe": "data", "Chart": "chart", "Table": "table", "Model": "model", "Notebook": "notebook", "Note": "note", "File": "file", "Claim": "claim"}
#: An input's kind, as its ID says it, as such a route names it
_REACT_SEGMENT = {"": "data", "dataframe": "data", "chart": "chart", "table": "table", "model": "model", "notebook": "notebook", "note": "note", "file": "file", "claim": "claim"}


def react_route(record: dict) -> str:
    """A record's page as a route of a site the React writer built: what follows its ``index.html``."""
    if record["kind"] == "Pipeline":
        return f"#/p/{_slug(record['id'])}"
    return f"#/p/{_slug(record['pipeline'])}/{REACT_SEGMENT[record['kind']]}/{_local_name(record)}"


def _react_route(record: dict) -> str:
    try:
        return react_route(record)
    except (KeyError, TypeError):
        return ""


def _as_utc(modified_at: Optional[str]) -> Optional[datetime]:
    """An index timestamp (UTC, to the second) as a time in UTC, or None."""
    if not modified_at:
        return None
    return datetime.strptime(modified_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _freshness(label: str, modified_at: Optional[str]):
    moment = _as_utc(modified_at)
    return None if moment is None else freshness_fact(label, moment)


def freshness_fact(label: str, moment: Optional[datetime]) -> Optional[dict]:
    """One "<label> <when>" fact for a page's freshness line.

    The page says *when*, not *how long ago*: a generated page is static, so
    "2 days ago" worked out at build time would be wrong the next day, and
    would make every page differ from one build to the next. The timestamp
    goes into a ``<time>`` element and ``chartbook-freshness.js`` turns it
    into relative wording when the page is read.

    Every time on the site is in UTC and says so, whatever the zone of the
    machine that built it: a naive *moment* is taken as that machine's
    local time and converted.

    :returns: ``label``, ``iso`` (ISO 8601 with offset), ``title`` (hover
        text) and ``date`` (fallback text); None when *moment* is None.
    """
    if moment is None:
        return None
    utc = moment.astimezone(timezone.utc)
    return {
        "label": label,
        "iso": utc.isoformat(timespec="seconds"),
        "title": utc.strftime("%Y-%m-%d %H:%M UTC"),
        "date": utc.strftime("%Y-%m-%d"),
    }


def yaml_escape(value) -> str:
    """Escape a value for a YAML double-quoted scalar (the front matter of a chart page)."""
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )


def check_front_matter(page: Path, pipeline_id: str, chart_id: str) -> None:
    """Refuse a chart page whose YAML front matter does not parse: Sphinx would silently misfile it.

    :raises SystemExit: Through :class:`ChartBookError`, with the field to look at.
    """
    import yaml

    content = Path(page).read_text(encoding="utf-8")
    match = re.match(r"^---\r?\n(.*?)\r?\n---(?:\r?\n|$)", content, re.DOTALL)
    if match is None:
        return
    try:
        yaml.safe_load(match.group(1))
    except yaml.YAMLError as error:
        ChartBookError(
            message="Generated chart has malformed YAML frontmatter",
            file_path=Path(page),
            hint=(
                f"Chart '{pipeline_id}:{chart_id}' produced invalid YAML frontmatter. "
                f"This usually means a field in chartbook.toml (e.g. sources, "
                f"tags, name) contains characters that are unsafe in YAML "
                f"(colons, brackets, etc.).\nYAML error: {error}"
            ),
        ).exit_with_message()


def _format_size(size_bytes) -> str:
    """A file size for a person: ``18.2 KB``, ``4.1 MB``."""
    size = float(size_bytes)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _listed(record: dict) -> list:
    """The files a record lists, each as the index writes one: a table with a path and a size. Anything else is passed over."""
    listed = record.get("files")
    return [
        entry for entry in (listed if isinstance(listed, list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("path"), str) and isinstance(entry.get("size_bytes"), int)
    ]


def _by_type(extensions: object) -> str:
    """How many files there are of each type, as a page says it: ``2 `.pdf`, 1 with no type, 3 of other types``."""
    from chartbook.files import OTHER_TYPES

    said = []
    for kind, number in (extensions if isinstance(extensions, dict) else {}).items():
        if not isinstance(number, int):
            continue
        if kind == OTHER_TYPES:
            said.append(f"{number:,} of other types")
        else:
            said.append(f"{number:,} {_code(kind) if kind else 'with no type'}")
    return ", ".join(said)


def _listing(record: dict) -> Optional[dict]:
    """A files asset's files as its page lists them: a line that sums them up, and the first :data:`FILES_SHOWN`."""
    listed = _listed(record)
    if not record.get("content_hash") or not listed:
        return None
    count = record.get("file_count") if isinstance(record.get("file_count"), int) else len(listed)
    by_type = _by_type(record.get("extensions"))
    summary = f"**{count:,} file{'s' if count != 1 else ''}**, {_format_size(record.get('size_bytes') or 0)} in all"
    summary += f": {by_type}." if by_type else "."
    keys = _keys_of(listed)
    if keys:
        summary += " " + _keys_line(listed, keys)
    rows = [{"path": f["path"], "size": _format_size(f["size_bytes"])} for f in listed[:FILES_SHOWN]]
    return {"summary": summary, "rows": rows, "more": count - len(rows), "partition_keys": keys}


def _keys_of(listed: list) -> list:
    """The keys of the ``key=value`` folders some listed file is in, in the order first met."""
    keys: dict = {}
    for entry in listed:
        for key in _partitions_of(entry):
            keys.setdefault(key, None)
    return list(keys)


def _partitions_of(entry: dict) -> dict:
    """A listed file's ``key=value`` folders, as text; empty if the entry has none it can say."""
    found = entry.get("partitions")
    if not isinstance(found, dict):
        return {}
    return {str(key): str(value) for key, value in found.items()}


def _keys_line(listed: list, keys: list) -> str:
    """One sentence on the ``key=value`` folders: each key, and its values among the files listed."""
    said = []
    for key in keys:
        values = sorted({_partitions_of(entry).get(key) for entry in listed} - {None})
        shown = ", ".join(_code(v) for v in values[:6]) + (f", … ({len(values)} values)" if len(values) > 6 else "")
        said.append(f"{_code(key)} ({shown})")
    return f"In `key=value` folders, by {'; '.join(said)}."


def _parts(record: dict) -> Optional[dict]:
    """A dataframe of many parts as its page lists them: each file with its size, its rows and its partition keys."""
    listed = _listed(record)
    if not listed or not record.get("content_hash"):
        return None
    count = record.get("file_count") if isinstance(record.get("file_count"), int) else len(listed)
    keys = _keys_of(listed)
    summary = f"**{count:,} file{'s' if count != 1 else ''}**, {_format_size(record.get('size_bytes') or 0)} in all"
    if record.get("row_count") is not None:
        summary += f", {record['row_count']:,} rows"
    summary += "."
    if keys:
        summary += " " + _keys_line(listed, keys)
    rows = [
        {
            "path": f["path"],
            "size": _format_size(f["size_bytes"]),
            "rows": f"{f['row_count']:,}" if isinstance(f.get("row_count"), int) else "",
            "partition_values": [_partitions_of(f).get(key, "") for key in keys],
        }
        for f in listed[:FILES_SHOWN]
    ]
    return {"summary": summary, "rows": rows, "more": count - len(rows), "partition_keys": [_code(key) for key in keys]}


def _format_metric(value) -> str:
    """A score for a table, as every page writes it (:func:`chartbook.writers.values.fmt_score`), escaped."""
    from chartbook.writers.values import fmt_score

    shown = fmt_score(value)
    return shown if re.fullmatch(r"-?[0-9][0-9.,e+-]*", shown) else _as_text(shown)


def _most_recent_valid_datapoints(
    parquet_path: Path,
    date_col: str = "date",
    size_threshold_mb: float = 50,
    format=None,
    read_options=None,
):
    """The least and greatest of each column's last non-null date (:func:`chartbook.utils.most_recent_valid_datapoints`)."""
    from chartbook.utils import most_recent_valid_datapoints

    return most_recent_valid_datapoints(parquet_path, date_col, size_threshold_mb, format, read_options)


def _source_glimpse(record: dict, base_dir: Path) -> str:
    """A table or query's glimpse, from its engine (:func:`chartbook.utils.source_glimpse`)."""
    from chartbook.utils import source_glimpse

    return source_glimpse(record, base_dir)
