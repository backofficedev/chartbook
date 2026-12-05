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
