"""A site built again after a change is, byte for byte, the site built from nothing; and one built again with no change writes nothing.

An incremental build decides what to do again, and each thing it did not know of was a page left as it was: a picture
of a note, a theme, a claim's data, another store. The changes here are not a list of those. Every file that the
project's pages are made of is changed, one after another, and an asset of every kind is renamed, taken away and added,
and after each the two sites are compared, whole.
"""

import json
import os
import re
import subprocess

from pathlib import Path

import pytest
import tomli
import tomli_w

from tests import sites
from tests.fixtures import kept_out_of_home

pytestmark = pytest.mark.usefixtures("shell_in_other_processes")

#: What may differ between two builds of the same thing, and nothing else: when it was built, and the number that Sphinx gives a
#: style sheet of MyST-NB's, which it has only where an earlier build left the file there
MAY_DIFFER = re.compile(rb"""(?x) "generated_at":\ ?"[^"]*" | (?<=__cb_built\()"[^"]*" | Last\ updated:\ [^<\n"]* | "docbuild:last-update"\ content="[^"]*" | (?<=\.css)\?v=[0-9a-f]+ """)
#: Files that are of a build and not of the site
OF_THE_BUILD = {".chartbook-built", ".chartbook-files"}


def _files(site: Path) -> dict:
    return {
        path.relative_to(site).as_posix(): MAY_DIFFER.sub(b"", path.read_bytes()) if path.name != "searchindex.js" else _words_on_a_page(path)
        for path in sorted(site.rglob("*")) if path.is_file() and path.name not in OF_THE_BUILD
    }


def _words_on_a_page(searchindex: Path) -> dict:
    """Sphinx's search, without the words that are on no page any more, which it keeps and finds nothing by, and without the numbers of two digits
    or fewer: before Sphinx 8.2 the hour and the minute of the build are words of its pages."""
    index = json.loads(re.search(r"\((\{.*\})\)", searchindex.read_text(encoding="utf-8"), re.DOTALL)[1])
    return {key: {word: on for word, on in value.items() if on != [] and not re.fullmatch("[0-9]{1,2}", word)} if isinstance(value, dict) else value for key, value in index.items()}


def _same(after: str, again: dict, fresh: dict) -> None:
    left, missing = sorted(set(again) - set(fresh)), sorted(set(fresh) - set(again))
    differ = [name for name in sorted(set(again) & set(fresh)) if again[name] != fresh[name]]
    index, new = again.get("searchindex.js", {}), fresh.get("searchindex.js", {})
    search = [f"{key}: {str(index.get(key))[:200]} and not {str(new.get(key))[:200]}" for key in sorted({*index, *new}) if index.get(key) != new.get(key)]
    assert not (left or missing or differ), (
        f"After {after}, built again it has {left[:5]} left over, lacks {missing[:5]} and has {len(differ)} other file(s): {differ[:5]} {search}"
    )


def _stamps(site: Path) -> dict:
    return {path.relative_to(site).as_posix(): (path.stat().st_mtime_ns, path.stat().st_size) for path in site.rglob("*") if path.is_file()}


def _declare(folder: Path, raw: dict) -> None:
    sites.put(folder, "chartbook.toml", tomli_w.dumps(raw))


def _declared(folder: Path) -> dict:
    return tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))


def _change_file(name: str):
    def change(folder: Path) -> None:
        path = folder / name
        if path.suffix == ".parquet":
            import polars as pl

            pl.DataFrame({"date": ["2020-01-01", "2021-02-03"], "x": [1.5, 2.5]}).write_parquet(path)
        elif path.suffix == ".png":
            path.write_bytes(path.read_bytes()[:-1] + b"\0")  # of the same size
        else:
            text = path.read_text(encoding="utf-8")
            other = text.replace("first", "later").replace("First", "Later").replace("5.02", "5.03").replace("0.1", "0.2").replace("a,1", "a,2")
            assert other != text, name
            sites.put(folder, name, other)
        # As `git checkout` of an earlier version may leave it: newer is not what makes a file another
        os.utime(path, (path.stat().st_atime, path.stat().st_mtime - 86400))

    return change


def _of_each_kind(change):
    def of(folder: Path) -> None:
        raw = _declared(folder)
        for section in sites.SECTIONS:
            change(raw[section], folder)
        _declare(folder, raw)

    return of


def _add(entries, folder):
    name, entry = next(iter(entries.items()))
    path = Path(entry.get("path", "values.toml"))  # its own file: two pages of one name are refused
    if (folder / path).is_file():
        path = path.with_stem("another_" + path.stem)
        (folder / path).write_bytes((folder / entry.get("path", "values.toml")).read_bytes())
    entries[f"two{name.removeprefix('one')}"] = {**entry, "name": "Two", **({"path": path.as_posix()} if "path" in entry else {})}


def _rename(entries, folder):
    for entry in entries.values():
        entry["name"] = f"{entry.get('name', 'N')} Renamed"


def _tag(entries, folder):
    for entry in entries.values():
        entry["tags"] = ["B", "c"]


def _drop(entries, folder):
    entries.popitem()


def _project_says(**said):
    def change(folder: Path) -> None:
        raw = _declared(folder)
        raw["project"].update(said)
        _declare(folder, raw)

    return change


def _gone(name: str):
    return lambda folder: (folder / name).unlink()


def _changes(folder: Path) -> list:
    """Every change, by what it is called, in lots of which none hides another: each file of the project, then what is declared."""
    files = subprocess.run(["git", "ls-files"], cwd=folder, check=True, capture_output=True, text=True).stdout.splitlines()
    changes = {f"another {name}": _change_file(name) for name in files if name not in ("chartbook.toml", ".gitignore")}
    return [
        changes,
        # A page added has Sphinx draw every page's menu again, which hid that a name's change did not
        {"an asset of each kind added": _of_each_kind(_add)}, {"every asset renamed": _of_each_kind(_rename)}, {"other tags": _of_each_kind(_tag)},
        {"an asset of each kind taken away": _of_each_kind(_drop),
         "a page of the site taken away": lambda folder: (_gone("site_pages/data.md")(folder), sites.put(folder, "site_pages/other.md", "# Other\n"))},
        {"another name for the project": _project_says(name="Again and again"), "no logo": _project_says(logo=""), "a commit": sites.commit},
    ]


def _built_again(folder: Path, writer: str, at_once: int) -> None:
    sites.chartbook(folder, "docs build --incremental", writer)
    lots = [list(lot.items()) for lot in _changes(folder)]
    assert sum(map(len, lots)) > 25
    for start, some in enumerate(lot[first:first + at_once] for lot in lots for first in range(0, len(lot), at_once)):
        for _, change in some:
            change(folder)
        sites.chartbook(folder, "docs build --incremental", writer)
        fresh = folder.parent / f"fresh{start}"
        sites.chartbook(folder, f"docs build -f {fresh} --docs-build-dir {folder.parent / f'built{start}'}", writer)
        _same(" and ".join(name for name, _ in some), _files(folder / "docs"), _files(fresh))
    # `git checkout` of an older site: newer than what was built, of the same size, and not the same
    (page := folder / "docs/index.html").write_bytes(page.read_bytes().replace(b"<html", b"<HTML"))
    sites.chartbook(folder, "docs build --incremental", writer)
    _same("a page of the site put back", _files(folder / "docs"), _files(fresh))
    before = _stamps(folder / "docs")
    sites.chartbook(folder, "docs build --incremental", writer)
    after = _stamps(folder / "docs")
    assert before == after, "a second build with nothing changed wrote files again"


@pytest.mark.parametrize(("writer", "at_once"), [("react", 1), ("sphinx", 8)])
def test_a_pipelines_site(writer, at_once, tmp_path):
    """Sphinx takes two seconds a build, so there a few changes are made between two of them: each is of another page."""
    sites.one_of_each(tmp_path / "p")
    _built_again(tmp_path / "p", writer, at_once)


def test_every_file_a_page_is_made_of_is_one_that_a_build_looks_at(tmp_path):
    """A picture of a note, and a script beside a chart, were each a file that ``docs build --incremental`` and ``--watch`` did not know of."""
    from chartbook.incremental import snapshot_inputs
    from chartbook.manifest import load_manifest

    folder = tmp_path / "p"
    sites.one_of_each(folder)
    there = {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file() and ".git" not in path.parts}
    looked_at = {Path(path).relative_to(folder).as_posix() for path in snapshot_inputs(load_manifest(folder), folder) if Path(path).is_relative_to(folder)}
    assert len(there) > 20 and there - looked_at == {".gitignore"}


def _new_version(change):
    def of(folder: Path) -> None:
        change(folder)
        sites.commit(folder, "Another version")
        sites.chartbook(folder, "run --snapshot", "react")

    return of


def _another_pipeline(folder: Path) -> None:
    other = folder.parent / "q"
    sites.one_of_each(other)
    raw = _declared(other)
    raw["project"].update(id="acme/other", name="Other")
    raw["dependencies"] = {"acme/again": {"path": "../p"}}
    raw["charts"]["one"]["depends_on"] = ["acme/again:dataframe/one"]  # so that its page says what the first one's record does
    _declare(other, raw)
    _new_version(lambda _: None)(other)


def _catalog_says(folder: Path) -> None:
    catalog = Path.home() / ".chartbook/catalog.toml"
    raw = tomli.loads(catalog.read_text(encoding="utf-8")) if catalog.is_file() else {"type": "catalog"}
    raw.setdefault("project", {}).update(name="Another name", show_reviews=False)
    sites.put(catalog.parent, catalog.name, tomli_w.dumps(raw))


@pytest.mark.parametrize(("writer", "at_once"), [("react", 1), ("sphinx", 3)])
def test_a_catalogs_site(writer, at_once, tmp_path):
    """A catalog is built again on what is there unless ``--clean`` is typed, so here each build is followed by one that starts from nothing. (MkDocs' starts so each time.)"""
    folder = tmp_path / "p"
    sites.one_of_each(folder)
    changes = {
        "a second pipeline": _another_pipeline,
        "every asset renamed": _new_version(_of_each_kind(_rename)),
        "an asset of each kind added": _new_version(_of_each_kind(_add)),
        "other tags, and other data": _new_version(lambda folder: (_of_each_kind(_tag)(folder), _change_file("one.parquet")(folder), _change_file("one.html")(folder))),
        "an asset of each kind taken away": _new_version(_of_each_kind(_drop)),
        "another name for the catalog": _catalog_says,
    }
    with kept_out_of_home(tmp_path / "home"):
        sites.put(Path(os.environ["CHARTBOOK_SYSTEM_SETTINGS"]).parent, Path(os.environ["CHARTBOOK_SYSTEM_SETTINGS"]).name, "")
        _new_version(lambda _: None)(folder)
        sites.chartbook(folder, "catalog build", writer)
        site = Path.home() / ".chartbook/docs"
        for start in range(0, len(changes), at_once):
            for change in list(changes.values())[start:start + at_once]:
                change(folder)
            sites.chartbook(folder, "catalog build", writer)
            again, before = _files(site), _stamps(site)
            if start + at_once >= len(changes):
                sites.chartbook(folder, "catalog build", writer)
                assert _stamps(site) == before, "a second build with nothing changed wrote files again"
            sites.chartbook(folder, "catalog build --clean", writer)
            _same(" and ".join(list(changes)[start:start + at_once]), again, _files(site))
