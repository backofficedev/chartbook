"""The Fed's policy rates, from FRED: [charts.policy_rates] in chartbook.toml.

Reads the `fred` dataframe by its name, as chartbook.toml declares it, so the path is written once.
"""

from pathlib import Path

import plotly.express as px

from chartbook import assets, data

# pull_fred.py saved the dates as the index
df = data.load("fred", format="pandas").reset_index().dropna(subset=["DFEDTARU"])

labels = {
    "DFEDTARU": "Target range, upper",
    "DFEDTARL": "Target range, lower",
    "EFFR": "Effective fed funds rate",
    "SOFR": "SOFR",
}
fig = px.line(
    df,
    x="DATE",
    y=list(labels),
    title="The Fed's Policy Rates",
    labels={"value": "Percent", "variable": ""},
)
fig.for_each_trace(lambda t: t.update(name=labels.get(t.name, t.name)))

out = Path(assets.path("chart/policy_rates"))
out.parent.mkdir(parents=True, exist_ok=True)
fig.write_html(out, include_plotlyjs="cdn", div_id="policy_rates")
