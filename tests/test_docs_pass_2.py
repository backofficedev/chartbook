"""Found by a second pass over the docs against the code, each by trying it.

- The keeping-costly-outputs guide's `chartbook.toml` did not load: its dataframe had no `docs`.
- A `chartbook.toml` with `type = "pipeline"` and a `[pipelines]` table was told to "set type = 'catalog'",
  and a `chartbook.toml` that does so is refused as an old catalog.
"""

import re
from pathlib import Path

import pytest

from chartbook.manifest import load_manifest

DOCS = Path(__file__).resolve().parent.parent / "docs_src"


def test_the_keep_guide_example_loads(tmp_path):
    text = (DOCS / "guide" / "keeping-costly-outputs.md").read_text(encoding="utf-8")
    block = re.search(r"## .*Mark.*\s+```toml\n(.*?)```", text, re.S).group(1)
    (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/demo"\n\n' + block, encoding="utf-8", newline="\n")
    manifest = load_manifest(tmp_path)
    assert manifest is not None


def test_a_pipeline_with_a_registry_is_not_told_to_set_type_catalog(tmp_path):
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/demo"\ntype = "pipeline"\n\n[pipelines."acme/x"]\ndisabled = true\n',
        encoding="utf-8", newline="\n",
    )
    with pytest.raises(ValueError) as raised:
        load_manifest(tmp_path)
    said = str(raised.value)
    assert "remove [pipelines]: a catalog's notes live in catalog.toml" in said
    assert "set type = 'catalog'" not in said and "catalog migrate" not in said
