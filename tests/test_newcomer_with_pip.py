"""What someone new to ChartBook, with pip and a virtual environment, was told that led them wrong."""

import re
import subprocess

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import built, lock, run
from chartbook.cli import main
from chartbook.identity import clear_git_remote_cache
from chartbook.snapshot import SnapshotError, _ignore_hint, require_committed
from chartbook.writers.react import PREVIEW_COLUMNS, describe_frame


def _git(folder, *words):
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", *words], cwd=folder, check=True, capture_output=True)


@pytest.fixture
def walks(tmp_path):
    """A pipeline with no ID of its own, whose one dataframe is built and not ignored."""
    folder = tmp_path / "walks"
    (folder / "_data").mkdir(parents=True)
    (folder / "chartbook.toml").write_text(
        '[project]\nname = "Walks"\n\n[scripts]\nbuild = "echo built"\n\n[dataframes.walks]\npath = "_data/walks.csv"\ndate_col = "date"\n',
        encoding="utf-8", newline="\n",
    )
    (folder / "_data" / "walks.csv").write_text("date,v\n2020-01-01,1\n", encoding="utf-8", newline="\n")
    _git(folder, "init", "-q")
    return folder


def _write(folder, old, new):
    file = folder / "chartbook.toml"
    text = file.read_text(encoding="utf-8")
    assert old in text
    file.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def _check(folder):
    return CliRunner().invoke(main, ["run", "--check", "--project-dir", str(folder)]).output


def test_a_misspelled_path_is_not_a_reason_to_drop_its_lock(walks):
    """The one thing to type took the fingerprint out of the lock, and the check then said OK."""
    lock.lock_outputs(walks)
    _write(walks, "path =", "pth =")
    said = _check(walks)
    assert "has no `path`" in said and "takes it out of the lock" not in said, said
    _write(walks, 'pth = "_data/walks.csv"', "")  # with nothing left of it that could be one
    assert "has no `path`" in _check(walks)
    text = (walks / "chartbook.toml").read_text(encoding="utf-8")
    (walks / "chartbook.toml").write_text(text.split("[dataframes.walks]")[0], encoding="utf-8", newline="\n")
    assert "takes it out of the lock" in _check(walks)


def test_a_date_column_that_is_not_there_is_no_change_to_lock(walks):
    lock.lock_outputs(walks)
    _write(walks, 'date_col = "date"', 'date_col = "Date"')
    said = _check(walks)
    assert "It has 'date'" in said and "lock outputs --update walks" not in said, said


def test_what_the_build_makes_is_to_be_ignored_and_not_committed(walks):
    _git(walks, "add", "chartbook.toml")
    _git(walks, "commit", "-qm", "x")
    with pytest.raises(SnapshotError, match=r"what your build writes, which git should not hold.*write `/_data/` in the .gitignore"):
        require_committed(walks, "walks")
    assert "`.venv/`, `/_data/`" in _ignore_hint(["?? a/.venv/x.py", "?? a/_data/b.csv", "?? a/notes.md"], {"a/_data/b.csv": "/_data/"})
    assert _ignore_hint(["?? log.txt"], {}) == " A file the build writes and the manifest does not declare (a log, a cache) belongs in .gitignore."


def test_no_folder_that_holds_code_or_claims_is_to_be_ignored(walks):
    """A line for `src/` hid each script written there afterwards, and one for the claims' folder stopped the check."""
    _write(
        walks, 'date_col = "date"\n',
        'date_col = "date"\n\n[dataframes.out]\npath = "src/out.csv"\n\n[dataframes.raw]\npath = "data/raw/*.csv"\n\n'
        '[notebooks.look]\npath = "nb/look.ipynb"\n\n[claims.mean]\ndata_path = "results/numbers.toml"\n',
    )
    for name in ("src/a.py", "src/out.csv", "data/raw/1.csv", "data/crosswalk.csv", "nb/look.ipynb", "results/numbers.toml"):
        (walks / name).parent.mkdir(parents=True, exist_ok=True)
        (walks / name).write_text("x\n", encoding="utf-8", newline="\n")
    _git(walks, "add", "chartbook.toml", "src/a.py")
    _git(walks, "commit", "-qm", "x")
    with pytest.raises(SnapshotError) as refused:
        require_committed(walks, "walks")
    assert "write `/_data/`, `/data/raw/*.csv`, `/src/out.csv` in the .gitignore beside" in str(refused.value), refused.value


def test_the_line_for_a_folder_hides_none_of_that_name_deeper_down(walks):
    """`data/` hid the code in `src/data/`, and a snapshot was made of a commit without it."""
    _write(walks, "_data/walks.csv", "data/walks.csv")
    _write(walks, 'date_col = "date"\n', 'date_col = "date"\n\n[dataframes.odd]\npath = "#1.csv"\n\n[notebooks.n]\npath = "_output/n.ipynb"\n\n'
           '[tables.t]\npath = "_output/t.tex"\ndata_path = "results/t.csv"\n')
    (walks / "_data").rename(walks / "data")
    for name in ("#1.csv", "_output/n.ipynb", "_output/t.tex", "results/t.csv", "src/data/load.py"):
        (walks / name).parent.mkdir(parents=True, exist_ok=True)
        (walks / name).write_text("x\n", encoding="utf-8", newline="\n")
    _git(walks, "add", "chartbook.toml")
    _git(walks, "commit", "-qm", "x")
    with pytest.raises(SnapshotError) as refused:
        require_committed(walks, "walks")
    lines = re.search(r"write (.*) in the .gitignore", str(refused.value))[1].replace("`", "").split(", ")
    assert lines == ["/#1.csv", "/_output/", "/data/"]
    (walks / ".gitignore").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    left = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=walks, check=True, capture_output=True, text=True).stdout.split("\n")
    assert left == ["?? .gitignore", "?? results/t.csv", "?? src/data/load.py", ""]


def test_data_that_was_added_to_git_already_can_come_out_again(walks):
    _git(walks, "add", "chartbook.toml")
    _git(walks, "commit", "-qm", "x")
    _git(walks, "add", "-A")
    with pytest.raises(SnapshotError, match=r"First commit any .*made by hand.*`/_data/`.*`git rm --cached -f FILE`"):
        require_committed(walks, "walks")
    (walks / "_data" / "walks.csv").write_text("date,a\n2024-01-01,2\n", encoding="utf-8", newline="\n")  # built again since
    with pytest.raises(SnapshotError, match=r"`/_data/`.*`git rm --cached -f FILE`"):
        require_committed(walks, "walks")
    _git(walks, "rm", "--cached", "-f", "_data/walks.csv")
    assert (walks / "_data" / "walks.csv").exists()


def test_a_file_the_build_read_is_held_to_it_after_git_ignores_it(walks):
    (walks / "conf.local").write_text("X=1\n", encoding="utf-8", newline="\n")
    _git(walks, "add", "chartbook.toml")
    _git(walks, "commit", "-qm", "x")
    assert run.run(walks, "build", echo=lambda line: None).exit_code == 0
    note = built.read(walks)
    (walks / ".gitignore").write_text("/_data/\nconf.local\n", encoding="utf-8", newline="\n")
    assert built._differences(walks, note)[0] == []
    (walks / "conf.local").write_text("X=22\n", encoding="utf-8", newline="\n")
    assert built._differences(walks, note)[0] == ["conf.local"]


def test_a_gitignore_that_a_refusal_asked_for_is_no_reason_to_build_again(walks):
    _git(walks, "add", "chartbook.toml")
    _git(walks, "commit", "-qm", "x")
    assert run.run(walks, "build", echo=lambda line: None).exit_code == 0
    note = built.read(walks)
    assert built._differences(walks, note)[0] == []
    (walks / ".gitignore").write_text("/_data/\n", encoding="utf-8", newline="\n")
    assert built._differences(walks, note)[0] == []


def test_a_log_the_build_writes_can_be_ignored_after_it(walks):
    """The run says to take such a file out of git's view, and the snapshot after that was refused for it."""
    _write(walks, 'build = "echo built"', 'build = "echo built >> build.log"')
    (walks / "build.log").write_text("begun\n", encoding="utf-8", newline="\n")
    (walks / ".gitignore").write_text("/_data/\n", encoding="utf-8", newline="\n")
    _git(walks, "add", "-A")
    _git(walks, "commit", "-qm", "x")
    said = []
    assert run.run(walks, "build", echo=said.append).exit_code == 0
    assert any("changed source files: build.log" in line for line in said)
    _git(walks, "rm", "-q", "--cached", "build.log")
    (walks / ".gitignore").write_text("/_data/\nbuild.log\n", encoding="utf-8", newline="\n")
    assert built._differences(walks, built.read(walks))[0] == []


def test_the_files_of_a_refusal_are_named_from_the_pipelines_folder(walks):
    sub = walks / "sub"
    sub.mkdir()
    for name in ("chartbook.toml", "_data"):
        (walks / name).rename(sub / name)
    _git(walks, "add", "sub/chartbook.toml")
    _git(walks, "commit", "-qm", "x")
    with pytest.raises(SnapshotError) as refused:
        require_committed(sub, "walks")
    assert "\n  ?? _data/walks.csv" in str(refused.value) and "sub/" not in str(refused.value), refused.value


def test_a_store_that_is_not_there_is_said_to_a_script(tmp_path, monkeypatch):
    from chartbook import data
    from chartbook.errors import AssetNotPinnedError

    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "not mounted"))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(AssetNotPinnedError, match="not mounted, is not there"):
        data.load("acme/rates:yields")


def test_a_first_reader_with_no_store_is_told_how_to_name_one(tmp_path, monkeypatch):
    from chartbook import data
    from chartbook.errors import AssetNotPinnedError

    monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CHARTBOOK_SYSTEM_SETTINGS", str(tmp_path / "none.toml"))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(AssetNotPinnedError, match="Its owner makes a snapshot with `chartbook snapshot`"):
        data.load("acme/rates:yields")


def test_a_folder_with_no_commit_says_what_to_type(tmp_path, monkeypatch):
    (tmp_path / "chartbook.toml").write_text("[project]\n", encoding="utf-8")
    from chartbook.missing import _quoted

    monkeypatch.chdir(tmp_path)
    with pytest.raises(SnapshotError, match="is not in a git repository") as raised:
        require_committed(tmp_path, "x")
    assert str(raised.value).splitlines()[-4:] == [
        "To commit the project's files, all but what .gitignore names:", "  git init", "  git add .", '  git commit -m "First commit"',
    ]
    # From another folder, the lines name the project's; and in a repository, it is not begun again
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True)
    (tmp_path / "src").mkdir()
    monkeypatch.chdir(tmp_path / "src")
    with pytest.raises(SnapshotError, match="has no commit yet") as raised:
        require_committed(tmp_path, "x")
    there = f"git -C {_quoted(tmp_path)}"
    assert str(raised.value).splitlines()[1:] == [
        "To commit the project's files, all but what .gitignore names:", f"  {there} add .", f'  {there} commit -m "First commit"',
    ]


def test_an_id_that_changed_with_the_remote_or_the_folder_is_said_once(walks):
    def notes(folder):
        said = []
        clear_git_remote_cache()  # asked once by each command
        assert run.run(folder, "build", echo=said.append).exit_code == 0
        return [line for line in said if line.startswith("Note: this pipeline was")]

    _git(walks, "add", "chartbook.toml")
    _git(walks, "commit", "-qm", "x")
    assert notes(walks) == []
    _git(walks, "remote", "add", "origin", "https://github.com/me/my-walks.git")
    said = notes(walks)
    assert len(said) == 1 and "was walks at its last build, and is me/my_walks now" in said[0] and 'id = "walks"' in said[0], said
    assert notes(walks) == []
    # Another's clone: the lockfile has the ID from before there was a remote, and nothing is wrong
    _git(walks, "add", "chartbook.lock")
    _git(walks, "commit", "-qm", "locked")
    _git(walks.parent, "clone", "-q", str(walks), "clone")
    clone = walks.parent / "clone"
    _git(clone, "remote", "set-url", "origin", "https://github.com/me/my-walks.git")
    (clone / "_data").mkdir()
    (clone / "_data" / "walks.csv").write_bytes((walks / "_data" / "walks.csv").read_bytes())
    assert notes(clone) == []
    _git(walks, "remote", "remove", "origin")
    _git(walks.parent, "clone", "-q", str(walks), "strolls")
    strolls = walks.parent / "strolls"
    _git(strolls, "remote", "remove", "origin")
    (strolls / "_data").mkdir()
    (strolls / "_data" / "walks.csv").write_bytes((walks / "_data" / "walks.csv").read_bytes())
    assert "was walks at its last build, and is strolls now" in notes(strolls)[0]  # as after its folder is renamed
    _write(walks, "[project]\n", '[project]\nid = "acme/chosen"\n')
    assert notes(walks) == []  # chosen by the person who wrote it


def test_the_dates_are_in_the_preview_of_a_wide_table(tmp_path):
    names = [f"c{n}" for n in range(PREVIEW_COLUMNS + 3)]
    pl.DataFrame({**{name: [1] for name in names}, "DATE": ["2020-01-01"]}).write_parquet(tmp_path / "a.parquet")
    shown = [column["name"] for column in describe_frame(tmp_path / "a.parquet", "DATE")["preview"]["columns"]]
    assert shown == ["DATE", *names[:PREVIEW_COLUMNS - 1]]


def test_the_steps_for_a_mac_name_the_python_it_has():
    from pathlib import Path

    top = Path(__file__).resolve().parent.parent
    for page in ("docs_src/getting-started.md", "template/{{cookiecutter.project_slug}}/README.md"):
        lines = (top / page).read_text(encoding="utf-8").splitlines()
        assert "python3 -m venv .venv" in lines and "python -m venv .venv" not in lines, page


def test_a_picture_that_a_catalog_will_not_show_is_said(walks):
    (walks / "notes").mkdir()
    (walks / "_output").mkdir()
    for name in ("weekday.svg", "weekday.png", "district.png", "hidden.png"):
        (walks / "_output" / name).write_text("<svg/>", encoding="utf-8")
    note = walks / "notes" / "found.md"
    note.write_text("# Found\n\n![Weekday](../_output/weekday.svg)\n", encoding="utf-8", newline="\n")
    _write(walks, 'date_col = "date"\n', 'date_col = "date"\n\n[notes.found]\npath = "notes/found.md"\n')
    said = " ".join(_check(walks).replace("\\", "/").split())
    assert "notes/found.md shows _output/weekday.svg as a picture file" in said and "with NAME a chart you declare" in said, said
    assert "A catalog shows no .svg" in said
    with open(walks / "chartbook.toml", "a", encoding="utf-8", newline="\n") as f:
        f.write('\n[charts.by_day]\npath = "./_output/weekday.svg"\n\n[charts.area]\npath = "_output/district.png"\n\n[charts.hidden]\npath = "_output/hidden.png"\npublish = false\n')
    said = " ".join(_check(walks).split())
    assert "write `![Caption](cb:chart/by_day)` for _output/weekday.svg. A catalog shows no .svg: give that chart a `preview_path`" in said, said
    lines = []
    run.run(walks, "build", echo=lines.append)
    assert any("shows _output/weekday.svg as a picture file" in line for line in lines), lines
    _write(walks, 'path = "./_output/weekday.svg"', 'path = "./_output/weekday.svg"\npreview_path = "_output/weekday.png"')
    note.write_text("# Found\n\n![W](../_output/weekday.svg) ![D](../_output/district.png) ![H](../_output/hidden.png)\n", encoding="utf-8", newline="\n")
    said = " ".join(_check(walks).split())
    assert "no .svg" not in said and "cb:chart/area)` for _output/district.png; `" in said and "for the others, `![Caption](cb:chart/NAME)`" in said and "cb:chart/hidden" not in said, said
    note.write_text("# Found\n\n![Weekday](cb:chart/by_day)\n\n![Badge](https://example.org/a.png)\n\n[the picture](../_output/district.png)\n", encoding="utf-8", newline="\n")
    assert "picture file" not in _check(walks)


def test_a_site_committed_to_git_is_not_what_a_build_was_made_from(walks):
    (walks / ".gitignore").write_text("/_data/\n", encoding="utf-8", newline="\n")
    (walks / "docs").mkdir()
    (walks / "docs" / "guide.md").write_text("mine\n", encoding="utf-8", newline="\n")
    _git(walks, "add", "-A")
    _git(walks, "commit", "-qm", "x")
    assert run.run(walks, "build", echo=lambda line: None).exit_code == 0
    (walks / "docs" / "guide.md").write_text("mine, again\n", encoding="utf-8", newline="\n")
    assert built._differences(walks, built.read(walks))[0] == ["docs/guide.md"]  # a folder of one's own is source
    assert run.run(walks, "build", echo=lambda line: None).exit_code == 0
    from chartbook.incremental import write_site_list

    (walks / "docs" / "assets").mkdir()
    (walks / "docs" / ".chartbook-built").write_text("", encoding="utf-8")
    for name in ("index.html", "assets/a.js"):
        (walks / "docs" / name).write_text("x\n", encoding="utf-8", newline="\n")
    write_site_list(walks / "docs", walks, ["index.html", "assets/a.js"])
    assert built._differences(walks, built.read(walks))[0] == []
    # A file of one's own beside the site is held to what the build read, as anywhere
    (walks / "docs" / "guide.md").write_text("other data\n", encoding="utf-8", newline="\n")
    assert built._differences(walks, built.read(walks))[0] == ["docs/guide.md"]


def test_a_site_that_a_build_begins_to_list_is_not_source_after_it(walks):
    """A site an earlier version built was source when the build began, and its list came with the build."""
    from chartbook.incremental import SITE_LIST, write_site_list

    (walks / ".gitignore").write_text(f"/_data/\n{SITE_LIST}\n", encoding="utf-8", newline="\n")
    (walks / "docs").mkdir()
    (walks / "docs" / "index.html").write_text("0.8.0\n", encoding="utf-8", newline="\n")
    _git(walks, "add", "-A")
    _git(walks, "commit", "-qm", "x")
    assert run.run(walks, "build", echo=lambda line: None).exit_code == 0
    (walks / "docs" / "index.html").write_text("0.9.0\n", encoding="utf-8", newline="\n")
    assert built._differences(walks, built.read(walks))[0] == ["docs/index.html"]
    write_site_list(walks / "docs", walks, ["index.html"])  # which git ignores here: it is read all the same
    assert built._differences(walks, built.read(walks))[0] == []


@pytest.mark.parametrize("project, remote, own, others", [
    ('name = "Homework 3"', "ann/hw_a", ["Homework 3 | ann/hw_a"], ["Homework 3 | bob/hw_b", "Homework 3", ""]),
    ('name = "Returns/Yields"', "ann/hw_a", ["Returns/Yields | ann/hw_a"], ["Returns/Yields | bob/hw_b", "Returns/Yields"]),
    ('name = "CRSP"\nid = "acme/crsp"', "acme/all", ["acme/crsp | CRSP | acme/all"], ["acme/fed | CRSP | acme/all", "CRSP"]),
    ('name = "T"\nid = "a4"', "", ["a4 | T"], ["b4 | T", "T"]),
    ('name = "T"', "", ["T"], ["b4 | T", "T | bob/t", ""]),
    ("", "", [""], ["Another"]),
])
def test_whose_a_site_is_goes_by_the_id_where_there_is_one(tmp_path, project, remote, own, others):
    folder = tmp_path / "p"
    folder.mkdir()
    _git(folder, "init", "-q")
    if remote:
        _git(folder, "remote", "add", "origin", f"https://github.com/{remote}.git")
    (folder / "chartbook.toml").write_text(f'[project]\ntype = "pipeline"\n{project}\n', encoding="utf-8", newline="\n")
    from chartbook.incremental import _project_names

    assert " | ".join(_project_names(folder)) == own[0]  # what a build of it writes
    assert all(built._is_this_projects(folder, name) for name in own)
    assert not [name for name in others if built._is_this_projects(folder, name)]


def test_an_earlier_versions_script_that_its_upgrade_removed_is_not_missed(walks):
    from chartbook.incremental import write_site_list

    (walks / "docs" / "assets").mkdir(parents=True)
    for name in ("index.html", "assets/index-D3pU-zg_.js", "assets/mine.js"):
        (walks / "docs" / name).write_text("0.8.0\n", encoding="utf-8", newline="\n")
    _git(walks, "add", "-A")
    _git(walks, "commit", "-qm", "x")
    assert run.run(walks, "build", echo=lambda line: None).exit_code == 0
    for name in ("index-D3pU-zg_.js", "mine.js"):
        (walks / "docs" / "assets" / name).unlink()
    write_site_list(walks / "docs", walks, ["index.html", "assets/index-Cixstzeh.js"])
    assert built._differences(walks, built.read(walks))[0] == ["docs/assets/mine.js (gone)"]


def test_the_site_of_another_project_is_source(walks, tmp_path):
    """A build may read another project's `index.json`, copied in with the list its site has."""
    from chartbook.incremental import write_site_list

    other = tmp_path / "other"
    other.mkdir()
    (other / "chartbook.toml").write_text('[project]\ntype = "pipeline"\nid = "acme/other"\nname = "Other"\n', encoding="utf-8")
    site = walks / "inputs" / "site"
    site.mkdir(parents=True)
    (site / "index.json").write_text("1\n", encoding="utf-8", newline="\n")
    write_site_list(site, other, ["index.json"])
    _git(walks, "add", "-A")
    _git(walks, "commit", "-qm", "x")
    assert run.run(walks, "build", echo=lambda line: None).exit_code == 0
    (site / "index.json").write_text("2\n", encoding="utf-8", newline="\n")
    assert built._differences(walks, built.read(walks))[0] == ["inputs/site/index.json"]


def test_a_file_in_conflict_was_not_rewritten_by_the_build(walks):
    from chartbook.snapshot import Code, _results_the_build_wrote

    _write(walks, 'date_col = "date"\n', 'date_col = "date"\n\n[tables.t]\npath = "tables/t.tex"\n')
    code = Code.__new__(Code)
    object.__setattr__(code, "subdirectory", "")
    assert _results_the_build_wrote(walks, code, [" M tables/t.tex"]) == ["tables/t.tex"]
    assert _results_the_build_wrote(walks, code, ["UU tables/t.tex"]) == []


def test_a_catalogs_site_stays_when_its_store_is_away(tmp_path, monkeypatch):
    from chartbook import config

    home = tmp_path / "book"
    (home / "docs").mkdir(parents=True)
    (home / "docs" / "index.html").write_text("the good one", encoding="utf-8")
    (home / "catalog.toml").write_text(
        f'[project]\ntype = "catalog"\nname = "C"\n\n[stores.class]\nurl = "{(tmp_path / "gone" / "store").as_posix()}"\npipelines = ["walks"]\n',
        encoding="utf-8", newline="\n",
    )
    monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
    monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
    result = CliRunner().invoke(main, ["catalog", "build"])
    assert result.exit_code == 1 and "The site there is as it was" in result.output, result.output
    # A store of one's own that holds nothing yet shows no pipeline either
    (home / "mine").mkdir()
    listed = (home / "catalog.toml").read_text(encoding="utf-8")
    (home / "catalog.toml").write_text(
        listed.replace("[stores.class]", f'[stores.mine]\nurl = "{(home / "mine").as_posix()}"\n\n[stores.class]'), encoding="utf-8", newline="\n",
    )
    result = CliRunner().invoke(main, ["catalog", "build"])
    assert result.exit_code == 1 and "The site there is as it was" in result.output, result.output
    assert (home / "docs" / "index.html").read_text(encoding="utf-8") == "the good one"


@pytest.mark.parametrize("text, picture", [
    ("![A](b.png)", True), ("![A [x]](b.png)", True), ("![A](\nb.png)", True), ("![A](<b.png>)", True), ("![A][p]\n\n[p]: b.png", True), ("![p]\n\n[p]: b.png", True),
    ("<img alt='x' src='b.png'>", True), ("```{figure} b.png\n```", True),
    ("[A](b.png)", False), ("![A](cb:chart/a) and [the raw file](b.png)", False), ("[p]\n\n[p]: b.png", False), ("<a href='b.png'>A</a>", False),
])
def test_a_picture_is_told_from_a_link_to_one(text, picture):
    from chartbook.check import _is_a_picture

    assert _is_a_picture(text, text.index("b.png")) is picture
