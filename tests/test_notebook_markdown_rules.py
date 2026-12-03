"""A notebook whose Markdown outputs start or end with a horizontal rule builds with Sphinx.

Found 2026-12-02 in the maintainer's catalog: a snapshot of
``finm-33200/explaining_markets_data`` had a notebook that displayed
``Markdown("---\\n...\\n---")`` in outputs side by side. docutils moves a rule at
the edge of what holds it, and myst-nb, whose output held it, stopped the
whole Sphinx build (``KeyError: 'mime_type'``): the snapshot had no site,
and its pipeline's page in the catalog no "Full site". The build now writes
such a rule as ``<hr>`` in the copy it renders (``sitefiles.edge_rules_as_html``).
"""

import json
from pathlib import Path

import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.sitefiles import edge_rules_as_html


def _markdown(text):
    return {"output_type": "display_data", "metadata": {}, "data": {"text/markdown": text, "text/plain": ["<IPython.core.display.Markdown object>"]}}


def _notebook(*outputs):
    return {
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": ["# Generated items\n"]},
            {"cell_type": "code", "execution_count": 1, "metadata": {}, "source": ["show()"], "outputs": list(outputs)},
        ],
        "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}},
        "nbformat": 4,
        "nbformat_minor": 5,
    }


class TestTheRules:
    def _md(self, text):
        notebook = _notebook(_markdown(text))
        return edge_rules_as_html(notebook), notebook["cells"][1]["outputs"][0]["data"]["text/markdown"]

    def test_the_rules_at_either_end_are_html_and_one_inside_is_kept(self):
        assert self._md(["---\n", "**Item 1**\n", "\n", "***\n", "\n", "text\n", "\n", "---\n", "\n", "---"]) == (
            3, "<hr>\n\n**Item 1**\n\n***\n\ntext\n\n<hr>\n\n\n<hr>\n")

    def test_the_text_after_a_leading_rule_stays_markdown(self):
        """Found by a review: a line starting <hr opens an HTML block, which held the heading after it as HTML."""
        assert self._md("---\n## Results\nThe **fit** is good.") == (1, "<hr>\n\n## Results\nThe **fit** is good.")

    def test_a_heading_underline_is_no_rule(self):
        assert self._md("Results\n-------\n") == (0, "Results\n-------\n")

    def test_a_rule_inside_a_code_block_left_open_is_code(self):
        assert self._md("intro\n\n```\ncode\n\n---") == (0, "intro\n\n```\ncode\n\n---")

    def test_lines_ending_in_crlf(self):
        assert self._md("text\r\n\r\n---\r\n") == (1, "text\r\n\r\n<hr>\n\n")

    @pytest.mark.parametrize("rule", ["---", "***", "___", " - - -", "*****"])
    def test_each_way_of_writing_a_rule(self, rule):
        assert self._md(f"{rule}\n\ntext")[0] == 1

    @pytest.mark.parametrize("notebook", [None, {}, {"cells": "x"}, {"cells": [{"outputs": [{"data": {"text/markdown": 5}}]}]}])
    def test_a_notebook_not_as_written_is_passed_over(self, notebook):
        assert edge_rules_as_html(notebook) == 0  # and never raises


class TestTheSite:
    def test_outputs_that_start_and_end_with_rules_side_by_side_build(self, pipeline_project, monkeypatch):
        project = pipeline_project.resolve()
        path = project / "_output" / "items.ipynb"
        path.parent.mkdir(parents=True, exist_ok=True)
        # As the catalog's notebook had them: headings inside, two rules at the end; and one with a rule at its start
        outputs = [_markdown(f"#### Official\n\n**Item {i}**: a generated item.\n\n---\n\n---") for i in range(3)]
        before = json.dumps(_notebook(*outputs, _markdown("---\n## After a rule\nstill **Markdown**")))
        path.write_text(before, encoding="utf-8", newline="\n")
        manifest_path = project / "chartbook.toml"
        manifest = tomli.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.setdefault("notebooks", {})["items"] = {"path": "./_output/items.ipynb", "description": "Items."}
        manifest_path.write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
        monkeypatch.chdir(project)
        result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
        assert result.exit_code == 0, result.output
        (page,) = list((project / "docs" / "cb" / "notebooks").rglob("items.html"))
        html = page.read_text(encoding="utf-8")
        assert "Item 2" in html and "<hr>" in html and "&lt;hr&gt;" not in html
        assert "<strong>Markdown</strong>" in html and "## After" not in html
        assert path.read_text(encoding="utf-8") == before  # the pipeline's notebook is never changed
