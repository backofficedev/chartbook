"""What a dollar in the CRSP value-weighted index grew to: [charts.crsp_value_weighted] in chartbook.toml.

Reads the `crsp_index` dataframe by its name, as chartbook.toml declares it.
"""

from pathlib import Path

import plotly.express as px

from chartbook import assets, data

df = data.load("crsp_index", format="pandas").sort_values("caldt")
df["growth_of_a_dollar"] = (1 + df["vwretd"]).cumprod()

fig = px.line(
    df,
    x="caldt",
    y="growth_of_a_dollar",
    title="Growth of $1 in the CRSP Value-Weighted Index",
    labels={"growth_of_a_dollar": "Dollars"},
)
fig.for_each_trace(lambda t: t.update(name="Value-weighted, with dividends"))

out = Path(assets.path("chart/crsp_value_weighted"))
out.parent.mkdir(parents=True, exist_ok=True)
fig.write_html(out, include_plotlyjs="cdn", div_id="crsp_value_weighted")
