"""Treasury yields from the Fed's zero-coupon curve: [charts.treasury_yields] in chartbook.toml.

Reads the `fed_yield_curve` dataframe by its name, as chartbook.toml declares it.
"""

from pathlib import Path

import plotly.express as px

from chartbook import assets, data

# load_fed_yield_curve.py saved the dates as the index
df = data.load("fed_yield_curve", format="pandas").reset_index()

labels = {"SVENY02": "2-year", "SVENY10": "10-year", "SVENY30": "30-year"}
fig = px.line(
    df,
    x="Date",
    y=list(labels),
    title="Zero-Coupon Treasury Yields",
    labels={"value": "Percent", "variable": ""},
)
fig.for_each_trace(lambda t: t.update(name=labels.get(t.name, t.name)))

out = Path(assets.path("chart/treasury_yields"))
out.parent.mkdir(parents=True, exist_ok=True)
fig.write_html(out, include_plotlyjs="cdn", div_id="treasury_yields")
