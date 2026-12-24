# Make a Chart

`chartbook.plotting` turns a pandas DataFrame, polars DataFrame, or polars LazyFrame into both an interactive Plotly HTML chart for your catalog site and static PNG/PDF figures for papers and slides.

## Create and save a chart

```python
import chartbook
from chartbook import data

rates = data.load("us_treasury_curve:fed_yield_curve")

result = chartbook.plotting.line(
    rates,
    x="DATE",
    y=["SVENY02", "SVENY10"],
    title="US Treasury Yields",
    y_title="Percent",
    nber_recessions=True,
)
result.save("treasury_yields")
```

Calling `.save("treasury_yields")` writes five files into `_output/`:

| File | Format | Use |
|---|---|---|
| `treasury_yields.html` | Interactive Plotly HTML | Catalog site |
| `treasury_yields.png` / `_wide.png` | Static PNG (8×6" and 12×6") | Slides and previews |
| `treasury_yields.pdf` / `_wide.pdf` | Static PDF (8×6" and 12×6") | LaTeX papers |

Keep `_output/` in `.gitignore`: `chartbook snapshot` refuses a build that wrote files git can see and `chartbook.toml` does not declare.

`nber_recessions=True` shades U.S. recessions, with dates downloaded from FRED. With no connection, the chart is drawn without the shading, with a warning.

Then declare the chart in `chartbook.toml` so `chartbook run` tracks it and the site displays it. The data here is another pipeline's, so that pipeline must be in `[dependencies]`; `chartbook add us_treasury_curve` puts it there ({doc}`depending-on-pipelines`):

```toml
[charts.treasury_yields]
name = "US Treasury Yields"
path = "./_output/treasury_yields.html"
preview_path = "./_output/treasury_yields.png"
depends_on = ["us_treasury_curve:dataframe/fed_yield_curve"]
```

For all chart types (`bar`, `scatter`, `pie`, `area`, `dual`), overlays (`hlines`, `vlines`, `shaded_regions`, `bands`), and custom plotting backends, see {doc}`../reference/plotting`.
