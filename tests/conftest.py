"""
Shared pytest fixtures for integration testing.
"""

import functools
import json
import os
import re
import shutil
import tempfile
from datetime import date
from pathlib import Path

import pytest

from tests.fixtures import (
    THE_DAY,
    create_catalog_project,
    create_invalid_toml_project,
    create_pipeline_project,
)


def pytest_configure(config):
    """On Windows, make each test's folder in a short one of this run's own.

    pytest's own, ``%TEMP%\\pytest-of-<user>\\pytest-<n>\\``, takes 64
    characters before a test's name, and a catalog's version pages under
    it go past the 260 Windows takes: a test then fails for where it ran.
    A run given ``--basetemp`` keeps it, and so does a worker of a run on
    several cores, which is handed its folder by the run that started it.
    What the folder is, and why also where long paths are on:
    :func:`tests.fixtures.short_base_folder`.
    """
    from tests.fixtures import short_base_folder

    os.environ.setdefault("MPLBACKEND", "Agg")
    # matplotlib lists the computer's fonts once for each home folder, which takes seconds, and every test has a
    # home of its own: one list for the whole run, and for the workers and the commands that it starts
    if "MPLCONFIGDIR" not in os.environ:
        os.environ["MPLCONFIGDIR"] = tempfile.mkdtemp(prefix="chartbook-fonts-")
        config.add_cleanup(functools.partial(shutil.rmtree, os.environ["MPLCONFIGDIR"], ignore_errors=True))
    # The day of the whole run, which each worker of a run on several cores is handed by the run that started it
    os.environ.setdefault(THE_DAY, date.today().isoformat())  # noqa: DTZ011 - the day it is here

    if config.option.basetemp:
        return
    folder = short_base_folder(os.name == "nt", bool(getattr(config.option, "numprocesses", None)))
    if folder is not None:
        config.option.basetemp = folder


def pytest_collection_modifyitems(config, items):
    """With ``CHARTBOOK_TEST_SHARD=i/n``, only the test files of shard *i* of *n*: CI splits Windows, its slowest runner, across several.

    A file's shard is fixed by its path, so its fixtures of a module or a class
    are made in one shard only, and every worker of a run on several cores
    collects the same tests. Unset, every test runs.
    """
    import zlib

    if os.name == "nt":
        for item in items:
            if item.get_closest_marker("posix"):
                item.add_marker(pytest.mark.skip(reason="its build line is read by a POSIX shell alone"))

    said = os.environ.get("CHARTBOOK_TEST_SHARD", "").strip()
    if not said:
        return
    which, _, count = said.partition("/")
    which, count = int(which), int(count)
    if not 1 <= which <= count:
        raise pytest.UsageError(f"CHARTBOOK_TEST_SHARD={said}: give i/n with 1 <= i <= n")
    kept, left = [], []
    for item in items:
        path = item.nodeid.split("::", 1)[0].replace("\\", "/")
        (kept if zlib.crc32(path.encode()) % count == which - 1 else left).append(item)
    if left:
        config.hook.pytest_deselected(items=left)
        items[:] = kept


@pytest.fixture(scope="session", autouse=True)
def _keep_the_run_out_of_the_real_store(tmp_path_factory):
    """Scratch folders for the whole run: what a fixture of a class, a module or the session is given.

    Such a fixture is set up before the test's own scratch folders are
    (:func:`_keep_out_of_the_real_store`), and ran with this machine's own
    settings and cache until this was here: one of them builds a site.
    """
    from tests.fixtures import kept_out_of_home, remove_tree

    scratch = tmp_path_factory.mktemp("chartbook_home_of_the_run")
    with kept_out_of_home(scratch):
        yield
    try:
        remove_tree(scratch)
    except OSError:
        pass


@pytest.fixture(scope="session", autouse=True)
def _the_day_does_not_turn():
    """The day that a store's note says it was last used on is the day the run began, for the whole run.

    A note is written again on the first use of a new day, by commands that write nothing else (``chartbook path``,
    ``chartbook run --frozen``), and ``chartbook store ls`` says the day. A run that went past midnight had tests
    fail that compare what a command writes or says with what it did a moment before, or with a scratch computer
    made before midnight. A test of the day itself puts its own in the place of :func:`chartbook.store.today`, and
    one that compares a note's day asks that function, by ``store.today()``, never ``date.today()``.
    """
    from chartbook import store

    day = os.environ[THE_DAY]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, "today", lambda: day)
        yield


@pytest.fixture(scope="session", autouse=True)
def _a_page_names_only_files_its_site_has():
    """Every React site that any test builds in this process is asked whether each file its pages name is there.

    A chart, a picture or a download that the site did not have was a page with a hole in it, found by a person
    (23 bugs, in one kind of page after another). A test that is about something else finds the next.
    """
    import re
    from unittest import mock
    from urllib.parse import unquote

    from chartbook.writers.react import DATA_FILE, ReactWriter

    a_file = re.compile(r"(_files|_static|versions|data/charts|data/notebooks)/[^\s<>\"]+\.\w+(#.*)?")
    write = ReactWriter.write

    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, (dict, list)):
            for one in value.values() if isinstance(value, dict) else value:
                yield from strings(one)

    def checked(self, html_dir, *args, **kwargs):
        result = write(self, html_dir, *args, **kwargs)
        # Of the site as it was written, and not of what the writer thinks it named
        said = (Path(html_dir) / DATA_FILE).read_text(encoding="utf-8")
        site = json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))
        named = {unquote(one.split("#")[0].split("?")[0]) for one in strings(site) if a_file.fullmatch(one)}
        named |= {f"data/charts/{view['key']}.js" for view in site["records"] if view.get("figure")}
        named |= {f"data/notebooks/{view['key']}.js" for view in site["records"] if view.get("cells")}
        missing = sorted(file for file in named if not (Path(html_dir) / file).is_file())
        assert not missing, f"The site's pages name {len(missing)} file(s) that it does not have: {missing[:5]}"
        return result

    with mock.patch.object(ReactWriter, "write", checked):
        yield


#: What the running test says of the dead links of its own project (``@pytest.mark.a_dead_link``)
_dead_on_purpose: list = []


#: Whether this run is CI's, read before a test sets the variable otherwise
_IN_CI = os.environ.get("CI", "").strip().lower() in ("1", "true")


def skipped_for_what_ci_should_have(reason: str) -> bool:
    """Whether a test was skipped because a library or a program is missing that uv.lock or a runner brings.

    A dependency that is dropped, or renamed, skips its tests on every
    computer from then on, and the run stays green. LaTeX is on no runner,
    and Playwright on one job's, which stops without it (``tests/browsing.py``).
    """
    return bool(re.search(r"could not import|\bnot installed", reason)) and not re.search(r"playwright|latex", reason, re.IGNORECASE)


def _not_skipped_unseen(report):
    if _IN_CI and report.skipped and isinstance(report.longrepr, tuple) and skipped_for_what_ci_should_have(report.longrepr[2]):
        report.outcome = "failed"
        report.longrepr = f"{report.longrepr[2]}\nCI has to have it: a test skipped there looks at nothing, on every change from now on."
    return report


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector):
    return _not_skipped_unseen((yield))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    return _not_skipped_unseen((yield))


#: Whether the running test says that its build line is for a POSIX shell alone (``@pytest.mark.posix``)
_for_posix: list = []


def pytest_runtest_setup(item):
    _dead_on_purpose[:] = [text for mark in item.iter_markers("a_dead_link") for text in mark.args]
    _for_posix[:] = [True] if item.get_closest_marker("posix") else []


@pytest.fixture(scope="session", autouse=True)
def _a_build_line_is_one_that_windows_reads_too():
    """A build line that cmd.exe reads another way, in a test with no ``@pytest.mark.posix``, fails it on every system.

    It passed here and failed on Windows alone, half an hour into CI: a
    line with ``$(basename "$PWD")`` in it, of another test's, which had
    the mark.
    """
    from chartbook import run

    ran = run._to_its_end

    def looked_at(command, **how):
        if isinstance(command, list) and "-c" in command and not _for_posix:
            why = _read_by_sh_alone(command[-1])
            if why:
                pytest.fail(f"cmd.exe reads {why} of the build line {command[-1]!r} another way: write one that both read, or mark the test @pytest.mark.posix")
        return ran(command, **how)

    run._to_its_end = looked_at
    yield
    run._to_its_end = ran


def _read_by_sh_alone(line: str) -> str:
    """What of a build line cmd.exe reads another way; "" where nothing is."""
    bare = re.sub(r'"[^"]*"', '""', line)  # what is in double quotes is one word to both, but for a $
    found = re.search(r"\$[\w({?]|`", line) or re.search(r"'|;|\\$|\{\w*,|/dev/null|\bmkdir -p\b|^\s*(?:export|set -\w)\b", bare, re.M)
    return repr(found.group(0)) if found else ""


@pytest.fixture(scope="session", autouse=True)
def _a_link_leads_somewhere():
    """The same of every Sphinx and MkDocs site: each link, picture, frame, script and anchor of its pages is asked for.

    Both tools warn of a link in their own Markdown, and of none that ChartBook writes as HTML: 23 bugs were links
    and pictures that led nowhere, each found by a person who clicked. A test whose project has a dead link of its
    own on purpose says ``@pytest.mark.a_dead_link("what is in it", ...)``.
    """
    from unittest import mock

    from chartbook import build_docs
    from tests.links_of_a_site import assert_whole

    write = build_docs._write_index  # the last thing a build does

    def checked(manifest, _docs_dir, output_dir, *args, **kwargs):
        write(manifest, _docs_dir, output_dir, *args, **kwargs)
        if (Path(output_dir) / "index.html").is_file() and not (Path(output_dir) / "site.js").is_file():
            assert_whole(output_dir, _dead_on_purpose)

    with mock.patch.object(build_docs, "_write_index", checked):
        yield


@pytest.fixture(scope="session", autouse=True)
def _answers_in_json():
    """Every document that any test has ChartBook print with ``--json`` in this process, held to the shapes it is written down with."""
    from unittest import mock

    from chartbook import _answers
    from chartbook._answer_shapes import wrong_with

    write, wrong = _answers.write, []

    def held(document, stream):
        wrong.extend(f"chartbook {document['command']} --json: {said}" for said in wrong_with(json.loads(json.dumps(document, allow_nan=False))))
        # What a command found wrong, it fails for: `"passed": false` beside `"ok": true` (and exit 0) was an audit
        # that listed 63 stale numbers and passed in CI
        result = document.get("result")
        if isinstance(result, dict) and result.get("passed") is False and document.get("ok"):
            wrong.append(f"chartbook {document['command']} --json: it says \"passed\": false, and \"ok\": true (it exits 0)")
        write(document, stream)

    with mock.patch.object(_answers, "write", held):
        yield wrong


@pytest.fixture(scope="session", autouse=True)
def _a_command_that_prints_a_failure_fails():
    """Every command that any test runs in this process: where it printed FAILED, it did not exit 0.

    `chartbook audit` printed `Audit of ...: FAILED` and exited 0 unless `--check` was typed, so a script, a CI job
    and an agent that read the exit code took a failed audit for a good one.
    """
    import re
    from unittest import mock

    from click.testing import CliRunner

    invoke = CliRunner.invoke

    def held(self, *args, **kwargs):
        result = invoke(self, *args, **kwargs)
        if result.exit_code == 0 and re.search(r"\bFAILED\b", result.output or ""):
            line = next(line for line in result.output.splitlines() if "FAILED" in line)
            raise AssertionError(f"A command printed a failure and exited 0: {line.strip()}")
        found = an_ok_of_what_was_not_looked_at(result.output or "")
        if found:
            raise AssertionError(f"`chartbook run --check` ended in OK, and said: {found}")
        return result

    with mock.patch.object(CliRunner, "invoke", held):
        yield


def an_ok_of_what_was_not_looked_at(said: str) -> str:
    """The line of a `chartbook run --check` that ended in OK which says that something was not checked; "" where there is none.

    `run --check` warned that a dependency was not pinned, or that a chart's data were not here, and ended in OK. Such a
    warning is a `chartbook.check.NotLookedAt`, and then the last line says that not all of it could be checked.
    """
    if not re.search(r"chartbook\.toml: OK \(", said):
        return ""
    unseen = re.compile(r"\b(?:not checked|not compared|not looked at|not pinned yet|not fetched|unchecked|skipp(?:ed|ing)|cannot be reached)\b")
    return next((line.strip() for line in said.splitlines() if unseen.search(line)), "")


@pytest.fixture(autouse=True)
def _every_answer_in_json_is_as_written_down(_answers_in_json):
    """A key that is new, gone or of another type fails the test that printed it, whatever that test is about."""
    _answers_in_json.clear()
    yield
    said, _answers_in_json[:] = list(_answers_in_json), []
    assert not said, "chartbook/_answer_shapes.py says otherwise:\n  " + "\n  ".join(said[:20])


@pytest.fixture(scope="session")
def _a_shell_that_stands_in(tmp_path_factory):
    """A React shell of the right files, with nothing in them."""
    from chartbook.writers import react

    folder = tmp_path_factory.mktemp("shell") / react.SHELL_DIR
    for name in (*react.SHELL_FILES, "assets/app.js"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(f"/* {name} */\n", encoding="utf-8", newline="\n")
    return folder


@pytest.fixture(autouse=True, scope="module")
def _no_test_depends_on_a_built_shell(request, _a_shell_that_stands_in):
    """Every test builds React sites with a stand-in for the shell, whether or not this checkout has built the real one.

    Git ignores the built shell, and the jobs of CI that run the tests build none: a test that needed it passed where it
    was written and failed in CI, again and again. A module that opens its sites in a browser says
    ``USES_THE_BUILT_SHELL = True``.

    For a module, and not for each test: a fixture that a whole module shares is made before the first test's own are,
    and one that built a catalog passed here and failed in CI on 2026-12-29.
    """
    from chartbook.writers import react

    with pytest.MonkeyPatch.context() as here:  # its own, which a test's monkeypatch.undo() leaves alone
        if not getattr(request.module, "USES_THE_BUILT_SHELL", False):
            here.setattr(react, "shell_path", lambda: _a_shell_that_stands_in)
        yield


@pytest.fixture
def shell_in_other_processes(tmp_path_factory, monkeypatch, _a_shell_that_stands_in):
    """The stand-in for the programs a test starts too: a catalog builds the site of each snapshot in a process of its own."""
    _stand_in_elsewhere(tmp_path_factory, monkeypatch, _a_shell_that_stands_in)


@pytest.fixture(scope="module")
def shell_in_a_modules_processes(tmp_path_factory, _a_shell_that_stands_in):
    """The same, for a fixture that a whole module shares."""
    with pytest.MonkeyPatch.context() as here:
        _stand_in_elsewhere(tmp_path_factory, here, _a_shell_that_stands_in)
        yield


def _stand_in_elsewhere(tmp_path_factory, monkeypatch, shell) -> None:
    from tests.test_every_command_is_fast import STAND_IN

    folder = tmp_path_factory.mktemp("stand-in")
    (folder / "sitecustomize.py").write_text(STAND_IN.format(shell=str(shell.parent)), encoding="utf-8", newline="\n")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, [str(folder), os.environ.get("PYTHONPATH")])))


@pytest.fixture(autouse=True)
def _keep_out_of_the_real_store(tmp_path_factory):
    """Point the store, the caches and the settings at scratch folders of its own, for every test.

    What is set, and why, is in :func:`tests.fixtures.kept_out_of_home`. It
    is set by that block's own patches, and not by the ``monkeypatch`` a test
    asks for: a test that calls ``monkeypatch.undo()`` half-way undoes what
    it set itself, and is kept out to its end. While the two were one,
    ``undo()`` took all of this away as well, and the rest of such a test ran
    with this machine's own cache and settings (found on 2026-11-17: a
    folder made in ``~/.chartbook/cache`` at every run).
    """
    from tests.fixtures import kept_out_of_home, remove_tree

    scratch = tmp_path_factory.mktemp("chartbook_home")
    with kept_out_of_home(scratch):
        yield
    # The scratch store and caches go with their test. Found on CI on
    # 2026-10-21: the suite's temporary files, every test's stores and sites
    # kept until the end, filled the runner's disk at 99% of the run
    try:
        remove_tree(scratch)  # the store's read-only objects too, which Windows does not remove alone
    except OSError:
        pass


@pytest.fixture(scope="session")
def _one_computer(tmp_path_factory):
    """The scratch computer of the checks of every command, made once for each worker of a run (:mod:`tests.every_command`)."""
    from tests.every_command import new_computer
    from tests.fixtures import remove_tree

    root = tmp_path_factory.mktemp("every").resolve()
    yield new_computer(root)
    try:
        remove_tree(root)
    except OSError:
        pass


@pytest.fixture
def computer(_one_computer):
    """:class:`tests.every_command.Computer`, as it was made, for a test to do anything to."""
    with _one_computer.as_the_person():
        _one_computer.put_back()
        yield _one_computer
        _one_computer.put_back()


@pytest.fixture
def pipeline_project(tmp_path):
    """Creates and returns path to a complete pipeline project.

    The project includes:
    - chartbook.toml with valid pipeline config
    - src/ directory with a source file
    - docs_src/ directory with index.md
    - _data/{pipeline_id}/ with parquet files
    - 1 dataframe with 1 chart
    """
    return create_pipeline_project(
        tmp_path / "pipeline_project",
        pipeline_id="test_pipeline",
        pipeline_name="Test Pipeline",
        include_dataframes=True,
        include_charts=True,
    )


@pytest.fixture
def pipeline_project_with_notes(tmp_path):
    """Creates a pipeline project that includes notes."""
    return create_pipeline_project(
        tmp_path / "pipeline_with_notes",
        pipeline_id="notes_pipeline",
        pipeline_name="Pipeline With Notes",
        include_dataframes=True,
        include_charts=True,
        include_notes=True,
    )


@pytest.fixture
def pipeline_project_multi_dataframes(tmp_path):
    """Creates a pipeline project with multiple dataframes and charts."""
    return create_pipeline_project(
        tmp_path / "multi_df_project",
        pipeline_id="multi_df",
        pipeline_name="Multi Dataframe Pipeline",
        include_dataframes=True,
        include_charts=True,
        dataframe_count=2,
        charts_per_dataframe=2,
    )


@pytest.fixture
def catalog_project(tmp_path):
    """Creates and returns path to a catalog with 2 pipelines."""
    from tests.fixtures import publish_catalog
    return publish_catalog(create_catalog_project(
        tmp_path / "catalog_project",
        pipeline_ids=["pipeline_a", "pipeline_b"],
    ))


@pytest.fixture
def catalog_project_platform_paths(tmp_path):
    """Creates a catalog project using platform-specific path dicts."""
    from tests.fixtures import publish_catalog
    return publish_catalog(create_catalog_project(
        tmp_path / "catalog_platform",
        pipeline_ids=["pipeline_x", "pipeline_y"],
        use_platform_paths=True,
    ))


@pytest.fixture
def catalog_project_inline_docs(tmp_path):
    """Creates a catalog project with inline docs (dataframe_docs_str)."""
    from tests.fixtures import publish_catalog
    return publish_catalog(create_catalog_project(
        tmp_path / "catalog_inline_docs",
        pipeline_ids=["pipeline_inline"],
        use_inline_docs=True,
    ))


@pytest.fixture
def catalog_project_glob(tmp_path):
    """Creates a catalog project with glob/hive-partitioned parquet data."""
    from tests.fixtures import publish_catalog
    return publish_catalog(create_catalog_project(
        tmp_path / "catalog_glob",
        pipeline_ids=["pipeline_glob"],
        use_glob_paths=True,
    ))


@pytest.fixture
def pipeline_project_with_site_dir(tmp_path):
    """Pipeline project with site_dir inside docs_src/."""
    return create_pipeline_project(
        tmp_path / "pipeline_site",
        pipeline_id="site_test",
        pipeline_name="Site Dir Test",
        include_site_dir=True,
        site_dir_in_docs_src=True,
    )


@pytest.fixture
def pipeline_project_with_site_dir_top_level(tmp_path):
    """Pipeline project with site_dir at top level (backward compat)."""
    return create_pipeline_project(
        tmp_path / "pipeline_site_top",
        pipeline_id="site_top_test",
        pipeline_name="Site Dir Top Level Test",
        include_site_dir=True,
        site_dir_in_docs_src=False,
    )


@pytest.fixture
def invalid_project_missing_file(tmp_path):
    """Creates a project without chartbook.toml."""
    return create_invalid_toml_project(tmp_path / "missing_file", "missing_file")


@pytest.fixture
def invalid_project_invalid_type(tmp_path):
    """Creates a project with invalid config type."""
    return create_invalid_toml_project(tmp_path / "invalid_type", "invalid_type")


@pytest.fixture
def invalid_project_v1_format(tmp_path):
    """Creates a project with an old v1-format chartbook.toml."""
    return create_invalid_toml_project(tmp_path / "v1_format", "v1_format")


@pytest.fixture
def invalid_project_type_conflict(tmp_path):
    """Creates a project whose explicit type contradicts its structure."""
    return create_invalid_toml_project(tmp_path / "type_conflict", "type_conflict")


@pytest.fixture
def a_person_types(monkeypatch):
    """What a test gives as input is typed by a person at a terminal: a command that asks a question stops where there is none (``cli._needs_an_answer``)."""
    from chartbook import cli

    monkeypatch.setattr(cli, "_needs_an_answer", lambda why, *answers: None)


@pytest.fixture
def a_person_is_there(a_person_types, monkeypatch):
    """And a command that would ask nobody, and go on, asks."""
    from chartbook import cli

    monkeypatch.setattr(cli, "_can_ask", lambda: True)
