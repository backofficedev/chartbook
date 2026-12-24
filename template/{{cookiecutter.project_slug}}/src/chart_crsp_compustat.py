"""Cumulative returns of the Fama-French factors: [charts.fama_french_factors] in chartbook.toml.

Reads the `fama_french_factors` dataframe by its name, as chartbook.toml declares it.
"""

from pathlib import Path

import plotly.express as px

from chartbook import assets, data

df = data.load("fama_french_factors", format="pandas").sort_values("date")
factors = {"mktrf": "Market less the risk-free rate", "smb": "Small minus big", "hml": "High minus low"}
for factor in factors:
    df[factor] = (1 + df[factor]).cumprod()

fig = px.line(
    df,
    x="date",
    y=list(factors),
    title="Growth of $1 in the Fama-French Factors",
    labels={"value": "Dollars", "variable": ""},
)
fig.for_each_trace(lambda t: t.update(name=factors.get(t.name, t.name)))

out = Path(assets.path("chart/fama_french_factors"))
out.parent.mkdir(parents=True, exist_ok=True)
fig.write_html(out, include_plotlyjs="cdn", div_id="fama_french_factors")
