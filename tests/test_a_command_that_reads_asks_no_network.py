"""A command that only reads uses what is on this computer: it fetches no repository, and says what it could not look at and how to get it.

`chartbook review ls`, a list, cloned the repository of a git dependency, and `audit`, which had failed before it, passed after it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import sourcing
from chartbook.cli import main
from tests.every_command import READS, _warnings_said
from tests.fixtures import remove_tree
from tests.test_text_charts_over_a_dependency import CHART, RATES, _commit, _rates, _typed, _write, sandbox  # noqa: F401 - a fixture

THEIRS = '\n[claims.level]\nname = "Level"\nbody = "At [1.5](#rate)."\ndata.rate = 1.5\ndepends_on = ["dataframe/rates"]\n'
OURS = """
[claims.high]
name = "High"
body = "Rates were at [1.5](#at), as [they say](cb:bank/macro:claim/level) and [the chart](cb:chart/mine) shows."
data.at = 1.5
depends_on = ["bank/macro:claim/level", "bank/macro:dataframe/rates"]
[policy.dependencies]
reviews = "adopt"
[[policy.reviews]]
kinds = ["claim"]
scope = "method"
label = "Somebody read how it is made"
match = { reviewer = "lee" }
"""
#: What each command that only reads is typed with here, by its name in tests/every_command.py
TYPED = {
    "audit": ["", "claim/high", "--json", "--impact claim/high"], "charts get": ["chart/mine#ten/2020-01-01"], "claims audit": [""], "claims check-tex": ["paper.tex"],
    "claims show": ["claim/high"], "claims unlinked": [""], "lineage": ["", "--check", "--rehash --check"], "lock": ["--check"], "lock inputs": ["--check"],
    "lock outputs": ["--check"], "review ls": ["", "--json"], "run": ["--check"],
    **{f"ls {kind}": [""] for kind in ("dataframes", "charts", "claims", "tables", "models", "notes", "files", "notebooks")},
}
#: Those that read no dependency of the project: its pages, a store, a file of the person's, or what one asset of its own holds
READS_NO_DEPENDENCY = ("catalog", "ls pipelines", "ls versions", "docs open", "index diff", "ls stores", "push", "store", "tables", "trust", "upgrade", "search", "claims get")
#: They give the data of an asset that the person names, and get it where it is not here, as `data.load` does
GIVES_WHAT_IS_NAMED = ("data get-", "get-docs", "path")


def _asked_of(line: list):
    """A command as a person types it, whose warnings are printed (pytest keeps them to itself)."""
    with _warnings_said():
        return CliRunner().invoke(main, line)


@pytest.fixture
def cloned(sandbox, monkeypatch):  # noqa: F811
    """A project over a git dependency as it is on another computer: cloned with its lockfile and its pages, with nothing of the dependency there."""
    monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(sandbox / "cache"))
    monkeypatch.setenv("CHARTBOOK_STORE", str(sandbox / "no_store"))
    rates = _rates(sandbox / "rates", RATES[: RATES.index("[charts.theirs]")] + THEIRS)
    _typed(rates, "review", "add", "claim/level", "--scope", "method", "--verdict", "approved", "--set", "reviewer=lee", "--set", "reviewer_type=ai")
    _commit(rates)
    study = sandbox / "study"
    _write(study / "chartbook.toml", f"[project]\nid = \"bank/study\"\ntex_files = [\"paper.tex\"]\n[dependencies]\n\"bank/macro\" = {{ git = '{rates.as_uri()}' }}\n" + CHART.format(at="bank/macro:") + OURS)
    _write(study / "paper.tex", "Rates were at \\cbcheck{1.5}{claim/high#at}.\n")
    _write(study / "README.md", "# Study\n")
    _write(study / ".gitignore", "_output/\n")
    _commit(study)
    _typed(study, "run")
    _typed(study, "review", "add", "claim/high", "--scope", "method", "--verdict", "approved", "--set", "reviewer=lee", "--set", "reviewer_type=ai")
    _commit(study)
    assert ": OK (" in _typed(study, "run", "--check")
    remove_tree(sandbox / "cache")
    if (sandbox / "no_store").is_dir():
        remove_tree(sandbox / "no_store")
    sourcing._read.clear()
    return study


@pytest.fixture
def asked(monkeypatch):
    """Each git command that goes to a repository elsewhere: refused, as with no network."""
    found, ran = [], subprocess.run

    def run(command, *args, **kwargs):
        words = [str(word) for word in command] if isinstance(command, (list, tuple)) else str(command).split()
        gone = [word for word in ("fetch", "clone", "ls-remote", "pull") if word in words]
        if words and Path(words[0]).stem == "git" and gone:
            found.append(" ".join(words))
            return subprocess.CompletedProcess(command, 128, "", "fatal: no network")
        return ran(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    return found


def test_every_command_that_reads_is_typed_here_or_reads_no_dependency():
    names = {name for line in READS for name in [line.args.partition(" --")[0]]}
    left = {name for name in names if not any(name == one or name.startswith(f"{one} ") for one in TYPED) and name != "ls" and not name.startswith((*READS_NO_DEPENDENCY, *GIVES_WHAT_IS_NAMED))}
    assert not left, "Say in TYPED what to type of it over a git dependency"


@pytest.mark.parametrize("typed", [f"{name} {words}".strip() for name, each in TYPED.items() for words in each])
def test_a_command_that_only_reads_fetches_nothing(cloned, asked, monkeypatch, typed):
    monkeypatch.chdir(cloned)
    done = CliRunner().invoke(main, typed.split())
    assert done.exception is None or isinstance(done.exception, SystemExit), done.exception
    assert done.exit_code in (0, 1), done.output
    assert not asked, f"chartbook {typed} went to the network: {asked[0]}"
    assert not [one for one in (cloned.parent / "cache").rglob("HEAD")], "it put a repository in the cache"


@pytest.mark.parametrize("typed", ["review ls", "audit", "run --check"])
def test_it_says_what_it_could_not_look_at_and_the_command_that_gets_it(cloned, typed):
    """And then that command is typed, and it is looked at."""
    line = [*typed.split(), "--project-dir", str(cloned)]
    said = _asked_of(line)
    fetch = f"  chartbook lock inputs --project-dir {cloned}"
    assert "bank/macro" in said.output and fetch in said.output, said.output
    assert "needs a" not in said.output and "need a" not in said.output, said.output  # nobody is asked to review what was reviewed
    assert said.exit_code == (1 if typed == "audit" else 0), said.output
    locked = (cloned / "chartbook.lock").read_bytes()
    _typed(cloned, "lock", "inputs")
    assert (cloned / "chartbook.lock").read_bytes() == locked
    sourcing._read.clear()
    after = _asked_of(line)
    assert after.exit_code == 0 and fetch not in after.output and "could not be" not in after.output, after.output


@pytest.mark.parametrize("typed", ["run", "charts draw", "docs build -f", "snapshot --as-is"])
def test_what_builds_gets_what_it_needs(cloned, typed):
    """With the data here and the repository not, as where the cache was emptied: what the dependency calls its series is fetched, as before."""
    _typed(cloned, "run")
    _commit(cloned)
    remove_tree(cloned.parent / "cache")
    sourcing._read.clear()
    _typed(cloned, *typed.split())
    if typed != "run":  # which finds nothing to do
        assert list((cloned.parent / "cache").rglob("HEAD"))
