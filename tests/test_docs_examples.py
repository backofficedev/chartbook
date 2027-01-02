"""What the documents show of a chart or a claim works as it stands: each example is drawn or checked, on data made up from the names it uses.

An example that is refused is the first thing that a reader, or an assistant,
copies. Every ``toml`` block is read, each key that stands commented out in a
chart is tried too, and the one-line forms in the text are read as a manifest
reads them. Keep an example whole: what it names of other assets is made here.
"""

import json
import re
import sys
import warnings
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from chartbook import formulas, shown, textcharts
from chartbook.check import run_checks
from chartbook.manifest import load_manifest

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[1]
PAGES = sorted(
    page
    for page in [
        *(ROOT / "docs_src").rglob("*.md"), *(ROOT / "src/chartbook/skills").glob("*.md"),
        *(ROOT / name for name in ("src/chartbook/agents_section.md", "llm/llms.txt", "llm/llms-full.txt", "README.md")),
    ]
    if not {"apidocs", "_build", "design"} & set(page.relative_to(ROOT).parts)  # a design is of what may never be built
)
BLOCK = re.compile(r"^( *)```toml[^\n]*\n(.*?)^ *```", re.S | re.M)
COMMENTED = re.compile(r"# ((?:type|y_scale|pivot|shade|x|y2?) = .*)")
INLINE = re.compile(r"`((?:y2?(?:\.\w+)?|shade|x|shown_by) = [^`\n]+)`")
MONTHS = pl.date_range(date(2018, 1, 1), date(2026, 12, 1), "1mo", eager=True)


def _variants(block: str):
    """The block, and again with each commented-out key of a chart in force; without its `y2` where the comment says that the key refuses one."""
    yield "", block
    lines = block.split("\n")
    for at, line in enumerate(lines):
        if said := COMMENTED.match(line):
            others = [one for one in lines[:at] if not (re.search(r"refuses.*\by2\b", said[1]) and re.match(r"y2\b", one))]
            yield said[1].split(" = ")[0], "\n".join([*others, said[1], *lines[at + 1:]])


def _examples(table: str, wanted):
    """Each table of a kind that the documents write, once, by the page and line where it stands first."""
    seen = set()
    for page in PAGES:
        text = page.read_text(encoding="utf-8")
        for found in BLOCK.finditer(text):
            block = re.sub(f"(?m)^{found[1]}", "", found[2])
            for key, written in _variants(block):
                entries = tomllib.loads(written).get(table)
                for name, entry in entries.items() if isinstance(entries, dict) else ():
                    if not isinstance(entry, dict) or not wanted(entry):
                        continue
                    own = _tables_of(written, table, name)
                    if own not in seen:
                        seen.add(own)
                        line = text[: found.start()].count("\n") + 1
                        yield pytest.param(written, name, id=f"{page.name}:{line}:{name}" + (f":{key}" if key else ""))


def _tables_of(block: str, table: str, name: str) -> str:
    """The lines of one asset, with its own sub-tables. Another project's data are this one's here."""
    parts = re.split(r"(?m)^(?=\[)", block)
    return "".join(one for one in parts if re.match(rf"\[{table}\.\"?{re.escape(name)}\"?[.\]]", one))


def _project(folder: Path, text: str) -> Path:
    (folder / "chartbook.toml").write_text('[project]\nid = "a/b"\nname = "B"\n\n' + text, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# B\n", encoding="utf-8", newline="\n")
    return folder


def _frame(spec: textcharts.Spec) -> pl.DataFrame:
    """Data with each name that a chart uses."""
    keys = {line.key for line in spec.lines if not line.formula} if spec.pivot else set()
    names = set()
    for line in spec.lines:
        names |= set(formulas.names(formulas.parse(line.formula))) - keys if line.formula else {line.column}
    at = spec.x or "date"
    x = ["a", "b", "c"] if spec.type == "bar" and spec.x else MONTHS
    # Each name lies above the next, so that a difference is above 0 and has a logarithm
    made = {name: [10.0 * high + i % 5 for i in range(len(x))] for high, name in enumerate(sorted(names, reverse=True), 1)}
    if spec.pivot:
        return pl.concat([pl.DataFrame({at: x, spec.pivot.on: name, spec.pivot.values: values}) for name, values in made.items()])
    return pl.DataFrame({at: x, **made})


@pytest.mark.parametrize("block, name", _examples("charts", textcharts.is_text))
def test_a_chart_that_the_documents_write_is_drawn(block, name, tmp_path):
    written = tomllib.loads(block)
    textcharts.expand(written)
    spec = textcharts.read_spec(name, written["charts"][name])
    data = spec.data.split("/")[-1]
    _frame(spec).write_parquet(tmp_path / "data.parquet")
    text = f'[dataframes.{data}]\npath = "data.parquet"\ndate_col = "{spec.x or "date"}"\n'
    for key, series in written.get("dataframes", {}).get(data, {}).get("series", {}).items():
        said = ", ".join(f'{word} = "{series[word]}"' for word in ("column", "name", "unit") if word in series)
        text += f"series.{key} = {{ {said} }}\n"
    for shade in spec.shade:
        if shade.data:
            pl.DataFrame({shade.start: [date(2020, 2, 1)], shade.end: [date(2020, 4, 1)]}).write_parquet(tmp_path / "shade.parquet")
            text += f'[dataframes.{shade.data.split("/")[-1]}]\npath = "shade.parquet"\n'
    chart = re.sub(r'"[\w./-]+:dataframe/', '"dataframe/', _tables_of(block, "charts", name))
    textcharts.draw(_project(tmp_path, f"{text}\n{chart}"))
    assert all((tmp_path / one).is_file() for one in textcharts.paths_of(name))


def _pieces() -> list:
    """The pieces of a chart or a claim without its table, each once: a one-line form within the text, such as `y.bps = { ... }`, and a block of such lines. One that an ellipsis cuts short is left out."""
    seen = {}
    for page in PAGES:
        if page.name == "changelog.md":  # of the versions as they were
            continue
        text = page.read_text(encoding="utf-8")
        blocks = [(one.start(), re.sub(f"(?m)^{one[1]}", "", one[2])) for one in BLOCK.finditer(text)]
        for at, said in [*((one.start(), one[1]) for one in INLINE.finditer(text)), *((at, one) for at, one in blocks if re.match(r"y2?\b|shade|pivot|shown_by", one))]:
            if "..." not in said:
                line = text[:at].count("\n")
                pivoted = any("pivot" in one for one in text.split("\n")[max(0, line - 8): line + 1])
                seen.setdefault(said, pytest.param(said, pivoted, id=f"{page.name}:{line + 1}:{said.splitlines()[0]}"))
    return list(seen.values())


@pytest.mark.parametrize("said, pivoted", _pieces())
def test_a_piece_of_a_chart_or_a_claim_is_read(said, pivoted):
    """Beside a `pivot`, where the lines before it are of one."""
    entry = tomllib.loads(said)
    if "shown_by" in entry:
        return shown.check_entry(entry)
    if "x" in entry and not isinstance(entry["x"], str):
        entry = {"shade": [{"label": "Recession", **entry}]}
    chart = {"c": {"name": "C", "data": "dataframe/d", **({} if "y" in entry else {"y": ["a"]}), **entry}}
    if pivoted:
        chart["c"]["pivot"] = {"on": "country", "values": "value"}
    textcharts.expand({"charts": chart})
    textcharts.read_spec("c", chart["c"])


@pytest.mark.parametrize("block, name", _examples("claims", lambda entry: "body" in entry))
def test_a_claim_that_the_documents_write_is_checked(block, name, tmp_path):
    """Its words against the values that they say, and each chart that it shows, as a chart written as text, within its limits."""
    entry = tomllib.loads(block)["claims"][name]
    text, values = "", []
    for words, part in re.findall(r"\[([^]]+)\]\(#(\w+)\)", entry["body"]):
        number = re.fullmatch(r"(-?[\d.]+)%", words)
        values.append(f'[{part}]\nvalue = {number[1]}\nunit = "pct"\n' if number else f'[{part}]\nvalue = "{words}"\n')
    if values:
        file = tmp_path / entry.get("data_path", "values.toml")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("\n".join(values), encoding="utf-8", newline="\n")
    charts = {one for one in re.findall(r"chart/(\w+)", str(entry))}
    # The points that it cites, each with the value that the text says
    cited = {(line, date.fromisoformat(day)): float(said) for said, line, day in re.findall(r"\[(-?[\d.]+)%\]\(cb:chart/\w+#(\w+)/([\d-]+)\)", entry["body"])}
    lines = sorted({line for line, _ in cited}) or ["a"]
    if charts:
        pl.DataFrame({"date": MONTHS, **{line: [cited.get((line, day), float(i % 7)) for i, day in enumerate(MONTHS)] for line in lines}}).write_parquet(tmp_path / "d.parquet")
        text += '[dataframes.d]\npath = "d.parquet"\ndate_col = "date"\n'
    for chart in sorted(charts):
        text += f'[charts.{chart}]\nname = "C"\ndata = "dataframe/d"\ny = {json.dumps(lines)}\n'
    claim = re.sub(r"(?m)^depends_on = .*\n", "", _tables_of(block, "claims", name))
    folder = _project(tmp_path, text + claim)
    textcharts.draw(folder)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        problems = run_checks(load_manifest(folder), folder, allow_untracked=True)
    assert not [f"{one.field}: {one.message}" for one in problems]


def test_the_examples_are_found():
    """A change of the fence or of a heading does not empty the tests above."""
    drawn = [one.id for one in _examples("charts", textcharts.is_text)]
    for page in ("getting-started.md", "a-whole-paper.md", "configuration.md", "llms-full.txt"):
        assert any(one.startswith(page) for one in drawn), page
    assert {one.rsplit(":", 1)[1] for one in drawn} >= {"type", "y_scale", "pivot", "shade"}
    assert sum("shown_by" in tomllib.loads(one.values[0])["claims"][one.values[1]] for one in _examples("claims", lambda entry: "body" in entry)) >= 2
