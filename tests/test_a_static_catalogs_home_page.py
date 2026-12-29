"""The home page of a catalog that Sphinx or MkDocs builds leads to each list the menu has.

Sphinx's had no card for the stores, which its menu names, and its card for
the charts spoke of "chart haven entries".
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import chartbook

TEMPLATES = Path(chartbook.__file__).parent


@pytest.mark.parametrize("page", ["docs_src_catalog/index.md", "docs_src_mkdocs/catalog/index.md"])
def test_it_leads_to_every_list(page):
    text = (TEMPLATES / page).read_text(encoding="utf-8")
    menu = (TEMPLATES / "docs_src_catalog" / "index.md").read_text(encoding="utf-8").partition("{toctree}")[2]
    lists = set(re.findall(r"cb/\w+\.md", menu))
    assert len(lists) == 10 and lists == set(re.findall(r"\]\((cb/\w+\.md)\)", text))
    assert "haven" not in text
