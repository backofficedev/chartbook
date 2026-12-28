"""What the tests that open sites in a real browser share: the browser, and a pipeline whose names and texts are chosen to break a page.

``tests/test_sites_in_a_browser.py`` opens a React site's pages, ``tests/test_sphinx_and_mkdocs_in_a_browser.py`` the others'.
Importing this skips the file that does so where Playwright is missing.
"""

import base64
import json
import os
import subprocess

import pytest
from click.testing import CliRunner


def cannot_run(why):
    """Skips every test here, or stops the run where they are required: a job that skipped them would pass, and look at no page."""
    if os.environ.get("CHARTBOOK_BROWSER_TESTS") == "required":
        pytest.exit(f"CHARTBOOK_BROWSER_TESTS=required, and {why}", returncode=1)
    pytest.skip(why, allow_module_level=True)


try:
    from playwright import sync_api
except ImportError:
    cannot_run("Playwright is not installed: uv run --with playwright pytest")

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


def chartbook(folder, line, writer="react"):
    from chartbook.cli import main

    with pytest.MonkeyPatch.context() as here:
        here.chdir(folder)
        here.setenv("CHARTBOOK_SITE_WRITER", writer)
        here.delenv("CHARTBOOK_SITE_THEME", raising=False)
        result = CliRunner().invoke(main, line.split())
    assert result.exit_code == 0, f"chartbook {line}: {result.output}"


def commit(folder, said):
    subprocess.run(["git", "add", "-A"], cwd=folder, check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "-qm", said], cwd=folder, check=True, capture_output=True)


def pipeline(folder):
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
    commit(folder, "first <b> & commit")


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
            cannot_run(f"no browser opens: {'; '.join(tried)}")
        yield opened
        opened.close()
