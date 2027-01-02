"""Two names never share a file, a folder or a page, and each of those is one that every system can hold.

An ID, an asset's name, a folder or an address is the name of a file in the store, of a clone, of a page. Past bugs
(23) were two names with one path (``a/b`` and ``a--b``; two pipelines in folders ``x--y`` and ``x/y``; two charts
that differ in capitals, on a Mac), and paths that Windows cannot hold (``con.x``, one that ends in a dot) or that are
too long. Every function that makes such a name is in :data:`MAKERS` here, and is given the same odd names. One that
is not, and that cleans or joins a name, fails :func:`test_every_function_that_makes_a_name_is_here`.
"""

from __future__ import annotations

import ast
import itertools
import re
from pathlib import Path

import pytest

from chartbook import (
    backends, claims, create_data_glimpses, diagnostics, gitcache, identity, incremental, sitefiles, snapshot, store, versions,
)
from chartbook.manifest import load_manifest
from chartbook.store import windows_can_name
from chartbook.writers import note_names_taken, react, sphinx
from chartbook.writers.mkdocs import MkDocsWriter
from chartbook.writers.react import ReactWriter
from chartbook.writers.sphinx import SphinxWriter

SOURCE = Path(__file__).resolve().parents[1] / "src" / "chartbook"

# --- What names there are ----------------------------------------------------------

#: Parts of an ID, an asset's name or a folder: what a path is made with, in the places where it is taken for something else
PARTS = [
    "a", "A", "b", "a-", "-b", "a--b", "a---b", "a.b", "a_b", "a-b", "A-B", "b--c", "-", "--", "_", "_top", "x", "x.y", "y.z", "z", "con", "con.x", "aux.y.z",
    "COM1", "nul_", "t.", ".t", "..", ".git", "charts", "Charts", "tables", "index", "README", "versions", "stores", "site", "x" * 90,
]


def _valid(check, names) -> list:
    """The names that ChartBook's own rule takes: what a function is given in its life."""
    taken = []
    for name in names:
        try:
            check(name)
        except ValueError:
            continue
        taken.append(name)
    return taken


_WRITTEN = [*PARTS, *(f"{scope}/{name}" for scope, name in itertools.product(PARTS, PARTS)), "x" * 200, "x" * 201, "x" * 150 + "/" + "y" * 150]
IDS = _valid(identity.portable_pipeline_id, _WRITTEN)
#: Those of a store or a lockfile written before an ID had to be one that Windows can hold, which are read as they are
EARLIER_IDS = [one for one in _valid(identity.validate_pipeline_id, _WRITTEN) if len(one) <= identity.MAX_ID_LENGTH]
FOLDERS = [*PARTS, *(f"{one}/{two}" for one, two in itertools.product(PARTS, PARTS) if ".." not in (one, two)), "a b", "é", "e", "a/b/c", "a--b/c"]
FILES = [one for one in FOLDERS if ".." not in one.split("/")] + ["a b.png", "a%20b.png", "a_b.png", "a+b.png", "é.png", "e\u0301.png", "ü/a.png", "u/a.png", "a\nb.png"]
URLS = [
    "https://host/a/b", "https://host/a--b", "https://host/a_b", "https://host/a b", "https://host/a%20b", "https://host/a/b/c", "https://host:8443/a/b", "https://host_8443/a/b",
    "https://other/a/b", "https://host/con/b", "https://host/_con/b", "https://host/a/aux.js", "https://host/a/b.", "https://host/a/b.x", "/repos/x", "/other/x", "/repos/x y", "/repos/x_y",
    "/repos/con", "/repos/con.x", "/repos/" + "x" * 200, "/repos/" + "x" * 201, "https://host/a/é", "https://host/a/_",
]
#: Ways to write one of them, which are one repository and so one clone
SAME_URLS = [
    ("https://host/a/b", "https://host/a/b.git", "https://host/a/b/", "git@host:a/b.git", "https://me:secret@host/a/b", "ssh://git@host/a/b"),
    ("C:\\repos\\x", "C:/repos/x", "file:///C:/repos/x", "c:/repos/x"),
]
STAMPS = [("2026-10-26T18:22:05Z", "ab" * 20), ("2026-10-26T18:22:06Z", "ab" * 20), ("2026-10-26T18:22:05Z", "cd" * 20), ("2025-10-26T18:22:05.5Z", "ab" * 20)]

#: Hashes of versions, two of which start alike for longer than a name is
HASHES = ["sha256:" + "a" * 64, "sha256:" + "a" * 30 + "b" * 34, "sha256:" + "c" * 64]


def _capitals(one, other) -> bool:
    return str(one).casefold() == str(other).casefold()


def _refused_by_the_site(one: str, other: str) -> bool:
    """Whether a site of both pipelines is refused, by name, before a page is written."""
    try:
        sitefiles.refuse_pages_that_would_collide({"records": [{"kind": "Pipeline", "id": one}, {"kind": "Pipeline", "id": other}]})
    except ValueError as error:
        return repr(one) in str(error) and repr(other) in str(error)
    return False


#: Each function that makes a file's, a folder's or a page's name: how it is called, with what, and where two names may share what it
#: makes: ``(whether these two may, why)``. They share it nowhere else
MAKERS = {
    "store.pipeline_folder": (store.pipeline_folder, EARLIER_IDS, None),
    "store.snapshot_folder_name": (lambda at: store.snapshot_folder_name(*at), STAMPS, None),
    "store.root_name": (lambda at: store.root_name("/projects/" + at[0], at[1]), list(itertools.product(["a", "a b", "a/b", "a--b"], ["", "one", "two"])), None),
    "snapshot.record_name": (snapshot.record_name, FOLDERS, (_capitals, "two folders of one repository that no Mac or Windows can check out")),
    "snapshot.materialized_name": (lambda name: snapshot.materialized_name({"ref": {"name": name}}), PARTS, (_capitals, "refused in one manifest: test_what_a_manifest_takes_has_a_page_of_its_own")),
    "snapshot.version_name": (lambda given: snapshot.version_name(*given), [(one, HASHES) for one in HASHES], None),
    "versions.version_name": (lambda at: versions.version_name(at[1], at[0]), STAMPS, None),
    "versions.slug": (versions.slug, IDS, (_refused_by_the_site, "a site of both is refused")),
    "versions.site_path": (lambda at: versions.site_path(*at), list(itertools.product(["a/b", "a", "b"], ["ab12345-20261026T182205Z", "cd12345-20261026T182205Z"])), None),
    "sitefiles._slug": (sitefiles._slug, IDS, (_refused_by_the_site, "a site of both is refused")),
    "incremental._slug": (incremental._slug, IDS, (_refused_by_the_site, "a site of both is refused")),
    "writers/sphinx._slug": (sphinx._slug, IDS, (_refused_by_the_site, "a site of both is refused")),
    "writers/react._figure_key": (react._figure_key, [f"{one}:chart/{two}" for one, two in itertools.product(IDS[:40], PARTS)], None),
    "sitefiles._plain_path": (sitefiles._plain_path, FILES, (_capitals, "two files of one folder that no Mac or Windows can hold")),
    "gitcache.repository_slug": (lambda url: gitcache.repository_slug(url).as_posix(), URLS, (lambda one, other: one.replace("host:", "host_") == other.replace("host:", "host_"), "a port is written after _, which no host's name has")),
    "backends.source_env_var": (backends.source_env_var, PARTS, (lambda one, other: re.sub(r"\W", "_", one).upper() == re.sub(r"\W", "_", other).upper(), "a variable's name has letters, digits and _ alone: a machine's setting, which a person writes")),
}
#: What keeps a file or a folder of the user's own name is as legal as that name was
AS_THE_USER_NAMED_IT = {"sitefiles._plain_path", "snapshot.record_name", "snapshot.materialized_name"}

#: What cleans, joins or shortens text and makes no name of a file: what it makes, or where it is tested
NO_NAME = {
    "textcharts.as_address": "the place of a point in an address, which is looked for among those of its line",
    "textcharts.draw": "the id of the one chart in a page",
    "textcharts._no_such_column": "a short name to suggest for a column, in a sentence",
    "catalog_config.route": "which store a write goes to", "claims._plain_key": "a key to suggest, in a sentence",
    "crosslinks._as_anchor": "a heading's name, to hold a link of a page against",
    "sharing.export": "a time as a record holds it, to find a snapshot by",
    "errors._where_declared": "words of a sentence", "resolve.locate_in_catalog": "a name to look for, beside the one given",
    "create_data_glimpses.heading_anchors": "the places in one report: test_each_heading_of_a_report_has_a_place_of_its_own",
    "diagnostics._build_page_link": "the address of a page: test_the_diagnostics_lead_to_the_pages",
    "identity._sanitize_component": "an ID made of a folder's name, which names many folders alike: one ID is one pipeline, and `run` says so where it is two",
    "identity._sanitize_component_pre_07": "as _sanitize_component, before 0.7.0",
    "identity.folder_name": "the folder's own name, as it is: _sanitize_component makes the ID of it",
    "manifest.chart_page_too_long": "how long a chart's page name is: test_what_a_manifest_takes_has_a_page_of_its_own",
    "_say.folded": "the lines of a sentence", "audit._folded": "the lines of a report", "reviewed._as_read": "the words of a text, to quote in a sentence", "rowhash._hash_in": "a time in a sentence", "writers/react._number": "a time",
    "writers/stored._code_lines": "code on a page",
    "writers/stored._join_headings": "a heading's name as GitHub gives it, to hold a link of a page against",
    "sitefiles.write_pasted_pictures": "a picture's own name, under the number of its place and by _plain_path",
    "sitefiles.refuse_pages_that_would_collide": "the refusal itself",
    "snapshot._refuse_an_id_in_other_capitals": "the names of an older store, to compare",
    "reviews.add_review": "one file of many reviews: two assets may share it",
}
#: The pages of a writer, held by test_what_a_manifest_takes_has_a_page_of_its_own
OF_A_WRITER = re.compile(r"^writers/(sphinx|mkdocs|react)\.(SphinxWriter\.\w*page_path|SphinxWriter\.pipeline_page_link|ReactWriter\.page_path|_?react_route|ReactWriter\._(dependency|embed|resolve_cb)_route)$")


def _on_disk(made) -> str:
    """A path as a disk that ignores case has it."""
    return str(made).casefold()


@pytest.mark.parametrize("name", MAKERS)
def test_two_names_have_two_paths(name):
    make, given, may_share = MAKERS[name]
    wrong, held = [], {}
    for one in given:
        made = make(one)
        for other in held.get(_on_disk(made), ()):
            if not (may_share and may_share[0](one, other)):
                wrong.append(f"{one!r} and {other!r} are both {made!r}")
        held.setdefault(_on_disk(made), []).append(one)
        for part in str(made).split("/"):
            legal = windows_can_name(part) and part not in ("", ".", "..")
            if not legal and not (name in AS_THE_USER_NAMED_IT and not all(windows_can_name(p) for p in str(one).split("/"))):
                wrong.append(f"{one!r} is {made!r}, which Windows cannot hold")
            if len(part.encode("utf-8")) > 250:
                wrong.append(f"{one!r} is {len(part)} characters long")
    assert not wrong, "\n".join(wrong[:20])


def test_one_repository_has_one_clone():
    for ways in SAME_URLS:
        assert len({_on_disk(gitcache.repository_slug(url)) for url in ways}) == 1, ways


def test_every_slug_of_a_pipeline_is_the_same():
    """Five functions write a pipeline's ID as a folder of a site, and a link goes from what one wrote to what another did."""
    for pipeline in IDS:
        assert len({versions.slug(pipeline), sitefiles._slug(pipeline), incremental._slug(pipeline), sphinx._slug(pipeline)}) == 1, pipeline


# --- The pages of a site ----------------------------------------------------------------

KINDS = {"dataframes": "Dataframe", "charts": "Chart", "tables": "Table", "models": "Model", "files": "File", "claims": "Claim", "notes": "Note", "notebooks": "Notebook"}


def _entry(table: str, name: str) -> str:
    said = {
        "dataframes": 'path = "./_data/a.parquet"\ndocs = "d"', "charts": 'html_path = "./_output/a.html"', "tables": 'path = "./_output/a.tex"', "models": 'path = "./_output/a.pkl"',
        "files": 'path = "./_output/a"', "claims": 'body = "One."', "notes": 'path = "./docs_src/a.md"', "notebooks": 'path = "./src/a.ipynb"',
    }[table]
    return f'[{table}."{name}"]\nname = "One"\n{said}\n\n'


def _takes(folder: Path, pipeline: str, entries: str) -> bool:
    (folder / "chartbook.toml").write_text(f'[project]\nid = "{pipeline}"\n\n{entries}', encoding="utf-8", newline="\n")
    try:
        load_manifest(folder)
    except ValueError:
        return False
    return True


#: Pipelines whose pages could meet
SITES = ["x", "x.y", "a", "a/b", "a--b", "A/b", "a/b--c", "a--b/c", "a.b", "p" * 200]


@pytest.fixture(scope="module")
def taken(tmp_path_factory) -> dict:
    """The names of assets that a manifest takes, by kind: under the shortest ID and under the longest."""
    folder = tmp_path_factory.mktemp("names")
    for made in ("_data", "_output", "docs_src", "src"):
        (folder / made).mkdir()
    (folder / "docs_src" / "a.md").write_text("# A\n", encoding="utf-8")
    (folder / "src" / "a.ipynb").write_text('{"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}', encoding="utf-8")
    found = {(pipeline, table): [name for name in PARTS if _takes(folder, pipeline, _entry(table, name))] for pipeline in (SITES[0], SITES[-1]) for table in KINDS}
    assert all(len(names) >= 15 for (pipeline, _), names in found.items() if pipeline == "x"), found
    for table in KINDS:  # two names that a disk takes for one are no two assets
        assert not _takes(folder, "x", _entry(table, "a") + _entry(table, "A")), f"[{table}.a] and [{table}.A] in one manifest"
    return found


def _records(pipelines, taken) -> list:
    records = [{"kind": "Pipeline", "id": pipeline, "location": {"kind": "path", "value": "."}} for pipeline in pipelines]
    for pipeline, (table, kind) in itertools.product(pipelines, KINDS.items()):
        for name in taken[(pipeline if (pipeline, table) in taken else "x", table)]:
            records.append({
                "kind": kind, "id": f"{pipeline}:{kind.lower()}/{name}", "pipeline": pipeline, "ref": {"name": name},
                **({"location": {"path": f"./src/{name}.ipynb"}} if kind == "Notebook" else {}),
            })
    return records


@pytest.mark.parametrize("made_by", [SphinxWriter, MkDocsWriter, ReactWriter])
def test_what_a_manifest_takes_has_a_page_of_its_own(taken, made_by):
    """In a site of one pipeline and in a catalog of two: no page is another's, or one of the site's own, or one that a disk cannot hold.

    What would be is refused: by the manifest, or for two pipelines before the site is built. And nothing else is.
    """
    wrong = []
    react = made_by is ReactWriter
    for pipelines in [(one,) for one in SITES] + list(itertools.combinations(SITES, 2)):
        records = _records(pipelines, taken)
        writer = made_by({"records": records}, theme="pipeline" if len(pipelines) == 1 else "catalog")
        pages: dict = {page.casefold(): "the site's own" for page in writer.own_page_paths()}
        shared = []
        for record in records:
            if not writer.has_page(record):
                continue
            page = f"data/{writer.key(record)}.json" if react else writer.page_path(record)
            if page.casefold() in pages and pages[page.casefold()] != record["id"]:
                # Two of one manifest that differ in capitals are refused there
                if pages[page.casefold()].casefold() != record["id"].casefold() or len(pipelines) > 1 and pages[page.casefold()].split(":")[0] != record["id"].split(":")[0]:
                    shared.append(f"{pages[page.casefold()]} and {record['id']} are both {page}")
            pages[page.casefold()] = record["id"]
            for part in page.split("/"):
                if not windows_can_name(part) or len(part.encode("utf-8")) + len(".doctree") - len(".md") > 255:
                    wrong.append(f"{record['id']}: {page} is no name of a file everywhere")
            if react and writer.page_path(record) != "index.html" + sphinx.react_route(record):
                wrong.append(f"{record['id']}: two routes")
        try:
            sitefiles.refuse_pages_that_would_collide({"records": records}, check_charts=not react)
        except ValueError:
            if not shared:
                wrong.append(f"{pipelines} are refused, and share no page")
        else:
            wrong += shared
    assert not wrong, "\n".join(wrong[:20])


def test_two_notebooks_of_one_file_name_are_refused(tmp_path):
    """A notebook's page has its file's name, and not its name in ``chartbook.toml``."""
    notebooks = [
        {"kind": "Notebook", "id": f"x:notebook/{name}", "pipeline": "x", "ref": {"name": name}, "location": {"path": path}}
        for name, path in (("one", "./a/n.ipynb"), ("two", "./b/N.ipynb"))
    ]
    writer = SphinxWriter({"records": notebooks})
    assert len({writer.page_path(one).casefold() for one in notebooks}) == 1
    with pytest.raises(ValueError, match="'one' and 'two' of x have one file name"):
        sitefiles.copy_plan({"records": [{"kind": "Pipeline", "id": "x"}, *notebooks]}, tmp_path)


def test_publish_stages_each_file_at_a_place_of_its_own(tmp_path):
    """Files from outside the project go under ``_external/``, whose paths have no ``..``: two of them were one."""
    from chartbook import publish

    project = tmp_path / "work" / "p"
    outside = ["../data/a.csv", "../../data/a.csv", "../data/A/b.csv", "../../data/a/b.csv", "../data/more", "../../data/more/*.csv"]
    entries = "".join(f'[dataframes.d{number}]\npath = "{path}"\ndocs = "d"\n' for number, path in enumerate([*outside, "./_data/a.csv"]))
    for folder in (project / "_data", project / "../data/A", project / "../../data/a", project / "../data/more", project / "../../data/more"):
        folder.mkdir(parents=True)
        for name in ("a.csv", "b.csv"):
            (folder / name).write_text(str(folder), encoding="utf-8")
    for folder in (project / "../data", project / "../../data"):
        (folder / "a.csv").write_text(str(folder), encoding="utf-8")
    (project / "README.md").write_text("# P\n", encoding="utf-8")
    (project / "chartbook.toml").write_text(f'[project]\nid = "p"\n{entries}', encoding="utf-8")
    plan = publish.get_pipeline_publishing_plan(load_manifest(project), tmp_path / "out")
    assert len(plan) == 11 and len({str(place).casefold() for place in plan.values()}) == len(plan), plan
    assert all(place.is_relative_to(tmp_path / "out") for place in plan.values())


def test_a_note_is_named_as_no_page_of_the_site(taken):
    assert not {name.casefold() for name in taken[("x", "notes")]} & set(note_names_taken())
    assert {"charts", "tables"} <= set(note_names_taken())


def test_the_diagnostics_lead_to_the_pages(taken):
    """The report names each asset's page, from ``cb/diagnostics.html``: where the writer puts that page."""
    import posixpath

    records = _records(["a/b"], taken)
    writer, catalog = SphinxWriter({"records": records}, theme="pipeline"), SphinxWriter({"records": records}, theme="catalog")
    for record in records:
        if record["kind"] == "Notebook":
            continue
        name = record["id"] if record["kind"] == "Pipeline" else record["ref"]["name"]
        link = diagnostics._build_page_link(record["kind"].lower(), name, record.get("pipeline", record["id"]))
        page = (writer if record["kind"] == "Note" else catalog).page_path(record)
        assert posixpath.normpath(posixpath.join("cb", link)) == page.removesuffix(".md") + ".html", record["id"]


def test_each_heading_of_a_report_has_a_place_of_its_own():
    """As GitHub and Sphinx name it: ``my_data`` is ``#my_data``, and the second of two alike has a number."""
    names = [name for name in PARTS if re.search(r"[a-z]", name)]
    places = create_data_glimpses.heading_anchors(names)
    assert len(set(places)) == len(names)
    assert create_data_glimpses.heading_anchors(["my_data", "acme/rates:my-data", "a.b", "ab", "Two words"]) == ["my_data", "acmeratesmy-data", "ab", "ab-1", "two-words"]


def test_a_key_to_suggest_is_a_key():
    for text in [*FILES, "São Paulo", "S&P 500", "日本", "..", "-", " "]:
        assert re.fullmatch(r"[A-Za-z0-9._-]+", claims._plain_key(text)), text


# --- Nothing is left out ------------------------------------------------------------------

#: What a function is called that makes a name
_CALLED = re.compile(r"(^|_)(slug|page_path|page_link|route|folder_name|record_name|materialized_name|version_name|root_name|site_path|anchors?)$")


def _makes_a_name(function: ast.FunctionDef) -> bool:
    """Whether a function writes a sign of a name as another: ``/`` as ``--``, all but letters as ``_``."""
    if _CALLED.search(function.name) and not function.name.startswith(("is_", "check_")):
        return True
    for node in _own_nodes(function):
        if isinstance(node, ast.IfExp) and ".isalnum()" in ast.unparse(node.test):
            return True
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        said = [one.value if isinstance(one, ast.Constant) and isinstance(one.value, str) else None for one in node.args]
        if node.func.attr == "replace" and len(said) == 2 and said[0] in ("/", " ", ":") and said[1] and said[1] not in ("/", "\\"):
            return True
        if node.func.attr == "sub" and said and said[0] and re.match(r"\[\^(A-Za-z|a-z|a-zA-Z|\\w)|\\W", said[0]):
            return True
        if node.func.attr == "join" and isinstance(node.func.value, ast.Constant) and node.func.value.value in ("--", "__", "+") and ".split('/')" in ast.unparse(node):
            return True
    return False


def _own_nodes(function):
    left = list(ast.iter_child_nodes(function))
    while left:
        node = left.pop()
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node
            left += ast.iter_child_nodes(node)


def _functions(tree, of=""):
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield of + node.name, node
        yield from _functions(node, of + node.name + "." if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) else of)


def _makers() -> set:
    found = set()
    for path in sorted(SOURCE.rglob("*.py")):
        module = path.relative_to(SOURCE).with_suffix("").as_posix().removesuffix("/__init__")
        found |= {f"{module}.{name}" for name, node in _functions(ast.parse(path.read_text(encoding="utf-8"))) if _makes_a_name(node)}
    return {name for name in found if not OF_A_WRITER.match(name)}


def test_every_function_that_makes_a_name_is_here():
    made = _makers()
    assert not made - set(MAKERS) - set(NO_NAME), "how it is called, in MAKERS (tests/test_names_to_paths.py), or in NO_NAME why its names are of no file"
    assert not set(NO_NAME) - made, "a line in NO_NAME of a function that is gone, or makes no name"
    assert not set(MAKERS) & set(NO_NAME)


def test_a_new_function_that_makes_a_name_is_found():
    for body in ('return name.replace("/", "__")', 're.sub(r"[^A-Za-z0-9]", "_", name)', '"--".join(name.split("/"))', '"".join(c if c.isalnum() else "-" for c in name)'):
        assert _makes_a_name(ast.parse(f"def made(name):\n    {body}").body[0]), body
    assert not _makes_a_name(ast.parse('def said(name):\n    return name.replace("\\\\", "/")').body[0])
