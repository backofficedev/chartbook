"""React writer bugs found by the fourth overnight pass (2026-12-05); those of the shell are tested in web/test.

- A dataframe's Preview showed ``1.234e-09`` as ``0`` (every float was rounded to six decimals), and a whole
  number past ``2**53`` as another number (a browser's JSON reader holds no more exactly).
"""

from chartbook.writers.react import _jsonable


def test_a_small_float_keeps_its_digits_and_a_large_one_its_six_decimals():
    assert _jsonable(1.234e-9) == 1.234e-9
    assert _jsonable(0.0) == 0.0
    assert _jsonable(3.14159265) == 3.141593
    assert _jsonable(float("nan")) is None


def test_a_whole_number_a_browser_cannot_hold_exactly_is_text():
    assert _jsonable(2**53 - 1) == 2**53 - 1
    assert _jsonable(9007199254740993) == "9007199254740993"
    assert _jsonable(2**64 - 1) == "18446744073709551615"
    assert _jsonable(-(2**60)) == str(-(2**60))
    assert _jsonable(True) is True


def test_a_site_from_a_store_fetches_no_picture_from_elsewhere(tmp_path, monkeypatch):
    """Found by review: a picture at a web address, spelled as a browser reads it (`http:host/x`, `<table
    background>`, an SVG fill, a frame's HTML), was fetched. A store's site says where pictures may come from."""
    from chartbook.writers import react

    index = tmp_path / "index.html"
    index.write_text('<!doctype html><html><head><meta charset="utf-8"></head><body></body></html>', encoding="utf-8")
    react._fetch_nothing_from_elsewhere(index)
    text = index.read_text(encoding="utf-8")
    assert text.startswith('<!doctype html><html><head><meta http-equiv="Content-Security-Policy"')
    assert "img-src 'self' data: blob: file:" in text and "http" not in text.split("Content-Security-Policy", 1)[1]
    react._fetch_nothing_from_elsewhere(index)  # once
    assert index.read_text(encoding="utf-8") == text


def test_only_a_site_from_a_store_has_the_policy(tmp_path, monkeypatch, pipeline_project):
    from tests.test_writer_mkdocs import _set_writer
    from tests.test_writer_react import stand_in_shell
    from click.testing import CliRunner
    from chartbook.cli import main

    stand_in_shell(tmp_path, monkeypatch)
    project = pipeline_project.resolve()
    _set_writer(project, "react")
    monkeypatch.chdir(project)
    assert CliRunner().invoke(main, ["docs", "build", "./docs", "-f"]).exit_code == 0
    assert "Content-Security-Policy" not in (project / "docs" / "index.html").read_text(encoding="utf-8")
    monkeypatch.setenv("CHARTBOOK_UNTRUSTED_SOURCE", "1")
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    assert "Content-Security-Policy" in (project / "docs" / "index.html").read_text(encoding="utf-8")


def test_read_chart_detects_external_script_and_categorical_thumbnails(tmp_path):
    from chartbook.writers.react import ReactWriter, thumbnail

    cdn_html = tmp_path / "cdn.html"
    cdn_html.write_text(
        '<html><body><script src="https://cdn.plot.ly/plotly-4.1.1.min.js"></script>'
        '<script>Plotly.newPlot("g", [{"type": "bar", "x": ["A", "B", "C"], "y": [1, 2, 3]}], {});</script>'
        "</body></html>",
        encoding="utf-8",
    )
    inline_html = tmp_path / "inline.html"
    inline_html.write_text(
        '<html><body><script>Plotly.newPlot("g", [{"type": "scatter", "x": [1, 2], "y": [3, 4]}], {});</script>'
        "</body></html>",
        encoding="utf-8",
    )
    cdn_info = ReactWriter._read_chart(cdn_html, tmp_path / "cdn.js", "cdn")
    inline_info = ReactWriter._read_chart(inline_html, tmp_path / "inline.js", "inline")
    assert cdn_info["figure"] is True
    assert cdn_info.get("external_script") is True
    assert cdn_info.get("thumb") is not None
    assert inline_info["figure"] is True
    assert "external_script" not in inline_info

    horiz = thumbnail({"data": [{"type": "bar", "orientation": "h", "x": [10, 20], "y": ["X", "Y"]}]})
    assert horiz is not None and len(horiz) == 1 and horiz[0]["bar"] is True


def test_version_back_link_has_dark_mode_and_catalog_home(tmp_path):
    from types import SimpleNamespace
    from chartbook.versions import _lead_back

    site = tmp_path / "versions" / "acme--p" / "abc1234-20260101T000000Z"
    site.mkdir(parents=True)
    page = site / "index.html"
    page.write_text("<html><head></head><body><h1>Hi</h1></body></html>", encoding="utf-8")
    taken = SimpleNamespace(name="abc1234-20260101T000000Z", commit="abc1234", made_at="2026-01-01T00:00:00Z")
    _lead_back(site, tmp_path, "acme/p", taken, True, react=True)
    text = page.read_text(encoding="utf-8")
    assert "data-theme='dark'" in text and "data-earlier" not in text
    assert "../../../index.html" in text
    assert "All pipelines" in text


def test_dependency_route_links_to_catalog_url_when_configured(monkeypatch):
    from chartbook import crosslinks
    from chartbook.writers.react import ReactWriter

    index = {
        "schema": "chartbook/index/v1",
        "generated_at": "2026-01-01T00:00:00Z",
        "records": [
            {
                "kind": "Pipeline",
                "id": "acme/paper",
                "name": "Paper",
                "location": {"kind": "path", "value": "/x"},
                "dependencies": [{"id": "acme/upstream", "location": {"commit": "abc123456789"}}],
            }
        ],
    }
    writer = ReactWriter(index, theme="pipeline")
    link = crosslinks.link_from_href("cb:upstream:claim/gdp#trend", require_kind=True)

    monkeypatch.delenv("CHARTBOOK_SITE_CATALOG_URL", raising=False)
    res_no_cat = writer._resolve_cb_route(link, "acme/paper")
    assert res_no_cat is not None and "href" not in res_no_cat and res_no_cat["to"] == "/p/$pipe"

    monkeypatch.setenv("CHARTBOOK_SITE_CATALOG_URL", "http://127.0.0.1:18766/catalog-site/")
    res_cat = writer._resolve_cb_route(link, "acme/paper")
    assert res_cat is not None
    assert res_cat["href"] == "http://127.0.0.1:18766/catalog-site/#/p/acme--upstream/claim/gdp?part=trend"

    index_alias = {
        "schema": "chartbook/index/v1",
        "generated_at": "2026-01-01T00:00:00Z",
        "records": [
            {
                "kind": "Pipeline",
                "id": "org/paper",
                "name": "Paper",
                "location": {"kind": "path", "value": "/x"},
                "dependencies": [
                    {"id": "upstream", "pinned_from": "org/upstream", "location": {"commit": "abc123456789"}}
                ],
            }
        ],
    }
    writer_alias = ReactWriter(index_alias, theme="pipeline")
    link_alias = crosslinks.link_from_href("cb:upstream:claim/gdp#trend", require_kind=True)
    res_alias = writer_alias._resolve_cb_route(link_alias, "org/paper")
    assert res_alias is not None
    assert res_alias["href"] == "http://127.0.0.1:18766/catalog-site/#/p/org--upstream/claim/gdp?part=trend"
    assert "org/upstream" in res_alias["tooltip"]


def test_index_dependency_records_preserve_pinned_from(tmp_path):
    from types import SimpleNamespace
    from chartbook.index import _dependency_records

    up = tmp_path / "financial_system"
    up.mkdir()
    locked = SimpleNamespace(
        dependencies=[
            {
                "id": "financial_system",
                "pinned_from": "backofficedev/financial_system",
                "pinned_hash": "sha256:0123456789abcdef",
                "location": {"kind": "path", "path": "../financial_system", "commit": "a" * 40},
            }
        ]
    )
    recs = _dependency_records(
        {"financial_system": {"path": "../financial_system", "_resolved_path": str(up), "mode": "results"}},
        known_pipelines={},
        locked=locked,
    )
    assert len(recs) == 1
    assert recs[0]["id"] == "financial_system"
    assert recs[0]["pinned_from"] == "backofficedev/financial_system"
