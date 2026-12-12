# ChartBook

<div class="cb-hero">
<p class="cb-hero-title">Package management for data science projects.</p>
<p class="cb-hero-sub">Declare what each project makes and what it depends on. ChartBook locks the
versions, traces the lineage and catalogs it all, so you and your coding agents can find, reuse and
audit every result.</p>
</div>

```{code-block} bash
:class: cb-hero-install
pip install chartbook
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
  </div>

  <div class="cb-showcase-stage">
    <div class="cb-showcase-slide is-active" data-slide="0">
      <video autoplay muted playsinline aria-label="Terminal recording: chartbook ls dataframes, chartbook get-docs, chartbook path, and Python data.load">
        <source src="_static/tapes/catalog.webm" type="video/webm">
        <source src="_static/tapes/catalog.mp4" type="video/mp4">
      </video>
    </div>

    <div class="cb-showcase-slide" data-slide="1">
      <img src="_static/screenshots/tutorial-catalog-home-light.png" alt="ChartBook catalog home page showing cards for charts, dataframes, models, pipelines, and versions" class="only-light">
      <img src="_static/screenshots/tutorial-catalog-home-dark.png" alt="ChartBook catalog home page showing cards for charts, dataframes, models, pipelines, and versions" class="only-dark">
    </div>

    <div class="cb-showcase-slide" data-slide="2">
      <img src="_static/screenshots/tutorial-model-light.png" alt="A model page showing the pinned upstream dataframe, commit, and verified content hash" class="only-light">
      <img src="_static/screenshots/tutorial-model-dark.png" alt="A model page showing the pinned upstream dataframe, commit, and verified content hash" class="only-dark">
    </div>
  </div>

  <p class="cb-showcase-caption" id="cb-showcase-caption">
    Your agents query the catalog from the terminal (<code>chartbook ls</code>, <code>get-docs</code>, <code>path</code>) and load pinned data directly in Python with <code>data.load()</code>.
  </p>
</div>

<script>
(function () {
  const root = document.getElementById("cb-hero-showcase");
  if (!root) return;
  const tabs = Array.from(root.querySelectorAll(".cb-showcase-tab"));
  const slides = Array.from(root.querySelectorAll(".cb-showcase-slide"));
  const caption = document.getElementById("cb-showcase-caption");
  const captions = [
    'Your agents query the catalog from the terminal (<code>chartbook ls</code>, <code>get-docs</code>, <code>path</code>) and load pinned data directly in Python with <code>data.load()</code>.',
    'One searchable catalog website over every pipeline, dataset, chart, model, and version in your shared stores—built automatically with <code>chartbook catalog open</code>.',
    'Every downstream chart and model records its exact upstream commit and content hash, so you can verify everything your team and agents build.'
  ];

  let idx = 0;
  let timer = null;
  let paused = false;

  function show(next, userInitiated) {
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

    clearTimeout(timer);
    if (userInitiated) paused = true;
    if (!paused) scheduleNext();
  }

  function scheduleNext() {
    clearTimeout(timer);
    if (idx === 0) {
      const vid = slides[0].querySelector("video");
      if (vid) {
        vid.onended = () => { if (!paused) show(1, false); };
        return;
      }
    }
    timer = setTimeout(() => { if (!paused) show(idx + 1, false); }, 6500);
  }

  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => show(i, true));
  });

  root.addEventListener("mouseenter", () => { clearTimeout(timer); });
  root.addEventListener("mouseleave", () => { if (!paused && idx !== 0) scheduleNext(); });

  const vid = slides[0].querySelector("video");
  if (vid) {
    vid.onended = () => { if (!paused) show(1, false); };
  }
})();
</script>
```

## Why ChartBook

<p class="cb-section-lead">Coding agents make analysis cheap to produce and hard to trust. A chart appears, but which data made it, which version of that data, and could anyone make it again? Across dozens of projects those questions pile up, and every agent session starts without knowing what the last one built.</p>

ChartBook treats each project like a package. A project declares what it makes (datasets, charts, models) and what it depends on. `chartbook snapshot` freezes a committed build, and `chartbook.lock` pins each dataset it reads from another project to an exact snapshot. Your code and your build tool stay as they are. From that you can:

::::{grid} 1 2 2 2
:gutter: 3

:::{grid-item-card} {octicon}`package-dependencies;1.5em` Depend
:link: guide/depending-on-pipelines
:link-type: doc
Read another project's dataset by name with `data.load("yield_curve:repo_public")`, pinned by content hash. Nothing moves until you run `chartbook pin --update`.
:::

:::{grid-item-card} {octicon}`history;1.5em` Reproduce
:link: guide/depending-on-pipelines
:link-type: doc
Every snapshot records its commit and the exact upstream versions it was pinned to, so a rebuild starts from the same code and the same upstream data.
:::

:::{grid-item-card} {octicon}`git-branch;1.5em` Trace
:link: tutorials/explore-a-catalog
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
:link: guide/documenting-a-pipeline
:link-type: doc
Every project uses the same small manifest and looks the same in the catalog. There is nothing you have to design per project.
:::

::::

## Four commands cover 95% of your day

<p class="cb-section-lead">You don't need to learn a sprawling framework. Once a pipeline has a small <code>chartbook.toml</code> manifest, four everyday commands handle building, snapshotting, updating dependencies, and browsing your catalog.</p>

<div class="cb-cmd-grid">
  <div class="cb-cmd-card">
    <span class="cb-cmd-step">1. Build</span>
    <code class="cb-cmd-code">chartbook run</code>
    <p class="cb-cmd-desc">Pins any new dependencies, runs your build script, and verifies that every declared output was created.</p>
  </div>
  <div class="cb-cmd-card">
    <span class="cb-cmd-step">2. Snapshot</span>
    <code class="cb-cmd-code">chartbook snapshot</code>
    <p class="cb-cmd-desc">Freezes a committed build into your store by content hash so other pipelines, teammates, and agents can use it.</p>
  </div>
  <div class="cb-cmd-card">
    <span class="cb-cmd-step">3. Update</span>
    <code class="cb-cmd-code">chartbook pin --update</code>
    <p class="cb-cmd-desc">Pulls the newest snapshots from upstream pipelines into <code>chartbook.lock</code> when <em>you</em> are ready.</p>
  </div>
  <div class="cb-cmd-card">
    <span class="cb-cmd-step">4. Browse</span>
    <code class="cb-cmd-code">chartbook catalog open</code>
    <p class="cb-cmd-desc">Builds and opens one searchable website covering every pipeline, dataset, chart, and version in your stores.</p>
  </div>
</div>

Two one-time helpers round it out: `chartbook install agents` teaches your coding agent how to use your catalog, and `chartbook init` scaffolds a batteries-included project if you want a full template.

## One catalog for your team and your agents

<p class="cb-section-lead">Humans browse the catalog website; coding agents query the exact same metadata through a lightweight, token-efficient CLI and <code>llms.txt</code>.</p>

| Question | Your team, in the browser | Your agents, in the terminal |
|---|---|---|
| **What exists?** | Catalog home page & search | `chartbook ls --json` or `llms.txt` |
| **What is this dataset?** | Dataset page, schema & glimpse | `chartbook get-docs yield_curve:repo_public` |
| **How do I use it?** | Copy-paste snippet on the page | `data.load("yield_curve:repo_public")` or `chartbook path` |
| **Can I trust it?** | Provenance table & Versions page | `chartbook lineage --json` & `chartbook.lock` |

## Minimal by design—works with any stack

<p class="cb-section-lead">ChartBook never locks you into a workflow engine. Keep your existing Python scripts, R, Stata, SQL, or Makefiles—just describe what the folder produces in <code>chartbook.toml</code>.</p>

<div class="cb-stack-row">
  <span class="cb-stack-pill">Python</span>
  <span class="cb-stack-pill">Polars &amp; Pandas</span>
  <span class="cb-stack-pill">DuckDB</span>
  <span class="cb-stack-pill">R &amp; Stata</span>
  <span class="cb-stack-pill">SQL &amp; Notebooks</span>
  <span class="cb-stack-pill">Claude Code &amp; Cursor</span>
  <span class="cb-stack-pill">Git</span>
</div>

::::{tab-set}

:::{tab-item} chartbook.toml
```{literalinclude} _examples/quickstart/chartbook.toml
:language: toml
```
:::

:::{tab-item} src/build_chart.py
```{literalinclude} _examples/quickstart/src/build_chart.py
:language: python
```
:::

:::{tab-item} Terminal
```console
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

```{image} _static/diagrams/ecosystem-light.svg
:alt: Pipelines in Python, R and Stata each publish snapshots to one store; the catalog site, your agents and downstream pipelines read from it
:class: only-light
:align: center
```

```{image} _static/diagrams/ecosystem-dark.svg
:alt: Pipelines in Python, R and Stata each publish snapshots to one store; the catalog site, your agents and downstream pipelines read from it
:class: only-dark
:align: center
```

## Where to go next

::::{grid} 1 2 2 2
:gutter: 3

:::{grid-item-card} {octicon}`rocket;1.4em` Quickstart (5 min)
:link: getting-started
:link-type: doc
Build your first minimal pipeline, take a snapshot, and open your catalog.
:::

:::{grid-item-card} {octicon}`hubot;1.4em` Working with AI Agents
:link: guide/agents
:link-type: doc
Turn your catalog into a skills layer for Claude Code, Cursor, and other agents.
:::

:::{grid-item-card} {octicon}`repo-forked;1.4em` Linking Pipelines Together
:link: guide/depending-on-pipelines
:link-type: doc
Depend on upstream snapshots, lock exact versions, and update safely with `pin --update`.
:::

:::{grid-item-card} {octicon}`book;1.4em` Explore a Real Catalog
:link: tutorials/explore-a-catalog
:link-type: doc
Hands-on tutorial: connect three public-data pipelines and audit a model back to its source.
:::

::::

```{toctree}
:hidden:
:caption: Get Started

getting-started
tutorials/explore-a-catalog
```

```{toctree}
:hidden:
:caption: Core Use Cases

guide/agents
guide/depending-on-pipelines
guide/catalogs-and-data
guide/documenting-a-pipeline
```

```{toctree}
:hidden:
:caption: Guides

guide/starting-a-project
guide/reading-and-writing-data
guide/keeping-costly-outputs
guide/claims
guide/tables
guide/reviews
guide/plotting
guide/reading-a-warehouse
guide/plotting-backends
guide/gallery
```

```{toctree}
:hidden:
:caption: Reference

reference/cli
reference/configuration
reference/api
guide/vocabulary
guide/how-the-build-works
reference/stability
```

```{toctree}
:hidden:
:caption: Project

examples
changelog
roadmap
contributing
```
