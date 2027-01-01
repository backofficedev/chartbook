"""The look of the charts that ChartBook draws (``chartbook.chartstyle``): what may be written, where it is read, and that its colours are told apart."""

import json
import math
import re
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import chartstyle, config, textcharts
from chartbook.chartstyle import DEFAULT, STYLES, ChartStyleError, read_style
from chartbook.cli import main
from chartbook.manifest import load_manifest
from tests.test_text_charts import CHART, HEAD, _project

ROOT = Path(__file__).parents[1]

# --- the colours -----------------------------------------------------------------------------

#: What is seen by those without the red cones, and without the green (Machado, Oliveira and Fernandes, 2009)
_SEEN = {
    "no red": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "no green": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
}


def _as_seen(color: str, matrix) -> str:
    linear = chartstyle._linear(color)
    seen = [min(max(sum(a * b for a, b in zip(row, linear)), 0), 1) for row in matrix]
    return "#" + "".join(f"{round(255 * (12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055)):02x}" for v in seen)


def _contrast(one: str, other: str) -> float:
    low, high = sorted(0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in map(chartstyle._linear, (one, other)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("name", STYLES)
def test_lines_side_by_side_are_told_apart_by_everyone(name, dark):
    colors = STYLES[name].dark_colors if dark else STYLES[name].colors
    assert len(set(colors)) == chartstyle.COLORS
    for one, other in zip(colors, colors[1:]):
        assert chartstyle.apart(one, other) >= 0.15, (one, other)
        for who, matrix in _SEEN.items():
            assert chartstyle.apart(_as_seen(one, matrix), _as_seen(other, matrix)) >= 0.08, (one, other, who)
    for color in colors:
        assert _contrast(color, "#141414" if dark else "#ffffff") >= (3 if dark else 2), color


def test_the_first_three_are_told_apart_from_each_other_and_read_on_white():
    for colors, ground in ((DEFAULT.colors, "#ffffff"), (DEFAULT.dark_colors, "#141414")):
        for one, other in ((0, 1), (0, 2), (1, 2)):
            for matrix in _SEEN.values():
                assert chartstyle.apart(_as_seen(colors[one], matrix), _as_seen(colors[other], matrix)) >= 0.08
        assert all(_contrast(color, ground) >= 3 for color in colors[:3])


def test_the_sites_own_colours_are_the_first_style():
    """A chart had one blue on the site and another in the paper."""
    css = (ROOT / "web/src/index.css").read_text(encoding="utf-8")
    found = [tuple(re.findall(rf"--s{number}: (#[0-9a-f]{{6}});", css)) for number in range(1, 9)]
    assert found == [(light, dark, dark) for light, dark in zip(DEFAULT.colors, DEFAULT.dark_colors)]


@pytest.mark.parametrize("color", ["#000000", "#ffffff", "#1f3a5f", "#ffff00", "#888888", "#2e5ea8"])
def test_a_colour_of_ones_own_is_seen_in_the_dark(color):
    assert _contrast(chartstyle.in_the_dark(color), "#141414") >= 3.5


# --- what is written -------------------------------------------------------------------------


def test_a_style_is_a_name_colours_a_file_or_a_table(tmp_path):
    assert read_style(None) is read_style("") is DEFAULT and read_style("bright") == STYLES["bright"]
    table = read_style({"colors": ["#1F3A5F", "#b52"], "font": "serif", "font_size": 8, "line_width": 1})
    assert table.colors[:2] == ("#1f3a5f", "#bb5522") and (table.font, table.font_size, table.line_width) == ("serif", 8, 1)
    assert read_style("#1F3A5F, #b52").colors == read_style(["#1F3A5F", "#b52"]).colors == read_style({"colors": "#1F3A5F,#b52"}).colors == table.colors
    assert read_style({"colors": "bright", "font": "serif"}) == chartstyle.replace(STYLES["bright"], font="serif", font_size=9)
    (tmp_path / "house.toml").write_text('colors = ["#1f3a5f", "#b52"]\n', encoding="utf-8", newline="\n")
    assert read_style("house.toml", tmp_path).colors == table.colors
    assert read_style(chartstyle.in_words(table)).dark_colors == table.dark_colors and chartstyle.in_words(DEFAULT) == ""


def test_a_chart_of_eight_lines_has_eight_colours_whoever_chose_two():
    style = read_style({"colors": ["#2e5ea8", "#c05132"]})
    assert len(set(style.colors)) == len(set(style.dark_colors)) == 8 and style.colors[:2] == ("#2e5ea8", "#c05132")
    assert min(chartstyle.apart(one, other) for one in style.colors[:2] for other in style.colors[2:]) > 0.05


@pytest.mark.parametrize("own", ["#0b3c5d,#d9541e", "#1f3a5f,#b5542b", "#111111", "#2e5ea8,#c05131"])
def test_the_colours_that_are_filled_in_are_none_of_ones_own_and_of_one_hue_in_the_light_and_the_dark(own):
    """Two colours of one's own gave a dark site two oranges."""
    style, count = read_style(own), own.count("#")
    dark_of = dict(zip(DEFAULT.colors, DEFAULT.dark_colors))
    assert [dark_of[one] for one in style.colors[count:]] == list(style.dark_colors[count:])
    for colors in (style.colors, style.dark_colors):
        assert min(chartstyle.apart(one, other) for one in colors[:count] for other in colors[count:]) > 0.045


def test_a_try_in_other_colours_keeps_the_projects_letters(tmp_path, monkeypatch):
    folder = _styled(tmp_path / "rates", 'colors = ["#1f3a5f"]\nfont = "serif"\nfont_size = 12')
    textcharts.draw(folder)
    pdf = (folder / "_output/charts/yields.pdf").read_bytes()
    monkeypatch.chdir(folder)
    done = CliRunner().invoke(main, ["charts", "draw", "--style", "#111111,#cc0000"])
    assert done.exit_code == 0 and "This look is not the project's own." in done.output and "chartbook charts draw" in done.output
    page = textcharts.figure_from_html((folder / "_output/charts/yields.html").read_text(encoding="utf-8"))
    assert page["layout"]["meta"]["style"] == {"font": "serif", "font_size": 12} and _colors(folder) == ["#111111", "#cc0000"]
    done = CliRunner().invoke(main, ["charts", "draw"])
    assert "not the project's own" not in done.output and (folder / "_output/charts/yields.pdf").read_bytes() == pdf


@pytest.mark.parametrize("said, why", [
    ("fancy", """'fancy' is no style, and no colour ChartBook reads. Name one of "outlook" or "bright", colours such as "#1f3a5f,#b5542b", or a .toml file"""),
    ("none.toml", "there is no file"), (5, "a style is a name"), ({"colour": ["#123456"]}, "a style has no key 'colour'. Its keys are: colors"),
    ({"colors": []}, "`colors` is a list of 1 to 8 colours"), ({"colors": ["#123456"] * 9}, "`colors` is a list of 1 to 8 colours, such as [\"#1f3a5f\", \"#b5542b\"], and not of 9"),
    ("navy,orange", "'navy,orange' is no style, and no colour ChartBook reads"), ({"colors": 5}, "`colors` is a list"), ({"colors": ["blue"]}, "`colors` has 'blue', which is no colour ChartBook reads. Write it as"),
    ({"colors": ["#123456", "#123456"]}, "`colors` has #123456 twice"), ({"font": "Inter"}, '`font` is "sans" or "serif", and not'),
    ({"font_size": 50}, "`font_size` is a number of points from 5 to 20"), ({"line_width": True}, "`line_width` is a number of points"),
])
def test_what_is_no_style_says_what_is(tmp_path, said, why):
    with pytest.raises(ChartStyleError) as error:
        read_style(said, tmp_path)
    assert why in str(error.value)


# --- where it is read ------------------------------------------------------------------------


def _styled(folder: Path, said: str) -> Path:
    return _project(folder, head=HEAD.replace("[dataframes", f"[project.chart_style]\n{said}\n\n[dataframes", 1) if "=" in said else HEAD.replace("tex_files", f"chart_style = {said}\ntex_files"))


def _colors(folder: Path) -> list[str]:
    figure = textcharts.figure_from_html((folder / "_output/charts/yields.html").read_text(encoding="utf-8"))
    return [trace["line"]["color"] for trace in figure["data"]]


def test_a_project_has_a_style_of_its_own_and_the_command_tries_another(tmp_path, monkeypatch):
    folder = _styled(tmp_path / "rates", 'colors = ["#1f3a5f", "#b5542b"]')
    textcharts.draw(folder)
    assert _colors(folder) == ["#1f3a5f", "#b5542b"]
    pdf = (folder / "_output/charts/yields.pdf").read_bytes()
    assert textcharts.draw(folder)[0].written == [] and not textcharts.not_as_drawn(folder, load_manifest(folder))
    monkeypatch.chdir(folder)
    done = CliRunner().invoke(main, ["charts", "draw", "--style", "bright"])
    assert done.exit_code == 0 and _colors(folder) == list(STYLES["bright"].colors[:2]), done.output
    assert (folder / "_output/charts/yields.pdf").read_bytes() != pdf
    done = CliRunner().invoke(main, ["charts", "draw", "--style", "fancy"])
    assert done.exit_code == 1 and "Error: 'fancy' is no style" in done.output


def test_a_style_that_is_none_is_refused_as_the_manifest_is_read(tmp_path):
    with pytest.raises(ValueError, match=r"\[project\] chart_style: 'fancy' is no style"):
        load_manifest(_styled(tmp_path, '"fancy"'))
    with pytest.raises(ValueError, match=r"\[project\] chart_style: there is no file"):
        textcharts.draw(_styled(tmp_path, '"house.toml"'))


@pytest.mark.parametrize("font, face", [("serif", b"STIXGeneral"), ("sans", b"Inter")])
def test_the_letters_of_a_paper(tmp_path, font, face):
    import matplotlib

    before = dict(matplotlib.rcParams)
    textcharts.draw(_styled(tmp_path, f'font = "{font}"'))
    assert face in (tmp_path / "_output/charts/yields.pdf").read_bytes()
    assert dict(matplotlib.rcParams) == before


def _series(folder: Path, name: str = "docs") -> tuple:
    text = (folder / name / "site.js").read_text(encoding="utf-8")
    found = re.search(r'"series": ?(\[[^]]*\]), ?"series_dark": ?(\[[^]]*\])', text)
    return tuple(tuple(json.loads(one)) for one in found.groups()) if found else ()


def test_a_site_has_its_projects_colours_or_those_of_the_settings(tmp_path, monkeypatch):
    from tests import sites

    plain, own = _project(tmp_path / "plain"), _styled(tmp_path / "own", 'colors = ["#1f3a5f", "#b5542b"]')
    for folder in (plain, own):
        sites.commit(folder)
        sites.chartbook(folder, "docs build", "react")
    assert _series(plain) == () and _series(own)[0][:2] == ("#1f3a5f", "#b5542b")
    monkeypatch.setenv("CHARTBOOK_SITE_CHART_STYLE", "bright")
    for folder in (plain, own):
        sites.chartbook(folder, "docs build", "react")
    assert _series(plain) == (STYLES["bright"].colors, STYLES["bright"].dark_colors) and _series(own)[0][:2] == ("#1f3a5f", "#b5542b")


def test_a_setting_that_is_no_style_is_said_with_where_it_is(monkeypatch):
    monkeypatch.setenv("CHARTBOOK_SITE_CHART_STYLE", "fancy")
    with pytest.raises(ValueError, match="CHARTBOOK_SITE_CHART_STYLE=fancy cannot be used: 'fancy' is no style"):
        config.get_site_chart_style()


def test_a_catalog_and_the_sites_of_its_snapshots_have_one_style(tmp_path, monkeypatch, shell_in_other_processes):
    """So that the charts of every project in it look alike, whatever each chose for its own paper."""
    from tests import sites

    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", "react")
    monkeypatch.setenv("CHARTBOOK_SITE_THEME", "mono")
    rates = _styled(tmp_path / "rates", 'colors = ["#111111"]')
    textcharts.draw(rates)
    sites.commit(rates)
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    for style, first in (("bright", STYLES["bright"].colors[0]), ("#1f3a5f,#b5542b", "#1f3a5f")):
        (catalog / "catalog.toml").write_text(f'[project]\nname = "C"\nchart_style = "{style}"\n\n[stores]\nmine = {str(tmp_path / "store")!r}\n', encoding="utf-8", newline="\n")
        if style == "bright":
            done = CliRunner().invoke(main, ["snapshot", "--as-is", "--project-dir", str(rates)])
            assert done.exit_code == 0, done.output
        monkeypatch.chdir(catalog)
        done = CliRunner().invoke(main, ["docs", "build"])
        assert done.exit_code == 0, done.output
        found = [_series(path.parent, ".") for path in catalog.rglob("site.js")]
        assert len(found) == 2 and all(one[0][0] == first for one in found), found


def test_the_face_comes_with_its_licence():
    folder = Path(chartstyle.__file__).parent / "fonts"
    assert "SIL Open Font License" in (folder / "Inter-LICENSE.txt").read_text(encoding="utf-8") and math.isclose((folder / "Inter-Regular.ttf").stat().st_size, 66000, rel_tol=0.1)


@pytest.mark.parametrize("said", [
    "#003366,#0066cc", "#000000,#555555", "#000000,#555555,#aaaaaa", "#1f3a5f,#b5542b,#3e74be", "#08306b,#08519c,#2171b5,#4292c6,#6baed6,#9ecae1",
    {"dark_colors": ["#dd7350"]}, {"colors": ["#1f3a5f"], "dark_colors": ["#1eaea8", "#5083e2"]}, "bright", "#111111,#222222,#333333,#444444,#555555,#666666,#777777,#888888",
])
def test_eight_colours_are_eight_in_the_dark_too_and_a_build_reads_what_another_wrote(said):
    """Two depths of one blue were one in the dark, which the build of each site of a catalog then refused."""
    style = read_style(said)
    assert len(set(style.colors)) == len(set(style.dark_colors)) == 8
    again = read_style(chartstyle.in_words(style))
    assert (again.colors, again.dark_colors) == (style.colors, style.dark_colors)


def test_a_style_file_that_is_not_there_stops_the_check_and_the_export(tmp_path, monkeypatch):
    """The check said OK, and the export wrote a paper with no chart in it."""
    folder = _project(tmp_path)
    textcharts.draw(folder)
    manifest = folder / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("tex_files", 'chart_style = "gone.toml"\ntex_files', 1), encoding="utf-8", newline="\n")
    monkeypatch.chdir(folder)
    for line in (["run", "--check"], ["export", "tex", "paper/values.tex"]):
        done = CliRunner().invoke(main, line)
        assert done.exit_code == 1 and "there is no file gone.toml" in done.output, done.output
    assert not (folder / "paper/values.tex").exists()
    with pytest.raises(ChartStyleError, match="no such user"):
        read_style("~nosuchuser/x.toml")


def test_drawing_leaves_matplotlib_as_it_was(tmp_path):
    import logging

    before = logging.getLogger("matplotlib").level
    textcharts.draw(_project(tmp_path))
    assert logging.getLogger("matplotlib").level == before
