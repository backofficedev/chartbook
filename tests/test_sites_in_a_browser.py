"""Every kind of page of a React site, opened in a real browser: what a person sees, and what the console says.

The pages are drawn by scripts, so a test of the files a build writes cannot tell that one stops on its
content. Here a pipeline whose names and texts are chosen to break a page is built as its own site and in a
catalog, each page and each of its tabs is opened from the disk (``file://``), and each has to be drawn with
nothing on the console, no request that fails or leaves the site, and no scrolling to the side.

It is skipped where Playwright or a browser is missing: ``uv run --with playwright pytest`` with Google Chrome
installed (GitHub's Ubuntu runners have it), or with ``playwright install chromium``. With
``CHARTBOOK_BROWSER_TESTS=required``, as CI sets it in one job, what is missing is a failure and not a skip.
"""

import base64
import json
import os
import re
import subprocess
from urllib.parse import quote

import pytest
from click.testing import CliRunner

from chartbook.writers import react


def _cannot_run(why):
    """Skips every test here, or stops the run where they are required: a job that skipped them would pass, and look at no page."""
    if os.environ.get("CHARTBOOK_BROWSER_TESTS") == "required":
        pytest.exit(f"CHARTBOOK_BROWSER_TESTS=required, and {why}", returncode=1)
    pytest.skip(why, allow_module_level=True)


try:
    from playwright import sync_api
except ImportError:
    _cannot_run("Playwright is not installed: uv run --with playwright pytest")
if not react.is_installed():
    _cannot_run("the React shell is not built here: cd web && npm ci && npm run build")

NAME = "A < B & C | $5 to $6 [[x]] \"q\" 'a' \N{PARTY POPPER} \u05e9\u05dc\u05d5\u05dd </script><b>b</b> {{7*7}} `c` *s*"
PICTURE = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAGklEQVR4nGNk+M9AEmAiTfmohlENQ0kDAwMAUQABHxRkZ6sAAAAASUVORK5CYII="
)
TEXT = """# Heading < & | "x"

A price of $5 and $6, a formula $a_1 < b$, [a link](https://example.com/?a=1&b=2) and a note[^1].

[^1]: The *first* note.

| a | b |
|:--|--:|
| $5 | `x` |

$$
\\int_0^1 x\\,dx = \\frac12
$$ (eq-one)

See {eq}`eq-one`, [[wiki]], [the data](cb:dataframe/rates), [a column](cb:dataframe/rates#x), [the other note](other.md),
[a part](#second-heading) and a formula that is wrong: $\\undefinedmacro{x}$.

![A picture](pic.png)

![The chart](cb:chart/line)

![The table](cb:table/fit)

## Second heading

```python
x = "<script>alert(1)</script>"  # $HOME [[x]]
```

- [ ] to do
- [x] done

<details><summary>More</summary>

**bold** and `code`

</details>

<script>window.RAN = 1</script>
"""
LONG = "aVeryLongWordWithNoPlaceToBreakIt" * 5
TEXT += f"\n## {LONG}\n\n{LONG}\n\n- in a list {LONG}\n\n> {LONG}\n"
KINDS = {"Chart": "chart", "Dataframe": "data", "Model": "model", "Notebook": "notebook", "Note": "note", "File": "file", "Claim": "claim", "Table": "table"}
LISTS = ["/", "/charts", "/data", "/tables", "/notes", "/claims", "/models", "/notebooks", "/files", "/pipelines", "/lineage", "/search", "/search?q=%245", "/search?tag=GDP", "/diagnostics"]


def _chartbook(folder, line):
    from chartbook.cli import main

    with pytest.MonkeyPatch.context() as here:
        here.chdir(folder)
        here.setenv("CHARTBOOK_SITE_WRITER", "react")
        here.delenv("CHARTBOOK_SITE_THEME", raising=False)
        result = CliRunner().invoke(main, line.split())
    assert result.exit_code == 0, f"chartbook {line}: {result.output}"


def _commit(folder, said):
    subprocess.run(["git", "add", "-A"], cwd=folder, check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "-qm", said], cwd=folder, check=True, capture_output=True)


def _pipeline(folder):
    import nbformat
    import plotly.graph_objects as go
    import polars as pl

    def put(name, content):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    put("README.md", "# Read me\n\n" + TEXT.replace("pic.png", "notes/pic.png").replace("other.md", "notes/other.md"))
    put("notes/main.md", TEXT)
    put("notes/other.md", "# Other & note\n\nback to [main](main.md)\n")
    put("notes/pic.png", PICTURE)
    put("claims/peak.toml", 'peak = {value = 5.02, unit = "pct"}\ntext = "a <b> & $5"\n')
    put("tables/tt.csv", 'portfolio,alpha,note\nS1,0.42,"a|b <b>"\nS2,-0.1,"[[x]] & $5"\n')
    put("tables/fit.tex", "\\begin{tabular}{lc}\\toprule & (1)\\\\\\midrule $\\beta$ & 0.42\\sym{***}\\\\\\bottomrule\\end{tabular}")
    put("_data/model.bin", b"model")
    put("_data/scores.json", '{"rmse": 0.123, "n<b>": 1e-9}')
    put("_data/files/a <b> & #1%.txt", "text <b>\n")
    put("docs_src/site/index_toc.md", "# Front\n\n```{toctree}\n:caption: Pages\npage1\nsub/page2\n```\n")
    put("docs_src/site/page1.md", "# Page <1> & $5\n\n[to 2](sub/page2.md)\n")
    put("docs_src/site/sub/page2.md", "# Page 2\n\n[back](../page1.md)\n")
    put(".gitignore", "docs/\n_docs*/\n")
    days = pl.date_range(pl.date(2004, 1, 1), pl.date(2010, 1, 1), eager=True)
    pl.DataFrame({"date": days, "x": range(len(days)), "a < b & |c| $d$ [[e]]": [None] * len(days), "text": [NAME] * len(days)}).write_parquet(folder / "_data/rates.parquet")
    pl.DataFrame({"a": [1], "b": ["x"]}).clear().write_parquet(folder / "_data/empty.parquet")
    pl.DataFrame({f"c{i}": [i] for i in range(200)}).write_parquet(folder / "_data/wide.parquet")
    dated = [str(day) for day in days]
    figures = {
        "line": go.Figure([go.Scatter(x=dated, y=list(range(len(dated))), name=NAME)]).update_layout(title=NAME),
        "bar": go.Figure(go.Bar(x=["a <b>", "b & c"], y=[1, 3])),
        "heat": go.Figure(go.Heatmap(z=[[1, 2], [3, 4]])),
        "pie": go.Figure(go.Pie(labels=["a", "b"], values=[1, 2])),
    }
    for name, figure in figures.items():
        figure.write_html(folder / f"_data/{name}.html", include_plotlyjs=True)
    new = nbformat.v4
    table = "<table class='dataframe'><tr><th>a</th></tr><tr><td>$5</td></tr></table>"
    nbformat.write(new.new_notebook(cells=[
        new.new_markdown_cell("# Note <book> & $x$\n\nText with $5 and $6."),
        new.new_code_cell("1/0", execution_count=1, outputs=[new.new_output("error", ename="ZeroDivisionError", evalue="<b>", traceback=["\x1b[0;31mZeroDivisionError\x1b[0m: <b>"])]),
        new.new_code_cell("show()", execution_count=2, outputs=[
            new.new_output("stream", name="stdout", text="<b>&\n" + "x" * 500 + "\n"),
            new.new_output("display_data", data={"text/html": "<style>body{display:none}</style>" + table, "text/plain": "a"}),
            new.new_output("display_data", data={"text/html": "<div id='z'>no</div><script>document.getElementById('z').textContent='ran'</script>"}),
            new.new_output("display_data", data={"image/png": base64.b64encode(PICTURE).decode()}),
            new.new_output("display_data", data={"application/vnd.plotly.v1+json": json.loads(figures["bar"].to_json())}),
        ]),
    ]), folder / "_data/book.ipynb")

    said = json.dumps(NAME, ensure_ascii=False)
    charts = "".join(
        f'[charts.{name}]\nname = {said if name == "line" else json.dumps(name)}\ndescription = {said}\npath = "./_data/{name}.html"\n'
        f'depends_on = ["dataframe/rates"]\ntags = ["GDP", "a b/c?&#%", "{LONG}"]\ndocs_path = "./notes/main.md"\n'
        for name in figures
    )
    put("chartbook.toml", f"""[project]
id = "acme/hostile"
name = "Pipe <1> & $5"
description = {said}
repo_url = "https://github.com/acme/hostile"
[scripts]
build = "echo built"
{charts}
[charts.picture]
path = "./notes/pic.png"
[dataframes.rates]
name = {said}
path = "./_data/rates.parquet"
date_col = "date"
docs_path = "./notes/main.md"
[dataframes.rates.series.x]
name = {said}
unit = "pct"
[dataframes.empty]
path = "./_data/empty.parquet"
[dataframes.wide]
path = "./_data/wide.parquet"
[tables.tt]
name = {said}
path = "./tables/tt.csv"
key_col = "portfolio"
[tables.fit]
path = "./tables/fit.tex"
[claims.peak]
name = {said}
body = "It was [5.02%](#peak) at $5 to $6, [[x]]."
data_path = "./claims/peak.toml"
depends_on = ["dataframe/rates"]
[models.model]
path = "./_data/model.bin"
metrics_path = "./_data/scores.json"
depends_on = ["dataframe/rates"]
[files.files]
path = "./_data/files"
[notebooks.book]
path = "./_data/book.ipynb"
[notes.main]
name = {said}
path = "./notes/main.md"
collection = "Notes <x> & $1"
[notes.other]
path = "./notes/other.md"
collection = "Notes <x> & $1"
""")
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    _commit(folder, "first <b> & commit")


@pytest.fixture(scope="module")
def sites(tmp_path_factory):
    """The pipeline's own site, and a catalog of two snapshots of it, the second with a chart and a note less."""
    from pathlib import Path

    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp("browser")
    with kept_out_of_home(root / "home"):
        folder = root / "hostile"
        folder.mkdir()
        _pipeline(folder)
        _chartbook(folder, "docs build")
        _chartbook(folder, "review add claim/peak --set reviewer=<b>z</b> --set verdict=approved")
        _commit(folder, "reviewed")
        _chartbook(folder, "run --snapshot")
        manifest = folder / "chartbook.toml"
        text = re.sub(r"(?ms)^\[charts\.pie\]\n.*?(?=^\[)", "", manifest.read_text(encoding="utf-8"))
        manifest.write_text(text, encoding="utf-8")
        _commit(folder, "one chart less")
        _chartbook(folder, "run --snapshot")
        _chartbook(folder, "catalog build")
        yield {"own": folder / "docs", "catalog": Path.home() / ".chartbook" / "docs"}


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as playwright:
        tried = []
        for options in ({"channel": "chrome"}, {}):
            try:
                opened = playwright.chromium.launch(headless=True, **options)
                break
            except sync_api.Error as error:
                tried.append(str(error).splitlines()[0])
        else:
            _cannot_run(f"no browser opens: {'; '.join(tried)}")
        yield opened
        opened.close()


def _records(site):
    said = (site / "site.js").read_text(encoding="utf-8")
    return json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))["records"]


def _pages(site):
    pages = list(LISTS)
    for record in _records(site):
        if record["kind"] == "Pipeline":
            tabs = ["readme", "snapshots", "pages", *(f"page:{page}" for page in record.get("pages") or {})]
            pages += [f"/p/{quote(record['key'])}", *(f"/p/{quote(record['key'])}?tab={quote(tab)}" for tab in tabs)]
        elif record["kind"] in KINDS:
            pipeline, _, name = record["id"].partition(":")
            pages.append(f"/p/{pipeline.replace('/', '--')}/{KINDS[record['kind']]}/{quote(name.split('/')[-1])}")
    return pages


class _Reader:
    """One window of the browser, which keeps what each page it opens complained of."""

    def __init__(self, browser, width, scheme):
        self.context = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=scheme)
        self.page, self.wrong = self.context.new_page(), []
        self.page.on("console", lambda m: self.wrong.append(f"console: {m.text[:200]}") if m.type == "error" else None)
        self.page.on("pageerror", lambda error: self.wrong.append(f"error: {str(error)[:200]}"))
        # A chart's frame still loading when its page is left is given up (ERR_ABORTED), and is no fault
        self.page.on("requestfailed", lambda request: self.wrong.append(f"not loaded: {request.url[-120:]}") if "ERR_ABORTED" not in str(request.failure) else None)
        # A site is read with no network: a page that asks for something elsewhere is told no, and said here
        self.context.route(re.compile(r"^https?:"), lambda route: route.abort())

    def open(self, site, page):
        self.wrong.clear()
        self.page.goto("about:blank")
        self.page.goto(f"{(site / 'index.html').as_uri()}#{page}")
        self.settle()

    def settle(self):
        self.page.wait_for_function("document.querySelector('main') && !document.querySelector('main .animate-pulse') || /went wrong|stopped on an error/.test(document.body.innerText)", timeout=20_000)
        self.page.wait_for_timeout(80)

    def look(self):
        """What is wrong with the page as it is now."""
        seen = self.page.evaluate("""() => ({
            text: document.body.innerText,
            drawn: document.querySelector('main')?.innerText.trim().length ?? 0,
            wide: document.documentElement.scrollWidth - document.documentElement.clientWidth,
            pictures: [...document.images].filter((i) => i.complete && !i.naturalWidth).map((i) => i.getAttribute('src')),
            ran: window.RAN,
        })""")
        wrong = list(dict.fromkeys(self.wrong))
        if "Something went wrong" in seen["text"] or "This page stopped on an error" in seen["text"]:
            wrong.append("the page stopped")
        if not seen["drawn"]:
            wrong.append("nothing is drawn")
        if seen["wide"] > 0:
            wrong.append(f"it scrolls {seen['wide']} px to the side")
        if seen["pictures"]:
            wrong.append(f"pictures not shown: {seen['pictures']}")
        if seen["ran"]:
            wrong.append("a script of a write-up ran")
        wrong += [f"it says {found!r}" for found in re.findall(r".{0,20}(?:\\\$|\[object |\bundefined\b|\bNaN\b|Invalid Date).{0,20}", seen["text"])[:3]]
        return wrong


@pytest.mark.parametrize("which", ["own", "catalog"])
@pytest.mark.parametrize(("width", "scheme"), [(1280, "light"), (375, "dark")])
def test_every_page_is_drawn(sites, browser, which, width, scheme):
    site, reader, wrong = sites[which], _Reader(browser, width, scheme), {}
    pages = _pages(site)
    assert len(pages) > 30
    for page in pages:
        reader.open(site, page)
        if said := reader.look():
            wrong[page] = said
    reader.context.close()
    assert not wrong, "\n".join(f"{page}: {'; '.join(said)}" for page, said in wrong.items())


@pytest.mark.parametrize("which", ["own", "catalog"])
def test_every_tab_is_drawn(sites, browser, which):
    site, reader, wrong, clicked = sites[which], _Reader(browser, 1280, "light"), {}, 0
    for page in (p for p in _pages(site) if re.search(r"/(data|table|note)/", p)):
        reader.open(site, page)
        # The page's tabs, each once: a sentence of a page may have a button to one of them too
        said_by = reader.page.locator("main button").all_inner_texts()
        tabs = dict.fromkeys(words[0] for text in said_by if (words := re.findall(r"^(Overview|Columns|Preview|Use it|Versions|Table|Data|Source|Note|Markdown)\s*\d*$", text)))
        for tab in tabs:
            reader.page.locator("main button", has_text=re.compile(rf"^{tab}")).first.click()
            clicked += 1
            reader.settle()
            if said := reader.look():
                wrong[f"{page}, tab {tab}"] = said
                break
    reader.context.close()
    assert clicked > 15
    assert not wrong, "\n".join(f"{page}: {'; '.join(said)}" for page, said in wrong.items())


def test_a_search_by_keyboard_opens_a_page_and_back_returns(sites, browser):
    reader = _Reader(browser, 1280, "light")
    reader.open(sites["own"], "/charts")
    page = reader.page
    page.keyboard.press("/")
    page.locator("[role=dialog] input").fill("heat")
    page.wait_for_timeout(150)
    page.keyboard.press("Enter")
    page.wait_for_function("location.hash.endsWith('/chart/heat')")
    page.go_back()
    page.wait_for_function("location.hash === '#/charts'")
    page.go_forward()
    page.wait_for_function("location.hash.endsWith('/chart/heat')")
    reader.settle()
    assert "heat" in page.locator("main h1").first.inner_text()
    assert not reader.look()
    reader.context.close()


def test_a_page_that_stops_leaves_the_menu_and_the_other_pages(sites, browser, tmp_path):
    """An error in one page took the place of the whole site, its menu and its search too."""
    import shutil

    site = tmp_path / "site"
    shutil.copytree(sites["own"], site)
    said = (site / "site.js").read_text(encoding="utf-8")
    broken = json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))
    chart = next(record for record in broken["records"] if record["id"].endswith("chart/heat"))
    chart["description"] = {"no": "text"}  # which React does not draw
    (site / "site.js").write_text(said[:said.index("=") + 1] + json.dumps(broken) + ";", encoding="utf-8")
    reader = _Reader(browser, 1280, "light")
    reader.open(site, "/p/acme--hostile/chart/heat")
    page = reader.page
    assert "This page stopped on an error" in page.locator("main").inner_text()
    page.locator("aside a", has_text="Notes").first.click()
    page.wait_for_function("location.hash === '#/notes' && !/stopped on an error/.test(document.body.innerText)")
    reader.context.close()


# --- bugs found by opening pages on 2026-12-27, each until it is mended ----------------------------


@pytest.fixture(scope="module")
def found(tmp_path_factory):
    """A small pipeline with what each bug needs: its own site, and a catalog of it."""
    import nbformat
    import plotly.graph_objects as go
    import polars as pl
    from pathlib import Path

    from tests.fixtures import kept_out_of_home

    root = tmp_path_factory.mktemp("found")
    with kept_out_of_home(root / "home"):
        folder = root / "found"
        folder.mkdir()
        pl.DataFrame({"season": ["2020-01-01", "2021-01-01"], "constructor": ["Ferrari", "McLaren"]}).with_columns(pl.col("season").str.to_date()).write_parquet(folder / "races.parquet")
        go.Figure(go.Pie(labels=["a", "b"], values=[1, 2])).write_html(folder / "pie.html", include_plotlyjs="directory")
        new = nbformat.v4
        nbformat.write(new.new_notebook(cells=[new.new_code_cell("fit()", execution_count=1, outputs=[new.new_output("stream", name="stderr", text="\r  0%| | 0/2\r 50%|# | 1/2\r100%|##| 2/2\n")])]), folder / "bar.ipynb")
        (folder / "pic.png").write_bytes(PICTURE)
        (folder / "README.md").write_text(
            "# R\n\n- [Introduction](#1-introduction)\n- [Résumé](#résumé)\n\n## 1. Introduction\n\n    export A=$HOME\n\n"
            '<table><tr><td colspan="2">Costs $5</td></tr><tr><td>a</td><td>b</td></tr></table>\n\n## Résumé\n\n'
            "[the costs](front.md#2-costs) and [a folder](src/) and [none](gone.txt)\n\n```mermaid\ngraph TD;\n  A-->B;\n```\n", encoding="utf-8")
        (folder / "front.md").write_text("---\ntitle: My title\n---\n\n# Real\n\n" + "text\n\n" * 60 + "## 2. Costs\n\nmoney\n\n" + "text\n\n" * 60, encoding="utf-8")
        (folder / ".gitignore").write_text("docs/\n_docs*/\n", encoding="utf-8")
        (folder / "chartbook.toml").write_text(
            '[project]\nid = "acme/found"\n[scripts]\nbuild = "echo built"\n[dataframes.races]\npath = "./races.parquet"\ndate_col = "season"\n'
            '[charts.pie]\npath = "./pie.html"\n[tables.picture]\npath = "./pic.png"\n[notes.front]\npath = "./front.md"\n[notebooks.bar]\npath = "./bar.ipynb"\n', encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        _commit(folder, "first")
        _chartbook(folder, "docs build")
        _chartbook(folder, "run --snapshot")
        _chartbook(folder, "catalog build")
        yield {"own": folder / "docs", "catalog": Path.home() / ".chartbook" / "docs"}


FOUND = {
    "a column named constructor": ("own", "/p/acme--found/data/races?tab=columns", "() => document.querySelectorAll('main tbody tr').length === 2"),
    "a dollar in code": ("own", "/p/acme--found?tab=readme", "() => !/\\\\\\$/.test(document.querySelector('main pre').innerText)"),
    "a dollar in an HTML table": ("own", "/p/acme--found?tab=readme", "() => !/\\\\\\$/.test(document.querySelector('main table').innerText)"),
    "a cell over two columns": ("own", "/p/acme--found?tab=readme", "() => document.querySelector('main td').colSpan === 2"),
    "a table's picture in a catalog": ("catalog", "/p/acme--found/table/picture", "() => !!document.querySelector('main img')"),
    "a drawing in mermaid": ("own", "/p/acme--found?tab=readme", "() => [...document.querySelectorAll('main pre')].some((pre) => /graph TD;\\n  A-->B;/.test(pre.textContent))"),
    "a link to a folder": ("own", "/p/acme--found?tab=readme", "() => !/src|gone/.test([...document.querySelectorAll('main .prose-cb a')].map((a) => a.getAttribute('href')))"),
    "a progress bar": ("own", "/p/acme--found/notebook/bar", "() => !/0\\/2/.test(document.querySelector('main').innerText)"),
    "a note's front matter": ("own", "/p/acme--found/note/front", "() => !/My title/.test(document.querySelector('main .prose-cb').innerText)"),
}


#: Those not mended yet
OPEN = {"a progress bar", "a note's front matter"}


def _until_mended(bug):
    """The mark of a test of a bug that is still there: taken away with the fix, or the test fails for passing."""
    return pytest.mark.xfail(bug in OPEN, strict=True, raises=AssertionError, reason="found on 2026-12-27")


@pytest.mark.parametrize("bug", [pytest.param(bug, marks=_until_mended(bug)) for bug in FOUND])
def test_what_opening_pages_found(found, browser, bug):
    which, page, holds = FOUND[bug]
    reader = _Reader(browser, 1280, "light")
    try:
        reader.open(found[which], page)
        assert reader.page.evaluate(holds)
    finally:
        reader.context.close()


def test_a_link_to_a_heading_brings_it_into_view(found, browser):
    """Links of a table of contents did nothing where the heading begins with a number or has a letter past ASCII; one to another note opened its top."""
    reader = _Reader(browser, 1280, "light")
    page = reader.page
    in_view = """(words) => { const h = [...document.querySelectorAll('main .prose-cb h2')].find((h) => h.innerText === words);
        const at = h && h.getBoundingClientRect(); return !!at && at.top >= 0 && at.bottom <= innerHeight; }"""
    page.set_viewport_size({"width": 1280, "height": 300})
    for link, heading in {"Introduction": "1. Introduction", "Résumé": "Résumé", "the costs": "2. Costs"}.items():
        reader.open(found["own"], "/p/acme--found?tab=readme")
        page.evaluate("window.scrollTo(0, 0)")
        assert not page.evaluate(in_view, heading)
        page.locator("main .prose-cb a", has_text=re.compile(f"^{link}$")).click()
        page.wait_for_function(in_view, arg=heading, timeout=5_000)
        page.wait_for_timeout(300)
        assert page.evaluate(in_view, heading), f"{heading} did not stay in view"
    page.go_back()
    page.wait_for_function("/tab=readme/.test(location.hash)")
    # and the address itself, as a new tab or a copied link opens it
    reader.open(found["own"], "/p/acme--found/note/front?at=2-costs")
    page.wait_for_function(in_view, arg="2. Costs", timeout=5_000)
    reader.context.close()


@pytest.mark.parametrize("which", ["own", "catalog"])
def test_a_chart_whose_plotly_is_beside_it_is_drawn(found, browser, which):
    reader = _Reader(browser, 1280, "light")
    try:
        reader.open(found[which], "/p/acme--found/chart/pie")
        reader.page.wait_for_timeout(500)
        assert not reader.look()
        drawn = "() => !!document.querySelector('.js-plotly-plot .slice')"
        assert reader.page.evaluate(drawn) or reader.page.frames[-1].evaluate(drawn)
    finally:
        reader.context.close()
