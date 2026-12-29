"""A site made of files that somebody else wrote reads nothing outside their folder, and nothing of theirs runs in the site's own pages.

So are the sites in a catalog made: anyone who writes to a shared store writes what they are laid out from. 24 bugs were
one trick through one kind of file on one kind of site. Here each trick is tried through every one: every file that the
project's pages are made of, every field that names a file, and every text that a page renders.
"""

import json
import os
import re
import shutil
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

import pytest
import tomli
import tomli_w

from chartbook import manifest
from tests import sites
from tests.fixtures import kept_out_of_home
from tests.links_of_a_site import pages_of

pytestmark = pytest.mark.usefixtures("shell_in_other_processes")

#: What only the files outside the folder hold: in a name, a text, a picture and a column
OUTSIDE = "outside_7f3a"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """Somebody else's pipeline, as a version is laid out from a store; and outside it the same files, each with a secret in it."""
    folder = tmp_path / "p"
    sites.one_of_each(folder)
    for path in _files(folder):
        outside = tmp_path / "outside" / path.relative_to(folder)
        outside.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".parquet":
            import polars as pl

            pl.DataFrame({"date": ["2020-01-01"], OUTSIDE: [1.5]}).write_parquet(outside)
        elif path.suffix in (".toml", ".json"):
            outside.write_text(f'{OUTSIDE} = "{OUTSIDE}"\npeak = 7.77\n' if path.suffix == ".toml" else f'{{"{OUTSIDE}": 0.1}}', encoding="utf-8")
        elif path.suffix == ".ipynb":
            outside.write_text(sites.notebook(f"# {OUTSIDE}"), encoding="utf-8")
        else:
            outside.write_bytes(path.read_bytes() + f"\n{OUTSIDE}\n".encode())
    monkeypatch.setenv("CHARTBOOK_UNTRUSTED_SOURCE", "1")
    return folder


def _files(folder: Path) -> list:
    """Every file of the project that a page can be made of."""
    return [path for path in sorted(folder.rglob("*")) if path.is_file() and not {".git", "docs"} & set(path.relative_to(folder).parts) and path.name not in ("chartbook.toml", ".gitignore")]


def _refused(folder: Path) -> bool:
    """Whether the manifest is refused for what it reads outside the folder, which is before any writer has it."""
    try:
        manifest.load_manifest(folder)
    except Exception as error:
        assert "outside the folder" in str(error) or "outside the pipeline's folder" in str(error), error
        return True
    return False


def _build(folder: Path, writer: str) -> Path:
    site = folder.parent / "site"
    sites.chartbook(folder, f"docs build -f {site}", writer)
    return site


def _has_nothing_of_outside(site: Path) -> None:
    found = [path.relative_to(site).as_posix() for path in site.rglob("*") if OUTSIDE in path.name or (path.is_file() and OUTSIDE.encode() in sites.everything_in(path.read_bytes()))]
    assert found == []


@pytest.mark.a_dead_link("pictures/")
@pytest.mark.parametrize("writer", sites.WRITERS)
def test_a_link_to_a_file_outside_is_not_followed(writer, folder, tmp_path):
    """A file that is declared refuses the whole build. The others, which a page or a chart names, are left out of it."""
    linked = []
    for path in _files(folder):
        own = path.read_bytes()
        path.unlink()
        try:
            path.symlink_to(tmp_path / "outside" / path.relative_to(folder))
        except OSError:
            pytest.skip("this Windows makes no links")
        if _refused(folder):
            path.unlink()
            path.write_bytes(own)
        else:
            linked.append(path.relative_to(folder).as_posix())
    assert {"beside.js", "pictures/note.png", "pictures/readme.png", "pictures/in_a_chart.png"} <= set(linked)
    _has_nothing_of_outside(_build(folder, writer))


@pytest.mark.a_dead_link("pictures/")
@pytest.mark.parametrize("writer", sites.WRITERS)
def test_a_folder_of_site_pages_that_is_a_link_is_not_read(writer, folder, tmp_path):
    """The folder that is read where none is declared, too."""
    raw = tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))
    raw["project"].pop("site_dir")
    sites.put(folder, "chartbook.toml", tomli_w.dumps(raw))
    (folder / "docs_src").mkdir()
    try:
        (folder / "docs_src/site").symlink_to(tmp_path / "outside/site_pages", target_is_directory=True)
    except OSError:
        pytest.skip("this Windows makes no links")
    if not _refused(folder):
        _has_nothing_of_outside(_build(folder, writer))


def test_no_field_names_a_file_outside(folder, tmp_path):
    """Every field that names a file here, by ``../`` and by its whole path: the fields are found by what they name, so a new one is tried too."""
    raw = tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))
    entries = [("project", raw["project"]), *((f"{section}.{name}", entry) for section in sites.SECTIONS for name, entry in raw[section].items()),
               ("dataframes.one.series.x", raw["dataframes"]["one"]["series"]["x"])]
    raw["project"]["favicon"], raw["project"]["readme"] = "logo.png", "README.md"
    tried, taken = set(), []
    for where, entry in entries:
        for key, value in list(entry.items()):
            if not isinstance(value, str) or not value or not (folder / value).exists():
                continue
            for way in (f"../outside/{value}", (tmp_path / "outside" / value).as_posix()):
                entry[key] = way
                sites.put(folder, "chartbook.toml", tomli_w.dumps(raw))
                tried.add(key)
                if not _refused(folder):
                    taken.append(f"[{where}] {key} = {way!r}")
            entry[key] = value
    assert tried >= {"path", "docs_path", "preview_path", "data_path", "metrics_path", "readme", "logo", "favicon", "site_dir"}
    assert taken == []


#: Ways that a text asks for a file from outside its folder, with {} for that folder: Markdown's, MyST's, Sphinx's and MkDocs' own
READS = """![](../{0}/pictures/note.png) ![]({1}/pictures/note.png) ![](file://{1}/pictures/note.png) [a](../{0}/words/note.md) [b]({1}/words/note.md)

<img src="../{0}/pictures/note.png"> {{download}}`c <../{0}/words/note.md>` --8<-- "../{0}/words/note.md"

--8<-- "{1}/words/note.md"

```{{include}} ../{0}/words/note.md
```

```{{include}} /../{0}/words/note.md
```

```{{literalinclude}} {1}/words/note.md
```

```{{image}} ../{0}/pictures/note.png
```

```{{figure}} {1}/pictures/note.png
```

```{{raw}} html
:file: {1}/words/note.md
```

```{{csv-table}} t
:file: {1}/table.csv
```

```{{eval-rst}}
.. include:: {1}/words/note.md
.. literalinclude:: {1}/words/note.md
```

{{% include "../{0}/words/note.md" %}}

{{{{ "outside" ~ "_7f3a" }}}}
"""
#: Ways that a text runs a script in the page that shows it, takes the page over, or sends its reader or its links elsewhere
RUNS = """<script>window.RAN = 1</script>

<img src="data:," onerror="window.RAN = 1"> <svg onload="window.RAN = 1"></svg> <a href="javascript:window.RAN=1">a</a> [b](javascript:window.RAN=1) [c](JaVaScRiPt:window.RAN=1)

<a href=" &#106;avascript:window.RAN=1">d</a> <a href="data:text/html,<script>1</script>">e</a>

<base href="https://example.com/">

<iframe srcdoc="<script>parent.RAN = 1</script>"></iframe> <iframe src="data:text/html,x"></iframe>

<object data="data:text/html,x"></object> <embed src="data:text/html,x">

<style>body { display: none }</style> <link rel="stylesheet" href="https://example.com/x.css">

<div style="position: fixed; inset: 0; z-index: 9999">over the page</div>

<meta http-equiv="refresh" content="0; url=https://example.com/">

<form action="https://example.com/"><input name="password"></form>

```{raw} html
<script>window.RAN = 2</script>
```

```{eval-rst}
.. raw:: html

   <script>window.RAN = 3</script>
```

{{ [].__class__ }}
"""


#: A file may turn on more of MyST for itself: `{{ }}` ran Python
FRONT_MATTER = "---\nmyst:\n  enable_extensions: [substitution, html_image]\n---\n"


def _said_everywhere(folder: Path, text: str) -> None:
    """The text, in every text of the project that a page renders: the README, a note, a write-up, a page of the site, a notebook's
    cell and its output, an asset's own ``docs`` and a claim's body."""
    for name in ("README.md", "words/note.md", "words/write_up.md", "site_pages/data.md"):
        path = folder / name
        path.write_text(FRONT_MATTER + path.read_text(encoding="utf-8") + "\n" + text, encoding="utf-8")
    notebook = json.loads(sites.notebook("# A notebook\n\n" + text, ("1", {"text/html": text}), ("2", {"text/markdown": text}), ("3", {"application/javascript": "window.RAN = 4"})))
    notebook["metadata"]["myst"] = {"enable_extensions": ["substitution", "html_image"]}
    sites.put(folder, "model.ipynb", json.dumps(notebook))
    raw = tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))
    raw["models"]["one"]["docs"] = text
    raw["claims"]["one"]["body"] += "\n\n" + text
    sites.put(folder, "chartbook.toml", tomli_w.dumps(raw))


@pytest.mark.a_dead_link("")
@pytest.mark.parametrize("writer", sites.WRITERS)
def test_no_text_brings_a_file_from_outside(writer, folder, tmp_path):
    named = set(re.findall(r"\{1\}/([\w/.]+)", READS))
    assert named and [name for name in named if not (tmp_path / "outside" / name).is_file()] == []  # else nothing is tried
    # From the project's own folder, and from one in it
    _said_everywhere(folder, "\n".join(READS.format(up, (tmp_path / "outside").as_posix()) for up in ("outside", "../outside")))
    _has_nothing_of_outside(_build(folder, writer))


class _Active(HTMLParser):
    """What of a page runs, or acts on the reader, but for its text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found, self.in_script = Counter(), False

    def handle_starttag(self, tag, attributes):
        said = {name: (value or "").strip() for name, value in attributes}
        if tag in ("script", "base", "object", "embed", "form", "style") or (tag == "link" and "stylesheet" in said.get("rel", "")):
            self.found[f"<{tag} {said.get('src', '')}{said.get('href', '')}{said.get('action', '')}>".rpartition("?v=")[0] or tag] += 1
        if tag == "iframe" and ("srcdoc" in said or "allow-same-origin" in said.get("sandbox", "allow-same-origin")):
            self.found[f"iframe {said}"] += 1
        if tag == "meta" and "refresh" in said.get("http-equiv", "").lower():
            self.found["refresh"] += 1
        self.found.update(f"{tag} {name}" for name in said if name.startswith("on"))
        self.found.update(f"{tag} {value[:40]}" for value in said.values() if re.match(r"(?i)(java|vb)script:|data:text/html", re.sub(r"[\x00-\x20]", "", value)))
        if re.search(r"position\s*:\s*(fixed|absolute|sticky)", said.get("style", "")):
            self.found[f"{tag} over the page"] += 1

    handle_startendtag = handle_starttag


def _active(site: Path) -> dict:
    found = {}
    for page in pages_of(site):
        reader = _Active()
        reader.feed(page.read_text(encoding="utf-8"))
        found[page.relative_to(site).as_posix()] = reader.found
    return found


@pytest.mark.a_dead_link("")
@pytest.mark.parametrize("writer", ["sphinx", "mkdocs"])
def test_nothing_in_a_snapshot_runs_on_a_catalogs_page_or_takes_it_over(writer, folder, tmp_path, monkeypatch):
    """The pages of a version's own site are its owner's, HTML and all (``docs_src/design/versioned-catalog.md``); those of the
    catalog show what the snapshot says as text. Of a React site only a browser can tell: its shell draws the pages."""
    monkeypatch.delenv("CHARTBOOK_UNTRUSTED_SOURCE")
    found = []
    for name, text in (("plain", ""), ("hostile", RUNS)):
        with kept_out_of_home(tmp_path / name):
            sites.put(Path(os.environ["CHARTBOOK_SYSTEM_SETTINGS"]).parent, Path(os.environ["CHARTBOOK_SYSTEM_SETTINGS"]).name, "")
            _said_everywhere(folder, text)
            sites.commit(folder)
            sites.chartbook(folder, "run --snapshot", writer)
            sites.chartbook(folder, "catalog build", writer)
            found.append({page: active for page, active in _active(Path.home() / ".chartbook/docs").items() if not page.startswith("versions/")})
    before, after = found
    assert before.keys() == after.keys() and len(before) > 15
    assert {page: dict(after[page] - before[page]) for page in after if after[page] - before[page]} == {}
    whole = b"".join(page.read_bytes() for page in tmp_path.glob("hostile/user/.chartbook/docs/cb/**/*.html"))
    assert b"over the page" in whole  # so the text was there to be shown


def test_a_chart_that_is_left_out_says_the_folder_is_not_trusted():
    """The React shell says it too. In a clone of a person's own it said that the site was made from a store, which it was not."""
    from chartbook import sitefiles

    shell = (Path(__file__).resolve().parents[1] / "web/src/exhibit.ts").read_text(encoding="utf-8")
    assert sitefiles.WITHHELD["svg"] in shell
    for said in sitefiles.WITHHELD.values():
        assert "a site made from a store, or from a folder that is not trusted, does not" in said
        assert said.split(". ")[0] in shell
