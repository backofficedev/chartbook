"""Three projects in a row: `bank/macro` has the data, `bank/mid` reads it, and `bank/top` reads `bank/mid` alone.

How far each command walks into the other two is one rule: what a project names and pins is checked, and what lies behind that is its
owner's matter and fails nothing here. Each test goes over a class: every way that a claim reaches an asset of `bank/mid`, and every way to pin it.
"""

from __future__ import annotations

import re
import subprocess
import warnings
from datetime import date
from pathlib import Path

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import audit
from chartbook.cli import main

MACRO = """\
[project]
id = "bank/macro"
name = "Macro"

[dataframes.rates]
path = "./_data/rates.parquet"
date_col = "date"
sources = ["FRED"]
docs = "Rates."
series.ten = { name = "10-year", unit = "pct" }
"""
MID = """\
[project]
id = "bank/mid"
name = "Mid"

[dependencies]
"bank/macro" = {}

[dataframes.spreads]
path = "./_data/spreads.parquet"
date_col = "date"
depends_on = ["bank/macro:dataframe/rates"]
docs = "Spreads."
series.ten = { name = "10-year", unit = "pct" }

[claims.peak]
name = "Peak"
body = "It peaked at [2.1%](#peak)."
depends_on = ["bank/macro:dataframe/rates"]
data.peak = { value = 2.1, unit = "pct" }

[charts.drawn]
name = "Drawn"
path = "./drawn.html"
depends_on = ["bank/macro:dataframe/rates"]
docs = "Drawn."

[charts.written]
name = "Written"
data = "bank/macro:dataframe/rates"
y = ["ten"]
docs = "Written."

[tables.fit]
name = "Fit"
path = "./fit.tex"
data_path = "./fit.toml"
depends_on = ["bank/macro:dataframe/rates"]
docs = "Fit."
"""
#: Each way that a claim comes from an asset of another project: the asset, and what the claim says
REACHED = {
    "cites a claim": ("claim/peak", 'body = "It peaked at [2.1%](cb:bank/mid:claim/peak#peak)."'),
    "derives from a claim": ("claim/peak", 'body = "It peaked."\ndepends_on = ["bank/mid:claim/peak"]'),
    "shows a drawn chart": ("chart/drawn", 'body = "Look.\\n\\n![Drawn](cb:bank/mid:chart/drawn)"'),
    "shows a written chart": ("chart/written", 'body = "Look.\\n\\n![Written](cb:bank/mid:chart/written)"'),
    "cites a point": ("chart/written", 'body = "It was [1.0%](cb:bank/mid:chart/written#ten/2020-01-01)."'),
    "derives from a chart": ("chart/drawn", 'body = "It rose."\ndepends_on = ["bank/mid:chart/drawn"]'),
    "derives from a table": ("table/fit", 'body = "It fits."\ndepends_on = ["bank/mid:table/fit"]'),
    "derives from a dataframe": ("dataframe/spreads", 'body = "It is wide."\ndepends_on = ["bank/mid:dataframe/spreads"]'),
}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _typed(folder: Path, *words: str, code: int = 0) -> str:
    done = CliRunner().invoke(main, [*words, "--project-dir", str(folder)])
    assert done.exit_code == code, done.output
    return done.output


def _commit(folder: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    subprocess.run(["git", "add", "-A"], cwd=folder, check=True)
    subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.org", "commit", "-qm", "x", "--allow-empty"], cwd=folder, check=True)


def _data(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"date": [date(2020, month, 1) for month in range(1, 13)], "ten": [1 + n / 10 for n in range(12)]}).write_parquet(path)


@pytest.fixture(scope="module")
def upstream(tmp_path_factory) -> Path:
    """The folder of `bank/macro` and `bank/mid`, each with a snapshot in the store beside them. No test writes to them."""
    root = tmp_path_factory.mktemp("in_a_row")
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("CHARTBOOK_TRUST", "all")
        patched.setenv("CHARTBOOK_STORE", str(root / "store"))
        for name, toml in (("macro", MACRO), ("mid", MID)):
            folder = root / name
            _write(folder / "chartbook.toml", toml)
            _write(folder / "README.md", f"# {name}\n")
            _data(folder / ("_data/rates.parquet" if name == "macro" else "_data/spreads.parquet"))
            if name == "mid":
                _write(folder / "drawn.html", "<html><body>drawn</body></html>\n")
                _write(folder / "fit.tex", "x & 0.5\n")
                _write(folder / "fit.toml", "beta = { value = 0.5, se = 0.1 }\n")
                _commit(folder)
                _typed(folder, "run")
            _commit(folder)  # with its chartbook.lock, which a git dependency has to have
            _typed(folder, "snapshot", "--as-is")
    return root


@pytest.fixture(params=["store", "path", "git"])
def top(upstream, tmp_path, monkeypatch, request):
    """Makes `bank/top` with a claim, over a `bank/mid` that is named in one of the ways there are."""
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.setenv("CHARTBOOK_STORE", str(upstream / "store"))
    mid = upstream / "mid"
    named = {"store": "{}", "path": f"{{ path = '{mid.as_posix()}' }}", "git": f"{{ git = '{mid.as_uri()}' }}"}[request.param]

    def make(claim: str, policy: str = "") -> Path:
        folder = tmp_path / "top"
        _write(folder / "chartbook.toml", f'[project]\nid = "bank/top"\nname = "Top"\n\n[dependencies]\n"bank/mid" = {named}\n\n[claims.up]\nname = "Up"\n{claim}\n{policy}')
        _write(folder / "README.md", "# Top\n")
        _write(folder / ".gitignore", "_output/\n")
        _commit(folder)
        _typed(folder, "lock", "inputs")
        return folder

    return make


@pytest.mark.parametrize("how", REACHED)
def test_what_lies_behind_a_dependency_is_where_the_tree_ends_and_fails_nothing(top, how):
    """`audit` failed wherever a claim cited or showed what is made from a third project's data, and named a command that no project can obey."""
    asset, claim = REACHED[how]
    folder = top(claim)
    for words in (("run", "--check"), ("audit",), ("audit", "claim/up"), ("lineage", "--check"), ("review", "ls")):
        said = _typed(folder, *words)
        assert "could not be read" not in said
        assert set(re.findall(r"lock inputs --update (\S+)", said)) <= {"bank/mid"}, said
    tree = _typed(folder, "audit", "claim/up")
    assert f"bank/mid:{asset}" in tree and re.search(r"bank/macro:dataframe/rates +· read by bank/mid, not by this project", tree), tree
    assert "bank/macro" not in _typed(folder, "audit")


def test_a_name_that_this_project_writes_wrong_still_fails(top):
    """What the rule lets through is another project's: a typed `depends_on` of what the dependency does not declare is this one's."""
    folder = top('body = "It peaked."')
    toml = (folder / "chartbook.toml").read_text(encoding="utf-8")
    _write(folder / "chartbook.toml", toml + 'depends_on = ["bank/mid:dataframe/spreds"]\n')
    said = _typed(folder, "audit", "claim/up", code=1)
    assert "bank/mid:dataframe/spreds" in said


#: A rule for every kind of asset, of how it is made, and one of what a claim says
EVERY_RULE = """
[[policy.reviews]]
kinds = ["claim", "chart", "table", "dataframe"]
scope = "method"

[[policy.reviews]]
kinds = ["claim"]
scope = "text"
"""


@pytest.mark.parametrize("how", REACHED)
def test_every_command_asks_for_the_same_reviews_and_each_can_be_given(top, how):
    """The audit asked for a method review of a dependency's chart that a claim only showed: `review ls` did not list it, and `review add` refused it."""
    folder = top(REACHED[how][1], EVERY_RULE)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        by_audit = {(one.asset, one.review_rule["scope"]) for one in audit.audit_assets(folder).policy_violations}
        by_list = {(one.asset, one.review_rule["scope"]) for one in audit.reviews_of(folder)[3]}
    assert by_audit == by_list and ("bank/top:claim/up", "text") in by_audit
    listed = _typed(folder, "review", "ls")
    _typed(folder, "run", "--check", code=1)
    _typed(folder, "audit", code=1)
    for asset, scope in sorted(by_audit):
        shown = audit._here(asset, "bank/top")
        assert shown in listed
        _typed(folder, "review", "add", shown, "--scope", scope, "--verdict", "approved", "--set", "reviewer=ann", "--set", "reviewer_type=ai")
    _typed(folder, "run", "--check")
    _typed(folder, "audit")
