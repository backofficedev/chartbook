"""An address that a PDF cannot open is answered with what to do instead, in lines that work as they are printed.

``Invalid catalog URL 'file:///x': must start with http:// or https://.`` left a reader whose catalog is on
their own computer with nothing to try, and ``chartbook claims check-tex --appendix fc.md`` took the same
address and said nothing. Here each command is given each kind of address; the lines for a folder are typed.
"""

from __future__ import annotations

import os
import re
import shlex
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import _surroundings
from chartbook.cli import main
from chartbook.config import get_global_catalog_path
from chartbook.export_tex import _validate_catalog_url
from chartbook.missing import _quoted

MANIFEST = """\
[project]
id = "acme/p"
name = "P"
tex_files = ["paper.tex"]

[claims.price]
name = "Price"
body = "It rose [14.3%](#rise)."

[claims.price.data]
rise = { value = 14.3, unit = "pct" }
"""
EXPORT = ("export", "tex", "my values.tex", "--underline-links")
CHECK = ("claims", "check-tex", "paper.tex", "--appendix", "fc.md", "--appendix", "fc.xlsx")


@pytest.fixture(autouse=True)
def project(tmp_path, monkeypatch):
    base = tmp_path / "p"
    base.mkdir()
    (base / "chartbook.toml").write_text(MANIFEST, encoding="utf-8", newline="\n")
    (base / "paper.tex").write_text("\\cbcheck{14.3\\%}{claim/price\\#rise}\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(base)
    return base


def _refused(*words) -> str:
    """What a refused command says of the address, from ``Error:`` on; it wrote nothing."""
    before = sorted(Path.cwd().iterdir())
    said = CliRunner().invoke(main, list(words))
    assert said.exit_code == 1 and sorted(Path.cwd().iterdir()) == before, said.output
    return said.output[said.output.index("Error: "):]


def _site() -> Path:
    return get_global_catalog_path().parent / "docs"


def _python() -> str:
    return _surroundings.python_to_type()


@pytest.mark.parametrize("built", [False, True])
def test_a_folder_is_answered_with_how_to_try_the_links(built):
    if built:
        _site().mkdir(parents=True)
        (_site() / "index.html").write_text("<html></html>", encoding="utf-8", newline="\n")
    build = "" if built else "  chartbook catalog build\n"
    assert _refused(*EXPORT, "--catalog-url", "file:///x") == (
        "Error: A catalog's address begins with http:// or https://, and 'file:///x' does not: a PDF cannot open a folder on this computer.\n"
        f"To try the links before the catalog is on the web, {'' if built else 'build its site and '}serve its folder from here:\n{build}"
        f"  {_python()} -m http.server -b 127.0.0.1 -d {_quoted(_site())}\n"
        "Then, in another terminal:\n"
        f"  chartbook export tex {_quoted('my values.tex')} --catalog-url http://127.0.0.1:8000 --underline-links\n"
    )


def test_the_check_of_a_paper_holds_it_to_the_same_rule():
    """Whatever the appendix is, a Markdown one or none among them, and before any is written."""
    said = _refused(*CHECK, "--catalog-url", "file:///x")
    assert said.startswith("Error: A catalog's address begins with http:// or https://, and 'file:///x' does not.\nTo try the links ")
    assert said.endswith("  chartbook claims check-tex paper.tex --appendix fc.md --appendix fc.xlsx --catalog-url http://127.0.0.1:8000\n")
    assert "begins with http" in _refused("claims", "check-tex", "--catalog-url", "file:///x")
    assert CliRunner().invoke(main, [*CHECK, "--catalog-url", "https://example.org/x"]).exit_code == 0


def test_the_folder_that_was_given_is_served_where_a_site_is_in_it(tmp_path):
    site = tmp_path / "a site"
    site.mkdir()
    (site / "index.html").write_text("<html></html>", encoding="utf-8", newline="\n")
    for given in (str(site), str(site / "index.html"), site.as_uri(), (site / "index.html").as_uri()):
        said = _refused(*EXPORT, "--catalog-url", given)
        assert f" -m http.server -b 127.0.0.1 -d {_quoted(site)}\n" in said and "catalog build" not in said


@pytest.mark.posix
def test_the_lines_work_as_they_are_printed(tmp_path, monkeypatch):
    """The first serves the site, and the second writes the links to it. The port is another here: 8000 may be taken."""
    _site().mkdir(parents=True)
    (_site() / "index.html").write_text("<p>the catalog</p>", encoding="utf-8", newline="\n")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    serve, export = (line.strip() for line in _refused(*EXPORT, "--catalog-url", "docs").splitlines() if line.startswith("  "))
    server = subprocess.Popen(shlex.split(serve.replace("http.server", f"http.server {port}")), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as page:
                    assert b"the catalog" in page.read()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError(serve)
    finally:
        server.kill()
        server.wait()
    said = CliRunner().invoke(main, shlex.split(export)[1:])
    assert said.exit_code == 0, said.output
    assert "http://127.0.0.1:8000/\\#/p/acme--p/claim/price?part=rise" in Path("my values.tex").read_text(encoding="utf-8")


@pytest.mark.parametrize(("given", "whole"), [
    ("example.org/catalog", "https://example.org/catalog"), ("docs.example.org", "https://docs.example.org"),
    ("localhost:8000", "http://localhost:8000"), ("127.0.0.1:8000/", "http://127.0.0.1:8000"), ("example.org:8443/x", "https://example.org:8443/x"),
    # What a browser shows of a page of it, a name before an @, and a computer by its number
    ("example.org/index.html", "https://example.org"), ("example.org/catalog/index.html", "https://example.org/catalog"), ("example.org/a/page.html", "https://example.org/a/page.html"),
    ("example.org/catalog/#/p/acme--p", "https://example.org/catalog"), ("example.org#top", "https://example.org"), ("ana@example.org/x", "https://ana@example.org/x"),
    ("example.org/catalog/index.html/", "https://example.org/catalog"), ("example.org/catalog/index.html?v=2", "https://example.org/catalog"),
    ("192.168.1.4:8000", "http://192.168.1.4:8000"), ("192.168.1.4/x", "https://192.168.1.4/x"),
])
def test_an_address_that_only_lacks_its_beginning_is_given_whole(given, whole):
    assert _refused("export", "tex", "v.tex", "--catalog-url", given) == (
        f"Error: A catalog's address begins with http:// or https://, and '{given}' does not.\nTo link to it:\n  chartbook export tex v.tex --catalog-url {_quoted(whole)}\n"
    )
    assert CliRunner().invoke(main, ["export", "tex", "v.tex", "--catalog-url", whole]).exit_code == 0


@pytest.mark.parametrize(("given", "whole"), [("example.org/x?a=1&b=2", "https://example.org/x?a=1&b=2"), ("[::1]:8000", "http://[::1]:8000")])
def test_one_with_marks_of_the_shell_is_given_in_quotes(given, whole):
    said = _refused("export", "tex", "v.tex", "--catalog-url", given)
    assert said.endswith(f" does not.\nTo link to it:\n  chartbook export tex v.tex --catalog-url {_quoted(whole)}\n") and _quoted(whole) != whole


@pytest.mark.parametrize("given", ["https://example.org/catalog/index.html", "https://example.org/catalog/#/p/acme--p/claim/price", "https://example.org/catalog//",
    "https://example.org/catalog/index.html/", "https://example.org/catalog/index.html?v=2", "https://example.org/catalog/index.html?v=2#/p/acme--p",
])
def test_the_address_of_a_page_of_the_catalog_is_taken_for_that_of_the_catalog(given):
    assert CliRunner().invoke(main, ["export", "tex", "v.tex", "--catalog-url", given]).exit_code == 0
    assert "https://example.org/catalog/\\#/p/acme--p/claim/price?part=rise" in Path("v.tex").read_text(encoding="utf-8")


def test_a_computer_named_index_html_keeps_its_name():
    assert _validate_catalog_url("https://index.html") == "https://index.html"
    assert _validate_catalog_url("http://index.html/index.html") == "http://index.html"
    assert _validate_catalog_url("https://example.org/x?key=1") == "https://example.org/x?key=1"  # what a server asks for


@pytest.mark.parametrize(("given", "said"), [
    ("https://ex.org/\x1b[31m", "Error: A catalog's address has no control characters in it, and 'https://ex.org/\\x1b[31m' does.\n"),
    ("ex.org/\x1b[31m", "Error: A catalog's address has no control characters in it, and 'ex.org/\\x1b[31m' does.\n"),
    ("https://a b", "Error: A catalog's address has no space in it, and 'https://a b' does.\n"),
    ("https://", "Error: A catalog's address is whole, such as https://example.org/catalog, and 'https://' is not.\n"),
    ("http://[::1", "Error: A catalog's address is whole, such as https://example.org/catalog, and 'http://[::1' is not.\n"),
    ("", "Error: The catalog's address is empty.\nGive it whole, such as https://example.org/catalog.\n"),
])
def test_an_address_that_is_not_whole(given, said):
    assert _refused("export", "tex", "v.tex", "--catalog-url", given) == said


@pytest.mark.parametrize("given", ["C:\\Users\\ana\\docs", "~/.chartbook/docs", "./docs", "docs/index.html", "index.html", "s3://bucket/docs", "ftp://example.org"])
def test_what_is_no_address_on_the_web_is_answered_with_the_lines_for_a_folder(given):
    said = _refused("export", "tex", "v.tex", "--catalog-url", given)
    assert "To link to it" not in said and " -m http.server -b 127.0.0.1 -d " in said
    assert ("a PDF cannot open a folder" in said) == ("://" not in given)


@pytest.mark.parametrize(("windows", "there", "named"), [
    (False, {"python": "python3.12", "python3": "python3.12"}, "python"),
    (False, {"python3": "python3.12"}, "python3"),
    (False, {"python": "python2.7", "python3": "python3.12"}, "python3"),
    (False, {"uv": "uv"}, "uv run --no-project python"),
    (True, {"python": "python.exe"}, "python"),
    (True, {"python": "WindowsApps/python.exe", "py": "py.exe"}, "py"),
    (True, {"python": "WindowsApps/python.exe", "uv": "uv.exe"}, "uv run --no-project python"),
])
def test_the_python_that_is_named_is_one_that_is_there(tmp_path, monkeypatch, windows, there, named):
    """``python`` is not there on many Macs, may be Python 2 on an old Linux, and on Windows may only open the Microsoft Store."""
    monkeypatch.setattr(_surroundings, "_WINDOWS", windows)
    monkeypatch.setattr(_surroundings.shutil, "which", lambda name: os.path.join(str(tmp_path), there[name]) if name in there else None)
    assert _surroundings.python_to_type() == named


def test_with_none_on_the_path_it_is_the_one_that_is_running(monkeypatch):
    monkeypatch.setattr(_surroundings.shutil, "which", lambda name: None)
    assert re.search(r"python", _surroundings.python_to_type(), re.IGNORECASE)
