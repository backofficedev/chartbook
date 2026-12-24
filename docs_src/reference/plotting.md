# Plotting Reference

`chartbook.plotting` creates interactive Plotly HTML and static PNG/PDF charts from pandas DataFrames, polars DataFrames, or polars LazyFrames. For a quick introduction, see {doc}`../guide/plotting`.

## Chart types

- `chartbook.plotting.line(df, x=..., y=..., regression_line=False, ...)` — Line chart (`y` can be a column or list of columns).
- `chartbook.plotting.bar(df, x=..., y=..., stacked=False, ...)` — Bar chart (grouped or stacked).
- `chartbook.plotting.scatter(df, x=..., y=..., size=..., color_by=..., regression_line=False, ...)` — Scatter plot.
- `chartbook.plotting.pie(df, names=..., values=..., ...)` — Pie chart.
- `chartbook.plotting.area(df, x=..., y=..., stacked=True, ...)` — Area chart (stacked unless you say `stacked=False`).
- `chartbook.plotting.dual(df, x=..., left_y=..., right_y=..., left_type=..., right_type=..., ...)` — Dual-axis chart combining `"line"`, `"bar"`, `"scatter"`, or `"area"`.

All chart functions return a `ChartResult`:
- `.show()` displays the Plotly figure inline.
- `.figure` exposes the Plotly `Figure`; `.mpl_figure` and `.mpl_axes` expose the Matplotlib figure and axes.
- `.save(chart_id)` writes 5 files into `_output/` (`{chart_id}.html`, `{chart_id}.png`, `{chart_id}_wide.png`, `{chart_id}.pdf`, `{chart_id}_wide.pdf`) and returns `ChartResult` (with `.paths`, `.html_path`, `.png_path`, `.pdf_path`, etc.). `chart_id` must not contain `/ \ : < > " | ? *` or start with `-` or `.`.

## Overlays

`line` takes them all. `bar`, `area` and `dual` take `nber_recessions`, `hlines` and `shaded_regions`; `scatter` takes `hlines` and `vlines`; `pie` takes none.

- `nber_recessions=True`: shades U.S. NBER recessions (fetched from FRED `USREC` via `pandas-datareader`; requires network access; when they cannot be fetched, the chart is drawn without them, with a warning).
- `hlines=[{"y": ..., "color": ..., "dash": ..., "width": ..., "label": ...}]`
- `vlines=[{"x": ..., "color": ..., "dash": ..., "width": ..., "label": ...}]`
- `shaded_regions=[{"x0": ..., "x1": ..., "color": ..., "alpha": ..., "label": ...}]`
- `bands=[{"y_upper": ..., "y_lower": ..., "color": ..., "alpha": ..., "label": ...}]`

`dash` is one of `"solid"`, `"dash"`, `"dot"`, `"dashdot"`.

## Writing a plotting backend

A **backend** is an object that knows how to draw ChartBook's chart types with one plotting library. Two ship with ChartBook — `plotly` and `matplotlib` — and a third-party package can register more via the `chartbook_plotting` entry-point group.

```{admonition} What a third-party backend is used for today
:class: important

A registered backend is discoverable and callable via `get_backend("yours")`, but `chartbook.plotting.line()` and its siblings always use the built-in `plotly` and `matplotlib` backends.
```

### The contract

Subclass `chartbook.plotting.backends.BaseBackend` (or implement `PlottingBackend`):

| Member | Required | What it is |
|---|---|---|
| `name` | yes | Property returning the backend's name string (e.g. `"vegalite"`) |
| `create_line(df, config, overlay, output_path, size)` | yes | Draw a line chart to `output_path` |
| `create_bar(...)` | yes | Draw a bar chart |
| `create_scatter(...)` | yes | Draw a scatter plot |
| `create_pie(...)` | yes | Draw a pie chart |
| `create_area(...)` | yes | Draw an area chart |
| `create_dual_axis(df, config, overlay, output_path, size)` | no | Draw a dual-axis chart (default raises `NotImplementedError`) |

Every `create_*` method takes `(df: pd.DataFrame, config: ChartConfig | DualAxisConfig, overlay: OverlayConfig, output_path: Path, size: tuple[float, float])` (where `size` is inches) and returns `None`.

### Complete example

```{literalinclude} ../_examples/vegalite_backend.py
:language: python
```

### Registering and using a backend

In `pyproject.toml`:

```toml
[project.entry-points.chartbook_plotting]
vegalite = "chartbook_vegalite:backend"
```

Or at runtime:

```python
from pathlib import Path
from chartbook.plotting import ChartConfig, OverlayConfig
from chartbook.plotting.backends import get_backend, list_backends, register_backend

register_backend(VegaLiteBackend())
sorted(list_backends())  # ['matplotlib', 'plotly', 'vegalite']

config = ChartConfig(chart_type="line", x="date", y=["gdp"], title="GDP")
get_backend("vegalite").create_chart(
    df, config, OverlayConfig(), Path("_output/gdp.vl.json"), size=(8, 6)
)
```

### `ChartConfig`

Fields: `chart_type`, `x`, `y` (`list[str]`), `title`, `caption`, `note`, `source`, `color`, `labels`, `x_title`, `y_title`, `x_range`, `y_range`, `x_tickformat`, `y_tickformat`, `stacked`, `size`, `color_by`, `names`, `values`, `chart_id`, `extra_kwargs`.

### `OverlayConfig`

Fields: `nber_recessions`, `hlines`, `vlines`, `shaded_regions`, `bands`, `regression_line`.

### `DualAxisConfig`

Fields: `x`, `left_y`, `right_y`, `left_type`, `right_type`, `left_y_title`, `right_y_title`, `x_title`, `left_y_range`, `right_y_range`, `left_y_tickformat`, `right_y_tickformat`, `left_colors`, `right_colors`, `title`, `caption`, `note`, `source`, `chart_id`, `extra_kwargs`.
