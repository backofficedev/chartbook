"""A Plotly chart that a notebook holds as HTML, with its library elsewhere: the site draws the figure itself."""

import pytest

from chartbook.writers.react import _output

DRAWS = """window.PLOTLYENV=window.PLOTLYENV || {}; if (document.getElementById("a1")) { Plotly.newPlot( "a1", [{"x":[1,2],"y":[3,4],"type":"scatter"}], {"height":1000,"title":{"text":"T"}}, {"responsive": true} ) };"""
BOX = '<div id="a1" class="plotly-graph-div" style="height:1000px; width:100%;"></div>'
CDN = '<script charset="utf-8" src="https://cdn.plot.ly/plotly-3.1.0.min.js" integrity="sha256-x" crossorigin="anonymous"></script>'
BY_JUPYTER = f'<div>{BOX}<script type="text/javascript">require(["plotly"], function(Plotly) {{ {DRAWS} }});</script></div>'
FROM_THE_WEB = f'<div style="height:482px; width:100%;">{CDN}{BOX}<script>{DRAWS}</script></div>'


def _shown(html: str) -> dict:
    return _output({"output_type": "display_data", "data": {"text/html": [html], "text/plain": ["Figure()"]}})


@pytest.mark.parametrize("html", [BY_JUPYTER, FROM_THE_WEB, "<style>.x{color:red}</style>" + FROM_THE_WEB])
def test_one_that_takes_its_library_from_outside_is_the_figure(html):
    """Its frame has no `require` and loads nothing from the web: it was an empty box."""
    shown = _shown(html)
    assert shown["t"] == "plotly"
    assert shown["v"]["data"] == [{"x": [1, 2], "y": [3, 4], "type": "scatter"}] and shown["v"]["layout"]["height"] == 1000


@pytest.mark.parametrize("html", [
    f"<script>/* the library */ var Plotly = {{}};</script>{BOX}<script>{DRAWS}</script>",  # it holds its own
    f"<h3>Two panels</h3>{FROM_THE_WEB}",
    f'{FROM_THE_WEB}<img src="data:image/png;base64,AA==">',
    FROM_THE_WEB + BY_JUPYTER,
    FROM_THE_WEB.replace('"type":"scatter"}]', '"type":"scatter"'),  # no JSON
])
def test_one_that_draws_itself_or_says_more_than_the_chart_stays_in_its_frame(html):
    assert _shown(html) == {"t": "html", "v": html, "script": True}


def test_altair_from_the_web_is_not_taken_for_one():
    html = '<div id="v"></div><script src="https://cdn.jsdelivr.net/npm/vega@5"></script><script>vegaEmbed("#v", {})</script>'
    assert _shown(html)["t"] == "html"
