"""Write and execute a notebook that uses every feature myst-nb renders on the Sphinx sites.

It is the parity test for the React writer's notebook pages: the same file is
built by Sphinx (myst-nb, with ChartBook's MyST extensions) and by the React
shell, and the two are compared by eye.

    python make_kitchen_sink.py            # writes kitchen_sink.ipynb beside this file
"""

import base64
from pathlib import Path

import nbformat
from nbclient import NotebookClient

HERE = Path(__file__).parent


def _badge() -> str:
    """A small PNG, as someone would paste into a cell."""
    import io

    import matplotlib

    matplotlib.use("agg")
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(2.4, 0.6), dpi=100)
    fig.patch.set_facecolor("#1baf7a")
    fig.text(0.5, 0.5, "pasted image", ha="center", va="center", color="white", fontsize=13)
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


PIXEL = _badge()

md = nbformat.v4.new_markdown_cell
code = nbformat.v4.new_code_cell

cells = [
    md("# Kitchen sink\n\nEvery feature a notebook page must show, in one notebook."),
    md(
        "## Math\n\n"
        "Inline: $E = mc^2$, and $\\sum_{i=1}^n x_i^2$.\n\n"
        "Display, with a label:\n\n"
        "$$\n\\hat\\beta = (X^\\top X)^{-1} X^\\top y\n$$ (eq-ols)\n\n"
        "An `amsmath` environment with no dollars:\n\n"
        "\\begin{align}\n"
        "r_t &= \\mu + \\varepsilon_t \\\\\n"
        "\\sigma_t^2 &= \\omega + \\alpha \\varepsilon_{t-1}^2 + \\beta \\sigma_{t-1}^2\n"
        "\\end{align}\n\n"
        "And a reference back to {eq}`eq-ols`."
    ),
    md(
        "## MyST syntax\n\n"
        ":::{note}\nA colon-fence admonition, with **bold** and `code`.\n:::\n\n"
        "```{warning}\nA backtick-fence directive.\n```\n\n"
        ":::{admonition} A custom title\n:class: tip\nAn admonition with its own title.\n:::\n\n"
        "Duration\n: How long a bond's cash flows take to arrive, weighted by value.\n\n"
        "- [x] a task done\n- [ ] a task to do\n\n"
        "| Tenor | Yield |\n|---|---:|\n| 2Y | 4.21 |\n| 10Y | 4.47 |\n\n"
        "A footnote[^1], ~~struck~~ text, and a link: https://www.federalreserve.gov.\n\n"
        "[^1]: The footnote's text.\n\n"
        "<div class=\"raw\"><b>Raw HTML</b> in markdown.</div>"
    ),
    md("An image pasted into the cell:\n\n![pixel](attachment:pixel.png)"),
    code("print('to stdout')\nimport sys\nprint('to stderr', file=sys.stderr)"),
    code("import pandas as pd\npd.DataFrame({'tenor': ['2Y', '10Y'], 'yield': [4.21, 4.47]}).set_index('tenor')"),
    code(
        "import matplotlib\nmatplotlib.use('agg')\nimport matplotlib.pyplot as plt\n%matplotlib inline\n"
        "fig, ax = plt.subplots(figsize=(5, 2.4))\nax.plot([1, 3, 2, 4])\nax.set_title('A matplotlib PNG')\nplt.show()"
    ),
    code(
        "from IPython.display import SVG, Math, Latex, HTML, Markdown, display\n"
        "display(SVG('<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"120\" height=\"40\"><rect width=\"120\" height=\"40\" rx=\"6\" fill=\"#2a78d6\"/></svg>'))\n"
        "display(Math(r'\\frac{\\partial V}{\\partial t} + \\tfrac12 \\sigma^2 S^2 \\frac{\\partial^2 V}{\\partial S^2} = rV'))\n"
        "display(Latex(r'Black–Scholes, as \\(\\LaTeX\\): $d_1 = \\frac{\\ln(S/K)}{\\sigma\\sqrt{T}}$'))\n"
        "display(Markdown('Markdown **from code**, with $x^2$.'))"
    ),
    code(
        "import plotly.express as px\n"
        "px.line(x=[2020, 2021, 2022, 2023], y=[0.1, 0.2, 4.3, 5.3], title='A plotly figure')"
    ),
    code(
        "HTML('<div id=\"live\">Scripted HTML: waiting</div>'\n"
        "     '<script>document.getElementById(\"live\").textContent = \"Scripted HTML: ran\";</script>')"
    ),
    code("# tags: remove-input\nprint('Only the output of this cell is shown.')", metadata={"tags": ["remove-input"]}),
    code("# tags: hide-input\nprint('The input of this cell is folded away.')", metadata={"tags": ["hide-input"]}),
    code("# tags: remove-output\nprint('You should not see this output.')", metadata={"tags": ["remove-output"]}),
    code("# tags: remove-cell\nprint('You should not see this cell at all.')", metadata={"tags": ["remove-cell"]}),
    code(
        "# tags: raises-exception\ndef f(x):\n    return 1 / x\n\nf(0)",
        metadata={"tags": ["raises-exception"]},
    ),
]
cells[3]["attachments"] = {"pixel.png": {"image/png": PIXEL}}

nb = nbformat.v4.new_notebook(cells=cells)
nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
NotebookClient(nb, timeout=120, kernel_name="python3", allow_errors=True).execute()
out = HERE / "kitchen_sink.ipynb"
nbformat.write(nb, out)
print("wrote", out)
