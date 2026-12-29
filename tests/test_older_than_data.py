"""A build that changed data and left an output that is made from it: said, and no snapshot of it, until the output is written.

A chart's script was renamed, or left out of the build: ``chartbook run`` changed the prices, left the chart of the ones
before, and said Built. ``chartbook lock outputs --update``, ``run --check`` and ``audit`` were content, and the snapshot
held new prices beside a chart of the old.

As much is tested the other way: where nothing is wrong, nothing is said.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import pytest
from click.testing import CliRunner

from chartbook import built, older, snapshot
from chartbook.cli import main
from chartbook.store import FolderStore

MANIFEST = """\
[project]
id = "acme/prices"
name = "Prices"

[scripts]
build = '"PYTHON" build.py'

[dependencies]
"acme/up" = {}

[dataframes.raw]
path = "./_data/raw.csv"

[dataframes.cleaned]
path = "./_data/cleaned.csv"
depends_on = ["dataframe/raw"]

[models.fit]
path = "./_output/fit.json"
depends_on = ["dataframe/cleaned"]

[charts.prices]
path = "./_output/prices.html"
depends_on = ["dataframe/cleaned"]

[charts.yields]
path = "./_output/yields.html"
depends_on = ["acme/up:dataframe/series"]

[claims.level]
name = "The level"
body = "It has a level."
depends_on = ["model/fit"]
data_path = "./claims/level.toml"
"""
#: Each step writes one output from what is on disk. ``steps`` has the ones that this build takes, "!" stops it
BUILD = """\
import json
import sys
from pathlib import Path

from chartbook import claims, data

asked = json.loads(Path("steps.json").read_text(encoding="utf-8"))


def rows(path):
    return Path(path).read_text(encoding="utf-8").replace('"', "").split()[1:]


def put(path, text):
    Path(path).parent.mkdir(exist_ok=True)
    Path(path).write_text(text, encoding="utf-8", newline="\\n")


for step in sys.argv[1:] or asked["steps"]:
    if step == "!":
        sys.exit(3)
    if step == "raw":
        put("_data/raw.csv", "x\\n" + "\\n".join(asked["quote"] + str(one) + asked["quote"] for one in asked["raw"]) + "\\n")
    if step == "cleaned":
        put("_data/cleaned.csv", "x\\n" + "\\n".join(str(int(one) // 10) for one in rows("_data/raw.csv")) + "\\n")
    if step == "fit":
        put("_output/fit.json", json.dumps({"fit": rows("_data/cleaned.csv"), "date": asked["date"]}))
    if step == "prices":
        put("_output/prices.html", f"<html>{rows('_data/cleaned.csv')}</html>")
    if step == "yields":
        put("_output/yields.html", f"<html>{data.load('acme/up:series').collect()['x'].to_list()}</html>")
    if step == "level":
        claims.write("level", {"level": float(json.loads(Path("_output/fit.json").read_text(encoding="utf-8"))["fit"][-1])})
"""
ALL = ["raw", "cleaned", "fit", "prices", "yields", "level"]
SAID = "chart/prices is older than its data: dataframe/cleaned changed, and ./_output/prices.html was not written again."


def _put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _git(folder, *words):
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *words], cwd=folder, check=True, capture_output=True)


def _commit(folder, said):
    if not (folder / ".git").exists():
        _git(folder, "init", "--quiet")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "--allow-empty", "-m", said)


def _typed(*words):
    return CliRunner().invoke(main, list(words))


def _text(result):
    return " ".join(result.output.split())


class Project:
    def __init__(self, root):
        self.root, self.home = root, root / "prices"
        self.asked = {"steps": ALL, "raw": [10, 20], "quote": "", "date": ""}

    def builds(self, steps=None, code=0, **asked):
        """Type ``chartbook run`` with these steps in the build; what it says."""
        self.asked.update(asked)
        _put(self.home / "steps.json", json.dumps({**self.asked, "steps": ALL if steps is None else steps}))
        result = _typed("run")
        assert result.exit_code == code, result.output
        return result

    def by_hand(self, *steps):
        subprocess.run([sys.executable, "build.py", *steps], cwd=self.home, check=True)

    def upstream(self, level):
        _put(self.root / "up" / "series.csv", f"x\n1\n{level}\n")
        _commit(self.root / "up", f"Level {level}")
        snapshot.make(self.root / "up", FolderStore(self.root / "store"), ask=False)

    def older(self):
        return [one.output for one in older.found(self.home)]

    def is_right(self):
        """Whether every command is content."""
        assert self.older() == []
        _typed("lock", "outputs", "--update")
        _commit(self.home, "Built")
        for words in (("run", "--check"), ("audit",), ("snapshot",)):
            result = _typed(*words)
            assert "older than" not in result.output and (words[0] == "audit" or result.exit_code == 0), result.output
        return True


@pytest.fixture()
def work(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    monkeypatch.setenv("CHARTBOOK_STORE", str(root / "store"))
    monkeypatch.setenv("CHARTBOOK_CACHE", str(root / "cache"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    _put(root / "up" / "chartbook.toml", '[project]\nid = "acme/up"\n\n[dataframes.series]\npath = "series.csv"\n')
    project = Project(root)
    project.upstream(5)
    _put(project.home / "chartbook.toml", MANIFEST.replace("PYTHON", sys.executable))
    _put(project.home / "build.py", BUILD)
    _put(project.home / "README.md", "# Prices\n")
    _put(project.home / ".gitignore", "_data/\n_output/\nsteps.json\ndocs/\n")
    monkeypatch.chdir(project.home)
    _commit(project.home, "Prices")
    assert "older than" not in project.builds().output
    return project


# --- It is said, by every command, until the output is written ------------


def test_a_chart_that_the_build_left_is_said_and_no_snapshot_is_made_of_it(work):
    assert work.is_right()
    left = work.builds(["raw", "cleaned", "fit", "level"], raw=[10, 90])
    assert SAID in _text(left) and "chartbook run" in left.output, left.output
    assert "chartbook snapshot" not in left.output  # it would be refused

    # Neither a second run, nor the lock, nor a commit makes it new
    assert _typed("lock", "outputs", "--update").exit_code == 0
    _commit(work.home, "New prices")
    assert SAID in _text(work.builds([]))
    for words in (("run", "--check"), ("audit",), ("snapshot",), ("run", "--snapshot")):
        result = _typed(*words)
        assert result.exit_code == 1 and SAID in _text(result), (words, result.output)
    assert _typed("audit", "claim/level").exit_code == 0  # it does not rest on the chart

    # What is on disk, as it is
    before = len(list((work.root / "store").rglob("snapshot.json")))
    assert _typed("snapshot", "--as-is").exit_code == 0
    assert len(list((work.root / "store").rglob("snapshot.json"))) == before + 1

    # The way out that is printed, where the build writes the file ...
    os.unlink(work.home / "_output" / "prices.html")
    assert "older than" not in work.builds(["raw", "cleaned", "fit", "prices", "level"]).output
    assert work.is_right()


def test_a_chart_made_again_by_hand_is_of_the_data_that_is_there(work):
    work.builds(["raw", "cleaned"], raw=[10, 90])
    assert "chart/prices" in work.older()
    work.by_hand("prices", "fit", "level")
    assert work.older() == []
    work.builds([])
    assert work.is_right()


def test_to_look_at_the_chart_makes_it_no_newer(work):
    """macOS notes on a file that it was opened, and a sync that it was sent: its attributes change, and the time that says so."""
    def opened():
        for file in (work.home / "_output").iterdir():
            os.chmod(file, file.stat().st_mode)

    opened()
    left = work.builds(["raw", "cleaned", "fit", "level"], raw=[10, 90])
    assert SAID in _text(left), left.output
    opened()
    for words in (("run", "--check"), ("audit",)):
        result = _typed(*words)
        assert result.exit_code == 1 and SAID in _text(result), (words, result.output)
    assert SAID in _text(work.builds([]))
    if os.name == "nt":
        return  # it keeps no time at which a file's attributes changed: that the same bytes with the same times were written again leaves no mark
    # ... and one that a build copied, with the time it had, is written
    shutil.copy2(work.home / "_output" / "prices.html", work.home / "copy.html")
    _put(work.home / "build.py", BUILD + "import shutil\nshutil.copy2('copy.html', '_output/prices.html')\n")
    assert "older than" not in work.builds([]).output


def test_a_run_that_makes_the_snapshot_itself_knows_the_rows_too(work, monkeypatch):
    """``chartbook run --snapshot`` locks no output, so nothing had hashed the rows, and it took the chart of the ones before."""
    os.unlink(work.home / "chartbook.lock")
    monkeypatch.setenv("CHARTBOOK_CACHE", str(work.root / "another cache"))  # the first build here, as in a script that types no other command
    _typed("lock", "inputs")
    for steps, raw, code in ((ALL, [10, 20], 0), (["raw", "cleaned", "fit"], [10, 90], 1)):
        _put(work.home / "asked.json", json.dumps({**work.asked, "steps": steps, "raw": raw}))
        _put(work.home / "build.py", BUILD.replace("steps.json", "asked.json"))
        _commit(work.home, "Asked")
        result = _typed("run", "--snapshot")
        assert result.exit_code == code, result.output
        assert ("chart/prices (./_output/prices.html): dataframe/cleaned changed" in _text(result)) is bool(code), result.output
        assert not json.loads((work.home / "chartbook.lock").read_text(encoding="utf-8")).get("outputs")


def test_the_source_of_a_paper_is_prose(work):
    """Under [files], as a coauthor finds it in the catalog: the way out that was printed is to delete it."""
    manifest = work.home / "chartbook.toml"
    for name, path in (("paper", "report/paper.tex"), ("printed", "_output/paper.pdf")):
        _put(work.home / path, "The level is high.\n")
        _put(manifest, manifest.read_text(encoding="utf-8") + f'\n[files.{name}]\npath = "./{path}"\ndepends_on = ["dataframe/cleaned"]\n')
    _commit(work.home, "A paper")
    work.builds()
    work.builds(raw=[10, 90])
    assert work.older() == ["file/printed"]


def test_what_is_to_stay_as_it_is_has_its_way_out(work):
    """A chart made by hand once a month, a model trained once a week, of data that is pulled each day."""
    left = work.builds(["raw", "cleaned", "prices", "level"], raw=[10, 90])
    assert "take data that it does not use out of `depends_on`, or mark it `keep = true`" in _text(left), left.output
    manifest = work.home / "chartbook.toml"
    _put(manifest, manifest.read_text(encoding="utf-8").replace("[models.fit]\n", "[models.fit]\nkeep = true\n"))
    assert "older than" not in work.builds(["raw", "cleaned", "prices", "level"], raw=[10, 95]).output
    assert work.is_right()


def test_each_answer_in_json_names_the_output_and_what_changed(work):
    work.builds(["raw", "cleaned", "fit", "level"], raw=[10, 90])
    ran = json.loads(_typed("run", "--json").stdout)["result"]
    left = [{"id": "acme/prices:chart/prices", "declared_path": "./_output/prices.html", "changed_ids": ["acme/prices:dataframe/cleaned"], "resting_ids": []}]
    assert ran["ran"][-1]["older_outputs"] == left
    audited = json.loads(_typed("audit", "--json").stdout)["result"]
    assert audited["older_outputs"] == left and audited["passed"] is False


@pytest.mark.parametrize(("built_again", "named", "changed", "under"), [
    # One step at a time: what was left is named, and what rests on it is said after it
    (["raw", "cleaned", "prices", "level"], "model/fit", "dataframe/cleaned", ("claim/level",)),
    (["raw", "fit", "prices", "level"], "dataframe/cleaned", "dataframe/raw", ("chart/prices", "claim/level", "model/fit")),
    (["raw", "cleaned", "fit", "prices"], "claim/level", "dataframe/cleaned", ()),
])
def test_what_was_left_is_named_with_what_rests_on_it(work, built_again, named, changed, under):
    work.builds(built_again, raw=[10, 90])
    assert [(one.output, one.changed, one.under) for one in older.found(work.home)] == [(named, (changed,), under)]
    assert _typed("run", "--check").exit_code == 1


def test_a_pin_that_moved_under_a_chart_the_build_left(work):
    work.upstream(6)
    assert _typed("lock", "inputs", "--update").exit_code == 0
    said = _text(work.builds(["raw", "cleaned", "fit", "prices", "level"]))
    assert "chart/yields is older than its data: acme/up:dataframe/series changed, and ./_output/yields.html was not written again." in said
    assert _typed("snapshot").exit_code == 1
    work.builds()
    assert work.is_right()


def test_a_build_that_failed_between_does_not_hide_it(work):
    work.builds(["raw", "cleaned", "!"], code=3, raw=[10, 90])
    work.builds(["fit", "level"])
    assert work.older() == ["chart/prices"]


def test_a_number_that_came_out_the_same_is_written_when_it_is_made_again(work):
    """``claims.write`` leaves a file alone that has the same bytes: not one that is older than its data, or the way out would not work."""
    work.builds(["raw", "cleaned", "fit", "prices"], raw=[50, 20])
    assert work.older() == ["claim/level"]
    work.by_hand("level")
    assert work.older() == []
    work.builds([])
    assert work.is_right()


# --- It is not said where nothing is wrong --------------------------------


def test_the_same_rows_written_again_are_no_new_data(work):
    work.builds(["raw"], quote='"')
    assert work.is_right()


def test_an_output_written_again_with_the_same_bytes_is_new(work):
    _put(work.home / "build.py", BUILD.replace("<html>{rows('_data/cleaned.csv')}", "<html>{len(rows('_data/cleaned.csv'))}"))
    work.builds()
    work.builds(raw=[10, 90])
    assert work.is_right()


def test_data_that_a_step_in_between_does_not_pass_on(work):
    """The raw prices changed, the cleaned ones came out as they were, and the build tool drew nothing again: as it should be."""
    work.builds(["raw", "cleaned"], raw=[11, 29])
    assert work.is_right()


def test_data_that_went_back_to_what_it_was(work):
    work.builds(["raw", "cleaned"], raw=[10, 90])
    assert work.older()
    work.builds(["raw", "cleaned"], raw=[10, 20])
    assert work.is_right()


def test_a_model_with_a_date_in_it_is_not_new_data(work):
    work.builds(["fit"], date="tomorrow")
    assert work.is_right()


def test_an_output_marked_keep_is_left_on_purpose(work):
    manifest = work.home / "chartbook.toml"
    _put(manifest, manifest.read_text(encoding="utf-8").replace("[models.fit]\n", "[models.fit]\nkeep = true\n"))
    work.builds()
    work.builds(["raw", "cleaned", "prices"], raw=[10, 90])
    assert work.older() == []
    assert "older than its data" not in _typed("run", "--check").output


def test_a_clone_and_a_folder_without_a_note_say_nothing(work, monkeypatch):
    """Nothing is known of what its outputs were made with."""
    work.builds(["raw", "cleaned"], raw=[10, 90])
    clone = work.root / "clone"
    shutil.copytree(work.home, clone)
    assert older.found(clone) == []
    os.unlink(built.note_path(work.home))
    assert work.older() == []
    work.builds([])
    assert work.is_right()


def test_data_that_a_checkout_put_there(work):
    """The data, the chart and the pins are in git: a colleague's commit has the three together, though git writes only what differs."""
    _put(work.home / ".gitignore", "steps.json\n")
    work.builds()
    _typed("lock", "outputs", "--update")
    _commit(work.home, "In git")
    work.builds(raw=[10, 90])
    _put(work.home / "_output" / "prices.html", "<html>one that does not change</html>")
    _typed("lock", "outputs", "--update")
    _commit(work.home, "New prices")
    _git(work.home, "checkout", "--quiet", "HEAD~1", "--", "_data")
    _git(work.home, "commit", "--quiet", "-am", "The prices before")
    work.builds([])
    assert "chart/prices" not in work.older()


def test_data_that_restore_put_back(work):
    assert work.is_right()
    work.builds(["raw", "cleaned", "fit", "level"], raw=[10, 90])
    assert work.older() == ["chart/prices"]
    for one in ("raw.csv", "cleaned.csv"):
        os.unlink(work.home / "_data" / one)
    assert _typed("restore", "dataframe/raw", "dataframe/cleaned").exit_code == 0
    assert work.older() == []
    work.builds([])
    assert "chart/prices" not in work.older()


def test_an_output_that_says_it_is_made_from_something_else_now(work):
    work.builds(["raw", "cleaned", "fit", "level"], raw=[10, 90])
    manifest = work.home / "chartbook.toml"
    _put(manifest, manifest.read_text(encoding="utf-8").replace('prices.html"\ndepends_on = ["dataframe/cleaned"]\n', 'prices.html"\n'))
    assert "older than its data" not in _typed("run", "--check").output


def test_a_notebook_that_was_not_run_has_no_result_to_be_old(work):
    """It is source: the build runs it into another file, and leaves this one."""
    manifest = work.home / "chartbook.toml"
    _put(manifest, manifest.read_text(encoding="utf-8") + '\n[notebooks.look]\npath = "look.ipynb"\ndepends_on = ["dataframe/cleaned"]\n')
    cell = {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": ["print(1)"]}
    _put(work.home / "look.ipynb", json.dumps({"cells": [cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 4}))
    work.builds()
    work.builds(raw=[10, 90])
    assert work.older() == []
    ran = {**cell, "execution_count": 1, "outputs": [{"output_type": "stream", "name": "stdout", "text": ["1\n"]}]}
    _put(work.home / "look.ipynb", json.dumps({"cells": [ran], "metadata": {}, "nbformat": 4, "nbformat_minor": 4}))
    work.builds()
    work.builds(raw=[10, 80])
    assert work.older() == ["notebook/look"]


# --- The site of a build that did not end well ----------------------------


def test_the_site_says_what_a_snapshot_would_say_of_the_build(work):
    """``chartbook docs build`` renders what is on disk. After a build that failed it said only that it built the site."""
    work.builds(["raw", "!"], code=3, raw=[10, 90])
    _commit(work.home, "Another price")
    said = "acme/prices: its last build here failed, was stopped, or is still running (it began "
    assert said in _text(_typed("snapshot"))
    site = json.loads(_typed("docs", "build", "-f", "--json").stdout)
    assert site["ok"] is True and [said in " ".join(one.split()) for one in site["warnings"]] == [True], site
    # `run --check` said OK of what that build left, with no word of it
    checked = json.loads(_typed("run", "--check", "--json").stdout)
    assert [one for one in checked["warnings"] if said in one and one.endswith("What is checked is what it left.")], checked

    work.builds(["raw", "cleaned", "fit", "level"])
    assert f"Warning: acme/prices: {SAID}" in _text(_typed("docs", "build", "-f"))
    assert "What is checked is what it left" not in _text(_typed("run", "--check"))

    # A page that is written while the build stands is ordinary work
    work.builds()
    _put(work.home / "README.md", "# Prices\n\nMore.\n")
    assert "Warning" not in _typed("docs", "build", "-f").output


def test_a_site_built_as_the_last_step_of_a_build_says_nothing_of_it(work):
    """The build has not ended then, and has not failed."""
    build = "import subprocess, sys\nsubprocess.run([sys.executable, '-c', 'from chartbook.cli import main; main()', 'docs', 'build', '-f'], check=True)\n"
    _put(work.home / "build.py", BUILD + build)
    _put(work.home / "steps.json", json.dumps(work.asked))
    ran = subprocess.run([sys.executable, "-c", "from chartbook.cli import main; main()", "run"], cwd=work.home, capture_output=True, text=True, encoding="utf-8")
    said = ran.stdout + ran.stderr
    assert ran.returncode == 0 and "the site: " in said and "its last build" not in said, said
