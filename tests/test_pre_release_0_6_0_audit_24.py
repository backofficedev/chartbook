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
