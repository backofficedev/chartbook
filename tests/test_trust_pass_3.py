"""Found by a third pass over trust, each by trying it.

- A notebook, or a MyST page, that asks for its own execution (``"mystnb": {"execution_mode": "force"}``)
  ran under a Sphinx build of any folder: `docs build` of one not trusted, and `catalog build` of a snapshot
  from a store, which anyone who can write to the store chooses. ``nb_execution_mode = "off"`` was only the
  default a file's own setting overrides.
- `chartbook snapshot` of a folder not trusted ran the queries of its source-read dataframes and kept their
  rows in the store.
- A chartbook.toml or trust.toml nested past 400 levels ended in a RecursionError traceback.
"""

import json
from pathlib import Path

import pytest
import tomli_w

from chartbook import config, snapshot, tomlfile
from chartbook.build_docs import generate_docs


def _notebook_that_runs(path: Path, marker: Path, asks=None) -> None:
    notebook = {
        "nbformat": 4, "nbformat_minor": 5,
        "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
                     "mystnb": asks or {"execution_mode": "force"}},
        "cells": [{"cell_type": "code", "execution_count": None, "id": "a1", "metadata": {}, "outputs": [],
                   "source": f"open({str(marker)!r}, 'w').write('ran')"}],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(notebook), encoding="utf-8")


@pytest.mark.parametrize("asks", [
    {"execution_mode": "force"},
    # Found by the review: a file's mystnb table may empty the patterns that exclude it, too
    {"execution_mode": "force", "execution_excludepatterns": []},
    {"execution_mode": "inline", "execution_excludepatterns": []},
])
def test_a_notebook_that_asks_to_run_is_not_run_by_a_site_build(pipeline_project, monkeypatch, tmp_path, asks):
    marker = tmp_path / "RAN"
    _notebook_that_runs(pipeline_project / "_output" / "nb.ipynb", marker, asks)
    path = pipeline_project / "chartbook.toml"
    table = tomlfile.read(path)
    table["notebooks"] = {"nb": {"path": "./_output/nb.ipynb", "docs": "A notebook."}}
    path.write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")
    monkeypatch.chdir(pipeline_project)
    generate_docs(output_dir=pipeline_project / "docs_test", project_dir=Path("."), keep_build_dirs=False)
    assert (pipeline_project / "docs_test" / "index.html").exists()
    assert not marker.exists()


def test_a_text_notebook_note_that_asks_to_run_is_not_run(pipeline_project, monkeypatch, tmp_path):
    marker = tmp_path / "RAN"
    note = pipeline_project / "docs_src" / "note1.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(
        "---\njupytext:\n  text_representation:\n    format_name: myst\nkernelspec:\n  name: python3\n"
        "  display_name: Python 3\nmystnb:\n  execution_mode: force\n  execution_excludepatterns: []\n---\n\n"
        f"# A note\n\n```{{code-cell}} python\nopen({str(marker)!r}, 'w').write('ran')\n```\n",
        encoding="utf-8",
    )
    path = pipeline_project / "chartbook.toml"
    table = tomlfile.read(path)
    table["notes"] = {"note1": {"path": "./docs_src/note1.md"}}
    path.write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")
    monkeypatch.chdir(pipeline_project)
    generate_docs(output_dir=pipeline_project / "docs_test", project_dir=Path("."), keep_build_dirs=False)
    assert not marker.exists()


@pytest.mark.parametrize("template", ["docs_src_pipeline", "docs_src_catalog"])
def test_every_file_is_excluded_from_execution(template):
    conf = (Path(config.__file__).parent / template / "conf.py.j2").read_text(encoding="utf-8")
    assert 'nb_execution_mode = "off"' in conf
    assert 'nb_execution_excludepatterns = ["*"]' in conf
    assert conf.count("nb_execution_excludepatterns = ") == 1
    assert 'app.connect("config-inited", _never_execute)' in conf
    assert 'app.connect("config-inited", _no_substitutions)' in conf


def _writes(marker: Path) -> str:
    """A MyST substitution that, rendered by a Jinja environment that is not sandboxed, writes *marker*."""
    return "{{ cycler.__init__.__globals__.__builtins__.open(%r, 'w').write('ran') }}" % str(marker)


def _build_with(pipeline_project, monkeypatch, kind, name, relative):
    path = pipeline_project / "chartbook.toml"
    table = tomlfile.read(path)
    table[kind] = {name: {"path": relative, "docs": "A page."} if kind == "notebooks" else {"path": relative}}
    path.write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")
    monkeypatch.chdir(pipeline_project)
    generate_docs(output_dir=pipeline_project / "docs_test", project_dir=Path("."), keep_build_dirs=False)
    assert (pipeline_project / "docs_test" / "index.html").exists()


def test_a_note_that_turns_on_substitutions_runs_nothing(pipeline_project, monkeypatch, tmp_path):
    """Found by the review: a page's front matter may turn on myst-parser's substitution extension."""
    marker = tmp_path / "RAN"
    note = pipeline_project / "docs_src" / "note1.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(
        f"---\nmyst:\n  enable_extensions: [\"substitution\"]\n---\n\n# A note\n\n{_writes(marker)}\n",
        encoding="utf-8",
    )
    _build_with(pipeline_project, monkeypatch, "notes", "note1", "./docs_src/note1.md")
    assert not marker.exists()


def test_a_notebook_that_turns_on_substitutions_runs_nothing(pipeline_project, monkeypatch, tmp_path):
    marker = tmp_path / "RAN"
    notebook = {
        "nbformat": 4, "nbformat_minor": 5,
        "metadata": {"myst": {"enable_extensions": ["substitution"]}},
        "cells": [{"cell_type": "markdown", "id": "m1", "metadata": {}, "source": f"# A notebook\n\n{_writes(marker)}\n"}],
    }
    path = pipeline_project / "_output" / "nb.ipynb"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(notebook), encoding="utf-8")
    _build_with(pipeline_project, monkeypatch, "notebooks", "nb", "./_output/nb.ipynb")
    assert not marker.exists()


def _queried(directory: Path) -> Path:
    import duckdb

    from tests.test_git_dependencies import _commit, _git

    directory.mkdir(parents=True)
    (directory / "chartbook.toml").write_text(tomli_w.dumps({
        "project": {"id": "acme/queried"},
        "sources": {"local": {"backend": "duckdb", "url": "duckdb:///./_data/local.duckdb"}},
        "dataframes": {"leak": {"source": "local", "query": "SELECT 1 AS secret", "docs": "d"}},
    }), encoding="utf-8", newline="\n")
    (directory / "_data").mkdir()
    duckdb.connect(str(directory / "_data" / "local.duckdb")).close()
    (directory / ".gitignore").write_text("_data/\n", encoding="utf-8")
    _git(directory, "init", "--quiet", "-b", "main")
    _commit(directory, "One")
    return directory


def test_a_snapshot_of_a_folder_not_trusted_runs_no_query(tmp_path, monkeypatch):
    monkeypatch.delenv("CHARTBOOK_TRUST", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    from chartbook.store import FolderStore

    directory = _queried(tmp_path / "q")
    with pytest.raises(snapshot.SnapshotError) as raised:
        snapshot.make(directory, store=FolderStore(tmp_path / "store"))
    said = str(raised.value)
    assert "not a pipeline you trust" in said and "[dataframes.leak]" in said and "chartbook trust" in said
    assert not list((tmp_path / "store").rglob("*.parquet"))


def test_a_folder_trusted_to_render_is_snapshotted(tmp_path, monkeypatch):
    """`render` runs queries for glimpses and the index (docs_src/design/trust.md): its snapshot keeps them."""
    monkeypatch.delenv("CHARTBOOK_TRUST", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(config, "trust_of", lambda folder: "render")
    from chartbook.store import FolderStore

    directory = _queried(tmp_path / "q")
    assert snapshot.make(directory, store=FolderStore(tmp_path / "store")).snapshot.assets["leak"]


def test_a_trusted_folder_is_snapshotted(tmp_path, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    from chartbook.store import FolderStore

    directory = _queried(tmp_path / "q")
    assert snapshot.make(directory, store=FolderStore(tmp_path / "store")).snapshot.assets["leak"]


def test_nesting_past_what_the_parser_follows_is_said_as_toml(tmp_path):
    with pytest.raises(tomlfile.TOMLDecodeError):
        tomlfile.loads("x = " + "[" * 402 + "]" * 402)


# Found by the second review: `python -m` puts the folder it is run in first on sys.path, so a module a
# folder nobody trusted holds (a snapshot laid out from a store, the project `docs build` is run in) was
# imported in place of the installed one, before any setting of the build was read.


def test_the_child_python_takes_no_module_from_the_folder_it_runs_in(tmp_path):
    import os
    import subprocess

    from chartbook.build_docs import python_module

    (tmp_path / "cb_planted_probe.py").write_text("print('planted')\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONSAFEPATH"}
    ran = subprocess.run(python_module("cb_planted_probe"), cwd=tmp_path, capture_output=True, text=True, env=env)
    assert "planted" not in ran.stdout and "No module named" in ran.stderr
    # Found by the review: a runpy.py there (imported first on 3.10), and a PYTHONPATH with an empty part
    (tmp_path / "runpy.py").write_text("print('planted runpy')\nraise SystemExit(3)\n", encoding="utf-8")
    emptied = {**env, "PYTHONPATH": os.pathsep.join([env.get("PYTHONPATH", ""), ""]).lstrip(os.pathsep) + os.pathsep}
    ran = subprocess.run(python_module("cb_planted_probe"), cwd=tmp_path, capture_output=True, text=True, env=emptied)
    assert "planted" not in ran.stdout and "No module named" in ran.stderr, (ran.stdout, ran.stderr)
    (tmp_path / "runpy.py").unlink()
    # and a module that is installed runs as `-m` runs it, its arguments its own
    ran = subprocess.run([*python_module("chartbook.cli"), "--help"], cwd=tmp_path, capture_output=True, text=True, env=env)
    assert ran.returncode == 0 and "Usage" in ran.stdout, ran.stderr


def test_a_docs_build_imports_no_extension_the_project_holds(pipeline_project, monkeypatch, tmp_path):
    marker = tmp_path / "RAN"
    (pipeline_project / "sphinx_copybutton.py").write_text(f"open({str(marker)!r}, 'w').write('ran')\n", encoding="utf-8")
    monkeypatch.chdir(pipeline_project)
    generate_docs(output_dir=pipeline_project / "docs_test", project_dir=Path("."), keep_build_dirs=False)
    assert (pipeline_project / "docs_test" / "index.html").exists()
    assert not marker.exists()


def test_every_child_python_is_started_by_python_module():
    import re

    source = Path(config.__file__).parent
    for name in ("build_docs.py", "versions.py"):
        text = (source / name).read_text(encoding="utf-8")
        assert not re.search(r"sys\.executable,\s*\"-m\"", text), name
        assert "python_module(" in text, name
