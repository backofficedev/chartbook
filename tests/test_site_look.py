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
    assert get_site_look() == {"writer": "sphinx", "theme": "classic", "accent_color": ""}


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


def test_a_site_that_is_not_a_table_in_the_organizations_file_is_said_and_ignored(no_environment):
    path = Path(config.get_system_settings_path())
    path.write_text('site = "react"\n', encoding="utf-8", newline="\n")
    with pytest.warns(UserWarning, match=r"\[site\] must be a table.*It is ignored"):
        assert get_site_look()["writer"] == "sphinx"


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
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # passed over, and not said as an unknown key either
        manifest = load_manifest(pipeline_project)
    assert site_look_of(manifest)["writer"] == "sphinx"  # the builder's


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
