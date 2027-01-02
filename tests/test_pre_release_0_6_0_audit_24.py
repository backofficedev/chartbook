"""Regression tests for the nineteenth pre-release 0.6.0 audit: the command line as a user meets it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

import chartbook
from chartbook.cli import main


def _python(code: str, cwd: Path, *arguments: str) -> subprocess.CompletedProcess:
    """Run Python on this source tree in a folder of its own: `chartbook.env` reads a .env as it is imported."""
    return subprocess.run(
        [sys.executable, *arguments, *(["-c", code] if code else [])],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONPATH": str(Path(chartbook.__file__).parents[1])},
    )


class TestAudit24AnEnvFileThatIsNotUtf8:
    """A .env that PowerShell 5.1 wrote (UTF-16), or an editor in cp1252, stops nothing that asks it for nothing."""

    @pytest.fixture
    def project(self, tmp_path):
        folder = tmp_path / "project"
        folder.mkdir()
        (folder / ".git").mkdir()  # the project's root, for a command typed in a folder below it
        return folder

    @pytest.mark.parametrize("written", ["FRED_API_KEY=abc\r\n".encode("utf-16"), "WRDS_USERNAME=jos\xe9\n".encode("latin-1")])
    def test_importing_chartbook_and_asking_its_version_go_on(self, project, written):
        (project / ".env").write_bytes(written)
        below = project / "src"
        below.mkdir()
        for folder in (project, below):
            imported = _python("import chartbook; print(chartbook.__version__)", folder)
            assert imported.returncode == 0, imported.stderr
            assert imported.stdout.strip() == chartbook.__version__
            asked = _python("", folder, "-m", "chartbook.cli", "--version")
            assert asked.returncode == 0, asked.stderr
            assert "Traceback" not in asked.stderr and chartbook.__version__ in asked.stdout

    def test_a_value_asked_of_it_says_the_file_and_to_save_it_as_utf8(self, project):
        (project / ".env").write_bytes("FRED_API_KEY=abc\r\n".encode("utf-16"))
        asked = _python(
            "from chartbook import env\n"
            "from chartbook.errors import EnvFileError\n"
            "try:\n"
            "    env.get('FRED_API_KEY')\n"
            "except EnvFileError as error:\n"
            "    print('SAID', error)\n",
            project,
        )
        assert asked.returncode == 0, asked.stderr
        said = asked.stdout.strip()
        assert said.startswith("SAID ") and ".env is not UTF-8 text" in said and "Save it as UTF-8" in said
        assert str((project / ".env").resolve()) in said or str(project / ".env") in said

    def test_a_byte_order_mark_at_its_start_is_read_past(self, project):
        (project / ".env").write_bytes(b"\xef\xbb\xbf" + b"FRED_API_KEY=abc\r\nOTHER=1\r\n")
        asked = _python("from chartbook import env; print(env.get('FRED_API_KEY'), env.get('OTHER'))", project)
        assert asked.returncode == 0, asked.stderr
        assert asked.stdout.split() == ["abc", "1"]


class TestAudit24ANameThatIsNotThereIsSaidInItsOwnWords:
    """A KeyError's string is the repr of its message, the whole of it in quotes: the commands print the message."""

    def test_said_gives_a_key_errors_message_unquoted(self):
        from chartbook.cli import _said

        assert _said(KeyError("Pipeline 'nosuch' not found in catalog.")) == "Pipeline 'nosuch' not found in catalog."
        assert _said(KeyError("https://user:secret@host/x is not there")) == "https://host/x is not there"
        assert _said(ValueError("as it was")) == "as it was"
        assert _said(KeyError(("a", "tuple"))) == str(KeyError(("a", "tuple")))  # no message of its own: as Python says it

    @pytest.mark.parametrize(
        "arguments",
        [
            ["get-docs", "nosuch"],
            ["get-docs", "nosuch:dataframe/walks"],
            ["data", "get-path", "--pipeline", "nosuch", "--dataframe", "walks"],
            ["data", "get-docs", "--pipeline", "nosuch", "--dataframe", "walks"],
            ["data", "get-docs-path", "--pipeline", "nosuch", "--dataframe", "walks"],
        ],
    )
    def test_a_pipeline_the_catalog_has_not_is_said_without_quotes_around_the_message(self, tmp_path, monkeypatch, arguments):
        monkeypatch.chdir(tmp_path)
        result = CliRunner().invoke(main, arguments)
        assert result.exit_code == 1, result.output
        said = [line for line in result.output.splitlines() if line.startswith("Error: ")]
        assert said and said[-1].startswith("Error: Pipeline 'nosuch' not found"), result.output


def _git(folder: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", *arguments], cwd=folder, check=True, capture_output=True,
        env={
            **os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
        },
    )


KEPT = """\
[project]
id = "acme/kept"
name = "Kept"

[scripts]
build = "python make.py"

[dataframes.out]
path = "./_data/out.csv"
docs = "A table that cost something to make."
keep = true
"""


@pytest.fixture
def kept(tmp_path):
    """A committed pipeline with one kept dataframe, built and snapshotted, whose file is then gone."""
    from chartbook import snapshot

    folder = tmp_path / "work" / "kept one"
    (folder / "_data").mkdir(parents=True)
    (folder / "chartbook.toml").write_text(KEPT, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# Kept\n", encoding="utf-8", newline="\n")
    (folder / "make.py").write_text(
        "import os\nos.makedirs('_data', exist_ok=True)\nopen('_data/out.csv', 'w').write('a\\n1\\n')\n",
        encoding="utf-8", newline="\n",
    )
    (folder / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
    (folder / "_data" / "out.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
    _git(folder, "init", "-q")
    _git(folder, "add", "-A")
    _git(folder, "commit", "-q", "-m", "first")
    snapshot.make(folder)
    (folder / "_data" / "out.csv").unlink()
    return folder


class TestAudit24AStopNamesThePipelineItsCommandsAreFor:
    """A run typed with --project-dir prints commands that can be typed where the run was."""

    def test_the_kept_assets_stop_names_the_folder_in_both_commands(self, kept, monkeypatch):
        from chartbook.missing import _quoted

        monkeypatch.chdir(kept.parent)
        result = CliRunner().invoke(main, ["run", "--project-dir", "kept one"])
        assert result.exit_code == 1, result.output
        there = f" --project-dir {_quoted(kept.resolve())}"
        lines = result.output.splitlines()
        assert f"  chartbook restore{there}" in lines, result.output
        assert f"  chartbook run --remake{there}" in lines, result.output
        # ...and each does what it says, typed here
        put_back = CliRunner().invoke(main, ["restore", "--project-dir", str(kept)])
        assert put_back.exit_code == 0 and (kept / "_data" / "out.csv").is_file(), put_back.output

    def test_typed_in_the_pipelines_folder_they_are_as_they_were(self, kept, monkeypatch):
        monkeypatch.chdir(kept)
        result = CliRunner().invoke(main, ["run"])
        assert result.exit_code == 1, result.output
        assert "To put it back:\n  chartbook restore\n" in result.output
        assert "\n  chartbook run --remake\n" in result.output

    def test_a_check_from_another_folder_names_the_pipeline_in_what_it_says_to_type(self, kept, monkeypatch):
        from chartbook.missing import _quoted

        monkeypatch.delenv("CHARTBOOK_TRUST", raising=False)
        monkeypatch.delenv("CI", raising=False)
        monkeypatch.chdir(kept.parent)
        result = CliRunner().invoke(main, ["run", "--check", "--project-dir", "kept one"])
        assert f"Nothing is built yet. To build it:\n  chartbook run --project-dir {_quoted(kept.resolve())}\n" in result.output, result.output
        assert f"If it is yours:\n  chartbook trust {_quoted(kept.resolve())}\n" in result.output, result.output
        monkeypatch.chdir(kept)
        here = CliRunner().invoke(main, ["run", "--check"])
        assert "Nothing is built yet. To build it:\n  chartbook run\n" in here.output, here.output
        assert "If it is yours:\n  chartbook trust\n" in here.output, here.output


BOM = b"\xef\xbb\xbf"

PLAIN = """\
[project]
id = "acme/saved"
name = "Saved"
scratch = "./_tmp"

[scripts]
build = "python make.py"

[dataframes.out]
path = "./_data/out.csv"
docs = "A table."
"""


def _pipeline(folder: Path, manifest: bytes) -> Path:
    folder.mkdir(parents=True)
    (folder / "chartbook.toml").write_bytes(manifest)
    (folder / "README.md").write_text("# Saved\n", encoding="utf-8", newline="\n")
    return folder


class TestAudit24AFileAsAnEditorSavedIt:
    """A byte-order mark at the start of a file that is UTF-8 is read past; a file that is not UTF-8 is said to be, by name."""

    def test_a_manifest_that_begins_with_a_byte_order_mark_is_read(self, tmp_path, monkeypatch):
        from chartbook import data
        from chartbook.manifest import load_manifest
        from chartbook.resolve import declared_assets

        folder = _pipeline(tmp_path / "saved", BOM + PLAIN.replace("\n", "\r\n").encode("utf-8"))
        assert load_manifest(folder)["project"]["id"] == "acme/saved"
        assert declared_assets(folder)["dataframes"] == ["out"]
        assert data.scratch(folder).name == "_tmp"  # was the default, silently: the file did not parse
        monkeypatch.chdir(folder)
        checked = CliRunner().invoke(main, ["run", "--check"])
        assert "not valid TOML" not in checked.output and "chartbook.toml: OK" in checked.output, checked.output
        assert CliRunner().invoke(main, ["path", "dataframe/out"]).output.strip().endswith("out.csv")

    def test_an_edit_of_such_a_manifest_keeps_the_mark_and_the_rest(self, tmp_path):
        from chartbook import tomlfile
        from chartbook.manifest import with_dependency, with_requires_chartbook

        text = "﻿" + PLAIN.replace('name = "Saved"\n', 'name = "Saved"\nrequires_chartbook = ">=0.5.0"\n')
        added = with_dependency(text, "acme/rates", {})
        assert added.startswith("﻿[project]") and tomlfile.loads(added)["dependencies"] == {"acme/rates": {}}
        raised = with_requires_chartbook(text, ">=0.6.0")
        assert raised is not None and raised.startswith("﻿") and tomlfile.loads(raised)["project"]["requires_chartbook"] == ">=0.6.0"

    def test_a_catalog_settings_a_lockfile_links_and_the_trust_record_with_the_mark_are_read(self, tmp_path, monkeypatch):
        from chartbook import config, links, lock
        from chartbook.multi_store import Stores

        store = tmp_path / "store"
        store.mkdir()
        catalog = tmp_path / "catalog.toml"
        catalog.write_bytes(BOM + f'# ours\n[project]\nname = "Team"\n\n[stores.team]\nurl = "{store.as_posix()}"\n'.encode("utf-8"))
        assert [entry.name for entry in Stores.configured(catalog, ignore_env=True).entries] == ["team"]
        # ...and an edit of it that keeps its comments reads it too
        disabled = CliRunner().invoke(main, ["catalog", "disable", "acme/rates", "--catalog", str(catalog)])
        assert disabled.exit_code == 0, disabled.output
        assert b"# ours" in catalog.read_bytes()
        assert Stores.configured(catalog, ignore_env=True).entries[0].name == "team"

        home = config.get_global_config_dir()
        home.mkdir(parents=True, exist_ok=True)
        config.get_global_settings_path().write_bytes(BOM + b'[resolve]\ndefault_host = "https://example.com"\n')
        assert config.read_global_settings()["resolve"]["default_host"] == "https://example.com"
        config.get_trust_path().write_bytes(BOM + f'[[pipeline]]\npath = "{tmp_path.as_posix()}"\nlevel = "run"\n'.encode("utf-8"))
        assert [entry["level"] for entry in config.read_trust()] == ["run"]

        folder = _pipeline(tmp_path / "saved", PLAIN.encode("utf-8"))
        other = _pipeline(tmp_path / "rates", b'[project]\nid = "acme/rates"\n')
        (folder / links.NAME).write_bytes(BOM + b'"acme/rates" = "../rates"\n')
        assert links.read(folder) == {"acme/rates": other.resolve()}

        lock.write_lock(lock.Lock(root=folder.name), folder / lock.LOCK_FILE)
        (folder / lock.LOCK_FILE).write_bytes(BOM + (folder / lock.LOCK_FILE).read_bytes())
        assert lock.read_lock(folder).root == folder.name

    @pytest.mark.parametrize("encoded", ["utf-16", "latin-1"])
    def test_a_manifest_that_is_not_utf8_is_refused_in_one_line_that_names_it(self, tmp_path, monkeypatch, encoded):
        folder = _pipeline(tmp_path / "saved", PLAIN.replace("Saved", "Zür").encode(encoded))
        monkeypatch.chdir(folder)
        for arguments in (["run", "--check"], ["run"], ["path", "dataframe/out"], ["snapshot"], ["lock", "inputs"], ["install", "agents"]):
            result = CliRunner().invoke(main, arguments)
            said = [line for line in result.output.splitlines() if "is not UTF-8 text" in line]
            assert result.exit_code == 1 and len(said) == 1, (arguments, result.output)
            assert "chartbook.toml is not" in said[0], (arguments, said)
            assert "Save it as UTF-8" in result.output and "Traceback" not in result.output, (arguments, result.output)

    def test_the_other_files_that_are_not_utf8_say_so_by_name(self, tmp_path):
        from chartbook import config, links, lock
        from chartbook.multi_store import Stores

        catalog = tmp_path / "catalog.toml"
        catalog.write_bytes('[project]\nname = "Team"\n'.encode("utf-16"))
        with pytest.raises(ValueError, match="catalog.toml is not UTF-8 text .* Save it as UTF-8"):
            Stores.configured(catalog, ignore_env=True)

        config.get_global_config_dir().mkdir(parents=True, exist_ok=True)
        config.get_global_settings_path().write_bytes('[resolve]\ndefault_host = "x"\n'.encode("utf-16"))
        with pytest.raises(ValueError, match="settings.toml is not UTF-8 text .* Save it as UTF-8"):
            config.read_global_settings()

        folder = _pipeline(tmp_path / "saved", PLAIN.encode("utf-8"))
        (folder / links.NAME).write_bytes('"acme/rates" = "../rates"\n'.encode("utf-16"))
        with pytest.raises(ValueError, match="chartbook.links.toml is not UTF-8 text .* Save it as UTF-8"):
            links.read(folder)
        (folder / lock.LOCK_FILE).write_bytes('{"schema": "x"}'.encode("utf-16"))
        with pytest.raises(lock.LockError, match="chartbook.lock is not UTF-8 text .* Save it as UTF-8") as refused:
            lock.read_lock(folder)
        assert "Cannot read" not in str(refused.value)  # the file is named once


def _hint_of(value: str) -> str:
    """The hint `chartbook docs build` gives for a [project] name it refuses, whatever the rule says today."""
    from chartbook.conf_validation import validate_conf_py_values
    from chartbook.errors import ValidationError

    with pytest.raises(ValidationError) as refused:
        validate_conf_py_values({"project": {"name": value}}, "pipeline")
    return refused.value.hint


class TestAudit24ANameTheSiteDoesNotTake:
    """`chartbook init` made a project whose own `docs build` stopped on its name, and `run --check` said OK of it."""

    REFUSED = "Fixed Income [Repo]; Study"  # a bracket and a semicolon: no rule for a line of Python takes them

    @pytest.fixture(autouse=True)
    def _a_writer_with_a_configuration_file(self, monkeypatch):
        monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "sphinx")  # the React writer takes any name (tests/test_site_round_17.py)

    def test_init_refuses_a_project_name_the_site_would_refuse_and_writes_nothing(self, tmp_path):
        from chartbook import scaffold

        with pytest.raises(scaffold.ScaffoldError) as refused:
            scaffold.render(tmp_path, no_input=True, answers={"project_name": self.REFUSED, "project_slug": "repo_study"})
        said = str(refused.value)
        assert said.startswith(f"The project name {self.REFUSED!r} cannot be used: ")
        assert _hint_of(self.REFUSED) in said  # the build's own hint
        assert said.endswith("Nothing was created. Run `chartbook init` again with another --name.")
        assert list(tmp_path.iterdir()) == []

    def test_init_refuses_an_authors_name_the_same_way(self, tmp_path):
        from chartbook import scaffold

        with pytest.raises(scaffold.ScaffoldError) as refused:
            scaffold.render(tmp_path, no_input=True, answers={"project_name": "Rates Study", "author_name": "Jane Doe [Chicago];"})
        said = str(refused.value)
        assert said.startswith("The name 'Jane Doe [Chicago];' cannot be used: ") and said.endswith("without --name, which asks for each answer.")
        assert list(tmp_path.iterdir()) == []

    def test_the_questions_named_are_the_templates(self):
        import json

        from chartbook import scaffold

        asked = list(json.loads((scaffold.find_template() / "cookiecutter.json").read_text(encoding="utf-8")))
        nth = {"first": 0, "second": 1, "third": 2, "fourth": 3}
        for answer, _, _, question in scaffold.SITE_TEXT_ANSWERS:
            assert asked.index(answer) == nth[question]

    @pytest.mark.usefixtures("a_person_types")
    def test_the_command_says_it_in_one_error_and_exits_1(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = CliRunner().invoke(main, ["init"], input=f"{self.REFUSED}\nrepo_study\n" + "\n" * 17)
        assert result.exit_code == 1, result.output
        assert f"Error: The project name {self.REFUSED!r} cannot be used: " in result.output
        assert "If the folder name was refused" not in result.output and "Traceback" not in result.output
        assert list(tmp_path.iterdir()) == []

    def test_a_name_the_site_takes_makes_a_project_whose_check_says_ok(self, tmp_path, monkeypatch):
        from chartbook import scaffold

        project = scaffold.render(tmp_path, no_input=True, answers={"project_name": "Zinsen für Österreich", "project_slug": "zinsen"}).project_dir
        monkeypatch.chdir(project)
        checked = CliRunner().invoke(main, ["run", "--check"])
        assert checked.exit_code == 0 and "chartbook.toml: OK" in checked.output, checked.output

    def test_the_check_reports_a_name_and_a_maintainer_that_docs_build_stops_on(self, tmp_path, monkeypatch):
        folder = _pipeline(
            tmp_path / "saved",
            PLAIN.replace('name = "Saved"', f'name = "{self.REFUSED}"\nmaintainer = "Jane Doe [Chicago];"').encode("utf-8"),
        )
        monkeypatch.chdir(folder)
        checked = CliRunner().invoke(main, ["run", "--check"])
        assert checked.exit_code == 1 and "chartbook.toml: OK" not in checked.output, checked.output
        lines = checked.output.splitlines()
        named = [line for line in lines if line.startswith("chartbook.toml: [project] name: ")]
        assert len(named) == 1 and repr(self.REFUSED) in named[0] and "`chartbook docs build` stops on it" in named[0], checked.output
        assert _hint_of(self.REFUSED) in named[0]
        assert any(line.startswith("chartbook.toml: [project] maintainer: 'Jane Doe [Chicago];'") for line in lines), checked.output
        # ...as the build then does
        built = CliRunner().invoke(main, ["docs", "build"])
        assert built.exit_code == 1 and "project.name" in built.output, built.output


class TestAudit24ThePageThatStartsAProjectWorksAsTyped:
    """The guide went from `chartbook init` to `git commit` and `chartbook snapshot` with no repository made."""

    PAGE = Path(__file__).parent.parent / "docs_src" / "getting-started.md"

    def _typed(self) -> list:
        """The commands of the page's bash and console blocks, in order, comments cut off; of a console block, the lines after a ``$``."""
        import re

        text = self.PAGE.read_text(encoding="utf-8")
        typed = []
        for kind, block in re.findall(r"```(bash|console)\n(.*?)```", text, flags=re.S):
            for line in block.splitlines():
                if kind == "console":
                    if not line.startswith("$ "):
                        continue
                    line = line[2:]
                line = line.split("#", 1)[0].strip()
                typed += [part.strip() for part in line.split("&&") if part.strip()]
        return typed

    def test_a_repository_is_made_before_the_build_that_a_snapshot_is_held_against(self):
        typed = self._typed()
        made = typed.index("git init")
        built = typed.index("chartbook run")
        committed = next(i for i, command in enumerate(typed) if command.startswith("git commit"))
        snapshotted = typed.index("chartbook snapshot")
        # In a repository before it is built: a build made before there was one leaves no note,
        # and `chartbook snapshot` then asks for it to be built again
        assert made < built < committed < snapshotted, typed

    def test_a_snapshot_of_a_build_made_before_the_repository_is_refused_which_is_why(self, tmp_path, monkeypatch):
        folder = _pipeline(tmp_path / "saved", PLAIN.encode("utf-8"))
        (folder / "make.py").write_text(
            "import os\nos.makedirs('_data', exist_ok=True)\nopen('_data/out.csv', 'w').write('a\\n1\\n')\n",
            encoding="utf-8", newline="\n",
        )
        (folder / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
        monkeypatch.chdir(folder)
        assert CliRunner().invoke(main, ["run"]).exit_code == 0
        _git(folder, "init", "-q")
        _git(folder, "add", "-A")
        _git(folder, "commit", "-q", "-m", "Initial build")
        refused = CliRunner().invoke(main, ["snapshot"])
        assert refused.exit_code == 1 and "has not been built by `chartbook run` here" in refused.output, refused.output
        # The page's order: the repository, the build, the commit, the snapshot
        assert CliRunner().invoke(main, ["run"]).exit_code == 0
        made = CliRunner().invoke(main, ["snapshot"])
        assert made.exit_code == 0 and "Snapshot made" in made.output, made.output


def _built_and_committed(folder: Path) -> Path:
    """A committed pipeline (`PLAIN`) whose one dataframe is on disk."""
    _pipeline(folder, PLAIN.encode("utf-8"))
    (folder / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
    (folder / "_data").mkdir()
    (folder / "_data" / "out.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
    _git(folder, "init", "-q")
    _git(folder, "add", "-A")
    _git(folder, "commit", "-q", "-m", "first")
    return folder


class TestAudit24AMoveWithACatalogAnEditorSaved:
    """`store move` read a catalog that began with a byte-order mark, moved the pipeline, and then could not reroute it."""

    @pytest.fixture
    def moved(self, tmp_path):
        """A catalog with the mark over two stores, and one snapshot of acme/saved in the first."""
        from chartbook import snapshot
        from chartbook.multi_store import Stores

        for name in ("s1", "s2"):
            (tmp_path / name).mkdir()
        catalog = tmp_path / "catalog.toml"
        catalog.write_bytes(
            BOM + f'# our stores\n[stores.mine]\nurl = "{(tmp_path / "s1").as_posix()}"\n\n'
            f'[stores.team]\nurl = "{(tmp_path / "s2").as_posix()}"\n'.encode("utf-8")
        )
        folder = _built_and_committed(tmp_path / "saved")
        snapshot.make(folder, Stores.configured(catalog, ignore_env=True), ask=False)
        return catalog

    def _held(self, catalog: Path) -> dict:
        from chartbook import snapshot
        from chartbook.multi_store import Stores

        return {
            entry.name: [taken.pipeline for taken in snapshot.readable_snapshots(entry.store)[0]]
            for entry in Stores.configured(catalog, ignore_env=True).entries
        }

    def test_the_pipeline_is_moved_and_the_catalog_sends_it_there(self, moved):
        from chartbook import tomlfile, transfer
        from chartbook.multi_store import Stores

        assert self._held(moved) == {"mine": ["acme/saved"], "team": []}
        transfer.move("acme/saved", Stores.configured(moved, ignore_env=True), "team")
        assert self._held(moved) == {"mine": [], "team": ["acme/saved"]}
        assert tomlfile.read(moved)["stores"]["team"]["pipelines"] == ["acme/saved"]
        assert "# our stores" in tomlfile.read_text(moved)

    def test_route_reads_past_the_mark_and_says_whose_file_cannot_be_edited(self, tmp_path, moved):
        from chartbook import catalog_config, tomlfile

        catalog_config.route("acme/saved", ["team"], moved)
        assert tomlfile.read(moved)["stores"]["team"]["pipelines"] == ["acme/saved"]
        other = tmp_path / "other" / "catalog.toml"
        other.parent.mkdir()
        other.write_bytes('[stores.mine]\nurl = "x"\n'.encode("utf-16"))
        with pytest.raises(ValueError, match="catalog.toml is not UTF-8 text"):
            catalog_config.route("acme/saved", ["mine"], other)

    def test_a_catalog_that_cannot_be_rewritten_is_said_before_anything_is_moved(self, moved, monkeypatch):
        from chartbook import catalog_config, transfer
        from chartbook.multi_store import Stores
        from chartbook.store import StoreError

        def cannot(pipeline, names, catalog):
            raise ValueError(f"{catalog} cannot be rewritten: it is read-only for you.")

        monkeypatch.setattr(catalog_config, "check_route", cannot)
        was = moved.read_bytes()
        for dry_run in (True, False):
            with pytest.raises(StoreError, match="nothing was moved") as refused:
                transfer.move("acme/saved", Stores.configured(moved, ignore_env=True), "team", dry_run=dry_run)
            assert "catalog.toml cannot be rewritten" in str(refused.value) and "--no-route" in str(refused.value)
        assert self._held(moved) == {"mine": ["acme/saved"], "team": []} and moved.read_bytes() == was
        # ...and with --no-route the catalog is not asked about, as it is not written
        transfer.move("acme/saved", Stores.configured(moved, ignore_env=True), "team", route=False)
        assert self._held(moved) == {"mine": [], "team": ["acme/saved"]} and moved.read_bytes() == was

    @pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="a file's mode stops no write here")
    def test_a_read_only_catalog_is_one_that_cannot_be_rewritten(self, moved):
        from chartbook import catalog_config

        moved.chmod(0o444)
        try:
            with pytest.raises(ValueError, match="cannot be rewritten: .*catalog.toml is read-only for you"):
                catalog_config.check_route("acme/saved", ["team"], moved)
        finally:
            moved.chmod(0o644)
        catalog_config.check_route("acme/saved", ["team"], moved)  # and writes nothing
        assert moved.read_bytes().startswith(BOM)

    def test_a_catalog_that_fails_at_the_write_leaves_every_snapshot_where_it_came_from(self, moved, monkeypatch):
        from chartbook import catalog_config, transfer
        from chartbook.multi_store import Stores
        from chartbook.store import StoreError

        def fails(pipeline, names, catalog):
            raise OSError(28, "No space left on device")

        real = catalog_config.route
        monkeypatch.setattr(catalog_config, "route", fails)
        with pytest.raises(StoreError, match="Nothing was removed from where they came from") as refused:
            transfer.move("acme/saved", Stores.configured(moved, ignore_env=True), "team")
        assert "could not be rewritten" in str(refused.value) and "move again" in str(refused.value)
        # Routed after the removal, the pipeline was in the target, gone from the source, and still sent to the source
        assert self._held(moved) == {"mine": ["acme/saved"], "team": ["acme/saved"]}
        monkeypatch.setattr(catalog_config, "route", real)  # the catalog put right: a second move finds the copies there
        transfer.move("acme/saved", Stores.configured(moved, ignore_env=True), "team")
        assert self._held(moved) == {"mine": [], "team": ["acme/saved"]}


class TestAudit24ALockfileAnEditorSaved:
    """Every command read a chartbook.lock that began with a byte-order mark but `chartbook snapshot`, and a lockfile read out of git."""

    def test_a_snapshot_reads_its_inputs_past_the_mark(self, tmp_path):
        from chartbook import lock, snapshot

        folder = _built_and_committed(tmp_path / "saved")
        lock.write_lock(lock.Lock(root=folder.name), folder / lock.LOCK_FILE)
        (folder / lock.LOCK_FILE).write_bytes(BOM + (folder / lock.LOCK_FILE).read_bytes())
        _git(folder, "add", "-A")
        _git(folder, "commit", "-q", "-m", "the lockfile, as an editor saved it")
        assert lock.read_lock(folder) is not None
        assert snapshot._inputs(folder) == []
        assert snapshot.make(folder, ask=False).made

    def test_a_lockfile_that_git_shows_is_read_past_the_mark(self, tmp_path):
        import json

        from chartbook import lock

        text = json.dumps(lock.Lock(root="saved").to_document())
        assert lock._lock_from_text("﻿" + text).root == lock._lock_from_text(text).root == "saved"


class TestAudit24EveryReadOfAFileAnEditorSavesGoesThroughTomlfile:
    """The source is read, as tests/test_text_files.py reads it, for a parse of one of these files that would stop on a byte-order mark."""

    SOURCE = Path(chartbook.__file__).parent

    def _calls(self):
        import ast

        for path in sorted(self.SOURCE.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for function in [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]:
                for node in ast.walk(function):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                        yield path.relative_to(self.SOURCE).as_posix(), function, node

    def test_no_toml_is_parsed_but_through_tomlfile(self):
        import ast

        stray = []
        for name, function, call in self._calls():
            owner, attribute = call.func.value.id, call.func.attr
            if owner in ("tomli", "tomllib") and attribute in ("load", "loads") and name != "tomlfile.py":
                stray.append(f"{name}:{call.lineno}: {owner}.{attribute}(), where chartbook.tomlfile reads past a byte-order mark")
            if owner == "tomlkit" and attribute == "parse" and name != "tomlfile.py":  # where read_text is
                # Its text is what tomlfile.read_text gave: tomlkit.parse(tomlfile.read_text(path))
                given = call.args[0] if call.args else None
                through = (
                    isinstance(given, ast.Call) and isinstance(given.func, ast.Attribute)
                    and isinstance(given.func.value, ast.Name) and given.func.value.id == "tomlfile"
                )
                if not through:
                    stray.append(f"{name}:{call.lineno}: tomlkit.parse() of a text that tomlfile.read_text() did not read")
        assert not stray, "\n".join(stray)

    def test_a_lockfile_is_not_parsed_but_through_tomlfile(self):
        """A function that names the lockfile and parses JSON parses what tomlfile decoded."""
        import ast

        stray = []
        for name, function, call in self._calls():
            if not (call.func.value.id == "json" and call.func.attr in ("load", "loads")):
                continue
            names_it = any(
                (isinstance(node, ast.Name) and node.id == "LOCK_FILE")
                or (isinstance(node, ast.Attribute) and node.attr == "LOCK_FILE")
                or (isinstance(node, ast.Constant) and node.value == "chartbook.lock")
                for node in ast.walk(function)
            ) or function.name == "_lock_from_text"
            through = any(isinstance(node, ast.Name) and node.id == "tomlfile" for node in ast.walk(call))
            if names_it and not through:
                stray.append(f"{name}:{call.lineno}: json.{call.func.attr}() of a lockfile in {function.name}(), not of what tomlfile decoded")
        assert not stray, "\n".join(stray)
