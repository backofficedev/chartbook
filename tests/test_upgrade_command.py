"""`chartbook upgrade`: a manifest of an older ChartBook, rewritten in 0.7.0's grammar, comments and all.

The shapes are those a dry run over real pipelines found (2026-12-12): a
chart's `dataframe =` (most of it), a notebook's `publishable = true`,
notebooks with neither key, one notebook's `docs`, and format v1 files.
The manifests here are small and made up, of the same shapes.
"""

import json
import os
import re

import pytest
from click.testing import CliRunner

from chartbook import upgrade
from chartbook.cli import main
from chartbook.identity import VERSION_FILE
from chartbook.manifest import V1FormatError, load_manifest

#: A 0.6 pipeline as the dry run found most: charts on `dataframe =`, a notebook with `publishable = true`
SIXTH = """\
# Treasury yields, fitted
[project]
id = "acme/rates"
name = "Rates"

[notebooks.summary]
description = "Summary of the fit"
path = "_output/summary.ipynb"
publishable = true

[dataframes.yields]
description = "Fitted yields"
path = "_data/yields.parquet"

# The charts
[charts.curve]
description = "The curve"
dataframe = "yields"  # the fitted curve
path = "_output/curve.html"
tags = ["Rates"]
"""


def _folder(tmp_path, text, name="p", file="chartbook.toml", newline="\n"):
    folder = tmp_path / name
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / file, "w", encoding="utf-8", newline=newline) as handle:
        handle.write(text)
    return folder


def _run(*args):
    return CliRunner().invoke(main, ["upgrade", *args], prog_name="chartbook")


def _text(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


@pytest.fixture
def here(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


# --- each conversion ---------------------------------------------------------------


class TestConversions:
    def test_a_charts_dataframe_becomes_depends_on_in_its_place_with_its_comment(self, here):
        folder = _folder(here, SIXTH)
        result = _run("--write", "--project-dir", str(folder))
        assert result.exit_code == 0, result.output
        text = _text(folder / "chartbook.toml")
        assert 'depends_on = ["dataframe/yields"]  # the fitted curve\npath = "_output/curve.html"' in text
        assert "publishable" not in text
        assert text.startswith("# Treasury yields, fitted\n") and "# The charts\n[charts.curve]" in text
        manifest = load_manifest(folder)
        assert [r.explicit_str() for r in manifest["charts"]["curve"]["_depends_on"]] == ["dataframe/yields"]

    def test_trained_on_and_inputs_become_depends_on(self, here):
        folder = _folder(here, """\
[project]
id = "acme/rates"

[dataframes.raw]
path = "_data/raw.parquet"

[dataframes.yields]
path = "_data/yields.parquet"
inputs = ["raw"]

[models.m]
path = "_models/m.pkl"
trained_on = ["yields", "raw"]
""")
        assert _run("--write", "--project-dir", str(folder)).exit_code == 0
        text = _text(folder / "chartbook.toml")
        assert 'inputs' not in text and 'trained_on' not in text
        assert 'depends_on = ["dataframe/raw"]' in text
        assert 'depends_on = ["dataframe/yields", "dataframe/raw"]' in text
        load_manifest(folder)

    def test_derived_from_takes_each_names_declared_kind(self, here):
        folder = _folder(here, """\
[project]
id = "acme/rates"

[dataframes.yields]
path = "_data/yields.parquet"

[charts.c1]
path = "_output/c1.html"
depends_on = ["dataframe/yields"]

[claims.rise]
body = "Rates rose."
derived_from = ["yields", "c1", "chart/c1"]
data = { value = 1 }
""")
        result = _run("--write", "--project-dir", str(folder))
        assert result.exit_code == 0, result.output
        assert 'depends_on = ["dataframe/yields", "chart/c1"]' in _text(folder / "chartbook.toml")
        load_manifest(folder)

    @pytest.mark.parametrize(("declared", "why"), [
        ("", "'c1' is not declared in this manifest"),
        ('[charts.c1]\npath = "_output/c1.html"\n\n[notes.c1]\npath = "c1.md"\n', "'c1' is declared as chart and note"),
    ])
    def test_a_name_of_no_kind_or_of_two_is_left_for_the_user_never_guessed(self, here, declared, why):
        folder = _folder(here, f"""\
[project]
id = "acme/rates"

{declared}
[claims.rise]
body = "Rates rose."
derived_from = ["c1"]
""")
        result = _run("--write", "--project-dir", str(folder))
        assert result.exit_code == 1
        assert 'depends_on = ["c1"]' in _text(folder / "chartbook.toml")
        assert f"[claims.rise]: depends_on has 'c1' with no kind ({why}): write its kind before it" in result.output

    def test_project_claims_becomes_includes_and_the_included_files_are_upgraded(self, here):
        folder = _folder(here, """\
[project]
id = "acme/rates"
claims = ["claims/*.toml"]  # the claims

[dataframes.yields]
path = "_data/yields.parquet"
""")
        (folder / "claims").mkdir()
        _folder(folder, """\
# The claims of the paper
[claims.rise]
body = "Rates rose by {value}."
derived_from = ["yields"]

[claims.rise.values]  # as computed
value = 1
""", name="claims", file="main.toml")
        result = _run("--project-dir", str(folder))
        assert result.exit_code == 1
        assert f"--- {os.path.join('p', 'claims', 'main.toml')}" in result.output
        assert _run("--write", "--project-dir", str(folder)).exit_code == 0
        assert 'includes = ["claims/*.toml"]  # the claims' in _text(folder / "chartbook.toml")
        claims = _text(folder / "claims" / "main.toml")
        assert claims.startswith("# The claims of the paper\n")
        assert 'depends_on = ["dataframe/yields"]\n\n[claims.rise.data]  # as computed\nvalue = 1' in claims
        manifest = load_manifest(folder)
        assert manifest["claims"]["rise"]["data"] == {"value": 1}

    def test_includes_already_there_takes_the_claims_patterns_too(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\nincludes = ["a/*.toml"]\nclaims = ["a/*.toml", "b/*.toml"]\n')
        assert _run("--write", "--project-dir", str(folder)).exit_code == 0
        assert _text(folder / "chartbook.toml") == '[project]\nid = "acme/rates"\nincludes = ["a/*.toml", "b/*.toml"]\n'

    def test_an_inline_values_becomes_data(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\n\n[claims.rise]\nbody = "x {v}"\nvalues = { v = 2 }\n')
        assert _run("--write", "--project-dir", str(folder)).exit_code == 0
        assert 'data = { v = 2 }' in _text(folder / "chartbook.toml")
        assert load_manifest(folder)["claims"]["rise"]["data"] == {"v": 2}

    def test_mode_claims_becomes_results(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\n\n[dependencies."acme/up"]\npath = "../up"\nmode = "claims"\n')
        assert _run("--write", "--project-dir", str(folder)).exit_code == 0
        assert 'mode = "results"' in _text(folder / "chartbook.toml")

    def test_a_notebooks_docs_is_left_as_a_comment_to_move(self, here):
        folder = _folder(here, """\
[project]
id = "acme/rates"

[notebooks.tour]
docs = "A walk through the data."
description = "Tour"
path = "_output/tour.ipynb"
publish = false
""")
        result = _run("--write", "--project-dir", str(folder))
        assert result.exit_code == 1  # something is left to do
        text = _text(folder / "chartbook.toml")
        assert '[notebooks.tour]\n# [0.7.0] docs = "A walk through the data."  <- removed: a notebook is its own write-up; move this text into it\ndescription' in text
        assert "[notebooks.tour]: 'docs' is left as a comment: move its text into the notebook" in result.output
        load_manifest(folder)

    def test_provenance_path_is_left_as_a_comment(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\n\n[files.f]\npath = "f.txt"\nprovenance_path = "p.toml"\n')
        assert _run("--write", "--project-dir", str(folder)).exit_code == 0
        assert '# [0.7.0] provenance_path = "p.toml"  <- removed' in _text(folder / "chartbook.toml")
        load_manifest(folder)

    @pytest.mark.parametrize(("written", "becomes"), [("publishable = true\n", "publish = true\n"), ("publishable = false\n", "publish = false\n")])
    def test_publishable(self, here, written, becomes):
        folder = _folder(here, f'[project]\nid = "acme/rates"\n\n[notebooks.nb]\npath = "nb.ipynb"\n{written}')
        assert _run("--write", "--project-dir", str(folder)).exit_code == 0
        assert _text(folder / "chartbook.toml") == f'[project]\nid = "acme/rates"\n\n[notebooks.nb]\npath = "nb.ipynb"\n{becomes}'

    def test_a_claims_table_path_is_said_with_the_fix_the_refusal_gives(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\n\n[claims.t]\nbody = "[a](#r/c)"\ntable_path = "t.csv"\nkey_col = "k"\n')
        before = _text(folder / "chartbook.toml")
        result = _run("--project-dir", str(folder))
        assert result.exit_code == 1
        assert "Nothing to change" not in result.output
        fix = (
            "'table_path' is no longer supported on [claims.*] in ChartBook 0.7.0. Declare keyed CSV tables as first-class "
            "[tables.t] assets instead, and write the claim body's [x](#<row>/<column>) links as [x](cb:table/t#<row>/<column>)."
        )
        assert f"chartbook.toml: [claims.t]: {fix}" in result.output
        with pytest.raises(ValueError) as refused:
            load_manifest(folder)
        assert fix in str(refused.value)
        assert _text(folder / "chartbook.toml") == before


# --- the diff, writing, and the file as it was saved ------------------------------------


class TestDiffAndWrite:
    def test_the_diff_changes_nothing(self, here):
        folder = _folder(here, SIXTH)
        path = folder / "chartbook.toml"
        bytes_before, mtime = path.read_bytes(), path.stat().st_mtime_ns
        result = _run("--project-dir", "p")
        assert result.exit_code == 1
        assert result.output.startswith(f"--- {os.path.join('p', 'chartbook.toml')}\n+++ {os.path.join('p', 'chartbook.toml')}\n")
        assert '-dataframe = "yields"  # the fitted curve\n+depends_on = ["dataframe/yields"]  # the fitted curve\n' in result.output
        assert "-publishable = true\n" in result.output
        assert "Nothing was written. To make these changes:\n  chartbook upgrade --write --project-dir p\n" in result.output
        assert path.read_bytes() == bytes_before and path.stat().st_mtime_ns == mtime

    def test_write_twice_and_the_second_has_nothing_to_change(self, here):
        folder = _folder(here, SIXTH)
        assert _run("--write", "--project-dir", str(folder)).exit_code == 0
        written = (folder / "chartbook.toml").read_bytes()
        again = _run("--project-dir", str(folder))
        assert again.exit_code == 0
        assert again.output.startswith("Nothing to change:")
        assert _run("--write", "--project-dir", str(folder)).exit_code == 0
        assert (folder / "chartbook.toml").read_bytes() == written

    def test_crlf_lines_and_a_byte_order_mark_are_kept(self, here):
        folder = _folder(here, "﻿" + SIXTH.replace("\n", "\r\n"), newline="")
        assert _run("--write", "--project-dir", str(folder)).exit_code == 0
        data = (folder / "chartbook.toml").read_bytes()
        assert data.startswith(b"\xef\xbb\xbf# Treasury yields, fitted\r\n")
        assert b'depends_on = ["dataframe/yields"]  # the fitted curve\r\n' in data
        assert b"\n" not in data.replace(b"\r\n", b"")

    def test_a_folder_with_no_manifest_is_said(self, here):
        result = _run("--project-dir", str(here))
        assert result.exit_code == 1 and "No chartbook.toml in this folder." in result.output

    def test_both_notebook_flags_is_a_usage_error(self, here):
        _folder(here, SIXTH)
        result = _run("--private-notebooks", "--publish-notebooks", "--project-dir", "p")
        assert result.exit_code == 2 and "Choose one" in result.output


# --- notebooks with neither publish nor publishable -------------------------------------------


NOTEBOOKS = """\
[project]
id = "acme/rates"

[notebooks.solutions]
path = "_output/solutions.ipynb"

[notebooks.tour]
path = "_output/tour.ipynb"

[notebooks.public]
path = "_output/public.ipynb"
publish = true
"""


#: One old key besides: the file is being upgraded from 0.6
OLD_KEY = '\n[dataframes.d]\npath = "d.parquet"\n\n[charts.c]\npath = "c.html"\ndataframe = "d"\n'


class TestNotebookChoice:
    def test_the_diff_lists_them_and_says_to_choose(self, here):
        _folder(here, NOTEBOOKS + OLD_KEY)
        result = _run("--project-dir", "p")
        assert result.exit_code == 1
        assert f"2 notebooks have neither publish nor publishable: solutions, tour (in {os.path.join('p', 'chartbook.toml')})" in result.output
        assert "In ChartBook 0.6 a notebook with neither key was left out of `chartbook publish` but shown on sites and catalogs." in result.output
        assert "Choose: --private-notebooks (publish = false) or --publish-notebooks (publish = true)." in result.output
        assert "o make these changes (or with --publish-notebooks):\n  chartbook upgrade --write --private-notebooks --project-dir p\n" in result.output

    def test_write_refuses_until_a_choice_is_made_and_writes_nothing(self, here):
        folder = _folder(here, NOTEBOOKS + OLD_KEY)
        before = (folder / "chartbook.toml").read_bytes()
        result = _run("--write", "--project-dir", "p")
        assert result.exit_code == 1
        assert "solutions, tour" in result.output and "Nothing was written." in result.output
        assert (folder / "chartbook.toml").read_bytes() == before

    def test_private_notebooks_writes_publish_false_on_each(self, here):
        folder = _folder(here, NOTEBOOKS + OLD_KEY)
        assert _run("--write", "--private-notebooks", "--project-dir", "p").exit_code == 0
        text = _text(folder / "chartbook.toml")
        assert '[notebooks.solutions]\npath = "_output/solutions.ipynb"\npublish = false\n\n[notebooks.tour]\npath = "_output/tour.ipynb"\npublish = false\n' in text
        assert 'publish = true\n\n[dataframes.d]' in text
        manifest = load_manifest(folder)
        assert manifest["notebooks"]["solutions"]["publish"] is False
        assert _run("--project-dir", "p").output.startswith("Nothing to change:")

    def test_publish_notebooks_writes_publish_true_on_each_and_a_plain_run_then_has_nothing_to_ask(self, here):
        folder = _folder(here, NOTEBOOKS + OLD_KEY)
        result = _run("--write", "--publish-notebooks", "--project-dir", "p")
        assert result.exit_code == 0
        assert _text(folder / "chartbook.toml") == (
            NOTEBOOKS.replace('solutions.ipynb"\n', 'solutions.ipynb"\npublish = true\n').replace('tour.ipynb"\n', 'tour.ipynb"\npublish = true\n')
            + OLD_KEY.replace('dataframe = "d"', 'depends_on = ["dataframe/d"]')
        )
        for args in ((), ("--publish-notebooks",), ("--private-notebooks",)):
            again = _run(*args, "--project-dir", "p")
            assert again.exit_code == 0 and again.output.startswith("Nothing to change:"), (args, again.output)

    @pytest.mark.parametrize(("flag", "written"), [("--private-notebooks", "false"), ("--publish-notebooks", "true")])
    def test_a_manifest_already_in_the_new_grammar_is_asked_once(self, here, flag, written):
        """No old key and no requires_chartbook: asked, and after either flag settled."""
        folder = _folder(here, NOTEBOOKS)
        assert _run("--project-dir", "p").exit_code == 1
        assert _run("--write", flag, "--project-dir", "p").exit_code == 0
        assert _text(folder / "chartbook.toml").count(f"publish = {written}") == 2 + (written == "true")
        again = _run("--project-dir", "p")
        assert again.exit_code == 0 and again.output.startswith("Nothing to change:")

    def test_a_file_with_nothing_else_to_change_is_asked_of_too(self, here):
        folder = _folder(here, NOTEBOOKS)
        result = _run("--project-dir", "p")
        assert result.exit_code == 1
        assert "2 notebooks have neither publish nor publishable: solutions, tour" in result.output
        assert "To make the choice (or with --publish-notebooks):\n  chartbook upgrade --write --private-notebooks --project-dir p\n" in result.output
        refused = _run("--write", "--project-dir", "p")
        assert refused.exit_code == 1 and "Nothing was written." in refused.output
        assert _text(folder / "chartbook.toml") == NOTEBOOKS
        assert _run("--write", "--private-notebooks", "--project-dir", "p").exit_code == 0
        assert _text(folder / "chartbook.toml").count("publish = false") == 2
        again = _run("--project-dir", "p")
        assert again.exit_code == 0 and again.output.startswith("Nothing to change:")

    def test_publishable_true_is_written_publish_true_and_no_later_run_makes_it_private(self, here):
        """Found on the dry-run copies: had `publishable = true` been removed, a second run would take the notebook for one with neither key."""
        folder = _folder(here, SIXTH + '\n[notebooks.solutions]\npath = "_output/solutions.ipynb"\n')
        assert _run("--write", "--private-notebooks", "--project-dir", "p").exit_code == 0
        written = _text(folder / "chartbook.toml")
        assert '[notebooks.summary]\ndescription = "Summary of the fit"\npath = "_output/summary.ipynb"\npublish = true\n' in written
        assert written.count("publish = false") == 1
        for args in ((), ("--private-notebooks",), ("--publish-notebooks",)):
            again = _run(*args, "--project-dir", "p")
            assert again.exit_code == 0 and again.output.startswith("Nothing to change:"), (args, again.output)
        assert _text(folder / "chartbook.toml") == written

    def test_a_manifest_that_requires_0_7_is_not_asked_of(self, here):
        _folder(here, NOTEBOOKS.replace('id = "acme/rates"', 'id = "acme/rates"\nrequires_chartbook = ">=0.7.0"') + OLD_KEY)
        result = _run("--project-dir", "p")
        assert result.exit_code == 1
        assert "neither publish nor publishable" not in result.output


# --- format v1, in one go --------------------------------------------------------------


V1 = """\
# An old pipeline
[config]
type = "pipeline"

[site]
title = "Rates"
author = "A. Person"
copyright = "2023"

[pipeline]
id = "RT"
pipeline_name = "Rates"
pipeline_description = "Treasury rates"
lead_pipeline_developer = "A. Person"
contributors = ["A. Person"]
git_repo_URL = "https://example.org/acme/rates"
README_file_path = "./README.md"
build_commands = "doit"
os_compatibility = "Windows/Linux"

# The data
[dataframes.yields]
dataframe_name = "Yields"
short_description_df = "Fitted yields"  # monthly
path_to_parquet_data = "./_data/yields.parquet"
data_license = ""

[charts.curve]
chart_name = "Curve"
dataframe_id = "yields"
path_to_html_chart = "./_output/curve.html"

[notebooks.tour]
notebook_name = "Tour"
notebook_path = "./_output/tour.ipynb"
is_publishable = true
"""


class TestV1:
    def test_v1_is_refused_with_the_command(self, here):
        folder = _folder(here, V1)
        with pytest.raises(V1FormatError) as refused:
            load_manifest(folder)
        said = str(refused.value)
        assert "To see the changes for the whole file: `chartbook upgrade --project-dir p`" in said
        assert "migrate_toml_v2" not in said

    def test_v1_to_0_7_0_in_one_go_keeping_comments(self, here):
        folder = _folder(here, V1)
        result = _run("--write", "--project-dir", str(folder))
        # v1's id, a short code, is the one thing it leaves out, and says so: an ID comes from the folder now
        assert result.exit_code == 1 and result.output.count("was dropped") == 1 and "[pipeline] id 'RT' was dropped" in result.output, result.output
        text = _text(folder / "chartbook.toml")
        assert text.startswith("# An old pipeline\n[project]\n")
        assert "[config]" not in text and "[pipeline]" not in text and "[site]" not in text
        assert 'description = "Fitted yields"  # monthly' in text
        assert "# The data\n" in text
        assert 'depends_on = ["dataframe/yields"]' in text
        assert "license" not in text and "publishable" not in text
        manifest = load_manifest(folder)
        assert manifest["project"]["name"] == "Rates"
        assert manifest["project"]["os_compatibility"] == ["Windows", "Linux"]
        assert manifest["dataframes"]["yields"]["name"] == "Yields"
        assert manifest["charts"]["curve"]["path"].endswith("curve.html")
        assert _run("--project-dir", str(folder)).exit_code == 0

    def test_a_v1_catalog_gets_project_type_catalog_and_its_pipelines_paths(self, here):
        folder = _folder(here, """\
# The book
[config]
type = "catalog"

[site]
title = "Book"

[pipelines.EX]
path_to_pipeline = "../ex"
""")
        assert _run("--write", "--project-dir", str(folder)).exit_code == 0
        assert _text(folder / "chartbook.toml") == '# The book\n[project]\ntype = "catalog"\nname = "Book"\n\n[pipelines.EX]\npath = "../ex"\n'

    def test_a_section_v1_never_had_is_kept_and_said(self, here):
        """Found on the dry-run copies: a v1 file with a [tables] of its own keys. The old script dropped such a section without a word."""
        folder = _folder(here, V1 + '\n[tables.t1]\ntable_name = "Table 1"\npath_to_output_table = "t1.html"\n')
        result = _run("--write", "--project-dir", str(folder))
        assert result.exit_code == 1
        assert 'table_name = "Table 1"' in _text(folder / "chartbook.toml")
        assert "[tables] is not a section of format v1: it is kept as it was" in result.output


# --- the refusals name it, and the fixed derived_from ----------------------------------------


class TestRefusals:
    @pytest.mark.parametrize("text", [
        '[project]\nid = "acme/rates"\n\n[dataframes.d]\npath = "d.parquet"\n\n[charts.c]\npath = "c.html"\ndataframe = "d"\n',
        '[project]\nid = "acme/rates"\n\n[notebooks.n]\npath = "n.ipynb"\npublishable = true\n',
        '[project]\nid = "acme/rates"\nclaims = ["claims/*.toml"]\n',
        '[project]\nid = "acme/rates"\n\n[dependencies."acme/up"]\npath = "../up"\nmode = "claims"\n',
    ])
    def test_each_refusal_of_an_old_key_names_the_command(self, here, text):
        folder = _folder(here, text)
        with pytest.raises(ValueError) as refused:
            load_manifest(folder)
        said = str(refused.value)
        # From another folder: --project-dir, as the folder is from here
        assert said.endswith("To see the changes for the whole file: `chartbook upgrade --project-dir p`")

    def test_in_the_projects_own_folder_the_refusal_names_no_folder(self, here, monkeypatch):
        folder = _folder(here, '[project]\nid = "acme/rates"\n\n[notebooks.n]\npath = "n.ipynb"\npublishable = true\n')
        monkeypatch.chdir(folder)
        with pytest.raises(ValueError) as refused:
            load_manifest(folder)
        assert str(refused.value).endswith(
            "To see the changes for the whole file: `chartbook upgrade`"
        )

    def test_outside_the_current_folder_the_folder_is_named_whole(self, tmp_path, monkeypatch):
        from chartbook.missing import _quoted

        folder = _folder(tmp_path, '[project]\nid = "acme/rates"\n\n[notebooks.n]\npath = "n.ipynb"\npublishable = true\n', name="far")
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)
        with pytest.raises(ValueError) as refused:
            load_manifest(folder)
        assert f"`chartbook upgrade --project-dir {_quoted(str(folder))}`" in str(refused.value)

    def test_the_refusal_still_shows_the_line_to_write(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\n\n[dataframes.d]\npath = "d.parquet"\n\n[charts.c]\npath = "c.html"\ndataframe = "d"\n')
        with pytest.raises(ValueError, match=re.escape('write: depends_on = ["dataframe/d"]')):
            load_manifest(folder)

    def test_derived_from_is_said_with_each_names_own_kind(self, here):
        """Found by the dry run: `c1`, a chart, was said as `dataframe/c1`, which then failed as no dataframe."""
        folder = _folder(here, """\
[project]
id = "acme/rates"

[dataframes.yields]
path = "_data/yields.parquet"

[charts.c1]
path = "_output/c1.html"

[claims.rise]
body = "Rates rose."
derived_from = ["yields", "c1", "gone"]
""")
        with pytest.raises(ValueError) as refused:
            load_manifest(folder)
        said = str(refused.value)
        assert 'write: depends_on = ["dataframe/yields", "chart/c1", "gone"]' in said
        assert "write the kind before 'gone' ('gone' is not declared in this manifest)" in said
        assert "dataframe/c1" not in said

    def test_a_stored_0_6_version_reads_derived_from_by_the_declared_kind(self, here):
        folder = _folder(here, """\
[project]
id = "acme/rates"

[dataframes.yields]
path = "_data/yields.parquet"

[charts.c1]
path = "_output/c1.html"

[claims.rise]
body = "Rates rose."
derived_from = ["yields", "c1"]
""")
        (folder / VERSION_FILE).write_text(json.dumps({"pipeline": "acme/rates", "commit": "0" * 40}), encoding="utf-8", newline="\n")
        manifest = load_manifest(folder)
        assert manifest["claims"]["rise"]["depends_on"] == ["dataframe/yields", "chart/c1"]


# --- not on the first screen ------------------------------------------------------------


def test_upgrade_is_not_among_the_commands_to_start_with():
    from chartbook.cli import TO_KNOW

    assert all("upgrade" not in words for words, _ in TO_KNOW)
    output = CliRunner().invoke(main, ["--help"], prog_name="chartbook").output
    start = output.split("Start with these:")[1].split("More:")[0]
    assert "upgrade" not in start
    assert re.search(r"^  upgrade\b", output.split("More:")[1], re.M)


def test_the_plan_is_what_the_command_writes(tmp_path):
    folder = _folder(tmp_path, SIXTH)
    plan = upgrade.plan(folder)
    assert [f.path.name for f in plan.changed] == ["chartbook.toml"] and not plan.keyless and not plan.by_hand
    upgrade.write(plan)
    assert _text(folder / "chartbook.toml") == plan.files[0].after


# --- found in the eleventh review --------------------------------------------------------


@pytest.mark.skipif(os.name == "nt", reason="a read-only file is written over on Windows by os.replace's rules of its own")
class TestWritingIsAllOrNothing:
    def test_a_read_only_included_file_stops_it_before_anything_is_written(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\nincludes = ["b.toml"]\n\n[charts.c]\npath = "c.html"\ndataframe = "d"\n')
        (folder / "b.toml").write_text('[dataframes.d]\npath = "d.parquet"\n\n[charts.e]\npath = "e.html"\ndataframe = "d"\n', encoding="utf-8", newline="\n")
        (folder / "b.toml").chmod(0o444)
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        try:
            result = _run("--write", "--project-dir", "p")
        finally:
            (folder / "b.toml").chmod(0o644)
        assert result.exit_code == 1
        assert f"Nothing was written. {os.path.join('p', 'b.toml')} cannot be written (it is read-only)." in result.output
        assert "Traceback" not in result.output
        assert {p.name: p.read_bytes() for p in folder.iterdir()} == before

    def test_a_file_keeps_its_mode(self, here):
        folder = _folder(here, SIXTH)
        (folder / "chartbook.toml").chmod(0o640)
        assert _run("--write", "--project-dir", "p").exit_code == 0
        assert (folder / "chartbook.toml").stat().st_mode & 0o777 == 0o640
        assert sorted(p.name for p in folder.iterdir()) == ["chartbook.toml"]

    def test_a_linked_chartbook_toml_is_not_written_through_to_another_folder(self, here):
        outer = _folder(here, SIXTH, name="outer", file="real.toml")
        (here / "p").mkdir()
        (here / "p" / "chartbook.toml").symlink_to(outer / "real.toml")
        result = _run("--write", "--project-dir", "p")
        assert result.exit_code == 1
        assert "is outside the project's folder" in result.output and "Nothing was written." in result.output
        assert _text(outer / "real.toml") == SIXTH


class TestNothingSilent:
    def test_an_entry_written_with_dotted_keys_is_upgraded_in_place(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\n\n[dataframes.prices]\npath = "p.parquet"\n\n'
                                '[charts]\nc.path = "c.html"\nc.dataframe = "prices"  # cm\n')
        assert _run("--write", "--project-dir", "p").exit_code == 0
        assert 'c.path = "c.html"\nc.depends_on = ["dataframe/prices"]  # cm\n' in _text(folder / "chartbook.toml")
        assert load_manifest(folder)["charts"]["c"]["depends_on"] == ["dataframe/prices"]

    def test_a_notebook_written_with_dotted_keys_is_asked_of(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\n\n[notebooks]\nn.path = "n.ipynb"\nm.path = "m.ipynb"\nm.publishable = true\n')
        result = _run("--project-dir", "p")
        assert result.exit_code == 1 and "1 notebook has neither publish nor publishable: n" in result.output
        assert _run("--write", "--private-notebooks", "--project-dir", "p").exit_code == 0
        assert _text(folder / "chartbook.toml").endswith('n.path = "n.ipynb"\nn.publish = false\nm.path = "m.ipynb"\nm.publish = true\n')
        manifest = load_manifest(folder)
        assert manifest["notebooks"]["n"]["publish"] is False and manifest["notebooks"]["m"]["publish"] is True

    @pytest.mark.parametrize("value", ['"false"', '"true"', "1"])
    def test_a_publishable_that_is_not_true_or_false_is_left_by_hand(self, here, value):
        folder = _folder(here, f'[project]\nid = "acme/rates"\n\n[notebooks.n]\npath = "n.ipynb"\npublishable = {value}\n')
        result = _run("--write", "--project-dir", "p")
        assert result.exit_code == 1
        assert f"[notebooks.n]: publishable = {value} is not true or false: write publish = true or publish = false in its place" in result.output
        assert "publish = true" not in _text(folder / "chartbook.toml")

    def test_comments_in_a_list_of_references_are_kept(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\n\n[dataframes.a]\npath = "a.parquet"\n\n[dataframes.b]\npath = "b.parquet"\n\n'
                                '[models.m]\npath = "m.pkl"\ntrained_on = [\n  "a",  # the first\n  # between\n  "b",  # the second\n]\n')
        assert _run("--write", "--project-dir", "p").exit_code == 0
        assert ('depends_on = [\n  "dataframe/a",  # the first\n  # between\n  "dataframe/b",  # the second\n]\n'
                in _text(folder / "chartbook.toml"))

    def test_comments_in_a_depends_on_an_old_key_is_merged_into_are_kept(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\n\n[dataframes.a]\npath = "a.parquet"\n\n[dataframes.b]\npath = "b.parquet"\n\n'
                                '[charts.c]\npath = "c.html"\ndepends_on = [\n  "dataframe/a",  # keep me\n]\ndataframe = "b"\n')
        assert _run("--write", "--project-dir", "p").exit_code == 0
        text = _text(folder / "chartbook.toml")
        assert '"dataframe/a",  # keep me\n' in text and '"dataframe/b"' in text and "dataframe = " not in text
        assert load_manifest(folder)["charts"]["c"]["depends_on"] == ["dataframe/a", "dataframe/b"]

    def test_comments_that_cannot_be_kept_are_said(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\n\n[dataframes.a]\npath = "a.parquet"\n\n[charts.b]\npath = "b.html"\n\n'
                                '[models.m]\npath = "m.pkl"\ntrained_on = ["a"]\nderived_from = [\n  "b",  # the chart\n]\n')
        result = _run("--project-dir", "p")
        assert "[models.m]: 'derived_from' was merged into depends_on, and the comments in its list were not kept" in result.output
        assert '+depends_on = ["dataframe/a", "chart/b"]' in result.output

    def test_project_claims_as_one_file_is_merged_into_includes_and_its_file_upgraded(self, here):
        folder = _folder(here, '[project]\nid = "acme/rates"\nincludes = ["a.toml"]\nclaims = "b.toml"\n')
        (folder / "a.toml").write_text('[dataframes.d]\npath = "d.parquet"\n', encoding="utf-8", newline="\n")
        (folder / "b.toml").write_text('[claims.k]\nbody = "k"\nvalues = { v = 1 }\n', encoding="utf-8", newline="\n")
        assert _run("--write", "--project-dir", "p").exit_code == 0
        assert 'includes = ["a.toml", "b.toml"]\n' in _text(folder / "chartbook.toml")
        assert "claims" not in _text(folder / "chartbook.toml")
        assert "data = { v = 1 }" in _text(folder / "b.toml")
        assert load_manifest(folder)["claims"]["k"]["data"] == {"v": 1}

    def test_an_old_catalog_names_catalog_migrate_as_the_next_step(self, here):
        _folder(here, '[config]\ntype = "catalog"\n\n[site]\ntitle = "Catalog"\n\n[pipelines.a]\npath_to_pipeline = "../a"\n')
        result = _run("--write", "--project-dir", "p")
        assert result.exit_code == 0, result.output
        assert f"{os.path.join('p', 'chartbook.toml')} is an old catalog: chartbook catalog migrate --catalog p makes it a catalog.toml." in result.output
        assert "run --check" not in result.output
        again = _run("--project-dir", "p")
        assert again.exit_code == 1 and "chartbook catalog migrate --catalog p" in again.output and "Nothing to change" not in again.output
