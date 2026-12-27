"""A Plotly chart that a notebook holds as HTML, with its library elsewhere: the site draws the figure itself."""

import time

import pytest

from chartbook.writers.react import _output

DRAWS = """window.PLOTLYENV=window.PLOTLYENV || {}; if (document.getElementById("a1")) { Plotly.newPlot( "a1", [{"x":[1,2],"y":[3,4],"type":"scatter"}], {"height":1000,"title":{"text":"T"}}, {"responsive": true} ) };"""
BOX = '<div id="a1" class="plotly-graph-div" style="height:1000px; width:100%;"></div>'
CDN = '<script charset="utf-8" src="https://cdn.plot.ly/plotly-3.1.0.min.js" integrity="sha256-x" crossorigin="anonymous"></script>'
MATHJAX = '<script src="https://cdnjs.cloudflare.com/ajax/libs/mathjax/3.2.2/es5/tex-svg.min.js"></script>'
BY_JUPYTER = f'<div>{BOX}<script type="text/javascript">require(["plotly"], function(Plotly) {{ {DRAWS} }});</script></div>'
FROM_THE_WEB = f'<div style="height:482px; width:100%;">{CDN}{BOX}<script>{DRAWS}</script></div>'


def _shown(html: str) -> dict:
    return _output({"output_type": "display_data", "data": {"text/html": [html], "text/plain": ["Figure()"]}})


OBSERVER = ".then(function(){\nvar gd = document.getElementById('a1');\nvar x = new MutationObserver(function (m, o) {});\n})"


@pytest.mark.parametrize("html", [BY_JUPYTER, FROM_THE_WEB, BY_JUPYTER.replace(CDN, ""), FROM_THE_WEB.replace(CDN, ""), BY_JUPYTER.replace("} ) };", "} )" + OBSERVER + " };"), "<style>.x{color:red}</style>" + FROM_THE_WEB])
def test_one_that_takes_its_library_from_outside_is_the_figure(html):
    """Its frame has no `require` and loads nothing from the web: it was an empty box."""
    shown = _shown(html)
    assert shown["t"] == "plotly"
    assert shown["v"]["data"] == [{"x": [1, 2], "y": [3, 4], "type": "scatter"}] and shown["v"]["layout"]["height"] == 1000


@pytest.mark.parametrize("html", [
    f"{MATHJAX}<script>/**\n* plotly.js v3.1.0\n*/ var Plotly = {{}};</script>{BOX}<script>{DRAWS}</script>",  # it holds its own
    FROM_THE_WEB.replace("} ) };", "} ).then(function(){ document.title = 'mine'; }) };"),
    f"<h3>Two panels</h3>{FROM_THE_WEB}",
    f'{FROM_THE_WEB}<img src="data:image/png;base64,AA==">',
    FROM_THE_WEB + BY_JUPYTER,
    FROM_THE_WEB.replace('"type":"scatter"}]', '"type":"scatter"'),  # no JSON
])
def test_one_that_draws_itself_or_says_more_than_the_chart_stays_in_its_frame(html):
    assert _shown(html) == {"t": "html", "v": html, "script": True}


@pytest.mark.parametrize("box, height", [("height:900px; width:100%;", 900), ("height:525.5px;", 525), ("height:100%; width:100%;", None)])
def test_the_height_of_its_box_is_the_figures_where_it_has_none(box, height):
    html = FROM_THE_WEB.replace("height:482px; width:100%;", "color:red").replace('"height":1000,', "").replace("height:1000px; width:100%;", box)
    assert _shown(html)["v"]["layout"].get("height") == height


def test_an_animation_keeps_its_frames_and_a_figure_too_deep_stays_in_its_frame():
    frames = ".then(function(){ Plotly.addFrames('a1', [{\"data\":[{\"y\":[1]}]}]); }).then(function(){ Plotly.animate('a1', null); })"
    assert _shown(FROM_THE_WEB.replace("} ) };", "} )" + frames + " };"))["v"]["frames"] == [{"data": [{"y": [1]}]}]
    assert _shown(FROM_THE_WEB.replace("[3,4]", "[" * 90 + "]" * 90))["t"] == "html"


@pytest.mark.parametrize("junk", ["<", "<style>", "<script>", "<style ", "<script></script>", "<div style=", "Plotly.newPlot(", ".then(function(){ "])
def test_no_output_makes_the_build_slow(junk):
    """0.2 MB of `<` took 11 seconds, and ten times that, a hundred times as long."""
    began = time.perf_counter()
    _shown(FROM_THE_WEB + junk * (1_000_000 // len(junk)))
    assert time.perf_counter() - began < 5


def test_altair_from_the_web_is_not_taken_for_one():
    html = '<div id="v"></div><script src="https://cdn.jsdelivr.net/npm/vega@5"></script><script>vegaEmbed("#v", {})</script>'
    assert _shown(html)["t"] == "html"
