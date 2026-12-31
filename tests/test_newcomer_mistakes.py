"""Mistakes of a first day that ChartBook passed over, or said something else of."""

import os
import re
import subprocess
import sys
import threading
import warnings
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from chartbook import _surroundings, data, formats, lock, manifest, run, snapshot, tables, units
from chartbook import store as stores
from chartbook.cli import main
from chartbook.errors import AssetNotDeclaredError, UnreadableTableError
from chartbook.manifest import _warn_misspelled, load_manifest
from chartbook.refs import KIND_TABLES
from chartbook.resolve import resolve
from chartbook.store import FolderStore


def _said(manifest: dict) -> list:
    with warnings.catch_warnings(record=True) as said:
        warnings.simplefilter("always")
        _warn_misspelled(manifest, "chartbook.toml")
    return [re.search(r"Did you mean '(\w+)'", str(one.message))[1] for one in said]


@pytest.mark.parametrize("manifest, meant", [
    ({"projet": {}}, ["project"]),
    ({"script": {"build": "x"}}, ["scripts"]),
    ({"dataframe": {"big": {"path": "x"}}}, ["dataframes"]),
    ({"dataframes": {"big": {"pth": "x"}}}, ["path"]),
    ({"dataframes": {"big": {"path": "x", "date_colum": "i"}}}, ["date_col"]),
    ({"charts": {"a": {"path": "x", "last_cleared_by": "me", "color": "red"}}}, []),  # anyone may add a field
    ({"dataframes": {"path": {"path": "x"}}, "my_table": {"a": 1}}, []),
    ({"dataframes": {}, "dataframe": {"big": {"path": "x"}}}, ["dataframes"]),  # the template has an empty [dataframes]
    ({"dataframes": {"a": {"path": "x", "series_id": "GDP", "csv_path": "y", "long_description": "z", "data_start_date": "2"}}}, []),
    ({"dataframes": {"a": {"path": "x", "date_column": "i"}}}, ["date_col"]),
    ({"dataframes": {"a": {"path": "x", "publisher": "BEA", "leader": "z", "valued": 1, "seasonally_adjusted": True}}, "stories": {}, "reviewers": {}}, []),
    ({"dataframes": {"a": {"path": "x", "published": False, "depend_on": ["b"], "locked": True}}}, ["publish", "depends_on", "lock"]),
    ({"dataframes": {"a": {"path": "x", "provider": "BEA"}}}, ["providers"]),
])
def test_a_name_nearly_right_is_said(manifest, meant):
    assert _said(manifest) == meant


def test_the_check_says_it(tmp_path):
    (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/x"\n\n[dataframe.big]\npath = "x.csv"\n', encoding="utf-8", newline="\n")
    with pytest.warns(UserWarning, match=r"\[dataframe\] is not read by ChartBook. Did you mean 'dataframes'"):
        load_manifest(tmp_path)


def test_a_file_named_where_the_text_goes_is_said(tmp_path):
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/x"\n\n[dataframes.big]\npath = "x.csv"\ndocs = "notes/big.md"\n\n'
        '[dataframes.small]\npath = "y.csv"\ndocs = "See notes.md"\n', encoding="utf-8", newline="\n",
    )
    with pytest.warns(UserWarning, match=r"\[dataframes.big\] is the text of a write-up.*Did you mean `docs_path`") as said:
        load_manifest(tmp_path)
    assert not any("dataframes.small" in str(one.message) for one in said)


@pytest.mark.parametrize("file, way", [
    ("claims/peak.toml", "Write `data_path`, not `path`."), ("claims/peak.md", "Write `body_path`, not `path`."),
    ("claims/peak.csv", "A CSV is a table: declare it under [tables.peak]."),
])
def test_a_claim_whose_file_is_under_path_is_told_the_key(tmp_path, file, way):
    """The file was read by nothing, and the check said OK."""
    (tmp_path / "claims").mkdir()
    (tmp_path / file).write_text("peak = 4.98\n", encoding="utf-8", newline="\n")
    text = f'[project]\nid = "acme/x"\n\n[claims.peak]\nbody = "It peaked."\npath = "{file}"\n'
    (tmp_path / "chartbook.toml").write_text(text, encoding="utf-8", newline="\n")
    said = CliRunner().invoke(main, ["run", "--check", "--project-dir", str(tmp_path)])
    assert said.exit_code == 1 and f"a claim has no `path`, so {file} is not read. {way}" in " ".join(said.output.split()), said.output
    # A field of someone's own that names no such file is theirs
    (tmp_path / "chartbook.toml").write_text(text.replace(file, "the long way round"), encoding="utf-8", newline="\n")
    said = CliRunner().invoke(main, ["run", "--check", "--project-dir", str(tmp_path)])
    assert "has no `path`" not in said.output, said.output


def test_the_check_says_the_misspelling_when_it_is_why_the_rest_does_not_load(tmp_path):
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/x"\n\n[dataframe.fred]\npath = "x.csv"\n\n[charts.c]\npath = "c.html"\n'
        'depends_on = ["dataframe/fred"]\n', encoding="utf-8", newline="\n",
    )
    said = CliRunner().invoke(main, ["run", "--check", "--project-dir", str(tmp_path)])
    assert said.exit_code == 1 and "Did you mean 'dataframes'?" in said.output and "not declared" in said.output, said.output


@pytest.mark.parametrize("text", ['"Comment; free text"\nhello\nx\n', "Name; role\nBob\nAnn\n", '"a;b"\n"1;2"\n'])
def test_one_column_with_a_semicolon_in_its_name_is_read(tmp_path, text):
    file = tmp_path / "one.csv"
    file.write_text(text, encoding="utf-8", newline="\n")
    assert formats.scan(file).collect().width == 1


def test_a_check_says_that_a_csv_has_semicolons(tmp_path):
    folder = _repository(tmp_path / "x")
    (folder / "a.csv").write_text("i;v\n1;2\n", encoding="utf-8", newline="\n")
    said = CliRunner().invoke(main, ["run", "--check", "--project-dir", str(folder)])
    assert "[dataframes.a]" in said.output and "separated by semicolons" in said.output, said.output
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/x"\n\n[dataframes.set]\npath = "a*.csv"\n', encoding="utf-8", newline="\n")
    said = CliRunner().invoke(main, ["run", "--check", "--project-dir", str(folder)])
    assert "[dataframes.set]" in said.output and "separated by semicolons" in said.output, said.output


def _shell_lines(page: Path):
    """Each line of a page that people paste into a shell, with its number."""
    inside = None
    for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
        fence = re.match(r"\s*(```+)\s*\{?([\w-]*)", line)
        if fence:
            inside = None if inside is not None else fence[2]
        elif inside in ("bash", "sh", "zsh", "shell") or (inside == "console" and line.lstrip().startswith("$ ")):
            yield number, line


def test_no_command_that_people_paste_has_a_comment_on_its_line():
    """zsh, the shell of a Mac, takes ``# or: pipx install ...`` for more arguments: the guide's first command failed."""
    top = Path(__file__).parent.parent
    pages = [
        top / "README.md", *top.glob("packages/*/README.md"), *top.glob("docs_src/*.md"), *top.glob("docs_src/guide/**/*.md"),
        *top.glob("docs_src/tutorials/**/*.md"), *top.glob("template/{{*/README.md"),
    ]
    found = [
        f"{page.relative_to(top)}:{number}: {line.strip()}" for page in pages if page.name != "changelog.md"
        for number, line in _shell_lines(page) if re.search(r"(?:^|\s)#\s", line)
    ]
    assert len(pages) > 15 and not found, "\n".join(found)
    hook = (top / "template" / "hooks" / "post_gen_project.py").read_text(encoding="utf-8")
    assert not re.search(r"""print\(f?"  [^"]*\s#\s""", hook)


def test_an_environment_with_an_older_client_is_named(tmp_path):
    assert _surroundings.client_version(tmp_path) is None
    (tmp_path / "lib" / "python3.12" / "site-packages" / "chartbook-0.8.0.dist-info").mkdir(parents=True)
    assert _surroundings.client_version(tmp_path) == "0.8.0"


def test_a_project_of_a_later_one_than_its_own_environment_has_stops_before_the_build(tmp_path, monkeypatch):
    """The tool may be the newest there is: what the scripts read with is the environment's own."""
    folder = tmp_path / "x"
    folder.mkdir()
    (folder / "chartbook.toml").write_text(
        '[project]\nid = "acme/x"\nrequires_chartbook = ">=0.8.5"\n\n[scripts]\nbuild = "echo built > built.txt"\n', encoding="utf-8", newline="\n"
    )
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(folder / ".venv")], check=True)
    packages = next((folder / ".venv").glob("[Ll]ib*/**/site-packages"))
    (packages / "chartbook-0.8.0.dist-info").mkdir()
    monkeypatch.setattr(_surroundings, "_made_for_the_command", lambda: True)
    for name in ("VIRTUAL_ENV", "CONDA_PREFIX", "PYTHONPATH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(folder)
    said = CliRunner().invoke(main, ["run"]).output
    assert said == 'Error: acme/x needs ChartBook 0.8.5 or later, and its own environment has 0.8.0.\nUpgrade: pip install -U "chartbook>=0.8.5"\n'
    assert not (folder / "built.txt").exists()
    (packages / "chartbook-0.8.0.dist-info").rename(packages / "chartbook-0.8.5.dist-info")
    assert CliRunner().invoke(main, ["run"]).exit_code == 0 and (folder / "built.txt").exists()


def test_a_script_of_uv_run_is_not_stopped_by_an_environment_that_uv_is_about_to_change(tmp_path):
    """After `git pull`, uv.lock has the later one that the manifest asks for, and `.venv` the one of yesterday until `uv run`."""
    environment = tmp_path / ".venv"
    (environment / "lib" / "python3.12" / "site-packages" / "chartbook-0.8.0.dist-info").mkdir(parents=True)
    asked = {"project": {"requires_chartbook": ">=0.9"}}

    def is_stopped(script) -> bool:
        try:
            manifest.require_client(asked, environment, script=script)
        except manifest.RequiresChartbookError:
            return True
        return False

    assert is_stopped("uv run python build.py")  # nothing says that uv would bring another
    for locked, stopped in (("0.8.0", True), ("0.9.0", False)):
        (tmp_path / "uv.lock").write_text(f'version = 1\n[[package]]\nname = "chartbook"\nversion = "{locked}"\n', encoding="utf-8", newline="\n")
        assert is_stopped("uv run python build.py") is stopped
        assert is_stopped("python build.py")  # which uses the environment as it is


def _repository(folder: Path) -> Path:
    folder.mkdir()
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/x"\n\n[dataframes.a]\npath = "a.csv"\n', encoding="utf-8", newline="\n")
    (folder / "a.csv").write_text("i,v\n1,2\n", encoding="utf-8", newline="\n")
    for words in (["init", "-q"], ["add", "."], ["-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"]):
        subprocess.run(["git", *words], cwd=folder, check=True)
    return folder


def test_a_store_that_was_not_there_is_said_to_be_new(tmp_path):
    folder = _repository(tmp_path / "x")
    where = tmp_path / "Sahred" / "store"
    assert snapshot.make(folder, FolderStore(where)).new_store == str(FolderStore(where))
    (folder / "a.csv").write_text("i,v\n1,3\n", encoding="utf-8", newline="\n")
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qam", "y"], cwd=folder, check=True)
    assert snapshot.make(folder, FolderStore(where)).new_store == ""


def test_a_csv_with_semicolons_says_what_to_write(tmp_path):
    (tmp_path / "a.csv").write_text("date;city;rate\n2020-01-01;Lyon;1,5\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match=r'a\.csv: its columns are separated by semicolons.*separator = ";"'):
        formats.scan(tmp_path / "a.csv").collect()
    given = formats.scan(tmp_path / "a.csv", read_options={"separator": ";", "decimal_comma": True}).collect()
    assert given.columns == ["date", "city", "rate"] and given["rate"][0] == 1.5


def test_a_full_disk_is_said_first(tmp_path, monkeypatch):
    def full(source, destination):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(stores.shutil, "copyfile", full)
    with pytest.raises(stores.StoreError, match="the disk that holds the store is full"):
        stores._link(str(tmp_path / "a"), str(tmp_path / "b"), ["copy"])


def test_a_script_that_lacks_the_package_is_told_how_to_add_it(tmp_path, monkeypatch):
    """The command works, being installed by itself: the project's own environment has to have the package too."""
    folder = tmp_path / "x"
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "build.py").write_text("from chartbook import data\n", encoding="utf-8", newline="\n")
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/x"\n\n[scripts]\nbuild = "python src/build.py"\n', encoding="utf-8", newline="\n")
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(folder / ".venv")], check=True)
    monkeypatch.setattr(_surroundings, "_made_for_the_command", lambda: True)
    for name in ("VIRTUAL_ENV", "CONDA_PREFIX", "PYTHONPATH"):
        monkeypatch.delenv(name, raising=False)
    report = run.run(folder, "build", echo=lambda line: None)
    assert report.exit_code != 0 and report.reason.endswith("\nInstall: pip install chartbook")
    (folder / "src" / "build.py").write_text("raise SystemExit(3)\n", encoding="utf-8", newline="\n")
    assert "package" not in run.run(folder, "build", echo=lambda line: None).reason


def test_a_second_build_of_a_site_waits_for_the_first(tmp_path, monkeypatch):
    (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/x"\n', encoding="utf-8", newline="\n")
    (tmp_path / "README.md").write_text("# X\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(tmp_path)
    held, go = threading.Event(), threading.Event()

    def first():
        with lock._one_at_a_time(tmp_path / "_docs"):
            held.set()
            go.wait(20)

    other = threading.Thread(target=first)
    other.start()
    held.wait(20)
    threading.Timer(1.0, go.set).start()
    done = CliRunner().invoke(main, ["docs", "build"])
    other.join()
    assert go.is_set() and done.exit_code == 0, done.output
    assert "Another build of this site is running" in done.output
    assert not lock.held_elsewhere(tmp_path / "_docs")
    assert os.path.isfile("docs/index.html")


def test_a_run_whose_output_is_not_as_locked_says_to_lock_it_before_a_snapshot(tmp_path, monkeypatch):
    folder = _repository(tmp_path / "x")
    monkeypatch.chdir(folder)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    (folder / "build.py").write_text("from pathlib import Path\nPath('a.csv').write_text(Path('in.txt').read_text())\n", encoding="utf-8", newline="\n")
    (folder / "in.txt").write_text("i,v\n1,2\n", encoding="utf-8", newline="\n")
    with (folder / "chartbook.toml").open("a", encoding="utf-8", newline="\n") as manifest:
        manifest.write(f"\n[scripts]\nbuild = '\"{Path(sys.executable).as_posix()}\" build.py'\n")
    first = CliRunner().invoke(main, ["run", "--no-gc-reminder"])
    assert first.exit_code == 0 and "lock outputs --update" not in first.output, first.output
    (folder / "in.txt").write_text("i,v\n1,3\n", encoding="utf-8", newline="\n")
    second = CliRunner().invoke(main, ["run", "--no-gc-reminder"])
    assert second.exit_code == 0, second.output
    assert "t to change:\n  chartbook lock outputs --update\nCommit, then put it in your catalog, where other projects can read it too:\n  chartbook snapshot\n" in second.output


class TestANameThatIsNotDeclared:
    """What the error of a wrong name says to do has to work when it is done."""

    @pytest.fixture
    def folder(self, tmp_path):
        (tmp_path / "chartbook.toml").write_text(
            '[project]\nid = "acme/mine"\n\n[dataframes.fc]\npath = "./_data/fc.csv"\n\n'
            '[dependencies]\n"acme/rates" = {}\n', encoding="utf-8", newline="\n",
        )
        return tmp_path

    @staticmethod
    def _error(folder, ref, kind="dataframe"):
        with pytest.raises(AssetNotDeclaredError) as said:
            resolve(ref, kind=kind, start_dirs=[folder])
        return str(said.value)

    @pytest.mark.parametrize("ref", ["yields", "rates"])
    def test_a_dependencys_dataframe_without_its_pipeline(self, folder, ref):
        kept = lock.Lock(root="acme/mine")
        kept.assets = {
            f"acme/rates:{name}": {"kind": "Table" if "/" in name else "Dataframe", "id": f"acme/rates:{name}", "pipeline": "acme/rates"}
            for name in ("yields", "table/yields")
        }
        lock.write_lock(kept, folder / "chartbook.lock")
        assert "refer to it as 'acme/rates:yields'.\n" in self._error(folder, ref)

    def test_a_files_name(self, folder):
        said = self._error(folder, "fc.csv")
        assert "Did you mean 'fc'?" in said and "To declare it" not in said

    @pytest.mark.parametrize("kind", ["dataframe", "chart", "table", "claim", "model", "file", "note", "notebook"])
    @pytest.mark.parametrize("name", ["other", "other.csv", "v1.2"])
    def test_the_table_it_says_to_add_loads(self, folder, kind, name):
        said = self._error(folder, f"{kind}/{name}", kind=None)
        table = "\n".join(line.strip() for line in said.splitlines() if line.startswith("  "))
        with open(folder / "chartbook.toml", "a", encoding="utf-8", newline="\n") as file:
            file.write(f"\n{table}\n")
        added = {k: v for k, v in load_manifest(folder).items() if isinstance(v, dict)}
        assert name.removesuffix(".csv") in added[KIND_TABLES[kind]]


@pytest.mark.parametrize("text, meant", [
    ('a = ["x" "y"]', "a comma between two items"),
    ('a = [\n  "x"\n  "y"\n]', "a comma between two items"),
    ('[dataframes.my rates]', "with no space"),
    ('[p]\npath = ./x.csv', "text goes in quotes"),
    ('[p]\nname = \u201cRates\u201d', "type straight ones"),
    ('[p]\nkeep = True', "in small letters"),
    ('[p]\nname =', "nothing is written after ="),
    ('[p]\nname = "Rates\npath = "x"', "the closing quote"),
    ('[p]\npath = "_data\\rates.csv"\nx = "\\Users"', "write / and not"),
    ('[p]\npath = "C:\\Users\\ann"', "write / and not"),
    ('[claims.c]\nbody = "$\\alpha$ was high"', "in a formula, write each \\ twice, or put the text in single quotes"),
    ('[p]\nname: "Rates"', "with = and not :"),
    ('[p]\ndescription = "The "best" one"', "a quote inside a text"),
    ('[p]\n// a comment', "begins with #"),
    ('[p]\nacme/rates = {}', 'in quotes, as in "acme/rates"'),
    ('[p]\na = 1\na = 2', "written twice"),
])
def test_a_slip_in_toml_is_said_in_words(tmp_path, text, meant):
    """The parser says "Unclosed array" of a comma left out: true, and no help on a first day."""
    (tmp_path / "chartbook.toml").write_text(text + "\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match=r"chartbook.toml is not valid TOML: .*\(at line \d") as said:
        load_manifest(tmp_path)
    assert meant in str(said.value)


@pytest.mark.parametrize("name, what", [("rates.xlsx", "an Excel workbook"), ("rates.dta", "a Stata file"), ("rates.json", "a JSON file")])
def test_a_table_of_another_program_is_said(tmp_path, name, what):
    """`chartbook run` locked its bytes and said it was built; nothing said that no read takes it but the read."""
    (tmp_path / "chartbook.toml").write_text(f'[dataframes.rates]\npath = "./{name}"\ndocs = "d"\n', encoding="utf-8", newline="\n")
    (tmp_path / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
    (tmp_path / name).write_bytes(b"no table")
    checked = CliRunner().invoke(main, ["run", "--check", "--project-dir", str(tmp_path)])
    assert checked.exit_code == 0 and f"[dataframes.rates] path: {name} is {what}" in " ".join(checked.output.split()), checked.output
    with pytest.raises(UnreadableTableError, match=f"{name} is {what}.*declare the file under"):
        data.load("rates", project_dir=tmp_path)


def test_dependencies_written_as_pyproject_has_them(tmp_path):
    (tmp_path / "chartbook.toml").write_text('[project]\nname = "Rates"\ndependencies = ["acme/rates"]\n', encoding="utf-8", newline="\n")
    with pytest.warns(UserWarning, match=r"'dependencies' in \[project\] is ignored\. .*write \[dependencies\] on a line by itself"):
        load_manifest(tmp_path)


def test_get_docs_of_a_name_the_snapshot_has_not(tmp_path, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    folder = tmp_path / "rates"
    folder.mkdir()
    (folder / "chartbook.toml").write_text('[dataframes.yields]\npath = "./yields.csv"\n', encoding="utf-8", newline="\n")
    (folder / "yields.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
    for words in (["init", "-q"], ["add", "-A"], ["-c", "user.name=A", "-c", "user.email=a@example.invalid", "commit", "-qm", "x"]):
        subprocess.run(["git", *words], cwd=folder, check=True)
    snapshot.make(folder, FolderStore(tmp_path / "store"), ask=False)
    said = CliRunner().invoke(main, ["get-docs", "rates:yield"])
    assert said.exit_code == 1 and "did you mean 'yields'?" in said.output, said.output
    assert "it has yields" in CliRunner().invoke(main, ["get-docs", "rates:prices"]).output
    # Its kind and name, as every line inside the project has it: "Pipeline 'dataframe/yields' not found in catalog"
    for name in ("yields", "dataframe/yields"):
        said = CliRunner().invoke(main, ["get-docs", name]).output
        assert "is an asset's name, and is asked for with its pipeline's:" in said and "chartbook get-docs " in said, said


def test_no_snapshot_is_made_that_could_not_be_read_again(tmp_path):
    """`format = 3` went into the record, which every command then refused: `store gc` of the whole store, too."""
    store = FolderStore(tmp_path / "store")
    folder = _repository(tmp_path / "rates")
    file = folder / "chartbook.toml"
    file.write_text(file.read_text(encoding="utf-8") + '[dataframes.yields]\npath = "chartbook.toml"\nformat = 3\n', encoding="utf-8", newline="\n")
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qam", "z"], cwd=folder, check=True)
    with pytest.raises(snapshot.SnapshotError, match="yields' has a location.format that is not text. Correct its entry in chartbook.toml"):
        snapshot.make(folder, store, ask=False)
    assert snapshot.readable_snapshots(store) == ([], []) and store.records() == []


def test_a_dataframe_that_no_step_of_the_build_makes(tmp_path, monkeypatch):
    """The script's own `chartbook docs build` said to type `chartbook run`, which had just been typed."""
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.setenv("CHARTBOOK_RUN_SCRIPT", "build")
    (tmp_path / "chartbook.toml").write_text(
        '[scripts]\nbuild = "doit"\n[dataframes.old]\npath = "./old.csv"\n[dataframes.gdp]\npath = "./gdp.csv"\n', encoding="utf-8", newline="\n"
    )
    (tmp_path / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
    (tmp_path / "old.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
    said = " ".join(CliRunner().invoke(main, ["docs", "build", "--project-dir", str(tmp_path)]).output.split())
    assert "dataframes.gdp.path" in said and "a task in dodo.py" in said and "`chartbook run` runs the build script" not in said, said


def test_a_table_of_a_toml_file_is_no_dataframe(tmp_path):
    """The message named `table_path`, a key that a manifest is refused for."""
    (tmp_path / "chartbook.toml").write_text('[tables.fit]\npath = "./fit.toml"\n', encoding="utf-8", newline="\n")
    (tmp_path / "fit.toml").write_text("alpha = 0.42\n", encoding="utf-8", newline="\n")
    with pytest.raises(TypeError, match=r"keeps its values in a \.toml file, and only a table whose data is a \.csv") as said:
        tables.load("fit", project_dir=tmp_path).to_dataframe()
    assert "table_path" not in str(said.value)


def test_path_of_a_name_with_no_kind_keeps_its_pipeline(tmp_path, monkeypatch):
    """`chartbook path rates:yields` was told to write `<kind>/yields`: this pipeline's."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "chartbook.toml").write_text('[dependencies]\n"acme/rates" = {}\n', encoding="utf-8", newline="\n")
    said = CliRunner().invoke(main, ["path", "acme/rates:yields"]).output
    assert "write it as acme/rates:<kind>/yields" in said, said


@pytest.mark.parametrize("label, stored, said", [("5%", 0.05, True), ("50 bps", 0.005, True), ("5%", 0.06, True), ("5 USD", 0.05, False)])
def test_a_share_stored_with_no_unit(label, stored, said):
    """`5%` for a stored 0.05 was told only that 0 pct was expected."""
    found = units.check_prose_match(stored, label)
    assert not found.ok and (f'{{ value = {stored}, unit = "decimal" }}' in found.message) is said, found.message
    if said and stored != 0.06:  # 6%: the unit is missing, and the number is an old one too
        assert units.check_prose_match(stored, label, stored_unit="decimal").ok


def test_the_format_given_with_no_name(tmp_path, monkeypatch):
    """`data.load("yields", "pandas")` looked for a pipeline named yields in the catalog."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "catalog.toml").write_text(f'[stores.default]\nurl = "{tmp_path.as_posix()}"\n', encoding="utf-8", newline="\n")
    with pytest.raises(TypeError, match=r"data\.load\('yields', format='pandas'\)"):
        data.load("yields", "pandas", catalog_path=tmp_path / "catalog.toml")


def test_completion_names_the_modules():
    """In a fresh Python: once `chartbook.data` is loaded the module names it anyway."""
    named = subprocess.run([sys.executable, "-c", "import chartbook; print(*dir(chartbook))"], capture_output=True, text=True, check=True).stdout
    assert {"assets", "claims", "data", "files", "models", "tables"} <= set(named.split())


def test_a_name_alone_outside_a_pipeline_says_how_to_name_one_in_the_store(tmp_path):
    with pytest.raises(FileNotFoundError, match="name the pipeline too, as in 'rates:yields'"):
        data.load("yields", project_dir=tmp_path)


def _paths_of(command, words=()):
    """Every parameter of the tool that takes a path, as ("docs build", its name, its type)."""
    for param in command.params:
        if isinstance(param.type, click.Path):
            yield " ".join(words), param.name, param.type
    for name, under in getattr(command, "commands", {}).items():
        yield from _paths_of(under, (*words, name))


class TestAHomeFolderWrittenAsATilde:
    """`--publish-dir=~/site`, or quoted, or in cmd.exe, made a folder named `~` in the project."""

    def test_every_path_the_tool_takes_reads_it(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        (tmp_path / "there").mkdir()
        (tmp_path / "there.csv").write_text("a\n", encoding="utf-8", newline="\n")
        found = list(_paths_of(main))
        assert len(found) > 40
        literal = []
        for command, name, kind in found:
            given = "~/there.csv" if not kind.dir_okay else "~/there"
            if Path(kind.convert(given, None, None)) != tmp_path / given[2:]:
                literal.append(f"chartbook {command}: {name}")
        assert not literal, literal

    def test_no_folder_named_so_is_made(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        folder = tmp_path / "rates"
        folder.mkdir()
        (folder / "chartbook.toml").write_text('[project]\nid = "rates"\nname = "Rates"\n', encoding="utf-8", newline="\n")
        monkeypatch.chdir(folder)
        made = CliRunner().invoke(main, ["publish", "--publish-dir", "~/public-site"])
        assert made.exit_code == 0, made.output
        assert (tmp_path / "public-site" / "rates" / "chartbook.toml").is_file()
        assert not (folder / "~").exists()


class TestAPathThatIsEmpty:
    """`chartbook export tex "$OUT"` with the variable not set read the empty name as the folder it was typed in."""

    def test_every_path_the_tool_takes_refuses_it(self):
        found = list(_paths_of(main))
        assert len(found) > 40
        taken = []
        for command, name, kind in found:
            for given in ("", " "):
                try:
                    kind.convert(given, None, None)
                except click.BadParameter as refused:
                    assert "it is empty" in refused.message
                else:
                    taken.append(f"chartbook {command}: {name} took {given!r}")
        assert not taken, taken

    def test_an_export_to_no_name_writes_nothing_and_says_so(self, tmp_path, monkeypatch):
        folder = tmp_path / "rates"
        folder.mkdir()
        (folder / "chartbook.toml").write_text('[project]\nid = "acme/rates"\nname = "Rates"\n', encoding="utf-8", newline="\n")
        monkeypatch.chdir(folder)
        before = sorted(p.name for p in tmp_path.rglob("*"))
        for words in (["export", "tex", ""], ["audit", "--project-dir", ""]):
            said = CliRunner().invoke(main, words)
            assert said.exit_code == 2 and "it is empty, and a path belongs here" in said.output, said.output
            assert "Errno" not in said.output
        assert sorted(p.name for p in tmp_path.rglob("*")) == before


class TestAProjectTableCalledPipeline:
    """``[pipeline]`` with an ``id`` and a ``name``, by a guess: it was "the old v1 format", and ``chartbook upgrade`` showed both lines going."""

    GUESSED = '# my study\n[pipeline] # the project\nid = "acme/study"\nname = "A study" # its name\ndescription = "Words"\n\n[dataframes.few]\npath = "few.csv"\n'

    def test_it_is_told_what_the_table_is_called_and_upgrade_renames_it(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "chartbook.toml").write_text(self.GUESSED, encoding="utf-8", newline="\n")
        ended = CliRunner().invoke(main, ["run", "--check"])
        assert ended.exit_code == 1 and "is called [project]" in ended.output and "v1" not in ended.output, ended.output
        assert ended.output.rstrip().endswith("\n  chartbook upgrade")
        assert CliRunner().invoke(main, ["upgrade", "--write"]).exit_code == 0
        # Every key and comment is where it was, under the table's name
        assert (tmp_path / "chartbook.toml").read_text(encoding="utf-8") == self.GUESSED.replace("[pipeline]", "[project]")
        project = load_manifest(tmp_path)["project"]
        assert (project["id"], project["name"], project["description"]) == ("acme/study", "A study", "Words")

    @pytest.mark.parametrize("within", ["\n[pipeline.scripts]\nbuild = 'true'\n", "\n[[pipeline.people]]\nname = 'Ann'\n\n[pipeline.people.at]\nx = 1\n"])
    @pytest.mark.parametrize("before_the_data", [True, False])
    def test_a_table_inside_it_is_renamed_with_it(self, tmp_path, monkeypatch, within, before_the_data):
        """Found by a review: ``[pipeline.scripts]`` kept its heading, so the upgraded file was refused as of format v1, and a second upgrade was a traceback."""
        monkeypatch.chdir(tmp_path)
        guessed = self.GUESSED.replace("\n[dataframes.few]", within + "\n[dataframes.few]") if before_the_data else self.GUESSED + within
        (tmp_path / "chartbook.toml").write_text(guessed, encoding="utf-8", newline="\n")
        assert CliRunner().invoke(main, ["upgrade", "--write"], catch_exceptions=False).exit_code == 0
        assert (tmp_path / "chartbook.toml").read_text(encoding="utf-8") == guessed.replace("[pipeline", "[project")
        assert "Nothing to change" in CliRunner().invoke(main, ["upgrade"], catch_exceptions=False).output

    def test_one_beside_a_project_is_said_to_be_and_no_upgrade_is_named(self, tmp_path, monkeypatch):
        """Found by a review: with both tables the file was "the old v1 format", and the `chartbook upgrade` it said to type was a traceback."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "chartbook.toml").write_text(self.GUESSED + '\n[project]\nname = "Mine"\n', encoding="utf-8", newline="\n")
        for typed in (["run", "--check"], ["upgrade"], ["upgrade", "--write"]):
            ended = CliRunner().invoke(main, typed)
            assert ended.exit_code == 1 and isinstance(ended.exception, SystemExit), ended.output
            assert "has a [project] table and [pipeline] too." in " ".join(ended.output.split()) and "v1" not in ended.output, ended.output
            assert "chartbook upgrade" not in ended.output

    def test_upgrade_of_a_v1_file_names_the_id_and_the_name_that_it_leaves_out(self, tmp_path, monkeypatch):
        """v1's ``[pipeline] id`` was a short code, and the ID comes from the folder now: said, and no longer only in the diff."""
        monkeypatch.chdir(tmp_path)
        v1 = '[pipeline]\nid = "EX"\nname = "Other"\npipeline_name = "Example"\n\n[site]\ntitle = "Example"\n'
        (tmp_path / "chartbook.toml").write_text(v1, encoding="utf-8", newline="\n")
        assert "old v1 format" in CliRunner().invoke(main, ["run", "--check"]).output
        said = CliRunner().invoke(main, ["upgrade"]).output
        left = said[said.index("Left for you to do by hand:"):]
        assert "[pipeline] id 'EX' was dropped" in left and "[pipeline] name 'Other' was dropped for 'Example'" in left, said
        # A [pipeline] with none of v1's own keys, over an asset that has one: the file is v1's all the same
        guessed = self.GUESSED.replace('path = "few.csv"', 'path_to_parquet_data = "few.csv"')
        (tmp_path / "chartbook.toml").write_text(guessed, encoding="utf-8", newline="\n")
        assert "old v1 format" in CliRunner().invoke(main, ["run", "--check"]).output
        said = CliRunner().invoke(main, ["upgrade"]).output
        assert '+path = "few.csv"' in said and "[pipeline] id 'acme/study' was dropped" in said, said
        # A name that v1 gave no other of is the project's name
        (tmp_path / "chartbook.toml").write_text(v1.replace('pipeline_name = "Example"\n', "").replace('title = "Example"', 'author = "Ann"'), encoding="utf-8", newline="\n")
        said = CliRunner().invoke(main, ["upgrade"]).output
        assert '\n name = "Other"\n' in said and "name 'Other' was dropped" not in said, said


def test_a_file_that_is_not_there_is_named_from_the_project_and_the_readme_as_the_default(tmp_path, monkeypatch):
    """``[project] readme: file not found: /Users/.../README.md``, of a readme nobody declared, beside ``not built yet: gone.pdf``."""
    monkeypatch.chdir(tmp_path)
    toml = '[project]\nid = "acme/p"\n\n[notes.n]\npath = "words/nope.md"\n\n[files.f]\npath = "gone.pdf"\n\n[dataframes.d]\npath = "d.csv"\ndocs_path = "d.md"\n\n[dataframes.d.series.a]\ndocs_path = "a.md"\n'
    (tmp_path / "chartbook.toml").write_text(toml, encoding="utf-8", newline="\n")
    (tmp_path / "d.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
    said = CliRunner().invoke(main, ["run", "--check"]).output
    assert "[notes.n] path: file not found: words/nope.md\n" in said, said
    assert "[project] readme: file not found: README.md (the default: [project] readme names no other)\n" in said
    assert "[dataframes.d] docs_path: file not found: d.md\n" in said
    assert "[dataframes.d.series.a] docs_path: file not found: a.md\n" in said
    assert "[files.f] path: not built yet: gone.pdf\n" in said
    assert str(tmp_path) not in said and str(tmp_path.resolve()) not in said
    # One that is declared is named as it is declared, and is no default
    (tmp_path / "chartbook.toml").write_text(toml.replace('id = "acme/p"', 'id = "acme/p"\nreadme = "docs/ABOUT.md"'), encoding="utf-8", newline="\n")
    assert "[project] readme: file not found: docs/ABOUT.md\n" in CliRunner().invoke(main, ["run", "--check"]).output
