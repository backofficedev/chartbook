"""Two pipelines, or two charts, that would share one page stop a site (found by a bug hunt: the second overwrote the first)."""

import pytest

from chartbook.sitefiles import refuse_pages_that_would_collide


def _pipeline(id):
    return {"kind": "Pipeline", "id": id}


def _chart(pipeline, name):
    return {"kind": "Chart", "id": f"{pipeline}:chart/{name}", "pipeline": pipeline, "ref": {"name": name}}


def test_a_slash_and_two_dashes_are_one_set_of_pages():
    with pytest.raises(ValueError, match=r"'a--b' and 'a/b' would share one set of pages"):
        refuse_pages_that_would_collide({"records": [_pipeline("a/b"), _pipeline("a--b")]})


def test_a_dot_in_a_chart_key_and_in_an_id_are_one_chart_page():
    records = [_pipeline("x"), _pipeline("x.y"), _chart("x", "y.z"), _chart("x.y", "z")]
    with pytest.raises(ValueError, match=r"x.y:chart/z and x:chart/y.z would share one chart page"):
        refuse_pages_that_would_collide({"records": records})


def test_distinct_pages_pass():
    records = [_pipeline("a/b"), _pipeline("a/c"), _chart("a/b", "z"), _chart("a/c", "z")]
    refuse_pages_that_would_collide({"records": records})


def test_the_versions_are_not_built_before_it_stops():
    from chartbook import versions

    with pytest.raises(ValueError, match="would share"):
        versions.render_listed({"records": [_pipeline("a/b"), _pipeline("a--b")]})


def test_charts_are_not_checked_where_the_react_site_is_built():
    from chartbook import versions

    records = [_pipeline("x"), _pipeline("x.y"), _chart("x", "y.z"), _chart("x.y", "z")]
    refuse_pages_that_would_collide({"records": records}, check_charts=False)
    versions.render_listed({"records": records})
