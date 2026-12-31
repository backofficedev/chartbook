"""A snapshot made with ``--as-is`` where one would have been refused says so: in its record, and wherever a list or a page speaks of it.

One made after a failed range check, with an output older than its data, or of files nobody here had built, looked like
any other: neither its ``snapshot.json`` nor the catalog said a word. A snapshot whose record has no such words, as every
one made before, says nothing.
"""

import html
import json
import re

import pytest
from click.testing import CliRunner

from chartbook import snapshot
from chartbook.cli import main
from chartbook.store import FolderStore
from tests.sites import chartbook, commit, put

# In brackets, since cmd.exe writes each blank before `>` and before a later `&&` into the file
MANIFEST = """\
[project]
id = "acme/rates"

[scripts]
build = "(echo x)> out.csv"

[dataframes.rates]
path = "./out.csv"
"""
NOT_BUILT = "acme/rates has not been built by chartbook run here."
FAILED = "its last build here failed, was stopped, or is still running (it began "


@pytest.fixture()
def work(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    home = root / "home"
    put(home, "catalog.toml", f'[project]\nname = "Catalog"\n\n[stores.default]\nurl = "{(root / "store").as_posix()}"\n')
    monkeypatch.setattr("chartbook.config.get_global_config_dir", lambda: home)
    monkeypatch.setenv("CHARTBOOK_STORE", str(root / "store"))
    monkeypatch.setenv("CHARTBOOK_CACHE", str(root / "cache"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    folder = root / "rates"
    put(folder, "chartbook.toml", MANIFEST)
    put(folder, "README.md", "# Rates\n")
    put(folder, ".gitignore", "out.csv\ndocs/\n_docs*/\n")
    commit(folder)
    monkeypatch.chdir(folder)
    return folder


def _typed(*words, code=0):
    result = CliRunner().invoke(main, list(words))
    assert result.exit_code == code, result.output
    return result.output


def _answer(*words):
    return json.loads(CliRunner().invoke(main, [*words, "--json"]).stdout)["result"]


def _record(work):
    """``built_with`` of the newest snapshot, as its file has it."""
    store = work.parent / "store"
    taken = snapshot.readable_snapshots(FolderStore(store))[0][-1]
    return json.loads(next(taken.path.parent.rglob("snapshot.json") if taken.path.is_dir() else iter([taken.path])).read_text(encoding="utf-8"))["built_with"]


def _fails(work):
    put(work, "chartbook.toml", MANIFEST.replace("out.csv\"\n", "out.csv && exit 1\"\n", 1))
    commit(work, "A step that fails")
    _typed("run", code=1)


def test_one_of_files_that_no_run_built_here(work):
    put(work, "out.csv", "x\n")
    refused = _typed("snapshot", code=1)
    assert NOT_BUILT.rstrip(".") in refused.replace("`", "")  # a page is no place to type it
    said = _typed("snapshot", "--as-is")
    assert _record(work)["let_through"] == [NOT_BUILT] and _record(work)["run"] is False
    assert f"Taken with --as-is: {NOT_BUILT}" in said


def test_one_after_a_build_that_failed_in_every_list(work):
    _fails(work)
    (why,) = [line.removeprefix("Error: acme/rates: ") for line in _typed("snapshot", code=1).splitlines() if FAILED in line]
    assert _answer("snapshot", "--as-is")["let_through"] == [why]  # the refusal's own words
    assert _record(work)["let_through"] == [why]
    assert f"Taken with --as-is: {why}" in " ".join(_typed("ls", "versions").split())
    assert [one["let_through"] for one in _answer("ls", "versions")["snapshots"]] == [[why]]
    # A project that doit builds has the same words at each of its snapshots: said once, and the others point to it
    put(work, "README.md", "# Rates, again\n")
    commit(work)
    _typed("snapshot", "--as-is")
    listed = _typed("ls", "versions")
    assert " ".join(listed.split()).count(why) == 1 and listed.count("(--as-is, as above)") == 1, listed


def test_one_with_an_output_older_than_its_data(work):
    text = MANIFEST.replace("out.csv\"\n", "out.csv && (echo c)> c.html\"\n", 1) + '\n[charts.c]\npath = "./c.html"\ndepends_on = ["dataframe/rates"]\n'
    put(work, "chartbook.toml", text)
    put(work, ".gitignore", "out.csv\nc.html\n")
    commit(work)
    _typed("run")
    put(work, "chartbook.toml", text.replace("(echo x)>", "(echo y)>").replace(" && (echo c)> c.html", ""))
    _typed("run")
    _typed("lock", "outputs", "--update")
    commit(work)
    _typed("snapshot", "--as-is")
    assert _record(work)["let_through"] == ["chart/c is older than its data: dataframe/rates changed, and ./c.html was not written again."]


def test_nothing_is_said_where_nothing_was_let_through(work):
    _typed("run")
    commit(work)
    assert "as-is" not in _typed("snapshot", "--as-is")  # typed, and nothing stood in its way
    assert "let_through" not in _record(work) and _record(work)["run"] is True
    assert "as-is" not in _typed("ls", "versions") and _answer("ls", "versions")["snapshots"][0]["let_through"] == []


def test_a_build_of_the_same_files_makes_one_that_says_nothing(work):
    put(work, "out.csv", "x\n")
    _typed("lock", "outputs", "--as-is")
    commit(work)
    _typed("snapshot", "--as-is")
    assert "let_through" in _record(work)
    _typed("run")
    assert "Snapshot made" in _typed("snapshot")
    assert "let_through" not in _record(work) and _record(work)["run"] is True


def test_a_lineage_says_it_of_what_was_read(work):
    _fails(work)
    _typed("snapshot", "--as-is")
    reader = work.parent / "reader"
    put(reader, "chartbook.toml", '[project]\nid = "acme/reader"\n\n[dependencies]\n"acme/rates" = {}\n')
    commit(reader)
    here = ("--project-dir", str(reader))
    _typed("lock", "inputs", *here)
    (up,) = _answer("lineage", *here)["root"]["children"]
    assert len(up["let_through"]) == 1 and up["let_through"][0].startswith(FAILED)
    assert f"Taken with --as-is: {FAILED}" in " ".join(_typed("lineage", *here).split())


@pytest.mark.parametrize("writer", ["react", "sphinx", "mkdocs"])
def test_every_site_says_it(work, writer):
    _typed("run")
    commit(work)
    _typed("snapshot")
    _fails(work)
    _typed("snapshot", "--as-is")
    chartbook(work, "catalog build --no-gc-reminder", writer)
    site = work.parent / "home" / "docs"
    if writer == "react":
        assert site.joinpath("site.js").read_text(encoding="utf-8").count(f"Taken with --as-is: {FAILED}") == 2  # the pipeline's list, and the dataframe's
        return
    for page in ("cb/versions.html", "cb/pipelines/acme--rates.html", "cb/dataframes/acme--rates/rates.html"):
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", "", site.joinpath(page).read_text(encoding="utf-8"))).split())
        assert text.count(f"taken with --as-is: {FAILED}") == 1, page


@pytest.mark.parametrize("held", ["a word", {"a": 1}, 3, None, [], [""], [3, None]])
def test_a_record_of_another_shape_says_nothing(held):
    taken = snapshot.Snapshot("acme/rates", "a" * 40, "", "2026-01-01T00:00:00Z", {}, built_with={"let_through": held})
    assert taken.let_through == [] and snapshot.let_through_said(held) == ""


def test_what_a_store_holds_is_shown_as_text():
    """Whoever can write to the store can write these words."""
    from chartbook.writers.sphinx import _let_through

    said = _let_through({"let_through": ["<script>alert(1)</script>\n\n# [a](javascript:b) `c`"]})
    assert "<script" not in said and "\n" not in said and said.count("`") == 2, said
