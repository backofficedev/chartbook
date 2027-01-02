"""How every site looks is a setting of the user or the organization, never of a project.

``[site] writer``, ``theme`` and ``accent_color`` are read from the environment, the user's
settings, then the organization's (:func:`chartbook.config.get_site_look`). A project's
manifest that still sets one stops, with the lines to move; a version built from the store
passes them over. The React site carries the look to its shell, which has a block of colours
for each.
"""

import re
import warnings
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, versions
from chartbook.cli import main
from chartbook.config import WRITER_THEMES, get_site_look, site_look_environment, site_look_of
from chartbook.manifest import load_manifest
from tests.fixtures import use_site
from tests.test_writer_react import _site, shell  # noqa: F401 - a fixture: the stand-in shell

ROOT = Path(__file__).parent.parent


def _settings(path: Path, site) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomli_w.dumps({"site": site}), encoding="utf-8", newline="\n")


@pytest.fixture
def no_environment(monkeypatch):
    """The settings files alone: the variables the guard around every test sets are cleared."""
    for variable in config.SITE_ENV_VARS.values():
        monkeypatch.delenv(variable, raising=False)


def _add_to_project(project: Path, line: str) -> Path:
    path = project / "catalog.toml"
    if not path.is_file():
        path = project / "chartbook.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("[project]\n", f"[project]\n{line}\n", 1), encoding="utf-8", newline="\n")
    return path


# --- the layers --------------------------------------------------------------


def test_the_defaults(no_environment):
    assert get_site_look() == {"writer": "react", "theme": "mono", "accent_color": ""}


def test_the_users_settings_are_read(no_environment):
    _settings(config.get_global_settings_path(), {"writer": "react", "theme": "navy", "accent_color": "#1f6feb"})
    assert get_site_look() == {"writer": "react", "theme": "navy", "accent_color": "#1f6feb"}


def test_a_writer_alone_takes_its_first_theme(no_environment):
    _settings(config.get_global_settings_path(), {"writer": "react"})
    assert get_site_look()["theme"] == "mono"


def test_the_organizations_where_the_user_is_silent_key_by_key(no_environment):
    _settings(Path(config.get_system_settings_path()), {"writer": "react", "theme": "slate"})
    _settings(config.get_global_settings_path(), {"theme": "warm"})
    assert get_site_look() == {"writer": "react", "theme": "warm", "accent_color": ""}


def test_the_environment_over_both(no_environment, monkeypatch):
    _settings(config.get_global_settings_path(), {"writer": "react", "theme": "navy", "accent_color": "#1f6feb"})
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "slate")
    assert get_site_look() == {"writer": "react", "theme": "slate", "accent_color": "#1f6feb"}


def test_a_theme_said_below_the_writer_gives_way_to_the_writers_first(no_environment, monkeypatch):
    """The organization's react and navy, and this one build with Sphinx: classic, not a refusal."""
    _settings(Path(config.get_system_settings_path()), {"writer": "react", "theme": "navy"})
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "sphinx")
    assert get_site_look()["theme"] == "classic"


def test_a_theme_said_beside_the_writer_of_another_writer_is_refused(no_environment):
    _settings(config.get_global_settings_path(), {"writer": "sphinx", "theme": "navy"})
    with pytest.raises(ValueError, match=r"is a look of the react site, and the writer is 'sphinx'"):
        get_site_look()


def test_a_variable_set_empty_says_the_default_over_the_files(no_environment, monkeypatch):
    _settings(config.get_global_settings_path(), {"writer": "react", "accent_color": "#1f6feb"})
    monkeypatch.setenv("CHARTBOOK_SITE_ACCENT_COLOR", "")
    assert get_site_look()["accent_color"] == ""


def test_a_users_key_set_empty_says_the_default_over_the_organizations(no_environment):
    """As a variable set empty does: the user's ``accent_color = ""`` (the look's own, as the docs
    put it) let the organization's accent show through, and ``writer = ""`` its writer."""
    _settings(Path(config.get_system_settings_path()), {"writer": "react", "theme": "navy", "accent_color": "#ff0000"})
    _settings(config.get_global_settings_path(), {"accent_color": ""})
    where: dict = {}
    assert get_site_look(where) == {"writer": "react", "theme": "navy", "accent_color": ""}
    assert where["accent_color"] == str(config.get_global_settings_path())
    _settings(config.get_global_settings_path(), {"writer": ""})
    # The user reset writer to default ("react"); organization's navy is a React look, so it still fits
    assert get_site_look() == {"writer": "react", "theme": "navy", "accent_color": "#ff0000"}


def test_an_organizations_key_set_empty_is_no_fault(no_environment):
    _settings(Path(config.get_system_settings_path()), {"writer": "", "theme": "", "accent_color": ""})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert get_site_look() == {"writer": "react", "theme": "mono", "accent_color": ""}


@pytest.mark.parametrize(
    "site, said",
    [
        ({"colour": "red"}, r"\[site\] has no key 'colour'; its keys are: writer, theme, accent_color"),
        ({"writer": 3}, r'\[site\] writer must be a string, e.g. writer = "react"'),
        ({"writer": "hugo"}, r'\[site\] writer = "hugo" names a site tool ChartBook does not write for'),
        ({"writer": "react", "theme": "report"}, r'\[site\] theme = "report" is a look of the sphinx site, and the writer is \'react\''),
    ],
)
def test_a_fault_of_the_users_file_is_named_after_it(no_environment, site, said):
    _settings(config.get_global_settings_path(), site)
    with pytest.raises(ValueError, match=re.escape(str(config.get_global_settings_path())) + ".*" + said):
        get_site_look()


@pytest.mark.parametrize(
    "site, said, kept",
    [
        ({"writer": "hugo"}, r'writer = "hugo" names a site tool', {"writer": "react"}),
        ({"theme": "fancy"}, r'theme = "fancy" is not a look ChartBook has', {"theme": "mono"}),
        ({"accent_color": "blue"}, r"accent_color = \"blue\" is not a colour", {"accent_color": ""}),
        ({"theme": "report"}, r'theme = "report" is not a look of the react site', {"writer": "react", "theme": "mono"}),
        ({"writer": "sphinx", "theme": "navy"}, r'theme = "navy" is not a look of the sphinx site', {"theme": "classic"}),
    ],
)
def test_a_value_of_the_organizations_file_it_cannot_use_is_said_and_ignored(no_environment, site, said, kept):
    """A fault of the organization's file must not stop every build on the machine (read_system_settings)."""
    _settings(Path(config.get_system_settings_path()), site)
    with pytest.warns(UserWarning, match=said + r".*It is ignored"):
        look = get_site_look()
    assert {key: look[key] for key in kept} == kept


def test_the_organizations_good_values_stay_beside_a_bad_one(no_environment):
    _settings(Path(config.get_system_settings_path()), {"writer": "react", "theme": "navy", "accent_color": "blue"})
    with pytest.warns(UserWarning, match="is not a colour"):
        assert get_site_look() == {"writer": "react", "theme": "navy", "accent_color": ""}


def test_check_says_what_a_build_would_stop_on(pipeline_project, no_environment):
    from chartbook.check import check_site_look

    _add_to_project(pipeline_project, 'writer = "react"')
    _settings(config.get_global_settings_path(), {"theme": "fancy"})
    problems = check_site_look(load_manifest(pipeline_project), pipeline_project)
    assert [(p.table, p.field) for p in problems] == [("project", "writer"), ("site", "theme")]
    assert problems[1].file == config.get_global_settings_path()
    assert "move the line to" in problems[0].message
    assert problems[1].format() == f'{config.get_global_settings_path()}: [site] theme: "fancy" is not a look ChartBook has. The react site\'s themes are: mono, navy, slate, warm. Every `chartbook docs build` stops on it.'


@pytest.mark.parametrize(
    "site, field, starts",
    [
        ({"colour": "red"}, "colour", "is not a key of [site]; its keys are"),
        ({"writer": 3}, "writer", "must be a string"),
        ({"writer": "hugo"}, "writer", '"hugo" names a site tool'),
    ],
)
def test_check_names_each_settings_fault_once(pipeline_project, no_environment, site, field, starts):
    from chartbook.check import check_site_look

    _settings(config.get_global_settings_path(), site)
    (problem,) = check_site_look(load_manifest(pipeline_project), pipeline_project)
    assert (problem.file, problem.table, problem.field) == (config.get_global_settings_path(), "site", field)
    assert problem.message.startswith(starts) and str(config.get_global_settings_path()) not in problem.message


def test_check_names_a_variable_once(pipeline_project, no_environment, monkeypatch):
    from chartbook.check import check_site_look

    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "fancy")
    (problem,) = check_site_look(load_manifest(pipeline_project), pipeline_project)
    assert problem.format().startswith('$CHARTBOOK_SITE_THEME: [site] theme: "fancy" is not a look')


def test_a_build_says_which_look_and_where(no_environment, monkeypatch):
    from chartbook.config import describe_site_look

    _settings(config.get_global_settings_path(), {"writer": "react", "theme": "navy"})
    monkeypatch.setenv("CHARTBOOK_SITE_ACCENT_COLOR", "#1f6feb")
    user = config.get_global_settings_path()
    assert describe_site_look() == (
        f"Site look: writer react ({user}), theme navy ({user}), accent colour #1f6feb (CHARTBOOK_SITE_ACCENT_COLOR)"
    )


def test_a_theme_that_gave_way_is_said_in_the_look_line(no_environment, monkeypatch):
    from chartbook.config import describe_site_look

    _settings(config.get_global_settings_path(), {"theme": "navy"})
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "sphinx")
    line = describe_site_look()
    assert "theme classic (the writer's first (" in line and 'theme = "navy" is a look of another writer' in line


def test_the_build_says_nothing_of_the_look_nobody_chose(pipeline_project, shell, no_environment, monkeypatch):  # noqa: F811
    monkeypatch.chdir(pipeline_project)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    assert "Site look" not in result.output and str(Path("docs/index.html")) in result.output


def test_a_warning_is_said_once_per_command(capsys):
    """The settings are read more than once in one command; a fault of theirs is said once (pytest takes warnings itself, so the CLI's printer is called here)."""
    from chartbook import cli

    for _ in range(2):  # and in the next command once again
        with main.make_context("chartbook", ["ls"]):
            for _ in range(3):
                cli._show_warning(UserWarning('org.toml: [site] writer = "hugo" names a site tool'), UserWarning, "x", 1)
            cli._show_warning(UserWarning("another"), UserWarning, "x", 1)
        err = capsys.readouterr().err
        assert err.count("hugo") == 1 and err.count("another") == 1


def test_two_tables_that_disagree_are_said_and_a_bad_value_is_marked(pipeline_project):
    path = _add_to_project(pipeline_project, 'writer = "mkdocs"\ntheme = "fancy"')
    path.write_text(path.read_text(encoding="utf-8") + '\n[site]\nwriter = "react"\ntheme = "warm"\n', encoding="utf-8", newline="\n")
    with pytest.raises(ValueError) as said:
        site_look_of(load_manifest(pipeline_project))
    text = str(said.value)
    assert "The two disagree about writer, theme" in text
    assert 'theme = "fancy"  # is not a look ChartBook has: change it' in text


def test_check_is_quiet_about_a_good_look(pipeline_project, no_environment):
    from chartbook.check import check_site_look

    _settings(config.get_global_settings_path(), {"writer": "react", "theme": "slate"})
    assert check_site_look(load_manifest(pipeline_project), pipeline_project) == []


def test_watch_sees_the_settings_files(pipeline_project):
    from chartbook.incremental import snapshot_inputs

    inputs = snapshot_inputs(load_manifest(pipeline_project), pipeline_project)
    assert str(config.get_global_settings_path()) in inputs
    assert str(config.get_system_settings_path()) in inputs


def test_a_site_that_is_not_a_table_in_the_organizations_file_is_said_and_ignored(no_environment):
    path = Path(config.get_system_settings_path())
    path.write_text('site = "react"\n', encoding="utf-8", newline="\n")
    with pytest.warns(UserWarning, match=r"\[site\] must be a table.*It is ignored"):
        assert get_site_look()["writer"] == "react"


# --- a project no longer sets it ---------------------------------------------


def test_a_pipeline_that_sets_its_writer_stops_a_build_with_the_line_to_move(pipeline_project):
    path = _add_to_project(pipeline_project, 'writer = "react"')
    manifest = load_manifest(pipeline_project)  # loads: a read of data looks at no site
    with pytest.raises(ValueError) as said:
        site_look_of(manifest)
    text = str(said.value)
    assert text.startswith(f"{path}: [project] writer is no longer set in a project")
    assert str(config.get_global_settings_path()) in text
    assert '\n\n    [site]\n    writer = "react"\n' in text


def test_all_three_are_named_at_once(pipeline_project):
    _add_to_project(pipeline_project, 'writer = "react"\ntheme = "navy"\naccent_color = "#1f6feb"')
    with pytest.raises(ValueError, match=r"\[project\] writer, theme, accent_color are no longer set") as said:
        site_look_of(load_manifest(pipeline_project))
    assert '[site]\n    writer = "react"\n    theme = "navy"\n    accent_color = "#1f6feb"' in str(said.value)


def test_so_does_a_catalog(catalog_project):
    _add_to_project(catalog_project, 'theme = "report"')
    with pytest.raises(ValueError, match=r"\[project\] theme is no longer set in a project"):
        site_look_of(load_manifest(catalog_project))


def test_the_build_stops_and_says_so(pipeline_project, monkeypatch):
    _add_to_project(pipeline_project, 'writer = "react"')
    monkeypatch.chdir(pipeline_project)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code != 0
    assert "[project] writer is no longer set in a project" in result.output
    assert not (pipeline_project / "docs" / "index.html").exists()


def test_a_read_of_data_does_not_stop(pipeline_project):
    """Only a build looks at the site: a pipeline's data reads on, with the line still there."""
    from chartbook.resolve import resolve

    _add_to_project(pipeline_project, 'writer = "react"')
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        location = resolve("dataframe_0", start_dirs=[pipeline_project])
    assert location.path == pipeline_project / "_data" / "test_pipeline" / "dataframe_0.parquet"


def test_a_version_from_the_store_passes_the_lines_over(pipeline_project, monkeypatch):
    """A snapshot is history: no one can edit its manifest, and its site takes the builder's look."""
    _add_to_project(pipeline_project, 'writer = "mkdocs"\ntheme = "material"')
    monkeypatch.setenv(config.UNTRUSTED_ENV_VAR, "1")
    monkeypatch.setenv(config.STORED_VERSION_ENV_VAR, "1")
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # passed over, and not said as an unknown key either
        manifest = load_manifest(pipeline_project)
    assert site_look_of(manifest)["writer"] == "sphinx"  # the builder's


def test_a_folder_the_user_has_not_trusted_still_stops(pipeline_project, monkeypatch):
    """Untrusted, it is rendered as files from a store are, but it is the user's to edit: the lines are said."""
    _add_to_project(pipeline_project, 'writer = "react"')
    monkeypatch.setenv(config.UNTRUSTED_ENV_VAR, "1")
    monkeypatch.delenv(config.STORED_VERSION_ENV_VAR, raising=False)
    with pytest.raises(ValueError, match=r"\[project\] writer is no longer set in a project"):
        site_look_of(load_manifest(pipeline_project))


def test_a_catalog_build_marks_each_version_as_one_from_the_store():
    source = (ROOT / "src" / "chartbook" / "versions.py").read_text(encoding="utf-8")
    for marker in ('UNTRUSTED_ENV_VAR: "1"', 'STORED_VERSION_ENV_VAR: "1"', 'PUBLISHED_ONLY_ENV_VAR: "1"'):
        assert marker in source


def test_a_site_table_put_in_a_project_is_said_to_belong_in_the_settings(pipeline_project):
    """The lines a refusal gives, pasted into chartbook.toml: not taken for v1, and every read goes on."""
    path = pipeline_project / "chartbook.toml"
    path.write_text(path.read_text(encoding="utf-8") + '\n[site]\nwriter = "react"\ntheme = "navy"\n', encoding="utf-8", newline="\n")
    manifest = load_manifest(pipeline_project)  # no V1FormatError: data reads go on
    with pytest.raises(ValueError) as said:
        site_look_of(manifest)
    text = str(said.value)
    assert text.startswith(f"{path}: [site] belongs in the settings, not in a project")
    assert '[site]\n    writer = "react"\n    theme = "navy"\n' in text


def test_both_tables_are_said_at_once(pipeline_project):
    path = _add_to_project(pipeline_project, 'writer = "react"')
    path.write_text(path.read_text(encoding="utf-8") + '\n[site]\ntheme = "navy"\n', encoding="utf-8", newline="\n")
    with pytest.raises(ValueError) as said:
        site_look_of(load_manifest(pipeline_project))
    text = str(said.value)
    assert "[project] writer is no longer set in a project" in text and "[site] belongs in the settings" in text
    assert '[site]\n    writer = "react"\n    theme = "navy"\n' in text


def test_an_empty_site_table_is_not_a_look(pipeline_project):
    """A bare [site] header has nothing to move: it is not taken for the settings' table (it is v1's, as before)."""
    from chartbook.manifest import V1FormatError

    path = pipeline_project / "chartbook.toml"
    path.write_text(path.read_text(encoding="utf-8") + "\n[site]\n", encoding="utf-8", newline="\n")
    with pytest.raises(V1FormatError):
        load_manifest(pipeline_project)


def test_a_v1_site_table_is_still_v1(pipeline_project):
    from chartbook.manifest import V1FormatError

    path = pipeline_project / "chartbook.toml"
    path.write_text(path.read_text(encoding="utf-8") + '\n[site]\ntitle = "Old"\n', encoding="utf-8", newline="\n")
    with pytest.raises(V1FormatError):
        load_manifest(pipeline_project)


def test_a_version_is_built_in_the_builders_look(monkeypatch):
    use_site(writer="react", theme="navy", accent_color="#00aa55")
    assert site_look_environment() == {
        "CHARTBOOK_SITE_WRITER": "react",
        "CHARTBOOK_SITE_THEME": "navy",
        "CHARTBOOK_SITE_ACCENT_COLOR": "#00aa55",
    }
    navy = versions._built_with()
    use_site(theme="slate")
    assert versions._built_with() != navy  # a kept version's site is built again in the new look


# --- the React site's looks --------------------------------------------------


def _build(project: Path, monkeypatch) -> dict:
    monkeypatch.chdir(project)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    return _site(project / "docs")


def test_a_react_site_is_mono_unless_the_settings_say(pipeline_project, shell, monkeypatch):  # noqa: F811
    use_site(writer="react")
    assert _build(pipeline_project.resolve(), monkeypatch)["look"] == "mono"
    use_site(writer="react", theme="navy")
    assert _build(pipeline_project.resolve(), monkeypatch)["look"] == "navy"


def test_a_react_catalog_takes_any_react_look(catalog_project, shell, monkeypatch):  # noqa: F811
    use_site(writer="react", theme="slate")
    site = _build(catalog_project.resolve(), monkeypatch)
    assert site["mode"] == "catalog" and site["look"] == "slate"


def test_the_shell_has_each_look_the_writer_names():
    """index.css has a block for each look but warm, which is its base; main.tsx knows the same names."""
    css = (ROOT / "web" / "src" / "index.css").read_text(encoding="utf-8")
    blocks = set(re.findall(r'\[data-look="([a-z]+)"\]', css))
    assert blocks | {"warm"} == set(WRITER_THEMES["react"])
    main_tsx = (ROOT / "web" / "src" / "main.tsx").read_text(encoding="utf-8")
    looks = re.search(r"const LOOKS = \[([^\]]*)\]", main_tsx).group(1)
    assert [name.strip().strip('"') for name in looks.split(",")] == list(WRITER_THEMES["react"])
    # each look's colours, in light and in dark
    for name in blocks:
        assert f':root[data-look="{name}"] {{' in css
        assert f':root[data-look="{name}"]:not([data-theme="light"]) {{' in css
        assert f':root[data-look="{name}"][data-theme="dark"] {{' in css
    # the accent colour comes after every look, so that it replaces any look's
    assert css.index("--brand") > max(css.index(f'[data-look="{name}"]') for name in blocks)


# --- a snapshot's site inside a catalog --------------------------------------


@pytest.mark.parametrize("react", [True, False])
def test_a_snapshots_line_is_beside_a_react_sidebar_and_in_no_yellow(tmp_path, react):
    """Found on his catalog: the line sat under the React shell's fixed sidebar, its start hidden, on pale yellow."""
    from types import SimpleNamespace

    site = tmp_path / "versions" / "acme--rates" / "v1"
    site.mkdir(parents=True)
    (site / "index.html").write_text("<html><head></head><body><div id=root></div></body></html>", encoding="utf-8")
    taken = SimpleNamespace(made_at="2026-11-03T15:03:00Z", commit="b66b547abc")
    versions._lead_back(site, tmp_path, "acme/rates", taken, newest=True, react=react)
    page = (site / "index.html").read_text(encoding="utf-8")
    assert "This is the newest snapshot of <code>acme/rates</code>" in page
    assert "#fff8e1" not in page
    assert ("margin-left:260px" in page) is react


def test_check_names_a_site_that_is_not_a_table_once(pipeline_project, no_environment):
    from chartbook.check import check_site_look

    config.get_global_settings_path().parent.mkdir(parents=True, exist_ok=True)
    config.get_global_settings_path().write_text('site = "react"\n', encoding="utf-8", newline="\n")
    (problem,) = check_site_look(load_manifest(pipeline_project), pipeline_project)
    assert problem.message.startswith("must be a table") and str(config.get_global_settings_path()) not in problem.message


# --- Slice 0: React default & optional [sphinx] extra ------------------------


def test_sphinx_theme_without_writer_suggests_setting_sphinx(no_environment):
    _settings(config.get_global_settings_path(), {"theme": "report"})
    with pytest.raises(ValueError, match=r'Set writer = "sphinx".*chartbook-cli\[sphinx\]'):
        get_site_look()


def test_react_site_builds_without_sphinx_installed(pipeline_project, shell, no_environment, monkeypatch):  # noqa: F811
    import sys

    monkeypatch.setitem(sys.modules, "sphinx", None)
    monkeypatch.chdir(pipeline_project)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    assert (pipeline_project / "docs" / "site.js").is_file()


def test_react_catalog_builds_without_sphinx_installed(catalog_project, shell, no_environment, monkeypatch):  # noqa: F811
    import sys

    monkeypatch.setitem(sys.modules, "sphinx", None)
    monkeypatch.chdir(catalog_project)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    assert (catalog_project / "docs" / "site.js").is_file()


def test_sphinx_writer_without_extra_fails_with_install_hint(pipeline_project, monkeypatch):
    import sys

    use_site(writer="sphinx")
    monkeypatch.setitem(sys.modules, "sphinx", None)
    monkeypatch.chdir(pipeline_project)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code != 0
    assert 'pip install "chartbook-cli[sphinx]"' in result.output


def test_generate_docs_sphinx_without_extra_fails_with_install_hint(pipeline_project, monkeypatch, capsys):
    import sys

    from chartbook.build_docs import generate_docs

    use_site(writer="sphinx")
    monkeypatch.setitem(sys.modules, "sphinx", None)
    with pytest.raises(SystemExit) as exited:
        generate_docs(
            output_dir=pipeline_project / "docs",
            project_dir=pipeline_project,
            should_remove_existing=True,
        )
    assert exited.value.code == 1
    assert 'pip install "chartbook-cli[sphinx]"' in capsys.readouterr().err


def test_publish_works_without_sphinx_installed(pipeline_project, no_environment, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "sphinx", None)
    monkeypatch.chdir(pipeline_project)
    result = CliRunner().invoke(main, ["publish"])
    assert result.exit_code == 0, result.output


def test_react_writer_imports_without_pyyaml():
    import subprocess
    import sys

    code = (
        "import sys; sys.modules['yaml'] = None; "
        "from chartbook.writers import react; "
        "assert hasattr(react, 'ReactWriter')"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_site_catalog_url_layers_and_pipeline_site_emission(pipeline_project, shell, no_environment, monkeypatch):
    from chartbook.config import get_site_catalog_url

    assert get_site_catalog_url() == ""
    _settings(config.get_system_settings_path(), {"catalog_url": "https://org.example.com/catalog/"})
    assert get_site_catalog_url() == "https://org.example.com/catalog"
    _settings(config.get_global_settings_path(), {"catalog_url": ""})
    assert get_site_catalog_url() == ""
    monkeypatch.setenv("CHARTBOOK_SITE_CATALOG_URL", "https://catalog.example.com/team/")
    assert get_site_catalog_url() == "https://catalog.example.com/team"

    monkeypatch.chdir(pipeline_project)
    result = CliRunner().invoke(main, ["docs", "build", "./docs", "-f"])
    assert result.exit_code == 0, result.output
    site_js = (pipeline_project / "docs" / "site.js").read_text(encoding="utf-8")
    assert '"catalog_url":"https://catalog.example.com/team"' in site_js

    monkeypatch.setenv("CHARTBOOK_SITE_CATALOG_URL", "ftp://bad.example.com")
    with pytest.raises(ValueError, match="CHARTBOOK_SITE_CATALOG_URL"):
        get_site_catalog_url()


def test_a_chart_of_text_says_why_it_is_not_drawn_where_no_copy_of_plotly_is_there(tmp_path, monkeypatch):
    """A site made from a store lets a frame ask the web for nothing; ChartBook puts Plotly into the page, where it has it."""
    from chartbook import sitefiles

    page = tmp_path / "c.html"
    page.write_text(sitefiles.plotly_html({"data": []}, "c"), encoding="utf-8", newline="\n")
    (tmp_path / "plotly.min.js").write_text("window.Plotly = '</script>'", encoding="utf-8", newline="\n")
    monkeypatch.setattr(sitefiles, "plotly_script", lambda: tmp_path / "plotly.min.js")
    assert sitefiles.withheld_chart_page(page) is None
    inside = sitefiles.with_plotly_inside(page.read_bytes())
    assert inside.startswith(b"<meta charset=\"utf-8\">\n<script>window.Plotly = '<\\/script>'</script>\n") and inside.endswith(page.read_bytes())
    assert sitefiles.with_plotly_inside(b"<p>anyone's page</p>") == b"<p>anyone's page</p>"
    monkeypatch.setattr(sitefiles, "plotly_script", lambda: None)
    assert "does not run" in sitefiles.withheld_chart_page(page)
