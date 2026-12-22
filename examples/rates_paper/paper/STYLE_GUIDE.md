# Report Style Guide (`examples/rates_paper`)

This report follows the ChartBook Outlook design system implemented in `chartbook_outlook.sty` and `src/chart_style.py`.

## Page & Section Layout

- **One idea, one exhibit per page:** Each numbered section (`\section{...}`) states a single declarative takeaway, develops it in two ragged-right columns (`\begin{outlookcolumns}...\end{outlookcolumns}`), and supports it with one `outlooktable` or `outlookfigure` followed by `\clearpage`.
- **Natural vertical rhythm (no bottom-pinning):** Place a fixed `\vspace{18pt}` between `\end{outlookcolumns}` and the exhibit. Do **not** use `\vfill` to push exhibits to the bottom margin—when prose is concise, `\vfill` creates an awkward empty gap in the middle of the page.
- **No PDF fact-check appendix:** Keep `main.pdf` and `main-proofread.pdf` focused on the report itself. Emit citation audits separately to `notes/fact-check.md` (HTML in the catalog) and optionally `paper/fact-check.xlsx`.

## Exhibits & Tables

- **Charts (`src/chart_style.py`):** Always call `cs.use_outlook_style()` before plotting (`8 × 4.5 in`, `300 dpi`, `Source Sans`, `#D9D9D6` horizontal gridlines only, no top/right/left spines, no y-ticks, frameless legends).
- **Series color order:** Assign colors in fixed order—Navy (`#2E5EA8`) first, Teal (`#0E93A8`) second, Orange (`#C05131`) third. Reserve Tan (`#D9A583` / `#EBCDB6`) strictly for reference bands and motif rules.
- **Chart width in LaTeX:** Include exhibits at `0.82\linewidth` via `\cbchart[width=0.82\linewidth]{<slug>}` inside `outlookfigure` (which wraps the frame in a `minipage` so headers never split from figures).
- **Tables:** Use `booktabs` rules only (`\toprule`, `\midrule`, `\bottomrule`, never vertical rules) inside `outlooktable`.

## Print vs. Proofreading Builds

- **Print (`paper/main.pdf`):** Compiled with `\def\cbPrintMode{}` so `\cbLinksfalse` renders all verified numbers in body ink with zero hyperlinks.
- **Proofreading (`paper/main-proofread.pdf`):** Compiled with `\cbLinkstrue` (and `--catalog-url` in `chartbook export tex`) so every `\cbcheck` number renders in `OutlookOrange` and clicks straight to its catalog record.
