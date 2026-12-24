"""``chartbook.plotting`` was removed in ChartBook 0.8.0: importing it says so, and what to do."""

raise ImportError(
    "chartbook.plotting was removed in ChartBook 0.8.0. Draw the chart with a plotting library of your own, such as plotly or "
    "matplotlib (install it too: ChartBook no longer brings one), save the file, and name it as `path` under [charts.<name>] "
    "in chartbook.toml. See https://backofficedev.github.io/chartbook/upgrading-to-0.8.0.html",
    name="chartbook.plotting",
)
