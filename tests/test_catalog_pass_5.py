"""Found by a fifth pass over catalog builds, each by trying it.

- Pipelines whose IDs differ only in letter case (`Acme/Upper`, `acme/upper`) had one page on macOS and
  Windows, the last one's, and links that 404 on a host that tells case apart; the build exited 0.
- A pipeline ID and a chart key that each fit made a chart page name too long for a file, which
  stopped the whole catalog's build with "File name too long".
- `catalog build --gc` built the site, then moved snapshots to the trash: the site listed them, and
  `catalog open` called it behind at once.
"""

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import cli
from chartbook.manifest import chart_page_too_long
from chartbook.sitefiles import refuse_pages_that_would_collide


def test_pipelines_whose_ids_differ_only_in_case_share_pages_and_are_refused():
    records = [{"kind": "Pipeline", "id": "Acme/Upper"}, {"kind": "Pipeline", "id": "acme/upper"}]
    with pytest.raises(ValueError, match=r"'Acme/Upper' and 'acme/upper' would share one set of pages.*letter case"):
        refuse_pages_that_would_collide({"records": records})


def test_charts_whose_pages_differ_only_in_case_are_refused():
    records = [
        {"kind": "Pipeline", "id": "a"}, {"kind": "Pipeline", "id": "A.b"},
        {"kind": "Chart", "id": "a:chart/b.c", "pipeline": "a", "ref": {"name": "b.c"}},
        {"kind": "Chart", "id": "A.b:chart/c", "pipeline": "A.b", "ref": {"name": "c"}},
    ]
    with pytest.raises(ValueError, match="would share one chart page"):
        refuse_pages_that_would_collide({"records": records})


def test_a_chart_page_name_too_long_for_a_file_is_said_by_the_manifest(tmp_path):
    manifest = {"project": {"id": "acme/" + "m" * 195}, "charts": {"k" * 60: {}}}
    said = chart_page_too_long(manifest, "chartbook.toml")
    assert said and "[charts." in said and "shorter key" in said
    assert chart_page_too_long({"project": {"id": "acme/" + "m" * 195}, "charts": {"k" * 20: {}}}, "x") is None

    from chartbook.manifest import load_manifest

    (tmp_path / "chartbook.toml").write_text(
        tomli_w.dumps({"project": {"id": "acme/" + "m" * 195, "name": "M"},
                       "charts": {"k" * 60: {"path": "./c.html", "docs": "C."}}}),
        encoding="utf-8", newline="\n",
    )
    with pytest.raises(ValueError, match="a file's name is at most 255 bytes"):
        load_manifest(base_dir=tmp_path)


def test_catalog_build_gc_runs_gc_before_the_build(tmp_path, monkeypatch):
    catalog = tmp_path / "cat"
    catalog.mkdir()
    (catalog / "catalog.toml").write_text(
        tomli_w.dumps({"project": {"id": "cat", "name": "C"}, "stores": {"default": {"url": str(tmp_path / "store")}}}),
        encoding="utf-8", newline="\n",
    )
    (tmp_path / "store").mkdir()
    order = []
    monkeypatch.setattr(cli, "_catalog_or_make_one", lambda: catalog / "catalog.toml")
    monkeypatch.setattr(cli, "_run_docs_build", lambda *a, **k: order.append("build"))
    monkeypatch.setattr(cli.store_gc, "callback", lambda **k: order.append("gc"))
    result = CliRunner().invoke(cli.main, ["catalog", "build", "--gc"])
    assert result.exit_code == 0, result.output
    assert order == ["gc", "build"]


def test_a_gc_that_could_not_remove_everything_still_builds_and_exits_1(tmp_path, monkeypatch):
    catalog = tmp_path / "cat"
    catalog.mkdir()
    (catalog / "catalog.toml").write_text(tomli_w.dumps({"project": {"id": "cat", "name": "C"}}), encoding="utf-8", newline="\n")
    order = []

    def gc(**_):
        order.append("gc")
        raise SystemExit(1)

    monkeypatch.setattr(cli, "_catalog_or_make_one", lambda: catalog / "catalog.toml")
    monkeypatch.setattr(cli, "_run_docs_build", lambda *a, **k: order.append("build"))
    monkeypatch.setattr(cli.store_gc, "callback", gc)
    result = CliRunner().invoke(cli.main, ["catalog", "build", "--gc"])
    assert result.exit_code == 1 and order == ["gc", "build"]
    assert "Catalog site generated" in result.output
