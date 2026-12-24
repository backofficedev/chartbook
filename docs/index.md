# ChartBook

<div class="cb-hero">
<p class="cb-hero-title">Package management for data science projects.</p>
<p class="cb-hero-sub">Declare what each project makes and what it depends on. ChartBook locks the
versions, traces the lineage and catalogs it all, so you and your coding agents can find, reuse and
audit every result.</p>
</div>

```{code-block} bash
:class: cb-hero-install
uv pip install chartbook
```

<div class="cb-hero-bar">
<a class="cb-btn-primary" href="getting-started.html">Quickstart: 5 Minutes</a>
<a class="cb-btn-secondary" href="tutorials/explore-a-catalog.html">Explore a Catalog</a>
</div>

```{raw} html
<div class="cb-showcase" id="cb-hero-showcase">
  <div class="cb-showcase-tabs" role="tablist" aria-label="ChartBook demo views">
    <button type="button" class="cb-showcase-tab" role="tab" aria-selected="true" data-slide="0">Agent CLI &amp; Python</button>
    <button type="button" class="cb-showcase-tab" role="tab" aria-selected="false" data-slide="1">Team Catalog Site</button>
    <button type="button" class="cb-showcase-tab" role="tab" aria-selected="false" data-slide="2">Verified Lineage</button>
    <button type="button" class="cb-showcase-tab" role="tab" aria-selected="false" data-slide="3">Verified PDF Report</button>
  </div>

  <div class="cb-showcase-stage">
    <div class="cb-showcase-slide is-active" data-slide="0">
      <video autoplay loop muted playsinline controls aria-label="Terminal recording: chartbook ls dataframes, chartbook search, chartbook get-docs, and Python data.load">
        <source src="_static/tapes/catalog.webm" type="video/webm">
        <source src="_static/tapes/catalog.mp4" type="video/mp4">
      </video>
    </div>

    <div class="cb-showcase-slide" data-slide="1">
      <img src="_static/screenshots/tutorial-catalog-home-light.png" alt="ChartBook catalog home page showing cards for charts, dataframes, models, pipelines, and lineage" class="only-light">
      <img src="_static/screenshots/tutorial-catalog-home-dark.png" alt="ChartBook catalog home page showing cards for charts, dataframes, models, pipelines, and lineage" class="only-dark">
    </div>

    <div class="cb-showcase-slide" data-slide="2">
      <img src="_static/screenshots/tutorial-lineage-light.png" alt="Interactive lineage graph tracing pipelines, datasets, charts, tables, and models across repositories" class="only-light">
      <img src="_static/screenshots/tutorial-lineage-dark.png" alt="Interactive lineage graph tracing pipelines, datasets, charts, tables, and models across repositories" class="only-dark">
    </div>

    <div class="cb-showcase-slide" data-slide="3">
      <img src="_static/screenshots/report-pdf-spread-light.png" alt="Institutional Outlook PDF report showing cover and verified two-column prose with orange catalog-linked numbers" class="only-light">
      <img src="_static/screenshots/report-pdf-spread-dark.png" alt="Institutional Outlook PDF report showing cover and verified two-column prose with orange catalog-linked numbers" class="only-dark">
    </div>
  </div>

  <p class="cb-showcase-caption" id="cb-showcase-caption">
    Your agents query the catalog from the terminal (<code>chartbook ls</code>, <code>get-docs</code>, <code>path</code>) and load pinned data directly in Python with <code>data.load()</code>.
  </p>
</div>

<script>
(() => {
  const root = document.getElementById("cb-hero-showcase");
  if (!root) return;
  const tabs = [...root.querySelectorAll(".cb-showcase-tab")];
  const slides = [...root.querySelectorAll(".cb-showcase-slide")];
  const caption = document.getElementById("cb-showcase-caption");
  const captions = [
    'Your agents query the catalog from the terminal (<code>chartbook ls</code>, <code>get-docs</code>, <code>path</code>) and load pinned data directly in Python with <code>data.load()</code>.',
    'One searchable, static site covers every snapshot in your stores—charts, datasets, models, tables, claims, and versions, with no server.',
    'Click any pipeline, dataset, chart, or claim to trace its exact upstream dependencies, commits, and content hashes across projects.',
    'Build publication-ready PDF reports where every orange number is checked against upstream pipelines and links directly into the catalog.'
  ];
  let idx = 0;

  function show(next) {
    idx = (next + slides.length) % slides.length;
    tabs.forEach((t, i) => t.setAttribute("aria-selected", String(i === idx)));
    slides.forEach((s, i) => s.classList.toggle("is-active", i === idx));
    caption.innerHTML = captions[idx];

    const vid = slides[0].querySelector("video");
    if (vid) {
      if (idx === 0) {
        vid.currentTime = 0;
        vid.play().catch(() => {});
      } else {
        vid.pause();
      }
    }
  }

  tabs.forEach((t) => {
    t.addEventListener("click", () => show(Number(t.dataset.slide)));
  });
})();
</script>
```

## What are you trying to do?

Each guide below follows one continuous, runnable demo (`us-macro-indicators` & `us-treasury-curve` → local catalog → `treasury-rate-forecasts` → `us-rates-outlook`)—jump straight to what you need, or read in order from a folder of notebooks to a verified PDF report:

- {doc}`"I have a folder of Jupyter notebooks and Markdown notes and want to turn them into one clean HTML site." <guide/notes-and-notebooks>`
- {doc}`"My charts and tables live in scripts nobody can find, me included." <guide/find-your-work>`
- {doc}`"My team should see and reuse the same results, without a server." <guide/catalogs-and-data>`
- {doc}`"Another project needs my cleaned data, at a version that won't change under it." <guide/depending-on-pipelines>`
- {doc}`"My coding agent guesses paths and rebuilds data we already have." <guide/agents>`
- {doc}`"The numbers in my paper or report must match the code, after every data refresh." <guide/numbers-in-a-paper>`
- {doc}`"Before this goes out, what does this number rest on, and who checked it?" <guide/audit-a-result>`
- {doc}`"This output cost money or GPU hours. Nobody may remake it by accident." <guide/keeping-costly-outputs>`

## Why ChartBook

<p class="cb-section-lead">Coding agents make analysis cheap to produce and hard to trust. A chart appears, but which data made it, which version of that data, and could anyone make it again? Across dozens of projects those questions pile up, and every agent session starts without knowing what the last one built.</p>

ChartBook treats each project like a package. A project declares what it makes (datasets, charts, models) and what it depends on. `chartbook snapshot` freezes a committed build, and `chartbook.lock` records the upstream snapshots it reads (`inputs`) and the hashes of its own dataframes (`outputs`), so anyone who clones the repo can check their data without a shared store. Your code and your build tool stay as they are. From that you can:

::::{grid} 1 2 2 2
:gutter: 3

:::{grid-item-card} {octicon}`package-dependencies;1.5em` Depend
:link: guide/depending-on-pipelines
:link-type: doc
Read another project's dataset by name with `data.load("us_treasury_curve:repo_public")`, pinned by content hash. Nothing moves until you run `chartbook lock inputs --update`.
:::

:::{grid-item-card} {octicon}`history;1.5em` Reproduce
:link: guide/depending-on-pipelines
:link-type: doc
Every snapshot records its commit and the exact upstream versions it was pinned to, so a rebuild starts from the same code and the same upstream data.
:::

:::{grid-item-card} {octicon}`git-branch;1.5em` Trace
:link: guide/audit-a-result
:link-type: doc
`chartbook lineage` follows a pipeline's pins back through every upstream snapshot, commit and hash, and the catalog shows which dataset each chart and model came from. Your projects become one knowledge graph of what was made from what.
:::

:::{grid-item-card} {octicon}`search;1.5em` Find
:link: guide/catalogs-and-data
:link-type: doc
One catalog covers every project, asset and version in your stores, with schemas and docs. Keep a store on Google Drive, Dropbox or a shared drive and your team reads the same snapshots, with no server.
:::

:::{grid-item-card} {octicon}`hubot;1.5em` Expose
:link: guide/agents
:link-type: doc
`chartbook install agents` teaches your coding agents to use the catalog: a skill for Claude Code, and an `AGENTS.md` section for Cursor and others. They search it, read the docs and load data by name instead of guessing paths.
:::

:::{grid-item-card} {octicon}`book;1.5em` Unify
:link: guide/find-your-work
:link-type: doc
Every project uses the same small manifest and looks the same in the catalog. There is nothing you have to design per project.
:::

::::

## The everyday commands

<p class="cb-section-lead">You don't need to learn a sprawling framework. Seven commands handle starting a project, building, locking inputs and outputs, snapshotting, browsing your catalog, and teaching your coding agent.</p>

| You type | It does |
|---|---|
| `chartbook init` | Once: starts a project from the template, in a new folder |
| `chartbook run` | Builds this pipeline: locks inputs and outputs, runs its build script, and checks declared assets |
| `chartbook lock inputs` | Locks unlocked upstream dependencies in `chartbook.lock` (`--update` moves existing locks forward) |
| `chartbook lock outputs` | Updates or clears this pipeline's own output data hashes in `chartbook.lock` |
| `chartbook snapshot` | Puts that build in your store, labelled with its commit, where other pipelines read it and the catalog shows it. Commit first |
| `chartbook catalog open` | Opens the catalog in your browser: every snapshot in your stores |
| `chartbook install agents` | Once per project: teaches your coding agent ChartBook |

## One catalog for your team and your agents

<p class="cb-section-lead">Humans browse the catalog website; coding agents query the exact same metadata through a lightweight, token-efficient CLI and <code>llms.txt</code>.</p>

| Question | Your team, in the browser | Your agents, in the terminal |
|---|---|---|
| **What exists?** | Catalog home page & search | `chartbook ls --json` or `llms.txt` |
| **What is this dataset?** | Dataset page, schema & glimpse | `chartbook get-docs us_treasury_curve:repo_public` |
| **How do I use it?** | Copy-paste snippet on the page | `data.load("us_treasury_curve:repo_public")` or `chartbook path` |
| **Can I trust it?** | Provenance table & Versions page | `chartbook lineage --json` & `chartbook.lock` |

## Minimal by design—works with any stack

<p class="cb-section-lead">ChartBook never locks you into a workflow engine. Keep your existing Python scripts, R, Stata, SQL, or Makefiles—just describe what the folder produces in <code>chartbook.toml</code>.</p>

::::{tab-set}

:::{tab-item} chartbook.toml
```toml
[project]
name = "My Pipeline"
description = "A demo pipeline: two random walks and a chart of them"

[scripts]
build = "python src/build_chart.py"

[dataframes.walks]
name = "Random Walks"
description = "Two simulated random walk series"
sources = ["Simulated"]
path = "./_data/walks.parquet"
date_col = "date"
docs = "365 daily observations of two cumulative-sum series."

[charts.random_walks]
name = "Two Random Walks"
description = "Cumulative sums of daily standard-normal draws"
depends_on = ["dataframe/walks"]
path = "./_output/random_walks.png"
docs = "Both series are pure noise. Any pattern you see is your brain's doing."
```
:::

:::{tab-item} src/build_chart.py
```python
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from chartbook import data

rng = np.random.default_rng(seed=42)
df = pd.DataFrame({
    "date": pd.date_range("2024-01-01", periods=365, freq="D"),
    "walk_a": rng.standard_normal(365).cumsum() + 100,
    "walk_b": rng.standard_normal(365).cumsum() + 100,
})
df.to_parquet(data.path("walks"))  # chartbook.toml says where "walks" goes

Path("_output").mkdir(parents=True, exist_ok=True)
fig, ax = plt.subplots(figsize=(8, 4.5))
ax.plot(df["date"], df["walk_a"], label="walk_a")
ax.plot(df["date"], df["walk_b"], label="walk_b")
ax.set_title("Two Random Walks")
ax.legend()
fig.tight_layout()
fig.savefig("_output/random_walks.png", dpi=150)
plt.close(fig)
```
:::

:::{tab-item} Terminal
```console
$ git init                                   # if the folder is not in git yet
$ chartbook run                              # runs build script & checks outputs
$ git add -A && git commit -m "First build"
$ chartbook snapshot                         # saves verified snapshot to your store
$ chartbook catalog open                     # opens the catalog in your browser
```
:::

::::

Once snapshotted, any other pipeline—or any coding agent—can load that dataset by name, pinned to those exact bytes:

```python
from chartbook import data

walks = data.load("my_pipeline:walks")
```

## Where to go next

::::{grid} 1 2 2 2
:gutter: 3

:::{grid-item-card} {octicon}`rocket;1.4em` Quickstart (5 min)
:link: getting-started
:link-type: doc
Build your first minimal pipeline, take a snapshot, and open your catalog.
:::

:::{grid-item-card} {octicon}`hubot;1.4em` Let Your Agent Use It
:link: guide/agents
:link-type: doc
Turn your catalog into a skills layer for Claude Code, Cursor, and other agents.
:::

:::{grid-item-card} {octicon}`check-circle;1.4em` Keep Numbers True in a Paper
:link: guide/numbers-in-a-paper
:link-type: doc
Tie claims, tables, and numbers in LaTeX directly to your build.
:::

:::{grid-item-card} {octicon}`book;1.4em` Explore a Catalog
:link: tutorials/explore-a-catalog
:link-type: doc
Hands-on tutorial: run the four example pipelines and audit a paper back to its source.
:::

::::

```{toctree}
:hidden:
:caption: Get Started

getting-started
tutorials/explore-a-catalog
guide/concepts
```

```{toctree}
:hidden:
:caption: Use Cases

guide/notes-and-notebooks
guide/find-your-work
guide/catalogs-and-data
guide/depending-on-pipelines
guide/agents
guide/numbers-in-a-paper
guide/audit-a-result
guide/keeping-costly-outputs
```

```{toctree}
:hidden:
:caption: Reference

reference/cli
reference/configuration
reference/claims-and-tables
reference/sites
reference/vocabulary
reference/api
reference/stability
```

```{toctree}
:hidden:
:caption: Project

upgrading-to-0.8.0
upgrading-to-0.7.0
changelog
roadmap
contributing
```
