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
            ["get-docs", "nosuch:walks"],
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
        assert f"  chartbook restore{there} puts it back" in lines, result.output
        assert f"  chartbook run --remake{there} runs the build without it, which makes it again" in lines, result.output
        # ...and each does what it says, typed here
        put_back = CliRunner().invoke(main, ["restore", "--project-dir", str(kept)])
        assert put_back.exit_code == 0 and (kept / "_data" / "out.csv").is_file(), put_back.output

    def test_typed_in_the_pipelines_folder_they_are_as_they_were(self, kept, monkeypatch):
        monkeypatch.chdir(kept)
        result = CliRunner().invoke(main, ["run"])
        assert result.exit_code == 1, result.output
        assert "\n  chartbook restore           puts it back\n" in result.output
        assert "\n  chartbook run --remake      runs the build without it, which makes it again\n" in result.output

    def test_a_check_from_another_folder_names_the_pipeline_in_what_it_says_to_type(self, kept, monkeypatch):
        from chartbook.missing import _quoted

        monkeypatch.delenv("CHARTBOOK_TRUST", raising=False)
        monkeypatch.delenv("CI", raising=False)
        monkeypatch.chdir(kept.parent)
        result = CliRunner().invoke(main, ["run", "--check", "--project-dir", "kept one"])
        assert f"Nothing is built yet: `chartbook run --project-dir {_quoted(kept.resolve())}` builds it." in result.output, result.output
        assert f"`chartbook trust` in {kept.resolve()} trusts it" in result.output, result.output
        monkeypatch.chdir(kept)
        here = CliRunner().invoke(main, ["run", "--check"])
        assert "Nothing is built yet: `chartbook run` builds it." in here.output, here.output
        assert "`chartbook trust` here trusts it" in here.output, here.output
