"""Repo reference rates, from the OFR's Short-term Funding Monitor: [charts.repo_reference_rates] in chartbook.toml.

Reads the `ofr_repo` dataframe by its name, as chartbook.toml declares it.
"""

from pathlib import Path

import plotly.express as px

from chartbook import assets, data

# pull_ofr_api_data.py saved the dates as the index
df = data.load("ofr_repo", format="pandas").reset_index()

labels = {
    "FNYR-BGCR-A": "Broad General Collateral Rate",
    "FNYR-TGCR-A": "Tri-Party General Collateral Rate",
    "REPO-TRI_AR_OO-P": "Tri-party overnight average rate",
}
fig = px.line(
    df,
    x="Date",
    y=list(labels),
    title="Repo Reference Rates",
    labels={"value": "Percent", "variable": ""},
)
fig.for_each_trace(lambda t: t.update(name=labels.get(t.name, t.name)))

out = Path(assets.path("chart/repo_reference_rates"))
out.parent.mkdir(parents=True, exist_ok=True)
fig.write_html(out, include_plotlyjs="cdn", div_id="repo_reference_rates")
