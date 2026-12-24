"""The S&P 500, from Bloomberg: [charts.sp500] in chartbook.toml.

Reads the `bloomberg` dataframe by its name, as chartbook.toml declares it.
"""

from pathlib import Path

import plotly.express as px

from chartbook import assets, data

# pull_bloomberg.py saved the dates as the index
df = data.load("bloomberg", format="pandas").reset_index()

fig = px.line(
    df,
    x="Date",
    y="index",
    title="The S&P 500 Index",
    labels={"index": "Index level"},
)
fig.for_each_trace(lambda t: t.update(name="S&P 500"))

out = Path(assets.path("chart/sp500"))
out.parent.mkdir(parents=True, exist_ok=True)
fig.write_html(out, include_plotlyjs="cdn", div_id="sp500")
